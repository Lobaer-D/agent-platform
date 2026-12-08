"""Storage wrapper that archives conversations before deletion."""

from __future__ import annotations

import contextvars
import logging
from contextlib import contextmanager
from typing import Awaitable, Callable, Iterator

from agentscope.app.storage import AsyncSQLAlchemyStorage

from ..db.models import utcnow
from .archive import ArchiveStore

logger = logging.getLogger(__name__)

_MAX_ARCHIVE_PAGES = 100
_ARCHIVE_PAGE_SIZE = 200

_actor: contextvars.ContextVar[tuple[str | None, str]] = contextvars.ContextVar(
    "delete_actor",
    default=(None, "system"),
)

AgentNameResolver = Callable[[str, str], Awaitable[str]]


@contextmanager
def delete_actor(user_id: str | None, username: str) -> Iterator[None]:
    token = _actor.set((user_id, username))
    try:
        yield
    finally:
        _actor.reset(token)


class ArchivingStorage(AsyncSQLAlchemyStorage):
    def __init__(
        self,
        *args,
        archive_store: ArchiveStore,
        retention_days: int = 90,
        **kwargs,
    ) -> None:
        super().__init__(*args, **kwargs)
        self._archive_store = archive_store
        self._retention_days = retention_days
        self._agent_name_resolver: AgentNameResolver | None = None

    def set_agent_name_resolver(
        self,
        resolver: AgentNameResolver,
    ) -> None:
        self._agent_name_resolver = resolver

    async def delete_session(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> bool:
        record = await self.get_session(user_id, agent_id, session_id)
        if record is None:
            return await super().delete_session(
                user_id, agent_id, session_id
            )

        # AgentScope ignores the caller's agent id and looks the session
        # up by its stored owner, so the record is authoritative.
        record_agent_id = record.agent_id or agent_id

        agent_name = ""
        if self._agent_name_resolver is not None:
            try:
                agent_name = await self._agent_name_resolver(
                    user_id, record_agent_id
                )
            except Exception:  # pragma: no cover - cosmetic only
                agent_name = ""

        messages = await self._all_messages(user_id, session_id)
        actor_id, actor_name = _actor.get()
        try:
            await self._archive_store.archive_session(
                session_id=session_id,
                user_id=user_id,
                agent_id=record_agent_id,
                agent_name=agent_name,
                workspace_id=record.config.workspace_id,
                name=record.config.name,
                created_at=record.created_at,
                updated_at=record.updated_at,
                deleted_at=utcnow(),
                deleted_by=actor_id,
                deleted_by_username=actor_name,
                retention_days=self._retention_days,
                messages=[
                    message.model_dump(mode="json")
                    for message in messages
                ],
            )
        except Exception:
            logger.exception(
                "failed to archive session %s (user=%s, agent=%s)",
                session_id,
                user_id,
                record.agent_id,
            )
            raise
        return await super().delete_session(user_id, agent_id, session_id)

    async def _all_messages(self, user_id: str, session_id: str) -> list:
        collected = []
        before = None
        for _ in range(_MAX_ARCHIVE_PAGES):
            page, has_more = await self.list_messages(
                user_id,
                session_id,
                limit=_ARCHIVE_PAGE_SIZE,
                before=before,
            )
            if not page:
                return collected
            collected = page + collected
            if not has_more:
                return collected
            before = page[0].id
        raise RuntimeError(
            "session too large to archive safely: "
            f"{session_id} exceeds {_MAX_ARCHIVE_PAGES * _ARCHIVE_PAGE_SIZE} "
            "messages"
        )

"""Persistence for the runtime state of each workspace's sandbox.

The session record owns the binding (``workspace_id``). This store adds
the operational row that reapers, dashboards and (later) multi-replica
coordination read: sandbox id, image, state and activity timestamps.

Every write is best-effort: a database hiccup must never fail a chat
turn or prevent a sandbox from being cleaned up.
"""

import logging
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from ...db.models import SandboxAssignment, utcnow

logger = logging.getLogger(__name__)

_UNSET = object()


class SandboxAssignmentStore:
    """Small async repository around :class:`SandboxAssignment`."""

    def __init__(self, session_factory) -> None:
        self._session_factory = session_factory

    async def ensure(
        self,
        *,
        workspace_id: str,
        user_id: str,
        agent_id: str,
        session_id: str | None,
        image: str = "",
        image_digest: str = "",
        state: str = "cold",
    ) -> None:
        """Insert the row if missing; otherwise refresh its identity.

        State is deliberately not overwritten: a cache hit on a running
        sandbox must not downgrade it back to ``cold``.
        """
        try:
            async with self._session_factory() as db:
                row = await db.get(SandboxAssignment, workspace_id)
                if row is None:
                    db.add(
                        SandboxAssignment(
                            workspace_id=workspace_id,
                            user_id=user_id,
                            agent_id=agent_id,
                            session_id=session_id or None,
                            image=image,
                            image_digest=image_digest,
                            state=state,
                            last_active_at=utcnow(),
                        )
                    )
                else:
                    row.user_id = user_id
                    row.agent_id = agent_id
                    row.session_id = session_id or None
                    if image:
                        row.image = image
                    if image_digest:
                        row.image_digest = image_digest
                    row.last_active_at = utcnow()
                try:
                    await db.commit()
                except IntegrityError:
                    # Another replica inserted the same workspace
                    # between our read and write; the row exists now.
                    await db.rollback()
        except Exception:
            logger.warning(
                "Failed to record sandbox assignment %s",
                workspace_id,
                exc_info=True,
            )

    async def set_state(
        self,
        workspace_id: str,
        state: str,
        *,
        sandbox_id: object = _UNSET,
        expires_at: datetime | None | object = _UNSET,
    ) -> None:
        """Update the state (and optionally sandbox id/expiry)."""
        try:
            async with self._session_factory() as db:
                row = await db.get(SandboxAssignment, workspace_id)
                if row is None:
                    return
                row.state = state
                if sandbox_id is not _UNSET:
                    row.sandbox_id = sandbox_id
                if expires_at is not _UNSET:
                    row.expires_at = expires_at
                row.last_active_at = utcnow()
                await db.commit()
        except Exception:
            logger.warning(
                "Failed to update sandbox state %s=%s",
                workspace_id,
                state,
                exc_info=True,
            )

    async def touch(self, workspace_id: str) -> None:
        """Refresh ``last_active_at`` for an existing row."""
        try:
            async with self._session_factory() as db:
                row = await db.get(SandboxAssignment, workspace_id)
                if row is None:
                    return
                row.last_active_at = utcnow()
                await db.commit()
        except Exception:
            logger.warning(
                "Failed to touch sandbox assignment %s",
                workspace_id,
                exc_info=True,
            )

    async def delete(self, workspace_id: str) -> None:
        """Drop the row after the sandbox/workspace is gone."""
        try:
            async with self._session_factory() as db:
                row = await db.get(SandboxAssignment, workspace_id)
                if row is not None:
                    await db.delete(row)
                    await db.commit()
        except Exception:
            logger.warning(
                "Failed to delete sandbox assignment %s",
                workspace_id,
                exc_info=True,
            )

    async def get(self, workspace_id: str) -> SandboxAssignment | None:
        async with self._session_factory() as db:
            return await db.get(SandboxAssignment, workspace_id)

    async def count_active(self, user_id: str | None = None) -> int:
        """Count sandboxes that are being created or already running."""
        async with self._session_factory() as db:
            stmt = (
                select(func.count())
                .select_from(SandboxAssignment)
                .where(
                    SandboxAssignment.state.in_(("creating", "running")),
                )
            )
            if user_id is not None:
                stmt = stmt.where(SandboxAssignment.user_id == user_id)
            return int(await db.scalar(stmt) or 0)

    async def list_by_state(self, state: str) -> list[SandboxAssignment]:
        async with self._session_factory() as db:
            result = await db.scalars(
                select(SandboxAssignment).where(
                    SandboxAssignment.state == state,
                )
            )
            return list(result.all())

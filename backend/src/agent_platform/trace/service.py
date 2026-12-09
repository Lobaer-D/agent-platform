"""Read-side service that merges live and archived conversations."""

from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import AgentAssignment, AuditLog, TraceSession
from .archive import ArchiveStore
from .stats import summarize

Scope = Literal["live", "archived", "all"]
SUMMARY_TTL_SECONDS = 60.0


def _naive(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is not None:
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _duration_seconds(
    first: datetime | None,
    last: datetime | None,
) -> int:
    if first is None or last is None:
        return 0
    return max(0, int((last - first).total_seconds()))


class TraceService:
    def __init__(
        self,
        *,
        storage: Any,
        archive_store: ArchiveStore,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Any,
    ) -> None:
        self._storage = storage
        self._archive = archive_store
        self._session_factory = session_factory
        self._settings = settings
        self._summary_cache: dict[
            tuple[str, str, str], tuple[float, dict[str, Any]]
        ] = {}

    async def _assignments(self, user_id: str) -> list[AgentAssignment]:
        async with self._session_factory() as session:
            rows = (
                await session.execute(
                    select(AgentAssignment).where(
                        AgentAssignment.user_id == user_id
                    )
                )
            ).scalars().all()
        return list(rows)

    async def _agent_names(self, user_id: str) -> dict[str, str]:
        names: dict[str, str] = {}
        for assignment in await self._assignments(user_id):
            record = await self._storage.get_agent(
                assignment.owner_id, assignment.agent_id
            )
            if record is not None:
                names[assignment.agent_id] = record.data.name
        return names

    async def _agent_name(self, user_id: str, agent_id: str) -> str:
        return (await self._agent_names(user_id)).get(agent_id, "")

    async def _live_records(
        self,
        user_id: str,
        agent_id: str | None,
    ) -> list[Any]:
        records: dict[str, Any] = {}
        for assignment in await self._assignments(user_id):
            if agent_id and assignment.agent_id != agent_id:
                continue
            for record in await self._storage.list_sessions(
                user_id, assignment.agent_id
            ):
                records[record.id] = record
        return list(records.values())

    async def _find_live(
        self,
        user_id: str,
        session_id: str,
        agent_id: str | None,
    ) -> Any | None:
        if agent_id:
            record = await self._storage.get_session(
                user_id, agent_id, session_id
            )
            if record is not None and record.agent_id == agent_id:
                return record
            return None
        for assignment in await self._assignments(user_id):
            record = await self._storage.get_session(
                user_id, assignment.agent_id, session_id
            )
            if record is not None:
                return record
        return None

    def _live_item(self, record: Any, agent_name: str) -> dict[str, Any]:
        return {
            "session_id": record.id,
            "source": "live",
            "user_id": record.user_id,
            "agent_id": record.agent_id,
            "agent_name": agent_name or record.agent_id,
            "workspace_id": record.config.workspace_id,
            "name": record.config.name,
            "created_at": _iso(record.created_at),
            "updated_at": _iso(record.updated_at),
            "deleted_at": None,
            "deleted_by_username": None,
            "message_count": None,
            "tool_call_count": None,
            "tool_error_count": None,
            "status": "active",
        }

    def _archived_item(self, row: TraceSession) -> dict[str, Any]:
        return {
            "session_id": row.session_id,
            "source": "archived",
            "user_id": row.user_id,
            "agent_id": row.agent_id,
            "agent_name": row.agent_name or row.agent_id,
            "workspace_id": row.workspace_id,
            "name": row.name,
            "created_at": _iso(row.created_at),
            "updated_at": _iso(row.updated_at),
            "deleted_at": _iso(row.deleted_at),
            "deleted_by_username": row.deleted_by_username,
            "message_count": row.message_count,
            "tool_call_count": row.tool_call_count,
            "tool_error_count": row.tool_error_count,
            "status": "archived",
        }

    async def list_sessions(
        self,
        *,
        user_id: str,
        agent_id: str | None = None,
        scope: Scope = "all",
        start: datetime | None = None,
        end: datetime | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        start = _naive(start)
        end = _naive(end)
        items: list[dict[str, Any]] = []
        live_ids: set[str] = set()

        if scope in ("live", "all"):
            names = await self._agent_names(user_id)
            for record in await self._live_records(user_id, agent_id):
                # Live sessions filter by last activity.
                stamp = record.updated_at or record.created_at
                if start is not None and stamp < start:
                    continue
                if end is not None and stamp > end:
                    continue
                live_ids.add(record.id)
                items.append(
                    self._live_item(
                        record, names.get(record.agent_id, "")
                    )
                )

        if scope in ("archived", "all"):
            # Archived sessions filter by deletion time.
            rows, _ = await self._archive.list_sessions(
                user_id=user_id,
                agent_id=agent_id,
                start=start,
                end=end,
                offset=0,
                limit=10000,
            )
            # If the archive commit succeeded but the live delete failed,
            # both copies exist; show the live row only under scope=all.
            items.extend(
                self._archived_item(row)
                for row in rows
                if not (scope == "all" and row.session_id in live_ids)
            )

        items.sort(
            key=lambda item: item["updated_at"] or item["created_at"] or "",
            reverse=True,
        )
        total = len(items)
        offset = (page - 1) * page_size
        return {
            "items": items[offset : offset + page_size],
            "total": total,
            "page": page,
            "page_size": page_size,
        }

    async def list_messages(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
        before: str | None = None,
        limit: int = 20,
    ) -> dict[str, Any]:
        record = await self._find_live(user_id, session_id, agent_id)
        if record is not None:
            page, has_more = await self._storage.list_messages(
                user_id,
                session_id,
                limit=limit,
                before=before,
            )
            payloads = [
                message.model_dump(mode="json") for message in page
            ]
            return {
                "source": "live",
                "session": self._live_item(
                    record,
                    await self._agent_name(user_id, record.agent_id),
                ),
                "messages": payloads,
                "has_more": has_more,
                "next_before": (
                    payloads[0].get("id")
                    if has_more and payloads
                    else None
                ),
            }

        row = await self._archive.get_session(
            session_id, user_id, agent_id
        )
        if row is None:
            raise KeyError(session_id)
        payloads, has_more = await self._archive.list_messages(
            session_id,
            before=before,
            limit=limit,
        )
        return {
            "source": "archived",
            "session": self._archived_item(row),
            "messages": payloads,
            "has_more": has_more,
            "next_before": (
                payloads[0].get("id") if has_more and payloads else None
            ),
        }

    async def _all_live_payloads(
        self,
        user_id: str,
        session_id: str,
    ) -> list[dict[str, Any]]:
        collected: list[dict[str, Any]] = []
        before = None
        while True:
            page, has_more = await self._storage.list_messages(
                user_id,
                session_id,
                limit=200,
                before=before,
            )
            if not page:
                break
            collected = [
                message.model_dump(mode="json") for message in page
            ] + collected
            if not has_more:
                break
            before = page[0].id
        return collected

    async def summary(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
    ) -> dict[str, Any]:
        record = await self._find_live(user_id, session_id, agent_id)
        if record is not None:
            cache_key = (user_id, session_id, agent_id or "")
            now = time.monotonic()
            cached = self._summary_cache.get(cache_key)
            if cached is not None and cached[0] > now:
                return cached[1]
            stats = summarize(
                await self._all_live_payloads(user_id, session_id)
            )
            data = stats.to_dict()
            result = {
                "source": "live",
                "message_count": data["message_count"],
                "tool_call_count": data["tool_call_count"],
                "tool_error_count": data["tool_error_count"],
                "prompt_tokens": data["prompt_tokens"],
                "completion_tokens": data["completion_tokens"],
                "total_tokens": data["total_tokens"],
                "started_at": data["first_at"],
                "last_message_at": data["last_at"],
                "duration_seconds": _duration_seconds(
                    stats.first_at, stats.last_at
                ),
                "tools": data["tools"],
            }
            self._summary_cache[cache_key] = (
                now + SUMMARY_TTL_SECONDS,
                result,
            )
            return result

        row = await self._archive.get_session(
            session_id, user_id, agent_id
        )
        if row is None:
            raise KeyError(session_id)
        stats = summarize(await self._archive.all_messages(session_id))
        data = stats.to_dict()
        return {
            "source": "archived",
            "message_count": row.message_count,
            "tool_call_count": row.tool_call_count,
            "tool_error_count": row.tool_error_count,
            "prompt_tokens": row.prompt_tokens,
            "completion_tokens": row.completion_tokens,
            "total_tokens": row.total_tokens,
            "started_at": data["first_at"] or _iso(row.created_at),
            "last_message_at": data["last_at"],
            "duration_seconds": _duration_seconds(
                stats.first_at, stats.last_at
            ),
            "tools": data["tools"],
        }

    async def session_bounds(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
    ) -> dict | None:
        record = await self._find_live(user_id, session_id, agent_id)
        if record is not None:
            return {
                "source": "live",
                "created_at": record.created_at,
                "ended_at": record.updated_at or record.created_at,
            }
        row = await self._archive.get_session(
            session_id, user_id, agent_id
        )
        if row is None:
            return None
        return {
            "source": "archived",
            "created_at": row.created_at,
            "ended_at": row.updated_at,
        }

    async def list_operations(
        self,
        *,
        user_id: str,
        session_id: str,
        agent_id: str | None = None,
    ) -> dict:
        bounds = await self.session_bounds(
            user_id=user_id, session_id=session_id, agent_id=agent_id
        )
        if bounds is None:
            raise KeyError(session_id)
        window_start = bounds["created_at"]
        window_end = bounds["ended_at"] + timedelta(minutes=5)
        exact_stmt = (
            select(AuditLog)
            .where(AuditLog.session_id == session_id)
            .order_by(AuditLog.created_at)
            .limit(501)
        )
        window_stmt = (
            select(AuditLog)
            .where(
                AuditLog.session_id.is_(None),
                AuditLog.user_id == user_id,
                AuditLog.created_at >= window_start,
                AuditLog.created_at <= window_end,
            )
            .order_by(AuditLog.created_at)
            .limit(501)
        )
        exact_count_stmt = (
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.session_id == session_id)
        )
        window_count_stmt = (
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.session_id.is_(None),
                AuditLog.user_id == user_id,
                AuditLog.created_at >= window_start,
                AuditLog.created_at <= window_end,
            )
        )
        async with self._session_factory() as db:
            exact = (await db.execute(exact_stmt)).scalars().all()
            windowed = (await db.execute(window_stmt)).scalars().all()
            exact_count = int(await db.scalar(exact_count_stmt) or 0)
            window_count = int(await db.scalar(window_count_stmt) or 0)
        items = [
            _operation_item(row, "session") for row in exact
        ] + [
            _operation_item(row, "time_window") for row in windowed
        ]
        items.sort(key=lambda item: item["created_at"])
        total = exact_count + window_count
        return {
            "items": items[:500],
            "total": total,
            "truncated": total > 500,
        }


def _operation_item(row: AuditLog, correlation: str) -> dict[str, Any]:
    return {
        "id": row.id,
        "action": row.action,
        "resource_type": row.resource_type,
        "resource_id": row.resource_id,
        "detail": row.detail,
        "session_id": row.session_id,
        "correlation": correlation,
        "created_at": row.created_at.isoformat(),
    }

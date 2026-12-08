"""Persistence for archived conversations and retention cleanup."""

from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import and_, delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import (
    TraceMessage,
    TraceSession,
    User,
    utcnow,
)
from .stats import parse_timestamp, summarize


class ArchiveStore:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def archive_session(
        self,
        *,
        session_id: str,
        user_id: str,
        agent_id: str,
        agent_name: str = "",
        workspace_id: str = "",
        name: str = "",
        created_at: datetime,
        updated_at: datetime,
        deleted_at: datetime | None = None,
        deleted_by: str | None = None,
        deleted_by_username: str = "system",
        retention_days: int = 90,
        messages: list[dict],
    ) -> None:
        deleted_at = deleted_at or utcnow()
        retention_until = (
            deleted_at + timedelta(days=retention_days)
            if retention_days > 0
            else None
        )
        async with self._session_factory() as session:
            # A single message may already have been archived by
            # ``delete_message``. Merge it back in so session statistics
            # still cover messages the user removed individually.
            existing = (
                await session.execute(
                    select(TraceMessage).where(
                        TraceMessage.session_id == session_id
                    )
                )
            ).scalars().all()
            merged: dict[str, dict] = {
                str(item.payload.get("id")): item.payload
                for item in existing
                if item.payload.get("id")
            }
            for payload in messages:
                merged[str(payload.get("id"))] = payload
            stats = summarize(merged.values())

            owner = await session.get(User, user_id)
            row = await session.get(TraceSession, session_id)
            if row is None:
                row = TraceSession(session_id=session_id)
                session.add(row)
            row.user_id = user_id
            row.username_snapshot = owner.username if owner else ""
            row.agent_id = agent_id
            row.agent_name = agent_name
            row.workspace_id = workspace_id
            row.name = name
            row.created_at = created_at
            row.updated_at = updated_at
            row.deleted_at = deleted_at
            row.deleted_by = deleted_by
            row.deleted_by_username = deleted_by_username
            row.message_count = stats.message_count
            row.tool_call_count = stats.tool_call_count
            row.tool_error_count = stats.tool_error_count
            row.prompt_tokens = stats.prompt_tokens
            row.completion_tokens = stats.completion_tokens
            row.total_tokens = stats.total_tokens
            row.archived_at = utcnow()
            row.retention_until = retention_until
            for payload in messages:
                await self._upsert_message(session, session_id, payload)
            await session.commit()

    async def archive_message(
        self,
        *,
        session_id: str,
        payload: dict,
    ) -> None:
        async with self._session_factory() as session:
            await self._upsert_message(session, session_id, payload)
            await session.commit()

    async def _upsert_message(
        self,
        session: AsyncSession,
        session_id: str,
        payload: dict,
    ) -> None:
        msg_id = str(payload.get("id") or "")
        if not msg_id:
            return
        row = await session.get(TraceMessage, (session_id, msg_id))
        if row is None:
            row = TraceMessage(session_id=session_id, msg_id=msg_id)
            session.add(row)
        row.role = str(payload.get("role") or "")
        row.name = str(payload.get("name") or "")
        row.created_at = (
            parse_timestamp(payload.get("created_at")) or utcnow()
        )
        row.payload = payload
        row.archived_at = utcnow()

    async def get_session(
        self,
        session_id: str,
        user_id: str,
        agent_id: str | None = None,
    ) -> TraceSession | None:
        async with self._session_factory() as session:
            row = await session.get(TraceSession, session_id)
        if row is None or row.user_id != user_id:
            return None
        if agent_id is not None and row.agent_id != agent_id:
            return None
        return row

    async def list_sessions(
        self,
        *,
        user_id: str,
        agent_id: str | None = None,
        start: datetime | None = None,
        end: datetime | None = None,
        offset: int = 0,
        limit: int = 20,
    ) -> tuple[list[TraceSession], int]:
        stmt = select(TraceSession).where(TraceSession.user_id == user_id)
        if agent_id:
            stmt = stmt.where(TraceSession.agent_id == agent_id)
        if start is not None:
            stmt = stmt.where(TraceSession.deleted_at >= start)
        if end is not None:
            stmt = stmt.where(TraceSession.deleted_at <= end)
        async with self._session_factory() as session:
            total = await session.scalar(
                select(func.count()).select_from(stmt.subquery())
            )
            rows = (
                await session.execute(
                    stmt.order_by(TraceSession.deleted_at.desc())
                    .offset(offset)
                    .limit(limit)
                )
            ).scalars().all()
        return list(rows), int(total or 0)

    async def list_messages(
        self,
        session_id: str,
        *,
        before: str | None = None,
        limit: int = 20,
    ) -> tuple[list[dict], bool]:
        async with self._session_factory() as session:
            condition = TraceMessage.session_id == session_id
            if before is not None:
                cursor = await session.get(
                    TraceMessage, (session_id, before)
                )
                if cursor is None:
                    return [], False
                condition = and_(
                    condition,
                    or_(
                        TraceMessage.created_at < cursor.created_at,
                        and_(
                            TraceMessage.created_at == cursor.created_at,
                            TraceMessage.msg_id < before,
                        ),
                    ),
                )
            rows = (
                await session.execute(
                    select(TraceMessage)
                    .where(condition)
                    .order_by(
                        TraceMessage.created_at.desc(),
                        TraceMessage.msg_id.desc(),
                    )
                    .limit(limit + 1)
                )
            ).scalars().all()
        has_more = len(rows) > limit
        page = list(rows[:limit])
        page.reverse()
        return [row.payload for row in page], has_more

    async def all_messages(
        self,
        session_id: str,
        page_size: int = 200,
    ) -> list[dict]:
        collected: list[dict] = []
        before = None
        while True:
            page, has_more = await self.list_messages(
                session_id,
                before=before,
                limit=page_size,
            )
            if not page:
                break
            collected = page + collected
            if not has_more:
                break
            before = str(page[0].get("id") or "")
            if not before:
                break
        return collected

    async def purge_expired(
        self,
        *,
        now: datetime | None = None,
        batch_size: int = 500,
    ) -> int:
        now = now or utcnow()
        removed = 0
        while True:
            async with self._session_factory() as session:
                ids = (
                    await session.execute(
                        select(TraceSession.session_id)
                        .where(
                            TraceSession.retention_until.is_not(None),
                            TraceSession.retention_until < now,
                        )
                        .limit(batch_size)
                    )
                ).scalars().all()
                if not ids:
                    break
                await session.execute(
                    delete(TraceMessage).where(
                        TraceMessage.session_id.in_(ids)
                    )
                )
                await session.execute(
                    delete(TraceSession).where(
                        TraceSession.session_id.in_(ids)
                    )
                )
                await session.commit()
            removed += len(ids)
            if len(ids) < batch_size:
                break
        return removed

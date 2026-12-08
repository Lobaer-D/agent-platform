import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from ..db.models import AuditLog


async def record_audit(
    session: AsyncSession,
    *,
    user_id: str | None,
    username: str,
    action: str,
    resource_type: str | None = None,
    resource_id: str | None = None,
    session_id: str | None = None,
    detail: dict[str, Any] | None = None,
    ip: str | None = None,
) -> None:
    session.add(
        AuditLog(
            id=uuid.uuid4().hex,
            user_id=user_id,
            username_snapshot=username,
            action=action,
            resource_type=resource_type,
            resource_id=resource_id,
            session_id=session_id,
            detail=detail,
            ip=ip,
        )
    )


async def write_audit(
    session_factory: async_sessionmaker[AsyncSession],
    **kwargs: Any,
) -> None:
    async with session_factory() as session:
        await record_audit(session, **kwargs)
        await session.commit()

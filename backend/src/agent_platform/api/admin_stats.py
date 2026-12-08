from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, Request
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.auth import require_admin
from ..db.engine import get_session
from ..db.models import AgentAssignment, AuditLog, SandboxAssignment, User
from ..workspace.sandbox.metrics import sandbox_metrics

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-stats"],
    dependencies=[Depends(require_admin)],
)


def _day_start(days_ago: int) -> datetime:
    today = datetime.now(timezone.utc).date()
    return datetime.combine(today - timedelta(days=days_ago), datetime.min.time())


@router.get("/stats/overview")
async def overview(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    users_total = (
        await session.scalar(select(func.count()).select_from(User)) or 0
    )
    users_active = (
        await session.scalar(
            select(func.count())
            .select_from(User)
            .where(User.status == "active")
        )
        or 0
    )

    admins = (
        await session.execute(select(User).where(User.role == "admin"))
    ).scalars().all()
    agents_total = 0
    for admin in admins:
        agents_total += len(await request.app.state.storage.list_agents(admin.id))

    today = _day_start(0)
    today_logins = (
        await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(AuditLog.action == "login", AuditLog.created_at >= today)
        )
        or 0
    )
    today_chats = (
        await session.scalar(
            select(func.count())
            .select_from(AuditLog)
            .where(
                AuditLog.action == "chat.submit", AuditLog.created_at >= today
            )
        )
        or 0
    )

    trend: list[dict] = []
    for offset in range(6, -1, -1):
        start = _day_start(offset)
        end = start + timedelta(days=1)
        logins = (
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.action == "login",
                    AuditLog.created_at >= start,
                    AuditLog.created_at < end,
                )
            )
            or 0
        )
        chats = (
            await session.scalar(
                select(func.count())
                .select_from(AuditLog)
                .where(
                    AuditLog.action == "chat.submit",
                    AuditLog.created_at >= start,
                    AuditLog.created_at < end,
                )
            )
            or 0
        )
        trend.append(
            {"date": start.date().isoformat(), "logins": logins, "chats": chats}
        )

    assignments_total = (
        await session.scalar(select(func.count()).select_from(AgentAssignment))
        or 0
    )
    return {
        "users_total": users_total,
        "users_active": users_active,
        "agents_total": agents_total,
        "assignments_total": assignments_total,
        "today_logins": today_logins,
        "today_chats": today_chats,
        "trend": trend,
    }


@router.get("/stats/sandboxes")
async def sandbox_stats(
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Current sandbox states plus process-local lifecycle counters.

    ``states`` comes from the DB and survives restarts; ``metrics`` is
    per-process and resets when the backend restarts.
    """
    rows = await session.execute(
        select(SandboxAssignment.state, func.count()).group_by(
            SandboxAssignment.state
        )
    )
    states = {state: count for state, count in rows.all()}
    return {
        "states": states,
        "active": states.get("creating", 0) + states.get("running", 0),
        "metrics": sandbox_metrics.snapshot(),
    }


@router.get("/audit-logs")
async def audit_logs(
    user_id: str | None = None,
    action: str | None = None,
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_session),
) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(AuditLog)
    if user_id:
        stmt = stmt.where(AuditLog.user_id == user_id)
    if action:
        stmt = stmt.where(AuditLog.action == action)
    total = await session.scalar(
        select(func.count()).select_from(stmt.subquery())
    )
    rows = (
        await session.execute(
            stmt.order_by(AuditLog.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": row.id,
                "user_id": row.user_id,
                "username": row.username_snapshot,
                "action": row.action,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "detail": row.detail,
                "ip": row.ip,
                "created_at": (
                    row.created_at.isoformat() if row.created_at else None
                ),
            }
            for row in rows
        ],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }

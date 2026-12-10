import uuid
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.audit import record_audit
from ..security.auth import get_current_user, hash_password, require_admin
from ..db.engine import get_session
from ..db.models import (
    AgentAssignment,
    PlatformSpace,
    SandboxAssignment,
    TraceMessage,
    TraceSession,
    User,
)
from ..spaces.service import remove_space_dir

router = APIRouter(
    prefix="/api/admin/users",
    tags=["admin-users"],
    dependencies=[Depends(require_admin)],
)


class UserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=6)
    display_name: str = ""
    role: Literal["admin", "user"] = "user"


class UserUpdate(BaseModel):
    display_name: str | None = None
    status: Literal["active", "disabled"] | None = None
    role: Literal["admin", "user"] | None = None


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=6)


class AgentRef(BaseModel):
    owner_id: str
    agent_id: str


class AssignmentsIn(BaseModel):
    agents: list[AgentRef] = []


async def _other_active_admins(session: AsyncSession, user_id: str) -> int:
    # Lock the candidate rows so concurrent demote/disable/delete calls
    # serialize instead of both observing a surviving admin.
    rows = (
        await session.execute(
            select(User.id)
            .where(
                User.role == "admin",
                User.status == "active",
                User.id != user_id,
            )
            .with_for_update()
        )
    ).scalars().all()
    return len(rows)


def _out(user: User, assigned: int = 0) -> dict:
    return {
        "id": user.id,
        "username": user.username,
        "display_name": user.display_name,
        "role": user.role,
        "status": user.status,
        "assigned_agents": assigned,
        "last_login_at": (
            user.last_login_at.isoformat() if user.last_login_at else None
        ),
        "created_at": user.created_at.isoformat() if user.created_at else None,
    }


@router.get("")
async def list_users(
    query: str = "",
    page: int = 1,
    page_size: int = 20,
    session: AsyncSession = Depends(get_session),
) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 100)
    stmt = select(User)
    if query:
        stmt = stmt.where(User.username.ilike(f"%{query}%"))
    total = await session.scalar(select(func.count()).select_from(stmt.subquery()))
    users = (
        await session.execute(
            stmt.order_by(User.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    counts = dict(
        (
            await session.execute(
                select(AgentAssignment.user_id, func.count()).group_by(
                    AgentAssignment.user_id
                )
            )
        ).all()
    )
    return {
        "items": [_out(u, counts.get(u.id, 0)) for u in users],
        "total": total or 0,
        "page": page,
        "page_size": page_size,
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_user(
    body: UserCreate,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    exists = await session.scalar(
        select(User).where(User.username == body.username)
    )
    if exists is not None:
        raise HTTPException(status_code=409, detail="用户名已存在")
    user = User(
        id=uuid.uuid4().hex,
        username=body.username,
        password_hash=hash_password(body.password),
        display_name=body.display_name or body.username,
        role=body.role,
        status="active",
    )
    session.add(user)
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.create",
        resource_type="user",
        resource_id=user.id,
        detail={"username": user.username, "role": user.role},
    )
    await session.commit()
    return _out(user)


@router.patch("/{user_id}")
async def update_user(
    user_id: str,
    body: UserUpdate,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.role == "admin" and body.role == "user":
        if user.id == current["id"]:
            raise HTTPException(status_code=400, detail="不能降级自己")
        if await _other_active_admins(session, user.id) == 0:
            raise HTTPException(
                status_code=400, detail="不能降级最后一个管理员"
            )
    if (
        user.role == "admin"
        and body.status == "disabled"
        and await _other_active_admins(session, user.id) == 0
    ):
        raise HTTPException(
            status_code=400, detail="不能禁用最后一个管理员"
        )
    if user.id == current["id"] and body.status == "disabled":
        raise HTTPException(status_code=400, detail="不能禁用自己")
    if body.display_name is not None:
        user.display_name = body.display_name
    if body.status is not None:
        user.status = body.status
    if body.role is not None:
        user.role = body.role
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.update",
        resource_type="user",
        resource_id=user.id,
        detail=body.model_dump(exclude_none=True),
    )
    await session.commit()
    return _out(user)


@router.post(
    "/{user_id}/reset-password", status_code=status.HTTP_204_NO_CONTENT
)
async def reset_password(
    user_id: str,
    body: PasswordReset,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    user.password_hash = hash_password(body.new_password)
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.reset_password",
        resource_type="user",
        resource_id=user.id,
    )
    await session.commit()


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_user(
    user_id: str,
    request: Request,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    if user_id == current["id"]:
        raise HTTPException(status_code=400, detail="不能删除自己")
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    if user.role == "admin" and await _other_active_admins(
        session, user.id
    ) == 0:
        raise HTTPException(
            status_code=400, detail="不能删除最后一个管理员"
        )

    storage = request.app.state.storage
    if await storage.list_agents(user_id):
        raise HTTPException(
            status_code=409,
            detail="该用户名下仍有智能体，请先删除或转移",
        )
    if await storage.list_knowledge_bases(user_id):
        raise HTTPException(
            status_code=409,
            detail="该用户名下仍有知识库，请先删除",
        )

    assignments = (
        await session.execute(
            select(AgentAssignment).where(
                AgentAssignment.user_id == user_id
            )
        )
    ).scalars().all()
    for agent_id in {item.agent_id for item in assignments}:
        for record in await storage.list_sessions(user_id, agent_id):
            await storage.delete_session(user_id, agent_id, record.id)

    for credential in await storage.list_credentials(user_id):
        await storage.delete_credential(user_id, credential.id)
    for profile in await storage.list_voice_profiles(user_id):
        await storage.delete_voice_profile(user_id, profile.id)

    trace_ids = (
        await session.execute(
            select(TraceSession.session_id).where(
                TraceSession.user_id == user_id
            )
        )
    ).scalars().all()
    if trace_ids:
        await session.execute(
            delete(TraceMessage).where(
                TraceMessage.session_id.in_(trace_ids)
            )
        )
    await session.execute(
        delete(TraceSession).where(TraceSession.user_id == user_id)
    )
    spaces = (
        await session.execute(
            select(PlatformSpace).where(PlatformSpace.user_id == user_id)
        )
    ).scalars().all()
    for space in spaces:
        await remove_space_dir(
            request.app.state.workspace_manager,
            request.app.state.settings,
            user_id,
            space.id,
        )
    await session.execute(
        delete(PlatformSpace).where(PlatformSpace.user_id == user_id)
    )
    await session.execute(
        delete(SandboxAssignment).where(
            SandboxAssignment.user_id == user_id
        )
    )
    await session.execute(
        delete(AgentAssignment).where(
            AgentAssignment.user_id == user_id
        )
    )
    await session.delete(user)

    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="user.delete",
        resource_type="user",
        resource_id=user_id,
        detail={"username": user.username, "role": user.role},
    )
    await session.commit()


@router.get("/{user_id}/agents")
async def list_assignments(
    user_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        await session.execute(
            select(AgentAssignment).where(AgentAssignment.user_id == user_id)
        )
    ).scalars().all()
    return {
        "items": [
            {"owner_id": r.owner_id, "agent_id": r.agent_id} for r in rows
        ],
        "total": len(rows),
    }


@router.put("/{user_id}/agents")
async def replace_assignments(
    user_id: str,
    body: AssignmentsIn,
    request: Request,
    current: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    user = await session.get(User, user_id)
    if user is None:
        raise HTTPException(status_code=404, detail="用户不存在")

    for ref in body.agents:
        owner = await session.get(User, ref.owner_id)
        if owner is None or owner.role != "admin":
            raise HTTPException(status_code=400, detail="智能体属主必须是管理员")
        agent = await request.app.state.storage.get_agent(
            ref.owner_id, ref.agent_id
        )
        if agent is None:
            raise HTTPException(
                status_code=400, detail=f"智能体不存在: {ref.agent_id}"
            )

    await session.execute(
        delete(AgentAssignment).where(AgentAssignment.user_id == user_id)
    )
    for ref in body.agents:
        session.add(
            AgentAssignment(
                id=uuid.uuid4().hex,
                user_id=user_id,
                owner_id=ref.owner_id,
                agent_id=ref.agent_id,
            )
        )
    await record_audit(
        session,
        user_id=current["id"],
        username=current["username"],
        action="agent.assign",
        resource_type="user",
        resource_id=user_id,
        detail={"agents": [r.model_dump() for r in body.agents]},
    )
    await session.commit()
    return {
        "items": [r.model_dump() for r in body.agents],
        "total": len(body.agents),
    }

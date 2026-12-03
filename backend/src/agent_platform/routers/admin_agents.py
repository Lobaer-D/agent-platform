from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import require_admin
from ..db import get_session
from ..models import AgentAssignment, AgentSettings, User

router = APIRouter(
    prefix="/api/admin",
    tags=["admin-agents"],
    dependencies=[Depends(require_admin)],
)


class ChatModelConfigIn(BaseModel):
    type: str
    credential_id: str
    model: str
    model_class: str = ""
    parameters: dict = {}


def _agent_out(record, settings: AgentSettings | None, assigned: int) -> dict:
    return {
        "owner_id": record.user_id,
        "agent_id": record.id,
        "name": record.data.name,
        "system_prompt": record.data.system_prompt,
        "chat_model_config": (
            settings.chat_model_config if settings else None
        ),
        "assigned_users": assigned,
    }


@router.get("/agents")
async def list_all_agents(
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    admins = (
        await session.execute(select(User).where(User.role == "admin"))
    ).scalars().all()
    settings_rows = (
        await session.execute(select(AgentSettings))
    ).scalars().all()
    settings_map = {(s.owner_id, s.agent_id): s for s in settings_rows}
    count_rows = (
        await session.execute(
            select(
                AgentAssignment.owner_id,
                AgentAssignment.agent_id,
                func.count(),
            ).group_by(AgentAssignment.owner_id, AgentAssignment.agent_id)
        )
    ).all()
    counts = {
        (owner_id, agent_id): count
        for owner_id, agent_id, count in count_rows
    }
    items: list[dict] = []
    for admin in admins:
        records = await request.app.state.storage.list_agents(admin.id)
        for record in records:
            key = (admin.id, record.id)
            items.append(
                _agent_out(record, settings_map.get(key), counts.get(key, 0))
            )
    return {"items": items, "total": len(items)}


@router.put("/agents/{agent_id}/model")
async def set_agent_model(
    agent_id: str,
    owner_id: str,
    body: ChatModelConfigIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    owner = await session.get(User, owner_id)
    if owner is None or owner.role != "admin":
        raise HTTPException(status_code=400, detail="属主必须是管理员")
    if await request.app.state.storage.get_agent(owner_id, agent_id) is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    if (
        await request.app.state.storage.get_credential(
            owner_id, body.credential_id
        )
        is None
    ):
        raise HTTPException(status_code=400, detail="凭据不存在")

    row = await session.get(AgentSettings, (owner_id, agent_id))
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config=body.model_dump(),
        )
        session.add(row)
    else:
        row.chat_model_config = body.model_dump()
    await session.commit()
    return {
        "owner_id": owner_id,
        "agent_id": agent_id,
        "chat_model_config": body.model_dump(),
    }


@router.get("/agents/{agent_id}/assignments")
async def list_agent_assignments(
    agent_id: str,
    owner_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        await session.execute(
            select(User)
            .join(AgentAssignment, AgentAssignment.user_id == User.id)
            .where(
                AgentAssignment.owner_id == owner_id,
                AgentAssignment.agent_id == agent_id,
            )
        )
    ).scalars().all()
    return {
        "items": [
            {
                "id": u.id,
                "username": u.username,
                "display_name": u.display_name,
            }
            for u in rows
        ],
        "total": len(rows),
    }

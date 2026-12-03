from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..auth import get_current_user
from ..db import get_session
from ..models import AgentAssignment, AgentSettings

router = APIRouter(prefix="/api/agents", tags=["agents"])


@router.get("")
async def my_agents(
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    assignments = (
        await session.execute(
            select(AgentAssignment).where(
                AgentAssignment.user_id == user["id"]
            )
        )
    ).scalars().all()
    items: list[dict] = []
    for assignment in assignments:
        record = await request.app.state.storage.get_agent(
            assignment.owner_id, assignment.agent_id
        )
        if record is None:
            continue
        settings = await session.get(
            AgentSettings, (assignment.owner_id, assignment.agent_id)
        )
        items.append(
            {
                "owner_id": assignment.owner_id,
                "agent_id": assignment.agent_id,
                "name": record.data.name,
                "system_prompt": record.data.system_prompt,
                "default_chat_model_config": (
                    settings.chat_model_config if settings else None
                ),
            }
        )
    return {"items": items, "total": len(items)}


@router.get("/{agent_id}")
async def my_agent(
    agent_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    assignment = await session.scalar(
        select(AgentAssignment).where(
            AgentAssignment.user_id == user["id"],
            AgentAssignment.agent_id == agent_id,
        )
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    record = await request.app.state.storage.get_agent(
        assignment.owner_id, agent_id
    )
    if record is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    settings = await session.get(
        AgentSettings, (assignment.owner_id, agent_id)
    )
    return {
        "owner_id": assignment.owner_id,
        "agent_id": agent_id,
        "name": record.data.name,
        "system_prompt": record.data.system_prompt,
        "default_chat_model_config": (
            settings.chat_model_config if settings else None
        ),
    }

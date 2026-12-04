import secrets
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import AsyncIterator

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentscope.app.storage import SessionConfig, SessionNaming
from agentscope.mcp import MCPClient
from agentscope.permission import PermissionContext, PermissionMode
from agentscope.state import AgentState

from ..auth import get_current_user
from ..db import get_session
from ..models import AgentAssignment, AgentSettings, PlatformSpace
from ..presets import AgentPreset, PresetSkill, load_preset

router = APIRouter(prefix="/api/agents", tags=["agents"])


async def _assignment(
    session: AsyncSession,
    user_id: str,
    agent_id: str,
) -> AgentAssignment | None:
    return await session.scalar(
        select(AgentAssignment).where(
            AgentAssignment.user_id == user_id,
            AgentAssignment.agent_id == agent_id,
        )
    )


async def _preset_for(
    session: AsyncSession,
    assignment: AgentAssignment,
) -> AgentPreset:
    row = await session.get(
        AgentSettings,
        (assignment.owner_id, assignment.agent_id),
    )
    return load_preset(row)


def _agent_item(assignment: AgentAssignment, record, preset: AgentPreset) -> dict:
    return {
        "owner_id": assignment.owner_id,
        "agent_id": assignment.agent_id,
        "name": record.data.name,
        "system_prompt": record.data.system_prompt,
        "default_chat_model_config": preset.chat_model_config.model_dump()
        if preset.chat_model_config
        else None,
        "mcp_count": len(preset.mcps),
        "skill_count": len(preset.skills),
        "knowledge_base_count": (
            len(preset.knowledge_config.knowledge_base_ids)
            if preset.knowledge_config
            else 0
        ),
    }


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
        preset = await _preset_for(session, assignment)
        items.append(_agent_item(assignment, record, preset))
    return {"items": items, "total": len(items)}


@router.get("/{agent_id}")
async def my_agent(
    agent_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    assignment = await _assignment(session, user["id"], agent_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    record = await request.app.state.storage.get_agent(
        assignment.owner_id, agent_id
    )
    if record is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    preset = await _preset_for(session, assignment)
    return _agent_item(assignment, record, preset)


async def _file_stream(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            yield chunk


async def _skill_stream(
    request: Request,
    owner_id: str,
    skill: PresetSkill,
) -> tuple[AsyncIterator[bytes], str]:
    """Open the configured archive, re-downloading from the hub if needed."""
    if skill.archive_path:
        path = Path(request.app.state.settings.data_dir) / skill.archive_path
        if path.is_file():
            return _file_stream(path), skill.fmt

    hub = request.app.state.skill_hubs.get(skill.hub_id)
    if hub is None:
        raise ValueError(f"技能源不存在：{skill.hub_id}")
    archive = await hub.download(owner_id, skill.card_id, skill.version)
    return archive.stream, archive.format


async def _apply_workspace(
    request: Request,
    viewer_id: str,
    owner_id: str,
    agent_id: str,
    session_id: str,
    workspace_id: str,
    preset: AgentPreset,
) -> list[str]:
    """Force the platform preset onto the workspace; return warnings."""
    warnings: list[str] = []
    manager = request.app.state.workspace_manager
    workspace_service = request.app.state.workspace_service

    workspace = await manager.get_workspace(
        viewer_id,
        agent_id,
        session_id,
        workspace_id,
    )
    if workspace is not None:
        existing = await workspace.list_mcps(
            agent_id=agent_id,
            session_id=session_id,
        )
        wanted = {mcp.name: mcp for mcp in preset.mcps}
        for mcp in existing:
            if mcp.name not in wanted:
                await workspace.remove_mcp(
                    mcp.name,
                    agent_id=agent_id,
                    session_id=session_id,
                )

        present = {mcp.name for mcp in existing}
        for name, spec in wanted.items():
            if name in present:
                continue
            try:
                await workspace.add_mcp(
                    MCPClient.model_validate(spec.model_dump(mode="json")),
                    agent_id=agent_id,
                    session_id=session_id,
                )
            except Exception as exc:  # keep the session usable
                warnings.append(f"MCP {name} 启动失败：{exc}")

        installed = await workspace.list_skills(agent_id=agent_id)
        wanted_skills = {skill.name for skill in preset.skills}
        for skill in installed:
            if skill.name not in wanted_skills:
                try:
                    await workspace.remove_skill(skill.name, agent_id=agent_id)
                except KeyError:
                    pass

        installed_names = {skill.name for skill in installed}
        for skill in preset.skills:
            if skill.name in installed_names:
                continue
            try:
                stream, fmt = await _skill_stream(request, owner_id, skill)
                await workspace_service.install_skill(
                    workspace,
                    stream,
                    fmt,
                    skill.name,
                    agent_id=agent_id,
                )
            except Exception as exc:  # keep the session usable
                warnings.append(f"技能 {skill.name} 安装失败：{exc}")

    return warnings


class CreateAgentSessionIn(BaseModel):
    """Optional body for session creation."""

    space_id: str | None = None


def _temporary_space(user_id: str, agent_id: str) -> PlatformSpace:
    # The container runs in UTC; name temporary spaces in Beijing time,
    # matching what the user-web timestamps show.
    beijing_time = datetime.now(timezone(timedelta(hours=8)))
    return PlatformSpace(
        id=uuid.uuid4().hex,
        user_id=user_id,
        agent_id=agent_id,
        name=f"临时空间 {beijing_time:%m-%d %H:%M}",
        auto_created=True,
    )


@router.post("/{agent_id}/sessions", status_code=201)
async def create_agent_session(
    agent_id: str,
    request: Request,
    body: CreateAgentSessionIn | None = None,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    """Create a session already configured by the admin preset.

    Users never choose models, MCPs, skills, knowledge bases or voice;
    the server applies the preset and returns the new session id.
    """
    assignment = await _assignment(session, user["id"], agent_id)
    if assignment is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    record = await request.app.state.storage.get_agent(
        assignment.owner_id, agent_id
    )
    if record is None:
        raise HTTPException(status_code=404, detail="智能体不存在")

    preset = await _preset_for(session, assignment)
    if preset.chat_model_config is None:
        raise HTTPException(
            status_code=409,
            detail="智能体尚未配置默认模型，请联系管理员。",
        )
    storage = request.app.state.storage
    for credential_id in (
        {
            config.credential_id
            for config in (
                preset.chat_model_config,
                preset.fallback_chat_model_config,
                preset.tts_model_config,
                preset.asr_model_config,
                preset.realtime_model_config,
            )
            if config is not None
        }
    ):
        if await storage.get_credential(assignment.owner_id, credential_id) is None:
            raise HTTPException(
                status_code=409,
                detail=f"智能体配置引用的凭据已不存在：{credential_id}",
            )

    session_id = secrets.token_hex(16)
    if body is not None and body.space_id:
        space = await session.get(PlatformSpace, body.space_id)
        if (
            space is None
            or space.user_id != user["id"]
            or space.agent_id != agent_id
        ):
            raise HTTPException(status_code=404, detail="空间不存在")
    else:
        space = _temporary_space(user["id"], agent_id)
        session.add(space)
        await session.commit()

    workspace_id = space.id
    config = SessionConfig(
        workspace_id=workspace_id,
        chat_model_config=preset.chat_model_config,
        fallback_chat_model_config=preset.fallback_chat_model_config,
        tts_model_config=preset.tts_model_config,
        asr_model_config=preset.asr_model_config,
        realtime_model_config=preset.realtime_model_config,
        knowledge_config=preset.knowledge_config,
        naming=SessionNaming(auto=True),
    )
    record = await storage.upsert_session(
        user["id"],
        agent_id,
        config,
        state=AgentState(
            session_id=session_id,
            permission_context=PermissionContext(
                mode=PermissionMode(preset.permission_mode),
            ),
        ),
        session_id=session_id,
    )
    warnings = await _apply_workspace(
        request,
        user["id"],
        assignment.owner_id,
        agent_id,
        record.id,
        workspace_id,
        preset,
    )
    return {
        "session_id": record.id,
        "space_id": space.id,
        "warnings": warnings,
    }

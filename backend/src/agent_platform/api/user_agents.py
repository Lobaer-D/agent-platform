import logging
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from agentscope.app.storage import SessionConfig, SessionNaming
from agentscope.permission import PermissionContext, PermissionMode
from agentscope.state import AgentState

from ..security.audit import write_audit
from ..security.auth import get_current_user
from ..db.engine import get_session
from ..db.models import AgentAssignment, AgentSettings, PlatformSpace
from ..agents.presets import AgentPreset, load_preset
from ..workspace.manager import session_workspace_id

router = APIRouter(prefix="/api/agents", tags=["agents"])
logger = logging.getLogger(__name__)

#: The platform's UI renders times in Beijing time. Sessions run on a UTC
#: server, so the placeholder title is built in the same zone users see.
DISPLAY_TIMEZONE = timezone(timedelta(hours=8))


def _default_session_name() -> str:
    return datetime.now(DISPLAY_TIMEZONE).strftime("%Y-%m-%d %H:%M:%S")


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


class CreateAgentSessionIn(BaseModel):
    """Optional body for session creation."""

    space_id: str | None = None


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
    space_id: str | None = None
    if body is not None and body.space_id:
        space = await session.get(PlatformSpace, body.space_id)
        if (
            space is None
            or space.user_id != user["id"]
            or space.agent_id != agent_id
        ):
            raise HTTPException(status_code=404, detail="空间不存在")
        space_id = space.id
    # 临时会话不建空间记录。默认每个会话在 ``_default`` 下拥有独立
    # 工作区；开启 ``SANDBOX_ISOLATION=per_user`` 后改为共用一个
    # ``_shared`` 工作区（沙箱），会话私有文件仍在 ``sessions/<id>``。
    workspace_id = session_workspace_id(
        request.app.state.settings,
        session_id=session_id,
        space_id=space_id,
    )
    config = SessionConfig(
        workspace_id=workspace_id,
        name=_default_session_name(),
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
    try:
        await write_audit(
            request.app.state.platform_session_factory,
            user_id=user["id"],
            username=user["username"],
            action="session.create",
            resource_type="session",
            resource_id=session_id,
            session_id=session_id,
            detail={"agent_id": agent_id},
            ip=request.client.host if request.client else None,
        )
    except Exception:
        logger.exception("failed to write session audit")
    # The workspace (and, in sandbox mode, the sandbox) is provisioned
    # lazily on first use. Preparing it here would block the response
    # for seconds; the preset is applied by WorkspacePreparer instead.
    # In per-user mode the shared sandbox is warmed in the background
    # so the first chat does not pay the full create/resume cost.
    schedule_prewarm = getattr(
        request.app.state.workspace_manager,
        "schedule_prewarm",
        None,
    )
    if schedule_prewarm is not None:
        schedule_prewarm(
            user_id=user["id"],
            agent_id=agent_id,
            session_id=session_id,
            workspace_id=workspace_id,
        )
    return {
        "session_id": record.id,
        "space_id": space_id,
        "warnings": [],
    }

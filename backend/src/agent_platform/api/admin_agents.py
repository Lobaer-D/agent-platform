import shutil
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from agentscope.app._service import MCPRenderError, render_mcp
from agentscope.mcp import MCPClient
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.auth import require_admin
from ..db.engine import get_session
from ..db.models import (
    AgentAssignment,
    AgentSettings,
    MarketMCP,
    MarketSkill,
    User,
)
from ..agents.presets import (
    AgentPreset,
    PresetSkill,
    archive_format,
    load_preset,
    validate_preset,
    validate_skill_archive,
)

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


class HubSkillIn(BaseModel):
    hub_id: str
    card_id: str
    name: str
    version: str | None = None


class HubMCPIn(BaseModel):
    hub_id: str
    card_id: str
    name: str | None = None
    values: dict = {}


class BindMarketIn(BaseModel):
    market_id: str
    name: str | None = None


def _agent_out(record, settings: AgentSettings | None, assigned: int) -> dict:
    preset = load_preset(settings)
    return {
        "owner_id": record.user_id,
        "agent_id": record.id,
        "name": record.data.name,
        "system_prompt": record.data.system_prompt,
        "chat_model_config": (
            settings.chat_model_config if settings else None
        ),
        "assigned_users": assigned,
        "mcp_count": len(preset.mcps),
        "skill_count": len(preset.skills),
        "knowledge_base_count": (
            len(preset.knowledge_config.knowledge_base_ids)
            if preset.knowledge_config
            else 0
        ),
    }


async def _ensure_owner_agent(
    request: Request,
    session: AsyncSession,
    owner_id: str,
    agent_id: str,
) -> None:
    owner = await session.get(User, owner_id)
    if owner is None or owner.role != "admin":
        raise HTTPException(status_code=400, detail="属主必须是管理员")
    if await request.app.state.storage.get_agent(owner_id, agent_id) is None:
        raise HTTPException(status_code=404, detail="智能体不存在")


async def _settings_row(
    session: AsyncSession,
    owner_id: str,
    agent_id: str,
) -> AgentSettings | None:
    return await session.get(AgentSettings, (owner_id, agent_id))


def _skill_store(request: Request) -> Path:
    settings = request.app.state.settings
    directory = Path(settings.data_dir) / "preset-skills"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _relative_archive(request: Request, path: Path) -> str:
    base = Path(request.app.state.settings.data_dir).resolve()
    return path.resolve().relative_to(base).as_posix()


def _write_archive(request: Request, fmt: str) -> Path:
    suffix = {"zip": ".zip", "tar": ".tar", "tar.gz": ".tar.gz"}[fmt]
    return _skill_store(request) / f"{uuid.uuid4().hex}{suffix}"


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


@router.get("/agents/{agent_id}/preset")
async def get_agent_preset(
    agent_id: str,
    owner_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    row = await _settings_row(session, owner_id, agent_id)
    return {
        "owner_id": owner_id,
        "agent_id": agent_id,
        "preset": load_preset(row).model_dump(mode="json"),
    }


def _carry_forward_market_refs(body: AgentPreset, existing: AgentPreset) -> None:
    """Keep market refs the config drawer does not send back.

    The admin UI saves presets with ``mcps`` and ``skills`` only, so a
    blind overwrite would drop bindings whose local name was overridden.
    """
    mcp_names = {mcp.name for mcp in body.mcps}
    carried = {
        name: market_id
        for name, market_id in existing.mcp_market_refs.items()
        if name in mcp_names
    }
    # Explicit refs from the request win over the carried-over ones.
    carried.update(body.mcp_market_refs)
    body.mcp_market_refs = carried

    existing_skills = {skill.name: skill for skill in existing.skills}
    for skill in body.skills:
        if skill.market_id:
            continue
        previous = existing_skills.get(skill.name)
        if previous is not None:
            skill.market_id = previous.market_id


@router.put("/agents/{agent_id}/preset")
async def set_agent_preset(
    agent_id: str,
    owner_id: str,
    body: AgentPreset,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    try:
        await validate_preset(body, owner_id, request.app.state.storage)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config=(
                body.chat_model_config.model_dump()
                if body.chat_model_config
                else {}
            ),
            config=body.model_dump(mode="json"),
        )
        session.add(row)
    else:
        _carry_forward_market_refs(body, load_preset(row))
        row.config = body.model_dump(mode="json")
        if body.chat_model_config is not None:
            row.chat_model_config = body.chat_model_config.model_dump()
    await session.commit()
    return {
        "owner_id": owner_id,
        "agent_id": agent_id,
        "preset": body.model_dump(mode="json"),
    }


async def _row_for_preset(
    request: Request,
    session: AsyncSession,
    owner_id: str,
    agent_id: str,
) -> AgentSettings:
    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config={},
            config={},
        )
        session.add(row)
    return row


@router.post("/agents/{agent_id}/mcps")
async def add_agent_mcp(
    agent_id: str,
    owner_id: str,
    body: MCPClient,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    row = await _row_for_preset(request, session, owner_id, agent_id)
    preset = load_preset(row)
    if any(mcp.name == body.name for mcp in preset.mcps):
        raise HTTPException(status_code=409, detail="MCP 名称已存在")
    preset.mcps.append(body)
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"mcp": body.model_dump(mode="json")}


@router.post("/agents/{agent_id}/mcps/from-hub")
async def add_agent_mcp_from_hub(
    agent_id: str,
    owner_id: str,
    body: HubMCPIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    hub = request.app.state.mcp_hubs.get(body.hub_id)
    if hub is None:
        raise HTTPException(status_code=400, detail="MCP 源不存在")
    try:
        card = await hub.get_mcp(owner_id, body.card_id)
        client = render_mcp(card, body.values, body.name)
    except MCPRenderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # hub/network failures
        raise HTTPException(
            status_code=400,
            detail=f"获取 MCP 失败：{exc or type(exc).__name__}",
        ) from exc

    row = await _row_for_preset(request, session, owner_id, agent_id)
    preset = load_preset(row)
    if any(mcp.name == client.name for mcp in preset.mcps):
        raise HTTPException(status_code=409, detail="MCP 名称已存在")
    preset.mcps.append(client)
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"mcp": client.model_dump(mode="json")}


@router.post("/agents/{agent_id}/mcps/from-market")
async def add_agent_mcp_from_market(
    agent_id: str,
    owner_id: str,
    body: BindMarketIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    market = await session.get(MarketMCP, body.market_id)
    if market is None:
        raise HTTPException(status_code=404, detail="市场中的 MCP 不存在")

    name = (body.name or market.name).strip()
    try:
        client = MCPClient.model_validate({**market.config, "name": name})
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=f"市场 MCP 配置无效：{exc}",
        ) from exc

    row = await _row_for_preset(request, session, owner_id, agent_id)
    preset = load_preset(row)
    if any(mcp.name == name for mcp in preset.mcps):
        raise HTTPException(status_code=409, detail=f"MCP 名称已存在：{name}")
    preset.mcps.append(client)
    preset.mcp_market_refs[name] = market.id
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"mcp": client.model_dump(mode="json")}


@router.delete("/agents/{agent_id}/mcps/{mcp_name}")
async def remove_agent_mcp(
    agent_id: str,
    owner_id: str,
    mcp_name: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    preset = load_preset(row)
    remaining = [mcp for mcp in preset.mcps if mcp.name != mcp_name]
    if len(remaining) == len(preset.mcps):
        raise HTTPException(status_code=404, detail="MCP 不存在")
    preset.mcps = remaining
    preset.mcp_market_refs.pop(mcp_name, None)
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"removed": mcp_name}


@router.put("/agents/{agent_id}/model")
async def set_agent_model(
    agent_id: str,
    owner_id: str,
    body: ChatModelConfigIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    if (
        await request.app.state.storage.get_credential(
            owner_id, body.credential_id
        )
        is None
    ):
        raise HTTPException(status_code=400, detail="凭据不存在")

    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config=body.model_dump(),
            config={},
        )
        session.add(row)
    row.chat_model_config = body.model_dump()
    preset_config = dict(row.config or {})
    preset_config["chat_model_config"] = body.model_dump()
    row.config = preset_config
    await session.commit()
    return {
        "owner_id": owner_id,
        "agent_id": agent_id,
        "chat_model_config": body.model_dump(),
    }


@router.post("/agents/{agent_id}/skills/upload")
async def upload_agent_skill(
    agent_id: str,
    owner_id: str,
    request: Request,
    name: str = Form(...),
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    try:
        fmt = archive_format(file.filename or "")
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    target = _write_archive(request, fmt)
    target.write_bytes(await file.read())
    try:
        validate_skill_archive(target, fmt)
    except ValueError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config={},
            config={},
        )
        session.add(row)
    preset = load_preset(row)
    skill = PresetSkill(
        name=name,
        source="upload",
        archive_path=_relative_archive(request, target),
        fmt=fmt,
    )
    preset.skills.append(skill)
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"skill": skill.model_dump(mode="json")}


@router.post("/agents/{agent_id}/skills/from-hub")
async def add_agent_skill_from_hub(
    agent_id: str,
    owner_id: str,
    body: HubSkillIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    hub = request.app.state.skill_hubs.get(body.hub_id)
    if hub is None:
        raise HTTPException(status_code=400, detail="技能源不存在")

    try:
        archive = await hub.download(
            owner_id,
            body.card_id,
            body.version,
        )
    except Exception as exc:  # hub errors surface as a 400 to the console
        raise HTTPException(
            status_code=400,
            detail=f"下载技能失败：{exc or type(exc).__name__}",
        ) from exc

    target = _write_archive(request, archive.format)
    with target.open("wb") as handle:
        async for chunk in archive.stream:
            handle.write(chunk)
    try:
        validate_skill_archive(target, archive.format)
    except ValueError as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        row = AgentSettings(
            owner_id=owner_id,
            agent_id=agent_id,
            chat_model_config={},
            config={},
        )
        session.add(row)
    preset = load_preset(row)
    skill = PresetSkill(
        name=body.name,
        source="hub",
        hub_id=body.hub_id,
        card_id=body.card_id,
        version=body.version,
        archive_path=_relative_archive(request, target),
        fmt=archive.format,
    )
    preset.skills.append(skill)
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"skill": skill.model_dump(mode="json")}


@router.post("/agents/{agent_id}/skills/from-market")
async def add_agent_skill_from_market(
    agent_id: str,
    owner_id: str,
    body: BindMarketIn,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    market = await session.get(MarketSkill, body.market_id)
    if market is None:
        raise HTTPException(status_code=404, detail="市场中的技能不存在")

    name = (body.name or market.name).strip()
    source_path = (
        Path(request.app.state.settings.data_dir) / market.archive_path
    )
    if not source_path.is_file():
        raise HTTPException(
            status_code=400,
            detail="市场技能文件已丢失，请重新上传或安装",
        )

    row = await _row_for_preset(request, session, owner_id, agent_id)
    preset = load_preset(row)
    if any(skill.name == name for skill in preset.skills):
        raise HTTPException(status_code=409, detail=f"技能名称已存在：{name}")

    # Copy rather than reference: deleting the market entry must not
    # break agents that already bound it.
    target = _write_archive(request, market.fmt)
    shutil.copy2(source_path, target)
    skill = PresetSkill(
        name=name,
        source="market",
        hub_id=market.hub_id,
        card_id=market.card_id,
        version=market.version,
        market_id=market.id,
        archive_path=_relative_archive(request, target),
        fmt=market.fmt,
    )
    preset.skills.append(skill)
    row.config = preset.model_dump(mode="json")
    await session.commit()
    return {"skill": skill.model_dump(mode="json")}


@router.delete("/agents/{agent_id}/skills")
async def remove_agent_skill(
    agent_id: str,
    owner_id: str,
    name: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _ensure_owner_agent(request, session, owner_id, agent_id)
    row = await _settings_row(session, owner_id, agent_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    preset = load_preset(row)
    removed = [skill for skill in preset.skills if skill.name == name]
    if not removed:
        raise HTTPException(status_code=404, detail="技能不存在")
    preset.skills = [skill for skill in preset.skills if skill.name != name]
    row.config = preset.model_dump(mode="json")
    await session.commit()

    for skill in removed:
        if skill.archive_path:
            path = Path(request.app.state.settings.data_dir) / skill.archive_path
            path.unlink(missing_ok=True)
    return {"removed": name}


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

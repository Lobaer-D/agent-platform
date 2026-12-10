"""Admin MCP and skill market.

Market entries are installed once (manually, by upload, or from a hub)
and stored independently of any agent. Agents later bind entries from
the market, so configuring a new agent never repeats the download or
upload step.
"""

import asyncio
import json
import os
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Request,
    UploadFile,
)
from agentscope.app._service import MCPRenderError, render_mcp
from agentscope.mcp import MCPClient
from agentscope.message import ToolResultState
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.audit import record_audit
from ..security.auth import get_current_user, require_admin
from ..db.engine import get_session
from ..db.models import AgentSettings, MarketMCP, MarketSkill
from ..agents.presets import (
    AgentPreset,
    archive_format,
    load_preset,
    validate_skill_archive,
)
from ..workspace.preparation import extract_archive

router = APIRouter(
    prefix="/api/admin/market",
    tags=["admin-market"],
    dependencies=[Depends(require_admin)],
)


class MarketMCPIn(BaseModel):
    name: str | None = None
    description: str = ""
    config: MCPClient


class MarketMCPFromHubIn(BaseModel):
    hub_id: str
    card_id: str
    name: str | None = None
    description: str = ""
    values: dict = {}


class MarketSkillFromHubIn(BaseModel):
    hub_id: str
    card_id: str
    name: str | None = None
    description: str = ""
    version: str | None = None


class MarketMCPUpdate(BaseModel):
    name: str | None = None
    description: str | None = None
    config: MCPClient | None = None


class MarketSkillUpdate(BaseModel):
    name: str | None = None
    description: str | None = None


class ToolCallIn(BaseModel):
    arguments: dict = {}


def _mcp_out(row: MarketMCP) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "config": row.config,
        "source": row.source,
        "hub_id": row.hub_id,
        "card_id": row.card_id,
        "version": row.version,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def _skill_out(row: MarketSkill) -> dict:
    return {
        "id": row.id,
        "name": row.name,
        "description": row.description,
        "fmt": row.fmt,
        "source": row.source,
        "hub_id": row.hub_id,
        "card_id": row.card_id,
        "version": row.version,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


async def _name_taken(
    session: AsyncSession,
    model,
    name: str,
) -> bool:
    return (
        await session.scalar(select(model.id).where(model.name == name))
    ) is not None


def _skill_store(request: Request) -> Path:
    directory = Path(request.app.state.settings.data_dir) / "market-skills"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _relative_archive(request: Request, path: Path) -> str:
    base = Path(request.app.state.settings.data_dir).resolve()
    return path.resolve().relative_to(base).as_posix()


def _write_archive(request: Request, fmt: str) -> Path:
    suffix = {"zip": ".zip", "tar": ".tar", "tar.gz": ".tar.gz"}[fmt]
    return _skill_store(request) / f"{uuid.uuid4().hex}{suffix}"


def _skill_detail(request: Request, row: MarketSkill) -> dict:
    path = Path(request.app.state.settings.data_dir) / row.archive_path
    return {
        **_skill_out(row),
        "archive_size": path.stat().st_size if path.is_file() else 0,
    }


def _preview_root(request: Request, row: MarketSkill) -> Path:
    settings = request.app.state.settings
    archive = Path(settings.data_dir) / row.archive_path
    if not archive.is_file():
        raise HTTPException(
            status_code=400,
            detail="市场技能文件已丢失，请重新上传或安装",
        )
    root = Path(settings.data_dir) / "market-skill-preview" / row.id
    marker = root / ".stamp"
    stamp = str(archive.stat().st_mtime_ns)
    if not marker.is_file() or marker.read_text(encoding="utf-8") != stamp:
        shutil.rmtree(root, ignore_errors=True)
        root.mkdir(parents=True, exist_ok=True)
        extract_archive(
            str(archive),
            row.fmt,
            str(root),
            max_bytes=100 * 1024 * 1024,
            max_files=2000,
        )
        marker.write_text(stamp, encoding="utf-8")
    return root


def _preset_skill_store(request: Request) -> Path:
    directory = Path(request.app.state.settings.data_dir) / "preset-skills"
    directory.mkdir(parents=True, exist_ok=True)
    return directory


def _write_preset_archive(request: Request, fmt: str) -> Path:
    suffix = {"zip": ".zip", "tar": ".tar", "tar.gz": ".tar.gz"}[fmt]
    return _preset_skill_store(request) / f"{uuid.uuid4().hex}{suffix}"


_TOOL_CACHE: dict[tuple[str, str], tuple[float, list[dict]]] = {}
_TOOL_CACHE_TTL = 60.0


def _mcp_matches(preset: AgentPreset, market: MarketMCP) -> list:
    result = []
    for mcp in preset.mcps:
        ref = preset.mcp_market_refs.get(mcp.name, "")
        if ref == market.id or (not ref and mcp.name == market.name):
            result.append(mcp)
    return result


def _skill_matches(preset: AgentPreset, market: MarketSkill) -> list:
    result = []
    for skill in preset.skills:
        if skill.market_id == market.id or (
            not skill.market_id
            and skill.source != "upload"
            and skill.name == market.name
        ):
            result.append(skill)
    return result


async def _bound_agents(session: AsyncSession, kind: str, market) -> int:
    rows = (await session.execute(select(AgentSettings))).scalars().all()
    count = 0
    for row in rows:
        preset = load_preset(row)
        matched = (
            _mcp_matches(preset, market)
            if kind == "mcp"
            else _skill_matches(preset, market)
        )
        if matched:
            count += 1
    return count


@asynccontextmanager
async def _mcp_session(config: dict):
    """Open a request-scoped MCP connection. Tests monkeypatch this."""
    client = MCPClient.model_validate(config)
    try:
        await asyncio.wait_for(client.connect(), timeout=30)
        yield client
    finally:
        try:
            await client.close(ignore_errors=True)
        except Exception:
            pass


def _serialize_block(block) -> dict:
    if hasattr(block, "model_dump"):
        try:
            return block.model_dump(mode="json")
        except Exception:
            pass
    return {"type": "text", "text": str(block)}


def _tool_out(tool) -> dict:
    annotations = getattr(tool, "annotations", None)
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": tool.input_schema or {},
        "read_only": bool(
            getattr(annotations, "read_only_hint", False)
        ),
        "enabled": True,
    }


def _content_text(content: list[dict]) -> str:
    return "\n".join(
        str(block.get("text", ""))
        for block in content
        if block.get("type") == "text"
    ).strip()


# ----------------------------------------------------------------------
# MCP market
# ----------------------------------------------------------------------
@router.get("/mcps")
async def list_market_mcps(
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        await session.execute(
            select(MarketMCP).order_by(MarketMCP.created_at.desc())
        )
    ).scalars().all()
    return {"items": [_mcp_out(row) for row in rows], "total": len(rows)}


@router.post("/mcps", status_code=201)
async def add_market_mcp(
    body: MarketMCPIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    config = body.config
    name = (body.name or config.name or "").strip()
    if not name:
        raise HTTPException(status_code=400, detail="MCP 名称不能为空")
    if await _name_taken(session, MarketMCP, name):
        raise HTTPException(status_code=409, detail=f"MCP 名称已存在：{name}")

    config = config.model_copy(update={"name": name})
    row = MarketMCP(
        id=uuid.uuid4().hex,
        name=name,
        description=body.description,
        config=config.model_dump(mode="json"),
        source="manual",
        created_by=user["id"],
    )
    session.add(row)
    await session.commit()
    return {"mcp": _mcp_out(row)}


@router.post("/mcps/from-hub", status_code=201)
async def add_market_mcp_from_hub(
    body: MarketMCPFromHubIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    hub = request.app.state.mcp_hubs.get(body.hub_id)
    if hub is None:
        raise HTTPException(status_code=400, detail="MCP 源不存在")

    try:
        card = await hub.get_mcp(user["id"], body.card_id)
        client = render_mcp(card, body.values, body.name)
    except MCPRenderError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:  # hub/network failures
        raise HTTPException(
            status_code=400,
            detail=f"获取 MCP 失败：{exc or type(exc).__name__}",
        ) from exc

    name = client.name.strip()
    if await _name_taken(session, MarketMCP, name):
        raise HTTPException(status_code=409, detail=f"MCP 名称已存在：{name}")

    row = MarketMCP(
        id=uuid.uuid4().hex,
        name=name,
        description=body.description or card.description,
        config=client.model_dump(mode="json"),
        source="hub",
        hub_id=body.hub_id,
        card_id=body.card_id,
        created_by=user["id"],
    )
    session.add(row)
    await session.commit()
    return {"mcp": _mcp_out(row)}


@router.delete("/mcps/{market_id}")
async def remove_market_mcp(
    market_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    await session.delete(row)
    await session.commit()
    return {"removed": market_id}


@router.get("/mcps/{market_id}")
async def get_market_mcp(
    market_id: str,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    return {
        "mcp": _mcp_out(row),
        "bound_agents": await _bound_agents(session, "mcp", row),
    }


@router.put("/mcps/{market_id}")
async def update_market_mcp(
    market_id: str,
    body: MarketMCPUpdate,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    name = (body.name if body.name is not None else row.name).strip()
    if not name:
        raise HTTPException(status_code=400, detail="MCP 名称不能为空")
    taken = await session.scalar(
        select(MarketMCP.id).where(
            MarketMCP.name == name, MarketMCP.id != row.id
        )
    )
    if taken is not None:
        raise HTTPException(status_code=409, detail=f"MCP 名称已存在：{name}")
    config = body.config or MCPClient.model_validate(row.config)
    try:
        config = MCPClient.model_validate(
            {**config.model_dump(), "name": name}
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    row.name = name
    if body.description is not None:
        row.description = body.description
    row.config = config.model_dump(mode="json")
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.mcp.update",
        resource_type="market_mcp",
        resource_id=row.id,
        detail={"name": name},
    )
    await session.commit()
    return {
        "mcp": _mcp_out(row),
        "bound_agents": await _bound_agents(session, "mcp", row),
    }


@router.get("/mcps/{market_id}/tools")
async def list_market_mcp_tools(
    market_id: str,
    refresh: bool = False,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    key = (
        row.id,
        row.updated_at.isoformat() if row.updated_at else "",
    )
    now = time.monotonic()
    cached = _TOOL_CACHE.get(key)
    if cached and not refresh and now - cached[0] < _TOOL_CACHE_TTL:
        return {"tools": cached[1], "error": None, "cached": True}
    try:
        async with _mcp_session(row.config) as client:
            raw = await asyncio.wait_for(
                client.list_raw_tools(), timeout=30
            )
        tools = [_tool_out(tool) for tool in raw]
        _TOOL_CACHE[key] = (now, tools)
        return {"tools": tools, "error": None, "cached": False}
    except Exception as exc:
        return {
            "tools": [],
            "error": f"{type(exc).__name__}: {exc}",
            "cached": False,
        }


@router.post("/mcps/{market_id}/tools/{tool_name}/call")
async def call_market_mcp_tool(
    market_id: str,
    tool_name: str,
    body: ToolCallIn,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    if not isinstance(body.arguments, dict):
        raise HTTPException(status_code=400, detail="参数必须是 JSON 对象")
    started = time.monotonic()
    try:
        async with _mcp_session(row.config) as client:
            tool = await client.get_tool(tool_name)
            chunk = await asyncio.wait_for(
                tool(**body.arguments),
                timeout=client.execution_timeout or 60,
            )
        content = [_serialize_block(block) for block in chunk.content]
        ok = chunk.state != ToolResultState.ERROR
        payload = {
            "ok": ok,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "content": content,
            "error": None if ok else (_content_text(content) or "工具返回错误"),
            "truncated": False,
        }
        encoded = json.dumps(payload, ensure_ascii=False)
        if len(encoded.encode("utf-8")) > 256 * 1024:
            payload["content"] = [
                {"type": "text", "text": encoded[: 256 * 1024]}
            ]
            payload["truncated"] = True
        return payload
    except Exception as exc:
        return {
            "ok": False,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "content": [],
            "error": f"{type(exc).__name__}: {exc}",
            "truncated": False,
        }


@router.post("/mcps/{market_id}/sync")
async def sync_market_mcp(
    market_id: str,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketMCP, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="MCP 不存在")
    rows = (await session.execute(select(AgentSettings))).scalars().all()
    agents = 0
    updated = 0
    for settings_row in rows:
        preset = load_preset(settings_row)
        matched = _mcp_matches(preset, row)
        if not matched:
            continue
        names = {mcp.name for mcp in matched}
        preset.mcps = [
            MCPClient.model_validate({**row.config, "name": mcp.name})
            if mcp.name in names
            else mcp
            for mcp in preset.mcps
        ]
        for name in names:
            preset.mcp_market_refs[name] = row.id
        settings_row.config = preset.model_dump(mode="json")
        agents += 1
        updated += len(names)
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.mcp.sync",
        resource_type="market_mcp",
        resource_id=row.id,
        detail={"updated_agents": agents, "updated_mcps": updated},
    )
    await session.commit()
    return {"updated_agents": agents, "updated_mcps": updated}


# ----------------------------------------------------------------------
# Skill market
# ----------------------------------------------------------------------
@router.get("/skills")
async def list_market_skills(
    session: AsyncSession = Depends(get_session),
) -> dict:
    rows = (
        await session.execute(
            select(MarketSkill).order_by(MarketSkill.created_at.desc())
        )
    ).scalars().all()
    return {"items": [_skill_out(row) for row in rows], "total": len(rows)}


@router.post("/skills/upload", status_code=201)
async def upload_market_skill(
    request: Request,
    name: str = Form(...),
    description: str = Form(""),
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    name = name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="技能名称不能为空")
    if await _name_taken(session, MarketSkill, name):
        raise HTTPException(status_code=409, detail=f"技能名称已存在：{name}")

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

    row = MarketSkill(
        id=uuid.uuid4().hex,
        name=name,
        description=description,
        archive_path=_relative_archive(request, target),
        fmt=fmt,
        source="upload",
        created_by=user["id"],
    )
    session.add(row)
    await session.commit()
    return {"skill": _skill_out(row)}


@router.post("/skills/from-hub", status_code=201)
async def add_market_skill_from_hub(
    body: MarketSkillFromHubIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    hub = request.app.state.skill_hubs.get(body.hub_id)
    if hub is None:
        raise HTTPException(status_code=400, detail="技能源不存在")

    name = (body.name or body.card_id).strip()
    if await _name_taken(session, MarketSkill, name):
        raise HTTPException(status_code=409, detail=f"技能名称已存在：{name}")

    try:
        archive = await hub.download(user["id"], body.card_id, body.version)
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

    row = MarketSkill(
        id=uuid.uuid4().hex,
        name=name,
        description=body.description,
        archive_path=_relative_archive(request, target),
        fmt=archive.format,
        source="hub",
        hub_id=body.hub_id,
        card_id=body.card_id,
        version=body.version,
        created_by=user["id"],
    )
    session.add(row)
    await session.commit()
    return {"skill": _skill_out(row)}


@router.delete("/skills/{market_id}")
async def remove_market_skill(
    market_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    await session.delete(row)
    await session.commit()
    if row.archive_path:
        path = Path(request.app.state.settings.data_dir) / row.archive_path
        path.unlink(missing_ok=True)
    return {"removed": market_id}


@router.get("/skills/{market_id}")
async def get_market_skill(
    market_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    return {
        "skill": _skill_detail(request, row),
        "bound_agents": await _bound_agents(session, "skill", row),
    }


@router.put("/skills/{market_id}")
async def update_market_skill(
    market_id: str,
    body: MarketSkillUpdate,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    name = (body.name if body.name is not None else row.name).strip()
    if not name:
        raise HTTPException(status_code=400, detail="技能名称不能为空")
    taken = await session.scalar(
        select(MarketSkill.id).where(
            MarketSkill.name == name, MarketSkill.id != row.id
        )
    )
    if taken is not None:
        raise HTTPException(
            status_code=409, detail=f"技能名称已存在：{name}"
        )
    row.name = name
    if body.description is not None:
        row.description = body.description
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.skill.update",
        resource_type="market_skill",
        resource_id=row.id,
        detail={"name": name},
    )
    await session.commit()
    return {
        "skill": _skill_detail(request, row),
        "bound_agents": await _bound_agents(session, "skill", row),
    }


@router.get("/skills/{market_id}/files")
async def list_market_skill_files(
    market_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    try:
        root = _preview_root(request, row)
    except HTTPException as exc:
        return {"files": [], "total_bytes": 0, "error": str(exc.detail)}
    except Exception as exc:
        return {"files": [], "total_bytes": 0, "error": str(exc)}
    files: list[dict] = []
    total = 0
    for current, _dirs, names in os.walk(root):
        relative_dir = os.path.relpath(current, root).replace("\\", "/")
        if relative_dir != ".":
            files.append(
                {"path": relative_dir, "size": 0, "is_dir": True}
            )
        for name in names:
            if name == ".stamp":
                continue
            path = Path(current) / name
            size = path.stat().st_size
            total += size
            files.append(
                {
                    "path": path.relative_to(root).as_posix(),
                    "size": size,
                    "is_dir": False,
                }
            )
    files.sort(key=lambda item: item["path"])
    return {"files": files, "total_bytes": total, "error": None}


@router.get("/skills/{market_id}/file")
async def read_market_skill_file(
    market_id: str,
    path: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    try:
        root = _preview_root(request, row).resolve()
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raw = root / path
    if raw.is_symlink():
        raise HTTPException(status_code=400, detail="非法文件路径")
    target = raw.resolve()
    if target != root and root not in target.parents:
        raise HTTPException(status_code=400, detail="非法文件路径")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="文件不存在")
    size = target.stat().st_size
    data = target.read_bytes()
    truncated = len(data) > 256 * 1024
    if truncated:
        data = data[: 256 * 1024]
    binary = b"\x00" in data
    text = ""
    if not binary:
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            if truncated:
                text = data.decode("utf-8", errors="replace")
            else:
                binary = True
    return {
        "path": path,
        "size": size,
        "truncated": truncated,
        "binary": binary,
        "content": text,
    }


@router.post("/skills/{market_id}/reupload")
async def reupload_market_skill(
    market_id: str,
    request: Request,
    file: UploadFile = File(...),
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    if row.source != "upload":
        raise HTTPException(
            status_code=400, detail="只有上传的技能支持重新上传"
        )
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

    old = (
        Path(request.app.state.settings.data_dir) / row.archive_path
        if row.archive_path
        else None
    )
    row.archive_path = _relative_archive(request, target)
    row.fmt = fmt
    shutil.rmtree(
        Path(request.app.state.settings.data_dir)
        / "market-skill-preview"
        / row.id,
        ignore_errors=True,
    )
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.skill.reupload",
        resource_type="market_skill",
        resource_id=row.id,
        detail={"fmt": fmt},
    )
    await session.commit()
    if old is not None:
        old.unlink(missing_ok=True)
    return {"skill": _skill_detail(request, row)}


@router.post("/skills/{market_id}/sync")
async def sync_market_skill(
    market_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    row = await session.get(MarketSkill, market_id)
    if row is None:
        raise HTTPException(status_code=404, detail="技能不存在")
    source = Path(request.app.state.settings.data_dir) / row.archive_path
    if not source.is_file():
        raise HTTPException(
            status_code=400, detail="市场技能文件已丢失，请重新上传或安装"
        )
    rows = (await session.execute(select(AgentSettings))).scalars().all()
    agents = 0
    updated = 0
    stale: list[Path] = []
    for settings_row in rows:
        preset = load_preset(settings_row)
        matched = _skill_matches(preset, row)
        if not matched:
            continue
        for skill in matched:
            target = _write_preset_archive(request, row.fmt)
            shutil.copy2(source, target)
            if skill.archive_path:
                stale.append(
                    Path(request.app.state.settings.data_dir)
                    / skill.archive_path
                )
            skill.archive_path = _relative_archive(request, target)
            skill.fmt = row.fmt
            skill.market_id = row.id
            skill.source = "market"
            updated += 1
        settings_row.config = preset.model_dump(mode="json")
        agents += 1
    await record_audit(
        session,
        user_id=user["id"],
        username=user["username"],
        action="market.skill.sync",
        resource_type="market_skill",
        resource_id=row.id,
        detail={"updated_agents": agents, "updated_skills": updated},
    )
    await session.commit()
    for path in stale:
        path.unlink(missing_ok=True)
    return {"updated_agents": agents, "updated_skills": updated}

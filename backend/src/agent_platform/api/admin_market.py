"""Admin MCP and skill market.

Market entries are installed once (manually, by upload, or from a hub)
and stored independently of any agent. Agents later bind entries from
the market, so configuring a new agent never repeats the download or
upload step.
"""

import uuid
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
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.auth import get_current_user, require_admin
from ..db.engine import get_session
from ..db.models import MarketMCP, MarketSkill
from ..agents.presets import archive_format, validate_skill_archive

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

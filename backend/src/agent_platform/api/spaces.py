"""用户侧的“空间”管理接口。"""

import logging
import uuid
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..security.audit import write_audit
from ..security.auth import get_current_user
from ..db.engine import get_session
from ..db.models import AgentAssignment, PlatformSpace, utcnow
from ..spaces.service import has_user_files, remove_space_dir, space_dir

router = APIRouter(prefix="/api/agents", tags=["spaces"])
logger = logging.getLogger(__name__)

# Prevent cleaning a temp space between its creation and its first session upsert.
AUTO_CLEANUP_GRACE = timedelta(minutes=10)


class SpaceIn(BaseModel):
    name: str = Field(default="", max_length=128)


class SpaceRenameIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)


async def _require_assignment(
    session: AsyncSession,
    user_id: str,
    agent_id: str,
) -> AgentAssignment:
    assignment = await session.scalar(
        select(AgentAssignment).where(
            AgentAssignment.user_id == user_id,
            AgentAssignment.agent_id == agent_id,
        )
    )
    if assignment is None:
        raise HTTPException(status_code=404, detail="智能体不存在")
    return assignment


async def _owned_space(
    session: AsyncSession,
    user_id: str,
    agent_id: str,
    space_id: str,
) -> PlatformSpace:
    space = await session.get(PlatformSpace, space_id)
    if (
        space is None
        or space.user_id != user_id
        or space.agent_id != agent_id
    ):
        raise HTTPException(status_code=404, detail="空间不存在")
    return space


def _space_out(space: PlatformSpace, count: int, last_active) -> dict:
    return {
        "id": space.id,
        "name": space.name,
        "auto_created": space.auto_created,
        "session_count": count,
        "last_active_at": last_active.isoformat(),
    }


def _session_stats(records) -> dict[str, tuple[int, object]]:
    stats: dict[str, tuple[int, object]] = {}
    for record in records:
        workspace_id = record.config.workspace_id
        if not workspace_id:
            continue
        count, last = stats.get(workspace_id, (0, record.updated_at))
        stats[workspace_id] = (count + 1, max(last, record.updated_at))
    return stats


@router.get("/{agent_id}/spaces")
async def list_spaces(
    agent_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_assignment(session, user["id"], agent_id)
    stats = _session_stats(
        await request.app.state.storage.list_sessions(user["id"], agent_id)
    )
    spaces = (
        await session.execute(
            select(PlatformSpace)
            .where(
                PlatformSpace.user_id == user["id"],
                PlatformSpace.agent_id == agent_id,
            )
            .order_by(PlatformSpace.updated_at.desc())
        )
    ).scalars().all()

    changed = False
    items: list[dict] = []
    for space in spaces:
        count, last = stats.get(space.id, (0, space.updated_at))
        if space.auto_created:
            # 历史遗留的自动空间不再展示（临时会话已改为默认目录下的
            # 独立会话工作区）；空置的仍然惰性清理。
            if (
                count == 0
                and utcnow() - space.created_at >= AUTO_CLEANUP_GRACE
                and not has_user_files(
                    request.app.state.settings, user["id"], space.id
                )
            ):
                await remove_space_dir(
                    request.app.state.workspace_manager,
                    request.app.state.settings,
                    user["id"],
                    space.id,
                )
                await session.delete(space)
                changed = True
            continue
        items.append(_space_out(space, count, last))
    if changed:
        await session.commit()
    return {"items": items}


@router.post("/{agent_id}/spaces", status_code=201)
async def create_space(
    agent_id: str,
    body: SpaceIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_assignment(session, user["id"], agent_id)
    space = PlatformSpace(
        id=uuid.uuid4().hex,
        user_id=user["id"],
        agent_id=agent_id,
        name=body.name.strip() or "新空间",
        auto_created=False,
    )
    session.add(space)
    await session.commit()
    try:
        await write_audit(
            request.app.state.platform_session_factory,
            user_id=user["id"],
            username=user["username"],
            action="space.create",
            resource_type="space",
            resource_id=space.id,
            detail={"agent_id": agent_id, "name": space.name},
            ip=request.client.host if request.client else None,
        )
    except Exception:
        logger.exception("failed to write space audit")
    # 空间是独立工作区；创建时就落好目录，首个会话不必再等待初始化。
    space_dir(
        request.app.state.settings,
        user["id"],
        space.id,
    ).mkdir(parents=True, exist_ok=True)
    return _space_out(space, 0, space.updated_at)


@router.patch("/{agent_id}/spaces/{space_id}")
async def rename_space(
    agent_id: str,
    space_id: str,
    body: SpaceRenameIn,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> dict:
    await _require_assignment(session, user["id"], agent_id)
    space = await _owned_space(session, user["id"], agent_id, space_id)
    name = body.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="空间名称不能为空。")
    space.name = name
    space.auto_created = False
    await session.commit()
    try:
        await write_audit(
            request.app.state.platform_session_factory,
            user_id=user["id"],
            username=user["username"],
            action="space.rename",
            resource_type="space",
            resource_id=space.id,
            detail={"agent_id": agent_id, "name": space.name},
            ip=request.client.host if request.client else None,
        )
    except Exception:
        logger.exception("failed to write space audit")
    stats = _session_stats(
        await request.app.state.storage.list_sessions(user["id"], agent_id)
    )
    count, last = stats.get(space.id, (0, space.updated_at))
    return _space_out(space, count, last)


@router.delete("/{agent_id}/spaces/{space_id}", status_code=204)
async def delete_space(
    agent_id: str,
    space_id: str,
    request: Request,
    user: dict = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
) -> None:
    await _require_assignment(session, user["id"], agent_id)
    space = await _owned_space(session, user["id"], agent_id, space_id)
    stats = _session_stats(
        await request.app.state.storage.list_sessions(user["id"], agent_id)
    )
    if stats.get(space.id, (0, None))[0] > 0:
        raise HTTPException(
            status_code=409,
            detail="空间下还有会话，请先删除会话。",
        )
    if has_user_files(request.app.state.settings, user["id"], space.id):
        raise HTTPException(
            status_code=409,
            detail="空间下还有文件，请先清理文件。",
        )
    await remove_space_dir(
        request.app.state.workspace_manager,
        request.app.state.settings,
        user["id"],
        space.id,
    )
    deleted_id = space.id
    deleted_name = space.name
    await session.delete(space)
    await session.commit()
    try:
        await write_audit(
            request.app.state.platform_session_factory,
            user_id=user["id"],
            username=user["username"],
            action="space.delete",
            resource_type="space",
            resource_id=deleted_id,
            detail={"agent_id": agent_id, "name": deleted_name},
            ip=request.client.host if request.client else None,
        )
    except Exception:
        logger.exception("failed to write space audit")
    return None

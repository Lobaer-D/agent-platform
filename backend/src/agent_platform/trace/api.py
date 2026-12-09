"""Admin conversation-tracing endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from ..security.audit import write_audit
from ..security.auth import require_admin
from .langfuse import build_trace_url

router = APIRouter(
    prefix="/api/admin/traces",
    tags=["admin-traces"],
    dependencies=[Depends(require_admin)],
)


@router.get("/langfuse-link")
async def langfuse_link(
    request: Request,
    session_id: str = Query(...),
) -> dict:
    url = build_trace_url(request.app.state.settings, session_id)
    enabled = (
        request.app.state.langfuse_runtime is not None and url is not None
    )
    return {"enabled": enabled, "url": url if enabled else None}


@router.get("/sessions")
async def list_sessions(
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
    scope: Literal["live", "archived", "all"] = "all",
    start: datetime | None = Query(None, alias="from"),
    end: datetime | None = Query(None, alias="to"),
    page: int = 1,
    page_size: int = 20,
) -> dict:
    page = max(page, 1)
    page_size = min(max(page_size, 1), 50)
    return await request.app.state.trace_service.list_sessions(
        user_id=user_id,
        agent_id=agent_id,
        scope=scope,
        start=start,
        end=end,
        page=page,
        page_size=page_size,
    )


@router.get("/sessions/{session_id}/messages")
async def list_messages(
    session_id: str,
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
    before: str | None = None,
    limit: int = 20,
    current: dict = Depends(require_admin),
) -> dict:
    limit = min(max(limit, 1), 50)
    try:
        body = await request.app.state.trace_service.list_messages(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
            before=before,
            limit=limit,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="会话不存在")

    await write_audit(
        request.app.state.platform_session_factory,
        user_id=current["id"],
        username=current["username"],
        action="trace.view",
        resource_type="session",
        resource_id=session_id,
        session_id=session_id,
        detail={
            "target_user_id": user_id,
            "agent_id": agent_id,
            "source": body["source"],
            "before": before,
            "limit": limit,
        },
        ip=request.client.host if request.client else None,
    )
    return body


@router.get("/sessions/{session_id}/summary")
async def session_summary(
    session_id: str,
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
) -> dict:
    try:
        return await request.app.state.trace_service.summary(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="会话不存在")


@router.get("/sessions/{session_id}/operations")
async def session_operations(
    session_id: str,
    request: Request,
    user_id: str = Query(...),
    agent_id: str | None = None,
) -> dict:
    try:
        return await request.app.state.trace_service.list_operations(
            user_id=user_id,
            session_id=session_id,
            agent_id=agent_id,
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="会话不存在")

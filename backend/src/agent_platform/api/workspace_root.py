"""用户级文件浏览边界。"""

from fastapi import APIRouter, Depends, Request

from ..security.auth import get_current_user

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


@router.get("/root")
async def get_user_workspace_root(
    request: Request,
    user: dict = Depends(get_current_user),
) -> dict:
    """返回当前后端（local 为宿主机目录，sandbox 为 ``/workspace``）的文件根。"""
    return {
        "path": request.app.state.workspace_manager.file_root(user["id"]),
    }

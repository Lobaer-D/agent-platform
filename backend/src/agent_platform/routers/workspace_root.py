"""用户级文件浏览边界。"""

from fastapi import APIRouter, Depends, Request

from ..auth import get_current_user

router = APIRouter(prefix="/api/workspace", tags=["workspace"])


@router.get("/root")
async def get_user_workspace_root(
    request: Request,
    user: dict = Depends(get_current_user),
) -> dict:
    """该用户在 ``workspace_dir`` 下的顶层目录。

    文件抽屉默认打开当前会话/空间的工作区，但允许向上浏览到这一层；
    再往上就是其他用户的数据，中间件会拒绝。
    """
    return {
        "path": request.app.state.workspace_manager.user_root_dir(user["id"]),
    }

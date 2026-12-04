"""平台使用的工作区管理器。

上游 ``LocalWorkspaceManager`` 只用 ``agent_id`` 推导工作目录
(``os.path.join(basedir, agent_id)``)。平台按 ``workspace_id`` 隔离，
因此这里把 ``workspace_id`` 作为 ``agent_id`` 传给上游即可，无需复制
上游的内部缓存/重建逻辑。

升级 agentscope 后需要对照复核本文件。
"""

import os

from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.workspace import LocalWorkspace


class SpacedLocalWorkspaceManager(LocalWorkspaceManager):
    """工作目录按 ``workspace_id`` 划分的本地工作区管理器。

    ``self._basedir`` 是上游 ``LocalWorkspaceManager`` 的私有属性（在
    agentscope 2.0.x 中稳定存在），这里只用来做路径包含性校验，不参与
    目录推导本身。
    """

    def _validate_workspace_id(self, workspace_id: str) -> None:
        """确保 ``workspace_id`` 是 ``basedir`` 下的单个普通目录名。

        上游会把该值直接 ``os.path.join(basedir, agent_id)``，若允许
        客户端传入 ``..``、绝对路径或带分隔符的值，就能逃逸出工作区
        根目录。因此在委托上游前先拒绝一切非单一路径组件。
        """
        if (
            not isinstance(workspace_id, str)
            or workspace_id in ("", ".", "..")
            or "\x00" in workspace_id
            or "/" in workspace_id
            or "\\" in workspace_id
            or os.path.splitdrive(workspace_id)[0]
            or os.path.basename(workspace_id) != workspace_id
        ):
            raise ValueError(f"Invalid workspace id: {workspace_id!r}")

        root = os.path.realpath(self._basedir)
        candidate = os.path.realpath(os.path.join(root, workspace_id))
        try:
            contained = os.path.commonpath([root, candidate]) == root
        except ValueError:  # different drives on Windows
            contained = False
        if not contained or candidate == root:
            raise ValueError(f"Invalid workspace id: {workspace_id!r}")

    async def get_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str | None = None,
    ) -> LocalWorkspace:
        """返回已初始化的空间工作区。

        ``workspace_id`` 被作为上游的 ``agent_id`` 传入，因为它是上游
        唯一的工作目录输入，从而不同空间在磁盘上互不重叠。
        """
        if not workspace_id:
            workspace_id = await self.assign_workspace_id(
                user_id=user_id,
                agent_id=agent_id,
                session_id="",
            )
        self._validate_workspace_id(workspace_id)
        return await super().get_workspace(
            user_id=user_id,
            agent_id=workspace_id,
            session_id=session_id,
            workspace_id=workspace_id,
        )

    async def create_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> LocalWorkspace:
        """已废弃接口的兼容实现，同样按 ``workspace_id`` 落盘。"""
        return await self.get_workspace(user_id, agent_id, session_id)

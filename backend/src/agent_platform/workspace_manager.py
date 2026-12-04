"""平台使用的工作区管理器。

上游 ``LocalWorkspaceManager`` 只用 ``agent_id`` 推导工作目录
(``os.path.join(basedir, agent_id)``)。平台按 ``workspace_id`` 隔离，
因此这里把 ``workspace_id`` 作为 ``agent_id`` 传给上游即可，无需复制
上游的内部缓存/重建逻辑。

升级 agentscope 后需要对照复核本文件。
"""

from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.workspace import LocalWorkspace


class SpacedLocalWorkspaceManager(LocalWorkspaceManager):
    """工作目录按 ``workspace_id`` 划分的本地工作区管理器。"""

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

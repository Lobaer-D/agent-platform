"""平台使用的工作区管理器。

上游 ``LocalWorkspaceManager`` 用 ``agent_id`` 推导工作目录，导致同一
智能体的所有用户共用一个目录。平台按 ``workspace_id`` 隔离，因此这里
复制上游 2.0.12 的缓存/重建逻辑，只把工作目录改为 ``workspace_id``。

升级 agentscope 后需要对照复核本文件。
"""

import asyncio
import os
import time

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

        与上游实现的唯一差异是 ``workdir`` 使用 ``workspace_id``，
        因此不同空间在磁盘上互不重叠。
        """
        if not workspace_id:
            workspace_id = await self.assign_workspace_id(
                user_id=user_id,
                agent_id=agent_id,
                session_id="",
            )

        # Phase 1: 命中缓存并收集过期项。
        async with self._lock:
            now = time.monotonic()
            expired = self._pop_expired(now)
            cached = self._cache.get(workspace_id)
            if cached is not None:
                ws, _ = cached
                self._cache[workspace_id] = (ws, now)
                hit: LocalWorkspace | None = ws
            else:
                hit = None

        # Phase 2: 在锁外并行关闭过期工作区。
        if expired:
            await asyncio.gather(
                *(self._safe_close(ws) for ws in expired),
                return_exceptions=True,
            )

        if hit is not None:
            return hit

        # Phase 3: 持锁构建，避免并发冷启动创建两个实例。
        async with self._lock:
            cached = self._cache.get(workspace_id)
            if cached is not None:
                ws, _ = cached
                self._cache[workspace_id] = (ws, time.monotonic())
                return ws

            workdir = os.path.join(self._basedir, workspace_id)
            ws = LocalWorkspace(
                workspace_id=workspace_id,
                workdir=workdir,
                default_mcps=self._default_mcps,
                skill_paths=self._skill_paths,
            )
            await ws.initialize()
            self._cache[workspace_id] = (ws, time.monotonic())
            return ws

    async def create_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> LocalWorkspace:
        """已废弃接口的兼容实现，同样按 ``workspace_id`` 落盘。"""
        workspace_id = await self.assign_workspace_id(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
        )
        workdir = os.path.join(self._basedir, workspace_id)
        os.makedirs(workdir, exist_ok=True)
        ws = LocalWorkspace(
            workspace_id=workspace_id,
            workdir=workdir,
            default_mcps=self._default_mcps,
            skill_paths=self._skill_paths,
        )
        await ws.initialize()
        async with self._lock:
            self._cache[ws.workspace_id] = (ws, time.monotonic())
        return ws

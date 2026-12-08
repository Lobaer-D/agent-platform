"""平台使用的工作区管理器。

工作区按 ``basedir/<用户>/<空间或临时会话>`` 落盘，用户之间互不可见，
同一用户的不同空间/临时会话也各有独立目录。上游
``LocalWorkspaceManager`` 只用 ``agent_id`` 推导工作目录
(``os.path.join(basedir, agent_id)``)，因此这里把用户内的相对路径作为
``agent_id`` 传给上游，无需复制上游的缓存/重建逻辑。

升级 agentscope 后需要对照复核本文件。
"""

import logging
import os
from typing import TYPE_CHECKING

from agentscope.app.workspace_manager import LocalWorkspaceManager
from agentscope.workspace import LocalWorkspace

if TYPE_CHECKING:
    from .preparation import WorkspacePreparer

logger = logging.getLogger(__name__)

#: 临时会话的 ``workspace_id`` 前缀。临时会话不建 ``PlatformSpace``，
#: 而是落在用户默认目录下的会话子目录。
TEMPORARY_WORKSPACE_PREFIX = "tmp_"

#: 临时会话共享的默认目录名（``basedir/<用户>/_default/<会话>/``）。
DEFAULT_WORKSPACE_DIR = "_default"

#: ``SANDBOX_ISOLATION=per_user`` 时临时会话共用的工作区 id。
#: 落在 ``basedir/<用户>/_shared/``，会话私有文件仍放
#: ``_shared/sessions/<会话>/``。空间 id 是 32 位十六进制，不会冲突。
SHARED_WORKSPACE_ID = "_shared"


def session_workspace_id(
    settings,
    *,
    session_id: str,
    space_id: str | None = None,
) -> str:
    """决定新会话绑定到哪个 ``workspace_id``。

    显式空间始终独立；只有 OpenSandbox 后端的临时会话在
    ``per_user`` 模式下复用 ``_shared``。本地后端保持每会话一个目录，
    避免改变既有文件布局。
    """
    if space_id:
        return space_id
    if (
        getattr(settings, "sandbox_backend", "local") == "opensandbox"
        and getattr(settings, "sandbox_isolation", "per_session") == "per_user"
    ):
        return SHARED_WORKSPACE_ID
    return f"{TEMPORARY_WORKSPACE_PREFIX}{session_id}"


def validate_component(value: str) -> None:
    """确保 ``value`` 是单个普通路径组件。"""
    if (
        not isinstance(value, str)
        or value in ("", ".", "..")
        or "\x00" in value
        or "/" in value
        or "\\" in value
        or os.path.splitdrive(value)[0]
        or os.path.basename(value) != value
    ):
        raise ValueError(f"Invalid workspace id: {value!r}")


def workspace_parts(user_id: str, workspace_id: str) -> tuple[str, ...]:
    """``workspace_id`` 在用户目录下的相对分量（先校验再拆分）。"""
    if workspace_id.startswith(TEMPORARY_WORKSPACE_PREFIX):
        parts = (
            user_id,
            DEFAULT_WORKSPACE_DIR,
            workspace_id[len(TEMPORARY_WORKSPACE_PREFIX) :],
        )
    else:
        parts = (user_id, workspace_id)
    for part in parts:
        validate_component(part)
    return parts


class SpacedLocalWorkspaceManager(LocalWorkspaceManager):
    """用户目录下的空间/临时会话工作区管理器。

    ``self._basedir`` 是上游 ``LocalWorkspaceManager`` 的私有属性（在
    agentscope 2.0.x 中稳定存在），这里只用来做路径推导与包含性校验。
    """

    _workspace_preparer: "WorkspacePreparer | None" = None

    def set_workspace_preparer(self, preparer: "WorkspacePreparer") -> None:
        """Attach the lazy preset installer used on first access."""
        self._workspace_preparer = preparer

    def _validate_directory_name(self, value: str) -> None:
        validate_component(value)

    def _validate_workspace_path(self, *parts: str) -> None:
        """校验由 ``parts`` 组成的相对目录落在 ``basedir`` 内。"""
        for part in parts:
            self._validate_directory_name(part)

        root = os.path.realpath(self._basedir)
        candidate = os.path.realpath(os.path.join(root, *parts))
        try:
            contained = os.path.commonpath([root, candidate]) == root
        except ValueError:  # different drives on Windows
            contained = False
        if not contained or candidate == root:
            raise ValueError(f"Invalid workspace id: {'/'.join(parts)!r}")

    def _workspace_parts(
        self,
        user_id: str,
        workspace_id: str,
    ) -> tuple[str, ...]:
        parts = workspace_parts(user_id, workspace_id)
        self._validate_workspace_path(*parts)
        return parts

    def user_root_dir(self, user_id: str) -> str:
        """用户可浏览的顶层目录，不触发工作区初始化。"""
        self._validate_directory_name(user_id)
        return os.path.join(self._basedir, user_id)

    def workspace_dir(self, user_id: str, workspace_id: str) -> str:
        """``workspace_id`` 对应的绝对目录，不触发工作区初始化。"""
        return os.path.join(self._basedir, *self._workspace_parts(user_id, workspace_id))

    def _legacy_dir(self, workspace_id: str) -> str | None:
        """升级前的目录位置：``basedir/<workspace_id>`` 或 ``basedir/_default/<会话>``。"""
        if workspace_id.startswith(TEMPORARY_WORKSPACE_PREFIX):
            key = workspace_id[len(TEMPORARY_WORKSPACE_PREFIX) :]
            if not key:
                return None
            return os.path.join(self._basedir, DEFAULT_WORKSPACE_DIR, key)
        return os.path.join(self._basedir, workspace_id)

    def _migrate_legacy_dir(self, user_id: str, workspace_id: str) -> None:
        """把升级前落盘的工作区移入用户目录，保留已有文件。"""
        try:
            target = self.workspace_dir(user_id, workspace_id)
        except ValueError:
            return
        legacy = self._legacy_dir(workspace_id)
        if legacy is None or os.path.exists(target) or not os.path.isdir(legacy):
            return
        try:
            os.makedirs(os.path.dirname(target), exist_ok=True)
            os.replace(legacy, target)
        except OSError:
            logger.warning(
                "Failed to migrate workspace %s from %s to %s",
                workspace_id,
                legacy,
                target,
                exc_info=True,
            )

    async def get_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str | None = None,
    ) -> LocalWorkspace:
        """返回已初始化的空间工作区。

        ``workspace_id`` 被作为上游的 ``agent_id`` 传入，因为它是上游
        唯一的工作目录输入，从而不同空间/临时会话在磁盘上互不重叠。
        临时会话（``tmp_`` 前缀）映射到
        ``basedir/<用户>/_default/<会话>/``，和其他临时会话互不可见。
        """
        if not workspace_id:
            workspace_id = await self.assign_workspace_id(
                user_id=user_id,
                agent_id=agent_id,
                session_id="",
            )
        self._migrate_legacy_dir(user_id, workspace_id)
        # 上游只用 agent_id 推导 workdir，因此把用户内相对路径交给它。
        workdir_name = os.path.join(*self._workspace_parts(user_id, workspace_id))
        workspace = await super().get_workspace(
            user_id=user_id,
            agent_id=workdir_name,
            session_id=session_id,
            workspace_id=workspace_id,
        )
        if self._workspace_preparer is not None:
            await self._workspace_preparer.ensure(
                user_id,
                agent_id,
                session_id,
                workspace,
            )
        return workspace

    async def create_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> LocalWorkspace:
        """已废弃接口的兼容实现，同样按 ``workspace_id`` 落盘。"""
        return await self.get_workspace(user_id, agent_id, session_id)

    def file_root(self, user_id: str) -> str:
        """文件抽屉允许上溯到的用户根。"""
        return self.user_root_dir(user_id)

    def file_workspace_root(self, user_id: str, workspace_id: str) -> str:
        """``workspace_id`` 对应的文件根。"""
        return self.workspace_dir(user_id, workspace_id)

    def is_file_path_allowed(
        self,
        user_id: str,
        workspace_id: str,
        path_value: str,
    ) -> bool:
        try:
            user_root = os.path.realpath(self.user_root_dir(user_id))
            workspace_root = os.path.realpath(
                self.workspace_dir(user_id, workspace_id)
            )
            candidate = os.path.realpath(
                path_value
                if os.path.isabs(path_value)
                else os.path.join(workspace_root, path_value)
            )
        except ValueError:  # different drives on Windows
            return False
        try:
            return os.path.commonpath([user_root, candidate]) == user_root
        except ValueError:  # different drives on Windows
            return False

    async def purge(self, workspace_id: str) -> None:
        """本地工作区没有可 kill 的远程资源。"""
        return None

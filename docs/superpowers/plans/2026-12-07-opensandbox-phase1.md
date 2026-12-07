# OpenSandbox Phase 1 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让平台可以通过 `SANDBOX_BACKEND=opensandbox` 在本地 OpenSandbox 中执行智能体工具，并把用户工作区卷挂载到沙箱 `/workspace`。

**Architecture:** 平台新增 `PlatformOpenSandboxWorkspaceManager` 子类，复用 AgentScope 2.0.12 的 `OpenSandboxWorkspaceManager`，只覆盖“创建沙箱时加 `volumes`”和“工作目录映射”两个钩子。Manager 同时提供统一的文件根路径与路径守卫方法；本地与沙箱两个实现通过工厂切换。

**Tech Stack:** Python 3.13、FastAPI、AgentScope 2.0.12、OpenSandbox SDK 1.3.x、Docker Compose、PostgreSQL/Redis。

## Global Constraints

- AgentScope 版本保持 `>=2.0.12,<2.1`；OpenSandbox SDK 使用 `>=1.3,<2`。
- 默认 `SANDBOX_BACKEND=local`，不改变现有部署行为。
- Docker 命名卷固定使用 `agent-platform-backend-data`（当前 compose 实际卷名）。
- 沙箱挂载点固定为 `/workspace`；空间工作目录为 `/workspace/<space_id>`，临时会话为 `/workspace/_default/<session_id>`。
- 路径守卫必须 fail closed。
- 只实现本地 pvc 挂载的验证；host 模式代码保留但不做实机验证。
- 所有后端命令在 `backend/` 目录下通过 `uv run ...` 执行。

---

### Task 1: 依赖与配置项

**Files:**
- Modify: `backend/pyproject.toml`
- Modify: `backend/src/agent_platform/config.py`
- Test: `backend/tests/test_sandbox_config.py`
- Generated: `backend/uv.lock`

**Interfaces:**
- Consumes: 无
- Produces: `Settings.sandbox_backend: Literal["local", "opensandbox"]` 及下文列出的全部 `Settings.sandbox_*` 字段；安装 `opensandbox` 包与 AgentScope 的 `workspace-opensandbox` extra。

- [ ] **Step 1: 写失败的配置测试**

新建 `backend/tests/test_sandbox_config.py`：

```python
from agent_platform.config import Settings


def _settings(tmp_path, **overrides):
    return Settings(
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
        **overrides,
    )


def test_sandbox_defaults(tmp_path):
    settings = _settings(tmp_path)

    assert settings.sandbox_backend == "local"
    assert settings.sandbox_domain == "opensandbox-server:8090"
    assert settings.sandbox_protocol == "http"
    assert settings.sandbox_api_key == ""
    assert settings.sandbox_image == "python:3.11-slim"
    assert settings.sandbox_mount_mode == "pvc"
    assert settings.sandbox_volume_name == "agent-platform-backend-data"
    assert settings.sandbox_volume_workspaces_subpath == "workspaces"
    assert settings.sandbox_host_workspace_root == ""
    assert settings.sandbox_timeout_seconds == 1800
    assert settings.sandbox_ttl == 3600
    assert settings.sandbox_gateway_port == 5600
    assert settings.sandbox_request_timeout_seconds == 600


def test_sandbox_backend_reads_environment(tmp_path, monkeypatch):
    monkeypatch.setenv("SANDBOX_BACKEND", "opensandbox")
    monkeypatch.setenv("SANDBOX_IMAGE", "python:3.12-slim-bookworm")

    settings = _settings(tmp_path)

    assert settings.sandbox_backend == "opensandbox"
    assert settings.sandbox_image == "python:3.12-slim-bookworm"
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
uv run pytest tests/test_sandbox_config.py -v
```

Expected: FAIL，`Settings` 没有 `sandbox_backend` 属性（`AttributeError` 或用例断言失败）。

- [ ] **Step 3: 增加依赖**

修改 `backend/pyproject.toml`：

```toml
dependencies = [
  "agentscope[storage-sql,storage-redis,vdb-qdrant,workspace-opensandbox]>=2.0.12,<2.1",
  "opensandbox>=1.3,<2",
  "fastapi",
  "uvicorn[standard]",
  "apscheduler",
  "sqlalchemy[asyncio]>=2.0",
  "aiosqlite",
  "asyncpg",
  "alembic>=1.13",
  "pyjwt",
  "bcrypt",
  "pydantic-settings",
]
```

然后重新锁定并安装：

```bash
cd backend
uv lock
uv sync
```

Expected: `uv.lock` 更新，`opensandbox` 出现在 `.venv` 中。

- [ ] **Step 4: 增加配置字段**

修改 `backend/src/agent_platform/config.py`，在文件顶部补 `from typing import Literal`，并在 `Settings` 中追加：

```python
    sandbox_backend: Literal["local", "opensandbox"] = "local"
    sandbox_domain: str = "opensandbox-server:8090"
    sandbox_protocol: Literal["http", "https"] = "http"
    sandbox_api_key: str = ""
    sandbox_image: str = "python:3.11-slim"
    sandbox_mount_mode: Literal["pvc", "host"] = "pvc"
    sandbox_volume_name: str = "agent-platform-backend-data"
    sandbox_volume_workspaces_subpath: str = "workspaces"
    sandbox_host_workspace_root: str = ""
    sandbox_timeout_seconds: int = 1800
    sandbox_ttl: float = 3600
    sandbox_gateway_port: int = 5600
    sandbox_request_timeout_seconds: float = 600
```

- [ ] **Step 5: 运行测试确认通过**

Run:

```bash
cd backend
uv run pytest tests/test_sandbox_config.py -v
```

Expected: 2 passed。

- [ ] **Step 6: 提交**

```bash
git add backend/pyproject.toml backend/uv.lock backend/src/agent_platform/config.py backend/tests/test_sandbox_config.py
git commit -m "feat(sandbox): add opensandbox dependency and settings"
```

---

### Task 2: 公共路径函数与本地 Manager 接口

**Files:**
- Modify: `backend/src/agent_platform/workspace_manager.py`
- Test: `backend/tests/test_workspace_manager.py`

**Interfaces:**
- Consumes: 无
- Produces:
  - `validate_component(value: str) -> None`
  - `workspace_parts(user_id: str, workspace_id: str) -> tuple[str, ...]`
  - `SpacedLocalWorkspaceManager.file_root(user_id: str) -> str`
  - `SpacedLocalWorkspaceManager.file_workspace_root(user_id: str, workspace_id: str) -> str`
  - `SpacedLocalWorkspaceManager.is_file_path_allowed(user_id: str, workspace_id: str, path_value: str) -> bool`
  - `SpacedLocalWorkspaceManager.purge(workspace_id: str) -> None`（async no-op）

- [ ] **Step 1: 写失败的测试**

在 `backend/tests/test_workspace_manager.py` 末尾追加：

```python
def test_workspace_parts_maps_space_and_temporary_ids():
    from agent_platform.workspace_manager import workspace_parts

    assert workspace_parts("user-1", "a" * 32) == ("user-1", "a" * 32)
    assert workspace_parts("user-1", "tmp_" + "b" * 32) == (
        "user-1",
        DEFAULT_WORKSPACE_DIR,
        "b" * 32,
    )


def test_local_manager_file_guard_allows_user_root_and_rejects_escape(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    workspace_id = "a" * 32
    workspace_root = manager.file_workspace_root("user-1", workspace_id)

    assert manager.file_root("user-1") == manager.user_root_dir("user-1")
    assert manager.file_workspace_root("user-1", workspace_id) == (
        manager.workspace_dir("user-1", workspace_id)
    )
    assert manager.is_file_path_allowed(
        "user-1", workspace_id, os.path.join(workspace_root, "notes.txt")
    )
    assert manager.is_file_path_allowed("user-1", workspace_id, "../sibling/x.txt")
    assert not manager.is_file_path_allowed(
        "user-1", workspace_id, "../../other-user/x.txt"
    )
    assert not manager.is_file_path_allowed(
        "user-1", workspace_id, str(tmp_path.parent / "outside.txt")
    )


async def test_local_manager_purge_is_a_noop(tmp_path):
    manager = SpacedLocalWorkspaceManager(basedir=str(tmp_path))
    assert await manager.purge("a" * 32) is None
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
uv run pytest tests/test_workspace_manager.py -v
```

Expected: FAIL，`workspace_parts` 不存在或 `SpacedLocalWorkspaceManager` 没有 `file_root`。

- [ ] **Step 3: 抽取公共函数**

在 `backend/src/agent_platform/workspace_manager.py` 的常量定义之后加入：

```python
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
```

- [ ] **Step 4: 让现有方法复用公共函数**

把 `_validate_directory_name` 的方法体改成：

```python
    def _validate_directory_name(self, value: str) -> None:
        validate_component(value)
```

把 `_workspace_parts` 的方法体改成：

```python
    def _workspace_parts(
        self,
        user_id: str,
        workspace_id: str,
    ) -> tuple[str, ...]:
        parts = workspace_parts(user_id, workspace_id)
        self._validate_workspace_path(*parts)
        return parts
```

- [ ] **Step 5: 增加本地 Manager 的统一接口**

在 `SpacedLocalWorkspaceManager` 末尾追加：

```python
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
```

- [ ] **Step 6: 运行测试确认通过**

Run:

```bash
cd backend
uv run pytest tests/test_workspace_manager.py -v
```

Expected: 原有测试与新增测试全部通过。

- [ ] **Step 7: 提交**

```bash
git add backend/src/agent_platform/workspace_manager.py backend/tests/test_workspace_manager.py
git commit -m "refactor(workspace): share path helpers and expose file guard"
```

---

### Task 3: OpenSandbox Workspace 与 Manager 子类

**Files:**
- Create: `backend/src/agent_platform/sandbox_workspace.py`
- Test: `backend/tests/test_sandbox_workspace.py`

**Interfaces:**
- Consumes: `workspace_parts(user_id, workspace_id)`、`validate_component(value)`（Task 2）。
- Produces:
  - `MountedOpenSandboxWorkspace(user_id, workspace_subpath, mount_mode, volume_name, volume_subpath, host_path, **kwargs)`；`_volumes() -> list[Volume]`；`workdir` 为 `/workspace/<subpath>`。
  - `PlatformOpenSandboxWorkspaceManager(workspace_root, isolation, image, api_key, domain, protocol, request_timeout_seconds, timeout_seconds, gateway_port, mount_mode, volume_name, volume_workspaces_subpath, host_workspace_root, ttl)`。
  - 方法：`file_root`、`file_workspace_root`、`is_file_path_allowed`、`purge`、`get_workspace`、`_build_and_start`。

- [ ] **Step 1: 写失败的单元测试**

新建 `backend/tests/test_sandbox_workspace.py`：

```python
from types import SimpleNamespace

import pytest

from agent_platform.sandbox_workspace import (
    MountedOpenSandboxWorkspace,
    PlatformOpenSandboxWorkspaceManager,
)

WORKSPACE_ID = "a" * 32
USER_ID = "b" * 32


def _workspace(tmp_path, mount_mode="pvc"):
    return MountedOpenSandboxWorkspace(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        workspace_subpath=f"{WORKSPACE_ID}",
        mount_mode=mount_mode,
        volume_name="agent-platform-backend-data",
        volume_subpath=f"workspaces/{USER_ID}",
        host_path=f"/srv/workspaces/{USER_ID}",
    )


def test_pvc_volume_spec_and_workdir(tmp_path):
    workspace = _workspace(tmp_path)

    assert workspace.workdir == f"/workspace/{WORKSPACE_ID}"

    volume = workspace._volumes()[0]
    assert volume.mount_path == "/workspace"
    assert volume.read_only is False
    assert volume.pvc.claim_name == "agent-platform-backend-data"
    assert volume.sub_path == f"workspaces/{USER_ID}"


def test_host_volume_spec(tmp_path):
    workspace = _workspace(tmp_path, mount_mode="host")

    volume = workspace._volumes()[0]
    assert volume.mount_path == "/workspace"
    assert volume.host.path == f"/srv/workspaces/{USER_ID}"
    assert volume.sub_path is None


async def test_create_sandbox_passes_volumes(monkeypatch, tmp_path):
    workspace = _workspace(tmp_path)
    captured = {}

    async def fake_create(**kwargs):
        captured.update(kwargs)
        return object()

    monkeypatch.setattr("opensandbox.Sandbox.create", fake_create)

    await workspace._create_sandbox()

    assert captured["volumes"] == workspace._volumes()


async def test_get_workspace_creates_backend_dirs(tmp_path, monkeypatch):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )
    built = SimpleNamespace(workdir=f"/workspace/{USER_ID}/{WORKSPACE_ID}")

    async def fake_build_and_start(**kwargs):
        return built

    monkeypatch.setattr(manager, "_build_and_start", fake_build_and_start)

    result = await manager.get_workspace(
        USER_ID, "agent-1", "session-1", WORKSPACE_ID
    )

    assert result is built
    assert (tmp_path / "workspaces" / USER_ID / WORKSPACE_ID).is_dir()


async def test_build_and_start_derives_paths_from_mount_root(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path / "workspaces"),
        domain="sandbox:8090",
    )

    async def fake_initialize(self):
        return None

    monkeypatch.setattr(
        MountedOpenSandboxWorkspace, "initialize", fake_initialize
    )

    space = await manager._build_and_start(
        workspace_id=WORKSPACE_ID,
        user_id=USER_ID,
        agent_id="agent-1",
    )
    assert space.workdir == f"/workspace/{WORKSPACE_ID}"
    assert space.volume_subpath == f"workspaces/{USER_ID}"

    temp_id = "tmp_" + "c" * 32
    temp = await manager._build_and_start(
        workspace_id=temp_id,
        user_id=USER_ID,
        agent_id="agent-1",
    )
    assert temp.workdir == f"/workspace/_default/{'c' * 32}"


def test_sandbox_file_guard(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )

    assert manager.file_root(USER_ID) == "/workspace"
    assert manager.file_workspace_root(USER_ID, WORKSPACE_ID) == (
        f"/workspace/{WORKSPACE_ID}"
    )
    assert manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, f"/workspace/{WORKSPACE_ID}/x.txt"
    )
    assert manager.is_file_path_allowed(USER_ID, WORKSPACE_ID, "../sibling/x.txt")
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "/etc/passwd"
    )
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "../../../../etc/passwd"
    )
    assert not manager.is_file_path_allowed(
        USER_ID, WORKSPACE_ID, "/workspace-evil/x.txt"
    )


async def test_purge_kills_matching_sandboxes(monkeypatch, tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    killed = []

    class FakeSandboxManager:
        async def list_sandbox_infos(self, sandbox_filter):
            assert sandbox_filter.metadata == {
                "agentscope.workspace.id": WORKSPACE_ID
            }
            return SimpleNamespace(
                sandbox_infos=[
                    SimpleNamespace(id="sandbox-1"),
                    SimpleNamespace(id="sandbox-2"),
                ]
            )

        async def kill_sandbox(self, sandbox_id):
            killed.append(sandbox_id)

        async def close(self):
            return None

    async def fake_create(connection_config=None):
        return FakeSandboxManager()

    monkeypatch.setattr("opensandbox.SandboxManager.create", fake_create)

    await manager.purge(WORKSPACE_ID)

    assert killed == ["sandbox-1", "sandbox-2"]


def test_host_mode_requires_host_root(tmp_path):
    with pytest.raises(ValueError):
        PlatformOpenSandboxWorkspaceManager(
            workspace_root=str(tmp_path),
            domain="sandbox:8090",
            mount_mode="host",
            host_workspace_root="",
        )
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
uv run pytest tests/test_sandbox_workspace.py -v
```

Expected: FAIL，`agent_platform.sandbox_workspace` 不存在。

- [ ] **Step 3: 实现 `sandbox_workspace.py`**

创建 `backend/src/agent_platform/sandbox_workspace.py`：

```python
"""OpenSandbox-backed workspace manager with a mounted user workspace root.

AgentScope 2.0.12 ships OpenSandboxWorkspace/Manager but does not expose
``volumes`` on sandbox creation. This module adds the smallest possible
subclass that mounts ``<workspaces>/<user_id>`` at ``/workspace`` so the
agent reads and writes the platform's workspace data.
"""

import logging
import os
import posixpath
from datetime import timedelta
from typing import Literal

from agentscope.app.workspace_manager import (
    IsolationPolicy,
    OpenSandboxWorkspaceManager,
)
from agentscope.workspace import OpenSandboxWorkspace
from agentscope.workspace._opensandbox._constants import (
    METADATA_WORKSPACE_ID_KEY,
    SANDBOX_WORKDIR,
)

from .workspace_manager import validate_component, workspace_parts

logger = logging.getLogger(__name__)

MOUNT_PATH = SANDBOX_WORKDIR


class MountedOpenSandboxWorkspace(OpenSandboxWorkspace):
    """OpenSandbox workspace whose ``/workspace`` is a host/volume mount."""

    def __init__(
        self,
        *,
        user_id: str,
        workspace_subpath: str,
        mount_mode: Literal["pvc", "host"] = "pvc",
        volume_name: str = "",
        volume_subpath: str = "",
        host_path: str = "",
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.user_id = user_id
        self.mount_mode = mount_mode
        self.volume_name = volume_name
        self.volume_subpath = volume_subpath
        self.host_path = host_path
        self.workdir = posixpath.join(SANDBOX_WORKDIR, workspace_subpath)

    def _volumes(self) -> list:
        """Return the workspace volume for ``Sandbox.create``."""
        from opensandbox.models.sandboxes import Host, PVC, Volume

        if self.mount_mode == "pvc":
            backend = {"pvc": PVC(claim_name=self.volume_name)}
            sub_path = self.volume_subpath
        elif self.mount_mode == "host":
            backend = {"host": Host(path=self.host_path)}
            sub_path = None
        else:
            raise ValueError(f"Unsupported sandbox mount mode: {self.mount_mode}")

        return [
            Volume(
                name=f"ws-{self.user_id}-{self.workspace_id}",
                mount_path=MOUNT_PATH,
                sub_path=sub_path,
                read_only=False,
                **backend,
            )
        ]

    async def _create_sandbox(self):
        """Create a sandbox with the workspace volume mounted."""
        from opensandbox import Sandbox

        kwargs: dict = {
            "image": self.image,
            "connection_config": self._connection_config(),
            "metadata": {
                **self.sandbox_metadata,
                METADATA_WORKSPACE_ID_KEY: self.workspace_id,
            },
            "timeout": timedelta(seconds=self.timeout_seconds),
            "ready_timeout": timedelta(seconds=self.timeout_seconds),
            "volumes": self._volumes(),
        }
        if self.env:
            kwargs["env"] = self.env
        if self.resource:
            kwargs["resource"] = self.resource
        if self.entrypoint:
            kwargs["entrypoint"] = self.entrypoint
        if self.network_policy is not None:
            kwargs["network_policy"] = self.network_policy
        return await Sandbox.create(**kwargs)


class PlatformOpenSandboxWorkspaceManager(OpenSandboxWorkspaceManager):
    """Manager that maps platform workspaces into OpenSandbox volumes."""

    def __init__(
        self,
        *,
        workspace_root: str,
        isolation: IsolationPolicy = IsolationPolicy.PER_SESSION,
        image: str = "python:3.11-slim",
        api_key: str = "",
        domain: str = "",
        protocol: Literal["http", "https"] = "http",
        request_timeout_seconds: float | None = 600.0,
        timeout_seconds: int = 1800,
        gateway_port: int = 5600,
        mount_mode: Literal["pvc", "host"] = "pvc",
        volume_name: str = "agent-platform-backend-data",
        volume_workspaces_subpath: str = "workspaces",
        host_workspace_root: str = "",
        ttl: float = 3600.0,
    ) -> None:
        if mount_mode == "host" and not host_workspace_root:
            raise ValueError(
                "sandbox_host_workspace_root is required for host mounts"
            )
        self._workspace_root = workspace_root
        self._mount_mode = mount_mode
        self._volume_name = volume_name
        self._volume_workspaces_subpath = volume_workspaces_subpath.strip("/")
        self._host_workspace_root = host_workspace_root.rstrip("/\\")
        super().__init__(
            isolation=isolation,
            image=image,
            api_key=api_key,
            domain=domain,
            protocol=protocol,
            request_timeout_seconds=request_timeout_seconds,
            timeout_seconds=timeout_seconds,
            gateway_port=gateway_port,
            ttl=ttl,
        )

    def _connection_config(self):
        """Build the OpenSandbox connection config on demand."""
        from opensandbox.config.connection import ConnectionConfig

        kwargs: dict = {"protocol": self._protocol}
        if self._api_key:
            kwargs["api_key"] = self._api_key
        if self._domain:
            kwargs["domain"] = self._domain
        if self._request_timeout_seconds is not None:
            kwargs["request_timeout"] = timedelta(
                seconds=self._request_timeout_seconds
            )
        return ConnectionConfig(**kwargs)

    def user_root_dir(self, user_id: str) -> str:
        validate_component(user_id)
        return os.path.join(self._workspace_root, user_id)

    def workspace_dir(self, user_id: str, workspace_id: str) -> str:
        return os.path.join(
            self._workspace_root, *workspace_parts(user_id, workspace_id)
        )

    def file_root(self, user_id: str) -> str:
        return SANDBOX_WORKDIR

    def file_workspace_root(self, user_id: str, workspace_id: str) -> str:
        # The user root is the volume mount, so the sandbox path omits
        # the leading user component of the backend-relative parts.
        return posixpath.join(
            SANDBOX_WORKDIR, *workspace_parts(user_id, workspace_id)[1:]
        )

    def is_file_path_allowed(
        self,
        user_id: str,
        workspace_id: str,
        path_value: str,
    ) -> bool:
        """Whether ``path_value`` stays inside the mounted user root."""
        try:
            if not isinstance(path_value, str) or "\x00" in path_value:
                return False
            workspace_root = self.file_workspace_root(user_id, workspace_id)
            candidate = posixpath.normpath(
                path_value
                if posixpath.isabs(path_value)
                else posixpath.join(workspace_root, path_value)
            )
            root = self.file_root(user_id)
            return candidate == root or candidate.startswith(root + "/")
        except (TypeError, ValueError):
            return False

    async def get_workspace(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str | None = None,
    ):
        if not workspace_id:
            workspace_id = await self.assign_workspace_id(
                user_id=user_id,
                agent_id=agent_id,
                session_id=session_id,
            )
        # Docker named-volume subPath and the sandbox bind mount both need
        # the directory to exist on the shared volume.
        os.makedirs(
            self.workspace_dir(user_id, workspace_id),
            exist_ok=True,
        )
        return await super().get_workspace(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
            workspace_id=workspace_id,
        )

    async def _build_and_start(
        self,
        *,
        workspace_id: str,
        user_id: str,
        agent_id: str,
    ) -> MountedOpenSandboxWorkspace:
        subpath = "/".join(workspace_parts(user_id, workspace_id)[1:])
        workspace = MountedOpenSandboxWorkspace(
            user_id=user_id,
            workspace_subpath=subpath,
            workspace_id=workspace_id,
            image=self._image,
            api_key=self._api_key,
            domain=self._domain,
            protocol=self._protocol,
            request_timeout_seconds=self._request_timeout_seconds,
            timeout_seconds=self._timeout_seconds,
            gateway_port=self._gateway_port,
            sandbox_metadata={
                "agentscope.user.id": user_id,
                "agentscope.agent.id": agent_id,
                **self._sandbox_metadata,
            },
            resource=self._resource,
            entrypoint=self._entrypoint,
            network_policy=self._network_policy,
            extra_pip=self._extra_pip,
            default_mcps=self._default_mcps,
            skill_paths=self._skill_paths,
            mount_mode=self._mount_mode,
            volume_name=self._volume_name,
            volume_subpath=f"{self._volume_workspaces_subpath}/{user_id}",
            host_path=(
                f"{self._host_workspace_root}/{user_id}"
                if self._mount_mode == "host"
                else ""
            ),
        )
        await workspace.initialize()
        return workspace

    async def purge(self, workspace_id: str) -> None:
        """Kill every sandbox attached to ``workspace_id``.

        ``close`` only pauses; deleting a space must not leave a sandbox
        behind, so this lists by metadata and terminates each match.
        """
        await self.close(workspace_id)

        from opensandbox import SandboxManager
        from opensandbox.models.sandboxes import SandboxFilter

        manager = await SandboxManager.create(
            connection_config=self._connection_config()
        )
        try:
            infos = await manager.list_sandbox_infos(
                SandboxFilter(
                    metadata={METADATA_WORKSPACE_ID_KEY: workspace_id},
                )
            )
            for info in infos.sandbox_infos:
                await manager.kill_sandbox(info.id)
        except Exception:
            logger.exception(
                "Failed to purge OpenSandbox workspace %s", workspace_id
            )
        finally:
            try:
                await manager.close()
            except Exception:
                logger.warning(
                    "Failed to close probe SandboxManager", exc_info=True
                )
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
uv run pytest tests/test_sandbox_workspace.py -v
```

Expected: 全部通过。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/sandbox_workspace.py backend/tests/test_sandbox_workspace.py
git commit -m "feat(sandbox): add mounted OpenSandbox workspace manager"
```

---

### Task 4: 工厂与 runtime 接线

**Files:**
- Create: `backend/src/agent_platform/workspace_factory.py`
- Modify: `backend/src/agent_platform/runtime.py`
- Test: `backend/tests/test_workspace_factory.py`

**Interfaces:**
- Consumes: `Settings`（Task 1）、`SpacedLocalWorkspaceManager`（Task 2）、`PlatformOpenSandboxWorkspaceManager`（Task 3）。
- Produces: `build_workspace_manager(settings: Settings) -> SpacedLocalWorkspaceManager | PlatformOpenSandboxWorkspaceManager`。

- [ ] **Step 1: 写失败的测试**

新建 `backend/tests/test_workspace_factory.py`：

```python
from agent_platform.config import Settings
from agent_platform.sandbox_workspace import PlatformOpenSandboxWorkspaceManager
from agent_platform.workspace_factory import build_workspace_manager
from agent_platform.workspace_manager import SpacedLocalWorkspaceManager


def _settings(tmp_path, **overrides):
    return Settings(
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
        **overrides,
    )


def test_factory_returns_local_manager_by_default(tmp_path):
    manager = build_workspace_manager(_settings(tmp_path))

    assert isinstance(manager, SpacedLocalWorkspaceManager)
    assert manager._basedir == str(tmp_path / "workspaces")


def test_factory_returns_sandbox_manager(tmp_path):
    manager = build_workspace_manager(
        _settings(
            tmp_path,
            sandbox_backend="opensandbox",
            sandbox_domain="sandbox:8090",
            sandbox_image="python:3.12-slim-bookworm",
        )
    )

    assert isinstance(manager, PlatformOpenSandboxWorkspaceManager)
    assert manager._domain == "sandbox:8090"
    assert manager._image == "python:3.12-slim-bookworm"
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
uv run pytest tests/test_workspace_factory.py -v
```

Expected: FAIL，`agent_platform.workspace_factory` 不存在。

- [ ] **Step 3: 实现工厂**

创建 `backend/src/agent_platform/workspace_factory.py`：

```python
"""Select the workspace manager for the configured backend."""

from agentscope.app.workspace_manager import IsolationPolicy

from .config import Settings
from .sandbox_workspace import PlatformOpenSandboxWorkspaceManager
from .workspace_manager import SpacedLocalWorkspaceManager


def build_workspace_manager(settings: Settings):
    if settings.sandbox_backend == "opensandbox":
        return PlatformOpenSandboxWorkspaceManager(
            workspace_root=settings.workspace_dir,
            isolation=IsolationPolicy.PER_SESSION,
            image=settings.sandbox_image,
            api_key=settings.sandbox_api_key,
            domain=settings.sandbox_domain,
            protocol=settings.sandbox_protocol,
            request_timeout_seconds=settings.sandbox_request_timeout_seconds,
            timeout_seconds=settings.sandbox_timeout_seconds,
            gateway_port=settings.sandbox_gateway_port,
            mount_mode=settings.sandbox_mount_mode,
            volume_name=settings.sandbox_volume_name,
            volume_workspaces_subpath=settings.sandbox_volume_workspaces_subpath,
            host_workspace_root=settings.sandbox_host_workspace_root,
            ttl=settings.sandbox_ttl,
        )
    return SpacedLocalWorkspaceManager(
        basedir=settings.workspace_dir,
        isolation=IsolationPolicy.PER_SESSION,
    )
```

- [ ] **Step 4: 修改 runtime**

在 `backend/src/agent_platform/runtime.py`：

删除：

```python
from agentscope.app.workspace_manager import IsolationPolicy
```

删除：

```python
from .workspace_manager import SpacedLocalWorkspaceManager
```

新增：

```python
from .workspace_factory import build_workspace_manager
```

把 `create_app(...)` 中的：

```python
        workspace_manager=SpacedLocalWorkspaceManager(
            basedir=settings.workspace_dir,
            isolation=IsolationPolicy.PER_SESSION,
        ),
```

替换为：

```python
        workspace_manager=build_workspace_manager(settings),
```

- [ ] **Step 5: 运行测试确认通过**

Run:

```bash
cd backend
uv run pytest tests/test_workspace_factory.py tests/test_spaces_api.py -v
```

Expected: 工厂测试通过，现有空间 API 测试保持通过。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/workspace_factory.py backend/src/agent_platform/runtime.py backend/tests/test_workspace_factory.py
git commit -m "feat(sandbox): select workspace manager by backend"
```

---

### Task 5: 路径守卫下沉到 Manager

**Files:**
- Modify: `backend/src/agent_platform/middleware.py`
- Modify: `backend/src/agent_platform/routers/workspace_root.py`
- Test: `backend/tests/test_workspace_guard.py`

**Interfaces:**
- Consumes: `manager.file_root(user_id)`、`manager.is_file_path_allowed(user_id, workspace_id, path_value)`（Task 2/3）。
- Produces: 文件浏览的根路径与包含性判断完全由 Manager 决定；本地行为不变。

- [ ] **Step 1: 写失败的中间件测试**

新建 `backend/tests/test_workspace_guard.py`：

```python
from types import SimpleNamespace

from agent_platform.middleware import AuthMiddleware
from agent_platform.sandbox_workspace import PlatformOpenSandboxWorkspaceManager

WORKSPACE_ID = "a" * 32


class FakeStorage:
    async def get_session(self, user_id, agent_id, session_id):
        return SimpleNamespace(
            config=SimpleNamespace(workspace_id=WORKSPACE_ID)
        )


def _scope(manager, path_value=None):
    query = f"agent_id=agent-1&session_id=session-1"
    if path_value is not None:
        query += f"&path={path_value}"
    return {
        "type": "http",
        "query_string": query.encode("utf-8"),
        "app": SimpleNamespace(
            state=SimpleNamespace(
                storage=FakeStorage(),
                workspace_manager=manager,
            )
        ),
        "headers": [],
    }


def _middleware():
    return AuthMiddleware(
        app=lambda scope, receive, send: None,
        settings=None,
        session_factory=None,
    )


async def test_sandbox_guard_allows_mounted_paths(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    middleware = _middleware()
    user = {"id": "user-1"}

    assert await middleware._workspace_path_allowed(
        _scope(manager, f"/workspace/user-1/{WORKSPACE_ID}/notes.txt"), user
    )
    assert await middleware._workspace_path_allowed(
        _scope(manager, "../sibling/notes.txt"), user
    )


async def test_sandbox_guard_rejects_escapes(tmp_path):
    manager = PlatformOpenSandboxWorkspaceManager(
        workspace_root=str(tmp_path),
        domain="sandbox:8090",
    )
    middleware = _middleware()
    user = {"id": "user-1"}

    for path_value in (
        "/etc/passwd",
        "../../../../etc/passwd",
        "/workspace-evil/notes.txt",
    ):
        assert not await middleware._workspace_path_allowed(
            _scope(manager, path_value), user
        )
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
uv run pytest tests/test_workspace_guard.py -v
```

Expected: FAIL，中间件仍使用 `os.path.realpath` 处理 `/workspace` 路径。

- [ ] **Step 3: 修改中间件**

在 `backend/src/agent_platform/middleware.py` 中，把
`_workspace_path_allowed` 里从 `try:` 到 `return os.path.commonpath(...)` 的整段替换为：

```python
        try:
            return manager.is_file_path_allowed(
                user["id"],
                record.config.workspace_id,
                path_value,
            )
        except Exception:
            return False
```

同时删除文件顶部的 `import os`（该文件不再使用 `os`）。

- [ ] **Step 4: 修改文件根路由**

在 `backend/src/agent_platform/routers/workspace_root.py` 中，把返回语句改为：

```python
        "path": request.app.state.workspace_manager.file_root(user["id"]),
```

- [ ] **Step 5: 运行测试确认通过**

Run:

```bash
cd backend
uv run pytest tests/test_workspace_guard.py tests/test_spaces_api.py -v
```

Expected: 新增测试通过；`test_file_browsing_is_confined_to_the_user_directory` 等现有测试保持通过。

- [ ] **Step 6: 提交**

```bash
git add backend/src/agent_platform/middleware.py backend/src/agent_platform/routers/workspace_root.py backend/tests/test_workspace_guard.py
git commit -m "refactor(sandbox): delegate file path guard to workspace manager"
```

---

### Task 6: 空间删除生命周期 purge

**Files:**
- Modify: `backend/src/agent_platform/spaces.py`
- Test: `backend/tests/test_spaces_lifecycle.py`

**Interfaces:**
- Consumes: `manager.purge(workspace_id)`（Task 2/3）、`manager.close(workspace_id)`。
- Produces: `remove_space_dir` 在删除目录前先 purge 沙箱。

- [ ] **Step 1: 写失败的测试**

新建 `backend/tests/test_spaces_lifecycle.py`：

```python
from unittest.mock import AsyncMock

from agent_platform.config import Settings
from agent_platform.spaces import remove_space_dir, space_dir
from agent_platform.workspace_manager import SpacedLocalWorkspaceManager


async def test_remove_space_dir_purges_before_deleting(tmp_path):
    settings = Settings(
        workspace_dir=str(tmp_path / "workspaces"),
        data_dir=str(tmp_path / "data"),
    )
    manager = SpacedLocalWorkspaceManager(basedir=settings.workspace_dir)
    manager.purge = AsyncMock()
    space_id = "a" * 32
    space_dir(settings, "user-1", space_id).mkdir(parents=True)

    await remove_space_dir(manager, settings, "user-1", space_id)

    manager.purge.assert_awaited_once_with(space_id)
    assert not space_dir(settings, "user-1", space_id).exists()
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
cd backend
uv run pytest tests/test_spaces_lifecycle.py -v
```

Expected: FAIL，`purge` 未被调用。

- [ ] **Step 3: 修改 `remove_space_dir`**

在 `backend/src/agent_platform/spaces.py` 中，把：

```python
    await manager.close(space_id)
    for root in _space_roots(settings, user_id, space_id):
        shutil.rmtree(root, ignore_errors=True)
```

替换为：

```python
    await manager.close(space_id)
    await manager.purge(space_id)
    for root in _space_roots(settings, user_id, space_id):
        shutil.rmtree(root, ignore_errors=True)
```

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
cd backend
uv run pytest tests/test_spaces_lifecycle.py tests/test_spaces_api.py -v
```

Expected: 全部通过；删除空间后 `purge` 被调用一次。

- [ ] **Step 5: 提交**

```bash
git add backend/src/agent_platform/spaces.py backend/tests/test_spaces_lifecycle.py
git commit -m "feat(sandbox): purge sandbox when deleting a space"
```

---

### Task 7: 本地 compose profile 与配置

**Files:**
- Modify: `docker-compose.yml`
- Create: `docker/opensandbox/config.toml`
- Modify: `.env.example`
- Modify: `backend/.env.example`

**Interfaces:**
- Consumes: `SANDBOX_*` 配置项（Task 1）。
- Produces: `docker compose --profile sandbox up` 可启动 OpenSandbox server；backend 通过 `SANDBOX_DOMAIN` 连接。

- [ ] **Step 1: 写 server 配置**

创建 `docker/opensandbox/config.toml`：

```toml
# OpenSandbox server 本地开发配置。
# 生产环境必须设置 [server] api_key 并去掉 OPENSANDBOX_INSECURE_SERVER。

[server]
host = "0.0.0.0"
port = 8090

[proxy]
# server 在容器内，沙箱端口发布在宿主机上。
resolve_internal = false

[runtime]
type = "docker"
execd_image = "sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/execd:v1.1.0"

[store]
type = "sqlite"
path = "/root/.opensandbox/opensandbox.db"

[docker]
network_mode = "bridge"
# backend 通过该地址访问宿主机映射出来的沙箱端口。
host_ip = "host.docker.internal"
port_range_min = 40000
port_range_max = 60000
pids_limit = 4096

[ingress]
mode = "direct"
```

- [ ] **Step 2: 修改 compose**

在 `docker-compose.yml` 的 `services:` 中，紧接 `redis` 之后加入：

```yaml
  # ------------------------------------------------------------------
  # OpenSandbox（可选，--profile sandbox 启用）
  # ------------------------------------------------------------------
  opensandbox-server:
    profiles: ["sandbox"]
    image: sandbox-registry.cn-zhangjiakou.cr.aliyuncs.com/opensandbox/server:release-1.3.0
    environment:
      SANDBOX_CONFIG_PATH: /etc/opensandbox/config.toml
      # 本地不配置 api_key；非交互启动必须显式确认。
      OPENSANDBOX_INSECURE_SERVER: "YES"
    volumes:
      # server 通过宿主机的 Docker daemon 创建沙箱容器。
      - /var/run/docker.sock:/var/run/docker.sock
      - opensandbox_state:/root/.opensandbox
      - ./docker/opensandbox/config.toml:/etc/opensandbox/config.toml:ro
    extra_hosts:
      - "host.docker.internal:host-gateway"
    ports:
      - "${SANDBOX_SERVER_PORT:-8090}:8090"
    restart: unless-stopped
```

在 `backend` 服务的 `environment:` 末尾加入：

```yaml
      # OpenSandbox 沙箱后端；默认 local，保持现有行为。
      SANDBOX_BACKEND: ${SANDBOX_BACKEND:-local}
      SANDBOX_DOMAIN: ${SANDBOX_DOMAIN:-opensandbox-server:8090}
      SANDBOX_PROTOCOL: ${SANDBOX_PROTOCOL:-http}
      SANDBOX_API_KEY: ${SANDBOX_API_KEY:-}
      SANDBOX_IMAGE: ${SANDBOX_IMAGE:-python:3.11-slim}
      SANDBOX_MOUNT_MODE: ${SANDBOX_MOUNT_MODE:-pvc}
      SANDBOX_VOLUME_NAME: ${SANDBOX_VOLUME_NAME:-agent-platform-backend-data}
      SANDBOX_VOLUME_WORKSPACES_SUBPATH: ${SANDBOX_VOLUME_WORKSPACES_SUBPATH:-workspaces}
      SANDBOX_TIMEOUT_SECONDS: ${SANDBOX_TIMEOUT_SECONDS:-1800}
      SANDBOX_TTL: ${SANDBOX_TTL:-3600}
```

并在 `backend` 服务中加入：

```yaml
    extra_hosts:
      - "host.docker.internal:host-gateway"
```

在文件末尾的 `volumes:` 中追加：

```yaml
  opensandbox_state:
```

- [ ] **Step 3: 补充根目录 `.env.example`**

在“镜像构建”段之前加入：

```bash
# ------------------------------------------------------------
# OpenSandbox 沙箱（可选）
# ------------------------------------------------------------
# local：工具在 backend 进程内执行（默认，保持现状）。
# opensandbox：工具在隔离容器内执行，需要 --profile sandbox 启动 server。
SANDBOX_BACKEND=local
# OpenSandbox server 地址（不是沙箱容器地址）。compose 内用服务名。
SANDBOX_DOMAIN=opensandbox-server:8090
SANDBOX_PROTOCOL=http
# 生产环境必须设置；本地留空并依赖 OPENSANDBOX_INSECURE_SERVER=YES。
SANDBOX_API_KEY=
# 沙箱基础镜像，必须能被 OpenSandbox server 所在 Docker 拉取或已存在。
# 本机 Docker Hub 不可达时，可改为已有的 python:3.12-slim-bookworm。
SANDBOX_IMAGE=python:3.11-slim
# pvc：挂 Docker 命名卷（本地推荐）；host：挂宿主机路径（远程）。
SANDBOX_MOUNT_MODE=pvc
SANDBOX_VOLUME_NAME=agent-platform-backend-data
SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
SANDBOX_TIMEOUT_SECONDS=1800
SANDBOX_TTL=3600
# host 模式下的沙箱宿主机工作区根目录。
SANDBOX_HOST_WORKSPACE_ROOT=
```

- [ ] **Step 4: 补充 `backend/.env.example`**

在“运行数据目录”段之后加入：

```bash
# ------------------------------------------------------------
# OpenSandbox 沙箱（可选）
# ------------------------------------------------------------
SANDBOX_BACKEND=local
SANDBOX_DOMAIN=opensandbox-server:8090
SANDBOX_PROTOCOL=http
SANDBOX_API_KEY=
SANDBOX_IMAGE=python:3.11-slim
SANDBOX_MOUNT_MODE=pvc
SANDBOX_VOLUME_NAME=agent-platform-backend-data
SANDBOX_VOLUME_WORKSPACES_SUBPATH=workspaces
SANDBOX_HOST_WORKSPACE_ROOT=
SANDBOX_TIMEOUT_SECONDS=1800
SANDBOX_TTL=3600
```

- [ ] **Step 5: 校验 compose 语法**

Run:

```bash
docker compose config >/dev/null
docker compose --profile sandbox config >/dev/null
```

Expected: 两条命令均返回 exit code 0，无 TOML/YAML 报错。

- [ ] **Step 6: 提交**

```bash
git add docker-compose.yml docker/opensandbox/config.toml .env.example backend/.env.example
git commit -m "chore(sandbox): add local opensandbox compose profile"
```

---

### Task 8: 集成测试与文档

**Files:**
- Modify: `backend/pyproject.toml`
- Create: `backend/tests/test_sandbox_integration.py`
- Create: `backend/scripts/verify_opensandbox.py`
- Modify: `docs/operations/opensandbox-integration-plan.md`

**Interfaces:**
- Consumes: 全部前序任务。
- Produces: 带 dev 依赖时运行的 pytest 集成测试；生产镜像内可直接运行的验收脚本；运维文档更新为“Phase 1 已实施”。

- [ ] **Step 1: 注册 integration marker**

在 `backend/pyproject.toml` 的 `[tool.pytest.ini_options]` 中追加：

```toml
markers = [
  "integration: tests that need a running OpenSandbox server",
]
```

- [ ] **Step 2: 写集成测试**

创建 `backend/tests/test_sandbox_integration.py`：

```python
import os
import shutil
from pathlib import Path

import pytest

from agent_platform.config import Settings
from agent_platform.workspace_factory import build_workspace_manager

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        os.environ.get("SANDBOX_INTEGRATION") != "1",
        reason="set SANDBOX_INTEGRATION=1 with a running OpenSandbox server",
    ),
]


async def test_sandbox_roundtrip_with_mounted_workspace():
    settings = Settings()
    assert settings.sandbox_backend == "opensandbox"

    manager = build_workspace_manager(settings)
    user_id = "integration-user"
    workspace_id = "a" * 32
    host_root = Path(settings.workspace_dir) / user_id

    try:
        workspace = await manager.get_workspace(
            user_id,
            "integration-agent",
            "integration-session",
            workspace_id,
        )
        backend = workspace.get_backend()
        sandbox_path = f"/workspace/{workspace_id}/roundtrip.txt"

        await backend.write_file(sandbox_path, b"from-sandbox")
        assert (
            host_root / workspace_id / "roundtrip.txt"
        ).read_text(encoding="utf-8") == "from-sandbox"
        assert await backend.read_file(sandbox_path) == b"from-sandbox"
    finally:
        await manager.purge(workspace_id)
        shutil.rmtree(host_root, ignore_errors=True)
```

- [ ] **Step 3: 写容器内验收脚本**

生产镜像只安装运行依赖（没有 pytest），所以再提供一个可直接用
`python` 执行的脚本，新建 `backend/scripts/verify_opensandbox.py`：

```python
"""Phase 1 OpenSandbox 验收脚本（在 backend 容器内运行）。

    docker compose exec -e SANDBOX_BACKEND=opensandbox \\
      backend python scripts/verify_opensandbox.py
"""

import asyncio
import shutil
from pathlib import Path

from agent_platform.config import Settings
from agent_platform.workspace_factory import build_workspace_manager


async def main() -> None:
    settings = Settings()
    assert settings.sandbox_backend == "opensandbox", (
        "set SANDBOX_BACKEND=opensandbox before running"
    )

    manager = build_workspace_manager(settings)
    user_id = "integration-user"
    workspace_id = "a" * 32
    host_root = Path(settings.workspace_dir) / user_id

    try:
        workspace = await manager.get_workspace(
            user_id,
            "integration-agent",
            "integration-session",
            workspace_id,
        )
        backend = workspace.get_backend()
        sandbox_path = f"/workspace/{workspace_id}/roundtrip.txt"

        await backend.write_file(sandbox_path, b"from-sandbox")
        host_file = host_root / workspace_id / "roundtrip.txt"
        assert host_file.read_text(encoding="utf-8") == "from-sandbox"
        assert await backend.read_file(sandbox_path) == b"from-sandbox"
        print(f"OK: {host_file}")
    finally:
        await manager.purge(workspace_id)
        shutil.rmtree(host_root, ignore_errors=True)


if __name__ == "__main__":
    asyncio.run(main())
```

- [ ] **Step 4: 启动本地沙箱环境**

Run:

```bash
# 本地 Docker Hub 不可达时，先确认 SANDBOX_IMAGE 指向已有镜像。
docker compose --profile sandbox up -d --build
```

Expected: `backend`、`opensandbox-server` 均启动；`docker compose ps` 显示 `running`。

- [ ] **Step 5: 运行容器内验收脚本**

Run:

```bash
docker compose exec \
  -e SANDBOX_BACKEND=opensandbox \
  backend \
  python scripts/verify_opensandbox.py
```

Expected: 打印 `OK: /app/data/workspaces/integration-user/.../roundtrip.txt`。

- [ ] **Step 6: （可选）在带 dev 依赖的环境运行 pytest 集成测试**

Run:

```bash
cd backend
SANDBOX_INTEGRATION=1 SANDBOX_BACKEND=opensandbox \
  uv run pytest tests/test_sandbox_integration.py -m integration -v -s
```

Expected: PASS。该命令要求 `workspace_dir` 与 OpenSandbox server 能看到同一份存储；
在 compose 生产镜像里优先使用 Step 3 的脚本。

- [ ] **Step 7: 更新运维文档状态**

在 `docs/operations/opensandbox-integration-plan.md`：

1. 把文件头部的 `> 状态：方案（未实施）` 改为
   `> 状态：Phase 1 已实施（本地 pvc 模式）`。

2. 在“6. 实施阶段”的 Phase 1 段落末尾追加以下正文（不要嵌套代码围栏）：

```text
Phase 1 操作步骤：

1. 在 .env 设置 SANDBOX_BACKEND=opensandbox；本机 Docker Hub 不可达时
   同时设置 SANDBOX_IMAGE=python:3.12-slim-bookworm。
2. 启动：docker compose --profile sandbox up -d --build
3. 验收：docker compose exec -e SANDBOX_BACKEND=opensandbox backend
   python scripts/verify_opensandbox.py
```

- [ ] **Step 8: 运行完整单元测试**

Run:

```bash
cd backend
uv run pytest -m "not integration" -v
```

Expected: 全部通过。

- [ ] **Step 9: 提交**

```bash
git add backend/pyproject.toml backend/tests/test_sandbox_integration.py backend/scripts/verify_opensandbox.py docs/operations/opensandbox-integration-plan.md
git commit -m "test(sandbox): add integration coverage and runbook"
```

---

## Self-Review Notes

- Spec 覆盖：依赖/配置（Task 1）、路径映射与守卫（Task 2/3/5）、卷挂载（Task 3）、生命周期 purge（Task 6）、本地 compose（Task 7）、集成验收（Task 8）均有对应任务。
- 明确不做：远程 host/NFS/TLS 实机、预构建镜像、bypass gate、临时会话删除 purge；与 spec 的“非目标”一致。
- 已知取舍：host 模式代码保留但只测 pvc；默认镜像 `python:3.11-slim`，本机联调需覆盖为本地已有镜像。

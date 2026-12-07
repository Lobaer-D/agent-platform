"""OpenSandbox-backed workspace manager with a mounted user workspace root.

AgentScope 2.0.12 ships OpenSandboxWorkspace/Manager but does not expose
``volumes`` on sandbox creation. This module adds the smallest possible
subclass that mounts ``<workspaces>/<user_id>`` at ``/workspace`` so the
agent reads and writes the platform's workspace data.
"""

import hashlib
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


def mounted_volume_name(user_id: str, workspace_id: str) -> str:
    """Deterministic Docker volume name within OpenSandbox's 63-char limit."""
    digest = hashlib.sha256(
        f"{user_id}:{workspace_id}".encode("utf-8")
    ).hexdigest()
    return f"ws-{digest[:32]}"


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
                name=mounted_volume_name(self.user_id, self.workspace_id),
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
        # ``workspaces/<user>`` is the volume subPath mounted at
        # ``/workspace``, so the user component must not be repeated here.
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
        # Drop the leading user component: ``workspaces/<user>`` is already
        # the mounted volume root, so the sandbox path starts at the space.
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
            volume_subpath=posixpath.join(
                self._volume_workspaces_subpath, user_id
            ),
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
                try:
                    await manager.kill_sandbox(info.id)
                except Exception:
                    logger.exception(
                        "Failed to kill sandbox %s for workspace %s",
                        info.id,
                        workspace_id,
                    )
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

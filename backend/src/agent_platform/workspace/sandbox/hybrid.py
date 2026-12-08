"""WeKnora-style hybrid workspace.

MCP clients and skills stay in the backend process, exactly like a
plain :class:`~agentscope.workspace.LocalWorkspace`. Only the builtin
file/shell tools are bound to a lazily provisioned OpenSandbox, so a
chat-only turn never creates a sandbox.

The sandbox mounts the shared user volume at the same absolute path the
backend sees (see ``PlatformOpenSandboxWorkspaceManager``), which means
``workdir``, ``cwd`` and the absolute paths used by Read/Write are valid
in both processes without translation.
"""

import logging

from agentscope.tool import BackendBase, ExecResult
from agentscope.workspace import LocalWorkspace

from .workspace import MountedOpenSandboxWorkspace

logger = logging.getLogger(__name__)


class LazySandboxBackend(BackendBase):
    """Backend proxy that provisions the sandbox on first tool I/O."""

    def __init__(self, sandbox: MountedOpenSandboxWorkspace) -> None:
        self._sandbox = sandbox

    async def _real(self) -> BackendBase:
        await self._sandbox.ensure_sandbox()
        backend = self._sandbox.get_backend()
        if backend is self:
            raise RuntimeError("Sandbox backend is not ready")
        return backend

    async def exec_shell(
        self,
        command: list[str],
        *,
        cwd: str | None = None,
        timeout: float | None = None,
    ) -> ExecResult:
        backend = await self._real()
        return await backend.exec_shell(command, cwd=cwd, timeout=timeout)

    async def read_file(self, path: str) -> bytes:
        backend = await self._real()
        return await backend.read_file(path)

    async def write_file(self, path: str, data: bytes) -> None:
        backend = await self._real()
        await backend.write_file(path, data)


class HybridOpenSandboxWorkspace(LocalWorkspace):
    """Local workspace with a lazily created sandbox execution backend.

    Attributes:
        local_first: Signals to :class:`WorkspacePreparer` that preset
            MCPs/skills must be applied locally instead of provisioning
            the sandbox first.
    """

    #: Preset preparation must not call ``ensure_initialized``.
    local_first = True

    def __init__(
        self,
        *,
        workdir: str,
        local_user_root: str,
        sandbox: MountedOpenSandboxWorkspace,
        **kwargs,
    ) -> None:
        super().__init__(workdir=workdir, **kwargs)
        # Used by WorkspacePreparer's shared-skill install path, which
        # writes straight into the volume instead of through a gateway.
        self.local_dir = self.workdir
        self.local_user_root = local_user_root
        self._sandbox_workspace = sandbox
        self._sandbox_backend = LazySandboxBackend(sandbox)

    async def list_tools(self) -> list:
        """Bind builtin tools to the lazy sandbox backend.

        File browsing APIs keep using the inherited local backend; only
        model-facing tools are sandboxed.
        """
        from agentscope.tool import Bash, Edit, Glob, Grep, Read, Write

        backend = self._sandbox_backend
        return [
            Bash(cwd=self.workdir, backend=backend),
            Edit(backend=backend),
            Glob(
                backend=backend,
                glob_helper_path=self._sandbox_workspace._glob_helper_path,
            ),
            Grep(backend=backend),
            Read(backend=backend),
            Write(backend=backend),
        ]

    async def ensure_sandbox(self) -> None:
        """Provision the execution sandbox without touching local state."""
        await self._sandbox_workspace.ensure_sandbox()

    async def ensure_initialized(self) -> None:
        """Compatibility hook used by prewarm/explicit callers.

        In hybrid mode "initialized" still means "local workspace ready";
        acquiring the sandbox is opt-in via :meth:`ensure_sandbox`.
        """
        await self._sandbox_workspace.ensure_sandbox()

    async def ensure_healthy(self) -> None:
        """Probe the sandbox only when it has been created."""
        await self._sandbox_workspace.ensure_healthy()

    @property
    def sandbox_id(self) -> str | None:
        return self._sandbox_workspace.sandbox_id

    @property
    def is_sandbox_ready(self) -> bool:
        return self._sandbox_workspace.sandbox_id is not None

    async def list_skills(self, *, agent_id: str | None = None):
        """Skills are local; no sandbox needed."""
        return await super().list_skills(agent_id=agent_id)

    async def close(self) -> None:
        """Close local MCP sessions, then pause the sandbox if present."""
        try:
            await super().close()
        finally:
            await self._sandbox_workspace.close()

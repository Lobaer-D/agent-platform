"""OpenSandbox-backed workspace manager with a mounted user workspace root.

AgentScope 2.0.12 ships OpenSandboxWorkspace/Manager but does not expose
``volumes`` on sandbox creation. This module adds the smallest possible
subclass that mounts ``<workspaces>/<user_id>`` at ``/workspace`` so the
agent reads and writes the platform's workspace data.
"""

import asyncio
import hashlib
import inspect
import logging
import os
import posixpath
import re
import shutil
import time
from datetime import timedelta
from typing import TYPE_CHECKING, Any, Literal

from agentscope.app.workspace_manager import (
    IsolationPolicy,
    OpenSandboxWorkspaceManager,
)
from agentscope.tool import BackendBase, ExecResult
from agentscope.workspace import OpenSandboxBackend, OpenSandboxWorkspace
from agentscope.workspace._opensandbox._constants import (
    METADATA_WORKSPACE_ID_KEY,
    SANDBOX_WORKDIR,
)

from ...db.models import utcnow
from .admission import SandboxAdmission
from .lease import SandboxLease
from .metrics import sandbox_metrics
from ..manager import (
    SHARED_WORKSPACE_ID,
    TEMPORARY_WORKSPACE_PREFIX,
    validate_component,
    workspace_parts,
)

if TYPE_CHECKING:
    from .assignments import SandboxAssignmentStore
    from ..preparation import WorkspacePreparer

logger = logging.getLogger(__name__)

MOUNT_PATH = SANDBOX_WORKDIR
CACHE_MOUNT_PATH = "/root/.cache"


def mounted_volume_name(user_id: str, workspace_id: str) -> str:
    """Deterministic Docker volume name within OpenSandbox's 63-char limit."""
    digest = hashlib.sha256(
        f"{user_id}:{workspace_id}".encode("utf-8")
    ).hexdigest()
    return f"ws-{digest[:32]}"


def mounted_cache_volume_name(user_id: str, workspace_id: str) -> str:
    """Volume identifier for the shared cache mount in one sandbox."""
    digest = hashlib.sha256(
        f"cache:{user_id}:{workspace_id}".encode("utf-8")
    ).hexdigest()
    return f"cache-{digest[:32]}"


_METADATA_VALUE_RE = re.compile(
    r"[A-Za-z0-9](?:[A-Za-z0-9._-]{0,61}[A-Za-z0-9])?"
)


def sandbox_metadata_workspace_id(workspace_id: str) -> str:
    """Return a metadata-safe workspace id.

    OpenSandbox metadata values must start and end with an
    alphanumeric character, so the shared per-user workspace id
    ``_shared`` is rejected. Encode only invalid ids; valid ids keep
    their historical value so existing sandboxes remain attachable.
    """
    if _METADATA_VALUE_RE.fullmatch(workspace_id):
        return workspace_id
    digest = hashlib.sha256(workspace_id.encode("utf-8")).hexdigest()
    return f"ws-{digest[:32]}"


class LazyOpenSandboxBackend(BackendBase):
    """Backend proxy that provisions the sandbox on first real I/O.

    AgentScope builds the builtin tools (Bash/Read/Write/...) and the
    system prompt before a turn executes. Binding those tools to a live
    sandbox would force creation even for turns that never touch the
    filesystem. This proxy implements the three ``BackendBase``
    primitives and resolves the real backend only when a tool actually
    runs a command or reads/writes a file.
    """

    def __init__(self, workspace: "MountedOpenSandboxWorkspace") -> None:
        self._workspace = workspace

    async def _real(self) -> BackendBase:
        await self._workspace.ensure_initialized()
        return self._workspace.get_backend()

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
        cache_volume_name: str = "",
        cache_subpath: str = "",
        cache_mount_path: str = CACHE_MOUNT_PATH,
        cache_host_path: str = "",
        local_dir: str = "",
        local_user_root: str = "",
        # ``hybrid`` mode: mount the user root at the same absolute path
        # the backend uses and run tools with the backend's workdir, so
        # no path translation is needed between local and sandbox.
        mount_path: str = "",
        sandbox_workdir: str = "",
        find_metadata: dict[str, str] | None = None,
        lifetime_seconds: int = 86400,
        admission: SandboxAdmission | None = None,
        lease: SandboxLease | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.user_id = user_id
        # OpenSandbox's create ``timeout`` is the maximum sandbox
        # lifetime, not a readiness budget. Keep it separate from the
        # (much shorter) resume/connect timeout.
        self.lifetime_seconds = lifetime_seconds
        self._init_lock = asyncio.Lock()
        self._lazy_backend: LazyOpenSandboxBackend | None = None
        self._last_health_check = 0.0
        self._last_renew = 0.0
        self._assignment_store: "SandboxAssignmentStore | None" = None
        self._admission = admission
        self._lease = lease
        # Backend-side directories on the same filesystem the sandbox
        # mounts. Used to install preset skills without streaming them
        # through the gateway; empty when the volume is not shared.
        self.local_dir = local_dir
        self.local_user_root = local_user_root
        self.mount_mode = mount_mode
        self.volume_name = volume_name
        self.volume_subpath = volume_subpath
        self.host_path = host_path
        self.cache_volume_name = cache_volume_name
        self.cache_subpath = cache_subpath
        self.cache_mount_path = cache_mount_path
        self.cache_host_path = cache_host_path
        self.mount_path = mount_path or MOUNT_PATH
        self.workdir = (
            sandbox_workdir
            or posixpath.join(SANDBOX_WORKDIR, workspace_subpath)
        )
        # Restrict reattachment to sandboxes created by the same runtime
        # model. ``full`` keeps the upstream filter for backward
        # compatibility with sandboxes created before this switch.
        self.find_metadata = dict(find_metadata or {})

    def set_assignment_store(self, store: "SandboxAssignmentStore") -> None:
        """Attach the runtime-state repository used by this workspace."""
        self._assignment_store = store

    async def _set_assignment_state(self, state: str, **kwargs) -> None:
        if self._assignment_store is None:
            return
        await self._assignment_store.set_state(
            self.workspace_id,
            state,
            **kwargs,
        )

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

        volumes = [
            Volume(
                name=mounted_volume_name(self.user_id, self.workspace_id),
                mount_path=self.mount_path,
                sub_path=sub_path,
                read_only=False,
                **backend,
            )
        ]

        cache_volume = self._cache_volume()
        if cache_volume is not None:
            volumes.append(cache_volume)
        return volumes

    def _cache_volume(self):
        """Shared npm/pip/uv cache mount, when configured."""
        from opensandbox.models.sandboxes import Host, PVC, Volume

        if self.mount_mode == "pvc":
            if not self.cache_volume_name or not self.cache_subpath:
                return None
            backend = {"pvc": PVC(claim_name=self.cache_volume_name)}
            sub_path = self.cache_subpath
        elif self.mount_mode == "host":
            if not self.cache_host_path:
                return None
            backend = {"host": Host(path=self.cache_host_path)}
            sub_path = None
        else:
            return None

        return Volume(
            name=mounted_cache_volume_name(self.user_id, self.workspace_id),
            mount_path=self.cache_mount_path,
            sub_path=sub_path,
            read_only=False,
            **backend,
        )

    async def _create_sandbox(self):
        """Create a sandbox with the workspace volume mounted."""
        from opensandbox import Sandbox

        kwargs: dict = {
            "image": self.image,
            "connection_config": self._connection_config(),
            "metadata": {
                **self.sandbox_metadata,
                METADATA_WORKSPACE_ID_KEY: sandbox_metadata_workspace_id(
                    self.workspace_id
                ),
            },
            "timeout": timedelta(seconds=self.lifetime_seconds),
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

    async def _find_existing_sandbox(self):
        """Find a sandbox created by this runtime model.

        ``hybrid`` mode uses the same workspace id as ``full`` mode,
        but mounts the volume at a different path. Matching on the
        runtime marker prevents reattaching an incompatible sandbox
        after switching modes.
        """
        if not self.find_metadata:
            return await super()._find_existing_sandbox()

        from opensandbox import SandboxManager
        from opensandbox.models.sandboxes import SandboxFilter, SandboxState

        manager = await SandboxManager.create(
            connection_config=self._connection_config(),
        )
        sandbox_filter = SandboxFilter(
            states=[SandboxState.RUNNING, SandboxState.PAUSED],
            metadata={
                METADATA_WORKSPACE_ID_KEY: sandbox_metadata_workspace_id(
                    self.workspace_id
                ),
                **self.find_metadata,
            },
        )
        try:
            infos = await manager.list_sandbox_infos(sandbox_filter)
        finally:
            try:
                await manager.close()
            except Exception:  # noqa: BLE001
                logger.warning(
                    "OpenSandbox manager close failed",
                    exc_info=True,
                )
        candidates = infos.sandbox_infos
        if not candidates:
            return None
        candidates.sort(key=lambda item: item.created_at, reverse=True)
        return candidates[0]

    async def _provision_backend(self) -> None:
        """Provision the sandbox without starting the MCP gateway.

        Unlike the upstream implementation, the backend is bound to the
        workspace workdir (which equals the local path in ``hybrid``
        mode) rather than the sandbox root.
        """
        existing = await self._find_existing_sandbox()
        if existing is not None:
            self._sandbox = await self._attach_existing_sandbox(existing)
        else:
            self._sandbox = await self._create_sandbox()
        await self._wait_until_running()
        self._backend = OpenSandboxBackend(self._sandbox, self.workdir)
        # The Glob tool needs its helper inside the backend; images with
        # a pre-baked AgentScope runtime already have it, a bare base
        # image does not.
        helper = self._glob_helper_path
        if not await self._backend.file_exists(helper):
            from agentscope.workspace._sandboxed_base import (
                _read_glob_helper_bytes,
            )

            await self._backend.write_file(
                helper,
                _read_glob_helper_bytes(),
            )

    async def _attach_existing_sandbox(self, info):
        """Connect or resume with the short readiness budget.

        The inherited implementation uses ``timeout_seconds`` for
        ``resume_timeout`` / ``connect_timeout`` too. Those are
        readiness budgets, not the sandbox lifetime, so keep them
        separate from ``lifetime_seconds``.
        """
        from opensandbox import Sandbox

        state = info.status.state.lower()
        ready_timeout = timedelta(seconds=self.timeout_seconds)
        if state == "paused":
            return await Sandbox.resume(
                sandbox_id=info.id,
                connection_config=self._connection_config(),
                resume_timeout=ready_timeout,
            )
        if state == "running":
            return await Sandbox.connect(
                sandbox_id=info.id,
                connection_config=self._connection_config(),
                connect_timeout=ready_timeout,
            )
        raise RuntimeError(
            f"OpenSandbox sandbox {info.id!r} is not attachable "
            f"(state={state!r})",
        )

    def get_backend(self) -> BackendBase:
        """Return the real backend, or a lazy proxy before provisioning.

        AgentScope's builtin tools are constructed before a turn runs.
        Handing them this proxy means a chat-only turn never creates a
        sandbox; the first real command/file operation provisions it.
        """
        if self._backend is not None:
            return self._backend
        if self._lazy_backend is None:
            self._lazy_backend = LazyOpenSandboxBackend(self)
        return self._lazy_backend

    async def ensure_initialized(self) -> None:
        """Provision the full sandbox (gateway + MCP + skills) once."""
        if self.is_alive:
            return
        async with self._init_lock:
            if self.is_alive:
                return
            await self._provision(self.initialize)

    async def ensure_sandbox(self) -> None:
        """Provision a bare execution sandbox once.

        Used by ``hybrid`` mode: no workspace layout, gateway, MCP or
        skill setup. The caller only needs ``exec_shell`` / file I/O.
        """
        if self._sandbox is not None and self._backend is not None:
            return
        async with self._init_lock:
            if self._sandbox is not None and self._backend is not None:
                return
            await self._provision(self._provision_backend)

    async def _provision(self, provision) -> None:
        """Run ``provision`` under lease, admission and metrics."""
        lease_token = None
        if self._lease is not None:
            lease_token = await self._lease.acquire(self.workspace_id)
        try:
            if self._admission is not None:
                await self._admission.acquire(
                    user_id=self.user_id,
                    workspace_id=self.workspace_id,
                )
            started = time.monotonic()
            try:
                await self._set_assignment_state("creating")
                await provision()
            except Exception:
                sandbox_metrics.inc("sandbox.initialize.failure")
                await self._set_assignment_state("failed")
                raise
            else:
                sandbox_metrics.inc("sandbox.initialize.success")
            finally:
                sandbox_metrics.observe(
                    "sandbox.initialize",
                    time.monotonic() - started,
                )
                if self._admission is not None:
                    await self._admission.release(self.workspace_id)
            await self._set_assignment_state(
                "running",
                sandbox_id=self.sandbox_id,
                expires_at=utcnow()
                + timedelta(seconds=self.lifetime_seconds),
            )
            await self._renew_lifetime()
        finally:
            if lease_token is not None and self._lease is not None:
                await self._lease.release(
                    self.workspace_id,
                    lease_token,
                )

    async def close(self) -> None:
        """Pause the sandbox and record the paused state."""
        had_sandbox = self._sandbox is not None
        sandbox_id = self.sandbox_id if had_sandbox else None
        await super().close()
        if had_sandbox:
            sandbox_metrics.inc("sandbox.pause")
            # Keep the id: a paused sandbox still exists server-side and
            # can be resumed via metadata, so operators can find it.
            await self._set_assignment_state("paused", sandbox_id=sandbox_id)

    async def _renew_lifetime(self) -> None:
        """Extend the server-side expiration after create/resume."""
        sandbox = self._sandbox
        renew = getattr(sandbox, "renew", None)
        if renew is None:
            return
        now = time.monotonic()
        interval = max(60.0, self.lifetime_seconds / 3.0)
        if now - self._last_renew < interval:
            return
        self._last_renew = now
        try:
            await renew(timedelta(seconds=self.lifetime_seconds))
        except Exception:
            logger.warning(
                "Failed to renew sandbox lifetime for %s",
                self.workspace_id,
                exc_info=True,
            )

    async def ensure_healthy(self) -> None:
        """Probe a live sandbox cheaply; raise when it is gone.

        Called on cache hits. A sandbox can disappear after an
        OpenSandbox server restart or server-side expiration, while
        the process cache still holds a handle. Throttled so a normal
        turn does not pay an extra RPC every time.
        """
        if self._sandbox is None or self._backend is None:
            return
        now = time.monotonic()
        if now - self._last_health_check < 30.0:
            return
        self._last_health_check = now
        probe = getattr(self._sandbox, "is_running", None)
        if probe is not None:
            result = probe()
            if inspect.isawaitable(result):
                result = await result
            if not result:
                raise RuntimeError(
                    f"OpenSandbox sandbox for {self.workspace_id} is gone",
                )
        await self._renew_lifetime()

    async def list_skills(self, *, agent_id: str | None = None):
        """Do not provision a sandbox just to enumerate skill files.

        A cold workspace has no skills installed yet. Presets that
        actually declare skills initialize the sandbox eagerly in
        ``WorkspacePreparer``, so the normal path still sees them.
        """
        if not self.is_alive:
            return []
        return await super().list_skills(agent_id=agent_id)


class PlatformOpenSandboxWorkspaceManager(OpenSandboxWorkspaceManager):
    """Manager that maps platform workspaces into OpenSandbox volumes."""

    _workspace_preparer: "WorkspacePreparer | None" = None
    _assignment_store: "SandboxAssignmentStore | None" = None

    def set_workspace_preparer(self, preparer: "WorkspacePreparer") -> None:
        """Attach the lazy preset installer used on first access."""
        self._workspace_preparer = preparer

    def set_assignment_store(
        self,
        store: "SandboxAssignmentStore",
    ) -> None:
        """Attach the runtime-state repository."""
        self._assignment_store = store
        self._admission.set_store(store)

    def __init__(
        self,
        *,
        workspace_root: str,
        isolation: IsolationPolicy = IsolationPolicy.PER_SESSION,
        image: str = "python:3.11-slim",
        image_digest: str = "",
        image_rollout: Literal[
            "manual", "new_session", "next_turn"
        ] = "new_session",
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
        cache_volume_name: str = "agent-platform-sandbox-cache",
        cache_subpath: str = "users",
        cache_mount_path: str = CACHE_MOUNT_PATH,
        cache_dir: str = "./data/sandbox-cache",
        host_cache_root: str = "",
        ttl: float = 3600.0,
        lazy_create: bool = True,
        runtime_mode: Literal["full", "hybrid"] = "full",
        lifetime_seconds: int = 86400,
        per_user_shared: bool = False,
        prewarm_enabled: bool = True,
        prewarm_max_concurrency: int = 2,
        max_running_per_user: int = 0,
        max_running_global: int = 0,
        create_max_concurrency: int = 4,
        resource: dict[str, str] | None = None,
        network_policy: Any | None = None,
        lease: SandboxLease | None = None,
    ) -> None:
        if mount_mode == "host" and not host_workspace_root:
            raise ValueError(
                "sandbox_host_workspace_root is required for host mounts"
            )
        # ``hybrid`` works with both mount modes:
        # - pvc: backend and sandbox mount the same named volume;
        # - host: sandbox bind-mounts the remote host directory, while the
        #   backend reaches the same directory through a shared filesystem
        #   (for example NFS). ``host_workspace_root`` is the remote host
        #   path, while the sandbox mount path stays the backend's local
        #   path so Read/Write/Bash see identical absolute paths.
        self._runtime_mode = runtime_mode
        self._workspace_root = workspace_root
        self._image_digest = image_digest
        self._image_rollout = image_rollout
        self._rollout_lock = asyncio.Lock()
        self._mount_mode = mount_mode
        self._volume_name = volume_name
        self._volume_workspaces_subpath = volume_workspaces_subpath.strip("/")
        self._host_workspace_root = host_workspace_root.rstrip("/\\")
        self._cache_volume_name = cache_volume_name
        self._cache_subpath = cache_subpath.strip("/")
        self._cache_mount_path = cache_mount_path
        self._cache_dir = cache_dir
        self._host_cache_root = host_cache_root.rstrip("/\\")
        self._lazy_create = lazy_create
        self._lifetime_seconds = lifetime_seconds
        self._per_user_shared = per_user_shared
        self._prewarm_enabled = prewarm_enabled
        self._prewarm_tasks: set[asyncio.Task] = set()
        self._prewarm_semaphore = asyncio.Semaphore(
            max(1, prewarm_max_concurrency)
        )
        self._admission = SandboxAdmission(
            max_per_user=max_running_per_user,
            max_global=max_running_global,
            max_concurrency=create_max_concurrency,
        )
        self._lease = lease
        super().__init__(
            isolation=isolation,
            image=image,
            api_key=api_key,
            domain=domain,
            protocol=protocol,
            request_timeout_seconds=request_timeout_seconds,
            timeout_seconds=timeout_seconds,
            gateway_port=gateway_port,
            resource=resource,
            network_policy=network_policy,
            ttl=ttl,
        )

    async def assign_workspace_id(
        self,
        *,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> str:
        """Return the shared id in per-user mode, else delegate upstream.

        Session creation normally passes an explicit id; this override
        also covers raw AgentScope session routes that leave it unset.
        """
        if self._per_user_shared:
            return SHARED_WORKSPACE_ID
        return await super().assign_workspace_id(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
        )

    def schedule_prewarm(
        self,
        *,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str,
    ) -> None:
        """Warm the shared sandbox after a session is created.

        Only ``per_user`` mode has a stable, pre-warmable target: the
        ``_shared`` workspace is keyed by user, so the sandbox can be
        created before the first chat turn. In ``per_session`` mode the
        id is minted per session and the volume subpath is unknown
        until the session exists, so there is nothing safe to pre-build.
        """
        if self._runtime_mode != "full":
            # ``hybrid`` mode deliberately keeps the sandbox cold until
            # the first builtin tool call; pre-warming would defeat it.
            return
        if not self._prewarm_enabled or not self._per_user_shared:
            return
        if workspace_id != SHARED_WORKSPACE_ID:
            return
        task = asyncio.create_task(
            self._prewarm_shared(user_id, agent_id, session_id)
        )
        self._prewarm_tasks.add(task)
        task.add_done_callback(self._prewarm_tasks.discard)

    async def _prewarm_shared(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> None:
        try:
            async with self._prewarm_semaphore:
                workspace = await self.get_workspace(
                    user_id,
                    agent_id,
                    session_id,
                    SHARED_WORKSPACE_ID,
                )
                # The session may have been deleted while the warm was
                # queued; never provision a sandbox just to purge it.
                if await self._session_was_deleted(
                    user_id,
                    agent_id,
                    session_id,
                ):
                    return
                ensure_initialized = getattr(
                    workspace, "ensure_initialized", None
                )
                if ensure_initialized is not None:
                    await ensure_initialized()
                sandbox_metrics.inc("sandbox.prewarm.success")
        except asyncio.CancelledError:
            raise
        except Exception:
            sandbox_metrics.inc("sandbox.prewarm.failure")
            # Pre-warming is best-effort; the first chat turn retries
            # through the ordinary lazy path.
            logger.warning(
                "Sandbox prewarm failed for user %s",
                user_id,
                exc_info=True,
            )

    def _rollout_required(self, row, session_id: str) -> bool:
        """Whether a recorded sandbox was built from an older image."""
        if row is None:
            return False
        same_image = row.image == self._image and (
            not self._image_digest
            or row.image_digest == self._image_digest
        )
        if same_image:
            return False
        if self._image_rollout == "manual":
            return False
        if self._image_rollout == "next_turn":
            return True
        # ``new_session``: only when a different session now binds to
        # this workspace (per-user shared mode). Per-session workspaces
        # naturally get a fresh id, hence a fresh sandbox.
        return (row.session_id or None) != (session_id or None)

    async def _maybe_roll_image(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str,
    ) -> None:
        """Kill a sandbox built from an outdated image before reuse."""
        if self._assignment_store is None or self._image_rollout == "manual":
            return
        async with self._rollout_lock:
            row = await self._assignment_store.get(workspace_id)
            if not self._rollout_required(row, session_id):
                return
            sandbox_metrics.inc("sandbox.image.rollout")
            logger.info(
                "Rolling sandbox for workspace %s from image %s to %s",
                workspace_id,
                getattr(row, "image", ""),
                self._image,
            )
            # purge() kills the paused/running sandbox and drops the
            # assignment row, so the rebuild below cannot reattach it.
            await self.purge(workspace_id)

    async def aclose_lease(self) -> None:
        """Close the cross-replica lease client, if configured."""
        if self._lease is not None:
            await self._lease.aclose()

    async def stop_prewarm(self) -> None:
        """Let in-flight warms finish briefly, then cancel the rest."""
        tasks = list(self._prewarm_tasks)
        if not tasks:
            return
        _done, pending = await asyncio.wait(tasks, timeout=10.0)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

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
        if self._runtime_mode == "hybrid":
            # File browsing stays in the backend process; the sandbox
            # only executes tools.
            return self.user_root_dir(user_id)
        return SANDBOX_WORKDIR

    def file_workspace_root(self, user_id: str, workspace_id: str) -> str:
        if self._runtime_mode == "hybrid":
            return self.workspace_dir(user_id, workspace_id)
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
        if self._runtime_mode == "hybrid":
            return self._is_local_path_allowed(
                user_id,
                workspace_id,
                path_value,
            )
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

    def _is_local_path_allowed(
        self,
        user_id: str,
        workspace_id: str,
        path_value: str,
    ) -> bool:
        """Path guard for ``hybrid`` mode's backend-local file APIs."""
        try:
            if not isinstance(path_value, str) or "\x00" in path_value:
                return False
            user_root = os.path.realpath(self.user_root_dir(user_id))
            workspace_root = os.path.realpath(
                self.workspace_dir(user_id, workspace_id)
            )
            candidate = os.path.realpath(
                path_value
                if os.path.isabs(path_value)
                else os.path.join(workspace_root, path_value)
            )
        except (TypeError, ValueError):
            return False
        try:
            return os.path.commonpath([user_root, candidate]) == user_root
        except ValueError:  # different drives on Windows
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

        # Upstream ``SessionService.delete_session`` resolves the
        # workspace after deleting the session record so it can purge
        # per-session state. Resolving it normally would provision a
        # sandbox just to delete files. Clean up locally instead.
        if await self._session_was_deleted(user_id, agent_id, session_id):
            await self._cleanup_deleted_session(
                user_id,
                agent_id,
                session_id,
                workspace_id,
            )
            return await self._build_and_start(
                workspace_id=workspace_id,
                user_id=user_id,
                agent_id=agent_id,
                initialize=False,
            )

        # An image change may require killing the paused sandbox before
        # the normal lookup can reattach to it.
        await self._maybe_roll_image(
            user_id,
            agent_id,
            session_id,
            workspace_id,
        )

        # Docker named-volume subPath and the sandbox bind mount both need
        # the directory to exist on the shared volume.
        os.makedirs(
            self.workspace_dir(user_id, workspace_id),
            exist_ok=True,
        )
        # The cache volume's per-user subPath must exist before the
        # sandbox mounts it; the backend sees the same volume.
        if (
            self._cache_volume_name
            and self._mount_mode == "pvc"
            and self._cache_subpath
        ):
            try:
                os.makedirs(
                    os.path.join(
                        self._cache_dir,
                        self._cache_subpath,
                        user_id,
                    ),
                    exist_ok=True,
                )
            except OSError:
                logger.warning(
                    "Failed to create sandbox cache dir for user %s",
                    user_id,
                    exc_info=True,
                )
        workspace = await super().get_workspace(
            user_id=user_id,
            agent_id=agent_id,
            session_id=session_id,
            workspace_id=workspace_id,
        )
        ensure_healthy = getattr(workspace, "ensure_healthy", None)
        try:
            if ensure_healthy is not None:
                await ensure_healthy()
        except Exception:
            logger.warning(
                "Sandbox for workspace %s is unhealthy; rebuilding",
                workspace_id,
                exc_info=True,
            )
            await self.close(workspace_id)
            workspace = await super().get_workspace(
                user_id=user_id,
                agent_id=agent_id,
                session_id=session_id,
                workspace_id=workspace_id,
            )
            if self._assignment_store is not None:
                await self._assignment_store.set_state(
                    workspace_id,
                    "cold",
                    sandbox_id=None,
                    expires_at=None,
                )
        if self._assignment_store is not None:
            await self._assignment_store.ensure(
                workspace_id=workspace_id,
                user_id=user_id,
                agent_id=agent_id,
                session_id=session_id or None,
                image=self._image,
                image_digest=self._image_digest,
            )
        if self._workspace_preparer is not None:
            await self._workspace_preparer.ensure(
                user_id,
                agent_id,
                session_id,
                workspace,
            )
        return workspace

    async def touch(self, workspace_id: str) -> None:
        """Refresh the idle timestamp without a remote round-trip.

        The upstream sweeper only looks at the cache entry's timestamp.
        A long-running turn keeps the workspace busy without calling
        ``get_workspace`` again, so a heartbeat middleware calls this to
        stop the sweeper from pausing a sandbox mid-run.
        """
        entry = self._cache.get(workspace_id)
        if entry is not None:
            self._cache[workspace_id] = (entry[0], time.monotonic())
        if self._assignment_store is not None:
            await self._assignment_store.touch(workspace_id)

    async def _session_was_deleted(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
    ) -> bool:
        """Whether this lookup is the post-delete workspace purge.

        Only meaningful when storage is bound (the app always binds
        it). A missing record means the deletion path; normal callers
        resolve a session that still exists.
        """
        if not session_id or self._storage is None:
            return False
        try:
            record = await self._storage.get_session(
                user_id,
                agent_id,
                session_id,
            )
        except Exception:
            return False
        return record is None

    async def _cleanup_deleted_session(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace_id: str,
    ) -> None:
        """Drop a deleted session's files without waking its sandbox.

        Temporary sessions own the whole workspace directory, so the
        sandbox is killed as well. Sessions inside a shared space only
        remove their own ``sessions/<id>`` subtree; the workspace
        sandbox stays paused for the other sessions.
        """
        try:
            await self.close(workspace_id)
        except Exception:
            logger.warning(
                "Failed to close workspace %s during session delete",
                workspace_id,
                exc_info=True,
            )

        root = self.workspace_dir(user_id, workspace_id)
        if workspace_id.startswith(TEMPORARY_WORKSPACE_PREFIX):
            shutil.rmtree(root, ignore_errors=True)
            try:
                await self.purge(workspace_id)
            except Exception:
                logger.warning(
                    "Failed to purge sandbox for deleted session %s",
                    session_id,
                    exc_info=True,
                )
        else:
            shutil.rmtree(
                os.path.join(root, "sessions", session_id),
                ignore_errors=True,
            )

    async def _build_and_start(
        self,
        *,
        workspace_id: str,
        user_id: str,
        agent_id: str,
        initialize: bool | None = None,
    ):
        # The deletion path asks for a bare handle: it must not create
        # directories or provision anything before purging.
        build_only = initialize is False
        # Drop the leading user component: ``workspaces/<user>`` is already
        # the mounted volume root, so the sandbox path starts at the space.
        subpath = "/".join(workspace_parts(user_id, workspace_id)[1:])
        hybrid = self._runtime_mode == "hybrid"
        # Include the mount mode so switching pvc <-> host never reattaches
        # a sandbox whose workspace is mounted at the other path layout.
        hybrid_metadata = (
            {
                "agent_platform.runtime_mode": "hybrid",
                "agent_platform.mount_mode": self._mount_mode,
            }
            if hybrid
            else None
        )
        # Hybrid mode needs the backend-side paths even with host mounts:
        # the backend reaches the same directory through a shared
        # filesystem (NFS/SMB), and path parity keeps tools translation-free.
        backend_shared = self._mount_mode == "pvc" or hybrid
        local_dir = (
            self.workspace_dir(user_id, workspace_id)
            if backend_shared
            else ""
        )
        local_user_root = (
            self.user_root_dir(user_id)
            if backend_shared
            else ""
        )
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
            lifetime_seconds=self._lifetime_seconds,
            admission=self._admission,
            lease=self._lease,
            gateway_port=self._gateway_port,
            sandbox_metadata={
                "agentscope.user.id": user_id,
                "agentscope.agent.id": agent_id,
                **self._sandbox_metadata,
                **(hybrid_metadata or {}),
            },
            # ``hybrid`` mode only reattaches sandboxes it created with the
            # same mount layout; ``full`` keeps the upstream filter.
            find_metadata=hybrid_metadata,
            resource=self._resource,
            entrypoint=self._entrypoint,
            network_policy=self._network_policy,
            extra_pip=self._extra_pip,
            # The hybrid workspace owns MCPs and skills locally; the
            # sandbox must never start a gateway or see seed templates.
            default_mcps=None if hybrid else self._default_mcps,
            skill_paths=None if hybrid else self._skill_paths,
            mount_mode=self._mount_mode,
            volume_name=self._volume_name,
            volume_subpath=posixpath.join(
                self._volume_workspaces_subpath, user_id
            ),
            # Path parity: mount the user volume at the same absolute
            # path the backend sees and execute with the backend's
            # workspace path as cwd.
            mount_path=(local_user_root if hybrid else ""),
            sandbox_workdir=(local_dir if hybrid else ""),
            host_path=(
                f"{self._host_workspace_root}/{user_id}"
                if self._mount_mode == "host"
                else ""
            ),
            cache_volume_name=self._cache_volume_name,
            cache_subpath=(
                posixpath.join(self._cache_subpath, user_id)
                if self._cache_volume_name and self._cache_subpath
                else ""
            ),
            cache_mount_path=self._cache_mount_path,
            cache_host_path=(
                f"{self._host_cache_root}/{user_id}"
                if self._mount_mode == "host" and self._host_cache_root
                else ""
            ),
            # In pvc mode the backend and the sandbox mount the same
            # named volume, so this path is the sandbox's workdir.
            local_dir=local_dir,
            local_user_root=local_user_root,
        )
        if self._assignment_store is not None:
            workspace.set_assignment_store(self._assignment_store)
            # A cache miss means this process has no live handle, even
            # if the previous process left a ``running`` row behind.
            await self._assignment_store.set_state(
                workspace_id,
                "cold",
                sandbox_id=None,
                expires_at=None,
            )
        if hybrid:
            from .hybrid import HybridOpenSandboxWorkspace

            hybrid_workspace = HybridOpenSandboxWorkspace(
                workdir=(
                    local_dir
                    or os.path.join(
                        self._workspace_root,
                        *workspace_parts(user_id, workspace_id),
                    )
                ),
                local_user_root=local_user_root,
                workspace_id=workspace_id,
                sandbox=workspace,
            )
            if not build_only:
                # Local MCP/skill setup is fast and must happen before
                # the first turn; the sandbox stays cold.
                await hybrid_workspace.initialize()
            if initialize is None:
                initialize = not self._lazy_create
            if initialize:
                await workspace.ensure_sandbox()
            return hybrid_workspace

        if initialize is None:
            initialize = not self._lazy_create
        if initialize:
            await workspace.initialize()
            if self._assignment_store is not None:
                await self._assignment_store.set_state(
                    workspace_id,
                    "running",
                    sandbox_id=workspace.sandbox_id,
                    expires_at=utcnow()
                    + timedelta(seconds=self._lifetime_seconds),
                )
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
        failed = False
        try:
            infos = await manager.list_sandbox_infos(
                SandboxFilter(
                    metadata={
                        METADATA_WORKSPACE_ID_KEY: (
                            sandbox_metadata_workspace_id(workspace_id)
                        )
                    },
                )
            )
            for info in infos.sandbox_infos:
                try:
                    await manager.kill_sandbox(info.id)
                except Exception:
                    failed = True
                    sandbox_metrics.inc("sandbox.kill.failure")
                    logger.exception(
                        "Failed to kill sandbox %s for workspace %s",
                        info.id,
                        workspace_id,
                    )
                else:
                    sandbox_metrics.inc("sandbox.kill")
        except Exception:
            failed = True
            sandbox_metrics.inc("sandbox.purge.failure")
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
        if self._assignment_store is not None:
            if failed:
                await self._assignment_store.set_state(
                    workspace_id,
                    "failed",
                )
            else:
                await self._assignment_store.delete(workspace_id)

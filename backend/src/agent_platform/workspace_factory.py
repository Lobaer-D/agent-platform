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

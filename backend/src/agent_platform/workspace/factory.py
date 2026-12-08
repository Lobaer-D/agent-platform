"""Select the workspace manager for the configured backend."""

from agentscope.app.workspace_manager import IsolationPolicy

from ..app.config import Settings
from .sandbox.lease import SandboxLease
from .sandbox.workspace import PlatformOpenSandboxWorkspaceManager
from .manager import SpacedLocalWorkspaceManager


def sandbox_resource(settings: Settings) -> dict[str, str] | None:
    """Build the OpenSandbox resource limits from settings."""
    resource: dict[str, str] = {}
    if settings.sandbox_resource_cpu.strip():
        resource["cpu"] = settings.sandbox_resource_cpu.strip()
    if settings.sandbox_resource_memory.strip():
        resource["memory"] = settings.sandbox_resource_memory.strip()
    return resource or None


def sandbox_network_policy(settings: Settings):
    """Build an egress policy, or ``None`` to leave the provider default."""
    action = settings.sandbox_network_default_action
    targets = [
        entry.strip()
        for entry in settings.sandbox_network_allow.split(",")
        if entry.strip()
    ]
    if not action and not targets:
        return None

    from opensandbox.models.sandboxes import NetworkPolicy, NetworkRule

    return NetworkPolicy(
        default_action=action or "deny",
        egress=(
            [NetworkRule(action="allow", target=target) for target in targets]
            or None
        ),
    )


def build_workspace_manager(settings: Settings):
    if settings.sandbox_backend == "opensandbox":
        return PlatformOpenSandboxWorkspaceManager(
            workspace_root=settings.workspace_dir,
            isolation=IsolationPolicy.PER_SESSION,
            image=settings.sandbox_image,
            image_digest=settings.sandbox_image_digest,
            image_rollout=settings.sandbox_image_rollout,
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
            cache_volume_name=settings.sandbox_cache_volume_name,
            cache_subpath=settings.sandbox_cache_subpath,
            cache_mount_path=settings.sandbox_cache_mount_path,
            cache_dir=settings.sandbox_cache_dir,
            host_cache_root=settings.sandbox_host_cache_root,
            ttl=settings.sandbox_ttl,
            lazy_create=settings.sandbox_lazy_create,
            runtime_mode=settings.sandbox_runtime_mode,
            lifetime_seconds=settings.sandbox_lifetime_seconds,
            per_user_shared=settings.sandbox_isolation == "per_user",
            prewarm_enabled=settings.sandbox_prewarm_enabled,
            prewarm_max_concurrency=(
                settings.sandbox_prewarm_max_concurrency
            ),
            max_running_per_user=settings.sandbox_max_running_per_user,
            max_running_global=settings.sandbox_max_running_global,
            create_max_concurrency=settings.sandbox_create_max_concurrency,
            resource=sandbox_resource(settings),
            network_policy=sandbox_network_policy(settings),
            lease=(
                SandboxLease(
                    settings.redis_url,
                    ttl_seconds=settings.sandbox_lease_ttl_seconds,
                    wait_seconds=settings.sandbox_lease_wait_seconds,
                )
                if settings.redis_url
                else None
            ),
        )
    return SpacedLocalWorkspaceManager(
        basedir=settings.workspace_dir,
        isolation=IsolationPolicy.PER_SESSION,
    )

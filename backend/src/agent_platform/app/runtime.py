import asyncio
import logging
from contextlib import asynccontextmanager, suppress
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.openapi.utils import get_openapi
from fastapi.staticfiles import StaticFiles
from sqlalchemy import select
from starlette.exceptions import HTTPException as StarletteHTTPException

from agentscope.app import create_app
from agentscope.app.message_bus import InMemoryMessageBus, RedisMessageBus
from agentscope.app.rag.knowledge_base_manager import CollectionPerKbManager
from agentscope.rag import ApproxTokenChunker, QdrantStore

from ..security.access_policy import EnterpriseAccessPolicy
from .config import Settings
from ..db.engine import create_platform_engine, create_session_factory
from ..db.models import AgentAssignment
from ..trace.archive import ArchiveStore
from ..trace.api import router as trace_router
from ..trace.langfuse import (
    agent_tracing_middlewares,
    build_trace_url,
    setup_langfuse,
)
from ..trace.retention import ArchiveRetentionTask
from ..trace.service import TraceService
from ..trace.storage import ArchivingStorage
from ..agents.hubs import (
    DirectClawSkillHub,
    DirectGitHubMCPHub,
    ModelScopeMCPHub,
    SkillHubCNHub,
)
from ..agents.middleware import SandboxKeepaliveMiddleware
from ..api.middleware import AuditMiddleware, AuthMiddleware
from ..api.admin_agents import router as admin_agents_router
from ..api.admin_market import router as admin_market_router
from ..api.admin_stats import router as admin_stats_router
from ..api.admin_users import router as admin_users_router
from ..api.auth import router as auth_router
from ..api.spaces import router as spaces_router
from ..api.user_agents import router as user_agents_router
from ..api.workspace_root import router as workspace_root_router
from ..workspace.sandbox.assignments import SandboxAssignmentStore
from ..workspace.sandbox.reaper import SandboxReaper
from ..db.seed import init_platform_schema, seed_admin
from ..workspace.factory import build_workspace_manager
from ..workspace.preparation import WorkspacePreparer

logger = logging.getLogger(__name__)


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


#: Endpoints the auth middleware lets through without a token. Swagger UI
#: should not ask for one on these operations either.
_OPENAPI_PUBLIC_PATHS = ("/health", "/api/auth/login")


def _install_openapi_security(app: FastAPI) -> None:
    """Declare the JWT bearer scheme so /docs can send a token.

    Authentication is enforced by ``AuthMiddleware`` rather than route
    dependencies, so FastAPI cannot infer it from the routes. Adding the
    scheme to the generated OpenAPI document gives Swagger UI an
    ``Authorize`` button; the middleware still performs the real check.
    """
    default_openapi = app.openapi

    def custom_openapi() -> dict:
        if app.openapi_schema:
            return app.openapi_schema
        schema = default_openapi()
        components = schema.setdefault("components", {})
        components.setdefault("securitySchemes", {})["HTTPBearer"] = {
            "type": "http",
            "scheme": "bearer",
            "bearerFormat": "JWT",
            "description": (
                "先调用 POST /api/auth/login 获取 access_token，"
                "再点击 Authorize 填入。"
            ),
        }
        schema["security"] = [{"HTTPBearer": []}]
        # Public operations keep working without a token; drop the global
        # requirement so Swagger UI does not send (or demand) one there.
        for path in _OPENAPI_PUBLIC_PATHS:
            for operation in schema.get("paths", {}).get(path, {}).values():
                if isinstance(operation, dict):
                    operation["security"] = []
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi  # type: ignore[method-assign]
    # Discard any document generated before the override was installed.
    app.openapi_schema = None


def _create_bus(settings: Settings):
    if not settings.redis_url:
        return InMemoryMessageBus()
    parsed = urlparse(settings.redis_url)
    return RedisMessageBus(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        db=int((parsed.path or "/0").lstrip("/") or 0),
        password=parsed.password,
    )


def build_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    langfuse_runtime = setup_langfuse(settings)
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.workspace_dir).mkdir(parents=True, exist_ok=True)

    engine = create_platform_engine(settings)
    session_factory = create_session_factory(engine)
    archive_store = ArchiveStore(session_factory)
    storage = ArchivingStorage(
        settings.database_url,
        create_tables=True,
        archive_store=archive_store,
        retention_days=settings.conversation_archive_retention_days,
    )

    # On-disk Qdrant keeps embeddings across restarts; one collection is
    # allocated per knowledge base by CollectionPerKbManager.
    vector_store = QdrantStore(
        path=str(Path(settings.data_dir).resolve() / "qdrant"),
    )

    workspace_manager = build_workspace_manager(settings)
    set_assignment_store = getattr(
        workspace_manager, "set_assignment_store", None
    )
    if set_assignment_store is not None:
        # Best-effort runtime state used by the reaper and operators;
        # the session record remains the source of truth for bindings.
        set_assignment_store(SandboxAssignmentStore(session_factory))

    async def _agent_middlewares(
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace,
    ):
        """Attach sandbox heartbeat and optional Langfuse tracing."""
        middlewares = []
        if hasattr(workspace_manager, "touch") and hasattr(
            workspace, "ensure_healthy"
        ):
            middlewares.append(
                SandboxKeepaliveMiddleware(workspace_manager, workspace)
            )
        if langfuse_runtime is not None:
            middlewares.extend(
                agent_tracing_middlewares(user_id, agent_id, session_id)
            )
        return middlewares

    app = create_app(
        storage=storage,
        message_bus=_create_bus(settings),
        workspace_manager=workspace_manager,
        knowledge_base_manager=CollectionPerKbManager(
            storage=storage,
            vector_store=vector_store,
        ),
        knowledge_chunkers=[ApproxTokenChunker],
        mcp_hubs=[DirectGitHubMCPHub(), ModelScopeMCPHub()],
        skill_hubs=[DirectClawSkillHub(), SkillHubCNHub()],
        resource_access_policy=EnterpriseAccessPolicy(session_factory),
        extra_agent_middlewares=_agent_middlewares,
        extra_middlewares=[
            Middleware(
                AuditMiddleware,
                session_factory=session_factory,
            ),
            Middleware(
                AuthMiddleware,
                settings=settings,
                session_factory=session_factory,
            ),
            Middleware(
                CORSMiddleware,
                allow_origins=settings.cors_origin_list,
                allow_methods=["*"],
                allow_headers=["*"],
                allow_credentials=True,
            ),
        ],
        enable_scheduler=False,
        enable_channel_worker=False,
        title="Agent Platform",
    )

    app.state.settings = settings
    app.state.langfuse_runtime = langfuse_runtime
    app.state.langfuse_link = lambda session_id: build_trace_url(
        settings, session_id
    )
    app.state.platform_engine = engine
    app.state.platform_session_factory = session_factory
    app.state.archive_store = archive_store
    app.state.trace_service = TraceService(
        storage=storage,
        archive_store=archive_store,
        session_factory=session_factory,
        settings=settings,
    )

    async def _resolve_agent_name(user_id: str, agent_id: str) -> str:
        # A user may own an agent directly (admin-owned agents are not
        # necessarily assigned to themselves).
        owned = await storage.get_agent(user_id, agent_id)
        if owned is not None:
            return owned.data.name
        async with session_factory() as session:
            assignment = await session.scalar(
                select(AgentAssignment).where(
                    AgentAssignment.user_id == user_id,
                    AgentAssignment.agent_id == agent_id,
                )
            )
        if assignment is None:
            return ""
        record = await storage.get_agent(assignment.owner_id, agent_id)
        return record.data.name if record is not None else ""

    storage.set_agent_name_resolver(_resolve_agent_name)

    # Session creation returns before the workspace exists; the preset is
    # applied the first time any entry point resolves the workspace.
    app.state.workspace_manager.set_workspace_preparer(
        WorkspacePreparer(
            session_factory=session_factory,
            app_state=app.state,
            settings=settings,
        )
    )

    reaper = None
    if (
        settings.sandbox_reaper_enabled
        and settings.sandbox_backend == "opensandbox"
    ):
        reaper = SandboxReaper(
            workspace_manager=workspace_manager,
            storage=storage,
            session_factory=session_factory,
            workspace_root=settings.workspace_dir,
            interval_seconds=settings.sandbox_reaper_interval_seconds,
            retention_seconds=settings.sandbox_reaper_retention_seconds,
            dry_run=settings.sandbox_reaper_dry_run,
        )

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app_: FastAPI):
        try:
            async with original_lifespan(app_):
                await init_platform_schema(engine, settings)
                await seed_admin(session_factory, settings)
                reaper_task = (
                    asyncio.create_task(reaper.run()) if reaper else None
                )
                retention_task = None
                if settings.conversation_archive_retention_days > 0:
                    retention_task = asyncio.create_task(
                        ArchiveRetentionTask(
                            archive_store,
                            interval_seconds=(
                                settings.conversation_archive_purge_interval_seconds
                            ),
                            batch_size=(
                                settings.conversation_archive_purge_batch_size
                            ),
                        ).run()
                    )
                try:
                    yield
                finally:
                    stop_prewarm = getattr(
                        workspace_manager, "stop_prewarm", None
                    )
                    if stop_prewarm is not None:
                        await stop_prewarm()
                    close_lease = getattr(
                        workspace_manager, "aclose_lease", None
                    )
                    if close_lease is not None:
                        await close_lease()
                    if reaper_task is not None:
                        reaper_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await reaper_task
                    if retention_task is not None:
                        retention_task.cancel()
                        with suppress(asyncio.CancelledError):
                            await retention_task
        finally:
            # Run after AgentScope's lifespan teardown so spans closed while
            # it cancels in-flight runs still reach the span processor.
            # This also covers startup failures and exceptions raised while
            # entering/exiting the original lifespan.
            if langfuse_runtime is not None:
                try:
                    langfuse_runtime.shutdown()
                except Exception:
                    logger.exception("failed to shut down Langfuse tracing")

    app.router.lifespan_context = combined_lifespan

    app.include_router(auth_router)
    app.include_router(admin_users_router)
    app.include_router(admin_agents_router)
    app.include_router(admin_market_router)
    app.include_router(admin_stats_router)
    app.include_router(trace_router)
    app.include_router(user_agents_router)
    app.include_router(spaces_router)
    app.include_router(workspace_root_router)

    _install_openapi_security(app)

    admin_dist = Path(settings.admin_web_dist)
    user_dist = Path(settings.user_web_dist)
    if settings.user_web_dist and user_dist.is_dir():
        app.mount(
            "/",
            SPAStaticFiles(directory=str(user_dist), html=True),
            name="user-web",
        )
    if settings.admin_web_dist and admin_dist.is_dir():
        app.mount(
            "/admin",
            SPAStaticFiles(directory=str(admin_dist), html=True),
            name="admin-web",
        )

    return app

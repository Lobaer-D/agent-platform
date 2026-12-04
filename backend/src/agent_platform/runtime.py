from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI
from fastapi.middleware import Middleware
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from agentscope.app import create_app
from agentscope.app.message_bus import InMemoryMessageBus, RedisMessageBus
from agentscope.app.rag.knowledge_base_manager import CollectionPerKbManager
from agentscope.app.storage import AsyncSQLAlchemyStorage
from agentscope.app.workspace_manager import IsolationPolicy
from agentscope.rag import ApproxTokenChunker, QdrantStore

from .access_policy import EnterpriseAccessPolicy
from .config import Settings
from .db import create_platform_engine, create_session_factory
from .hubs import (
    DirectClawSkillHub,
    DirectGitHubMCPHub,
    ModelScopeMCPHub,
    SkillHubCNHub,
)
from .middleware import AuditMiddleware, AuthMiddleware
from .routers.admin_agents import router as admin_agents_router
from .routers.admin_market import router as admin_market_router
from .routers.admin_stats import router as admin_stats_router
from .routers.admin_users import router as admin_users_router
from .routers.auth import router as auth_router
from .routers.spaces import router as spaces_router
from .routers.user_agents import router as user_agents_router
from .routers.workspace_root import router as workspace_root_router
from .seed import init_platform_schema, seed_admin
from .workspace_manager import SpacedLocalWorkspaceManager


class SPAStaticFiles(StaticFiles):
    async def get_response(self, path, scope):
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code == 404:
                return await super().get_response("index.html", scope)
            raise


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
    Path(settings.data_dir).mkdir(parents=True, exist_ok=True)
    Path(settings.workspace_dir).mkdir(parents=True, exist_ok=True)

    engine = create_platform_engine(settings)
    session_factory = create_session_factory(engine)
    storage = AsyncSQLAlchemyStorage(settings.database_url, create_tables=True)

    # On-disk Qdrant keeps embeddings across restarts; one collection is
    # allocated per knowledge base by CollectionPerKbManager.
    vector_store = QdrantStore(
        path=str(Path(settings.data_dir).resolve() / "qdrant"),
    )

    app = create_app(
        storage=storage,
        message_bus=_create_bus(settings),
        workspace_manager=SpacedLocalWorkspaceManager(
            basedir=settings.workspace_dir,
            isolation=IsolationPolicy.PER_SESSION,
        ),
        knowledge_base_manager=CollectionPerKbManager(
            storage=storage,
            vector_store=vector_store,
        ),
        knowledge_chunkers=[ApproxTokenChunker],
        mcp_hubs=[DirectGitHubMCPHub(), ModelScopeMCPHub()],
        skill_hubs=[DirectClawSkillHub(), SkillHubCNHub()],
        resource_access_policy=EnterpriseAccessPolicy(session_factory),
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
    app.state.platform_engine = engine
    app.state.platform_session_factory = session_factory

    original_lifespan = app.router.lifespan_context

    @asynccontextmanager
    async def combined_lifespan(app_: FastAPI):
        async with original_lifespan(app_):
            await init_platform_schema(engine, settings)
            await seed_admin(session_factory, settings)
            yield

    app.router.lifespan_context = combined_lifespan

    app.include_router(auth_router)
    app.include_router(admin_users_router)
    app.include_router(admin_agents_router)
    app.include_router(admin_market_router)
    app.include_router(admin_stats_router)
    app.include_router(user_agents_router)
    app.include_router(spaces_router)
    app.include_router(workspace_root_router)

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

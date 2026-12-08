from contextlib import asynccontextmanager

import pytest

from agent_platform.app.config import Settings
from agent_platform.trace.langfuse import (
    PlatformTracingMiddleware,
    build_trace_url,
    setup_langfuse,
)
from agentscope.middleware import TracingMiddleware


def _settings(**kwargs):
    base = dict(
        langfuse_enabled=True,
        langfuse_public_url="http://localhost:3000",
        langfuse_project_id="demo",
    )
    base.update(kwargs)
    return Settings(**base)


def test_build_trace_url_uses_default_template():
    url = build_trace_url(_settings(), "abc123")
    assert url == "http://localhost:3000/project/demo/traces?sessionId=abc123"


def test_build_trace_url_custom_template():
    settings = _settings(
        langfuse_trace_url_template="{base}/p/{project_id}/t?sessionId={session_id}"
    )
    assert build_trace_url(settings, "abc123") == (
        "http://localhost:3000/p/demo/t?sessionId=abc123"
    )


def test_build_trace_url_disabled_returns_none():
    assert build_trace_url(_settings(langfuse_enabled=False), "abc") is None


def test_setup_langfuse_disabled_returns_none():
    assert setup_langfuse(_settings(langfuse_enabled=False)) is None


def test_setup_langfuse_without_keys_returns_none():
    assert setup_langfuse(_settings()) is None


def test_build_trace_url_positional_placeholder_falls_back_to_base():
    settings = _settings(
        langfuse_trace_url_template="{0}?sessionId={session_id}"
    )
    assert build_trace_url(settings, "abc") == "http://localhost:3000"


def test_build_trace_url_attribute_access_falls_back_to_base():
    settings = _settings(
        langfuse_trace_url_template="{base.nope}?sessionId={session_id}"
    )
    assert build_trace_url(settings, "abc") == "http://localhost:3000"


class _FakeSpan:
    def __init__(self):
        self.name = None
        self.attributes = {}
        self.status = None
        self.recorded_exception = None
        self.ended = False

    def set_status(self, status, description=None):
        self.status = (status, description)

    def record_exception(self, exc):
        self.recorded_exception = exc

    def end(self):
        self.ended = True

    def get_span_context(self):
        from opentelemetry.trace import SpanContext

        return SpanContext(
            trace_id=0x0123456789ABCDEF0123456789ABCDEF,
            span_id=0x0123456789ABCDEF,
            is_remote=False,
        )


class _FakeTracer:
    def __init__(self, span):
        self._span = span

    def start_span(self, name, attributes=None, **kwargs):
        self._span.name = name
        self._span.attributes.update(attributes or {})
        return self._span


async def test_platform_tracing_middleware_sets_attrs_forwards_and_ends(monkeypatch):
    import agent_platform.trace.langfuse as langfuse_module

    span = _FakeSpan()
    tracer = _FakeTracer(span)
    monkeypatch.setattr(
        langfuse_module.trace,
        "get_tracer",
        lambda name: tracer,
    )

    seen_kwargs = {}

    async def next_handler(**kwargs):
        seen_kwargs.update(kwargs)
        yield "a"
        yield "b"

    middleware = langfuse_module.PlatformTracingMiddleware(
        user_id="user-1",
        agent_id="agent-1",
        session_id="session-1",
    )
    items = [
        item
        async for item in middleware.on_reply(
            agent=None,
            input_kwargs={"inputs": "hello"},
            next_handler=next_handler,
        )
    ]

    assert items == ["a", "b"]
    assert seen_kwargs == {"inputs": "hello"}
    assert span.name == "agent.reply"
    assert span.attributes == {
        "langfuse.user.id": "user-1",
        "langfuse.session.id": "session-1",
        "langfuse.trace.name": "session:session-1",
        "langfuse.trace.metadata.agent_id": "agent-1",
    }
    assert span.ended is True


async def test_platform_tracing_middleware_ends_span_on_early_close(monkeypatch):
    import agent_platform.trace.langfuse as langfuse_module

    span = _FakeSpan()
    tracer = _FakeTracer(span)
    monkeypatch.setattr(
        langfuse_module.trace,
        "get_tracer",
        lambda name: tracer,
    )

    async def next_handler(**kwargs):
        yield "first"
        yield "second"

    middleware = langfuse_module.PlatformTracingMiddleware(
        user_id="user-1",
        agent_id="agent-1",
        session_id="session-1",
    )
    agen = middleware.on_reply(
        agent=None,
        input_kwargs={"inputs": "hello"},
        next_handler=next_handler,
    )
    assert await anext(agen) == "first"
    await agen.aclose()

    assert span.ended is True


def _app_settings(tmp_path):
    return Settings(
        data_dir=str(tmp_path / "data"),
        workspace_dir=str(tmp_path / "workspaces"),
        database_url=f"sqlite+aiosqlite:///{tmp_path}/platform.db",
        auto_create_tables=True,
    )


def test_disabled_langfuse_leaves_runtime_none(tmp_path):
    from agent_platform.app.runtime import build_app

    app = build_app(_app_settings(tmp_path))

    assert app.state.langfuse_runtime is None
    assert app.state.langfuse_link("session-1") is None


class _SentinelRuntime:
    def __init__(self, events=None):
        self.shutdown_calls = 0
        self._events = events

    def shutdown(self):
        self.shutdown_calls += 1
        if self._events is not None:
            self._events.append("shutdown")


def _capture_agent_middlewares(monkeypatch):
    import agent_platform.app.runtime as runtime_module

    captured = {}
    real_create_app = runtime_module.create_app

    def spy(*args, **kwargs):
        captured["factory"] = kwargs["extra_agent_middlewares"]
        return real_create_app(*args, **kwargs)

    monkeypatch.setattr(runtime_module, "create_app", spy)
    return captured


async def test_enabled_langfuse_appends_tracing_middlewares(tmp_path, monkeypatch):
    import agent_platform.app.runtime as runtime_module

    sentinel = _SentinelRuntime()
    monkeypatch.setattr(
        runtime_module, "setup_langfuse", lambda settings: sentinel
    )
    captured = _capture_agent_middlewares(monkeypatch)

    app = runtime_module.build_app(_app_settings(tmp_path))
    factory = captured["factory"]
    middlewares = await factory(
        "user-1", "agent-1", "session-1", object()
    )

    assert app.state.langfuse_runtime is sentinel
    assert [type(item) for item in middlewares] == [
        PlatformTracingMiddleware,
        TracingMiddleware,
    ]


def _fake_lifespan(events, enter_error=None, exit_error=None):
    @asynccontextmanager
    async def lifespan(app_):
        events.append("enter")
        if enter_error is not None:
            raise enter_error
        try:
            yield
        finally:
            events.append("exit")
            if exit_error is not None:
                raise exit_error

    return lifespan


def _build_app_with_fake_lifespan(
    tmp_path, monkeypatch, sentinel, fake_lifespan
):
    import agent_platform.app.runtime as runtime_module

    monkeypatch.setattr(
        runtime_module, "setup_langfuse", lambda settings: sentinel
    )

    async def _noop(*args, **kwargs):
        return None

    monkeypatch.setattr(runtime_module, "init_platform_schema", _noop)
    monkeypatch.setattr(runtime_module, "seed_admin", _noop)

    real_create_app = runtime_module.create_app

    def spy(*args, **kwargs):
        app = real_create_app(*args, **kwargs)
        app.router.lifespan_context = fake_lifespan
        return app

    monkeypatch.setattr(runtime_module, "create_app", spy)
    return runtime_module.build_app(_app_settings(tmp_path))


async def test_langfuse_shutdown_runs_after_original_lifespan_exit(
    tmp_path, monkeypatch
):
    events = []
    sentinel = _SentinelRuntime(events)
    app = _build_app_with_fake_lifespan(
        tmp_path, monkeypatch, sentinel, _fake_lifespan(events)
    )

    async with app.router.lifespan_context(app):
        assert events == ["enter"]
        assert sentinel.shutdown_calls == 0

    assert events == ["enter", "exit", "shutdown"]
    assert sentinel.shutdown_calls == 1


async def test_langfuse_shutdown_runs_when_entering_lifespan_fails(
    tmp_path, monkeypatch
):
    events = []
    sentinel = _SentinelRuntime(events)
    app = _build_app_with_fake_lifespan(
        tmp_path,
        monkeypatch,
        sentinel,
        _fake_lifespan(events, enter_error=RuntimeError("enter boom")),
    )

    with pytest.raises(RuntimeError, match="enter boom"):
        async with app.router.lifespan_context(app):
            pass

    assert events == ["enter", "shutdown"]
    assert sentinel.shutdown_calls == 1


async def test_langfuse_shutdown_runs_when_exiting_lifespan_fails(
    tmp_path, monkeypatch
):
    events = []
    sentinel = _SentinelRuntime(events)
    app = _build_app_with_fake_lifespan(
        tmp_path,
        monkeypatch,
        sentinel,
        _fake_lifespan(events, exit_error=RuntimeError("exit boom")),
    )

    with pytest.raises(RuntimeError, match="exit boom"):
        async with app.router.lifespan_context(app):
            pass

    assert events == ["enter", "exit", "shutdown"]
    assert sentinel.shutdown_calls == 1

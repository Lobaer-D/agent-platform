from agent_platform.app.config import Settings
from agent_platform.trace.langfuse import build_trace_url, setup_langfuse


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

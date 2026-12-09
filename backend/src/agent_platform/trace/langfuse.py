"""Optional Langfuse export via OpenTelemetry."""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass

from agentscope.middleware import MiddlewareBase, TracingMiddleware
from opentelemetry import context as otel_context
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import (
    OTLPSpanExporter,
)
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from opentelemetry.trace import StatusCode

from ..app.config import Settings

logger = logging.getLogger(__name__)

_DEFAULT_TEMPLATE = "{base}/project/{project_id}/traces?sessionId={session_id}"


def build_trace_url(settings: Settings, session_id: str) -> str | None:
    if not settings.langfuse_enabled:
        return None
    base = settings.langfuse_public_url.rstrip("/")
    if not base:
        return None
    template = settings.langfuse_trace_url_template or _DEFAULT_TEMPLATE
    if "{session_id}" not in template:
        logger.warning(
            "LANGFUSE_TRACE_URL_TEMPLATE lacks {session_id}; ignoring it"
        )
        template = _DEFAULT_TEMPLATE
    if "{project_id}" in template and not settings.langfuse_project_id:
        return base
    try:
        return template.format(
            base=base,
            project_id=settings.langfuse_project_id,
            session_id=session_id,
        )
    except Exception:
        logger.warning("invalid LANGFUSE_TRACE_URL_TEMPLATE", exc_info=True)
        return base


@dataclass
class LangfuseRuntime:
    provider: TracerProvider

    def shutdown(self) -> None:
        self.provider.shutdown()


def setup_langfuse(settings: Settings) -> LangfuseRuntime | None:
    if not settings.langfuse_enabled:
        return None
    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        logger.warning("LANGFUSE_ENABLED but keys are missing; disabled")
        return None
    try:
        resource = Resource.create({
            "service.name": "agent-platform",
            "deployment.environment": settings.langfuse_environment,
        })
        provider = TracerProvider(resource=resource)
        token = base64.b64encode(
            f"{settings.langfuse_public_key}:{settings.langfuse_secret_key}".encode()
        ).decode("ascii")
        exporter = OTLPSpanExporter(
            endpoint=f"{settings.langfuse_host.rstrip('/')}/api/public/otel/v1/traces",
            headers={"Authorization": f"Basic {token}"},
        )
        provider.add_span_processor(BatchSpanProcessor(exporter))
        trace.set_tracer_provider(provider)
        return LangfuseRuntime(provider=provider)
    except Exception:
        logger.exception("failed to initialize Langfuse tracing")
        return None


class PlatformTracingMiddleware(MiddlewareBase):
    """Parent span carrying Langfuse user/session/agent dimensions."""

    def __init__(self, user_id: str, agent_id: str, session_id: str) -> None:
        self._user_id = user_id
        self._agent_id = agent_id
        self._session_id = session_id

    async def on_reply(self, agent, input_kwargs, next_handler):
        tracer = trace.get_tracer("agent-platform")
        span = tracer.start_span(
            "agent.reply",
            attributes={
                "langfuse.user.id": self._user_id,
                "langfuse.session.id": self._session_id,
                "langfuse.trace.name": f"session:{self._session_id}",
                "langfuse.trace.metadata.agent_id": self._agent_id,
            },
        )
        # Keep the span as parent for downstream spans without holding it
        # as the current context across ``yield`` boundaries. The context
        # is attached only while advancing ``next_handler`` and detached
        # within the same step, so closing this generator from another
        # task cannot raise an OTel detach error (mirrors AgentScope's
        # TracingMiddleware, issue #2076).
        span_context = trace.set_span_in_context(span)
        gen = next_handler(**input_kwargs)
        try:
            while True:
                token = otel_context.attach(span_context)
                try:
                    item = await anext(gen)
                except StopAsyncIteration:
                    break
                finally:
                    otel_context.detach(token)
                yield item
        except GeneratorExit:
            raise
        except BaseException as exc:
            span.set_status(StatusCode.ERROR, str(exc))
            span.record_exception(exc)
            raise
        finally:
            span.end()


def agent_tracing_middlewares(
    user_id: str,
    agent_id: str,
    session_id: str,
) -> list:
    return [
        PlatformTracingMiddleware(user_id, agent_id, session_id),
        TracingMiddleware(),
    ]

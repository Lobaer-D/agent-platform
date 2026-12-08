"""Extract trace statistics from persisted AgentScope message payloads."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable

TOOL_ERROR_STATES = {"error", "denied", "interrupted"}


@dataclass
class ToolStat:
    name: str
    calls: int = 0
    errors: int = 0
    total_duration_ms: int = 0
    max_duration_ms: int = 0


@dataclass
class MessageStats:
    message_count: int = 0
    tool_call_count: int = 0
    tool_error_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    first_at: datetime | None = None
    last_at: datetime | None = None
    tools: dict[str, ToolStat] = field(default_factory=dict)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_count": self.message_count,
            "tool_call_count": self.tool_call_count,
            "tool_error_count": self.tool_error_count,
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
            "first_at": self.first_at.isoformat() if self.first_at else None,
            "last_at": self.last_at.isoformat() if self.last_at else None,
            "tools": [
                {
                    "name": tool.name,
                    "calls": tool.calls,
                    "errors": tool.errors,
                    "total_duration_ms": tool.total_duration_ms,
                    "max_duration_ms": tool.max_duration_ms,
                }
                for tool in sorted(
                    self.tools.values(),
                    key=lambda item: (-item.calls, item.name),
                )
            ],
        }


def parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if parsed.tzinfo is not None:
        parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
    return parsed


def _duration_ms(start: Any, end: Any) -> int | None:
    first = parse_timestamp(start)
    last = parse_timestamp(end)
    if first is None or last is None:
        return None
    return max(0, int((last - first).total_seconds() * 1000))


def message_stats(payload: dict[str, Any]) -> MessageStats:
    stats = MessageStats(message_count=1)
    stamps = [
        stamp
        for stamp in (
            parse_timestamp(payload.get("created_at")),
            parse_timestamp(payload.get("finished_at")),
        )
        if stamp is not None
    ]
    if stamps:
        stats.first_at = min(stamps)
        stats.last_at = max(stamps)

    usage = payload.get("usage")
    if not isinstance(usage, dict):
        usage = {}
    stats.prompt_tokens = int(usage.get("input_tokens") or 0)
    stats.completion_tokens = int(usage.get("output_tokens") or 0)

    blocks = [
        block
        for block in payload.get("content") or []
        if isinstance(block, dict)
    ]
    results = {
        str(block.get("id") or ""): block
        for block in blocks
        if block.get("type") == "tool_result"
    }

    for block in blocks:
        if block.get("type") != "tool_result":
            continue
        if block.get("state") not in TOOL_ERROR_STATES:
            continue
        name = str(block.get("name") or "")
        stats.tool_error_count += 1
        tool = stats.tools.setdefault(name, ToolStat(name=name))
        tool.errors += 1

    for block in blocks:
        if block.get("type") != "tool_call":
            continue
        name = str(block.get("name") or "")
        stats.tool_call_count += 1
        tool = stats.tools.setdefault(name, ToolStat(name=name))
        tool.calls += 1
        # ``finished_at`` on the call marks the end of argument
        # streaming; actual execution is the paired result window.
        result = results.get(str(block.get("id") or ""))
        duration = None
        if result is not None:
            duration = _duration_ms(
                result.get("created_at"), result.get("finished_at")
            )
        if duration is None:
            duration = _duration_ms(
                block.get("created_at"), block.get("finished_at")
            )
        duration = duration or 0
        tool.total_duration_ms += duration
        tool.max_duration_ms = max(tool.max_duration_ms, duration)
    return stats


def summarize(payloads: Iterable[dict[str, Any]]) -> MessageStats:
    total = MessageStats()
    for payload in payloads:
        if not isinstance(payload, dict):
            continue
        one = message_stats(payload)
        total.message_count += one.message_count
        total.tool_call_count += one.tool_call_count
        total.tool_error_count += one.tool_error_count
        total.prompt_tokens += one.prompt_tokens
        total.completion_tokens += one.completion_tokens
        for name, tool in one.tools.items():
            merged = total.tools.setdefault(name, ToolStat(name=name))
            merged.calls += tool.calls
            merged.errors += tool.errors
            merged.total_duration_ms += tool.total_duration_ms
            merged.max_duration_ms = max(
                merged.max_duration_ms, tool.max_duration_ms
            )
        if one.first_at is not None and (
            total.first_at is None or one.first_at < total.first_at
        ):
            total.first_at = one.first_at
        if one.last_at is not None and (
            total.last_at is None or one.last_at > total.last_at
        ):
            total.last_at = one.last_at
    return total

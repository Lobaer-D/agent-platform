from agent_platform.trace.stats import parse_timestamp, summarize


def _payload(
    msg_id: str,
    role: str,
    *,
    content=None,
    created_at="2026-12-08T10:00:00",
    finished_at=None,
    usage=None,
):
    return {
        "id": msg_id,
        "role": role,
        "name": "tester",
        "content": content or [],
        "created_at": created_at,
        "finished_at": finished_at,
        "usage": usage,
    }


def test_summarize_counts_tools_tokens_and_failures():
    payloads = [
        _payload(
            "m1",
            "user",
            content=[{"type": "text", "text": "hi"}],
        ),
        _payload(
            "m2",
            "assistant",
            created_at="2026-12-08T10:00:01",
            finished_at="2026-12-08T10:00:03",
            usage={"input_tokens": 100, "output_tokens": 20},
            content=[
                {
                    "type": "tool_call",
                    "id": "c1",
                    "name": "Bash",
                    "input": "{}",
                    "state": "finished",
                    "created_at": "2026-12-08T10:00:01",
                    "finished_at": "2026-12-08T10:00:01.500000",
                },
                {
                    "type": "tool_result",
                    "id": "c1",
                    "name": "Bash",
                    "state": "error",
                    "output": "boom",
                    # Execution window, not argument streaming.
                    "created_at": "2026-12-08T10:00:02",
                    "finished_at": "2026-12-08T10:00:03.500000",
                },
            ],
        ),
    ]

    stats = summarize(payloads)

    assert stats.message_count == 2
    assert stats.tool_call_count == 1
    assert stats.tool_error_count == 1
    assert stats.prompt_tokens == 100
    assert stats.completion_tokens == 20
    assert stats.total_tokens == 120
    assert stats.first_at.isoformat() == "2026-12-08T10:00:00"
    assert stats.last_at.isoformat() == "2026-12-08T10:00:03"

    tool = stats.tools["Bash"]
    assert tool.calls == 1
    assert tool.errors == 1
    assert tool.total_duration_ms == 1500
    assert tool.max_duration_ms == 1500


def test_summarize_ignores_successful_tool_results():
    stats = summarize(
        [
            _payload(
                "m1",
                "assistant",
                content=[
                    {
                        "type": "tool_call",
                        "id": "c1",
                        "name": "Read",
                        "created_at": "2026-12-08T10:00:00",
                        "finished_at": "2026-12-08T10:00:00.100000",
                    },
                    {
                        "type": "tool_result",
                        "id": "c1",
                        "name": "Read",
                        "state": "success",
                        "output": "ok",
                    },
                ],
            )
        ]
    )

    assert stats.tool_call_count == 1
    assert stats.tool_error_count == 0
    assert stats.tools["Read"].errors == 0


def test_tool_duration_falls_back_to_call_window_without_result():
    stats = summarize(
        [
            _payload(
                "m1",
                "assistant",
                content=[
                    {
                        "type": "tool_call",
                        "id": "c1",
                        "name": "Read",
                        "created_at": "2026-12-08T10:00:00",
                        "finished_at": "2026-12-08T10:00:00.700000",
                    },
                ],
            )
        ]
    )

    tool = stats.tools["Read"]
    assert tool.total_duration_ms == 700
    assert tool.max_duration_ms == 700


def test_parse_timestamp_accepts_zulu_and_naive():
    assert parse_timestamp("2026-12-08T10:00:00Z").isoformat() == (
        "2026-12-08T10:00:00"
    )
    assert parse_timestamp("2026-12-08T10:00:00").isoformat() == (
        "2026-12-08T10:00:00"
    )
    assert parse_timestamp("not-a-time") is None

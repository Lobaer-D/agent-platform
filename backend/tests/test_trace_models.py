from agent_platform.db.models import PlatformBase


def test_trace_tables_and_audit_session_column():
    tables = PlatformBase.metadata.tables

    assert "platform_trace_sessions" in tables
    assert "platform_trace_messages" in tables
    assert "session_id" in tables["platform_audit_logs"].columns


def test_trace_session_columns():
    columns = set(
        PlatformBase.metadata.tables["platform_trace_sessions"].columns.keys()
    )

    assert {
        "session_id",
        "user_id",
        "username_snapshot",
        "agent_id",
        "agent_name",
        "workspace_id",
        "name",
        "created_at",
        "updated_at",
        "deleted_at",
        "deleted_by",
        "deleted_by_username",
        "message_count",
        "tool_call_count",
        "tool_error_count",
        "prompt_tokens",
        "completion_tokens",
        "total_tokens",
        "archived_at",
        "retention_until",
    } <= columns

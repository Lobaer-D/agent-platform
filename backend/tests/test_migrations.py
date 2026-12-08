import os
import subprocess
import sys
from pathlib import Path

from sqlalchemy import create_engine, inspect

BACKEND = Path(__file__).resolve().parents[1]


def test_alembic_upgrade_creates_platform_tables(tmp_path):
    db = tmp_path / "migrate.db"
    env = {
        **os.environ,
        "DATABASE_URL": f"sqlite+aiosqlite:///{db}",
    }
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr

    engine = create_engine(f"sqlite:///{db}")
    tables = set(inspect(engine).get_table_names())
    engine.dispose()
    assert {
        "platform_users",
        "platform_agent_assignments",
        "platform_agent_settings",
        "platform_audit_logs",
        "platform_spaces",
        "platform_trace_sessions",
        "platform_trace_messages",
    } <= tables

    audit_columns = {
        column["name"] for column in inspect(engine).get_columns("platform_audit_logs")
    }
    assert "session_id" in audit_columns

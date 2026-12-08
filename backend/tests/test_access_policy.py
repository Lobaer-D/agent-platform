import uuid

from agentscope.app.access import ResourceKind, ResourcePermission

from agent_platform.security.access_policy import EnterpriseAccessPolicy
from agent_platform.app.config import Settings
from agent_platform.db.engine import create_platform_engine, create_session_factory
from agent_platform.db.models import (
    AgentAssignment,
    AgentSettings,
    PlatformBase,
    User,
)


async def _make_factory(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{tmp_path}/p.db")
    engine = create_platform_engine(settings)
    async with engine.begin() as conn:
        await conn.run_sync(PlatformBase.metadata.create_all)
    return engine, create_session_factory(engine)


async def test_policy_shares_agents_and_their_credentials(tmp_path):
    engine, factory = await _make_factory(tmp_path)
    admin_id, user_id = uuid.uuid4().hex, uuid.uuid4().hex
    async with factory() as s:
        s.add_all(
            [
                User(id=admin_id, username="admin", password_hash="x", role="admin"),
                User(id=user_id, username="alice", password_hash="x", role="user"),
                AgentAssignment(
                    id=uuid.uuid4().hex,
                    user_id=user_id,
                    owner_id=admin_id,
                    agent_id="agent-1",
                ),
                AgentSettings(
                    owner_id=admin_id,
                    agent_id="agent-1",
                    chat_model_config={
                        "type": "openai_credential",
                        "credential_id": "cred-1",
                        "model": "gpt-4o-mini",
                        "model_class": "",
                        "parameters": {},
                    },
                    config={
                        "tts_model_config": {
                            "type": "openai_tts",
                            "credential_id": "cred-2",
                            "model": "tts-1",
                            "parameters": {},
                        },
                        "knowledge_config": {
                            "knowledge_base_ids": ["kb-1"],
                            "parameters": {},
                        },
                    },
                ),
            ]
        )
        await s.commit()

    policy = EnterpriseAccessPolicy(factory)
    agents = await policy.list_accessible(user_id, ResourceKind.AGENT, None)
    assert [(r.owner_id, r.resource_id) for r in agents] == [(admin_id, "agent-1")]
    assert agents[0].permission == ResourcePermission.READ

    creds = await policy.list_accessible(user_id, ResourceKind.CREDENTIAL, None)
    assert {(r.owner_id, r.resource_id) for r in creds} == {
        (admin_id, "cred-1"),
        (admin_id, "cred-2"),
    }

    knowledge = await policy.list_accessible(
        user_id,
        ResourceKind.KNOWLEDGE_BASE,
        None,
    )
    assert [(r.owner_id, r.resource_id) for r in knowledge] == [
        (admin_id, "kb-1")
    ]

    assert await policy.list_accessible("other", ResourceKind.AGENT, None) == []
    await engine.dispose()

from sqlalchemy import select

from agent_platform.db.models import PlatformSpace


async def test_platform_space_roundtrip(app):
    async with app.state.platform_session_factory() as session:
        space = PlatformSpace(
            id="d" * 32,
            user_id="user-1",
            agent_id="agent-1",
            name="测试空间",
            auto_created=False,
        )
        session.add(space)
        await session.commit()

        loaded = await session.scalar(
            select(PlatformSpace).where(PlatformSpace.id == "d" * 32)
        )

    assert loaded is not None
    assert loaded.name == "测试空间"
    assert loaded.auto_created is False

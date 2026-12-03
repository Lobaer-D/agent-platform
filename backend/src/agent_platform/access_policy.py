from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agentscope.app.access import (
    ResourceAccessPolicyBase,
    ResourceKind,
    ResourcePermission,
    ResourceRef,
)
from agentscope.app.storage import StorageBase

from .models import AgentAssignment, AgentSettings


class EnterpriseAccessPolicy(ResourceAccessPolicyBase):
    """Share assigned agents and the credentials of their default models."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def list_accessible(
        self,
        viewer_id: str,
        kind: ResourceKind,
        storage: StorageBase,
    ) -> list[ResourceRef]:
        async with self._session_factory() as session:
            if kind == ResourceKind.AGENT:
                rows = (
                    await session.execute(
                        select(AgentAssignment).where(
                            AgentAssignment.user_id == viewer_id
                        )
                    )
                ).scalars().all()
                return [
                    ResourceRef(
                        kind=kind,
                        owner_id=row.owner_id,
                        resource_id=row.agent_id,
                        permission=ResourcePermission.READ,
                    )
                    for row in rows
                ]

            if kind == ResourceKind.CREDENTIAL:
                stmt = (
                    select(
                        AgentSettings.owner_id,
                        AgentSettings.chat_model_config,
                    )
                    .join(
                        AgentAssignment,
                        and_(
                            AgentAssignment.owner_id == AgentSettings.owner_id,
                            AgentAssignment.agent_id == AgentSettings.agent_id,
                        ),
                    )
                    .where(AgentAssignment.user_id == viewer_id)
                )
                rows = (await session.execute(stmt)).all()
                seen: set[tuple[str, str]] = set()
                refs: list[ResourceRef] = []
                for owner_id, config in rows:
                    credential_id = (config or {}).get("credential_id")
                    if not credential_id:
                        continue
                    key = (owner_id, credential_id)
                    if key in seen:
                        continue
                    seen.add(key)
                    refs.append(
                        ResourceRef(
                            kind=kind,
                            owner_id=owner_id,
                            resource_id=credential_id,
                            permission=ResourcePermission.READ,
                        )
                    )
                return refs

            return []

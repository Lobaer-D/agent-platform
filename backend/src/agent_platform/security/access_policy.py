from sqlalchemy import and_, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from agentscope.app.access import (
    ResourceAccessPolicyBase,
    ResourceKind,
    ResourcePermission,
    ResourceRef,
)
from agentscope.app.storage import StorageBase

from ..db.models import AgentAssignment, AgentSettings
from ..agents.presets import AgentPreset, credential_ids, knowledge_base_ids, load_preset


class EnterpriseAccessPolicy(ResourceAccessPolicyBase):
    """Share assigned agents and every resource their preset references."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
    ) -> None:
        self._session_factory = session_factory

    async def _preset_rows(
        self,
        session: AsyncSession,
        viewer_id: str,
    ) -> list[AgentSettings]:
        stmt = (
            select(AgentSettings)
            .join(
                AgentAssignment,
                and_(
                    AgentAssignment.owner_id == AgentSettings.owner_id,
                    AgentAssignment.agent_id == AgentSettings.agent_id,
                ),
            )
            .where(AgentAssignment.user_id == viewer_id)
        )
        return list((await session.execute(stmt)).scalars().all())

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

            if kind not in (
                ResourceKind.CREDENTIAL,
                ResourceKind.KNOWLEDGE_BASE,
            ):
                return []

            refs: list[ResourceRef] = []
            seen: set[tuple[str, str]] = set()
            for row in await self._preset_rows(session, viewer_id):
                try:
                    preset = load_preset(row)
                except Exception:  # a corrupt row must not break the policy
                    preset = AgentPreset()
                if kind == ResourceKind.CREDENTIAL:
                    resources = credential_ids(preset)
                else:
                    resources = knowledge_base_ids(preset)
                for resource_id in resources:
                    key = (row.owner_id, resource_id)
                    if key in seen:
                        continue
                    seen.add(key)
                    refs.append(
                        ResourceRef(
                            kind=kind,
                            owner_id=row.owner_id,
                            resource_id=resource_id,
                            permission=ResourcePermission.READ,
                        )
                    )
            return refs

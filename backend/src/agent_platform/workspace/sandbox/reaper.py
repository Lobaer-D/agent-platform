"""Reconcile temporary sandbox workspaces with the session database.

Temporary sessions (``tmp_<session_id>``) own a workspace directory and,
once a sandbox operation happens, a sandbox. Deleting the session cleans
both up, but a crash, a failed delete, or a server restart can leave
either behind. This reaper runs on a timer and removes only entries that
are:

* temporary (never shared-space workspaces),
* absent from every live session,
* older than the retention window.

The database enumeration is all-or-nothing: if any user's sessions
cannot be listed, the whole sweep is skipped rather than risking an
active sandbox.
"""

import asyncio
import logging
import shutil
import time
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from agentscope.workspace._opensandbox._constants import (
    METADATA_WORKSPACE_ID_KEY,
)

from ...db.models import AgentAssignment, User
from ..manager import TEMPORARY_WORKSPACE_PREFIX

logger = logging.getLogger(__name__)


class SandboxReaper:
    """Periodic cleanup for orphaned temporary workspaces and sandboxes."""

    def __init__(
        self,
        *,
        workspace_manager,
        storage,
        session_factory,
        workspace_root: str,
        interval_seconds: float = 3600.0,
        retention_seconds: float = 7 * 86400.0,
        page_size: int = 1000,
        dry_run: bool = False,
    ) -> None:
        self._manager = workspace_manager
        self._storage = storage
        self._session_factory = session_factory
        self._workspace_root = Path(workspace_root)
        self._interval = max(60.0, float(interval_seconds))
        self._retention = max(0.0, float(retention_seconds))
        self._page_size = max(1, int(page_size))
        self._dry_run = dry_run

    async def run(self) -> None:
        """Sweep forever; failures are logged and retried next tick."""
        while True:
            await asyncio.sleep(self._interval)
            try:
                await self.sweep_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("Sandbox reaper sweep failed")

    async def sweep_once(self) -> None:
        """One reconciliation pass over directories and sandboxes."""
        known = await self._known_session_ids()
        if known is None:
            logger.warning(
                "Sandbox reaper skipped: session enumeration was incomplete",
            )
            return
        await self._reap_directories(known)
        await self._reap_sandboxes(known)

    async def _known_session_ids(self) -> dict[str, set[str]] | None:
        """Map user id -> live session ids, or ``None`` if incomplete.

        The platform owns the user/agent assignment table, so enumerate
        assignments first and ask storage for each pair's sessions.
        """
        try:
            async with self._session_factory() as db:
                user_ids = (await db.scalars(select(User.id))).all()
                rows = (
                    await db.execute(
                        select(
                            AgentAssignment.user_id,
                            AgentAssignment.agent_id,
                        )
                    )
                ).all()
        except Exception:
            logger.exception("Sandbox reaper could not enumerate assignments")
            return None

        users = set(user_ids)
        known: dict[str, set[str]] = defaultdict(set)
        for user_id, agent_id in rows:
            if user_id not in users:
                continue
            try:
                records = await self._storage.list_sessions(user_id, agent_id)
            except Exception:
                logger.exception(
                    "Sandbox reaper could not list sessions for %s/%s",
                    user_id,
                    agent_id,
                )
                return None
            known[user_id].update(record.id for record in records)
        return known

    async def _reap_directories(self, known: dict[str, set[str]]) -> None:
        """Remove stale ``<user>/_default/<session>`` directories."""
        if not self._workspace_root.is_dir():
            return
        now = time.time()
        for user_dir in self._workspace_root.iterdir():
            if not user_dir.is_dir():
                continue
            default_dir = user_dir / "_default"
            if not default_dir.is_dir():
                continue
            user_sessions = known.get(user_dir.name, set())
            for session_dir in default_dir.iterdir():
                if not session_dir.is_dir():
                    continue
                if session_dir.name in user_sessions:
                    continue
                try:
                    age = now - session_dir.stat().st_mtime
                except OSError:
                    continue
                if age < self._retention:
                    continue

                workspace_id = (
                    f"{TEMPORARY_WORKSPACE_PREFIX}{session_dir.name}"
                )
                if self._dry_run:
                    logger.info(
                        "Sandbox reaper would remove %s and kill %s",
                        session_dir,
                        workspace_id,
                    )
                    continue
                shutil.rmtree(session_dir, ignore_errors=True)
                try:
                    await self._manager.purge(workspace_id)
                except Exception:
                    logger.exception(
                        "Sandbox reaper failed to purge %s",
                        workspace_id,
                    )

    async def _reap_sandboxes(self, known: dict[str, set[str]]) -> None:
        """Kill temporary sandboxes with no live session."""
        from opensandbox import SandboxManager
        from opensandbox.models.sandboxes import SandboxFilter

        all_known = set().union(*known.values()) if known else set()
        connection_config = getattr(
            self._manager,
            "_connection_config",
            lambda: None,
        )()
        manager = await SandboxManager.create(
            connection_config=connection_config,
        )
        try:
            page = 1
            while True:
                result = await manager.list_sandbox_infos(
                    SandboxFilter(
                        page=page,
                        page_size=self._page_size,
                    )
                )
                infos = result.sandbox_infos
                for info in infos:
                    await self._maybe_kill(
                        manager,
                        info,
                        all_known,
                    )
                if len(infos) < self._page_size:
                    break
                page += 1
        finally:
            try:
                await manager.close()
            except Exception:
                logger.warning(
                    "Sandbox reaper failed to close its probe manager",
                    exc_info=True,
                )

    async def _maybe_kill(
        self,
        manager,
        info,
        all_known: set[str],
    ) -> None:
        metadata = info.metadata or {}
        workspace_id = metadata.get(METADATA_WORKSPACE_ID_KEY)
        if not workspace_id or not workspace_id.startswith(
            TEMPORARY_WORKSPACE_PREFIX
        ):
            return
        session_id = workspace_id[len(TEMPORARY_WORKSPACE_PREFIX) :]
        if session_id in all_known:
            return

        created_at = info.created_at
        if created_at is None:
            return
        if created_at.tzinfo is None:
            created_at = created_at.replace(tzinfo=timezone.utc)
        age = (datetime.now(timezone.utc) - created_at).total_seconds()
        if age < self._retention:
            return

        if self._dry_run:
            logger.info(
                "Sandbox reaper would kill sandbox %s (%s)",
                info.id,
                workspace_id,
            )
            return
        try:
            await manager.kill_sandbox(info.id)
        except Exception:
            logger.exception(
                "Sandbox reaper failed to kill sandbox %s",
                info.id,
            )

"""Lazily apply the platform preset to a session workspace.

Creating a session must return immediately: provisioning a sandbox takes
seconds, and the UI should show the new session without waiting for it.
The preset's MCPs and skills are therefore applied on first use instead.

Every workspace entry point (the chat runner, the MCP/skill panels, the
file drawer) resolves the workspace through the manager, so the hook
lives there. It is idempotent per session and retries on the next access
if preparation fails.
"""

import asyncio
import hashlib
import json
import logging
import os
import shutil
import tarfile
import tempfile
import zipfile
from pathlib import Path
from typing import AsyncIterator

from sqlalchemy import select

from agentscope.mcp import MCPClient

from ..db.models import AgentAssignment, AgentSettings, utcnow
from ..agents.presets import AgentPreset, PresetSkill, load_preset

logger = logging.getLogger(__name__)

#: How many prepared sessions to remember. Evicting an old key only
#: means the next access re-runs the (idempotent) preset diff.
_PREPARED_LIMIT = 4096

#: Marker written inside ``sessions/<session_id>/`` after a successful
#: preset application. Keeping it in the session directory means the
#: upstream ``purge_session`` removes it together with the session's
#: other files.
_PREPARED_MARKER = ".prepared.json"
_PREPARED_VERSION = 1


def preset_digest(preset: AgentPreset) -> str:
    """Fingerprint the parts of a preset that live in the workspace.

    Model/knowledge/voice settings are applied to the session record,
    not the workspace, so changing them must not force a reinstall.
    Only MCPs and skills are hashed.
    """
    payload = {
        "mcps": [mcp.model_dump(mode="json") for mcp in preset.mcps],
        "skills": [skill.model_dump(mode="json") for skill in preset.skills],
    }
    encoded = json.dumps(payload, sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _marker_target(workspace, session_id: str):
    """Return ``(backend, marker_path)`` or ``(None, None)``."""
    get_backend = getattr(workspace, "get_backend", None)
    workdir = getattr(workspace, "workdir", "")
    if get_backend is None or not workdir or not session_id:
        return None, None
    backend = get_backend()
    path = backend.join_path(
        workdir,
        "sessions",
        session_id,
        _PREPARED_MARKER,
    )
    return backend, path


async def _is_prepared(workspace, session_id: str, digest: str) -> bool:
    """Whether this session's marker matches the current preset."""
    backend, path = _marker_target(workspace, session_id)
    if backend is None:
        return False
    try:
        raw = await backend.read_file(path)
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        return False
    return (
        isinstance(data, dict)
        and data.get("version") == _PREPARED_VERSION
        and data.get("digest") == digest
    )


async def _mark_prepared(workspace, session_id: str, digest: str) -> None:
    """Persist the marker; failures only cost a re-run next restart."""
    backend, path = _marker_target(workspace, session_id)
    if backend is None:
        return
    payload = json.dumps(
        {
            "version": _PREPARED_VERSION,
            "digest": digest,
            "prepared_at": utcnow().isoformat(),
        }
    ).encode("utf-8")
    try:
        await backend.write_file(path, payload)
    except Exception:
        logger.warning(
            "Failed to persist preparation marker for session %s",
            session_id,
            exc_info=True,
        )


async def _file_stream(path: Path) -> AsyncIterator[bytes]:
    with path.open("rb") as handle:
        while chunk := handle.read(65536):
            yield chunk


async def _skill_stream(
    *,
    settings,
    skill_hubs,
    owner_id: str,
    skill: PresetSkill,
) -> tuple[AsyncIterator[bytes], str]:
    """Open the configured archive, re-downloading from the hub if needed."""
    if skill.archive_path:
        path = Path(settings.data_dir) / skill.archive_path
        if path.is_file():
            return _file_stream(path), skill.fmt

    hub = skill_hubs.get(skill.hub_id)
    if hub is None:
        raise ValueError(f"技能源不存在：{skill.hub_id}")
    archive = await hub.download(owner_id, skill.card_id, skill.version)
    return archive.stream, archive.format


#: Per-user directory of unpacked skills. Session workspaces hard-link
#: files from here instead of holding their own copy.
_SHARED_SKILL_DIR = ".skill-cache"

#: Same ceiling AgentScope applies when it expands a skill archive.
_MAX_EXTRACTED_BYTES = 500 * 1024 * 1024


def safe_member_path(root: str, name: str) -> str:
    """Reject archive members that escape ``root``."""
    root_real = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root, name))
    if target != root_real and not target.startswith(root_real + os.sep):
        raise ValueError(f"unsafe archive member: {name}")
    return target


def extract_archive(
    archive: str,
    fmt: str,
    staging: str,
    *,
    max_bytes: int = _MAX_EXTRACTED_BYTES,
    max_files: int | None = None,
) -> None:
    """Extract a skill archive under ``staging`` with size/file ceilings."""
    total = 0
    count = 0
    if fmt == "zip":
        with zipfile.ZipFile(archive) as zf:
            for info in zf.infolist():
                total += info.file_size
                count += 0 if info.is_dir() else 1
                if total > max_bytes:
                    raise ValueError("skill archive exceeds size limit")
                if max_files is not None and count > max_files:
                    raise ValueError("skill archive has too many files")
                target = safe_member_path(staging, info.filename)
                if info.is_dir():
                    os.makedirs(target, exist_ok=True)
                    continue
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with zf.open(info) as src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)
        return

    mode = "r:gz" if fmt == "tar.gz" else "r"
    with tarfile.open(archive, mode) as tf:
        for member in tf:
            total += member.size
            count += 1 if member.isfile() else 0
            if total > max_bytes:
                raise ValueError("skill archive exceeds size limit")
            if max_files is not None and count > max_files:
                raise ValueError("skill archive has too many files")
            target = safe_member_path(staging, member.name)
            if member.isdir():
                os.makedirs(target, exist_ok=True)
            elif member.isfile():
                os.makedirs(os.path.dirname(target), exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    raise ValueError(f"unreadable archive member: {member.name}")
                with src, open(target, "wb") as dst:
                    shutil.copyfileobj(src, dst)


def _find_skill_root(staging: str) -> str:
    """Directory under ``staging`` that holds ``SKILL.md``."""
    if os.path.isfile(os.path.join(staging, "SKILL.md")):
        return staging
    for entry in os.listdir(staging):
        candidate = os.path.join(staging, entry)
        if os.path.isfile(os.path.join(candidate, "SKILL.md")):
            return candidate
    raise ValueError("技能包中没有 SKILL.md")


def _validate_skill(root: str) -> None:
    """Require the ``name``/``description`` front matter AgentScope reads."""
    import frontmatter

    with open(os.path.join(root, "SKILL.md"), "rb") as handle:
        raw = handle.read()
    try:
        doc = frontmatter.loads(raw.decode("utf-8-sig"))
    except Exception as exc:
        raise ValueError("SKILL.md 的 front matter 无法解析") from exc
    if not doc.get("name") or not doc.get("description"):
        raise ValueError("SKILL.md 缺少 name 或 description")


def _installed_skill_names(skills) -> set[str]:
    """Names a skill can be recognised by.

    ``SKILL.md`` front matter and the install directory can differ
    (e.g. ``name: qf-eco-code`` installed as ``生态环境法典工具箱``),
    and the preset keys skills by the latter.
    """
    names: set[str] = set()
    for skill in skills:
        names.add(skill.name)
        directory = getattr(skill, "dir", "")
        if directory:
            names.add(os.path.basename(directory))
    return names


def _free_dir_name(partition: str, name: str) -> str:
    candidate, counter = name, 1
    while os.path.exists(os.path.join(partition, candidate)):
        candidate = f"{name}-{counter}"
        counter += 1
    return candidate


def _link_tree(src: str, dst: str) -> None:
    """Mirror ``src`` at ``dst`` with hard links, copying if necessary.

    Hard links share file data across every session workspace, so a
    preset skill is stored once per user no matter how many sessions
    install it. Directories still get one entry per session, which is
    negligible compared with the skill payload.
    """
    os.makedirs(dst, exist_ok=True)
    for root, _dirs, files in os.walk(src):
        rel = os.path.relpath(root, src)
        target_root = dst if rel == "." else os.path.join(dst, rel)
        os.makedirs(target_root, exist_ok=True)
        for filename in files:
            source = os.path.join(root, filename)
            target = os.path.join(target_root, filename)
            try:
                os.link(source, target)
            except OSError:
                shutil.copy2(source, target)


async def _install_skill_shared(
    *,
    workspace,
    stream: AsyncIterator[bytes],
    fmt: str,
    name: str,
    agent_id: str | None,
) -> bool:
    """Install a skill into the shared per-user cache and link it in.

    The backend and the sandbox mount the same volume in ``pvc`` mode,
    so the backend can write the skill directly and skip streaming the
    archive through the gateway (seconds per fresh session). Returns
    ``False`` when the workspace is not locally reachable; the caller
    then falls back to ``WorkspaceService.install_skill``.
    """
    local_dir = getattr(workspace, "local_dir", "")
    user_root = getattr(workspace, "local_user_root", "")
    if not local_dir or not user_root or not os.path.isdir(user_root):
        return False

    partition = os.path.join(local_dir, "skills", agent_id or "default")
    cache_root = os.path.join(user_root, _SHARED_SKILL_DIR)
    tmp_root = tempfile.mkdtemp(prefix=".skill-tmp-", dir=user_root)
    archive = os.path.join(tmp_root, "archive")
    try:
        digest = hashlib.sha256()
        with open(archive, "wb") as out:
            async for chunk in stream:
                digest.update(chunk)
                out.write(chunk)

        key = digest.hexdigest()[:32]
        shared = os.path.join(cache_root, key, name)
        if not os.path.isfile(os.path.join(shared, "SKILL.md")):
            staging = os.path.join(tmp_root, "staging")
            os.makedirs(staging, exist_ok=True)
            extract_archive(archive, fmt, staging)
            root = _find_skill_root(staging)
            _validate_skill(root)
            os.makedirs(os.path.dirname(shared), exist_ok=True)
            try:
                os.replace(root, shared)
            except OSError:
                # Another session may have populated the same digest.
                if not os.path.isfile(os.path.join(shared, "SKILL.md")):
                    raise
            _prune_old_versions(cache_root, name, key)

        os.makedirs(partition, exist_ok=True)
        installed = _free_dir_name(partition, name)
        target = os.path.join(partition, installed)
        _link_tree(shared, target)

        try:
            skills = await workspace.list_skills(agent_id=agent_id)
        except Exception:
            shutil.rmtree(target, ignore_errors=True)
            raise
        if name in _installed_skill_names(skills):
            return True
        shutil.rmtree(target, ignore_errors=True)
        return False
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)


def _prune_old_versions(cache_root: str, name: str, current: str) -> None:
    """Drop unpacked copies of earlier versions of the same skill."""
    try:
        entries = os.listdir(cache_root)
    except OSError:
        return
    for entry in entries:
        if entry == current:
            continue
        stale = os.path.join(cache_root, entry, name)
        if os.path.isdir(stale):
            shutil.rmtree(stale, ignore_errors=True)


async def apply_preset(
    *,
    workspace,
    workspace_service,
    settings,
    skill_hubs,
    owner_id: str,
    agent_id: str,
    session_id: str,
    preset: AgentPreset,
) -> list[str]:
    """Force the platform preset onto ``workspace``; return warnings."""
    warnings: list[str] = []

    existing = await workspace.list_mcps(
        agent_id=agent_id,
        session_id=session_id,
    )
    wanted = {mcp.name: mcp for mcp in preset.mcps}
    for mcp in existing:
        if mcp.name not in wanted:
            await workspace.remove_mcp(
                mcp.name,
                agent_id=agent_id,
                session_id=session_id,
            )

    present = {mcp.name for mcp in existing}
    for name, spec in wanted.items():
        if name in present:
            continue
        try:
            await workspace.add_mcp(
                MCPClient.model_validate(spec.model_dump(mode="json")),
                agent_id=agent_id,
                session_id=session_id,
            )
        except Exception as exc:  # keep the session usable
            warnings.append(f"MCP {name} 启动失败：{exc}")

    installed = await workspace.list_skills(agent_id=agent_id)
    wanted_skills = {skill.name for skill in preset.skills}
    installed_names = _installed_skill_names(installed)
    for skill in installed:
        if skill.name not in wanted_skills and (
            os.path.basename(getattr(skill, "dir", "") or "")
            not in wanted_skills
        ):
            try:
                await workspace.remove_skill(skill.name, agent_id=agent_id)
            except KeyError:
                pass
    for skill in preset.skills:
        if skill.name in installed_names:
            continue
        try:
            stream, fmt = await _skill_stream(
                settings=settings,
                skill_hubs=skill_hubs,
                owner_id=owner_id,
                skill=skill,
            )
            installed_shared = False
            try:
                installed_shared = await _install_skill_shared(
                    workspace=workspace,
                    stream=stream,
                    fmt=fmt,
                    name=skill.name,
                    agent_id=agent_id,
                )
            except Exception:
                logger.warning(
                    "Direct skill install for %s failed; falling back to "
                    "the sandbox gateway",
                    skill.name,
                    exc_info=True,
                )
            if not installed_shared:
                stream, fmt = await _skill_stream(
                    settings=settings,
                    skill_hubs=skill_hubs,
                    owner_id=owner_id,
                    skill=skill,
                )
                await workspace_service.install_skill(
                    workspace,
                    stream,
                    fmt,
                    skill.name,
                    agent_id=agent_id,
                )
        except Exception as exc:  # keep the session usable
            warnings.append(f"技能 {skill.name} 安装失败：{exc}")

    return warnings


class WorkspacePreparer:
    """Apply the admin preset the first time a session workspace is used."""

    def __init__(self, *, session_factory, app_state, settings) -> None:
        self._session_factory = session_factory
        self._app_state = app_state
        self._settings = settings
        self._prepared: dict[tuple[str, str, str], None] = {}
        self._locks: dict[tuple[str, str, str], asyncio.Lock] = {}

    def _lock_for(self, key: tuple[str, str, str]) -> asyncio.Lock:
        lock = self._locks.get(key)
        if lock is None:
            lock = self._locks[key] = asyncio.Lock()
        return lock

    def _remember(self, key: tuple[str, str, str]) -> None:
        self._prepared[key] = None
        while len(self._prepared) > _PREPARED_LIMIT:
            oldest = next(iter(self._prepared))
            self._prepared.pop(oldest, None)
            lock = self._locks.get(oldest)
            # Never drop a lock someone may still hold: a new caller
            # would otherwise create a second lock for the same session.
            if lock is None or not lock.locked():
                self._locks.pop(oldest, None)

    async def ensure(
        self,
        user_id: str,
        agent_id: str,
        session_id: str,
        workspace,
    ) -> None:
        """Prepare ``workspace`` once for ``session_id``.

        Failures are logged and left unmarked so the next access retries.
        Preparation must never take down a chat turn: the agent can still
        run without the preset tools.
        """
        if not session_id:
            return
        key = (user_id, agent_id, session_id)
        if key in self._prepared:
            return

        async with self._lock_for(key):
            if key in self._prepared:
                return

            try:
                # Deletion resolves the workspace to purge it after the
                # session record is gone; there is nothing left to prepare.
                storage = getattr(self._app_state, "storage", None)
                if storage is not None:
                    record = await storage.get_session(
                        user_id,
                        agent_id,
                        session_id,
                    )
                    if record is None:
                        return

                async with self._session_factory() as db:
                    assignment = await db.scalar(
                        select(AgentAssignment).where(
                            AgentAssignment.user_id == user_id,
                            AgentAssignment.agent_id == agent_id,
                        )
                    )
                    if assignment is None:
                        # Not a platform-managed session (e.g. an internal
                        # AgentScope session); leave it untouched.
                        return
                    row = await db.get(
                        AgentSettings,
                        (assignment.owner_id, agent_id),
                    )
                    preset = load_preset(row)

                ensure_initialized = getattr(
                    workspace,
                    "ensure_initialized",
                    None,
                )
                # ``local_first`` (WeKnora mode) applies presets in the
                # backend process; the sandbox is created only when a
                # builtin tool actually runs.
                if ensure_initialized is not None and not getattr(
                    workspace,
                    "local_first",
                    False,
                ):
                    # A sandboxed preset with no MCPs or skills needs
                    # nothing from the sandbox. Leaving the workspace
                    # cold is what makes "create on first sandbox
                    # operation" real for plain chat sessions. Local
                    # workspaces keep the old reconcile path so stale
                    # MCPs/skills are still removed.
                    if not preset.mcps and not preset.skills:
                        self._remember(key)
                        return
                    await ensure_initialized()

                # A previous process (or replica) may have applied the
                # same preset already. The marker lives in the session
                # directory, so deleting the session cleans it up.
                marker_backend, _ = _marker_target(workspace, session_id)
                digest = (
                    preset_digest(preset)
                    if marker_backend is not None
                    else ""
                )
                if digest and await _is_prepared(
                    workspace, session_id, digest
                ):
                    self._remember(key)
                    return

                warnings = await apply_preset(
                    workspace=workspace,
                    workspace_service=self._app_state.workspace_service,
                    settings=self._settings,
                    skill_hubs=self._app_state.skill_hubs,
                    owner_id=assignment.owner_id,
                    agent_id=agent_id,
                    session_id=session_id,
                    preset=preset,
                )
                for warning in warnings:
                    logger.warning(
                        "Workspace preparation for %s: %s",
                        key,
                        warning,
                    )
                if digest and not warnings:
                    # Leave failed items unmarked so a restart retries
                    # them instead of treating a partial install as done.
                    await _mark_prepared(workspace, session_id, digest)
                self._remember(key)
            except Exception:
                logger.exception(
                    "Failed to prepare workspace for %s; will retry on "
                    "next access",
                    key,
                )

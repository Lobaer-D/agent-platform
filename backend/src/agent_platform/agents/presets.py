"""Admin-owned agent presets.

AgentScope has no agent-level slot for models, MCPs, skills, knowledge
bases or voice settings: those live on a session or a workspace. The
platform therefore stores one preset per admin agent and materialises
it when a user opens a new session.
"""

import tarfile
import zipfile
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from agentscope.app.storage import (
    ASRModelConfig,
    ChatModelConfig,
    RealtimeModelConfig,
    SessionKnowledgeConfig,
    TTSModelConfig,
)
from agentscope.mcp import MCPClient


class PresetSkill(BaseModel):
    """A skill the platform installs into an agent's workspace."""

    name: str
    source: Literal["hub", "upload", "market"] = "hub"
    hub_id: str = ""
    card_id: str = ""
    version: str | None = None
    # Market entry this skill was copied from; empty for direct uploads.
    market_id: str = ""
    # Path relative to Settings.data_dir, for uploaded archives.
    archive_path: str = ""
    fmt: Literal["zip", "tar", "tar.gz"] = "zip"


PermissionModeName = Literal[
    "default",
    "accept_edits",
    "explore",
    "bypass",
    "dont_ask",
]


class AgentPreset(BaseModel):
    """Everything an admin configures for one agent."""

    chat_model_config: ChatModelConfig | None = None
    fallback_chat_model_config: ChatModelConfig | None = None
    tts_model_config: TTSModelConfig | None = None
    asr_model_config: ASRModelConfig | None = None
    realtime_model_config: RealtimeModelConfig | None = None
    knowledge_config: SessionKnowledgeConfig | None = None
    # Tool-permission mode applied to every session created from this
    # preset. Users cannot change it afterwards.
    permission_mode: PermissionModeName = "default"
    mcps: list[MCPClient] = Field(default_factory=list)
    # Local MCP name -> market entry id. Used by the manual sync action.
    mcp_market_refs: dict[str, str] = Field(default_factory=dict)
    skills: list[PresetSkill] = Field(default_factory=list)


def load_preset(settings_row) -> AgentPreset:
    """Read a preset row, falling back to the legacy model column."""
    if settings_row is None:
        return AgentPreset()
    data = dict(settings_row.config or {})
    if not data.get("chat_model_config") and settings_row.chat_model_config:
        data["chat_model_config"] = settings_row.chat_model_config
    return AgentPreset.model_validate(data)


def credential_ids(preset: AgentPreset) -> set[str]:
    """Every credential the preset's model configs reference."""
    ids: set[str] = set()
    for config in (
        preset.chat_model_config,
        preset.fallback_chat_model_config,
        preset.tts_model_config,
        preset.asr_model_config,
        preset.realtime_model_config,
    ):
        if config is not None and config.credential_id:
            ids.add(config.credential_id)
    return ids


def knowledge_base_ids(preset: AgentPreset) -> list[str]:
    if preset.knowledge_config is None:
        return []
    return list(preset.knowledge_config.knowledge_base_ids)


async def validate_preset(
    preset: AgentPreset,
    owner_id: str,
    storage,
) -> None:
    """Reject presets whose resources do not belong to the admin.

    Raises:
        ValueError: With a user-facing reason.
    """
    if preset.tts_model_config is not None and preset.tts_model_config.voice_profile_id:
        raise ValueError(
            "语音配置不能引用个人语音档案；请直接选择预设音色。"
        )

    for credential_id in credential_ids(preset):
        if await storage.get_credential(owner_id, credential_id) is None:
            raise ValueError(f"凭据不存在：{credential_id}")

    for knowledge_base_id in knowledge_base_ids(preset):
        if await storage.get_knowledge_base(owner_id, knowledge_base_id) is None:
            raise ValueError(f"知识库不存在：{knowledge_base_id}")

    names = [mcp.name for mcp in preset.mcps]
    if len(names) != len(set(names)):
        raise ValueError("MCP 名称不能重复。")

    skill_names = [skill.name for skill in preset.skills]
    if len(skill_names) != len(set(skill_names)):
        raise ValueError("技能名称不能重复。")


def archive_format(filename: str) -> Literal["zip", "tar", "tar.gz"]:
    lowered = filename.lower()
    if lowered.endswith(".tar.gz") or lowered.endswith(".tgz"):
        return "tar.gz"
    if lowered.endswith(".zip"):
        return "zip"
    if lowered.endswith(".tar"):
        return "tar"
    raise ValueError("仅支持 .zip、.tar、.tar.gz 技能压缩包。")


def validate_skill_archive(path: Path, fmt: str) -> None:
    """Check the archive can yield a skill before we store it."""
    try:
        if fmt == "zip":
            names = zipfile.ZipFile(path).namelist()
        else:
            with tarfile.open(path) as archive:
                names = archive.getnames()
    except (OSError, tarfile.TarError, zipfile.BadZipFile) as exc:
        raise ValueError(f"无法读取技能压缩包：{exc}") from exc

    normalized = [name.replace("\\", "/").lstrip("/") for name in names]
    if not any(
        name == "SKILL.md" or name.endswith("/SKILL.md")
        for name in normalized
    ):
        raise ValueError("技能压缩包中没有 SKILL.md。")

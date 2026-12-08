import json

import httpx
import pytest

from agentscope.app._service import render_mcp
from agentscope.mcp import HttpMCPConfig, StdioMCPConfig

from agent_platform.agents.hubs import ModelScopeMCPHub, SkillHubCNHub

_CARD = {
    "slug": "github",
    "name": "Github",
    "description": "Interact with GitHub using the gh CLI.",
    "description_zh": "使用 gh CLI 与 GitHub 交互。",
    "iconUrl": "https://example.com/github.png",
    "version": "1.0.0",
    "downloads": 560280,
    "installs": 35756,
    "stars": 714,
    "updated_at": 1796288549185,
    "namespace": {"canonicalName": "@steipete/github"},
    "publisher": {"name": "steipete"},
    "subCategories": [{"key": "dev-git", "name": "Git 辅助"}],
    "source": "clawhub",
}

_DETAIL = {
    "slug": "github",
    "latestVersion": {"version": "1.0.0"},
    "owner": {"handle": "steipete"},
    "skill": {
        "slug": "github",
        "displayName": "Github",
        "summary_zh": "使用 gh CLI 与 GitHub 交互。",
        "iconUrl": "https://example.com/github.png",
        "stats": {"installs": 35756, "downloads": 560280, "stars": 714},
        "subCategories": [{"key": "dev-git", "name": "Git 辅助"}],
        "updatedAt": 1796288549185,
    },
}

_SKILL_MD = "\ufeff---\nname: github\ndescription: gh CLI\n---\n\n# GitHub Skill\n"


def _hub(handler) -> SkillHubCNHub:
    hub = SkillHubCNHub()
    hub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return hub


async def test_list_skills_maps_cards_and_paginates():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/skills"
        assert request.url.params["page"] == "2"
        assert request.url.params["keyword"] == "git"
        return httpx.Response(
            200,
            json={"code": 0, "data": {"skills": [_CARD], "total": 500}},
        )

    hub = _hub(handler)
    try:
        page = await hub.list_skills("u1", q="git", cursor="2", limit=40)
    finally:
        await hub._client.aclose()

    assert page.next_cursor == "3"
    card = page.cards[0]
    assert (card.hub_id, card.id, card.name) == ("skillhub", "github", "github")
    assert card.display_name == "Github"
    assert card.description == "使用 gh CLI 与 GitHub 交互。"
    assert card.tags == ["Git 辅助"]
    assert card.version == "1.0.0"
    assert card.author == "steipete"
    assert card.updated_at == pytest.approx(1796288549.185)
    assert (card.installs, card.downloads) == (35756, 560280)
    assert card.metadata["namespace"] == "@steipete/github"


async def test_list_skills_stops_at_last_page():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={"code": 0, "data": {"skills": [_CARD], "total": 1}},
        )

    hub = _hub(handler)
    try:
        page = await hub.list_skills("u1", limit=40)
    finally:
        await hub._client.aclose()

    assert page.next_cursor is None


async def test_get_skill_reads_skill_md_without_frontmatter():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v1/skills/github":
            return httpx.Response(200, json=_DETAIL)
        if request.url.path == "/api/v1/skills/github/file":
            assert request.url.params["path"] == "SKILL.md"
            return httpx.Response(200, text=_SKILL_MD)
        return httpx.Response(404)

    hub = _hub(handler)
    try:
        card = await hub.get_skill("u1", "github")
    finally:
        await hub._client.aclose()

    assert card.version == "1.0.0"
    assert card.markdown == "# GitHub Skill"
    assert card.installs == 35756


async def test_get_skill_missing_raises_key_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="not found")

    hub = _hub(handler)
    try:
        with pytest.raises(KeyError):
            await hub.get_skill("u1", "nope")
    finally:
        await hub._client.aclose()


async def test_download_streams_zip():
    payload = b"PK\x03\x04fake-zip-body"

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/v1/download"
        assert request.url.params["slug"] == "github"
        assert request.url.params["version"] == "1.0.0"
        return httpx.Response(200, content=payload)

    hub = _hub(handler)
    try:
        archive = await hub.download("u1", "github", "1.0.0")
        body = b"".join([chunk async for chunk in archive.stream])
    finally:
        await hub._client.aclose()

    assert archive.format == "zip"
    assert body == payload


# ----------------------------------------------------------------------
# ModelScope MCP hub
# ----------------------------------------------------------------------
_MS_STDIO = {
    "Id": 1137,
    "Name": "amap-maps",
    "ChineseName": "高德地图",
    "Path": "@amap",
    "Publisher": "@amap/amap-maps",
    "Abstract": "Amap maps MCP",
    "AbstractCN": "高德地图 MCP 服务",
    "Tags": [],
    "Category": ["location-services"],
    "GmtUpdated": 1796335219,
    "FromSiteIcon": "https://example.com/amap.png",
    "Readme": "# Amap",
    "ReadmeCN": "# 高德",
    "ServerConfig": [
        {
            "mcpServers": {
                "amap-maps": {
                    "args": ["-y", "@amap/amap-maps-mcp-server"],
                    "command": "npx",
                    "env": {"AMAP_MAPS_API_KEY": ""},
                },
            },
        },
    ],
    "StreamableHTTPServerConfig": None,
    "EnvSchema": {
        "properties": {
            "AMAP_MAPS_API_KEY": {
                "description": "高德开放平台 key",
                "type": "string",
            },
        },
        "required": ["AMAP_MAPS_API_KEY"],
        "type": "object",
    },
}

_MS_HTTP = {
    "Id": 21195,
    "Name": "BailianAutoMcp",
    "ChineseName": "百炼AutoMCP",
    "Path": "bailian",
    "Publisher": "bailian/BailianAutoMcp",
    "Abstract": "Bailian auto MCP",
    "AbstractCN": "百炼自动化 MCP",
    "Tags": ["AutoMcp"],
    "Category": ["search", "developer-tools"],
    "GmtUpdated": 1796348088,
    "FromSiteIcon": "",
    "ReadmeCN": "# 百炼",
    "ServerConfig": [],
    "StreamableHTTPServerConfig": [
        {
            "mcpServers": {
                "BailianAutoMcp": {
                    "headers": {"X-Dashscope-Service": "test"},
                    "type": "streamable_http",
                    "url": (
                        "https://dashscope.aliyuncs.com/api/v1/mcps/"
                        "BailianAutoMcp/mcp"
                    ),
                },
            },
        },
    ],
    "StreamableHTTPParameterSchema": {
        "properties": {
            "Authorization": {
                "category": "headers",
                "description": "百炼平台 API Key",
                "type": "string",
            },
        },
        "required": ["Authorization"],
        "type": "object",
    },
}


def _ms_hub(handler) -> ModelScopeMCPHub:
    hub = ModelScopeMCPHub()
    hub._client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return hub


def _ms_payload(records: list[dict], total: int | None = None) -> dict:
    return {
        "Code": 200,
        "Success": True,
        "Message": "success",
        "Data": {
            "McpServer": {
                "McpServers": records,
                "TotalCount": total if total is not None else len(records),
            },
        },
    }


async def test_modelscope_list_maps_stdio_card_and_renders_env():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "PUT"
        assert request.url.path == "/api/v1/dolphin/mcpServers"
        body = json.loads(request.content)
        assert body["PageNumber"] == 2
        assert body["PageSize"] == 40
        assert body["Query"] == "map"
        return httpx.Response(200, json=_ms_payload([_MS_STDIO], total=500))

    hub = _ms_hub(handler)
    try:
        page = await hub.list_mcps("u1", q="map", cursor="2", limit=40)
    finally:
        await hub._client.aclose()

    assert page.next_cursor == "3"
    card = page.cards[0]
    assert (card.hub_id, card.id, card.name) == (
        "modelscope",
        "@amap/amap-maps",
        "amap-maps",
    )
    assert card.display_name == "高德地图"
    assert card.description == "高德地图 MCP 服务"
    assert card.tags == ["location-services"]
    assert card.author == "@amap/amap-maps"
    assert card.updated_at == pytest.approx(1796335219)
    assert card.url == "https://www.modelscope.cn/mcp/servers/@amap/amap-maps"
    assert card.auth == "inputs"
    assert card.inputs_schema["required"] == ["AMAP_MAPS_API_KEY"]
    assert card.inputs_schema["properties"]["AMAP_MAPS_API_KEY"]["writeOnly"]

    client = render_mcp(card, {"AMAP_MAPS_API_KEY": "secret"})
    assert isinstance(client.mcp_config, StdioMCPConfig)
    assert client.mcp_config.command == "npx"
    assert client.mcp_config.env == {"AMAP_MAPS_API_KEY": "secret"}


async def test_modelscope_list_maps_streamable_http_headers():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ms_payload([_MS_HTTP]))

    hub = _ms_hub(handler)
    try:
        page = await hub.list_mcps("u1")
    finally:
        await hub._client.aclose()

    assert page.next_cursor is None
    card = page.cards[0]
    assert card.name == "BailianAutoMcp"
    assert card.icon_url is None
    config = card.config_template
    assert isinstance(config, HttpMCPConfig)
    assert config.headers == {
        "X-Dashscope-Service": "test",
        "Authorization": "${Authorization}",
    }
    assert card.inputs_schema["properties"]["Authorization"]["format"] == (
        "password"
    )

    client = render_mcp(card, {"Authorization": "Bearer sk-test"})
    assert client.mcp_config.headers["Authorization"] == "Bearer sk-test"


async def test_modelscope_normalizes_url_placeholders():
    record = {
        "Id": 1,
        "Name": "wuying-agentbay-mcp-server",
        "Path": "aliyun",
        "ServerConfig": [],
        "StreamableHTTPServerConfig": [
            {
                "mcpServers": {
                    "wuying_mcp_server": {
                        "env": {"APIKEY": "YOUR_API_KEY"},
                        "type": "Streamable HTTP",
                        "url": (
                            "https://agentbay.wuying.aliyuncs.com/v2/mcp"
                            "?APIKEY=<YOUR_API_KEY>&IMAGEID=<YOUR_IMAGEID>"
                        ),
                    },
                },
            },
        ],
        "StreamableHTTPParameterSchema": {
            "properties": {
                "APIKEY": {"category": "url", "type": "string"},
                "IMAGEID": {"category": "url", "type": "string"},
            },
            "required": ["APIKEY", "IMAGEID"],
            "type": "object",
        },
    }

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ms_payload([record]))

    hub = _ms_hub(handler)
    try:
        page = await hub.list_mcps("u1")
    finally:
        await hub._client.aclose()

    config = page.cards[0].config_template
    assert isinstance(config, HttpMCPConfig)
    assert config.url.endswith(
        "?APIKEY=${APIKEY}&IMAGEID=${IMAGEID}",
    )
    assert config.headers is None

    client = render_mcp(
        page.cards[0],
        {"APIKEY": "k", "IMAGEID": "i"},
    )
    assert client.mcp_config.url.endswith("?APIKEY=k&IMAGEID=i")


async def test_modelscope_skips_records_without_usable_config():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=_ms_payload(
                [{"Id": 1, "Name": "no-config", "Path": "someone"}],
                total=1,
            ),
        )

    hub = _ms_hub(handler)
    try:
        page = await hub.list_mcps("u1")
    finally:
        await hub._client.aclose()

    assert page.cards == []
    assert page.next_cursor is None


async def test_modelscope_get_mcp_matches_path_and_name():
    other = dict(_MS_STDIO, Id=999, Path="someone", Name="amap-maps")

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["Query"] == "@amap/amap-maps"
        return httpx.Response(200, json=_ms_payload([other, _MS_STDIO]))

    hub = _ms_hub(handler)
    try:
        card = await hub.get_mcp("u1", "@amap/amap-maps")
    finally:
        await hub._client.aclose()

    assert card.id == "@amap/amap-maps"
    assert card.author == "@amap/amap-maps"


async def test_modelscope_get_mcp_missing_raises_key_error():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=_ms_payload([]))

    hub = _ms_hub(handler)
    try:
        with pytest.raises(KeyError):
            await hub.get_mcp("u1", "nope")
    finally:
        await hub._client.aclose()


async def test_modelscope_hub_is_registered(app):
    assert "modelscope" in app.state.mcp_hubs
    assert app.state.mcp_hubs["modelscope"].display_name == "ModelScope"

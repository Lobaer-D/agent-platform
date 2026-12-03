import httpx
import pytest

from agent_platform.hubs import SkillHubCNHub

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

"""Hub clients that bypass the system HTTP proxy.

On Windows ``httpx`` reads the system proxy through
``urllib.request.getproxies()`` even when no ``HTTPS_PROXY`` variable is
set. When that proxy cannot reach GitHub / ClawHub the hub routes fail
with ``httpcore.ConnectError`` (and a 500 the admin UI cannot explain),
while a direct connection works. Hub traffic is public and does not need
the proxy, so these subclasses open ``trust_env=False`` clients.
"""

import asyncio
import random
from contextlib import AsyncExitStack
from typing import Any, AsyncIterator

import httpx

from agentscope.app.hub import (
    ClawSkillHub,
    GitHubMCPHub,
    HubError,
    SkillArchive,
    SkillCard,
    SkillHubBase,
    SkillHubPage,
)


class DirectGitHubMCPHub(GitHubMCPHub):
    """GitHub MCP registry client that connects directly."""

    async def __aenter__(self) -> "DirectGitHubMCPHub":
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            trust_env=False,
        )
        return self

    async def _request(self, path, params=None):
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                trust_env=False,
            )
        return await super()._request(path, params)


class DirectClawSkillHub(ClawSkillHub):
    """ClawHub client that connects directly."""

    async def __aenter__(self) -> "DirectClawSkillHub":
        self._client = httpx.AsyncClient(
            timeout=self.timeout,
            trust_env=False,
        )
        return self

    def _http(self):
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=self.timeout,
                trust_env=False,
            )
        return self._client


class SkillHubCNHub(SkillHubBase):
    """A skill hub backed by the SkillHub (skillhub.cn) registry.

    SkillHub is a Chinese aggregator over several upstream registries
    (ClawHub, enterprise publishers, ...). Its web API is not an
    AgentScope hub API, so this class maps it onto
    :class:`~agentscope.app.hub.SkillHubBase`:

    * ``GET /api/skills`` pages the catalog/downloads ranking and also
      accepts a ``keyword`` filter.
    * ``GET /api/v1/skills/{slug}`` returns the detail record and
      ``GET /api/v1/skills/{slug}/file?path=SKILL.md`` the markdown.
    * ``GET /api/v1/download?slug=...`` redirects to a zip on the CDN.

    The card id is the bare slug: SkillHub serves downloads by slug, so
    that is the only id its download endpoint accepts.
    """

    def __init__(
        self,
        hub_id: str = "skillhub",
        display_name: str = "SkillHub",
        description: str = "SkillHub 社区技能市场（skillhub.cn）。",
        icon_url: str | None = "https://skillhub.cn/favicon.ico",
        *,
        base_url: str = "https://api.skillhub.cn",
        web_url: str = "https://skillhub.cn",
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        super().__init__(hub_id, display_name, description, icon_url)
        self.base_url = base_url.rstrip("/")
        self.web_url = web_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "SkillHubCNHub":
        self._client = self._new_client()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _new_client(self) -> httpx.AsyncClient:
        # ``follow_redirects`` matters: the file and download endpoints
        # answer 302 to a CDN on another host.
        return httpx.AsyncClient(
            timeout=self.timeout,
            trust_env=False,
            follow_redirects=True,
            headers={"Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8"},
        )

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = self._new_client()
        return self._client

    async def _request(
        self,
        method: str,
        path: str,
        params: dict | None = None,
    ) -> httpx.Response:
        url = f"{self.base_url}{path}"
        for attempt in range(self.max_retries + 1):
            response = await self._http().request(
                method,
                url,
                params=params,
            )
            if response.status_code == 429 and attempt < self.max_retries:
                await response.aclose()
                await asyncio.sleep(1.0 + random.uniform(0, 1))
                continue
            if response.status_code >= 400:
                body = response.text[:500]
                await response.aclose()
                raise HubError(
                    self.hub_id,
                    response.status_code,
                    body,
                )
            return response
        raise HubError(
            self.hub_id,
            429,
            "Rate limit exceeded after retries",
        )

    async def _get_json(
        self,
        path: str,
        params: dict | None = None,
    ) -> dict:
        response = await self._request("GET", path, params)
        try:
            return response.json()
        finally:
            await response.aclose()

    async def list_skills(
        self,
        user_id: str,
        q: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> SkillHubPage:
        """Browse or search the SkillHub catalog.

        Pagination is page-numbered upstream; the page number is encoded
        into the opaque cursor.
        """
        try:
            page = max(1, int(cursor or 1))
        except (TypeError, ValueError):
            page = 1

        params: dict = {
            "page": page,
            "pageSize": limit,
            "sortBy": "downloads",
            "order": "desc",
        }
        if q:
            params["keyword"] = q

        payload = await self._get_json("/api/skills", params)
        if payload.get("code") not in (0, None):
            raise HubError(
                self.hub_id,
                502,
                str(payload.get("message") or "SkillHub 返回错误"),
            )

        data = payload.get("data") or {}
        records = data.get("skills") or []
        total = data.get("total")

        if isinstance(total, int):
            next_cursor = str(page + 1) if page * limit < total else None
        else:
            next_cursor = str(page + 1) if len(records) >= limit else None
        if not records:
            next_cursor = None

        return SkillHubPage(
            cards=[
                self._to_card(record)
                for record in records
                if record.get("slug")
            ],
            next_cursor=next_cursor,
        )

    async def get_skill(self, user_id: str, card_id: str) -> SkillCard:
        """Fetch one skill plus its ``SKILL.md`` body."""
        try:
            detail, markdown = await asyncio.gather(
                self._get_json(f"/api/v1/skills/{card_id}"),
                self._request(
                    "GET",
                    f"/api/v1/skills/{card_id}/file",
                    {"path": "SKILL.md"},
                ),
            )
        except HubError as exc:
            if exc.status_code == 404:
                raise KeyError(card_id) from exc
            raise

        try:
            body = markdown.text
        finally:
            await markdown.aclose()

        item = dict(detail.get("skill") or {})
        item.setdefault("slug", detail.get("slug") or card_id)
        latest = detail.get("latestVersion")
        if isinstance(latest, dict):
            item.setdefault("version", latest.get("version"))
        if isinstance(detail.get("owner"), dict):
            item.setdefault("ownerName", detail["owner"].get("handle"))

        card = self._to_card(item)
        card.markdown = _strip_frontmatter(body)
        return card

    async def download(
        self,
        user_id: str,
        card_id: str,
        version: str | None = None,
        chunk_size: int = 64 * 1024,
    ) -> SkillArchive:
        """Open the skill zip for streaming.

        The download endpoint answers with a 302 to a CDN zip, which the
        client follows before the body is read.
        """
        params: dict = {"slug": card_id}
        if version:
            params["version"] = version

        stack = AsyncExitStack()
        try:
            for attempt in range(self.max_retries + 1):
                response = await stack.enter_async_context(
                    self._http().stream(
                        "GET",
                        f"{self.base_url}/api/v1/download",
                        params=params,
                    ),
                )
                if response.status_code == 429 and attempt < self.max_retries:
                    await stack.aclose()
                    stack = AsyncExitStack()
                    await asyncio.sleep(1.0 + random.uniform(0, 1))
                    continue

                if response.status_code >= 400:
                    body = await response.aread()
                    if response.status_code == 404:
                        raise KeyError(card_id)
                    raise HubError(
                        self.hub_id,
                        response.status_code,
                        body.decode("utf-8", errors="replace")[:500],
                    )

                return SkillArchive(
                    "zip",
                    self._drain(stack, response, chunk_size),
                )
        except BaseException:
            await stack.aclose()
            raise

        raise HubError(
            self.hub_id,
            429,
            "Rate limit exceeded after retries",
        )

    @staticmethod
    async def _drain(
        stack: AsyncExitStack,
        response: httpx.Response,
        chunk_size: int,
    ) -> AsyncIterator[bytes]:
        try:
            async for chunk in response.aiter_bytes(chunk_size):
                yield chunk
        finally:
            await stack.aclose()

    def _to_card(self, item: dict) -> SkillCard:
        """Map one SkillHub catalog/detail record onto a card."""
        slug = item["slug"]
        namespace = item.get("namespace") or {}
        publisher = item.get("publisher") or {}
        stats = item.get("stats") or {}

        latest = item.get("latestVersion")
        if isinstance(latest, dict):
            version = latest.get("version")
        else:
            version = item.get("version")

        updated = item.get("updated_at", item.get("updatedAt"))
        updated_at = (
            float(updated) / 1000.0
            if isinstance(updated, (int, float))
            else None
        )

        description = (
            item.get("description_zh")
            or item.get("description")
            or item.get("summary_zh")
            or item.get("summary")
            or ""
        )
        tags = [
            category.get("name")
            for category in item.get("subCategories") or []
            if isinstance(category, dict) and category.get("name")
        ]
        author = (
            publisher.get("name")
            or item.get("ownerName")
            or namespace.get("displayName")
        )

        return SkillCard(
            hub_id=self.hub_id,
            id=slug,
            # ``name`` becomes a workspace directory name; the slug is
            # the registry's id and is marker-free.
            name=slug,
            display_name=item.get("name") or item.get("displayName") or slug,
            description=description,
            tags=tags,
            version=version,
            updated_at=updated_at,
            author=author,
            icon_url=item.get("iconUrl"),
            installs=item.get("installs", stats.get("installs")),
            downloads=item.get("downloads", stats.get("downloads")),
            url=item.get("homepage") or f"{self.web_url}/skills/{slug}",
            metadata={
                "namespace": namespace.get("canonicalName"),
                "source": item.get("source"),
                "stars": item.get("stars", stats.get("stars")),
            },
        )


def _strip_frontmatter(text: str) -> str:
    """Return the markdown body without its YAML front matter."""
    import frontmatter

    try:
        return frontmatter.loads(text.removeprefix("\ufeff")).content
    except Exception:
        return text

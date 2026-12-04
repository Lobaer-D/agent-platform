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
import re
from contextlib import AsyncExitStack
from typing import Any, AsyncIterator
from urllib.parse import quote

import httpx

from agentscope.app.hub import (
    ClawSkillHub,
    GitHubMCPHub,
    HubError,
    MCPCard,
    MCPHubBase,
    MCPHubPage,
    SkillArchive,
    SkillCard,
    SkillHubBase,
    SkillHubPage,
)
from agentscope.mcp import HttpMCPConfig, StdioMCPConfig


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


class ModelScopeMCPHub(MCPHubBase):
    """An MCP hub backed by the ModelScope (\u9b54\u642d) MCP marketplace.

    ModelScope exposes its catalog through a page-numbered JSON API:

    * ``PUT /api/v1/dolphin/mcpServers`` with ``PageNumber`` /
      ``PageSize`` / ``Query`` returns ``Data.McpServer.McpServers``.
    * Each record already carries the full README and, for most
      servers, a ready-made ``StreamableHTTPServerConfig`` or
      ``ServerConfig`` (stdio) entry plus the matching parameter schema.

    The card id is ``{Path}/{Name}`` because names alone are not unique
    across publishers (``@modelcontextprotocol/fetch`` vs
    ``myalone/fetch``). Records with neither a Streamable HTTP nor a
    stdio config are skipped: an SSE-only server cannot be represented
    by :class:`~agentscope.mcp.HttpMCPConfig`.
    """

    _NAME_PATTERN = re.compile(r"[^a-zA-Z0-9_-]+")
    _SECRET_HINTS = ("KEY", "TOKEN", "SECRET", "PASSWORD", "AUTH")

    def __init__(
        self,
        hub_id: str = "modelscope",
        display_name: str = "ModelScope",
        description: str = "\u9b54\u642d ModelScope MCP \u5e7f\u573a\u3002",
        icon_url: str | None = "https://www.modelscope.cn/favicon.ico",
        *,
        base_url: str = "https://www.modelscope.cn",
        web_url: str = "https://www.modelscope.cn",
        timeout: float = 30.0,
        max_retries: int = 3,
    ) -> None:
        super().__init__(hub_id, display_name, description, icon_url)
        self.base_url = base_url.rstrip("/")
        self.web_url = web_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self._client: httpx.AsyncClient | None = None

    async def __aenter__(self) -> "ModelScopeMCPHub":
        self._client = self._new_client()
        return self

    async def __aexit__(self, *exc: Any) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _new_client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            timeout=self.timeout,
            trust_env=False,
            follow_redirects=True,
            headers={
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Content-Type": "application/json",
            },
        )

    def _http(self) -> httpx.AsyncClient:
        if self._client is None:
            self._client = self._new_client()
        return self._client

    async def _post_json(self, path: str, body: dict) -> dict:
        url = f"{self.base_url}{path}"
        for attempt in range(self.max_retries + 1):
            response = await self._http().request("PUT", url, json=body)
            if response.status_code == 429 and attempt < self.max_retries:
                await response.aclose()
                await asyncio.sleep(1.0 + random.uniform(0, 1))
                continue
            if response.status_code >= 400:
                text = response.text[:500]
                await response.aclose()
                raise HubError(self.hub_id, response.status_code, text)
            try:
                payload = response.json()
            finally:
                await response.aclose()
            if payload.get("Success") is False or payload.get("Code") not in (
                200,
                None,
            ):
                raise HubError(
                    self.hub_id,
                    502,
                    str(payload.get("Message") or "ModelScope \u8fd4\u56de\u9519\u8bef"),
                )
            return payload
        raise HubError(self.hub_id, 429, "Rate limit exceeded after retries")

    async def list_mcps(
        self,
        user_id: str,
        q: str | None = None,
        cursor: str | None = None,
        limit: int = 20,
    ) -> MCPHubPage:
        try:
            page = max(1, int(cursor or 1))
        except (TypeError, ValueError):
            page = 1
        size = max(1, min(limit, 100))

        payload = await self._post_json(
            "/api/v1/dolphin/mcpServers",
            {
                "PageSize": size,
                "PageNumber": page,
                "Query": q or "",
                "Criterion": [],
            },
        )
        server = ((payload.get("Data") or {}).get("McpServer")) or {}
        records = server.get("McpServers") or []
        total = server.get("TotalCount")

        cards: list[MCPCard] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            card = self._to_card(record)
            if card is not None:
                cards.append(card)

        next_cursor: str | None = None
        if records:
            if isinstance(total, int):
                next_cursor = str(page + 1) if page * size < total else None
            else:
                next_cursor = str(page + 1) if len(records) >= size else None

        return MCPHubPage(cards=cards, next_cursor=next_cursor)

    async def get_mcp(self, user_id: str, card_id: str) -> MCPCard:
        payload = await self._post_json(
            "/api/v1/dolphin/mcpServers",
            {
                "PageSize": 100,
                "PageNumber": 1,
                "Query": card_id,
                "Criterion": [],
            },
        )
        records = (
            ((payload.get("Data") or {}).get("McpServer") or {}).get(
                "McpServers",
            )
            or []
        )
        for record in records:
            if not isinstance(record, dict):
                continue
            if self._card_id(record) == card_id:
                card = self._to_card(record)
                if card is not None:
                    return card
        # Fall back to a bare name when the record has no publisher path.
        for record in records:
            if record.get("Name") == card_id:
                card = self._to_card(record)
                if card is not None:
                    return card
        raise KeyError(card_id)

    def _to_card(self, item: dict) -> MCPCard | None:
        raw_name = item.get("Name") or ""
        name = self._sanitize_name(raw_name)
        if not name:
            return None
        config, schema = self._build_config(item)
        if config is None:
            return None

        path = (item.get("Path") or "").strip("/")
        card_id = f"{path}/{raw_name}" if path else raw_name
        updated = item.get("GmtUpdated")
        tags = [
            str(tag)
            for tag in (item.get("Tags") or []) + (item.get("Category") or [])
            if tag
        ]
        # De-duplicate while keeping the registry's ordering.
        tags = list(dict.fromkeys(tags))
        page_url = f"{self.web_url}/mcp/servers/{quote(raw_name)}"
        if path:
            page_url = (
                f"{self.web_url}/mcp/servers/"
                f"{quote(path, safe='@')}/{quote(raw_name)}"
            )

        return MCPCard(
            hub_id=self.hub_id,
            id=card_id,
            name=name,
            display_name=item.get("ChineseName") or raw_name or None,
            description=(
                item.get("AbstractCN")
                or item.get("Abstract")
                or item.get("TranslatedAbstract")
                or ""
            ),
            tags=tags,
            updated_at=float(updated) if isinstance(updated, (int, float)) else None,
            author=item.get("Publisher") or item.get("FromSiteAuthor"),
            icon_url=item.get("FromSiteIcon") or None,
            url=page_url,
            readme=(
                item.get("ReadmeCN")
                or item.get("Readme")
                or item.get("TranslatedReadme")
                or None
            ),
            auth="inputs" if schema.get("properties") else "none",
            inputs_schema=schema,
            config_template=config,
        )

    def _build_config(
        self,
        item: dict,
    ) -> tuple[StdioMCPConfig | HttpMCPConfig | None, dict]:
        """Pick the most usable transport and map its parameters."""
        for entry in item.get("StreamableHTTPServerConfig") or []:
            servers = (entry or {}).get("mcpServers") or {}
            for raw in servers.values():
                if not isinstance(raw, dict) or not raw.get("url"):
                    continue
                raw_schema = item.get("StreamableHTTPParameterSchema") or {}
                schema = self._clean_schema(raw_schema)
                properties = schema.get("properties") or {}
                raw_props = raw_schema.get("properties") or {}
                raw_env = raw.get("env") or {}
                mapping = _placeholder_map(properties, raw_env)
                headers = {
                    str(key): str(value)
                    for key, value in (raw.get("headers") or {}).items()
                }
                for prop in properties:
                    if (raw_props.get(prop) or {}).get("category") == "url":
                        continue
                    headers[prop] = "${%s}" % prop
                url = _replace_angle_placeholders(
                    str(raw["url"]),
                    mapping,
                )
                return (
                    HttpMCPConfig(url=url, headers=headers or None),
                    schema,
                )

        for entry in item.get("ServerConfig") or []:
            servers = (entry or {}).get("mcpServers") or {}
            for raw in servers.values():
                if not isinstance(raw, dict) or not raw.get("command"):
                    continue
                schema = self._clean_schema(item.get("EnvSchema") or {})
                properties = schema.get("properties") or {}
                raw_env = raw.get("env") or {}
                mapping = _placeholder_map(properties, raw_env)
                env = {
                    str(key): str(value)
                    for key, value in raw_env.items()
                }
                for prop in properties:
                    env[prop] = "${%s}" % prop
                args = [
                    _replace_angle_placeholders(str(arg), mapping)
                    for arg in (raw.get("args") or [])
                ]
                return (
                    StdioMCPConfig(
                        command=str(raw["command"]),
                        args=args or None,
                        env=env or None,
                    ),
                    schema,
                )

        return None, {}

    def _clean_schema(self, schema: dict) -> dict:
        """Strip registry-only keys and mask secret inputs."""
        properties: dict[str, dict] = {}
        for name, spec in (schema.get("properties") or {}).items():
            if not isinstance(spec, dict):
                continue
            prop = {
                key: value
                for key, value in spec.items()
                if key not in ("category", "test_value")
            }
            prop.setdefault("type", "string")
            upper = str(name).upper()
            if any(hint in upper for hint in self._SECRET_HINTS):
                prop["writeOnly"] = True
                prop["format"] = "password"
            properties[str(name)] = prop

        required = [
            str(name)
            for name in (schema.get("required") or [])
            if str(name) in properties
        ]
        return {
            "type": "object",
            "properties": properties,
            "required": required,
        }

    def _sanitize_name(self, raw: str) -> str | None:
        cleaned = self._NAME_PATTERN.sub("_", raw or "").strip("_")
        return cleaned or None

    @staticmethod
    def _card_id(item: dict) -> str:
        path = (item.get("Path") or "").strip("/")
        name = item.get("Name") or ""
        return f"{path}/{name}" if path else name


def _placeholder_map(properties: dict, raw_env: dict) -> dict[str, str]:
    """Map ModelScope's ``<TOKEN>`` spellings onto schema input names.

    A server may spell the placeholder after the property (``<APIKEY>``)
    or after the example value in its env block (``<YOUR_API_KEY>`` with
    ``APIKEY: YOUR_API_KEY``); support both.
    """
    mapping: dict[str, str] = {}
    for prop in properties:
        mapping[prop] = prop
        token = raw_env.get(prop)
        if isinstance(token, str) and token:
            mapping[token] = prop
    return mapping


_ANGLE_PLACEHOLDER = re.compile(r"<([A-Za-z0-9_]+)>")


def _replace_angle_placeholders(
    value: str,
    mapping: dict[str, str],
) -> str:
    """Turn ModelScope's ``<TOKEN>`` placeholders into ``${prop}`` ones."""
    props = sorted(
        dict.fromkeys(mapping.values()),
        key=len,
        reverse=True,
    )

    def replace(match: re.Match[str]) -> str:
        token = match.group(1)
        prop = mapping.get(token)
        if prop is None:
            upper = token.upper()
            prop = next(
                (
                    candidate
                    for candidate in props
                    if upper.endswith(candidate)
                    or upper.startswith(candidate)
                ),
                None,
            )
        return "${%s}" % prop if prop else match.group(0)

    return _ANGLE_PLACEHOLDER.sub(replace, value)


def _strip_frontmatter(text: str) -> str:
    """Return the markdown body without its YAML front matter."""
    import frontmatter

    try:
        return frontmatter.loads(text.removeprefix("\ufeff")).content
    except Exception:
        return text

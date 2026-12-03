"""Hub clients that bypass the system HTTP proxy.

On Windows ``httpx`` reads the system proxy through
``urllib.request.getproxies()`` even when no ``HTTPS_PROXY`` variable is
set. When that proxy cannot reach GitHub / ClawHub the hub routes fail
with ``httpcore.ConnectError`` (and a 500 the admin UI cannot explain),
while a direct connection works. Hub traffic is public and does not need
the proxy, so these subclasses open ``trust_env=False`` clients.
"""

import httpx

from agentscope.app.hub import ClawSkillHub, GitHubMCPHub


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

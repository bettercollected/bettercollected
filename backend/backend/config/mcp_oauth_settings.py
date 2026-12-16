"""OAuth sign-in for the MCP server (``MCP_OAUTH_*``; docs/mcp-oauth-design.md).

Off (the default): the MCP server accepts workspace API keys only, exactly as
before, and no OAuth token is ever accepted. On: it also accepts the access
tokens of ``services/mcp_oauth`` that were issued for ``RESOURCE_URL``.

``RESOURCE_URL`` is the MCP server's public address, with the trailing slash
(``https://admin.bettercollected.com/api/v1/mcp/``): the audience every token
is bound to. It is a setting, never read from a request's Host header, so a
request cannot choose which audience it is checked against. Switched on without
it, every token is refused.

Read from the environment only, deliberately, like ``API_KEY_ROLES_ENABLED``:
until the authorization server and the consent page are released, the switch
must not be reachable from the admin portal's stored settings.
"""

from typing import Optional

from pydantic_settings import BaseSettings, SettingsConfigDict


class McpOAuthSettings(BaseSettings):
    ENABLED: bool = False
    RESOURCE_URL: Optional[str] = None
    ACCESS_TTL_SECONDS: int = 3600
    REFRESH_TTL_DAYS: int = 30
    REFRESH_MAX_DAYS: int = 90
    REFRESH_GRACE_SECONDS: int = 10
    # https hosts a client may redirect to besides loopback, matched exactly
    REDIRECT_HOSTS: str = "chatgpt.com,claude.ai"

    model_config = SettingsConfigDict(env_prefix="MCP_OAUTH_")

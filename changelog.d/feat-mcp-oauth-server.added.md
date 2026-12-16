- The MCP server's OAuth authorization server, behind `MCP_OAUTH_ENABLED` (off
  by default, environment only):
  - the protected resource and authorization server metadata;
  - `/api/v1/oauth/authorize`, `/token`, `/register` (dynamic client
    registration) and `/revoke`;
  - client ID metadata documents, fetched through the SSRF guard;
  - `MCP_OAUTH_REDIRECT_HOSTS`, the redirect host allow-list (`chatgpt.com` and
    `claude.ai` by default, plus loopback).

  The webapp relays the well-known discovery addresses to the backend. The
  consent page comes in a later release, so no app can connect yet.

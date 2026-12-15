- Redirects from the API to its own host are relative, so behind a TLS-terminating
  proxy a trailing-slash redirect no longer points the client at `http://` (where
  it could send its API key or cookies unencrypted). The MCP endpoint answers at
  `/api/v1/mcp` as well as `/api/v1/mcp/`, without a redirect.

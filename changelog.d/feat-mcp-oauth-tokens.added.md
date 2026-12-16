- The MCP server can accept OAuth access tokens as well as workspace API keys,
  behind `MCP_OAUTH_ENABLED` (off by default, environment only). A token acts as
  the person who granted it in one workspace, limited to the scopes they
  granted, and their rights are checked again on every call. It is audited
  under its connection and rate-limited like a key. This adds the token store
  (migration 0042: five new tables, empty while the switch is off) and a daily
  purge. The sign-in endpoints and the consent page follow in later releases
  (docs/mcp-oauth-design.md).

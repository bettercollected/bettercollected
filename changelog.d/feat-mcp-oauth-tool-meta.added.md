- Every MCP tool now has a title and explicit behaviour hints (`readOnlyHint`,
  `destructiveHint`, `openWorldHint`, and `idempotentHint` where it applies),
  which OpenAI's app review requires. `publish_form` and `update_form` are
  marked destructive, and `publish_form` is the only open-world tool.
- With `MCP_OAUTH_ENABLED` on, a tool refused to an OAuth connection for a
  scope it was not granted carries `_meta["mcp/www_authenticate"]`
  (`error="insufficient_scope"`, naming the scopes to sign in again for), so
  ChatGPT can ask the user to grant it. API keys get the same refusal as
  before.

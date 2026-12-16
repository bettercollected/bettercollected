- The Claude plugin 1.0.0 signs in with your bettercollected account instead of
  asking for a workspace API key: you choose the workspace and the scopes on the
  consent screen, and revoke access under "Connected AI apps" on the AI → MCP page.
  Self-hosted instances and other MCP clients still use API keys
  (docs/api/README.md#mcp-server).
- A ChatGPT plugin package for OpenAI's plugin directory (plugins/chatgpt): the
  listing, the review test cases, the hosted MCP server with OAuth sign-in, and
  the same `forms` skill as the Claude plugin, kept identical by a test.

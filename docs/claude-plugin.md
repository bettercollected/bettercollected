# Claude plugin

The bettercollected plugin for Claude lives in
[`plugins/bettercollected`](../plugins/bettercollected/README.md), and this
repository is its plugin marketplace. The plugin's own README describes what it
does for users. This page covers installing it from this repository and working
on it.

## Install from this repository

```
/plugin marketplace add bettercollected/bettercollected
/plugin install bettercollected@bettercollected
```

The plugin connects to the hosted service at
`https://admin.bettercollected.com/api/v1/mcp/` (fixed in `.mcp.json`, as the
plugin directory requires). The server entry has no `headers`, so Claude Code
signs in with OAuth: the server answers its first call with `401` and
`WWW-Authenticate: Bearer resource_metadata=…`, and Claude Code discovers the
authorization server from there and identifies itself with its client ID
metadata document (CIMD), redirecting to `http://localhost:<port>/callback`.
No `oauth` block is needed in `.mcp.json`; that is only for servers without
DCR or CIMD. How the sign-in works on our side is in
[the design](mcp-oauth-design.md).

In Claude Code, a plugin server that needs sign-in shows as needing
authentication in `/mcp`: select `bettercollected` there and sign in in the
browser. The same menu signs in again and clears the stored sign-in
(`claude mcp login bettercollected` and `claude mcp logout bettercollected`
from a shell). Claude Code keeps the tokens in its credential store.

Up to version 0.2.3 the plugin asked for a workspace API key on install
(`userConfig.api_key`) and sent it as a Bearer token. Version 1.0.0 drops that,
which is why it is a major version: after updating, users sign in once.

For a self-hosted instance, don't install the plugin; add its MCP server with
a workspace API key as described in
[the API documentation](api/README.md#mcp-server). An `Authorization` header
there takes precedence: Claude Code sends it and doesn't run the OAuth flow.

## Develop

```bash
claude plugin validate ./plugins/bettercollected --strict
claude plugin validate . --strict          # the marketplace
claude --plugin-dir ./plugins/bettercollected
```

The plugin always talks to the hosted service. To try the tools against a local
stack, add the local server as in [the API documentation](api/README.md#mcp-server),
with `http://localhost:8000/api/v1/mcp/` as the address.

`.github/scripts/tests/test_plugins.py` checks the plugin's JSON (no
`Authorization` header or `userConfig.api_key`, the canonical MCP URL) and
that the `forms` skill is the same file as the ChatGPT plugin's copy
([`plugins/chatgpt`](../plugins/chatgpt/README.md)). Edit both copies
together.

Bump `version` in `plugins/bettercollected/.claude-plugin/plugin.json` for each
release: installed copies update only when it changes.

## The plugin directory's checks

The directory scans every file in the plugin folder. Its policy check refuses
text there that looks like commands or configuration: install steps, shell
commands, package manager names, `$VARIABLES`, `${user_config...}` outside
`.mcp.json`, and names of settings or credentials files. Keep such text on this
page or in `docs/api/README.md`, and keep the plugin's README and skill to what
the plugin does for users. Links into this repository from the plugin folder use
full `https://github.com/...` addresses, since the directory shows the folder on
its own.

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
plugin directory requires). On install, Claude Code asks for a workspace API
key (`userConfig.api_key` in `plugin.json`, marked `sensitive`), keeps it in its
credential store rather than in a settings file, and sends it as a Bearer token.

For a self-hosted instance, don't install the plugin; add its MCP server as
described in [the API documentation](api/README.md#mcp-server).

## Develop

```bash
claude plugin validate ./plugins/bettercollected --strict
claude plugin validate . --strict          # the marketplace
claude --plugin-dir ./plugins/bettercollected
```

The plugin always talks to the hosted service. To try the tools against a local
stack, add the local server as in [the API documentation](api/README.md#mcp-server),
with `http://localhost:8000/api/v1/mcp/` as the address.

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

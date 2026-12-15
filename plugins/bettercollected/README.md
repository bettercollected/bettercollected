# bettercollected plugin for Claude

Build, edit and publish privacy-friendly forms and read their responses in
[bettercollected](https://bettercollected.com) from Claude Code.

The plugin connects Claude to bettercollected's MCP server and adds a `forms`
skill that walks Claude through the workflow: following the workspace's AI
profile, outlining a form for your review, previewing edits before applying
them, setting a clear purpose for the data collected, and handling responses
as personal data.

## Install

```
/plugin marketplace add bettercollected/bettercollected
/plugin install bettercollected@bettercollected
```

On install, Claude Code asks for:

| Setting | What to enter |
|---|---|
| Workspace API key | A key starting with `bc_`. A workspace admin creates it on the dashboard under **AI → MCP**. Stored in Claude Code's credential store, not in your settings file. |
| MCP server URL | Keep the default (`https://admin.bettercollected.com/api/v1/mcp/`) for the hosted service. Self-hosted: `https://<your instance>/api/v1/mcp/`, with the trailing slash. |

Give the key only the scopes you need: `forms:read` to look at forms,
`forms:write` to create, edit and publish them, `responses:read` to read
responses. A key never does more than the admin who created it may do, and
every call is recorded in the workspace's API audit log. See
[API keys](../../docs/api-keys.md) and the [public API](../../docs/api/README.md).

## Use

Ask in plain words, for example:

- "Create a volunteer sign-up form for our beach clean-up, asking for name,
  email and which date they can come."
- "Add an optional dietary needs question to the event form, shown only when
  they join the dinner."
- "Show me the last 10 responses to the feedback form."
- "Are there pending deletion requests?"

Or invoke the skill directly with `/bettercollected:forms`.

## Tools

| Tool | Does |
|---|---|
| `get_ai_profile` | The workspace's guidelines and compliance requirements |
| `list_forms`, `get_form`, `get_form_spec` | Read forms |
| `create_form_outline`, `build_form_from_outline`, `create_form_with_ai`, `create_form` | Create draft forms |
| `dry_run_ops`, `update_form`, `validate_form` | Preview, apply and check edits |
| `publish_form` | Make a form accept responses |
| `list_responses`, `get_response` | Read responses |
| `list_deletion_requests` | The pending privacy deletion queue |

## Develop

Test a local checkout against a local stack (see the repository README) with
the server URL set to `http://localhost:8000/api/v1/mcp/`:

```bash
claude plugin validate ./plugins/bettercollected --strict
claude --plugin-dir ./plugins/bettercollected
```

Bump `version` in `.claude-plugin/plugin.json` for each release: installed
copies update only when it changes.

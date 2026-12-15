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

The plugin connects to the hosted service at
`https://admin.bettercollected.com/api/v1/mcp/`. On install, Claude Code asks
for a **workspace API key**: a key starting with `bc_` that a workspace admin
creates on the dashboard under **AI → MCP**. It is stored in Claude Code's
credential store, not in your settings file.

### Self-hosted instances

The plugin's server address is fixed to the hosted service. For your own
instance, don't install the plugin; add its MCP server yourself, with the key
read from an environment variable when Claude Code connects (the single quotes
keep it out of the saved configuration):

```bash
export BETTERCOLLECTED_API_KEY=bc_...
claude mcp add --transport http bettercollected \
  https://<your instance>/api/v1/mcp/ \
  --header 'Authorization: Bearer ${BETTERCOLLECTED_API_KEY}'
```

Use `https://` and end the address with `/mcp/`, trailing slash included:
without the slash the server answers with a redirect, and a client that
follows it may send your API key along. The `forms` skill is in
[`skills/forms/SKILL.md`](skills/forms/SKILL.md) if you want its guidance too.

### Scopes

Give the key only the scopes you need:

| Scope | Lets Claude | The key's creator must hold |
|---|---|---|
| `forms:read` | list and read forms, check form specs, read the AI profile | `form.read` |
| `forms:write` | create, edit and publish forms | `form.edit` |
| `responses:read` | list and read responses | `response.read` and `response.export` |
| `deletion_requests:read` | list pending deletion requests | `privacy.manage` |

A key limited to a list of forms cannot create forms (403 `key_form_scope`)
and cannot carry `deletion_requests:read`. A key never does more than the
person who created it may do at that moment, and every call is recorded in the
workspace's API audit log. See [API keys](../../docs/api-keys.md) and the
[public API](../../docs/api/README.md).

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

```bash
claude plugin validate ./plugins/bettercollected --strict
claude --plugin-dir ./plugins/bettercollected
```

The plugin always talks to the hosted service. To try the tools against a
local stack (see the repository README), add the local server as in
[Self-hosted instances](#self-hosted-instances), with
`http://localhost:8000/api/v1/mcp/` as the address.

Bump `version` in `.claude-plugin/plugin.json` for each release: installed
copies update only when it changes.

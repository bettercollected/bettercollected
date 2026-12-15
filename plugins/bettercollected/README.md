# bettercollected plugin for Claude

Build, edit and publish privacy-friendly forms and read their responses in
[bettercollected](https://bettercollected.com) from Claude.

The plugin connects Claude to bettercollected's hosted MCP server and adds a
`forms` skill that walks Claude through the workflow: following the
workspace's AI profile, outlining a form for your review, previewing edits
before applying them, setting a clear purpose for the data collected, and
handling responses as personal data.

## Before you start

You need a **workspace API key**: a key starting with `bc_` that a workspace
admin creates on the bettercollected dashboard under **AI → MCP**. Claude asks
for it when you install the plugin and keeps it private.

The plugin works with the hosted service at bettercollected.com. For a
self-hosted instance, see the
[installation notes](https://github.com/bettercollected/bettercollected/blob/develop/docs/claude-plugin.md).

## Scopes

Give the key only the scopes you need:

| Scope | Lets Claude | The key's creator must hold |
|---|---|---|
| `forms:read` | list and read forms, check form specs, read the AI profile | `form.read` |
| `forms:write` | create, edit and publish forms | `form.edit` |
| `responses:read` | list and read responses | `response.read` and `response.export` |
| `deletion_requests:read` | list pending deletion requests | `privacy.manage` |

A key limited to a list of forms cannot create forms and cannot carry
`deletion_requests:read`. A key never does more than the person who created
it may do at that moment, and every call is recorded in the workspace's API
audit log. See [API keys](https://github.com/bettercollected/bettercollected/blob/develop/docs/api-keys.md).

## Use

Ask in plain words, for example:

- "Create a volunteer sign-up form for our beach clean-up, asking for name,
  email and which date they can come."
- "Add an optional dietary needs question to the event form, shown only when
  they join the dinner."
- "Show me the last 10 responses to the feedback form."
- "Are there pending deletion requests?"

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

## Privacy

Responses are personal data. The plugin's skill tells Claude to read responses
only when you ask, show only what you asked for, and never copy them elsewhere
unless you ask. Give the key `responses:read` only if Claude should read
responses at all. See the
[privacy policy](https://bettercollected.com/privacy-policy/).

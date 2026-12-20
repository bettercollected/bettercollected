# bettercollected plugin for Claude

Build, edit and publish privacy-friendly forms and read their responses in
[bettercollected](https://bettercollected.com) from Claude.

The plugin connects Claude to bettercollected's hosted MCP server and adds a
`forms` skill that walks Claude through the workflow: following the
workspace's AI profile, outlining a form for your review, previewing edits
before applying them, setting a clear purpose for the data collected, and
handling responses as personal data.

## Install

In Claude Code:

```
/plugin marketplace add bettercollected/bettercollected
/plugin install bettercollected@bettercollected
```

## Sign in

You sign in with your bettercollected account; there is no key to copy. The
first time Claude connects, it opens bettercollected in your browser:

1. Sign in to bettercollected, if you aren't already, with your workspace's
   single sign-on or two-step verification if it requires them.
2. On the consent screen, choose the **workspace** Claude may work in and the
   **scopes** it gets (below). The screen names the app asking for access and
   where it will send you back.
3. Select **Approve**. You return to Claude, which can now use the tools.

Claude stays signed in while you use it (up to 90 days), and asks you to sign
in again after that, or when access was revoked. Connecting is open to
workspace admins; an admin can let members connect apps too, within their own
rights.

The plugin works with the hosted service at bettercollected.com. For a
self-hosted instance, see [Self-hosted instances](#self-hosted-instances).

## Scopes

Grant only what you need. The consent screen offers a scope only when your own
role in the workspace allows it:

| Scope | Lets Claude | You must hold |
|---|---|---|
| `forms:read` | list and read forms, check form specs, read the AI profile | `form.read` |
| `forms:write` | create, edit and publish forms | `form.edit` |
| `responses:read` | list and read responses | `response.read` and `response.export` |
| `deletion_requests:read` | list pending deletion requests | `privacy.manage` |
| `offline_access` | stay signed in without asking you again every hour | |

`responses:read` and `deletion_requests:read` each need an extra tick on the
consent screen, since they show respondents' answers and contact details.
Claude never does more than you may do at that moment: if your role changes or
you leave the workspace, its next call is checked against your new rights.
The workspace's audit log records when Claude is connected and when its access
is revoked.

## Revoke access

On the bettercollected dashboard, open **AI → MCP** and find **Connected AI
apps**. Under **Your connections** you can revoke your own; workspace admins
also see **Connections in this workspace** and can revoke any of them. Revoking ends Claude's access at
once.

## Self-hosted instances

The plugin always connects to the hosted service. For your own instance, add
its MCP server to Claude yourself, with a **workspace API key** (a key starting
with `bc_` that a workspace admin creates under **AI → MCP**) sent as a Bearer
token in the `Authorization` header. The
[API documentation](https://github.com/bettercollected/bettercollected/blob/develop/docs/api/README.md#mcp-server)
shows how. The same works for other MCP clients, and for the hosted service if
you prefer a key to signing in; see
[API keys](https://github.com/bettercollected/bettercollected/blob/develop/docs/api-keys.md)
for a key's scopes and limits.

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

## Which AI model writes the result

Three tools have another AI model write their result, not Claude:

- `create_form_outline` writes a form outline from your prompt and, if you
  give one, the text of a document;
- `create_form_with_ai` writes a whole draft form from your prompt;
- `build_form_from_outline` with `fill_gaps` (on by default) fills in what an
  outline leaves out, such as the choices of a choice question.

On the hosted service at bettercollected.com, bettercollected's servers send
your prompt (and that document text, or the outline) to **OpenAI**, whose
model writes the outline or form; Claude then shows you the result. Nothing is
sent until a workspace admin has turned on AI for the workspace, and the
workspace's settings name the provider it was turned on for. All other tools
read or change your workspace directly and use no other AI model. A
self-hosted instance uses the provider its operator configures: OpenAI,
Google Gemini, or its own model.

## Privacy

Responses are personal data. The plugin's skill tells Claude to read responses
only when you ask, show only what you asked for, and never copy them elsewhere
unless you ask. Grant `responses:read` only if Claude should read responses at
all. See the [privacy policy](https://bettercollected.com/privacy-policy/).

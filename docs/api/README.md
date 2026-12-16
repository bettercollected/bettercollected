# Public API v1

A REST API for working with forms as code: create, read, change and publish
forms as [form spec v1](../spec/README.md) documents, and read their
responses. It offers the same things as the MCP server and runs on the same
services.

- Base URL: `https://<your instance>/api/v1/public/v1`
- OpenAPI document: [`public-v1.openapi.json`](public-v1.openapi.json), also
  served at `/api/v1/public/v1/openapi.json`. The API serves no interactive
  docs page; open the document in the OpenAPI viewer of your choice
- SDKs: [`sdk/typescript`](../../sdk/typescript) and
  [`sdk/python`](../../sdk/python) (with the `bettercollected` command line
  tool, which can also copy a form between workspaces:
  [environments](../environments.md))

## Authentication

Send a workspace API key as a Bearer token:

```
Authorization: Bearer bc_...
```

A workspace admin creates, edits and revokes keys on the dashboard's **AI → MCP**
tab (`/<workspace>/dashboard/ai/mcp`). A key
works in its own workspace only. Cookies are never read, so a browser session
cannot be used against this API.

| Scope | Allows | The key's creator must hold |
|---|---|---|
| `forms:read` | list, read and validate forms | `form.read` |
| `forms:write` | create, replace, edit and publish forms | `form.edit` |
| `forms:delete` | delete forms, and with them their responses (`forms:write` does not allow it) | `form.delete` |
| `responses:read` | list and read responses | `response.read` and `response.export` |
| `deletion_requests:write` | close a respondent's deletion request | `privacy.manage` |
| `submissions:write` | create responses, and change those this key made ([submissions](../submissions-api.md); off unless the server turns it on) | `form.edit` |

The creator's permissions are checked on every call: a key never does more
than the person who created it may do at that moment. Every call is recorded
in the workspace's API audit log.

An admin can also limit a key to a role (Editor, Reviewer, Viewer or Privacy
officer) and to a list of forms, when the server has API key roles switched
on. The limits only ever narrow what the creator may do. A form that is not on
the key's list answers exactly as a form that does not exist (404). The one
exception is a key that also carries a list of forms it may submit to
(`submissionFormIds`): the two submissions endpoints answer 403
`form_not_allowed` for any form outside that list, because that check reads
only the id in the path, so a form that exists and one that does not answer
alike and nothing is revealed. A call the key's role does not allow is a 403
`key_role_lacks_permission`. A key limited to a list of forms cannot create
forms (`POST /forms`, and the MCP tools that create one): 403
`key_form_scope`.

How a key's rights are worked out (the creator's, narrowed by the key's role
and list, on every request), what happens when its creator is demoted or leaves
(the key's rights shrink, and a creator who leaves has their keys revoked), and
what the server switch `API_KEY_ROLES_ENABLED` does when it is off (limits that
are already stored are still enforced) are in [API keys](../api-keys.md).

## MCP server

The same keys work with the MCP server at `https://<your instance>/api/v1/mcp/`.
The [Claude plugin](../../plugins/bettercollected) and the
[ChatGPT plugin](../../plugins/chatgpt) connect to the hosted service, where
users sign in with their bettercollected account (OAuth) instead of using a key
([design](../mcp-oauth-design.md)). Keys remain the way in for self-hosted
instances and for MCP clients that don't sign in with OAuth. For your own
instance, add its MCP server to Claude Code yourself, with the key read from an
environment variable when Claude Code connects (the single quotes keep it out
of the saved configuration):

```bash
export BETTERCOLLECTED_API_KEY=bc_...
claude mcp add --transport http bettercollected \
  https://<your instance>/api/v1/mcp/ \
  --header 'Authorization: Bearer ${BETTERCOLLECTED_API_KEY}'
```

Use `https://` and end the address with `/mcp/`, trailing slash included. For a
local stack, use `http://localhost:8000/api/v1/mcp/`. The plugin's `forms` skill
([`SKILL.md`](../../plugins/bettercollected/skills/forms/SKILL.md)) has guidance
on using the tools well.

A self-hosted instance that turns OAuth on (`MCP_OAUTH_ENABLED` and
`MCP_OAUTH_RESOURCE_URL`, see [the design](../mcp-oauth-design.md#settings))
can be added without the `--header` option; Claude Code then signs in through
the browser. With the header, Claude Code always sends the key and never signs
in.

## Endpoints

| Method and path | What it does |
|---|---|
| `GET /forms?page&size` | The workspace's forms, paginated |
| `POST /forms` | Create a draft from a whole document (all or nothing) |
| `POST /forms/validate` | Check a document; stores nothing |
| `GET /forms/{formId}` | The form as a document, with an `ETag` |
| `PUT /forms/{formId}` | Replace the form from a document; needs `If-Match` |
| `POST /forms/{formId}/replace/dry-run` | What a `PUT` would store, and the diff |
| `POST /forms/{formId}/ops` | Apply edit operations (atomic by default) |
| `POST /forms/{formId}/ops/dry-run` | Preview operations; stores nothing |
| `POST /forms/{formId}/publish` | Publish, with the product's publish checks |
| `DELETE /forms/{formId}` | Delete the form and the responses collected through it (`forms:delete`) |
| `GET /forms/{formId}/responses?page&size` | Response summaries, most recent first |
| `GET /forms/{formId}/responses/{responseId}` | One response with its answers |
| `POST /forms/{formId}/responses/{responseId}/deletion-request/close` | Close a pending deletion request as `completed` or `declined` |
| `POST /forms/{formId}/submissions` | Submit a response to a published form, through the respondent's own checks ([details](../submissions-api.md)) |
| `PATCH /forms/{formId}/submissions/{responseId}` | Change answers of a response the same key made |

### Replacing a form

`PUT` replaces the form's content: title, welcome page, pages and their
fields, endings, theme, hidden fields and section titles. In `trust` and
`logo`, a key you leave out keeps its stored value; send `""` to clear a
text. The logo image is set by uploading it in the product; a `logo.url` in
a document is ignored.

### Versions

`GET /forms/{formId}` answers an `ETag`. Send it back as `If-Match`:

- `PUT` requires it: 428 without, 412 when the form changed since. The write
  itself is conditional, so a save that lands at the same moment also gives
  412, never a lost update.
- `POST .../ops` accepts it: when given, a stale one gives 412.

Successful writes answer the new `ETag`.

### Operations

The operations are those of the MCP `update_form` tool (`add_field`,
`update_field`, `move_page`, `set_field_validation`, `add_ending`,
`update_ending`, `remove_ending`, ...), with client
references: an op that creates a page or field takes `"ref": "<name>"`, and
later ops in the same batch use `"$ref:<name>"` as its id. `set_field_rules`
sets the field rules of a question (form spec "Field rules"); it, like a
document with `rules`, is refused with 422 `field_rules_disabled` until the
server has field rules switched on. At most 200 operations per batch. With `atomic` (the default here), any failed
operation is a 422 `ops_failed` listing every failure, and nothing is
stored.

### Responses

Only the workspace's own responses are returned. A response with a pending
deletion request carries `deletionRequest: {"status": "pending"}`; honour it
in every copy you keep. Staff close it with
`POST .../deletion-request/close`: `{"outcome": "completed"}` deletes the
workspace's stored copy, `{"outcome": "declined", "reason": "..."}` keeps it
with one of the fixed reasons (`legal_obligation`, `legal_claims`,
`public_interest`, `identity_not_verified`, `other`), which the respondent
sees; a closed request answers 409. Who answered (email, identity) and captured URL
parameters are never returned. Values of internal (staff-only) fields are
returned as `internalAnswers`.

## Retries

`POST /forms`, `POST .../ops`, `POST .../publish` and the submissions
endpoints accept an `Idempotency-Key` header (1 to 255 printable characters). Within 24 hours,
the same key with the same request (method, path and body) returns the first
response with `Idempotent-Replayed: true` and runs nothing again (a created or
edited form is returned as it is now, with its current `ETag`); the same
key with a different request is refused with 422 `idempotency_key_reused`.
Keys are per API key.

## Limits

- Requests per API key: 120 a minute by default, and 600 a minute for all of
  a workspace's keys together (`API_PUBLIC_API_REQUESTS_PER_WINDOW`,
  `API_PUBLIC_API_WORKSPACE_REQUESTS_PER_WINDOW`,
  `API_PUBLIC_API_WINDOW_SECONDS`); beyond that 429 with `Retry-After`. The
  submissions endpoints count against a budget of their own (the same
  ceilings), so reads never use it up. The MCP server counts a key's tool
  calls against the same ceilings, in budgets of their own (a tool call is a
  request); a call over them is refused with the same text and `Retry-After`
  seconds.
- Lists: `size` at most 100, `page` at most 10000.
- Request bodies: at most 1 MB (413). A document has at most 200 pages and
  2000 fields.
- JSON nesting: a request body nested more than 128 levels deep (arrays and
  objects together) is refused with 422 `body_too_deep`, before it is read.
  A typical form spec nests under ten levels; a rich-text title may nest up to 64.

## Errors

Every error has one shape:

```json
{
  "code": "invalid_spec",
  "message": "The document is not a valid form spec.",
  "errors": [{ "path": "/pages/0/fields/1/type", "message": "..." }]
}
```

`code` is stable and meant for programs; `path` is a JSON pointer into the
request body.

The codes that say why a key was refused:

| Code | Status | Meaning |
|---|---|---|
| `missing_scope` | 403 | The key was not given the scope the call needs. |
| `key_creator_lacks_permission` | 403 | The person who created the key no longer holds the permission (or has left, or is disabled). |
| `key_role_lacks_permission` | 403 | The key's role does not allow the permission the message names. |
| `key_form_scope` | 403 | The key is limited to a list of forms, so it cannot create a form. |

A form that does not exist, one that is not on the key's list and one that is
closed to the key's creator all answer the same 404 (the submissions
endpoints' `form_not_allowed`, above, is the one exception, and it too reads
only the id in the path).

## Changing the API

The OpenAPI document is generated from the code. After changing an endpoint
or its models, regenerate it from `backend/`:

```bash
uv run python -m backend.app.public_api.openapi
```

A test fails when the committed file is out of date. Then regenerate the
SDK types (see each SDK's README).

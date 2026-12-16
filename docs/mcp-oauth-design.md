# Design: OAuth sign-in for the MCP server, and the ChatGPT plugin

Status: **reviewed, open questions decided** ([Decisions](#decisions)). Rollout
PR 1 (the token store and MCP acceptance), PR 2 (the authorization server) and
PR 3 (consent, "Connected apps" and the "Who may connect AI apps" setting) and
the MCP server part of PR 4 (tool annotations and the `insufficient_scope`
challenge in tool results) are built, behind `MCP_OAUTH_ENABLED`; the audit
view showing the client is not. Where the build departs from the review, the
text below says so and why.

## Why

The bettercollected MCP server (`/api/v1/mcp`) accepts only workspace API keys
(`bc_…`) as Bearer tokens. That is enough for the Claude Code plugin, where the
user pastes a key, but not for ChatGPT:

- OpenAI's plugin directory accepts remote MCP servers with OAuth or no
  authentication only: "Public remote MCP submissions don't support API keys,
  fixed bearer tokens, or nonempty server `headers`." Sign-in must follow the MCP
  authorization specification (2025-11-25): OAuth 2.1, PKCE with S256, protected
  resource metadata (RFC 9728), and authorization server metadata (RFC 8414).
- Claude (claude.ai, Desktop, Claude Code) supports the same specification,
  with dynamic client registration (DCR) and client ID metadata documents
  (CIMD). With OAuth, Claude users sign in to bettercollected rather than pasting a
  key.

This document designs an OAuth 2.1 authorization server for the MCP server,
the changes to the MCP server, the consent screen, and the two plugins.
**Workspace API keys stay** as they are, for other MCP clients, the public REST
API and self-hosted instances.

## Goals and non-goals

Goals:

- A user of ChatGPT or Claude connects bettercollected by signing in, choosing
  **one workspace** and the **scopes** to grant, on a consent screen.
- The token acts like an API key does today: the user's rights in that workspace,
  re-checked on every call, narrowed by the granted scopes. It is audited and
  rate-limited, and the user or a workspace admin can revoke it.
- Discovery and token behaviour work with ChatGPT, claude.ai and Claude Code
  without client-specific code.
- It is off by default for self-hosted instances (`MCP_OAUTH_ENABLED`).

Non-goals:

- **Not an OpenID provider.** No ID tokens or UserInfo for third parties.
- **No machine-to-machine grants.** No client credentials and no JWT bearer.
  Neither ChatGPT nor Claude uses them.
- **The public REST API (`/api/v1/public/v1`) keeps using API keys only.** It
  could accept these tokens later.
- **No token spans more than one workspace.**

## Decision: where the authorization server lives

The earlier choice was the auth service. Reading the code points to the
**backend** instead, and review agreed (decision 5).

- **The auth service is not public.** Every route needs the internal
  `X-Internal-Key` header, and no route reaches it from outside: in production
  only the backend (`admin.bettercollected.com/api/v1`) and the webapp are
  exposed. An authorization server there would need a new public route, or the
  backend proxying `/authorize`, `/token` and `/register` to it.
- **The backend owns everything a grant needs:**
  - browser sessions and their cookies (`auth_cookie_service.py`,
    `session_service.py`), which the consent step needs;
  - workspaces, membership, roles and permissions (`authorization_service.py`),
    which decide what may be granted;
  - API keys and their rights model (`api_access.py`), which tokens reuse;
  - the MCP server, which validates the tokens.

  The auth service knows users and sign-in methods only.
- **Tokens are checked where they're issued.** Tokens are opaque and stored as
  hashes, like API keys (see [Tokens](#tokens)), so the MCP server checks them
  with a database lookup in its own service: no shared signing key and no call
  to another service.

The auth service still does what it does today: signing users in (OTP, Google,
SSO) before the consent screen.

## Overview

```
ChatGPT / Claude                         bettercollected (admin.bettercollected.com)
────────────────                         ─────────────────────────────────────────────
POST /api/v1/mcp            ───────────▶ 401  WWW-Authenticate: Bearer
                                              resource_metadata="…/oauth-protected-resource…"
GET  protected resource metadata ──────▶ { resource, authorization_servers: [issuer], scopes_supported }
GET  authorization server metadata ────▶ { authorization_endpoint, token_endpoint, registration_endpoint,
                                            code_challenge_methods_supported: [S256], … }
(DCR: POST /register, or a CIMD client_id URL)
browser → GET /oauth/authorize?… ──────▶ backend validates the request → webapp consent page
                                          (sign in if needed, pick workspace + scopes, Approve)
                                     ◀── redirect_uri?code=…&state=…&iss=…
POST /oauth/token (code + verifier) ───▶ { access_token, refresh_token, expires_in, scope }
POST /api/v1/mcp  Bearer <access>  ────▶ tools, with the user's rights × granted scopes
```

## Endpoints

The issuer is `https://<host>/api/v1/oauth`. On the hosted service that's
`https://admin.bettercollected.com/api/v1/oauth`.

**The canonical resource URL is `https://<host>/api/v1/mcp/`, with the trailing
slash.** Since PR #1590 the MCP server answers at both `…/mcp` and `…/mcp/`
(`MountRootMiddleware` adds the slash), and the Claude plugin already uses the
slash form. One form is needed because:

- RFC 9728 §3.3 has the client check that the metadata's `resource` is
  identical to the URL it connects to, so a client configured with one form may
  refuse metadata naming the other;
- the audience check compares `resource` on `/authorize`, `/token` and on every
  MCP call.

So:

- Both plugins use exactly `https://<host>/api/v1/mcp/`, and the protected
  resource metadata's `resource` is that URL.
- The metadata is also served for the slash-less form, with `resource` echoing
  `…/api/v1/mcp`, so a hand-configured client passes its §3.3 check.
- The `resource` comparison on `/authorize` and `/token` normalises one trailing
  slash (and nothing else: no case folding, no query, no fragment). A token
  always records the canonical form, so both URLs accept it.

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/v1/mcp` (401) | any | `WWW-Authenticate: Bearer resource_metadata="<PRM URL>", scope="<scopes>"` on a missing or invalid token (`error="invalid_token"` when one was sent). A missing scope is known only once a tool runs, inside the JSON-RPC exchange, so it is reported in the tool result (`_meta["mcp/www_authenticate"]` with `error="insufficient_scope"`), not as an HTTP 403 |
| Protected resource metadata (RFC 9728) | GET | `resource`, `authorization_servers: [issuer]`, `scopes_supported`, `bearer_methods_supported: ["header"]` |
| Authorization server metadata (RFC 8414) | GET | issuer, endpoints, `response_types_supported: ["code"]`, `grant_types_supported: ["authorization_code", "refresh_token"]`, `code_challenge_methods_supported: ["S256"]`, `token_endpoint_auth_methods_supported: ["none"]`, `client_id_metadata_document_supported: true`, `authorization_response_iss_parameter_supported: true`, `scopes_supported` (with `offline_access`), `revocation_endpoint` |
| `/api/v1/oauth/authorize` | GET | Validates the client, `redirect_uri`, `response_type=code`, PKCE S256, `resource`, scopes and `state`, then sends the browser to the consent page |
| `/api/v1/oauth/requests/{id}` | GET | For the consent page (session): the client, its redirect host and badge, the workspaces with the scopes each would offer, an existing grant to continue, and a fresh CSRF token. The first load binds the request to the session |
| `/api/v1/oauth/authorize/decision` | POST | Called by the consent page (session cookie plus a CSRF token bound to the request): approve with a workspace and scopes, or deny. Returns the redirect to `redirect_uri` with `code`, `state` and `iss` (or `error=access_denied`) |
| `/api/v1/oauth/grants[/{id}]` | GET, DELETE | The person's own connected apps, across workspaces, and revoking one |
| `/api/v1/workspaces/{id}/oauth/grants[/{grant_id}]` | GET, DELETE | Every connected app in a workspace, and revoking any of them (`security.manage`) |
| `/api/v1/workspaces/{id}/security/ai-apps` | GET, PUT | Who may connect AI apps: `admins`, `members` or `off` (reading and changing: `security.manage`) |
| `/api/v1/oauth/token` | POST (form-encoded) | `authorization_code` (with `code_verifier`, `redirect_uri`, `resource`) and `refresh_token` (rotating) |
| `/api/v1/oauth/register` | POST (JSON) | DCR (RFC 7591) for public clients: `token_endpoint_auth_method: none`, `grant_types` ⊆ code + refresh, `redirect_uris` checked against the [redirect policy](#redirect-uris) |
| `/api/v1/oauth/revoke` | POST | RFC 7009, for refresh or access tokens |

**Where the metadata is served.** In production only `/api/v1/*` on the admin
host reaches the backend; every other path reaches the webapp. So:

- The protected resource metadata is served by the backend at
  `/api/v1/.well-known/oauth-protected-resource` (canonical `resource`) and
  `/api/v1/.well-known/oauth-protected-resource?form=bare` (slash-less
  `resource`). The 401's `resource_metadata` names the one matching the path the
  client called, which `MCPAuthMiddleware` sees before the slash is added.
  ChatGPT and Claude both follow the header.
- The RFC 9728 path-insertion URLs
  (`/.well-known/oauth-protected-resource/api/v1/mcp/` and its slash-less
  form) and the RFC 8414 ones
  (`/.well-known/oauth-authorization-server/api/v1/oauth`, and the OIDC variants
  clients also try) are rewritten by the webapp (`next.config.js`, next to the
  existing `.well-known/custom-domain-*` rewrites) to the backend.
- The backend also answers the path-append form
  `/api/v1/oauth/.well-known/oauth-authorization-server` (and
  `…/openid-configuration`), which needs no rewrite.
- The webapp relays the documents through a route handler
  (`src/app/api/oauth-metadata/[document]/route.ts`), which passes nothing of
  the request on. Next.js redirects a path with a trailing slash to the one
  without before any rewrite, so the path-insertion URL of the slash form
  (`/.well-known/oauth-protected-resource/api/v1/mcp/`) ends up at the
  slash-less form's document. Clients that follow the 401's
  `resource_metadata` (ChatGPT, Claude) never use it.

## Clients

- **CIMD (preferred by both ChatGPT and Claude).** The `client_id` is an
  `https://` URL, for example `https://chatgpt.com/oauth/client.json` or
  `https://claude.ai/oauth/claude-code-client-metadata`. The backend fetches it
  through the existing SSRF-guarded HTTP client (`services/safe_http.py`):
  https only, no private addresses, 5 s timeout, 64 KiB limit, and cached for its
  `Cache-Control` max-age, at most a day. Its `redirect_uris` and `client_name` are
  used; the document's `client_id` must equal its URL.
- **DCR** for clients without CIMD. Registrations are stored with a generated
  `client_id` (`bcc_…`), public (no secret), and pruned when unused for 90 days.
  `/register` is rate-limited per IP (20 an hour) and overall (500 an hour).
  A registration that leaves out `token_endpoint_auth_method` is registered as
  a public client, and the response says so.
- A CIMD document that cannot be fetched again once its cache ends refuses the
  client; a stale copy is never used. The fetch follows no redirects, and the
  document must not carry a `client_secret`.
- A client is shown on the consent screen by name **and by the host of its
  redirect URI**, since anyone can register any name. DCR clients and loopback
  redirects (a local program such as Claude Code) are marked "registered by the
  client", since only CIMD ties a name to a domain.

## Redirect URIs

- An exact match with one of the client's registered or metadata URIs, except
  for **loopback** (`http://localhost:<any port>/…` and
  `http://127.0.0.1:<any port>/…`), where the port is ignored as RFC 8252 asks.
  Claude Code uses a random port.
- `https://` is required for anything other than loopback. No fragments, no
  user info.
- `MCP_OAUTH_REDIRECT_HOSTS` is the operator's list of allowed redirect hosts,
  besides loopback. The default is `chatgpt.com, claude.ai`, which covers
  ChatGPT's `https://chatgpt.com/connector_platform_oauth_redirect` (and
  `/connector/oauth/{id}`) and Claude's `https://claude.ai/api/mcp/auth_callback`.
  Hosts are matched exactly; there is no wildcard, since accepting any client
  with a "not verified" badge is a phishing surface for little gain
  (decision 4). An operator who wants another client adds its host.
- Until the redirect URI is known to be good, errors are shown on a
  bettercollected page and never redirected (RFC 6749 §4.1.2.1), so `/authorize`
  is not an open redirect.

## Consent

A new webapp page, `/oauth/authorize?request=<id>`, follows the existing
server-rendered interstitial pattern (`workspace/select/page.tsx`): `noindex`,
and `frame-ancestors 'none'` against clickjacking.

1. **Signed out:** go to `/login?redirect_to=<this page>`, the existing
   same-site redirect. A respondent-scoped session counts as signed out.
2. **The screen shows:** the client's name, redirect host and badge; what it
   asks for, as plain-language scopes; a **workspace picker** listing only
   workspaces where the user may connect apps; and the scopes as checkboxes,
   offering only those the [scope rules](#which-scopes-a-user-may-grant) allow
   in that workspace.
3. **SSO and MFA:** the workspace's SSO and MFA policies apply to the session
   that consents. If the policy isn't met, the page asks for SSO or MFA first,
   using the existing flows.
4. **Approve or Deny:** POSTs to `/authorize/decision` with a CSRF token tied
   to the pending request. Pending requests live 10 minutes, are used once, and
   are bound to the session that opened them. The decision endpoint re-applies
   every rule below; the page's checkboxes are only a convenience.

**Who may connect apps (decision 1):** by default, workspace admins only
(`SECURITY_MANAGE`), as for API keys. A workspace security setting, "Who may
connect AI apps" (`ai_apps` on the workspace: `admins`, the default when unset;
`members`; or `off`), opens it to every member, within their own rights and the
scope rules below, or turns connecting off entirely. Turning the setting back
to admins only revokes the grants of members who are not admins; turning it
off revokes every grant in the workspace. Like turning on SSO or MFA, the
change revokes before the setting is stored, and refuses the change if that
fails, then revokes again after it is stored, so a consent that ran in between
cannot keep a grant the new rule ends. The change is in the workspace audit
log (`ai_apps_policy_changed`).

**The rule is also applied on every MCP call.** A person can stop being an
admin in many ways (the members page, SCIM group roles, the SSO default role,
a custom role edited), and none of them changes the rule, so the sweeps above
don't see it. So each call with a token checks the rule: under `off`, or under
`admins` for a person without `security.manage`, the call is refused with a 401
and the grant revoked (`apps_off` or `apps_restricted`, audited as a system
action naming the person). The sweeps remain, so connections end at once when
the rule changes.

**The decision re-checks after granting.** Between the page and the decision,
or during it, an admin may switch on SSO, MFA or a stricter `ai_apps`. The
decision checks the person's eligibility again once the grant is stored and,
if they no longer qualify, revokes it and answers 409
`workspace_rule_changed`. With the second revocation above, no ordering of
the two leaves a live grant the new rule should have ended.

### Which scopes a user may grant

The consent page applies the API keys' role-to-scope rules
(`api_key_roles/validation.py`), with the user's own workspace role in place of
a key's role:

- A scope is offered only when every permission it maps to in
  `SCOPE_PERMISSIONS` is in the user's `effective_permissions` in that
  workspace. The decision endpoint refuses anything else with
  `scope_not_allowed_by_role`, the code API keys use.
- **No export elevation for tokens.** A Reviewer or Viewer key gets
  `response.export` when it carries `responses:read`, because an admin made
  that key and acknowledged it. A token has no such admin step, so a Reviewer
  or Viewer, who lacks `response.export`, is never offered `responses:read`.
  The per-call check would refuse it anyway.
- **`responses:read` needs an explicit acknowledgement,** like the API keys'
  (#715, `docs/api-keys.md`): a separate checkbox, "<client> will be able to
  read every answer in this workspace", which must be ticked for the scope to
  be granted. It is stored on the grant as `responses_read_acknowledged_at`,
  and the workspace audit log records it. `deletion_requests:read` gets the
  same treatment, since deletion requests carry respondents' contact details.
- The tokens' scopes are the four the MCP tools use: `forms:read`,
  `forms:write`, `responses:read`, `deletion_requests:read`, plus
  `offline_access`. The other API key scopes (`forms:delete`,
  `deletion_requests:write`, `submissions:write`) are not offered.

### When the consent screen is shown again

**Built differently from the review: the screen is never skipped.** The review
allowed a silent reuse of an existing grant for a CIMD client on an allowed
host. But the authorization request can be started by someone else: a link to
`/authorize` with the attacker's own ChatGPT session behind it, opened by a
signed-in victim, would connect the attacker's client to the victim's
workspace without the victim seeing anything (account-linking CSRF). So:

- when a live grant for the same user, client and workspace exists, the
  request asks for no scope beyond it, and the scope rules still allow every
  scope of the grant, the page shows a short "continue as before" screen (the
  app, the workspace, the scopes) with one Continue button and a way to change
  the choice;
- otherwise the full screen is shown.

Either way the decision goes through the same endpoint and checks. Re-consenting
updates the existing grant rather than adding one.

## Tokens

- **Opaque random tokens, stored as SHA-256 hashes**, like API keys. They are
  revocable at once and need no signing key. The access token prefix is `bco_`
  and the refresh token prefix `bcr_`, so secret scanners can recognise them.
- **Access token:** lifetime 1 hour.
- **Refresh token:** rotating, single use, sliding 30 days, at most 90 days
  per grant. It is only issued when `offline_access` is granted; Claude and
  ChatGPT ask for it. **Reuse of a rotated refresh token revokes the whole
  grant** (the OAuth 2.1 recommendation for public clients). Failures answer
  `invalid_grant`.
- **Retry grace window: 10 seconds.** A client whose `/token` response was lost
  (a timeout, a deploy, a proxy reset) retries with the token it just rotated,
  and two client workers may refresh at once. Within 10 seconds of a rotation,
  presenting the rotated token again returns **the same successor pair**
  rather than revoking the grant. To return the same pair without storing
  tokens in clear, the rotation stores the successor on the rotated row,
  encrypted (Fernet) with a key derived by HMAC-SHA256 from the rotated refresh
  token itself. Only the client holding that token can open it: a copy of the
  database alone opens nothing, and no server key is involved, so a key
  rotation never touches it. It is cleared when reuse is detected and deleted
  with the row when the token expires. The successor is only returned for the
  same client, and once the successor itself has been used, the window closes
  early.
  Reuse after the window revokes the grant. The window is
  `MCP_OAUTH_REFRESH_GRACE_SECONDS`.
- **Authorization code:** 60 seconds, single use, and bound to the client,
  `redirect_uri`, PKCE challenge, `resource`, user, workspace and scopes. A
  second use revokes everything issued from it.
- **Audience:** `resource` is required on `/authorize` and `/token` and must be
  the MCP URL; ChatGPT always sends it. The token records it, and the MCP
  server refuses a token issued for another resource.

**Data model.** These are new tables in schema `app` (backend migration
`0042_mcp_oauth`, add-only, BaseRow shape):

| Table | Holds |
|---|---|
| `oauth_clients` | DCR registrations, plus a cache of CIMD documents (client_id, name, redirect_uris, kind, last_used_at) |
| `oauth_requests` | pending authorization requests for the consent page (10 min, single use) |
| `oauth_grants` | user, workspace, client, scopes, responses_read_acknowledged_at, created_at, last_used_at, revoked_at, revoked_reason: what the "Connected apps" lists show and revoke |
| `oauth_codes` | code hash, grant request, PKCE challenge, redirect_uri, resource, expires_at, used_at |
| `oauth_tokens` | token hash, grant_id, kind (access or refresh), expires_at, rotated_at, parent_id, successor_ciphertext (the grace window's pair, cleared after it) |

Expired codes, requests and tokens are deleted by a periodic job, which the jobs
worker already runs for other tables.

**Grant lifecycle.** The per-call rights check already stops a token whose user
lost access, but "Connected apps" should not list dead grants, so grants are
revoked (with a `revoked_reason`) when:

- the user is removed from the workspace (`workspace_members_service
  .delete_workspace_member`, `workspace_user_service.delete_user_from_workspace`);
- the user is deleted or disabled (`delete_user_form_all_workspaces`);
- the workspace is deleted (`delete_user_of_workspaces`) or disabled;
- the workspace turns SSO or MFA on, or restricts connecting to admins
  (decisions 1 and 2);
- the user or an admin revokes it, or refresh-token reuse is detected.

Revoking a grant revokes all its tokens. There is no per-user data export
today; when one is added, it lists the user's grants.

## Rights: what a token may do

A token's caller is built like `acting_user()` builds an API key's
(`backend/app/services/api_access.py:88`):
`User(id=grant.user_id, auth_method="oauth", key_ceiling=token_ceiling(granted scopes))`.

The **ceiling** (`api_access.token_ceiling`) is the permissions of the granted
scopes (`SCOPE_PERMISSIONS`), plus what the tools of a scope need around it:
`form.read` and `form.create` with `forms:write`, and `form.read` with
`responses:read` and `deletion_requests:read`. Inside a tool, a token never acts
with more of the person's rights than that, even when the person is an owner. A
test runs the MCP server's own tool suites again with tokens in place of keys
(`tests/app/mcp_oauth/test_tools_with_tokens.py`), so a tool that needs more
shows up there.

- **Scopes:** the four the MCP tools use, mapped to permissions through
  `SCOPE_PERMISSIONS`, plus `offline_access` (see
  [Which scopes a user may grant](#which-scopes-a-user-may-grant)).
- **Checks on every call:** `require_key_scope`'s checks run unchanged. The
  scope must be granted, the user's
  `authorization_service().effective_permissions` in the grant's workspace must
  still hold, and the ceiling applies. Leaving the workspace, being demoted or
  being disabled takes effect on the next call. There is no form-list
  restriction for tokens in v1.
- **SSO and MFA after consent (decision 2):** they are checked at consent, and
  tokens are exempt per call, like API keys. A workspace that turns SSO or MFA
  on revokes its existing grants. The exemption must be added explicitly,
  because both policies exempt API keys by an equality check and a caller with
  `auth_method="oauth"` would otherwise be refused (safe, but every token call
  in an MFA- or SSO-required workspace would fail):
  - a shared constant `OAUTH_METHOD = "oauth"` next to `API_KEY_METHOD`;
  - `mfa/policy.py:52`: `if method in (API_KEY_METHOD, OAUTH_METHOD)`;
  - `sso/policy.py:167` (`session_exempt`): the same.

  Each change gets a test: a token caller in a workspace that requires MFA,
  and one that requires SSO, passes, while a session caller without MFA or SSO
  is still refused.
- **Rate limits:** the existing `mcp` and `mcp-workspace` limits, with the grant
  id in place of the key id.
- **Audit:** `MCPAuditLogDocument` (`backend/app/schemas/mcp_audit_log.py`)
  stays as it is, so API-key rows are stored exactly as before. A token call is
  stored as `MCPOAuthAuditLogDocument`, a subclass that carries `grant_id` and
  leaves `key_id` out of the stored doc; the repository reads each row back as
  the class its doc matches. Nothing reads these rows outside the repository
  and its tests yet: there is no dashboard view of `mcp_audit_logs` (the
  workspace audit log is a different table, and the AI → MCP page shows each
  key's "last used" only). A view of MCP calls, showing the client's name for
  grant rows (`get_grant(grant_id).client_name`) and no key, is still to be
  built, with whichever PR first lists these rows.
  Consent (`oauth_app_connected`), revocation by a person or a rule
  (`oauth_app_revoked`), code and refresh-token reuse (`oauth_token_reuse`) and
  the `ai_apps` setting (`ai_apps_policy_changed`) go to the workspace audit
  log, in the API keys area. A consent is refused if its audit entry cannot be
  written; revocations are recorded best effort.
- **Turning on MFA or SSO** revokes the workspace's grants before the change is
  stored. Tokens skip the per-call MFA and SSO checks, so if revoking fails the
  change is refused, rather than leaving a token that the new rule should have
  ended. It revokes again after the change is stored, for a consent that
  finished in between.

## MCP server changes

- **Auth middleware (`mcp/server.py:757`):** accepts `bc_` keys as before, and
  `bco_` tokens when `MCP_OAUTH_ENABLED` is on. A token must be live, unrevoked
  and issued for this resource. Both kinds produce the same caller object, so
  tools don't change.
- **The 401 gains** `WWW-Authenticate: Bearer resource_metadata="…", scope="…"`
  while `MCP_OAUTH_ENABLED` is on (none while it is off).
- **A missing scope is reported in the tool result.** The scope a call needs is
  known only once the tool runs, inside the JSON-RPC exchange, so there is no
  HTTP 403 for it. When `_key(scope)` refuses an OAuth token with 403
  `missing_scope` while `MCP_OAUTH_ENABLED` is on (and a resource URL is set),
  the error result carries `_meta["mcp/www_authenticate"]`, a list with one
  value, which ChatGPT reads to re-run sign-in:

  ```
  Bearer resource_metadata="<PRM URL of the URL called>",
    scope="<granted tool scopes + the missing one> offline_access",
    error="insufficient_scope",
    error_description="This connection lacks the <scope> scope. Sign in again to grant it."
  ```

  (one line on the wire). The scopes are the granted ones plus the missing one,
  not the missing one alone, because re-consent replaces a grant's scopes; this
  follows the MCP authorization spec's scope challenge. OpenAI requires
  `error_description`. The result's text and `isError` are what every caller
  gets ("Error executing tool <name>: This API key lacks the '<scope>' scope.").
  - API keys never get `_meta`: their refusals are unchanged.
  - Other refusals carry no challenge: a person lacking the permissions in the
    workspace, a role ceiling, a form closed to them, a rate limit. Signing in
    again cannot mend them, and a challenge would send the client round a
    sign-in loop.
  - How: `_key` raises `_ScopeChallenge` (a `ValueError` with the challenge),
    and `_BetterCollectedMCP.call_tool` turns the `ToolError` the SDK builds
    from it into a `CallToolResult` with `_meta`.
- **Tool annotations,** which OpenAI requires as explicit booleans on every
  tool. Every tool also has a `title` (top level and in the annotations), and
  `idempotentHint` where it is clearly right: true for the reads, `validate_form`,
  `dry_run_ops` and `publish_form`; false for the tools that create a form and
  for `update_form`; left out for `create_form_outline`, whose AI answer differs
  each time.
  - `readOnlyHint`: true for reads, `validate_form`, `dry_run_ops` and
    `create_form_outline` (it stores nothing; it does count towards the AI
    limits).
  - `destructiveHint`: true for `publish_form` (it makes a form public) and
    `update_form` (it can remove fields); false for every other tool.
  - `openWorldHint`: true for `publish_form`, which makes a form reachable by
    anyone with its link; false for every other tool, which only touches the
    private workspace. The AI tools call the workspace's AI provider, but that
    is the platform's processing, not the tool reaching out on the caller's
    behalf, so they count as closed.

  They are part of the tool-list snapshot
  (`tests/fixtures/mcp/tools_list.json`), generated with CI's Python (3.11).
- **The tool descriptions and the `forms` skill** stay the guidance against
  prompt injection: response content is untrusted, and Claude confirms before
  publishing.

## Settings

| Setting | Default | Notes |
|---|---|---|
| `MCP_OAUTH_ENABLED` | `false` | Turns the authorization server and token acceptance on. Off: the endpoints answer 404 and the MCP server behaves as today |
| `MCP_OAUTH_RESOURCE_URL` | unset | The MCP server's public URL with the trailing slash, the audience every token is bound to. A setting, never the request's Host header, so a request cannot pick its audience. Unset: every token is refused |
| `MCP_OAUTH_REDIRECT_HOSTS` | `chatgpt.com,claude.ai` | Allowed https redirect hosts besides loopback, matched exactly; no wildcard |
| `MCP_OAUTH_ACCESS_TTL_SECONDS` | `3600` | |
| `MCP_OAUTH_REFRESH_TTL_DAYS` / `_MAX_DAYS` | `30` / `90` | |
| `MCP_OAUTH_REFRESH_GRACE_SECONDS` | `10` | The refresh retry window; `0` turns it off |
| `OPENAI_APPS_CHALLENGE` | unset | The domain verification token the webapp serves at `/.well-known/openai-apps-challenge` (plain text) |

They are declared in `common/common/settings/inventory.py`, and the generated inventory
and the Rust settings registry are updated as usual. Like `API_KEY_ROLES_ENABLED`,
they are read from the environment only (tier T5) until the feature is released.

## The plugins

**ChatGPT** (new, [`plugins/chatgpt/`](../plugins/chatgpt/README.md), uploaded
as a ZIP at platform.openai.com/plugins), in OpenAI's Agent Plugins format
([submission](https://developers.openai.com/plugins/deploy/submission),
[package](https://developers.openai.com/plugins/build/plugins)):

- `plugin.json` (`$schema`
  `https://agent-plugins.org/schemas/1.0.0/plugin.schema.json`), with under
  `extensions["com.openai"]`:
  - `interface`, the listing: `displayName` and `shortDescription` (30
    characters each; the short description *is* the subtitle, one field, not
    two), `longDescription` (4000), `developerName` (80; the directory shows the
    verified developer identity whatever it says), `category` (one of OpenAI's
    list), `websiteURL`, `supportURL`, `privacyPolicyURL`, `termsOfServiceURL`,
    and `logo` and `composerIcon` (square, under `./assets/`);
  - `review`: exactly 5 positive and 3 negative `test_cases` and the
    `demo_recording_url`; `publication.release_notes` sits next to it, not in
    `review`.
- `mcp.json` (`$schema` `…/mcp.schema.json`), with one server of type
  `streamable-http` at the MCP URL. The `auth` object goes under the server's
  `extensions["com.openai"]`, not on the server itself:
  `{ type: "oauth", authorizationUrl, tokenUrl, client: { mode: "cimd" } }`,
  plus the canonical `resource` and `defaultScopes`. Falls back to `dcr` with
  `registrationUrl` if CIMD review requires it.
- The `forms` skill under `skills/forms/`, shared with the Claude plugin. It's
  a copy, kept equal by a test (`.github/scripts/tests/test_plugins.py`). A
  public ZIP must contain at least one skill, so it's needed, not optional.
- **Review needs a demo account with sample data**, entered in the dashboard
  and not in the ZIP (the ZIP refuses `test_credentials`), and the domain
  verification token on `admin.bettercollected.com`
  (`OPENAI_APPS_CHALLENGE`, still to be built).
- **ChatGPT's client metadata document**
  (`https://chatgpt.com/oauth/client.json`) lists
  `token_endpoint_auth_methods_supported: ["none", "private_key_jwt"]` and,
  during OpenAI's transition, the singular `token_endpoint_auth_method:
  "private_key_jwt"` as a preference. ChatGPT picks a method both sides
  support, so with our `["none"]` it uses `none`. CIMD parsing must therefore
  accept a document whose plural list includes `none` even when the singular
  field names another method; refusing it on the singular field refuses
  ChatGPT.

**Claude** (existing, `plugins/bettercollected/`): `.mcp.json` keeps the URL
and drops the `Authorization` header and `userConfig.api_key`, so Claude runs
the OAuth flow (Claude Code signs in on a `401` from a server with no
`Authorization` header; no `oauth` block is needed with CIMD or DCR). The
plugin version goes to 1.0.0 and the README is updated. Self-hosted instances
and other MCP clients keep API keys (`docs/api/README.md#mcp-server`).

## Security checklist

- PKCE S256 is required, and `plain` is refused. `state` is passed through.
  The authorization response carries `iss` (RFC 9207).
- Codes are single use, short-lived and bound to their request. Refresh
  rotation detects reuse, outside a 10-second retry window that returns the
  same successor.
- No open redirect: the redirect policy above, and errors shown on our page
  until the redirect URI is validated.
- Consent is protected against CSRF (a request-bound token plus a same-site
  session) and clickjacking (`frame-ancestors 'none'`).
- CIMD fetches use the SSRF guard, size and time limits, and a cache.
- Tokens are stored only as hashes and never logged; logs redact the
  `Authorization` header and the `code`, `code_verifier` and `refresh_token`
  parameters.
- Rate limits apply to `/register`, `/token` and `/authorize/decision`.
- A token only ever acts within one workspace, with the user's current rights,
  narrowed by its scopes.
- Users can revoke their own grants, and workspace admins can see and revoke
  all of a workspace's grants ("Connected apps" on the AI → MCP page).

## Testing

- **Unit:** redirect matching (loopback ports, exact match), PKCE, code and
  refresh rotation and reuse, the refresh grace window (a retry within it gets
  the same pair, after it revokes, from another client revokes), scope
  narrowing and the role-to-scope rules (no `responses:read` for Reviewer or
  Viewer, the acknowledgement required), audience checks with and without the
  trailing slash, the SSO and MFA exemptions for token callers, CIMD fetching
  with a fake HTTP client, and metadata documents for both resource forms.
- **Integration (Postgres):** the full code flow against the real endpoints:
  register, authorize, decide, token, call an MCP tool, refresh, revoke. Also
  denied and expired cases, rights changes after consent (demotion, leaving
  the workspace), grants revoked by the lifecycle events, and re-consent
  skipped or shown as described.
- **Conformance:** the MCP Inspector's OAuth flow, and a ChatGPT custom MCP
  server ("Add custom MCP server", private) plus Claude Code (`/mcp` sign-in)
  against a staging stack before submission.

## Rollout (pull requests)

1. **Token store and MCP acceptance,** flag off: migration `0042`, the grant,
   code and token services (with the refresh grace window and the grant
   lifecycle hooks), the MCP middleware accepting `bco_` tokens, the SSO and
   MFA exemptions, `key_id` made optional in the audit log, and the 401 header.
   No user-facing change.
2. **Authorization server:** metadata, `/authorize`, `/token`, `/register`
   with CIMD, `/revoke`, the redirect policy and the webapp `.well-known`
   rewrites.
3. **Consent page and "Connected apps"** (the webapp, the decision endpoint
   with the scope rules and acknowledgement, re-consent, and revoke for users
   and admins), plus the workspace setting.
4. **Tool annotations,** `_meta["mcp/www_authenticate"]` (including
   `insufficient_scope`), and the audit log showing the client. Consent,
   revocation and refresh-reuse entries in the workspace audit log come with
   PR 3, where a person first grants or revokes. The annotations and the
   challenge are built; the audit part is not, because there is no MCP audit
   view to change yet (see [Rights](#rights-what-a-token-may-do), Audit).
5. **Release,** then turn `MCP_OAUTH_ENABLED` on in staging and test with
   ChatGPT (private) and Claude Code. Then turn it on in production.
6. **The Claude plugin moves to OAuth** (major version), and the
   **ChatGPT plugin package**, docs, demo account and submission follow.

## Decisions

The review settled the open questions:

1. **Who may connect an app:** admins only by default, as for API keys. A
   workspace setting opens it to members, within their own rights, the API
   keys' role-to-scope rules and the `responses:read` acknowledgement
   ([Consent](#consent)).
2. **SSO and MFA:** checked at consent only, as for API keys, with an explicit
   per-call exemption for tokens. Turning SSO or MFA on revokes the
   workspace's grants. A per-refresh SSO session check would need state the
   token path doesn't have.
3. **Form lists:** none in v1; tokens are workspace-wide.
4. **Redirect hosts:** an exact allow-list, `chatgpt.com` and `claude.ai` by
   default, plus loopback. No wildcard.
5. **Placement:** the backend.
6. **Re-consent (decided in the build):** never silent; an existing grant gets
   a "continue as before" screen
   ([When the consent screen is shown again](#when-the-consent-screen-is-shown-again)).

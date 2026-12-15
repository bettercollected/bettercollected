# Design: OAuth sign-in for the MCP server, and the ChatGPT plugin

Status: **proposal for review**. Nothing here is built yet.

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
**backend** instead, and this document assumes that. Please confirm or override
it in review.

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
`https://admin.bettercollected.com/api/v1/oauth`. The MCP resource is the MCP
URL, `https://<host>/api/v1/mcp` (served with or without the trailing slash,
see PR #1590).

| Endpoint | Method | Purpose |
|---|---|---|
| `/api/v1/mcp` (401) | any | `WWW-Authenticate: Bearer resource_metadata="<PRM URL>", scope="<scopes>"` on a missing or invalid token; `error="insufficient_scope"` with 403 when a tool needs a scope the token lacks |
| Protected resource metadata (RFC 9728) | GET | `resource`, `authorization_servers: [issuer]`, `scopes_supported`, `bearer_methods_supported: ["header"]` |
| Authorization server metadata (RFC 8414) | GET | issuer, endpoints, `response_types_supported: ["code"]`, `grant_types_supported: ["authorization_code", "refresh_token"]`, `code_challenge_methods_supported: ["S256"]`, `token_endpoint_auth_methods_supported: ["none"]`, `client_id_metadata_document_supported: true`, `authorization_response_iss_parameter_supported: true`, `scopes_supported` (with `offline_access`), `revocation_endpoint` |
| `/api/v1/oauth/authorize` | GET | Validates the client, `redirect_uri`, `response_type=code`, PKCE S256, `resource`, scopes and `state`, then sends the browser to the consent page |
| `/api/v1/oauth/authorize/decision` | POST | Called by the consent page (session cookie plus a CSRF token bound to the request): approve with a workspace and scopes, or deny. Returns the redirect to `redirect_uri` with `code`, `state` and `iss` |
| `/api/v1/oauth/token` | POST (form-encoded) | `authorization_code` (with `code_verifier`, `redirect_uri`, `resource`) and `refresh_token` (rotating) |
| `/api/v1/oauth/register` | POST (JSON) | DCR (RFC 7591) for public clients: `token_endpoint_auth_method: none`, `grant_types` ⊆ code + refresh, `redirect_uris` checked against the [redirect policy](#redirect-uris) |
| `/api/v1/oauth/revoke` | POST | RFC 7009, for refresh or access tokens |

**Where the metadata is served.** In production only `/api/v1/*` on the admin
host reaches the backend; every other path reaches the webapp. So:

- The protected resource metadata is served by the backend at
  `/api/v1/.well-known/oauth-protected-resource`, and the 401's
  `resource_metadata` names that URL. ChatGPT and Claude both follow the header.
- The RFC 9728 path-insertion URL
  (`/.well-known/oauth-protected-resource/api/v1/mcp`) and the RFC 8414 ones
  (`/.well-known/oauth-authorization-server/api/v1/oauth`, and the OIDC variants
  clients also try) are rewritten by the webapp (`next.config.js`, next to the
  existing `.well-known/custom-domain-*` rewrites) to the backend.
- The backend also answers the path-append form
  `/api/v1/oauth/.well-known/oauth-authorization-server`, which needs no
  rewrite.

## Clients

- **CIMD (preferred by both ChatGPT and Claude).** The `client_id` is an
  `https://` URL, for example `https://chatgpt.com/oauth/client.json` or
  `https://claude.ai/oauth/claude-code-client-metadata`. The backend fetches it
  through the existing SSRF-guarded HTTP client (`services/safe_http.py`):
  https only, no private addresses, 5 s timeout, 64 KiB limit, and cached for its
  `Cache-Control` max-age, at most a day. Its `redirect_uris` and `client_name` are
  used; the document's `client_id` must equal its URL.
- **DCR** for clients without CIMD. Registrations are stored with a generated
  `client_id`, public (no secret), and pruned when unused for 90 days. `/register`
  is rate-limited per IP.
- A client is shown on the consent screen by name **and by the host of its
  redirect URI**, since anyone can register any name. Clients from hosts outside
  the [trusted list](#redirect-uris) are marked "not verified".

## Redirect URIs

- An exact match with one of the client's registered or metadata URIs, except
  for **loopback** (`http://localhost:<any port>/…` and
  `http://127.0.0.1:<any port>/…`), where the port is ignored as RFC 8252 asks.
  Claude Code uses a random port.
- `https://` is required for anything other than loopback. No fragments, no
  user info.
- `MCP_OAUTH_REDIRECT_HOSTS` is the operator's list of allowed redirect hosts,
  besides loopback. The hosted default is `chatgpt.com, claude.ai`, which covers
  ChatGPT's `https://chatgpt.com/connector_platform_oauth_redirect` (and
  `/connector/oauth/{id}`) and Claude's `https://claude.ai/api/mcp/auth_callback`.
  `*` allows any https host, still with the "not verified" badge. This limits
  phishing through look-alike clients on a hosted service.
- Until the redirect URI is known to be good, errors are shown on a
  bettercollected page and never redirected (RFC 6749 §4.1.2.1), so `/authorize`
  is not an open redirect.

## Consent

A new webapp page, `/oauth/authorize?request=<id>`, follows the existing
server-rendered interstitial pattern (`workspace/select/page.tsx`): `noindex`,
and `frame-ancestors 'none'` against clickjacking.

1. **Signed out:** go to `/login?redirect_to=<this page>`, the existing
   same-site redirect. A respondent-scoped session counts as signed out.
2. **The screen shows:** the client's name, redirect host and verified badge;
   what it asks for, as plain-language scopes; a **workspace picker** listing
   only workspaces where the user may connect apps; and the scopes as checkboxes,
   offering only those the user's rights in that workspace allow.
3. **SSO and MFA:** the workspace's SSO and MFA policies apply to the session
   that consents. If the policy isn't met, the page asks for SSO or MFA first,
   using the existing flows.
4. **Approve or Deny:** POSTs to `/authorize/decision` with a CSRF token tied
   to the pending request. Pending requests live 10 minutes, are used once, and
   are bound to the session that opened them.

**Who may connect apps:** by default, any workspace member, limited to their
own rights. A workspace security setting can restrict it to admins
(`SECURITY_MANAGE`) or turn it off. That differs from API keys, which only admins
create. *Open question 1.*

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
| `oauth_grants` | user, workspace, client, scopes, created_at, last_used_at, revoked_at: what the "Connected apps" lists show and revoke |
| `oauth_codes` | code hash, grant request, PKCE challenge, redirect_uri, resource, expires_at, used_at |
| `oauth_tokens` | token hash, grant_id, kind (access or refresh), expires_at, rotated_at, parent_id |

Expired codes, requests and tokens are deleted by a periodic job, which the jobs
worker already runs for other tables.

## Rights: what a token may do

A token's caller is built like `acting_user()` builds an API key's
(`services/api_access.py:88`):
`User(id=grant.user_id, auth_method="oauth", key_ceiling=permissions(granted scopes))`.

- **Scopes:** the same four as API keys (`forms:read`, `forms:write`,
  `responses:read`, `deletion_requests:read`), mapped to permissions through
  `SCOPE_PERMISSIONS`, plus `offline_access`.
- **Checks on every call:** `require_key_scope`'s checks run unchanged. The
  scope must be granted, the user's
  `authorization_service().effective_permissions` in the grant's workspace must
  still hold, and the ceiling applies. Leaving the workspace, being demoted or
  being disabled takes effect on the next call. There is no form-list
  restriction for tokens in v1.
- **SSO and MFA after consent:** tokens are exempt per call, like API keys
  (`auth_method` checks in `sso/policy.py` and `mfa/policy.py`). They were
  checked at consent, and a workspace that turns SSO on revokes its existing
  grants. *Open question 2.*
- **Rate limits:** the existing `mcp` and `mcp-workspace` limits, with the grant
  id in place of the key id.
- **Audit:** `mcp_audit_logs` gains a nullable `grant_id` next to `key_id`, and
  the dashboard's audit view shows the client's name. Consent, revocation and
  refresh-reuse revocation go to the workspace audit log.

## MCP server changes

- **Auth middleware (`mcp/server.py:757`):** accepts `bc_` keys as before, and
  `bco_` tokens when `MCP_OAUTH_ENABLED` is on. A token must be live, unrevoked
  and issued for this resource. Both kinds produce the same caller object, so
  tools don't change.
- **The 401 gains** `WWW-Authenticate: Bearer resource_metadata="…", scope="…"`.
  Missing scopes answer 403 with `error="insufficient_scope"`. Tool results
  that fail on authorization carry `_meta["mcp/www_authenticate"]`, which
  ChatGPT reads to re-run sign-in.
- **Tool annotations,** which OpenAI requires as explicit booleans on every
  tool:
  - `readOnlyHint`: true for reads and `dry_run_ops`.
  - `destructiveHint`: true for `publish_form` (it makes a form public) and
    `update_form` (it can remove fields).
  - `openWorldHint`: false (a private workspace).
- **The tool descriptions and the `forms` skill** stay the guidance against
  prompt injection: response content is untrusted, and Claude confirms before
  publishing.

## Settings

| Setting | Default | Notes |
|---|---|---|
| `MCP_OAUTH_ENABLED` | `false` | Turns the authorization server and token acceptance on. Off: the endpoints answer 404 and the MCP server behaves as today |
| `MCP_OAUTH_REDIRECT_HOSTS` | `chatgpt.com,claude.ai` | Allowed https redirect hosts besides loopback; `*` for any |
| `MCP_OAUTH_ACCESS_TTL_SECONDS` | `3600` | |
| `MCP_OAUTH_REFRESH_TTL_DAYS` / `_MAX_DAYS` | `30` / `90` | |
| `OPENAI_APPS_CHALLENGE` | unset | The domain verification token the webapp serves at `/.well-known/openai-apps-challenge` (plain text) |

They are declared in `common/settings/inventory.py`, and the generated inventory
and the Rust settings registry are updated as usual.

## The plugins

**ChatGPT** (new, `plugins/chatgpt/`, uploaded as a ZIP at
platform.openai.com/plugins):

- `plugin.json` with `extensions.com.openai`:
  - the listing fields: display name, 30-character short description and
    subtitle, a long description, developer name, category, website, support,
    privacy and terms URLs, and icons;
  - the review block: 5 positive and 3 negative test cases, a demo recording
    URL and release notes.
- `mcp.json`, with one server of type `streamable-http` at the MCP URL, and
  `auth: { type: "oauth", authorizationUrl, tokenUrl, client: { mode: "cimd" } }`.
  Falls back to `dcr` with `registrationUrl` if CIMD review requires it.
- The `forms` skill, shared with the Claude plugin. It's a copy, kept equal by a
  test.
- **Review needs a demo account with sample data**, entered in the dashboard
  and not in the ZIP, and the domain verification file on
  `admin.bettercollected.com`.

**Claude** (existing, `plugins/bettercollected/`): `.mcp.json` keeps the URL
and drops the `Authorization` header and `userConfig.api_key`, so Claude runs
the OAuth flow. The plugin version gets a major bump and the README is updated.
Self-hosted instances and other MCP clients keep API keys
(`docs/api/README.md#mcp-server`).

## Security checklist

- PKCE S256 is required, and `plain` is refused. `state` is passed through.
  The authorization response carries `iss` (RFC 9207).
- Codes are single use, short-lived and bound to their request. Refresh
  rotation detects reuse.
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
  refresh rotation and reuse, scope narrowing, audience checks, CIMD fetching
  with a fake HTTP client, and metadata documents.
- **Integration (Postgres):** the full code flow against the real endpoints:
  register, authorize, decide, token, call an MCP tool, refresh, revoke. Also
  denied and expired cases, and rights changes after consent (demotion, leaving
  the workspace).
- **Conformance:** the MCP Inspector's OAuth flow, and a ChatGPT custom MCP
  server ("Add custom MCP server", private) plus Claude Code (`/mcp` sign-in)
  against a staging stack before submission.

## Rollout (pull requests)

1. **Token store and MCP acceptance,** flag off: migration `0042`, the grant,
   code and token services, the MCP middleware accepting `bco_` tokens, and the
   401 and 403 headers. No user-facing change.
2. **Authorization server:** metadata, `/authorize`, `/token`, `/register`
   with CIMD, `/revoke`, the redirect policy and the webapp `.well-known`
   rewrites.
3. **Consent page and "Connected apps"** (the webapp, the decision endpoint,
   and revoke for users and admins), plus the workspace setting.
4. **Tool annotations,** `_meta["mcp/www_authenticate"]`, and the audit log
   showing the client.
5. **Release,** then turn `MCP_OAUTH_ENABLED` on in staging and test with
   ChatGPT (private) and Claude Code. Then turn it on in production.
6. **The Claude plugin moves to OAuth** (major version), and the
   **ChatGPT plugin package**, docs, demo account and submission follow.

## Open questions

1. **Who may connect an app:** any member, limited to their own rights
   (proposed), or admins only, as for API keys?
2. **SSO and MFA:** check them at consent only (proposed, as for API keys), or
   on every refresh too, so that a user whose SSO session ended loses the token
   at the next refresh?
3. **Form lists:** should tokens support a form list as API keys do, or stay
   workspace-wide in v1 (proposed)?
4. **Redirect hosts:** keep the allow-list (`chatgpt.com`, `claude.ai`) on the
   hosted service (proposed), or accept any https client with the "not verified"
   badge?
5. **Placement:** the backend (proposed, above) rather than the auth service.

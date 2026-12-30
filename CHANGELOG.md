# Changelog

All notable changes to this project are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project aims to follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
See [RELEASING.md](RELEASING.md) for how releases are cut.

> This file was introduced partway through the project's life, so history before
> `2.2.0` is captured by git tags and release notes rather than here. The sections
> for `2.3.0` to `3.4.0` were assembled afterwards from the tags and the merged
> changes between them.

## [Unreleased]

## [5.4.1] - 2026-12-30

5.4.1 fixes a sign-in loop on the forms domain and closes the open security alerts in the webapp's dependencies. It also brings the Claude plugin 1.0, which signs in with OAuth, a ChatGPT plugin package, and minor and patch updates of the services' dependencies.

**Upgrading from 5.4.0:** nothing to configure.

- **Image tag.** Set `BC_IMAGE_TAG` to `v5.4.1` (the default in `docker-compose.deployment.yml` is now `v5.4.1`). A stack that sets its image tags itself moves every first-party service to `v5.4.1` together.
- **No database migration and no new settings.**
- **Rolling back to 5.4.0:** set the image tag back. Nothing else changes.

### Changed

- Dependency updates across the services, in one change: uvicorn 0.58,
  FastAPI 0.168.4, `fastapi-mail` 1.6.9, beanie 2.4, the OpenAI SDK,
  pypdf 7.4, ReportLab 5.2.0, protobuf 7.37.1 and other minor and patch
  updates; in the webapp, Next.js 16.5.3, the Radix primitives, TipTap 3.35.3
  and other minor and patch updates, and Node 26.15.1 in its image; tokio 1.55
  and tracing 0.1.45 in the Rust services.
- The Claude plugin 1.0.0 signs in with your bettercollected account instead of
  asking for a workspace API key: you choose the workspace and the scopes on the
  consent screen, and revoke access under "Connected AI apps" on the AI → MCP page.
  Self-hosted instances and other MCP clients still use API keys
  (docs/api/README.md#mcp-server).
- A ChatGPT plugin package for OpenAI's plugin directory (plugins/chatgpt): the
  listing, the review test cases, the hosted MCP server with OAuth sign-in, and
  the same `forms` skill as the Claude plugin, kept identical by a test.
- The Claude plugin (1.0.1) now says which AI model writes the result of its AI
  form-creation tools: on the hosted service, OpenAI writes the outline or form
  from your prompt.

### Fixed

- Signing in on the forms domain no longer shows the sign-in page again to someone
  who has just signed in. A creator goes on to the dashboard, and a respondent who
  came from "Verify email" goes back to the page they came from. A creator who is
  already signed in and opens the forms domain's sign-in page is sent to the
  dashboard.

### Security

- Dependency updates that close the open security alerts in the webapp:
  `domutils` 4.1.2, `parse5` 8.1.1, `minimatch` 11.0.31, `ua-parser-js` 1.0.42
  and `semver` 6.3.2.

## [5.4.0] - 2026-12-16

5.4.0 adds OAuth sign-in to the MCP server, off by default. With it on, an AI app such as ChatGPT or Claude connects by sending you to bettercollected to sign in and approve it, instead of you pasting a workspace API key. You choose one workspace and what the app may do, and you can revoke it at any time. This is what the upcoming ChatGPT app and the next major version of the Claude plugin use. API keys work exactly as before. The release also includes dependency updates and a CI change.

**Upgrading from 5.3.1:** nothing to configure. The changes that need your attention:

- **Image tag.** Set `BC_IMAGE_TAG` to `v5.4.0` (the default in `docker-compose.deployment.yml` is now `v5.4.0`). A stack that sets its image tags itself moves every first-party service to `v5.4.0` together.
- **One database migration, add-only.** App `0042` creates five empty tables for OAuth sign-in. It runs on start (`deploy.sh`, or `DB_AUTO_MIGRATE`). No existing table changes.
- **OAuth sign-in stays off** unless you set `MCP_OAUTH_ENABLED=true` on the backend. To use it, also set `MCP_OAUTH_RESOURCE_URL` to the MCP server's public address with the trailing slash (`https://<host>/api/v1/mcp/`); without it every token is refused. Both are environment only (see [docs/settings-inventory.md](docs/settings-inventory.md) and [docs/mcp-oauth-design.md](docs/mcp-oauth-design.md)). While it is off, the OAuth endpoints answer 404 and the MCP server accepts API keys only, as in 5.3.1.
- **New optional webapp setting** `OPENAI_APPS_CHALLENGE`, only for the hosted service's ChatGPT app. Self-hosted instances leave it unset.
- **Rolling back to 5.3.1:** set the image tag back and keep the schema. 5.3.1 starts on a database at `0042` (it logs that the database is ahead), so don't run the downgrade. If OAuth sign-in was on, every connection stops working (5.3.1 accepts API keys only), and 5.3.1's audit log doesn't show the entries of the four new kinds, which are kept. 5.3.1 also drops a workspace's "Who may connect AI apps" setting whenever it saves that workspace (5.3.1 doesn't know the field), so the setting returns to the default, admins only. After upgrading again, check it in the workspaces that had turned connecting off.

### Added

- **OAuth sign-in for the MCP server**, behind `MCP_OAUTH_ENABLED` (off by
  default, environment only). An AI app sends you to bettercollected to sign in
  and approve it, then calls the MCP server with an access token instead of a
  workspace API key:
  - **Consent page** (`/oauth/authorize`): it names the app and where it will
    send you back. You choose the workspace and the scopes (`forms:read`,
    `forms:write`, `responses:read`, `deletion_requests:read`). Only scopes your
    own role allows are offered, and reading responses or deletion requests
    needs an extra acknowledgement. The workspace's single sign-on and
    two-step verification rules apply to the session that approves. The screen
    is never skipped: an app you connected before gets a short "continue as
    before" screen.
  - **A token acts as you**, in that one workspace, limited to the granted
    scopes. Your rights are checked again on every call. It is audited under
    its connection and rate-limited like a key. Access tokens last an hour, and
    refresh tokens rotate and end after 90 days at most.
  - **"Connected AI apps"** on the AI → MCP page: everyone sees and revokes
    their own connections, and admins see and revoke every connection in the
    workspace.
  - **"Who may connect AI apps"**, a workspace security setting: admins only
    (the default), all members, or off. It is applied on every call, so a
    connection ends as soon as its owner no longer qualifies (an admin demoted
    under "admins only", for example). Turning on single sign-on or two-step
    verification also ends the workspace's connections.
  - **Audit log:** connecting an app, revoking one, a reused token and changes
    to the setting are recorded in the workspace audit log, in the API keys
    area.
  - **Standards:** the authorization server follows OAuth 2.1 with PKCE
    (`/api/v1/oauth/authorize`, `/token`, `/revoke`, and `/register` for
    dynamic client registration), RFC 9728 and RFC 8414 discovery metadata
    (relayed by the webapp at the well-known addresses), and client ID metadata
    documents, fetched through the SSRF guard. Apps may only redirect to an
    allow-list, `MCP_OAUTH_REDIRECT_HOSTS` (`chatgpt.com` and `claude.ai` by
    default), plus loopback addresses.
  - **Migration `0042`** adds the token store (five tables, empty while the
    switch is off), and a daily job purges what has expired.
- Every MCP tool now has a title and explicit behaviour hints (`readOnlyHint`,
  `destructiveHint`, `openWorldHint`, and `idempotentHint` where it applies),
  which OpenAI's app review requires. `publish_form` and `update_form` are
  marked destructive, and `publish_form` is the only open-world tool.
- With OAuth sign-in on, a tool refused to a connection for a scope it was not
  granted tells the app which scopes to ask for
  (`_meta["mcp/www_authenticate"]`, `error="insufficient_scope"`), so ChatGPT
  can ask you to grant it. It does so only when you could grant that scope in
  the workspace. API keys get the same refusal as before.
- The webapp serves OpenAI's domain verification of the ChatGPT app at
  `/.well-known/openai-apps-challenge`: the `OPENAI_APPS_CHALLENGE` setting as
  plain text, or 404 while it is unset.

### Changed

- CI runs on a pull request only when its opener is a code owner or the pull
  request has the `ci-approved` label, so Dependabot's pull requests and those
  from forks wait for someone to approve them (see [docs/ci.md](docs/ci.md)).
- Dependency updates across the services, in one change: FastAPI 0.168,
  uvicorn 0.57, Temporal's Python SDK 1.38, protobuf 7.37, the Google API
  clients, `cryptography` 51 in the Google Forms integration and the Temporal
  worker (the backend and auth stay on 50, which `fastapi-mail` requires),
  ReportLab 5.1.3 and other minor and patch updates; in the webapp,
  `framer-motion` 15, `react-chartjs-2` 6, `eslint-config-prettier` 10 and
  `@trivago/prettier-plugin-sort-imports` 7.
- The Claude plugin's listing links to the terms of service, to GitHub issues
  for support, and to the plugin's README as its documentation.
- The Claude plugin's README describes only what the plugin does for users.
  Installing it from this repository and working on it are now described in
  [docs/claude-plugin.md](docs/claude-plugin.md), outside the plugin folder,
  because the plugin directory refuses commands and configuration file names in
  a plugin's text.

## [5.3.1] - 2026-12-15

5.3.1 fixes background jobs, which 5.3.0 broke: on a stack upgraded to 5.3.0, no job could be queued and the jobs worker did not start. Upgrade straight from 5.2.0 to 5.3.1 and skip 5.3.0. 5.3.1 has everything 5.3.0 added (see below).

**Upgrading from 5.2.0 or 5.3.0:** nothing to configure. The changes that need your attention:

- **Image tag only.** Set `BC_IMAGE_TAG` to `v5.3.1` (the default in `docker-compose.deployment.yml` is now `v5.3.1`). A stack that sets its image tags itself moves every first-party service to `v5.3.1` together, the jobs worker included.
- **No database migration.** The alembic head stays `0041`, and the job queue schema is the one 5.2.0 made. No new setting, secret or service.
- **Only a stack installed fresh on 5.3.0** has to recreate its job queue (see Fixed). If it does, the backend and the jobs worker refuse to start and say what to do.
- **Rolling back to 5.2.0:** set the image tag back.

### Fixed

- **Do not deploy 5.3.0.** It shipped `procrastinate` 3.12, which needs a newer
  job queue schema than an upgrade installs, so on a stack upgraded from 5.2.0
  no background job could be queued (email actions, imports, exports, response
  and account deletions) and the jobs worker did not start. The backend, the
  jobs worker and the actions executor are back on `procrastinate` 3.10, which
  matches the queue of every stack upgraded to 5.3.0: those need nothing more.
- A stack **installed fresh on 5.3.0** (or a database created from `develop`
  after the dependency update) made its job queue with 3.12, which 3.10 cannot
  use. With no job waiting in the queue, recreate it: as the database superuser,
  `DROP SCHEMA jobs CASCADE; CREATE SCHEMA jobs AUTHORIZATION bc_app;` (the
  backend's role), then run `deploy.sh`, or `python -m backend.jobs.schema` in
  the backend container and `postgres/ensure-jobs-exec-role.sh` as the
  superuser.
- The backend and the jobs worker now refuse to start, with one message naming
  the missing functions and the steps above, when the job queue was made by
  another `procrastinate` version, instead of failing on the first job queued.

## [5.3.0] - 2026-12-15

**Do not deploy 5.3.0: use 5.3.1.** On an upgraded stack 5.3.0 cannot queue background jobs (see 5.3.1).

5.3.0 adds a Claude plugin for bettercollected: it connects Claude to the MCP server with a workspace API key. API redirects behind a TLS-terminating proxy no longer point clients at `http://`. The release also includes dependency and security updates across the services.

**Upgrading from 5.2.0:** nothing to configure. The changes that need your attention:

- **Image tag only.** Set `BC_IMAGE_TAG` to `v5.3.0` (the default in `docker-compose.deployment.yml` is now `v5.3.0`). A stack that sets its image tags itself moves every first-party service to `v5.3.0` together.
- **No database migration.** The alembic head stays `0041`. No new setting, secret or service.
- **Every API response now carries `Vary: Origin`.** A cache in front of the API keeps a separate copy per origin; nothing to change.
- **Rolling back to 5.2.0:** set the image tag back. No data is written in a new shape.

### Added

- A Claude plugin for bettercollected, in this repository's own plugin marketplace
  (`/plugin marketplace add bettercollected/bettercollected`): it connects Claude
  to the MCP server with a workspace API key and adds a `forms` skill for
  building, editing and publishing forms and reading responses
  ([plugins/bettercollected](plugins/bettercollected/README.md)).

### Changed

- Dependency updates across the services, in one change: the webapp's minor and
  patch updates with `@xyflow/react` 13, `react-i18next` 18 and
  `@testing-library/jest-dom` 8; the Python services' minor and patch updates
  with SQLAlchemy 2.1, Starlette 1.10 and `stripe` 17; the Rust services'
  updates with `sqlx` 0.9, `hkdf` 0.13 and `getrandom` 0.4; Node 26.15 in the
  webapp image and newer CI actions.
- Every API response now carries `Vary: Origin`, also without an `Origin`
  request header (Starlette 1.7 and the Rust edge alike), so shared caches
  keep answers for different origins apart.
- The Claude plugin connects to the hosted service at a fixed address, as the
  plugin directory requires; the server URL option is gone. Self-hosted instances
  add their MCP server with `claude mcp add`, as described in the
  [API documentation](docs/api/README.md#mcp-server).

### Fixed

- A request body nested too deeply (more than 128 levels of arrays and objects) is
  now refused with a clear `body_too_deep` error instead of a server error.

### Security

- Dependency updates that close the open security alerts: `cross-spawn` 7.1.2,
  `css-what` 8.1.0 and `minimatch` 11.0.12 in the webapp; `filelock` 4.3.0 in
  auth and the Google Forms integration; `jsonwebtoken` 12 and `rsa` 0.10 in the
  Rust services.
- The Rust crypto crate builds the AES-GCM nonce straight from the system's
  random source, and sealing with a chosen nonce is available to its own tests
  only.
- Redirects from the API to its own host are relative, so behind a TLS-terminating
  proxy a trailing-slash redirect no longer points the client at `http://` (where
  it could send its API key or cookies unencrypted). The MCP endpoint answers at
  `/api/v1/mcp` as well as `/api/v1/mcp/`, without a redirect.
- The Rust services take `serde_json` 1.0.157 and `url` 2.5.9, which fix
  RUSTSEC-2026-0649, RUSTSEC-2026-0650, RUSTSEC-2026-0659 (`serde_json`) and
  RUSTSEC-2026-0592 (`url`), and replace yanked releases of `serde` and
  `pin-project-lite`.

## [5.2.0] - 2026-11-16

5.2.0 adds a third form look, Pigment Leaflet: the structure of the Leaflet style in the colours of Pigment. It is offered with the Pigment look, so an instance that has `APP_THEME_PIGMENT_ENABLED` off sees no change at all.

**Upgrading from 5.1.0:** nothing to configure. The changes that need your attention:

- **Image tag only.** Set `BC_IMAGE_TAG` to `v5.2.0` (the default in `docker-compose.deployment.yml` is now `v5.2.0`). A stack that sets its image tags itself moves every first-party service to `v5.2.0` together.
- **No database migration.** The alembic head stays `0041`. No new setting, secret or service.
- **Existing forms do not change.** Leaflet, Pigment and every other preset look exactly as in 5.1.0; Pigment Leaflet is only used when a creator picks it.
- **Rolling back to 5.1.0:** a form saved with the Pigment Leaflet preset names the Pigment artwork and lettered keys, which 5.1.0 knows, so it keeps opening and saving there (while the Pigment setting is on, as for any Pigment theme); it then looks the way 5.1.0 draws a Leaflet form with the Pigment artwork, with the section bar in the preset's iris instead of sun yellow.

### Added

- **A third form look, "Pigment Leaflet".** It puts the plain-language leaflet (numbered section bar, numbered
  questions with their reasons in the margin, ruled answer rows) on warm paper in the Pigment colours, with lettered
  answer keys and the Pigment ending, and one band instead of two: the section bar itself is the sun yellow and the
  intro band under it a pale sun tint. Iris stays the colour of buttons, links, numerals and the chosen answer. It is
  offered with the Pigment look (the same instance setting), and every other form looks exactly as before.

## [5.1.0] - 2026-11-15

5.1.0 adds a second look for the creator app, Pigment: iris and sun yellow on warm paper, with flat shapes instead of the sun and hills. An instance admin turns it on with one setting, and then an owner or admin of each workspace chooses it for that workspace. The same setting offers a Pigment preset for forms, with lettered answer keys and a closing scene. Left as shipped, nothing looks different: the setting is off, every workspace keeps the Daybreak look of 5.0.2, and published forms and respondent pages are unchanged. The one change everyone gets is that the workspace menu can now be used with the keyboard. There is no database migration.

**Upgrading from 5.0.2:** nothing to configure. The changes that need your attention:

- **Image tag only.** Set `BC_IMAGE_TAG` to `v5.1.0` (the default in `docker-compose.deployment.yml` is now `v5.1.0`). A stack that sets its image tags itself moves every first-party service (backend, auth, webapp, jobs worker and the others) to `v5.1.0` together.
- **No database migration.** The alembic head stays `0041`. No new secret and no new service.
- **`APP_THEME_PIGMENT_ENABLED` is now an ordinary setting.** In 5.0.2 it could only be set in the environment; now it is also in the admin portal's settings (off by default, and a non-empty environment value wins over the stored one, as for the other settings). It is read by the backend only, and when the backend starts, so a change in the portal applies after a backend restart. One switch covers both the Pigment app theme and the Pigment form preset with its lettered keys.
- **With the switch off (the default), nothing changes for anyone.** The creator app is drawn as in 5.0.2 in the Daybreak look, and published forms and respondent pages look exactly as before. The one exception is the workspace menu, which can now be used with the keyboard (see Fixed).
- **Turning it on changes nothing by itself.** Each workspace stays on Daybreak until an owner or admin chooses Pigment (Themes page, Appearance), and the Pigment preset becomes available in the form builder's Design tab. Turning the setting off again deletes nothing: a workspace that chose Pigment is shown Daybreak until it is turned on again, and forms that use the preset keep rendering and saving.
- **Respondent pages never follow the workspace's app theme.** A form looks like Pigment only when its creator picks the Pigment preset.
- **Rolling back to 5.0.2:** the workspace's stored app theme is kept in the data and is not an error: 5.0.2 still reads it, but its own switch is environment only, off unless you set `APP_THEME_PIGMENT_ENABLED` in the environment, so every workspace is shown Daybreak (and with it set, choosing Pigment changes nothing visible there). The portal value of the setting is ignored by 5.0.2. Forms are different. The Pigment preset stores the artwork `pigment` in the form's theme, and 5.0.2 only knows `marble` and `daybreak`: a whole-form save of such a form from the editor, the restore of one of its versions and the saving of a workspace's saved themes while one names the artwork are refused with 422 `theme_not_allowed`; the form still opens and its published page works, without the preset's shapes. The `choiceKeys` key alone is not refused by 5.0.2: it is unknown there, so it is left out when the form is saved (the lettered keys disappear from that form's theme). Before you roll back, move forms off the Pigment preset in the Design tab and delete saved themes that use it.
- **SDKs.** The form spec gained `choiceKeys`, and the artwork name `pigment`, and the sources of the Python and TypeScript SDKs in this repository list both. No SDK release is part of 5.1.0: both package versions in the repository are still `0.1.0`, the published ones. Those models were generated before `daybreak`, `pigment` and `choiceKeys`, and the Python models refuse names they do not list, so reading a form with such a theme through the published Python SDK can fail validation until a new SDK version is released.

### Added

- **The Pigment look.** Pigment is a second look for the creator app, switched on for the instance with `APP_THEME_PIGMENT_ENABLED` (off by default, an ordinary setting in the admin portal's settings or in the environment; see "Upgrading from 5.0.2"). While it is off, choosing Pigment answers 422 `app_theme_disabled`, the Appearance card is not shown and every workspace is served Daybreak. When it is on, owners and admins choose a workspace's look with `PUT /workspaces/{id}/app-theme` or on the Themes page, Appearance, in English and Dutch. The choice is recorded in the activity log and is shown to members only, never to respondents. Respondent forms, the sign-in screens and the Daybreak look are unchanged.
- **What a workspace on Pigment gets.**
  - The dashboard follows the theme throughout: iris buttons and focus rings, warm paper, a colour for each form's tile, and iris links and text actions, avatars, switches, checkboxes, radios, tabs, edges and quiet fills (including the frame around the selected question in the form builder and its add and move controls, and the group pages' active tab). Each group of the dashboard menu has a small coloured chip. Small grey labels on the warm background (pills, badges and notes such as "Only owners and admins") are a little darker so they can be read.
  - The admin tables (members, invitations, responses, deletion requests, responders and groups) have the same warm header band and warm edges as the cards around them, and the first row of the responses table has one header colour across its row.
  - Each answer of a choice question keeps its own colour on the report's bar and donut cards, the same on every card and when the report is filtered. Answers past the fifth, "Other", a removed option and "no answer" share a neutral colour, and the values, the patterns on the donut, the table and the CSV are unchanged. Daybreak keeps one blue for a bar.
  - The welcome band, the empty states and the "Your form is live" dialog show Pigment's own flat shapes instead of the sun and hills. The shapes stand still and sit clear of the text; in the welcome band they are left out on a phone, as the Daybreak picture is. Daybreak keeps the sun and hills unchanged.
- **Pigment theme preset for forms** (offered while `APP_THEME_PIGMENT_ENABLED` is on): iris on warm cream paper, a sun-yellow band over the questions, lettered answer keys in five flat colours (the letter, not the colour, names an option), the chosen option solid iris with a check, and, when the form is sent, five flat shapes that pop in around the check once (CSS only; with reduced motion they are simply there). It sets colours only: fonts, corners and buttons stay the form's own. Creators pick it in the Design tab; it is not the default for new forms. The text on the yellow band keeps 4.5:1 for any theme, and the contrast check reports it. While the switch is off the picker, the edit operations, the AI and the MCP server do not know the preset, a new theme cannot name its artwork or the `choiceKeys` key (form saves, saved themes and operations refuse it, with 422 `theme_not_allowed` or the operation's error), and forms that already wear it render and save as before.
- **A `choiceKeys` theme key** (`letters`) for the edit operations, the form spec, whole-form saves and saved themes: a form theme can ask for lettered keys (A, B, C, ...) on the answer options of choice questions, small squares with an ink letter on a flat pigment, with the chosen option filled in the action colour and ending in a check. The letters work as the keys of the other themes with corners do (press a letter on an option to choose it); the key is decorative and the option is still named by its label. It is optional: the Pigment preset sets it and no other preset does, and every existing form looks as before. With the Leaflet style (ruled rows, no boxes) the keys are shown but the chosen row is not filled solid: it is marked by its bold label and the check. An outlined button style does not change the chosen row: the button colour must still hold white text at 4.5:1, which the contrast check now measures for a theme with the key.

### Fixed

- **The workspace menu can be used with the keyboard**, for everyone, whatever the look and whether or not the Pigment setting is on. Every item is reachable with Tab, opens with Enter, is announced as a link (or a button for Site settings, and for Custom domain without Pro) with the current page marked, and can be opened in a new tab. The menu itself is announced as a navigation landmark. Nothing changes in how it looks or behaves with a mouse.

## [5.0.2] - 2026-11-15

5.0.2 fixes the spacing of the creator app in the Daybreak look. In 5.0.1 many pages sat on the new blue-tinted background but were still laid out for a white page, so text, inputs and tables touched the edges of the page, floated without a panel or were cut off on the right. A form's Share and Settings pages, the pages in the workspace sidebar (with their tables), the invitation page, the security check page and the "Your form is live" dialog now sit on white cards with an even edge, the same width and the same padding on a phone and on a computer, and a leftover test button is gone from the invitation page. Nothing changes in what the pages say or do, and respondent pages and published forms are not affected.

**Upgrading from 5.0.1:** nothing to configure. The changes that need your attention:

- **Image tag only.** Set `BC_IMAGE_TAG` to `v5.0.2` (the default in `docker-compose.deployment.yml` is now `v5.0.2`). A stack that sets its image tags itself moves every first-party service (backend, auth, webapp, jobs worker and the others) to `v5.0.2` together. The fixes are in the webapp; the other services only change their tag.
- **No database migration.** The alembic head stays `0041`.
- **No setting, switch, secret or service changes.** `DAYBREAK_PRESET_ENABLED` and `APP_THEME_PIGMENT_ENABLED` keep their meaning and defaults from 5.0.1 (both off).
- **Nothing to do for existing forms.** Published forms and the respondent pages look exactly as before; only the creator app's pages change.
- **Rolling back to 5.0.1:** nothing stored changes, so there is nothing to undo; the creator app goes back to the 5.0.1 spacing.

### Fixed

- **Spacing on a form's Share and Settings pages.** Since the Daybreak colours, these pages sat on the new blue-tinted background but were still laid out for a white page, so text, inputs and rows touched the edges of white panels or floated with no panel at all. Share and every Settings page (Access, Availability, Respondent experience, Advanced) now use one layout: a column of the same width, with each group of settings on a white card with an even edge and the same padding on a phone and on a computer. The form link no longer makes the Share page scroll sideways on a phone. Nothing changes in what the pages say or do, and published forms look exactly the same.
- **Spacing on the invitation, security check and publish screens.** Since the Daybreak colours, the page that invites someone to a workspace had its top bar start a little in from the left edge and its list of what the person will have access to floating on the blue-tinted background outside the card. The invitation (and its "not found" and "expired" variants) now sits in one card under a full-width top bar, the security check page (where a member enters the code from an authenticator app) is a card on the page, and the "Your form is live" dialog no longer leaves an empty gap above its two buttons; its "copied" confirmation no longer sits on the dialog's edge or moves the buttons when it appears. A leftover test button ("Switch is OFF") that every invited person saw on the invitation page is gone. Nothing else changes in what these screens say or do.
- **Spacing on the workspace pages.** Since the Daybreak colours, the pages in the workspace sidebar (Members, Responders and Groups, Deletion requests, Themes, Single sign-on, Case system, Lists, Reusable sections, Embedding, Spam protection, Activity, AI, Account settings, Custom domain, Templates) sat on the new blue-tinted background but were still laid out for a white page, so text, inputs and tables floated on it with no panel, touched the edges of the page or were cut off on the right. Each page now sits on one white panel with an even edge and the same padding on a phone and on a computer, tables stay inside it, the extra inset some pages had is gone, and the last panel has room below it. The page of a submission opened from the workspace now has the same background as the pages around it. The Deletion requests table shows every column: the email, the form, the date and the "Delete response" action were cut off at common screen widths. "Delete account" on Account settings sits in its own card, as it does in a form's Settings. The top bar no longer says "Your site" on Account settings and Templates, and a submission opened from the workspace is titled "Submissions". On a phone, a table that scrolls sideways shades the edge that has more behind it, and its scroll area can be reached with the keyboard (it has a name and takes the arrow keys). Nothing changes in what the pages say or do.

## [5.0.1] - 2026-11-15

5.0.1 gives the creator app a new look, Daybreak. The dashboard, the form builder, settings, the Report page and sign-in sit on a soft periwinkle page with white cards; the forms page opens with a short welcome, every form has its own coloured tile, empty pages show a picture with one next step, and publishing a form ends with a "Your form is live" dialog. Report charts have colours that are easier to tell apart, and no longer turn dark on a device in dark mode. A new Daybreak form preset is offered behind a switch, and the groundwork for a second dashboard theme is in, switched off and without its colours. Respondent forms are unchanged unless a creator picks the new preset, and there is no database migration.

- **The Daybreak look of the dashboard.** A periwinkle page with white cards, a blue that stays the only button colour, statuses that pair a dot with a word, and a clearer edge on cards. The forms page opens with a welcome band (your first name, the time of day and one next step), each form has a coloured tile in the list and in the builder and report headers, empty pages show a picture, one sentence and one button, and a count in the menu shows the deletion requests waiting for you. Sign-in is one calm card, publishing ends in a "Your form is live" dialog with a Copy link button, and a new workspace's first screen uses the same card. There is no setting to turn the new look off.
- **Report charts for colour-blind readers.** The six chart colours differ in lightness as well as hue, stay apart with red-green colour blindness and none looks like an error red; charts no longer pick dark-mode colours on a white card.
- **A Daybreak preset for forms.** The blue you know on a soft periwinkle page, with a small sun in the corner and a sunrise when the form is sent. Creators pick it in the Design tab; it is not the default. Switch: `DAYBREAK_PRESET_ENABLED`.
- **An app theme for each workspace, not yet visible.** Owners and admins can store `daybreak` or `pigment` as the dashboard's theme, with an Appearance card on the Themes page. The `pigment` code is present but switched off, and its colours are not in this release, so choosing it changes nothing you can see. Switch: `APP_THEME_PIGMENT_ENABLED`.

**Upgrading from 5.0.0:** no new required secret, no new service, no database migration, and no change to the stack beyond the image tag. The changes that need your attention:

- **No database migration.** The alembic head stays `0041`; `alembic -c /api/backend/alembic.ini current` in a 5.0.1 backend container reports it, and a backend start applies nothing.
- **The creator app looks different.** After the upgrade every member sees the Daybreak look (the page colours, the welcome band on the forms page, form tiles, the new empty pages, the sign-in card and the "Your form is live" dialog). There is no setting to turn it off, so expect to be asked. Nothing needs to be done for existing forms, and published forms and the respondent pages look exactly as before.
- **Two new switches, both off by default,** read by the **backend** only (the dashboard learns about them from the server, so the **webapp needs no setting**, and no other service reads them):
  - `DAYBREAK_PRESET_ENABLED` is an ordinary setting: set it in the environment or in the admin portal's settings. With it off, the Daybreak preset is not offered (the picker, the edit operations, the AI and the MCP server do not know it) and a new theme that names its artwork is refused on every write path (a whole-form save, a new form, a saved workspace theme, an edit operation, and artwork set inline), with 422 `theme_not_allowed` or an operation error. A form that already stores the preset keeps rendering and saving as before.
  - `APP_THEME_PIGMENT_ENABLED` is **environment only** (the admin portal's settings do not offer it). With it off there is no Appearance card, choosing `pigment` answers 422 `app_theme_disabled`, and a stored value is served as `daybreak`. With it on, the card appears and choosing Pigment is recorded in the activity log, but it changes nothing visible, because the Pigment colours are not in 5.0.1. Leave it off.
  - Left as shipped, both stay off.
- **Image tag:** set `BC_IMAGE_TAG` to `v5.0.1` (the default in `docker-compose.deployment.yml` is now `v5.0.1`). A stack that sets its image tags itself moves every first-party service (backend, auth, webapp, jobs worker and the others) to `v5.0.1` together.
- **Rolling back to 5.0.0:** nothing stored needs undoing, but **a form that uses the Daybreak preset cannot be saved on 5.0.0**. The preset stores `background.artwork: "daybreak"` in the form's theme, and 5.0.0 only knows the artwork `marble`. On 5.0.0 such a form still opens and its published page still works, and it draws the preset's colours without the sun and the sunrise, but any whole-form save from the editor (and restoring one of its versions) is refused with 422 `theme_not_allowed` ("theme.background.artwork must be one of: marble"), and so is saving a workspace's saved themes while one of them names the Daybreak artwork. Before you roll back, with `DAYBREAK_PRESET_ENABLED` on, move those forms to another theme in the Design tab and delete any saved theme that uses the preset; the forms that picked it are the ones whose theme names `daybreak` as its artwork. The app theme needs nothing: 5.0.0 does not read a stored `appTheme` (a later workspace save on 5.0.0 may drop it, which matters only once Pigment colours exist), and the dashboard goes back to its 5.0.0 look.

### Added

- A workspace's owners and admins can choose the look of the staff dashboard, `daybreak` (the
  default) or `pigment`, through `PUT /workspaces/{id}/app-theme`. The change is recorded in the
  activity log and the choice is served to members only, never to respondents. Switch:
  `APP_THEME_PIGMENT_ENABLED` (off by default, environment only): while it is off, choosing
  `pigment` answers 422 and every workspace is served `daybreak`, whatever it has stored. The second
  theme's code is present but its colours are not part of this release: even with the switch on,
  choosing `pigment` changes nothing you can see yet. See `docs/app-theme.md`.
- Workspace settings: while the server has the app theme switch on (`APP_THEME_PIGMENT_ENABLED`, off by
  default), owners and admins find an **Appearance** card on the Themes page to choose between the Daybreak
  and Pigment looks of the dashboard, in English and Dutch. The choice is part of the workspace and is shown
  to its members only, never to respondents, and the activity log records the change. The Pigment colours
  are not in this release, so choosing Pigment changes nothing visible yet. With the switch off the card is
  not shown and nothing is asked for.
- **Daybreak theme preset** (off until `DAYBREAK_PRESET_ENABLED` is turned on):
  the blue you know on a soft periwinkle page, with a small sun in the corner of
  every page and, when the form is sent, a sun that rises behind two hills (one
  second, once, CSS only; with reduced motion the finished picture is shown). It
  sets colours only: fonts, corners and buttons stay the form's own. The
  submission number stays in a calm white card. Creators pick it in the Design tab;
  it is not the default for new forms. With the switch off the picker, the edit
  operations, the AI and the MCP server do not know it, a new theme cannot name
  its artwork either (form saves, saved themes and operations refuse it), and
  forms that already wear it render and save as before.

### Changed

- **Daybreak: the first and last impressions.** The sign-in page is now one calm card with the sun-and-hills picture, a clear heading ("Welcome back", "Check your email") and the form, on the app's background; the dark side panel with its sales lines is gone. The code field has a proper label and asks your phone for the one-time code. The sign-in for people filling in a form (the responder portal) is exactly as it was. When you publish a form, the dialog shows a check mark and the picture, puts the link in the middle with a Copy link button, says "Link copied to clipboard" where a screen reader hears it (and says so when the browser would not copy), and offers two next steps: open the form and more ways to share. A new workspace's first screen and its workspace form use the same card as the empty pages. Dutch and English. Published forms look exactly the same as before.
- **Daybreak: a friendlier dashboard.** The forms page opens with a short welcome (your first name, the time of day, and one next step when there is one: review the deletion requests waiting for you, or finish a draft). Every form has its own coloured tile in the list and in the builder and report headers, so forms are easy to tell apart. Empty pages (no forms, no responses, no deletion requests, nothing to report) now show the same sun-and-hills picture with one sentence and one button, and a search or filter with no match offers "Clear search" or "Clear filters". Deletion requests that need you show a count in the menu. Cards on the page background have a clearer edge. Dutch and English. Published forms look exactly the same as before.
- **A new colour look for the creator app: Daybreak.** The dashboard, the form builder, settings, the Report page and sign-in now sit on a soft periwinkle ground with white cards. The blue you know stays the only button colour. The active menu item is blue on a blue tint, a chosen option or row has a 2 px blue edge plus a check, and statuses (Published, Draft, Verified, Failed) pair a dot with a word. Report charts use one blue for single-question bars and a six-colour set for donuts and multi-answer charts, each clearly visible on the white card. The colours are named by role in one place, so a later look can change them without touching the pages. Published forms and the respondent pages look exactly the same as before.

### Fixed

- Report charts no longer switch to dark colours on a device set to dark mode while the rest of the app stays light. The cards are always white, so the pale dark-mode marks were hard to see on them.
- **Report chart colours are easier to tell apart for colour-blind readers.** The six colours of the report's charts (donuts and multi-answer charts) were revised so neighbouring colours differ in lightness as well as hue, stay apart when seen with red-green colour blindness, and none looks like an error red any more. The single-question bars stay one blue, and the donut patterns and value labels are unchanged.

## [5.0.0] - 2026-11-14

5.0.0 lets a form's creators read their answers as reports and protects a form from automated abuse. It adds a Report page for each form (counts, averages, distributions and trends over time, answer filters with a drill-down to the responses behind a figure, saved views and a CSV download for each card), an automatic spam check for response submits and for the mails the public can trigger, and rate limits on sign-in code mails and on response submits that are always on. A response export reads a large form faster, and an authenticator app (TOTP) no longer cancels a member's exports and imports. The two new features are off until you turn their switch on; the rate limits are not a switch.

- **Reports on a form's answers.** A Report page under Responses (Rapport in Dutch) shows the number of responses, responses over time and a card for each reportable question, as number tiles, charts and tables that can also be read as a table. Cards can be narrowed by what responses answered, kept as saved views (private, or shared with everyone who can open the report) and downloaded as a CSV; a figure opens the responses behind it. Free text, identities and a typed "Other" answer are never reported, and answers stay encrypted at rest. Switch: `REPORTING_ENABLED`. See `docs/reporting.md`.
- **Automatic spam check.** The respondent's browser does a small calculation in the background before a response is submitted, and before a sign-in code or a draft link is mailed: no puzzle, no cookie, no third party, nothing stored about the respondent. Creators can turn it off per form, workspace owners and admins set a default for their forms and see how many checks passed and were blocked. Switch: `CAPTCHA_ENABLED`. See `docs/captcha.md`.
- **Rate limits on the public mail and submit routes.** Sign-in code mails are limited per mailbox (3 an hour) and per client (60 an hour), with one breaker for the whole instance, and a response submit to 30 a minute per client and form. A refusal is a plain 429 in English or Dutch. These work as soon as 5.0 runs, and need `TRUSTED_PROXIES` to be set behind a reverse proxy (see below).
- **Faster response exports.** An export reads a form in batches that each continue where the last one ended, so a batch costs its own rows however large the form is. Rows come out oldest first.
- **An authenticator app no longer cancels exports and imports.** With `TOTP_ENABLED` on, a response export or CSV import started in a workspace that requires an authenticator app is no longer cancelled when it runs.

**Upgrading from 4.4.x:** no new required secret and no new service. The changes that need your attention:

- **New switches, both off by default.** The dashboard learns about them from the server, so the **webapp needs no setting**, and the auth service, the Google Forms service, the admin service, the jobs worker and the actions executor do not read them: set them for the **backend** only.
  - `REPORTING_ENABLED` is **environment only** (the admin portal's settings do not offer it). With it off, every report route answers 422 `reporting_off` and the Report page, its menu item and its toolbar button are hidden.
  - `CAPTCHA_ENABLED` is an ordinary setting: set it in the environment or in the admin portal's settings. With it off, the challenge route answers 404, no `X-BC-Captcha` header is read, forms are served without the setting and creators cannot change it (422 `captcha_disabled`).
  - Left as shipped, both stay off, and a stack that only swaps the image tags behaves as 4.4 apart from the items below.
- **Database migrations `0040` and `0041`** run with the backend's usual migrate step (`./deploy.sh`, or `DB_AUTO_MIGRATE=true`). Both only add a table, which starts empty and is read or written only when its switch is on, and 4.4 ignores it:
  - `0040`: `form_report_views`, the saved views of a form's report.
  - `0041`: `captcha_daily_counts`, counts of the spam check by day (no address, network or person); rows older than `API_FLOW_EVENTS_RETENTION_DAYS` (395 days by default) are deleted.
  - Afterwards, `alembic -c /api/backend/alembic.ini current` in a 5.0 backend container reports `0041`. No admin schema migration and no change to `postgres/ensure-admin-roles.sh`.
- **Rate limits, always on.** There is no switch; the defaults below apply as soon as 5.0 runs. Each is a live setting (in the environment or the admin portal's settings; a change needs no restart, and `0` turns that limit off):
  - `API_CODE_MAIL_PER_CLIENT_PER_HOUR`, default `60`: sign-in code mails per client (the respondent's and the creator's sign-in together). A client is an address; an IPv6 client is counted by its /64, so the phones of one mobile carrier do not share a budget.
  - `API_CODE_MAIL_PER_ADDRESS_PER_HOUR`, default `3`: sign-in code mails per mailbox, whichever route or workspace asks (spelling variants count as one: case, a `+tag`, and the dots of a Gmail address). A person who asks for a fourth code within the hour is refused until the hour ends (a resend is locked after the third mail).
  - `API_SUBMIT_PER_CLIENT_FORM_PER_MINUTE`, default `30`: response submits per client and form, checked before the request body is read. The Submissions API keeps its own limits.
  - **Organisations behind one address** share that client's 60 code mails an hour. Raise `API_CODE_MAIL_PER_CLIENT_PER_HOUR` if a whole group signs in at once (a school, an office, an event).
  - **The breaker:** `API_CODE_MAIL_PER_HOUR` (default `20000`, `0` turns it off) caps the code mails of the whole instance. When it trips, the backend logs one ERROR line ("Sign-in code mail circuit breaker tripped ...") and every code request answers 429 until the hour ends. If sign-in then stops for everyone, set `API_CODE_MAIL_PER_HOUR=0` to restore sign-in while you block the source at the proxy, and put the number back afterwards.
  - **When the limiter is unavailable** (a database error or a lock timeout on its counters), the sign-in code routes answer 503 with `Retry-After: 60` and send no mail, so the breaker is never skipped. A response submit **fails open**: it goes through and the error class is logged.
  - A refusal is a plain 429 with `Retry-After`, the same whether or not the address has an account.
- **`TRUSTED_PROXIES` must list the reverse proxy the API sees.** Put the proxy's address, or better the CIDR of the network between the proxy and the backend, comma-separated, in the root `.env` as `TRUSTED_PROXIES` (the setting `API_TRUSTED_PROXIES`; host names are not accepted). **Without it the per-client limits do not apply**: a request through a proxy that is not listed has no client, so the mailbox and instance limits still hold but nothing is counted per client. The backend tells you, once per process, with one of two warnings:
  - `Requests arrive from a private address with X-Forwarded-For set but TRUSTED_PROXIES is empty; every client behind your proxy shares one rate-limit bucket. Set TRUSTED_PROXIES to your proxy's address.`
  - `A proxy at a private address is not in TRUSTED_PROXIES (it sends X-Forwarded-For); all clients may share one address for rate limits. Add the proxy's address, or better the CIDR of the network ...` (a stale entry, for example a proxy container recreated with a new address).

  Look for either after the upgrade and fix the setting; the same address is what the spam check's network tag is built from.
- **Authenticator app and the jobs worker.** With 4.4, `TOTP_ENABLED` was to be kept off the jobs worker, or off altogether while members of a workspace that requires an authenticator app used exports or CSV imports, because the worker cancelled those jobs as "permission removed". 5.0 fixes that: a job skips the two checks that only a signed-in session can pass (the authenticator app and single sign-on) and still cancels when its requester was removed or disabled, lost the role or lost access to the form. The 4.4 advice no longer applies; the shipped compose file, whose env file reaches the worker too, is safe with `TOTP_ENABLED` on.
- **Export row order.** A response export now lists rows oldest first by the time the response was stored (ties by id); it used to follow id order. The two differ only for responses stored in the same second by different processes.
- **Python 3.11.** The shared Python package (`common`) now requires Python 3.11 and dnspython 2.9.2 or later. Every service image already runs 3.11, so deployments are not affected; it matters if you install `common` yourself on Python 3.10.
- **Image tag:** set `BC_IMAGE_TAG` to `v5.0.0` (the default in `docker-compose.deployment.yml` is now `v5.0.0`). A stack that sets its image tags itself moves every first-party service (backend, auth, webapp, jobs worker and the others) to `v5.0.0` together.
- **Rolling back to 4.4.x:** the two new tables stay and are ignored by 4.4. The rate limits stop with the code (4.4 has none), and the reports, saved views and spam check are not there; what was stored (views, counts, a form's own spam check setting) stays and is used again when you roll forward.

### Added

- Automatic spam check on a form's response submit, behind `CAPTCHA_ENABLED` (off by
  default): the respondent's browser does a small proof-of-work calculation in the
  background, in a Web Worker after the first interaction (no puzzle, no cookie, no
  third party, nothing stored about the respondent). A stateless signed challenge
  (`POST /workspaces/{id}/captcha/challenge`, valid 15 minutes, bound to the form
  and a day-salted tag of the network) is solved in the `X-BC-Captcha` header and
  spent once. Difficulty starts at 17 bits (`API_CAPTCHA_BASE_BITS_SUBMIT`), rises for
  a client that asks or fails a lot, for a busy form and with the operator's
  `API_CAPTCHA_DIFFICULTY_BOOST`, never past 20, and is 3 bits lower for a signed-in
  respondent (and good only for a signed-in submit). Creators can turn it off per
  form in Settings, Respondent experience. The Submissions API with a key is not
  affected. While `CAPTCHA_ENABLED` is off, creators cannot change that per-form
  setting (422 `captcha_disabled`, also through the form spec API, the AI and MCP
  operations); a value already stored is kept, and a form copied to another workspace
  carries it as it is. See `docs/captcha.md`.
- Automatic spam check (`CAPTCHA_ENABLED`, off by default) now also guards the mails the
  public can trigger: the sign-in code of a respondent and of a creator, and the link of a
  saved draft. The browser solves the same small calculation (purpose `mail`, a bit harder:
  18 bits, `API_CAPTCHA_BASE_BITS_MAIL`) before the code or link is requested; the proof is
  bound to its purpose, workspace and form, so a proof for a submit is no good for a mail and
  the other way round. It is checked before the per-address and per-client limits count, so a
  request without a proof uses up nobody's budget. The page asks for it only when the server
  does: with the switch off nothing changes.
- Workspace owners and admins can set the spam check on or off by default for the forms of a
  workspace (Workspace, Spam protection; a form's own setting still wins). Each form's settings
  and that page show how many proofs passed and were blocked in the last 30 days (counts by day
  in the new `captcha_daily_counts` table, migration 0041; no address, network or person is
  stored), and changes to the setting are recorded in the activity log. See `docs/captcha.md`.
- Answer filters and drill-down for a form's report (behind `REPORTING_ENABLED`). A report can be
  narrowed by what responses answered: a condition on a choice, a number, a yes/no or a date, built
  from the question's own options (never free text), added on the Report page, kept in the page (never
  in the address) and saved with a view. Every card then counts the responses that met them. "Open these responses"
  in a card's table lists the responses behind a group, a page at a time, each linking to its own
  page, and, for a group the responses list can filter on, to the list with the same filter. New
  route `POST /workspaces/{id}/forms/{form_id}/report/responses` and a `filterOps` entry per
  question in `GET .../report/fields`, in English and Dutch. A card grouped by deletion request or
  feedback status cannot be combined with a condition on an answer (refused with `op_not_allowed`
  and said on the card), and the drill-down is held to the same 20,000-response cap as a query.
- Download a card of a form's report as a CSV (behind `REPORTING_ENABLED`). The Report page offers
  "Download as CSV" (in Dutch "Downloaden als CSV") on each card to people who may export responses
  (`response.export`). The file is the card's table (group, responses, share of answered, one column
  per measure) under a few lines saying what it is: the form, the card, the filters in words, the time
  zone and when it was made. It is built on request and never stored, text a spreadsheet would run
  as a formula is neutralised, and each download is written to the workspace's activity log
  (`report_exported`: form, format, number of groups; never the card or a figure) before the file is
  handed out. New route `POST /workspaces/{id}/forms/{form_id}/report/export`, limited to 10 downloads
  per user and form per hour.
- Reports on a form's answers, server side: counts, averages, distributions and over-time
  series computed on request (`POST .../forms/{form_id}/report/query`, and the catalogue of
  what can be reported at `GET .../report/fields`). For people who may read a form's
  responses and its analytics; never text, identities or a typed "Other" answer. Answers
  stay encrypted at rest and are added up in memory. Off until `REPORTING_ENABLED` is set
  (environment only, default off); see `docs/reporting.md`.
- Reports are held to limits so one workspace cannot take them all: a workspace may hold at most
  two of the six places the replicas together have for passes over a form's answers (the drill-down
  "Open these responses" takes the same places a query does), a pass over answers is stopped after 30
  seconds (`503` `report_timeout`) and gives its place back, and passes in flight are counted across all
  replicas (the shared rate limiter). A stored number too large or strange to add up leaves that value
  empty with the `unreadable_answers` notice instead of failing the query, and a question a later form
  version makes internal is not offered in reports.
- A Report page for a form's answers, under Responses in the form's side menu (Rapport in Dutch) and
  as a button in the responses toolbar that carries the list's filters. It shows the number of
  responses, responses over time and one card per reportable question as number tiles, bar charts,
  donuts, lines and tables, drawn as SVG without a chart library. Every chart can be read as a table,
  prints its values (colour is never the only signal) and has a text summary for screen readers.
  Cards can be added, changed, moved and removed, and the report, with its filters, lives in the
  address. A selection above the 20,000-response limit offers to narrow by date or version; rate
  limits, a busy server and unreadable answers are explained on the page. The page, the menu item and
  the toolbar button only appear while the server has reports switched on (`REPORTING_ENABLED`) and
  to members who may read responses and analytics.
- Saved views of a form's report (behind `REPORTING_ENABLED`). The Report page has a views bar:
  open a saved view, save the report on screen as one, update it, rename it, share it and
  delete it. A view is private to its maker by default; someone who may edit the form can
  save a view for everyone who can open the report. A view stores only a name and a validated
  definition (question ids, dates, enums: never an answer or a respondent). New routes
  `GET` and `POST /workspaces/{id}/forms/{form_id}/report/views` and `GET`, `PATCH` and `DELETE
  .../report/views/{view_id}`, a new table (revision 0040), and audit entries for what the
  whole form shares (`report_view_created`, `_updated`, `_deleted`, `_shared`, `_unshared`),
  in English and Dutch.
- Saved report views are deleted with what they belong to: an account's private views and every view of
  a deleted workspace go with them (also on a form that stays because another workspace holds it), and
  the deletes with a form, a member, an account or a workspace run whatever `REPORTING_ENABLED` says. A
  stale change or delete of a view leaves no audit entry, "Update view" is not offered when the report
  holds cards the person cannot see (it would drop them; only "save as a new view" is), and a card title is
  not stored in a view.

### Changed

- A response export reads a form in batches that each seek to where the last one ended
  (a keyset on the response time and id, in the order of the index of workspace, form and
  time), where each batch used to read and sort the whole form again. Some batches took
  150 to 250 ms against 20 ms; a pass no longer has them, and a batch costs its own rows
  however large the form is. Counting the responses an export holds no longer reads every
  document. Rows come out oldest first by response time, ties by id; this was id order,
  which differs only for two responses stored in the same second by different processes.

### Fixed

- With `TOTP_ENABLED` on, a response export or a CSV import started in a workspace that
  requires an authenticator app was cancelled as "permission removed" when its background
  job ran. The job re-checks that its requester still holds the permission, but it has no
  session, so it was read as a session without a second factor (and, the same way, without
  single sign-on). The job now skips those two session checks, which the request that started
  it already passed, and still cancels when the requester was removed or disabled, lost the
  role, or lost access to the form, or when the workspace was disabled. Accepting an invitation
  re-checks the sender the same way.
- A failing rate limiter (a database error or a lock timeout on its counters) no longer
  turns a form submit into a 500: the submit is let through and the error class is
  logged. The sign-in code routes fail closed instead: on a limiter error they answer 503
  with `Retry-After: 60` and send no mail, so the instance breaker is never skipped. A real
  429 is still a 429. Expired rate-limit counters are now deleted in bounded batches, at
  most once a minute per process, instead of on every new counter (almost every submit).

### Security

- The shared Python package now requires dnspython 2.9.2 or later, which fixes a memory and CPU exhaustion in the zone-file text parser (GHSA-vvf4-9x63-8xvv). bettercollected only reads DNS answers in wire format for TXT checks, so earlier releases were not exposed. The shared package now needs Python 3.11, like every service that uses it.
- Hardening: sign-in code mails (respondent and creator) are now rate limited per mailbox
  (3 an hour, Gmail dots and `+tags` folded) and per client (60 an hour), with one
  instance-wide circuit breaker, `API_CODE_MAIL_PER_HOUR` (default 20000 an hour, 0 turns it
  off, logged at ERROR when it trips). A response submit is limited to 30 a minute per client
  and form, checked before the request body is read. An IPv6 client is counted by its /64
  (one subscriber or device), so the phones of one mobile carrier do not share a budget.
  A refusal is a plain 429 in English or Dutch with `Retry-After`, the same whether or
  not the address has an account. The sign-in and form screens show it in the
  respondent's language. The Submissions API keeps its own limits.
- The three per-client and per-mailbox limits are live settings, changed without a restart
  and off at 0: `API_CODE_MAIL_PER_CLIENT_PER_HOUR` (60), `API_CODE_MAIL_PER_ADDRESS_PER_HOUR`
  (3) and `API_SUBMIT_PER_CLIENT_FORM_PER_MINUTE` (30). An organisation whose people reach the
  internet through one address shares that client's 60 code mails an hour: raise
  `API_CODE_MAIL_PER_CLIENT_PER_HOUR` if a whole group signs in at once. A person who asks for a
  fourth sign-in code within an hour for the same mailbox (spelling variants count as one) is
  refused until the hour ends. Breaker runbook: if the instance-wide breaker trips and sign-in
  stops for everyone, set `API_CODE_MAIL_PER_HOUR=0` to restore sign-in while blocking the
  source at the proxy.
- The client limits only work when `TRUSTED_PROXIES` (the setting `API_TRUSTED_PROXIES`) lists the
  reverse proxy the API sees: a request through a proxy that is not listed has no client, so only
  the mailbox and instance limits apply to it, and the backend logs a warning once per process
  (see "Upgrading from 4.4.x").

## [4.4.0] - 2026-11-03

4.4.0 lets a workspace decide who may open each form, and keeps a readable record of what its members did. It adds restricted forms, form grants and Teams (which a directory group can feed), roles and a form scope for API keys, an Activity log with a retention period each workspace chooses and an export, copying a form to another workspace, an authenticator app (TOTP) for staff, and built-in actions that run on the backend. A form's own pages get new navigation and its settings are regrouped. Every new feature is off until you turn its switch on.

- **Form access.** A form can be restricted to chosen people and Teams, on top of a member's workspace role. Owners and Admins give a role on a form (Editor, Reviewer or Viewer, with an optional right to export) to a person or a Team, and the form's creator decides who may open their own restricted form. Owners link a directory (SCIM) group to a Team, so the directory decides who is in it. The rule applies to the dashboard, the search, the counts, the public API and the MCP server; a form a member may not open answers as a form that does not exist. Switch: `FORM_ACCESS_ENABLED`. See `docs/form-access.md`.
- **API key roles and form scope.** A workspace API key can carry a role (Editor, Reviewer, Viewer or Privacy officer) and be limited to a list of forms, and an edit route changes them later. A key never does more than the person who made it, and a key limited to forms can no longer create a form. Switch: `API_KEY_ROLES_ENABLED`. See `docs/api-keys.md`.
- **Activity log.** An Activity page for the workspace and one for each form say who changed what, newest first, in English or Dutch, with filters and paging. Member, form, response, security-setting and integration changes are recorded, owners choose how long entries are kept (6, 12, 24 or 60 months, 12 by default), and the log can be exported as CSV or JSON (the export is recorded first, at most 100,000 entries and five exports per person every ten minutes). Switch for the pages, routes and export: `AUDIT_LOG_UI_ENABLED`; the recording does not depend on it. See `docs/audit-log.md`.
- **Copy a form to another workspace.** A form's structure goes to another workspace (or instance) as a draft, with a review of what changes and what never moves, from the form's menu, the API or the `bettercollected promote` command. Switch: `FORM_PROMOTION_ENABLED`. See `docs/environments.md`.
- **Authenticator app for staff.** Accounts can set up a TOTP second factor with recovery codes, owners can require it for a workspace's members and reset a member's app, and the account is told by email when it changes. Switch: `TOTP_ENABLED`. See `docs/totp.md`.
- **Built-in actions on the backend.** "Send a webhook", Slack, Discord, "send me a copy" and the respondent's copy become webhooks and email actions, and the backend runs the Google Sheets action itself on a new `integrations` queue. `python -m backend.migrate_builtins` moves a form's actions after a preflight and can roll back; nothing moves by itself. See `docs/moving-builtin-actions.md`.
- **Settings and navigation.** A form's pages lose the workspace navbar for one slim bar and a side menu, a published form opens on its Responses, and Settings becomes five pages (Access, Availability, Respondent experience, Automations, Advanced) with its automations as cards.
- **The editor no longer reports a false conflict** after a save whose answer was lost on the way.
- **The workspace switcher shows your real role** in each workspace instead of "Collaborator".

**Upgrading from 4.3.x:** no new required secret. The changes that need your attention:

- **New switches, all off by default.** The dashboard learns about them from the workspace permissions, so the **webapp needs no setting**, and the auth service, the Google Forms service, the admin service and the actions executor do not read them. Which service needs which:
  - `FORM_ACCESS_ENABLED`: the **backend and the jobs worker**. The jobs worker applies it when it sends an email action to a team address (the answers of a restricted form go only to members who may read them) and when it checks that whoever started a response export may still export that form. With the shipped `docker-compose.deployment.yml` both read the same env file, so one line covers both. On a stack that sets the environment per service, set it on both: left off on the worker, a team address is not narrowed to those who may read a restricted form, and an export started by someone whose access was removed since still runs.
  - `API_KEY_ROLES_ENABLED`, `AUDIT_LOG_UI_ENABLED` and `FORM_PROMOTION_ENABLED`: the **backend** only (requests, the MCP server and the public API). The jobs worker's daily activity log clean-up runs whether `AUDIT_LOG_UI_ENABLED` is on or off.
  - `TOTP_ENABLED`: the **backend**. Where your stack sets the environment per service, set it on the backend only: the jobs worker runs response exports and CSV imports as the person who started them, without a second-factor claim, so with the switch on there, a workspace that requires an authenticator app has its exports and imports cancelled as "permission removed". With the shipped compose file the env file reaches the worker too, so do not turn `TOTP_ENABLED` on while members of a workspace that requires an authenticator app use exports or CSV imports.
  - `FORM_ACCESS_ENABLED`, `API_KEY_ROLES_ENABLED` and `FORM_PROMOTION_ENABLED` are **environment only**: the admin portal's settings do not offer them.
  - `AUDIT_LOG_UI_ENABLED` and `TOTP_ENABLED` are ordinary settings: set them in the environment or in the admin portal's settings.
  - A reasonable setup for an instance with several teams: turn on `FORM_ACCESS_ENABLED`, `API_KEY_ROLES_ENABLED`, `AUDIT_LOG_UI_ENABLED` and `FORM_PROMOTION_ENABLED`, and leave `TOTP_ENABLED` off until you have read `docs/totp.md` and run the `authkeys.verify` check described below. Left as shipped, all five stay off.
  - There is no other new switch. Moving built-in actions onto the backend needs the existing `WEBHOOKS_ENABLED`, `EMAIL_ACTIONS_ENABLED` and `MAIL_*`, but only when you choose to run `migrate_builtins`.
  - Turn `TOTP_ENABLED` on only after 4.4 runs everywhere and `authkeys.verify` (`docs/auth-key-rotation.md`) reports no value it cannot open. Deploy backend, auth and webapp together: the sign-in step, the tokens and the emails span all three.
- **Job queues:** the jobs worker now serves `default,webhooks,emails,exports,imports,integrations`. If you set `JOBS_QUEUES` yourself, include all six (the worker logs a warning at start when `integrations` is missing).
- **Actions executor:** run an executor of version 4.3 or later **before** you upgrade the backend: the key-only route that older executors used to write back a Google credential is removed (see Removed).
- **Database migrations `0035` to `0039`** run with the backend's usual migrate step (`./deploy.sh`, or `DB_AUTO_MIGRATE=true`). There is no `0036`; the chain goes `0035`, `0037`, `0038`, `0039`, and that is expected.
  - `0035`: two new tables for authenticator apps and their recovery codes (`user_totp_factors`, `user_recovery_codes`).
  - `0037`: three new tables for teams, their members and grants on a form (`member_groups`, `member_group_members`, `form_access_grants`).
  - `0038`: the generated columns `form_id`, `user_id` and `target_user_id` and four indexes on `workspace_audit_events`.
  - `0039`: a new table for the directory groups that feed a team (`scim_group_team_links`), and a generated column `user_id` with an index on `scim_users`.
  - The new tables are read only when their switch is on, and 4.3 ignores them.
  - **`0038` and `0039` each rewrite a table.** Adding a stored generated column makes PostgreSQL rewrite `workspace_audit_events` (`0038`) and `scim_users` (`0039`) under an ACCESS EXCLUSIVE lock: every read and write of that table waits until the migration ends, the index builds that follow block its writes, and the rewrite needs free disk about the size of the table. Both tables are small on most instances. Check first, on the database:

    ```sql
    SELECT count(*) AS audit_events,
           pg_size_pretty(pg_total_relation_size('app.workspace_audit_events')) AS audit_size
    FROM app.workspace_audit_events;
    SELECT count(*) AS scim_users,
           pg_size_pretty(pg_total_relation_size('app.scim_users')) AS scim_size
    FROM app.scim_users;
    ```

    A few thousand rows take well under a second. With hundreds of thousands of audit events (a long-running instance, or one that records many response reads), run the upgrade in a quiet hour: recording events, and the member and form changes that wait on it, stall while the table is locked.
  - Afterwards, `alembic -c /api/backend/alembic.ini current` in a 4.4 backend container reports `0039`.
- **Admin service, on a stack that does not run `./deploy.sh`:** 4.4 adds no admin schema migration (the admin schema stays at `0020`, applied by 4.3), so there is nothing to run before you move the admin service, and it never migrates itself. What does change is `postgres/ensure-admin-roles.sh`: it now grants the key rotation tasks access to the sealed authenticator-app secrets (`deploy.sh` runs it before and after the migrations). Run it **after** the backend's `0035` has been applied, as the database superuser inside the Postgres container: `docker exec -i <postgres container> bash -s < postgres/ensure-admin-roles.sh`. Before that table exists the script skips its grant, so a run before the migration is not enough. Do this before you turn `TOTP_ENABLED` on or rotate `AUTH_AES_HEX_KEY`. If your admin schema is behind for another reason, the admin migration is `alembic -c /api/backend/backend/admin/alembic.ini upgrade head` from a 4.4 backend container, as the admin migration role, with `DATABASE_URL` set to `postgresql+asyncpg://bc_admin_mig:<password>@<host>:5432/<database>` (the password through the environment, not the command line); from 4.3 it finds nothing to do.
- **Live without any switch.** These apply as soon as 4.4 runs:
  - Removing a member no longer deletes the forms they created or imported: the forms stay with the workspace, handed to its billing owner, and the member's API keys are revoked. Deleting an account and directory (SCIM) deprovisioning revoke the person's keys too (in every workspace for an account deletion), and a key revoked this way does not come back when the person is invited again.
  - The workspace's activity log now records member invitations, removals and role changes, forms published or deleted, responses deleted, exports, and changes to security settings and integrations. Inviting, revoking, removing a member, changing a role and deleting a form or a response are written **before** the change and are **refused with 503 `audit_unavailable` while the entry cannot be stored**, so an outage of the audit table now stops those actions instead of letting them go unrecorded. `AUDIT_LOG_UI_ENABLED` only controls reading the log; recording is always on.
  - The daily clean-up of the log is now the `audit_log_purge` job (it was `sso_audit_purge`; a job still queued under the old name runs as before) and applies each workspace's own period, 12 months where nobody chose.
  - The MCP server rate limits API keys like the public API: 120 tool calls a minute per key and 600 a minute per workspace (`API_PUBLIC_API_REQUESTS_PER_WINDOW`, `API_PUBLIC_API_WORKSPACE_REQUESTS_PER_WINDOW`). An agent above that has to slow down, or you raise the limits.
  - The form editor no longer reports a false "changed elsewhere" after a save whose answer was lost.
  - The workspace switcher shows the real role per workspace.
  - Where a form was copied from is removed from every form a respondent or the public receives.
  - A form's pages have the new navigation and its settings the five new pages; the old addresses redirect.
- **Startup warning:** if `FORM_ACCESS_ENABLED` is off (turned off again, or never turned on) while restricted forms, grants or teams are stored, those restricted forms are open to every member's workspace role again, and the backend logs one warning at startup with the counts (no names or ids). Read that warning as "forms you restricted are open", and look for it after every change to the switch.
- **Rolling back to 4.3.x:**
  - **Activity log:** 4.3 knows no per-workspace period and purges every entry older than 365 days. The first daily purge after a rollback (03:53) deletes the older entries of workspaces that chose 24 or 60 months too, and rolling forward does not bring them back. If a workspace chose more than 12 months, copy the table before you roll back, for example `pg_dump -t app.workspace_audit_events` inside the Postgres container, and find those workspaces with `SELECT id, doc->>'audit_retention_months' FROM app.workspaces WHERE doc->>'audit_retention_months' IS NOT NULL;`.
  - **API key roles and form scope:** 4.3 does not know them, and the first time a key is used on it the key is saved back without them, so a limited key becomes unlimited for good. Revoke the limited keys before you roll back; the query and the steps are in `docs/api-keys.md` ("Rolling back to a release before 4.4").
  - The new tables, columns and indexes stay and are ignored by 4.3. On 4.3 restricted forms are open to every member's role (the warning above, from the day you leave 4.4).

### Added

- Creating an API key can now set a role (Editor, Reviewer, Viewer or Privacy officer) and limit the
  key to a list of forms, and a new edit route changes a key's name, role and forms later (never its
  scopes, its creator or its secret). Both are behind `API_KEY_ROLES_ENABLED` (off by default):
  while it is off, setting a role or a list answers 422 `api_key_roles_off` and every key behaves
  exactly as before. A role must be able to carry the key's scopes, and a key limited to forms never
  carries `forms:delete` or the deletion-request scopes; a key never gets a role above the person who
  makes it. Owners and Admins may widen a key in place, and the audit log records it as a widening.
  The keys list shows each key's role and forms (the form titles only where the reader may open the
  form), and the workspace permissions say whether key roles are on (`apiKeyRolesEnabled`).
- Creating, changing and revoking an API key from the API keys page is now recorded in the
  workspace's audit log (key id, role, form scope and the forms added or removed; never a key's name,
  prefix or token), before the change is made.
- The groundwork for limiting a workspace API key to a role (Editor, Reviewer, Viewer or Privacy
  officer) and to a list of forms, behind `API_KEY_ROLES_ENABLED` (off by default, read from the
  environment only; while it is off, every key behaves exactly as before and no query is added).
  A key acts as the person who made it, narrowed: what it may do on a form is what its creator may
  do there right now, intersected with its role's permissions and, for a key limited to a list of
  forms, with its entry for that form, so it never does more than its creator and never more
  after the creator is demoted or removed. A form outside a limited key's list answers exactly as
  a form that does not exist. Limits that are stored on a key are enforced even with the
  switch off, so turning it off never widens a key.
  The people and teams a form is shared with, and who may change that, never include a key's entry.
- An API key limited to a list of forms can no longer create a form: it could not open what it
  made, and adding the new form to its own list would be a widening made by a secret instead of
  by an admin. The public API's `POST /forms` and the MCP tools `create_form`,
  `create_form_with_ai`, `create_form_outline` and `build_form_from_outline` answer 403
  `key_form_scope` for such a key (a refused MCP call is recorded in the API audit log). The
  refusal also applies when `API_KEY_ROLES_ENABLED` has been switched off since the limit was
  set. The OpenAPI document and the SDK types describe the new answer, and the `bettercollected`
  command line tool tells the user to ask an admin for another key when `create` or `promote`
  is refused for this reason.
- The API keys page (AI, MCP tab) can now give a key a role (Editor, Reviewer, Viewer or Privacy
  officer, or the same as its creator) and limit it to a list of forms, and an Edit button changes a
  key's name, role and forms later (never its scopes). A new key starts on the lowest role that allows
  the scopes ticked. A combination the server would refuse (a role that cannot carry a scope, a list
  with "Delete forms" or a deletion-request scope) is explained on the page before anything is sent.
  Editing in a way that gives the key more reach (a higher role, every form in place of a list, more
  forms, a cleared role) shows a warning first and its button reads "Widen and save"; when somebody
  else changed the key meanwhile the dialog offers to reload it and try again. Each key in the list
  shows its role and "All forms" or the number of forms (the titles on demand), and a reminder counts
  the keys that still follow their creator's role. Every refusal the key routes can give has a message
  in English and Dutch. All of it shows only while the server has `API_KEY_ROLES_ENABLED` on (told with
  the workspace permissions as `apiKeyRolesEnabled`): with it off the page is as it was, asks for no
  extra data, and only a key that already stores a role or a list shows it, read only.
- The dashboard has an Activity page (`/dashboard/activity`) and, for each form, an Activity item
  after Versions: who changed what, newest first, one plain sentence per entry in English or
  Dutch, filtered by type, person, form and date range (kept in the address, so a view can be
  sent to a colleague), with "Show older entries" paging and the retention period stated. Owners,
  Admins and Privacy officers (`audit.read`) see it, only while `AUDIT_LOG_UI_ENABLED` is on; a
  Privacy officer sees no response links and no session ids. See `docs/audit-log.md`.
- The Activity page has an Export menu: the entries of the filters on screen as a CSV or JSON file,
  with the same filters and permission as the list (Owner, Admin, Privacy officer), also for a form's
  own activity (`GET /workspaces/{id}/audit-log/export` and `.../forms/{form_id}/audit-log/export`).
  A Privacy officer's file has no session or response ids, exactly like their screen. Exporting is
  itself recorded in the log before the file starts (nothing is sent if that cannot be recorded),
  at most 100,000 entries and five exports per person every ten minutes. Only requests made with
  `fetch` are served (a followed link, an image or a frame answers 403 `export_needs_fetch`), and
  like the list it answers 422 `audit_log_off` while `AUDIT_LOG_UI_ENABLED` is off.
- The workspace audit log can be read: `GET /workspaces/{id}/audit-log` and
  `GET /workspaces/{id}/forms/{form_id}/audit-log`, behind `AUDIT_LOG_UI_ENABLED` (off by default,
  422 `audit_log_off` while off; events are recorded either way). Owners, Admins and Privacy
  officers (`audit.read`) read entries newest first in pages of 20 (at most 100), filtered by kind,
  person, form and date range. An entry holds codes and ids only: a Privacy officer sees who did
  what to which form and when, with no response link and no session id, and a member who has left
  shows without a name. Adds migration 0038 (indexes behind the filters) and
  `auditLogUiEnabled` in the workspace permissions. See `docs/audit-log.md`.
- The workspace audit log now records who invited, removed or changed the role of a member, who
  revoked an invitation (and when one was accepted), who published or deleted a form, who deleted a
  response, and each export, bulk read or response PDF (a pointer to the export's own record).
  Entries hold ids and enum values only: no names, addresses or answers. Inviting, revoking,
  removing, changing a role and deleting a form or a response are written before the change and
  refused (503 `audit_unavailable`) when the entry cannot be stored; the others are best effort.
- Owners choose how long the workspace's activity log keeps its entries: 6, 12, 24 or 60 months
  (12 by default, never less than 6). The Activity page states the workspace's period and lets an
  owner change it; the change is itself recorded in the log, and a shorter period applies at the
  next daily clean-up. The clean-up job is now called `audit_log_purge` (it was `sso_audit_purge`;
  a job still queued under the old name runs as before) and applies each workspace's own period.
- The workspace audit log now records changes to workspace security settings and to a form's
  integrations. Settings: single sign-on connections (created, enabled, disabled, deleted), the
  require-single-sign-on switch and the default role it gives, verified email domains (claimed,
  verified, removed), directory sync (the token created, replaced or revoked, and a group mapped to
  a role), the AI consent and the custom domain. Integrations: an email action (created, changed,
  switched on or off, deleted) and a case-system service or a form's registration to one (created,
  changed, switched on or off, deleted). Entries hold ids, enum values and the names of the parts
  that changed, never an address, a URL, a hostname, a template, a name, a token or a secret.
  Changes that open access, send answers somewhere new or remove configuration are written before
  the change and refused (503 `audit_unavailable`, nothing changed) when the entry cannot be
  stored; closing a way in and the inert ones are best effort.
- The form builder opens on a chosen tab of its side panel from the address: `/edit?tab=form` shows the
  Form tab (purpose, retention, privacy link); `page` and `design` work the same. Anything else leaves the
  panel as it was.
- `python -m backend.migrate_builtins` (`preflight`, `apply`, `verify`, `rollback`) moves a form's
  built-in actions onto the backend's own features: "send a webhook", Slack and Discord become webhooks,
  "send me a copy" and the respondent's copy become email actions, and the Google Sheets action is run
  by the backend. Nothing is sent and no switch is turned on; what cannot move (an address that is not
  public https, a recipient who is not a member, a full limit, a switch that is off) is reported and
  left as it is. The old action is switched off in the same step, and `rollback` gives it back. The
  moved webhooks and email actions appear in the Webhooks and Email actions panels.
- The command line tool (`bettercollected`, Python SDK) has two new commands.
  `create` makes a new draft form from a file. `promote` copies a form from one workspace
  or instance to another as a draft, for example staging to production: it shows what is
  adjusted and what never moves (responses, webhooks and other automations, sharing, the
  form's link, publish state, the logo file) and a diff against the target form, supports
  `--dry-run`, and never publishes. An existing target form keeps its own retention,
  purpose and privacy link unless `--copy-privacy` is given. API keys are read from the
  environment or a private config file, never from the command line, and are never
  printed. The new page `docs/environments.md` explains it.
- Email actions can name every question of the form (`allQuestions` in the API response), the way the
  built-in "send me a copy" mail did: new questions are in the next mail without editing the action,
  and files are left out. Such an action also says how it came to be (a built-in action that moved
  into email actions in 4.4). A creator cannot turn it on, and picking questions ends it. Default
  words (English and Dutch) for these actions: "You have got a new response in {{form_title}}" and the
  answers with a link to the responses.
- Teams and grants on a form, as API routes (behind `FORM_ACCESS_ENABLED`, off by default; every
  route but the read of a form's access answers 422 `form_access_off` while it is off): teams of workspace members (`/workspaces/{id}/member-groups`, owners
  and admins), the people and teams a form is shared with (`PUT/DELETE .../forms/{id}/grants`)
  and a form's access mode (`PUT .../forms/{id}/access/mode`). A role given on a form is never
  above the giver's own, only an owner or admin allows exporting responses, nobody changes their
  own access, a privacy officer is never given one, and on a restricted form only an owner, an
  admin or the form's creator decide who may open it. Every such change is written to the
  workspace's audit log first (ids only) and is refused when it cannot be recorded. Deleting a
  form, a team, a member or an account removes the grants and team memberships that named it.
  `GET /workspaces/{id}/permissions` also reports `formAccessEnabled`.
  Until the feature is released the switch is read from the environment only (the admin portal's settings
  do not offer it).
- Groundwork for access on a single form: three new tables (teams of members, their members and
  grants on a form), the permission decision that combines a member's workspace role with their
  grants and a form's access mode (restricted to chosen people and teams, or open to every role),
  and the form's access mode as a stored setting that no create, import, replace or settings
  patch can set. It is behind `FORM_ACCESS_ENABLED`, which is off by default: while it is off
  nothing about a form is decided differently and no query is added.
- Form-level access is now enforced wherever a form or its answers are read, behind
  `FORM_ACCESS_ENABLED` (off by default; while it is off nothing is decided differently and no
  query is added). With it on, a member a restricted form is closed to gets the same "not found"
  as for a form that does not exist, and the form is left out of the dashboard list, the search,
  the workspace counts, the all-submissions and responders views, the analytics of its page
  and the form lists of the MCP server and the public API, narrowed before anything is counted or
  paged. Owners and admins always see every form; a member with a grant sees what the grant gives.
  A form restricted against a member is still offered in the public list as to any respondent when
  it is open to respondents, and a member still reads their own submission of it. Email "team
  recipients" and "send me a copy" never send the answers of a form to a member who may not read
  them.
- Form-level access is now enforced wherever a form is changed, behind `FORM_ACCESS_ENABLED` (off by
  default; while it is off nothing is decided differently and no query is added). With it on, editing,
  publishing, deleting and duplicating a form, its settings and responder groups, its automations
  (actions, webhooks, email actions, registration), the AI chat, review and insights, the operations
  API, version restore, the Open Formulieren export and creating a template from a form all decide on
  that form: a member a restricted form is closed to gets the same "not found" as for a form that does
  not exist (a permission their role lacks stays the usual "forbidden"). A grant gives what its role
  gives and never deletes the form; owners and admins always pass. A copy of a restricted form is
  restricted too. The delivery logs of a restricted form are for whoever may edit it (the audit log
  permission alone no longer opens them), and the workspace figure for deletion requests counts the
  forms a Privacy officer may handle.
- Form-level access now covers workspace API keys, in the public API and in the MCP server, behind
  `FORM_ACCESS_ENABLED` (off by default; while it is off nothing is decided differently and no
  query is added). A key acts as the person who made it: the key of an owner or an admin reaches
  every form, restricted ones included, and the key of a member a restricted form is closed to
  (an editor since demoted, say) gets the same "not found" as for a form that does not exist, on
  every form route (read, replace, publish, delete, operations, responses, deletion requests, and
  creating or changing a response through the submissions API) and in every MCP tool that names a
  form or a response. What a grant gives that member, the key gives; a form the key can open
  but not use for a call is the usual 403. Respondent-side submissions through the submissions API
  are unchanged: restricting a form is about the team, not the respondent.
- Directory groups can feed a team (behind `FORM_ACCESS_ENABLED`, off by default; with the switch
  off the two new routes answer 422 `form_access_off`): the owner links a directory (SCIM) group
  to a team under Workspace, Members, Teams, "Linked directory groups", or with
  `PUT/DELETE /workspaces/{id}/scim/groups/{group_id}/team`. One group is in one team, a team may
  take several groups, and no one below the owner can change a link. The people in a linked group
  are in the team while the directory says so, read when a request is decided and never copied:
  deactivating or deleting someone in the directory, or taking them out of the group, ends the
  access their team gave them on the next request, with no sync step in between. A person in
  a team through a group is removed in the directory, not on the team page. Linking and
  unlinking are written to the audit log (ids only), also when the directory deletes a linked
  group.
  Adds migration 0039 (a table for the links and an index on directory users' accounts).
- The screens for form-level access, shown only while the server has `FORM_ACCESS_ENABLED` on (off
  by default; with it off nothing changes on screen and the webapp asks for nothing extra). A
  form's Settings, Access page gets a card "Who on your team can open this form", kept apart from
  the respondent visibility below it: choose everyone in the workspace by their role or only
  selected people and teams (with a confirmation either way), add people and teams with a role and
  the export flag, change or remove them, and read the server's refusals as plain sentences. The
  Members page gets a Teams tab (create, rename and delete teams, add and remove active members,
  with the limits shown) and a "What can they open?" view in a member's menu. A restricted form
  shows a "Restricted" chip in the form bar. The screens are in English and Dutch.
- Form-level access (behind `FORM_ACCESS_ENABLED`, off by default; with it off no payload and no
  query changes): the dashboard's forms list, search and a form's own read carry an `access`
  block with the reader's own view (`restricted`, `canManage`, `permissions`), read once for the
  whole page. `GET /workspaces/{id}/members/{user}/access` names the form (`formId`, `formTitle`)
  of each grant, only for forms the caller may open. Whoever may change a form's circle but cannot
  list the members (an Editor who created it) gets a name-only picker, `GET
  .../forms/{id}/access/candidates` (people and teams with their size; no addresses, nothing
  audited). A team grant reports the team's `memberCount`, a grant its giver's name (`grantedBy`),
  and `GET .../forms/{id}/access/impact?mode=restricted` counts, as a dry run, the members who
  would lose access if the form were restricted.
- Form-level access screens now use the new server fields (only while `FORM_ACCESS_ENABLED` is on;
  with it off nothing changes and nothing extra is requested). In a form's Access settings,
  someone who may share the form but cannot list the members, such as the Editor who created it,
  can add people and teams from the server's name-only picker; each team grant shows the team's
  size, says "Team has no members" when it is empty, and shows who added it and when; and the
  confirmation for restricting a form says, and announces to screen readers, how many people will
  lose access. "What can they open?" names the form of each grant, or "A form you can't open".
  English and Dutch.
- A form's structure can be copied to another workspace as a draft, behind `FORM_PROMOTION_ENABLED` (off by
  default, environment only; the routes answer 422 `form_promotion_disabled` while off). `POST
  /workspaces/{id}/forms/{form_id}/promotion/preview` shows the diff, what is adjusted and what is not copied
  (counts only), and `.../promotion/apply` writes a new draft or the draft of an existing form, with the
  source's and target's ETags (412 when either changed) and an `Idempotency-Key`. Both sides are checked for the
  same person (`form.read` on the source, `form.create` or `form.edit` in the target, a target workspace you are
  not in answers 404); a restricted form is copied only by an Owner, an Admin or its creator and stays
  restricted (onto an existing form only when that form is restricted too: 409 `target_not_restricted`). An existing target keeps its retention, purpose and privacy link unless you tick to copy them.
  Option lists are matched by name, answer-fed options are dropped, answers, webhooks, email actions, connected
  actions and case system hand-overs never move. `GET .../promotion/targets` lists the forms to update and
  `GET .../spec-file` downloads the form's document. Both sides are recorded in the Activity log
  (`form_copied_out`, `form_promoted`) before anything is written. Adds `formPromotionEnabled` to the workspace
  permissions. See `docs/environments.md`.
- Copy a form to another workspace from the dashboard, while `FORM_PROMOTION_ENABLED` is on (off by default).
  The form's ⋮ menu has **Copy to another workspace…**, a three-step dialog: pick a workspace where you can
  create forms and a new or an existing form, review what will change (the same sentences as the Versions
  compare page), what is not copied, what was adjusted and whether the copy is restricted, then open the
  draft. For an existing form you can tick to also copy its data protection settings; a shorter retention
  needs a second confirmation. Every refusal has a clear message in English and Dutch (a restricted copy
  onto an open form says "Restrict the target form first" and links to that form's Access page). **Settings →
  Advanced** has a **Form file** card to download the form's file and a "Copied from …" line for editors.
  Nothing shows while the setting is off.
- The backend can run the Google Sheets action itself, in its jobs worker on a new `integrations` queue,
  instead of the actions executor: the same header row, answer row and group tabs, the same permanent
  and retried failures (a missing sheet or withdrawn access ends the run, a Google error is retried after
  5 and 25 seconds), visible in the action log, with the access token refreshed and stored by the
  backend. Nothing runs there until a built-in action is moved (`migrate_builtins`); the worker serves
  `integrations` by default, so a `JOBS_QUEUES` you set must name it (`default,webhooks,emails,exports,imports,integrations`).
- Groundwork for an authenticator app (TOTP) as a second factor for staff: two new tables for the
  factor and its recovery codes, `/auth/mfa/*` routes to set one up, check a code, make new
  recovery codes and turn it off, and the sealed secret. It is behind `TOTP_ENABLED`, which is
  off by default: while it is off the routes answer 422, nobody is asked for a second factor and
  nothing else changes.
- A workspace can require an authenticator app for its members (owners only, behind `TOTP_ENABLED`,
  off by default). A member whose session has not presented a second factor gets "second factor
  required" on the workspace's pages and is sent to set one up or enter the code, in the same
  session: nobody is signed out. API keys and single sign-on sessions of the workspace are not
  asked. The rule also applies to a disabled workspace, where owners can still read and export responses. An owner sees how many members have set one up, and can remove a member's authenticator
  app (for people whose address is on one of the workspace's verified domains, or who belong to no
  other workspace, and never a platform administrator's); the platform administrator can remove anyone's. Whoever resets first enters their own second-factor code in that session. Both end that person's sessions
  and tell them by email, in English or Dutch (in the language they last used). The email also tells an account when an app is
  added or turned off, when a recovery code is used and when the step is locked; each further lock
  before a correct code lasts longer (15 minutes, 1 hour, 6 hours, 24 hours).
- Signing in with an authenticator app: an account that has set one up (behind `TOTP_ENABLED`, off by
  default) is asked for a code, or a recovery code, after its email code or Google sign-in, before a
  session is created. The session records it and its tokens carry it. Single sign-on sessions and
  respondent sessions are not asked. While the setting is off, sign-in is exactly as before.
- Authenticator app in the dashboard (behind `TOTP_ENABLED`, off by default): a Security card in
  Account settings to set one up (QR code drawn in the browser, or a typed key), keep the ten
  recovery codes, make new ones and turn it off (each with a fresh code); a code step on the
  sign-in page after the email code or Google, with a recovery code as the fallback and a clear
  message when the step is locked or the sign-in has expired; for owners, a Security tab next to Domains
  to require one for all members (with who has none yet), a column in the
  member list and a "Reset second factor" action; and a page that asks a signed-in member for
  the code (or sets one up) when a workspace requires it, without signing anyone out. English
  and Dutch. While the setting is off none of this appears and sign-in is unchanged.
- Webhooks have a `format`, shown in the webhooks list. Besides the signed `envelope` there are
  `legacy_list` (the bare list of questions and answers the built-in "send a webhook" action posted,
  now also signed), `slack` and `discord` (the messages the built-in Slack and Discord actions
  posted). They exist for built-in actions that move into webhooks in 4.4 and send every question:
  a creator cannot choose them, and can only move a `legacy_list` webhook to the `envelope` format.
  A Slack or Discord webhook only goes to that service's own webhook address.
- The Webhooks settings of a form show a "Legacy format" badge on a webhook that came from a built-in
  action, a "Slack message" or "Discord message" badge on the chat ones, and say that they send every
  question. A legacy format webhook has a "Switch to signed format" button, with a confirmation that
  explains the receiver must read the new format and verify the signature first. In English and Dutch.

### Changed

- The MCP server now rate limits API keys like the public API does: 120 tool calls a minute per
  key and 600 a minute for all of a workspace's keys together (`API_PUBLIC_API_REQUESTS_PER_WINDOW`,
  `API_PUBLIC_API_WORKSPACE_REQUESTS_PER_WINDOW`, `API_PUBLIC_API_WINDOW_SECONDS`; 0 turns a limit off),
  in budgets of their own so a burst on one surface never uses up the other's. A call over the
  limit is refused with the number of seconds to wait. Before this, a key could call MCP tools
  as fast as the database allowed, for example to page through a workspace's answers. An agent
  that made more than 120 tool calls a minute with one key now has to slow down or have the
  ceiling raised.
- A published form now opens on its Responses, for whoever may read them; a draft, or a person who may not
  read responses, opens on Pages. An imported form has no page previews: its Pages view now says so
  instead of showing an empty page.
- A form's pages no longer show the workspace navbar. One slim bar stays at the top with Back to forms (a
  real link, so it also opens in a new tab), the form's title and status, Preview, Edit and Share (Publish
  for a draft) and the form's menu. The menu now also holds Open form, the form's version and, for an
  imported form, where it came from. The breadcrumb, the line under the title and the footer line are gone
  (a form made here is no longer labelled "bettercollected form"), the first screen of every form page
  gains about 210 px, and a "Skip to content" link is the first stop on the page. The first section is
  now called Pages instead of Preview, so it no longer repeats the Preview button. Addresses and who sees
  which section are unchanged.
- A form's sections (Pages, Responses with Deletion requests under it, Analytics, Share, Versions and
  Settings) now sit in a side menu instead of a row of tabs, so there is no sideways scrolling to find one.
  The menu is 240 px wide and collapses to icons with a button at its foot; the choice is remembered, and
  it starts collapsed on screens narrower than 1280 px. On a phone a row under the bar names the current
  section and opens a sheet from the bottom with all of them. The "All responses / Deletion requests"
  switch on the Responses page is gone (it is in the menu). Addresses and who sees which section are
  unchanged.
- A form's Settings is now five pages, each with its own address: `/settings/access`, `/availability`,
  `/experience`, `/automations` and `/advanced`. They open from the form's side menu (Settings expands to
  them; on a phone they are in the section sheet), so the settings no longer need a menu or a select of
  their own. A page with nothing on it for that form is not listed (a form imported from elsewhere has no
  Availability or Automations), and opening one directly goes to Access. `/settings` goes to Access, the
  old `/visibility` address to Access and `/integrations` to Automations. When you move between pages,
  focus goes to the new page's heading. Every setting and who may change it is unchanged.
- A form's Settings page is regrouped by what you want to do: Access (who can see it and who must verify
  their identity), Availability (a status line such as "Open · closes 12 December 2026 at 18:00 · 37 of 100
  responses", then the open date, closing and the response limit), Respondent experience (while filling in,
  after sending, branding), the automations as before, and Advanced (the original form, a link to the
  privacy settings in the builder, delete). "Allow response editing" now always shows, switched off with a
  link to Access while "Require verified identity" is off, and the branding switch shows for every
  published form, also a closed one. "Pin form" moved out of Settings into a new actions menu at the top
  of the form page, which also shows a "Pinned" label.
- A form's Settings page now shows its automations (email, webhooks, case system and each integration such
  as Google Sheets) as compact cards: a name, one line about what it does, a status in words (On, Off,
  "2 not sent", Not set up, Reconnect needed) and the buttons Manage and Deliveries. Manage opens the
  existing settings and Deliveries opens the existing delivery log in a side sheet; the open sheet is kept
  in the address (`?panel=`), so Back closes it. Who sees which card is unchanged.
- The `authkeys.*` tasks that rotate `AUTH_AES_HEX_KEY` also cover the secrets of authenticator
  apps (second-factor setup): `reencrypt` moves them to the new key, `verify` and `drop_old`
  count them, and the task runner's data role gets read and write access to their `doc` and
  checksum only. Deploy this before turning `TOTP_ENABLED` on.
- With `FORM_ACCESS_ENABLED` off, the backend now logs one warning at startup when restricted
  forms, form grants or teams are stored: those forms are open to every member's workspace role
  while the switch is off, as before, and the operator is now told how many (counts only, no
  names or ids). The check is one read bounded by a two-second statement timeout; with the
  switch on it runs no query, and a failure of the check never stops the start.

### Removed

- The key-only route `PATCH /temporal/forms/{form}/actions/{action}/secrets`, which actions executors
  older than 4.3 used to write a refreshed Google credential back with their own copy of the encryption
  key, is removed (it answers 404). **Run an actions executor of version 4.3 or later before upgrading
  the backend to 4.4**: on the Postgres queue the 4.3 executor writes back on the run-scoped route and
  holds no key. An executor that cannot write back still works: it refreshes the Google access token at
  every run (the Temporal entry point never wrote it back, in any version). Nothing changes for an
  executor that is already 4.3.

### Fixed

- Editing an API key's role or list of forms no longer holds up the requests made with that key.
  The edit is now worked out before the key's row is locked, and the lock covers only a check
  that the key is unchanged, its audit entries and the write (an edit that finds the key changed
  meanwhile is worked out again, and answers 409 `key_changed` if that keeps happening). The
  last-used update that every request with a key makes now skips a key that is being edited or
  revoked instead of waiting for it, so under load those requests no longer wait for the
  database's lock timeout and fail.
- Removing a member from a workspace no longer deletes the forms they created or imported, with
  their responses: the forms stay with the workspace and are handed to its billing owner (so
  deleting that person's account later does not take them either, and inviting them again does
  not give them back what they created). The confirmation text (English and Dutch) says so.
- The page cards on a form's Pages view are sized from the space they are in, so with the side menu open the
  second column no longer spills past the window and makes the page scroll sideways.
- On a form's Settings page the Google Sheets automation card now describes itself in the dashboard's
  language (it showed English in Dutch), and the close button of an automation's side sheet no longer
  overlaps the end of its introduction.
- The "Open in the builder" link on a form's Advanced settings now has a name that starts with the words on
  it, so it can be reached by voice control.
- Copying a form to another workspace: a target form that was opened between the review and the write is
  refused (409 `target_not_restricted`) instead of receiving a restricted form's questions, and a
  copied-from mark arriving in imported settings is dropped (only a copy writes it). The Activity page now
  says "downloaded the file of …" for a form file download instead of "copied … to another workspace".
- The form menu (the three dots on a form card and at the top of a form) is now a real button and menu: it
  opens and moves with the keyboard and has a name for screen readers.
- The "x" that removes a scheduled closing date in a form's settings is a button with a name, so it works
  with the keyboard.
- A form's Settings page no longer scrolls sideways on a phone when a Google Sheets address is long.
- On the API keys page, a key limited to forms whose forms are all gone can be renamed again (the list
  only has to hold a form when the list itself is changed). A stored role the page does not know shows
  an "Unknown role" label in the list and a warning in the edit dialog, which asks for a role before
  anything else is saved. A refused edit says in words when the list holds forms the editor cannot open,
  and an audit log that is down ("the change could not be recorded") has a message in English and Dutch.
  Editing a key no longer asks for the single sign-on page's data again.
- The form editor no longer says a form "changed elsewhere" after your own edit. When the answer to an
  autosave got lost (a dropped connection or a gateway timeout) the editor sent the edit again, and the
  server, which had already stored it, took that for a change made in another tab. The editor now sends
  such a save again first, and the server answers a save that its draft already contains with the stored
  draft instead of a conflict. A save over a draft that really changed elsewhere is still refused.
- A form's Access page no longer says that only owners and admins can allow exporting next to an
  Editor: an Editor grant exports responses by its role. The note now appears only with the
  tick-box for a Reviewer or Viewer, in English and Dutch.
- With form-level access on, a form's access mode can no longer be undone by a save that read the
  form earlier (the AI chat's settings edits, the AI insights switch, the builder's settings), and a
  copy of a restricted form is stored restricted in one write, so it is never open, not even briefly
  or when the write fails. While the switch is off nothing changes.
- Copying a form to another workspace: the target's access mode is now checked inside the transaction of the
  write itself (under a share lock on its link), so a restricted form can never land in a target that was
  opened meanwhile; a copy that failed because the audit log was down (503) can be sent again with the same
  Idempotency-Key instead of replaying the failure; the dialog asks for the other workspaces' permissions a few at a time, however many
  workspaces there are, and makes its Idempotency-Key only from the browser's secure random source.
- Copying a form to another workspace: a copy whose write changed nothing (the draft already was that document)
  no longer marks the form as copied, the workspace picker stops asking once the dialog is closed and says it
  failed when every request failed instead of "no other workspace", and a check handed to the form write
  without the conditional write it runs in is refused instead of skipped.
- The workspace switcher now shows your actual role in each workspace (Owner, Admin, Editor, Reviewer,
  Viewer or Privacy officer, in English and Dutch). It labelled everyone who is not an owner
  "Collaborator". When a role is not known, no label is shown. `GET /workspaces/mine` now reports
  the caller's `role` per workspace.

### Security

- Revoking an API key, and every automatic revocation (a member removed, an account deleted, a
  directory deprovisioning), now also deletes the key's list of forms, in the same transaction. When a
  workspace is deleted, every API key of it is revoked, including those of its other members.
- Where a form was copied from (`promotedFrom`: workspace and form ids, who copied it) is staff information:
  it is removed from every form a respondent or the public receives, on every read, whatever the switch says.
- API keys can no longer tell a closed form from a missing one. With form-level access on, the public API
  answered a form closed to the key's creator with the 404 of an unknown form, but a missing form
  only after the request's input had been checked, so a bad query or body (`page=0`, an invalid
  JSON body) gave a different answer for the two, and a bad submission body spent the form's
  submission budget for a missing form only. A missing form now answers exactly as a closed one,
  before any input is read and before a budget is spent. A response of the public API is also
  decided on its form before it is decrypted, so nothing is decrypted for a response outside the
  key's reach.
- Saving a restricted form as a template is limited to Owners, Admins and the form's creator. A
  template has no access mode and is visible to every member of the workspace, so with form-level
  access on, a workspace Editor or a member with an Editor grant on a restricted form could copy
  its structure (never its answers) into the shared template library. They now get a 403
  `template_from_restricted_form`; a Private form with no access mode chosen counts as restricted.
  Open forms, and instances with form-level access off, behave as before.
- A workspace API key no longer outlives the person who made it. Removing a member left the keys they
  had created in place: they answered 403 while the person was away, but invited again (or provisioned
  again by the directory) the same person got every old key back under whatever role they then held.
  Removing a member, deleting an account and the directory deprovisioning a user now revoke the keys
  that person created in that workspace (in every workspace for an account deletion). The revocation
  is part of the member removal's own transaction, so a removal never leaves a live key, and each
  revoked key gets an `api_key_revoked` entry in the workspace's audit log first (key id, reason, the
  person; never a name, prefix or token). The key rows stay, revoked, so the audit and "last used"
  remain. Other members' keys are untouched, and keys revoked this way are not restored by inviting
  the person again.
- Access-token checks now require an access token, in the Google Forms
  integration service and in the auth service; the form-import routes check
  the signed-in user first.

## [4.3.0] - 2026-11-02

4.3.0 adds signature, address and layout to the form builder, options from a workspace list or another form, exports as Excel, JSON and a PDF of one response, embedding forms in other sites, a submissions API, CSV import of responses, form versions with staff edits and a history of every edit, and reusable sections. It also confines the actions executor and closes framing and denial-of-service gaps.

**Upgrading from 4.2.x:** no new required secret. The changes that need your attention:

- **New settings, all off by default:** `SIGNATURE_QUESTION_ENABLED`, `ADDRESS_QUESTION_ENABLED` and `ADDRESS_LOOKUP_ENABLED` (the lookup calls `api.pdok.nl` from the backend), `LAYOUT_CONTAINERS_ENABLED`, `OPTION_SOURCES_ENABLED`, `FORM_EMBED_ENABLED`, `SUBMISSIONS_API_ENABLED`, `FORM_REVISIONS_UI_ENABLED`, `RESPONSE_REVISIONS_ENABLED`, `CSV_IMPORT_ENABLED` and `REUSABLE_SECTIONS_ENABLED`, on the backend. Two of them are also read elsewhere: `FORM_EMBED_ENABLED` must also be set on the **webapp** service, and `CSV_IMPORT_ENABLED` on the **jobs worker**.
- **Job queues:** the jobs worker now serves `default,webhooks,emails,exports,imports`. If you set `JOBS_QUEUES` yourself, include all five.
- **Database migrations** `0030` to `0034` run with the backend's usual migrate step (`./deploy.sh`, or `DB_AUTO_MIGRATE=true`).
- **Admin service, on a stack that does not run `./deploy.sh`:** 4.3 adds the admin schema's migration `0020`, and the admin service never migrates itself. It refuses to start until its schema is at the head. Before you move the admin service to 4.3, run, in this order (`deploy.sh` does both on every deploy):
  1. `postgres/ensure-admin-roles.sh` as the database superuser, inside the Postgres container (`docker exec -i <postgres container> bash -s < postgres/ensure-admin-roles.sh`). It also grants the admin portal's key rotation tasks access to the newly sealed values.
  2. The admin migration as the admin migration role, from a 4.3 backend container: `alembic -c /api/backend/backend/admin/alembic.ini upgrade head`, with `DATABASE_URL` set to `postgresql+asyncpg://bc_admin_mig:<password>@<host>:5432/<database>`. Pass the password through the environment, not the command line.
- **Actions executor:** it now runs custom action code in a confined child, applies one set of egress rules to every outgoing call, and runs as a non-root user (see Changed and Security). An executor on the Postgres jobs queue no longer needs `AES_HEX_KEY` once the backend is 4.3; an executor on Temporal (`JOBS_BACKEND=temporal`) still needs it, so leave `ACTION_EXECUTOR_KEY_ALLOWED` and `ACTION_SECRETS_SEALED_ALLOWED` at their defaults there.
- **`AUTH_JWT_SECRET` and `AUTH_AES_HEX_KEY`** may now hold a key ring, `<current>[,<previous>]`, so a single key must not contain a comma.
- **Framing:** every page except a published form's page now refuses to be framed by other sites; published form pages are unchanged until embedding is turned on.

### Added

- An address question: street, house number, an optional addition, postcode, city and country
  (the Netherlands by default, other countries when the creator allows them). The server checks
  every answer (Dutch postcodes as `1234 AB`, Dutch house numbers, the allowed countries), the
  public API, the MCP server and both SDKs carry it, logic conditions compare its postcode, the
  CSV export writes it as one line, and the AI never reads it. It is behind
  `ADDRESS_QUESTION_ENABLED`, which is off by default.
- Street and city can be filled in from a Dutch postcode and house number through the server
  (the respondent's browser and address are not shared with the address service, the house
  number addition is never sent, nothing that was asked is stored or logged, and the respondent
  can always type the address). It is behind a second setting, `ADDRESS_LOOKUP_ENABLED`, which is
  off by default, with rate limits per client and form (`API_ADDRESS_LOOKUP_*`). See
  `docs/address-question.md`.
- Webhooks, registrations and email actions can send an address answer: an object of its six
  parts (`street`, `house_number`, `house_number_addition`, `postcode`, `city`, `country`), as
  the public API answers it; an email action writes it as one line, and a condition on it
  compares the postcode.
- The form builder and the respondent page support the address question: respondents pick a
  country and fill in the parts, and for a Dutch address the street and city are filled in from
  the postcode and house number when the server's lookup is on (always editable, never over what
  the respondent typed, announced politely to screen readers). Staff see the address with the
  response, and the privacy panel says what the lookup sends. Offered only while the server
  setting `ADDRESS_QUESTION_ENABLED` is on.
- The admin portal can rotate the auth keys without losing data: the tasks `authkeys.add_key`,
  `authkeys.promote`, `authkeys.reencrypt`, `authkeys.verify` and `authkeys.drop_old` (each
  mutating step after a dry run) replace `AUTH_JWT_SECRET` or `AUTH_AES_HEX_KEY`, move every
  stored secret to the new encryption key and drop the old key only when nothing still needs it,
  with counts and ids only in results, events and the audit trail. Signing the session tokens
  with a new secret signs nobody out until the old secret is dropped, and the dry run counts
  who that would affect. The new host command `settings-grant-runner` lets the task runner read
  keys stored before this release. See `docs/auth-key-rotation.md`.
- Responses can be imported from a CSV file (`CSV_IMPORT_ENABLED`, off by default; Owner and Admin, new permission
  `response.import`). A file exported from the same form imports as it is. The columns are matched to the questions, a
  dry run checks every row with the respondent rules and stores nothing, and the import is all or nothing. Imported
  responses are anonymous, are marked as imported, trigger no mails, webhooks or other actions, and the whole import
  can be undone for 14 days. The uploaded file is kept encrypted only until the import has run (an hour at most) and
  the audit entry never holds a value. See `docs/response-import.md`.
- The responses screen has an **Import responses** button (when `CSV_IMPORT_ENABLED` is on and you may import, in English
  and Dutch): choose a CSV file, match its columns to the questions, check every row without storing anything, confirm
  and import with progress, and undo the import for 14 days. Imported responses show an "Imported" badge in the list
  and on the response.
- The staff dashboard now follows the browser's language: Dutch for any Dutch browser
  language, English otherwise. The account menu has an "English / Nederlands" switch;
  the choice is remembered in the browser and `<html lang>` follows. Respondent forms and
  portal pages keep their own language logic and stay as they are.
- The run's context route (`POST /temporal/.../runs/{r}/context`) takes an optional `{"secrets": "plain"}`
  request: the action's, the workspace's and the form's secrets for that action then come back already opened, so
  the actions executor needs no encryption key. A new run-scoped route
  (`PATCH /temporal/.../runs/{r}/secrets`: the run's token and job, as the context route) takes a refreshed Google
  credential back in plain (only the `Credentials` secret) and seals it with the backend's key. Each hand-out of
  opened secrets is logged with the run's ids and a count. Nothing changes for an executor that asks for neither.
- Exports in more formats: `POST .../exports` takes a `format`, `csv` (as before), `xlsx` or `json`. The
  other formats take the same columns, filters, limits, permission and audit as a CSV export, large
  exports are still prepared in the background, and nothing is held in memory or written to disk while
  the file is made. In the Excel file, text is never a formula (a cell that starts with `=`, `+`, `-` or
  `@` stays as written and is flagged as text), the submission time and date answers are real dates,
  and a repeating group exported as a table is a sheet of its own. The JSON follows the REST API's
  response shape and says what each question is.
- The PDF of one response: `GET /workspaces/{id}/submissions/{response_id}/pdf` draws the form's title,
  when it was submitted (in the viewer's time zone), and every question with its answer, in English or
  Dutch, with page numbers and a tagged structure, for people who may read the response. It is made
  when asked and never stored, rate limited and recorded in the export audit (who and which response,
  never its content). Internal fields are not printed, files are listed by name, and a drawn signature
  is listed rather than drawn.
- The Export control on a form's responses page offers a file format, CSV, Excel or JSON, and the
  response page has a "Download PDF" button (English and Dutch) next to Print. The analytics event of
  the export button is now `Export Button` (with the format as a property), no longer
  `Export CSV Button`.
- Forms can be embedded in other websites. A workspace lists the sites that may show its
  forms in a frame (`https://` sites, or `https://*.` plus a domain of its own; none by
  default), and the form pages are served with that list as their `frame-ancestors`, on a
  custom domain as well. The share dialog gets an Embed tab with the code to paste: a small
  script (`/embed.js`, no dependencies) that shows the form in an accessible frame, keeps the
  frame as tall as the form's page needs and tells the host page only that the form loaded,
  how tall it needs to be and that it was submitted, never an answer or a page number.
  Signing in opens in a new tab. It is behind `FORM_EMBED_ENABLED`, which is off by default;
  while it is off the pages are served as before. See `docs/embed.md`.
- Layout containers: a form creator can group the questions of a page into a panel (a titled group
  that opens and closes, open or closed when the page opens), a field set (a bordered group with a
  legend) or tabs (one group of questions shown at a time). It is layout only: answers, logic,
  field rules, calculations, piping and the exports see the questions as before, and a container
  can be shown or hidden by an earlier answer (the questions in a hidden container are not
  required, and what they hold stays stored). The form spec has a `containers` key on a page
  (documented in `docs/spec/README.md`), the operation `set_page_containers` edits them, and the
  MCP server and the AI assistant know it. It is behind `LAYOUT_CONTAINERS_ENABLED`, which is off
  by default; containers a form already has keep working either way.
- The form builder and the respondent page support layout containers: the Insert menu adds a
  panel, tabs or a field set, a frame on the canvas holds its questions (title, closed by default,
  tabs, add a question, ungroup), a question's inspector can put it in a container, the
  inspector of a container sets when it is shown, and the outline and flow view show them.
  Respondents get a disclosure for a panel, the tabs pattern with arrow keys, Home and End, and a
  field set with a legend; a closed panel or another tab that holds the first problem opens (and
  says so), the review page and the response views list the questions in order under the
  container's title. Offered only while the server setting `LAYOUT_CONTAINERS_ENABLED` is on.
- A dropdown or multiple choice question can take its options from a workspace list (reference data
  with an optional group per item, CSV import and export, managed by whoever can edit forms) or from the
  answers given to a question of another form of the same workspace. Everything is read on the server;
  a respondent receives only the labels, searchable and paged. A dependent list follows an earlier
  question's answer through the items' groups. Another form's answers are used only from a question whose
  creator turned on "answers may be shown as choices in other forms" (off by default; respondents
  are told next to the question), and only answers given while that was on; the saver also needs
  permission to read that form's responses. Answers from respondents with a deletion request,
  anonymous submissions and expired responses are never offered, and a choice made from an answer shows
  "[removed]" once that answer is erased. The server checks every chosen option when a
  response is submitted or a choice is changed, stores a label snapshot beside it that exports,
  webhooks, email actions and the Google Sheets action show, and refuses an option that is no longer
  offered. It is behind `OPTION_SOURCES_ENABLED`, which is off by default. See
  `docs/option-sources.md`.
- The webapp supports options from a data source: workspace lists get their own dashboard page (add,
  edit, group, import and export CSV), the question settings choose a list or another form's answers
  (with the dependent-list parent and the opt-in on the source question), and respondents get a
  searchable, paged choice control that clears a dependent answer when its parent on the same page
  changes. English and Dutch. Shown only while the server setting `OPTION_SOURCES_ENABLED` is on.
- Reusable sections, the library: a workspace keeps groups of questions saved once and copies them into
  forms. A copy gets new ids and its show/hide rules, choice logic, field rules, calculations, answer pipes
  and repeating groups point at the copy's own questions, and what pointed outside the group is left out
  when it is saved, with a note. A copy is never a live link, so a published form never changes by itself;
  a question remembers which section it came from, so a copy can be compared with the newest version and
  updated while the form's question ids stay for questions that stay the same. The edit operation
  `insert_library_section` lets the AI assistant, MCP and the API insert a section, and the builder's new
  `splice_fields` operation inserts and replaces complete questions. Library sections never leave their
  workspace. Needs the server setting `REUSABLE_SECTIONS_ENABLED` (off by default).
- The webapp supports reusable sections: "Save as reusable section" for a question or a panel, field set or
  tabs, a Sections group in the Insert menu, "Update from library" with a diff of what was added, changed
  or removed, "Save this copy to the library" as a new version, and a library page (search, preview,
  rename, delete). English and Dutch. Shown only while the server setting `REUSABLE_SECTIONS_ENABLED` is on.
- Versions page for a form (behind `FORM_REVISIONS_UI_ENABLED`, off by default): staff list the published versions
  with who published each and when, read one read-only, compare two in plain language (English and Dutch) and
  restore one into the draft. Restoring never changes or deletes a version; publishing the draft makes a new one.
  A response page names the version the response was given in and links to it.
  A restore holds the old version to the checks of a save (first-party images, http(s) links), so a version
  published before a check existed cannot bring a refused value back.
- Staff edit of answers with a history (behind `RESPONSE_REVISIONS_ENABLED`, off by default): a new permission,
  `response.edit` (Owner, Admin and Editor), lets staff change a response's answers, checked like a respondent's own
  edit (not for signatures or files, nor with a deletion request pending). Every edit, by staff or by the respondent,
  is kept in the response's history: who, when, which questions, and the previous values sealed with the response
  keyset. The history is deleted with the response. Adds a database table (revision 0032).
  The history is part of the response keyset rotation (`response-revisions`), and a respondent's own edit is never
  refused for the history's limit of 200 staff edits per response.
- The server accepts a signature question (form spec, builder save, API, MCP, CSV): the
  respondent signs by drawing or by typing a name. A drawn signature is stored as a private
  file that the isolated document sandbox re-encodes; a typed one is stored in the encrypted
  answer. It records a name and does not check who signed. Behind a new server setting,
  `SIGNATURE_QUESTION_ENABLED` (off by default).
- The form builder and the respondent page support the signature question: respondents draw
  their signature or type their name (both work with mouse, finger, pen, keyboard and screen
  reader), and staff see it with the response. Offered only while the server setting
  `SIGNATURE_QUESTION_ENABLED` is on.
- Submit responses through the public API (`POST /forms/{formId}/submissions`, and `PATCH` to change
  one a key made itself), with a new API key scope `submissions:write` that no other scope implies.
  A submission goes through the same checks, storage and follow-up as a respondent's (published
  version only, open and close dates, response limit, validation, retention, encryption, actions,
  webhooks and email actions). A key is not a respondent: no identity or receipt is stored, forms that
  ask for a verified respondent refuse it, the caller asserts the respondent's consent, and the
  response records that the key made it (staff see it, respondents never do). Files and signatures
  are not accepted yet. The Python and TypeScript SDKs and the command line have `submit` and
  `update-submission`. A webhook body has a new `source` member (`"api"`) for such a response. A key's
  update is refused once the form is closed, not open yet, needs a verified respondent or is private.
  It is behind `SUBMISSIONS_API_ENABLED`, which is off by default (the endpoints answer 404 and the
  scope can't be granted).
- The API key dialog offers the "Submit responses" scope (when the server has the feature on) and can
  limit such a key to chosen forms; a response made through the API shows its source to staff on the
  response page. English and Dutch.
- Webhooks, email actions and registrations can now send the answers to time, day, currency, date
  range and tags questions. They went out as nothing before (the questions were greyed out as
  "cannot be sent yet"). Each is sent in the shape the public API answers it in: `"HH:MM"`, a date,
  `{"code": "EUR", "amount": "12.50"}` (the amount stays a decimal string), `{"start": …, "end": …}`
  and a list of strings. A test event carries made-up values of the same shapes.

### Changed

- `AUTH_JWT_SECRET` and `AUTH_AES_HEX_KEY` can now hold a key ring, `<current>[,<previous>]`: the
  first key signs and encrypts, every key verifies and decrypts (session tokens, stored secrets,
  OAuth and single sign-on state, sign-in codes, saved-draft links, list cursors and download
  links). A single key works exactly as before. This is what lets the keys be rotated without
  losing data or signing everyone out; the Temporal worker and the actions executor accept the
  same ring in `AES_HEX_KEY`.
- A secret the actions executor writes back (a refreshed Google Sheets credential) is opened
  with the backend's key ring and sealed again with its current key; a value no key of the ring
  opens is refused with a 422. The services now report in their heartbeat that they understand
  key rings.
- Upgrade note: the sign-in code hash and the PKCE verifiers of the Google Sheets and Google Forms
  OAuth flows are now derived from the encryption key as the one key parser reads it (surrounding
  spaces and one pair of quotes removed). A key stored with quotes or spaces gives different codes
  and verifiers than before: a sign-in code or an OAuth authorization started before the upgrade
  and finished after it fails once and is simply started again. A key without them is unchanged.
- The form builder reads Dutch (formal "u") when Dutch is chosen: the canvas (question toolbar,
  insert slots, empty states, matrix, table, option and repeating-group editors), the outline and
  its menus, the page and form settings, the inspector of every question type, the insert menu, the
  logic, page-jump and flow editors, answer, date and calculation rules, the publish dialog and its
  checks, the AI assistant, the Start with AI dialog and its outline review, the PDF import review,
  the media picker and the text toolbar, with their toasts. Dates, numbers and plurals follow the
  chosen language. Messages written by the server or the AI, formula syntax errors, the default
  text a new question or page starts with, and what respondents see stay as they are.
- The whole staff dashboard reads Dutch (formal "u") when Dutch is chosen: the sidebar and its
  groups, the help menu, the form page's settings, Share and Analytics (with Dutch chart labels and
  numbers), the share, QR, close, reopen, visibility and delete dialogs, workspace settings
  (site, themes with their editor, members, verified domains, custom domain, single sign-on, API
  keys, AI profile, memory and settings), the account page's sessions and AI memory, onboarding and
  the New Form page, with their toasts, empty and error states. Dates and numbers follow the chosen
  language. Messages that come from the server, the page titles in the browser tab and the form
  builder's canvas, outline and inspector stay English for now.
- A few Dutch labels that read as raw or wrong are corrected (Share, Back, Login, Home, Switch
  account).
- **Upgrade note for the actions executor:** a webhook, Slack or Discord address that is private or not https, or a
  workspace SMTP server that is internal, is now refused; list such hosts in `ACTION_EGRESS_ALLOW` on the executor if
  that is deliberate. Custom action code no longer has `type`, `str.format`, `fetch_oauth_token` or
  `build_google_service`, and `get_secret()` returns a handle to pass to a call rather than the value. Once the backend
  and the executor are both upgraded, remove `AES_HEX_KEY` from the executor service. `ACTION_ISOLATION=legacy` restores
  the previous in-process run.
  The executor image now runs as a non-root user (the sandbox then confines its child with Landlock); a container
  that runs it as root with `cap_drop: [ALL]` is not supported.
- The responses page head is one row: the responder search, a Filters button (the date range,
  deletion-request state, anonymous or identified and form version open under it, and what is in
  force stays in view as removable chips with a count on the button), the sort and the export.
  The AI summary is a button beside the Responses and Deletion requests tabs instead of a card
  above the list, and is not loaded until it is opened.
- On a phone the responses list and the deletion requests are a list of cards (responder,
  submitted time, form version, the first answers, and the same actions) instead of a table,
  and the filters, the pager and the export fit the screen without a sideways scroll.
- The responses list, a response's page, the export control, the filters, the pager and the
  deletion-requests tab have their text in the translation catalogue in English and Dutch
  (formal "u"), and their dates and times are written in the viewer's language and time zone.
  The dashboard has no language switch yet, so it still renders in English.
- The address lookup no longer answers for a form that is closed, not open yet, full or hidden, nor for a
  private form unless the signed-in respondent is admitted by one of its responder groups (the same 404 as
  an unknown form, nothing is sent to the address service). Its in-memory tables now drop the entry used
  longest ago instead of emptying when full, and one process makes at most 10 calls a second and 300 a
  minute to the address service (60 a minute for one form); past that the respondent types the address.
- CSV import of responses (still off by default): unused uploads are deleted within about five minutes of their hour, not up to two hours; a failed import whose cleanup could not delete the rows it had stored is cleaned up again by the sweep (and can be undone by hand); uploads are limited per workspace as well as per person; imports run on a queue of their own, `imports`, which the jobs worker serves by default (include it if you set `JOBS_QUEUES`).
- `GET /workspaces/{id}/forms/{form_id}/all-submissions` builds its answer in memory, so
  it now holds at most 5,000 responses. A form with more is refused with 413
  `too_many_rows`; use the export (up to 100,000 responses) for those. Smaller forms
  get the same answer as before.
- When an owner requires single sign-on, the workspace's API keys are now listed
  for review on the single sign-on page, with their creator and last use and a
  revoke button (keys stay valid, as before). An owner who would be signed out by
  the requirement themselves is warned and has to confirm before it is switched on.
- Webhook and registration bodies are stricter about what a mapped answer may hold. A `date`
  answer stored as an empty string is now sent as `null` (4.2 sent `""`), and a part that
  is not in its published format goes out as `null`: a date that is not a calendar date, a time
  that is not `HH:MM`, a currency code that is not three capital letters, an amount that is not a
  plain decimal or is longer than any question allows, and a date range that ends before it
  starts. This also covers answers that logic hid or a jump skipped, which are stored as they
  came. A tags answer is cut to 30 tags of 1 to 40 characters, as the question itself allows.
  The body's `values_schema` says the same (`maxItems`, `maxLength`). Receivers of live
  webhooks may see `null` for a `date` question where they saw an empty string or an odd value.

### Fixed

- The files stored with a response (an upload, now also a drawn signature) are deleted when
  the response is deleted because its retention period ran out, and when a form is unlinked
  from one of several workspaces; before, they stayed in storage.
- A responses export refused because your previous export of the form is still being
  prepared or waits to be downloaded (409) no longer uses up the hourly export limit.
- Response exports are bounded better. Exports that stream to the browser (and the
  bulk JSON read) now count as running: at most 2 per person and 6 per workspace at once,
  counted in the database so the limit holds across several backend replicas (429
  `export_busy` or `workspace_busy`). A large export that no worker takes within 2 hours
  now fails as `queue_timeout` (shown as a failed export) instead of waiting for ever and
  holding the workspace's export slots. A running export job now records its own
  heartbeat, also while it reads rows, so a stuck job is told apart without losing when
  it started.
  While a rolling update is under way, a backend still on the previous version reads a
  running export job's start time as its heartbeat, so it may queue a job again after 30
  minutes; update every backend replica promptly (the job itself stays safe).
- A failure while an email action's rate counters were written no longer lets the retry
  send the mail unchecked: a delivery is marked as counted only after its counters went
  up, so the retry counts again (at worst one extra count) instead of skipping the limits.
  A counter that fails half way gives back what the earlier ones admitted.
- The "Optional" and "Read only" labels beside a question follow the form's theme: on a dark
  custom theme they are a light colour instead of a fixed dark grey that was hard to read. The
  colour is derived from the theme (the questions' ink softened towards the page, never under
  4.5:1), and the theme contrast check, in the builder and on the server, now measures it.
- The enter and exit animations of dialogs, side sheets, menus, popovers and select lists
  were silently doing nothing since the move to Tailwind 4 (their classes had no stylesheet);
  they run again, and not at all for people who ask their device for reduced motion. A few
  misspelled class names in the dashboard and the dialogs (`tex-black-800`, `fap-2`,
  `sm:w-auo`, `px-auto`, `space-between`) are corrected.
- Staff edit of answers (still off by default, `RESPONSE_REVISIONS_ENABLED`): a deletion request filed while an edit is
  made is now checked under the response's lock, a save made on an out-of-date history is refused with a "changed
  meanwhile, reload" message (`expectedSeq`), only the question types the dialog offers can be written, a staff edit
  and every read of previous values are recorded in the workspace audit log (ids only, never a value), and an entry
  that cannot be opened for option-source redaction is counted in a log warning.
- Submitting responses through the API now records consent as it was asserted: `"consent": true`
  accepts the form's required consent items only, and an optional item is accepted only when its id
  is named in the new `consentItems` (an unknown id is refused, an unnamed optional item is stored as
  not accepted); the SDKs take `consent_items` / `consentItems` and the command line `--consent-item`.
  A response with an open deletion request takes no update from a key (409 `deletion_requested`). A
  client that disconnects after a write started no longer frees its `Idempotency-Key`. One form takes
  at most 60 submissions a minute through the API. The documentation now says that the form's own
  email actions, webhooks and actions still run for a key's submissions.
- Submissions API: a key that may not write to a form no longer uses up that form's per-window
  write budget; `consentItems` naming an unknown id is refused (422 `unknown_consent_item`) also on
  a form with no consent items; and a write that is finishing after its client disconnected can no
  longer be dropped before its idempotency key is finished. The API key dialog's "Only for these
  forms" list now reaches every published form (it stopped at 100).

### Security

- **The actions executor is isolated** (`ACTION_ISOLATION`, on by default). Custom action code now runs in a
  per-run child process that has no environment, files, network, keys or other runs' data (Landlock, seccomp,
  `no_new_privs`, resource limits), behind a broker that makes every outside call: only to hosts the run is
  configured with, and secrets are handles the code cannot read. Every outgoing call of an action (webhook, Slack,
  Discord, a workspace's SMTP server) follows one set of rules: https on port 443, public addresses only (checked at
  every call, connected to the address that was checked), no redirects. The executor no longer needs `AES_HEX_KEY`:
  the backend opens the run's secrets for it (new optional request `{"secrets": "plain"}` on the run's context route)
  and takes a refreshed Google credential back on a new run-scoped route, which seals it. See
  `docs/executor-isolation.md`.
- A drawn signature's image is now stored encrypted with the response keyset, bound to its
  workspace, form, response and question, and is served only through an authorised route
  (`no-store`, `nosniff`, `image/png`) for people who may read the response, instead of a
  link to the stored file. An image stored before this change is not served.
- A file sent with a response or with a respondent's edit must belong to a file upload (or
  signature) question of the form, and can no longer carry the id of a file another question
  of that response holds; before, an edit could replace a stored file of its own response
  with other content under any question id. A file for a signature question is only taken as
  the drawing a signature answer of the same request names (re-encoded by the sandbox), also
  in an edit that sends no answers.
- Hardening of form embedding before `FORM_EMBED_ENABLED` is turned on. A freshly started
  webapp whose first look-up of a workspace's allowed sites fails now serves its form pages
  with `frame-ancestors 'self'` and the dashboard when the webapp's own `FORM_EMBED_ENABLED`
  environment variable is on (it is passed through by the deployment compose file, default
  off), instead of no framing header at all; with it off or unset nothing changes, and
  whenever the backend answers its answer decides. The public policy route is rate limited
  (per client address and per workspace, 429 with `Retry-After`). The embed script is now a
  versioned file that never changes (`/embed/v1.js`, served immutable with CORS for any
  site), the share dialog's code pins it with `integrity` and `crossorigin`, and the Embed
  tab and `docs/embed.md` show a script-free iframe version and note the iframe `sandbox`
  attribute.
- **The actions executor can no longer hold the encryption key unnoticed, and an administrator's
  secret goes only where the administrator said.** A secret the instance's administrators stored on an
  action now goes only to the exact address they set (scheme, host, port, path and query), not to any
  address on the same host, and custom code does not see the reply of such a call. New setting
  `ACTION_SECRETS_SEALED_ALLOWED` on the backend (default `true`; set `false` once the executor is 4.3):
  the sealed run context and the key-only credential write-back are then refused with 426 and a log
  line. New setting `ACTION_EXECUTOR_KEY_ALLOWED` on the executor (default `true`; set `false` after
  removing `AES_HEX_KEY`): the executor then refuses to start while the key is set. The key-only
  write-back only replaces the `Credentials` secret, a run context asked with opened secrets answers
  503 when the backend has no key (never an empty or sealed answer), and the run context and the
  run-scoped write-back are sent with `Cache-Control: no-store`.
- Reads of responses through workspace API keys (the REST API and the MCP server) now
  leave an entry in the export audit log, like an export does: the key's id, the form and
  the number of responses returned, never an answer. A read that cannot be recorded fails
  instead of going unrecorded.
- The actions executor's database role is kept from creating temporary tables by
  `postgres/ensure-jobs-exec-role.sh` itself (it revokes TEMPORARY from PUBLIC and gives
  it back by name to the service roles), not only by `ensure-admin-roles.sh`. The
  trigger-function owner `bc_jobs_def` is reset to the grants the queue's triggers need.
  The executor refuses to start when its role can create temporary tables or is a member
  of any role (it could switch to `bc_jobs_def`), or when `bc_jobs_def` holds a privilege
  in another service's schema; the script repairs all of these and exits non-zero if a revoke did not take. A stack that has not
  yet run `postgres/ensure-admin-roles.sh` or this script since 4.1 re-runs the script
  before updating the executor image (`deploy.sh` does it on every deploy).
- Every page of the webapp except a published form's page now sends
  `Content-Security-Policy: frame-ancestors 'self'` plus the dashboard's own origin, so no
  other site can show the staff dashboard, the sign-in page or a respondent's submissions
  in a frame. They carried `X-Frame-Options: ALLOW-FROM https://undefined` instead, a value
  no browser honours, so any site could frame them. The header is now set per request from
  the running server's `DASHBOARD_DOMAIN` and `HTTP_SCHEME`, on the dashboard, client and
  custom domains and on a single-domain setup alike. Published form pages are unchanged.
- The field-rule check no longer slows down on a run of spaces inside an answer pipe. A title or
  description with `{{field:` followed by many spaces made each save take seconds (about 5 s at the
  1,000-character rule-description limit). The pattern now reads in linear time.
- **Answer pipes in the form builder and on respondent pages are read in linear time.** A question title,
  description or ending holding `{{field:` followed by a very long run of spaces made the pattern that finds pipe
  tokens backtrack until the browser tab froze, for the creator in the builder and for a respondent opening the
  form. The patterns now cut the key at `|` or a brace and trim it in code, as the server does.
- Key rotation: `reencrypt` now exits with a failure and lists the response ids when a signature
  image written again for a response that had lost its signature could not be removed, so an
  erased signature left in storage is no longer reported as a clean run.
- Rotating the response encryption keyset now covers drawn signature images: `reencrypt`
  seals each image still under an old key again under the new one, and `drop-old` refuses
  to remove a key while any image is sealed under it or cannot be checked. The
  `keyset.drop_old` admin task cannot reach the file store, so it refuses while a drawn
  signature exists and an old key is still to drop. On a stack whose keyset lives only in
  the settings store (no `MASTER_ENCRYPTION_KEYSET` in the services' environment, so the
  script cannot be used), the old keys therefore stay while any drawn signature exists:
  nothing is lost, and keeping a key is safe.
- A workspace that requires single sign-on now refuses a session that did not sign in
  with SSO on every request (403 `sso_required`), not only when the session next
  refreshes, so turning the requirement on takes effect at once instead of up to
  15 minutes later. Owners keep email-code sign-in as break-glass, guests on other
  domains and API keys are unaffected, and nothing changes while single sign-on is
  off. The dashboard sends the user to the workspace selection to sign in with SSO.
- Single sign-on sessions now belong to the workspace and identity provider that
  signed them in: if a verified domain moves to another workspace that requires
  single sign-on, or the workspace replaces its identity provider, the old sessions
  no longer count and people sign in again. Sessions from before this change have
  no workspace recorded and sign in once more where single sign-on is required.
  Every request an owner makes through the email-code break-glass into a workspace
  that requires single sign-on is now recorded (session, user, method and route
  template, ids only, kept for a year) and shown, paged, on the single sign-on page;
  a failing audit write never blocks the owner.

## [4.2.0] - 2026-10-31

4.2.0 adds logic and new question types to the form builder, self-service webhooks and email actions, save and continue later for respondents, and a responses list and export that stay fast at any size. Every new feature a form creator configures ships behind a setting that is **off by default**: an operator turns each one on when they are ready (see the settings below). Stored data keeps working whether a setting is on or off.

**Upgrading from 4.1.x:** no new required secret and no manual data step. The changes that need your attention:

- **New settings, all off by default:** `FIELD_RULES_ENABLED` (field rules: required if, set a value, lock, change a label), `CHOICE_LOGIC_ENABLED` (show, hide and filter options), `NEW_QUESTION_TYPES_ENABLED` (time, day, currency, date range and tags), `WEBHOOKS_ENABLED`, `EMAIL_ACTIONS_ENABLED` and `SAVE_DRAFTS_ENABLED`. Set them in `.env.deployment` on a compose stack (the backend and the jobs worker read it). On an orchestrated stack, set them on the backend, and give the jobs worker the same `WEBHOOKS_ENABLED` and `EMAIL_ACTIONS_ENABLED`.
- **Job queues:** the jobs worker now serves `default,webhooks,emails,exports`. If you set `JOBS_QUEUES` yourself, include all four; the worker warns at start about a missing one. A second jobs worker with `JOBS_QUEUES=exports` keeps large exports from ever delaying deletion jobs.
- **Database migrations** `0024` to `0028` run with the backend's usual migrate step (`./deploy.sh`, or `DB_AUTO_MIGRATE=true`).
- **Old action jobs:** 4.1.x kept the response, the responder's address and the action's secrets in queued action jobs. `./deploy.sh` removes that data, and so does the backend's start with `DB_AUTO_MIGRATE=true`; look for `legacy action jobs scrubbed` in the backend's log.
- **Actions executor on the Postgres queue, upgraded without `./deploy.sh`:** the executor's narrowed database access (row-level policy, `bc_jobs_def`) is set up by `./deploy.sh`. A stack that upgrades by changing image tags and runs the actions executor on the Postgres queue (`JOBS_BACKEND` not `temporal`) runs these once after the 4.2 backend is up: `postgres/ensure-jobs-exec-role.sh` as the database superuser, then `python -m backend.jobs.schema` in the backend's container. The executor refuses to start until the policy is in place. A stack whose executor runs on Temporal needs nothing now, but does this before it moves the executor to the Postgres queue.
- **Mail:** email actions send with the backend's `MAIL_*` settings, from the jobs worker, and the "continue later" links go through the auth service. On a compose stack `.env.deployment` already gives them all the same `MAIL_*`. On an orchestrated stack, set `MAIL_*` on the backend and the jobs worker as well as on auth, and update the auth service together with the backend.
- **Exports** run on the server now. The browser export and the `all-submissions/export` route are gone; a large export is built as a job and kept, encrypted, for 24 hours.
- **The webapp image** is built on Node 26.

### Added

- Choice logic: single choice, multiple choice and dropdown questions can now
  show or hide individual options depending on earlier answers ("offer Wine
  only when the age is 18 or more"), and filter their options by an earlier
  choice question's answer ("only the cities of the chosen country"). The
  respondent page offers only the available options and clears a selection
  that stops being available, saying so politely; the server refuses an
  answer that selects an option that is not available, on submit and on the
  respondent's own edit. A question with nothing to choose is never required.
  Part of form spec v1 (`logic` on a choice, `optionFilter` on a question),
  the edit operations `set_option_logic` and `set_option_filter`, the public
  API, the MCP server and the SDKs. Creating or changing choice logic is off
  until the new server setting `CHOICE_LOGIC_ENABLED` is turned on (saves that
  bring new or changed choice logic answer 422 `choice_logic_disabled`);
  choice logic already stored is enforced either way.
- Email actions per form (off by default, `EMAIL_ACTIONS_ENABLED`). Owners and admins mail the form's team when a
  response is submitted, from English and Dutch templates (plain text, placeholders for the questions they choose)
  with a preview and a test mail to themselves. Team addresses must be members of the workspace, checked when saved
  and again when sent, and a member removed from the workspace, deprovisioned by its SCIM directory or whose
  account is deleted is taken off the team lists. A respondent can get a copy of their own answers only when they
  are signed in: it goes to the verified email of the account they submitted with, read when the copy is sent, and
  never to an address typed in an answer. Anonymous respondents (not signed in, or submitting anonymously) get no
  copy, and the builder and the privacy panel say so. The copy uses fixed wording, with its labels and answers cut
  short and without links (also links written with fullwidth or other look-alike characters). Team mail and copies
  are rate limited per mailbox, form and workspace, each limit checked and counted in one locked step. Mails are
  sent by the jobs worker on a new `emails` queue with retries, and the action log (ids, status and timings, no
  addresses or content, 30 days) shows them. The respondent's privacy panel says who is mailed.
  Upgrade note: see the 4.2.0 upgrade notes above for `JOBS_QUEUES` and the `MAIL_*` settings.
- Webhooks and email actions can run only when a condition on the answers holds, built in the form's own logic
  conditions and checked by the server when the submission arrives. A submission that does not match is logged as
  cancelled, with no answers.
- Form builder: a "Rules" section in a question's settings. A rule makes the
  question required or optional, locks it, gives it a value (fixed, or from a
  formula over other answers) or changes its label or description, while a
  condition or a formula holds. Rules can be added, edited, reordered and
  deleted, problems show next to the rule, and questions with rules are marked
  in the outline and the flow view. The section is shown when the server
  accepts rules (`FIELD_RULES_ENABLED` on the backend, which tells the webapp
  with the workspace permissions); it stays off by default.
- Field rules: a question can now carry rules that require it or make it
  optional, make it read-only, set its value (a fixed value or a formula), or
  change its title or description while a condition or formula holds. The
  server replays them on every submission and response edit: it enforces
  Required with the rules applied, computes set values itself and discards
  what a respondent sent for a read-only question. Rules are part of form
  spec v1 (`rules` on a question) and are checked whenever a form is saved.
  Creating or changing rules is off until the new server setting
  `FIELD_RULES_ENABLED` is turned on (saves that bring new or changed rules
  answer 422 `field_rules_disabled`); no editor creates rules yet.
- The respondent form now applies a form's field rules as it is filled in: a
  question a rule makes required shows as required (asterisk, `aria-required`
  and the required check on Continue), a question a rule sets or locks shows
  its value as read-only (focusable, not greyed out), and a rule's title or
  description replaces the question's text. Changes caused by an answer are
  announced once in a polite status message. Forms without rules render as
  before.
- Field rules through the API: the operation `set_field_rules` sets the rules
  of a question (public API, MCP `update_form`, and the AI assistant while
  field rules are on), and `validate` warns about rules while they are off.
  Every write path, the new operation included, holds the
  `FIELD_RULES_ENABLED` setting, which stays off by default.
- A form can open on a date and stop after a number of responses. Before its open
  date, and once it holds as many responses as its limit, the server refuses new
  responses (409 `form_not_open` / `form_full`), as it does for a closed form, and
  respondents see a notice in their own time zone and language instead of the
  questions. The limit is counted under a lock, so responses sent at the same
  moment never pass it; deleting a response frees its place. Editing a response
  and asking for its deletion are not affected. Both settings are in the form's
  settings, and forms that are not open yet or full leave the public listing and
  the search like closed ones.
- Self-service webhooks per form (off by default, `WEBHOOKS_ENABLED`). Owners and admins send the answers of chosen
  questions to an https address of their own, signed with a per-webhook secret that is shown once, with retries and
  a "Deliveries" log (ids, status and timings only, kept 30 days). The respondent's privacy panel names the
  destination host. Addresses are checked when saved and again at every call.
  Upgrade note: the jobs worker now serves the `default` and `webhooks` queues; if you set `JOBS_QUEUES`,
  include `webhooks`.
- Two more question types: a date range (a first and a last day, the last not before the
  first, with the same date rules as a date question for both ends) and tags (short
  free-entry labels, with a lowest and a highest number of tags and a longest tag). They work
  in the builder (in English and Dutch), the form respondents fill in, the response views, the
  CSV export (a range as `start/end`, tags in one cell), logic conditions, field rules and
  calculations (a range reads as its start and its end), the public API, the MCP server and
  both SDKs. The server checks every answer. Like the other new question types, they are
  behind `NEW_QUESTION_TYPES_ENABLED`, which is off by default.
- Three new question types: a time (HH:MM, with an earliest and a latest time), a day
  typed as day, month and year (with the same date rules as a date question) and an amount
  of money with its currency (one or more currencies, a lowest and a highest amount). They
  work in the builder (in English and Dutch), the form respondents fill in, the response
  views, the CSV export, the public API, the MCP server and both SDKs, and as sources in
  logic, field rules and calculations. The server checks every answer.
- `NEW_QUESTION_TYPES_ENABLED` (off by default) switches the new question types on for
  creators: while it is off, the Insert menu leaves them out, and saving a new one, or
  changing the settings of one a form already has, is refused (422 `question_type_disabled`;
  the same for the API, MCP, the AI assistant, templates and imports). Questions a form
  already has keep working: they are shown, answered and exported.
- Exporting a form's responses now runs on the server. Up to 5,000 matching responses download straight
  away; a larger export is prepared by a background job and fetched through a short-lived signed link
  (valid five minutes, for the person who asked, still needing `response.export`). The file is stored
  encrypted and can be downloaded again until 24 hours after it was built, when it is deleted (sooner
  with "Delete the file" on the page, or at once if responses of the form are deleted). Every export from the Export control, and every read of
  `GET .../forms/{form_id}/all-submissions`, leaves an audit entry (who, when, form, row count, columns,
  filters, whether it was a job; never an answer or the search text); API keys and MCP bulk reads are not
  audited yet. Exports are limited to 10 per user and form per hour, one live export per user and form,
  three jobs in flight per workspace, and 100,000 responses. The export takes the responses list's filters
  and a choice of columns (`POST .../forms/{form_id}/exports`); a form whose repeating groups export as
  tables comes as a ZIP of CSV files. Upgrade note: the jobs worker now also serves a new `exports` queue;
  if you set `JOBS_QUEUES`, include `exports`, or large exports stay queued.
- The responses list can now be filtered, sorted and paged on the server. Filter
  by the day a response was submitted (a range in the viewer's own time zone), by
  the state of its deletion request, by anonymous or identified responders and by
  form version, combined with the responder-email search; sort by newest, oldest
  or form version; pick 25, 50 or 100 rows. A pager with first, previous, nearby,
  next and last pages (real links, reachable by keyboard) replaces the numbered
  strip, a polite count says which rows are shown (a total above 10,000 reads
  "10,000+", and then there is no last page), and the page scrolls as a whole
  instead of inside a 65vh box. Filters, sort, size and page are in the address,
  so a list can be shared and survives Back and Forward; the responder search
  stays out of it on purpose. Dutch and English. Answers stay encrypted, so
  there are no answer-level filters.
- The list endpoint (`GET .../forms/{form_id}/submissions`) takes `paging=keyset`,
  `submittedFrom`, `submittedTo` (UTC instants), `status`, `respondent`,
  `formVersion` and `cursor`. It pages by keyset on the submitted time, so the
  next, previous and nearby pages cost the same at any depth (a signed,
  expiring cursor names where a page began; a tampered one or one from another
  list is refused with 400 `invalid_cursor`). Without these parameters it
  answers as before. Migration 0025 adds an index for the form-version sort and
  one on the deletion requests' `response_id`; the build blocks writes to those
  tables for a moment (the statements are in the migration for a manual,
  concurrent build first).
- Forms can show respondents a review page before they send their answers. The
  new "Review answers before sending" switch in the builder's Form tab (off by
  default; also `showReviewPage` in the form spec, the API, the edit operations
  and the SDKs) adds a page after the last question that lists the answers of
  the pages the respondent went through, with an "Edit" button per page and
  "Back to review" on the page they return to. Answers to questions the form no
  longer shows, and uploaded files of those, are still sent as before; the
  page names them, and the values the link carried, in an "Also sent"
  block. Nothing is sent or stored until the
  respondent submits from it.
- Save and continue later (a per-form setting, off by default). Respondents can save a draft and carry on later: signed-in
  respondents from their account, others with a link sent to the address they enter (the address is not kept; the link
  works for 7 days and opens that draft only). Drafts are encrypted, kept apart from the responses (they appear in no
  list, export, count or response limit and start no action or webhook until the form is submitted), expire after 1 to
  90 days (30 by default) and are deleted when the form is submitted or on request. The respondent's privacy panel says
  so. Creators set it in the form's settings, the API, the spec and the AI/MCP operations.
  Behind `SAVE_DRAFTS_ENABLED` (off by default): until it is on, the setting cannot be turned on and drafts are not
  saved or opened. The link mail holds only fixed wording and the link.
- After signing in, someone in two or more workspaces first picks one on a new
  workspace selection screen: each workspace with its logo, the user's role and its
  custom domain, the last-used one first, and a search for long lists. With exactly
  one workspace the sign-in goes straight in. A link to a workspace page brings the
  user back to that page after signing in when they are a member there, and to the
  selection screen with "You don't have access to that workspace" otherwise. A
  workspace that requires single sign-on, opened from a session that didn't use it,
  says so and starts that sign-in. The workspace menu gains "Choose workspace".
- Themes have a separate colour for the answers typed in the white input
  boxes (`inputText`, a `#rrggbb` colour; Answer text in the theme editors,
  also in form spec v1, the API and saved themes). A dark custom theme can now
  keep light questions on a dark page with dark, readable answers. It is
  checked on white like the other colours (4.5:1), and where it is left out
  the answers keep the questions' colour, so no existing theme changes. The
  suggested fix for a dark page now sets the answer text instead of turning
  the whole page pale.

### Changed

- The whole repository is licensed under Apache 2.0, as the root `LICENSE` says. Old
  `LICENSE` files in `auth/`, `backend/`, `common/`, `integrations/google/` and `webapp/`
  that still carried an earlier licence are removed, and the `common` and Google
  integration packages now declare Apache-2.0.
- The web app image now runs on Node 26 (the current LTS line) instead of Node 22, and
  the base image is pinned by digest. It is built in CI like before; no change to the
  stack or its environment is needed. Building the web app from source needs Node 26
  (22.12 or later works), and Yarn 1 is installed with `npm i -g yarn`, as Node 25 and
  later no longer ship Corepack.
- The web app's default description (search results, link previews and the app manifest) now
  reads "Open-source, privacy-first form and data collection platform", instead of the old
  "Build forms simply and quickly". Pages that set their own description keep it.
- Action runs are retried up to three times in total, five and then twenty-five seconds
  apart, and stopped after ninety seconds. A run that is already queued is not queued
  twice, and a run that cannot be queued no longer fails the submission or keeps the
  form's other actions from running (it is logged with ids). `deploy.sh` now also
  creates or repairs the executor's database role (`postgres/ensure-jobs-exec-role.sh`),
  so a database that predates it gets it.
- The Export CSV button no longer builds the file in the browser from every response of the form. The
  columns, the formula guard and the formats are the same, but the file now comes from the server and
  rows without answers (deletion-only stubs) are no longer exported.
- Publishing: the colour-contrast check now holds new forms, forms that were never published
  and any colour change to WCAG 2.2 AA. A form made before the check that is already live
  keeps publishing with the colours it went live with: the builder lists its hard-to-read
  colours as a recommendation ("Publish anyway" stays available) instead of blocking, in
  English and Dutch. Once its colours differ from the live version's, they have to pass like
  any other form's. Forms are now created under publish-checks version 3; the "why we ask
  this" and workspace-title rules keep the versions they had.
- Colour contrast: an outlined button is measured by its real text and edge colours (its ink
  on the page, 4.5:1 for the text and 3:1 for the edge) instead of as white text on the button
  colour, in the builder and on the server (shared cases in
  `docs/spec/theme-contrast.cases.json`). A mid-tone button colour that reads fine as an
  outlined button is no longer refused, and the suggested colours move it only as far as the
  chosen-answer colour needs.
- Dutch mails to creators and team members (sign-in code, invitation, Google Sheets reconnect) now address them formally ("u", "uw"), like the dashboard; mails to respondents keep the informal "je".
- A respondent's copy of their response is sent as "<workspace> via <instance name>" (the actions executor reads `ORGANIZATION_NAME`), also when a workspace uses its own SMTP server.
- The deployment compose file no longer runs `:nightly` images by default. The
  first-party images take `BC_IMAGE_TAG` (the shell's, else the root `.env`'s),
  and by default one pinned release (`v4.1.2`). `deploy.sh` with no
  `BC_IMAGE_TAG` set uses the release tag the checkout is on, so the images
  match the compose file and scripts of that release; a checkout between
  releases keeps the pinned default and says so. Set `BC_IMAGE_TAG=nightly`
  to follow `develop` on purpose.

### Removed

- `GET /workspaces/{id}/forms/{form_id}/all-submissions/export`, which sent every response of a form as
  JSON to the browser. Use `POST .../exports`; `.../all-submissions` is unchanged.

### Fixed

- `backend/.env.example` works as a starting point again: a copy no longer fails to load because of
  empty values that are not valid (`API_ENABLE_EXPORT_CSV`, `AWS_PRE_SIGNED_URL_EXPIRY`,
  `DEFAULT_WORKSPACE_ID`) or inline comments read as values (`VERIFIED_DOMAINS_NAMESERVERS`).
- A form saved with a calculation or rule formula nested hundreds of levels
  deep now gets a clear 422 instead of an internal "circular reference" error.
- A read-only question left empty no longer has its placeholder dash read out
  by screen readers, and the logic condition rows have accessible names.
- With field rules switched off, changing the type of a question that already
  has rules no longer makes every save fail: a type that still takes the rule
  keeps it, and one that cannot carry rules drops them.
- The form editor operation `replace_field` (the AI assistant and the builder's
  chat preview) now drops the field rules that a replaced question leaves
  dangling, with a note, instead of refusing the edit.
- The form builder no longer gets stuck when a question that has field rules
  is made internal: its rules are removed, and a save drops the rules of a
  question that cannot have them instead of refusing every autosave.
- A day typed with a year of fewer than four digits (such as "90") is no longer made into
  an old year; it is refused until the year is written in full, and the server refuses
  days in years before 1000. An amount of money is not below zero unless the question's
  lowest amount allows it, and a zero written with a minus is written as zero. A day, an
  amount or a time that a rule has locked can no longer be typed over. Days in the response
  views and the responses table are written in the app's date style. Taking away the date
  question that a day question's date rule compares with no longer leaves the day question
  unsavable while the new question types are switched off.
- A tags question only compares with "contains", "does not contain", "is empty" and "is not
  empty" (in logic, in the form spec and in what the AI and API may write); a tags answer
  with an entry that is not text is refused wherever the question is answered; the limits
  of a tags question (up to 30 tags, 1 to 40 characters each, the fewest not above the
  most) are kept on every path that saves a form; the same tag written two ways in Unicode
  counts as one; a rule on a date range question can no longer read the question's own
  start or end; a spreadsheet formula after leading whitespace is kept as text in the
  Google Sheets action as well.
- A condition that compares a date question with "is more than" or "is less than" now
  compares the dates. Before, such a condition never held.
- Field rules, the fixes the reviews asked for before `FIELD_RULES_ENABLED` is turned on:
  a condition reads no text over 10,000 characters (it counts as empty), a condition on an
  internal question is not active on the server either, values that set each other in a circle
  have none (the page used to rewrite them for ever), an expression nested hundreds of levels
  deep is refused instead of failing with a server error, an operation no longer checks every
  rule of the form twice, and with the flag off moving a question that has rules to another
  page or group no longer blocks the builder's autosave. Replacing or removing a choice
  question's options says which rules went with them.
- The respondent page decides field rules from the answers as they will be submitted (a skipped
  page and a hidden group left out), no longer keeps a stale state after an answer is cleared,
  shows the server's "required" message whatever the rules say, shows a dash instead of the
  prompt in an empty read-only question, gives locked dropdowns and date pickers read-only
  semantics, lets the arrow keys move between the options of a locked yes/no or choice
  question, and stores question ids such as `__proto__` like any other. Headings, paragraphs
  and dividers are not variables in the browser either. The Dutch "filled in for you" message
  says "je".
- The smoke test now deletes every form it creates, also when a step fails, and
  only those forms (by the ids it was given). A key without `forms:delete` no
  longer hides this: the run still passes, with a warning that names the scope
  and the forms left behind. A new one-off cleanup (`python -m smoke.cleanup`,
  or the production smoke workflow's `cleanup` choice) lists, and with
  `--delete` removes, the forms earlier runs left behind.
- The smoke test's report now says why a form could not be published (for
  example a workspace without a title), and its dry-run stack's workspace gets
  a title, so the dry run publishes again.

### Security

- Action runs on the job queue no longer put the response in it. The queued job holds
  ids only (action, form, response, workspace) and a run token; the executor asks the
  backend for the run's data when it runs, and the backend answers 410, so the run is
  skipped, when the response was deleted, the action was switched off or removed, or
  the run is more than a day old. Until now the whole response, the responder's address
  and the action's stored secrets were written to the queue's table and kept there.
  `python -m backend.jobs.schema`, which `deploy.sh` runs, now also removes that data
  from rows queued by earlier releases, in any status: finished ones are deleted,
  waiting ones are rewritten to ids only. Finished action jobs are deleted after a week
  (a month for failed ones).
- The route that serves a run's data needs the job key, the run's own token (signed by
  the backend, expiring after a day) and the run's job in the queue, `doing`, with the
  same ids and token. The shared job key alone no longer reads any response, and a token
  read from the queue opens nothing once its run is over. The route returns only that
  action's settings, not those of the form's other actions.
- The actions executor's database role is narrowed, with these limits still open (see
  below). It sees and writes only `run_action` jobs of the `actions` queue, with locks
  that start with `action_`, so it can no longer read, queue or cancel the other queues'
  jobs, or take the lock name of a response or account deletion. It cannot write the
  events or periodic-defers tables: procrastinate's triggers write them for it as
  SECURITY DEFINER functions of a dedicated login-less role (`bc_jobs_def`), with a
  search path that ends in `pg_temp` so a temporary table cannot stand in for them. A row-level policy, applied by `python -m
  backend.jobs.schema`, does this, and the executor refuses to start without it.
- Job arguments no longer reach the logs: the call string procrastinate prints at start,
  at the end and when a job fails for good is cut to the task name and the job id.
  A failed action run is raised with the action and form ids and the kind of error only,
  and the job's result is a single word instead of the action's log.
- This narrows what a compromised executor can reach. It does not make form actions safe
  to enable: the executor's sandbox is not a security boundary yet. Keep form actions off
  until the executor isolation work lands.
- The "send me a copy" address rule now also refuses an address that holds a format character (bidirectional
  overrides and isolates, zero width characters) or an unassigned code point, so an address cannot render as another
  one in a mail header.
- A downgraded workspace is listed to its owners only, also for a member whose
  membership was left enabled, and a workspace's dashboard and onboarding pages tell
  someone who isn't a member the same thing whether the workspace exists or not.
- The "send me a copy" action can only mail a current member of the form's workspace (the form's
  creator only while they are still one). Any other receiving address is refused when the action is
  added (422, `copy_recipient_not_allowed`), and again right before each mail is sent, so a member
  removed or disabled later stops receiving copies. Before, any address could be set and the
  instance's mail server sent response data to it. Addresses are compared after trimming
  whitespace and ignoring case; plus tags and dots are not ignored.
- Number-like answers (number, rating, linear rating and opinion scale questions) are now
  parsed in linear time. The same numbers are accepted as before.
- With `DB_AUTO_MIGRATE` on, the backend now also removes, at startup, the response data that 4.1.x left in queued action jobs, as `python -m backend.jobs.schema` does at deploy. A stack upgraded by swapping images no longer keeps that data until someone runs the command. The step is idempotent, logs counts only, and never stops the start.
- The admin portal can take the client address from Cloudflare's
  `CF-Connecting-IP` header, so its address allow-list can name the operators'
  own addresses behind Cloudflare. It is off unless `ADMIN_TRUST_CLOUDFLARE` is
  set, and then the header is believed only for a request that came through a
  proxy in `ADMIN_TRUSTED_PROXIES` from a Cloudflare address
  (`ADMIN_CLOUDFLARE_IPS` replaces the built-in ranges). From any other source,
  sent twice or malformed, it is ignored.

## [4.1.2] - 2026-10-31

4.1.2 is a security release. The server now enforces a form's close date, the public receipt routes are rate limited, and the sign-in page on the form host and custom domains only follows links to this site. The auth service keeps only a keyed hash of each email sign-in code and no longer hands pending codes to the backend, its access log or Elastic APM. Connecting Google Sheets to a form hands the consent result only to the dashboard, and an imported form's link to its original must be an http(s) address. The Python and TypeScript SDKs can now be published from this repository.

**Upgrading from 4.1.1:** no migration and no required setting. Check four things:

- **Closed forms:** forms whose close date has already passed stop accepting responses as soon as this version runs.
- **Receipt limits count per client address:** check that `TRUSTED_PROXIES` covers your reverse proxy's current address. Prefer the CIDR of the network between the proxy and the backend over a single container address, which changes when the container is recreated (host names are not accepted here). The backend logs a warning, once per process, when a proxy at a private address sends `X-Forwarded-For` but is not in `TRUSTED_PROXIES`. The limits are live settings: if receipts start answering 429 for everyone, set them to 0 in the admin portal.
- **Sign-in codes sent before the upgrade are refused:** they were stored in plain text and expire within 5 minutes anyway, so anyone signing in at that moment asks for a new code. An account whose last code was sent before the upgrade keeps that expired value until its next code is sent or checked. Rotating `AUTH_AES_HEX_KEY` likewise voids the codes pending at that moment.
- **Google Sheets connections in progress during the upgrade** are refused once: start the connection again.

### Added

- **The SDKs can be published to package registries**: the Python SDK and CLI as
  `bettercollected` on PyPI and the TypeScript SDK as `@bettercollected/sdk` on npm, both
  Apache-2.0, each with its own version (starting at 0.1.0) and working with
  bettercollected 4.1 or later. A tag `sdk-py-vX.Y.Z` or `sdk-ts-vX.Y.Z` starts the new
  Publish SDK workflow, which tests and builds the package, waits for an environment
  reviewer and uploads it with trusted publishing (PyPI attestations, npm provenance). The
  tags do not start the app's Build and Deploy. Steps in RELEASING.md, "SDK releases".

### Fixed

- A response sent to a form that was never published is refused with 404, as the form's
  page is. Before, it was stored and the request then failed with a server error, without
  starting the form's actions.

### Security

- The server now enforces a form's close date. Before, the date only hid the form from the
  public listing and the share menus: a direct link to a closed form still loaded it and
  accepted new responses. From the close instant on, a new response is refused with 409
  `form_closed` before anything is stored, uploaded or started. The time the backend
  received the request decides (behind a proxy that buffers uploads, the time the upload
  finished), for at most 10 minutes after it arrived. Respondents can still edit or ask
  to delete what they already sent. Forms whose close date has passed stop accepting
  responses when this version is deployed.
- A closed form's questions are no longer served on any respondent read: the published
  form, any of its versions, the public listing and the search. Respondents get the
  form's welcome page and look with a "closed" notice, without an AI notice token or a
  registration destination. A respondent whose form closes while they fill it in sees the
  same notice, and keeps their answers on the page. Workspace members still see the whole
  form, with a line saying respondents can no longer answer it.
- The close date is checked when it is saved: it is stored as a UTC instant (a value
  without an offset counts as UTC), an empty value removes it, and anything that is not a
  date is refused with 422. Values stored earlier, in any offset, are read as the same
  instant. The listing used to compare them as text, which was off by the offset.
- The sign-in page on the form host and on custom domains only follows a `redirect_to`
  that is a path of this site. Before, a crafted sign-in link could send someone who
  signed in (or was already signed in) to another site.
- The public receipt routes (reading a response by its receipt number, and requesting its
  deletion) are now rate limited, so receipt numbers can no longer be tried at full speed.
  Per client address and 10-minute window: 60 requests per route and 10 unknown numbers
  (both routes together; after that every lookup answers 429 with `Retry-After` until the
  window ends). The counters are shared by every backend replica and hold neither the
  number nor the address. Set them with `API_RECEIPT_REQUESTS_PER_WINDOW`,
  `API_RECEIPT_MISSES_PER_WINDOW` and `API_RECEIPT_WINDOW_SECONDS` (0 turns a limit off).
  `API_RECEIPT_GLOBAL_MISSES_PER_WINDOW` is an emergency switch, off (0) by default: a cap
  on all clients' unknown numbers together, after which receipts answer 429 for everyone
  until the window ends. The receipt pages say "Too many attempts. Try again in a few
  minutes." instead of "not found" when a lookup is refused.
- Email sign-in codes are no longer stored as they are mailed. The auth service keeps a keyed
  hash of each code (HMAC-SHA256 with a key derived from `AUTH_AES_HEX_KEY`), bound to the
  account, whether the code was asked as a creator or a respondent, and its expiry, and compares
  it in constant time. Anyone who can read the auth database or a backup can no longer sign in
  with a pending code. Five wrong tries now clear a code (parallel tries count too), and a new
  one must be requested; an expired code is refused before it is compared, and a code signs in
  only once. Other changes to an account (names, plan, last sign-in) can no longer put back an
  older code or reset its count of wrong tries.
- The auth service no longer returns an account's pending code to the backend (account lookups,
  the plan upgrade and the Stripe webhook reply, which now names the account by id only), and
  its access log no longer records query strings (where the backend sends the email and the
  code). Its database error messages leave out the statement's parameter values (SQLAlchemy's
  `hide_parameters`); other parts of an error message, such as Postgres' detail line, are only
  removed from what Elastic APM sends.
- Elastic APM no longer records what a request to the auth service carries. Every transaction,
  span and error it sends has no query string in a URL or name (the email and the sign-in
  code), no request headers (the internal key), cookies or body, no local variables of stack
  frames (which the auth service no longer collects at all), and no statement parameters,
  Postgres detail line or key values in an error message. The backend's APM guard now covers
  spans too: its calls to the auth service are recorded without their query strings. Both
  guards are built into the APM client, and no `ELASTIC_APM_*` setting switches them off.
- Connecting Google Sheets to a form: the consent popup now hands its result only to the
  dashboard origin, and only the code, the state or Google's error. The dashboard accepts
  it only from the popup it opened, on the dashboard origin. The connection's state is
  tied to the session that started it, expires after an hour (also when the Google Forms
  service runs the connection) and is accepted once. A connection started before the
  upgrade and finished after it is refused: start it again.
- An imported form's link to its original (opened or framed when the form is set to show
  the original) is kept only when it is an http(s) address, and the respondent page opens
  or frames nothing else.

## [4.1.1] - 2026-10-30

4.1.1 is about reading responses. A response opens on its own page that looks like the form, the search on the responses page works, the CSV export gains the response id, submission time and hidden fields, and receipt numbers and searched emails stay out of logs, caches and the hands of roles that must not read answers. The admin portal can also trust its reverse proxy by host name.

**Upgrading from 4.1.0:** no migration and no required setting; one optional setting, `ADMIN_TRUSTED_PROXY_REFRESH_SECONDS` (default 60), sets how often proxy host names are resolved again. The backend no longer writes uvicorn's access log: its own request log keeps the method, the path with any receipt number replaced, and the status, so point log collection there if you read the access log. To name the admin portal's reverse proxy in `ADMIN_TRUSTED_PROXIES`, add the name after 4.1.1 is running: 4.1.0's admin service does not start with a host name in that list. In Docker Swarm use `tasks.<stack>_<service>`, which resolves to the proxy's own address rather than the service's virtual one.

### Changed

- Responses open on their own page that looks like the form (its theme, its pages as
  sections, every question with the answer marked), instead of a side panel. A form of
  several pages gets a contents list with a link to each page. The page says who
  answered (the responder's email or the Anonymous mark), the full time with its time
  zone and the start of the receipt number, and when a stored response cannot be
  decrypted it says so once instead of showing "No answer" for every question. The
  responses table opens it by click, Enter or link, and the old side-panel link now
  goes to the page.
- The responses table can be used with the keyboard and a screen reader: each row has a
  real "Open response" link, rows are focusable and open with Enter, the responder's
  email and time are read out, the search box has a name, and the row checkboxes that
  did nothing are gone.

### Fixed

- The admin portal can now trust its reverse proxy by host name: `ADMIN_TRUSTED_PROXIES`
  accepts host names next to addresses and CIDRs. The names are resolved at start and
  again every minute (`ADMIN_TRUSTED_PROXY_REFRESH_SECONDS`), so the portal keeps
  trusting a proxy whose address changed when it was recreated, instead of refusing every
  request. A name that cannot be resolved trusts nobody, and answers outside private
  networks are ignored.
- The CSV export of responses now has the response id, the submission time (UTC, ISO 8601)
  and one column per hidden field at the end of each row, so existing columns keep their
  place (a form without repeating groups gains a Response ID column). Responders without an
  email show as "Anonymous" instead of "- -", and multi-select answers, staff fields
  included, are joined with "; ". Text a spreadsheet could run as a formula still gets a
  leading apostrophe: only plain negative decimals such as -12.5 are left as they are,
  and phone numbers starting with "+" keep a visible apostrophe, because a spreadsheet
  would otherwise evaluate them (+31-6-1234-5678 is a subtraction). Leading spaces and
  line breaks before = + - @ are guarded too.
- The responses list no longer shows "No responses yet" or "Nothing matches" while
  it is still waiting for the server, for example right after Retry or after
  clearing a search, and no longer swaps them for a loader when the same list is
  checked again. When the last rows of a later page are deleted, the list now goes
  back a page instead of saying the form has no responses. After Retry the
  keyboard focus stays in the list.
- Answers with several selected options now read "Reading, Cycling" in the
  responses table, on the response page and on the respondent's own view of their
  response, instead of "Reading,Cycling". The CSV export is unchanged.
- The deletion requests table no longer puts the full receipt number in a tooltip.
  It shows the first 8 characters, like the response page, also for numbers
  without dashes. A staff member who opens someone else's response on the
  submission page sees the number shortened too. The search box on the deletion
  requests tab is labelled for deletion requests.
- Signing out, through the logout button, "switch account" on an invitation, or
  when the session has ended, now forgets everything the app had cached for that
  user: responses, forms, members and invitations, analytics and imports, the
  form last opened, and the remembered responses list and search. When another
  tab signs in as someone else, the app notices on its next session check.
- A short server error or a lost connection (for example during an update, or
  after waking a laptop) no longer signs you out or reloads the page you are on.
  Only the server saying that the session has ended does.
- The search box on the responses page now filters the table. A search with no
  match says "No responses match" instead of "No responses yet", and a failed or
  refused request says "Could not load responses" with a Retry button instead of
  looking like an empty form. The box is now labelled "Search by responder email",
  which is what it matches.

### Security

- The deletion-request list no longer shows a response's receipt number to a member who
  cannot read responses (the Privacy officer). The number opens the answers without a
  sign-in, so handing it to a role that is meant to never read answers broke that
  separation of duties. Members who can read responses still see it.
- The backend's request log and APM traces no longer record query strings (the responses search sends a
  respondent's email there) or receipt numbers: it keeps the method, the path with the
  number replaced, and the status, and the server's own access log is off.
- Responses that carry decrypted answers (the submission lists, responders, AI insights, one submission, the
  export, the submission paths and the receipt by number) are now sent with
  `Cache-Control: no-store` and `Pragma: no-cache`, so a browser on a shared computer
  does not keep them or show them again on back/forward.
- The receipt opened by its submission number (no sign-in) still shows the answers but no
  longer returns the respondent's email or their anonymous identity, only whether the
  response was anonymous.

## [4.1.0] - 2026-10-30

4.1.0 runs on PostgreSQL only. MongoDB is no longer a store: on upgrade it is read once to import what a 4.0 stack still holds, then switched off with its volume kept for a rollback. The backend, auth and the Google Forms integration refuse to start while MongoDB still holds data that Postgres lacks. Background jobs run on the Postgres job queue, and Temporal leaves the compose stack. Anonymous responses are tied to their respondent with a keyed hash, which needs a new secret. Typeform and the Brevo marketing tracker are gone, and the Google Forms import gets an `on`/`readonly`/`off` switch. The release also adds the Open Formulieren import, export and registration, behind switches that are off by default, plus a long list of security and accessibility fixes.

**Upgrading from 4.0.x: read [Upgrading from 4.0.x to 4.1](docs/upgrade-4.1.md) first, and back up before you start.** The changes that need your attention:

- **Upgrade from 4.0.14 or later.** It is the rollback target: it finishes the jobs 4.1 leaves queued and reads the single sign-on rows 4.1 writes. A stack on an earlier 4.0.x moves to 4.0.14 first.
- **A new required secret, `RESPONDENT_IDENTITY_KEY`, on the backend.** The 4.1 backend refuses to start without it. On a compose stack `./deploy.sh` generates it once. On an orchestrated stack you set it in the backend's environment before the upgrade.
- **The MongoDB import on upgrade.** `./deploy.sh` runs it before the services start, and a verify difference stops the deploy. An orchestrated stack already on dual writes follows the runbook's cutover.
- **Retired settings:**
  - `DB_READ_SOURCE` and `DB_WRITE_MODE` with any value other than `postgres` stop the start.
  - `MONGO_*`, the shadow and mirror settings, `TYPEFORM_*` and the Brevo tracker settings are ignored.

  Remove them as the upgrade notes describe.

### Added

- Single sign-on: a deleted workspace's connections that the identity bridge (Polis) could not delete
  are no longer dropped silently. They are kept as `release_pending`, never sign anyone in, and a daily
  job (`sso_release_retry`) deletes them in Polis, so they stop holding the identity provider's entity
  ID. A support command, `python -m backend.sso entity-id <entity id>`, shows which connections hold an
  entity ID and, with `--apply`, releases orphaned ones (a named workspace's only on request). The SSO
  docs now say that a workspace's identity provider controls the whole account of users on its
  verified domains, their other workspaces included.
- The sign-in code, invitation and submission-update mails are available in Dutch. The backend endpoints
  that send them take an optional `locale` (`nl`, or a tag such as `nl-NL`; anything else gets
  English), and the submission-update notice follows the form's language. The invitation now names the
  workspace as "<workspace> via <instance name>". It names the inviter with the role they offer and
  says that the name is the one the inviter chose.
- Two SQL scripts for the Umami database, `scripts/umami/email-data-count.sql` (read-only) and
  `scripts/umami/email-data-purge.sql` (a dry run unless `-v apply=1`), count and delete the `email`
  event-data property that the web app sent before it stopped sending the signed-in user's email to
  analytics. They print counts only.
- Deleting an account now also erases its Brevo marketing contact (`DELETE /v3/contacts/{email}`), with
  a separate Brevo API key, `BREVO_CONTACTS_API_KEY` (never the tracker key). Without the key the
  erasure is skipped. Rate limits and server errors are retried a few times with backoff. It never holds
  up the deletion, and the log names only the user id.
- For accounts deleted earlier, `python -m auth.brevo_contacts` (auth container; the key comes from the
  container's environment or a hidden prompt, never the command line) counts the Brevo contacts that have
  no account, broken down by a marker attribute and by Brevo list membership, and lists the attribute
  names they carry. It prints counts and attribute names only. `--apply` needs `--marker ATTRIBUTE[=VALUE]`.
  It deletes only contacts that have no account, carry the marker and are on no Brevo list.
- `GOOGLE_FORMS_IMPORT=on|readonly|off` (backend and Google Forms service; default `on`). `readonly` keeps
  imported forms and responses readable but refuses new imports, re-syncs, account connections and every
  other call to Google with a Google Forms credential (403 `google_forms_readonly`); `off` answers 410
  `google_forms_off` and never calls the Google Forms service. `GET /providers` reports the mode
  (`importMode`). See `docs/RUNNING_INTEGRATIONS.md`.
- `deploy.sh` now gives a compose stack that upgrades from 4.0 its respondent identity key. The 4.1
  backend refuses to start without `RESPONDENT_IDENTITY_KEY`, and `bootstrap-keys` only runs on a new
  stack, so `deploy.sh` generates it once before any service starts, into the settings store and into
  `.env` (like the other keys of an upgrade, so `SETTINGS_STORE=off` still has it). It never overwrites a
  key, uses one set in the shell or `.env` as it is (one only in `.env.deployment` is copied into `.env`,
  because compose does not pass it to the backend from there), never prints it, and stops before any
  service starts when the database was already used with a key and none is configured, when `.env` and
  the store hold keys that cannot be shown to be the same (`BC_IDENTITY_KEY_SOURCE=env` says the `.env` one
  is intended), or when `SETTINGS_STORE=off` and the key is only in the store. After the new backend is up it runs
  the one-time conversion of the stored identities (`python -m backend.identity_rekey`) and prints the
  key's 8-digit fingerprint (write it down with the key backup); a missing or wrong key fails the deploy.
- The admin portal's Health page shows the background job queue: jobs waiting, scheduled for later,
  running and failed, and how long the longest-waiting job has waited, as counts only. The line turns
  amber when a job has waited more than 15 minutes or any job has failed. It needs the roles script
  (`postgres/ensure-admin-roles.sh`, run by `deploy.sh`) to have run once after the upgrade; until then
  the page says it is not available.
- Admin portal Health: the backend's jobs worker shows as its own component with a status line, the
  page says whether any running instance still writes MongoDB, and each heartbeat shows the stores it
  writes. The Configuration page shows how many `ADMIN_ALLOWED_IPS` entries there are and which one lets
  the signed-in admin in (the other entries are not shown).
- **The backend refuses to start while Mongo holds data of a Postgres-only group that was never
  imported** (`refdata`, `analytics`, `ai`, `actions`): the API, the job worker and
  `python -m backend.scim` check every collection of those groups, and a collection with documents
  in Mongo, no row in Postgres and no finished backfill stops the start, naming the group, the
  collection, its count and the command (`python -m backend.migrate --group <g> backfill`). The
  check is an existence probe per table; Mongo is asked only about empty, never imported tables, and
  not at all without `MONGO_URI`. A `MONGO_URI` that is set but cannot be read refuses the start too.
  `python -m backend.seed_refdata` runs the same check before seeding. Override, for data known to be
  worthless: `DB_DISCARD_UNIMPORTED_MONGO_DATA=all` (or a list of groups), logged as a warning on
  every start. See "Upgrading to 4.1" in `docs/postgres-cutover-runbook.md`.
- `python -m backend.admin settings-clear` (and `./deploy.sh settings-clear`) clears a
  setting from the host. The setting's versions are kept.
- Deletion requests on imported (Google Forms) forms can be closed from the dashboard: staff with
  the privacy permission see "Mark as deleted" (deletes the copy stored here; the response stays
  in Google Forms) and "Decline" with one of the fixed reasons, instead of only a link to Google
  Forms. Declined requests show as Declined with their reason and "Not deleted", never as deleted
  (English and Dutch).
- Ten new templates in the gallery: a rental home application, a school enrolment, a request to an
  organisation, a new colleague's details and an event registration, each in Dutch (plain B1
  language) and in English. One question per page, every question says why it is asked, only
  the essentials are required, nothing is pre-selected, and follow-up questions appear only after
  a yes. Forms made from them keep the template's language. They are added on the next backend
  start, like the other gallery templates.
- Templates can carry a retention period (days) that forms made from them keep, enforced like any
  form's retention setting and stated to respondents by the form page. The period is checked when a
  template is created or updated (a malformed one is refused like on a form), an update that leaves
  the settings out keeps them, and a form saved as a template carries its period. The five Dutch-first
  templates and their English twins delete answers after a fixed number of days (90 to 365); on the
  next backend start a template seeded earlier gets its period when it has none.
- The dashboard follows the Google Forms import switch (`importMode` from `GET /providers`).
  In `readonly` the New form page no longer offers "Import Google Form" and says why, and the
  import dialog and the forms list (when it shows imported Google forms) explain that forms and
  responses imported earlier stay while new imports and re-syncs are no longer possible. In
  `off` Google Forms is not offered; the forms list says imported forms stay, and the Google
  Sheets action explains that it cannot be connected. A 403 `google_forms_readonly` or 410
  `google_forms_off` from the backend shows the same explanation (English and Dutch).
- The dashboard asks for its mails in a language: the sign-in code mail follows the browser's
  language (Dutch or English), and the invite dialog has an "Invitation language" choice
  (English or Dutch, starting from the inviter's browser language), since the invitee may have no
  account yet. Re-sending a pending invitation from the invitations list uses the browser's
  language too.
- The Members page says, while a single sign-on connection is on, that removing a member does
  not keep them out (single sign-on adds them again at their next sign-in): disable their
  account at the identity provider, or let directory sync (SCIM) deactivate them.
- A form can be downloaded as an Open Formulieren import archive, behind the new switch
  `OPEN_FORMULIEREN_EXPORT` (`off` by default; `on` enables
  `GET /workspaces/{id}/forms/{form_id}/open-formulieren-export` for members who may read the form and
  adds `exportMode` to the providers entry). The archive holds the form's structure only: pages, questions,
  choices, answer rules, simple show/hide rules and the retention days. Responses, staff-only questions,
  secrets and scripts are never in it; what has no equivalent (calculated fields, page jumps, ratings and
  more) is left out and listed in a `README.txt` inside the archive, with the count in the
  `X-Open-Formulieren-Unmapped` header. See `docs/open-formulieren.md`.
- Forms exported from Open Formulieren can be imported as drafts, behind the new switch
  `OPEN_FORMULIEREN_IMPORT` (`off` by default; `on` offers it in the providers list and enables
  `POST /workspaces/{id}/open-formulieren-imports`). The import reads the 4.0 series' export archive
  with hard limits (it is untrusted: nothing in it is run, rendered or fetched), builds the draft through
  the form edit operations, never publishes it, marks it "needs review" and reports everything that was
  dropped, converted or flagged (sign-in, prefill, payment, appointments, custom scripts and translations
  are not carried; an address question becomes five text questions, its address lookup is not carried; a
  national identity number question is flagged; a user-defined variable that one always-applying rule sets
  with plain arithmetic on number answers becomes a hidden calculated question, any other variable is not
  carried and the report says why). Imports have a
  per-workspace daily limit of their own (`OPEN_FORMULIEREN_IMPORTS_PER_WORKSPACE_PER_DAY`, default 50, and
  `OPEN_FORMULIEREN_ATTEMPTS_PER_WORKSPACE_PER_DAY`, default 100, refused archives included). See
  `docs/open-formulieren.md`.
- The Open Formulieren import also reads exports from the 3.x series (3.2 to 3.5, next to 4.0). The same limits and
  the same rule apply: nothing in the file is run, rendered or fetched. An appointment form of a 3.x export is
  reported as such, and a rule that only starts from a given step (an option of the old logic evaluation) is dropped
  and reported instead of acting earlier than the original. Exports of 3.0, 3.1 and releases after 4.0 are still
  refused with the release named. See `docs/open-formulieren.md`.
- New Form page: an "Import from Open Formulieren" card, shown only when the server has the
  import switched on. Upload the zip exported from an Open Formulieren form; every refusal has
  an English and a Dutch message. The import report lists what was left out, changed or needs a
  check, with a prominent national identity number flag, and offers "Open in editor" and
  "Mark as reviewed". Imported forms that still need review show a "Needs review" badge in the
  forms list and a banner in the builder that links to the report.
- `python -m <service>.migrate [--group g] resolve-outbox [--apply]`: after a group rolls back
  from `postgres_primary_dual` to `dual`, it resolves the Postgres-side outbox entries whose
  write Mongo provably holds (the same checksum for every row the entry names and every row of
  the group, in both stores), so `reconcile` and `verify` can get clean again. Rows where Mongo
  only has a later-stamped, different version (`superseded`) are kept unless the operator adds
  `--accept-superseded` after confirming Mongo's version should win. A dry run by default, it
  prints counts only; `--ids-file` writes ids to a new local file. The runbook's "stuck case"
  uses it instead of manual SQL.
  Entries left by the repositories of groups served from Postgres only count apart
  (`postgres_only_leftover`) and are cleared only with `--clear-postgres-only-leftovers`.
- A production smoke test (`scripts/smoke/`, `docs/smoke-test.md`): a browser and the public API check
  sign-in by emailed code, creating, publishing, answering and reading back a form, the standing
  responses still decrypting, a declined deletion request as the respondent sees it, a form on a
  custom domain, the Google Forms import mode and the public endpoints, against one dedicated test
  workspace. It runs by hand in GitHub Actions (`Production smoke test`) with secrets from the
  protected `production-smoke` environment, and reports pass/fail, timings and test-workspace ids
  only.
- Publishing: a `theme_contrast` publish check holds the form theme's own colours to
  WCAG 2.2 AA contrast (text 4.5:1, controls 3:1) on every publish path, so forms
  published through the public API, the MCP server or after an AI assistant edit are
  guarded like the builder. The refusal names each failing colour pair with its ratio
  and the nearest colours that pass; text over an image background is advisory only.
  The rules are shared with the builder through `docs/spec/theme-contrast.cases.json`.
- Registration of submissions in a case system, behind `OPEN_FORMULIEREN_REGISTRATION` (off by default): workspace
  admins add services (https address, encrypted write-only secret) and choose per form which variables are sent as a
  Generic JSON body (the format Open Formulieren sends). Delivery runs as a background job with retries, a visible
  failure and a retry button; the respondent's privacy panel names the destination. Not yet tested against a live
  environment. See `docs/open-formulieren-registration.md`.
- Screens for sending submissions to a case system, in English and Dutch, shown only while the server has
  `OPEN_FORMULIEREN_REGISTRATION` on: a "Case system" page in the workspace settings (add, edit, test and delete
  services; the secret is write-only), a form setting to choose the service, path and answers to send, a list of
  failed deliveries with a Retry button on the Responses tab, and a line in the respondent's privacy panel that
  names the organisation whose case system also receives the answers.
- Forms can create an object in an Objects API for each submission (behind `OPEN_FORMULIEREN_REGISTRATION`, off
  by default). A service is an Objects API address, an object types address that fences each form's object type
  URL, and a read-and-write token; a form maps answers to paths in the object and gets a "check connection".
  A retry looks for the object it may already have created, and never counts a lookup hit as delivered unless
  the object carries the delivery's reference.
  Registration service addresses (Generic JSON too) with a `..` or `.` path segment, or an
  encoded slash or backslash, are now refused (`invalid_url`).
- Workspace admins can add an Objects API as a place to send submissions, next to Generic JSON: its address,
  the object types address and a write-only token. On a form, the settings take the object type address
  (checked against the service's object types address), its version, a reference path and, per answer, the
  place it goes in the object's data (`a.b.c`); file questions are shown as not supported. A "Check
  connection" button asks the Objects API whether the saved settings work, without reading or creating a
  record. The results page names every reason a submission was not sent, in plain words with what to do
  next, and shows the id of the created object. The respondent's privacy panel now also says that deleting
  answers there does not delete the copy at the organisation, and that they should contact it for that.
- Google Sheets action: the backend can run the action's Google authorization and create the
  spreadsheet itself, with the Google sign-in client and only the `drive.file` scope (access to the
  files the app creates), without the Google Forms service. Off by default: set
  `GOOGLE_SHEETS_OAUTH=backend` after registering the redirect address and the scope on the sign-in
  client (docs/RUNNING_INTEGRATIONS.md). Stored credentials keep their format.
- **Reconnect notice for Google Sheets actions**: when a form's Google Sheets action still holds a
  grant from before the `drive.file` flow, the form's integrations list marks it "Reconnect needed"
  and explains, in English and Dutch, that new responses are held back until it is reconnected. The
  "Reconnect Google Sheets" button opens the usual connect flow (keeping the sheet title); the
  builder asks `GET .../actions/{action_id}/reconsent` when the action is listed. Nothing changes
  for actions that do not need it.
- Form builder: themes are picked from a gallery of thumbnails that show the form's
  own first question in each saved theme and preset, with arrow-key selection and a
  live preview on the canvas. A contrast guard checks the theme's own colours against
  WCAG AA (text 4.5:1, controls 3:1), names each failing pair with its ratio and
  offers the nearest passing colours in one click. A theme that fails can't be saved
  on the Themes page or published from the builder; saved themes that fail are marked
  "Hard to read".

### Changed

- `python -m backend.migrate jobs-sweep` (and the same command of `auth.migrate` and
  `googleform.migrate`) no longer needs a `MONGO_URI`: the migration tooling opens MongoDB only
  for the commands that read it (`preflight`, `backfill`, `verify`, `reconcile`, `status`,
  `resolve-outbox`), and those say so and exit 2 when none is set. `deploy.sh` no longer gives the
  sweep it runs after the 4.1 roll a placeholder `MONGO_URI`.
- The AI assistant and the MCP server now treat a form's free-text retention wording
  (`retentionText`) as an internal note that respondents never see, instead of the retention
  period; the assistant's change report calls it "internal retention note". The API
  and SDK documentation say the same: respondents see only the period the form enforces.
- The admin task runner is no longer handed `DB_WRITE_MODE__RESPONSES` (a per-group write mode of the
  retired dual-run cutover); an operator value for it is ignored.
- Admin portal tasks: the confirmation page before a real run now says that it changes data and shows
  the counters of the latest dry run with exactly the same parameters (who asked, when it finished, and
  a note when it is more than 24 hours old).
- The backend keeps its AI data in Postgres only: AI preference memories, AI chat sessions and
  insights, workspace AI profiles, the MCP audit log, AI form prompts and the public API's
  `Idempotency-Key` records. A `DB_READ_SOURCE__ai` or `DB_WRITE_MODE__ai` setting other than
  `postgres` now stops the backend from starting and names the setting: remove it.
- The backend keeps form actions in Postgres only: the actions and each workspace's copy of an
  action with its credentials. A `DB_READ_SOURCE__actions` or `DB_WRITE_MODE__actions` setting
  other than `postgres` now stops the backend from starting and names the setting: remove it.
- The backend and the admin task runner treat the Google Forms integration's data as Postgres only,
  as the integration itself does. In `GOOGLE_FORMS_IMPORT=off` the credential purge of a deleted
  account runs in the database whatever `DB_WRITE_MODE` says. The keyset tasks and
  `scripts/rotate_response_keyset.py` take Postgres as the store the integration writes and no
  longer read `DB_WRITE_MODE__GOOGLE`; the task runner's compose entry for it is gone, and
  `keyset.drop_old` with `mongo_retired` needs only `DB_WRITE_MODE` and
  `DB_WRITE_MODE__RESPONSES` on `postgres`.
- The settings inventory lists `DB_SHADOW_READ_SAMPLE` as read by the backend only, and notes that
  the auth service and the Google Forms integration accept `DB_READ_SOURCE` / `DB_WRITE_MODE` set to
  `postgres` only.
- Template listings read the title of the workspace a template was imported from through the
  workspace repository instead of a Mongo join, so `DB_WRITE_MODE__identity=postgres` no longer
  requires the forms group to have left Mongo first.
- The backend keeps its identity data in Postgres only: workspaces, members, invitations, API keys,
  email domains, single sign-on connections, SCIM directory sync, sessions and user tags. A
  `DB_READ_SOURCE__identity` or `DB_WRITE_MODE__identity` setting other than `postgres` now stops
  the backend from starting and names the setting: remove it. The backend no longer creates the
  Mongo index on `workspace_users`, and `python -m backend.membership_duplicates` checks Postgres
  only (`python -m backend.migrate preflight` reports duplicates in a 4.0 database).
- Response and deletion-request listings read a form's title and the user who imported it through
  the forms repositories instead of a Mongo join, so `DB_WRITE_MODE__forms=postgres` no longer
  requires the responses group to have left Mongo first. The reverse join is now declared: while
  the forms group still reads from Mongo, the responses group must keep writing Mongo.
- The backend keeps its forms data in Postgres only: forms and their published versions, the links
  of forms to workspaces, templates, media libraries, workspace consents and PDF imports. A
  `DB_READ_SOURCE__forms` or `DB_WRITE_MODE__forms` setting other than `postgres` now stops the
  backend from starting and names the setting: remove it. The backend no longer creates the Mongo
  index on `workspace_forms`; a 4.0 database's forms are imported with
  `python -m backend.migrate --group forms backfill`.
- The response tools (admin tasks and scripts) read the forms' workspace links from Postgres. Until
  the forms import is complete (a finished `workspace_forms` backfill that skipped nothing, with no
  newer link in Mongo; or every Mongo link in Postgres) their writing runs refuse with
  `forms_import_incomplete`, and so does `auth.resolve_case_duplicate_accounts`; read-only runs only
  warn. The task runner's data role now reads `collection`, `state`, `last_id` and `skipped` of
  `app.migration_progress` (`postgres/ensure-admin-roles.sh`).
- Form and media search and the response filters match the typed text literally, ignoring case,
  instead of as a regular expression.
- The backend keeps its responses data in Postgres only: form responses and their deletion
  requests, responders and tags, and responder groups. Every backend group is now served from
  Postgres, so the backend and its job worker no longer use Mongo. A
  `DB_READ_SOURCE__responses` or `DB_WRITE_MODE__responses` setting other than `postgres` now stops
  the backend from starting and names the setting: remove it (`DB_WRITE_MODE__RESPONSES` left empty
  is fine). A 4.0 database's responses are imported with
  `python -m backend.migrate --group responses backfill`, and the backend refuses to start while a
  responses collection in Mongo has documents that were never imported. Answers stay encrypted as
  stored; nothing about them is decrypted, logged or queried by the repository.
- The auth service keeps accounts in Postgres only and no longer connects to MongoDB; it needs
  `DATABASE_URL` and refuses to start without it. A `DB_READ_SOURCE`, `DB_WRITE_MODE`,
  `DB_READ_SOURCE__auth` or `DB_WRITE_MODE__auth` setting other than `postgres` now stops it from
  starting and names the setting: remove it. `MONGO_URI` and `MONGO_DB` are read only by the
  import from 4.0 (`python -m auth.migrate`).
- The Google Forms integration stores its data in Postgres only: the Mongo credential store and the
  routing between the two stores are gone, and the service never connects to Mongo (`MONGO_URI` and
  `MONGO_DB` are read only by `python -m googleform.migrate`, which imports the 4.0 data). It needs
  `DATABASE_URL`, and refuses to start while `DB_READ_SOURCE`, `DB_WRITE_MODE` or their `__google`
  overrides name anything but `postgres`; remove them or set them to `postgres`. The Google Forms
  routes now read the signed-in user's credential through the same Postgres store as the rest of
  the service.
- Background jobs run on the Postgres job queue by default (`JOBS_BACKEND` is now `postgres`): account
  deletion, scheduled response deletion, action runs, form imports, and the credential purge and Google
  grant revocation that exist on the queue only. Set `JOBS_BACKEND=temporal` (or
  `JOBS_BACKEND__<job>=temporal`) to keep a job kind on the Temporal workflows. Upgrading: a stack that
  never set `JOBS_BACKEND` (the deployment compose file does not) switches to the queue at once, so the
  `jobs-worker` service must be running; run `python -m backend.migrate jobs-sweep --backend postgres` at
  the upgrade so that every scheduled response deletion is on the queue, and keep the Temporal worker until
  the Temporal schedules and workflows already in flight have run.
- The actions executor follows the same default: without `JOBS_BACKEND` it consumes the Postgres queue and
  needs `DATABASE_URL` (the jobs role's URL); it now exits at start naming that setting when it is empty,
  instead of failing on the first connection. Before updating its image, set its `DATABASE_URL` or
  `JOBS_BACKEND=temporal`. A response whose deletion cannot be queued is logged and left to
  `jobs-sweep`, no longer a failed submission.
- The admin tasks and the break-glass scripts (`responses.check_undecryptable`, `responses.backfill_workspaces`,
  `google.purge_unencrypted_credentials`, the `keyset.*` tasks, `scripts/rotate_response_keyset.py`,
  `scripts/check_undecryptable_values.py`, `scripts/backfill_response_workspaces.py`) cover Postgres alone and
  never connect to Mongo. `stores: postgres` is the default (`auto` means the same); `mongo` and `both`
  are refused with `store_retired`. No write mode is read any more. `keyset.drop_old` and
  `rotate_response_keyset.py drop-old` need the signed `mongo_retired` statement (`--mongo-retired`)
  and refuse with `store_retired` without it; they also refuse with `import_incomplete` until the import
  from 4.0 is over (no `MONGO_URI` on the runner, no unfinished backfill in `migration_progress`), so a
  later backfill cannot bring in a value on a key that was dropped. `google.purge_unencrypted_credentials`
  applies the same rule: it refuses an apply until the import is over, since running it again would copy
  the rows still held in Mongo back. A data role that cannot read `migration_progress` refuses
  (`import_state_unreadable`): re-run `postgres/ensure-admin-roles.sh`, which now grants the task
  runner's Google role a column `SELECT` on `google.migration_progress`. A store with no record at all
  cannot be told apart from one never imported, so confirm that the 4.0 import ran (or that the stack
  never had Mongo) before the purge or the key drop; `drop_old` checks again right before it writes.
  The task runner connects to Mongo never; it reads `MONGO_URI` only to refuse in these cases.
- `python -m backend.scim` and `python -m scripts.seed_flow_templates` connect no Mongo; the Google Forms
  integration keeps its credentials as plain records and no longer sets up Beanie at startup.
- **`verify` and `reconcile` leave the Postgres-only groups alone**: without `--group` they skip
  `refdata`, `analytics`, `ai` and `actions` and say so; `--group` (or `--collections`) naming one
  exits with code 2 and names it. The verified marker covers the other groups. `reconcile
  --direction postgres->mongo` checks each group's effective write mode (the backend's own flags,
  where a Postgres-only group is always `postgres`) instead of the global `DB_WRITE_MODE`.
- The `mongo-seed` job (deployment and local compose) no longer writes the allowed origins or the
  Google Forms provider to Mongo; it only removes the old `seeduser` account. Collections an earlier
  release seeded are left for the import. Local development seeds Postgres instead
  (docs/DEVELOPERS_GUIDE.md).
- `python -m backend.seed_refdata` refuses an `--origin` that is not an origin
  (`http(s)://host[:port]`) and stores it the way browsers send it. Without `--origin` it seeds the
  localhost ports only while `API_CLIENT_URL` is a local address, else that URL's origin.
- The compose stack runs without MongoDB. A new install never starts it and stores no
  `MONGO_URI`; the backend and the jobs worker default to Postgres for every group.
  MongoDB starts only under the new `legacy-mongo` compose profile.
- `./deploy.sh` upgrades a 4.0 stack whose data is still in MongoDB by importing it first.
  It stops the services, runs preflight, backfill and verify for auth, the Google
  integration and the backend, and stops before any service starts if a check fails,
  printing the counts. On success it clears `MONGO_URI`, records
  `BC_LEGACY_MONGO_IMPORTED` in `.env`, and stops MongoDB. The Mongo volume is kept.
  Stacks that were already imported skip this step.
- MCP clients now see why a publish was refused: the `publish_form` tool lists each
  problem as `code: message`, one per line, instead of an empty error.
- A template can no longer be made from a form imported from Open Formulieren while its import still
  "needs review": the request is refused with the same explanation and link to the import report as
  publishing, and works once the import is marked as reviewed. Duplicating such a form as a draft is
  unchanged.
- A form imported from Open Formulieren can no longer be published while its import still "needs
  review". Publishing from the builder, the API and the MCP server is refused with a clear message
  and a link to the import report; once the import is marked as reviewed, publishing works. Copies of
  such a form carry the mark too, and the mark can be cleared whether or not the import is switched on and
  whether or not its report still exists. The report's note and the builder's Publish button say so, in
  English and Dutch.
- The Open Formulieren import report now says what became of an address question: it became five short
  text questions and is not looked up from the postcode and house number (English and Dutch).
- A new form is no longer published while its workspace has no title, because respondents see that
  title as who receives their answers. Publishing from the builder, the API and the MCP server is
  refused with a clear message; workspace admins get a way to set the title right there, others are
  told to ask one. Forms that already exist (and forms that are already live) publish and republish
  as before.
- **Upgrade note:** the backend refuses to start without `RESPONDENT_IDENTITY_KEY`, a new secret of at
  least 32 random bytes (`openssl rand -hex 32`; hex or base64). A new compose stack gets one from
  `bootstrap-keys`; a stack that upgrades sets it once and keeps it, because a different key makes every
  stored anonymous identity unmatchable. See `docs/respondent-identity.md`.
- Respondent forms: star ratings and number scales are now radio groups, named by their question. Arrow keys,
  Home and End choose a value, and so does a digit key (while focus is in the scale), without moving on to the
  next question. The chosen number carries a check mark and a star rating shows its value in words ("4 of 5"),
  so a choice never shows in colour alone. Choosing in any option list or scale grows its mark in gently, and
  not at all when the respondent prefers reduced motion.
- Google Sheets action: with `GOOGLE_SHEETS_OAUTH=backend`, a stored credential granted before
  `drive.file` (full Drive access) is no longer used. On its next use the action's run is skipped
  and counted, the action is marked `needs_reconsent`, and the workspace's billing owner gets one
  mail (English or Dutch) asking to reconnect Google Sheets. `python -m backend.sheets_legacy`
  counts the actions concerned (read-only).
- Google Sheets action: with `GOOGLE_SHEETS_OAUTH=backend`, reconnecting an action that held a
  grant from before `drive.file` stores the new credential and clears its reconnect marks in one
  write, removes every stored copy of the old credential, and revokes the old grant at Google. A
  failed revocation never blocks the new grant; a `revoke_google_grant` job retries it hourly for
  two days (`JOBS_BACKEND__revoke_google_grant=postgres`) and shows in the integrity monitor when
  still pending after a day. An old grant issued to the sign-in client itself is deleted but not
  revoked, since revoking it would end the new grant too.
- auth allows one account per email address ignoring case (database revision `0005`). An
  instance that already holds accounts whose emails differ only in case refuses the migration,
  naming only the counts, and nothing is merged automatically: check and resolve them before
  upgrading (docs/postgres-cutover-runbook.md, "Accounts whose emails differ only in case").
  `python -m auth.migrate preflight` counts them too.
- `deploy.sh` now prints the names (never the values) of the settings it copies into the
  webapp's and the Temporal worker's env files and of the worker's two keys in `.env`,
  so an operator can see what moved.
- **Upgrade note (mail):** mails no longer show the workspace as sender or in the subject. The
  sign-in code, invitation and submission-update mails ("Update on your submission" included) are
  sent in the instance's name (`ORGANIZATION_NAME`) with fixed subjects; the workspace, form and
  inviter appear in the body only. Tell your users if they filter or search their mail by workspace
  name. The one exception is a respondent's copy sent by an action through the workspace's own SMTP
  server, where the workspace really is the sender.
- **Upgrade note (self-hosting, mail images):** a workspace's logo in the sign-in code mail (and an
  inviter's avatar from your storage in the invitation) is shown only when its address starts with
  one of `MAIL_IMAGE_URL_PREFIXES` (auth; admin portal settings, mail section; comma-separated).
  The default is the hosted Wasabi bucket's `public/` prefix, so a stack on other storage must set
  it to its own public storage, `<AWS_PUBLIC_URL or AWS_ENDPOINT_URL>/<bucket>/public/`; otherwise
  those mails show the workspace's initial instead of its logo.
- **`auth.migrate preflight` names the size of the case-variant email problem.** Besides counting
  them as duplicate keys (preflight fails), it reports `case_variant_keys` (distinct emails held
  by more than one account, ignoring letter case) and `case_variant_documents` (the accounts
  involved), with a warning that backfill stops `users` on the first one. Counts only, never an
  email or an id.

### Removed

- **Typeform** (services): the Typeform sign-in (always refused, since its email is not verified) and its
  settings are gone. `/auth/{provider}/basic` takes Google only, and the import and proxy routes no longer
  accept `typeform`. Forms and responses imported from Typeform stay readable as ordinary forms. The
  `TYPEFORM_*` settings are retired: values left in an env file or the settings store are ignored and no
  longer reported. A stored `typeform` provider row is no longer offered, read or called (the OAuth
  callback and every provider lookup refuse it), so account deletion no longer depends on the Typeform
  service. The row itself stays in `forms_plugin_configs` and is pruned with the other Typeform data later. The keyset tasks accept and ignore `typeform_acknowledged`
  and no longer wait for a Typeform heartbeat.
- **Typeform** (deployment): the `integrations-typeform` compose service, `.env.typeform`, the
  `TYPEFORM_*` lines of `.env.deployment.example` and the Typeform seed row are gone.
  `./deploy.sh typeform` and `./deploy.sh both` still work, with a warning, and start the stack
  without Typeform (with Google Forms for `both`); `settings-prune` ignores `--typeform` and
  `--no-typeform`. `deploy.sh` warns when an `integrations-typeform` container from an earlier
  release still exists and never removes it; existing `.env.typeform` files are left alone.
- The compose file no longer sets `DB_READ_SOURCE` or `DB_WRITE_MODE` on the backend, the jobs
  worker or the task runner: Postgres is the only store, and the task runner reads no write mode.
  A line for either (or a `__<group>` override) left in `.env.deployment` now reaches the
  services, which refuse any value but `postgres`; `./deploy.sh` refuses such a line before it
  starts or changes any container or data, naming the setting and never its value. Remove the line
  or set it to `postgres`.
- The Brevo marketing tracker is gone: sign-ups, upgrades and other platform events no longer send
  an email address to a marketing tool, and account deletion no longer calls Brevo to erase a
  contact (the one-off `python -m auth.brevo_contacts` command is removed too). The optional event
  webhook (`EVENT_WEBHOOK_URL`) stays and carries the event type and user id only.
  `BREVO_TRACKER_KEY`, `BREVO_TRACKER_API_URL` and `BREVO_CONTACTS_API_KEY` can be dropped from
  deployments; leaving them set is harmless (they are ignored, as are stored rows for them).
- The Sentry error reporter is gone from the backend and auth services (and its unused setting
  from the Google Forms service): no error report leaves for a third party any more.
  `SENTRY_DSN` and `SENTRY_DEBUG` can be dropped from deployments; leaving them set is harmless
  (they are ignored, as are stored rows for them).
- Temporal is no longer part of the compose stack: `docker-compose.deployment.yml` has no `temporal`,
  Temporal database (`postgresql`) or Temporal `worker` service, `deploy.sh` no longer starts them,
  generates `BC_TEMPORAL_DB_PASSWORD`, writes the worker's `API_KEY` / `AES_HEX_KEY` copies to `.env` or
  creates `.env.worker`, and `.env.deployment.example` no longer lists the worker's settings. Background
  work runs on the Postgres job queue (`jobs-worker`). On a stack from before 4.1, `deploy.sh` retires
  Temporal after the new release is up: it puts every scheduled response deletion on the job queue
  (`backend.migrate jobs-sweep`), waits up to `BC_TEMPORAL_DRAIN_SECONDS` (default 300) until Temporal runs
  no workflow, then removes the three containers and keeps the `temporal-postgres-data` volume (a rollback
  to 4.0 uses it; remove it with `docker volume rm` once 4.1 has run well). With workflows still running,
  or Temporal unreachable, the deploy stops with the stack on 4.1 and the old containers untouched; run it
  again later, or `BC_TEMPORAL_DRAIN=skip ./deploy.sh` to remove Temporal without waiting. A
  `JOBS_BACKEND` or `JOBS_BACKEND__<job>` set to `temporal` in `.env.deployment` is refused before anything
  changes. A leftover `.env.worker` is no longer read and is kept.
- `./deploy.sh typeform` and `./deploy.sh both` are refused (exit code 2) before anything
  changes. Use `./deploy.sh` or `./deploy.sh googleform`.
- The code that ran 4.0 on two stores is gone. The services have no routing between Mongo and
  Postgres, no mirror writes, no shadow reads and no Mongo connection of their own, and Beanie is
  no longer a dependency of the images (it remains a test-only dependency of the import's
  tests). `DB_SHADOW_READ_SAMPLE` and `DB_MIRROR_TIMEOUT_MS` are read by nothing now;
  `DB_READ_SOURCE` and `DB_WRITE_MODE` (and their `__<group>` overrides) are read only to refuse a
  value other than `postgres`, as before. `GET /persistence/status` (admin) no longer reports
  routing counters or an outbox backlog: it shows the jobs backends in effect, whether Postgres
  answers, and that Mongo is not used. The import from 4.0 (`python -m backend.migrate`,
  `auth.migrate`, `googleform.migrate`: backfill, verify, reconcile, status, resolve-outbox,
  jobs-sweep) and the startup check for unimported Mongo data are unchanged.

### Fixed

- Account deletion no longer fails, or leaves the user's stored Google credentials behind, when the Google
  Forms service is off, unreachable, slow or failing. The account, its sessions and its workspace data are
  erased first. Then the service deletes the stored credentials, and in `GOOGLE_FORMS_IMPORT=on` and
  `readonly` it revokes the grant at Google first. When that fails, or in `off`, a retryable
  `purge_provider_credentials` job is queued (procrastinate, `JOBS_BACKEND__purge_provider_credentials=postgres`;
  hourly for two days, the email encrypted in its arguments). In `off` the job erases the rows through
  `google.purge_user_credentials(user_id, email)` (google revision 0005): a `SECURITY DEFINER` function owned by
  the Google schema's role, which deletes only the rows matching both the user id and the email, records
  tombstones and returns a count. EXECUTE is granted to the backend's role only. Mongo and dual stacks rely on
  the service. A purge that is still pending a day after it was queued, or failed (or a deletion job in that
  state), is shown by the admin portal's integrity monitor and mailed to the admins once
  (`CREDENTIAL_PURGE` / `overdue`, through `admin.credential_purges_overdue()` from
  `postgres/ensure-admin-roles.sh`). If the purge can't be queued at all, the deletion job fails after the
  erasure and is retried: on procrastinate the integrity monitor reports it, on Temporal (the default) it
  shows in the Temporal UI and the backend's error log only. A disabled Google provider is purged too. The
  Google Forms service's erase is now `POST /google/oauth/credentials/erase` with the user id and email in the
  JSON body (the `DELETE /google/oauth/credentials` query-string form is removed), so no URL or access log
  carries the email. The auth service's account delete uses a 30 s timeout
  instead of 20000 s.
- The admin task runner no longer refuses its tasks with `write_mode_unknown` on a fresh stack that
  sets no `DB_WRITE_MODE`: an unset write mode is now the services' own default, as for the
  services themselves. A value that is not a write mode is still refused.
- Two edits of one response made at the same time, two filings of the same deletion request, two
  staff members closing one request, and two saves of one responder group, one tag title or one
  responder now apply one after the other instead of overwriting each other: a repeated filing is
  refused as "already exists", and a request closed by someone else meanwhile answers 409.
  Completing a deletion request while another staff member declines it deletes nothing and
  answers 409. A wait for a record another write is holding, past the lock timeout, answers 409
  `busy` instead of a server error.
- A new stack deployed with `deploy.sh` gets its reference data in Postgres, where the API reads it:
  the allowed origins (CORS and the post-sign-in redirect) and the Google Forms provider are seeded
  once by `python -m backend.seed_refdata`, after the migrations and before the services start.
  Until now a new stack had no allowed origins. The origins are the web app's public addresses
  (`HTTP_SCHEME` with `DASHBOARD_DOMAIN` / `FORM_DOMAIN`); a stack without them is taken for a
  local one and gets the localhost ports. An upgraded stack is never seeded: it imports its
  reference data from Mongo.
- The respondent progress bar now fills as much as "Page x of y" says: the welcome and ending pages no longer
  count as steps (the first of three pages read 40%, and the last page never filled the bar). A page
  that ends the form early, where the header says "Last page", now fills it.
- With `GOOGLE_FORMS_IMPORT=readonly` or `off`, the New Form page no longer opens the Google import
  dialog for a `?modal=true` link, and the "authorize Google" view says why the connection is not
  offered instead of sending the user to an authorization the backend refuses.
- An email address is one account whatever its case: signing in with a code or with Google as
  `Jane@Example.com` reaches the existing `jane@example.com` account instead of creating a
  second one (single sign-on and directory sync already matched this way, with one lookup
  less now). The account keeps the address as it was first written.
- Admin task `auth.resolve_case_duplicate_accounts` no longer refuses every run with
  `backend_unreachable`: the runner requested the API's routes with a trailing slash, which the
  API answers with a redirect the runner does not follow. It now requests their exact paths.
- Admin task `auth.resolve_case_duplicate_accounts`: a refused run now says why. The runner
  refuses with `backend_unreachable` (connection or timeout only), `backend_route_missing`
  (404), `backend_redirect` (3xx, never followed), `backend_error` (5xx or another status) or
  `backend_bad_reply` (not the expected JSON), and logs the HTTP status. When the API's call to
  the auth service fails, the internal admin-task routes answer 502 with a stable code instead
  of passing auth's status through, and the run refuses with `auth_unreachable`,
  `auth_key_refused` (the backend's `AUTH_INTERNAL_NOTIFY_KEY` does not match auth's),
  `auth_misconfigured` or `auth_error`; an account deletion that cannot be started (Temporal or
  the jobs worker down) refuses with `deletion_unavailable` instead of `backend_key_missing`.
  The admin service guide has a troubleshooting table for these codes.
- Dutch dashboard: the whole dashboard and the form builder now address people with "u" and "uw"
  (the large majority already did; the remaining "je" and "jouw" strings are changed). The respondent
  forms keep "je". The form menu and the forms toolbar are translated (Dupliceer formulier, Maak
  QR-code, Nieuw formulier, Formulieren zoeken), "Openen" has its capital, and the forms count and
  the Open Formulieren download note use proper singular and plural forms instead of "item(s)". A
  workspace without a title no longer shows its internal id on the form's privacy strip, in the
  builder and on the response pages: it shows "Uw werkruimte" / "Your workspace" for the team and
  "de eigenaar van dit formulier" / "the owner of this form" for respondents. The Dutch dashboard
  texts for a few settings keys that were named differently from the English ones now match.
- The dashboard's "more" (three dots) menu on group members, a group's forms, groups and a form's integrations
  is now a button that can be reached and opened with the keyboard (Enter, Space or Arrow Down; Escape closes it
  and returns focus), and screen readers announce it as "More actions for <item>". A form's integration on/off
  switches are named "Turn <integration> on or off", and the switches in a form's settings are named and
  described by their row. The members table and response menus name what they act on, the form card's actions
  show on keyboard focus as well as on hover, and the custom domain menu no longer nests a button in a button.
- `deploy.sh` no longer leaves a copy of your secrets in the system temporary directory when it is
  interrupted (Ctrl-C, `kill`, a closed terminal). `settings-prune` copies `.env` and `.env.deployment` there
  for its container, and `settings-env-export` writes the exported values there. Both, and the other steps
  that edit a copy of `.env` or `.env.deployment`, now remove their scratch files on every way out, and
  stop their container first. A `kill` sent to the script alone now ends it at once instead of after the
  container.
- `deploy.sh` no longer stores the stack's own local MongoDB address in the settings
  store when the operator set a `MONGO_URI` of their own in `.env` or `.env.deployment`
  (an external MongoDB). A `MONGO_URI` that only the root `.env` holds, which no
  service reads, now stops the upgrade before any service is stopped, with the line to
  move to `.env.deployment`.
- Dutch wording: form menu and import report buttons are infinitives with the object first ("Formulier vastzetten", "Openen in de editor"), the registration answers list and the relative time on form cards ("4 uur geleden") are no longer English in Dutch, and the Open Formulieren import report explains why a variable was or was not carried over as a calculated question.
- Request validation errors no longer mangle ordinary words: a short submitted value (3 to 7
  characters) that only occurs inside a longer word of a validator's message ("mat" in "format") is
  left alone. Longer values, and any value in quotes, are still removed wherever they occur, and the
  removal now costs little on very large inputs.
- The actions executor starts again with `JOBS_BACKEND=postgres` (the default from 4.1). It crashed at start with
  `ImportError: no pq wrapper available`: its slim image has no libpq, so the Postgres queue driver
  (`psycopg`) now ships its bundled copy (`psycopg[binary]`).
- Respondent forms in another language than the page now mark more of the
  creator's own text with the form's language, so screen readers pronounce it
  correctly: the start button's wording, a repeating group's item heading and
  a picture's description.
- Re-sending a pending invitation from a member's menu asks for the mail in the browser's
  language (Dutch or English), like the resend on the invitations list; `POST
  /workspaces/{id}/members/invitations/{token}/resend` takes the same optional `locale` as a new
  invitation.
- "Verify email" on a workspace's My submissions page keeps the respondent's language, so the
  sign-in code mail comes in Dutch when the portal is in Dutch.
- Form builder plain-language tips: a dismissed tip stays dismissed when another tip is dismissed
  later, even if its text was not on screen at the time. A dismissed long-sentence tip no longer
  hides a different long sentence that takes its place. Dismissed tips are remembered by a short
  fingerprint instead of the question's own words, and entries stored in the old format (which held
  question text) are removed from the browser's storage on the next visit. A question title no
  longer points screen readers at tips that are not on the page.
- The privacy panel and the ending page now state one retention period, the one
  the form actually enforces. A creator's own retention note is no longer shown
  beside it, where it could contradict it ("No fixed period" next to "kept for 6
  months"). The builder's trust settings drop the free-text note field.
- `GET /providers` gives a platform admin each provider's `importMode` too (it was left out for
  them only), so the dashboard offers Google Forms imports to a platform admin the same way as to
  everyone else in read-only mode.
- Responder portal: a deletion request for a response submitted without sharing an email address
  (the default) now shows on that respondent's Deletion requests page, with its status. It was
  filed and handled, but the list matched requests by address only, so the respondent never saw
  it. Such requests are matched by the same one-way identity hash the response carries; no address
  is stored, other respondents never see them, and My submissions still does not list anonymous
  responses.
- A respondent's own submissions and deletion requests lists no longer carry the id of the staff
  member who imported the form (`formImportedBy`).
- Respondent forms: moving to another page (Start, Continue, Back, submitting) now takes keyboard
  focus to the new page ("Page x of y" on a question page, the title on the welcome and ending
  pages), so keyboard users carry on from there and screen readers announce the new page. Before,
  focus fell back to the top of the document. After choosing an answer, the move to the next
  question no longer takes focus once the respondent has moved on, so it can't pull focus onto
  a page that is closing.
- Respondents get their sign-in code mail in their own language: the sign-in page asks for the
  code (and a resent code) in the respondent's language, the one the form or portal is shown in
  (`?lang=`, their choice, else the browser's), and the respondent sign-in links from forms and the
  portal carry it.
- Responder portal: a submission's own pages ("My response", "Privacy & deletion", the deletion
  request dialog), the form cards and the My submissions and Deletion requests lists are now in
  Dutch for Dutch respondents, dates included, and keep `?lang` on their links. Each portal page
  has one main heading with the others in order below it, and every part of the page is in a
  landmark. A submission's page now shows a declined deletion request as "Not deleted" instead of
  "Deletion requested · Pending", and a deletion request that fails is no longer reported as sent.
- Google Sheets action (`GOOGLE_SHEETS_OAUTH=backend`): saving an action that still holds a grant from
  before `drive.file` is refused with 409 `sheets_reconsent_required` instead of refreshing and using
  that grant. The reconnect mail to the billing owner is sent in the background, so submissions no
  longer wait for the auth service; a 422 from auth is final (marked and logged once, never retried),
  transient failures are retried, and long form and workspace titles are cut to auth's limits. The auth
  service no longer builds a reconnect link for the `.` and `..` workspace handles.
- A respondent's submission page shows the real reason a deletion request was declined (the
  single-submission endpoint now returns it, as the submission lists already did) instead of
  "other".
- Single sign-on: when it is switched on but not fully set up, the workspace
  single sign-on and directory sync pages now ask workspace admins to contact
  the instance's administrator or support team, with the setup guide as a
  secondary link for people running their own instance (English and Dutch).
- Admin portal: the Health page and the overview read a stored `SSO_ENABLED`
  text value ("true", "1", "yes", "on" in any case) the same way the services
  do, so they no longer show single sign-on as off while it is on.
- Saving a workspace theme through the API now runs the same contrast check as publishing:
  a theme whose colours fail WCAG 2.2 AA is refused with a 422 (`theme_contrast`) naming
  each failing pairing and the nearest colours that pass, so a saved theme can no longer
  make every form that uses it fail at publish. Themes already saved are kept as they are.
- `VERIFIED_DOMAINS_NAMESERVERS` takes IP addresses only (IPv4 or IPv6, comma-separated, spaces
  around them tolerated). A host name or another separator such as `;` used to make every domain
  lookup, and so every hourly re-check, fail. Now the admin portal refuses such a value, and in a
  service's environment it stops the backend and the jobs worker at start with an error naming the
  setting. A value stored earlier that isn't a list of addresses is ignored with an error in the
  log, and the system resolver is used until it is corrected.
- **Migration `verify` counts expired TTL copies when it counts.** Mongo's raw and expired
  counts are now taken together, on Mongo's own clock, and that same instant decides which copies
  the scan treats as expired in both stores, so copies Mongo's TTL monitor deletes while a run is
  in progress no longer make a clean group look different, and a host clock that is off cannot
  turn a live copy into an expired one. Counts the TTL monitor keeps changing are retried and, if
  they never settle, reported as `count_unstable` (not clean) instead of being recorded.
  `reconcile` uses the same clock.
- **Migration `verify` agrees with `reconcile`.** In collections Mongo expires by a TTL index,
  `verify` now treats an expired copy in either store as absent, as `reconcile` already did, so
  copies Mongo's TTL monitor dropped are no longer reported as `missing_in_mongo` on every run;
  the report counts them under `expired`. Only a date expires, as in Mongo: an ISO-string expiry
  is a live copy. And `reconcile` (Mongo → Postgres) no longer skips a Postgres row the
  application wrote after Mongo's copy without a trace: it keeps it and counts it as
  `newer_in_postgres`. The new `reconcile --mongo-wins` copies Mongo's version over such rows
  instead, only in the groups whose `DB_WRITE_MODE`/`DB_WRITE_MODE__<group>` is explicitly
  `mongo` or `dual`. While the Postgres-side outbox has unresolved entries (writes from a time
  Postgres was primary), no row the application wrote is replaced at all; a `mongo->postgres` run
  no longer resolves those entries (`postgres->mongo` or a clean full `verify` does).
- The workspace switcher opens a disabled workspace (one whose plan was downgraded) for its
  owners, marked read-only, so they reach its read-only dashboard without typing the URL.
  Other members still cannot switch into it.

### Security

- Admin service: the portal's database role can delete a service heartbeat only when it is older than
  7 days and its service has reported nothing newer, which is exactly what the retention loop removes
  (a database trigger, admin migration 0019). A stolen portal credential can no longer erase live
  heartbeats, which the keyset checks and the integrity monitor read.
- Workspace settings changed field by field (AI consent, single sign-on enforcement and default role,
  custom-domain status) are written atomically in Postgres: two changes made at the same time both
  stay, so a concurrent save can no longer switch AI back on without consent or turn off required
  single sign-on. Removing an invitation and disabling the other SSO connections of a workspace are
  atomic too.
- **Auth and the Google Forms integration refuse to start while Mongo holds data that was never
  imported into Postgres.** The backend already did; an upgraded stack whose import had not finished
  would have started auth on an empty or partial `auth.users` and created new accounts for emails
  that already have one, and the Google integration on empty credential and form tables. Each
  service now checks its own collections at startup, after the schema check: a collection with
  documents in Mongo whose import is not finished stops the start (a recorded backfill that is not
  `done`, whatever rows it copied; or no backfill recorded and no row in Postgres), naming the
  collection, its count and the command (`python -m auth.migrate --group auth backfill`,
  `python -m googleform.migrate --group google backfill`), never a value. Mongo is not contacted
  without `MONGO_URI`; a `MONGO_URI` that is set but cannot be read refuses the start. The shared
  escape `DB_DISCARD_UNIMPORTED_MONGO_DATA` (`all`, or the service's group; other services' groups are
  ignored, so one environment file serves the stack) starts anyway, logged as a warning on every
  start. Mongo is asked with bounded waits, and a stalled or unreadable Mongo refuses the start
  without putting its address in the log. The backend gets the same stricter check: an interrupted
  import with some rows already copied no longer passes for a finished one. The Google integration's `MONGO_URI` is now also read from the settings
  store, as the other services'. See "Upgrading to 4.1" in `docs/postgres-cutover-runbook.md`.
- The API's key-only internal routes (the data task runner's admin-task routes and the Temporal
  worker's and actions executor's job routes) are no longer reachable through the public
  ingress. The backend serves them on a second, never-published listener (`API_INTERNAL_PORT`,
  8001) and answers 404, before any key is checked, to a request that carries proxy headers. The
  admin-task routes answer on the internal listener only; the worker routes still accept direct
  requests from private addresses on port 8000 until `API_INTERNAL_ROUTES=internal_port` is set.
  Operators: point the worker's `SERVER_URL` (and, outside `deploy.sh`, the task runner's
  `ADMIN_TASKS_BACKEND_URL`) at `http://backend:8001/api/v1`, never publish port 8001, and make
  your proxy add `X-Forwarded-For`. Then set `API_INTERNAL_ROUTES=internal_port`: a Swarm or
  ingress-mesh stack, and any stack whose port 8000 is reachable from outside, must, because
  `direct` lets through outside callers whose address a proxy, Docker's userland-proxy or the
  ingress mesh rewrites to a private one (the backend warns at startup while it is `direct`).
  TODO for 4.1: make `internal_port` the default (docs/admin-service.md, "Internal routes").
- The identity that ties an anonymous response to its respondent is now a keyed hash
  (`v2:` + HMAC-SHA256 under a new `RESPONDENT_IDENTITY_KEY`) instead of an unsalted MD5 of the email
  address, so knowing an address no longer lets anyone link its "anonymous" responses. Stored values
  convert in one idempotent, resumable pass that needs no address (run at every API start, or by hand
  with `python -m backend.identity_rekey`); matching refuses any value that is not `v2:`.
- A workspace API key revoked while a request using it was in flight stays revoked: recording the
  key's last use now changes only that field, and only while the key is not revoked, instead of
  saving the request's copy of the whole key (which could set it back to not revoked). Such a request
  is refused.
- Actions and Google Forms: Google access tokens are refreshed only at Google's token endpoint
  (the configured `GOOGLE_TOKEN_URI` in the Google Forms service; in the actions executor,
  Google's documented endpoints). The token address stored inside a credential is no longer
  trusted, so a forged credential cannot make either service send its client secret and refresh
  token to another host. Stored credentials are unchanged.
- Answer patterns are no longer evaluated by the respondent's browser. The server
  matches them with RE2 in linear time, but the form also tested them in the browser
  with a backtracking engine, where a pattern such as `^(a+)+$` could freeze a tab on
  one unlucky answer. The browser now checks only the built-in formats and "whole
  numbers only"; a custom pattern is checked when the answer is submitted, and the
  respondent is taken back to the question with the message. A pattern RE2 cannot
  use (a lookaround, a backreference, a mistake) is now refused when a form is saved,
  through the builder, the API, the AI assistant and the Open Formulieren import
  (the import lists it as not carried); patterns already stored are kept.
- Actions: the respondent's copy of a response keeps the workspace's title as the sender's name and
  the form's title in the subject only when it goes through the workspace's own SMTP server, from
  the address the workspace configured (both set on the workspace or the form). Through the
  action's defaults, which the instance's administrators set, it no longer carries a workspace's
  name. Every From name and subject an action mail gets, custom actions' included, is folded to one
  line (line breaks and control characters become spaces, invisible formatting characters are
  dropped) and capped at 78 and 120 characters, so a title can no longer add mail headers.
- Someone else's submission is "not found" to a signed-in respondent: `GET` and `DELETE`
  `/workspaces/{id}/submissions/{submission_id}` answer 404, as for a submission that does not
  exist, to a caller who neither submitted it nor holds any permission in the workspace (it was
  403, which told them the id was real). Workspace members keep their answers.
- Single sign-on: Polis no longer shares one network with all its callers. The SSO overlay gives
  the backend, the jobs worker and auth each an internal network of their own with Polis, and
  Polis's internet egress goes over a network of its own with a pinned subnet
  (`POLIS_EGRESS_SUBNET`, default `172.30.78.0/29`). Local development runs Polis with its own
  Postgres instead of joining the local stack's network (the old `polis` database in
  `app-postgres` is no longer used). Before enabling SSO on a hosted stack, filtering Polis's
  egress to private, link-local and loopback addresses is now a required step: see "Polis egress"
  in `docs/sso.md`; `deploy.sh` reminds you when SSO is on.

## [4.0.14] - 2026-10-26

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations, roles, SQL or new settings,** and no compose change.
- **This is the rollback target for 4.1.** A stack cutting over to 4.1 should run 4.0.14 or later
  first; a rollback from 4.1 then lands on code that finishes 4.1's queued erasure jobs and reads
  its SSO rows (see the cutover runbook's rollback section). After such a rollback keep
  `JOBS_BACKEND=postgres` and the backend `jobs-worker` running until no `todo` or `doing` job of
  the two erasure kinds is left.
- **Responder groups on shared forms:** an old link to a group whose workspace does not hold the
  form no longer admits anyone. The 4.0.13 notes' counts-only query (`links_to_foreign_group`)
  shows whether a stack has any.
- **Mail actions with their own SMTP:** a workspace or form that sets only some SMTP settings now
  gets its mail refused with a message naming the missing ones, instead of borrowing the
  instance's login. Set the full group (server, port, user name, password, sender) or none.
- **Rollback:** 4.0.13 can run against a 4.0.14 database; nothing is stored differently.

### Fixed

- A stack rolled back from 4.1 to 4.0.x now finishes what 4.1 left in the job queue instead
  of failing it as an unknown task. The two erasure jobs run for real: an account's stored
  provider credentials are deleted (`purge_provider_credentials`) and an old Google grant is
  revoked at Google (`revoke_google_grant`), both retried hourly for two days and logging ids
  and outcomes only. On 4.0 the purge deletes the stored credentials but does not revoke the
  grant at Google (4.1's Google service does); the provider service's request carries the
  account's email in its query string, as 4.0's account deletion does. 4.1's two periodic
  jobs (`sso_release_retry`, `recheck_verified_domains`) complete without doing anything and are not scheduled again.
- SSO connections that 4.1 marked `release_pending` (a deleted workspace's connection Polis had
  not released yet) can be read again after a rollback. They behave like disabled ones: they
  never sign anyone in, and no admin call acts on them.

### Security

- A mail action's SMTP settings (server, port, user name, password and sender) now come from one
  side only: either all from the workspace or form, or all from the instance's defaults. Before,
  a workspace that changed only the server had the instance's SMTP login sent to its own server.
  Settings an override leaves out stay empty and the mail is refused with a message naming them.
- A form held by several workspaces now carries each workspace's own responder groups only. Before,
  one workspace's form listing included the other workspace's groups (name, description and email
  pattern), and those groups also decided which respondents could open a private form in the
  other workspace. Each workspace now sees, edits and is gated by its own groups, and saving one
  workspace's groups leaves the other's linked.
- A workspace's data-subjects (responders) list now shows only that workspace's
  own responder notes and tags. When two workspaces had responses from the same
  email address, each could see the other's notes and tag names, and the row
  could appear twice. Tagging a responder now also refuses tags that belong to
  another workspace.

## [4.0.13] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations, roles, SQL or new settings,** and no compose change.
- **Cutover operators (Stage 0):** on 4.0.12 a clean full `verify` could not write the `backend`
  marker, because the groups holding TTL collections (`identity`, `analytics`) were never
  recorded. After this deploy, run a full `verify` in the `backend` container
  (`python -m backend.migrate verify`), then `python -m backend.migrate status`: it should show
  `marker: verified`. `auth` and `google` need nothing new.
- **Forms groups on Postgres:** this release is required before the forms group moves to
  `postgres_primary_dual`. Under `dual` nothing changes.
- **Responder groups:** links to another workspace's group made before this release stay listed
  on the form until its groups are saved again or the link is removed; any save drops them. To see
  whether any exist, run this read-only, counts-only query on the app database (the Postgres
  mirror, which a clean `verify` of the `forms` and `responses` groups shows matches Mongo):

  ```sql
  SELECT
    count(*) AS links_total,
    count(*) FILTER (WHERE g.id IS NULL) AS links_to_missing_group,
    count(*) FILTER (WHERE g.id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM app.workspace_forms wf
        WHERE wf.form_id = l.form_id AND wf.workspace_id = g.workspace_id))
      AS links_to_foreign_group,
    count(DISTINCT l.form_id) FILTER (WHERE g.id IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM app.workspace_forms wf
        WHERE wf.form_id = l.form_id AND wf.workspace_id = g.workspace_id))
      AS forms_with_foreign_group
  FROM app.responder_group_form l
  LEFT JOIN app.responder_group g ON g.id = l.group_id;
  ```

  `links_to_foreign_group` counts links whose group belongs to none of the form's workspaces;
  `links_to_missing_group` counts links to a deleted group, which are not listed. If either is
  above 0, a removal step follows in a later release.
- **Rollback:** 4.0.12 can run against a 4.0.13 database. Marker rows written by 4.0.13 carry two
  more count keys, which 4.0.12 ignores.

### Fixed

- **Migration `verify` records groups that hold expired TTL copies.** A clean `verify` refused to
  record a group (and so the service marker) when a collection Mongo expires by a TTL index held
  expired copies in only one store, because it still compared the raw counts. It now compares the
  live counts, without the expired copies, and the report counts those per store
  (`expired_mongo`, `expired_postgres`; `expired` stays the total). The recorded counts are the
  live ones, with the expired copies beside them. `verify` still deletes nothing.

### Security

- Forms served from Postgres (`DB_WRITE_MODE__forms=postgres_primary_dual` and beyond) no longer
  undo a change made at the same time: setting or removing a form's logo changes only the logo
  (as MongoDB's update of the logo alone does), and the builder's save, an action's secret, a
  form's workspace settings and a template's content are applied to the stored copy under its
  row lock, instead of saving a copy read before. Such a write no longer brings back a removed
  action's encrypted credentials, undoes an autosave, or stores a deleted form, form link or
  template again.
- Responder groups: a form's responder groups can only be set to groups of the form's workspace.
  Linking another workspace's group to a form, which then listed that group's name and email
  pattern with the form, is refused (404, as for an unknown group) and links nothing, even when
  the other ids in the request are the workspace's own. Groups already linked to the form may be
  sent again: on a form held by several workspaces, each sets and removes only its own groups and
  the others' stay linked, and a link to another workspace's group made before this check is
  dropped when the form's groups are saved (or can be removed on its own). A workspace's group
  listing skips a link to another workspace's form instead of failing.

## [4.0.12] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations, roles, SQL or new settings,** and no compose change.
- **Case-duplicate accounts:** 4.0.11's `auth.resolve_case_duplicate_accounts` could not reach the
  API and refused every run with `backend_unreachable`. After this deploy, run it as the 4.0.11
  notes describe:
  1. Set one fresh `ADMIN_TASKS_API_KEY` on `backend` and `task-runner`, only for the run.
  2. Check that none of the listed accounts has its own deletion pending.
  3. Run the dry run and review it, then apply.
  4. Handle the `manual` groups and any `refused` drops with the people concerned.
  5. Unset the key on both services.

  A refused run now names its cause; `docs/admin-service.md` has a troubleshooting table.
- **Cutover operators:** `resolve-outbox` is new. It is only needed after a group is rolled back
  from `postgres_primary_dual` to `dual` (Phase 2); see the runbook's "Stuck case". Stage 0 does
  not need it.
- **Rollback:** 4.0.11 can run against a 4.0.12 database; nothing is stored differently.

### Added

- `python -m <service>.migrate [--group g] resolve-outbox [--apply]`: after a group rolls back
  from `postgres_primary_dual` to `dual`, it resolves the Postgres-side outbox entries whose
  write Mongo provably holds (the same checksum for every row the entry names and every row of
  the group, in both stores), so `reconcile` and `verify` can get clean again. Rows where Mongo
  only has a later-stamped, different version (`superseded`) are kept unless the operator adds
  `--accept-superseded` after confirming Mongo's version should win. A dry run by default, it
  prints counts only; `--ids-file` writes ids to a new local file. The runbook's "stuck case"
  uses it instead of manual SQL.

### Fixed

- Admin task `auth.resolve_case_duplicate_accounts`: a refused run now says why. The runner
  refuses with `backend_unreachable` (connection or timeout only), `backend_route_missing`
  (404), `backend_redirect` (3xx, never followed), `backend_error` (5xx or another status) or
  `backend_bad_reply` (not the expected JSON), and logs the HTTP status. When the API's call to
  the auth service fails, the internal admin-task routes answer 502 with a stable code instead
  of passing auth's status through, and the run refuses with `auth_unreachable`,
  `auth_key_refused` (the backend's `AUTH_INTERNAL_NOTIFY_KEY` does not match auth's),
  `auth_misconfigured` or `auth_error`; an account deletion that cannot be started (Temporal or
  the jobs worker down) refuses with `deletion_unavailable` instead of `backend_key_missing`.
  The admin service guide has a troubleshooting table for these codes.
- Admin task `auth.resolve_case_duplicate_accounts` no longer refuses every run with
  `backend_unreachable`: the runner requested the API's routes with a trailing slash, which the
  API answers with a redirect the runner does not follow. It now requests their exact paths.

## [4.0.11] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations and no new roles or SQL.** Two new settings, both environment only, for the
  case-duplicates task:
  - `ADMIN_TASKS_API_KEY` on `backend` **and** `task-runner` (the same value);
  - `ADMIN_TASKS_BACKEND_URL` on `task-runner`. The default is `http://backend:8000/api/v1`, which
    works when `task-runner` shares a network with `backend`.

  Without the key, the internal admin-task routes answer 503 and the task refuses; nothing else
  changes.
- **Hosted deploys:** `deploy.yml` now always updates `admin`, `document-sandbox`, `jobs-worker` and
  `task-runner` with the backend image. Every stack the workflow deploys must run these four, or
  Docker Manager rejects the deploy. Delete the repository variables
  `DEVELOP_BACKEND_IMAGE_SERVICES`, `STAGING_BACKEND_IMAGE_SERVICES` and
  `PROD_BACKEND_IMAGE_SERVICES`; they are no longer read.
- **Accounts whose emails differ only in case** (they must be resolved before 4.1):
  1. Set one fresh random value (`openssl rand -hex 32`) as `ADMIN_TASKS_API_KEY` on `backend` and
     `task-runner` and redeploy those two, **only for the run**.
  2. Check that none of the listed accounts has its own deletion already pending.
  3. Run `auth.resolve_case_duplicate_accounts` as a dry run and review the decision per group:
     keep, drop or manual. Then apply.
  4. Handle the `manual` groups (two or more accounts with forms) and any `refused` drops with the
     people concerned.
  5. **Unset `ADMIN_TASKS_API_KEY` on both services** right after.

  `auth.migrate preflight` now prints `case_variant_keys` and `case_variant_documents` (a warning on
  4.0), so the count is visible at any time.
- **Account deletion and Google Forms:** deleting an account now removes only its own Google
  credentials, by user id, plus the legacy ones without a user id that carry its email. Another
  account connected to the same Google account keeps its connection.
- **Migration (cutover operators):**
  - `verify` ignores copies that Mongo's TTL index has expired, and reports them under `expired`.
  - `reconcile` (Mongo → Postgres) keeps a newer application-written Postgres row and reports it
    as `newer_in_postgres`, instead of skipping it silently. To copy Mongo's version over such rows
    while Mongo is the primary, run `reconcile --direction mongo->postgres --mongo-wins` with the
    services' `DB_WRITE_MODE` (or `DB_WRITE_MODE__<group>`) **set explicitly** in the runner's
    environment. Groups without an explicit `mongo` or `dual` are never overwritten, and nothing
    the application wrote is overwritten while the Postgres-side outbox has unresolved entries.
  - A `mongo->postgres` run no longer resolves Postgres-side outbox entries; `postgres->mongo` or a
    clean full `verify` does.
  - See `docs/postgres-cutover-runbook.md` (Phase 1 step 5, and the Phase 2 rollback step).
- **Rollback:** 4.0.10 can run against a 4.0.11 database. The new settings go unused, and the
  migration tools behave as in 4.0.10.

### Added

- **Admin task `auth.resolve_case_duplicate_accounts`** resolves accounts whose emails differ only
  in case, which 4.1 refuses to start with. Per group: accounts without forms are dropped; if one
  account has forms it stays; if none has, the one created last stays; if two or more have forms,
  those are listed for manual handling. The dry run lists every group (account ids, created time,
  forms count, decision; never an email); the apply deletes each dropped account through the
  product's own account deletion and reports the groups that remain. It needs the same new
  `ADMIN_TASKS_API_KEY` on the `backend` and `task-runner` services (docs/admin-service.md).
- **`auth.migrate preflight` counts accounts whose emails differ only in letter case**
  (`case_variant_keys`: distinct emails held by more than one account; `case_variant_documents`:
  the accounts involved), as a warning with counts only. A later release makes an email unique
  ignoring case, so these accounts have to be merged before upgrading; on 4.0 they keep working
  and preflight still passes.

### Changed

- Deploys through `.github/workflows/deploy.yml` update the services that run the backend image under
  their own stack service name (`admin`, `document-sandbox`, `jobs-worker`, `task-runner`) every time;
  the `DEVELOP_`/`STAGING_`/`PROD_BACKEND_IMAGE_SERVICES` repository variables are gone. Every stack the
  workflow deploys must run these four services. Operators: delete those repository variables after
  upgrading; they are no longer read.

### Fixed

- **Deleting an account no longer deletes another account's Google Forms connection.** The Google
  Forms integration removed every stored credential with the deleted account's email address, so
  a second account connected to the same Google account lost its connection too. It now removes
  the account's own credentials by user id, and by email only the legacy ones that have no user id.
- **Migration `verify` agrees with `reconcile`.** In collections Mongo expires by a TTL index
  (sessions, rate-limit counters, SSO states, …), `verify` now treats an expired copy in either
  store as absent, as `reconcile` already did, so copies Mongo's TTL monitor dropped are no longer
  reported as `missing_in_mongo` on every run; the report counts them under `expired`. Only a date
  expires, as in Mongo: an ISO-string expiry is a live copy. And `reconcile` (Mongo → Postgres) no
  longer skips a Postgres row the application wrote after Mongo's copy without a trace: it keeps
  it and counts it as `newer_in_postgres`. The new `reconcile --mongo-wins` copies Mongo's version
  over such rows instead, only in the groups whose `DB_WRITE_MODE`/`DB_WRITE_MODE__<group>` is
  explicitly `mongo` or `dual`. While the Postgres-side outbox has unresolved entries (writes from
  a time Postgres was primary), no row the application wrote is replaced at all; a `mongo->postgres`
  run no longer resolves those entries (`postgres->mongo` or a clean full `verify` does).

## [4.0.10] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations.** No service schema changes, no new service settings and no compose change.
- **Once, after the deploy: create the purge task's role and function.** `deploy.sh` does this
  (it runs `postgres/ensure-admin-roles.sh`). Without `deploy.sh` (a Swarm stack, say), run the
  statement below once **as the database superuser, connected to the application database**. It is
  self-contained: no psql variables and no passwords, because it only creates the login-less role
  `bc_tasks_purge_google` and the function `google.purge_unencrypted_credentials`, and grants
  EXECUTE to `bc_tasks_data_google` (created for 4.0.8). It is safe to run again. Running the whole
  `ensure-admin-roles.sh` as described for 4.0.8 does the same. Until it has run, the task refuses
  with `purge_function_missing`; nothing else depends on it.

  ```sql
  DO $gpurge$
  DECLARE
      s text;
  BEGIN
      IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'bc_tasks_purge_google') THEN
          CREATE ROLE bc_tasks_purge_google NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE;
      END IF;
      ALTER ROLE bc_tasks_purge_google NOLOGIN NOSUPERUSER NOINHERIT NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
      ALTER ROLE bc_tasks_purge_google SET search_path = pg_catalog;
      EXECUTE format('REVOKE ALL ON DATABASE %I FROM bc_tasks_purge_google', current_database());
      FOREACH s IN ARRAY ARRAY['app', 'auth', 'google', 'jobs', 'admin', 'tasks', 'settings'] LOOP
          IF to_regnamespace(s) IS NOT NULL THEN
              EXECUTE format('REVOKE ALL ON SCHEMA %I FROM bc_tasks_purge_google', s);
              EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA %I FROM bc_tasks_purge_google', s);
              EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA %I FROM bc_tasks_purge_google', s);
          END IF;
      END LOOP;
      IF to_regnamespace('google') IS NULL THEN
          RETURN;
      END IF;
      GRANT USAGE ON SCHEMA google TO bc_tasks_purge_google;
      IF to_regclass('google.oauth_credentials') IS NOT NULL THEN
          GRANT SELECT (user_id, doc), DELETE ON google.oauth_credentials TO bc_tasks_purge_google;
      END IF;
      EXECUTE $create$
  CREATE OR REPLACE FUNCTION google.purge_unencrypted_credentials(p_apply boolean) RETURNS bigint
  LANGUAGE plpgsql SECURITY DEFINER VOLATILE
  SET search_path = pg_catalog, pg_temp AS $fn$
  DECLARE
      n bigint;
  BEGIN
      IF p_apply IS NULL THEN
          RAISE EXCEPTION 'google.purge_unencrypted_credentials: apply must be true or false'
              USING ERRCODE = 'invalid_parameter_value';
      END IF;
      IF p_apply THEN
          WITH gone AS (
              DELETE FROM google.oauth_credentials c
               WHERE coalesce(c.user_id, '') = ''
                  OR (jsonb_typeof(c.doc -> 'credentials') = 'object'
                      AND NOT (c.doc -> 'credentials') ? '$binary')
              RETURNING 1
          )
          SELECT count(*) INTO n FROM gone;
      ELSE
          SELECT count(*) INTO n FROM google.oauth_credentials c
           WHERE coalesce(c.user_id, '') = ''
              OR (jsonb_typeof(c.doc -> 'credentials') = 'object'
                  AND NOT (c.doc -> 'credentials') ? '$binary');
      END IF;
      RETURN n;
  END
  $fn$
  $create$;
      ALTER FUNCTION google.purge_unencrypted_credentials(boolean) OWNER TO bc_tasks_purge_google;
      REVOKE ALL ON FUNCTION google.purge_unencrypted_credentials(boolean) FROM PUBLIC;
      GRANT EXECUTE ON FUNCTION google.purge_unencrypted_credentials(boolean) TO bc_tasks_data_google;
  END
  $gpurge$;
  ```
- **Mongo:** the task runner's Mongo user (`TASK_RUNNER_MONGO_URI`) needs `readWrite` on
  `Oauth2CredentialDocument` in the Google integration's database. It already has that if it has run
  `keyset.reencrypt`.
- **Then run the purge task** in the admin portal: `google.purge_unencrypted_credentials` with
  `stores: auto`, a dry run first (counts per store), then the apply. It replaces the manual runbook
  step "Google credentials without a user id"; don't run both.
- **Hosted deploys:** set the repository variable `PROD_BACKEND_IMAGE_SERVICES` to the services of the
  production stack that run the backend image (`docker service ls`), so the next tag also updates
  them. Empty, deploys behave as before.
- **API keys:** a request whose key is revoked while it is in flight is now refused (401) instead of
  bringing the key back.
- **Before moving the identity group to `postgres_primary_dual`:** this release must be deployed
  (workspace settings written atomically in Postgres).
- **Rollback:** 4.0.9 can run against a 4.0.10 database. The role and function stay unused.

### Added

- Admin portal: a task, `google.purge_unencrypted_credentials`, replaces the manual runbook step
  "Google credentials without a user id". It deletes the stored Google credentials that have no user
  id or hold readable tokens, with exactly the runbook's filters: a dry run first (counts per store),
  then the apply with the usual confirmation code, Mongo first and then Postgres, with the counts in
  the audit log. Counts only, never ids, emails or tokens; a second run deletes nothing. An apply
  must cover every store the services still write (`stores_incomplete` otherwise). The task
  runner's Google data role still has no DELETE: it calls a narrow definer function,
  `google.purge_unencrypted_credentials`, owned by a new login-less role `bc_tasks_purge_google`.
  Both are created by `postgres/ensure-admin-roles.sh`: run it once after upgrading (`deploy.sh`
  does; without `deploy.sh`, as described for 4.0.8). Until then the task refuses with
  `purge_function_missing`. Mongo: the runner's Mongo user needs `readWrite` on
  `Oauth2CredentialDocument`.

### Fixed

- Deploys through `.github/workflows/deploy.yml` can now also update the stack services that run the
  backend image under their own name (`admin`, `document-sandbox`, `jobs-worker`, `task-runner`). They were
  always left on their old image tag. Each environment lists the ones its stack runs in a new repository
  variable (`DEVELOP_BACKEND_IMAGE_SERVICES`, `STAGING_BACKEND_IMAGE_SERVICES`, `PROD_BACKEND_IMAGE_SERVICES`;
  empty by default, so nothing changes until it is set). See "CI deployments" in the README.

### Security

- A workspace API key revoked while a request using it was in flight stays revoked: recording the
  key's last use now changes only that field, and only while the key is not revoked (a conditional
  update in MongoDB and Postgres), instead of saving the request's copy of the whole key, which
  could set it back to not revoked. Such a request is refused.
- Workspace settings changed field by field (AI consent, single sign-on enforcement and default role,
  custom-domain status) are written atomically when the workspaces are served from Postgres
  (`DB_WRITE_MODE__identity=postgres_primary_dual` and beyond): two changes made at the same time
  both stay, so a concurrent save can no longer switch AI back on without consent or turn off
  required single sign-on. Upgrade before moving the identity group to Postgres.

## [4.0.9] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations.** No service schema changes, no new settings and no compose change.
- **Deploy the backend and the Google Forms service together.** The Google Sheets credential now
  travels in the request body, so both must run 4.0.9.
- **Once, after the deploy: remove Google credentials without a user id.** Run the Mongo step
  first, then the Postgres step, as described in `docs/postgres-cutover-runbook.md` ("Google
  credentials without a user id"). Both print counts only and are safe to run again. The owners of
  the deleted rows connect Google Forms again on their next import; imported forms and responses
  are kept.
- **Seeded templates move to Leaflet on the first start.** The backend updates the predefined flow
  templates once. A theme or section title changed by hand is kept, and forms already made from a
  template keep their own theme.
- **Adding a Google Sheets action with caller-supplied secrets is now refused** (422
  `action_secrets_not_allowed`). The Google Sheets connection flow is unaffected.
- **Single sign-on:** an instance with `SSO_ENABLED=true` that lacks some SSO settings now says so.
  The workspace SSO page shows "switched on but not fully set up", and the Health page lists the
  missing settings by name.
- **Rollback:** 4.0.8 can run against a 4.0.9 database. Roll back the backend and the Google Forms
  service together. Deleted credentials stay deleted, and their owners reconnect.

### Changed

- The predefined flow templates (Support triage, Lead qualification, Job application with screening) use the
  Leaflet design that new forms start with, each welcome page says in one line what the form is for, and each
  page has a short section title, so Leaflet's section bar no longer repeats the page's first question.
  Templates seeded by an earlier version get these on the next backend start, once; a theme or section title
  changed by hand is kept, and forms already made from a template keep their own theme.

### Fixed

- Google Forms: the import routes now look up the signed-in user's Google credential
  through the routed credential repository, so they follow `DB_READ_SOURCE` /
  `DB_WRITE_MODE` (and their `__google` overrides) like the rest of the service. They
  always read MongoDB before, which would have missed credentials once the google group
  reads from Postgres.
- Single sign-on switched on (`SSO_ENABLED=true`) but not fully set up no longer claims to be off: the workspace
  SSO page now says it is switched on but not fully set up yet (English and Dutch; the overview API answers
  `reason: "not_configured"`, and `reason: "disabled"` when it is off), the backend and auth log the missing
  settings by name at startup, and the admin portal's Health page lists them per service. Names only, never values.
- Forms made from the predefined flow templates no longer start with field borders too faint to see
  (1.6:1 against the page); the templates' old theme is replaced by Leaflet, which meets WCAG 2.2 AA.
- Templates page: the Default section no longer cuts off its second row of templates; the cards wrap in a
  grid that fits the screen, titles use the full card width, the section looks the same in every language,
  and each preview shows the template's own title instead of an empty page with only a Start button.

### Security

- Google Forms: a stored Google credential is never written unencrypted. Legacy rows
  connected by older versions have no user id to derive the encryption key from, and every
  token refresh stored their access and refresh tokens in plain text; such an update now
  writes nothing, and reconnecting gives the row the signed-in user's id. An update without
  a stored credential no longer fails. Operators: delete the remaining legacy rows once, as
  described in `docs/postgres-cutover-runbook.md` ("Google credentials without a user id").
- Google Sheets action: adding the action with caller-supplied secrets is refused (422
  `action_secrets_not_allowed`, nothing is written); only the Google Sheets connection flow
  stores its credential. Other actions still take secrets.
- Google Forms service and actions executor: Google access tokens are refreshed only at Google's
  token endpoint (the configured `GOOGLE_TOKEN_URI` in the Google Forms service, including
  google-auth's own refresh; in the actions executor, Google's documented endpoints). The token
  address stored inside a credential is no longer trusted, so a forged credential cannot make
  either service send a client secret and refresh token to another host.
- The Google Sheets credential now travels from the backend to the Google Forms service in the
  request body instead of the query string, so it no longer reaches access logs. Backend and
  Google Forms service must run the same release.

## [4.0.8] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations.** No service schema changes, no new settings and no compose change.
- **Run `postgres/ensure-admin-roles.sh` once after the deploy.** It creates the definer functions
  behind the Health page's migration heads and mirror outbox. It is idempotent. `deploy.sh` runs it
  on every deploy.
  - **Without `deploy.sh` (a Swarm stack, say):** run it once as the database superuser, from a
    one-off container with `psql` 15 or newer (the `postgres:16` image) that can reach the database.
    Give it `PGHOST`, `PGPASSWORD`, `POSTGRES_USER`, `POSTGRES_DB` and the five `BC_*_PASSWORD`
    values (`BC_ADMIN_PASSWORD`, `BC_ADMIN_MIG_PASSWORD`, `BC_TASKS_PASSWORD`,
    `BC_TASKS_DATA_APP_PASSWORD` and `BC_TASKS_DATA_GOOGLE_PASSWORD`).
  - **Use the values the stack already uses:** the script sets these roles' passwords, so a
    different value locks the admin portal and the task runner out.
  - **Until it runs,** the Health page shows those three schemas as "not available" and names the
    script. Nothing else depends on it.
- **Forms with logic on choice questions change behaviour.** On multiple choice and dropdown
  questions, visibility rules and page jumps now work as they were designed: questions show and
  hide, jumps fire and endings are chosen. Before, these conditions never matched. Forms that relied
  on that (a question that "never showed") will now follow their rules, so review forms whose logic
  tests a chosen option. Piped choice answers now show the option's text instead of its internal id.
- **Operators: `reconcile --direction postgres->mongo` now needs `postgres_primary_dual`.** It exits
  with code 2, naming each group and its mode, unless every group it covers is on that write mode.
  Run it with the services' flags. `--dry-run` and mongo->postgres are unchanged.
- **Rollback:** 4.0.7 can run against a 4.0.8 database. The new functions stay unused, and 4.0.7
  treats a `CopyUnverified` outbox entry as an ordinary entry that `reconcile` resolves.

### Added

- The admin portal's Health page now shows the `app`, `auth` and `google` schemas'
  migration state against the head the deployed code expects, next to `admin`, and a
  "Mirror outbox" table with the unresolved and total mirror-write failures of each
  service in PostgreSQL (red while any is unresolved). Both are read through narrow
  definer functions created by `postgres/ensure-admin-roles.sh`; run it once after
  upgrading (`deploy.sh` does). MongoDB outboxes are not shown.

### Fixed

- Logic on multiple choice and dropdown questions works. Visibility rules and page jumps that test
  which option a respondent chose never matched: answers hold the chosen option's id, while the
  logic editor, the AI assistant and the seeded "Support triage" template name the option by its
  text. So such questions stayed hidden (or shown), jumps never fired, a jump never chose its
  ending, and the flow view counted every response on the linear path. Conditions now match the
  chosen option by its text or its id (exactly, as before), in the respondent's browser and in the
  server's checks alike; several answers are tested for membership the same way, and text typed as
  "Other" is compared as it is (an "Other" answer is no longer empty). Existing rules work without
  changes. Affected every release since conditional logic shipped in 2.3.0.
- Mirror convergence is capped as a whole, at twice the mirror timeout and including its writes, so a
  hung store can no longer hold a request longer; a copy cut off by the cap is still re-checked. A copy
  whose re-check failed is recorded in the outbox as `CopyUnverified`, and only a clean full `verify`,
  not `reconcile`, resolves it.
- Answer piping shows a choice answer as the option's text. A multiple choice or dropdown answer
  recalled in a later question, description, ending or repeating-group item title (or listed across
  a group's items) showed the chosen option's internal id instead of the words the respondent picked,
  and text typed as "Other" was left out. It now shows the option's text (its label, or "Item <n>"
  when it has none), followed by any "Other" text.
- `reconcile --direction postgres->mongo` checks a copy it inserted into Mongo again once it has
  landed, and removes it when the record was deleted meanwhile (its tombstone, or the Postgres row
  gone), so a delete racing that insert can no longer bring the record back in Mongo.
- Expired deletion tombstones are pruned after a delete has committed, in a transaction of their own,
  instead of inside the delete's transaction, so a delete never waits on pruning or holds its locks,
  and a failed prune never undoes a delete.
- `reconcile --direction postgres->mongo` refuses to run unless every group it covers is on
  `DB_WRITE_MODE=postgres_primary_dual` (`--dry-run` excepted): under `dual`, Mongo deletes first and
  records no tombstone for a document that is not there, so a delete racing its Mongo insert would
  not be caught. When reconcile's removal of its own copy finds nothing left to remove, it says so
  in the log.

## [4.0.7] - 2026-10-25

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **No migrations and no compose or setting change.** The new deletion-request fields (`declined`
  status, closures, decline reason) are stored on the request document.
- **Rollback limit.** A 4.0.6 image can't read a deletion request that was declined: its status
  list has only `pending` and `success`, so loading one fails, and its respondent card would show it
  as deleted. Before rolling back, check (read-only) that no request was declined:

  ```sql
  SELECT count(*) FROM app.responses_deletion_requests WHERE status = 'declined';
  ```

  ```js
  db.responses_deletion_requests.countDocuments({status: "declined"})
  ```

  If either is above 0, fix forward on 4.0.7 instead of rolling back.
- **After the deploy:** to use the production smoke test, create a new API key for the test workspace
  that includes the new `forms:delete` scope, and replace `SMOKE_API_KEY` in its environment.

### Added

- Staff with `privacy.manage` close a pending deletion request by hand, without the form's provider:
  `POST /workspaces/{id}/forms/{form_id}/submissions/{response_id}/deletion-request/close` with
  `outcome` `completed` (the workspace's stored copy is deleted) or `declined` plus a reason from a fixed list.
  Responses imported from Google Forms could only be cleared by deleting them at the source and syncing again.
  Who closed a request and when is kept on it (every close is appended, never overwritten), and a later sync no
  longer brings back a response whose deletion request was completed. `completed` is refused (409) while a copy
  of the response that the workspace may own cannot be attributed to it. Respondents see a declined request as
  "Not deleted: <reason>" (English and Dutch), never as deleted.
- Public API: `DELETE /forms/{formId}` deletes a form and its responses. It needs the new key
  scope `forms:delete` ("Delete forms" when creating a key; `forms:write` does not allow it, so no
  existing key gains it) and a key creator with `form.delete`.
  `POST /forms/{formId}/responses/{responseId}/deletion-request/close` closes a pending deletion
  request as `completed` or `declined` with a fixed reason (`deletion_requests:write`; the creator
  needs `privacy.manage`).

## [4.0.6] - 2026-10-24

### Upgrade notes

- **Back up first.** Take a backup of Postgres and of Mongo right before the deploy.
- **Migrations run on start** (`deploy.sh`, or `DB_AUTO_MIGRATE`): app `0019`, `0020` and `0021`,
  auth `0004`, google `0004`. All are expand-only. `0019` refuses to run while
  `app.workspace_forms` holds duplicate (`workspace_id`, `form_id`) links; the read-only check is in
  the `0019` entry below.
- **No compose or setting change.**
- **Rollback limit.** Roll back the image only and keep the schema: a 4.0.5 image runs on the newer
  schema, so don't run the Alembic downgrades. Once two workspaces hold a deletion request for the
  same response, a 4.0.5 service using Mongo can't rebuild its old unique index on
  `responses_deletion_requests` (`form_id_1_response_id_1_provider_1`) and doesn't start, and the
  `0020` downgrade fails. Check first (read-only):

  ```sql
  SELECT form_id, response_id, provider, count(*) AS requests,
         array_agg(id ORDER BY updated_at DESC) AS ids
    FROM app.responses_deletion_requests
   GROUP BY form_id, response_id, provider HAVING count(*) > 1;
  ```

  ```js
  db.responses_deletion_requests.aggregate([
    {$group: {_id: {f: "$form_id", r: "$response_id", p: "$provider"}, n: {$sum: 1},
              ids: {$push: "$_id"}, workspaces: {$push: "$workspace_id"}}},
    {$match: {n: {$gt: 1}}}])
  ```

  If either finds a pair, prefer fixing forward on 4.0.6. To roll back anyway, merge each pair
  into one request in both stores first: note the ids and workspaces, complete the requests that
  can be completed, keep one request per response, and delete the others by id
  (`DELETE FROM app.responses_deletion_requests WHERE id = '<id>';` and
  `db.responses_deletion_requests.deleteOne({_id: ObjectId("<id>")})`). After upgrading again,
  re-file the removed requests in their workspaces.
- **After the deploy**, open the admin portal's health page. Every instance should report, with no
  mirror failures and no outbox backlog.

### Changed

- A form is linked to a workspace once: (`workspace_id`, `form_id`) is unique in `workspace_forms`, in
  Postgres (app revision `0019`, replacing the plain index) and in Mongo (`uq_workspace_forms_workspace_form`,
  built at startup while Mongo is used; links without a workspace or form are left out, as Postgres treats
  NULLs as distinct). Saving a link that already exists (another importer, two imports racing) returns
  the existing link unchanged instead of adding a second one. Existing duplicates are never merged
  automatically: the migration refuses before changing anything, naming the counts; a Mongo database
  holding duplicates still starts, without the index, and logs an error with the number of duplicate
  pairs. Check before upgrading (read-only): in Postgres `SELECT workspace_id, form_id, count(*),
  array_agg(id) FROM app.workspace_forms WHERE workspace_id IS NOT NULL AND form_id IS NOT NULL GROUP BY
  workspace_id, form_id HAVING count(*) > 1;`, in Mongo
  `db.workspace_forms.aggregate([{$group: {_id: {w: "$workspace_id", f: "$form_id"}, n: {$sum: 1}, ids:
  {$push: "$_id"}}}, {$match: {n: {$gt: 1}}}])`; keep one link per pair, in both stores.
- Deletion requests are per workspace. A provider response imported into two workspaces is stored once in
  each, and each workspace now files, sees and completes its own deletion request for its copy: a request
  filed in one workspace no longer refuses the other's, and no longer shows as the status of the other
  workspace's copy or in its responders' counts. The unique key becomes (`form_id`, `response_id`,
  `provider`, `workspace_id`): app revision `0020` in Postgres (nulls not distinct, replacing the
  per-response constraint) and `uq_deletion_requests_form_response_provider_workspace` in Mongo, built at
  startup while Mongo is used, where the old `form_id_1_response_id_1_provider_1` index is dropped at the
  same time (a failure of either is logged and the service starts anyway). Filing twice for the same copy
  is refused as before, and a request stored before requests carried a workspace is still found for the
  response.
- Changelog entries are now files in `changelog.d/` (`<pr-number-or-branch-slug>.<category>.md`)
  instead of edits to `CHANGELOG.md`, which a release assembles them into with
  `.github/scripts/changelog.py assemble X.Y.Z` (`--draft` previews). A PR check fails when a pull
  request changes code without a fragment (unless it is labelled `no-changelog`) or edits
  `CHANGELOG.md` outside a `docs/changelog-X.Y.Z` release branch. See `changelog.d/README.md`.

### Fixed

- Two writes to the same document at once, in `dual` or `postgres_primary_dual`, could reach the
  mirror store in the opposite order and leave it with the older version. After its mirror write,
  each write now brings the mirror's copy of the rows it touched in line with the primary's
  (counted as `mirror_repairs`); a mirror copy of a row the primary deleted is removed even when
  the rounds or the mirror timeout run out. `reconcile` no longer overwrites, or re-inserts, a copy
  the application changed or deleted after reconcile read it (counted as `skipped`, and the outbox
  stays open).
- `reconcile` could bring back a record deleted in one store whose delete had failed in the other
  (a response, a deletion request, an account). Every delete now records a tombstone (collection,
  id and time only) in the store that deletes, in every write mode. `reconcile` never copies a
  deleted record and deletes its surviving copy instead, in both directions, and `verify` reports
  deleted records that are still present (`tombstoned`). Tombstones are kept 120 days. New table
  `deletion_tombstones` in the `app`, `auth` and `google` schemas (app revision `0021`, auth and
  google `0004`).

## [4.0.5] - 2026-10-24

### Fixed

- The admin portal no longer shifts sideways when a page becomes long enough to scroll: every page reserves the
  scrollbar's width (`scrollbar-gutter: stable`), so the content stays put on short pages, long pages and after
  HTMX swaps or task progress updates.
- Importing from Google Forms works again after Google's consent screen. The Google Forms service sent a PKCE
  challenge with the authorization URL (the default of google-auth-oauthlib since 1.3) but exchanged the code
  without its verifier, so Google refused the exchange (`invalid_grant`). The verifier is now derived from the
  request's state with a server-side key, so the callback presents the matching one.
- The Google Forms service no longer depends on `OAUTHLIB_RELAX_TOKEN_SCOPE` in its environment: it relaxes
  oauthlib's scope comparison itself (Google always returns aliases and earlier grants) and instead checks that
  the scopes the import needs were granted, refusing with a clear message when the user unticked one.
  `invalid_client` and other OAuth errors from Google now answer with a message instead of a server error, and a
  callback whose state does not decrypt is refused before the code is used.
- Errors from a form provider service now reach the user with that service's own status and message (an expired
  authorization, a missing permission) instead of "Could not fetch data from proxy server."; the API logs the
  upstream status and error code.
- After the consent screen, an import that started without a `Referer` returns to the workspace's forms page
  instead of failing, and the picker flag is added to the return URL as a proper query parameter.

## [4.0.4] - 2026-10-24

### Added

- The Postgres cutover runbook (`docs/postgres-cutover-runbook.md`) now covers Docker Swarm stacks,
  which have no `deploy.sh`. For each stage (Stage 0, each group's read and primary switch, the jobs
  flips, stopping Mongo writes, turning Mongo off and decommissioning) it gives the environment
  changes per service, the order of the redeploys, what to watch, the soak and exit criteria, and
  the rollback. It also says how to run the migration CLI as a one-off on the stack, and covers the
  keyset freeze and the backup and restore test to do before Mongo is turned off.

### Changed

- Once every repository group is on Postgres for reads and writes (`DB_READ_SOURCE=postgres`,
  `DB_WRITE_MODE=postgres`, no group override back to Mongo, no shadow reads), the backend, its job worker,
  auth and the Google Forms service start and serve without MongoDB: no connection is made, `MONGO_URI` may be
  unset, and the backend's persistence status reports Mongo as "not used". While any group still uses Mongo,
  startup is unchanged and fails on an unreachable Mongo. CI's Postgres runs now go without a Mongo server.

- The dashboard sidebar's Workspace group is now Members, Themes, Single sign-on and AI. Single sign-on
  holds the Single sign-on and Domains tabs (only Domains, named so, when single sign-on is off on the
  instance); AI holds the Profile, Memory, MCP (endpoint and API keys) and Settings tabs, each shown only
  to members who may use it, and opens on the first of them. Every tab has its own address
  (`/dashboard/sso/domains`, `/dashboard/ai/memory`, ...); the old addresses (`/ai-settings`,
  `/ai-profile`, `/ai-memory`, `/api-keys`, `/domains`) redirect permanently. Members, Single sign-on
  and AI share one tab bar: a named navigation of links marking the current tab with
  `aria-current="page"`, with 44px targets, a visible focus ring, and sideways scrolling on small screens.
- The bettercollected logo is now the name alone, as the admin portal sets it: "bettercollected" in
  Instrument Sans 600, in ink, with no blue "b" and no trailing dot. The small mark, the favicon and the
  app icons are the same ink "b" (on a white square for the icons). The wordmark is labelled
  "bettercollected" for screen readers, and email logos now say "bettercollected" instead of "logo".

### Fixed

- A document import running in the API process that stops on an unexpected error (outside the import's
  own error handling, such as a database error while failing it) now fails the import with code
  `failed` and removes its empty draft, instead of leaving it running until it expires. Its task no longer
  ends with an exception nobody retrieves, which asyncio logged later with the whole traceback.
- Form builder: "Add Option" puts the cursor in the new option. The Flow view no longer opens by itself
  when a form gets its first logic while being edited (forms that already branch still open in it).
  Renaming a form titles its welcome page in the same undo step, and autosave no longer rewrites the
  welcome page's title on every save; the outline's Welcome row shows the form's title.
- Flow view: a page node's "+N more" counts only the questions it does not show (it counted one too
  many, the question that names the node). "Start with AI" opens on phones and small tablets too
  (its dialog fits a 375px screen); only "Create New Form" is marked desktop-only.
- The forms list and form search ask the auth service about each importer once, instead of once per
  form on the page. Search now shows each form's own importer: it could show another member's name on
  a form, and no importer at all on forms imported by someone other than the searching member. The forms
  list's response counts count distinct workspaces in MongoDB as Postgres does, so a form linked twice
  to the same workspace still counts that workspace's older responses.

### Security

- Searching a workspace's draft forms (`POST /workspaces/{id}/forms/search` without `published=true`)
  now needs permission to read the workspace's forms, as the forms list already did. Any signed-in
  account got 403 from the list but could search another workspace's drafts. Importer details (the
  importing member's name and email) are only ever attached for members who may read the workspace's
  forms: never in published search, and no longer when a non-member reads a single form. A single form's
  importer is now the member who imported it, not the first user the auth service returned.
- Reading one unpublished form (`GET /workspaces/{id}/forms/{form_id}` without `published=true`, by id
  or custom URL) now needs permission to read the workspace's forms, as the forms list and search do;
  anyone else gets 403, the same answer whether or not the form exists. `published=true&draft=true`
  falls back to a never-published form's draft for those members only; for everyone else it reads the
  published form, as `published=true` does. Published forms stay readable by anyone, as before.

## [4.0.3] - 2026-10-24

### Added

- The dashboard sidebar shows the running version under "Powered by bettercollected": the release
  tag on release builds (`v4.0.3`), `dev · <short sha>` or `staging · <short sha>` on builds from
  `develop` and `master`, and nothing on builds without the value. It is set when the webapp image
  is built (`NEXT_PUBLIC_APP_VERSION`; `scripts/app-version.sh` for self-built images) and is never
  shown on respondent pages.

### Fixed

- The Google Forms integration no longer fails to start with "MASTER_ENCRYPTION_KEYSET is set
  neither in the environment nor in the settings store" when the response keyset is held only in
  the settings store (after `bootstrap-keys` or `settings-prune`). The shared response cipher
  (`common.services.crypto_service`) was built when the module was imported, which could happen
  before the service had loaded its settings snapshot; it is now built on first use, so the import
  order no longer matters. The backend, its jobs worker and the integration still build it at
  startup and refuse to start when no keyset exists in either place.

## [4.0.2] - 2026-10-24

Groundwork for running on Postgres only (4.1): every write now reaches both data stores through
the routed repositories, the two copies of a mirrored write are identical, and operators get the
tools to verify and switch the stores group by group.

### Added

- `keyset.drop_old` has a `mongo_retired` parameter (off by default): a signed, audited statement
  that no service writes Mongo any more. Only then does it scan Postgres alone, and only when the
  task runner's `DB_WRITE_MODE*` say `postgres` for every group and every running backend and
  Google integration instance reports writing Postgres alone. Without it, both Mongo and Postgres
  must be configured and are scanned, as before.
- Services report the data stores they write in their settings heartbeat (admin revision 0018,
  `settings.service_state.write_stores`; the previous `report_state` signature keeps working).
- The migration commands (`python -m backend.migrate`, `auth.migrate`, `googleform.migrate`) record
  a "migration verified" marker after a fully clean `verify` (app revision 0017, auth 0003, google
  0003, table `store_migration`). `--group <name>` limits backfill, verify and reconcile to one
  repository group, and `status --json` gives counts per store, outbox depth, mirror failures, the
  last clean verify and the marker.
- Golden fixtures pin the exact bytes of every document stored in Postgres, and parity tests now
  cover the actions and AI repositories.
- A unique `(workspace_id, user_id)` index on `ai_preference_memories` in Postgres, as Mongo already
  has (app revision 0018). **Upgrade note:** the migration refuses to run while duplicate pairs
  exist and reports their number only; the cutover runbook shows how to find and resolve them.

### Changed

- **Upgrade note:** the admin tasks' `stores: auto` (`keyset.reencrypt`, `keyset.verify`,
  `responses.check_undecryptable`, `responses.backfill_workspaces`) now covers every store the
  services still write, from the task runner's `DB_WRITE_MODE`, `DB_WRITE_MODE__RESPONSES` and
  `DB_WRITE_MODE__GOOGLE` (root `.env`), plus any other configured store. With no write mode set
  it refuses with `write_mode_unknown`, and so does `keyset.drop_old`: set `DB_WRITE_MODE=mongo`
  (or the services' actual mode) in the root `.env`. Naming the stores (`mongo`, `postgres`,
  `both`) still works without it.
- `python -m backend.migrate jobs-sweep`, `python -m backend.custom_domain` and
  `python -m backend.membership_duplicates` read through the routed repositories: they follow
  `DB_READ_SOURCE` / `DB_WRITE_MODE` and open Mongo only while a group they use still needs it.
- On groups where Postgres is the primary store, saves move `updated_at` the way Mongo saves always
  have.
- The break-glass script `scripts/rotate_response_keyset.py` follows the same store rule as the
  keyset tasks: `drop-old` needs both stores configured unless `--mongo-retired` is given, which is
  refused unless every write mode is `postgres`.
- Pull-request checks run the Postgres mode in parallel shards (a few minutes became about two);
  every push to `develop`, a nightly run and a manual run test all suites in every storage mode.

### Removed

- Unused code: the old provider plugin loader, the scheduled re-import of Google Forms (nothing
  scheduled it) and its Temporal route and worker activity, the unused Google form and response
  caches, auth's unused providers repository, unused webapp provider APIs and strings, and the
  setting `TEMPORAL_ADD_IMPORT_SCHEDULES`. No table was dropped.

### Fixed

- Writes that went straight to Mongo now go through the routed repositories, so Postgres sees them
  in the dual-write modes: the sign-in code of an existing user, the name update after sign-in,
  Stripe checkout and plan changes, workspace responder updates, AI form prompts, price suggestions
  and the flow-template seed. A test now fails on any new direct database call outside the
  repositories.
- A mirrored write stores exactly what the primary wrote: one clock reading per write, an exact
  replay into Mongo, and Postgres saves that move `updated_at` like Mongo's. `verify` is clean right
  after a write in both dual-write modes.
- `verify` and `reconcile --direction postgres->mongo` no longer miss rows that exist only in
  Postgres between batches.
- Postgres twins: workspace action credentials are stored like Mongo's, and `update_proposal`
  updates every matching record and reports changes like Mongo.
- Aware datetimes with a non-UTC offset are stored as the UTC instant, so their checksum matches
  the Mongo copy.
- Tests no longer use generated secrets as test names, and a check keeps key-like strings out of
  the recorded test durations.

### Security

- Dependency updates for published advisories: Pillow 13.0.0 (backend, including the PDF import and
  its sandbox), pypdf 6.21.2, certifi 2026.10.19 (all Python services; 2026.10.23 in the Python SDK),
  OpenTelemetry API 1.45.1, filelock 4.2.4 and virtualenv 21.14.13 (auth and the Google integration),
  setuptools 84.1.0, black 26.10.1 (SDK development) and zod 4.6.7 (webapp tooling).
  **Upgrade note:** backend, auth and the Google integration now require Python 3.11 or newer
  (Pillow 13 and the patched filelock no longer support 3.10); the Docker images already use 3.11.

## [4.0.1] - 2026-10-19

### Fixed

- The Google Forms integration reports the response keyset's fingerprint in its settings
  heartbeat (it reported the master key's). The keyset tasks in the admin portal
  (`keyset.promote`, `keyset.reencrypt`, `keyset.drop_old`) no longer refuse with
  `consumer_missing_key` on a stack that runs the integration.
- The admin service's own warnings (refused gate requests, mail that could not be sent)
  reach the container log.

### Changed

- Dependency updates: webapp minor and patch releases; CI actions `schemathesis/action`
  3.0.0 and `astral-sh/setup-uv` 10.3.0.

## [4.0.0] - 2026-10-19

4.0.0 moves platform administration out of the public app into an internal admin
portal, and moves the stack's keys and settings into a signed, encrypted settings
store. A `deploy.sh` install now needs one value from you (`PLATFORM_ADMIN_EMAILS`).
The release also adds a public REST API with clients for forms as code, calculated
fields, answer rules and multiple endings in the builder, outline-first AI form
generation with proposals you accept or reject, new form looks (Kantlijn, Raster,
Leaflet), a form language setting and organisation logos, and a long list of
hardening changes to the deployment files and the internal APIs.

**Upgrading from 3.x: read [Upgrading to 4.0](docs/admin-service.md#upgrading-to-40)
first, and back up before you start.** The changes that need your attention:

- `deploy.sh` imports the keys and settings your files hold into the settings store.
  `SETTINGS_MASTER_KEY` (generated once into the root `.env`) is now required by every
  service that reads the store: back it up, it cannot be recovered. `SETTINGS_STORE=off`
  is the rollback.
- The shipped signing and encryption keys are gone. Published `AUTH_JWT_SECRET` and
  `AUTH_AES_HEX_KEY` values are replaced (everyone is signed out once, Google
  connections and form-action secrets need re-entering), and a weak or malformed legacy
  secret is refused on import until you replace it.
- Behind a reverse proxy or load balancer, set `TRUSTED_PROXIES`.
- `DEBUG` and the internal APIs' `/docs` are off unless you turn them on.
- The public app's `/admin/metrics` page is gone; the metrics live in the admin portal,
  which you reach through an SSH tunnel and never through a proxy.
- `GET .../forms/{form_id}/all-submissions` needs the export permission.
- Temporal's host port 7234 is no longer published; Umami's dashboard moved to
  `127.0.0.1:3004` and its built-in login is replaced.
- The webapp, the Temporal worker and the Typeform service read their own env files
  (`.env.webapp`, `.env.worker`, `.env.typeform`) instead of `.env.deployment`.
- `.env.deployment` is no longer tracked: the repository ships `.env.deployment.example`,
  and `deploy.sh` creates `.env.deployment` from it (mode 600) only when it is missing.
  **Copy your `.env.deployment` before you pull** (`cp -p .env.deployment .env.deployment.mine`):
  the pull deletes an unchanged copy without a warning (it holds the values 3.x shipped,
  including the published keyset, which a stack whose responses are encrypted with it needs
  for the import) and refuses to run while the file has local changes. Undo those
  (`git checkout -- .env.deployment`), pull, then put your copy back
  (`mv .env.deployment.mine .env.deployment`); git ignores it from now on. Details:
  [Upgrading to 4.0](docs/admin-service.md#upgrading-to-40), "Before you start".
- The deploy workflow still deploys `develop` and `master` to the development and staging
  stacks; only production is deployed from release tags (`vX.Y.Z`).
- Database migrations: application schema `0013` to `0016`, the new admin schema chain
  (`0001` to `0017`); the roles script runs before and after them.

### Added

- **Internal admin portal.** A separate service (`python -m backend.admin.serve`),
  published on the host's loopback only (`127.0.0.1:8100`) and reached through an SSH
  tunnel. Every request passes a host and address gate; sign-in is a mailed code plus an
  authenticator code (TOTP), with single-use recovery codes, fresh-code confirmation for
  sensitive actions, sessions bound to address and browser, CSRF and same-origin checks,
  and a strict content security policy. Every sign-in, change and refusal goes to an
  append-only, hash-chained audit log. Pages: health (services, schemas, integrity),
  configuration (every setting with its source, secrets never shown), platform metrics
  (counts only), audit log, sessions, **settings** (edit, clear, restore, history, integrity
  check) and **tasks** (start, cancel, resume, history and live progress). Background loops
  mail the admins about changes, remove old rows and check the store's integrity. The
  portal follows the interface's design system. Details: `docs/admin-service.md`.
- **First-run setup wizard.** A fresh install can be set up without any mail working:
  the host prints a one-time token (`setup-token`, valid 60 minutes, shown on the console
  only and stored hashed), the operator redeems it at `/setup`, enrols an authenticator,
  optionally saves the admin sign-in mail settings after a delivered test mail, and notes
  the master key fingerprint. The wizard exists only while no admin has a second factor
  and a valid token waits, and closes for good when finished.
- **Settings store.** A signed (and, for secrets, encrypted) store with a registry of
  every setting, versions and history, a loader that services read through with a signed
  disk snapshot and hot reload, and an inventory of all settings
  (`docs/settings-inventory.md`). The backend, jobs worker, auth and the Google
  integration read their settings from it (`SETTINGS_STORE=required` in the deployment).
- **Host commands for the settings store.** `python -m backend.admin` gains `bootstrap-keys` (generates a fresh
  install's own keys into the store without printing them), `settings-import
  --from-compose-config [--dry-run]` (imports the compose configuration once, reporting
  conflicts between services instead of choosing), `settings-drift`, `settings-prune`
  (removes the settings the store already holds from env files, so a stale environment
  value cannot override the store), `settings-env-export`, `settings-set`,
  `settings-restore`, `settings-history`, `settings-verify`, `setup-token`,
  `master-key-fingerprint` and `settings-mail-apply` (and, for the portal's sign-in,
  `reset-factor`, `unlock`, `resume-sign-in`, `revoke-sessions` and `audit-verify`);
  `deploy.sh` runs the settings ones in a one-off container under the same names.
  Every change is audited. The
  admin sign-in mail has its own `admin_mail` settings section, which can only be saved
  after a test mail was delivered.
- **Task runner.** A separate service with its own narrow database roles runs the tasks
  the portal lists: read-only checks (`responses.check_undecryptable`), a backfill that
  stamps responses and deletion requests with their workspace
  (`responses.backfill_workspaces`) and the response keyset rotation (`keyset.add_key`,
  `keyset.promote`, `keyset.reencrypt`, `keyset.verify`, `keyset.drop_old`). Dry runs come
  first, runs are signed, resumable and cancellable.
- **Public REST API for forms as code**, at `/api/v1/public/v1` with workspace API keys:
  list, create from a whole spec document, read as a document with an ETag, replace
  (`If-Match` required), replace preview, validate, publish, edit operations, and response
  summaries. It has a per-key rate limit, `Idempotency-Key` on create, operations and
  publish, and one error shape. The OpenAPI document is committed in `docs/api`. A
  TypeScript client and a Python client with a `bettercollected` command (`pull`, `diff`,
  `push`, `validate`) live in `sdk/` (not published to a package registry).
- **Form spec v1**: the public document shape of a form (pages, fields, logic, jumps,
  endings, theme, hidden fields, logo and trust settings) as a versioned JSON Schema in
  `docs/spec`, with id-addressed edit operations (client refs, atomic batches), size
  limits, and the operations' own JSON Schema. The AI, the MCP server and the public API
  share them.
- **Answer rules and calculated fields.** A question's validations (length, format,
  value, number of choices, with presets such as Dutch postcode, IBAN and phone number)
  are now enforced for respondents and on the server. Calculated fields compute a value
  from earlier answers with a formula (expressions v1), can be shown or hidden from
  respondents and used in logic and piping; the server recomputes them and never trusts
  the browser's result.
- **Multiple endings.** A form can have several endings, one of them the default; a jump
  can choose the ending to show, the submission records the ending reached, and the flow
  view shows each ending as a node.
- **AI form generation starts from an outline.** The AI proposes an outline you review
  and edit before the form is built; the model fills only what is missing, and quality
  checks run on generated and edited forms. In the chat, proposals can be accepted or
  rejected (all or chosen changes) instead of being applied at once. The AI keeps a form
  in one language, can change a form's look by preset, name a page's section and set the
  form's language.
- **Form language.** A form declares the language its questions are written in
  (Nederlands, English, Deutsch, Français, Español, Italiano, Português, Polski, Dansk,
  Svenska, Norsk bokmål, Suomi), set under Form → Language in the builder, by the edit
  operation `set_form_language` (AI chat, MCP, public API) or by `language` in the form
  spec. Respondent pages mark the form's text with it for screen readers and browsers,
  and it goes live with the next publish. Forms generated from an outline get the
  outline's language.
- **Theme presets and theme shape.** Complete-look presets **Kantlijn** (a small-press
  book: Besley titles, a cloth-green cover beside a marbled endpaper, a rose margin rule
  and notes) and **Raster** (a Swiss poster: expanded Archivo titles on a visible column
  grid, square edges, outlined buttons, the submission number as the ending's headline),
  and the **Leaflet** style and preset (each page a numbered section, like a plain-language
  information leaflet; new forms start with it). A form theme can also set its title, text
  and data faces (Public Sans, Atkinson Hyperlegible Next, Archivo, Besley, Rubik, Atkinson
  Hyperlegible Mono; self-hosted, loaded only by a form that uses them),
  wide titles, the corners of fields, options and buttons (sharp, soft, round), the button
  style (filled, outlined, pill) and a highlight colour for the chosen answer, plus the
  `columns` and `margin` background patterns and built-in `marble` artwork served by the
  app itself. Every key is optional: stored forms and the existing presets render as
  before. The builder's Design tab and the Themes page edit them.
- **Organisation logo on every respondent page.** Upload, replace or remove a form's logo
  (PNG, JPEG or WebP, at most 1 MB and 3000 px per side, checked and re-encoded, stored in
  your own storage), choose its position and alternative text, or use the workspace logo.
- **First-party images.** Photos from Unsplash are served through your own server and
  cached once in your storage, and an image address pasted into a form is copied into your
  storage, so respondents' browsers contact no third-party image host. Only first-party
  addresses are accepted when forms and themes are saved.
- **Builder.** A form outline in the left panel, an inspector with breadcrumb, answer
  rules and numbering, a searchable insert menu with canvas insert commands and keyboard
  authoring, question numbers shown to respondents, and a form document store with undo
  and redo per action (one step per action and per run of typing, with Undo offered after
  deleting a question or page). Publishing is held for untitled questions. A save based on
  an older draft is refused instead of overwriting newer work.
- **Respondent forms and portal in Dutch and English** (texts, the submission-number
  search, the portal's tabs and form search, the feedback view), clearer states and touch
  targets for form controls, and a shared reading order and landmarks.
- Emails use the Sireto design tokens, a system font stack and the Sireto footer.

### Changed

- **`deploy.sh` needs one value from you and keeps the stack's keys in the settings
  store.** A new install generates `SETTINGS_MASTER_KEY`, the database passwords and the
  Umami secret into the root `.env`, creates the stack's own keys (`AUTH_JWT_SECRET`,
  `AUTH_AES_HEX_KEY`, `AUTH_INTERNAL_NOTIFY_KEY`, `TEMPORAL_API_KEY`, the response keyset)
  straight into the settings store before any service starts (nothing is printed), and
  shows a one-time setup token on the console. An upgrade imports what your files hold
  (never overwriting) and compares it with the store. The Temporal worker stays off the
  store with two keys in its environment (`API_KEY`, `AES_HEX_KEY`) and never gets the
  master key. `DEBUG` and `API_DOCS_ENABLED` are no longer pinned in the compose file (a
  pinned value would win over the portal); both stay off by default.
  **Upgrade note:** re-run `deploy.sh`, then, once the stack runs well,
  `./deploy.sh settings-prune` (an environment value still wins over the store until
  you do). See "Upgrading to 4.0" in `docs/admin-service.md`. Back up
  `SETTINGS_MASTER_KEY`: without it the store cannot be read.
- **`GET /workspaces/{id}/forms/{form_id}/all-submissions` needs `response.export`,** like
  `.../all-submissions/export`. It returns every response of a form decrypted and
  unpaginated, but used to ask only for `response.read`; it now asks for the export
  permission like the export route. Owners, Admins and Editors are unaffected; Viewers,
  Reviewers and Privacy officers are refused. The builder's flow view no longer
  needs the answers: it reads the new `.../submission-paths` (`response.read`), which
  returns each submission's pages, jumps taken and ending reached, and no answer values,
  identities, response ids or dates.
  **Upgrade note:** API clients and scripts that called `.../all-submissions` with a
  read-only role need the export permission, or should use the paths route if they only
  need traffic counts.
- **Flow events are limited per /64 for IPv6** (IPv4 stays per address) and **deleted after
  13 months** (`API_FLOW_EVENTS_RETENTION_DAYS`, default 395, 0 keeps them): a MongoDB TTL
  index on `created_at`, and for PostgreSQL a sweep on the write path. Flow events are
  accepted only for published forms' pages and are rate limited per client, also behind
  Cloudflare.
- **The webapp adopts the Sireto design system** (see `DESIGN.md`): one blue ramp around
  Sireto blue `#123FC9` with a `#1649E2` primary button face, one neutral ramp, Instrument
  Sans and JetBrains Mono self-hosted through `next/font` (no page contacts Google's font
  servers, and `next build` no longer downloads fonts), a 6px radius, hairlines instead of
  decorative shadows, a 2px Sireto-blue focus outline on every interactive element, the
  "key edge" on buttons, and mono type for IDs, slugs, URLs and keys. Tailwind CSS is now
  version 4. The Default form theme is retuned (`#1649E2` / `#101828` / `#F5F7FB`) and
  the backend's Default theme for AI-created forms uses the same values; forms keep the
  theme colours stored on them. Public and auth pages carry the Sireto trademark line.
  **Respondent forms** keep Public Sans, their radii and button shapes; in every theme
  field borders are more visible (the theme's border colour at 3:1 or more), the focus
  outline wears the theme's action colour and the "Back" link uses the theme's ink.
- **AI insights analyse only responses whose page showed the AI notice,** and the notice
  appears in the privacy strip of the form; AI edits never add the notice stamp.
- **Mail.** Sign-in codes no longer fail silently, mails are sent in the product's name
  instead of a workspace's, and avatars load only from known hosts.
- **PDF import** limits refuse a start that would wait too long, a failed import says why
  (in English and Dutch) and leaves no empty draft, and an import whose job died is
  expired as interrupted and frees its slot.
- The flow view's insights count submission paths, not answers; the required star follows
  the question title; dialogs have labelled close buttons, opaque surfaces and one
  stacking scale.

### Removed

- **The public app's platform metrics dashboard is gone.** The webapp no longer serves
  `/admin/metrics` (page, "Platform metrics" menu entry and client) and the backend and
  auth services no longer serve `GET /admin/metrics`.
  **Upgrade note:** the platform metrics dashboard now lives in the internal admin portal
  (reachable from the host only, behind a second factor). `PLATFORM_ADMIN_EMAILS` also
  lists the portal's super admins, so keep it set. The `ADMIN` role it grants after a
  verified sign-in, and the operator-only endpoints that check it (coupons, actions,
  plugin providers, user tags, `GET /persistence/status`), are unchanged.
- The broken `export-csv` route; the CSV download uses `.../all-submissions/export`.
- The unused `GOOGLE_AES_KEY` setting.

### Fixed

- **Found by running the real `deploy.sh` end to end** (`scripts/v4-compose-check.sh`):
  `deploy.sh` runs on a host that has only the Docker Compose plugin (`docker compose`;
  it looked the two words up as one command and did nothing there); a new install starts
  without an Unsplash access key the backend never reads; the Postgres containers are
  checked over TCP with a start period, so `deploy.sh` no longer races the image's
  temporary first-run server; nginx waits for the webapp and restarts; the jobs worker
  and the task runner no longer inherit the backend image's health check (they were
  reported unhealthy for good); `responses.check_undecryptable` and
  `responses.backfill_workspaces` read the keyset from the settings store first, as the
  documentation says (they refused with `keyset_missing` on every 4.0 stack).
- Builder: edits are never lost or published stale; leaving the editor never saves an
  emptied builder; the title editor saves its last keystrokes; the canvas toolbar acts on
  the question by id; deleting an ending or an outline question is one undo step.
- Respondent forms: a required question needs an answer with a value; typing that ends
  where it started leaves no undo step; the date picker shows only the month's days, its
  month arrows work and its text reads at 4.5:1 in every theme; the question page header
  is opaque over patterned pages; the privacy panel opens by default only when Start stays
  in view; only http(s) links open from the ending page's button; the share-my-email
  checkbox shows when it is checked; a page that is invalid scrolls to the question only
  where the page can scroll; videos load from YouTube or Vimeo only when the respondent
  presses play.
- A form's declared language survives undo, partial saves and bare reads and reaches the
  builder and the respondent page; new forms and copies answer with their language.
- A form saved at the same moment as another no longer loses the second save; a
  duplicated form's images are checked like a template copy; a page's question numbering
  is kept on save.
- Responses are written to a workspace's own copy by id, and scoped to the workspace they
  belong to.
- Action secrets and configuration are kept out of every response, and changing one
  action's credentials keeps the other actions' secrets.
- Local development: `API_PUBLIC_URL` unset no longer stops the stack from starting; the
  dev compose files bind every port to the loopback.
- Upgrading from 3.4.0: the first run of the admin roles script no longer fails (it grants
  only the columns that exist before the application migrations; the second run adds the
  rest), and a service whose response keyset is only in the settings store reads it from
  there instead of failing at start (an environment value still wins).

### Security

- **Deployment hardening.** The public webapp, the Temporal worker (which drives a browser
  on user-supplied URLs) and the Typeform service no longer receive the contents of
  `.env.deployment`; each reads an env file of its own (`.env.webapp`, `.env.worker`,
  `.env.typeform`) that `deploy.sh` creates once from the lines it reads. `deploy.sh` now
  starts the admin service, jobs worker, document sandbox and task runner, shows the setup
  token only once the admin service is healthy, keeps all generated and exported files
  owner-only, refuses a stack found under another compose project name instead of giving
  it new passwords, and decides the Mongo half of "does this stack hold data" itself.
  First-party services run with `no-new-privileges`, and the webapp, worker and Typeform
  service drop all capabilities. The Mongo seed no longer creates a `seeduser` account
  (and removes it from existing volumes) and passes no password on a command line.
  `OAUTHLIB_INSECURE_TRANSPORT` is no longer set in the shipped env template. The deploy
  workflow pins its actions by commit; `develop` and `master` still deploy to the
  development and staging stacks, and only production is deployed from release tags
  (`vX.Y.Z`), refusing any other tag name. `.env.deployment` is no longer tracked: the
  repository ships `.env.deployment.example`, from which `deploy.sh` creates a missing
  `.env.deployment` (mode 600, never overwriting one), and the compose file treats it as
  optional, so `docker compose config` works on a fresh checkout.
  **Not changed:** the Temporal worker still starts Chromium with `--no-sandbox` as root;
  it holds no secrets and drops all capabilities.
- **Temporal is no longer published on the host, and Umami's built-in login is replaced.**
  `docker-compose.deployment.yml` published Temporal's unauthenticated frontend on host
  port 7234; it is reachable on the compose network only now (`docker compose exec
  temporal temporal ...` from the host). Umami's admin login was the well-known
  `admin`/`umami` on a port the respondents' browsers have to reach: its dashboard is now
  published on `127.0.0.1:3004` only, port `3003` is nginx and serves the tracker only,
  and `deploy.sh` replaces the built-in login with a generated password after the first
  start (and on an upgrade when the built-in login still works), stored as the
  `UMAMI_PASSWORD` setting. The Temporal, Umami and Mongo databases take generated
  passwords on a new volume (the `MONGO_URI` setting is stored to match); a volume created
  by an earlier release keeps its password. The remaining internal-only credentials and
  ports are listed in `docs/admin-service.md`.
  **Upgrade note:** anything that used port 7234 must join the compose network; a reverse
  proxy that pointed at 3003 for the Umami dashboard must point at 3004. To sign in to
  Umami yourself: `./deploy.sh settings-env-export --keys UMAMI_USERNAME,UMAMI_PASSWORD
  --out FILE`.
- **Admin portal sign-in and store hardening.** Wrong email codes no longer lock the
  genuine admin out (they count per email and address; the second factor keeps its own
  lock), a flood against one sign-in cookie costs no database work and no audit rows, and
  the code-request limits no longer collapse into one bucket behind the Docker gateway
  address (which also logs a startup warning). Replacing the authenticator and making new
  recovery codes need a fresh code in the request, and new recovery codes mail every
  admin. The setup token cannot be burned by a flood, and a saved mail password is pinned
  to its TLS settings. Responses add HSTS (over TLS) and a deny-all `Permissions-Policy`.
  The portal's database roles are narrow (the admin role cannot read application data
  except through two functions that return counts; the task runner has its own roles per
  owning schema), and the integrity loop checks the audit chain incrementally.
- **The settings store checks key material when it is written.** Weak or malformed
  `AUTH_JWT_SECRET`, `AUTH_INTERNAL_NOTIFY_KEY`, `TEMPORAL_API_KEY`, `AUTH_AES_HEX_KEY`,
  `MASTER_ENCRYPTION_KEYSET` and custom-domain keys are refused on `settings-set`,
  `settings-import`, `bootstrap-keys` and in the portal. **Upgrade note:** a legacy short
  or low-entropy `AUTH_JWT_SECRET` is refused on import; replace it (everyone is signed
  out once) and import again. With `SETTINGS_STORE=required` a service refuses to start on
  a store older than its own snapshot, and the admin integrity check flags a store behind
  what running services report. The actions executor is no longer listed as a reader of
  the Fernet and internal API keys.
- **No more shipped signing and encryption keys.** `.env.deployment` used to contain
  concrete values for `AUTH_JWT_SECRET`, `AUTH_AES_HEX_KEY` (a Fernet key) and
  `MASTER_ENCRYPTION_KEYSET`; anyone could use them to forge session tokens and to decrypt
  or forge Fernet-encrypted data (OAuth and SSO state, form-action secrets, SCIM webhook
  secrets, Google credentials). They are gone from the file. `deploy.sh` generates its own
  and the services refuse to start when `AUTH_JWT_SECRET` or `AUTH_AES_HEX_KEY`
  (`AES_HEX_KEY` in the workers) is empty, not a valid Fernet key, or any value that was
  ever published in this repository; the error says what to set.
  **Upgrade, every stack must set its own values:**
  - With `deploy.sh`: re-run it. Values you set yourself in `.env.deployment` are copied
    into the root `.env` and kept; the published ones are replaced with new random values.
  - Rotating `AUTH_JWT_SECRET` signs everyone out once.
  - Data encrypted with the old `AUTH_AES_HEX_KEY` can no longer be read: reconnect Google
    Forms and Google Sheets, re-enter form-action secrets and regenerate SCIM webhook
    secrets. In-progress SSO and OAuth sign-ins restart.
  - Responses are encrypted with `MASTER_ENCRYPTION_KEYSET`, so a stack that already holds
    responses must keep the keyset it has used: `deploy.sh` stops and asks for it instead
    of generating a new one. Copy the `MASTER_ENCRYPTION_KEYSET` line from your previous
    `.env.deployment` into the root `.env`. That keyset was public too: anyone with access
    to the database could read those responses, so rotate it
    (`docs/response-keyset-rotation.md`).
  - Without `deploy.sh`: set your own `AUTH_JWT_SECRET` (`openssl rand -hex 32`) and
    `AUTH_AES_HEX_KEY` (a Fernet key) on the backend, jobs worker, auth and integrations,
    the same Fernet key as `AES_HEX_KEY` on the Temporal worker and the actions-executor,
    and keep your `MASTER_ENCRYPTION_KEYSET`. See `docs/DEVELOPERS_GUIDE.md`.
- **A published response encryption keyset is flagged, and can be rotated without losing
  data.** Every service that loads `MASTER_ENCRYPTION_KEYSET` logs a warning at startup
  when it holds a key that was published in this repository, naming the variable only.
  The keyset is not refused, because a new one could not read the stored responses.
  Instead the rotation (the admin tasks, or `python -m scripts.rotate_response_keyset`)
  adds a new AES-256-GCM primary key, re-encrypts answers, hidden fields, internal
  answers, feedback messages and Google credentials in batches (idempotent, resumable,
  with a dry run), and only then drops the old key, refusing while any value still uses
  it. Runbook, with the order across services, backups and rollback:
  `docs/response-keyset-rotation.md`.
- **The internal APIs no longer serve API docs by default, and 422 answers no longer echo
  the rejected input.** The backend, auth and Google services served `/docs`, `/redoc` and
  `/openapi.json` on their public path. They now serve them only when
  `API_DOCS_ENABLED=true` (off by default; the `.env.example` files turn it on for local
  development, and neither `.env.deployment` nor `docker-compose.deployment.yml` sets it).
  The public REST API's `/openapi.json` is unchanged. Request validation errors keep their
  `detail` list of `loc`, `msg` and `type` but drop `input` and `ctx`, so a rejected
  password, token or answer is not sent back.
  **Upgrade note:** self-hosters who used `/docs` on the internal APIs must set
  `API_DOCS_ENABLED=true`. The backend health check in `docker-compose.deployment.yml`
  now probes the public API document instead of `/api/v1/docs`; custom orchestration
  that probed `/docs` needs the same change.
- **Debug mode is off unless explicitly enabled.** `DEBUG` used to default to `true` in
  the backend, auth and Google integration services, and the deployment files did not set
  it, so a stack answered an unhandled server error with an HTML traceback (source, local
  paths). The code default is now `false`; the `.env.example` files set `DEBUG=true` for
  local development, and neither `.env.deployment` nor `docker-compose.deployment.yml` sets
  it (a pinned value would win over a change made in the portal).
  **Upgrade note:** self-hosters who relied on debug output must set `DEBUG=true`
  explicitly (for example in `.env.deployment`) and should turn it off again afterwards.
- **The client address can no longer be forged.** The backend used to believe
  `X-Forwarded-For` and `CF-Connecting-IP` from any private-network peer, so a request
  arriving through Swarm ingress or from another container could claim any address. It now
  trusts no proxy by default (the TCP peer is the client) and reads those headers only when
  the peer is inside `TRUSTED_PROXIES` (comma-separated IPs/CIDRs, IPv4 and IPv6;
  `API_TRUSTED_PROXIES` is accepted as an alias), walking `X-Forwarded-For` from the right
  and taking the first address that is not a trusted proxy. The backend warns once when a
  private peer sends forwarding headers while `TRUSTED_PROXIES` is empty.
  **Upgrade note:** self-hosters behind a reverse proxy or load balancer must set
  `TRUSTED_PROXIES` (in the root `.env`, passed through by
  `docker-compose.deployment.yml`) to the proxy's address(es), or all clients look like
  the proxy and share its rate limits. Hosted stacks that set `API_TRUSTED_PROXIES` keep
  working, but should list the private networks they previously relied on being trusted
  implicitly.
- **AI features are bounded.** Form generation's tool loop stops after
  `AI_MAX_TOOL_ITERATIONS` round trips (default 10) or `AI_MAX_TOOL_CALLS` tool calls (30)
  with a clear error; every call has an output token cap and timeouts (504 `ai_timeout`);
  model JSON is validated and retried once before a clean 502. The AI endpoints are rate
  limited per user (10/min) and per workspace (30/min) with a 429, and each workspace has a
  daily request and token counter with optional caps (`AI_DAILY_REQUEST_BUDGET`,
  `AI_DAILY_TOKEN_BUDGET`, off by default). Content people wrote is fenced as data in every
  prompt, and AI paths log error types and counts only. AI proposals apply only to the
  form version they were made from. See backend/AGENTS.md "AI limits".
- Smaller fixes: the response encryption helper always encrypts values that start with the
  ciphertext prefix; the Unsplash routes answer signed-in people only; an invitation can
  be deleted only within its own workspace; analytics events no longer carry the user's
  email; the document sandbox decodes and re-encodes logos and fetched pictures; a
  disabled billing owner keeps no break-glass access; the settings operations write only
  the caller's workspace.

## [3.4.0] - 2026-10-06

### Added

- **Several owners per workspace** with equal rights, managed on the Members page. A
  billing owner of a shared workspace cannot be deleted, and directory sync (SCIM)
  deactivates co-owners like any member.
- **Plain-language check in the builder**: rule-based tips under the question being
  edited.
- **Privacy panel on every respondent form** (English and Dutch), with honest defaults
  that are checked before a form is published, a "why we ask this" note per question
  (required of new forms only), and a retention period that is applied to every
  submission. Seeded contact questions say why they ask.
- Single sign-on tests explain what failed (new `sso_email_missing` code, claim names,
  Entra ID and Keycloak setup help).

### Fixed

- Polis listens on all of its networks; a deleted account's email is no longer sent to
  Brevo; the privacy panel states only what is true; publish checks see the builder's
  latest edits.

## [3.3.2] - 2026-10-06

### Fixed

- A custom domain that is being migrated can be removed and added again.
- Every webapp route is rendered per request, so runtime settings such as `SSO_ENABLED`
  take effect without a rebuild.

## [3.3.1] - 2026-10-06

### Added

- The single sign-on interface is switched on at runtime with `SSO_ENABLED`.

## [3.3.0] - 2026-10-06

### Added

- **Workspace roles**: Owner, Admin, Editor, Reviewer, Viewer and Privacy officer, with one
  authorization service behind forms, responses, members, settings, groups and imports.
  Members can be invited with a role and have their role changed; ownership can be
  transferred. Privacy officers complete deletion requests and never read answers. The
  webapp hides controls a member's role cannot use. The CSV download needs
  `response.export` on the server. See `docs/enterprise-access-model.md`.
- **Single sign-on** through Ory Polis, off by default (an overlay,
  `docker-compose.sso-deployment.yml`, runs it): "Sign in with SSO", a settings page for
  workspace owners, verified-domain and seat checks, SSO-required workspaces and Viewer as
  the default SSO role. See `docs/sso.md`.
- **Directory sync (SCIM)** on the single sign-on page: provisioning, group-to-role
  mapping, a resync with a safety stop, and seats that follow the directory.
- The hosted Custom Domain API is supported.

### Changed

- uv is pinned to 0.12.23 in the images and in CI, and the backend tests run on four
  parallel workers.

### Fixed

- Yes/no questions always offer Yes and No; rating stars register clicks and show the
  rating under the pointer; public forms get their own title and link preview; the
  responder header stays readable while scrolling and every answer field says Optional.

## [3.2.0] - 2026-10-04

### Added

- **Verified email domains**: a workspace proves it owns a domain with a DNS TXT record
  (Domains page). See `docs/verified-domains.md`.
- **Revocable sessions** with short-lived access tokens; the sessions are listed and can be
  ended in account settings.
- A permission catalogue and one authorization service (the first step of the roles in
  3.3.0).

### Security

- **The internal job API key must be configured.** The backend's internal job routes
  (called by the Temporal worker and the actions-executor with the `api-key` header)
  require a configured key: an unset, empty or `random_api_key` value is no longer
  accepted, the routes answer 503 until one is set, and the backend and both workers log an
  error at startup. The key is compared in constant time, and the settings no longer ship
  a default. **Upgrade:** `deploy.sh` generates `TEMPORAL_API_KEY` into the root `.env` and
  `docker-compose.deployment.yml` passes it to the backend and the worker; other
  deployments set the same value as `TEMPORAL_API_KEY` (backend) and `API_KEY` (worker,
  actions-executor).
- Only verified custom domains become allowed CORS origins.

### Fixed

- The owner of a disabled workspace keeps read and privacy access; workspace permissions
  are cached per user and dropped on sign-out; a failed domains fetch shows an error with a
  retry.

## [3.1.1] - 2026-10-04

### Security

- Workspace endpoints are scoped to members and their own data; provider sign-ins link to
  an account only by a verified email; only the backend may trigger notification mails and
  the auth service's internal API requires the internal key; the submitter's identity is
  taken only from the signed-in user; only admins switch responding to submissions.

### Fixed

- An account already deleted in auth counts as deleted.

### Added

- `docs/enterprise-access-model.md`: roles, permissions and form-level scope.

## [3.1.0] - 2026-10-03

### Added

- **Respond to submissions**: creators can add feedback to a response and the submitter is
  mailed a notice; enabling it is admin-only.
- A platform admin metrics page and `GET /admin/metrics` for platform admins;
  `PLATFORM_ADMIN_EMAILS` names them (removed again in 4.0.0, where the metrics live in
  the admin portal).

### Fixed

- The date picker's month arrows did nothing.

## [3.0.0] - 2026-10-03

### Added

- **PDF import**: upload a PDF and get a draft form, with progress and review screens.
  Pages are rendered and structured inside an isolated document sandbox container with a
  syscall filter; text is recovered (including legacy Devanagari fonts); filled-in answers
  are kept out of the questions; staff-only parts become internal fields and tables become
  repeating groups. A document is sent to an AI provider only with consent.
- **Repeating groups**: a group of questions respondents fill several times (one block per
  applicant, family member, employer, item) between a minimum and maximum, with "Add
  another <item>" / "Remove" controls and required questions per item. Answers are stored
  per item under the group (`{type: "group", items: [...]}`, additive: existing responses
  are unchanged) and limits are enforced on the server too. Inside an item, logic and pipes
  that refer to a sibling question use the same item; outside, logic works on the group as
  a whole and pipes offer the item count, a joined list and sum, average, minimum and
  maximum. The submission view shows one card per item. CSV and Google Sheets exports use
  columns per item for groups of up to 5 items and a separate table above that. The AI
  form-edit ops (chat, MCP) can create groups. Not yet: nested groups, hidden or calculated
  fields and file uploads inside groups, prefilling items.
- **Internal fields** that staff fill in after submission; they are never listed in
  on-submit action payloads.
- **AI consent**: workspaces opt in before any provider call, each form has its own consent
  for AI insights on responses, and respondents see an AI notice.
- A date picker label and date rules; headings in text blocks.
- **PostgreSQL support, opt-in**: a schema per service with Alembic, every repository
  behind a Mongo/Postgres routing seam, background jobs on Postgres (procrastinate), and a
  Mongo to Postgres migration CLI with a cutover runbook (`docs/postgres-cutover-runbook.md`).
  With every flag at its default the data stays in MongoDB.
- The custom-domain service is integrated through its SDK (`docs/custom-domain.md`).

### Changed

- Services refuse to start on a database schema older than the code. `deploy.sh` runs the
  migrations itself; a deployment that does not use it must run them before the release or
  set `DB_AUTO_MIGRATE=true` (see the cutover runbook). With every flag on Mongo nothing is
  checked.
- Response times are stamped on the server.

### Fixed

- Formula-like answers stay text in CSV and Google Sheets exports; file downloads are
  signed for the key the file is stored under; the responses table shows answers from every
  form version; form group visibility shows what was saved; a text answer is committed when
  the field loses focus; local variable values are never printed in tracebacks.

## [2.3.4] - 2026-09-06

### Fixed

- Form all-submissions requires workspace membership.

## [2.3.3] - 2026-09-02

### Added

- A legacy invitation page and better invitation handling.

### Changed

- The deployment workflow is simplified and deploys through Docker Manager (see
  `README.md`, "CI deployments").

## [2.3.2] - 2026-08-24

### Added

- AI response summaries and insights (opt-in), AI edits of form settings (purpose,
  retention and trust metadata), and conditional-logic operations plus a blank `create_form`
  MCP tool.
- PKCE for the Google OAuth sign-in.
- S3-compatible storage configuration, with RustFS for local development.

### Changed

- One `react-i18next` instance across the webapp (translations had broken); dependency
  majors migrated and unused dependencies removed.

### Fixed

- The post-submit crash on forms without a thank-you page; the builder and form cards show
  the workspace identity instead of the product logo; PRO activation errors are surfaced; the
  access token is re-minted when the plan changes out of band.

## [2.3.1] - 2026-07-13

### Fixed

- Analytics parameter names for Umami 3.x.

## [2.3.0] - 2026-07-13

A trust-first redesign of the responder form, the builder and the dashboard, AI-assisted
form building, form theming, and self-hosted analytics.

### Added

- **AI-assisted form building**: a form-editing engine, an AI profile of your organisation
  that grounds generation, a chat panel in the builder, a compliance review with per-finding
  fixes, a living preference memory, and workspace API keys with an MCP server.
- **Answer piping / recall**: question titles can reference earlier answers or hidden fields
  ("Thanks, @name!") via an "@ Answer" menu in the builder's title toolbar, resolved live for
  responders. Plain-text surfaces support `{{field:<id>}}` / `{{hidden:<name>|fallback}}`
  tokens. Pipes referencing deleted fields are pruned automatically.
- **Hidden fields (URL parameters)**: creators declare parameter names (for example
  `utm_source`) form-wide; values are captured from the share link (declared names only),
  submitted with the response, encrypted at rest like answers, and shown in the response
  detail view. `?field_<id>=value` parameters prefill text-like input fields.
- **Theming**: custom theme colours, saved workspace themes (Themes page), theme dropdown,
  backgrounds (colour, gradient, pattern or image), form styles (classic, sheet, studio), a
  12-column grid for field widths, and contrast-verified presets (WCAG 2.1).
- **Conditional logic** with a flow (graph) view of jumps, drop-off analytics, and a tabular
  input field.
- Branded 404 and 500 pages, human-friendly default form slugs, richer form-list cards.
- Self-hosted product analytics: Umami ships as a Docker Compose service (its own Postgres)
  and the backend finds or creates its Umami website on startup, so no self-hosted
  deployment phones home. Form views are attributed to a canonical
  `/{workspace_name}/forms/{slug}` path. A flow-native template gallery is seeded on startup.
- `docker-compose.deployment.yml` health checks with `depends_on: condition: service_healthy`
  gating; `deploy.sh` starts Umami and generates `UMAMI_APP_SECRET` on first run.
- Open-source community files (`CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`, `SECURITY.md`,
  issue and PR templates, `SUPPORT.md`, `GOVERNANCE.md`, `ROADMAP.md`, `CODEOWNERS`, this
  changelog), `AGENTS.md` guidance files, `docs/ARCHITECTURE.md`, continuous integration
  (`ci.yml`), Dependabot configuration, a frontend test suite (Vitest + Testing Library)
  and Mailpit for local email.

### Changed

- **Responder form and portal redesigned for trust.** Questions render at 24px/600 ink with
  one bordered input per field type and a visible themed focus ring; buttons say what
  happens; a trust strip links "How your data is used" and "View or delete your response",
  and is visible while building. The responder portal (where "view or delete your response"
  lands) shows the form's purpose, identifiable receipts and the right to delete, and
  submission details wear the workspace's brand, not the platform's.
- **Builder.** Insert, Text block and Logic are always visible; a Saving / Saved indicator
  reports autosave; page duplicate remaps internal references; a Fit / 100% zoom; the
  drawer is split into Page, Form and Design tabs; trust and privacy are authored in the
  Form tab; the builder loads the draft it edits.
- **Form details page** has five always-visible tabs (Preview, Responses, Analytics, Share,
  Settings); the sidebar is grouped into Collection, Your site and Workspace; one vocabulary
  (workspace and site); workspace settings open inside the site frame.
- **Forms and responses are unlimited on every plan**, and the dashboard chrome is
  de-branded (a quiet "Powered by bettercollected" caption).
- **Anonymity now holds at the account level**: verifying your email no longer links
  anonymous submissions to your account, and an anonymous response is reachable only
  through its submission number.
- Corrected `docs/DEVELOPERS_GUIDE.md` to the uv + yarn workflow, rewrote `README.md`, sped
  up the backend test suite (about 137s to 5s), aligned toolchain versions, and batched
  routine dependency updates.

### Fixed

- **Anonymity is enforced.** The backend accepted the `anonymize` flag but stored the
  signed-in email as `dataOwnerIdentifier` anyway. Anonymous responses now store no owner
  identifier and no email, only a one-way hash so the responder can still find and delete
  their own submission, and anonymous responders can request deletion. Sharing your identity
  is opt-in (the checkbox starts unchecked).
- Deletion requests can be fulfilled from the dashboard, with a confirmation, and the
  table and counters refresh.
- Umami pageview double-counting (automatic tracking off, one canonical event per form
  view) and the `/stats` endpoint against current self-hosted Umami.
- `docker-compose.deployment.yml`: Temporal's `DB=postgresql` was never a valid driver name
  (Temporal had likely never started successfully through this file), and Temporal's
  Postgres is pinned to `postgres:15-alpine` on a named volume. `install.sh` referenced
  Poetry and a per-service `Makefile` that no longer exist and is rewritten to `uv sync`.
- Google login (canonical OAuth scopes), the Temporal client and the OTP mail on the main
  event loop, startup crashes with pydantic v2 and beanie 2.x, forms listing pagination,
  React 19 form-rendering crashes, the editor auto-saving on load, and numerous Dependabot
  security advisories.

### Security

- Removed committed Stripe/Sentry secrets from `auth/.env.example` (placeholders now).
  **Note:** these values still exist in git history and should be rotated and scrubbed
  before/at public release; see `SECURITY.md`.

## [2.2.0] - 2026-02-27

- Baseline for this changelog. See the
  [v2.2.0 release](https://github.com/bettercollected/bettercollected/releases/tag/v2.2.0)
  and earlier tags for prior history.

[Unreleased]: https://github.com/bettercollected/bettercollected/compare/v5.4.1...HEAD
[5.4.1]: https://github.com/bettercollected/bettercollected/compare/v5.4.0...v5.4.1
[5.4.0]: https://github.com/bettercollected/bettercollected/compare/v5.3.1...v5.4.0
[5.3.1]: https://github.com/bettercollected/bettercollected/compare/v5.3.0...v5.3.1
[5.3.0]: https://github.com/bettercollected/bettercollected/compare/v5.2.0...v5.3.0
[5.2.0]: https://github.com/bettercollected/bettercollected/compare/v5.1.0...v5.2.0
[5.1.0]: https://github.com/bettercollected/bettercollected/compare/v5.0.2...v5.1.0
[5.0.2]: https://github.com/bettercollected/bettercollected/compare/v5.0.1...v5.0.2
[5.0.1]: https://github.com/bettercollected/bettercollected/compare/v5.0.0...v5.0.1
[5.0.0]: https://github.com/bettercollected/bettercollected/compare/v4.4.0...v5.0.0
[4.4.0]: https://github.com/bettercollected/bettercollected/compare/v4.3.0...v4.4.0
[4.3.0]: https://github.com/bettercollected/bettercollected/compare/v4.2.0...v4.3.0
[4.2.0]: https://github.com/bettercollected/bettercollected/compare/v4.1.2...v4.2.0
[4.1.2]: https://github.com/bettercollected/bettercollected/compare/v4.1.1...v4.1.2
[4.1.1]: https://github.com/bettercollected/bettercollected/compare/v4.1.0...v4.1.1
[4.1.0]: https://github.com/bettercollected/bettercollected/compare/v4.0.14...v4.1.0
[4.0.14]: https://github.com/bettercollected/bettercollected/compare/v4.0.13...v4.0.14
[4.0.13]: https://github.com/bettercollected/bettercollected/compare/v4.0.12...v4.0.13
[4.0.12]: https://github.com/bettercollected/bettercollected/compare/v4.0.11...v4.0.12
[4.0.11]: https://github.com/bettercollected/bettercollected/compare/v4.0.10...v4.0.11
[4.0.10]: https://github.com/bettercollected/bettercollected/compare/v4.0.9...v4.0.10
[4.0.9]: https://github.com/bettercollected/bettercollected/compare/v4.0.8...v4.0.9
[4.0.8]: https://github.com/bettercollected/bettercollected/compare/v4.0.7...v4.0.8
[4.0.7]: https://github.com/bettercollected/bettercollected/compare/v4.0.6...v4.0.7
[4.0.6]: https://github.com/bettercollected/bettercollected/compare/v4.0.5...v4.0.6
[4.0.3]: https://github.com/bettercollected/bettercollected/compare/v4.0.2...v4.0.3
[4.0.2]: https://github.com/bettercollected/bettercollected/compare/v4.0.1...v4.0.2
[4.0.1]: https://github.com/bettercollected/bettercollected/compare/v4.0.0...v4.0.1
[4.0.0]: https://github.com/bettercollected/bettercollected/compare/v3.4.0...v4.0.0
[3.4.0]: https://github.com/bettercollected/bettercollected/compare/v3.3.2...v3.4.0
[3.3.2]: https://github.com/bettercollected/bettercollected/compare/v3.3.1...v3.3.2
[3.3.1]: https://github.com/bettercollected/bettercollected/compare/v3.3.0...v3.3.1
[3.3.0]: https://github.com/bettercollected/bettercollected/compare/v3.2.0...v3.3.0
[3.2.0]: https://github.com/bettercollected/bettercollected/compare/v3.1.1...v3.2.0
[3.1.1]: https://github.com/bettercollected/bettercollected/compare/v3.1.0...v3.1.1
[3.1.0]: https://github.com/bettercollected/bettercollected/compare/v3.0.0...v3.1.0
[3.0.0]: https://github.com/bettercollected/bettercollected/compare/v2.3.4...v3.0.0
[2.3.4]: https://github.com/bettercollected/bettercollected/compare/v2.3.3...v2.3.4
[2.3.3]: https://github.com/bettercollected/bettercollected/compare/v2.3.2...v2.3.3
[2.3.2]: https://github.com/bettercollected/bettercollected/compare/v2.3.1...v2.3.2
[2.3.1]: https://github.com/bettercollected/bettercollected/compare/v2.3.0...v2.3.1
[2.3.0]: https://github.com/bettercollected/bettercollected/compare/v2.2.0...v2.3.0
[2.2.0]: https://github.com/bettercollected/bettercollected/releases/tag/v2.2.0

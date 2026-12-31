# backend/AGENTS.md

Scoped guidance for the **core API** service. Read the root [../AGENTS.md](../AGENTS.md) first.

## Role

The FastAPI hub that the webapp and other services talk to. Owns workspaces, forms, responses, responders,
consent, templates, media, billing glue, analytics, and the **provider plugin proxy**. Serves on **:8000** under
prefix `/api/v1`.

## Where things live (note the double nesting: `backend/backend/…`)

```
backend/
  pyproject.toml, run.sh, Makefile      # outer: tooling
  backend/
    app/
      controllers/    # class-based routes (classy-fastapi Routables) — one file per domain
      services/       # business logic (~40 services) — the fat layer, DI-injected
      repositories/   # data access (Postgres): the repositories in postgres/*.py
      schemas/        # stored document definitions (Record classes) == the collections 4.0 had in MongoDB
      models/         # DTOs (dtos/), dataclasses/, enum/, types/, filter_queries/
      handlers/       # startup wiring: logging
      middlewares/    # DynamicCORSMiddleware, timing
      schedulers/     # form_schedular.py: expired-response deletion, called by workers via /temporal
      jobs/           # procrastinate app, tasks, worker and schema entrypoints (JOBS_BACKEND=postgres)
      container.py    # dependency-injector AppContainer (wires repos -> services)
      router.py       # aggregates all routers into root_api_router
      asgi.py         # get_application() app factory
    config/           # settings: api, auth, database, temporal, aws, redis, apm, openai, umami
    cli/              # `backend serve` -> gunicorn+uvicorn (prod)
    tests/
```

## Request layering (follow this — don't shortcut it)

`Controller (HTTP shape) → Service (business logic) → Repository (Postgres access) → Record`

- New endpoint: add a method to the relevant Routable in `controllers/`, decorated appropriately; put logic in a
  `services/` class; do all data access through a `repositories/` class. Wire new services/repos in `container.py`.
- Never query the database directly from a controller.

## Authorization (workspace permissions)

Every workspace-scoped access decision goes through `services/authorization_service.py`
(docs/enterprise-access-model.md). Services name the permission an action needs —
`authorize(user, Permission.X, workspace_id, form_id=None)` raises 403 (then 404 when `form_id` is
not a form of that workspace), `has_permission(...)` returns a bool for "staff view or public view"
branches. Never compare `owner_id` or roles in a service, and never decide access from a
membership read directly: access goes through `AuthorizationService`.

- **Catalogue:** `models/enum/permission.py` (`workspace.manage`, `members.manage`, `form.edit`,
  `response.read`, ...). **Roles** (`models/enum/workspace_roles.py`, mapped in
  `ROLE_PERMISSIONS`, the doc's §2 table): every owner holds all, the billing owner (`owner_id`)
  and each member with role `OWNER` alike (`is_owner_membership`; an active membership either
  way); `ADMIN` all but `workspace.billing`; `EDITOR` forms and responses; `REVIEWER` read and
  annotate; `VIEWER` read; `PRIVACY_OFFICER` `form.read`, `privacy.manage`, `analytics.read`,
  `audit.read` and never `response.read/annotate/export`. Each role grants only its own set.
  `COLLABORATOR` is the stored spelling of `EDITOR` (never rewritten; write `stored_role(...)`, report
  `canonical_role(...)`); `roles: []` (legacy) is an Editor; an unknown role grants nothing.
  A disabled membership grants nothing; in a disabled workspace (billing owner downgraded) only
  owners keep `form.read`, `response.read/export/delete`, `privacy.manage` and `analytics.read`
  (a downgrade never disables an owner's membership).
- **Members:** `PATCH /workspaces/{id}/members/{user_id}` changes a role (`members.manage`; never
  one's own, never above the caller's own permissions, so only owners give `OWNER`; only owners
  change or remove an owner; never the billing owner's; a workspace always keeps an active owner);
  invitations carry a role; `POST .../members/{user_id}/make-billing-owner` (`workspace.billing`,
  any owner; `.../transfer-ownership` is its old name) moves `owner_id` to another active owner,
  refused for a default workspace or a paid one (billing hangs off the billing owner's account) —
  `services/workspace_members_service.py`, rules in docs/enterprise-access-model.md "Owners". A Privacy officer also deletes a response
  with a *pending* deletion request (`privacy.manage`) and never holds the answer permissions,
  whatever other role they have. MCP/API-key calls also require the key's creator to hold the
  scope's permission at call time (`services/api_access.py` `SCOPE_PERMISSIONS`, shared
  by MCP and the public API).
- **Webapp:** `GET /workspaces/{id}/permissions` returns the caller's effective permissions; the UI
  gates controls with `useWorkspacePermissions().can(...)` (owners: `workspace.billing`).
- **Respondent paths** (a submitter's own submission, receipts, "my submissions", their deletion
  requests) authorise by the submitter's identity, not through permissions. Platform admin
  (`get_logged_admin`) is separate.
- **Form-level access** (`services/form_access/`, behind `FORM_ACCESS_ENABLED`, off by default):
  `authorize/has_permission/effective_permissions(..., form_id=...)` also apply the member's
  grants on that form (`form_access_grants`, to a person or a team of `member_groups`) and the
  form's access mode (`settings.access_mode`: `restricted` = only Owners, Admins, the creator and
  grant holders; a Private form without a mode counts as restricted). The decision is the pure
  `resolve()` in `model.py`; `FormAccessService` only feeds it. A grant gives form-scoped
  permissions only, capped by its role (never `form.delete`; `response.export` for Reviewer and
  Viewer grants only with the `export` flag), and never applies to a Privacy officer. A restricted
  form a member has no way into answers 404 like an unknown id. Off, or for an Owner or Admin, no
  query is added. Nothing is cached across requests; a form's facts are remembered on the
  request context only. Pass `form_id` wherever the action is on one form, and never write
  `access_mode` from caller input (the repository keeps the stored value when it writes the
  settings back). The routes (`controllers/form_access_router.py`, `FormAccessAdminService`) are
  the only writers of teams, grants and the mode: each writes its audit row first
  (`services/form_access/audit.py`, ids only), calls `FormAccessService.invalidate()` after the
  write, and the repositories refuse a form, person or team outside the workspace themselves.
  Anything that deletes a form, member, account or workspace calls `FormAccessCleanup`
  (whatever the switch says). The switch is environment-only until released.
- **API key roles and form scope** (`services/api_key_roles/`, behind `API_KEY_ROLES_ENABLED`, off by
  default, environment-only until released): a key carries an optional `role` (null = as its
  creator) and a `form_scope` (`all` or `listed`; a listed key opens only forms it holds a
  `form_access_grants` row for, `subject_type='key'`). A key's permissions on a form are the creator's
  current decision intersected with the role ceiling and the row ceiling (`key_decision`), recomputed
  per request and never wider than the creator. Every key decision goes through `services/api_access.py`
  only; `acting_user(key)` is the one factory and carries the role ceiling (`User.key_ceiling`) so
  services cannot exceed it. A form outside a listed key answers 404 like a missing one. Key rows are
  not grants of the member-facing routes: the grant repository's list/find/delete see `user` and
  `group` rows only. Off: setting a role or list is 422 `api_key_roles_off`, limits already stored
  are still enforced, and a key with neither limit takes the old path with no new query.
- **Tests:** a new workspace endpoint gets a row in `tests/app/controllers/test_permission_matrix.py`.

## Adding a route

Routers are registered in [backend/app/router.py](backend/app/router.py) via the `@router(...)` decorator
(classy-fastapi Routables) or `register_plugin_class` (the plugin proxy). Follow an existing controller
(e.g. `workspace_forms.py`) as a template — constructor injection, `self.router` methods, camelCase response models.

## Persistence (PostgreSQL only since 4.1)

Application data lives in PostgreSQL (`app-postgres`, schema `app`); the MongoDB of 4.0 is read only by the import
(`python -m backend.migrate`), with pymongo. There is no Beanie, no routing between stores, no mirror and no shadow
read. Runbook of the move: `docs/postgres-cutover-runbook.md`. What that means when you touch data code:

- **Every group is served from Postgres only (4.1)** (`POSTGRES_ONLY_GROUPS` in `backend/db/groups.py`: `refdata`,
  `analytics`, `ai`, `actions`, `identity`, `forms` and `responses`): there is no Mongo repository and no routing. The
  documents are `common.records.Record` classes, the repositories the `app/repositories/postgres/*.py` classes on
  `RecordRepository` (the container hands them out directly), and a `DB_*__<group>` flag other than `postgres`
  refuses the start (`load_backend_flags`; the store settings of the cutover are read for that refusal alone, the
  service-wide `DB_READ_SOURCE` / `DB_WRITE_MODE` mean nothing to the backend). No query joins across groups: the workspace repository reads a
  workspace's copy of an action through the actions repository, the template repository reads the title of the
  workspace a template was imported from through the workspace repository (`with_origin_titles` in
  `postgres/forms.py`), and the responses repository reads a form's title and importer through the forms
  repositories (`form_titles` / `form_importers` in `app/repositories/response_scope.py`). A fresh store gets its
  reference data from `python -m backend.seed_refdata`. What remains of the 4.0 dual run is the import tooling
  (`common/db/migrate/`: backfill, verify, reconcile, `resolve-outbox`, tombstones, the verified marker), with its tests
  (`tests/app/migrate/routed.py` keeps a test-only migrating group, `responses`, so verify and reconcile stay covered;
  the 4.0 Beanie classes it plants in a real Mongo are frozen in `tests/app/db/beanie_originals.py`, Beanie being a
  test-only dependency).
  Startup (API, job worker, `backend.scim`) and `seed_refdata` refuse while one of their collections has Mongo documents,
  an empty table and no finished backfill (`backend/db/mongo_import_guard.py`, a wrapper of the shared core `common/db/migrate/import_guard.py`, which auth and the
  Google integration use too; fix: `python -m backend.migrate --group
  <g> backfill`; override `DB_DISCARD_UNIMPORTED_MONGO_DATA`); a set but unreachable `MONGO_URI` refuses too, so
  Mongo-less tests run with `MONGO_URI=""`. `verify`/`reconcile` skip these groups by default and exit 2 when one is
  named (`Target.postgres_only_groups`).
- **Adding or changing a repository method:** implement it on the Postgres repository. A read-then-write that depends
  on what it read (merge into a stored answer set, close a deletion request, replace a group's members) runs in one
  transaction on the stored row, locked with `SELECT ... FOR UPDATE` (`_locked_doc`, the forms repository's
  `_locked_draft`) or, where no row exists yet, under a transaction-scoped advisory lock on the natural key
  (`_advisory_lock`): never write back a copy read earlier. Relation documents get `derived_id` so a repeated write
  addresses the same row. Timestamps come from `common.clock.utcnow()`; `record.touch()` where Mongo's `save()` moved
  `updated_at`. Responses stay encrypted at rest: the repository stores and returns the ciphertext (`answers`,
  `hidden_fields`, `internal_answers`, feedback) and never decrypts, logs or queries it, except `patch_form_response`,
  which merges into the decrypted answers inside its transaction and encrypts them again.
- **Joins:** SQL joins only within a group; a `$lookup` into another group's collection is *composed* through that
  group's repository (see `postgres/forms.py`, `response_scope.py`). Never query Mongo or Postgres from a service or controller.
- **No Beanie, no Mongo client in the application.** `common/tests/test_no_beanie_in_runtime.py` fails when a
  runtime module imports Beanie (or Motor, mongomock) or a service lists it among its runtime dependencies. The only
  Mongo access is the import's own pymongo client (`common/db/migrate/`, `backend/db/mongo_import_guard.py`).
- **Rows:** `backend/db/models.py` — one table per collection, typed spine columns `GENERATED` from the `doc` JSONB
  (query only spine columns; add one + an Alembic revision under `backend/migrations/` when a query needs a new
  field). Migrations run as the service role (`bc_app`), never as the superuser.
- **Mongo is not used:** the backend, its job worker, auth and the Google service never connect to it
  (`/persistence/status` reports `"mongo": {"used": false, "status": "not used"}`). The one exception is the startup check
  for unimported 4.0 data, which opens a client of its own while `MONGO_URI` is set. A test that drives Mongo itself (the
  import tooling) goes on `MONGO_DRIVEN` in `tests/conftest.py` (CI's Postgres shards run without Mongo; docs/ci.md);
  such a session also sets the frozen 4.0 Beanie classes up on the test Mongo (`mongo_database()`).
- **Schema check at startup** (`common/db/schema_guard.py`, wired in `backend/db/startup.py`; auth and google pass
  their own `MigrationTarget` in their `asgi.py`): the service refuses to start unless Postgres is configured and
  reachable and its schema is at the code's Alembic head (and, for the backend, procrastinate's `jobs` tables exist when
  a job kind is on Postgres). `deploy.sh` migrates explicitly; `DB_AUTO_MIGRATE=true` (default
  off) makes each service run `alembic upgrade head` in-process at startup instead, serialised across replicas by a
  per-schema Postgres advisory lock (a waiting replica gives up after `DB_AUTO_MIGRATE_LOCK_WAIT_SECONDS`, default
  300; the migration's own DDL waits at most 60s for a table lock). A new revision has to ship with the code that
  needs it. A database migrated *past* the image (a rollback) only logs a warning and starts, so **migrations must
  be expand-only**: never drop or rename what the previous release still uses in the same release that stops using
  it. They also run in one transaction, so no `CREATE INDEX CONCURRENTLY` / `autocommit_block` — ship that as a
  manual step. Tests: `common/tests/test_schema_guard.py`,
  `tests/app/db/test_auto_migrate.py` (real throw-away database initialised by `postgres/init`).
- **`backend/admin/`** is a separate, internal admin service's package: its own schema `admin` and Alembic chain
  (`backend/admin/alembic.ini`, revisions `0001_…`, run as the migration role `bc_admin_mig`, runtime role `bc_admin`
  via `ADMIN_DATABASE_URL`; roles created by `postgres/ensure-admin-roles.sh`), keys derived from
  `SETTINGS_MASTER_KEY`, and an append-only, HMAC-chained `audit_log` (`services/audit.py`; verify with
  `python -m backend.admin audit-verify`). It must never import `backend.app.router/container/controllers` or
  `common.services.crypto_service` (tests enforce it). New admin tables need explicit grants in their revision: there
  are deliberately no default privileges. Sessions, email-code sign-in, CSRF and gate levels 2-4 live in
  `services/sessions.py`, `services/signin.py`, `gate/checkers.py`, `gate/csrf.py` and `controllers/portal.py` (pages are
  Jinja2 templates with no inline script or style; details in `docs/admin-service.md`). The viewing pages (dashboard, health, configuration, metrics, audit log, sessions) are in `controllers/pages.py`, `services/pages.py` and `repositories/views.py`; they are GET-only at the second-factor level and never select secret values. The settings and task pages (which change state, behind a fresh code) and the setup wizard are described in `docs/admin-service.md`. Platform counts come from two definer functions, `admin.platform_counts_app()` and `admin.platform_counts_auth()` (created by `postgres/ensure-admin-roles.sh`, each owned by a NOLOGIN role of its own schema, `bc_count_app` / `bc_count_auth`, with column-level SELECT on that schema only; never a superuser, they call only `pg_catalog` functions, no definer function may read tables of more than one owning role; the admin roles cannot read `app`/`auth`; `repositories/views.py` combines the answers as data). The Health page reads the other schemas' Alembic revisions and mirror-outbox counts the same way (`admin.schema_revision_<schema>()`, `admin.outbox_counts_<schema>()`, owners `bc_count_app` / `bc_count_auth` / `bc_count_google`), against heads parsed from the revision files in the image (`schema_heads.py`; `backend/Dockerfile` copies the auth and Google ones). Admin writes are serialised by row locks (`admin.take_lock`, migration 0013), never advisory locks; the runner's audit rows go through `tasks.audit_append` / `settings.task_write_keyset` (migration 0015), the runner role has no access to `admin.audit_log`; settings history rows are never updated (re-wraps append to `settings.history_wraps`). Pages show a permanent reminder to back up `SETTINGS_MASTER_KEY`. Tests: `tests/admin/`.
- **The outbox of 4.0** (`mirror_write_failures`, a Postgres table per schema and the Mongo collection a 4.0 stack
  wrote) is read by `resolve-outbox` and drained by `reconcile` during the import; nothing writes it in 4.1. The
  effective flags (the jobs backends) are logged at boot and served on `GET /persistence/status` (admin).
- **Operator commands** that touch application data (`jobs-sweep`, `backend.custom_domain`,
  `backend.membership_duplicates`) go through the container's repositories, booted with `backend/cli_store.py`
  (`open_container`, Postgres only), never a raw Mongo collection. The admin tasks and the break-glass scripts cover
  Postgres alone (`plan_task_stores`, `admin/tasks/impl/responses_common.py`): `stores: mongo` and `both` refuse
  `store_retired` before anything connects, no write mode is read, and `keyset.drop_old` needs the signed
  `mongo_retired` param (`store_retired` without it) and a finished 4.0 import (`import_incomplete`:
  `MONGO_URI` set on the runner, or an unfinished backfill in `migration_progress`).
- **Key rings (`AUTH_JWT_SECRET`, `AUTH_AES_HEX_KEY`):** each setting holds `<current>[,<previous>]`
  (`common/settings/key_ring.py`; docs/auth-key-rotation.md). The first member signs and encrypts, every member
  verifies and decrypts, so a rotation (`authkeys.*` tasks, `admin/tasks/impl/authkeys_*.py`) never leaves a value
  unreadable. In code: sign with `signing_secret(ring)` and verify with `decode_with_ring` (`common/services/jwt_service.py`);
  `Crypto(ring)` (`common/configs/crypto.py`) seals with the first Fernet key and opens with any (`decrypt(token, ttl)`
  honours the ttl, `opening_member` gives the key that opened a token); a value derived from a key (an HMAC) is minted
  with member 0 and checked against every member (`key_ring.derive_all`; the draft hashes keep their old members
  until the old key is dropped). Never read `settings.auth_settings.JWT_SECRET` / `AES_HEX_KEY` as one key. A new
  place that seals a stored value with `Crypto` must also be a target of `authkeys.reencrypt`
  (`admin/tasks/impl/authkeys_core.py` `TARGETS`, plus the roles script's column grants); a new value derived from the
  signing secret that is stored cannot be re-derived, so say so in docs/auth-key-rotation.md.
- **Migration CLI:** `python -m backend.migrate {preflight,backfill,verify,reconcile,status,resolve-outbox,jobs-sweep}` (auth and
  google have `python -m auth.migrate` / `python -m googleform.migrate`), the engine in `common/db/migrate/`. Raw
  pymongo + SQLAlchemy Core, never Beanie, never decrypts. Backfill is resumable (checkpoints in `migration_progress`,
  adaptive batches, `--max-minutes`, advisory lock) and never overwrites a row the application wrote
  (`_bc_source = 'app'`); `verify` compares counts, per-row checksums and a sampled round-trip; `reconcile` fixes
  drift with Mongo authoritative (`--direction postgres->mongo` is refused unless the 4.0 stack's write modes, as the
  operator's environment states them, say Postgres was primary) and drains the outboxes (full runs only); a deleted
  record (a tombstone) is deleted on the side that still has it, never copied back. `--group <g>` limits preflight/backfill/verify/reconcile/status to a
  repository group (`backend/db/groups.py` `COLLECTION_GROUPS`; a test keeps it in step with the container's
  `COLLECTION_GROUPS` map). A clean full `verify` writes the "migration verified" marker into `<schema>.store_migration`
  (`common/db/marker.py`, read with `migration_verified(conn, service)`); `status --json` is the operators'
  machine-readable view.
- **The staff responses list pages by keyset** (`GET .../forms/{form_id}/submissions` with `paging=keyset`, any of the
  filters `submittedFrom`/`submittedTo`/`status`/`respondent`/`formVersion`, or a `cursor`; `list_form_page` in
  `postgres/responses.py`, plan in `services/response_paging.py`, cursor in `services/response_cursor.py`). Filters are
  plaintext columns only (answers are encrypted: no answer-level filter exists or is to be added here). The page is
  reached by a seek on the sort index plus a skip of a few rows: from a signed cursor (the first row of a page the client
  has, at most 10 pages away), from the start (at most 10,000 rows) or, with an exact total, from the end. The total is
  exact up to 10,000 (`COUNT_CAP`), then `totalExact` is false. A query predicate meant to match a partial or expression
  index is written with its constant in the statement (`literal_column`), not bound, or the planner cannot use the index;
  check with `tests/app/repositories/test_responses_list_performance.py` (`RESPONSES_PERF_ROWS=300000 pytest -s`).
- **Tests:** the Postgres repositories' results are pinned in JSON fixtures written from the 4.0 parity runs
  (`tests/fixtures/forms_repositories.json`, `responses_repositories.json`; `tests/app/repositories/pinned.py`),
  never regenerated to make a change pass. Test fixtures go through `container.<repo>()`; Beanie appears only in the
  frozen originals of the import tests (`tests/app/db/beanie_originals.py`). CI runs one Postgres mode (docs/ci.md).
- **The `doc` codec is pinned** (`common/db/codec_golden.py`): golden fixtures in each service's
  `tests/fixtures/codec_golden/` hold the exact `doc` JSON and `_bc_checksum` of synthetic instances of every
  mirrored document class (plus raw BSON documents in `common`). A new class shows up as unpinned cases, a new
  field as changed cases of its class; regenerate on purpose with `scripts/regenerate-codec-golden.sh` and review
  the diff. Any other change to an existing case means stored rows would encode differently: that needs a
  migration plan, not a fixture update.

A new collection is a `Record` class (`common.records`) with a row in `backend/db/models.py` and an Alembic revision;
there is no Beanie registration. Core domain models (`User`, `StandardForm`, `StandardFormResponse`, `Consent`) come from the shared
`common` package, not from here.
Background jobs go through `services/temporal_service.py`, which dispatches per job kind (`JOBS_BACKEND__<job>`)
to a procrastinate job on Postgres (default; `backend/jobs/`; worker:
`python -m backend.jobs.worker`, queue tables in the `jobs` schema via `python -m backend.jobs.schema`) or, with
`JOBS_BACKEND__<job>=temporal`, a Temporal workflow.

Response `answers` **and** `hidden_fields` (captured URL parameters, see `StandardForm.hidden_fields` for the
declared names) are encrypted at rest via `crypto_service` in `PostgresFormResponseRepository.save_form_response` and
decrypted in `form_response_service.decrypt_form_response` — any new respondent-data field on
`StandardFormResponse` must go through the same two choke points. Answer piping itself is resolved entirely
client-side (webapp `src/utils/answer-piping.ts`); the backend only stores the pipe nodes inside field titles.

**Responses belong to a workspace (#768):** a provider form (Google Forms, Typeform) linked to several
workspaces has the same `form_id` in each, and a provider response can be stored once per workspace
(same `response_id`; unique per `(response_id, workspace_id)` in Postgres, revision 0015). Every response
and deletion request stores the `workspace_id` it was collected in or imported into. Workspace reads never
filter on `form_id` alone: list/count methods of the responses repositories take a `ResponseScope`
(`repositories/response_scope.py`, `response_scope(...)` or `FormResponseService.scope`). A single
response is looked up as the workspace's own copy (`FormResponseService.workspace_response`,
`find_response_in_workspace`; 404 otherwise, for staff, respondents, receipts and MCP alike), and every
write to it goes to that copy **by its `_id`** (internal answers, feedback, edits, deletion), never by
`response_id`. Responses stored before #768 have no `workspace_id`: they count for a workspace only when
the form is linked to it alone, until `scripts/backfill_response_workspaces.py` (dry run by default) has
stamped them; ambiguous ones stay hidden. Unlinking a form from one of several workspaces deletes that
workspace's responses, and is refused (409) while the form has unattributed ones; account deletion only
removes the deleted workspaces' links and responses of a form that stays elsewhere.

**Internal fields** (`StandardFormField.internal`, "for office use only"): staff fill them in on each submission
afterwards; values live in `StandardFormResponse.internal_answers` (encrypted like `answers`, decrypted in
`decrypt_form_response`) with `internal_answers_meta` recording who changed each one and when
(`PATCH /workspaces/{id}/forms/{form_id}/submissions/{response_id}/internal-answers`, `response.annotate`).
Rules live in `services/internal_fields.py`: every form payload served to a non-member goes through
`strip_internal_fields`, every respondent-facing response through `strip_internal_answers`, respondent submissions
never store internal values (they are dropped, not rejected, so a field made internal mid-fill doesn't fail
anyone's submission), on-submit actions get the stripped form, and logic (visibility/jumps) may not depend on an internal field (form save and
AI ops both refuse it). `validations.required` on an internal field is stored but not enforced (there is no
staff-side "complete" state yet). A new endpoint that returns a form or a response to respondents must use the
same two strip helpers.

**Respondent feedback** ("Respond to submissions"): a form built here opts in with
`WorkspaceFormSettings.respondent_feedback_enabled` and lists its `feedback_statuses` (≤ 10, 1–40 chars,
unique ignoring case; `normalize_feedback_statuses`; switching either is `form.edit`). Members with
`response.annotate` post `POST /workspaces/{id}/forms/{form_id}/submissions/{response_id}/feedback`
(`{status?, message?}`, at least one; a status outside the form's list → 422). Entries are appended to
`StandardFormResponse.respondent_feedback` (`add_respondent_feedback`, `replay=True`), message encrypted like
`answers` and decrypted in `decrypt_form_response`. `StandardFormResponseCamelModel.respondent_feedback` is
`exclude=True`: the stored list (staff identity, ciphertext) is never serialised. Members get
`SingleSubmissionResponse.feedback` (who posted each); respondents get `response.feedback` through
`present_to_respondent` (`services/respondent_feedback.py`): the workspace title as author, never staff — on
their submission page, the by-uuid receipt and, as `currentStatus` only, "my submissions". A new update emails
a notice (never the update) through auth's `POST /notifications/submission-update` with the poster's token,
only when the form requires a verified identity and the submitter is identified; a mail failure is logged and
never fails the update. The link is always `API_CLIENT_URL/<workspace_name>/submissions/<response_id>` (auth
accepts only its configured hosts, so never a custom domain).

**Repeating groups:** a `group` field with `properties.repeat` (`RepeatSettings`: min/max items ≤ 50,
item label/title, `export_layout`) in `common/models/standard_form.py`; the model rejects nested groups and
unsupported child types (`REPEAT_CHILD_FIELD_TYPES`) — legacy imported groups without `repeat` are untouched.
The answer is `answers[<group id>] = {type: "group", items: [{<child id>: <answer>}, ...]}`, encrypted with
the rest of `answers`. `services/repeating_groups.py` checks submissions and edits against the published
form (item limits, required questions per item, item-scoped visibility evaluated like the webapp's
`utils/repeating-groups.ts` — keep the two in step). AI ops: `add_group`, `add_field.groupId`,
`move_field.toGroupId`, group conditions via `groupMode` COUNT/ANY/ALL. Internal fields are not allowed
inside a repeating group (model, builder save and AI ops refuse it).

**Date questions:** `properties.label` is a short label shown with the picker ("Start date"), apart
from the title. `properties.date_rules` (`DateRule`, at most 5) constrain the answer: before / after /
on or before / on or after a fixed date, today, or another date question (`field_id`). The model refuses
rules on non-date questions and on the question itself; `date_rule_problems` (common) checks the rest on
every form save and in AI ops (the question exists, is a respondent-facing date of the same scope —
page level, or the same repeating group, per item — and rules form no circle); `prune_date_rules` drops
rules a structural AI edit left dangling. `services/date_rules.py` enforces them on submit and response
edits (422), skipping rules whose other question is unanswered or hidden by logic, like the webapp's
`utils/date-rules.ts` — keep the two in step. Dates are compared as `YYYY-MM-DD` strings; "today" is
accepted within one day either side of UTC (the server can't know the respondent's zone), and on an edit
"today" is the submission day.

**Answer validation** (`services/answer_validation.py`): every submission and respondent edit is checked
against the form the respondent filled, the same way the respondent page does (`validateSlide`,
`utils/answer-rules.ts`, `utils/conditional-logic.ts` — keep them in step; shared cases in
`docs/spec/answer-validation.cases.json`, run by pytest and vitest). Required counts on the pages the
respondent goes through (replayed from page 1 with the submitted answers and the same jump resolution),
leaving out questions hidden by logic, internal questions and content blocks; repeating-group items are
checked per item. Answer rules (min/max length, pattern, min/max value, min/max choices) apply to
counted questions with an answer. Types apply to every answer (the value in the slot of the question's
type, existing option ids), and ids that are not questions of the draft or the published version are
refused (on an edit, unknown ids are dropped as before and only changed answers are reported). Patterns
are matched with RE2 (`google-re2`, linear time); longer text than 10,000 characters is left to the
browser. Creator patterns are untrusted, so their cost is bounded: RE2 gets 1 MB per pattern
(`PATTERN_MAX_MEM`: heavy ones fail fast), programs over 5,000 instructions are not used, one
response compiles at most 50 uncached patterns and spends at most 0.25 s on patterns, the cache is
bounded by entries and total program size, and `check_answers` runs in a worker thread. A pattern
over 200 characters (the cap the builder and the form spec share,
`common.form_spec.models.PATTERN_MAX_LENGTH`), one RE2 cannot compile (lookarounds,
backreferences) or one past the budget is not enforced; only field ids are logged. Integers too
big for a float count as Infinity, as in JavaScript. Problems answer 422 `{"code": "invalid_answers", "errors": [{"fieldId", "rule", "item"?}]}`,
never with values. `RESPONSE_VALIDATION_ENFORCE=false` switches to log only (form id, count, rule codes).
v1 and imported forms (fields not on pages) are not validated.

**Answer patterns** are matched on the server with RE2 (linear time) and never run by the respondent's browser
(the webapp checks only its format presets and the whole-number rule, `utils/answer-rules.ts`; a creator's
pattern is checked on submit and the 422 `pattern` problem is shown on its question). So a pattern RE2 cannot
use would silently go unchecked: `checked_pattern` (`common/common/form_spec/models.py`, RE2 compile in
`common/common/form_spec/re2_patterns.py`, within `PATTERN_MAX_MEM` and `PATTERN_MAX_PROGRAM`) refuses it in the
form spec, the ops engine, the REST API and the Open Formulieren import (an archive pattern it refuses is
`validation_not_carried`), and `services/form_patterns.py` `check_form_patterns` applies it on every form save
(422 `invalid_pattern` with the reason and question ids; a pattern the stored draft already holds is kept; a copy
drops it). The builder asks `POST /workspaces/{id}/forms/pattern/check` while a pattern is typed. There is no
shape analysis of patterns: two review rounds found bypasses in one, and RE2 makes it unnecessary.

**Time, day and currency questions** (field types `time`, `day`, `currency`; spec section "Time, day and currency
questions" in [../docs/spec/README.md](../docs/spec/README.md)): answers sit in the `time` slot (`"HH:MM"`), the `date` slot
(a `day` is a date typed as three boxes) and the `currency` slot (`{code, amount}` with the amount a plain decimal string).
`common/currencies.py` holds the currency table (twin `webapp/src/utils/currency.ts`, both compared with
`docs/spec/currencies-v1.json`), `parse_amount`, `is_time`; the settings are `properties.min_time`, `max_time`, `currencies`
(`check_type_settings`, checked by the model, the spec, the DTO and the ops engines). `answer_validation` checks them
(rule codes `format`, `currency`, plus `too_small`/`too_large`; twin `utils/answer-rules.ts`); date rules apply to `day`
too (`DATE_RULE_TYPES`). In logic and rules a time or a day compares as text that sorts (`_ordered_text_condition`, also for
`date`), a currency reads as its amount string. Internal fields do not take these types.

**Calculated fields** (`services/calculated_fields.py`, webapp twin `utils/calculated-fields.ts`): a
`calculated` field on a page stores an expressions-v1 AST at `properties.expression`
([../docs/spec/expressions-v1.md](../docs/spec/expressions-v1.md)), a display `format` and
`hidden_from_respondents`. Variables share logic's namespace: page question ids (as logic reads them),
`<group id>.<question id>` lists, declared hidden-field names, other calculated ids. Every save (builder,
spec, AI ops after each op) refuses a malformed AST, unknown or internal variables and circles (422
`invalid_calculation` with `fieldId` and the JSON pointer `path`). Submit and respondent edit recompute
every calculated field with the Python evaluator, in dependency order, and store the server's value
(`number`, `boolean` or `text` slot); client values are dropped, and answer validation replays logic and
jumps with the server values. "today" is the server's UTC date on submit, the submission day on an edit.

**Field rules** (`services/field_rules.py`; spec section "Field rules" in
[../docs/spec/README.md](../docs/spec/README.md)): ordered rules at a question's `properties.rules`
(common `FieldRule`: `when` conditions or an expressions-v1 expression, `then` `required`, `readOnly`,
`title`, `description`, `setValue`). `calculate_and_check` runs `resolve_field_rules`, so submit and
respondent edit both replay them: calculated fields and set-value questions in one dependency order (each
written into the answers and variables before the next), a locked question's client value discarded (set
value, else removed), and `FieldRuleStates` handed to `check_answers`, whose Required uses the effective
flag (last active rule wins, per item in a group; locked questions are never required and skip answer
rules). `repeating_groups.validate_group_answers` leaves a rule-driven Required to answer validation. On an
edit, set-value questions are overwritten like calculations and questions whose rules read a changed key are
re-checked (an active value rule's question too). Every save path checks them: spec `_check_rules` refuses
(paths into the rules); create/update form and templates run `ensure_valid_field_rules(drop=True)` off the
event loop, dropping broken rules (the builder PATCH lists them as `droppedFieldRules`; caps, circles and
cost still 422 `invalid_field_rules`; a question that cannot carry rules at all, e.g. one made internal,
loses every rule: `FieldRuleProblem.whole_field`); the op `set_field_rules {fieldId, rules | null}` (and the
editor ops that carry whole questions) via `_new_problems`; `finished_form` prunes after ops.
`FIELD_RULES_ENABLED` (default off) gates every write that brings new or changed rules (`ensure_rules_allowed`,
422 `field_rules_disabled`; ops fail with the same message). Paths that hold it: create/update form (builder,
spec API), templates, `set_field_rules`, the editor ops' questions and pages, and `persist_form` as the last
gate for every op writer (chat, proposals, MCP, public API). Never add a parallel check: use
`ensure_rules_allowed` / `new_or_changed_rules`, which compares a rule by its question (id and type, not
where it sits: moving a question changes no rule) and its content, so a rule moved to another question, or
to one of another type under a reused id, reads as new. Stored rules are kept and enforced.
`NEW_QUESTION_TYPES_ENABLED` (default off) is the same kind of switch for the newer question types (`time`, `day`,
`currency`, `date_range`, `tags`; the list is `GATED_TYPES` in `services/new_question_types.py`): while off, a write that
brings a new gated question, or changes the type or the type's own settings of one (`signature`: time limits,
currencies, the date rules of a day or a range, amount limits, a tags question's number and length limits; not the title, label, required flag or place), is refused with 422
`question_type_disabled`, and an op fails with the same message (`question_type_problem`, after each op in
`GATED_OPS`, against the form the batch started from). Paths: `write_form_parts` (the last gate for every op writer),
create/update form (a copy, `drop_unusable_settings`, keeps what its source has), templates, the spec API (its
validate warns) and `apply_form_ops`; the permissions answer says it as `newQuestionTypesEnabled`, the assistant's
prompt leaves the types out (`ops_guide()`). Never add a parallel check. Stored questions keep rendering, taking
answers and exporting: answer validation and exports do not read the switch. The shared ops corpus runs a case with
the switch off through `newQuestionTypes: false`. A test that needs such a form builds it with the switch on, then
turns it off.
**Layout containers** (panel, field set, tabs; spec section "Layout containers"): `properties.containers` of a page
(`standard_form.LayoutContainer`) groups questions of the page's flat list; layout only, nothing that reads answers
changes. Structure rules, repair and membership by position are in `common/common/layout_containers.py` (webapp twin
`webapp/src/utils/layout-containers.ts`, shared cases `docs/spec/layout-containers.cases.json`); the switch and the
save checks are in `services/layout_containers.py`. Switch `LAYOUT_CONTAINERS_ENABLED` (default off, 422
`layout_containers_disabled`, permissions `layoutContainersEnabled`): `ensure_question_types_allowed` calls
`ensure_layout_allowed` (so every save path that ends there is covered: builder save, `write_form_parts`, templates,
import, spec API) and `apply_form_ops` checks `layout_problem` after each op in `LAYOUT_OPS`; with the switch off a
stored container renders and may lose questions or go, any other change is refused. Every save runs
`ensure_valid_layout` first: dangling members, an emptied container, one out of page order are repaired, a real
structure error is 422 `invalid_layout`. `is_hidden_by_logic` also reads the container's rule through
`logic_sources(...).container_logic` (a dict subclass: the keys stay the questions), so hidden-by-container questions
are exempt from Required like any hidden question and their answers stay stored. The op `set_page_containers`
replaces a page's list; `add_field`, `add_group`, `insert_field` and `move_field` call `join_by_position`
(inside a container joins it, the edge does not); `finished_form` repairs what a removal left. `move_field` and
`move_page` refuse (and undo) a move that leaves a new container problem once repaired (a rule reading a question that is
no longer before the container; webapp twin: `newLayoutProblem` in `apply.ts` and the builder's hand-over in
`form-document.ts`), as they do for option logic. Container and tab ids are never the id of a page, question or group
child (`form_item_ids`; made-up ids skip them) and a container's rule has at most `CONTAINER_CONDITIONS_MAX` (20)
conditions (model, `container_problems`, `set_page_containers`). Never add a parallel check.

**Signature question** (`signature`; spec section "Signature question"): a drawn image or a typed name,
behind its own switch `SIGNATURE_QUESTION_ENABLED` (default off, 422 `signature_question_disabled`, permissions
`signatureQuestionEnabled`). `new_question_types.py` holds one `Gate` per switch (`GATES`: setting, types, code,
message) and every entry point (`ensure_question_types_allowed`, `question_type_problem`, `gates_off()` in the op
loop) looks at each gate that is off: a new gated type with its own switch is one more `Gate`, never a parallel
check. The answer slot is `signature` (`{method, file_id | name, signed_at}`, model `StandardSignatureAnswer`, name
rules in `common/signature.py`, twin `webapp/src/utils/signature.ts`); rule codes `format`, `too_long`,
`signature_image` next to `required`/`type` (`answer_validation.signature_problem`). The drawn PNG is a file part
of the submission stored under `private/<ws>/<form>/<response>/<file_id>` like an upload, but **never taken
as sent**: `services/signatures.py` (`prepare_signatures`, called by `submit_response` and `patch_response` after
the answers are validated and before the upload) checks size and the PNG signature, hands it to the document
sandbox's `image` mode (the API never decodes an image; no sandbox is a 503, a typed signature needs none),
re-checks what the sandbox returns, binds the answer's `file_id` to a part for that question (or the image the
response already holds), drops parts nobody names, and stamps `signed_at` (the client's is ignored). A replaced
image is deleted after the edit is stored (`delete_stored_images`). The stored object is **ciphertext**: `workspace_form_service.upload_files_to_s3_and_update_url` seals a part marked
`signature` (`signatures.seal_image`: `crypto_service.encrypt(workspace, form, png, image_context(response, field,
file))`, the same keyset as the answers, the context a JSON list so ids cannot shift a separator) and puts it as
`application/octet-stream`; only `FormResponseService.signature_image` opens it (`signatures.open_image`: must be a
`v1:` ciphertext, so a plain PNG in the store is refused, must decrypt for this workspace/form/response/question/
file, must be a PNG of at most the stored cap). The route is `GET /workspaces/{ws}/submissions/{response}/signatures/{field}`
(`response.read` or the response's own respondent, 404 for everything else, 60 a minute per user, `no-store`, `nosniff`,
`image/png`); the single-response read carries that path as `signature.url`, never a presigned link; lists never do.
Rotation (`scripts/rotate_response_keyset.py`, `scripts/rotate_images.py`) finds drawn images through the
answers: `reencrypt` re-seals one under an old key in place (same binding, compare before write, read back), `drop-old`
refuses while one is under a non-primary key or cannot be checked (a missing object only reports); the admin task
`keyset.drop_old` cannot reach the file store and refuses `signature_images_unchecked` instead (docs/response-keyset-rotation.md). Not a formula variable
(`NOT_VARIABLES`), not a webhook/registration/email variable (`SUPPORTED_TYPES`), no field rule sets or locks it
(`NOT_RULE_TARGETS` keeps it a target for required/title/description only), conditions only
`IS_EMPTY`/`IS_NOT_EMPTY` (`SIGNATURE_COMPARISONS`), not in a repeating group, not internal. Exports write the typed
name or `[drawn signature]`, insights and action code `[signed]` (never the name). The refusal of a part for a signature question with no drawn answer to re-encode it (an edit without `answers`, a question only another version has) is a 422, never a pass-through. Deleting a response removes its
stored files on every path: `delete_response` (the retention job) and `delete_workspace_form_responses` (a form
unlinked from one of several workspaces, keeping `/imports/`) now do too. The shared ops corpus runs a case with the
switch off through `signatureQuestion: false`.
**Date range and tags** (`date_range`, `tags`; spec section "Date range and tags questions"): answer slots
`date_range` (`{start, end}`) and `tags` (list of text); rule codes `range_order` and `duplicate` next to `format`,
`required` (one end only), `too_long` (a tag), `too_few_choices`/`too_many_choices` (the tags), checked in
`answer_validation._date_range_problems` / `_tags_problems` (twin `utils/answer-rules.ts`; tag rules in
`common/tags.py`, twin `utils/tags.ts`; caps `TAGS_MAX` 30, `TAG_LENGTH_MAX` 40, case compared with `lower()`/`toLowerCase()`
on both sides). Date rules (`date_rules._check_field`) check each end of a range; a range is never the target of
another question's date rule (`DATE_RULE_SOURCE_TYPES`). A range is two variables `<id>.start`/`<id>.end`
(`calculated_fields.question_variable_keys` / `question_variables`, used wherever variable keys are listed or built,
field rules' group-item scope included), conditions on it go through `repeating_groups._date_range_condition`, tags read
as a list compared ignoring case. Exports: `YYYY-MM-DD/YYYY-MM-DD` and `a; b` (temporal `get_answer_for_field`, webapp
`getAnswerForField`). Both types are behind the switch (`signature` includes `minChoices`, `maxChoices`, `maxLength`).
Bounds: 8 per question, 100 per form (counted before parsing a builder body, a spec or an ops payload), 50
variables per expression, 50 problems per check, and a per-response cost budget (`RULE_COST_PER_RESPONSE`:
forms that could exceed it are refused on save; a replay over it answers 422 `field_rules_too_costly`).
Date rules do not apply to a question a rule sets or locks. The MCP `update_form` text documents the op; the
chat prompt (`RULES_GUIDE`) only while the flag is on; the spec check warns while it is off. The builder
(`updateFieldInternal`) clears a question's rules when it becomes internal. No editor UI or importer writes
rules yet. Shared cases, run on both sides (the webapp's twin is `lib/field-rules.ts`):
`docs/spec/field-rules.cases.json` and `docs/spec/answer-validation.cases.json` (checks `fieldRules`), and the
`set_field_rules` cases of `docs/spec/form-ops-v1.cases.json` (`"engines": ["backend"]`: the builder's
TypeScript engine does not implement rules yet, nor the dropping of rules a structural op strands).
The condition evaluator reads no text over 10,000 characters (`text_max`, field rules only: such a text
counts as empty, as an expression's input does), and a condition on an internal question is not active
(respondents are not served it); values that read each other in a circle have none. One `_Checker`
(`field_rule_checker`) can run before and after an op replaced a question's rules, keeping the form's
structure and the cost of the other questions; an expression nested more than 32 levels is refused when
an op is parsed, and the op walks (`_resolve_refs`, `ref_dependencies`) are iterative.

**Choice logic** (`services/option_logic.py`; spec section "Choice logic" in
[../docs/spec/README.md](../docs/spec/README.md); webapp twin `utils/option-logic.ts`, shared cases
`docs/spec/option-logic.cases.json` run by `tests/app/services/test_option_logic_cases.py` and vitest): a
choice (`choices[].logic`, the question-level `FieldLogic`) and a question (`properties.option_filter`,
common `OptionFilter` `{field_id, mapping: [{when, show}]}`) decide which options respondents are offered.
`answer_validation.validate_answers` evaluates `option_states` on the answers it is handed (after the field rules'
values) and refuses a counted question's selection of an unavailable option (rule `hidden_option`); a question
with nothing left (no "Other") is never required and `minChoices` is clamped (`OptionStates.min_choices`);
a locked question (`FieldRuleStates.locked`) is not filtered. The respondent's edit also checks the questions
`option_keys_affected` names (those whose options read a changed answer, transitively). Save paths: the spec
check (`form_spec/checks._check_option_logic`, strict, with paths) and the ops engine (`set_option_logic`,
`set_option_filter`; a move that would put a condition's source after its question is refused; removing a
question or option prunes via `_dropped_rules_note`) refuse; the builder's create/update, templates and
`persist_form` call `ensure_valid_option_logic(form, drop=True)`, which repairs (drops the condition, filter
entry or filter that broke) and refuses only the size caps, so autosave never sticks. Rules: page-level choice
questions only, sources are earlier respondent-facing questions (acyclic: one forward pass is the fixpoint),
caps in common (`OPTION_CONDITIONS_MAX` 20 per option, 200 options, 1,000 conditions and 50 filters per form,
counted raw before parsing in the builder body, templates and ops payloads). `CHOICE_LOGIC_ENABLED` (default off, kept off until the 4.2 release) gates every write that
brings new or changed option logic or filters (`ensure_choice_logic_allowed` / `new_or_changed_option_logic`: a piece is
new or changed unless it is stored as it is or is a stored one with some of it taken away, so a repair, a clearing and
moving a question pass): create/update form (builder, spec API), templates, `set_option_logic` / `set_option_filter` and
the editor ops' questions (`_check_choice_logic_allowed`), and `persist_form` as the last gate (chat, proposals, MCP, public
API); 422 `choice_logic_disabled`. Stored option logic is enforced either way. A provider import strips it
(`strip_option_logic`), `duplicate_page` and the builder's copies start without it, the AI prompt names the ops only while
it is on, and the permissions answer carries `choiceLogicEnabled` for the builder. A builder save repairs and returns
what it repaired (`droppedOptionLogic`, toasted by autosave); a question with more than 200 options, a form over the
evaluation budget (`worst_case_cost`) or over the caps refuses (never wiped). The server never clears an answer; the
respondent page does (`clearUnavailableOptions`).

**Option sources — opt-in (`shareAsChoices`)**: another form's answers are used only from a question with
`properties.shareAsChoices` true; the server stamps `shared_as_choices` (question ids) on each response at submit as the
questions of the signed notice token the form fetch issued (`option_sources/share_token.py`, `shareNoticeToken` /
`share_notice_token`) ∩ `checks.shared_ids(latest version)`; never from the body, a provider import or an edit; copies
strip the flag (`strip_share_as_choices`), the eligibility SQL
(`PostgresFormResponseRepository._option_source_where`) requires the stamp, and `answer_question_problem` /
`_rebuild` require the flag on the current document (422 `option_source_not_shared` at save; off = nothing offered at once).
The options route judges access per call (`OptionSourceService._judge`: hidden, dates, limit, verified identity, private
groups) and limits from memory first (`_coarse_limit`); the cache token is `(count, hash sum of id+updated_at, form
revision)` with a 5 s growth debounce for the public route only. `OPTION_SOURCES_ENABLED` off is also a kill switch for
`form_answers` (`OptionSourceService.options` returns nothing; lists unaffected). AI insights replace a `form_answers`
choice by a placeholder (`insights._sourced_label`). **Erasure:** every delete of a response goes through
`PostgresFormResponseRepository._delete_recorded`, which notes the option ids the erased responses offered in
`option_source_erasures` (same transaction); `OptionSourceService.redact_erased` (started after the erasure and by the
`redact_erased_options` job every two minutes) sets the label snapshots of options no eligible response still offers to
`[removed]` in the consuming forms' responses (`services/option_sources/erasure.py`). A note is kept `NOTE_GRACE` (15
min) and worked on every pass until then (a submit racing the erasure commits late), notes hold each option's id under
every JWT ring member, and the option ids themselves (`ids.py`) are keyed with the primary ring member only.

**Option sources** ([../docs/option-sources.md](../docs/option-sources.md), spec section "Option sources"): a dropdown or
multiple choice question takes its options from a workspace list or another form's answers (`properties.option_source`, common
`OptionSource`, stored camelCase `optionSource`; also in the builder DTO `StandardFieldPropertyCamelModel`, or a save drops it).
Switch `OPTION_SOURCES_ENABLED` (off): `services/option_sources/checks.py` `ensure_valid_structure` (shape, every save),
`ensure_option_sources_allowed` (new or changed source vs the stored form, 422 `option_sources_disabled`; `answers_ok=False` in
`persist_form` refuses a new `form_answers` source, 422 `option_source_forbidden`: chat/MCP/imports cannot ask the saver's access),
`OptionSourceService.ensure_resolved` (builder create/update and the spec API: list exists in the workspace, another form's answers
need `response.read` on that form, not the form itself, not an API key); stored sources are served and enforced either way.
Lists: `workspace_option_lists` (revision 0031, items inside the document, `revision` is the cache token and the editors' optimistic
check), `services/option_lists/` (limits in `option_sources/text.py`, `form.read` / `form.edit`, CSV), routes in
`controllers/option_lists_router.py` (also the builder's `POST .../option-sources/preview`). Another form's answers:
`OptionSourceService._rebuild` reads `PostgresFormResponseRepository.option_source_batch` (no deletion request of any status,
no `anonymous_identity`, not expired) and decrypts in a thread; the cache is keyed by `option_source_token` (count, newest
`updated_at`, newest id of those responses) checked on every call, so nothing is stale in any process; ids are keyed hashes
(`option_sources/ids.py`). The public `GET /workspaces/{id}/forms/{form_id}/options/{field_id}` serves `{id, label}` only for
published forms (one 404 otherwise, rate limit constants in `service.py`, no extra settings); `strip_internal_fields` blanks the
list id / form id / question id of a respondent's copy. `OptionSourceService.apply` (after validation in `submit_response` and
`patch_response`) refuses a new chosen option the source does not offer (`option_unavailable`), writes the label snapshot
(`choice.label`, `choices.labels`) and removes any a client sent for a question without a source; readers (CSV `_snapshot_text`,
`registration/body.py` `sourced_texts`, insights, the executor's `get_sourced_choices_value`) use the snapshot only for a question
with a source. `_choice_problem` skips the membership check for a sourced question. Templates never hold a source; a duplicate
keeps list sources and loses `form_answers`; provider imports strip them.

**Verified email domains** ([../docs/verified-domains.md](../docs/verified-domains.md)): a workspace's
Owner/Admins claim an email domain (`/workspaces/{id}/domains`) and prove it with a TXT record
`_bettercollected-verification.<domain>` = `bettercollected-domain-verification=<token>`. Code:
`services/workspace_domain_service.py` (one access check, `_authorize`, to become `security.manage`),
`services/domains/names.py` (IDNA + Public Suffix List via `publicsuffixlist`; refuses public suffixes,
free-mail and reserved domains, incl. `PLATFORM_ADMIN_EMAILS` domains) and `services/domains/dns_txt.py`
(dnspython, no cache). A domain is verified by at most one workspace: the partial unique index on
`verified_domain` in both stores decides races. A verified domain whose record disappears keeps its owner
(`verification_lost_at` after N failed re-checks, never transferred). SSO only trusts
`sso_domain_claim` / `sso_domains` (verified, not lost, not reserved now). Tests never resolve real names
(`tests/app/domain_helpers.py`).

**Single sign-on** ([../docs/sso.md](../docs/sso.md)), flagged off (`SSO_ENABLED`): SAML/OIDC through Ory Polis,
tenant = workspace id. Code in `services/sso/`: `polis_client.py` (Polis admin API, `SSO_POLIS_API_KEY`, never logs
bodies), `url_guard.py` (SSRF: https, public addresses only; `fetch_public` fetches metadata/discovery documents
ourselves, every redirect hop checked; Polis never gets an admin-typed URL), `connection_service.py` (admin API
`/workspaces/{id}/sso/*`: view and test need `security.manage`, every change is **owners only**
(`AuthorizationService.require_owner`, any owner); enabling needs a passed test; one enabled connection at a time;
SSO-required + offered session revocation), `login_service.py` (`/auth/sso/login|callback`: every check before auth
creates the account: connection enabled, workspace available, the IdP's email on *this* workspace's SSO domain, seat
cap via `WorkspaceUserService.has_free_seat`; JIT membership with the default role, never downgrading; fixed
`sso_error` codes; a `SsoNonce` cookie + single-use `sso_used_states` against login CSRF and replay; the dashboard
redirect quotes the workspace handle; "Test connection" records the outcome and signs nobody in, asks a SAML IdP for a fresh
sign-in (auth's `test`/`protocol` flags; nothing for OIDC, Polis's param forwarding stays off) and, when it fails, keeps only the received address's *domain*
(`last_test_domain`) and the IdP's claim *names* (`last_test_claims`), never addresses or values, never logged), `policy.py`
(SSO-required refuses email codes and Google for those domains, ends non-SSO sessions at refresh and refuses them on every request to that workspace: `blocks_session`, called by `AuthorizationService.effective_permissions` after the membership and workspace reads, 403 `sso_required` from `authorize()`, an empty permission set from `has_permission`; API-key acting users (`auth_method="api_key"`) are exempt (the SSO overview lists all live keys, flagging those made after the requirement, `SsoConnectionService._keys_to_review`; creators are named only while current members); an SSO session meets only the requirement of the workspace and connection it signed in through (`sso_workspace_id` / `sso_connection_id` on the session document and in the token claims; sessions without them meet none; a replaced enabled connection ends them at refresh, `sso_connection_replaced`); an owner's break-glass is audited in `workspace_audit_events` (revision 0030, one row per request with the route's path template from `services/request_context.py`, ids only, fail-open with a bounded retry queue, kept a year, paged via `GET .../sso/audit`; `SsoPolicyService._audit_break_glass` / `code_sign_in_scope`) and logged (`AUDIT sso_break_glass`); switching the requirement on from a session it would refuse needs `confirmLockout` (409 `sso_lockout_unconfirmed`); `require_owner`, `is_owner(..., raise_sso_required=True)` and the form-log `_staff` helpers raise it too; `session_exempt` is the one pure rule shared by refresh, selection and per-request check; `AuthorizationService` requires its `sso_policy` and fails closed without it; the domain claim + connection lookup is cached 30 s per process; the workspace's owners
keep email codes as break-glass; on other workspaces' forms an email code only gives a **respondent-scoped session**
(`session_scope="respondent"`), which `authorize()` grants nothing; default SSO role Viewer; an owner may pick Reviewer or Editor, never Owner, Admin or Privacy officer). Connections: `sso_connections` + Postgres twin (revision 0008); used states: `sso_used_states` (0009). Sessions record `method="sso"`; an SSO
session is never platform-admin-eligible (`session_service.platform_admin_proof`, used for `/auth/status` and
`/auth/callback`). Tests use `tests/app/sso_helpers.py` (fake Polis and auth).

**SCIM directory sync** ([../docs/sso.md](../docs/sso.md), "Directory sync"), needs SSO plus `SCIM_WEBHOOK_URL`: a
workspace's directory in Polis's dsync, same tenant. Code in `services/scim/`: `polis_dsync.py` (dsync admin API),
`signature.py` (`BoxyHQ-Signature` HMAC over the raw body, 5-minute window, constant time), `webhook_service.py`
(`POST /scim/webhook/{our directory id}`, public, signature only: unknown directory / bad signature 401, tenant
mismatch 403, dedupe in `scim_events`, a failed event releases its claim and answers 503 so Polis retries),
`sync_service.py` (the rules: verified SSO domains only, seat cap before the account exists, auth's internal
`POST /auth/sso/directory-account`, memberships `provisioned_by="scim"`, deactivation **disables** and
`revoke_all_for_user(SCIM_DEPROVISIONED)`, never the billing owner (`owner_protected`; a co-owner is deactivated like anyone, their role never changed) or a member invited by hand, JIT `"sso"` memberships are
taken over; group→role, highest wins via `roles.py`, which reads `WorkspaceRoles` at runtime (stored with `stored_role`); `update_member_role` refuses a `"scim"` membership while the directory exists (409 `managed_by_directory`); `is_deprovisioned` is
the guard `login_service` uses to refuse `sso_deprovisioned`; `reconcile`), `directory_service.py` (admin API
`/workspaces/{id}/scim/*`: view `security.manage`, every change owners only; create needs a verified domain; the
bearer token is returned once, the webhook secret stored encrypted with `container.crypto`; rotate replaces the
Polis directory and matches users by email, groups by name). Resync: the button, `python -m backend.scim resync`,
and the nightly procrastinate periodic task `scim_reconcile`. Storage: `scim_directories`, `scim_users`,
`scim_groups`, `scim_group_members`, `scim_events` (Postgres only, revision 0010). Polis caps dsync pages (50): `_pages` steps by what came back until an empty page, a non-list reply is `PolisError`; a resync refuses mass deprovisioning (`ReconcileRefused`, owner `force`) and removes nobody for `SCIM_ROTATION_GRACE_HOURS` after a rotation; `AuthUnavailable` decides nothing (webhook 503, resync skips). Memberships: `disabled_reasons` (`plan`, `directory`; `disable_for`/`enable_for`, each path lifts only its own), disabled ones hold no seat (`active_member_count`), one per workspace and user (unique index: Postgres 0011, which refuses while duplicates exist; `python -m backend.membership_duplicates`; inserts go through `add_if_absent`). Tests: `tests/app/scim_helpers.py`, `test_scim.py`, `test_scim_review.py`.

## Seed scripts

`backend/scripts/` holds idempotent seed scripts that populate collections a fresh (or already-running) environment
needs but that don't belong in a migration. Pattern to follow for new ones: a reusable `async def seed_x(...)`
function that takes its repositories as arguments (so it can be called from `lifespan` on every boot), plus a thin
`_main()`/`if __name__ == "__main__":` CLI wrapper that connects the stores itself for one-off manual runs. Reads
and writes go through the container's repositories. Never
overwrite existing data — check-then-create, so re-running (including "run" via a normal app restart) is always safe.

**`seed_flow_templates.py`** — seeds the flow-native template gallery (branching used as the hook: support triage,
lead qualification, job-application screening). It's wired into [asgi.py](backend/app/asgi.py)'s `lifespan`
right after `init_db`, so **it runs automatically on every backend startup** — an already-deployed environment picks
up new/changed templates the next time it restarts, no manual step required.

- Gated by `DEFAULT_SEED_FLOW_TEMPLATES` (`DefaultResourcesWorkspaceSettings`, default `true`). Set `false` to
  disable if you manage the gallery by hand.
- Requires `DEFAULT_WORKSPACE_ID` to be a valid ObjectId hex string — templates are matched to the gallery by
  `workspace_id`, and the templates API (`GET /templates`) only serves public templates from that one workspace id.
  **If it's unset, seeding is skipped with a log warning** (not an error) — this is also why an empty/misconfigured
  `DEFAULT_WORKSPACE_ID` silently produces an empty gallery even with templates in the DB: check this first.
- Idempotent by title + `builder_version="v2"` — never overwrites an existing template, so hand-edits in the DB
  survive restarts. One exception: at startup it gives an existing template's yes/no fields the Yes/No choices
  earlier versions left out (forms made from them showed the question with nothing to answer), and
  `repair_leaflet_design` moves templates still wearing the old seeded theme to the Leaflet preset and style
  (`template_theme()`, read from `constants/themes.py`, never copied) and fills an empty welcome description
  and empty page section titles (`section_title`).
  That repair recognises the script's own templates by title, `builder_version="v2"`, public, not imported,
  and exactly the builder's questions (type + title); a theme changed by hand is kept, nothing is created,
  and forms made from a template keep their stored theme. The existence
  check, that repair and new templates all go through the template repository.
- Every choice-type field needs its choices stored: the responder renders yes/no, dropdown and multiple-choice
  options from `properties.choices` (yes/no falls back to Yes/No, the others show nothing). Use `_yes_no()` and
  `_choices(...)`.
- To add a template: write a new zero-arg builder function returning `{title, description, category, fields}` (see
  `support_triage()`/`lead_qualification()` for the shape) and add it to `TEMPLATE_BUILDERS`. A payload may also
  carry `language` (stored as the template's `settings.language`, which forms made from it keep), `welcome_page`
  and `thankyou_page`.
- **Dutch-first templates** (`scripts/dutch_first_templates.py`): rental home application, school enrolment,
  request to an organisation, new colleague, event registration. Each is written once with its Dutch (B1 plain
  language) and English text side by side and seeded as two templates (`settings.language` `nl` / `en`) with the
  same questions: one question per page, a "why we ask this" line on every question, few required answers,
  nothing pre-selected, no ID numbers or documents, follow-up pages skipped unless a yes/no question is answered
  yes (page jumps on yes/no only: choice conditions are not used there). `tests/scripts/test_dutch_first_templates.py`
  checks the twins match, the wording rules, the jump paths, that every template ships a retention period (days,
  carried as `settings.response_expiration_type` / `response_expiration`, so a form made from it enforces it) and
  that a form made from one publishes. The prose of both languages is copied to
  `webapp/src/utils/plain-language/dutch-first-templates.fixture.json`, which the webapp's B1 check tests run over
  (rewrite it with `REGENERATE_TEMPLATE_PROSE=1` after a wording change). Change wording in that file, then delete
  the seeded template by title to re-seed it. A Dutch-first template seeded before it carried a period gets it from
  the seed (`repair_retention`) when BOTH retention keys are empty; a period set by hand stays. A template's period is
  checked like a form's when a template is created or updated (422), an update keeps the settings its body leaves
  out (an explicit null clears), and a form saved as a template carries its period. Importing a template into another
  workspace still resets its settings (`import_template_to_workspace`), as before.
- To force a re-seed of a changed template, delete it from `form_templates` first (by title) — the next restart (or
  a manual run) recreates it.
- Manual one-off run (e.g. without restarting the app): `uv run python -m scripts.seed_flow_templates` from `backend/`.
- **Gotcha this script already tripped on:** `PydanticObjectId` fields don't validate an *empty string* the way you'd
  expect from an "unset" env var — double-check with a real value, not just `KEY=` in `.env`, if the gallery stays
  empty.

## Analytics (Umami)

Form-view analytics (`FormAnalyticsRouter` — `/{workspace_name}/forms/{slug}/{stats,pageviews,metrics}`) proxy a
self-hosted [Umami](https://umami.is) instance via `services/umami_client.py`. It used to default to a
BetterCollected-hosted Umami; that's gone, so no self-hosted deployment phones home.

- **Debug mode:** `DEBUG` defaults to false (no HTML tracebacks on 500s). `backend/.env.example` sets `DEBUG="true"` for local development; deployments keep it off.
- **Local dev:** `docker compose -f docker-compose.local.yml up` starts Umami at `http://localhost:3003` (default
  login `admin`/`umami` — change it). No need to create a website by hand — see auto-provisioning below.
- **Config** (`config/UmamiSettings.py`, env prefix `UMAMI_`): `URL`, `USERNAME`, `PASSWORD` are required (`has_credentials`);
  `WEBSITE_ID` is optional. `UmamiClient.authenticate()` checks `settings.umami_settings.is_configured` (credentials
  *and* a website id) up front and raises a clean 503 ("Analytics is not configured on this instance.") instead of
  attempting a doomed login — check this first if the analytics endpoints 503 unexpectedly.
- **Website auto-provisioning:** if `WEBSITE_ID` is unset but credentials are present, `asgi.py`'s `lifespan` calls
  `umami_client.provision_umami_website()` on every startup — it finds a website named `WEBSITE_NAME` (default
  `"BetterCollected"`) or creates one, then sets `settings.umami_settings.WEBSITE_ID` in memory for the rest of the
  process. Idempotent (matches by exact name, never creates a duplicate); never blocks startup (logs and continues
  if Umami isn't reachable yet). Set `WEBSITE_ID` explicitly to skip this and pin a specific website.
- **Gotcha this file already tripped on:** the app's custom `HTTPException` (`app/exceptions/http.py`) takes a
  `content=` kwarg, not FastAPI's `detail=` — passing `detail=` raises a `TypeError` instead of the intended clean
  error. Already fixed in `umami_client.py`; keep this in mind if you add more raises there.
- Canonical path construction (`form_url = f"/{workspace_name}/forms/{slug}"`) must stay in sync with the webapp's
  `trackCanonicalFormView` helper (`webapp/src/lib/analytics/umami.ts`) — both sides hard-code the same shape so
  custom-domain and client-host traffic land under one path.
- Deployment: `deploy.sh` seeds the `UMAMI_URL` setting with `http://umami:3000` (internal docker network; it is
  not pinned in compose any more) and replaces Umami's built-in `admin`/`umami` login with a generated password
  stored as the `UMAMI_PASSWORD` setting (`deploy/umami-rotate.js`). `UMAMI_WEBSITE_ID` stays optional.
- **No personal data in events.** Event properties must never carry a user's email or other personal data.
  The web app used to send the signed-in user's email as an event property (`email`); events stored
  before that change still hold it. `scripts/umami/email-data-count.sql` (read-only) and
  `email-data-purge.sql` (a dry run unless `-v apply=1`) count and delete those event-data rows in the
  Umami database. They print counts only, and the usage is in each file's header.

## Public API (forms as code)

`/api/v1/public/v1` is a FastAPI app of its own (`app/public_api/`), mounted in
`asgi.py` next to `/mcp`: its own OpenAPI document
(`docs/api/public-v1.openapi.json`, regenerate with
`uv run python -m backend.app.public_api.openapi`; a test checks it), one
error shape, Bearer API keys only (never cookies). It mirrors MCP and calls
the same code: scopes and the creator re-check in `services/api_access.py`,
responses through `services/api_responses.py`, ops through
`persist_ops_to_form`, create/replace through `services/form_spec/writes.py`
(which uses `WorkspaceFormService.create_form` / `update_form`). PUT needs
`If-Match` and writes with `update_form_if_unchanged`. `Idempotency-Key`
records live in `api_idempotency_keys` (`services/idempotency.py`). Rate limit
per key on the shared limiter (`API_PUBLIC_API_*`). Docs: `docs/api/README.md`.

### Submissions through an API key (`SUBMISSIONS_API_ENABLED`, default off)

`POST` / `PATCH /forms/{id}/submissions[/{rid}]` (`public_api/routes.py`, logic in `services/submissions_api/`). **There
is no second implementation of any respondent rule**: `create_submission` builds the respondent's request object and
calls `WorkspaceFormService.submit_response(user=None, source=SubmissionSource(...))`; `update_submission` calls
`patch_response_as_key`, which gates on the key and then runs `_apply_edit` (the respondent edit's checks and merge,
shared with `patch_response`). The service only adds refusals in front: the key's form list (`submission_form_ids`
on the key document), identity forms (`require_verified_identity`, `private`), the asserted consent, answers read
into typed objects (`answers.py`: shorthand or the stored typed shape; file / signature / payment questions and
slots refused) and errors re-located as `/answers/<id>`. Never add a path that stores a response without going
through `submit_response`. The scope `submissions:write` (`api_keys.VALID_SCOPES`, creator permission `form.edit`, checked per call) can't be
granted while the switch is off (`mode.py`), the endpoints answer 404 before authentication, and writes count against
their own rate scopes (`auth.py`). `submission_source` lives on the response document (JSON, no migration), is
`exclude=True` on `StandardFormResponseCamelModel` (no respondent view serialises it) and is set by
`save_form_response(source=...)` only; staff get it as `SingleSubmissionResponse.source`. After the commit a key submission never fails (`_after_commit` in `workspace_form_service.py`, `_already_stored` in the service): a retry must not store a second response. Updates apply the create's identity/private gates and refuse closed / not-yet-open forms. Consent is stored as asserted (`consent: true` accepts the required items, optional ones only when named in `consentItems`). An update refuses a response with an open deletion request (409). `_idempotent` runs the write and records its answer as one shielded task, so a cancelled request can't release the key after a commit. One form takes `SUBMISSIONS_PER_FORM_PER_WINDOW` (60) writes a window (`auth.form_budget`). A webhook body carries
`"source": "api"` for such a response. Docs: `docs/submissions-api.md`.

## AI consent (#715)

No user content (form content, prompts, the AI profile, memory, responses, uploaded
documents) goes to an AI provider until the workspace has opted in. Code:
`services/ai/consent.py`, enforced through `OpenAIService.provider_for_workspace`.

- **Workspace setting:** `ai_enabled` on the workspace document (default off; a
  missing value counts as off, so existing workspaces start with AI off), with
  `ai_provider` (the one provider consent was granted for), `ai_enabled_by`/`_at`
  and `ai_disabled_by`/`_at`. `GET/PUT /workspaces/{id}/ai-settings`; only admins
  change it, and only for a provider configured on the instance.
- **One choke point:** every AI path gets its provider from
  `provider_for_workspace(workspace_id, requested)`, which raises 403
  `{"code": "ai_not_enabled", "message": ...}` while AI is off and always returns
  the consented provider (a client-chosen `provider` is ignored unless it is that
  one). Call it **after** the membership check and **before** loading the AI
  profile, memory or responses. Never call `_get_provider` from a feature: it is
  the raw lookup (tests replace it with a fake).
- **Memory extraction** after a chat turn also needs the user's own "Learn my
  preferences" (`UserAIPreferenceMemoryDocument.learn_preferences`, default off,
  `PUT /workspaces/{id}/ai-memory/settings`); `extract_from_turn` re-checks both.
- **PDF import** needs the per-upload `ai_consent` on top (see below).
- **Response insights (#716)** also need the form's own "Allow AI insights on
  responses" (`WorkspaceFormSettings.ai_insights_*`: enabled, the provider id and
  name the respondent notice shows, who and when;
  `PUT …/forms/{id}/ai/insights/settings`, `ai.manage`, needs the workspace
  opt-in to turn on); running and reading them is `response.read`. While on, the respondent
  form's trust strip names the provider. Only forms collected here
  (`settings.provider == "self"`) qualify: an imported form's respondents
  answered on Google Forms / Typeform and never saw the notice, so the setting
  and generate both refuse it, and only `provider == "self"` responses are ever
  analysed. **Only responses whose page showed the notice (#752):** while the
  setting is on, the published form fetch (`GET …/forms/{id}?published=true`)
  carries `aiNoticeToken` (`services/ai/notice_token.py`: HMAC-SHA256 under a key
  derived from `AUTH_JWT_SECRET`, binding workspace, form id, provider id and
  name, `ai_insights_enabled_at` and when it was issued; valid 24 hours). The form
  page sends it back as the multipart field `ai_notice_token` on submit;
  `stamp_response` clears whatever the body claims and sets
  `ai_notice_shown_at`/`ai_notice_provider_name` only for a valid token matching
  the current setting. A respondent's edit never adds the stamp (it merges
  answers, so earlier answers would become analysable): it keeps the stored one
  and clears what the body claims. The respondent form shows the notice in the
  privacy strip itself, not only in the collapsed panel, wherever a token is
  sent. Generate reads
  `list_recent_with_ai_notice` (stamped for the setting's provider name, shown
  at or after `ai_insights_enabled_at`, so turning it off and on again excludes
  earlier ones); `created_at` plays no part. Responses from before #752 carry no
  stamp and are never analysed. A workspace provider other than the one the notice named
  (id and resolved name, so a changed `COMPAT_BASE_URL` host counts) is
  refused (403 `ai_insights_not_enabled`) until the form setting is renewed. The
  projection redacts email/phone answers and leaves out internal fields and their
  answers (internal in the draft or any published version,
  `all_internal_field_ids(..., every_version=True)`); free-text answers are sent
  as written, and the UI says so.
- **MCP API keys with `responses:read`** hand full, unredacted answers to an
  external AI client: creating one requires `acknowledgeUnredactedResponses`,
  stored as `responses_read_acknowledged_by`/`_at` on the key.
- **Tests** never call a real provider: `tests/app/ai_helpers.py` has a counting
  `FakeProvider`, `use_fake_provider` (replaces only the raw lookup, so the opt-in
  check still runs) and `enable_ai(workspace)`. A new AI path needs a test that it
  answers 403 `ai_not_enabled` with zero provider calls while AI is off.

## AI limits

What one AI request may cost, all in `config/ai_settings.py` (env prefix `AI_`).

- **Calls** (`services/ai_form_provider.call_provider`): each provider request
  has `AI_REQUEST_TIMEOUT_SECONDS` (60) and the whole call, client retries
  (`AI_CLIENT_MAX_RETRIES`, 1) included, `AI_CALL_TIMEOUT_SECONDS` (120); a
  timeout is 504 `ai_timeout`, any other provider failure 502 `ai_unavailable`.
  Output tokens per call type: `AI_MAX_OUTPUT_TOKENS_GENERATE` (16000), `_CHAT`
  (8000), `_REVIEW` (8000), `_INSIGHTS` (4000), `_MEMORY` (1000); document
  import pages keep `PAGE_MAX_TOKENS`/`PAGE_TIMEOUT_S`.
- **Form generation** (outline first, below): the outline call and its
  retry stop at `AI_GENERATION_TIMEOUT_SECONDS` (240); a build's gap-filling
  calls (up to 5 pages, each with its retry) share one deadline,
  `AI_GAP_FILL_DEADLINE_SECONDS` (120), after which the build goes on with
  what was filled and says so in its notes.
- **Structured replies** (`services/ai/structured.py`): every reply is
  validated with Pydantic (`FormOutline`, and a model per chat/review/
  insights/memory reply); an unusable one gets one retry with the problems
  (locations and messages, never values), then 502 `ai_unusable_reply`.
  The outline and gap-filling calls pass a strict JSON schema
  (`json_schema`, strict-mode rules as in the import schema), which OpenAI
  uses as structured output; other calls ask for JSON mode (OpenAI
  `json_object`, Gemini `application/json`, the compatible endpoint unless
  `AI_COMPAT_JSON_MODE=false`; Gemini and the compatible endpoint get JSON
  mode for a schema too). A provider's `chat()` takes `max_output_tokens`,
  `json_mode` and `json_schema`; use `chat_json(...)` or
  `chat_structured(...)` for a reply that must be JSON.
- **Rate limits and budget** (`services/ai/usage.AIUsageGuard`, on the shared
  `FixedWindowRateLimiter`): `provider_for_workspace(..., user_id=...)` admits
  one AI request after the opt-in check: `AI_RATE_LIMIT_PER_USER` (10) and
  `AI_RATE_LIMIT_PER_WORKSPACE` (30) per `AI_RATE_LIMIT_WINDOW_SECONDS` (60),
  then the workspace's daily (UTC) counters: requests always counted, capped
  by `AI_DAILY_REQUEST_BUDGET`, and tokens where the provider reports usage
  (`record_tokens`, bound to the workspace by `bind_usage`), capped by
  `AI_DAILY_TOKEN_BUDGET`; both caps 0 = none. Over a limit: 429
  `{"code": "ai_rate_limited" | "ai_daily_limit", "message"}` with
  `Retry-After`. A document upload with `ai_consent` is admitted at upload
  (`admit_import`, only while AI is on) and its job resolves the provider with
  `admit=False`; applying a review fix calls no provider and has its own
  `AI_RATE_LIMIT_FIX_PER_USER` (60). 0 turns a limit off.
- **Proposals** (`services/ai/proposals.py`): the editor's chat turns use
  `mode: "propose"`: the ops are dry-run, nothing but the chat turn is
  stored, and `POST …/ai/proposals/{id}/accept` (optional `opIndexes`)
  applies them atomically, only to the version of the form the proposal
  was made from (`base_updated_at`; ops address pages and fields by
  position too), through `persist_ops_to_form` with the conditional write
  on that base: 409 `proposal_stale` when the form changed since, 422
  `proposal_selection_changes_meaning` when a chosen op without the ones
  left out would change something other than its step showed, 422
  `proposal_dependency` for a chosen op whose ref comes from one left out;
  `…/reject` only marks it. The editor saves pending edits before it asks.
  A proposal lives on its chat turn (`messages[].proposal`, both stores;
  statuses are written with `update_proposal`, never by saving the whole
  session), can be accepted for `AI_PROPOSAL_TTL_SECONDS` (3600), and a
  one-time claim in the rate-limit counters (`FixedWindowRateLimiter.claim`),
  taken by accept and reject alike, lets exactly one of them decide; an
  unexpected error after the claim opens the next attempt (`attempt` on the
  record) so a retry can decide, and a form deleted meanwhile is a 404. Accepting uses the review-fix allowance. `apply`
  stays the API default (MCP, older clients).
- **Untrusted content** (`services/ai/untrusted.py`): form contents, the AI
  profile, preference memory, respondents' answers and the chat exchange go
  into prompts only through `fence(tag, text)` (which defuses the tags inside
  the text), and every system prompt carries `UNTRUSTED_CONTENT_RULES`.
  Model output is never executed: ops are validated by the ops engine, image
  and policy links are checked (`image_urls.py`, `policy_url.py`).
- **Logging:** AI paths log error types, counts and ids only, never a prompt,
  a reply, a tool query or an exception message.
- **Outline-first generation** (`services/ai/outline.py`,
  `outline_compile.py`, `outline_service.py`): every AI-built form is
  planned as an outline (title, language, pages with section titles,
  question intents with `whyWeAsk` on identity questions, show/hide and
  jump intents, `omitted` questions) and then compiled into one atomic
  ops batch with refs on a blank Leaflet form, saved once.
  `POST …/forms/ai/outline` (`{prompt, documentText?}`, the document is
  fenced) returns the outline only; `POST …/forms/ai/build`
  (`{outline, fillGaps?}`) builds an outline the person may have edited and
  returns `{formId, title, quality, notes}`; `POST …/forms/ai` runs both in
  one request and still returns the saved form. A model outline gets one
  corrective retry for shape and for `outline_problems` (choices, reasons,
  rules on later answers, backward jumps); an edited one is authoritative:
  rules that no longer fit are dropped with a note, and the model is only
  asked (one structured call per page, at most 5) to fill missing choices
  and reasons, never to change what the person wrote (`fillGaps: false`
  sends nothing; identity questions on later pages left without a reason
  are named in the notes). A build without a
  provider call still needs the opt-in and uses the fix allowance. MCP:
  `create_form_outline`, `build_form_from_outline` (`forms:write`). The
  compliance review is not run on build (it is a model call of its own).
- **Quality evals:** `services/ai/quality.check_form_quality` scores a
  generated or edited form (why-we-ask, questions per page, section titles,
  EN/NL language, duplicates, required fields, choices, image hosts, logic
  references, the Leaflet default) with findings that carry codes and ids,
  never form text. The synthetic golden replies in `tests/fixtures/ai_evals/`
  run through the real pipeline (`services/ai/eval_pipeline.py`) in CI; when a
  prompt change moves a finding on purpose, update the fixture. To measure a
  prompt change against a provider, run `AI_EVAL_ALLOW_LIVE=1 uv run python -m
  scripts.ai_eval --live --out <dir outside the repo>` (both the flag and the
  variable are needed; it sends only the synthetic prompts in `prompts.json`,
  costs tokens, honours the AI limits unless `--ignore-limits`, and writes
  `report.json` and `report.md`). `--prompts` only accepts a file inside
  `tests/fixtures/ai_evals/`. Without `--live` it replays the fixtures and
  never reads `backend/.env`. Never in CI. Never run --live on a production
  host.

## PDF form import (in progress)

`POST /workspaces/{id}/form-imports` (multipart `file`) turns an uploaded PDF or
photo of a form into a draft form; `GET …/form-imports/{import_id}` reports
progress. Code: `app/services/pdf_import/` (stages), `app/services/pdf_import_service.py`
(start, limits, dispatch), `app/controllers/pdf_import_router.py`.

- **Isolated sandbox in deployment (#703):** the `document-sandbox` compose service
  (same image, `pdf_import/server.py`) runs as `nobody` with no network, a
  read-only filesystem, no capabilities, no env file and a seccomp allowlist
  (`deploy/seccomp/document-sandbox.json`, see its README: EPERM for anything
  unlisted, `socket` only `AF_UNIX`, no ptrace/mount/namespaces/keyctl/bpf). A new
  mode or library that needs another syscall shows up as "could not read"; find
  it with strace as the README says, then run `test_sandbox_container.py` (needs
  the image `bettercollected/backend:sandbox-test`, skipped otherwise). Backend and jobs worker
  reach it over `PDF_IMPORT_SANDBOX_SOCKET` with `PDF_IMPORT_REQUIRE_ISOLATED_SANDBOX=true`.
  `server.py` and `runner.py` must never import the backend package. Native modes
  (`render`, `logo`: the organisation logo upload, and `image`: a fetched
  picture, see "Images on forms" below; both decoded and re-encoded without
  metadata by `pdf_import/logo_image.py`, see `services/form_logo.py`; the API
  never decodes an image itself and answers 503 without the sandbox)
  never run in a local child. An unreachable or unresponsive sandbox
  raises `SandboxUnavailable` (not the document's fault): the import stays queued
  while retries remain, and is failed with a "try again later" message on the
  last one (`ImportPipeline.give_up`), so it never holds the workspace's import
  slot. Keep the container's `mem_limit` above `DOC_SANDBOX_PARALLEL` x
  `PDF_IMPORT_SANDBOX_MEMORY_MB` + 512m.
- **Sandbox output is untrusted:** the child parsed an attacker-supplied file, so
  every stage validates what comes back (types, ranges, ids, sizes) before using
  it or putting any of it into a storage key.
- **Untrusted documents are only opened in the sandbox** (`pdf_import/sandbox.py`):
  `_child.py` runs in Python isolated mode with a scrubbed environment (no
  secrets), a temporary working directory, its own memory/CPU/core limits, a
  wall-clock timeout, and at most `PDF_IMPORT_MAX_PARALLEL_SANDBOXES` at once.
  `analysis.py` and `fonts.py` must stay importable without the `backend`
  package (relative imports only). Never run pypdf/pdfplumber/pypdfium2 work in
  the API or worker process directly. Native rendering only runs in the isolated
  container (separate user, no network, seccomp filter; see above).
- **Licences:** pypdf (BSD), pdfplumber/pdfminer (MIT), pypdfium2 (BSD/Apache),
  Pillow. Do not add PyMuPDF (AGPL) or GPL converters.
- **Workspace limits are enforced by the insert** (`form_import_repo.create_within_limits`):
  one running import and imports per day are counted and the record inserted
  under a per-workspace lock, a lease document in `form_import_locks` (unique
  `_id`) on Mongo and `pg_advisory_xact_lock` in the same transaction on Postgres,
  so parallel uploads cannot both pass. The write is `replay=True` and raises
  `ImportLimitReached` on refusal, so the mirror never re-runs the check. The
  service's earlier count is only a cheap look; a start refused at the insert
  deletes the draft it created. A start that waits longer than `LOCK_WAIT_S`
  for the lock is refused as `import_in_progress` in both stores (Postgres sets
  `lock_timeout` for the transaction instead of failing with the session's).
  `test_repository_parity.py` pauses every start between its counts and its
  insert, so the parallel test fails every time the lock is missing.
- **The draft form is created at upload**, and the original is stored under
  `private/<workspace>/<form>/imports/<import>/`, so deleting the form deletes it.
  Import records are deleted with their forms (`WorkspaceFormService`).
- **A failed import removes its empty draft** (`ImportPipeline.discard_draft`, on
  refusal, unexpected failure and `give_up`): only while the draft is `untouched`
  (no fields, never published: the same test as the compile guard), through
  `WorkspaceFormService.delete_draft_form`, which keeps the import record. The
  record stays with `form_id = None` and a note in `report.notes`; review and page
  images then answer 404, and the webapp's failed screen says the draft was
  removed. A draft the user already edited or published is kept.
- **Every failure has an `error_code`** (API `errorCode`) next to the English
  `error`: the refusal code (`encrypted`, `unreadable`, `too_many_pages`,
  `too_large`, `too_complex`, `timeout`, `empty`, ...), `no_questions` (compile
  found nothing to ask: failing beats an empty draft), `unavailable`
  (`give_up`), `failed` (unexpected), `interrupted` (expired, see below), and
  `waiting_for_reader` while queued for a retry. The webapp translates by code (`builder` namespace,
  `PDF_IMPORT.ERROR.<code>`, EN + NL, `components/pdf-import/import-failure.tsx`);
  a new code needs both locales. Logs carry the import id and code, never the
  file name or document text.
- **An import whose job died is expired as `interrupted`** (#703): the job writes
  `heartbeat_at` every `PDF_IMPORT_HEARTBEAT_S` (30s) while it runs, during long
  stages and retry waits too (`ImportPipeline.keep_alive`, around the in-process
  retries and the procrastinate job), and every pipeline save sets it. An active
  import whose last progress (`heartbeat_at`, else `started_at`/`created_at`) is
  older than `PDF_IMPORT_STALE_AFTER_S` (600s: total run time is unbounded, the
  longest silence of a live import is one model call retried, 2 x 120s) is
  failed by `form_import_repo.expire_stale` under the same workspace lock as the
  limit check, then its untouched draft is removed like any failure's. It runs on
  every start, when the progress screen reads a stale import, and in the
  procrastinate worker's `expire_stale_imports` sweep (`PDF_IMPORT_STALE_SWEEP_CRON`).
  A job that finds its import expired at its next heartbeat is cancelled, so it
  never writes over the failure. `touch` sets only `heartbeat_at` (Mongo `$set`,
  Postgres row lock), never the rest of the record.
- **Stages checkpoint** on the import record (`stages`); a retried job skips
  finished ones. Runs on procrastinate (the default, `JOBS_BACKEND__import_form=postgres`),
  with `=temporal` as a background task in the API process.
- **AI needs two consents per import:** nothing from an uploaded document (page
  text, layout text, page images) goes to an AI provider unless the workspace has
  AI enabled (see "AI consent" below) **and** the uploader sent `ai_consent=true`
  with that upload (stored with `ai_consent_at`/`_by`). With either missing
  `_structure` passes no provider, only the deterministic structuring runs, and
  `report.notes` names what is missing.
- **Answers on filled-in forms never become questions:** words inside answer
  boxes, on answer lines and in table answer cells (`structuring.value_words`)
  are left out of the model prompt, of labels/options and of the heuristic. A box
  or line holding text counts as filled when it is in another font or size than
  the label beside it (`layout._filled_in`); same style means printed text.
- **Document text stays in private import artifacts** (`text.json`, `layout.json`,
  next to the original, deleted with the form). Never copy values found in an
  uploaded document into the form, import records or logs, and send the model only
  what a stage needs to recognise questions.
- **Output of the sandbox is capped in the parent** (`PDF_IMPORT_MAX_RESULT_BYTES`):
  the API/worker has no memory limit of its own. Word counts are capped too; an
  over-limit document is refused as `too_complex`, never silently truncated.
- **Legacy fonts:** `pdf_import/legacy_decode.py` decodes Preeti-layout Devanagari
  fonts (Preeti, Aakriti) with our own tables (the known converters are GPL).
  Decoded words are trusted per page (plausibility) and per line (one malformed
  word taints its line); untrusted lines are left for the image-reading stage,
  and a page with too many of them switches route to `vision`. Add a font family
  by adding a decoder and tests of common words; never trust an unknown legacy
  font's text.
- **Layout primitives** (`pdf_import/layout.py`) are deterministic geometry over the
  drawing and the recovered words: section bars, answer slots (box, underline,
  leader dots), character/date cell runs, checkboxes (squares, `( )`, glyphs), data
  tables (a header row plus empty rows; grids of label/answer boxes are layout,
  not tables), photo/thumbprint boxes, signatures, staff-only regions, paragraphs
  and images. They reference words by index into the page's word list.
- **Rendering and structuring:** `render` (pdfium / Pillow, native, isolated sandbox
  container only, never a local child: for development run the `document-sandbox`
  compose service; one page per call) stores page PNGs;
  `structure` (`pdf_import/structuring.py`) asks the instance's default AI provider
  (`analyze_page`: page image + words and layout items by id, JSON schema; OpenAI uses
  `PDF_IMPORT_OPENAI_MODEL`, default `gpt-6-luna`, with **strict** structured output)
  for questions that reference those ids. `structuring.schema()` must stay valid for
  OpenAI strict mode — every object lists all its properties in `required` (optional
  ones are nullable, a nullable object is an `anyOf` with null), `additionalProperties:
  false` everywhere, no length/pattern/format/range keywords; `test_structuring.py`
  checks it. `validate()` drops nulls first, so null = absent. Labels are rebuilt from
  the referenced words; invalid answers are retried once, then the page is structured
  deterministically. Staff-only elements carry their labelled answer places
  (`fields`, from `structuring.staff_fields`: slots inside the staff region, labels only
  from words inside it, slots a question claimed left alone). Result: `fdm.json`. Tests
  never call a real provider (autouse fixture in `tests/app/pdf_import/conftest.py`).
- **Compile** (`pdf_import/compile.py`) turns `fdm.json` into the draft form with explicit
  redesign rules (pages per section, other+specify and follow-up visibility, verbatim
  statements and a terms page, typed-name signatures, B.S./A.D. as two dates, location
  questions) and the brand theme from section-bar colours (darkened to WCAG AA for white
  text). Built from an empty form through `apply_form_ops` (pages, then `add_group` at
  the planned positions, then logic) and saved once, so a retry is idempotent;
  `with_stable_ids` renumbers every uuid in order of appearance, group children and
  the logic pointing at them included. Every applied rule and drop is listed in
  `report.compile`.
  - **Staff-only parts → internal fields** (D5/D10): each labelled slot becomes an
    internal field (only `INTERNAL_CAPABLE_TYPES`; photo/thumbprint boxes are listed as
    dropped) on pages of their own at the end, with no heading statement (a visible
    field would keep the page alive for respondents). No "Please specify" or other
    logic is ever built on them, and `internal_logic_violations` runs on the result.
    A part with nothing labelled is only listed (`staff_only_listed`).
  - **Repeating groups** (D7): an open-row table becomes a group (one question per
    column, max = the paper's empty rows capped at 50, min 1 only if required, item
    label from the table's label or its first column); a table with labelled rows stays
    a grid of fields. Joint-applicant blocks (`applicant_index` 1..n asking the same
    questions, compared by kind + label without numbers) become one "Applicants" group
    with max = n; questions that cannot repeat (uploads, tables, location sketches) stay
    per applicant with "Applicant N:" prefixes, and blocks that differ keep the
    prefixes. Logic stays item-scoped: a rule whose source is a group child is only
    kept when its target is in the same group.
- **Artifacts:** stage outputs (`text.json`, `layout.json`, `pages/<n>.png`, `fdm.json`) are stored next to the original
  in the form's private folder, so they are deleted with the form.
- Limits and the default model: `PDF_IMPORT_*` (`config/pdf_import_settings.py`).
- Tests generate their own documents (`tests/app/pdf_import/documents.py`);
  do not add real-world forms to the repository.

## Images on forms (first-party only)

Respondents' browsers never contact a third-party image host. Every image a
form holds (theme and page-theme backgrounds, welcome/ending images, page
layout and question images, the cover) and every saved theme's background is
one of ours; `services/image_urls.py` is the single allow-list:

- **Our storage** (`AWS_PUBLIC_URL` or the endpoint, our bucket, `public/`,
  `media_library/`, `images/`) and the builder's two built-in placeholders.
- **Unsplash through our server:** a form stores an Unsplash photo by its
  canonical address, `https://images.unsplash.com/<photo>` (as the picker and
  the AI image search give it), which names no host of ours, so it stays right
  on every instance and domain. The webapp loads it through its own API at
  render time (`<NEXT_PUBLIC_API_ENDPOINT_HOST>/images/unsplash/<photo>`,
  `src/utils/first-party-image.ts`, every render path including the link
  preview's cover). The backend never writes an API host into a form: an
  address of the route on any host (`<anything>/images/unsplash/<photo>`) is
  stored as the canonical Unsplash one (`unsplash_route.to_canonical_url`).
  The backend itself shows form images to nobody (no e-mail or export carries
  them); API and MCP output return the canonical address.
  The route, `GET /images/unsplash/{photo}` (`services/image_service.py`,
  `services/unsplash_route.py`), takes a photo path and only
  `w h q fit fm crop auto` (rounded to a fixed set of sizes, AVIF asked as
  WebP, `crop` only `entropy`), fetches from the fixed host with no redirects,
  has the sandbox's `image` mode re-encode it, stores it once under
  `public/image-cache/unsplash/<hash>` and redirects there. Rate-limited per
  client address (`API_IMAGE_PROXY_*`; IPv6 by /64,
  `utils/client_ip.rate_limit_key`), tighter for requests that fetch, plus one
  cap on fetches by everyone together (`API_IMAGE_PROXY_GLOBAL_FETCHES_PER_WINDOW`).
- **Pasted addresses are copied in:** `POST /workspaces/{id}/images/import`
  (`form.edit`, `API_IMAGE_IMPORTS_*` per person) fetches through
  `services/image_fetch.py` (https only, default port, no credentials; DNS
  resolved by us and every answer must be public, the connection pinned to
  that address; at most 3 redirects, each re-checked; timeouts; 10 MB read
  while streaming; JPEG/PNG/WebP only), re-encodes in the sandbox and stores
  under `public/media/<workspace>/`. Refusals are 422 `{code, message}` with a
  plain-language message the editor shows; logs carry the code, never the
  address.
- **Saves are checked** (`services/form_images.py`): the whole-form PATCH, form
  creation and the saved-themes PATCH keep first-party addresses (canonical
  Unsplash ones included), store route addresses as canonical Unsplash ones,
  keep an address the stored draft (or stored themes) already holds, and
  refuse anything else with 422 `image_not_allowed`; a template copy and a
  duplicate drop it instead. Tests: `test_image_urls.py`, `test_image_fetch.py`,
  `test_images.py`, `test_form_images.py` (no network: fetch, DNS and the
  sandbox are faked).

## Webhooks and the action log (per form)

Behind `WEBHOOKS_ENABLED` (default off; `config/webhooks_settings.py`, read at call time through
`services/webhooks/mode.py`: off means 422 `webhooks_off` on create/enable/test, nothing queued or sent). A form's
admins (`workspace.manage`) send the mapped questions' answers to an https address, HMAC-signed: one of the form itself, or
a destination the workspace's forms share. Docs: `docs/webhooks.md`. Rules to keep:

- Code in `services/webhooks/` (`guard.py` address rules, `sender.py` the signed POST, `payload.py` body and signature,
  `context.py` what the body says about the workspace, the form and the questions, `retry.py` the schedule, `service.py`
  the logic of a form's webhooks, `destinations.py` the workspace's destinations, `targets.py` where a webhook sends and
  what signs it, `signing.py` the secret, `checks.py` what both services refuse alike), tables `form_webhooks`,
  `action_logs`, `webhook_audit_entries` (revision 0024), `workspace_webhook_destinations` (revision 0043), router
  `controllers/webhooks_router.py`. No creator code: it runs in the backend jobs worker on the **`webhooks` queue**
  (`deliver_webhook(log_id)`, `webhooks_redefer`, `purge_action_logs`), never the actions executor. `bc_jobs_exec` must
  stay unable to see or queue it (`jobs/schema.py`, the RLS test in `tests/app/jobs/test_executor_role.py`): any new queue
  is invisible to it by default, keep it that way.
- **Never read `host`, `url_sealed` or `secret_sealed` from a stored webhook: ask `WebhookTargets`.** A webhook that uses a
  destination stores only its `destination_id` (its own three are empty); the target is looked up by workspace and id each
  time, so one change holds for every form and a destination of another workspace is never found. No target: nothing is sent.
- A secret is replaced through `signing.replace` / `retire` / `leave` only: the one before then counts for 24 hours, for the host it was
  used with, and `_send` tries it after a refusal (never after a timeout or a 5xx). An entered secret is checked by the
  service (`signing.entered`), never by the request model; only an answer that **generated** a secret returns one.
- Write a stored webhook or destination with the repository's `change(apply)`: it holds the row's lock, so an edit cannot
  undo a rotation or bring a deleted row back. Deleting a destination and starting to use it lock the same row. The one
  exception is `migrate_builtins apply`, which writes the rows it derives from the old actions as a whole.
- **The signed body only grows at its end.** Receivers read it, so a field that is there keeps its place, name and shape, and
  the other formats stay byte for byte as they are. `context.py` is never given the answers, and what it cannot read is `null`.
- The address is sealed (`services/webhooks/sealing.py`, `url_sealed`; only `host` in clear). Only `get_webhook` and
  `get_destination` (the owner-facing detail reads) return it. Otherwise it is opened only to send (the delivery job), to
  check it again before a webhook is switched on or starts to use a destination (`_check_again`), to compare it with an
  entered one (`has_url`), by `migrate_builtins verify` and by the key rotation; lists, other DTOs, audit and logs never
  carry it.
- The log row is the delivery (its id is the `X-Bettercollected-Delivery` header on every attempt): ids, status,
  counters, timings and one of our codes. **Never** an answer, body, address, secret or the destination's text, in the
  row, a log line or the queue. Kept 30 days (`LOG_RETENTION`, daily purge). Other action types write the same
  table (`action_type`): webhooks and email actions.
- Outbound calls go through `registration/client.py` (`safe_http.py` rules): never a second HTTP path, never an
  http/private allowance. The guard runs when an address is saved, when a webhook is switched on or starts to use a
  destination and at every connection. Webhooks carry no files.
- A table with sealed values belongs in the auth key rotation (`admin/tasks/impl/authkeys_core.py`, its catalogue and
  `postgres/ensure-admin-roles.sh`), the old secrets (`previous_secrets`) included.
- Tests: `tests/app/webhooks/` (SSRF matrix `test_guard.py`, delivery, retries, rebinding and erasure
  `test_delivery.py`, what it says about its form `test_delivery_context.py`, secrets, audit, log, purge, privacy
  `test_api.py`, roles `test_permissions.py`, replacing a secret
  `test_secrets.py`, the workspace's destinations `test_destinations.py` and `test_destination_storage.py`, a form's webhook
  on one `test_destination_webhooks.py`).

## Form versions page (list, compare, restore)

Behind `FORM_REVISIONS_UI_ENABLED` (default off; `services/form_versions/mode.py`, served as `formRevisionsUiEnabled` by
`GET /workspaces/{id}/permissions`): off means 422 `form_revisions_disabled` on the three routes below. Reading one
version (`GET .../versions/{version}`) is not part of it. Docs: `docs/form-versions.md`. Rules to keep:

- Routes in `controllers/form_versions_router.py`, logic in `services/form_versions/`: `GET .../forms/{id}/versions`
  (`form.read`; number, time, who, current, and the draft's `updatedAt` / `hasUnpublishedChanges`; no answer and no
  response count), `GET .../version-diff?from=&to=` (`form.read`; a number or `draft`), `POST .../versions/{n}/restore`
  (`form.edit`). All pass `form_id` to `authorize`, so another workspace's form is 404.
- A version records who published it (`FormVersionsDocument.published_by`, the user id, in the JSON document: no
  migration). Only `WorkspaceFormService.publish_form` sets it. The list sends the member's current name and role
  (`services/member_directory.py`, current enabled members only, names best effort), "a former member" for anyone else;
  **never an id or an address**.
- `compare.py` only classifies `form_spec.diff.spec_diff` into coded entries (`kind`, `scope`, `ref`, `title`,
  `params`); the sentences are the webapp's (`utils/version-changes.ts`, EN and NL), so add a kind in both. Values are
  form content (titles, option labels, cut at 160 characters), never answers; rule bodies are not spelt out. A form
  that has no spec form (before page-based forms) is 422 `not_comparable`.
- Restore first runs the content checks of a save on the version's copy (`check_form_content_early` and
  `check_form_content`, module functions of `workspace_form_service.py` that `update_form` calls too: images, patterns,
  ending links, themes, calculations, date rules, field rules, option sources, title styles; add a save check there so
  both get it), then goes through `form_writes.persist_form(..., parts=FORM_PARTS, expected_updated_at=..., lists_check=...)`: every switch gate of a
  builder save applies (field rules, choice logic, question types, containers) and a stale `expectedUpdatedAt` is 409
  `form_changed`. A draft with unpublished work is 409 `draft_has_changes` unless `replaceDraft` is true. It writes no
  version and deletes none: only a later publish makes version N+1. Not restored: logo and cover files, consent list,
  button text, the workspace-form settings, webhooks, email actions, actions.
- Tests: `tests/app/form_versions/` (`test_compare.py` classification, `test_versions_api.py` switch, list, compare,
  restore), rows `forms.versions.*` in `test_permission_matrix.py`.

## Staff edit of answers and the revision log

Behind `RESPONSE_REVISIONS_ENABLED` (default off; `services/response_revisions/mode.py`, served as
`responseRevisionsEnabled` by `GET /workspaces/{id}/permissions`). Off means 422 `response_revisions_disabled` on the
three routes below and **nothing is recorded**, not even for a respondent's own edit; entries already stored stay and
are erased with their response. Docs: `docs/response-revisions.md`. Rules to keep:

- **Staff edit** `PATCH .../forms/{id}/submissions/{rid}/answers` (`WorkspaceFormService.staff_edit_answers`): the new
  permission `response.edit` (Owner, Admin, Editor; never a Privacy officer, so it is in `ANSWER_PERMISSIONS`; not in
  the disabled-workspace owner set; never an API-key or MCP scope) **and** `response.read`, both with `form_id`.
  Validation is the respondent edit's, not a copy: `patch_response` and the staff edit both call `_apply_edit`
  (unknown and internal ids dropped, group answers, calculations, field rules, option logic, required/types/patterns,
  date rules), so a change there is a change for both. Staff differences: no identity/edit-switch/ownership test; the
  form version the response was given in (`form_version`, set by `submit_response` from the latest published version,
  never from the body; the latest for an older response that has none or one beyond the latest) instead of the latest;
  a signature or file answer, or a question shared as choices, in the latest OR that version is 422
  `question_not_editable`; a pending deletion
  request 409 `deletion_requested`; a form not made here 409 `not_editable`. No notice to the respondent and no action,
  webhook or email action runs again (the respondent's edit does not either).
- **The log** `response_revisions` (revision 0032, `schemas/response_revision.py`, repository
  `repositories/postgres/response_revisions.py`): one entry per edit with `seq`, `actor_kind` (staff or respondent),
  `actor_id` and `actor_role` (staff only), `changed` (question ids) and `previous_values` sealed with the response
  keyset like the answers. It is **written by `PostgresFormResponseRepository.patch_form_response`, in the transaction
  that merges the answers** (row locked): the change and its entry commit or roll back together, "changed" is what
  really differs from the stored answers (a no-op edit writes neither an entry nor, for staff, a response), and the
  limit is `MAX_REVISIONS` (409 `revision_limit`; the history is never trimmed). A staff edit is checked **under the row lock** for a pending deletion request (`_check_staff_edit_still_possible`; `add_deletion_request` takes the same lock, so the two serialise) and for `expected_seq` (the optional `expectedSeq` of the PATCH body: 409 `response_changed`). `response_pk` is a foreign key to
  `form_responses.id` with `ON DELETE CASCADE`: **never delete a response by any path that avoids the row delete**.
  A deleted staff account's entries get `deleted-user` (`WorkspaceService.forget_exports_of_user`).
- **Reading** (`services/response_revisions/service.py`): `GET .../revisions` (who, role, time, question ids and
  titles, no values) and `GET .../revisions/{seq}` (the unsealed previous values, links to files removed), both
  `response.read`. No serializer of a response, the public API, MCP, exports, webhooks or AI reads this table.
- **Sealing and rotation.** `previous_values` is sealed with `crypto_service` bound to the workspace, the form and
  `seal_context(response_pk, seq)`: an entry copied elsewhere does not open. It is the third target of the keyset
  rotation (`admin/tasks/impl/keyset_core.py` `REVISIONS`: context derived from the row; the `keyset.*` tasks and
  `scripts/rotate_response_keyset.py` count it, so `drop_old` is refused while an entry is sealed with the old key).
  A new place that seals with the response keyset must be a target there too. The data role reads/rewrites it
  (`postgres/ensure-admin-roles.sh`). Option-source erasure redacts the label snapshots in the entries too
  (`redact_history_option_labels`). The limit (`MAX_REVISIONS`, 200) counts staff entries only: a respondent's own
  edit is never refused for it.
- Staff-writable types are the allow-list `STAFF_WRITABLE_TYPES` in `workspace_form_service.py` (the dialog's set): a new type is not writable until added on purpose. A staff edit and every read of previous values are audited by `services/response_revisions/audit.py` into `workspace_audit_events` (ids and the entry number only, never a value; a read is refused, 503 `audit_unavailable`, when it cannot be recorded). The SSO page lists only `SSO_EVENTS`.
- Tests: `tests/app/response_revisions/` (`test_before_switch.py` lock, `expectedSeq`, allow-list, audit; `test_staff_edit.py` switch, validation parity, versions, what staff cannot
  change, atomicity and the limit; `test_history.py` who reads what, sealing, erasure through every delete path,
  account deletion), rows `responses.answers.edit` and `responses.revisions.*` in `test_permission_matrix.py`.

## Drafts (save and continue later)

Behind the server switch `SAVE_DRAFTS_ENABLED` (default off until it is released; `services/form_drafts/mode.py`, served as `saveDraftsEnabled` by `GET /workspaces/{id}/permissions`) and a per-form setting, off by default (`WorkspaceFormSettings.allow_save_draft`, `draft_retention_days` 1 to 90, none =
30; settings PATCH, spec `trust.allowSaveDraft` / `draftRetentionDays`, the `update_form_settings` op, MCP and the SDKs)
lets respondents save what they typed and carry on later. Code in `services/form_drafts/` (`limits.py` the numbers,
`tokens.py` the secrets, `service.py` the logic), table `form_drafts` (its own revision, in `NOT_IMPORTED_TABLES`),
router `controllers/form_drafts_router.py`, daily job `purge_form_drafts` (default queue). Rules to keep:

- **The switch.** Off: turning the setting on is refused (422 `save_drafts_disabled`, `ensure_save_drafts_allowed`) on the
  settings PATCH, the spec API (create, replace, its dry run and validation), and the operations engine (so the AI, MCP,
  the public API and the editor's dry run too); a form that already has it on keeps it. Saving, opening, and sending a
  link are refused like a form that keeps none (404 `drafts_off`), respondents are served the form without the setting
  (`strip_internal_fields`, the stubs), the purge removes what is left, and discard still works. Copies and templates
  never carry the setting. Tests: `tests/app/form_drafts/test_switch.py`.
- **The mail** carries fixed wording and the link only: no form title, no organisation, no answer. Link requests are also
  capped at 1,000 per workspace per hour.
- **A draft is not a response.** Own table, never read by the responses repositories, so it is in no list, export,
  count, response limit, action, webhook or registration until submitted. The submit is the normal
  `WorkspaceFormService.submit_response`, every gate included; the route takes an optional `draft_key` form field and
  deletes the draft after the response is stored (`delete_after_submit`, never fails the submit). What a submit
  stores is untouched.
- **Encrypted** with the response keyset (`crypto_service`): answers, hidden-field values and the page position are one
  payload, bound to workspace, form **and the draft id** (context `draft|<id>`), so it cannot be moved to another
  draft or read as a response. Files are not saved. Never log or return it except to its owner; every draft route
  is `no-store` (`middlewares/request_privacy.py`).
- **Who owns it.** Signed in: one draft per (workspace, form, account) (unique index), found by the session. Not
  signed in: the magic link, `POST .../drafts/link` with an address. The address is used for one mail through the
  auth service (`/notifications/draft-link`, internal key, fixed EN/NL template, the link must be a form page of the
  client host with `#resume=<token>`) and is **never stored** (only `email_key`, a keyed hash, to cap drafts per
  address). The token is `<draft id>.<256 random bits>`, stored as a keyed hash (`tokens.py`, one label per purpose),
  compared with `hmac.compare_digest`, expires after 7 days or with the draft, is replaced by every new link, and
  opens only its draft. The fragment keeps it out of server logs and Referer. The browser that created the draft also
  gets an *edit key* (another purpose, never valid as a token) to save again without another mail. Forms that
  require a verified identity send no links (403 `sign_in_required`).
- **JSON only.** Every draft route takes `application/json` and nothing else (415 `json_required`, `require_json` in the
  router): the session cookie is SameSite=None, so a cross-site `text/plain` or form POST would otherwise reach discard.
- **A mail that fails loses nothing.** `request_link` mails first and stores the new token and edit-key hashes only after
  auth accepted the message; a failure (503 `link_not_sent`) leaves the old link and the browser's edit key working and adds
  no draft. At an address's cap (5) the answer is an ordinary 200 with a key that opens nothing, no mail, nothing stored.
  Opening a link changes only the edit key (`replace_edit_key`, row-locked: "saved on" does not move, a concurrent save is
  kept). The mail goes to the address as typed; only hashes and caps fold it. A form that starts to require a sign-in
  stops opening and saving anonymous drafts (404 / 403 `sign_in_required`; discard still works).
- **Storage caps** (`limits.py`): 2,000 live anonymous drafts per form and 50 live drafts per account, 409 `draft_limit`.
  The purge pages through the forms that hold drafts (`PURGE_PAGE`).
- **Every refusal alike.** An unknown, expired, malformed, other-form or other-workspace token is one 404
  `draft_not_found`; the compare runs even when there is no draft. Open failures count per client.
- **Rate limits** (`limits.py`, `rate_limiter.py`): link requests per address+form, per client and per form; saves per
  client; opens and failed opens per client; at most 5 live drafts per address and form; body capped at 256 KB (+ keys)
  and nesting at 16 levels (413 `draft_too_large`, bad JSON 422, never a 500).
- **Retention.** `draft_retention_days` from the last save, never past 90 days from the first save, never past a
  fixed retention date of the form. It is read from the form's settings *as they are now* (`_retention_end`): `open`,
  `mine` and a save by edit key treat a draft past it as expired (the uniform 404, no answers) and the purge
  deletes it, so a lowered number of days or an earlier date reaches drafts that already exist. Purge: expired rows, rows
  past the retention now, and rows of forms that no longer keep drafts or no longer exist. Turning the setting off stops
  saves and opens at once (404 `drafts_off`).
- **A write never goes back.** A save, a link request and an open change their own columns only, in one locked update
  filtered by id, workspace and form (`update_fields`): a save racing a link request keeps the new token and edit key, and a
  save racing a discard, the submit's delete or the purge finds nothing and answers 404 rather than inserting the draft again.
  Only a genuinely new draft is inserted (a signed-in one still guarded by the account's unique index).
- **Erasure.** Discard (`POST .../drafts/discard`, allowed after the form stopped keeping drafts), submit, deleting a
  form, unlinking it from a workspace, deleting a workspace and deleting an account (`delete_for_account`, every
  workspace) all delete drafts.
- **A form that changed, closed or filled.** The draft records the version the answers were given against; opening
  says `formChanged`; a form that takes no responses answers `unavailable` (closed, not_yet_open, full) without
  handing answers back, and refuses saves with the submit's 409s.
- Tests: `tests/app/form_drafts/` (API, magic link, isolation/erasure/purge, setting), `auth/tests/.../test_draft_link_notice.py`.

## Email actions (per form)

Behind `EMAIL_ACTIONS_ENABLED` (default off; `config/email_actions_settings.py`, read at call time through
`services/email_actions/mode.py`: off means 422 `email_actions_off` on create/enable/test, nothing queued or sent). Mail goes through
the instance's `MAIL_*` settings (`config/mail_settings.py`, the auth service's names; no per-workspace server). Docs:
`docs/email-actions.md`. Rules to keep:

- Code in `services/email_actions/` (`templates.py` the words and every escaping rule, `transport.py` the one SMTP send, `retry.py`,
  `service.py` the logic), table `form_email_actions` (revision 0026), router `controllers/email_actions_router.py`. Runs in the backend
  jobs worker on the **`emails` queue** (`deliver_email(log_id)`, `emails_redefer`, `purge_email_logs`), never the actions executor;
  `bc_jobs_exec` must stay unable to see or queue it (`tests/app/jobs/test_executor_role.py`).
- **The copy goes only to a signed-in respondent, at their verified account email** (`verified_account_id_of` in `copy_recipient.py`, `CopyRecipientService.email_of_account`): planned at submit
  (`queue_for_submission(verified_account_id=...)`: the session's email was verified at sign-in and the respondent did not submit anonymously; otherwise a `cancelled` row `not_verified`, no job, no
  budget), the account email is read when it is sent (an account that is gone: `account_gone`). The recipient is **never** an answer value, and the form has no question that names it; the log row holds the
  account **id** (never an address) only for a verified, non-anonymous copy. Never relax it to "typed by the respondent"; the builder text and the privacy panel say the same.
- **No open relay.** Team addresses are members of the workspace only (`CopyRecipientService.allowed_among`, at save and again at send). A
  respondent's copy goes only to the verified account email above, in fixed wording
  (never a creator template, no form title; labels and answers cut to 200 characters, 2,000 in all, links removed: `copy_answers_block`),
  rate limited per mailbox (`rate_limit_key`) and form / per mailbox / per form / per workspace; a denied attempt counts against no budget
  (each budget is `RateLimiter.admit`, atomic: check and count in one locked step, then `release` what a later budget refused),
  a mail counts once across retries. Team mail is capped per form. An address is erased from the team lists (`forget_address`) when its member is removed, their account is deleted, or the workspace's SCIM directory deprovisions them: any new path that removes or deactivates a membership must call it. No endpoint mails an address it is given: the
  test mail goes to the caller. Never add one.
- **Plain text only, one pass.** Template values pass through `templates.clean` (controls, line/paragraph separators, NEL, bidi overrides and
  isolates, zero width characters out); the subject is one line; addresses are validated by `copy_recipient.normalize_address` (which refuses
  whitespace, control and format characters). The injection matrix is `tests/app/email_actions/test_templates.py`: add a case there for any
  new header value.
- The log row (`action_logs`, `action_type` email, channel `team` / `respondent`, the copy under `<action id>.copy`) holds ids, status,
  counters, timings and one of our codes: **never** an address, a hash or domain of one, a subject or content, in the row, a log line or the
  queue. Each action type's lists and sweeps read their own rows (`action_type` spine column, revision 0026).
- **Action conditions** (`services/action_conditions.py`, shared with webhooks): the form's `FieldLogicCondition` model, saved only against
  the form's page questions (types written from the form), evaluated at enqueue on the submitted answers in memory; unreadable means not run.
- Tests: `tests/app/email_actions/` (templates and injection matrix, configuration and limits, delivery and retries, rate limits, erasure,
  conditions, roles).

## Registration of submissions (case systems)

Behind `OPEN_FORMULIEREN_REGISTRATION=on|off` (default off; `config/registration_settings.py`, read at call time
through `services/registration/mode.py`). A workspace's admins register **services** (https address, encrypted
write-only secret) and per form choose the **variables** sent as a Generic JSON body; each submission writes a
**delivery** row (ids, status, counters, our error code: never answers) and queues the procrastinate job
`register_submission(delivery_id)`. Docs: `docs/open-formulieren-registration.md`. Rules to keep:

- Code in `services/registration/` (`client.py` the one outgoing call, `body.py` the body, `service.py` the logic),
  tables `registration_services`, `form_registrations`, `registration_deliveries` (revision 0023), router
  `controllers/registration_router.py`. It is Postgres-only and runs on the backend jobs worker, never the actions
  executor.
- The request path (`WorkspaceFormService.submit_response`) only inserts the row and defers the job by id; it never
  calls out and never fails the submission. Answers are decrypted only inside `RegistrationService._attempt`.
- Outbound calls go through `services/safe_http.py` rules (shared with `image_fetch.py`): https, port 443, every
  resolved address public, the connection pinned to the checked address, no redirects, size and time caps. Never add an
  http/private-address allowance or a second HTTP path; tests swap `client.resolve`, `client.network_backend` and
  `client.ssl_context` (`tests/app/registration/tls_server.py`).
- The secret is write-only (`services/registration/secrets.py`: Fernet, bound to workspace and service); no response,
  log, job argument or delivery record may carry it, an answer, a body, an address or the destination's text.
- Switch off: endpoints answer 410 `registration_off` (except `/registration/status`), nothing is queued, the jobs and
  sweeps do nothing; saved settings and rows stay. A new registration endpoint calls `refuse_when_off()` first and
  gets a row in `tests/app/registration/test_permissions.py`.

## Address question and its lookup

Field type `address` (answer slot `address`: `street`, `house_number`, `house_number_addition`, `postcode`, `city`,
`country`; settings `properties.countries` (ISO 3166-1 alpha-2, default NL only) and `properties.address_lookup`).
The rules of a value are the pure functions of `common/address.py` (the webapp's twins, `utils/address.ts` and
`utils/countries.ts`, land with the webapp change; the country list `common/countries.py` is compared with
`docs/spec/countries-v1.json`):
`answer_validation` calls `address.hard_problem` (any stored answer) and `address.problems` (an answered, shown
question: `required`, `format`, `country`, `too_long`). Spec section "Address question" in `docs/spec/README.md`; operator
notes in `docs/address-question.md`. Behind `ADDRESS_QUESTION_ENABLED` (default off): a second `Gate` in
`services/new_question_types.py` (422 `address_question_disabled`, same paths as the newer types; there is one
implementation of the "new or changed" comparison, never add a parallel check), served as `addressQuestionEnabled`.
Logic reads the **postcode** as text (`ADDRESS_COMPARISONS`: `IS_EQUAL`, `IS_NOT_EQUAL`, `STARTS_WITH`, `IS_EMPTY`,
`IS_NOT_EMPTY`; the spec check and the ops engine refuse others). Not a formula variable, rules may require/retitle/describe it
(never set or lock it), the export cell is one line (`common.address.one_line`; temporal twin `address_line`), the AI sees
`[address]`. Webhooks, registrations and email actions send its six parts as an object (`registration/body.py`
`_address_value`: a part that is not clean text within its cap is `null`, a country alone is no answer, the question's one
allowed country fills a missing one); an email reads it as one line; action conditions take `ADDRESS_COMPARISONS`.

The **lookup** (`services/address_lookup/`, route `POST /workspaces/{id}/forms/{form_id}/address-lookup`, public like the
form, in `controllers/workspace_responses.py`) fills in street and city from a Dutch postcode and house number. Rules to keep:

- Only while `ADDRESS_QUESTION_ENABLED` **and** `ADDRESS_LOOKUP_ENABLED` are on (both default off; `mode.py`), for a published
  form of the workspace, a non-internal address question that asks for a lookup (NL allowed, `address_lookup` not false):
  everything else is the same 404. The respondent's view of the form carries the effective flag
  (`internal_fields.strip_internal_fields` sets `address_lookup` false while the instance has it off).
- `provider.py` is the only place that knows the service: host, path and field list are **constants** (no setting, no
  caller-chosen URL), the query is built from two values that matched the strict patterns (`build_query` checks again), the
  call goes through `registration.client.request` (the guarded client: public addresses only, pinned, no redirects, reply
  cap, 5 s in all, one attempt), the reply is untrusted (only a document with the postcode and number asked for counts;
  several different places are "not found"). Never add a second HTTP path, never send the house number addition or anything
  else a respondent typed.
- `service.py`: rate limits per client and form and per form (`API_ADDRESS_LOOKUP_*`, live), in-memory cache (found 6 h,
  not found 10 min, errors never), at most 8 calls in flight, a breaker after 5 failures in a row. **Nothing that was
  asked is stored or logged** (counts and our own failure codes only; the route is a POST so the postcode never sits in a
  URL, an access log or a referrer). Provider failures answer 503 `lookup_unavailable` and the form falls back to typing.
- Tests give the service a fake transport (`tests/app/address_lookup/`); no test or script may call the real service.

## Reusable sections (workspace library)

A workspace's library of question groups copied into forms (`docs/reusable-sections.md`). Switch `REUSABLE_SECTIONS_ENABLED`
(off: every route 404s, `insert_library_section` fails, `reusableSectionsEnabled` in `/permissions`). Table
`workspace_library_sections` (revision 0034, document with the current version's `fields`/`containers` as a **spec fragment** and
`history` of earlier versions), `services/reusable_sections/`: `refs.py` is the pure walker (`isolate` drops what points outside,
`remap` gives new ids and rewrites every reference, `assert_closed` raises when anything names a question outside the fragment: add a
new kind of reference there first), `fragment.py` converts builder <-> spec and validates through `check_spec_document` plus the gates
`persist_form` applies, `service.py` (every call names the workspace; `form.read` reads, `form.edit` writes/inserts/updates),
`resolve.py` (`insert_library_section` is resolved by `persist_ops_to_form` and the dry run into the editor op `splice_fields`; the
pure engine never reads the library), `markers.py` (the `properties.library` marker, stripped from respondent copies and copies to
other workspaces). The marker is in the builder DTO `StandardFieldPropertyCamelModel` too, or a save drops it. A section never keeps
a `form_answers` source. Tests: `tests/app/reusable_sections/`.

## Cross-service integration points

- **Auth:** `services/auth_service.py` — OAuth state + OTP, JWT via `common.services.jwt_service`; sessions in
  `services/session_service.py` (below); cookies via `auth_cookie_service.py`. The auth service's API is internal-only (#766): every
  call to `settings.auth_settings.BASE_URL`/`CALLBACK_URI` passes `headers=auth_service_headers(...)`
  (`services/internal_auth.py`, the shared `AUTH_INTERNAL_NOTIFY_KEY`); `tests/app/services/test_auth_call_sites.py`
  fails on a call without it. Never add the key to a shared client — it also calls third parties.
- **Sessions** (`services/session_service.py`, `sessions` collection, identity group): every sign-in
  (`SessionService.start`: OTP, Google basic sign-in) creates a session whose id is the tokens' `sid`.
  Tokens carry `typ` (`access`/`refresh`); an access token is accepted without a database read only with `typ=access`
  and a `sid`, so `AUTH_ACCESS_TOKEN_EXPIRY_IN_MINUTES` (default 15; never the old 43200) bounds how long a revoked
  session keeps working. The refresh path (`get_logged_user` when the access token expired, and `POST /auth/refresh`)
  needs the session live and unexpired and auth's `/auth/status` to know the user (404 revokes the session); a failed
  refresh is `SessionEnded` (401, the handler clears both cookies). Only `POST /auth/refresh` rotates the refresh
  token (new `jti`, same `sid`): server-side rendering forwards cookies and drops `Set-Cookie`, so the implicit refresh
  must not. The jti a rotation replaced gets an access token only (never a refresh token) for
  `AUTH_REFRESH_REUSE_GRACE_SECONDS` (60); any other old jti is a replay and revokes the session. Every
  refresh that does not rotate re-checks the session after asking auth (`touch` must match a live row). Re-issuing tokens inside a session (plan
  change, import OAuth) only sets a new access token for the same `sid`. Revocation: `GET /auth/logout`,
  `GET/DELETE /auth/sessions[/{sid}]`, `SessionService.revoke_all_for_user` (requesting account deletion; the
  hook for deprovisioning); the deletion itself deletes the rows. Expired rows go through a Mongo TTL index on
  `expires_at` and `delete_expired` on the list/revoke-all paths (there is no periodic job). The user-deletion job
  names its user by an encrypted `UserDeletion` (user id + email), never by a stored token; `DELETE /auth/user`
  (Temporal) needs the API key and that request in `X-User-Deletion`. Tokens without `sid` (before sessions) are refused: those users sign in once more. The
  `blacklisted_refresh_tokens` table is unused and kept until a later release drops it. After sign-in the redirect
  goes only to this instance's origins (`services/login_redirect.py`: `API_CLIENT_URL` + `allowed_origins`).
- **Jobs:** `services/temporal_service.py` starts the three background jobs — user deletion, scheduled response
  deletion (at the response's expiration), action-code execution — as procrastinate jobs on Postgres (default;
  `backend/jobs/tasks.py`; per job kind `JOBS_BACKEND__<job>=temporal` selects the Temporal workflow; `run_action` is deferred by name and
  executed by `temporal/actions-executor`). See `docs/postgres-cutover-runbook.md`.
  **An action run queues ids only** (`action_id`, `form_id`, `response_id`, `workspace_id` and a `run_token`; the
  lock is `action_` + action + form + response (`run_lock`), so the same run is queued once and a second queueing
  answers `already_queued`): the answers, the responder's address and the action's stored secrets are not written to
  the queue's rows, which outlive the run. The executor reads them when it runs from
  `POST /temporal/workspaces/{w}/forms/{f}/actions/{a}/runs/{r}/context` (`ActionService.action_run_context`: the
  response decrypted for the run, only this action's secrets and parameters). The route needs the job key, the
  `run-token` header (`services/action_run_token.py`: `<expiry>.<HMAC of the four ids and the expiry>` under a subkey
  of the respondent identity key, 24 h), **and** the run's job in the queue: `actions`, `run_action`, status `doing`,
  the same ids and token. 403 when any is missing; **410** when the token is past its day or the run no longer applies
  (response deleted, action off or removed, a legacy Sheets grant). A run that cannot be queued is logged with ids and
  never fails the submission. Finished `actions` rows are deleted by the `purge_finished_action_jobs` periodic task (a
  week, a month for failed). `python -m backend.jobs.schema` (run by `deploy.sh`) also applies the executor-role
  restriction and runs `backend/jobs/legacy.py`, which removes 4.1.x's response data from the `actions` queue in any
  status (finished rows deleted, waiting or running ones rewritten to ids and a token; counts only in the log). With
  `DB_AUTO_MIGRATE` on, the backend's startup runs the same scrub (`backend/db/startup.py`), so a stack upgraded by
  swapping images gets it too; a failure there is logged and the start goes on.
  The executor's role `bc_jobs_exec` sees only the `actions` queue's rows and writes only `run_action` rows whose locks
  start with `action_` (a row-level policy on `jobs.procrastinate_jobs`, `backend/jobs/schema.py`; the unique lock
  indexes are shared by every queue, so a free lock name would block a deletion), cannot write the events or
  periodic-defers tables. procrastinate's triggers write them for it as SECURITY DEFINER functions owned by the NOLOGIN
  role `bc_jobs_def` (init script / `postgres/ensure-jobs-exec-role.sh` create it; `backend.jobs.schema` hands the
  functions over) with `search_path = jobs, pg_catalog, pg_temp`: **`pg_temp` must be last** on every SECURITY DEFINER
  function (`tests/admin/test_definer_functions.py` checks the database and every SQL source in the repo), or a role
  with TEMPORARY rights shadows the table with a temp table of its own and its trigger runs as the owner. A later
  procrastinate `CREATE OR REPLACE FUNCTION` resets a function to SECURITY INVOKER: the executor's start check then
  fails closed until `python -m backend.jobs.schema` (every `deploy.sh`) has run again, so after upgrading procrastinate
  run it before starting the executor. `postgres/ensure-jobs-exec-role.sh` creates the role. Job arguments are kept out of every log line
  (`backend/jobs/log_safety.py`, installed when `backend.jobs.app` is imported; the executor has its own copy).
  **Executor isolation** (docs/executor-isolation.md): the context route takes an optional body `{"secrets": "plain"}` (default
  `sealed`, what an older executor gets): the action's, the workspace's and the form's secrets for this action then arrive opened
  (`ActionService.action_run_context(plain_secrets=True)`, `secrets_plain: true` in the answer; a value no key opens is a 500
  with ids in the log, never the value), so the executor needs no key. A refreshed Google credential comes back in plain on
  `PATCH /temporal/workspaces/{w}/forms/{f}/actions/{a}/runs/{r}/secrets` (same job key + run token + job `doing` as the context
  route via `TemporalRouter._authorise_run`, run still in force, only the `Credentials` secret (`RunSecretDto`: any other name is a 422) and only when the form's
  action already holds one, sealed with the current key in `FormActionsService.update_run_secret`). The hand-out of opened
  secrets is logged with ids and a count, never a value. The key-only `PATCH /temporal/forms/{f}/actions/{a}/secrets` of executors before 4.3
  was removed in 4.4 (404; the executor must be 4.3+): do not add routes like it.
  `ACTION_SECRETS_SEALED_ALLOWED` (default true; false at the 4.3 deploy) refuses the sealed context with
  426 and an error log line naming the setting, so an executor that still holds `AES_HEX_KEY` fails loudly; plain with no key
  configured is a 503 (never an empty or sealed answer); the context and the run-scoped write-back send `Cache-Control: no-store`.
  Tests: `tests/app/jobs/test_action_run_secrets.py`.
  Tests: `tests/app/jobs/test_action_runs.py`, `test_executor_role.py`, `test_ensure_jobs_exec_role.py`,
  `test_legacy_scrub.py`, `test_job_log_safety.py`.
  The workers call back into the internal job routes (`/temporal/*`, action update, template preview,
  `DELETE /auth/user`) with the `api-key` header, checked by `get_api_key` (`user_service.py`) against
  `TEMPORAL_API_KEY` (`services/internal_job_key.py`): **503** while it is unset, empty or the old
  `random_api_key`, **403** when wrong, constant-time compare. A new worker-only route takes
  `Depends(get_api_key)`; tests in `tests/app/controllers/test_internal_job_key.py`.
- **Provider plugins:** `plugin_proxy_service.py` forwards standardized requests to the external provider
  microservices (:8003 / :8002).
- **Third-party services:** `aws_service.py` (S3), `stripe_service.py`, `openai_service.py` (prompts/AI form gen),
  `umami_client.py` + `analytics_service.py`. `event_service.py` posts platform events (sign-up, upgrade,
  account deletion, ...) to the optional `EVENT_WEBHOOK_URL` with the event type and user id only: never an
  email address or other personal data.

## Run / test

```bash
./run.sh                 # uvicorn backend.app:get_application --reload :8000  (needs Postgres up first)
uv sync                  # install (uv, never pip/poetry)
DATABASE_URL=postgresql+asyncpg://bettercollected:bettercollected@localhost:5432/bettercollected_test uv run pytest
# without Mongo, as the CI shards run it (a fresh install has MONGO_URI empty):
MONGO_URI="" uv run pytest -m "not mongo"
uv run pytest -m mongo                   # the import tests: need a Mongo server (MONGO_URI)
uv run pytest -n 4 --dist loadgroup      # in parallel (CI): each xdist worker gets <db>_gwN in Mongo and Postgres
uv run alembic -c alembic.ini upgrade head   # as the service role (bc_app), see backend/.env.example
DB_AUTO_MIGRATE=true ./run.sh                # or: migrate app + jobs schemas at startup (advisory-locked)
python -m backend.jobs.worker                # procrastinate worker (JOBS_BACKEND=postgres, the default)
```
Prod entry: `backend serve` CLI → gunicorn with uvicorn workers.

## Gotchas

- **CORS is dynamic** (`DynamicCORSMiddleware`) driven by the `allowed_origins` table (Postgres) — a new host must be
  stored there (`python -m backend.seed_refdata --origin ...` on an empty table) or requests are blocked.
  A workspace's custom domain is added only while it is verified (`services/custom_domain_origins.py`, the one
  place that adds or removes those origins) and stale ones are pruned at startup.
- **Respondent identity** (anonymous responses): never compare or store `hash_string(email)`; use
  `utils/respondent_identity.py` (`identity_of`, `matches`: `v2:` HMAC under `RESPONDENT_IDENTITY_KEY`, no MD5
  fallback). The API refuses to start without the key; `identity_rekey.py` converts stored values. Details:
  `docs/respondent-identity.md`.
- Startup/shutdown hooks in `asgi.py` create/close the aiohttp client and the Postgres engine — respect that
  lifecycle when adding global resources (register them in the container, close them on shutdown).
- Settings come from the aggregated `settings` object in `config/`; add new config there rather than reading `os.environ`
  scattered through services.
- **Client addresses and rate limits:** read a client's address with `utils/client_ip.request_client_ip(request)`,
  never a raw header, and never log it. The logic is the pure `common/utils/client_ip.resolve_client_ip(peer,
  forwarded_for, cf_connecting_ip, trusted_proxies, cloudflare_ips)` (reusable by other services; the backend module
  re-exports it). The default trusts no proxy: the TCP peer is the client. Only when the peer is inside
  `TRUSTED_PROXIES` (alias `API_TRUSTED_PROXIES`; comma-separated IPs/CIDRs, IPv4 and IPv6) is X-Forwarded-For walked
  from the right, skipping trusted proxies, taking the first untrusted hop (never the left-most entry); when that hop
  is a Cloudflare edge (`API_TRUST_CLOUDFLARE`, default on; ranges built in as `CLOUDFLARE_IPS`, dated, overridable with
  `API_CLOUDFLARE_IPS`) the client is `CF-Connecting-IP`. Garbage never raises; it falls back to the last readable
  hop. Private ranges are NOT trusted implicitly (a container on the overlay could forge the headers). Counters
  key IPv6 by /64 (`rate_limit_key`). `services/rate_limiter.FixedWindowRateLimiter` counts requests per scope, client and window in
  `rate_limit_counters` (analytics group, twin revision 0013), shared by every replica; counter ids are keyed hashes,
  so no address is stored. The public `flow-events` endpoint uses it (#767), per /64 for IPv6, and deletes events after
  `API_FLOW_EVENTS_RETENTION_DAYS` (395): a Mongo TTL index on `created_at`, and for Postgres a sweep on the write path
  (`FlowEventService._sweep_expired`, at most every 6 h per process, using the existing `created_at` index).

## Importing responses from CSV (behind `CSV_IMPORT_ENABLED`)

`POST /workspaces/{id}/forms/{form_id}/imports` and friends (`controllers/response_imports_router.py`,
`response.import` = Owner + Admin, switch off = 404 everywhere). Docs: `docs/response-import.md`. Rules to keep:

- Code in `services/response_import/`: `parser.py` (stdlib `csv`, caps, encodings; never touch the process-wide
  `csv.field_size_limit`), `targets.py` (the export's own column keys + header auto-matching), `convert.py` (a cell
  back to an answer: the inverse of `response_export/table.py`), `validation.py` (`check_submission`: the respondent
  checks in the submission path's order, returns problems), `service.py` (routes, the job, the sweep), `limits.py`
  (constants). Tables `response_imports` (audit entry and job state) and `response_import_files` (the encrypted
  upload), revision 0033 (its `down_revision` follows whichever of 0032 merges first), both in `NOT_IMPORTED_TABLES`.
- The upload is the request body (`text/csv`), read in pieces and refused over the cap: never a multipart form (the
  framework spools those to disk). It lives only encrypted in `response_import_files` and is deleted when the job ends
  in any outcome, on discard, with the form/workspace (the export service's `delete_for_*`/`forget_actor` call the
  import service through `import_hooks`) and by the hourly `response_import_sweep`. The job's only argument is the id.
- A new question type that the export writes needs: a branch in `convert.convert_cell`, `targets.SIMPLE_TYPES`, and a
  row in the round-trip test (`tests/app/response_import/test_round_trip.py`). If `submit_response`'s checks change,
  change `validation.check_submission` (the parity test fails otherwise).
- Imported responses carry `csv_import_id` (set by the server; `submit_response` clears it from a body), no identity,
  no consent, no AI-notice stamp; nothing fires (no actions, webhooks, registration, email actions): do not call those
  services from the import. `save_form_response(submitted_at=, internal_answers=)` exist for this path only.
- The job runs on the `imports` queue (own queue, served by default; the worker warns when `JOBS_QUEUES` leaves it out). One helper (`_delete_rows`) deletes an import's rows (undo, retry, cleanup, expiry); a cleanup that fails marks the import `undo_pending` and the 5-minute redefer (and the undo) try again.
- All or nothing: validate every row first; a failure while storing, or a dead worker, deletes by
  `delete_imported(scope, import_id)`. A run owns the import while its `attempts` claim is current.
- The audit row holds codes, counts and positions, never a value, header (beyond the life of the file), file name or title.

## Exporting responses (stream or job, audited)

`POST /workspaces/{id}/forms/{form_id}/exports` (`controllers/response_exports_router.py`, `response.export`; no
feature switch). Docs: `docs/response-export.md`. Rules to keep:

- Code in `services/response_export/`: `table.py` (columns, cells, the formula guard; the browser's old builder moved
  here, pinned by `tests/app/response_export/test_table.py` against its recorded output), `writer.py` (CSV, or a ZIP of
  CSVs when a repeating group exports as `rows`; one pass per table, nothing spooled to disk), `xlsx.py`, `json_export.py`, `formats.py`, `links.py` (the signed
  link), `limits.py` (constants), `service.py`. Tables `response_exports` (the audit entry and the job state, revision
  0027) and `response_export_chunks` (a job's encrypted file), both in `NOT_IMPORTED_TABLES`.
- Up to `STREAM_MAX_ROWS` matching responses stream, nothing stored; above it a job (`build_response_export(export_id)`,
  `exports` queue, served by the jobs worker; a `JOBS_QUEUES` that leaves it out strands large exports) builds **encrypted chunks** bound to workspace, form, export, index and requester. Filters of a job
  wait sealed in `params_sealed` (never the search text in clear, and the audit `filters` keep it only as `true`).
- Anything that deletes responses of a form must call `_forget_export_files` (`FormResponseService`,
  `FormImportService`): stored files go at once, a running job throws its file away. A new deletion path without it
  leaves decrypted answers in a file for up to 24 hours.
- A run owns an export only while its claim (`attempts`) is current: store chunks with `add_chunk_if_owned` (row lock plus heartbeat) and end with `_end_owned`, never with a bare write. One live export per requester and form is a partial unique index; `admit_job` also caps jobs per workspace, and `admit_stream` bounds streamed exports (and `bulk_read`) per requester+workspace and per workspace on the `streaming` audit rows, under the same workspace advisory lock (no in-process counter: it must hold across replicas). `GET .../all-submissions` goes through `ResponseExportService.bulk_read` (audit, rate limit, stream slot, at most `BULK_JSON_MAX_ROWS` rows: 413 above; the slot is closed by a background task after the answer is serialised). A stream's slot lives by its heartbeat (`updated_at`, beaten by its own task only while the consumer takes pieces and at most `STALE_STREAMING_AFTER` after the start; `STREAM_SLOT_TTL`; never touch a row you merely edit: `update_locked(..., touch=False)`, as `forget_actor` does, keeps a queued job's age); `recent()` lists job rows only, and a request refused for lack of a slot is given back to the rate limiter (`admit` / `release`). A running job's liveness is `heartbeat_at` (chunk or `beat_if_owned`), never `started_at`; a queued job older than `QUEUED_MAX_AGE` is failed `queue_timeout` by the hourly purge; reads of responses through API keys and MCP call `audit_key_read` (channel `api_key`/`mcp`, actor `api-key:<id>`, no answers; nothing when nothing was returned) before returning. The hourly purge deletes files first and runs the queue sweep after, guarded.
- **Formats are a parameter of the one path** (`format` on the request: `csv`, `xlsx`, `json`; `formats.py` maps the stored
  format to its media type and writer). A new column or filter reaches every format through `build_plan`; a new answer
  type needs its text in `table.py` (CSV, XLSX and the PDF read it there) and, for JSON, nothing unless it carries a link
  to a stored file (`json_export.clean_answer` drops them). `xlsx.py` is our own streaming writer (no library: a library
  needs a seekable file or spools to disk): text is `inlineStr`, a formula-like string gets `quotePrefix`, never a formula
  element; keep it that way (`test_formats_writers.py` re-reads files with openpyxl, a dev-only dependency).
- **The PDF of one response** (`GET /workspaces/{id}/submissions/{response_id}/pdf`, `response.read`, `services/response_pdf/`):
  drawn in-process with ReportLab and the bundled DejaVu Sans, never stored, audited (channel `response_pdf`) before the
  bytes go out, own budget (`PDF_REQUESTS_PER_WINDOW`), bounded (`PDF_PARALLEL`, `MAX_PAGES`, `MAX_VALUE_CHARS`). Answers are
  only ever drawn with `drawString` (no markup parsing); no image (a drawn signature is listed: this process never decodes
  images), link, script or font other than ours. Internal fields and staff feedback are not printed.
- The audit entry never holds an answer, the search text or a file name made from content. Do not add one.
- Every route re-checks `response.export`, the job and the download too; an export is its requester's alone (someone
  else's is a 404). The export takes the responses list's filters (`ResponseListFilters`, SQL in `_list_filters`): a new list filter reaches the export by adding it to the request DTO (`models/dtos/response_export_dto.py`) and the audit summary.

## Form embedding (`FORM_EMBED_ENABLED`, docs/embed.md)

Router `controllers/form_embed_router.py`, service `services/form_embed.py`. Rules to keep:
- Off (the default): `GET`/`PUT /workspaces/{id}/embed/settings` answer 404 *after* the permission check (a caller with no
  place in the workspace gets 403), the public `GET /workspaces/embed/policy` says `enabled: false`, and the webapp serves
  form pages with no framing header, as before. `form_embed_enabled` in `/permissions` is the one switch the webapp reads.
- The allowed sites are `embed_allowed_origins` on the workspace record (no migration; **never** copy the field into
  `WorkspaceResponseDto`: the public workspace answer must not list who embeds a form). They are written only through
  `canonical_origin` / `normalize_origins` (https origins, `https://*.` only under a registrable domain by the Public
  Suffix List, `http` for localhost only, at most 20): the webapp writes them into a `frame-ancestors` header, so
  anything that could add a source or a directive must stay refused. A new entry kind needs a test in
  `tests/app/embed/test_origins.py` for the injection cases first.
- The policy route never distinguishes an unknown workspace from one with an empty list.

## Google Sheets action run by the backend (4.4)

The built-in Google Sheets action can be run by the backend instead of the actions executor (`services/builtin_actions/sheets.py`).
It is dormant until a form's action entry carries `migrated_to: {"kind": "sheets"}` (`ActionState`, set by the move of built-in actions):
`ActionService.start_actions_for_submission` then writes one `action_logs` row (type `sheets`, unique per action and response) and defers
`run_sheets_append(log_id)` on the **`integrations` queue** (served by the jobs worker by default; `warn_if_integrations_unserved`),
`sheets_redefer` sweeps rows whose job is missing. Entries without the mark still go to the executor. Rules to keep: the job's only argument is
the log id; the credential and the sheet id are read and opened inside the job (action < workspace < form layers); calls go to the two constant
Google hosts only, through `registration.client` (pinned, no redirects), never to a stored address (the credential's `token_uri` is ignored); the
spreadsheet id is `^[A-Za-z0-9_-]{20,100}$`; the refreshed credential is sealed with the backend's key by `FormActionsService.update_run_secret`;
404 / 403 / refused refresh are permanent (`sheet_missing`, `sheet_access_denied`, `oauth_token_missing`), 5xx and 429 retry (5 s, then 25 s,
3 attempts); `steps_done` on the row keeps a retry from appending a part twice. The cells come from `builtin_actions/qa.py`. Tests:
`tests/app/builtin_actions/test_sheets_runner.py`.

### Moving the built-in actions: `python -m backend.migrate_builtins` (4.4)

`preflight | apply | verify | rollback` (`services/builtin_actions/migrate.py`, `backend/migrate_builtins.py`). A form's `send_webhook`, `send_to_slack`,
`send_to_discord` become a webhook (format `legacy_list`, `slack`, `discord`), `creator_copy_mail` and `responder_copy_mail` an email action
(`all_questions`, default words, `created_via=migrated_builtin`, `source_action_id`), and the Sheets entry is marked for the backend's runner. One transaction
per form, the form's row locked, the old entry disabled and marked `migrated_to` (`kind`, `id`, `was_enabled`) with `migrated_at` in the same one: never
both on. Ids are derived from the form and the action (idempotent). The destination rules are the webhooks' (https, 443, public, Slack and Discord to their own
hosts); an address that fails, a copy recipient who is not a member, a missing address, a full cap (5 per kind), a switch that is off or no mail server are
**blocked and reported**, never relaxed; a disabled action that cannot move is left alone. Output is counts only. `apply` refuses a form with runs queued for the executor
(`--wait-queue`), and on Temporal asks for `--temporal-drained`. A response submitted before `migrated_at` still counts as in force for the executor's run
(`actions_service.entry_in_force`). **A moved entry is off for good** (`marks.entry_moved`): the submit path and the run check ignore its `enabled`, switching it on or adding it again answers 409, a new built-in webhook/chat/mail action is not attached once actions have moved, and add / remove / switch of an action run under the draft's row lock (`FormRepository.mutate_draft`) so they cannot write back a stale form that drops the mark. A submission passes the ids the executor was given from its own snapshot (`marks.executor_sources`) to the webhook and email queueing, which skip a moved action's replacement for it. `--form`, `verify` also scans the moved rows for a source entry that is unmarked while the row is on. Tests: `tests/app/builtin_actions/test_migrate_builtins.py`.

## Audit log, read (`AUDIT_LOG_UI_ENABLED`)

Behind `AUDIT_LOG_UI_ENABLED` (default off, off in dev too until released; `services/audit_log/mode.py`, served as
`auditLogUiEnabled` by `GET /workspaces/{id}/permissions`): off means 422 `audit_log_off` on both routes, checked before
any query. **The event writers are never switched.** Docs: `docs/audit-log.md`. Rules to keep:

- Routes in `controllers/audit_log_router.py` (`GET /workspaces/{id}/audit-log`, `GET .../forms/{form_id}/audit-log`),
  logic in `services/audit_log/reader.py`. Read only, keyset (`(created_at, id)` cursor of `sso/policy.py`), 20 per page, at most 100,
  filters on the server. Needs `audit.read`; the form route passes `form_id` to `authorize` (another workspace's form is 404).
- The reply is built field by field from `AuditEntryDto`; never copy a stored `doc`. A new field of
  `WorkspaceAuditEventDocument` has to be decided in `tests/app/audit_log/test_audit_log_api.py` (shown or withheld).
  `responseId` only with `response.read` on that form, `sessionId` only for an Owner or an Admin (so a Privacy officer gets
  neither). Ids become names once per page, inside the workspace (`member_directory.lookup`, 3 s timeout; former members get
  no name; forms by `titles_in_workspace`; teams by `names_of`). The number of queries must not grow with the entries.
- `services/audit_log/catalog.py` lists every kind by area; the schema's kinds must each be in exactly one area or in
  `ACCOUNT_LEVEL` (a test enforces it). The reader never returns a kind that is not listed.
- Retention is read from `services/audit_log/retention.py`, never a literal in the reader.

## Reports on a form's answers (`REPORTING_ENABLED`, docs/reporting.md)

Environment-only switch (tier T5, off by default; `config/reporting_settings.py`, `services/reporting/mode.py`, served as
`reportingEnabled` by the permissions route). Off means 422 `reporting_off` from a router dependency, before the session or
any query. Rules to keep:

- Routes in `controllers/report_router.py`, logic in `services/reporting/` (`definition` validates, `catalogue` says what is
  reportable, `engine` + `accumulate` compute, `service` gates, limits and caches, `policy` is the single field-access seam).
- Gate: `response.read` then `analytics.read`, both with the form id (the Privacy officer holds only the second).
- Never a text, address, signature, file or typed "Other" answer, nor an identity, as dimension, filter or value; results are
  counts and aggregates only. Every query goes through `ReportFieldPolicy.visible_fields`.
- Cards on plaintext columns run in SQL (`repositories/postgres/report_queries.py`); the rest share one keyset pass over
  `(created_at, id)` (served by the workspace/form/created index), refused above `limits.REPORT_MAX_ROWS` with the count.
  Use `doc ? 'answers'`, not `jsonb_typeof(doc -> 'answers')`: the latter detoasts every row (345 ms against 8 ms at 20,000).
- The cache is in-process, aggregates only, keyed by an exact token of the matching rows plus the form's revision.
- Answer filters (`filters.where`, `definition.Clause` / `clause_plan`, matched by `accumulate.clause_matches`): a value is an
  option id the question has, a number, a boolean or a date, never text; each is checked against the catalogue the caller may
  use (the same errors as a dimension), with the operators of `catalogue.FILTER_OPS`. With any, every card runs in the pass and
  `n` is the number of responses that met them; a card grouped by `status`/`feedback_status` (SQL only) is refused with them
  (`op_not_allowed`). Drill-down (`POST /report/responses`, `services/reporting/drill.py`,
  `engine.drill`; the request's `definition` is the typed `Definition`, parsed once, and the set is counted with `token()` and capped
  like a query's) reuses the pass and the accumulator's own group keys, never reads an answer out, and returns the response id,
  the time, the version and anonymous or known. Every pass (a query's scan and the drill-down) takes its places through
  `ReportService._place`: one of this process's, one of the workspace's `PASSES_PER_WORKSPACE` and one of the replicas'
  `PASSES_ACROSS_REPLICAS` (counters in the shared limiter, scope `report-passes`; constants, not settings); keep new passes
  inside it.
- Report CSV (`POST /report/export`, `services/reporting/export.py`, `ReportService.export_csv`): `response.export` on top of the
  gate; computes only the asked card through `_compute` (the same pass, cache and limits as a query), writes the audit entry
  `REPORT_EXPORTED` with `record_or_refuse` BEFORE returning the file (ids and the group count only), builds the file in memory
  (cells through `response_export.table.csv_line`, the formula guard) and stores nothing. A `key,value` preamble states the
  form, card, filters in words (answer conditions only counted), time zone and time.
- Saved views (`services/reporting/views.py`, `repositories/postgres/report_views.py`, table `form_report_views`, revision 0040):
  a name, a scope (`private`, the owner's notebook that nobody else reads, admins included; or `form`) and a definition that
  `ReportService.check_definition` validated as a query would be; never store what a query would refuse. `form`-scope writes
  need `form.edit`, deleting another person's needs `members.manage`. Changes carry the `revision` they were read at (409
  `view_changed`). What the form shares is audited before it is done (`REPORT_EVENTS`, ids and enums, never the name); private
  views are not. While the switch is off no route reads or writes the table; the clean-up deletes (form, member, account,
  workspace) run whatever the switch says and are the only statements on it (the budget tests count them): keep it so.
  A stale `revision` is refused before the audit entry; a card `title` is never stored in a view.

## Copying a form to another workspace (`FORM_PROMOTION_ENABLED`, docs/environments.md)

Environment-only switch (`config/form_promotion_settings.py`, tier T5, off by default, off in dev too until released;
`services/form_promotion/mode.py`, served as `formPromotionEnabled` by `GET /workspaces/{id}/permissions`). Off means 422
`form_promotion_disabled` on all four routes, from a router dependency that runs before the session, the body and any query;
nothing else is gated (public spec API, SDK, CLI, a stored `promotedFrom`). Rules to keep:

- Routes in `controllers/form_promotion_router.py` (`spec-file`, `promotion/targets`, `promotion/preview`, `promotion/apply`),
  logic in `services/form_promotion/service.py`; the pure normalising step is `normalise.py` (a table in
  `tests/app/form_promotion/test_normalise.py`). The document goes through `FormSpecWriter.create` / `replace`, so every check
  of the spec API holds in the target; the normaliser adds, never replaces, a check. Result: always a draft.
- Both sides are authorised for the same person (`_source_link`, `_target_permission`): `form.read` on the source form,
  `form.create` in the target workspace or `form.edit` on the target form; a target workspace the caller is not in is a 404
  (`effective_permissions` empty), a source that is restricted needs `authorize_copy_out_of_workspace` (Owner, Admin, creator) and
  gives a copy created with its mode in one write (`create_form(access_mode=...)`, `save_new_link_with_access_mode`). An API key's
  acting user is refused (`promotion_needs_session`). New routes that name a form in the body go in
  `tests/app/form_access/test_form_named_outside_path.py` REFERENCES and the route matrix (`route_table.py`).
- Apply: `Idempotency-Key` required (scope `promotion:{user}:{form}`, a 412 is not kept), both ETags back (412), `target_changed` 409
  unless `overwrite`, `retention_confirmation_required` 422 when copying the data protection settings would shorten a retention.
  Both audit entries (`FORM_COPIED_OUT` source, `FORM_PROMOTED` target) are written with `record_or_refuse` BEFORE the write, so
  the new form's id is chosen first (`create_form(form_id=...)`). Ids and counts only; the other workspace's ids are withheld
  from the audit reader.
- `workspace_forms.doc.settings.promoted_from` is staff-only: it is in `strip_internal_fields` (`PROMOTED_FROM_KEYS`), cleared in
  the two stubs of `form_service.py` and not in `SettingsPatchDto`; it is written only by `set_promoted_from` (row lock, advisory:
  a failure is logged and never fails a stored copy). `tests/app/form_promotion/test_promoted_from_private.py` pins what a
  respondent reaches. A new serializer of `WorkspaceFormSettings` has to be added there.
- An update onto an existing target checks the target's mode in the transaction of the write itself
  (`FormSpecWriter.replace(in_write=...)` -> `update_form_if_unchanged`, `_still_restricted`): the link is read there under a
  SHARE row lock (`lock_link_shared`), which `set_access_mode` waits for, so a restricted source never lands in a form opened
  meanwhile (no version tag covers the mode). While form access is on, `save()` of an existing link runs under the row lock and
  keeps the stored `promoted_from` and access mode (`_keeping_access_mode`); a new link starts without a mark, so settings
  arriving in an import cannot forge it. With access off `save()` stays one statement, so a stale read can write over a mark
  set meanwhile: the mark is advisory (it orders the picker and prompts "changed since the last copy"), so that is accepted. A refusal with a 5xx (the audit log down) or a
  429 is never stored under the Idempotency-Key (`_kept_for_key`): the same key can be sent again. The form file download is recorded
  with `export_channel` `file` (the Activity page words it as a download; a copy to a workspace has no channel).
- The report holds counts and question ids only: never a title, an address, a recipient or a secret (`notCarried`, `adjusted`).

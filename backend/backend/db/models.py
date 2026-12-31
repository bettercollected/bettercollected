"""One table per Mongo collection: typed spine columns + the ``doc`` body.

Spine columns are what the code filters, joins, sorts or requires unique on
(measured from the repositories); everything else stays inside ``doc``.
Indexes mirror the Mongo ``IndexModel``s plus the join keys.
``workspace_users`` per workspace+user is unique (0011), as is
``workspace_forms`` per workspace+form (0019); both migrations refuse while
duplicates exist.
"""

from __future__ import annotations

from sqlalchemy import CheckConstraint, ForeignKeyConstraint, Index, SmallInteger, Text, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import TIMESTAMP
from sqlalchemy.orm import Mapped, mapped_column

from backend.db.base import S, Base
from common.db import BaseRow, DeletionTombstoneMixin, MirrorWriteFailureMixin
from common.db.migrate import MigrationProgressMixin, StoreMigrationMixin

LEGACY_IDENTITY_WHERE = text(
    "anonymous_identity IS NOT NULL AND anonymous_identity NOT LIKE 'v2:%'"
)


class WorkspaceRow(Base, BaseRow):
    __tablename__ = "workspaces"
    workspace_name = S.text("workspace_name")
    custom_domain = S.text("custom_domain")
    owner_id = S.text("owner_id")
    is_default = S.bool("default", name="is_default")
    disabled = S.bool("disabled")
    custom_domain_verified = S.bool("custom_domain_verified")
    __table_args__ = (
        UniqueConstraint("workspace_name"),
        # a workspace without a domain stores null or "" (35 of 3212 in production)
        Index(
            "uq_workspaces_custom_domain",
            "custom_domain",
            unique=True,
            postgresql_where=text("custom_domain IS NOT NULL AND custom_domain <> ''"),
        ),
        Index(None, "owner_id"),
    )


class WorkspaceUserRow(Base, BaseRow):
    __tablename__ = "workspace_users"
    workspace_id = S.text("workspace_id")
    user_id = S.text("user_id")
    disabled = S.bool("disabled")
    __table_args__ = (
        # one membership per workspace and user (revision 0011)
        Index(
            "uq_workspace_users_workspace_user", "workspace_id", "user_id", unique=True
        ),
        Index(None, "user_id"),
    )


class WorkspaceInviteRow(Base, BaseRow):
    __tablename__ = "workspace_invites"
    workspace_id = S.text("workspace_id")
    email = S.text("email")
    invitation_token = S.text("invitation_token")
    invitation_status = S.text("invitation_status")
    role = S.text("role")
    expiry = S.int("expiry")
    __table_args__ = (
        UniqueConstraint("workspace_id", "email"),
        Index(None, "invitation_token"),
    )


class WorkspaceApiKeyRow(Base, BaseRow):
    __tablename__ = "workspace_api_keys"
    workspace_id = S.text("workspace_id")
    key_hash = S.text("key_hash")
    prefix = S.text("prefix")
    created_by = S.text("created_by")
    revoked = S.bool("revoked")
    __table_args__ = (UniqueConstraint("key_hash"), Index(None, "workspace_id"))


class WorkspaceDomainRow(Base, BaseRow):
    __tablename__ = "workspace_domains"
    workspace_id = S.text("workspace_id")
    domain = S.text("domain")
    status = S.text("status")
    verified_domain = S.text("verified_domain")
    last_checked_at = S.ts("last_checked_at")
    __table_args__ = (
        UniqueConstraint("workspace_id", "domain"),
        Index(None, "domain"),
        # a domain is verified by at most one workspace
        Index(
            "uq_workspace_domains_verified_domain",
            "verified_domain",
            unique=True,
            postgresql_where=text("verified_domain IS NOT NULL"),
        ),
        Index(None, "status", "last_checked_at"),
    )


class RegistrationServiceRow(Base, BaseRow):
    __tablename__ = "registration_services"
    workspace_id = S.text("workspace_id")
    name = S.text("name")
    kind = S.text("kind")
    __table_args__ = (UniqueConstraint("workspace_id", "name"),)


class FormRegistrationRow(Base, BaseRow):
    __tablename__ = "form_registrations"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    service_id = S.text("service_id")
    __table_args__ = (
        UniqueConstraint("workspace_id", "form_id"),
        Index(None, "service_id"),
    )


class RegistrationDeliveryRow(Base, BaseRow):
    __tablename__ = "registration_deliveries"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    response_id = S.text("response_id")
    registration_id = S.text("registration_id")
    status = S.text("status")
    __table_args__ = (
        # the idempotency key: one delivery per response and registration
        UniqueConstraint("registration_id", "response_id"),
        Index(None, "workspace_id", "form_id", "status"),
        Index(None, "response_id"),
        Index(None, "status", "created_at"),
    )


class SsoConnectionRow(Base, BaseRow):
    __tablename__ = "sso_connections"
    workspace_id = S.text("workspace_id")
    status = S.text("status")
    polis_client_id = S.text("polis_client_id")
    __table_args__ = (
        Index(None, "workspace_id", "status"),
        UniqueConstraint("polis_client_id"),
    )


class SsoUsedStateRow(Base, BaseRow):
    __tablename__ = "sso_used_states"
    nonce_hash = S.text("nonce_hash")
    expires_at = S.ts("expires_at")
    __table_args__ = (UniqueConstraint("nonce_hash"), Index(None, "expires_at"))


class WorkspaceAuditEventRow(Base, BaseRow):
    """Security events of a workspace (revision 0030): who got in through
    break-glass, one entry per request. Ids and route templates only."""

    __tablename__ = "workspace_audit_events"
    workspace_id = S.text("workspace_id")
    session_id = S.text("session_id")
    event = S.text("event")
    # the audit log page's filters (0038): the form, the actor and the person
    # it was done to
    form_id = S.text("form_id")
    user_id = S.text("user_id")
    target_user_id = S.text("target_user_id")
    __table_args__ = (
        Index(None, "workspace_id", "created_at"),
        # the daily purge
        Index(None, "created_at"),
        # the page's keyset (newest first), a form's activity, what a person
        # did and what was done to a person (0038)
        Index("ix_workspace_audit_events_keyset", "workspace_id", "created_at", "id"),
        Index(
            "ix_workspace_audit_events_form",
            "workspace_id",
            "form_id",
            "created_at",
            postgresql_where=text("form_id IS NOT NULL"),
        ),
        Index(
            "ix_workspace_audit_events_actor", "workspace_id", "user_id", "created_at"
        ),
        Index(
            "ix_workspace_audit_events_target",
            "workspace_id",
            "target_user_id",
            "created_at",
            postgresql_where=text("target_user_id IS NOT NULL"),
        ),
    )


class ScimDirectoryRow(Base, BaseRow):
    __tablename__ = "scim_directories"
    workspace_id = S.text("workspace_id")
    polis_directory_id = S.text("polis_directory_id")
    __table_args__ = (
        UniqueConstraint("workspace_id"),
        UniqueConstraint("polis_directory_id"),
    )


class ScimUserRow(Base, BaseRow):
    __tablename__ = "scim_users"
    directory_id = S.text("directory_id")
    workspace_id = S.text("workspace_id")
    polis_user_id = S.text("polis_user_id")
    email = S.text("email")
    # the account the record maps to (0039): what "is this person in a linked
    # group" is read by, on every access check while form-level access is on
    user_id = S.text("user_id")
    __table_args__ = (
        UniqueConstraint("directory_id", "polis_user_id"),
        Index(None, "workspace_id", "email"),
        Index("ix_scim_users_workspace_user", "workspace_id", "user_id"),
    )


class ScimGroupRow(Base, BaseRow):
    __tablename__ = "scim_groups"
    directory_id = S.text("directory_id")
    polis_group_id = S.text("polis_group_id")
    __table_args__ = (UniqueConstraint("directory_id", "polis_group_id"),)


class ScimGroupMemberRow(Base, BaseRow):
    __tablename__ = "scim_group_members"
    directory_id = S.text("directory_id")
    group_id = S.text("group_id")
    scim_user_id = S.text("scim_user_id")
    __table_args__ = (
        Index(None, "group_id"),
        Index(None, "scim_user_id"),
        Index(None, "directory_id"),
    )


class ScimGroupTeamLinkRow(Base, BaseRow):
    """The team a directory group feeds (revision 0039): one row per group
    (unique), any number per team. Kept out of ``scim_groups.doc`` so that
    saving a group document can never restore a link that was removed."""

    __tablename__ = "scim_group_team_links"
    group_id = S.text("group_id")
    team_id = S.text("team_id")
    workspace_id = S.text("workspace_id")
    __table_args__ = (
        UniqueConstraint("group_id"),
        Index(None, "team_id"),
        Index(None, "workspace_id"),
    )


class ScimEventRow(Base, BaseRow):
    __tablename__ = "scim_events"
    event_key = S.text("event_key")
    expires_at = S.ts("expires_at")
    __table_args__ = (UniqueConstraint("event_key"), Index(None, "expires_at"))


class BlacklistedRefreshTokenRow(Base, BaseRow):
    """No longer written or read: session revocation (``sessions``) replaced
    the refresh-token blacklist. Kept until a later release drops the table
    (migrations are expand-only)."""

    __tablename__ = "blacklisted_refresh_tokens"
    token = S.text("token")
    expiry = S.ts("expiry")
    __table_args__ = (Index(None, "token"), Index(None, "expiry"))


class SessionRow(Base, BaseRow):
    __tablename__ = "sessions"
    user_id = S.text("user_id")
    refresh_jti = S.text("refresh_jti")
    revoked_at = S.ts("revoked_at")
    expires_at = S.ts("expires_at")
    __table_args__ = (Index(None, "user_id", "revoked_at"), Index(None, "expires_at"))


class UserTagsRow(Base, BaseRow):
    __tablename__ = "user_tags"
    user_id = S.text("user_id")
    __table_args__ = (Index(None, "user_id"),)


class FormRow(Base, BaseRow):
    __tablename__ = "forms"
    form_id = S.text("form_id")
    imported_form_id = S.text("imported_form_id")
    title = S.text("title")
    type = S.text("type")
    builder_version = S.text("builder_version")
    provider = S.text("settings", "provider")
    custom_url = S.text("settings", "custom_url")
    published_at = S.ts("published_at")
    __table_args__ = (
        UniqueConstraint("form_id"),
        Index(None, "imported_form_id"),
        Index(None, "custom_url"),
    )


class FormVersionRow(Base, BaseRow):
    __tablename__ = "form_versions"
    form_id = S.text("form_id")
    version = S.int("version")
    imported_form_id = S.text("imported_form_id")
    __table_args__ = (UniqueConstraint("form_id", "version"),)


class FormTemplateRow(Base, BaseRow):
    __tablename__ = "form_templates"
    workspace_id = S.text("workspace_id")
    category = S.text("category")
    created_by = S.text("created_by")
    imported_from = S.text("imported_from")
    type = S.text("type")
    __table_args__ = (Index(None, "workspace_id"), Index(None, "category"))


class WorkspaceFormRow(Base, BaseRow):
    __tablename__ = "workspace_forms"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    user_id = S.text("user_id")
    custom_url = S.text("settings", "custom_url")
    private = S.bool("settings", "private")
    hidden = S.bool("settings", "hidden")
    pinned = S.bool("settings", "pinned")
    __table_args__ = (
        # one link per workspace and form (revision 0019)
        Index(
            "uq_workspace_forms_workspace_form", "workspace_id", "form_id", unique=True
        ),
        Index(None, "form_id"),
        Index("ix_workspace_forms_workspace_custom_url", "workspace_id", "custom_url"),
    )


class FormImportRow(Base, BaseRow):
    __tablename__ = "form_imports"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    status = S.text("status")
    sha256 = S.text("sha256")
    # created_at is the base row's column (set on insert), which the daily limit reads
    __table_args__ = (
        Index(None, "workspace_id", "created_at"),
        Index(None, "form_id"),
    )


class MediaLibraryRow(Base, BaseRow):
    __tablename__ = "media_libraries"
    workspace_id = S.text("workspace_id")
    media_id = S.text("media_id")
    media_name = S.text("media_name")
    media_type = S.text("media_type")
    s3_key = S.text("s3_key")
    __table_args__ = (
        Index(None, "workspace_id"),
        Index("ix_media_libraries_workspace_media", "workspace_id", "media_id"),
    )


class WorkspaceConsentRow(Base, BaseRow):
    __tablename__ = "workspace_consent"
    workspace_id = S.text("workspace_id")
    __table_args__ = (Index(None, "workspace_id"),)


class SchedulerFormConfigRow(Base, BaseRow):
    __tablename__ = "scheduler_form_configs"
    form_id = S.text("form_id")
    workspace_id = S.text("workspace_id")
    provider = S.text("provider")
    imported_at = S.ts("imported_at")
    __table_args__ = (Index(None, "form_id"), Index(None, "workspace_id"))


class FormResponseRow(Base, BaseRow):
    __tablename__ = "form_responses"
    form_id = S.text("form_id")
    response_id = S.text("response_id")
    submission_uuid = S.text("submission_uuid")
    provider = S.text("provider")
    data_owner_identifier = S.text("dataOwnerIdentifier", name="data_owner_identifier")
    anonymous_identity = S.text("anonymous_identity")
    form_version = S.int("form_version")
    expiration = S.text("expiration")
    expiration_type = S.text("expiration_type")
    state = S.text("state")
    # AI insights read only responses whose page showed the notice (0014)
    ai_notice_provider_name = S.text("ai_notice_provider_name")
    ai_notice_shown_at = S.ts("ai_notice_shown_at")
    # the workspace it was collected in or imported into (0015, #768)
    workspace_id = S.text("workspace_id")
    __table_args__ = (
        # one copy of a provider response per workspace (0015, #768); rows
        # stored before workspace_id existed count as one more "workspace"
        Index(
            "uq_form_responses_response_workspace",
            "response_id",
            "workspace_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
            postgresql_where=text("response_id IS NOT NULL"),
        ),
        Index("ix_form_responses_form_created", "form_id", "created_at"),
        Index(
            "ix_form_responses_workspace_form_created",
            "workspace_id",
            "form_id",
            "created_at",
        ),
        Index(None, "submission_uuid"),
        Index(None, "data_owner_identifier"),
        Index(None, "anonymous_identity"),
        # the stored identities that are not v2 yet (0022): the conversion pass
        # and its counts read only these, so a start that finds none is cheap
        Index(
            "ix_form_responses_legacy_identity",
            "id",
            postgresql_where=LEGACY_IDENTITY_WHERE,
        ),
        Index(None, "expiration"),
        # the staff responses list sorted by form version (0025)
        Index(
            "ix_form_responses_list_version",
            "form_id",
            text("(coalesce(form_version, 0))"),
            "created_at",
            "id",
            postgresql_where=text("doc ? 'answers'"),
        ),
    )


class ResponseRevisionRow(Base, BaseRow):
    """One entry of the revision log of a response (revision 0032): an edit
    by staff or by the respondent, with the previous values sealed. Deleted
    with the response row (``ON DELETE CASCADE``), whatever deletes it."""

    __tablename__ = "response_revisions"
    response_pk = S.text("response_pk")
    form_id = S.text("form_id")
    workspace_id = S.text("workspace_id")
    actor_id = S.text("actor_id")
    seq = S.int("seq")
    __table_args__ = (
        ForeignKeyConstraint(
            ["response_pk"],
            ["app.form_responses.id"],
            name="fk_response_revisions_response_pk_form_responses",
            ondelete="CASCADE",
        ),
        Index("uq_response_revisions_response_seq", "response_pk", "seq", unique=True),
        Index(None, "actor_id"),
        Index(None, "form_id"),
    )


class ResponseDeletionRequestRow(Base, BaseRow):
    __tablename__ = "responses_deletion_requests"
    form_id = S.text("form_id")
    response_id = S.text("response_id")
    provider = S.text("provider")
    status = S.text("status")
    data_owner_identifier = S.text("dataOwnerIdentifier", name="data_owner_identifier")
    anonymous_identity = S.text("anonymous_identity")
    workspace_id = S.text("workspace_id")  # of the response (0015, #768)
    __table_args__ = (
        # one request per response, provider and workspace (0020): Mongo's
        # unique index treats a missing provider or workspace as one value
        # (null); NULLS NOT DISTINCT keeps that
        Index(
            "uq_deletion_requests_form_response_provider_workspace",
            "form_id",
            "response_id",
            "provider",
            "workspace_id",
            unique=True,
            postgresql_nulls_not_distinct=True,
        ),
        Index(None, "status"),
        # the list's per-row request lookup and its status filter (0025)
        Index("ix_deletion_requests_response", "response_id"),
        Index(
            "ix_deletion_requests_legacy_identity",
            "id",
            postgresql_where=LEGACY_IDENTITY_WHERE,
        ),
    )


class WorkspaceResponderRow(Base, BaseRow):
    __tablename__ = "workspace_responder"
    workspace_id = S.text("workspace_id")
    user_id = S.text("user_id")
    email = S.text("email")
    __table_args__ = (
        Index("ix_workspace_responder_workspace_email", "workspace_id", "email"),
    )


class WorkspaceTagRow(Base, BaseRow):
    __tablename__ = "workspace_tags"
    workspace_id = S.text("workspace_id")
    title = S.text("title")
    __table_args__ = (Index(None, "workspace_id"),)


class ResponderGroupRow(Base, BaseRow):
    __tablename__ = "responder_group"
    workspace_id = S.text("workspace_id")
    name = S.text("name")
    __table_args__ = (Index(None, "workspace_id"),)


class ResponderGroupFormRow(Base, BaseRow):
    __tablename__ = "responder_group_form"
    group_id = S.text("group_id")
    form_id = S.text("form_id")
    role = S.text("role")
    __table_args__ = (Index(None, "group_id"), Index(None, "form_id"))


class ResponderGroupMemberRow(Base, BaseRow):
    __tablename__ = "responder_group_member"
    group_id = S.text("group_id")
    identifier = S.text("identifier")
    identifier_type = S.text("identifierType", name="identifier_type")
    __table_args__ = (
        Index("ix_responder_group_member_group_identifier", "group_id", "identifier"),
    )


class ActionRow(Base, BaseRow):
    __tablename__ = "actions"
    name = S.text("name")
    created_by = S.text("created_by")
    type = S.text("type")
    predefined = S.bool("predefined")
    __table_args__ = (Index(None, "created_by"), Index(None, "name"))


class WorkspaceActionRow(Base, BaseRow):
    __tablename__ = "workspace_actions"
    workspace_id = S.text("workspace_id")
    action_id = S.text("action_id")
    __table_args__ = (
        Index("ix_workspace_actions_workspace_action", "workspace_id", "action_id"),
    )


class AiPreferenceMemoryRow(Base, BaseRow):
    __tablename__ = "ai_preference_memories"
    workspace_id = S.text("workspace_id")
    user_id = S.text("user_id")
    __table_args__ = (
        # one memory per workspace and user, as Mongo's workspace_user_unique (0018)
        Index(
            "uq_ai_preference_memories_workspace_user",
            "workspace_id",
            "user_id",
            unique=True,
        ),
    )


class FormAiSessionRow(Base, BaseRow):
    __tablename__ = "form_ai_sessions"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    user_id = S.text("user_id")
    provider = S.text("provider")
    __table_args__ = (
        Index(
            "ix_form_ai_sessions_workspace_form_user",
            "workspace_id",
            "form_id",
            "user_id",
        ),
    )


class FormAiInsightRow(Base, BaseRow):
    __tablename__ = "form_ai_insights"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    generated_at = S.ts("generated_at")
    __table_args__ = (
        Index("ix_form_ai_insights_workspace_form", "workspace_id", "form_id"),
    )


class WorkspaceAiProfileRow(Base, BaseRow):
    __tablename__ = "workspace_ai_profiles"
    workspace_id = S.text("workspace_id")
    __table_args__ = (UniqueConstraint("workspace_id"),)


class McpAuditLogRow(Base, BaseRow):
    __tablename__ = "mcp_audit_logs"
    workspace_id = S.text("workspace_id")
    key_id = S.text("key_id")
    tool = S.text("tool")
    ok = S.bool("ok")
    at = S.ts("at")
    __table_args__ = (Index("ix_mcp_audit_logs_workspace_at", "workspace_id", "at"),)


class CreateFormPromptRow(Base, BaseRow):
    __tablename__ = "create_form_prompts"
    form_id = S.text("form_id")
    __table_args__ = (Index(None, "form_id"),)


class FormFlowEventRow(Base, BaseRow):
    __tablename__ = "form_flow_events"
    form_id = S.text("form_id")
    session_id = S.text("session_id")
    from_page = S.text("from_page")
    to_page = S.text("to_page")
    __table_args__ = (
        Index(None, "form_id"),
        Index(None, "session_id"),
        Index(None, "created_at"),
    )


class CaptchaDailyCountRow(Base, BaseRow):
    """One outcome of the automatic spam check on one UTC day for one form and
    purpose, counted (revision 0041). Counts only, never a person."""

    __tablename__ = "captcha_daily_counts"
    day = S.text("day")
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    __table_args__ = (
        # a workspace's or a form's counts over a range of days
        Index(None, "workspace_id", "day"),
        Index(None, "form_id", "day"),
        # the retention sweep
        Index(None, "day"),
    )


class RateLimitCounterRow(Base, BaseRow):
    __tablename__ = "rate_limit_counters"
    expires_at = S.ts("expires_at")
    __table_args__ = (Index(None, "expires_at"),)


class ApiIdempotencyKeyRow(Base, BaseRow):
    __tablename__ = "api_idempotency_keys"
    expires_at = S.ts("expires_at")
    __table_args__ = (Index(None, "expires_at"),)


class AllowedOriginRow(Base, BaseRow):
    __tablename__ = "allowed_origins"
    origin = S.text("origin")
    __table_args__ = (Index(None, "origin"),)


class FormPluginConfigRow(Base, BaseRow):
    __tablename__ = "forms_plugin_configs"
    provider_name = S.text("provider_name")
    enabled = S.bool("enabled")
    __table_args__ = (Index(None, "provider_name"),)


class CouponCodeRow(Base, BaseRow):
    __tablename__ = "coupon_codes"
    code = S.text("code")
    status = S.text("status")
    used_by = S.text("used_by")
    __table_args__ = (UniqueConstraint("code"),)


class PriceSuggestionRow(Base, BaseRow):
    __tablename__ = "price_suggestion"
    user_id = S.text("user_id")
    email = S.text("email")
    __table_args__ = (Index(None, "user_id"),)


class UserFeedbackRow(Base, BaseRow):
    __tablename__ = "user_feedback"


class MirrorWriteFailure(Base, MirrorWriteFailureMixin):
    __tablename__ = "mirror_write_failures"


ROW_MODELS = [cls for cls in Base.__subclasses__() if issubclass(cls, BaseRow)]


class MigrationProgress(Base, MigrationProgressMixin):
    """Checkpoints of the Mongo → Postgres backfill (python -m <service>.migrate)."""

    __tablename__ = "migration_progress"


class StoreMigration(Base, StoreMigrationMixin):
    """The "migration verified" marker and per-group verify records
    (common.db.marker); written only by a clean ``verify``."""

    __tablename__ = "store_migration"


class DeletionTombstone(Base, DeletionTombstoneMixin):
    """Ids deleted from this schema's tables, kept so that reconcile never
    copies a deleted record back (common.db.tombstones). Ids only."""

    __tablename__ = "deletion_tombstones"


class RespondentIdentityKeyCheck(Base):
    """The one row that says which key converted the stored respondent
    identities (0022): ``check_value`` is HMAC-SHA256(key, a fixed label), never
    the key and not usable to match anyone (backend.identity_rekey)."""

    __tablename__ = "respondent_identity_key_check"
    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    check_value: Mapped[str] = mapped_column(Text, nullable=False)
    created_at = mapped_column(
        TIMESTAMP(timezone=True), nullable=False, server_default=text("now()")
    )
    __table_args__ = (CheckConstraint("id = 1", name="ck_respondent_identity_key_check_one_row"),)


class FormWebhookRow(Base, BaseRow):
    __tablename__ = "form_webhooks"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    # the workspace destination it sends to (revision 0043)
    destination_id = S.text("destination_id")
    __table_args__ = (
        Index(None, "workspace_id", "form_id"),
        Index(None, "destination_id"),
    )


class WebhookDestinationRow(Base, BaseRow):
    __tablename__ = "workspace_webhook_destinations"
    workspace_id = S.text("workspace_id")
    name_key = S.text("name_key")
    __table_args__ = (
        # a destination name once per workspace (revision 0043)
        Index(
            "uq_workspace_webhook_destinations_name",
            "workspace_id",
            "name_key",
            unique=True,
        ),
    )


class FormEmailActionRow(Base, BaseRow):
    __tablename__ = "form_email_actions"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    __table_args__ = (Index(None, "workspace_id", "form_id"),)


class WorkspaceOptionListRow(Base, BaseRow):
    __tablename__ = "workspace_option_lists"
    workspace_id = S.text("workspace_id")
    name_key = S.text("name_key")
    __table_args__ = (
        # a list name once per workspace (revision 0031)
        Index("uq_workspace_option_lists_name", "workspace_id", "name_key", unique=True),
    )


class WorkspaceLibrarySectionRow(Base, BaseRow):
    __tablename__ = "workspace_library_sections"
    workspace_id = S.text("workspace_id")
    name_key = S.text("name_key")
    __table_args__ = (
        # a section name once per workspace (revision 0034)
        Index("uq_workspace_library_sections_name", "workspace_id", "name_key", unique=True),
    )


class OptionSourceErasureRow(Base, BaseRow):
    __tablename__ = "option_source_erasures"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    __table_args__ = (Index(None, "workspace_id", "form_id"),)


class ActionLogRow(Base, BaseRow):
    __tablename__ = "action_logs"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    action_id = S.text("action_id")
    response_id = S.text("response_id")
    status = S.text("status")
    # ``webhook`` or ``email`` (revision 0026): each kind's sweep and list read
    # only its own rows
    action_type = S.text("action_type")
    __table_args__ = (
        # the idempotency key of a submission run: one per action and response
        # (a test run has no response id: NULLs never collide)
        UniqueConstraint("action_id", "response_id"),
        Index(None, "workspace_id", "form_id", "created_at"),
        Index(None, "status", "created_at"),
        Index(None, "response_id"),
        Index(None, "created_at"),
    )


class WebhookAuditRow(Base, BaseRow):
    __tablename__ = "webhook_audit_entries"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    webhook_id = S.text("webhook_id")
    __table_args__ = (Index(None, "workspace_id", "form_id", "created_at"),)


class FormDraftRow(Base, BaseRow):
    __tablename__ = "form_drafts"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    owner_id = S.text("owner_id")
    email_key = S.text("email_key")
    expires_at = S.ts("expires_at")
    __table_args__ = (
        # one draft per account and form
        Index(
            "uq_form_drafts_owner",
            "workspace_id",
            "form_id",
            "owner_id",
            unique=True,
            postgresql_where=text("owner_id IS NOT NULL"),
        ),
        Index(None, "workspace_id", "form_id"),
        Index(None, "form_id", "email_key"),
        Index(None, "owner_id"),
        Index(None, "expires_at"),
    )


class ResponseExportRow(Base, BaseRow):
    __tablename__ = "response_exports"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    actor_id = S.text("actor_id")
    status = S.text("status")
    __table_args__ = (
        Index(None, "workspace_id", "form_id", "created_at"),
        Index(None, "actor_id", "form_id", "created_at"),
        Index(None, "status", "created_at"),
        Index(None, "form_id"),
        # one export in flight or waiting to be fetched per requester and form:
        # the check and the insert of a request cannot race past each other
        Index(
            "uq_response_exports_one_open",
            "workspace_id",
            "form_id",
            "actor_id",
            unique=True,
            postgresql_where=text("status IN ('queued', 'running', 'ready')"),
        ),
    )


class ResponseExportChunkRow(Base, BaseRow):
    __tablename__ = "response_export_chunks"
    export_id = S.text("export_id")
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    chunk_index = S.int("index", name="chunk_index")
    __table_args__ = (
        UniqueConstraint("export_id", "chunk_index"),
        Index(None, "workspace_id", "form_id"),
        Index(None, "form_id"),
    )


class ResponseImportRow(Base, BaseRow):
    __tablename__ = "response_imports"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    actor_id = S.text("actor_id")
    status = S.text("status")
    __table_args__ = (
        Index(None, "workspace_id", "form_id", "created_at"),
        Index(None, "status", "created_at"),
        Index(None, "form_id"),
        # one import being checked, queued or run per form: the check and the
        # insert of a request cannot race past each other
        Index(
            "uq_response_imports_one_busy",
            "workspace_id",
            "form_id",
            unique=True,
            postgresql_where=text("status IN ('checking', 'queued', 'running')"),
        ),
    )


class ResponseImportFileRow(Base, BaseRow):
    __tablename__ = "response_import_files"
    import_id = S.text("import_id")
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    __table_args__ = (
        UniqueConstraint("import_id"),
        Index(None, "workspace_id", "form_id"),
        Index(None, "form_id"),
    )


class UserTotpFactorRow(Base, BaseRow):
    """The authenticator-app factor of an account (revision 0035): at most one
    confirmed and one pending per user. The secret is sealed inside ``doc``."""

    __tablename__ = "user_totp_factors"
    user_id = S.text("user_id")
    state = S.text("state")
    __table_args__ = (
        Index(
            "uq_user_totp_factors_confirmed",
            "user_id",
            unique=True,
            postgresql_where=text("state = 'confirmed'"),
        ),
        Index(
            "uq_user_totp_factors_pending",
            "user_id",
            unique=True,
            postgresql_where=text("state = 'pending'"),
        ),
        # the purge of pending factors
        Index(None, "created_at"),
    )


class MemberGroupRow(Base, BaseRow):
    """A team of a workspace's members (revision 0037). Names are unique per
    workspace by ``name_key`` (trimmed, case-folded)."""

    __tablename__ = "member_groups"
    workspace_id = S.text("workspace_id")
    name_key = S.text("name_key")
    __table_args__ = (
        UniqueConstraint("workspace_id", "name_key"),
        Index(None, "workspace_id"),
    )


class MemberGroupMemberRow(Base, BaseRow):
    """A member of a manual team (revision 0037); the id is derived from the
    pair, so one row per (team, user)."""

    __tablename__ = "member_group_members"
    group_id = S.text("group_id")
    workspace_id = S.text("workspace_id")
    user_id = S.text("user_id")
    __table_args__ = (
        UniqueConstraint("group_id", "user_id"),
        Index(None, "workspace_id", "user_id"),
    )


class FormAccessGrantRow(Base, BaseRow):
    """A role on one form for a person or a team (revision 0037).
    ``subject_type`` is free text (``user``, ``group``; later ``key``)."""

    __tablename__ = "form_access_grants"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    subject_type = S.text("subject_type")
    subject_id = S.text("subject_id")
    __table_args__ = (
        # one grant per subject on a form of a workspace (a form can be linked
        # into two workspaces; grants never reach across them)
        UniqueConstraint(
            "workspace_id",
            "form_id",
            "subject_type",
            "subject_id",
            name="uq_form_access_grants_subject",
        ),
        Index(None, "workspace_id", "subject_type", "subject_id"),
        Index(None, "form_id"),
    )


class FormReportViewRow(Base, BaseRow):
    """A saved view of a form's report (revision 0040): ``scope`` is ``private``
    (its owner's alone) or ``form`` (everyone who may open the form's report)."""

    __tablename__ = "form_report_views"
    workspace_id = S.text("workspace_id")
    form_id = S.text("form_id")
    owner_id = S.text("owner_id")
    scope = S.text("scope")
    __table_args__ = (
        Index(None, "workspace_id", "form_id"),
        Index(None, "owner_id"),
    )


class UserRecoveryCodeRow(Base, BaseRow):
    """One recovery code of a factor (revision 0035): only its hash is stored."""

    __tablename__ = "user_recovery_codes"
    factor_id = S.text("factor_id")
    user_id = S.text("user_id")
    code_hash = S.text("code_hash")
    __table_args__ = (
        UniqueConstraint("code_hash"),
        Index(None, "user_id"),
        Index(None, "factor_id"),
    )


# -- OAuth sign-in for the MCP server (revision 0042, docs/mcp-oauth-design.md) --
class OAuthClientRow(Base, BaseRow):
    """A DCR registration or a cached CIMD metadata document."""

    __tablename__ = "oauth_clients"
    client_id = S.text("client_id")
    __table_args__ = (UniqueConstraint("client_id"),)


class OAuthRequestRow(Base, BaseRow):
    """An authorization request waiting on the consent page (10 minutes)."""

    __tablename__ = "oauth_requests"
    expires_at = S.ts("expires_at")
    __table_args__ = (Index(None, "expires_at"),)


class OAuthGrantRow(Base, BaseRow):
    """One person's consent for one client in one workspace."""

    __tablename__ = "oauth_grants"
    user_id = S.text("user_id")
    workspace_id = S.text("workspace_id")
    client_id = S.text("client_id")
    expires_at = S.ts("expires_at")
    revoked_at = S.ts("revoked_at")
    __table_args__ = (
        Index(None, "user_id", "workspace_id"),
        Index(None, "workspace_id"),
        # the purge of ended grants
        Index(None, "expires_at"),
        # one unrevoked grant per person, workspace and client
        Index(
            "uq_oauth_grants_live",
            "user_id",
            "workspace_id",
            "client_id",
            unique=True,
            postgresql_where=text("revoked_at IS NULL"),
        ),
    )


class OAuthCodeRow(Base, BaseRow):
    """An authorization code (only its hash)."""

    __tablename__ = "oauth_codes"
    code_hash = S.text("code_hash")
    grant_id = S.text("grant_id")
    expires_at = S.ts("expires_at")
    __table_args__ = (
        UniqueConstraint("code_hash"),
        Index(None, "grant_id"),
        Index(None, "expires_at"),
    )


class OAuthTokenRow(Base, BaseRow):
    """An access or refresh token (only its hash)."""

    __tablename__ = "oauth_tokens"
    token_hash = S.text("token_hash")
    grant_id = S.text("grant_id")
    kind = S.text("kind")
    expires_at = S.ts("expires_at")
    __table_args__ = (
        UniqueConstraint("token_hash"),
        Index(None, "grant_id"),
        Index(None, "expires_at"),
    )

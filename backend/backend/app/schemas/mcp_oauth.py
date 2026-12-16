"""OAuth sign-in for the MCP server (docs/mcp-oauth-design.md): the records of
revision 0042.

A **grant** is one person's consent for one client in one workspace, with the
scopes they granted. Codes and tokens hang off it; revoking the grant ends all
of them at once (a token is only accepted while its grant is live). Codes and
tokens are stored as the SHA-256 of their value, never the value.

Postgres only: never in Mongo, nothing to import.
"""

import datetime as dt
from typing import List, Optional

from common.records import Record, RecordId
from pydantic import Field, field_validator

# how a client is known
CLIENT_CIMD = "cimd"  # client_id is the https URL of its metadata document
CLIENT_DCR = "dcr"  # registered through /register

# token kinds
ACCESS = "access"
REFRESH = "refresh"

# why a grant was revoked (``OAuthGrantDocument.revoked_reason``)
REVOKED_BY_USER = "revoked_by_user"
REVOKED_BY_ADMIN = "revoked_by_admin"
REVOKED_REFRESH_REUSE = "refresh_token_reuse"
REVOKED_CODE_REUSE = "code_reuse"
REVOKED_MEMBER_REMOVED = "member_removed"
REVOKED_ACCOUNT_DELETED = "account_deleted"
REVOKED_WORKSPACE_DELETED = "workspace_deleted"
REVOKED_SSO_REQUIRED = "sso_required"
REVOKED_MFA_REQUIRED = "mfa_required"
# reached its longest life unrevoked, and replaced by a new consent
REVOKED_EXPIRED = "expired"
# the workspace now lets only admins connect AI apps, or none
REVOKED_APPS_RESTRICTED = "apps_restricted"
REVOKED_APPS_OFF = "apps_off"


def _aware(value: Optional[dt.datetime]) -> Optional[dt.datetime]:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=dt.timezone.utc)
    return value


class OAuthClientDocument(Record):
    """A client the authorization server knows: a DCR registration, or the
    cached metadata document of a CIMD client (refetched after
    ``cache_until``)."""

    client_id: str
    kind: str
    name: str
    redirect_uris: List[str] = []
    cache_until: Optional[dt.datetime] = None
    last_used_at: Optional[dt.datetime] = None

    @field_validator("cache_until", "last_used_at", mode="after")
    @classmethod
    def _utc(cls, value):
        return _aware(value)

    class Settings:
        name = "oauth_clients"


class OAuthRequestDocument(Record):
    """An authorization request waiting on the consent page: validated by
    ``/authorize``, used once by the decision, bound to the browser session
    that opened it. ``csrf_hash`` is the SHA-256 of the consent form's
    token."""

    client_id: str
    redirect_uri: str
    code_challenge: str
    resource: str
    scopes: List[str] = []
    state: Optional[str] = None
    session_id: Optional[str] = None
    csrf_hash: str = Field(default="", repr=False)
    expires_at: dt.datetime
    used_at: Optional[dt.datetime] = None

    @field_validator("expires_at", "used_at", mode="after")
    @classmethod
    def _utc(cls, value):
        return _aware(value)

    class Settings:
        name = "oauth_requests"


class OAuthGrantDocument(Record):
    """One person's consent for one client in one workspace. What "Connected
    apps" lists and revokes. ``expires_at`` is the longest the connection
    lasts (``MCP_OAUTH_REFRESH_MAX_DAYS``) before the person signs in again."""

    user_id: str
    workspace_id: RecordId
    client_id: str
    client_name: str
    scopes: List[str] = []
    resource: str
    # the person acknowledged that the client reads every answer (#715)
    responses_read_acknowledged_at: Optional[dt.datetime] = None
    expires_at: dt.datetime
    last_used_at: Optional[dt.datetime] = None
    revoked_at: Optional[dt.datetime] = None
    revoked_reason: Optional[str] = None

    @field_validator(
        "responses_read_acknowledged_at",
        "expires_at",
        "last_used_at",
        "revoked_at",
        mode="after",
    )
    @classmethod
    def _utc(cls, value):
        return _aware(value)

    class Settings:
        name = "oauth_grants"


class OAuthCodeDocument(Record):
    """An authorization code: single use, short lived, bound to its grant,
    client, redirect URI, PKCE challenge (S256) and resource."""

    code_hash: str = Field(repr=False)
    grant_id: str
    client_id: str
    redirect_uri: str
    code_challenge: str
    resource: str
    expires_at: dt.datetime
    used_at: Optional[dt.datetime] = None

    @field_validator("expires_at", "used_at", mode="after")
    @classmethod
    def _utc(cls, value):
        return _aware(value)

    class Settings:
        name = "oauth_codes"


class OAuthTokenDocument(Record):
    """An access or refresh token of a grant.

    A refresh token is used once: using it sets ``rotated_at`` and
    ``successor_id`` (the new refresh token). For ``MCP_OAUTH_REFRESH_GRACE_
    SECONDS`` after that, presenting it again returns the same new pair
    (``successor_sealed``: the pair, encrypted with a key derived from this
    token's own value, which only its holder has); after that, presenting it
    revokes the grant."""

    token_hash: str = Field(repr=False)
    grant_id: str
    client_id: str
    kind: str
    expires_at: dt.datetime
    revoked_at: Optional[dt.datetime] = None
    # refresh tokens only
    parent_id: Optional[str] = None
    rotated_at: Optional[dt.datetime] = None
    successor_id: Optional[str] = None
    successor_sealed: Optional[str] = Field(default=None, repr=False)
    grace_until: Optional[dt.datetime] = None

    @field_validator(
        "expires_at", "revoked_at", "rotated_at", "grace_until", mode="after"
    )
    @classmethod
    def _utc(cls, value):
        return _aware(value)

    class Settings:
        name = "oauth_tokens"

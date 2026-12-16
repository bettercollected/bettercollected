"""Workspace single sign-on administration (docs/sso.md).

Viewing the settings and testing a connection need ``security.manage``
(Owner, Admin). Everything that changes the configuration (connections,
"SSO required", the default role) is **owners only** (every owner alike): an
enabled connection decides who every address on the workspace's verified
domains is, the owners' own accounts included, so an Admin must not be able
to point it at an identity provider they control.
Connections are created in Ory Polis through its admin API; we keep a
reference (``sso_connections``). The workspace's SSO settings (SSO required,
default role) live on the workspace document.
"""

import datetime as dt
import json
import re
from http import HTTPStatus
from typing import List, Optional

from common.records import RecordId
from common.constants import MESSAGE_NOT_FOUND
from common.models.user import User
from common.settings import sso_requirements
from loguru import logger
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from pydantic.alias_generators import to_camel

from backend.app.exceptions import HTTPException
from backend.app.models.enum.permission import Permission
from backend.app.models.enum.workspace_roles import (
    canonical_role,
    is_owner_membership,
)
from backend.app.repositories.postgres.identity import (
    SsoConnectionExists,
    PostgresSsoConnectionRepository,
    PostgresWorkspaceRepository,
    PostgresWorkspaceUserRepository,
)
from backend.app.schemas.mcp_oauth import REVOKED_SSO_REQUIRED
from backend.app.schemas.sso_connection import (
    SsoConnectionDocument,
    SsoConnectionStatus,
    SsoConnectionType,
)
from backend.app.schemas.workspace_audit_event import (
    SSO_CONNECTION_CREATED,
    SSO_CONNECTION_DELETED,
    SSO_CONNECTION_DISABLED,
    SSO_CONNECTION_ENABLED,
    SSO_DEFAULT_ROLE_CHANGED,
    SSO_REQUIRED_CHANGED,
)
from backend.app.services.authorization_service import AuthorizationService
from backend.app.services.domains.names import display_domain, domain_of
from backend.app.services.form_access import audit
from backend.app.services.internal_auth import auth_service_headers
from backend.app.services.session_service import RevokeReason, SessionService
from backend.app.services.sso.polis_client import (
    PolisAdminClient,
    PolisError,
    PolisUnavailable,
)
from backend.app.services.sso.policy import (
    SsoPolicyService,
    assignable_sso_roles,
    default_sso_role,
)
from backend.app.services.sso.url_guard import (
    Resolver,
    UnsafeUrl,
    check_public_https_url,
    fetch_public,
)
from backend.app.services.workspace_domain_service import WorkspaceDomainService
from backend.config import settings

MAX_METADATA_BYTES = 512 * 1024
# a deleted workspace's connections still not released after this many days
# are logged as an error at every retry
RELEASE_OVERDUE_DAYS = 7
OIDC_ENDPOINTS = (
    "issuer",
    "authorization_endpoint",
    "token_endpoint",
    "userinfo_endpoint",
    "jwks_uri",
)


class _CamelModel(BaseModel):
    model_config = ConfigDict(populate_by_name=True, alias_generator=to_camel)


class CreateSsoConnectionDto(_CamelModel):
    type: SsoConnectionType
    name: Optional[str] = Field(None, max_length=100)
    # SAML: the IdP's metadata, as XML or a URL Polis fetches it from
    metadata_xml: Optional[str] = Field(None, max_length=MAX_METADATA_BYTES)
    metadata_url: Optional[str] = Field(None, max_length=2048)
    # OIDC: the IdP's discovery URL and the client registered there
    discovery_url: Optional[str] = Field(None, max_length=2048)
    client_id: Optional[str] = Field(None, max_length=512)
    # SecretStr: never printed by a repr, a log line or a validation error
    client_secret: Optional[SecretStr] = None


class UpdateSsoSettingsDto(_CamelModel):
    sso_required: Optional[bool] = None
    default_role: Optional[str] = Field(None, max_length=64)
    # with sso_required switched on: sign out the members on the SSO domains
    # (their sessions from before the requirement); the owners and the
    # caller's own session are kept
    revoke_sessions: bool = False
    # the owner's own session would be refused once the requirement is on
    # (a non-SSO, non-email-code session on an SSO domain) and they confirmed
    # that (docs/sso.md); without it the save is refused with 409
    # ``sso_lockout_unconfirmed``
    confirm_lockout: bool = False


class SsoConnectionDto(_CamelModel):
    id: str
    type: str
    name: str
    status: str
    idp_entity_id: Optional[str] = None
    metadata_url: Optional[str] = None
    oidc_discovery_url: Optional[str] = None
    oidc_client_id: Optional[str] = None
    created_at: Optional[dt.datetime] = None
    created_by: Optional[str] = None
    enabled_at: Optional[dt.datetime] = None
    tested: bool = False
    tested_at: Optional[dt.datetime] = None
    last_test_at: Optional[dt.datetime] = None
    last_test_error: Optional[str] = None
    last_test_domain: Optional[str] = None
    last_test_claims: Optional[List[str]] = None

    @classmethod
    def of(cls, c: SsoConnectionDocument) -> "SsoConnectionDto":
        return cls(
            id=str(c.id),
            type=c.type.value,
            name=c.name,
            status=c.status.value,
            idp_entity_id=c.idp_entity_id,
            metadata_url=c.metadata_url,
            oidc_discovery_url=c.oidc_discovery_url,
            oidc_client_id=c.oidc_client_id,
            created_at=c.created_at,
            created_by=c.created_by,
            enabled_at=c.enabled_at,
            tested=c.is_tested,
            tested_at=c.tested_at,
            last_test_at=c.last_test_at,
            last_test_error=c.last_test_error,
            last_test_domain=(
                display_domain(c.last_test_domain) if c.last_test_domain else None
            ),
            last_test_claims=c.last_test_claims,
        )


class ServiceProviderDto(_CamelModel):
    """What the customer enters at their identity provider."""

    acs_url: str
    entity_id: str
    sp_metadata_url: str
    oidc_redirect_uri: str


class SsoApiKeyDto(_CamelModel):
    """An API key shown to the owners for review when the workspace requires
    single sign-on: keys are machine credentials and stay valid (docs/sso.md),
    so the owner has to see them. No secret, ever: ids and labels only."""

    id: str
    name: str
    prefix: str
    scopes: List[str]
    created_by: Optional[str] = None
    # the creator's name, only for a current member of the workspace (and only
    # when auth could say); never an address
    created_by_label: Optional[str] = None
    # the creator is no longer a member: shown as a former member, by id
    created_by_former_member: bool = False
    created_at: Optional[dt.datetime] = None
    last_used_at: Optional[dt.datetime] = None
    # created after the requirement was switched on (so not one it "predates")
    created_after_requirement: bool = False


class SsoAuditEntryDto(_CamelModel):
    """An owner break-glass entry (docs/sso.md): who, which session and when;
    ids only (the name is the current member's, never an address)."""

    id: str
    event: str
    at: Optional[dt.datetime] = None
    user_id: str
    user_label: Optional[str] = None
    user_is_member: bool = False
    session_id: Optional[str] = None
    # request entries: the HTTP method and the route's path template
    method: Optional[str] = None
    path: Optional[str] = None


class SsoAuditPageDto(_CamelModel):
    """One page of the break-glass log, newest first; ``next_cursor`` asks for
    the next (older) one, None at the end."""

    entries: List[SsoAuditEntryDto] = []
    next_cursor: Optional[str] = None


class SsoSettingsDto(_CamelModel):
    sso_required: bool = False
    sso_required_changed_at: Optional[dt.datetime] = None
    default_role: str
    assignable_roles: List[str]
    # owners can always sign in with an email code (docs/sso.md)
    owner_break_glass: bool = True
    revoked_sessions: Optional[int] = None
    # with the requirement on: all live API keys (``createdAfterRequirement``
    # tells the newer ones apart); the requirement does not cover any of them
    # (None: not applicable)
    api_keys: Optional[List[SsoApiKeyDto]] = None
    # with the requirement off (an owner reading): switching it on would
    # refuse the caller's own session on the next request
    caller_would_be_locked_out: bool = False


class SsoOverviewDto(_CamelModel):
    # SSO is switched on and configured on this instance
    available: bool
    # why it is not available: "disabled" (switched off) or "not_configured"
    # (switched on, required settings missing); None when available
    reason: Optional[str] = None
    service_provider: Optional[ServiceProviderDto] = None
    # the verified domains SSO applies to (Unicode form)
    domains: List[str] = []
    connections: List[SsoConnectionDto] = []
    settings: SsoSettingsDto
    max_connections: int
    # the latest owner break-glass entries, newest first
    audit: List[SsoAuditEntryDto] = []
    audit_next_cursor: Optional[str] = None
    # the caller may change the configuration (an owner of the workspace)
    can_manage: bool = False


# A failed test's claim names (auth sends them only for a test): SAML
# attribute names (often URIs) or OIDC claim names, never values.
_CLAIM_NAME = re.compile(r"^[A-Za-z0-9_.:/#-]{1,160}$")
MAX_TEST_CLAIMS = 50

# how many break-glass entries the SSO page lists
AUDIT_LIST_LIMIT = 20  # the first page; see policy.AUDIT_PAGE_MAX


def failed_test_domain(value: Optional[str]) -> Optional[str]:
    """The canonical domain to keep for a failed test, never an address."""
    if not isinstance(value, str) or "@" in value:
        return None
    return domain_of(value)


def failed_test_claims(names) -> Optional[List[str]]:
    """Plausible claim names only, de-duplicated, sorted, capped; None when
    there are none."""
    if not isinstance(names, list):
        return None
    kept = sorted({n for n in names if isinstance(n, str) and _CLAIM_NAME.match(n)})[
        :MAX_TEST_CLAIMS
    ]
    return kept or None


def sso_unavailable_reason() -> Optional[str]:
    """Why SSO is not available: ``"disabled"`` or ``"not_configured"``."""
    if settings.sso.is_configured:
        return None
    return sso_requirements.NOT_CONFIGURED if settings.sso.ENABLED else sso_requirements.DISABLED


def _refused(status: HTTPStatus, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, content={"code": code, "message": message})


def _now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _aware(value: Optional[dt.datetime]) -> dt.datetime:
    """Comparable: naive datetimes are UTC; none sorts first."""
    if value is None:
        return dt.datetime.min.replace(tzinfo=dt.timezone.utc)
    return value if value.tzinfo else value.replace(tzinfo=dt.timezone.utc)


def _polis_error(error: PolisError) -> HTTPException:
    if isinstance(error, PolisUnavailable):
        return _refused(
            HTTPStatus.SERVICE_UNAVAILABLE, "sso_unavailable", error.message
        )
    if error.code == "idp_already_connected":
        # one IdP entity ID belongs to one workspace in Polis: another
        # organisation may have registered it first (squatting)
        return _refused(
            HTTPStatus.CONFLICT,
            error.code,
            "This identity provider (its entity ID) is already connected to "
            "another workspace. If it is your organisation's, contact support "
            "to have it released.",
        )
    return _refused(HTTPStatus.UNPROCESSABLE_ENTITY, error.code, error.message)


class SsoConnectionService:
    def __init__(
        self,
        authorization_service: AuthorizationService,
        connection_repo: PostgresSsoConnectionRepository,
        domain_service: WorkspaceDomainService,
        workspace_repo: PostgresWorkspaceRepository,
        workspace_user_repo: PostgresWorkspaceUserRepository,
        session_service: SessionService,
        policy: SsoPolicyService,
        polis: PolisAdminClient,
        resolver: Optional[Resolver] = None,
        fetch_transport=None,
        on_default_role_changed=None,
        api_key_repo=None,
        http_client=None,
        audit_repo=None,
        oauth_service=None,
    ):
        # the workspace's audit log (ids and enum values only)
        self._audit_repo = audit_repo
        # the MCP server's OAuth connections (services/mcp_oauth): checked
        # against the requirement at consent, so switching it on ends them
        self._oauth = oauth_service
        # the workspace's API keys, shown for review (docs/sso.md)
        self._api_keys = api_key_repo
        self._http_client = http_client
        # SCIM: re-apply roles of directory members without a mapped group
        self._on_default_role_changed = on_default_role_changed
        self._authorization = authorization_service
        self._connections = connection_repo
        self._domains = domain_service
        self._workspace_repo = workspace_repo
        self._workspace_users = workspace_user_repo
        self._sessions = session_service
        self._policy = policy
        self._polis = polis
        self._resolver = resolver
        # a seam for tests: the HTTP transport of our own metadata fetches
        self._fetch_transport = fetch_transport

    # -- access ---------------------------------------------------------------
    async def _authorize(self, workspace_id: RecordId, user: User) -> None:
        await self._authorization.authorize(
            user, Permission.SECURITY_MANAGE, workspace_id
        )

    async def _authorize_owner(self, workspace_id: RecordId, user: User):
        """Changing the configuration: owners only (see the module)."""
        await self._authorize(workspace_id, user)
        await self._authorization.require_owner(user, workspace_id)

    @staticmethod
    def _require_available() -> None:
        if not settings.sso.is_configured:
            # same code either way (clients key on it); an honest message
            raise _refused(
                HTTPStatus.NOT_FOUND,
                "sso_disabled",
                (
                    "Single sign-on is switched on but not fully set up on this instance yet."
                    if settings.sso.ENABLED
                    else "Single sign-on is not enabled on this instance."
                ),
            )

    async def _connection_in_workspace(
        self, workspace_id: RecordId, connection_id: str
    ) -> SsoConnectionDocument:
        connection = await self._connections.get(connection_id)
        if connection is None or connection.workspace_id != RecordId(
            workspace_id
        ):
            raise HTTPException(HTTPStatus.NOT_FOUND, MESSAGE_NOT_FOUND)
        return connection

    async def connection_for_test(
        self, workspace_id: RecordId, connection_id: str, user: User
    ) -> SsoConnectionDocument:
        await self._authorize(workspace_id, user)
        self._require_available()
        connection = await self._connection_in_workspace(workspace_id, connection_id)
        if connection.oidc_endpoints:
            # the IdP's endpoints Polis will call: still public addresses?
            await self._check_oidc_endpoints(connection.oidc_endpoints)
        return connection

    # -- read -----------------------------------------------------------------
    async def overview(
        self, workspace_id: RecordId, user: User
    ) -> SsoOverviewDto:
        await self._authorize(workspace_id, user)
        workspace = await self._workspace_repo.find_by_id(workspace_id)
        available = settings.sso.is_configured
        sso = settings.sso
        audit = await self._audit_page(workspace_id)
        can_manage = await self._authorization.is_owner(
            user, workspace_id, raise_sso_required=True
        )
        return SsoOverviewDto(
            available=available,
            reason=None if available else sso_unavailable_reason(),
            service_provider=(
                ServiceProviderDto(
                    acs_url=sso.acs_url,
                    entity_id=sso.SAML_AUDIENCE,
                    sp_metadata_url=sso.sp_metadata_url,
                    oidc_redirect_uri=sso.oidc_redirect_uri,
                )
                if available
                else None
            ),
            domains=[
                display_domain(d) for d in await self._domains.sso_domains(workspace_id)
            ],
            connections=[
                SsoConnectionDto.of(c)
                for c in await self._connections.list_by_workspace(workspace_id)
            ],
            settings=await self._settings_with_review(
                workspace,
                user=user if can_manage else None,
            ),
            max_connections=sso.MAX_CONNECTIONS_PER_WORKSPACE,
            audit=audit.entries,
            audit_next_cursor=audit.next_cursor,
            can_manage=can_manage,
        )

    @staticmethod
    def _settings_dto(workspace, revoked: Optional[int] = None) -> SsoSettingsDto:
        return SsoSettingsDto(
            sso_required=bool(getattr(workspace, "sso_required", False)),
            sso_required_changed_at=getattr(workspace, "sso_required_changed_at", None),
            default_role=default_sso_role(workspace).value,
            assignable_roles=assignable_sso_roles(),
            revoked_sessions=revoked,
        )

    async def _settings_with_review(
        self,
        workspace,
        revoked: Optional[int] = None,
        user: Optional[User] = None,
    ) -> SsoSettingsDto:
        """The settings, plus what the owner has to see: the API keys that
        predate the requirement (with it on), and whether switching it on
        would lock the caller (``user``, an owner) out (with it off)."""
        dto = self._settings_dto(workspace, revoked)
        if dto.sso_required:
            dto.api_keys = await self._keys_to_review(workspace)
        elif user is not None and workspace is not None:
            dto.caller_would_be_locked_out = (
                await self._policy.session_would_be_blocked(workspace, user, is_owner=True)
            )
        return dto

    async def _keys_to_review(self, workspace) -> List[SsoApiKeyDto]:
        """The workspace's live API keys, oldest first: machine credentials
        the requirement does not cover. ``created_after_requirement`` marks
        the ones made since it was switched on."""
        if self._api_keys is None:
            return []
        since = getattr(workspace, "sso_required_changed_at", None)
        keys = [
            key
            for key in await self._api_keys.list_by_workspace(workspace.id)
            if not key.revoked
        ]
        keys.sort(key=lambda key: _aware(key.created_at))
        members, names = await self._member_names(
            workspace.id, [k.created_by for k in keys]
        )
        return [
            SsoApiKeyDto(
                id=str(key.id),
                name=key.name,
                prefix=key.prefix,
                scopes=list(key.scopes or []),
                created_by=str(key.created_by) if key.created_by else None,
                created_by_label=names.get(str(key.created_by)),
                created_by_former_member=bool(key.created_by) and str(key.created_by) not in members,
                created_at=key.created_at,
                last_used_at=key.last_used_at,
                created_after_requirement=(
                    since is not None and _aware(key.created_at) > _aware(since)
                ),
            )
            for key in keys
        ]

    async def audit_page(
        self,
        workspace_id: RecordId,
        user: User,
        cursor: Optional[str] = None,
        limit: int = AUDIT_LIST_LIMIT,
    ) -> SsoAuditPageDto:
        """A page of the break-glass log (anyone who can open the page)."""
        await self._authorize(workspace_id, user)
        return await self._audit_page(workspace_id, cursor, limit)

    async def _audit_page(
        self,
        workspace_id,
        cursor: Optional[str] = None,
        limit: int = AUDIT_LIST_LIMIT,
    ) -> SsoAuditPageDto:
        entries, next_cursor = await self._policy.audit_page(workspace_id, limit, cursor)
        members, names = await self._member_names(
            workspace_id, [e.user_id for e in entries]
        )
        return SsoAuditPageDto(
            entries=[
                SsoAuditEntryDto(
                    id=str(e.id),
                    event=e.event,
                    at=e.created_at,
                    user_id=e.user_id,
                    user_label=names.get(e.user_id),
                    user_is_member=e.user_id in members,
                    session_id=e.session_id,
                    method=e.method,
                    path=e.path,
                )
                for e in entries
            ],
            next_cursor=next_cursor,
        )

    async def _member_names(self, workspace_id, user_ids) -> tuple:
        """(the ids among ``user_ids`` that are current members of the
        workspace, their names by id). Only current members are looked up:
        what auth knows about anyone else is not shown here. The names are
        best effort (a failed or slow lookup shows ids only), never
        addresses."""
        wanted = {str(u) for u in user_ids if u}
        if not wanted:
            return set(), {}
        members = {
            str(m.user_id)
            for m in await self._workspace_users.get_workspace_users(
                workspace_id=workspace_id
            )
            if not m.disabled
        } & wanted
        if not members or self._http_client is None:
            return members, {}
        try:
            reply = await self._http_client.get(
                settings.auth_settings.BASE_URL + "/users",
                params={"user_ids": sorted(members)},
                headers=auth_service_headers(),
                timeout=10,
            )
        except Exception as error:  # noqa: BLE001
            logger.warning("Member names lookup failed: {}", type(error).__name__)
            return members, {}
        names = {}
        for info in (reply or {}).get("users_info") or []:
            name = " ".join(
                p for p in (info.get("first_name"), info.get("last_name")) if p
            ).strip()
            user_id = str(info.get("_id") or info.get("id") or "")
            if name and user_id in members:
                names[user_id] = name
        return members, names

    # -- connections ----------------------------------------------------------
    async def create_connection(
        self,
        workspace_id: RecordId,
        request: CreateSsoConnectionDto,
        user: User,
    ) -> SsoConnectionDto:
        await self._authorize_owner(workspace_id, user)
        self._require_available()
        if not await self._domains.sso_domains(workspace_id):
            # a connection without a verified domain could only squat the
            # IdP's entity ID in Polis (one workspace per entity ID)
            raise _refused(
                HTTPStatus.CONFLICT,
                "sso_domain_required",
                "Verify your organisation's email domain under Domains before "
                "you add a single sign-on connection.",
            )
        if (
            await self._connections.count_by_workspace(workspace_id)
            >= settings.sso.MAX_CONNECTIONS_PER_WORKSPACE
        ):
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "too_many_connections",
                f"A workspace can have at most "
                f"{settings.sso.MAX_CONNECTIONS_PER_WORKSPACE} connections.",
            )
        tenant = str(workspace_id)
        name = (request.name or "").strip() or (
            "SAML identity provider"
            if request.type == SsoConnectionType.SAML
            else "OIDC identity provider"
        )
        document = SsoConnectionDocument(
            id=RecordId(),
            workspace_id=RecordId(workspace_id),
            type=request.type,
            name=name,
            polis_client_id="",
            polis_tenant=tenant,
            polis_product=settings.sso.POLIS_PRODUCT,
            created_by=str(user.id),
        )
        try:
            if request.type == SsoConnectionType.SAML:
                record = await self._create_saml(tenant, name, request, document)
            else:
                record = await self._create_oidc(tenant, name, request, document)
        except PolisError as error:
            raise _polis_error(error)
        client_id = (record or {}).get("clientID")
        if not client_id:
            raise _refused(
                HTTPStatus.SERVICE_UNAVAILABLE,
                "sso_unavailable",
                "The single sign-on service did not create the connection.",
            )
        document.polis_client_id = client_id
        try:
            await self._connections.create(document)
        except SsoConnectionExists:
            # Polis updated the connection for the same tenant and IdP in
            # place: the recorded one no longer has the configuration its
            # test passed with
            existing = await self._connections.find_by_polis_client_id(client_id)
            if existing is not None:
                existing.tested_at = None
                existing.last_test_error = "config_changed"
                existing.last_test_domain = None
                existing.last_test_claims = None
                existing.updated_at = _now()
                await self._connections.save(existing)
            raise _refused(
                HTTPStatus.CONFLICT,
                "connection_exists",
                "This identity provider is already connected to this workspace. "
                "Its details were updated; test it again.",
            )
        except Exception:
            await self._forget_unrecorded(client_id, workspace_id)
            raise
        # inert until it is tested and enabled: best effort
        await audit.record(
            self._audit_repo,
            SSO_CONNECTION_CREATED,
            workspace_id,
            user,
            connection_id=str(document.id),
            connection_type=document.type.value,
        )
        logger.info(
            "SSO connection {} ({}) created in workspace {} by {}",
            document.id,
            document.type.value,
            workspace_id,
            user.id,
        )
        return SsoConnectionDto.of(document)

    async def _forget_unrecorded(self, client_id: str, workspace_id) -> None:
        """Recording a new connection failed: delete it in Polis so it does
        not hold the IdP's entity ID with nothing pointing at it, but only
        when no record of ours names that Polis connection. Polis updates an
        existing connection for the same tenant and IdP in place and answers
        with its clientID, so the failed insert may concern a connection that
        is live here; and when even that lookup fails, nothing is deleted."""
        try:
            recorded = await self._connections.find_by_polis_client_id(client_id)
        except Exception:  # noqa: BLE001 — can't tell: leave Polis alone
            logger.warning(
                "SSO: Polis connection {} of workspace {} not recorded; not "
                "deleted (its record could not be checked)",
                client_id,
                workspace_id,
            )
            return
        if recorded is not None:
            return
        try:
            await self._polis.delete_connection(client_id)
        except PolisError:
            logger.warning(
                "SSO: Polis connection {} of workspace {} not recorded and "
                "not deleted (release it with python -m backend.sso)",
                client_id,
                workspace_id,
            )

    async def _guarded_url(self, url: str) -> str:
        try:
            return await check_public_https_url(url.strip(), self._resolver)
        except UnsafeUrl as unsafe:
            raise _refused(HTTPStatus.UNPROCESSABLE_ENTITY, unsafe.code, unsafe.message)

    async def _fetch(self, url: str, max_bytes: int) -> bytes:
        """Fetch through the guard ourselves (every redirect hop checked)."""
        try:
            return await fetch_public(
                url.strip(),
                self._resolver,
                transport=self._fetch_transport,
                max_bytes=max_bytes,
                timeout=settings.sso.HTTP_TIMEOUT_SECONDS,
            )
        except UnsafeUrl as unsafe:
            raise _refused(HTTPStatus.UNPROCESSABLE_ENTITY, unsafe.code, unsafe.message)

    async def _check_oidc_endpoints(self, metadata: dict) -> None:
        for key in OIDC_ENDPOINTS:
            value = metadata.get(key)
            if not isinstance(value, str) or not value:
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "invalid_discovery",
                    f"The discovery document has no {key}.",
                )
            try:
                await check_public_https_url(value, self._resolver)
            except UnsafeUrl as unsafe:
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    unsafe.code,
                    f"The identity provider's {key} is not allowed: {unsafe.message}",
                )

    async def _create_saml(self, tenant, name, request, document) -> dict:
        xml = (request.metadata_xml or "").strip()
        url = (request.metadata_url or "").strip()
        if bool(xml) == bool(url):
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "metadata_required",
                "Give the identity provider's metadata as XML or as a URL, not both.",
            )
        if url:
            # fetched here, through the guard; Polis gets the XML, never the URL
            body = await self._fetch(url, MAX_METADATA_BYTES)
            xml = body.decode("utf-8", errors="replace").strip()
            document.metadata_url = url.strip()
        if (
            len(xml.encode("utf-8")) > MAX_METADATA_BYTES
            or "EntityDescriptor" not in xml
        ):
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "invalid_metadata",
                "That is not SAML metadata (an EntityDescriptor document).",
            )
        record = await self._polis.create_saml(tenant, name, raw_metadata=xml)
        document.idp_entity_id = ((record or {}).get("idpMetadata") or {}).get(
            "entityID"
        )
        return record

    async def _create_oidc(self, tenant, name, request, document) -> dict:
        url = (request.discovery_url or "").strip()
        client_id = (request.client_id or "").strip()
        secret = (
            request.client_secret.get_secret_value() if request.client_secret else ""
        )
        if not url or not client_id or not secret:
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "oidc_fields_required",
                "Give the discovery URL, the client ID and the client secret.",
            )
        if len(secret) > 1024:
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "invalid_client_secret",
                "The client secret is too long.",
            )
        # fetched here, through the guard; Polis gets the checked endpoints
        # (it then never fetches the discovery URL itself)
        body = await self._fetch(url, 64 * 1024)
        try:
            discovery = json.loads(body)
        except ValueError:
            discovery = None
        if not isinstance(discovery, dict):
            raise _refused(
                HTTPStatus.UNPROCESSABLE_ENTITY,
                "invalid_discovery",
                "That is not an OpenID Connect discovery document.",
            )
        await self._check_oidc_endpoints(discovery)
        metadata = {key: discovery[key] for key in OIDC_ENDPOINTS}
        document.oidc_discovery_url = url.strip()
        document.oidc_client_id = client_id
        document.oidc_endpoints = metadata
        return await self._polis.create_oidc(tenant, name, metadata, client_id, secret)

    async def enable_connection(
        self, workspace_id: RecordId, connection_id: str, user: User
    ) -> SsoConnectionDto:
        """Enable one connection; the workspace's other ones are disabled
        (one identity provider signs members in at a time). Only a
        connection whose current configuration passed a test."""
        await self._authorize_owner(workspace_id, user)
        self._require_available()
        connection = await self._connection_in_workspace(workspace_id, connection_id)
        if not connection.is_tested:
            raise _refused(
                HTTPStatus.CONFLICT,
                "sso_connection_untested",
                "Test this connection successfully before you enable it.",
            )
        now = _now()
        if not connection.is_enabled:
            # it lets the IdP's users sign in: recorded first, or refused
            await audit.record_or_refuse(
                self._audit_repo,
                SSO_CONNECTION_ENABLED,
                workspace_id,
                user,
                connection_id=str(connection.id),
                connection_type=connection.type.value,
            )
            connection.status = SsoConnectionStatus.ENABLED
            connection.enabled_at = now
            connection.enabled_by = str(user.id)
            connection.updated_at = now
            await self._connections.save(connection)
        # the connections this one replaces: each gets its own entry, as if it
        # had been disabled by hand (closing a way in: best effort, after; one
        # enabled between this read and the disable is not listed, which is
        # acceptable for a best-effort entry)
        replaced = [
            other
            for other in await self._connections.list_by_workspace(workspace_id)
            if other.is_enabled and other.id != connection.id
        ]
        await self._connections.disable_others(
            RecordId(workspace_id), connection.id, str(user.id), now
        )
        for other in replaced:
            await audit.record(
                self._audit_repo,
                SSO_CONNECTION_DISABLED,
                workspace_id,
                user,
                connection_id=str(other.id),
                connection_type=other.type.value,
            )
        return SsoConnectionDto.of(connection)

    async def disable_connection(
        self, workspace_id: RecordId, connection_id: str, user: User
    ) -> SsoConnectionDto:
        await self._authorize_owner(workspace_id, user)
        connection = await self._connection_in_workspace(workspace_id, connection_id)
        await self._refuse_while_required(workspace_id, connection)
        if connection.is_enabled:
            now = _now()
            connection.status = SsoConnectionStatus.DISABLED
            connection.disabled_at = now
            connection.disabled_by = str(user.id)
            connection.updated_at = now
            await self._connections.save(connection)
            # it closes a way in: best effort
            await audit.record(
                self._audit_repo,
                SSO_CONNECTION_DISABLED,
                workspace_id,
                user,
                connection_id=str(connection.id),
                connection_type=connection.type.value,
            )
        return SsoConnectionDto.of(connection)

    async def delete_connection(
        self, workspace_id: RecordId, connection_id: str, user: User
    ) -> None:
        await self._authorize_owner(workspace_id, user)
        connection = await self._connection_in_workspace(workspace_id, connection_id)
        await self._refuse_while_required(workspace_id, connection)
        # removes the configuration (and its Polis side): recorded first
        await audit.record_or_refuse(
            self._audit_repo,
            SSO_CONNECTION_DELETED,
            workspace_id,
            user,
            connection_id=str(connection.id),
            connection_type=connection.type.value,
        )
        if settings.sso.is_configured:
            try:
                await self._polis.delete_connection(connection.polis_client_id)
            except PolisError as error:
                raise _polis_error(error)
        await self._connections.delete(connection.id)
        logger.info(
            "SSO connection {} deleted in workspace {} by {}",
            connection.id,
            workspace_id,
            user.id,
        )

    async def _refuse_while_required(self, workspace_id, connection) -> None:
        if not connection.is_enabled:
            return
        workspace = await self._workspace_repo.find_by_id(workspace_id)
        if workspace is not None and workspace.sso_required:
            raise _refused(
                HTTPStatus.CONFLICT,
                "sso_required_on",
                "Members must sign in with this connection. Turn off “Require "
                "single sign-on” first.",
            )

    async def record_test(
        self,
        connection: SsoConnectionDocument,
        user_id: str,
        error: Optional[str],
        domain: Optional[str] = None,
        claims: Optional[List[str]] = None,
    ) -> None:
        """The outcome of a "Test connection" sign-in. A failure may carry
        what the test saw: the ``domain`` of the address the IdP sent and the
        names of the ``claims`` it sent (never an address or a value; both
        are sanitised again here and never logged)."""
        now = _now()
        connection.last_test_at = now
        connection.last_test_error = error
        connection.last_test_domain = failed_test_domain(domain) if error else None
        connection.last_test_claims = failed_test_claims(claims) if error else None
        if error is None:
            connection.tested_at = now
            connection.tested_by = str(user_id)
        connection.updated_at = now
        await self._connections.save(connection)

    # -- settings -------------------------------------------------------------
    async def update_settings(
        self,
        workspace_id: RecordId,
        request: UpdateSsoSettingsDto,
        user: User,
    ) -> SsoSettingsDto:
        await self._authorize_owner(workspace_id, user)
        workspace = await self._workspace_repo.find_by_id(workspace_id)
        if workspace is None:
            raise HTTPException(HTTPStatus.NOT_FOUND, MESSAGE_NOT_FOUND)
        fields = {}
        now = _now()
        if request.default_role is not None:
            if (
                canonical_role(request.default_role) is None
                or canonical_role(request.default_role).value
                not in assignable_sso_roles()
            ):
                raise _refused(
                    HTTPStatus.UNPROCESSABLE_ENTITY,
                    "invalid_role",
                    "That role can't be given by single sign-on.",
                )
            fields["sso_default_role"] = canonical_role(request.default_role).value
        switching_on = request.sso_required is True and not workspace.sso_required
        if request.sso_required is not None and request.sso_required != bool(
            workspace.sso_required
        ):
            if request.sso_required:
                await self._check_can_require(workspace_id)
                if not request.confirm_lockout and (
                    await self._policy.session_would_be_blocked(workspace, user, is_owner=True)
                ):
                    raise _refused(
                        HTTPStatus.CONFLICT,
                        "sso_lockout_unconfirmed",
                        "Your current session would be refused once single "
                        "sign-on is required. Sign in with SSO or an email "
                        "code first, or confirm that you want to continue.",
                    )
            fields.update(
                {
                    "sso_required": request.sso_required,
                    "sso_required_changed_by": str(user.id),
                    "sso_required_changed_at": now,
                }
            )
        if switching_on and self._oauth is not None:
            # before the requirement is recorded and stored: tokens are not
            # asked for SSO per call, so it must not be on while connections
            # granted without it live. A failure here refuses the change.
            await self._oauth.revoke_workspaces([workspace_id], REVOKED_SSO_REQUIRED)
        # Who may sign in, and with which role, is recorded first, or refused.
        # That includes turning "Require single sign-on" off: it widens
        # sign-in again, so the way out of a lockout depends on the audit store
        # being up (the owner's email-code break-glass and a platform admin's
        # database access do not, docs/sso.md and docs/audit-log.md).
        if "sso_required" in fields:
            await audit.record_or_refuse(
                self._audit_repo,
                SSO_REQUIRED_CHANGED,
                workspace_id,
                user,
                required=bool(fields["sso_required"]),
            )
        if (
            "sso_default_role" in fields
            and fields["sso_default_role"] != workspace.sso_default_role
        ):
            await audit.record_or_refuse(
                self._audit_repo,
                SSO_DEFAULT_ROLE_CHANGED,
                workspace_id,
                user,
                role=fields["sso_default_role"],
                previous_role=workspace.sso_default_role or None,
            )
        if fields:
            fields["updated_at"] = now
            await self._workspace_repo.set_fields(workspace, fields)
            workspace = await self._workspace_repo.find_by_id(workspace_id)
            logger.info(
                "SSO settings of workspace {} changed by {}: {}",
                workspace_id,
                user.id,
                sorted(k for k in fields if k != "updated_at"),
            )
        if switching_on and self._oauth is not None:
            # and again after it is stored: a consent in flight meanwhile (it
            # checks again too, services/mcp_oauth/consent.py)
            await self._oauth.revoke_workspaces([workspace_id], REVOKED_SSO_REQUIRED)
        if "sso_default_role" in fields and self._on_default_role_changed:
            await self._on_default_role_changed(workspace)
        revoked = None
        if request.revoke_sessions and (switching_on or workspace.sso_required):
            revoked = await self._revoke_member_sessions(workspace, user)
        return await self._settings_with_review(workspace, revoked)

    async def _check_can_require(self, workspace_id: RecordId) -> None:
        self._require_available()
        connection = await self._connections.find_enabled(workspace_id)
        if connection is None:
            raise _refused(
                HTTPStatus.CONFLICT,
                "sso_connection_required",
                "Enable a single sign-on connection first.",
            )
        if not connection.is_tested:
            raise _refused(
                HTTPStatus.CONFLICT,
                "sso_connection_untested",
                "Test the enabled connection successfully first.",
            )
        if not await self._domains.sso_domains(workspace_id):
            raise _refused(
                HTTPStatus.CONFLICT,
                "sso_domain_required",
                "Verify an email domain first: single sign-on applies to verified domains.",
            )

    async def _revoke_member_sessions(self, workspace, user: User) -> int:
        """Sign out the members on the SSO domains (not the owners, whose
        email code still works, and not the caller's current session)."""
        members = await self._workspace_users.get_workspace_users(
            workspace_id=workspace.id
        )
        candidates = [
            str(m.user_id)
            for m in members
            if not m.disabled and not is_owner_membership(workspace, m)
        ]
        revoked = 0
        for user_id in await self._policy.sso_users_of(workspace.id, candidates):
            revoked += await self._sessions.revoke_all_for_user(
                user_id,
                RevokeReason.SSO_REQUIRED,
                except_sid=user.sid if user_id == str(user.id) else None,
            )
        logger.info(
            "SSO required in workspace {}: {} sessions revoked by {}",
            workspace.id,
            revoked,
            user.id,
        )
        return revoked

    # -- workspace deletion ---------------------------------------------------
    async def release_workspaces(self, workspace_ids: List[RecordId]) -> int:
        """Remove deleted workspaces' connections, in Polis and here. A
        connection Polis could not delete is kept (``release_pending``) so it
        never holds the IdP's entity ID unseen: the daily retry
        (:meth:`retry_pending_releases`) releases it later."""
        # the workspaces' security audit entries go with them
        await self._policy.delete_audit_for_workspaces(workspace_ids or [])
        released, pending = [], []
        for workspace_id in workspace_ids or []:
            if not await self._connections.count_by_workspace(workspace_id):
                continue
            if await self._release_tenant(workspace_id):
                released.append(workspace_id)
            else:
                pending.append(workspace_id)
        if pending:
            await self._connections.mark_release_pending(pending, _now())
        return (
            await self._connections.delete_by_workspace_ids(released) if released else 0
        )

    async def _release_tenant(self, workspace_id) -> bool:
        """Delete every Polis connection of a (deleted) workspace."""
        if not settings.sso.is_configured:
            logger.warning(
                "SSO is off: the Polis connections of deleted workspace {} are "
                "kept until it is on again",
                workspace_id,
            )
            return False
        try:
            await self._polis.delete_tenant(str(workspace_id))
        except PolisError:
            logger.warning(
                "Could not delete the Polis connections of deleted workspace {}; "
                "retried daily",
                workspace_id,
            )
            return False
        return True

    async def retry_pending_releases(self, limit: int = 100) -> dict:
        """Release the Polis connections of deleted workspaces that a failed
        Polis call left behind (the daily ``sso_release_retry`` job and
        ``python -m backend.sso release-pending``). Counts only."""
        if not settings.sso.is_configured:
            return {"workspaces": 0, "released": 0, "failed": 0, "skipped": True}
        # least recently tried first: a failed attempt moves the workspace's
        # connections to the back, so ones that keep failing can't starve
        # the others
        pending = await self._connections.list_release_pending(limit)
        now = _now()
        since: dict = {}
        for connection in pending:
            began = connection.disabled_at or connection.updated_at or now
            if began.tzinfo is None:
                began = began.replace(tzinfo=dt.timezone.utc)
            since[connection.workspace_id] = min(
                since.get(connection.workspace_id, began), began
            )
        released, failed, overdue = [], [], 0
        for workspace_id in since:
            if await self._release_tenant(workspace_id):
                released.append(workspace_id)
                continue
            failed.append(workspace_id)
            days = (now - since[workspace_id]).days
            if days >= RELEASE_OVERDUE_DAYS:
                overdue += 1
                logger.error(
                    "SSO: the Polis connections of deleted workspace {} have "
                    "waited {} days to be released; check Polis, or release "
                    "them with python -m backend.sso",
                    workspace_id,
                    days,
                )
        if released:
            await self._connections.delete_by_workspace_ids(released)
        if failed:
            await self._connections.touch_release_pending(failed, now)
        result = {
            "workspaces": len(since),
            "released": len(released),
            "failed": len(failed),
            "overdue": overdue,
        }
        logger.info("SSO pending releases: {}", result)
        return result

    # -- support: a squatted or orphaned IdP entity ID ------------------------
    async def entity_id_holders(self, entity_id: str) -> List[dict]:
        """The Polis connections holding an IdP entity ID and what they are
        here: ``in_use`` (a live workspace's connection), ``orphaned`` (its
        workspace is gone), ``unrecorded`` (a live workspace, but we keep no
        connection for it) or ``other_product`` (not ours; never touched).
        Ids and states only."""
        holders = []
        for record in await self._polis.find_by_entity_id(entity_id):
            client_id = str(record.get("clientID") or "")
            tenant = str(record.get("tenant") or "")
            product = record.get("product")
            recorded = (
                await self._connections.find_by_polis_client_id(client_id)
                if client_id
                else None
            )
            if product != settings.sso.POLIS_PRODUCT:
                state = "other_product"
            else:
                try:
                    workspace = await self._workspace_repo.find_by_id(
                        RecordId(tenant)
                    )
                except Exception:  # noqa: BLE001 — not a workspace id
                    workspace = None
                if workspace is None:
                    state = "orphaned"
                elif recorded is None or recorded.workspace_id != workspace.id:
                    state = "unrecorded"
                else:
                    state = "in_use"
            holders.append(
                {
                    "client_id": client_id,
                    "tenant": tenant,
                    "product": product,
                    "state": state,
                    "status": recorded.status.value if recorded else None,
                    "connection_id": str(recorded.id) if recorded else None,
                }
            )
        return holders

    async def release_entity_id(
        self,
        entity_id: str,
        workspace_id: Optional[str] = None,
        apply: bool = False,
    ) -> dict:
        """Release an IdP entity ID so another workspace can connect it
        (``python -m backend.sso entity-id``). Orphaned and unrecorded
        holders are released; a live workspace's connection only when that
        workspace is named (support decided it squats the entity ID), and
        never while it is the enabled connection of a workspace that requires
        single sign-on. A dry run unless ``apply``."""
        holders = await self.entity_id_holders(entity_id)
        released, refused = [], []
        for holder in holders:
            state = holder["state"]
            if state == "other_product":
                continue
            if state == "in_use" and holder["tenant"] != str(workspace_id or ""):
                continue
            recorded = (
                await self._connections.get(holder["connection_id"])
                if holder["connection_id"]
                else None
            )
            if state == "in_use" and recorded is not None and recorded.is_enabled:
                workspace = await self._workspace_repo.find_by_id(recorded.workspace_id)
                if workspace is not None and workspace.sso_required:
                    refused.append(holder["client_id"])
                    continue
            if apply:
                await self._polis.delete_connection(holder["client_id"])
                # our record goes only when it is that tenant's: a record of
                # another workspace naming the same clientID is left alone
                if (
                    recorded is not None
                    and str(recorded.workspace_id) == holder["tenant"]
                ):
                    await self._connections.delete(recorded.id)
                logger.info(
                    "SSO entity ID released: Polis connection {} of tenant {} ({})",
                    holder["client_id"],
                    holder["tenant"],
                    state,
                )
            released.append(holder["client_id"])
        return {
            "applied": apply,
            "holders": holders,
            "released": released,
            "refused_sso_required": refused,
        }

"""The consent step of the MCP server's OAuth sign-in (docs/mcp-oauth-design.md,
"Consent"): what the consent page shows, and the person's decision.

**Who may connect.** A workspace's ``ai_apps`` rule: ``admins`` (the default:
``security.manage``, as for API keys), ``members`` (every member) or ``off``.
Within that, a scope is offered only when the person holds every permission it
maps to (``SCOPE_PERMISSIONS``) in that workspace, so a Reviewer or Viewer,
who lacks ``response.export``, is never offered ``responses:read``: a token has
no admin step that could elevate it, unlike a key. ``responses:read`` and
``deletion_requests:read`` need an explicit acknowledgement.

**SSO and MFA.** The workspace's rules apply to the session that consents:
``effective_permissions`` refuses a session that does not meet them, and the
page asks for single sign-on or a second factor first.

**The request.** ``/authorize`` stored it (10 minutes, single use). The first
page load binds it to the browser session; each page load mints a CSRF token
(only its hash is stored, and the latest one counts). The decision must come
from that session with that token, and uses the request up.

**Shown again, never skipped.** A person who already granted this client in a
workspace sees a short "continue as before" screen, not a silent approval:
otherwise a link to an authorization request that someone else started (their
own ChatGPT session, say) would connect that person's client to this person's
workspace without them noticing.

**A rule switched on meanwhile.** Turning on SSO, MFA or a stricter
``ai_apps`` revokes the workspace's grants before the rule is stored, and again
after (``revoke_after_rule``). The decision checks the person again once the
grant is stored and revokes it if they no longer qualify, so a grant can never
outlive a rule it was made under.
"""

import datetime as dt
import hashlib
import hmac
import secrets
from dataclasses import dataclass, field
from http import HTTPStatus
from typing import Callable, Dict, Iterable, List, Optional
from urllib.parse import urlencode, urlsplit

from common.clock import utcnow
from bson.errors import InvalidId
from common.ids import RecordId
from common.models.user import User

from backend.app.exceptions import HTTPException
from backend.app.models.enum.permission import Permission
from backend.app.repositories.postgres.mcp_oauth import (
    REQUEST_BAD_CSRF,
    REQUEST_GONE,
    REQUEST_OK,
    REQUEST_OTHER_SESSION,
    PostgresMcpOAuthRepository,
)
from backend.app.schemas.mcp_oauth import (
    CLIENT_CIMD,
    REVOKED_APPS_OFF,
    REVOKED_APPS_RESTRICTED,
    OAuthClientDocument,
    OAuthRequestDocument,
)
from backend.app.schemas.workspace_audit_event import OAUTH_APP_CONNECTED
from backend.app.services.api_access import SCOPE_PERMISSIONS
from backend.app.services.form_access import audit
from backend.app.services.mcp_oauth.clients import (
    LOOPBACK_HOSTS,
    McpOAuthClients,
    allowed_redirect_hosts,
    redirect_host,
)
from backend.app.services.mcp_oauth.key import OFFLINE_ACCESS
from backend.app.services.mcp_oauth.service import (
    ACKNOWLEDGED_SCOPES,
    TOOL_SCOPES,
    McpOAuthService,
    OAuthError,
    issuer,
)
from backend.app.services.mfa.policy import REQUIRED_CODE as MFA_REQUIRED
from backend.app.services.sso.policy import SSO_REQUIRED

AI_APPS_ADMINS = "admins"
AI_APPS_MEMBERS = "members"
AI_APPS_OFF = "off"
AI_APPS_CHOICES = (AI_APPS_ADMINS, AI_APPS_MEMBERS, AI_APPS_OFF)

# why a workspace can't be chosen
NOT_A_MEMBER = "not_a_member"
ADMINS_ONLY = "admins_only"
APPS_OFF = "apps_off"
NO_SCOPE = "no_scope"


def ai_apps_rule(workspace) -> str:
    """The workspace's rule; anything unknown is the default."""
    value = getattr(workspace, "ai_apps", None)
    return value if value in AI_APPS_CHOICES else AI_APPS_ADMINS


def csrf_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _refused(status: int, code: str, message: str) -> HTTPException:
    return HTTPException(status_code=status, content={"code": code, "message": message})


@dataclass(frozen=True)
class Eligibility:
    """Whether a person may connect an app in a workspace, and with which
    scopes (``offline_access`` included when any tool scope is)."""

    workspace_id: str
    may_connect: bool
    reason: Optional[str] = None
    scopes: List[str] = field(default_factory=list)


def _verified(client: OAuthClientDocument, redirect_uri: str) -> bool:
    """A client whose name is tied to a domain: a metadata document (CIMD)
    redirecting to an allowed host. Registered (DCR) clients and loopback
    redirects name themselves."""
    host = redirect_host(redirect_uri)
    return (
        client.kind == CLIENT_CIMD
        and host not in LOOPBACK_HOSTS
        and host in allowed_redirect_hosts()
    )


def _with_query(url: str, params: Dict[str, str]) -> str:
    separator = "&" if urlsplit(url).query else "?"
    return url + separator + urlencode(params)


class McpOAuthConsent:
    def __init__(
        self,
        repo: PostgresMcpOAuthRepository,
        tokens: McpOAuthService,
        clients: McpOAuthClients,
        authorization,
        workspace_repo,
        workspace_user_repo,
        audit_repo=None,
        clock: Callable[[], dt.datetime] = utcnow,
    ):
        self._repo = repo
        self._tokens = tokens
        self._clients = clients
        self._authorization = authorization
        self._workspaces = workspace_repo
        self._members = workspace_user_repo
        self._audit = audit_repo
        self._clock = clock

    # -- who may connect, with what ---------------------------------------------
    async def eligibility(self, user: User, workspace) -> Eligibility:
        workspace_id = str(workspace.id)
        rule = ai_apps_rule(workspace)
        if rule == AI_APPS_OFF:
            return Eligibility(workspace_id, False, APPS_OFF)
        try:
            held = await self._authorization.effective_permissions(
                user, workspace.id, raise_sso_required=True
            )
        except HTTPException as refused:
            content = refused.content if isinstance(refused.content, dict) else {}
            if content.get("code") in (SSO_REQUIRED, MFA_REQUIRED):
                return Eligibility(workspace_id, False, content["code"])
            raise
        if not held:
            return Eligibility(workspace_id, False, NOT_A_MEMBER)
        if rule == AI_APPS_ADMINS and Permission.SECURITY_MANAGE not in held:
            return Eligibility(workspace_id, False, ADMINS_ONLY)
        scopes = [s for s in TOOL_SCOPES if set(SCOPE_PERMISSIONS[s]) <= set(held)]
        if not scopes:
            return Eligibility(workspace_id, False, NO_SCOPE)
        return Eligibility(workspace_id, True, None, scopes + [OFFLINE_ACCESS])

    async def _find_workspace(self, workspace_id):
        try:
            return await self._workspaces.find_by_id(RecordId(str(workspace_id)))
        except (InvalidId, ValueError, TypeError):
            return None

    async def _my_workspaces(self, user: User) -> list:
        memberships = await self._members.get_mine_workspaces(str(user.id))
        ids = list(dict.fromkeys(str(m.workspace_id) for m in memberships))
        workspaces = []
        for workspace_id in ids:
            workspace = await self._find_workspace(workspace_id)
            if workspace is not None and not getattr(workspace, "disabled", False):
                workspaces.append(workspace)
        return workspaces

    # -- the consent page --------------------------------------------------------
    async def view(self, request_id: str, user: User) -> dict:
        """What the consent page shows, and a fresh CSRF token for its form.
        Binds the request to this browser session on first use."""
        if not user.sid:
            raise _refused(
                HTTPStatus.UNAUTHORIZED,
                "session_required",
                "Sign in again to connect an app.",
            )
        token = secrets.token_urlsafe(32)
        status, request = await self._repo.bind_request(
            request_id, user.sid, csrf_hash(token), self._clock()
        )
        self._raise_for(status)
        client = await self._client(request)
        requested = set(request.scopes)
        workspaces = []
        reusable = None
        live = {
            str(g.workspace_id): g
            for g in await self._repo.live_grants(
                user_id=str(user.id), now=self._clock()
            )
            if g.client_id == request.client_id
        }
        for workspace in await self._my_workspaces(user):
            allowed = await self.eligibility(user, workspace)
            offered = [s for s in allowed.scopes if s in requested]
            if allowed.may_connect and not [s for s in offered if s != OFFLINE_ACCESS]:
                allowed = Eligibility(allowed.workspace_id, False, NO_SCOPE)
                offered = []
            grant = live.get(str(workspace.id))
            entry = {
                "id": str(workspace.id),
                "title": workspace.title,
                "handle": workspace.workspace_name,
                "may_connect": allowed.may_connect,
                "reason": allowed.reason,
                "scopes": offered,
                "connected_scopes": sorted(grant.scopes) if grant else None,
            }
            workspaces.append(entry)
            if (
                grant is not None
                and allowed.may_connect
                and requested <= set(grant.scopes)
                and set(grant.scopes) <= set(allowed.scopes)
            ):
                # a short "continue as before" screen (never a silent approval)
                reusable = reusable or {
                    "workspace_id": str(workspace.id),
                    "scopes": sorted(requested),
                }
        return {
            "request_id": str(request.id),
            "csrf_token": token,
            "expires_at": request.expires_at.isoformat(),
            "client": {
                "client_id": client.client_id,
                "name": client.name,
                "redirect_host": redirect_host(request.redirect_uri),
                "verified": _verified(client, request.redirect_uri),
            },
            "requested_scopes": sorted(requested),
            "acknowledge_scopes": sorted(ACKNOWLEDGED_SCOPES),
            "workspaces": workspaces,
            "reusable": reusable,
        }

    async def _client(self, request: OAuthRequestDocument) -> OAuthClientDocument:
        try:
            return await self._clients.resolve(request.client_id)
        except OAuthError:
            raise _refused(
                HTTPStatus.GONE,
                "client_unavailable",
                "This app can no longer be verified. Start connecting again from the app.",
            )

    @staticmethod
    def _raise_for(status: str) -> None:
        if status == REQUEST_OK:
            return
        if status == REQUEST_GONE:
            raise _refused(
                HTTPStatus.GONE,
                "request_expired",
                "This sign-in request has expired or was already used. Start "
                "connecting again from the app.",
            )
        if status == REQUEST_OTHER_SESSION:
            raise _refused(
                HTTPStatus.FORBIDDEN,
                "request_other_session",
                "This sign-in request was opened in another browser session.",
            )
        raise _refused(
            HTTPStatus.FORBIDDEN,
            "csrf_invalid",
            "This page is out of date. Reload it and try again.",
        )

    # -- the decision ------------------------------------------------------------
    async def decide(
        self,
        request_id: str,
        user: User,
        *,
        csrf_token: str,
        approve: bool,
        workspace_id: Optional[str] = None,
        scopes: Iterable[str] = (),
        acknowledged: Iterable[str] = (),
    ) -> str:
        """Approve or deny; returns where the browser goes next (the client's
        redirect URI with ``code`` or ``error``, ``state`` and ``iss``)."""
        if not user.sid:
            raise _refused(
                HTTPStatus.UNAUTHORIZED,
                "session_required",
                "Sign in again to connect an app.",
            )
        expected = csrf_hash(csrf_token or "")

        def check_csrf(stored: str) -> bool:
            return bool(csrf_token) and hmac.compare_digest(stored, expected)

        if not approve:
            status, request = await self._repo.claim_request(
                request_id, user.sid, check_csrf, self._clock()
            )
            self._raise_for(status)
            return self._error_redirect(
                request, "access_denied", "The person declined to connect the app."
            )

        # everything is checked before the request is used up, so a refusal
        # (a scope, a workspace) can be corrected on the page
        pending = await self._repo.get_request(request_id)
        if pending is None:
            self._raise_for(REQUEST_GONE)
        workspace = await self._find_workspace(workspace_id) if workspace_id else None
        if workspace is None:
            raise _refused(
                HTTPStatus.BAD_REQUEST, "workspace_required", "Choose a workspace."
            )
        chosen = sorted(set(scopes))
        await self._check(user, workspace, pending, chosen, set(acknowledged))

        status, request = await self._repo.claim_request(
            request_id, user.sid, check_csrf, self._clock()
        )
        self._raise_for(status)
        client = await self._client(request)
        await audit.record_or_refuse(
            self._audit,
            OAUTH_APP_CONNECTED,
            workspace.id,
            user,
            client_id=client.client_id,
            oauth_scopes=chosen,
        )
        grant = await self._tokens.grant(
            user_id=str(user.id),
            workspace_id=workspace.id,
            client_id=client.client_id,
            client_name=client.name,
            scopes=chosen,
            resource=request.resource,
            acknowledged=acknowledged,
        )
        # a rule switched on while this ran: check again now the grant exists
        current = await self._find_workspace(str(workspace.id))
        again = await self.eligibility(user, current) if current else None
        if (
            again is None
            or not again.may_connect
            or not set(chosen) <= set(again.scopes)
        ):
            await self._tokens.revoke_grant(
                grant,
                (
                    REVOKED_APPS_OFF
                    if again is not None and again.reason == APPS_OFF
                    else REVOKED_APPS_RESTRICTED
                ),
            )
            raise _refused(
                HTTPStatus.CONFLICT,
                "workspace_rule_changed",
                "The workspace's rules changed while you were connecting. Start "
                "again from the app.",
            )
        code = await self._tokens.issue_code(
            grant,
            redirect_uri=request.redirect_uri,
            code_challenge=request.code_challenge,
        )
        params = {"code": code}
        if request.state is not None:
            params["state"] = request.state
        params["iss"] = issuer()
        return _with_query(request.redirect_uri, params)

    async def _check(
        self,
        user: User,
        workspace,
        request: OAuthRequestDocument,
        chosen: List[str],
        acknowledged: set,
    ) -> None:
        allowed = await self.eligibility(user, workspace)
        if not allowed.may_connect:
            if allowed.reason in (SSO_REQUIRED, MFA_REQUIRED):
                raise _refused(
                    HTTPStatus.FORBIDDEN,
                    allowed.reason,
                    "This workspace asks you to sign in with single sign-on or a "
                    "second factor first.",
                )
            raise _refused(
                HTTPStatus.FORBIDDEN,
                "workspace_not_allowed",
                {
                    ADMINS_ONLY: "Only admins of this workspace may connect apps.",
                    APPS_OFF: "This workspace does not allow connecting apps.",
                }.get(allowed.reason, "You can't connect an app in this workspace."),
            )
        if not [s for s in chosen if s != OFFLINE_ACCESS]:
            raise _refused(
                HTTPStatus.BAD_REQUEST,
                "scope_required",
                "Choose at least one permission.",
            )
        for scope in chosen:
            if scope not in request.scopes:
                raise _refused(
                    HTTPStatus.BAD_REQUEST,
                    "scope_not_requested",
                    f"The app did not ask for '{scope}'.",
                )
            if scope not in allowed.scopes:
                # the code API keys use
                raise _refused(
                    HTTPStatus.FORBIDDEN,
                    "scope_not_allowed_by_role",
                    f"Your role in this workspace can't grant '{scope}'.",
                )
        missing = sorted(set(chosen) & ACKNOWLEDGED_SCOPES - acknowledged)
        if missing:
            raise _refused(
                HTTPStatus.BAD_REQUEST,
                "acknowledgement_required",
                "Confirm that the app may read this: " + ", ".join(missing) + ".",
            )

    def _error_redirect(
        self, request: OAuthRequestDocument, error: str, description: str
    ) -> str:
        params = {"error": error, "error_description": description}
        if request.state is not None:
            params["state"] = request.state
        params["iss"] = issuer()
        return _with_query(request.redirect_uri, params)

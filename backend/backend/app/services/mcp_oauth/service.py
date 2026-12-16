"""Grants, authorization codes and tokens of the MCP server's OAuth sign-in
(docs/mcp-oauth-design.md, "Tokens" and "Rights").

* Opaque random values, stored only as their SHA-256 (like API keys): access
  tokens ``bco_…`` (``MCP_OAUTH_ACCESS_TTL_SECONDS``), refresh tokens ``bcr_…``
  (single use, sliding ``MCP_OAUTH_REFRESH_TTL_DAYS``, never past the grant's
  ``MCP_OAUTH_REFRESH_MAX_DAYS``), codes (60 seconds, single use, PKCE S256).
* A refresh token used twice revokes the grant, except within
  ``MCP_OAUTH_REFRESH_GRACE_SECONDS`` of its rotation: then the same new pair is
  returned, so a client that lost the response (a timeout, a deploy) or two of
  its workers refreshing at once do not sign the person out. The pair is kept
  for that window encrypted with a key derived from the presented refresh token
  itself, which only its holder has: a copy of the database alone opens nothing,
  and no server key is involved.
* Every token is bound to its grant's ``resource`` (the MCP server's URL,
  ``MCP_OAUTH_RESOURCE_URL``) and accepted only while the grant is live.

Nothing here reads a request: the routes (``/token``, ``/revoke``, the consent
decision) and the MCP middleware call it. Errors are :class:`OAuthError`, whose
``error`` is the RFC 6749 code the token endpoint answers with.
"""

import base64
import datetime as dt
import hashlib
import hmac
import json
import re
import secrets
from dataclasses import dataclass
from typing import Callable, Iterable, List, Optional

from common.clock import utcnow
from common.ids import RecordId
from cryptography.fernet import Fernet, InvalidToken
from loguru import logger

from backend.app.repositories.postgres.mcp_oauth import (
    CODE_OK,
    CODE_REUSED,
    REFRESH_ISSUED,
    REFRESH_REPLAYED,
    REFRESH_REUSED,
    PostgresMcpOAuthRepository,
)
from backend.app.schemas.mcp_oauth import (
    ACCESS,
    REFRESH,
    REVOKED_ACCOUNT_DELETED,
    REVOKED_WORKSPACE_DELETED,
    OAuthCodeDocument,
    OAuthGrantDocument,
    OAuthTokenDocument,
)
from backend.app.services.mcp_oauth.key import (
    OFFLINE_ACCESS,
    OAuthGrantKey,
    grant_key,
)
from backend.config import settings

ACCESS_PREFIX = "bco_"
REFRESH_PREFIX = "bcr_"
CODE_TTL = dt.timedelta(seconds=60)
# a grant's last use is written at most this often (not on every call)
TOUCH_EVERY = dt.timedelta(seconds=60)

# What a token may be granted: the scopes the MCP tools use, and
# offline_access (a refresh token). Never forms:delete, deletion_requests:write
# or submissions:write.
TOOL_SCOPES = ("forms:read", "forms:write", "responses:read", "deletion_requests:read")
TOKEN_SCOPES = frozenset(TOOL_SCOPES + (OFFLINE_ACCESS,))
# Scopes that need the person's explicit acknowledgement at consent: they hand
# respondents' answers, or their contact details, to the client.
ACKNOWLEDGED_SCOPES = frozenset({"responses:read", "deletion_requests:read"})


def grantable_scopes(held: Iterable) -> List[str]:
    """The tool scopes a person holding the permissions ``held`` (their
    ``effective_permissions`` in a workspace) may grant: those whose every
    ``SCOPE_PERMISSIONS`` permission they hold. No export elevation, unlike a
    key with a Reviewer or Viewer role, since a token has no admin step. The
    consent page offers these, and a tool refusal asks the client to sign in
    again only for one of them."""
    # imported here: api_access imports this package's key module
    from backend.app.services.api_access import SCOPE_PERMISSIONS

    held = set(held)
    return [s for s in TOOL_SCOPES if set(SCOPE_PERMISSIONS[s]) <= held]


# RFC 7636 §4.1: 43 to 128 characters of [A-Z a-z 0-9 - . _ ~]
_VERIFIER = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_CHALLENGE = re.compile(r"^[A-Za-z0-9\-_]{43}$")
_SEAL_CONTEXT = b"bettercollected mcp-oauth refresh successor v1"


class OAuthError(Exception):
    """An OAuth error answer: ``error`` is the RFC 6749 code
    (``invalid_grant``, ``invalid_scope``, ``invalid_request``, …)."""

    def __init__(self, error: str, description: str):
        super().__init__(description)
        self.error = error
        self.description = description


@dataclass(frozen=True)
class TokenPair:
    access_token: str
    expires_in: int
    scope: str
    refresh_token: Optional[str] = None

    def response(self) -> dict:
        """The token endpoint's JSON body (RFC 6749 §5.1)."""
        body = {
            "access_token": self.access_token,
            "token_type": "Bearer",
            "expires_in": self.expires_in,
            "scope": self.scope,
        }
        if self.refresh_token:
            body["refresh_token"] = self.refresh_token
        return body


def token_hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def canonical_resource(url: Optional[str]) -> Optional[str]:
    """The resource URL with exactly one trailing slash. Nothing else is
    normalised: no case folding, and a query or fragment is refused."""
    if not url:
        return None
    url = url.strip()
    if "?" in url or "#" in url:
        return None
    return url.rstrip("/") + "/"


def configured_resource() -> Optional[str]:
    return canonical_resource(settings.mcp_oauth.RESOURCE_URL)


def api_root() -> Optional[str]:
    """``https://<host>/api/v1``, from the configured resource URL
    (``https://<host>/api/v1/mcp/``); None without one."""
    resource = configured_resource()
    return resource.rstrip("/").rsplit("/", 1)[0] if resource else None


def issuer() -> Optional[str]:
    """The authorization server's issuer (RFC 8414): ``<api root>/oauth``."""
    root = api_root()
    return f"{root}/oauth" if root else None


def oauth_enabled() -> bool:
    return bool(settings.mcp_oauth.ENABLED)


def pkce_matches(verifier: str, challenge: str) -> bool:
    """S256 only (RFC 7636 §4.6); ``plain`` is never accepted."""
    if not verifier or not _VERIFIER.match(verifier):
        return False
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    computed = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
    return hmac.compare_digest(computed, challenge or "")


def valid_challenge(challenge: str) -> bool:
    return bool(challenge) and bool(_CHALLENGE.match(challenge))


def _sealer(refresh_token: str) -> Fernet:
    key = hmac.new(refresh_token.encode(), _SEAL_CONTEXT, hashlib.sha256).digest()
    return Fernet(base64.urlsafe_b64encode(key))


def _scope_text(scopes: Iterable[str]) -> str:
    return " ".join(sorted(set(scopes)))


class McpOAuthService:
    def __init__(
        self,
        repo: PostgresMcpOAuthRepository,
        clock: Callable[[], dt.datetime] = utcnow,
        audit_repo=None,
    ):
        self._repo = repo
        self._clock = clock
        # the workspace audit log, for a reused code or refresh token
        self._audit = audit_repo

    # -- settings --------------------------------------------------------------
    @staticmethod
    def _access_ttl() -> dt.timedelta:
        return dt.timedelta(seconds=settings.mcp_oauth.ACCESS_TTL_SECONDS)

    @staticmethod
    def _refresh_ttl() -> dt.timedelta:
        return dt.timedelta(days=settings.mcp_oauth.REFRESH_TTL_DAYS)

    @staticmethod
    def _grace() -> dt.timedelta:
        return dt.timedelta(seconds=max(0, settings.mcp_oauth.REFRESH_GRACE_SECONDS))

    # -- grants (the consent decision) ------------------------------------------
    async def grant(
        self,
        *,
        user_id: str,
        workspace_id,
        client_id: str,
        client_name: str,
        scopes: Iterable[str],
        resource: str,
        acknowledged: Iterable[str] = (),
    ) -> OAuthGrantDocument:
        """Record the person's consent: their live grant for this client in this
        workspace is updated (re-consent), or a new one made. Checks only what a
        grant is; who may grant which scope (their role) is the consent
        decision's to check first."""
        scopes = sorted(set(scopes))
        unknown = [s for s in scopes if s not in TOKEN_SCOPES]
        if unknown or not [s for s in scopes if s != OFFLINE_ACCESS]:
            raise OAuthError(
                "invalid_scope",
                f"Unknown or missing scopes: {', '.join(unknown) or 'none granted'}.",
            )
        missing_ack = sorted(set(scopes) & ACKNOWLEDGED_SCOPES - set(acknowledged))
        if missing_ack:
            raise OAuthError(
                "invalid_scope",
                "These scopes need an explicit acknowledgement: "
                + ", ".join(missing_ack)
                + ".",
            )
        canonical = canonical_resource(resource)
        if canonical is None:
            raise OAuthError("invalid_target", "The resource is not a valid URL.")
        now = self._clock()

        def apply(grant: Optional[OAuthGrantDocument]) -> OAuthGrantDocument:
            if grant is None:
                grant = OAuthGrantDocument(
                    user_id=str(user_id),
                    workspace_id=RecordId(str(workspace_id)),
                    client_id=client_id,
                    client_name=client_name,
                    resource=canonical,
                    expires_at=now
                    + dt.timedelta(days=settings.mcp_oauth.REFRESH_MAX_DAYS),
                )
            grant.client_name = client_name
            grant.scopes = scopes
            grant.resource = canonical
            reads = "responses:read" in scopes
            if reads and grant.responses_read_acknowledged_at is None:
                grant.responses_read_acknowledged_at = now
            elif not reads:
                grant.responses_read_acknowledged_at = None
            grant.updated_at = now
            return grant

        return await self._repo.consent(
            str(user_id), workspace_id, client_id, now, apply
        )

    # -- codes -------------------------------------------------------------------
    async def issue_code(
        self,
        grant: OAuthGrantDocument,
        *,
        redirect_uri: str,
        code_challenge: str,
    ) -> str:
        """A single-use code for ``grant``, bound to the redirect URI and the
        PKCE challenge (S256) of the authorization request."""
        if not valid_challenge(code_challenge):
            raise OAuthError(
                "invalid_request", "A PKCE S256 code_challenge is required."
            )
        code = secrets.token_urlsafe(32)
        await self._repo.add_code(
            OAuthCodeDocument(
                code_hash=token_hash(code),
                grant_id=str(grant.id),
                client_id=grant.client_id,
                redirect_uri=redirect_uri,
                code_challenge=code_challenge,
                resource=grant.resource,
                expires_at=self._clock() + CODE_TTL,
            )
        )
        return code

    async def exchange_code(
        self,
        *,
        code: str,
        client_id: str,
        redirect_uri: str,
        code_verifier: str,
        resource: Optional[str],
    ) -> TokenPair:
        """``grant_type=authorization_code``. The code is used up whatever
        follows; a code presented twice revokes its grant. ``resource`` is
        required (RFC 8707; ChatGPT and Claude send it): the token endpoint
        passes what the client sent, and a missing one is refused here, so no
        caller of this service can skip it."""
        if not resource:
            raise OAuthError("invalid_target", "The resource parameter is required.")
        now = self._clock()
        status, stored, grant = await self._repo.claim_code(token_hash(code or ""), now)
        if status == CODE_REUSED:
            logger.warning(
                "mcp-oauth: code presented twice, grant {} revoked",
                stored.grant_id if stored else None,
            )
            if stored is not None:
                await self._audit_reuse(stored.grant_id)
            raise OAuthError(
                "invalid_grant", "The authorization code was already used."
            )
        if status != CODE_OK:
            raise OAuthError(
                "invalid_grant", "The authorization code is invalid or expired."
            )
        if (
            stored.client_id != client_id
            or stored.redirect_uri != redirect_uri
            or not pkce_matches(code_verifier, stored.code_challenge)
        ):
            raise OAuthError("invalid_grant", "The authorization code does not match.")
        if canonical_resource(resource) != stored.resource:
            raise OAuthError(
                "invalid_target", "The resource does not match the code's."
            )
        access, refresh, pair = self._new_pair(grant, now, parent_id=None)
        await self._repo.add_tokens(*[t for t in (access, refresh) if t is not None])
        return pair

    # -- tokens ------------------------------------------------------------------
    def _new_pair(self, grant: OAuthGrantDocument, now: dt.datetime, parent_id):
        access_value = ACCESS_PREFIX + secrets.token_hex(32)
        access_until = min(now + self._access_ttl(), grant.expires_at)
        access = OAuthTokenDocument(
            id=RecordId(),
            token_hash=token_hash(access_value),
            grant_id=str(grant.id),
            client_id=grant.client_id,
            kind=ACCESS,
            expires_at=access_until,
        )
        refresh = refresh_value = None
        if OFFLINE_ACCESS in grant.scopes:
            refresh_value = REFRESH_PREFIX + secrets.token_hex(32)
            refresh = OAuthTokenDocument(
                id=RecordId(),
                token_hash=token_hash(refresh_value),
                grant_id=str(grant.id),
                client_id=grant.client_id,
                kind=REFRESH,
                parent_id=parent_id,
                expires_at=min(now + self._refresh_ttl(), grant.expires_at),
            )
        pair = TokenPair(
            access_token=access_value,
            expires_in=max(0, int((access_until - now).total_seconds())),
            scope=_scope_text(grant.scopes),
            refresh_token=refresh_value,
        )
        return access, refresh, pair

    async def refresh(
        self, *, refresh_token: str, client_id: str, resource: Optional[str] = None
    ) -> TokenPair:
        """``grant_type=refresh_token`` (rotating; see the module notes)."""
        now = self._clock()
        made = {}

        def make_pair(grant, presented):
            access, refresh, pair = self._new_pair(grant, now, str(presented.id))
            made["pair"] = pair
            sealed = (
                _sealer(refresh_token)
                .encrypt(
                    json.dumps(
                        {
                            "a": pair.access_token,
                            "r": pair.refresh_token,
                            "until": access.expires_at.isoformat(),
                            "scope": pair.scope,
                        }
                    ).encode()
                )
                .decode()
            )
            return access, refresh, sealed

        if not (refresh_token or "").startswith(REFRESH_PREFIX):
            raise OAuthError("invalid_grant", "The refresh token is invalid.")
        if resource is not None:
            # before anything changes: a wrong resource is refused, not rotated
            presented = await self._repo.find_token(token_hash(refresh_token))
            grant = presented and await self._repo.get_grant(presented.grant_id)
            if grant is not None and canonical_resource(resource) != grant.resource:
                raise OAuthError(
                    "invalid_target", "The resource does not match the grant's."
                )
        outcome = await self._repo.rotate_refresh(
            token_hash(refresh_token), client_id, now, make_pair, self._grace()
        )
        if outcome.status == REFRESH_ISSUED:
            return made["pair"]
        if outcome.status == REFRESH_REPLAYED:
            try:
                stored = json.loads(
                    _sealer(refresh_token).decrypt(outcome.sealed.encode())
                )
            except (InvalidToken, ValueError):
                raise OAuthError("invalid_grant", "The refresh token is invalid.")
            until = dt.datetime.fromisoformat(stored["until"])
            return TokenPair(
                access_token=stored["a"],
                expires_in=max(0, int((until - now).total_seconds())),
                scope=stored["scope"],
                refresh_token=stored["r"],
            )
        if outcome.status == REFRESH_REUSED:
            logger.warning(
                "mcp-oauth: refresh token reused, grant {} revoked", outcome.grant.id
            )
            await self._audit_reuse(str(outcome.grant.id))
        raise OAuthError("invalid_grant", "The refresh token is invalid.")

    async def revoke(self, *, token: str, client_id: str) -> None:
        """RFC 7009: revoke an access or refresh token of ``client_id``. An
        unknown token is not an error (§2.2)."""
        if token:
            await self._repo.revoke_token(token_hash(token), client_id, self._clock())

    async def authenticate(self, access_token: str) -> Optional[OAuthGrantKey]:
        """The caller a Bearer access token acts as, or None: switched off, not
        an access token, unknown, expired, revoked, of an ended grant, or
        issued for another resource than this server's."""
        if not oauth_enabled() or not (access_token or "").startswith(ACCESS_PREFIX):
            return None
        expected = configured_resource()
        if expected is None:
            logger.warning("mcp-oauth: MCP_OAUTH_RESOURCE_URL is unset; token refused")
            return None
        now = self._clock()
        found = await self._repo.live_access(token_hash(access_token), now)
        if found is None:
            return None
        _token, grant = found
        if grant.resource != expected:
            return None
        if grant.last_used_at is None or now - grant.last_used_at >= TOUCH_EVERY:
            await self._repo.touch_grant(str(grant.id), now)
            grant.last_used_at = now
        return grant_key(grant)

    # -- the lifecycle (services/api_key_lifecycle.py calls these) ---------------
    async def _audit_reuse(self, grant_id: str) -> None:
        """A reused code or refresh token revoked the grant: say so in the
        workspace's audit log (best effort; the revocation already happened)."""
        if self._audit is None:
            return
        grant = await self._repo.get_grant(str(grant_id))
        if grant is None:
            return
        # imported here: the audit helpers import services that import this one
        from backend.app.schemas.workspace_audit_event import OAUTH_TOKEN_REUSE
        from backend.app.services.api_key_lifecycle import SystemActor
        from backend.app.services.form_access import audit

        await audit.record(
            self._audit,
            OAUTH_TOKEN_REUSE,
            grant.workspace_id,
            SystemActor("system"),
            grant_id=str(grant.id),
            client_id=grant.client_id,
            target_user_id=grant.user_id,
            reason=grant.revoked_reason,
        )

    async def revoke_grant(self, grant: OAuthGrantDocument, reason: str) -> bool:
        """Revoke one grant, and with it every token it gave."""
        return await self._repo.revoke_grant(str(grant.id), reason, self._clock())

    async def revoke_member(self, workspace_id, user_id, reason: str) -> List[str]:
        """The person's grants in this workspace (removed, deprovisioned)."""
        return await self._repo.revoke_grants(
            reason, self._clock(), user_id=str(user_id), workspace_ids=[workspace_id]
        )

    async def revoke_account(self, user_id) -> List[str]:
        """Every grant of a deleted account."""
        return await self._repo.revoke_grants(
            REVOKED_ACCOUNT_DELETED, self._clock(), user_id=str(user_id)
        )

    async def revoke_workspaces(
        self, workspace_ids: Iterable, reason: str = REVOKED_WORKSPACE_DELETED
    ) -> List[str]:
        """Every grant of these workspaces (deleted, or SSO or a second factor
        now required there)."""
        return await self._repo.revoke_grants(
            reason, self._clock(), workspace_ids=list(workspace_ids)
        )

    async def purge(self) -> int:
        return await self._repo.purge(self._clock())

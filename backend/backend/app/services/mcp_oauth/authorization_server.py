"""The authorization server of the MCP server's OAuth sign-in
(docs/mcp-oauth-design.md, "Endpoints"): the metadata documents, and what
``/authorize``, ``/token`` and ``/revoke`` decide. The routes
(``controllers/mcp_oauth_router.py``) only read the request and write the
answer.

``/authorize`` validates the request in the order RFC 6749 §4.1.2.1 asks:
until the client and its redirect URI are known to be good, an error is shown
on our own page and never redirected (so this is not an open redirect); after
that, errors go back to the client's redirect URI with ``error``, ``state``
and ``iss`` (RFC 9207). A valid request is stored for the consent page
(10 minutes, single use) and the browser is sent there.

Everything answers 404 while ``MCP_OAUTH_ENABLED`` is off or
``MCP_OAUTH_RESOURCE_URL`` is unset: the issuer is derived from the resource
URL, never from a request's Host header.
"""

import datetime as dt
from dataclasses import dataclass
from typing import Callable, List, Mapping, Optional
from urllib.parse import urlencode, urlsplit

from common.clock import utcnow

from backend.app.repositories.postgres.mcp_oauth import PostgresMcpOAuthRepository
from backend.app.schemas.mcp_oauth import OAuthRequestDocument
from backend.app.services.mcp_oauth.clients import (
    McpOAuthClients,
    redirect_uri_matches,
)
from backend.app.services.mcp_oauth.key import OFFLINE_ACCESS
from backend.app.services.mcp_oauth.service import (
    TOKEN_SCOPES,
    TOOL_SCOPES,
    McpOAuthService,
    OAuthError,
    canonical_resource,
    configured_resource,
    issuer,
    oauth_enabled,
    valid_challenge,
)
from backend.config import settings

REQUEST_TTL = dt.timedelta(minutes=10)
MAX_STATE_LENGTH = 1024
SCOPES_SUPPORTED = list(TOOL_SCOPES) + [OFFLINE_ACCESS]
CONSENT_PATH = "/oauth/authorize"

Params = Mapping[str, List[str]]


class NotAvailable(Exception):
    """OAuth sign-in is off, or has no resource URL: the routes answer 404."""


class AuthorizePageError(Exception):
    """An ``/authorize`` error shown on our page: the client or its redirect
    URI is not known to be good, so nothing is sent back to it."""

    def __init__(self, description: str):
        super().__init__(description)
        self.description = description


def available() -> bool:
    return oauth_enabled() and configured_resource() is not None


def _require_available() -> None:
    if not available():
        raise NotAvailable()


def _one(params: Params, name: str) -> Optional[str]:
    """The single value of a parameter, or None. Sent more than once:
    ``invalid_request`` (RFC 6749 §3.1 and §3.2)."""
    values = params.get(name) or []
    if len(values) > 1:
        raise OAuthError("invalid_request", f"The {name} parameter is repeated.")
    return values[0] if values else None


def _required(params: Params, name: str) -> str:
    value = _one(params, name)
    if not value:
        raise OAuthError("invalid_request", f"The {name} parameter is required.")
    return value


def parse_scopes(value: Optional[str]) -> List[str]:
    """The requested scopes; none asked for means every supported one (the
    consent screen narrows them). Unknown ones, or only ``offline_access``,
    are ``invalid_scope``."""
    if value is None or not value.strip():
        return list(SCOPES_SUPPORTED)
    scopes = sorted(set(value.split()))
    unknown = [s for s in scopes if s not in TOKEN_SCOPES]
    if unknown:
        raise OAuthError("invalid_scope", f"Unknown scopes: {', '.join(unknown)}.")
    if not [s for s in scopes if s != OFFLINE_ACCESS]:
        raise OAuthError("invalid_scope", "No scope a tool uses was asked for.")
    return scopes


def error_redirect(
    redirect_uri: str, error: str, description: str, state: Optional[str]
) -> str:
    """The client's redirect URI with an error (RFC 6749 §4.1.2.1, RFC 9207)."""
    params = {"error": error, "error_description": description}
    if state is not None:
        params["state"] = state
    params["iss"] = issuer()
    separator = "&" if urlsplit(redirect_uri).query else "?"
    return redirect_uri + separator + urlencode(params)


def protected_resource_metadata(bare: bool = False) -> dict:
    """RFC 9728 §2. ``bare``: for a client that connects to ``…/mcp``, so its
    §3.3 check (``resource`` identical to the URL it uses) passes."""
    _require_available()
    resource = configured_resource()
    return {
        "resource": resource.rstrip("/") if bare else resource,
        "authorization_servers": [issuer()],
        "scopes_supported": SCOPES_SUPPORTED,
        "bearer_methods_supported": ["header"],
        "resource_name": "bettercollected",
    }


def authorization_server_metadata() -> dict:
    """RFC 8414 §2."""
    _require_available()
    base = issuer()
    return {
        "issuer": base,
        "authorization_endpoint": f"{base}/authorize",
        "token_endpoint": f"{base}/token",
        "registration_endpoint": f"{base}/register",
        "revocation_endpoint": f"{base}/revoke",
        "response_types_supported": ["code"],
        "response_modes_supported": ["query"],
        "grant_types_supported": ["authorization_code", "refresh_token"],
        "code_challenge_methods_supported": ["S256"],
        "token_endpoint_auth_methods_supported": ["none"],
        "revocation_endpoint_auth_methods_supported": ["none"],
        "scopes_supported": SCOPES_SUPPORTED,
        "client_id_metadata_document_supported": True,
        "authorization_response_iss_parameter_supported": True,
    }


@dataclass(frozen=True)
class AuthorizeResult:
    """Where ``/authorize`` sends the browser: the consent page, or the
    client's redirect URI with an error."""

    location: str
    request: Optional[OAuthRequestDocument] = None


class McpOAuthAuthorizationServer:
    def __init__(
        self,
        repo: PostgresMcpOAuthRepository,
        tokens: McpOAuthService,
        clients: McpOAuthClients,
        clock: Callable[[], dt.datetime] = utcnow,
    ):
        self._repo = repo
        self._tokens = tokens
        self._clients = clients
        self._clock = clock

    # -- /authorize --------------------------------------------------------------
    async def authorize(self, params: Params) -> AuthorizeResult:
        _require_available()
        try:
            client_id = _required(params, "client_id")
            redirect_uri = _required(params, "redirect_uri")
            client = await self._clients.resolve(client_id)
        except OAuthError as error:
            raise AuthorizePageError(error.description)
        if not redirect_uri_matches(redirect_uri, client.redirect_uris):
            raise AuthorizePageError(
                "The redirect URI is not registered for this client, or not allowed."
            )
        # from here on, errors go back to the client
        try:
            state = _one(params, "state")
        except OAuthError as error:
            return AuthorizeResult(
                error_redirect(redirect_uri, error.error, error.description, None)
            )
        if state is not None and len(state) > MAX_STATE_LENGTH:
            # not echoed back: the error URL would carry what was refused
            return AuthorizeResult(
                error_redirect(
                    redirect_uri,
                    "invalid_request",
                    "The state parameter is too long.",
                    None,
                )
            )
        try:
            if _one(params, "response_type") != "code":
                raise OAuthError(
                    "unsupported_response_type", "Only response_type=code is supported."
                )
            if _one(params, "code_challenge_method") != "S256":
                raise OAuthError(
                    "invalid_request",
                    "PKCE with code_challenge_method=S256 is required.",
                )
            challenge = _one(params, "code_challenge")
            if not valid_challenge(challenge or ""):
                raise OAuthError(
                    "invalid_request", "A PKCE S256 code_challenge is required."
                )
            resource = canonical_resource(_one(params, "resource"))
            if resource is None or resource != configured_resource():
                raise OAuthError(
                    "invalid_target", "The resource must be this MCP server's URL."
                )
            scopes = parse_scopes(_one(params, "scope"))
        except OAuthError as error:
            return AuthorizeResult(
                error_redirect(redirect_uri, error.error, error.description, state)
            )
        request = OAuthRequestDocument(
            client_id=client.client_id,
            redirect_uri=redirect_uri,
            code_challenge=challenge,
            resource=resource,
            scopes=scopes,
            state=state,
            expires_at=self._clock() + REQUEST_TTL,
        )
        await self._repo.add_request(request)
        consent = settings.api_settings.CLIENT_URL.rstrip("/") + CONSENT_PATH
        return AuthorizeResult(
            f"{consent}?{urlencode({'request': str(request.id)})}", request
        )

    # -- /token ------------------------------------------------------------------
    async def token(self, form: Params) -> dict:
        """The token endpoint's JSON body (RFC 6749 §5.1), or raises
        :class:`OAuthError` (§5.2)."""
        _require_available()
        grant_type = _required(form, "grant_type")
        client_id = _required(form, "client_id")
        if grant_type == "authorization_code":
            pair = await self._tokens.exchange_code(
                code=_required(form, "code"),
                client_id=client_id,
                redirect_uri=_required(form, "redirect_uri"),
                code_verifier=_required(form, "code_verifier"),
                resource=_one(form, "resource"),
            )
        elif grant_type == "refresh_token":
            pair = await self._tokens.refresh(
                refresh_token=_required(form, "refresh_token"),
                client_id=client_id,
                resource=_one(form, "resource"),
            )
        else:
            raise OAuthError(
                "unsupported_grant_type",
                "Only authorization_code and refresh_token are supported.",
            )
        return pair.response()

    # -- /revoke -----------------------------------------------------------------
    async def revoke(self, form: Params) -> None:
        """RFC 7009 §2.1: an unknown token, or another client's, is not an
        error, and changes nothing."""
        _require_available()
        token = _required(form, "token")
        client_id = _required(form, "client_id")
        _one(form, "token_type_hint")  # either kind is looked up; repeated: refused
        await self._tokens.revoke(token=token, client_id=client_id)

    # -- /register ---------------------------------------------------------------
    async def register(self, metadata) -> dict:
        _require_available()
        return (await self._clients.register(metadata)).response()

"""The routes of the MCP server's OAuth authorization server
(``services/mcp_oauth/authorization_server.py``, docs/mcp-oauth-design.md):

* ``GET /.well-known/oauth-protected-resource`` (RFC 9728; ``?form=bare`` for
  the MCP address without the trailing slash);
* ``GET /oauth/.well-known/oauth-authorization-server`` (RFC 8414) and its
  OpenID Connect discovery alias, which some clients try first;
* ``GET /oauth/authorize``: validates the request and sends the browser to the
  consent page, or shows the error on our page;
* ``POST /oauth/token``, ``POST /oauth/revoke`` (form-encoded) and
  ``POST /oauth/register`` (JSON, RFC 7591).

Every route answers 404 while ``MCP_OAUTH_ENABLED`` is off. ``/authorize``,
``/token``, ``/register`` and ``/revoke`` are rate-limited per client address
(``/register`` also overall). Token responses are never cached, and no token,
code or verifier is logged.
"""

import html
import json
from http import HTTPStatus
from typing import Optional
from urllib.parse import parse_qs

from classy_fastapi import Routable, get, post
from fastapi import Request
from loguru import logger
from starlette.responses import JSONResponse, RedirectResponse, Response

from backend.app.container import container
from backend.app.exceptions import HTTPException
from backend.app.router import router
from backend.app.services.mcp_oauth.authorization_server import (
    AuthorizePageError,
    NotAvailable,
    authorization_server_metadata,
    available,
    protected_resource_metadata,
)
from backend.app.services.mcp_oauth.service import OAuthError
from backend.app.utils.client_ip import limit_client_ip

MAX_BODY_BYTES = 16 * 1024
NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
METADATA_CACHE = {"Cache-Control": "public, max-age=300"}
PAGE_HEADERS = {
    **NO_STORE,
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
}

# (scope, limit, window seconds); per client address
LIMIT_AUTHORIZE = ("mcp-oauth-authorize", 60, 60)
LIMIT_TOKEN = ("mcp-oauth-token", 120, 60)
LIMIT_REVOKE = ("mcp-oauth-revoke", 60, 60)
LIMIT_REGISTER = ("mcp-oauth-register", 20, 3600)
# and every registration together
LIMIT_REGISTER_ALL = ("mcp-oauth-register-all", 500, 3600)


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=HTTPStatus.NOT_FOUND,
        content={"code": "not_found", "message": "Not found."},
    )


def _oauth_error(error: OAuthError) -> JSONResponse:
    """RFC 6749 §5.2: 400, or 401 for ``invalid_client``."""
    status = (
        HTTPStatus.UNAUTHORIZED
        if error.error == "invalid_client"
        else HTTPStatus.BAD_REQUEST
    )
    return JSONResponse(
        {"error": error.error, "error_description": error.description},
        status_code=status,
        headers=NO_STORE,
    )


def _page(title: str, message: str, status: int) -> Response:
    """Our own error page for ``/authorize``: plain, no script, not framable."""
    body = (
        "<!doctype html><html lang=en><head><meta charset=utf-8>"
        '<meta name=robots content="noindex">'
        '<meta name=viewport content="width=device-width, initial-scale=1">'
        f"<title>{html.escape(title)}</title>"
        "<style>body{font-family:system-ui,sans-serif;max-width:32rem;"
        "margin:4rem auto;padding:0 1rem;color:#1f2937}h1{font-size:1.25rem}"
        "</style></head><body>"
        f"<h1>{html.escape(title)}</h1><p>{html.escape(message)}</p>"
        "<p>Close this window and try connecting again from your app.</p>"
        "</body></html>"
    )
    return Response(
        body, status_code=status, media_type="text/html", headers=PAGE_HEADERS
    )


async def _over_limit(request: Request, *limits) -> Optional[int]:
    """Seconds to wait when a limit is reached, else None. ``limits`` are
    ``(scope, limit, window, overall)``: an overall limit counts every
    request together, the others each client address (requests whose address
    can't be told share one budget)."""
    limiter = container.rate_limiter()
    address = limit_client_ip(request) or "unknown"
    for scope, limit, window, overall in limits:
        verdict = await limiter.hit(scope, "all" if overall else address, limit, window)
        if not verdict.allowed:
            if overall:
                # every client is refused now, not one address: say why
                logger.warning(
                    "mcp-oauth: the overall {} limit ({} per {} s) is reached; "
                    "refused for {} s",
                    scope,
                    limit,
                    window,
                    verdict.retry_after,
                )
            return verdict.retry_after
    return None


def _per_address(limit) -> tuple:
    return (*limit, False)


def _overall(limit) -> tuple:
    return (*limit, True)


def _slow_down(retry_after: int) -> JSONResponse:
    return JSONResponse(
        {
            "error": "temporarily_unavailable",
            "error_description": "Too many requests. Try again shortly.",
        },
        status_code=HTTPStatus.TOO_MANY_REQUESTS,
        headers={**NO_STORE, "Retry-After": str(retry_after)},
    )


async def _body(request: Request) -> Optional[bytes]:
    """The request body, or None when it is larger than ``MAX_BODY_BYTES``."""
    length = request.headers.get("content-length")
    if length and length.isdigit() and int(length) > MAX_BODY_BYTES:
        return None
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_BODY_BYTES:
            return None
    return body


async def _form(request: Request) -> dict:
    """A form-encoded body as ``{name: [values]}``, or raises
    ``invalid_request``."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip()
    if content_type.lower() != "application/x-www-form-urlencoded":
        raise OAuthError(
            "invalid_request", "The body must be application/x-www-form-urlencoded."
        )
    body = await _body(request)
    if body is None:
        raise OAuthError("invalid_request", "The request is too large.")
    try:
        return parse_qs(
            body.decode("utf-8"), keep_blank_values=False, strict_parsing=False
        )
    except (UnicodeDecodeError, ValueError):
        raise OAuthError("invalid_request", "The body could not be read.")


@router(prefix="", tags=["MCP OAuth"])
class McpOAuthRouter(Routable):
    # -- metadata ----------------------------------------------------------------
    @get("/.well-known/oauth-protected-resource", include_in_schema=False)
    async def protected_resource(self, form: Optional[str] = None):
        try:
            body = protected_resource_metadata(bare=form == "bare")
        except NotAvailable:
            raise _not_found()
        return JSONResponse(body, headers=METADATA_CACHE)

    @get("/oauth/.well-known/oauth-authorization-server", include_in_schema=False)
    async def authorization_server(self):
        try:
            body = authorization_server_metadata()
        except NotAvailable:
            raise _not_found()
        return JSONResponse(body, headers=METADATA_CACHE)

    @get("/oauth/.well-known/openid-configuration", include_in_schema=False)
    async def openid_configuration(self):
        return await self.authorization_server()

    # -- the flow ----------------------------------------------------------------
    @get("/oauth/authorize", include_in_schema=False)
    async def authorize(self, request: Request):
        if not available():
            raise _not_found()
        wait = await _over_limit(request, _per_address(LIMIT_AUTHORIZE))
        if wait is not None:
            return _page(
                "Too many attempts",
                "Too many sign-in attempts came from your network. Wait a minute.",
                HTTPStatus.TOO_MANY_REQUESTS,
            )
        params = {}
        for name, value in request.query_params.multi_items():
            params.setdefault(name, []).append(value)
        try:
            result = await container.mcp_oauth_authorization_server().authorize(params)
        except NotAvailable:
            raise _not_found()
        except AuthorizePageError as error:
            return _page(
                "This app can't connect", error.description, HTTPStatus.BAD_REQUEST
            )
        return RedirectResponse(
            result.location, status_code=HTTPStatus.FOUND, headers=NO_STORE
        )

    @post("/oauth/token", include_in_schema=False)
    async def token(self, request: Request):
        if not available():
            raise _not_found()
        wait = await _over_limit(request, _per_address(LIMIT_TOKEN))
        if wait is not None:
            return _slow_down(wait)
        try:
            form = await _form(request)
            body = await container.mcp_oauth_authorization_server().token(form)
        except NotAvailable:
            raise _not_found()
        except OAuthError as error:
            return _oauth_error(error)
        return JSONResponse(body, headers=NO_STORE)

    @post("/oauth/revoke", include_in_schema=False)
    async def revoke(self, request: Request):
        if not available():
            raise _not_found()
        wait = await _over_limit(request, _per_address(LIMIT_REVOKE))
        if wait is not None:
            return _slow_down(wait)
        try:
            form = await _form(request)
            await container.mcp_oauth_authorization_server().revoke(form)
        except NotAvailable:
            raise _not_found()
        except OAuthError as error:
            return _oauth_error(error)
        return Response(status_code=HTTPStatus.OK, headers=NO_STORE)

    @post("/oauth/register", include_in_schema=False)
    async def register(self, request: Request):
        if not available():
            raise _not_found()
        wait = await _over_limit(
            request, _per_address(LIMIT_REGISTER), _overall(LIMIT_REGISTER_ALL)
        )
        if wait is not None:
            return _slow_down(wait)
        content_type = request.headers.get("content-type", "").split(";")[0].strip()
        body = await _body(request)
        try:
            if content_type.lower() != "application/json":
                raise OAuthError(
                    "invalid_client_metadata", "The body must be application/json."
                )
            if body is None:
                raise OAuthError("invalid_client_metadata", "The request is too large.")
            try:
                metadata = json.loads(body)
            except (ValueError, RecursionError):
                raise OAuthError(
                    "invalid_client_metadata", "The body is not valid JSON."
                )
            answer = await container.mcp_oauth_authorization_server().register(metadata)
        except NotAvailable:
            raise _not_found()
        except OAuthError as error:
            return _oauth_error(error)
        return JSONResponse(answer, status_code=HTTPStatus.CREATED, headers=NO_STORE)

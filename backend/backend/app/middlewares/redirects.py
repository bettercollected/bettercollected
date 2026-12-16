"""Redirects never send a client from HTTPS to plain HTTP.

Starlette builds a redirect's ``Location`` from the URL it thinks it was asked
for, and behind a TLS-terminating proxy that URL is ``http://`` unless the
proxy is trusted for ``X-Forwarded-Proto``. Every trailing-slash redirect
(``/api/v1/mcp`` → ``/api/v1/mcp/``, ``/api/v1/workspaces/`` →
``/api/v1/workspaces``) then pointed the client at ``http://``, and a client
that followed it could send its Bearer key or cookies in the clear.

Two pure ASGI middlewares:

* ``RelativeRedirectMiddleware``: a redirect to this same host (the request's
  ``Host``) is sent as a relative reference, path and query only (RFC 9110
  allows it). The client resolves it against the URL it actually requested,
  so it keeps its scheme, host and port, whatever the proxy forwarded. A
  redirect to another host is left as it is. A path that a client could read
  as protocol-relative (``//host``, ``/\\host``) is never made relative: it
  stays absolute rather than become an open redirect.
* ``MountRootMiddleware``: a request for the exact path of a mounted app (the
  MCP endpoint, ``/api/v1/mcp``) is served by that app's root, as
  ``/api/v1/mcp/`` is, instead of being redirected there: MCP clients POST
  to the address they were given and should not depend on following a 307.
"""

from typing import Any, Awaitable, Callable, Iterable, MutableMapping, Optional
from urllib.parse import urlsplit

Scope = MutableMapping[str, Any]
ASGIApp = Callable[[Scope, Callable, Callable], Awaitable[None]]

REDIRECT_STATUSES = {301, 302, 303, 307, 308}


def _header(headers: Iterable, name: bytes) -> Optional[bytes]:
    for key, value in headers:
        if key.lower() == name:
            return value
    return None


def relative_location(location: str, host: str) -> Optional[str]:
    """The relative form of ``location`` when it points at ``host`` over
    http(s); None when it should be left as it is."""
    try:
        parts = urlsplit(location)
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https"):
        return None
    if not host or parts.netloc.lower() != host.lower():
        return None
    path = parts.path or "/"
    # "//x" and "/\x" read as another host to a browser: keep those absolute
    if not path.startswith("/") or path[1:2] in ("/", "\\"):
        return None
    relative = path
    if parts.query:
        relative += "?" + parts.query
    if parts.fragment:
        relative += "#" + parts.fragment
    return relative


class RelativeRedirectMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        host_value = _header(scope.get("headers", []), b"host")
        host = host_value.decode("latin-1") if host_value else ""

        async def send_relative(message: MutableMapping[str, Any]) -> None:
            if (
                message["type"] == "http.response.start"
                and message.get("status") in REDIRECT_STATUSES
            ):
                headers = list(message.get("headers", []))
                for i, (key, value) in enumerate(headers):
                    if key.lower() != b"location":
                        continue
                    relative = relative_location(value.decode("latin-1"), host)
                    if relative is not None:
                        headers[i] = (key, relative.encode("latin-1"))
                message["headers"] = headers
            await send(message)

        await self.app(scope, receive, send_relative)


# set in the scope of a request whose slash MountRootMiddleware added: the MCP
# server names the protected resource metadata of the URL the client called
ADDED_SLASH = "bc.mount_root_added_slash"


class MountRootMiddleware:
    def __init__(self, app: ASGIApp, paths: Iterable[str]) -> None:
        self.app = app
        self.paths = {p.rstrip("/") for p in paths}

    async def __call__(self, scope: Scope, receive: Callable, send: Callable) -> None:
        if scope["type"] == "http" and scope.get("path") in self.paths:
            scope = dict(scope)
            scope[ADDED_SLASH] = True
            scope["path"] = scope["path"] + "/"
            raw = scope.get("raw_path")
            if raw is not None and not raw.endswith(b"/"):
                scope["raw_path"] = raw + b"/"
        await self.app(scope, receive, send)

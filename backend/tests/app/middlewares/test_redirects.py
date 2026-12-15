"""Redirects keep the client's scheme, and the MCP endpoint needs none.

Behind a TLS-terminating proxy Starlette saw ``http://`` and every
trailing-slash redirect pointed the client at plain HTTP (a client following
it could send its Bearer key in the clear). Same-host redirects are now
relative (middlewares/redirects.py), and ``/api/v1/mcp`` is served as
``/api/v1/mcp/`` is.
"""

from typing import Any, Coroutine

import httpx
import pytest
from httpx import AsyncClient
from starlette.applications import Starlette
from starlette.responses import RedirectResponse
from starlette.routing import Route

from backend.app.middlewares.redirects import (
    RelativeRedirectMiddleware,
    relative_location,
)
from backend.app.schemas.workspace import WorkspaceDocument
from tests.app.controllers.test_mcp_server import MCP_HEADERS, _make_key

TOOLS_LIST = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}


@pytest.mark.parametrize(
    "location, host, expected",
    [
        ("http://api.example.test/api/v1/mcp/", "api.example.test", "/api/v1/mcp/"),
        ("https://api.example.test/a?b=1#c", "api.example.test", "/a?b=1#c"),
        ("http://API.example.test/a", "api.example.test", "/a"),
        ("http://localhost:8000/a/", "localhost:8000", "/a/"),
        ("http://api.example.test", "api.example.test", "/"),
        # another host, or another port of this one: left alone
        ("https://app.example.test/login", "api.example.test", None),
        ("http://localhost:3000/a", "localhost:8000", None),
        # already relative, or not http(s)
        ("/api/v1/mcp/", "api.example.test", None),
        ("mailto:someone@example.test", "api.example.test", None),
        # a client would read these as another host: never made relative
        ("http://api.example.test//evil.example/x", "api.example.test", None),
        ("http://api.example.test/\\evil.example/x", "api.example.test", None),
        # no Host to compare with
        ("http://api.example.test/a", "", None),
    ],
)
def test_relative_location(location, host, expected):
    assert relative_location(location, host) == expected


async def _redirect_app_client():
    async def same_host(request):
        return RedirectResponse("http://api.example.test/target/?q=1", status_code=307)

    async def other_host(request):
        return RedirectResponse("https://app.example.test/login", status_code=302)

    async def double_slash(request):
        return RedirectResponse("http://api.example.test//evil.example/", status_code=307)

    async def not_a_redirect(request):
        from starlette.responses import Response

        return Response("ok", headers={"location": "http://api.example.test/x"})

    app = Starlette(
        routes=[
            Route("/same", same_host),
            Route("/other", other_host),
            Route("/double", double_slash),
            Route("/plain", not_a_redirect),
        ]
    )
    return httpx.AsyncClient(
        transport=httpx.ASGITransport(app=RelativeRedirectMiddleware(app)),
        base_url="http://api.example.test",
    )


async def test_the_middleware_rewrites_only_same_host_redirects():
    async with await _redirect_app_client() as client:
        same = await client.get("/same")
        assert same.status_code == 307
        assert same.headers["location"] == "/target/?q=1"
        other = await client.get("/other")
        assert other.headers["location"] == "https://app.example.test/login"
        double = await client.get("/double")
        assert double.headers["location"] == "http://api.example.test//evil.example/"
        plain = await client.get("/plain")
        assert plain.status_code == 200
        assert plain.headers["location"] == "http://api.example.test/x"


async def test_a_trailing_slash_redirect_is_relative(client: AsyncClient):
    # what the proxy forwarded no longer matters: the client keeps its scheme
    response = await client.get("/api/v1/workspaces/", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/api/v1/workspaces"


async def test_the_public_api_root_redirect_is_relative(client: AsyncClient):
    response = await client.get("/api/v1/public/v1", follow_redirects=False)
    assert response.status_code == 307
    assert response.headers["location"] == "/api/v1/public/v1/"


async def test_the_bare_mcp_address_is_served_not_redirected(client: AsyncClient):
    # no key: the MCP app's own 401, not a redirect
    response = await client.post(
        "/api/v1/mcp", headers=MCP_HEADERS, json=TOOLS_LIST, follow_redirects=False
    )
    assert response.status_code == 401, response.headers


async def test_both_mcp_addresses_answer_the_same(
    client: AsyncClient,
    workspace: Coroutine[Any, Any, WorkspaceDocument],
):
    token = await _make_key(workspace.id, ["forms:read"])
    headers = {**MCP_HEADERS, "Authorization": f"Bearer {token}"}
    names = []
    for url in ("/api/v1/mcp", "/api/v1/mcp/"):
        response = await client.post(
            url, headers=headers, json=TOOLS_LIST, follow_redirects=False
        )
        assert response.status_code == 200, (url, response.text)
        names.append(response.text)
    assert "list_forms" in names[0] and names[0] == names[1]

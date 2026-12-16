"""The MCP server's OAuth authorization server over HTTP
(controllers/mcp_oauth_router.py): the metadata documents, /authorize with its
error handling (our page until the redirect is known good, then the client's),
/token, /register and /revoke, and the whole flow from registration to an MCP
call. The consent decision is PR 3's; here the test stands in for it with the
grant service."""

from urllib.parse import parse_qs, urlsplit

import pytest
from httpx import AsyncClient

from backend.app.container import container
from backend.app.controllers import mcp_oauth_router
from backend.config import settings
from tests.app.controllers.data import testUser
from tests.app.controllers.test_mcp_server import MCP_HEADERS
from tests.app.mcp_oauth.helpers import CLIENT, REDIRECT, RESOURCE, pkce

pytestmark = pytest.mark.asyncio

BASE = "/api/v1"
ISSUER = "https://bc.example.test/api/v1/oauth"
LOOPBACK = "http://127.0.0.1:33418/callback"
FORM = {"Content-Type": "application/x-www-form-urlencoded"}
CHATGPT_DOC = (
    b'{"client_id": "https://chatgpt.com/oauth/client.json",'
    b' "client_name": "ChatGPT",'
    b' "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"]}'
)


@pytest.fixture()
def chatgpt(monkeypatch):
    """ChatGPT's client metadata document, served without the network."""

    async def fetch(url, host):
        assert url == CLIENT
        return 200, [(b"cache-control", b"max-age=600")], CHATGPT_DOC

    monkeypatch.setattr(container.mcp_oauth_clients(), "_fetch", fetch)


async def _register(client, redirect=LOOPBACK, **extra):
    return await client.post(
        f"{BASE}/oauth/register",
        json={"client_name": "Claude Code", "redirect_uris": [redirect], **extra},
    )


def _authorize_params(client, redirect, challenge, /, **overrides):
    params = {
        "client_id": client,
        "redirect_uri": redirect,
        "response_type": "code",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": RESOURCE,
        "scope": "forms:read offline_access",
        "state": "s-123",
    }
    params.update(overrides)
    return {k: v for k, v in params.items() if v is not None}


def _query(location):
    return {k: v[0] for k, v in parse_qs(urlsplit(location).query).items()}


# -- off ---------------------------------------------------------------------------
async def test_every_route_is_missing_while_oauth_is_off(client: AsyncClient):
    for path in (
        "/.well-known/oauth-protected-resource",
        "/oauth/.well-known/oauth-authorization-server",
        "/oauth/.well-known/openid-configuration",
        "/oauth/authorize?client_id=x",
    ):
        assert (await client.get(BASE + path)).status_code == 404, path
    for path in ("/oauth/token", "/oauth/revoke"):
        reply = await client.post(BASE + path, data={"x": "y"})
        assert reply.status_code == 404, path
    assert (await _register(client)).status_code == 404


async def test_switched_on_without_a_resource_url_it_stays_missing(
    client: AsyncClient, monkeypatch
):
    monkeypatch.setattr(settings.mcp_oauth, "ENABLED", True)
    monkeypatch.setattr(settings.mcp_oauth, "RESOURCE_URL", None)
    reply = await client.get(f"{BASE}/oauth/.well-known/oauth-authorization-server")
    assert reply.status_code == 404


# -- metadata ----------------------------------------------------------------------
async def test_the_protected_resource_metadata_names_both_forms(
    client: AsyncClient, oauth_on
):
    reply = await client.get(f"{BASE}/.well-known/oauth-protected-resource")
    assert reply.status_code == 200
    body = reply.json()
    assert body["resource"] == RESOURCE
    assert body["authorization_servers"] == [ISSUER]
    assert body["bearer_methods_supported"] == ["header"]
    assert "offline_access" in body["scopes_supported"]
    bare = await client.get(f"{BASE}/.well-known/oauth-protected-resource?form=bare")
    assert bare.json()["resource"] == RESOURCE.rstrip("/")


async def test_the_401_points_at_the_metadata_this_server_serves(
    client: AsyncClient, oauth_on
):
    reply = await client.post(
        f"{BASE}/mcp/",
        headers=MCP_HEADERS,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )
    header = reply.headers["www-authenticate"]
    url = header.split('resource_metadata="', 1)[1].split('"', 1)[0]
    path = urlsplit(url).path
    assert (await client.get(path)).json()["resource"] == RESOURCE


async def test_the_authorization_server_metadata(client: AsyncClient, oauth_on):
    reply = await client.get(f"{BASE}/oauth/.well-known/oauth-authorization-server")
    body = reply.json()
    assert body["issuer"] == ISSUER
    assert body["authorization_endpoint"] == f"{ISSUER}/authorize"
    assert body["token_endpoint"] == f"{ISSUER}/token"
    assert body["registration_endpoint"] == f"{ISSUER}/register"
    assert body["revocation_endpoint"] == f"{ISSUER}/revoke"
    assert body["code_challenge_methods_supported"] == ["S256"]
    assert body["token_endpoint_auth_methods_supported"] == ["none"]
    assert body["client_id_metadata_document_supported"] is True
    assert body["authorization_response_iss_parameter_supported"] is True
    alias = await client.get(f"{BASE}/oauth/.well-known/openid-configuration")
    assert alias.json() == body


# -- /register ---------------------------------------------------------------------
async def test_a_public_client_registers(client: AsyncClient, oauth_on):
    reply = await _register(client, grant_types=["authorization_code", "refresh_token"])
    assert reply.status_code == 201, reply.text
    body = reply.json()
    assert body["client_id"].startswith("bcc_")
    assert body["redirect_uris"] == [LOOPBACK]
    assert body["token_endpoint_auth_method"] == "none"
    assert reply.headers["cache-control"] == "no-store"


async def test_a_registration_outside_the_policy_is_refused(
    client: AsyncClient, oauth_on
):
    reply = await _register(client, redirect="https://evil.example/cb")
    assert reply.status_code == 400
    assert reply.json()["error"] == "invalid_redirect_uri"
    secret = await _register(client, token_endpoint_auth_method="client_secret_basic")
    assert secret.json()["error"] == "invalid_client_metadata"
    form = await client.post(
        f"{BASE}/oauth/register", content=b"redirect_uris=x", headers=FORM
    )
    assert form.json()["error"] == "invalid_client_metadata"
    big = await client.post(
        f"{BASE}/oauth/register",
        content=b'{"client_name": "' + b"a" * 20000 + b'"}',
        headers={"Content-Type": "application/json"},
    )
    assert big.status_code == 400


async def test_the_overall_registration_limit_is_logged(
    client: AsyncClient, oauth_on, monkeypatch
):
    monkeypatch.setattr(
        mcp_oauth_router, "LIMIT_REGISTER_ALL", ("mcp-oauth-register-all-test", 1, 3600)
    )
    warnings = []
    monkeypatch.setattr(
        mcp_oauth_router.logger, "warning", lambda *a, **k: warnings.append(a)
    )
    assert (await _register(client)).status_code == 201
    assert (await _register(client)).status_code == 429
    assert len(warnings) == 1 and "overall" in warnings[0][0]


async def test_registrations_are_rate_limited(
    client: AsyncClient, oauth_on, monkeypatch
):
    monkeypatch.setattr(
        mcp_oauth_router, "LIMIT_REGISTER", ("mcp-oauth-register-test", 1, 3600)
    )
    assert (await _register(client)).status_code == 201
    reply = await _register(client)
    assert reply.status_code == 429
    assert reply.headers["retry-after"]


# -- /authorize --------------------------------------------------------------------
async def test_a_valid_request_is_stored_and_sent_to_the_consent_page(
    client: AsyncClient, oauth_on, chatgpt
):
    _verifier, challenge = pkce()
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params=_authorize_params(CLIENT, REDIRECT, challenge),
    )
    assert reply.status_code == 302, reply.text
    location = reply.headers["location"]
    consent = settings.api_settings.CLIENT_URL.rstrip("/") + "/oauth/authorize"
    assert location.startswith(consent + "?request=")
    stored = await container.mcp_oauth_repo().get_request(_query(location)["request"])
    assert stored.client_id == CLIENT
    assert stored.redirect_uri == REDIRECT
    assert stored.code_challenge == challenge
    assert stored.resource == RESOURCE
    assert stored.scopes == ["forms:read", "offline_access"]
    assert stored.state == "s-123"
    assert stored.used_at is None


async def test_no_scope_asks_for_every_supported_one(
    client: AsyncClient, oauth_on, chatgpt
):
    _verifier, challenge = pkce()
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params=_authorize_params(CLIENT, REDIRECT, challenge, scope=None),
    )
    stored = await container.mcp_oauth_repo().get_request(
        _query(reply.headers["location"])["request"]
    )
    assert "forms:write" in stored.scopes and "offline_access" in stored.scopes


@pytest.mark.parametrize(
    "overrides",
    [
        {"client_id": None},
        {"client_id": "bcc_unknown"},
        {"redirect_uri": None},
        {"redirect_uri": "https://evil.example/cb"},
        {"redirect_uri": REDIRECT + "/other"},
    ],
)
async def test_an_unknown_client_or_redirect_is_shown_on_our_page_never_redirected(
    client: AsyncClient, oauth_on, chatgpt, overrides
):
    _verifier, challenge = pkce()
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params=_authorize_params(CLIENT, REDIRECT, challenge, **overrides),
    )
    assert reply.status_code == 400
    assert "location" not in reply.headers
    assert reply.headers["content-type"].startswith("text/html")
    assert "frame-ancestors 'none'" in reply.headers["content-security-policy"]
    assert "<script" not in reply.text


async def test_a_repeated_redirect_uri_is_shown_on_our_page(
    client: AsyncClient, oauth_on, chatgpt
):
    _verifier, challenge = pkce()
    params = list(_authorize_params(CLIENT, REDIRECT, challenge).items())
    params.append(("redirect_uri", REDIRECT))
    reply = await client.get(f"{BASE}/oauth/authorize", params=params)
    assert reply.status_code == 400 and "location" not in reply.headers


@pytest.mark.parametrize(
    "overrides, error",
    [
        ({"response_type": "token"}, "unsupported_response_type"),
        ({"code_challenge_method": "plain"}, "invalid_request"),
        ({"code_challenge_method": None}, "invalid_request"),
        ({"code_challenge": "short"}, "invalid_request"),
        ({"resource": None}, "invalid_target"),
        ({"resource": "https://bc.example.test/api/v1/other/"}, "invalid_target"),
        ({"scope": "forms:read forms:delete"}, "invalid_scope"),
        ({"scope": "offline_access"}, "invalid_scope"),
        ({"state": "x" * 2000}, "invalid_request"),
    ],
)
async def test_a_bad_request_goes_back_to_the_client_with_the_error(
    client: AsyncClient, oauth_on, chatgpt, overrides, error
):
    _verifier, challenge = pkce()
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params=_authorize_params(CLIENT, REDIRECT, challenge, **overrides),
    )
    assert reply.status_code == 302
    location = reply.headers["location"]
    assert location.startswith(REDIRECT + "?")
    query = _query(location)
    assert query["error"] == error
    assert query["iss"] == ISSUER
    if "state" not in overrides:
        assert query["state"] == "s-123"
    else:  # an oversized state is not echoed back
        assert "state" not in query


async def test_the_resource_may_be_sent_without_the_slash(
    client: AsyncClient, oauth_on, chatgpt
):
    _verifier, challenge = pkce()
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params=_authorize_params(
            CLIENT, REDIRECT, challenge, resource=RESOURCE.rstrip("/")
        ),
    )
    assert "request=" in reply.headers["location"]


# -- /token and /revoke --------------------------------------------------------------
async def _consent(request_id, user=testUser, workspace=None):
    """What PR 3's consent decision will do: grant, then issue the code for
    the stored request."""
    svc = container.mcp_oauth_service()
    stored = await container.mcp_oauth_repo().get_request(request_id)
    grant = await svc.grant(
        user_id=str(user.id),
        workspace_id=workspace.id,
        client_id=stored.client_id,
        client_name="Claude Code",
        scopes=stored.scopes,
        resource=stored.resource,
    )
    return await svc.issue_code(
        grant, redirect_uri=stored.redirect_uri, code_challenge=stored.code_challenge
    )


async def test_the_whole_flow_from_registration_to_a_tool_call(
    client: AsyncClient, oauth_on, workspace
):
    client_id = (await _register(client)).json()["client_id"]
    verifier, challenge = pkce()
    # Claude Code listens on another port each time: loopback ignores it
    redirect = "http://127.0.0.1:5555/callback"
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params=_authorize_params(client_id, redirect, challenge),
    )
    code = await _consent(
        _query(reply.headers["location"])["request"], workspace=workspace
    )

    tokens = await client.post(
        f"{BASE}/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": code,
            "client_id": client_id,
            "redirect_uri": redirect,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert tokens.status_code == 200, tokens.text
    assert tokens.headers["cache-control"] == "no-store"
    body = tokens.json()
    assert body["token_type"] == "Bearer"
    assert body["scope"] == "forms:read offline_access"

    async def tools(access):
        return await client.post(
            f"{BASE}/mcp/",
            headers={**MCP_HEADERS, "Authorization": f"Bearer {access}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )

    assert (await tools(body["access_token"])).status_code == 200

    refreshed = await client.post(
        f"{BASE}/oauth/token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": body["refresh_token"],
            "client_id": client_id,
            "resource": RESOURCE,
        },
    )
    assert refreshed.status_code == 200, refreshed.text
    new = refreshed.json()
    assert new["refresh_token"] != body["refresh_token"]

    revoked = await client.post(
        f"{BASE}/oauth/revoke",
        data={"token": new["refresh_token"], "client_id": client_id},
    )
    assert revoked.status_code == 200
    assert (await tools(new["access_token"])).status_code == 401


@pytest.mark.parametrize(
    "data, error",
    [
        ({"grant_type": "password", "client_id": "c"}, "unsupported_grant_type"),
        ({"grant_type": "authorization_code"}, "invalid_request"),
        (
            {"grant_type": "authorization_code", "client_id": "c", "code": "x"},
            "invalid_request",
        ),
        (
            {
                "grant_type": "authorization_code",
                "client_id": "c",
                "code": "nope",
                "redirect_uri": REDIRECT,
                "code_verifier": "v" * 43,
                "resource": RESOURCE,
            },
            "invalid_grant",
        ),
        (
            {"grant_type": "refresh_token", "client_id": "c", "refresh_token": "bcr_x"},
            "invalid_grant",
        ),
    ],
)
async def test_a_bad_token_request_answers_an_oauth_error(
    client: AsyncClient, oauth_on, data, error
):
    reply = await client.post(f"{BASE}/oauth/token", data=data)
    assert reply.status_code == 400, reply.text
    assert reply.json()["error"] == error
    assert reply.headers["cache-control"] == "no-store"


async def test_the_token_endpoint_takes_one_form_value_each(
    client: AsyncClient, oauth_on
):
    repeated = await client.post(
        f"{BASE}/oauth/token",
        content=b"grant_type=refresh_token&grant_type=refresh_token&client_id=c",
        headers=FORM,
    )
    assert repeated.json()["error"] == "invalid_request"
    as_json = await client.post(
        f"{BASE}/oauth/token", json={"grant_type": "refresh_token"}
    )
    assert as_json.json()["error"] == "invalid_request"


async def test_revoking_an_unknown_token_is_not_an_error(client: AsyncClient, oauth_on):
    reply = await client.post(
        f"{BASE}/oauth/revoke", data={"token": "bcr_unknown", "client_id": "c"}
    )
    assert reply.status_code == 200
    missing = await client.post(f"{BASE}/oauth/revoke", data={"client_id": "c"})
    assert missing.json()["error"] == "invalid_request"

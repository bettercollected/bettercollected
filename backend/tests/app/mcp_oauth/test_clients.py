"""The clients of the MCP server's OAuth sign-in (services/mcp_oauth/clients.py):
the redirect URI policy, dynamic client registration, and client ID metadata
documents fetched through the SSRF guard and cached."""

import datetime as dt

import pytest

from backend.app.container import container
from backend.app.schemas.mcp_oauth import CLIENT_CIMD, CLIENT_DCR, OAuthClientDocument
from backend.app.services.mcp_oauth import clients as clients_module
from backend.app.services.mcp_oauth.clients import (
    CIMD_CACHE_DEFAULT,
    CIMD_CACHE_MAX,
    CIMD_CACHE_MIN,
    DCR_PREFIX,
    DCR_UNUSED_DAYS,
    McpOAuthClients,
    _cache_for,
    fetch_document,
    parse_cimd,
    redirect_uri_allowed,
    redirect_uri_matches,
    validate_registration,
)
from backend.app.services.mcp_oauth.service import McpOAuthService, OAuthError
from backend.config import settings
from common.records import RecordId
from tests.app.mcp_oauth.helpers import CLIENT, REDIRECT, Clock

CHATGPT_DOC = (
    b'{"client_id": "https://chatgpt.com/oauth/client.json",'
    b' "client_name": "ChatGPT",'
    b' "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],'
    b' "token_endpoint_auth_method": "none"}'
)


# -- redirect URIs -------------------------------------------------------------------
@pytest.mark.parametrize(
    "uri",
    [
        "https://chatgpt.com/connector_platform_oauth_redirect",
        "https://claude.ai/api/mcp/auth_callback",
        "http://localhost:33418/callback",
        "http://127.0.0.1:5555/cb",
        "http://[::1]:8080/cb",
    ],
)
def test_loopback_and_the_allowed_https_hosts_may_be_redirected_to(uri):
    assert redirect_uri_allowed(uri)


@pytest.mark.parametrize(
    "uri",
    [
        "http://chatgpt.com/connector_platform_oauth_redirect",  # not https
        "https://evil.example/cb",  # not an allowed host
        "https://chatgpt.com.evil.example/cb",  # no suffix matching
        "https://sub.chatgpt.com/cb",  # exact hosts only
        "https://chatgpt.com/cb#frag",  # no fragment
        "https://user@chatgpt.com/cb",  # no user info
        "javascript:alert(1)",
        "",
        "https://chatgpt.com/" + "a" * 3000,
    ],
)
def test_anything_else_is_refused_as_a_redirect(uri):
    assert not redirect_uri_allowed(uri)


def test_the_operator_lists_the_allowed_hosts(monkeypatch):
    monkeypatch.setattr(
        clients_module.settings.mcp_oauth, "REDIRECT_HOSTS", " Example.org ,"
    )
    assert redirect_uri_allowed("https://example.org/cb")
    assert not redirect_uri_allowed("https://chatgpt.com/cb")
    assert redirect_uri_allowed("http://localhost:1/cb")  # loopback always


def test_a_redirect_must_be_registered_and_only_loopback_ignores_the_port():
    assert redirect_uri_matches(REDIRECT, [REDIRECT])
    assert not redirect_uri_matches(REDIRECT + "/other", [REDIRECT])
    assert not redirect_uri_matches(REDIRECT + "?x=1", [REDIRECT])
    loopback = ["http://127.0.0.1:33418/callback"]
    assert redirect_uri_matches("http://127.0.0.1:5555/callback", loopback)
    assert not redirect_uri_matches("http://127.0.0.1:5555/other", loopback)
    assert not redirect_uri_matches("http://localhost:5555/callback", loopback)
    # registered, but on a host the operator does not allow
    assert not redirect_uri_matches(
        "https://evil.example/cb", ["https://evil.example/cb"]
    )


# -- registration ----------------------------------------------------------------------
def test_a_public_client_registers_with_its_redirects():
    name, uris, grants = validate_registration(
        {
            "client_name": "Claude Code\x00",
            "redirect_uris": ["http://localhost:4000/cb", "http://localhost:4000/cb"],
            "grant_types": ["authorization_code", "refresh_token"],
        }
    )
    assert name == "Claude Code"
    assert uris == ["http://localhost:4000/cb"]
    assert grants == ["authorization_code", "refresh_token"]


@pytest.mark.parametrize(
    "metadata, error",
    [
        ([], "invalid_client_metadata"),
        (
            {
                "redirect_uris": [REDIRECT],
                "token_endpoint_auth_method": "client_secret_basic",
            },
            "invalid_client_metadata",
        ),
        (
            {"redirect_uris": [REDIRECT], "grant_types": ["client_credentials"]},
            "invalid_client_metadata",
        ),
        (
            {"redirect_uris": [REDIRECT], "grant_types": ["refresh_token"]},
            "invalid_client_metadata",
        ),
        (
            {"redirect_uris": [REDIRECT], "response_types": ["token"]},
            "invalid_client_metadata",
        ),
        ({"redirect_uris": []}, "invalid_redirect_uri"),
        ({}, "invalid_redirect_uri"),
        ({"redirect_uris": ["https://evil.example/cb"]}, "invalid_redirect_uri"),
        ({"redirect_uris": [REDIRECT] * 11}, "invalid_redirect_uri"),
    ],
)
def test_a_registration_outside_the_policy_is_refused(metadata, error):
    with pytest.raises(OAuthError) as refused:
        validate_registration(metadata)
    assert refused.value.error == error


async def test_a_registered_client_is_found_by_its_id():
    svc = McpOAuthClients(container.mcp_oauth_repo(), clock=Clock())
    registration = await svc.register({"redirect_uris": ["http://localhost:1/cb"]})
    body = registration.response()
    assert body["client_id"].startswith(DCR_PREFIX)
    assert body["token_endpoint_auth_method"] == "none"
    assert body["client_name"] == "Unnamed client"
    found = await svc.resolve(body["client_id"])
    assert found.kind == CLIENT_DCR
    assert found.redirect_uris == ["http://localhost:1/cb"]
    with pytest.raises(OAuthError) as unknown:
        await svc.resolve(DCR_PREFIX + "nope")
    assert unknown.value.error == "invalid_client"


# -- client ID metadata documents ------------------------------------------------------
def test_a_metadata_document_must_name_itself_and_be_public():
    assert parse_cimd(CLIENT, CHATGPT_DOC) == (
        "ChatGPT",
        ["https://chatgpt.com/connector_platform_oauth_redirect"],
    )
    for body in (
        CHATGPT_DOC.replace(b"client.json", b"other.json"),  # names another URL
        CHATGPT_DOC.replace(b'"none"', b'"client_secret_post"'),
        b'{"client_id": "%s", "redirect_uris": []}' % CLIENT.encode(),
        b"not json",
        b"[]",
    ):
        with pytest.raises(OAuthError):
            parse_cimd(CLIENT, body)


# ChatGPT's live document (https://chatgpt.com/oauth/client.json, Dec 2026):
# it declares private_key_jwt but supports none as well
CHATGPT_LIVE = (
    b'{"client_id":"https://chatgpt.com/oauth/client.json",'
    b'"client_uri":"https://chatgpt.com/",'
    b'"redirect_uris":["https://chatgpt.com/connector_platform_oauth_redirect"],'
    b'"client_name":"ChatGPT",'
    b'"token_endpoint_auth_method":"private_key_jwt",'
    b'"token_endpoint_auth_methods_supported":["none","private_key_jwt"],'
    b'"grant_types":["authorization_code","refresh_token",'
    b'"urn:ietf:params:oauth:grant-type:jwt-bearer"],'
    b'"response_types":["code"],"token_endpoint_auth_signing_alg":"RS256",'
    b'"jwks_uri":"https://chatgpt.com/oauth/jwks.json"}'
)


def test_a_client_that_also_supports_public_auth_is_accepted():
    assert parse_cimd(CLIENT, CHATGPT_LIVE) == (
        "ChatGPT",
        ["https://chatgpt.com/connector_platform_oauth_redirect"],
    )
    only_jwt = CHATGPT_LIVE.replace(
        b'["none","private_key_jwt"]', b'["private_key_jwt"]'
    )
    with pytest.raises(OAuthError):
        parse_cimd(CLIENT, only_jwt)
    no_list = CHATGPT_LIVE.replace(
        b',"token_endpoint_auth_methods_supported":["none","private_key_jwt"]', b""
    )
    with pytest.raises(OAuthError):
        parse_cimd(CLIENT, no_list)


def test_the_cache_follows_max_age_within_its_bounds():
    assert _cache_for([]) == CIMD_CACHE_DEFAULT
    assert _cache_for([(b"Cache-Control", b"public, max-age=600")]) == dt.timedelta(
        seconds=600
    )
    assert _cache_for([(b"cache-control", b"max-age=999999999")]) == CIMD_CACHE_MAX
    assert _cache_for([(b"cache-control", b"max-age=0")]) == CIMD_CACHE_MIN
    assert _cache_for([(b"cache-control", b"no-store")]) == CIMD_CACHE_MIN


class FakeFetch:
    def __init__(self, status=200, body=CHATGPT_DOC, headers=None):
        self.status, self.body = status, body
        self.headers = headers or [(b"cache-control", b"max-age=600")]
        self.calls = []

    async def __call__(self, url, host):
        self.calls.append((url, host))
        return self.status, self.headers, self.body


async def test_a_metadata_document_is_fetched_once_then_cached_until_max_age():
    clock, fetch = Clock(), FakeFetch()
    svc = McpOAuthClients(container.mcp_oauth_repo(), clock=clock, fetch=fetch)
    client = await svc.resolve(CLIENT)
    assert client.kind == CLIENT_CIMD and client.name == "ChatGPT"
    assert fetch.calls == [(CLIENT, "chatgpt.com")]
    await svc.resolve(CLIENT)
    assert len(fetch.calls) == 1
    clock.advance(seconds=601)
    fetch.body = CHATGPT_DOC.replace(b'"ChatGPT"', b'"ChatGPT 2"')
    assert (await svc.resolve(CLIENT)).name == "ChatGPT 2"
    assert len(fetch.calls) == 2
    stored = await container.mcp_oauth_repo().get_client(CLIENT)
    assert stored.id == client.id  # updated, not a second row


async def test_a_document_that_cannot_be_fetched_again_refuses_the_client():
    clock, fetch = Clock(), FakeFetch()
    svc = McpOAuthClients(container.mcp_oauth_repo(), clock=clock, fetch=fetch)
    await svc.resolve(CLIENT)
    clock.advance(seconds=601)
    fetch.status = 500
    with pytest.raises(OAuthError) as refused:
        await svc.resolve(CLIENT)
    assert refused.value.error == "invalid_client"


@pytest.mark.parametrize(
    "client_id",
    [
        "https://chatgpt.com",  # no path
        "https://chatgpt.com/",
        "https://chatgpt.com/client.json?x=1",
        "https://chatgpt.com:8443/client.json",
        "https://user@chatgpt.com/client.json",
    ],
)
async def test_an_unusable_client_id_url_is_never_fetched(client_id):
    fetch = FakeFetch()
    svc = McpOAuthClients(container.mcp_oauth_repo(), clock=Clock(), fetch=fetch)
    with pytest.raises(OAuthError):
        await svc.resolve(client_id)
    assert fetch.calls == []


async def test_the_fetch_never_reaches_a_private_address(monkeypatch):
    async def inward(host, port=443):
        return ["10.0.0.7"]

    def no_connection(host, address):
        raise AssertionError("no connection may be made")

    monkeypatch.setattr(clients_module, "resolve", inward)
    monkeypatch.setattr(clients_module, "network_backend", no_connection)
    with pytest.raises(OAuthError) as refused:
        await fetch_document("https://internal.example/client.json", "internal.example")
    assert refused.value.error == "invalid_client"


async def test_unused_registrations_and_stale_documents_are_purged():
    clock = Clock()
    repo = container.mcp_oauth_repo()
    svc = McpOAuthClients(repo, clock=clock, fetch=FakeFetch())
    old = (await svc.register({"redirect_uris": ["http://localhost:1/cb"]})).client
    await svc.resolve(CLIENT)
    clock.advance(days=60)
    used = (await svc.register({"redirect_uris": ["http://localhost:2/cb"]})).client
    clock.advance(days=31)
    assert await svc.purge() == 2  # the old registration and the stale document
    assert await repo.get_client(old.client_id) is None
    assert await repo.get_client(CLIENT) is None
    assert await repo.get_client(used.client_id) is not None


async def test_a_registration_with_a_live_grant_is_kept_however_old(monkeypatch):
    # refreshing never resolves the client, so its last use can be long ago
    monkeypatch.setattr(settings.mcp_oauth, "REFRESH_MAX_DAYS", 400)
    clock = Clock()
    repo = container.mcp_oauth_repo()
    svc = McpOAuthClients(repo, clock=clock)
    client = (await svc.register({"redirect_uris": ["http://localhost:1/cb"]})).client
    grant = await McpOAuthService(repo, clock=clock).grant(
        user_id="u1",
        workspace_id=RecordId(),
        client_id=client.client_id,
        client_name="Claude Code",
        scopes=["forms:read"],
        resource="https://bc.example.test/api/v1/mcp/",
    )
    clock.advance(days=DCR_UNUSED_DAYS + 1)
    assert await svc.purge() == 0
    assert await repo.get_client(client.client_id) is not None
    # once the grant has ended, the unused registration goes
    await repo.revoke_grant(str(grant.id), "revoked_by_user", clock.now)
    assert await svc.purge() == 1
    assert await repo.get_client(client.client_id) is None


async def test_two_first_fetches_at_once_keep_one_row():
    repo = container.mcp_oauth_repo()
    first = OAuthClientDocument(client_id=CLIENT, kind=CLIENT_CIMD, name="A")
    second = OAuthClientDocument(client_id=CLIENT, kind=CLIENT_CIMD, name="B")
    await repo.save_client(first)
    saved = await repo.save_client(second)
    assert saved.id == first.id
    assert (await repo.get_client(CLIENT)).name == "B"

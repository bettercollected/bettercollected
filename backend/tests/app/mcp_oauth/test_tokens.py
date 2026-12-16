"""Grants, codes and tokens of the MCP server's OAuth sign-in
(services/mcp_oauth/service.py): the code exchange with PKCE, single use and
reuse, rotating refresh tokens with the retry grace window, revocation, the
grant's longest life and the purge. Real Postgres, a clock the test moves."""

import asyncio

import pytest

from backend.app.container import container
from backend.app.schemas.mcp_oauth import (
    REVOKED_CODE_REUSE,
    REVOKED_EXPIRED,
    REVOKED_REFRESH_REUSE,
)
from backend.app.services.mcp_oauth.service import (
    ACCESS_PREFIX,
    REFRESH_PREFIX,
    OAuthError,
    canonical_resource,
    pkce_matches,
    token_hash,
)
from backend.config import settings
from tests.app.controllers.data import testUser
from tests.app.mcp_oauth.helpers import (
    CLIENT,
    REDIRECT,
    RESOURCE,
    Clock,
    connect,
    granted,
    pkce,
    service,
)

pytestmark = pytest.mark.asyncio


async def stored_grant(grant):
    return await container.mcp_oauth_repo().get_grant(str(grant.id))


async def live(svc, pair) -> bool:
    return await svc.authenticate(pair.access_token) is not None


# -- small pieces ------------------------------------------------------------------
def test_pkce_is_s256_only_and_checks_the_verifier_shape():
    verifier, challenge = pkce()
    assert pkce_matches(verifier, challenge)
    assert not pkce_matches(verifier + "x", challenge)
    # "plain" (the verifier as its own challenge) never passes
    assert not pkce_matches(verifier, verifier)
    # too short a verifier is refused before anything is compared
    assert not pkce_matches("short", challenge)


def test_the_resource_is_compared_with_one_trailing_slash_and_nothing_else():
    assert canonical_resource("https://h/api/v1/mcp") == "https://h/api/v1/mcp/"
    assert canonical_resource("https://h/api/v1/mcp/") == "https://h/api/v1/mcp/"
    assert canonical_resource("https://H/api/v1/mcp") == "https://H/api/v1/mcp/"
    assert canonical_resource("https://h/api/v1/mcp?x=1") is None
    assert canonical_resource("https://h/api/v1/mcp#f") is None
    assert canonical_resource("") is None


# -- grants --------------------------------------------------------------------------
async def test_a_grant_needs_known_scopes_and_the_acknowledgements(workspace):
    svc = service(Clock())
    base = dict(
        user_id=str(testUser.id),
        workspace_id=workspace.id,
        client_id=CLIENT,
        client_name="ChatGPT",
        resource=RESOURCE,
    )
    with pytest.raises(OAuthError) as unknown:
        await svc.grant(scopes=["forms:read", "forms:delete"], **base)
    assert unknown.value.error == "invalid_scope"
    with pytest.raises(OAuthError):
        await svc.grant(scopes=["offline_access"], **base)  # nothing to do
    for scope in ("responses:read", "deletion_requests:read"):
        with pytest.raises(OAuthError) as unacknowledged:
            await svc.grant(scopes=["forms:read", scope], **base)
        assert scope in unacknowledged.value.description

    grant = await svc.grant(
        scopes=["forms:read", "responses:read"], acknowledged=["responses:read"], **base
    )
    assert grant.responses_read_acknowledged_at is not None
    assert grant.resource == RESOURCE


async def test_consenting_again_updates_the_live_grant(workspace):
    svc = service(Clock())
    first = await granted(svc, workspace, testUser)
    again = await granted(svc, workspace, testUser, scopes=["forms:read"])
    assert again.id == first.id
    assert again.scopes == ["forms:read"]
    assert again.responses_read_acknowledged_at is None


async def test_two_consents_at_once_leave_one_live_grant(workspace):
    clock = Clock()
    svc = service(clock)
    grants = await asyncio.gather(
        *(granted(svc, workspace, testUser, scopes=["forms:read"]) for _ in range(4))
    )
    assert len({g.id for g in grants}) == 1
    live = await container.mcp_oauth_repo().live_grants(
        workspace_id=workspace.id, now=clock.now
    )
    assert [g.id for g in live if g.client_id == CLIENT] == [grants[0].id]


async def test_consenting_after_the_grants_longest_life_makes_a_new_grant(workspace):
    clock = Clock()
    svc = service(clock)
    old = await granted(svc, workspace, testUser)
    clock.advance(days=settings.mcp_oauth.REFRESH_MAX_DAYS, seconds=1)
    new = await granted(svc, workspace, testUser)
    assert new.id != old.id
    ended = await stored_grant(old)
    assert ended.revoked_at is not None
    assert ended.revoked_reason == REVOKED_EXPIRED


# -- the code ------------------------------------------------------------------------
async def test_a_code_exchanges_once_for_tokens_bound_to_the_grant(workspace, oauth_on):
    svc = service(Clock())
    grant, pair = await connect(svc, workspace, testUser)
    assert pair.access_token.startswith(ACCESS_PREFIX)
    assert pair.refresh_token.startswith(REFRESH_PREFIX)
    assert pair.expires_in == settings.mcp_oauth.ACCESS_TTL_SECONDS
    assert pair.response()["token_type"] == "Bearer"
    key = await svc.authenticate(pair.access_token)
    assert key.grant_id == str(grant.id)
    assert key.created_by == str(testUser.id)
    assert key.workspace_id == workspace.id
    # offline_access is the refresh token, not a tool scope
    assert key.scopes == ["forms:read", "forms:write", "responses:read"]
    # only hashes are stored
    tokens = await container.mcp_oauth_repo().tokens_of(str(grant.id))
    assert {t.token_hash for t in tokens} == {
        token_hash(pair.access_token),
        token_hash(pair.refresh_token),
    }


@pytest.mark.parametrize("wrong", ["client", "redirect", "verifier", "resource"])
async def test_a_code_that_does_not_match_its_request_is_refused(workspace, wrong):
    svc = service(Clock())
    grant = await granted(svc, workspace, testUser)
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    args = dict(
        code=code,
        client_id=CLIENT,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
        resource=RESOURCE,
    )
    args.update(
        {
            "client": {"client_id": "https://claude.ai/oauth/client"},
            "redirect": {"redirect_uri": REDIRECT + "/other"},
            "verifier": {"code_verifier": pkce()[0]},
            "resource": {"resource": "https://bc.example.test/api/v1/other/"},
        }[wrong]
    )
    with pytest.raises(OAuthError) as refused:
        await svc.exchange_code(**args)
    assert refused.value.error in ("invalid_grant", "invalid_target")


@pytest.mark.parametrize("missing", [None, ""])
async def test_a_code_exchange_without_the_resource_is_refused(workspace, missing):
    svc = service(Clock())
    grant = await granted(svc, workspace, testUser)
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    with pytest.raises(OAuthError) as refused:
        await svc.exchange_code(
            code=code,
            client_id=CLIENT,
            redirect_uri=REDIRECT,
            code_verifier=verifier,
            resource=missing,
        )
    assert refused.value.error == "invalid_target"


async def test_the_resource_may_be_sent_with_or_without_the_slash(workspace):
    svc = service(Clock())
    grant = await granted(svc, workspace, testUser)
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    pair = await svc.exchange_code(
        code=code,
        client_id=CLIENT,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
        resource=RESOURCE.rstrip("/"),
    )
    assert pair.access_token


async def test_a_code_used_twice_revokes_its_grant_and_the_tokens_it_gave(
    workspace, oauth_on
):
    svc = service(Clock())
    grant = await granted(svc, workspace, testUser)
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    args = dict(
        code=code,
        client_id=CLIENT,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
        resource=RESOURCE,
    )
    pair = await svc.exchange_code(**args)
    with pytest.raises(OAuthError) as again:
        await svc.exchange_code(**args)
    assert again.value.error == "invalid_grant"
    assert (await stored_grant(grant)).revoked_reason == REVOKED_CODE_REUSE
    assert not await live(svc, pair)


async def test_a_code_expires_after_a_minute(workspace):
    clock = Clock()
    svc = service(clock)
    grant = await granted(svc, workspace, testUser)
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    clock.advance(seconds=61)
    with pytest.raises(OAuthError):
        await svc.exchange_code(
            code=code,
            client_id=CLIENT,
            redirect_uri=REDIRECT,
            code_verifier=verifier,
            resource=RESOURCE,
        )


async def test_a_code_needs_an_s256_challenge(workspace):
    svc = service(Clock())
    grant = await granted(svc, workspace, testUser)
    with pytest.raises(OAuthError):
        await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge="plain")


# -- refresh -------------------------------------------------------------------------
async def test_a_refresh_rotates_and_the_old_access_token_lives_out_its_hour(
    workspace, oauth_on
):
    clock = Clock()
    svc = service(clock)
    _grant, first = await connect(svc, workspace, testUser)
    clock.advance(minutes=5)
    second = await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    assert second.refresh_token != first.refresh_token
    assert second.access_token != first.access_token
    assert await live(svc, second) and await live(svc, first)
    clock.advance(minutes=56)
    assert not await live(svc, first)
    assert await live(svc, second)


async def test_a_retry_within_the_grace_window_gets_the_same_pair(workspace, oauth_on):
    clock = Clock()
    svc = service(clock)
    grant, first = await connect(svc, workspace, testUser)
    second = await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    clock.advance(seconds=3)
    retried = await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    assert retried.access_token == second.access_token
    assert retried.refresh_token == second.refresh_token
    assert retried.expires_in == second.expires_in - 3
    assert (await stored_grant(grant)).revoked_at is None
    assert await live(svc, second)


async def test_reuse_after_the_window_revokes_the_grant(workspace, oauth_on):
    clock = Clock()
    svc = service(clock)
    grant, first = await connect(svc, workspace, testUser)
    second = await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    clock.advance(seconds=settings.mcp_oauth.REFRESH_GRACE_SECONDS + 1)
    with pytest.raises(OAuthError) as reused:
        await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    assert reused.value.error == "invalid_grant"
    assert (await stored_grant(grant)).revoked_reason == REVOKED_REFRESH_REUSE
    assert not await live(svc, second)
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=second.refresh_token, client_id=CLIENT)


async def test_the_window_closes_once_the_successor_is_used(workspace, oauth_on):
    svc = service(Clock())
    grant, first = await connect(svc, workspace, testUser)
    second = await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    await svc.refresh(refresh_token=second.refresh_token, client_id=CLIENT)
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    assert (await stored_grant(grant)).revoked_reason == REVOKED_REFRESH_REUSE


async def test_without_a_grace_window_any_reuse_revokes(workspace, monkeypatch):
    monkeypatch.setattr(settings.mcp_oauth, "REFRESH_GRACE_SECONDS", 0)
    svc = service(Clock())
    grant, first = await connect(svc, workspace, testUser)
    await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    assert (await stored_grant(grant)).revoked_reason == REVOKED_REFRESH_REUSE


async def test_another_clients_refresh_token_is_refused_without_harm(workspace):
    svc = service(Clock())
    grant, first = await connect(svc, workspace, testUser)
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=first.refresh_token, client_id="https://evil/c")
    assert (await stored_grant(grant)).revoked_at is None
    assert await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)


async def test_a_refresh_for_another_resource_changes_nothing(workspace):
    svc = service(Clock())
    _grant, first = await connect(svc, workspace, testUser)
    with pytest.raises(OAuthError) as wrong:
        await svc.refresh(
            refresh_token=first.refresh_token,
            client_id=CLIENT,
            resource="https://bc.example.test/api/v1/other/",
        )
    assert wrong.value.error == "invalid_target"
    # not rotated: the token still refreshes
    assert await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)


async def test_no_refresh_token_without_offline_access(workspace):
    svc = service(Clock())
    _grant, pair = await connect(svc, workspace, testUser, scopes=["forms:read"])
    assert pair.refresh_token is None
    assert "refresh_token" not in pair.response()


async def test_nothing_outlives_the_grants_longest_life(workspace, oauth_on):
    clock = Clock()
    svc = service(clock)
    grant, pair = await connect(svc, workspace, testUser)
    # refreshed every 20 days, the connection still ends at its longest life
    for _ in range(4):
        clock.advance(days=20)
        pair = await svc.refresh(refresh_token=pair.refresh_token, client_id=CLIENT)
    clock.advance(days=settings.mcp_oauth.REFRESH_MAX_DAYS - 80)
    assert not await live(svc, pair)
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=pair.refresh_token, client_id=CLIENT)


async def test_an_unused_refresh_token_expires(workspace):
    clock = Clock()
    svc = service(clock)
    _grant, pair = await connect(svc, workspace, testUser)
    clock.advance(days=settings.mcp_oauth.REFRESH_TTL_DAYS, seconds=1)
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=pair.refresh_token, client_id=CLIENT)


# -- revocation and the purge --------------------------------------------------------
async def test_revoking_a_refresh_token_ends_the_connection(workspace, oauth_on):
    svc = service(Clock())
    grant, pair = await connect(svc, workspace, testUser)
    # another client's revocation does nothing
    await svc.revoke(token=pair.refresh_token, client_id="https://evil/c")
    assert await live(svc, pair)
    await svc.revoke(token=pair.refresh_token, client_id=CLIENT)
    assert not await live(svc, pair)
    assert (await stored_grant(grant)).revoked_at is not None
    # an unknown token is not an error (RFC 7009 §2.2)
    await svc.revoke(token="bcr_unknown", client_id=CLIENT)


async def test_revoking_an_access_token_ends_only_it(workspace, oauth_on):
    svc = service(Clock())
    grant, pair = await connect(svc, workspace, testUser)
    await svc.revoke(token=pair.access_token, client_id=CLIENT)
    assert not await live(svc, pair)
    assert (await stored_grant(grant)).revoked_at is None
    fresh = await svc.refresh(refresh_token=pair.refresh_token, client_id=CLIENT)
    assert await live(svc, fresh)


async def test_the_purge_keeps_what_is_needed_to_recognise_reuse(workspace, oauth_on):
    clock = Clock()
    svc = service(clock)
    grant, first = await connect(svc, workspace, testUser)
    await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    clock.advance(hours=2)
    await svc.purge()  # the two access tokens went, the refresh tokens stay
    kinds = sorted(
        t.kind for t in await container.mcp_oauth_repo().tokens_of(str(grant.id))
    )
    assert kinds == ["refresh", "refresh"]
    with pytest.raises(OAuthError):
        await svc.refresh(refresh_token=first.refresh_token, client_id=CLIENT)
    assert (await stored_grant(grant)).revoked_reason == REVOKED_REFRESH_REUSE

    clock.advance(days=91)
    await svc.purge()
    assert await stored_grant(grant) is None
    assert await container.mcp_oauth_repo().tokens_of(str(grant.id)) == []


async def test_tokens_are_refused_while_the_switch_is_off(
    workspace, oauth_on, monkeypatch
):
    svc = service(Clock())
    _grant, pair = await connect(svc, workspace, testUser)
    monkeypatch.setattr(settings.mcp_oauth, "ENABLED", False)
    assert not await live(svc, pair)
    monkeypatch.setattr(settings.mcp_oauth, "ENABLED", True)
    monkeypatch.setattr(settings.mcp_oauth, "RESOURCE_URL", None)
    assert not await live(svc, pair)
    # a token issued for another resource than this server's
    monkeypatch.setattr(
        settings.mcp_oauth, "RESOURCE_URL", "https://other.example.test/api/v1/mcp/"
    )
    assert not await live(svc, pair)

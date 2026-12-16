"""The consent step and "Connected apps" of the MCP server's OAuth sign-in
(services/mcp_oauth/consent.py, connected_apps.py) over HTTP: the request bound
to one browser session with a CSRF token, the scope rules (the person's own
rights, no export elevation, the acknowledgement), the workspace rule on who may
connect, the "continue as before" screen, a rule switched on mid-consent, the
connections a person and an admin see and revoke, and the audit entries."""

from urllib.parse import parse_qs, urlsplit

import pytest
from common.ids import RecordId
from httpx import AsyncClient

from backend.app.container import container
from backend.app.models.enum.workspace_roles import WorkspaceRoles
from backend.app.schemas.mcp_oauth import REVOKED_BY_ADMIN, REVOKED_BY_USER
from backend.app.services.mcp_oauth.consent import ADMINS_ONLY, McpOAuthConsent
from tests.app.controllers.data import testUser
from tests.app.form_access.helpers import add_member
from tests.app.mcp_oauth.helpers import CLIENT, REDIRECT, RESOURCE, pkce
from tests.app.mfa.helpers import cookies_of_user

pytestmark = pytest.mark.asyncio

BASE = "/api/v1"
ALL = "forms:read forms:write responses:read offline_access"
CHATGPT_DOC = (
    b'{"client_id": "https://chatgpt.com/oauth/client.json",'
    b' "client_name": "ChatGPT",'
    b' "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"]}'
)


@pytest.fixture(autouse=True)
def chatgpt(monkeypatch, oauth_on):
    async def fetch(url, host):
        return 200, [(b"cache-control", b"max-age=600")], CHATGPT_DOC

    monkeypatch.setattr(container.mcp_oauth_clients(), "_fetch", fetch)


def session(user, sid="session-1"):
    """A signed-in browser session of ``user`` with a fixed session id."""
    return cookies_of_user(user.model_copy(update={"sid": sid}))


def _query(url):
    return {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}


async def start(client, scope=ALL):
    """An authorization request as ChatGPT starts it: (request id, verifier)."""
    verifier, challenge = pkce()
    reply = await client.get(
        f"{BASE}/oauth/authorize",
        params={
            "client_id": CLIENT,
            "redirect_uri": REDIRECT,
            "response_type": "code",
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "resource": RESOURCE,
            "scope": scope,
            "state": "st",
        },
    )
    assert reply.status_code == 302, reply.text
    return _query(reply.headers["location"])["request"], verifier


async def view(client, request_id, cookies):
    return await client.get(f"{BASE}/oauth/requests/{request_id}", cookies=cookies)


async def decide(client, request_id, cookies, csrf, **body):
    payload = {"requestId": request_id, "csrfToken": csrf, "approve": True, **body}
    return await client.post(
        f"{BASE}/oauth/authorize/decision", json=payload, cookies=cookies
    )


def entry(page, workspace):
    return next(w for w in page["workspaces"] if w["id"] == str(workspace.id))


async def connect(client, workspace, user=testUser, scopes=("forms:read",), sid="s1"):
    """Through the page: (request id, verifier, redirect)."""
    request_id, verifier = await start(client)
    cookies = session(user, sid)
    page = (await view(client, request_id, cookies)).json()
    reply = await decide(
        client,
        request_id,
        cookies,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=list(scopes),
        acknowledged=[s for s in scopes if s == "responses:read"],
    )
    assert reply.status_code == 200, reply.text
    return request_id, verifier, reply.json()["redirect"]


async def audit_events(workspace):
    return [
        e
        for e in await container.workspace_audit_repo().many()
        if str(e.workspace_id) == str(workspace.id)
    ]


# -- the page and the decision -----------------------------------------------------
async def test_an_owner_approves_and_the_client_gets_a_code_it_can_exchange(
    client: AsyncClient, workspace
):
    request_id, verifier = await start(client)
    cookies = session(testUser)
    reply = await view(client, request_id, cookies)
    assert reply.status_code == 200, reply.text
    assert reply.headers["cache-control"] == "no-store"
    page = reply.json()
    assert page["client"] == {
        "client_id": CLIENT,
        "name": "ChatGPT",
        "redirect_host": "chatgpt.com",
        "verified": True,
    }
    mine = entry(page, workspace)
    assert mine["may_connect"] is True
    assert mine["scopes"] == [
        "forms:read",
        "forms:write",
        "responses:read",
        "offline_access",
    ]
    reply = await decide(
        client,
        request_id,
        cookies,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["forms:read", "responses:read", "offline_access"],
        acknowledged=["responses:read"],
    )
    assert reply.status_code == 200, reply.text
    redirect = reply.json()["redirect"]
    assert redirect.startswith(REDIRECT + "?")
    query = _query(redirect)
    assert query["state"] == "st"
    assert query["iss"] == "https://bc.example.test/api/v1/oauth"
    tokens = await client.post(
        f"{BASE}/oauth/token",
        data={
            "grant_type": "authorization_code",
            "code": query["code"],
            "client_id": CLIENT,
            "redirect_uri": REDIRECT,
            "code_verifier": verifier,
            "resource": RESOURCE,
        },
    )
    assert tokens.status_code == 200, tokens.text
    assert tokens.json()["scope"] == "forms:read offline_access responses:read"
    connected = [
        e for e in await audit_events(workspace) if e.event == "oauth_app_connected"
    ]
    assert len(connected) == 1
    assert connected[0].client_id == CLIENT
    assert connected[0].oauth_scopes == [
        "forms:read",
        "offline_access",
        "responses:read",
    ]
    assert connected[0].user_id == str(testUser.id)


async def test_a_decision_uses_the_request_up(client: AsyncClient, workspace):
    request_id, _verifier, _redirect = await connect(client, workspace)
    again = await view(client, request_id, session(testUser, "s1"))
    assert again.status_code == 410
    assert again.json()["code"] == "request_expired"


async def test_denying_sends_access_denied_back(client: AsyncClient, workspace):
    request_id, _ = await start(client)
    cookies = session(testUser)
    page = (await view(client, request_id, cookies)).json()
    reply = await decide(client, request_id, cookies, page["csrf_token"], approve=False)
    query = _query(reply.json()["redirect"])
    assert query["error"] == "access_denied"
    assert query["state"] == "st"
    assert "code" not in query


async def test_the_request_belongs_to_the_session_that_opened_it(
    client: AsyncClient, workspace
):
    request_id, _ = await start(client)
    page = (await view(client, request_id, session(testUser, "mine"))).json()
    other = session(testUser, "someone-elses")
    assert (await view(client, request_id, other)).json()[
        "code"
    ] == "request_other_session"
    reply = await decide(
        client,
        request_id,
        other,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["forms:read"],
    )
    assert reply.status_code == 403
    assert reply.json()["code"] == "request_other_session"


async def test_a_wrong_csrf_token_is_refused_and_leaves_the_request_usable(
    client: AsyncClient, workspace
):
    request_id, _ = await start(client)
    cookies = session(testUser)
    page = (await view(client, request_id, cookies)).json()
    body = dict(workspaceId=str(workspace.id), scopes=["forms:read"])
    wrong = await decide(client, request_id, cookies, "forged-token", **body)
    assert wrong.status_code == 403 and wrong.json()["code"] == "csrf_invalid"
    right = await decide(client, request_id, cookies, page["csrf_token"], **body)
    assert right.status_code == 200, right.text


async def test_only_the_latest_page_loads_token_counts(client: AsyncClient, workspace):
    request_id, _ = await start(client)
    cookies = session(testUser)
    first = (await view(client, request_id, cookies)).json()["csrf_token"]
    second = (await view(client, request_id, cookies)).json()["csrf_token"]
    body = dict(workspaceId=str(workspace.id), scopes=["forms:read"])
    assert (await decide(client, request_id, cookies, first, **body)).status_code == 403
    assert (
        await decide(client, request_id, cookies, second, **body)
    ).status_code == 200


async def test_reading_answers_needs_the_acknowledgement(
    client: AsyncClient, workspace
):
    request_id, _ = await start(client)
    cookies = session(testUser)
    page = (await view(client, request_id, cookies)).json()
    reply = await decide(
        client,
        request_id,
        cookies,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["responses:read"],
    )
    assert reply.status_code == 400
    assert reply.json()["code"] == "acknowledgement_required"


async def test_a_scope_the_app_did_not_ask_for_is_refused(
    client: AsyncClient, workspace
):
    request_id, _ = await start(client, scope="forms:read")
    cookies = session(testUser)
    page = (await view(client, request_id, cookies)).json()
    assert entry(page, workspace)["scopes"] == ["forms:read"]
    reply = await decide(
        client,
        request_id,
        cookies,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["forms:write"],
    )
    assert reply.json()["code"] == "scope_not_requested"


# -- who may connect ---------------------------------------------------------------
async def test_by_default_only_admins_may_connect(client: AsyncClient, workspace):
    editor = await add_member(workspace, WorkspaceRoles.EDITOR.value)
    admin = await add_member(workspace, WorkspaceRoles.ADMIN.value)
    request_id, _ = await start(client)
    page = (await view(client, request_id, session(editor))).json()
    assert entry(page, workspace)["may_connect"] is False
    assert entry(page, workspace)["reason"] == ADMINS_ONLY
    reply = await decide(
        client,
        request_id,
        session(editor),
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["forms:read"],
    )
    assert reply.json()["code"] == "workspace_not_allowed"
    other_request, _ = await start(client)
    admin_page = (await view(client, other_request, session(admin))).json()
    assert entry(admin_page, workspace)["may_connect"] is True


async def test_members_connect_within_their_own_rights(client: AsyncClient, workspace):
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "members"})
    reviewer = await add_member(workspace, WorkspaceRoles.REVIEWER.value)
    request_id, _ = await start(client)
    cookies = session(reviewer)
    page = (await view(client, request_id, cookies)).json()
    offered = entry(page, workspace)["scopes"]
    # a reviewer has no response.export: never offered responses:read
    assert "responses:read" not in offered and "forms:write" not in offered
    assert "forms:read" in offered
    reply = await decide(
        client,
        request_id,
        cookies,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["responses:read"],
        acknowledged=["responses:read"],
    )
    assert reply.status_code == 403
    assert reply.json()["code"] == "scope_not_allowed_by_role"


async def test_a_workspace_that_turned_apps_off_offers_nothing(
    client: AsyncClient, workspace
):
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "off"})
    request_id, _ = await start(client)
    page = (await view(client, request_id, session(testUser))).json()
    mine = entry(page, workspace)
    assert (mine["may_connect"], mine["reason"], mine["scopes"]) == (
        False,
        "apps_off",
        [],
    )


async def test_a_previous_connection_offers_to_continue_as_before_never_silently(
    client: AsyncClient, workspace
):
    await connect(client, workspace, scopes=("forms:read", "forms:write"))
    request_id, _ = await start(client, scope="forms:read")
    reply = await view(client, request_id, session(testUser, "s2"))
    page = reply.json()
    assert page["reusable"] == {
        "workspace_id": str(workspace.id),
        "scopes": ["forms:read"],
    }
    assert entry(page, workspace)["connected_scopes"] == ["forms:read", "forms:write"]
    # nothing was decided by showing the page
    stored = await container.mcp_oauth_repo().get_request(request_id)
    assert stored.used_at is None


async def test_a_rule_switched_on_mid_consent_revokes_the_new_grant(
    client: AsyncClient, workspace, monkeypatch
):
    calls = {"n": 0}
    real = McpOAuthConsent.eligibility

    async def flips(self, user, ws):
        calls["n"] += 1
        if calls["n"] >= 3:  # the page, the check, then the check after the grant
            await container.workspace_repo().set_fields(ws, {"ai_apps": "off"})
            ws = await container.workspace_repo().find_by_id(ws.id)
        return await real(self, user, ws)

    monkeypatch.setattr(McpOAuthConsent, "eligibility", flips)
    request_id, _ = await start(client)
    cookies = session(testUser)
    page = (await view(client, request_id, cookies)).json()
    reply = await decide(
        client,
        request_id,
        cookies,
        page["csrf_token"],
        workspaceId=str(workspace.id),
        scopes=["forms:read"],
    )
    assert reply.status_code == 409
    assert reply.json()["code"] == "workspace_rule_changed"
    grants = await container.mcp_oauth_repo().live_grants(
        workspace_id=str(workspace.id), now=container.mcp_oauth_service()._clock()
    )
    assert grants == []


async def test_turning_mfa_on_revokes_before_and_after_storing(
    client: AsyncClient, workspace, monkeypatch
):
    from backend.app.services.mcp_oauth.service import McpOAuthService

    from backend.config import settings

    monkeypatch.setattr(settings.totp, "ENABLED", True)
    seen = []
    real = McpOAuthService.revoke_workspaces

    async def spy(self, ids, reason):
        stored = await container.workspace_repo().find_by_id(workspace.id)
        seen.append(bool(stored.require_totp))
        return await real(self, ids, reason)

    monkeypatch.setattr(McpOAuthService, "revoke_workspaces", spy)
    reply = await client.put(
        f"{BASE}/workspaces/{workspace.id}/security/totp",
        json={"required": True},
        cookies=cookies_of_user(testUser.model_copy(update={"mfa": True})),
    )
    assert reply.status_code == 200, reply.text
    assert seen == [False, True]


# -- connected apps ----------------------------------------------------------------
async def test_a_person_sees_and_revokes_their_own_connections(
    client: AsyncClient, workspace
):
    await connect(client, workspace)
    cookies = session(testUser)
    mine = (await client.get(f"{BASE}/oauth/grants", cookies=cookies)).json()
    assert [(g["client_name"], g["workspace_title"]) for g in mine] == [
        ("ChatGPT", workspace.title)
    ]
    stranger = await add_member(workspace, WorkspaceRoles.ADMIN.value)
    gone = await client.delete(
        f"{BASE}/oauth/grants/{mine[0]['id']}", cookies=session(stranger)
    )
    assert gone.status_code == 404  # not theirs
    reply = await client.delete(f"{BASE}/oauth/grants/{mine[0]['id']}", cookies=cookies)
    assert reply.status_code == 204
    assert (await client.get(f"{BASE}/oauth/grants", cookies=cookies)).json() == []
    grant = await container.mcp_oauth_repo().get_grant(mine[0]["id"])
    assert grant.revoked_reason == REVOKED_BY_USER
    revoked = [
        e for e in await audit_events(workspace) if e.event == "oauth_app_revoked"
    ]
    assert revoked[0].reason == REVOKED_BY_USER


async def test_an_admin_sees_and_revokes_the_workspaces_connections(
    client: AsyncClient, workspace
):
    await connect(client, workspace)
    admin = await add_member(workspace, WorkspaceRoles.ADMIN.value)
    url = f"{BASE}/workspaces/{workspace.id}/oauth/grants"
    listed = (await client.get(url, cookies=session(admin))).json()
    assert [g["user_id"] for g in listed] == [str(testUser.id)]
    editor = await add_member(workspace, WorkspaceRoles.EDITOR.value)
    assert (await client.get(url, cookies=session(editor))).status_code == 403
    reply = await client.delete(f"{url}/{listed[0]['id']}", cookies=session(admin))
    assert reply.status_code == 204
    grant = await container.mcp_oauth_repo().get_grant(listed[0]["id"])
    assert grant.revoked_reason == REVOKED_BY_ADMIN


async def test_restricting_the_rule_revokes_what_it_no_longer_allows(
    client: AsyncClient, workspace
):
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "members"})
    editor = await add_member(workspace, WorkspaceRoles.EDITOR.value)
    await connect(client, workspace, user=editor)
    await connect(client, workspace)  # the owner
    url = f"{BASE}/workspaces/{workspace.id}/security/ai-apps"
    reply = await client.put(url, json={"aiApps": "admins"}, cookies=session(testUser))
    assert reply.json() == {"ai_apps": "admins"}
    repo = container.mcp_oauth_repo()
    clock = container.mcp_oauth_service()._clock
    left = await repo.live_grants(workspace_id=str(workspace.id), now=clock())
    assert [g.user_id for g in left] == [str(testUser.id)]
    ended = await repo.live_grants(user_id=editor.id, now=clock())
    assert ended == []
    changed = [
        e for e in await audit_events(workspace) if e.event == "ai_apps_policy_changed"
    ]
    assert (changed[0].ai_apps, changed[0].previous_ai_apps) == ("admins", "members")
    off = await client.put(url, json={"aiApps": "off"}, cookies=session(testUser))
    assert off.status_code == 200
    assert await repo.live_grants(workspace_id=str(workspace.id), now=clock()) == []
    assert (await client.get(url, cookies=session(testUser))).json() == {
        "ai_apps": "off"
    }


async def test_the_rule_is_an_admins_to_change(client: AsyncClient, workspace):
    url = f"{BASE}/workspaces/{workspace.id}/security/ai-apps"
    editor = await add_member(workspace, WorkspaceRoles.EDITOR.value)
    assert (
        await client.put(url, json={"aiApps": "members"}, cookies=session(editor))
    ).status_code == 403
    bad = await client.put(url, json={"aiApps": "everyone"}, cookies=session(testUser))
    assert bad.status_code == 422


async def test_a_reused_refresh_token_is_in_the_audit_log(
    client: AsyncClient, workspace, monkeypatch
):
    from backend.config import settings

    monkeypatch.setattr(settings.mcp_oauth, "REFRESH_GRACE_SECONDS", 0)
    _request_id, verifier, redirect = await connect(
        client, workspace, scopes=("forms:read", "offline_access")
    )
    tokens = (
        await client.post(
            f"{BASE}/oauth/token",
            data={
                "grant_type": "authorization_code",
                "code": _query(redirect)["code"],
                "client_id": CLIENT,
                "redirect_uri": REDIRECT,
                "code_verifier": verifier,
                "resource": RESOURCE,
            },
        )
    ).json()
    form = {
        "grant_type": "refresh_token",
        "refresh_token": tokens["refresh_token"],
        "client_id": CLIENT,
    }
    assert (await client.post(f"{BASE}/oauth/token", data=form)).status_code == 200
    assert (await client.post(f"{BASE}/oauth/token", data=form)).status_code == 400
    reuse = [e for e in await audit_events(workspace) if e.event == "oauth_token_reuse"]
    assert len(reuse) == 1
    assert reuse[0].target_user_id == str(testUser.id)
    assert reuse[0].user_id == "system"


async def test_every_route_is_missing_while_oauth_is_off(
    client: AsyncClient, workspace, monkeypatch
):
    from backend.config import settings

    monkeypatch.setattr(settings.mcp_oauth, "ENABLED", False)
    cookies = session(testUser)
    for path in (
        f"/oauth/requests/{RecordId()}",
        "/oauth/grants",
        f"/workspaces/{workspace.id}/oauth/grants",
        f"/workspaces/{workspace.id}/security/ai-apps",
    ):
        assert (await client.get(BASE + path, cookies=cookies)).status_code == 404, path

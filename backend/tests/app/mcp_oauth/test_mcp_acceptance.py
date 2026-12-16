"""The MCP server accepts OAuth access tokens (services/mcp_oauth) while
MCP_OAUTH_ENABLED is on, over the real /api/v1/mcp transport: a token acts as
an API key of the person who granted it, re-checked on every call, audited
under its grant, and the 401 tells a client where to sign in."""

from typing import Any, Coroutine

import pytest
from common.ids import RecordId
from common.models.user import User
from httpx import AsyncClient

from backend.app.container import container
from backend.app.models.enum.workspace_roles import WorkspaceRoles
from backend.app.schemas.mcp_oauth import REVOKED_APPS_OFF, REVOKED_APPS_RESTRICTED
from backend.app.schemas.workspace import WorkspaceDocument
from backend.app.schemas.workspace_user import WorkspaceUserDocument
from backend.app.services.api_access import acting_user, key_actor
from backend.app.services.machine_methods import OAUTH_METHOD
from backend.app.services.mcp_oauth.key import grant_key
from backend.config import settings
from tests.app.controllers.data import testUser
from tests.app.controllers.test_mcp_server import (
    MCP_HEADERS,
    MCP_URL,
    _call_tool,
    _make_key,
    _parse_rpc,
    _tool_text,
)
from tests.app.mcp_oauth.helpers import (
    RESOURCE,
    connect,
)

pytestmark = pytest.mark.asyncio


async def _connect(workspace, user=testUser, scopes=None):
    return await connect(container.mcp_oauth_service(), workspace, user, scopes)


async def _post(client, path, token=None):
    headers = dict(MCP_HEADERS)
    if token:
        headers["Authorization"] = f"Bearer {token}"
    return await client.post(
        path,
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
    )


async def _member(workspace, role) -> User:
    user = User(id=str(RecordId()), sub=f"{RecordId()}@example.org")
    await container.workspace_user_repo().save(
        WorkspaceUserDocument(workspace_id=workspace.id, user_id=user.id, roles=[role])
    )
    return user


async def test_a_token_calls_the_tools_as_the_person_who_granted_it(
    client: AsyncClient, workspace, workspace_form, oauth_on
):
    grant, pair = await _connect(workspace)
    forms = _tool_text(await _call_tool(client, pair.access_token, "list_forms", {}))
    assert [f["formId"] for f in forms] == [workspace_form.form_id]

    # audited under the grant, never as a key
    entries = await container.mcp_audit_log_repo().list_by_workspace(workspace.id)
    mine = [e for e in entries if e.grant_id == str(grant.id)]
    assert [e.tool for e in mine] == ["list_forms"]
    assert mine[0].key_id is None


async def test_a_token_is_an_oauth_machine_caller(workspace, oauth_on):
    grant, _pair = await _connect(workspace)
    key = grant_key(grant)
    user = acting_user(key)
    assert user.auth_method == OAUTH_METHOD
    assert user.id == str(testUser.id)
    assert user.sub == f"oauth:{grant.client_id}"
    assert key_actor(key) == f"oauth-grant:{grant.id}"


async def test_api_keys_work_as_before_with_the_switch_on(
    client: AsyncClient, workspace, workspace_form, oauth_on
):
    token = await _make_key(workspace.id, ["forms:read"])
    forms = _tool_text(await _call_tool(client, token, "list_forms", {}))
    assert [f["formId"] for f in forms] == [workspace_form.form_id]


async def test_a_token_lacking_the_scope_is_refused_by_the_tool(
    client: AsyncClient, workspace, workspace_form, oauth_on
):
    _grant, pair = await _connect(workspace, scopes=["forms:read"])
    refused = await _call_tool(
        client, pair.access_token, "list_responses", {"form_id": workspace_form.form_id}
    )
    assert refused.get("isError") is True
    assert "responses:read" in refused["content"][0]["text"]


METADATA = "https://bc.example.test/api/v1/.well-known/oauth-protected-resource"


async def _call_at(client: AsyncClient, path: str, token: str, name: str, args):
    response = await client.post(
        path,
        headers={**MCP_HEADERS, "Authorization": f"Bearer {token}"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": name, "arguments": args},
        },
    )
    assert response.status_code == 200, response.text
    return _parse_rpc(response)["result"]


async def test_a_missing_scope_carries_the_sign_in_challenge(
    client: AsyncClient, workspace, workspace_form, oauth_on
):
    """The scope a call needs is known only once the tool runs, so the
    challenge travels in the tool result (``_meta["mcp/www_authenticate"]``),
    asking for the granted scopes plus the missing one; the text is the
    refusal every caller gets."""
    _grant, pair = await _connect(workspace, scopes=["forms:read"])
    args = {"form_id": workspace_form.form_id}
    refused = await _call_at(
        client, MCP_URL + "/", pair.access_token, "list_responses", args
    )
    assert refused == {
        "content": [
            {
                "type": "text",
                "text": "Error executing tool list_responses: "
                "This API key lacks the 'responses:read' scope.",
            }
        ],
        "isError": True,
        "_meta": {
            "mcp/www_authenticate": [
                f'Bearer resource_metadata="{METADATA}", '
                'scope="forms:read responses:read offline_access", '
                'error="insufficient_scope", '
                'error_description="This connection lacks the responses:read '
                'scope. Sign in again to grant it."'
            ]
        },
    }

    # called at .../mcp: the metadata naming that URL, as the 401's
    bare = await _call_at(client, MCP_URL, pair.access_token, "list_responses", args)
    (challenge,) = bare["_meta"]["mcp/www_authenticate"]
    assert challenge.startswith(f'Bearer resource_metadata="{METADATA}?form=bare", ')


async def test_a_tool_that_creates_asks_for_forms_write(
    client: AsyncClient, workspace, oauth_on
):
    _grant, pair = await _connect(
        workspace, scopes=["forms:read", "responses:read", "offline_access"]
    )
    refused = await _call_tool(
        client, pair.access_token, "create_form", {"title": "New"}
    )
    (challenge,) = refused["_meta"]["mcp/www_authenticate"]
    assert 'scope="forms:read forms:write responses:read offline_access"' in challenge
    assert 'error="insufficient_scope"' in challenge


async def test_an_api_key_without_the_scope_gets_no_challenge(
    client: AsyncClient, workspace, workspace_form, oauth_on
):
    token = await _make_key(workspace.id, ["forms:read"])
    refused = await _call_tool(
        client, token, "list_responses", {"form_id": workspace_form.form_id}
    )
    assert refused == {
        "content": [
            {
                "type": "text",
                "text": "Error executing tool list_responses: "
                "This API key lacks the 'responses:read' scope.",
            }
        ],
        "isError": True,
    }


async def test_a_refusal_on_the_persons_rights_gets_no_challenge(
    client: AsyncClient, workspace, workspace_form, oauth_on
):
    """Signing in again cannot give a person rights they lack in the
    workspace, so that refusal carries no challenge."""
    # members may connect: under the default "admins only" this person's token
    # is refused before any tool runs (test_an_admin_demoted_under_admins_only_...)
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "members"})
    person = await _member(workspace, WorkspaceRoles.VIEWER)
    _grant, pair = await _connect(
        workspace, user=person, scopes=["forms:read", "forms:write"]
    )
    refused = await _call_tool(
        client, pair.access_token, "create_form", {"title": "New"}
    )
    assert refused.get("isError") is True
    assert "_meta" not in refused
    assert "Forbidden" in refused["content"][0]["text"]


@pytest.mark.parametrize("role", ["VIEWER", "REVIEWER"])
async def test_a_scope_the_person_could_not_grant_gets_no_challenge(
    client: AsyncClient, workspace, workspace_form, oauth_on, role
):
    """The consent page never offers a Reviewer or Viewer ``responses:read``
    (no export elevation for tokens), so asking them to sign in again for it
    would only loop: the refusal carries no challenge."""
    # members may connect: under the default "admins only" this person's token
    # is refused before any tool runs (test_an_admin_demoted_under_admins_only_...)
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "members"})
    person = await _member(workspace, WorkspaceRoles(role))
    _grant, pair = await _connect(
        workspace, user=person, scopes=["forms:read", "offline_access"]
    )
    refused = await _call_tool(
        client,
        pair.access_token,
        "list_responses",
        {"form_id": workspace_form.form_id},
    )
    assert refused.get("isError") is True
    assert "_meta" not in refused
    assert "responses:read" in refused["content"][0]["text"]


@pytest.mark.parametrize("demoted_to", ["VIEWER", "REVIEWER"])
async def test_rights_are_rechecked_on_every_call(
    client: AsyncClient,
    workspace: Coroutine[Any, Any, WorkspaceDocument],
    workspace_form,
    oauth_on,
    demoted_to,
):
    """Granted by an Admin, the token stops reading answers once they are a
    Reviewer or Viewer: neither role exports answers, and a token gets no
    export of its own (unlike a key an admin made with that role)."""
    # members may connect: under the default "admins only" the demotion would
    # end the connection outright (test_an_admin_demoted_under_admins_only_...)
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "members"})
    person = await _member(workspace, WorkspaceRoles.ADMIN)
    _grant, pair = await _connect(workspace, user=person)
    args = {"form_id": workspace_form.form_id}
    allowed = await _call_tool(client, pair.access_token, "list_responses", args)
    assert not allowed.get("isError"), allowed

    repo = container.workspace_user_repo()
    membership = await repo.find_workspace_user(workspace.id, RecordId(person.id))
    membership.roles = [WorkspaceRoles(demoted_to)]
    await repo.save(membership)

    refused = await _call_tool(client, pair.access_token, "list_responses", args)
    assert refused.get("isError") is True
    assert "response.export" in refused["content"][0]["text"]


async def test_the_switch_off_refuses_tokens_and_sends_no_challenge(
    client: AsyncClient, workspace, oauth_on, monkeypatch
):
    _grant, pair = await _connect(workspace)
    monkeypatch.setattr(settings.mcp_oauth, "ENABLED", False)
    response = await _post(client, MCP_URL + "/", pair.access_token)
    assert response.status_code == 401
    assert "www-authenticate" not in response.headers
    assert "API key" in response.json()["error"]


async def test_the_401_names_the_metadata_of_the_url_called(
    client: AsyncClient, oauth_on
):
    metadata = "https://bc.example.test/api/v1/.well-known/oauth-protected-resource"
    scopes = 'scope="forms:read forms:write responses:read deletion_requests:read offline_access"'

    response = await _post(client, MCP_URL + "/")
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == (
        f'Bearer resource_metadata="{metadata}", {scopes}'
    )

    # the slash-less URL: the metadata whose resource names that form
    response = await _post(client, MCP_URL)
    assert response.status_code == 401
    assert (
        f'resource_metadata="{metadata}?form=bare"'
        in response.headers["www-authenticate"]
    )

    # a token that is not good: invalid_token
    response = await _post(client, MCP_URL + "/", "bco_" + "0" * 64)
    assert response.status_code == 401
    assert response.headers["www-authenticate"].endswith(', error="invalid_token"')
    assert "API key" in response.json()["error"]


async def test_a_revoked_connection_is_refused(
    client: AsyncClient, workspace, oauth_on
):
    grant, pair = await _connect(workspace)
    await container.mcp_oauth_repo().revoke_grant(
        str(grant.id), "revoked_by_user", grant.created_at.replace(year=2027)
    )
    response = await _post(client, MCP_URL + "/", pair.access_token)
    assert response.status_code == 401


async def test_the_resource_url_setting_is_the_audience(
    client: AsyncClient, workspace, workspace_form, oauth_on, monkeypatch
):
    _grant, pair = await _connect(workspace)
    monkeypatch.setattr(
        settings.mcp_oauth, "RESOURCE_URL", RESOURCE.rstrip("/")
    )  # the same audience written without the slash
    forms = _tool_text(await _call_tool(client, pair.access_token, "list_forms", {}))
    assert [f["formId"] for f in forms] == [workspace_form.form_id]


async def _demote(workspace, person, role) -> None:
    repo = container.workspace_user_repo()
    membership = await repo.find_workspace_user(workspace.id, RecordId(person.id))
    membership.roles = [role]
    await repo.save(membership)


async def test_an_admin_demoted_under_admins_only_loses_the_connection(
    client: AsyncClient, workspace, oauth_on
):
    """The default rule lets only admins connect AI apps. An admin demoted to
    Editor (who still holds ``form.edit``, so ``forms:write`` would keep
    working) is refused on the next call, and the connection is revoked,
    whichever way the role changed."""
    person = await _member(workspace, WorkspaceRoles.ADMIN)
    grant, pair = await _connect(
        workspace, user=person, scopes=["forms:read", "forms:write", "offline_access"]
    )
    assert (await _post(client, MCP_URL, pair.access_token)).status_code == 200

    await _demote(workspace, person, WorkspaceRoles.EDITOR)

    refused = await _post(client, MCP_URL, pair.access_token)
    assert refused.status_code == 401
    # a call racing the first one (it passed authentication before the grant
    # was revoked) is refused too, and the revocation audited only once
    racing = grant_key(grant)
    assert await container.mcp_oauth_connected_apps().admit(racing) is False
    stored = await container.mcp_oauth_repo().get_grant(str(grant.id))
    assert stored.revoked_at is not None
    assert stored.revoked_reason == REVOKED_APPS_RESTRICTED
    revoked = [
        e
        for e in await container.workspace_audit_repo().many()
        if e.event == "oauth_app_revoked" and str(e.workspace_id) == str(workspace.id)
    ]
    assert len(revoked) == 1
    assert revoked[0].target_user_id == str(person.id)
    assert revoked[0].user_id == "system"


async def test_a_demoted_admin_keeps_the_connection_when_members_may_connect(
    client: AsyncClient, workspace, oauth_on
):
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "members"})
    person = await _member(workspace, WorkspaceRoles.ADMIN)
    _grant, pair = await _connect(workspace, user=person, scopes=["forms:read"])
    await _demote(workspace, person, WorkspaceRoles.EDITOR)
    assert (await _post(client, MCP_URL, pair.access_token)).status_code == 200


async def test_connections_end_on_the_next_call_once_apps_are_off(
    client: AsyncClient, workspace, oauth_on
):
    """Turning the rule off revokes every connection at once; the per-call
    check also catches a grant the sweep missed (one stored meanwhile)."""
    grant, pair = await _connect(workspace, scopes=["forms:read"])
    await container.workspace_repo().set_fields(workspace, {"ai_apps": "off"})
    assert (await _post(client, MCP_URL, pair.access_token)).status_code == 401
    stored = await container.mcp_oauth_repo().get_grant(str(grant.id))
    assert stored.revoked_reason == REVOKED_APPS_OFF

"""An OAuth connection acts as the person who granted it, so it ends with their
place in the workspace, with their account, with the workspace, and when the
workspace starts requiring SSO or a second factor (it was checked against
those at consent). Revoked, not deleted: "Connected apps" and the audit keep
it until the purge."""

import pytest
from common.ids import RecordId
from common.models.user import User
from httpx import AsyncClient

from backend.app.container import container
from backend.app.schemas.mcp_oauth import (
    REVOKED_ACCOUNT_DELETED,
    REVOKED_MEMBER_REMOVED,
    REVOKED_MFA_REQUIRED,
    REVOKED_SSO_REQUIRED,
    REVOKED_WORKSPACE_DELETED,
)
from backend.app.services import workspace_service
from backend.app.services.mcp_oauth.service import McpOAuthService
from backend.app.services.api_key_lifecycle import ApiKeyLifecycle, SystemActor
from backend.config import settings
from tests.app.controllers.data import testUser
from tests.app.controllers.test_api_key_revocation import (  # noqa: F401 — fixtures
    auth_lookup,
    invite_again,
    no_storage,
    remove,
)
from tests.app.controllers.test_sso_every_request import (  # noqa: F401 — fixtures
    _cookies,
    _require,
    sso_on,
    sso_workspace,
)
from tests.app.form_access.helpers import add_member
from tests.app.mcp_oauth.helpers import connect
from tests.app.mfa.helpers import cookies_of_user

pytestmark = pytest.mark.asyncio


async def _connect(workspace, user):
    grant, _pair = await connect(container.mcp_oauth_service(), workspace, user)
    return grant


async def _reason(grant):
    stored = await container.mcp_oauth_repo().get_grant(str(grant.id))
    return stored.revoked_reason if stored.revoked_at else None


async def test_removing_a_member_revokes_their_connections_there_only(
    client: AsyncClient, workspace, workspace_1, auth_lookup
):
    person = await add_member(workspace, "ADMIN")
    bystander = await add_member(workspace, "ADMIN")
    await invite_again(workspace_1, person)
    mine = await _connect(workspace, person)
    elsewhere = await _connect(workspace_1, person)
    theirs = await _connect(workspace, bystander)

    assert (await remove(client, workspace, person)).status_code == 200

    assert await _reason(mine) == REVOKED_MEMBER_REMOVED
    assert await _reason(elsewhere) is None
    assert await _reason(theirs) is None
    # invited again, the person does not get the connection back
    await invite_again(workspace, person)
    assert await _reason(mine) == REVOKED_MEMBER_REMOVED


async def test_a_directory_deprovisioning_revokes_the_connections(workspace):
    person = await add_member(workspace, "ADMIN")
    grant = await _connect(workspace, person)
    await container.workspace_user_service().revoke_api_keys_of_member(
        workspace.id, person.id, SystemActor(person.id), "scim_deprovisioned"
    )
    assert await _reason(grant) == REVOKED_MEMBER_REMOVED


async def test_deleting_an_account_revokes_its_connections_everywhere(
    workspace, workspace_1, no_storage
):
    leaving = User(id=str(RecordId()), sub=f"{RecordId()}@example.org")
    await workspace_service.create_workspace(leaving)
    for shared in (workspace, workspace_1):
        await invite_again(shared, leaving, "COLLABORATOR")
    grants = [await _connect(workspace, leaving), await _connect(workspace_1, leaving)]
    owners = await _connect(workspace, testUser)

    await container.workspace_service().delete_workspaces_of_user_with_forms(leaving)

    for grant in grants:
        assert await _reason(grant) == REVOKED_ACCOUNT_DELETED
    assert await _reason(owners) is None


async def test_deleting_a_workspace_revokes_every_connection_of_it(
    workspace, workspace_1
):
    member = await add_member(workspace, "ADMIN")
    gone = [await _connect(workspace, testUser), await _connect(workspace, member)]
    stays = await _connect(workspace_1, testUser)

    await container.workspace_user_service().forget_access_of_workspaces([workspace.id])

    for grant in gone:
        assert await _reason(grant) == REVOKED_WORKSPACE_DELETED
    assert await _reason(stays) is None


async def test_a_failing_revocation_never_holds_the_removal_back(workspace):
    class Broken:
        async def revoke_member(self, *args):
            raise RuntimeError("store down")

    lifecycle = ApiKeyLifecycle(
        container.workspace_api_key_repo(),
        container.workspace_audit_repo(),
        oauth_service=Broken(),
    )
    assert await lifecycle.revoke_member_grants(workspace.id, "u1") == 0


async def test_requiring_a_second_factor_revokes_the_workspaces_connections(
    client: AsyncClient, workspace, workspace_1, monkeypatch
):
    monkeypatch.setattr(settings.totp, "ENABLED", True)
    grant = await _connect(workspace, testUser)
    other = await _connect(workspace_1, testUser)
    reply = await client.put(
        f"/api/v1/workspaces/{workspace.id}/security/totp",
        json={"required": True},
        cookies=cookies_of_user(testUser.model_copy(update={"mfa": True})),
    )
    assert reply.status_code == 200, reply.text
    assert await _reason(grant) == REVOKED_MFA_REQUIRED
    assert await _reason(other) is None


async def test_requiring_sso_revokes_the_workspaces_connections(
    client: AsyncClient, sso_workspace, workspace_1
):
    grant = await _connect(sso_workspace, testUser)
    other = await _connect(workspace_1, testUser)
    await _require(client, sso_workspace)
    assert await _reason(grant) == REVOKED_SSO_REQUIRED
    assert await _reason(other) is None


class _RevokeFails:
    async def __call__(self, *args, **kwargs):
        raise RuntimeError("store down")


async def _put_or_error(call):
    """The reply to a request the server fails on (500), or the error the test
    client raises for it."""
    try:
        return (await call()).status_code
    except RuntimeError:
        return 500


async def test_a_second_factor_is_not_required_while_connections_cannot_be_revoked(
    client: AsyncClient, workspace, monkeypatch
):
    monkeypatch.setattr(settings.totp, "ENABLED", True)
    grant = await _connect(workspace, testUser)
    monkeypatch.setattr(McpOAuthService, "revoke_workspaces", _RevokeFails())
    status = await _put_or_error(
        lambda: client.put(
            f"/api/v1/workspaces/{workspace.id}/security/totp",
            json={"required": True},
            cookies=cookies_of_user(testUser.model_copy(update={"mfa": True})),
        )
    )
    assert status >= 500
    stored = await container.workspace_repo().get_or_404(workspace.id)
    assert not stored.require_totp
    assert await _reason(grant) is None


async def test_sso_is_not_required_while_connections_cannot_be_revoked(
    client: AsyncClient, sso_workspace, monkeypatch
):
    grant = await _connect(sso_workspace, testUser)
    monkeypatch.setattr(McpOAuthService, "revoke_workspaces", _RevokeFails())
    status = await _put_or_error(
        lambda: client.put(
            f"/api/v1/workspaces/{sso_workspace.id}/sso/settings",
            json={"ssoRequired": True},
            cookies=_cookies(testUser),
        )
    )
    assert status >= 500
    stored = await container.workspace_repo().get_or_404(sso_workspace.id)
    assert not stored.sso_required
    assert await _reason(grant) is None

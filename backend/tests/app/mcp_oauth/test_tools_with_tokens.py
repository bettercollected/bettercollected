"""The MCP server's own tool tests, run again with OAuth access tokens in place
of API keys: every tool keeps working under a token's ceiling (the permissions
of its granted scopes, api_access.token_ceiling), and every refusal still
holds. The classes are the API-key suites', unchanged; only the helper that
makes their credential is swapped."""

import pytest

from backend.app.container import container
from backend.app.services.mcp_oauth import connected_apps
from backend.app.services.mcp_oauth.consent import AI_APPS_MEMBERS
from backend.app.services.mcp_oauth.service import ACKNOWLEDGED_SCOPES, TOKEN_SCOPES
from tests.app.controllers import (
    test_mcp_form_spec,
    test_mcp_publish_refusal,
    test_mcp_server,
)
from tests.app.controllers.data import testUser
from tests.app.mcp_oauth.helpers import REDIRECT, RESOURCE, pkce

CLIENT = "https://claude.ai/oauth/claude-code-client-metadata"


async def _make_token(workspace_id, scopes, user=testUser):
    if not set(scopes) <= TOKEN_SCOPES:
        pytest.skip(f"not a scope a token can carry: {scopes}")
    svc = container.mcp_oauth_service()
    grant = await svc.grant(
        user_id=str(user.id),
        workspace_id=workspace_id,
        client_id=CLIENT,
        client_name="Claude Code",
        scopes=list(scopes),
        resource=RESOURCE,
        acknowledged=[s for s in scopes if s in ACKNOWLEDGED_SCOPES],
    )
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    pair = await svc.exchange_code(
        code=code,
        client_id=CLIENT,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
        resource=RESOURCE,
    )
    return pair.access_token


@pytest.fixture(autouse=True)
def tokens_instead_of_keys(oauth_on, monkeypatch):
    for module in (test_mcp_server, test_mcp_form_spec, test_mcp_publish_refusal):
        monkeypatch.setattr(module, "_make_key", _make_token)
    # the suites' tokens belong to members of every role, as their keys do: run
    # them under "members may connect", where a token narrows to the person's
    # rights on each call (under the default "admins only" a non-admin's token
    # is refused outright: test_mcp_acceptance covers that)
    monkeypatch.setattr(
        connected_apps, "ai_apps_rule", lambda workspace: AI_APPS_MEMBERS
    )


class TestMCPServerWithTokens(test_mcp_server.TestMCPServer):
    pass


class TestMCPFormSpecWithTokens(test_mcp_form_spec.TestMCPFormSpec):
    pass


class TestMCPLimitsWithTokens(test_mcp_form_spec.TestMCPLimits):
    pass


class TestMCPGrowthWithTokens(test_mcp_form_spec.TestMCPGrowth):
    pass


class TestPublishWithTokens(test_mcp_publish_refusal.TestOverTheTransport):
    pass


class TestPublishPermissionsWithTokens(
    test_mcp_publish_refusal.TestPermissionsUnchanged
):
    pass

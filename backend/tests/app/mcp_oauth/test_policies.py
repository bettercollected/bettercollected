"""An OAuth token's caller (``auth_method="oauth"``) is a machine credential
wherever an API key's is: outside the SSO and second-factor requirements per
call, and refused where only a signed-in person may act."""

import datetime as dt

import pytest
from common.models.user import User
from common.records import RecordId

from backend.app.exceptions import HTTPException
from backend.app.models.enum.permission import Permission
from backend.app.schemas.mcp_oauth import OAuthGrantDocument
from backend.app.services.api_access import acting_user, token_ceiling
from backend.app.services.form_promotion.service import FormPromotionService
from backend.app.services.machine_methods import (
    API_KEY_METHOD,
    OAUTH_METHOD,
    is_machine,
)
from backend.app.services.mcp_oauth.key import grant_key
from backend.app.services.sso.policy import session_exempt


def _user(method):
    return User(id="5f00000000000000000000aa", sub="x", auth_method=method)


def test_both_machine_credentials_and_nothing_else_are_machines():
    assert is_machine(_user(API_KEY_METHOD))
    assert is_machine(_user(OAUTH_METHOD))
    for method in (None, "otp", "sso", "google", "OAUTH", "oauth "):
        assert not is_machine(_user(method)), method


def test_the_sso_requirement_does_not_cover_tokens_but_still_covers_sessions():
    assert session_exempt(OAUTH_METHOD, None)
    assert session_exempt(API_KEY_METHOD, None)
    assert not session_exempt("otp", None)


@pytest.mark.parametrize("method", [API_KEY_METHOD, OAUTH_METHOD])
def test_promotion_is_a_signed_in_persons_action(method):
    with pytest.raises(HTTPException) as refused:
        FormPromotionService._session_only(_user(method))
    assert refused.value.content["code"] == "promotion_needs_session"
    FormPromotionService._session_only(_user("otp"))


def _token_user(scopes):
    grant = OAuthGrantDocument(
        user_id="5f00000000000000000000aa",
        workspace_id=RecordId(),
        client_id="https://chatgpt.com/oauth/client.json",
        client_name="ChatGPT",
        scopes=scopes,
        resource="https://bc.example.test/api/v1/mcp/",
        expires_at=dt.datetime.now(dt.timezone.utc) + dt.timedelta(days=1),
    )
    return acting_user(grant_key(grant))


def test_a_token_acts_with_no_more_than_its_granted_scopes():
    user = _token_user(["forms:read", "offline_access"])
    assert user.auth_method == OAUTH_METHOD
    assert user.key_ceiling == frozenset(p.value for p in token_ceiling(["forms:read"]))
    # whatever the person's own role: a read-only token never edits or creates
    assert Permission.FORM_EDIT.value not in user.key_ceiling
    assert Permission.FORM_CREATE.value not in user.key_ceiling


def test_each_scope_brings_what_its_tools_need_around_it():
    writes = token_ceiling(["forms:write"])
    assert {Permission.FORM_READ, Permission.FORM_CREATE} <= writes
    for scope in ("responses:read", "deletion_requests:read"):
        assert Permission.FORM_READ in token_ceiling([scope])
    assert token_ceiling(["offline_access", "nonsense"]) == frozenset()

"""An OAuth token's caller (``auth_method="oauth"``) is a machine credential
wherever an API key's is: outside the SSO and second-factor requirements per
call, and refused where only a signed-in person may act."""

import pytest
from common.models.user import User

from backend.app.exceptions import HTTPException
from backend.app.services.form_promotion.service import FormPromotionService
from backend.app.services.machine_methods import (
    API_KEY_METHOD,
    OAUTH_METHOD,
    is_machine,
)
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

"""Shared pieces of the MCP OAuth tests: a clock the test moves, a service on
it, a PKCE pair, and a grant plus code ready to exchange."""

import base64
import datetime as dt
import hashlib
import secrets

from backend.app.container import container
from backend.app.services.mcp_oauth.service import McpOAuthService
from backend.config import settings

RESOURCE = "https://bc.example.test/api/v1/mcp/"
CLIENT = "https://chatgpt.com/oauth/client.json"
REDIRECT = "https://chatgpt.com/connector_platform_oauth_redirect"
ALL_SCOPES = ["forms:read", "forms:write", "responses:read", "offline_access"]


class Clock:
    def __init__(self):
        self.now = dt.datetime(2026, 12, 16, 10, 0, tzinfo=dt.timezone.utc)

    def __call__(self) -> dt.datetime:
        return self.now

    def advance(self, **delta) -> None:
        self.now += dt.timedelta(**delta)


def pkce():
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode()).digest()
    return verifier, base64.urlsafe_b64encode(digest).rstrip(b"=").decode()


def switch_on(monkeypatch):
    monkeypatch.setattr(settings.mcp_oauth, "ENABLED", True)
    monkeypatch.setattr(settings.mcp_oauth, "RESOURCE_URL", RESOURCE)


def service(clock: Clock) -> McpOAuthService:
    return McpOAuthService(container.mcp_oauth_repo(), clock=clock)


async def granted(svc, workspace, user, scopes=None, client=CLIENT, resource=RESOURCE):
    scopes = list(scopes or ALL_SCOPES)
    return await svc.grant(
        user_id=str(user.id),
        workspace_id=workspace.id,
        client_id=client,
        client_name="ChatGPT",
        scopes=scopes,
        resource=resource,
        acknowledged=[
            s for s in scopes if s in ("responses:read", "deletion_requests:read")
        ],
    )


async def connect(svc, workspace, user, scopes=None, client=CLIENT):
    """Grant, issue a code and exchange it: (grant, token pair)."""
    grant = await granted(svc, workspace, user, scopes, client)
    verifier, challenge = pkce()
    code = await svc.issue_code(grant, redirect_uri=REDIRECT, code_challenge=challenge)
    pair = await svc.exchange_code(
        code=code,
        client_id=client,
        redirect_uri=REDIRECT,
        code_verifier=verifier,
        resource=RESOURCE,
    )
    return grant, pair

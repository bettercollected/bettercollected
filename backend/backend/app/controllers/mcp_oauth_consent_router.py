"""The routes of the consent page and "Connected apps" of the MCP server's
OAuth sign-in (``services/mcp_oauth/consent.py`` and ``connected_apps.py``):

* ``GET /oauth/requests/{id}``: what the consent page shows (and its CSRF
  token); binds the request to this browser session;
* ``POST /oauth/authorize/decision``: approve or deny; answers where the
  browser goes next;
* ``GET /oauth/grants``, ``DELETE /oauth/grants/{id}``: the person's own
  connections;
* ``GET /workspaces/{id}/oauth/grants``, ``DELETE …/{grant_id}``: a
  workspace's connections (admins);
* ``GET|PUT /workspaces/{id}/security/ai-apps``: who may connect AI apps.

All need a full session (not a respondent-scoped one) and answer 404 while
``MCP_OAUTH_ENABLED`` is off. Nothing here is cached.
"""

from http import HTTPStatus
from typing import List, Literal, Optional

from classy_fastapi import Routable, delete, get, post, put
from common.ids import RecordId
from common.models.user import User
from fastapi import Depends, Request
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel
from starlette.responses import JSONResponse, Response

from backend.app.container import container
from backend.app.controllers.mcp_oauth_router import NO_STORE, _over_limit
from backend.app.exceptions import HTTPException
from backend.app.router import router
from backend.app.services.mcp_oauth.authorization_server import available
from backend.app.services.user_service import get_full_user

# (scope, limit, window seconds, overall): per client address
LIMIT_DECISION = ("mcp-oauth-decision", 30, 60, False)


class _Body(BaseModel):
    model_config = ConfigDict(
        alias_generator=to_camel, populate_by_name=True, extra="forbid"
    )


class DecisionBody(_Body):
    request_id: str = Field(min_length=1, max_length=64)
    csrf_token: str = Field(min_length=1, max_length=128)
    approve: bool
    workspace_id: Optional[str] = Field(default=None, max_length=64)
    scopes: List[str] = Field(default_factory=list, max_length=10)
    acknowledged: List[str] = Field(default_factory=list, max_length=10)


class AiAppsBody(_Body):
    ai_apps: Literal["admins", "members", "off"]


def _require_available() -> None:
    if not available():
        raise HTTPException(
            status_code=HTTPStatus.NOT_FOUND,
            content={"code": "not_found", "message": "Not found."},
        )


def _json(body, status: int = HTTPStatus.OK) -> JSONResponse:
    return JSONResponse(body, status_code=status, headers=NO_STORE)


@router(prefix="", tags=["MCP OAuth"])
class McpOAuthConsentRouter(Routable):
    # -- the consent page ------------------------------------------------------
    @get("/oauth/requests/{request_id}", include_in_schema=False)
    async def consent_view(self, request_id: str, user: User = Depends(get_full_user)):
        _require_available()
        return _json(await container.mcp_oauth_consent().view(request_id, user))

    @post("/oauth/authorize/decision", include_in_schema=False)
    async def decision(
        self, body: DecisionBody, request: Request, user: User = Depends(get_full_user)
    ):
        _require_available()
        wait = await _over_limit(request, LIMIT_DECISION)
        if wait is not None:
            return JSONResponse(
                {
                    "code": "too_many_requests",
                    "message": "Too many attempts. Wait a minute.",
                },
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                headers={**NO_STORE, "Retry-After": str(wait)},
            )
        location = await container.mcp_oauth_consent().decide(
            body.request_id,
            user,
            csrf_token=body.csrf_token,
            approve=body.approve,
            workspace_id=body.workspace_id,
            scopes=body.scopes,
            acknowledged=body.acknowledged,
        )
        return _json({"redirect": location})

    # -- a person's own connections ---------------------------------------------
    @get("/oauth/grants", include_in_schema=False)
    async def my_grants(self, user: User = Depends(get_full_user)):
        _require_available()
        return _json(await container.mcp_oauth_connected_apps().mine(user))

    @delete("/oauth/grants/{grant_id}", include_in_schema=False)
    async def revoke_my_grant(self, grant_id: str, user: User = Depends(get_full_user)):
        _require_available()
        await container.mcp_oauth_connected_apps().revoke_mine(user, grant_id)
        return Response(status_code=HTTPStatus.NO_CONTENT, headers=NO_STORE)

    # -- a workspace's connections and rule --------------------------------------
    @get("/workspaces/{workspace_id}/oauth/grants", include_in_schema=False)
    async def workspace_grants(
        self, workspace_id: RecordId, user: User = Depends(get_full_user)
    ):
        _require_available()
        return _json(
            await container.mcp_oauth_connected_apps().of_workspace(user, workspace_id)
        )

    @delete(
        "/workspaces/{workspace_id}/oauth/grants/{grant_id}", include_in_schema=False
    )
    async def revoke_workspace_grant(
        self, workspace_id: RecordId, grant_id: str, user: User = Depends(get_full_user)
    ):
        _require_available()
        await container.mcp_oauth_connected_apps().revoke_in_workspace(
            user, workspace_id, grant_id
        )
        return Response(status_code=HTTPStatus.NO_CONTENT, headers=NO_STORE)

    @get("/workspaces/{workspace_id}/security/ai-apps", include_in_schema=False)
    async def ai_apps(
        self, workspace_id: RecordId, user: User = Depends(get_full_user)
    ):
        _require_available()
        return _json(
            await container.mcp_oauth_connected_apps().rule(user, workspace_id)
        )

    @put("/workspaces/{workspace_id}/security/ai-apps", include_in_schema=False)
    async def set_ai_apps(
        self,
        workspace_id: RecordId,
        body: AiAppsBody,
        user: User = Depends(get_full_user),
    ):
        _require_available()
        return _json(
            await container.mcp_oauth_connected_apps().set_rule(
                user, workspace_id, body.ai_apps
            )
        )

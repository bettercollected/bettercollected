"""'Connected apps': the AI apps a person connected through the MCP server's
OAuth sign-in, and the workspace rule on who may connect them
(docs/mcp-oauth-design.md, "Consent" and "Grant lifecycle").

* A person sees and revokes their own connections, in every workspace.
* A workspace's admins (``security.manage``, as for API keys) see and revoke
  every connection of the workspace, and set ``ai_apps``: ``admins``
  (default), ``members`` or ``off``.

Revoking is never held back: its audit entry is written when it can be, and a
failure to write it is logged. Changing the rule is a change like any other:
recorded first or refused. A stricter rule (admins only, or off) revokes the
connections it no longer allows **before** it is stored, so a failure refuses
the change, and **again after**, so a consent that was in flight meanwhile
cannot keep a connection the rule ended (the consent checks again too).
"""

import datetime as dt
from http import HTTPStatus
from typing import Callable, List

from common.clock import utcnow
from common.models.user import User

from backend.app.exceptions import HTTPException
from backend.app.models.enum.permission import Permission
from backend.app.repositories.postgres.mcp_oauth import (
    PostgresMcpOAuthRepository,
    grant_is_live,
)
from backend.app.schemas.mcp_oauth import (
    REVOKED_APPS_OFF,
    REVOKED_APPS_RESTRICTED,
    REVOKED_BY_ADMIN,
    REVOKED_BY_USER,
    OAuthGrantDocument,
)
from backend.app.schemas.workspace_audit_event import (
    AI_APPS_POLICY_CHANGED,
    OAUTH_APP_REVOKED,
)
from backend.app.services.form_access import audit
from backend.app.services.mcp_oauth.consent import (
    AI_APPS_ADMINS,
    AI_APPS_CHOICES,
    AI_APPS_OFF,
    ai_apps_rule,
)
from backend.app.services.mcp_oauth.service import McpOAuthService


def _not_found() -> HTTPException:
    return HTTPException(
        status_code=HTTPStatus.NOT_FOUND,
        content={"code": "connection_not_found", "message": "No such connection."},
    )


def _grant_view(grant: OAuthGrantDocument, **extra) -> dict:
    return {
        "id": str(grant.id),
        "client_id": grant.client_id,
        "client_name": grant.client_name,
        "workspace_id": str(grant.workspace_id),
        "scopes": sorted(grant.scopes),
        "connected_at": grant.created_at.isoformat() if grant.created_at else None,
        "last_used_at": grant.last_used_at.isoformat() if grant.last_used_at else None,
        "expires_at": grant.expires_at.isoformat(),
        **extra,
    }


class McpOAuthConnectedApps:
    def __init__(
        self,
        repo: PostgresMcpOAuthRepository,
        tokens: McpOAuthService,
        authorization,
        workspace_repo,
        audit_repo=None,
        clock: Callable[[], dt.datetime] = utcnow,
    ):
        self._repo = repo
        self._tokens = tokens
        self._authorization = authorization
        self._workspaces = workspace_repo
        self._audit = audit_repo
        self._clock = clock

    # -- a person's own ------------------------------------------------------------
    async def mine(self, user: User) -> List[dict]:
        grants = await self._repo.live_grants(user_id=str(user.id), now=self._clock())
        titles = {}
        for grant in grants:
            key = str(grant.workspace_id)
            if key not in titles:
                workspace = await self._workspaces.find_by_id(grant.workspace_id)
                titles[key] = workspace.title if workspace else None
        return [
            _grant_view(g, workspace_title=titles[str(g.workspace_id)]) for g in grants
        ]

    async def revoke_mine(self, user: User, grant_id: str) -> None:
        grant = await self._live(grant_id)
        if grant.user_id != str(user.id):
            raise _not_found()
        await self._revoke(grant, REVOKED_BY_USER, user)

    # -- a workspace's -------------------------------------------------------------
    async def of_workspace(self, user: User, workspace_id) -> List[dict]:
        await self._authorization.authorize(
            user, Permission.SECURITY_MANAGE, workspace_id
        )
        grants = await self._repo.live_grants(
            workspace_id=str(workspace_id), now=self._clock()
        )
        return [_grant_view(g, user_id=g.user_id) for g in grants]

    async def revoke_in_workspace(
        self, user: User, workspace_id, grant_id: str
    ) -> None:
        await self._authorization.authorize(
            user, Permission.SECURITY_MANAGE, workspace_id
        )
        grant = await self._live(grant_id)
        if str(grant.workspace_id) != str(workspace_id):
            raise _not_found()
        await self._revoke(grant, REVOKED_BY_ADMIN, user)

    async def _live(self, grant_id: str) -> OAuthGrantDocument:
        grant = await self._repo.get_grant(str(grant_id))
        if not grant_is_live(grant, self._clock()):
            raise _not_found()
        return grant

    async def _revoke(self, grant: OAuthGrantDocument, reason: str, user) -> None:
        # audited once: parallel calls after a demotion, or a double-clicked
        # revoke, find the grant already revoked
        if not await self._tokens.revoke_grant(grant, reason):
            return
        await audit.record(
            self._audit,
            OAUTH_APP_REVOKED,
            grant.workspace_id,
            user,
            grant_id=str(grant.id),
            client_id=grant.client_id,
            reason=reason,
            target_user_id=grant.user_id,
        )

    # -- the workspace rule --------------------------------------------------------
    async def rule(self, user: User, workspace_id) -> dict:
        await self._authorization.authorize(
            user, Permission.SECURITY_MANAGE, workspace_id
        )
        workspace = await self._workspaces.get_or_404(workspace_id)
        return {"ai_apps": ai_apps_rule(workspace)}

    async def set_rule(self, user: User, workspace_id, value: str) -> dict:
        await self._authorization.authorize(
            user, Permission.SECURITY_MANAGE, workspace_id
        )
        if value not in AI_APPS_CHOICES:
            raise HTTPException(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                content={
                    "code": "invalid_ai_apps",
                    "message": "Choose admins, members or off.",
                },
            )
        workspace = await self._workspaces.get_or_404(workspace_id)
        previous = ai_apps_rule(workspace)
        if value == previous:
            return {"ai_apps": value}
        # before the rule is stored: a failure refuses the change
        await self.enforce(workspace, value)
        await audit.record_or_refuse(
            self._audit,
            AI_APPS_POLICY_CHANGED,
            workspace.id,
            user,
            ai_apps=value,
            previous_ai_apps=previous,
        )
        await self._workspaces.set_fields(
            workspace, {"ai_apps": value, "updated_at": self._clock()}
        )
        # and after: a consent in flight meanwhile (it checks again as well)
        await self.enforce(workspace, value)
        return {"ai_apps": value}

    async def admit(self, key) -> bool:
        """Whether the workspace's ``ai_apps`` rule still allows the connection
        behind an OAuth access token (``OAuthGrantKey``), checked on every MCP
        call. A connection the rule no longer allows is revoked here: ``off``
        ends all of them, ``admins`` those of a person who is no longer an
        admin. That covers every way a person stops being one (the members
        page, SCIM, the SSO default role, a custom role edited), which the
        sweeps in ``enforce`` only see when the rule itself changes."""
        workspace = await self._workspaces.find_by_id(key.workspace_id)
        if workspace is None:
            # a missing workspace has no rights to give: the per-call check refuses
            return True
        rule = ai_apps_rule(workspace)
        if rule == AI_APPS_OFF:
            reason = REVOKED_APPS_OFF
        elif rule == AI_APPS_ADMINS and not await self._authorization.has_permission(
            User(id=key.created_by, sub=f"oauth-grant:{key.grant_id}"),
            Permission.SECURITY_MANAGE,
            workspace.id,
            for_job=True,
        ):
            reason = REVOKED_APPS_RESTRICTED
        else:
            return True
        grant = await self._repo.get_grant(str(key.grant_id))
        if grant is not None:
            # imported here: api_key_lifecycle imports services that import this one
            from backend.app.services.api_key_lifecycle import SystemActor

            await self._revoke(grant, reason, SystemActor("system"))
        return False

    async def enforce(self, workspace, value: str) -> List[str]:
        """Revoke the connections ``value`` does not allow. Returns their ids."""
        if value == AI_APPS_OFF:
            return await self._tokens.revoke_workspaces(
                [workspace.id], REVOKED_APPS_OFF
            )
        if value != AI_APPS_ADMINS:
            return []
        revoked = []
        for grant in await self._repo.live_grants(
            workspace_id=str(workspace.id), now=self._clock()
        ):
            # the person's role, whatever their current session: an admin keeps
            # their connection (for_job skips the session-only checks)
            if not await self._authorization.has_permission(
                User(id=grant.user_id, sub=f"oauth-grant:{grant.id}"),
                Permission.SECURITY_MANAGE,
                workspace.id,
                for_job=True,
            ):
                await self._tokens.revoke_grant(grant, REVOKED_APPS_RESTRICTED)
                revoked.append(str(grant.id))
        return revoked

"""What happens to a person's API keys when they leave: removed from a
workspace, their account deleted, deprovisioned by the directory.

A key acts as the person who created it (``created_by``). Their membership
going away makes the key refuse (403), but nothing made it stay dead: invited
again, or provisioned again by the directory, the same person got every old key
back under whatever role they now hold. So the keys are **revoked** when the
person leaves, in every path that ends or suspends a membership. The rows
stay (revoked, not deleted), so the audit and "last used" remain.

Each revoked key gets an ``api_key_revoked`` entry in the workspace's audit log
**before** the change (key id, reason, the person: ids and enum values only,
never a key's name, prefix or token).

* A member removal writes the entries here and revokes inside its own
  transaction (:mod:`backend.app.repositories.postgres.member_removal`), and is
  refused (503 ``audit_unavailable``) when an entry cannot be stored.
* A deleted workspace's keys are all revoked, those of its other members
  included (no entry: the workspace and its log go).
* Every revocation also deletes the key's rows for a list of forms
  (``form_access_grants``, ``subject_type='key'``), in the same transaction.
* Account deletion and directory deprovisioning revoke whatever the audit says:
  the entry is best effort (logged by id when it cannot be stored). Holding a
  deprovisioning or an erasure back because the log is down would leave the
  person's access in place, the worse direction.

The person's OAuth connections of the MCP server (``services/mcp_oauth``) go
the same way, in every path: they act as the person too. A connection is
already refused on its next call once the membership is gone (its rights are
checked per call), so revoking it here is what keeps "Connected apps" honest
and an invited-again person from getting it back. It never holds the removal
back: a failure is logged and the per-call check still refuses the token.
"""

from __future__ import annotations

from typing import Iterable, List, Set, Tuple

from loguru import logger

from backend.app.repositories.postgres.identity import (
    PostgresWorkspaceAPIKeyRepository,
)
from backend.app.schemas.workspace_audit_event import (
    API_KEY_REVOKED,
    REVOKED_ACCOUNT_DELETED,
)
from backend.app.schemas.mcp_oauth import (
    REVOKED_ACCOUNT_DELETED as GRANT_ACCOUNT_DELETED,
    REVOKED_MEMBER_REMOVED as GRANT_MEMBER_REMOVED,
    REVOKED_WORKSPACE_DELETED as GRANT_WORKSPACE_DELETED,
)
from backend.app.services.form_access import audit

__all__ = ["ApiKeyLifecycle", "SystemActor"]


class SystemActor:
    """The actor of an entry nobody asked for in a session: the directory
    sync, or the account that is being deleted."""

    sid = None

    def __init__(self, actor_id):
        self.id = str(actor_id)


class ApiKeyLifecycle:
    def __init__(
        self,
        api_key_repo: PostgresWorkspaceAPIKeyRepository,
        audit_repo,
        oauth_service=None,
    ):
        self._keys = api_key_repo
        self._audit = audit_repo
        # services/mcp_oauth (None in tests that build this by hand)
        self._oauth = oauth_service

    async def _revoke_grants(self, what: str, call) -> int:
        """Revoke OAuth connections; never raises (see the module notes)."""
        if self._oauth is None:
            return 0
        try:
            return len(await call(self._oauth))
        except Exception:  # noqa: BLE001
            logger.exception("mcp-oauth: revoking the grants of {} failed", what)
            return 0

    async def revoke_member_grants(self, workspace_id, user_id) -> int:
        """After a member removal: their OAuth connections in this workspace."""
        return await self._revoke_grants(
            f"member {user_id} of {workspace_id}",
            lambda oauth: oauth.revoke_member(
                workspace_id, user_id, GRANT_MEMBER_REMOVED
            ),
        )

    async def _record(self, key_id, workspace_id, actor, user_id, reason, refuse):
        write = audit.record_or_refuse if refuse else audit.record
        await write(
            self._audit,
            API_KEY_REVOKED,
            workspace_id,
            actor,
            key_id=str(key_id),
            target_user_id=str(user_id),
            reason=reason,
        )

    # -- a member removal -----------------------------------------------------
    async def record_member_keys(
        self, workspace_id, user_id, actor, reason: str
    ) -> Set[str]:
        """Before the removal: one entry per live key the person created here;
        refuses the removal when one cannot be stored. Returns their ids."""
        recorded: Set[str] = set()
        for key_id, _ws in await self._keys.live_created_by(user_id, workspace_id):
            await self._record(key_id, workspace_id, actor, user_id, reason, True)
            recorded.add(key_id)
        return recorded

    async def record_late_keys(
        self,
        workspace_id,
        user_id,
        actor,
        reason: str,
        revoked: Iterable[str],
        recorded: Set[str],
    ) -> None:
        """A key the person made between the look and the removal was revoked
        too: its entry is written after the fact (the removal is done)."""
        for key_id in sorted(set(revoked) - recorded):
            await self._record(key_id, workspace_id, actor, user_id, reason, False)

    # -- a directory deprovisioning -------------------------------------------
    async def revoke_member_keys(
        self, workspace_id, user_id, actor, reason: str
    ) -> int:
        """Revoke the live keys the person created in this workspace, an entry
        each first. Returns how many were revoked."""
        for key_id, _ws in await self._keys.live_created_by(user_id, workspace_id):
            await self._record(key_id, workspace_id, actor, user_id, reason, False)
        revoked = len(await self._keys.revoke_created_by(user_id, workspace_id))
        await self.revoke_member_grants(workspace_id, user_id)
        return revoked

    # -- an account deletion ---------------------------------------------------
    async def revoke_account_keys(
        self, user_id, going_workspaces: Iterable = ()
    ) -> int:
        """Revoke the live keys the person created in every workspace, an entry
        first in each workspace that stays. A workspace that is being deleted
        with the account gets no entry (nothing would read it). Returns how
        many were revoked."""
        going = {str(w) for w in going_workspaces}
        actor = SystemActor(user_id)
        live: List[Tuple[str, str]] = await self._keys.live_created_by(user_id)
        for key_id, workspace_id in live:
            if workspace_id not in going:
                await self._record(
                    key_id,
                    workspace_id,
                    actor,
                    user_id,
                    REVOKED_ACCOUNT_DELETED,
                    False,
                )
        revoked = len(await self._keys.revoke_created_by(user_id))
        await self._revoke_grants(
            f"account {user_id}", lambda oauth: oauth.revoke_account(user_id)
        )
        return revoked

    # -- a workspace deletion ---------------------------------------------------
    async def revoke_workspace_keys(self, workspace_ids: Iterable) -> int:
        """Revoke every live key of these workspaces, whoever made it (the
        workspaces are being deleted). No entry: nothing would read the log of
        a workspace that is gone. Returns how many were revoked."""
        workspace_ids = list(workspace_ids)
        revoked = await self._keys.revoke_in_workspaces(workspace_ids)
        await self._revoke_grants(
            f"workspaces {workspace_ids}",
            lambda oauth: oauth.revoke_workspaces(
                workspace_ids, GRANT_WORKSPACE_DELETED
            ),
        )
        return revoked

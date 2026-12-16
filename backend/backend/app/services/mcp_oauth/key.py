"""What an OAuth access token acts as: an in-memory workspace API key.

The rights model of tokens is the API keys' (``services/api_access.py``), so a
token is handed to it as a key that is never stored: its creator is the person
who granted it, its workspace the grant's, its scopes the granted ones (without
``offline_access``), and it has neither a role nor a list of forms. Every check
of ``require_key_scope`` and the form-level decisions then runs unchanged, on
every call: the person must still hold the permissions behind the scope in that
workspace, right now. The ``id`` is the grant's, so rate limits count per
connection; ``acting_user`` marks the caller ``auth_method="oauth"``.
"""

from backend.app.schemas.mcp_oauth import OAuthGrantDocument
from backend.app.schemas.workspace_api_key import WorkspaceAPIKeyDocument

OFFLINE_ACCESS = "offline_access"


class OAuthGrantKey(WorkspaceAPIKeyDocument):
    """An OAuth grant seen as a workspace API key. Never stored: the token
    path builds one per request from the live grant."""

    grant_id: str
    client_id: str


def grant_key(grant: OAuthGrantDocument) -> OAuthGrantKey:
    return OAuthGrantKey(
        id=grant.id,
        workspace_id=grant.workspace_id,
        name=grant.client_name,
        key_hash="",
        prefix="",
        scopes=sorted(s for s in grant.scopes if s != OFFLINE_ACCESS),
        created_by=str(grant.user_id),
        responses_read_acknowledged_by=(
            str(grant.user_id) if grant.responses_read_acknowledged_at else None
        ),
        responses_read_acknowledged_at=grant.responses_read_acknowledged_at,
        last_used_at=grant.last_used_at,
        role=None,
        form_scope="all",
        grant_id=str(grant.id),
        client_id=grant.client_id,
    )


def is_oauth_key(key) -> bool:
    return isinstance(key, OAuthGrantKey)

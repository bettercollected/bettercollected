"""The sign-in methods of a caller that is a machine credential, not a person's
session: a workspace API key (``api_access.acting_user``) and an OAuth access
token of the MCP server (``services/mcp_oauth``).

Every rule that treats a machine credential apart (the workspaces' SSO and
second-factor requirements, which do not cover them; the actions only a
signed-in person may take) asks :func:`is_machine`, so a new kind of credential
is one change here and not a missed equality check somewhere.
"""

from typing import Any, Optional

API_KEY_METHOD = "api_key"
OAUTH_METHOD = "oauth"
MACHINE_METHODS = frozenset({API_KEY_METHOD, OAUTH_METHOD})


def is_machine_method(method: Optional[str]) -> bool:
    return method in MACHINE_METHODS


def is_machine(user: Any) -> bool:
    """Whether ``user`` is the acting user of an API key or an OAuth token."""
    return is_machine_method(getattr(user, "auth_method", None))

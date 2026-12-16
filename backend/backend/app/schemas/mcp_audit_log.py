import datetime as dt
from typing import Optional

from common.records import Record, RecordId
from pydantic import Field


class MCPAuditLogDocument(Record):
    """Every MCP tool call, auditable (plan §2.5): which key did what, when,
    and whether it succeeded. Pairs with the trust story — external AI access
    is visible, not implied."""

    workspace_id: RecordId
    key_id: str
    tool: str
    ok: bool
    detail: Optional[str] = None
    at: dt.datetime

    class Settings:
        name = "mcp_audit_logs"
        bson_encoders = {
            dt.datetime: lambda o: dt.datetime.isoformat(o),
        }


class MCPOAuthAuditLogDocument(MCPAuditLogDocument):
    """An MCP tool call made with an OAuth access token (services/mcp_oauth):
    stored in the same table, with the connection's ``grant_id`` and no
    ``key_id``. A subclass, so that API-key entries keep their stored shape
    byte for byte (no ``grant_id: null`` added to them)."""

    key_id: Optional[str] = Field(default=None, exclude=True)
    grant_id: str

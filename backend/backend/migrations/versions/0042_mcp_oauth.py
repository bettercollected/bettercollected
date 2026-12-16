"""OAuth sign-in for the MCP server: clients, requests, grants, codes, tokens

Revision ID: 0042
Revises: 0041
Create Date: 2026-12-16

Expand only (behind ``MCP_OAUTH_ENABLED``, off by default: nothing reads or
writes these tables while it is off, and a release before this one ignores
them). Five new tables (``backend/app/schemas/mcp_oauth.py``,
docs/mcp-oauth-design.md):

* ``oauth_clients``: DCR registrations and cached CIMD metadata documents;
* ``oauth_requests``: authorization requests waiting on the consent page;
* ``oauth_grants``: one person's consent for one client in one workspace;
* ``oauth_codes`` and ``oauth_tokens``: only the SHA-256 of a code or token is
  stored, never its value.

Tables of their own with no foreign keys, like every table of this schema. New
tables, not imported from Mongo (``common/common/db/migrate/import_guard.py``).
Written by hand in the shape autogenerate produces for a BaseRow table.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0042"
down_revision: Union[str, None] = "0041"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "app"

# table -> (text spine columns, timestamp spine columns, unique columns, indexes)
TABLES = {
    "oauth_clients": (("client_id",), (), ("client_id",), ()),
    "oauth_requests": ((), ("expires_at",), (), (("expires_at",),)),
    "oauth_grants": (
        ("user_id", "workspace_id", "client_id"),
        ("expires_at", "revoked_at"),
        (),
        (("user_id", "workspace_id"), ("workspace_id",), ("expires_at",)),
    ),
    "oauth_codes": (
        ("code_hash", "grant_id"),
        ("expires_at",),
        ("code_hash",),
        (("grant_id",), ("expires_at",)),
    ),
    "oauth_tokens": (
        ("token_hash", "grant_id", "kind"),
        ("expires_at",),
        ("token_hash",),
        (("grant_id",), ("expires_at",)),
    ),
}


def _spine(name: str, function: str, sqltype) -> sa.Column:
    return sa.Column(
        name,
        sqltype,
        sa.Computed(f"{SCHEMA}.{function}(doc -> '{name}')", persisted=True),
        nullable=True,
    )


def _create(table: str, texts, stamps, uniques) -> None:
    op.create_table(
        table,
        *[_spine(n, "bc_text", sa.Text()) for n in texts],
        *[_spine(n, "bc_ts", postgresql.TIMESTAMP(timezone=True)) for n in stamps],
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("created_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("updated_at", postgresql.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("doc", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "_bc_source", sa.Text(), server_default=sa.text("'app'"), nullable=False
        ),
        sa.Column("_bc_checksum", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "id = (doc -> '_id' ->> '$oid')",
            name=op.f(f"ck_{table}_id_matches_doc"),
        ),
        sa.CheckConstraint(
            "id ~ '^[0-9a-f]{24}$'",
            name=op.f(f"ck_{table}_id_is_object_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{table}")),
        *[sa.UniqueConstraint(c, name=op.f(f"uq_{table}_{c}")) for c in uniques],
        schema=SCHEMA,
    )


def upgrade() -> None:
    for table, (texts, stamps, uniques, indexes) in TABLES.items():
        _create(table, texts, stamps, uniques)
        for columns in indexes:
            op.create_index(
                op.f(f"ix_app_{table}_{columns[0]}"),
                table,
                list(columns),
                unique=False,
                schema=SCHEMA,
            )
    # one unrevoked grant per person, workspace and client (two consents at
    # once cannot make two)
    op.create_index(
        "uq_oauth_grants_live",
        "oauth_grants",
        ["user_id", "workspace_id", "client_id"],
        unique=True,
        schema=SCHEMA,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("uq_oauth_grants_live", table_name="oauth_grants", schema=SCHEMA)
    for table, (_texts, _stamps, _uniques, indexes) in reversed(TABLES.items()):
        for columns in indexes:
            op.drop_index(
                op.f(f"ix_app_{table}_{columns[0]}"), table_name=table, schema=SCHEMA
            )
        op.drop_table(table, schema=SCHEMA)

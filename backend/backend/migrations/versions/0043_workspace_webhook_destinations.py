"""workspace webhook destinations

Revision ID: 0043
Revises: 0042
Create Date: 2026-12-30

One new table (``backend/app/services/webhooks/destinations.py``): the addresses
a workspace keeps for its forms' webhooks, each with one signing secret. The
unique index keeps a name once per workspace (``name_key`` is the folded name,
kept in the document). And a generated spine column ``destination_id`` on
``form_webhooks``, with an index, to find the webhooks that use one.

Expand-only: the previous release runs on this schema and sends nothing for a
webhook that uses a destination, whose row has no address, host or secret. A
delivery the new release queued is cancelled there (``destination_changed``),
one it queued itself fails (``secret_unreadable``); neither is sent later.
**Do not change such a webhook while the previous release runs**: its save
drops ``destination_id`` and ``previous_secrets``, and the destination has to
be chosen again. **A STORED generated column rewrites the table**, taking an exclusive lock on
``form_webhooks`` while it does: it holds at most 5 rows per form, so it is
quick, but it is not free. Written by hand in the shape autogenerate produces
for a BaseRow table.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0043"
down_revision: Union[str, None] = "0042"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

SCHEMA = "app"
TABLE = "workspace_webhook_destinations"


def _spine(name: str) -> sa.Column:
    return sa.Column(
        name,
        sa.Text(),
        sa.Computed(f"{SCHEMA}.bc_text(doc -> '{name}')", persisted=True),
        nullable=True,
    )


def upgrade() -> None:
    op.create_table(
        TABLE,
        _spine("workspace_id"),
        _spine("name_key"),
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
            name=op.f(f"ck_{TABLE}_id_matches_doc"),
        ),
        sa.CheckConstraint(
            "id ~ '^[0-9a-f]{24}$'",
            name=op.f(f"ck_{TABLE}_id_is_object_id"),
        ),
        sa.PrimaryKeyConstraint("id", name=op.f(f"pk_{TABLE}")),
        schema=SCHEMA,
    )
    op.create_index(
        "uq_workspace_webhook_destinations_name",
        TABLE,
        ["workspace_id", "name_key"],
        unique=True,
        schema=SCHEMA,
    )
    op.add_column("form_webhooks", _spine("destination_id"), schema=SCHEMA)
    op.create_index(
        op.f("ix_app_form_webhooks_destination_id"),
        "form_webhooks",
        ["destination_id"],
        unique=False,
        schema=SCHEMA,
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_app_form_webhooks_destination_id"),
        table_name="form_webhooks",
        schema=SCHEMA,
    )
    op.drop_column("form_webhooks", "destination_id", schema=SCHEMA)
    op.drop_index(
        "uq_workspace_webhook_destinations_name", table_name=TABLE, schema=SCHEMA
    )
    op.drop_table(TABLE, schema=SCHEMA)

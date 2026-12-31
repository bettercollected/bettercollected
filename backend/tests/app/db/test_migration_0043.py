"""Revision 0043 (workspace webhook destinations): the table, a name once per
workspace, the ``destination_id`` of a form's webhook filled from ``doc`` (also
for rows written before it), and a downgrade that removes exactly them.
Throw-away database, as ``test_migrations``."""

import asyncio

import pytest
from alembic import command
from alembic.script import ScriptDirectory

from tests.app.db.test_migrations import (  # noqa: F401 (scratch_url is a fixture)
    _config,
    _diff,
    _execute,
    _tables,
    scratch_url,
)

TABLE = "workspace_webhook_destinations"
D1 = "6af0000000000000000000d1"
D2 = "6af0000000000000000000d2"
D3 = "6af0000000000000000000d3"
OLD = "6af0000000000000000000e1"
NEW = "6af0000000000000000000e2"


def _run(url, statement):
    return asyncio.run(_execute(url, statement))


def _destination(oid, workspace="w1", name_key="erp"):
    return (
        f"INSERT INTO app.{TABLE} (id, doc, _bc_checksum) VALUES ('{oid}', "
        f"jsonb_build_object('_id', jsonb_build_object('$oid', '{oid}'), "
        f"'workspace_id', '{workspace}', 'name_key', '{name_key}'), 'x') RETURNING id"
    )


def _webhook(oid, extra=""):
    return (
        f"INSERT INTO app.form_webhooks (id, doc, _bc_checksum) VALUES ('{oid}', "
        f"jsonb_build_object('_id', jsonb_build_object('$oid', '{oid}'), "
        f"'workspace_id', 'w1', 'form_id', 'f1'{extra}), 'x') RETURNING id"
    )


def test_0043_is_on_the_one_chain():
    scripts = ScriptDirectory.from_config(_config("postgresql://unused"))
    assert scripts.get_revision("0043").down_revision == "0042"
    assert len(scripts.get_heads()) == 1


def test_upgrade_adds_the_table_and_the_column_and_downgrade_removes_only_them(
    scratch_url,
):
    config = _config(scratch_url)
    command.upgrade(config, "0042")
    before = asyncio.run(_tables(scratch_url))
    _run(scratch_url, _webhook(OLD))  # one stored by the previous release

    command.upgrade(config, "0043")
    assert set(asyncio.run(_tables(scratch_url))) - set(before) == {TABLE}
    assert asyncio.run(_diff(scratch_url)) == []  # exactly what the models declare

    # the webhook that was there uses no destination; a new one names its own
    _run(scratch_url, _webhook(NEW, f", 'destination_id', '{D1}'"))
    assert _run(
        scratch_url, "SELECT id, destination_id FROM app.form_webhooks ORDER BY id"
    ) == [(OLD, None), (NEW, D1)]

    # a name once per workspace; another workspace may use it too
    _run(scratch_url, _destination(D1))
    _run(scratch_url, _destination(D2, workspace="w2"))
    with pytest.raises(Exception, match="uq_workspace_webhook_destinations_name"):
        _run(scratch_url, _destination(D3))

    command.downgrade(config, "0042")
    assert asyncio.run(_tables(scratch_url)) == before
    assert _run(scratch_url, "SELECT count(*) FROM app.form_webhooks") == [(2,)]

    command.upgrade(config, "head")
    assert asyncio.run(_diff(scratch_url)) == []

"""Revision 0042 (OAuth sign-in for the MCP server): the five tables, the spine
columns filled from ``doc``, the uniqueness of a code's and a token's hash, and
a downgrade that removes exactly them. Throw-away database, as
``test_migrations``."""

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

TABLES = [
    "oauth_clients",
    "oauth_codes",
    "oauth_grants",
    "oauth_requests",
    "oauth_tokens",
]
T1 = "6af0000000000000000000b1"
T2 = "6af0000000000000000000b2"


def _run(url, statement):
    return asyncio.run(_execute(url, statement))


def _token(oid, token_hash="h1"):
    return (
        f"INSERT INTO app.oauth_tokens (id, doc, _bc_checksum) VALUES ('{oid}', "
        f"jsonb_build_object('_id', jsonb_build_object('$oid', '{oid}'), "
        f"'token_hash', '{token_hash}', 'grant_id', 'g1', 'kind', 'access', "
        f"'expires_at', jsonb_build_object('$date', '2026-12-16T10:00:00Z')), 'x') "
        "RETURNING id"
    )


def test_0042_is_on_the_one_chain():
    scripts = ScriptDirectory.from_config(_config("postgresql://unused"))
    assert scripts.get_revision("0042").down_revision == "0041"
    assert len(scripts.get_heads()) == 1


def test_upgrade_adds_the_tables_and_downgrade_removes_only_them(scratch_url):
    config = _config(scratch_url)
    command.upgrade(config, "0041")
    before = asyncio.run(_tables(scratch_url))

    command.upgrade(config, "0042")
    assert sorted(set(asyncio.run(_tables(scratch_url))) - set(before)) == TABLES
    # exactly what the models declare, but for what 0043 adds (the webhook destinations)
    assert [
        d
        for d in asyncio.run(_diff(scratch_url))
        if "webhook_destinations" not in repr(d) and "destination_id" not in repr(d)
    ] == []

    # the spine columns are read from the document
    _run(scratch_url, _token(T1))
    assert _run(
        scratch_url,
        "SELECT token_hash, grant_id, kind, expires_at IS NOT NULL FROM app.oauth_tokens",
    ) == [("h1", "g1", "access", True)]
    # one row per token hash
    with pytest.raises(Exception, match="uq_oauth_tokens_token_hash"):
        _run(scratch_url, _token(T2))

    command.downgrade(config, "0041")
    assert asyncio.run(_tables(scratch_url)) == before

    command.upgrade(config, "head")
    assert asyncio.run(_diff(scratch_url)) == []

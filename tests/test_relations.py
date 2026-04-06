"""Tests for relation alias resolution."""

from __future__ import annotations

import pytest

from gary import db, relations


@pytest.fixture()
async def conn(tmp_gary_dir, mock_keychain):
    """Create and initialize a temporary database connection."""
    connection = await db.get_connection()
    await db.init_db(connection)
    yield connection
    await connection.close()


async def test_resolve_known_alias(conn):
    """resolve_relation should map 'purchased_with' to 'paid_with'."""
    result = await relations.resolve_relation(conn, "purchased_with")
    assert result == "paid_with"


async def test_resolve_canonical_is_identity(conn):
    """resolve_relation should return 'paid_with' unchanged."""
    result = await relations.resolve_relation(conn, "paid_with")
    assert result == "paid_with"


async def test_resolve_unknown_returns_as_is(conn):
    """resolve_relation should return unknown aliases unchanged."""
    result = await relations.resolve_relation(conn, "some_new_thing")
    assert result == "some_new_thing"


async def test_get_canonical_relations(conn):
    """get_canonical_relations should return the 7 canonical names."""
    canonical_relations = await relations.get_canonical_relations(conn)
    expected = sorted([
        "attended",
        "paid_with",
        "purchased_at",
        "purchased_for",
        "maintained",
        "belongs_to",
        "related_to",
    ])
    assert canonical_relations == expected
    assert len(canonical_relations) == 7

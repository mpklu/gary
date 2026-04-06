"""Tests for the undo stack."""

from __future__ import annotations

import pytest

from gary import db
from gary.undo import MAX_UNDO, pop_undo, push_undo, undo_stack_size


@pytest.fixture()
async def conn(tmp_gary_dir):
    """Create and initialize a temp database connection."""
    connection = await db.get_connection()
    await db.init_db(connection)
    yield connection
    await connection.close()


async def test_push_and_pop(conn):
    """Should push an undo action and pop it back."""
    await push_undo(conn, "delete_entry", "INSERT INTO entries (type, title) VALUES ('note', 'Restored')")
    assert await undo_stack_size(conn) == 1

    action = await pop_undo(conn)
    assert action is not None
    assert action["action_type"] == "delete_entry"
    assert await undo_stack_size(conn) == 0


async def test_pop_empty_returns_none(conn):
    """Pop on empty stack should return None."""
    assert await pop_undo(conn) is None


async def test_stack_capped_at_max_undo(conn):
    """Pushing beyond MAX_UNDO should keep only the newest MAX_UNDO entries."""
    for i in range(25):
        await push_undo(conn, f"action_{i}", f"SELECT {i}")

    size = await undo_stack_size(conn)
    assert size == MAX_UNDO

    # The most recent action should be action_24
    action = await pop_undo(conn)
    assert action is not None
    assert action["action_type"] == "action_24"

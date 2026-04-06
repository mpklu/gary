"""Tests for the database layer."""

from __future__ import annotations

import json

import pytest

from gary import db


@pytest.fixture()
async def conn(tmp_gary_dir):
    """Create and initialize an in-memory-like temp database connection."""
    connection = await db.get_connection()
    await db.init_db(connection)
    yield connection
    await connection.close()


async def test_init_creates_all_tables(conn):
    """init_db should create all expected tables."""
    rows = await db.execute(
        conn,
        "SELECT name FROM sqlite_master WHERE type='table' "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name",
    )
    table_names = sorted(row["name"] for row in rows)
    expected = sorted([
        "entries",
        "schedules",
        "tags",
        "tag_corrections",
        "rules",
        "undo_stack",
        "config",
        "relation_aliases",
        "privacy_audit",
    ])
    assert table_names == expected


async def test_config_set_get_roundtrip(conn):
    """set_config / get_config should round-trip a value."""
    await db.set_config(conn, "theme", "dark")
    value = await db.get_config(conn, "theme")
    assert value == "dark"


async def test_config_upsert(conn):
    """set_config should update an existing key."""
    await db.set_config(conn, "theme", "dark")
    await db.set_config(conn, "theme", "light")
    value = await db.get_config(conn, "theme")
    assert value == "light"


async def test_config_default_value(conn):
    """get_config should return the default when key is missing."""
    value = await db.get_config(conn, "nonexistent", default="fallback")
    assert value == "fallback"


async def test_config_default_none(conn):
    """get_config should return None when key is missing and no default."""
    value = await db.get_config(conn, "nonexistent")
    assert value is None


async def test_insert_and_query_entry(conn):
    """Should be able to insert an entry and read it back."""
    tags = json.dumps(["work", "important"])
    row_id = await db.execute_insert(
        conn,
        "INSERT INTO entries (type, title, body, tags) VALUES (?, ?, ?, ?)",
        ("note", "Test Note", "Hello world", tags),
    )
    assert row_id == 1

    rows = await db.execute(conn, "SELECT * FROM entries WHERE id = ?", (row_id,))
    assert len(rows) == 1

    entry = rows[0]
    assert entry["type"] == "note"
    assert entry["title"] == "Test Note"
    assert entry["body"] == "Hello world"
    assert json.loads(entry["tags"]) == ["work", "important"]
    assert entry["sensitivity"] == 2
    assert entry["created_at"] is not None


async def test_execute_write_returns_rowcount(conn):
    """execute_write should return the number of affected rows."""
    await db.execute_insert(
        conn,
        "INSERT INTO entries (type, title) VALUES (?, ?)",
        ("note", "To Delete"),
    )
    count = await db.execute_write(
        conn,
        "DELETE FROM entries WHERE type = ?",
        ("note",),
    )
    assert count == 1


async def test_foreign_key_cascade(conn):
    """Deleting an entry should cascade-delete its schedules."""
    entry_id = await db.execute_insert(
        conn,
        "INSERT INTO entries (type, title) VALUES (?, ?)",
        ("reminder", "Meeting"),
    )
    await db.execute_insert(
        conn,
        "INSERT INTO schedules (entry_id, type, next_fire) VALUES (?, ?, ?)",
        (entry_id, "one-shot", "2026-04-04T10:00:00Z"),
    )

    # Verify schedule exists
    schedules = await db.execute(
        conn, "SELECT * FROM schedules WHERE entry_id = ?", (entry_id,)
    )
    assert len(schedules) == 1

    # Delete the entry
    await db.execute_write(conn, "DELETE FROM entries WHERE id = ?", (entry_id,))

    # Schedule should be cascade-deleted
    schedules = await db.execute(
        conn, "SELECT * FROM schedules WHERE entry_id = ?", (entry_id,)
    )
    assert len(schedules) == 0

"""DB-backed undo stack with a configurable cap."""

from __future__ import annotations

import json
import re

import aiosqlite

from gary import db

MAX_UNDO = 20


async def push_undo(
    conn: aiosqlite.Connection,
    action_type: str,
    inverse_sql: str,
    entry_snapshot: dict | None = None,
) -> None:
    """Push an undo action onto the stack and prune beyond MAX_UNDO."""
    snapshot_json = json.dumps(entry_snapshot) if entry_snapshot is not None else None
    await db.execute_insert(
        conn,
        "INSERT INTO undo_stack (action_type, inverse_sql, entry_snapshot) "
        "VALUES (?, ?, ?)",
        (action_type, inverse_sql, snapshot_json),
    )
    # Remove oldest entries beyond MAX_UNDO
    await db.execute_write(
        conn,
        "DELETE FROM undo_stack WHERE id NOT IN "
        "(SELECT id FROM undo_stack ORDER BY id DESC LIMIT ?)",
        (MAX_UNDO,),
    )


async def pop_undo(conn: aiosqlite.Connection) -> dict | None:
    """Pop the most recent undo action, execute its inverse SQL, and return it."""
    rows = await db.execute(
        conn,
        "SELECT * FROM undo_stack ORDER BY id DESC LIMIT 1",
    )
    if not rows:
        return None

    row = dict(rows[0])
    await db.execute_write(
        conn,
        "DELETE FROM undo_stack WHERE id = ?",
        (row["id"],),
    )

    if row.get("inverse_sql"):
        # If there's a snapshot, use it as named params for the inverse SQL
        snapshot = json.loads(row["entry_snapshot"]) if row.get("entry_snapshot") else None
        if snapshot and re.search(r":\w+", row["inverse_sql"]):
            await conn.execute(row["inverse_sql"], snapshot)
        else:
            await conn.execute(row["inverse_sql"])
        await conn.commit()

    return row


async def undo_stack_size(conn: aiosqlite.Connection) -> int:
    """Return the number of entries in the undo stack."""
    rows = await db.execute(conn, "SELECT COUNT(*) AS cnt FROM undo_stack")
    return rows[0]["cnt"]


async def prune_old_entries(conn: aiosqlite.Connection) -> int:
    """Delete undo entries older than 24 hours. Return count deleted."""
    return await db.execute_write(
        conn,
        "DELETE FROM undo_stack WHERE created_at < strftime('%Y-%m-%dT%H:%M:%fZ', 'now', '-24 hours')",
    )

"""Relation alias resolution for Gary database."""

from __future__ import annotations

import aiosqlite

from gary import db


async def resolve_relation(conn: aiosqlite.Connection, alias: str) -> str:
    """Resolve a relation alias to its canonical form.

    Returns alias unchanged if no mapping exists.

    Args:
        conn: An open database connection.
        alias: The relation alias to resolve.

    Returns:
        The canonical relation name, or the alias if no mapping is found.
    """
    rows = await db.execute(
        conn,
        "SELECT canonical FROM relation_aliases WHERE alias = ?",
        (alias,),
    )
    if rows:
        return rows[0]["canonical"]
    return alias


async def get_canonical_relations(conn: aiosqlite.Connection) -> list[str]:
    """Return list of all canonical relation names.

    Args:
        conn: An open database connection.

    Returns:
        A sorted list of unique canonical relation names.
    """
    rows = await db.execute(
        conn,
        "SELECT DISTINCT canonical FROM relation_aliases ORDER BY canonical",
    )
    return [row["canonical"] for row in rows]


async def add_alias(conn: aiosqlite.Connection, alias: str, canonical: str) -> None:
    """Add a new alias mapping.

    Args:
        conn: An open database connection.
        alias: The alias to add.
        canonical: The canonical relation name it maps to.
    """
    await db.execute_insert(
        conn,
        "INSERT OR REPLACE INTO relation_aliases (alias, canonical) VALUES (?, ?)",
        (alias, canonical),
    )

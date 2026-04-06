"""Rules system for user-defined behavioral rules."""

from __future__ import annotations

import json

import aiosqlite

from gary import db


async def add_rule(
    conn: aiosqlite.Connection,
    text: str,
    rule_type: str,
    structured: dict | None = None,
    sensitivity: int = 2,
) -> int:
    """Insert a new rule and return its id."""
    structured_json = json.dumps(structured) if structured is not None else None
    return await db.execute_insert(
        conn,
        "INSERT INTO rules (text, type, structured, sensitivity) VALUES (?, ?, ?, ?)",
        (text, rule_type, structured_json, sensitivity),
    )


async def get_active_rules(conn: aiosqlite.Connection) -> list[dict]:
    """Return all active rules ordered by id."""
    rows = await db.execute(
        conn,
        "SELECT * FROM rules WHERE active = 1 ORDER BY id",
    )
    return [dict(row) for row in rows]


async def delete_rule(conn: aiosqlite.Connection, rule_id: int) -> bool:
    """Delete a rule by id. Return True if a row was affected."""
    count = await db.execute_write(
        conn,
        "DELETE FROM rules WHERE id = ?",
        (rule_id,),
    )
    return count > 0


def format_rules_for_prompt(rules: list[dict]) -> str:
    """Format rules as a prompt-friendly string."""
    if not rules:
        return ""
    lines = ["User rules to follow:"]
    for rule in rules:
        lines.append(f"- {rule['text']}")
    return "\n".join(lines)

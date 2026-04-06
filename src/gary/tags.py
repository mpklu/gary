"""Tag management — user-facing organizational vocabulary.

Tags are separate from entries.type:
- type = which skill processed it (drives extraction, scheduling, sensitivity)
- tags = user's mental model (drives listing, searching, browsing)

They serve different masters and must stay decoupled.
"""

from __future__ import annotations

import json

import aiosqlite

from gary import db


async def suggest_tags(conn: aiosqlite.Connection, text: str, llm) -> list[str]:
    """Ask the LLM to suggest tags for an entry.

    Uses known tags as context so the LLM reuses existing vocabulary
    rather than inventing synonyms.
    """
    known = await get_all_tags(conn)
    known_names = [t["name"] for t in known]

    prompt = (
        "Suggest 1-3 short tags for organizing the following text.\n"
        "Tags should describe WHAT this is about, not how to process it.\n"
        "Good tags: streaming, monthly, entertainment, car, health, billing\n"
        "Bad tags: subscription, note, task (those are processing types, not topics)\n"
    )
    if known_names:
        prompt += f"\nExisting tags to reuse if relevant: {', '.join(known_names)}\n"
    prompt += (
        "\nReturn ONLY a JSON array of lowercase tag strings. Example: [\"streaming\", \"monthly\"]\n\n"
        f"Text: {text}\n"
        "Tags:"
    )

    try:
        raw = (await llm.query(prompt, "")).strip()
        # Extract JSON array from response
        if "[" in raw:
            start = raw.index("[")
            end = raw.rindex("]") + 1
            tags = json.loads(raw[start:end])
            return [t.lower().strip() for t in tags if isinstance(t, str)]
    except (json.JSONDecodeError, ValueError, KeyError):
        pass
    return []


async def record_tags(
    conn: aiosqlite.Connection,
    entry_id: int,
    suggested: list[str],
    accepted: list[str],
) -> None:
    """Record which tags were suggested vs accepted, update usage counts."""
    # Record the correction for learning
    await db.execute_insert(
        conn,
        "INSERT INTO tag_corrections (entry_id, suggested, accepted) VALUES (?, ?, ?)",
        (entry_id, json.dumps(suggested), json.dumps(accepted)),
    )

    # Update tags table: increment usage, create new tags
    for tag_name in accepted:
        existing = await db.execute(
            conn, "SELECT id FROM tags WHERE name = ?", (tag_name,)
        )
        if existing:
            await db.execute_write(
                conn,
                "UPDATE tags SET usage_count = usage_count + 1 WHERE name = ?",
                (tag_name,),
            )
        else:
            suggested_by = "llm" if tag_name in suggested else "user"
            await db.execute_insert(
                conn,
                "INSERT INTO tags (name, usage_count, suggested_by) VALUES (?, 1, ?)",
                (tag_name, suggested_by),
            )

    # Update the entry's tags column
    await db.execute_write(
        conn,
        "UPDATE entries SET tags = ? WHERE id = ?",
        (json.dumps(accepted), entry_id),
    )


async def get_all_tags(conn: aiosqlite.Connection) -> list[dict]:
    """Get all known tags ordered by usage."""
    return await db.execute(
        conn, "SELECT name, usage_count, suggested_by FROM tags ORDER BY usage_count DESC"
    )


async def merge_tags(conn: aiosqlite.Connection, old_name: str, new_name: str) -> int:
    """Merge one tag into another across all entries. Returns entries updated."""
    # Find all entries with the old tag
    escaped = old_name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = await db.execute(
        conn,
        "SELECT id, tags FROM entries WHERE tags LIKE ? ESCAPE '\\'",
        (f'%"{escaped}"%',),
    )
    updated = 0
    for row in rows:
        tags = json.loads(row["tags"]) if row["tags"] else []
        if old_name in tags:
            tags = [new_name if t == old_name else t for t in tags]
            tags = list(dict.fromkeys(tags))  # deduplicate preserving order
            await db.execute_write(
                conn,
                "UPDATE entries SET tags = ? WHERE id = ?",
                (json.dumps(tags), row["id"]),
            )
            updated += 1

    # Transfer usage count — upsert in case target tag doesn't exist yet
    old_tag = await db.execute(conn, "SELECT usage_count FROM tags WHERE name = ?", (old_name,))
    if old_tag:
        old_count = old_tag[0]["usage_count"]
        await conn.execute(
            "INSERT INTO tags (name, usage_count, suggested_by) VALUES (?, ?, 'user') "
            "ON CONFLICT(name) DO UPDATE SET usage_count = usage_count + ?",
            (new_name, old_count, old_count),
        )
        await conn.commit()
    await db.execute_write(conn, "DELETE FROM tags WHERE name = ?", (old_name,))

    return updated


async def should_auto_accept(conn: aiosqlite.Connection) -> bool:
    """Check if tag suggestions have been accurate enough to auto-accept.

    Returns True if the user has accepted LLM suggestions without changes
    in >= 80% of the last 20 entries.
    """
    rows = await db.execute(
        conn,
        "SELECT suggested, accepted FROM tag_corrections ORDER BY id DESC LIMIT 20",
    )
    if len(rows) < 5:
        return False  # not enough data yet

    matches = sum(1 for r in rows if r["suggested"] == r["accepted"])
    return matches / len(rows) >= 0.8

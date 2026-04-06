"""Comprehensive tests for entries, tags, rules, queries, and related commands.

Tests the full daemon flow with mocked LLM — covers entry creation,
tag suggestion/acceptance, listing, filtering, searching, deletion,
undo, rules, and tag management.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from gary.daemon import GaryDaemon
from gary.db import execute, execute_insert
from gary.ipc import Request
from gary.tags import get_all_tags, record_tags, merge_tags, should_auto_accept


# ── Fixtures ──────────────────────────────────────────────────────────────


@pytest.fixture
async def daemon(tmp_gary_dir, mock_keychain):
    """Create a daemon with mocked LLM, started and ready."""
    sock_dir = tempfile.mkdtemp(prefix="gary")
    tmp_socket = str(Path(sock_dir) / "g.sock")

    with (
        patch("gary.daemon.GARY_DIR", tmp_gary_dir),
        patch("gary.daemon.SOCKET_PATH", tmp_socket),
    ):
        d = GaryDaemon()
        d.llm._post = AsyncMock()
        await d.start()
        try:
            yield d
        finally:
            # Stop IPC and close DB; skip scheduler stop to avoid
            # APScheduler's cancel-scope task mismatch with pytest-asyncio
            await d.ipc.stop()
            if d._conn is not None:
                await d._conn.close()
                d._conn = None
            import shutil
            shutil.rmtree(sock_dir, ignore_errors=True)


def mock_llm_responses(daemon, responses: list[dict]) -> None:
    """Set up a sequence of LLM responses."""
    call_count = 0

    async def _post(prompt: str) -> dict:
        nonlocal call_count
        idx = min(call_count, len(responses) - 1)
        call_count += 1
        return responses[idx]

    daemon.llm._post = AsyncMock(side_effect=_post)


async def add_entry(daemon, text: str, classify_as: str = "note",
                    confidence: float = 0.9, extract_data: dict | None = None,
                    tags: list[str] | None = None) -> dict:
    """Helper: add an entry via the daemon and accept suggested tags.

    LLM call sequence:
    - classify (1 call)
    - extract (1 call, only for skills that use LLM: subscription, prescription, task)
    - suggest_tags (1 call)
    - possibly: remember classification (1 call, only if via 'remember' command)
    """
    needs_extraction = classify_as in ("subscription", "prescription", "task")
    responses = [
        # classify
        {"response": json.dumps({"skill": classify_as, "confidence": confidence})},
    ]
    if needs_extraction:
        # extract
        responses.append({"response": json.dumps(extract_data or {"title": text[:50]})})
    # tag suggestion
    responses.append({"response": json.dumps(tags if tags is not None else [])})

    mock_llm_responses(daemon, responses)
    resp = await daemon.handle_request(Request(type="input", text=text))

    # If confirm status (tag suggestions), accept them
    if resp.status == "confirm" and resp.entries:
        entry = resp.entries[0]
        await daemon.handle_request(Request(
            type="confirm_response",
            text="",  # accept suggestions
            args={
                "entry_id": entry.get("id"),
                "suggested_tags": entry.get("suggested_tags", []),
            },
        ))

    # Return entry from DB
    rows = await execute(daemon._conn, "SELECT * FROM entries ORDER BY id DESC LIMIT 1")
    return dict(rows[0])


# ── Sample data ───────────────────────────────────────────────────────────

SAMPLE_ENTRIES = [
    {
        "text": "Netflix renews on the 15th, $15.99/month",
        "classify_as": "subscription",
        "extract_data": {"title": "Netflix", "amount": 15.99, "cycle": "monthly", "renewal_date": "15th"},
        "tags": ["streaming", "monthly"],
    },
    {
        "text": "Lisinopril 10mg, refill every 30 days from CVS",
        "classify_as": "prescription",
        "extract_data": {"title": "Lisinopril", "medication": "Lisinopril", "dosage": "10mg", "refill_cycle": "30 days", "pharmacy": "CVS"},
        "tags": ["health", "daily"],
    },
    {
        "text": "need to renew car registration by April 20",
        "classify_as": "task",
        "extract_data": {"title": "Renew car registration", "description": "renew car registration", "due_date": "April 20"},
        "tags": ["car", "deadline"],
    },
    {
        "text": "the wifi password at the cabin is trout2024",
        "classify_as": "note",
        "extract_data": {"title": "cabin wifi password"},
        "tags": ["cabin", "travel"],
    },
    {
        "text": "Spotify premium $9.99/month on Chase card ending 4321",
        "classify_as": "subscription",
        "extract_data": {"title": "Spotify", "amount": 9.99, "cycle": "monthly"},
        "tags": ["streaming", "monthly"],
    },
]


@pytest.fixture
async def populated_daemon(daemon):
    """Daemon pre-loaded with sample entries."""
    for s in SAMPLE_ENTRIES:
        await add_entry(daemon, **s)
    return daemon


# ── Entry Creation Tests ──────────────────────────────────────────────────


class TestEntryCreation:
    async def test_create_subscription_entry(self, daemon):
        entry = await add_entry(
            daemon,
            text="Netflix $15.99/month",
            classify_as="subscription",
            extract_data={"title": "Netflix", "amount": 15.99, "cycle": "monthly"},
            tags=["streaming"],
        )
        assert entry["type"] == "subscription"
        assert entry["title"] == "Netflix"
        structured = json.loads(entry["structured"])
        assert structured["amount"] == 15.99

    async def test_create_prescription_entry(self, daemon):
        entry = await add_entry(
            daemon,
            text="Lisinopril 10mg daily",
            classify_as="prescription",
            extract_data={"title": "Lisinopril", "dosage": "10mg"},
            tags=["health"],
        )
        assert entry["type"] == "prescription"
        assert entry["sensitivity"] == 4  # health

    async def test_create_task_entry(self, daemon):
        entry = await add_entry(
            daemon,
            text="need to buy groceries",
            classify_as="task",
            extract_data={"title": "Buy groceries", "description": "buy groceries"},
            tags=["errands"],
        )
        assert entry["type"] == "task"

    async def test_create_note_entry(self, daemon):
        entry = await add_entry(
            daemon,
            text="the garage code is 4829",
            classify_as="note",
            extract_data={"title": "garage code"},
            tags=["home"],
        )
        assert entry["type"] == "note"
        assert "4829" in entry["body"]

    async def test_entry_preserves_original_body(self, daemon):
        original = "Netflix renews on the 15th for $15.99 a month, cancel anytime"
        entry = await add_entry(daemon, text=original, tags=[])
        assert entry["body"] == original

    async def test_entries_get_sequential_ids(self, daemon):
        e1 = await add_entry(daemon, "first entry", tags=[])
        e2 = await add_entry(daemon, "second entry", tags=[])
        assert e2["id"] == e1["id"] + 1


# ── Tag Tests ─────────────────────────────────────────────────────────────


class TestTags:
    async def test_tags_stored_on_entry(self, daemon):
        entry = await add_entry(daemon, "Netflix $15.99", tags=["streaming", "monthly"])
        tags = json.loads(entry["tags"])
        assert "streaming" in tags
        assert "monthly" in tags

    async def test_tags_added_to_vocabulary(self, daemon):
        await add_entry(daemon, "Netflix $15.99", tags=["streaming", "monthly"])
        all_tags = await get_all_tags(daemon._conn)
        tag_names = [t["name"] for t in all_tags]
        assert "streaming" in tag_names
        assert "monthly" in tag_names

    async def test_tag_usage_count_increments(self, daemon):
        await add_entry(daemon, "Netflix $15.99", tags=["streaming"])
        await add_entry(daemon, "Hulu $7.99", tags=["streaming"])
        all_tags = await get_all_tags(daemon._conn)
        streaming = next(t for t in all_tags if t["name"] == "streaming")
        assert streaming["usage_count"] == 2

    async def test_empty_tags_default(self, daemon):
        entry = await add_entry(daemon, "something", tags=[])
        tags = json.loads(entry["tags"]) if entry["tags"] else []
        assert tags == []

    async def test_tag_add_command(self, populated_daemon):
        d = populated_daemon
        rows = await execute(d._conn, "SELECT id FROM entries LIMIT 1")
        entry_id = rows[0]["id"]

        resp = await d.handle_request(Request(
            type="command", command="tags_add",
            args={"id": entry_id, "tags": ["new-tag", "another"]},
        ))
        assert resp.status == "ok"

        rows = await execute(d._conn, "SELECT tags FROM entries WHERE id = ?", (entry_id,))
        tags = json.loads(rows[0]["tags"])
        assert "new-tag" in tags
        assert "another" in tags

    async def test_tag_remove_command(self, daemon):
        entry = await add_entry(daemon, "test", tags=["keep", "remove-me"])
        resp = await daemon.handle_request(Request(
            type="command", command="tags_remove",
            args={"id": entry["id"], "tags": ["remove-me"]},
        ))
        assert resp.status == "ok"
        rows = await execute(daemon._conn, "SELECT tags FROM entries WHERE id = ?", (entry["id"],))
        tags = json.loads(rows[0]["tags"])
        assert "keep" in tags
        assert "remove-me" not in tags

    async def test_tag_delete_removes_from_all_entries(self, daemon):
        await add_entry(daemon, "entry one", tags=["doomed"])
        await add_entry(daemon, "entry two", tags=["doomed", "safe"])

        resp = await daemon.handle_request(Request(
            type="command", command="tags_delete", args={"name": "doomed"},
        ))
        assert resp.status == "ok"
        assert "2 entries" in resp.message

        rows = await execute(daemon._conn, "SELECT tags FROM entries ORDER BY id")
        for row in rows:
            tags = json.loads(row["tags"]) if row["tags"] else []
            assert "doomed" not in tags

    async def test_tag_merge(self, daemon):
        await add_entry(daemon, "Netflix", tags=["streaming"])
        await add_entry(daemon, "Hulu", tags=["streaming"])
        await add_entry(daemon, "YouTube", tags=["video"])

        count = await merge_tags(daemon._conn, "streaming", "video")
        assert count == 2

        all_tags = await get_all_tags(daemon._conn)
        tag_names = [t["name"] for t in all_tags]
        assert "streaming" not in tag_names
        assert "video" in tag_names

    async def test_tag_orphan_detection(self, daemon):
        # Create entry with tag, then remove the tag from the entry
        entry = await add_entry(daemon, "test", tags=["will-orphan"])
        await daemon.handle_request(Request(
            type="command", command="tags_remove",
            args={"id": entry["id"], "tags": ["will-orphan"]},
        ))

        resp = await daemon.handle_request(Request(
            type="command", command="tags_orphans",
        ))
        orphan_names = [e["name"] for e in resp.entries]
        assert "will-orphan" in orphan_names

    async def test_tags_list_command(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="command", command="tags"))
        assert resp.status == "ok"
        assert "streaming" in resp.message

    async def test_auto_accept_requires_enough_data(self, daemon):
        result = await should_auto_accept(daemon._conn)
        assert result is False  # not enough data

    async def test_auto_accept_after_consistent_acceptance(self, daemon):
        # Simulate 20 entries where user always accepted LLM suggestions
        for i in range(20):
            entry_id = await execute_insert(
                daemon._conn,
                "INSERT INTO entries (type, title, body) VALUES (?, ?, ?)",
                ("note", f"entry {i}", f"body {i}"),
            )
            await record_tags(daemon._conn, entry_id, ["tag-a"], ["tag-a"])

        result = await should_auto_accept(daemon._conn)
        assert result is True


# ── List & Filter Tests ───────────────────────────────────────────────────


class TestListAndFilter:
    async def test_list_all_entries(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={}))
        assert resp.status == "ok"
        assert len(resp.entries) == 5

    async def test_list_by_tag(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={"tag": "streaming"}))
        assert resp.status == "ok"
        assert len(resp.entries) == 2  # Netflix + Spotify

    async def test_list_by_tag_no_matches(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={"tag": "nonexistent"}))
        assert "No entries found" in resp.message

    async def test_list_with_limit(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={"limit": 2}))
        assert len(resp.entries) == 2

    async def test_list_with_offset(self, populated_daemon):
        d = populated_daemon
        resp1 = await d.handle_request(Request(type="list", args={"limit": 2, "offset": 0}))
        resp2 = await d.handle_request(Request(type="list", args={"limit": 2, "offset": 2}))
        ids1 = {e["id"] for e in resp1.entries}
        ids2 = {e["id"] for e in resp2.entries}
        assert ids1.isdisjoint(ids2)  # no overlap

    async def test_list_by_type(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={"type": "subscription"}))
        assert all(e["type"] == "subscription" for e in resp.entries)

    async def test_list_grouped_by_tag(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={"group_by_tag": True}))
        assert resp.status == "ok"
        assert "streaming" in resp.message
        assert "health" in resp.message

    async def test_list_shows_tags_in_output(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="list", args={}))
        # Output should contain tag brackets
        assert "[" in resp.message


# ── Query / Find Tests ────────────────────────────────────────────────────


class TestQueries:
    async def test_find_returns_answer(self, populated_daemon):
        d = populated_daemon
        mock_llm_responses(d, [{"response": "Netflix renews on the 15th for $15.99/month."}])
        resp = await d.handle_request(Request(type="find", text="when does Netflix renew?"))
        assert resp.status == "ok"
        assert "Netflix" in resp.message

    async def test_question_auto_routes_to_find(self, populated_daemon):
        d = populated_daemon
        mock_llm_responses(d, [{"response": "Your Lisinopril is 10mg daily."}])
        resp = await d.handle_request(Request(type="input", text="what medications am I taking?"))
        assert resp.status == "ok"
        # Should have queried, not saved
        rows = await execute(d._conn, "SELECT COUNT(*) as cnt FROM entries")
        assert rows[0]["cnt"] == 5  # still 5, no new entry

    async def test_show_me_routes_to_find(self, populated_daemon):
        d = populated_daemon
        mock_llm_responses(d, [{"response": "Here are your subscriptions..."}])
        resp = await d.handle_request(Request(type="input", text="show me my subscriptions"))
        rows = await execute(d._conn, "SELECT COUNT(*) as cnt FROM entries")
        assert rows[0]["cnt"] == 5  # no new entry

    async def test_tell_me_routes_to_find(self, populated_daemon):
        d = populated_daemon
        mock_llm_responses(d, [{"response": "The cabin wifi is trout2024."}])
        resp = await d.handle_request(Request(type="input", text="tell me the cabin wifi password"))
        rows = await execute(d._conn, "SELECT COUNT(*) as cnt FROM entries")
        assert rows[0]["cnt"] == 5

    async def test_contraction_routes_to_find(self, populated_daemon):
        d = populated_daemon
        mock_llm_responses(d, [{"response": "Your birthday is July 1st."}])
        resp = await d.handle_request(Request(type="input", text="what's my birthday"))
        rows = await execute(d._conn, "SELECT COUNT(*) as cnt FROM entries")
        assert rows[0]["cnt"] == 5  # no new entry

    async def test_find_with_empty_db(self, daemon):
        mock_llm_responses(daemon, [{"response": "No entries found."}])
        resp = await daemon.handle_request(Request(type="find", text="anything"))
        assert resp.status == "ok"

    async def test_find_falls_back_on_llm_error(self, populated_daemon):
        d = populated_daemon
        d.llm._post = AsyncMock(side_effect=Exception("LLM down"))
        resp = await d.handle_request(Request(type="find", text="test"))
        assert resp.status == "ok"
        assert "Raw entries" in resp.message or "LLM unavailable" in resp.message


# ── Delete & Undo Tests ──────────────────────────────────────────────────


class TestDeleteAndUndo:
    async def test_delete_entry(self, daemon):
        entry = await add_entry(daemon, "to be deleted", tags=["temp"])
        resp = await daemon.handle_request(Request(
            type="command", command="delete", args={"id": entry["id"]},
        ))
        assert resp.status == "ok"
        assert "Deleted" in resp.message
        rows = await execute(daemon._conn, "SELECT id FROM entries WHERE id = ?", (entry["id"],))
        assert len(rows) == 0

    async def test_delete_nonexistent_entry(self, daemon):
        resp = await daemon.handle_request(Request(
            type="command", command="delete", args={"id": 999},
        ))
        assert resp.status == "error"
        assert "not found" in resp.message

    async def test_undo_insert(self, daemon):
        entry = await add_entry(daemon, "remember this temporarily", tags=[])
        resp = await daemon.handle_request(Request(type="command", command="undo"))
        assert resp.status == "ok"
        rows = await execute(daemon._conn, "SELECT id FROM entries WHERE id = ?", (entry["id"],))
        assert len(rows) == 0

    async def test_undo_delete_restores_entry(self, daemon):
        entry = await add_entry(daemon, "delete then undo", tags=["restore-me"])
        entry_id = entry["id"]

        # Delete it
        await daemon.handle_request(Request(
            type="command", command="delete", args={"id": entry_id},
        ))
        rows = await execute(daemon._conn, "SELECT id FROM entries WHERE id = ?", (entry_id,))
        assert len(rows) == 0

        # Undo the delete
        resp = await daemon.handle_request(Request(type="command", command="undo"))
        assert resp.status == "ok"
        rows = await execute(daemon._conn, "SELECT * FROM entries WHERE id = ?", (entry_id,))
        assert len(rows) == 1
        restored = dict(rows[0])
        assert restored["body"] == "delete then undo"
        # Tags should be restored too
        tags = json.loads(restored["tags"]) if restored["tags"] else []
        assert "restore-me" in tags

    async def test_undo_nothing_to_undo(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="undo"))
        assert "Nothing to undo" in resp.message


# ── Rules Tests ───────────────────────────────────────────────────────────


class TestRules:
    async def test_add_rule(self, daemon):
        # Mock LLM to classify as RULE
        mock_llm_responses(daemon, [{"response": "RULE"}])
        resp = await daemon.handle_request(Request(
            type="command", command="remember",
            text="always remind me 1 week before any annual fee",
        ))
        assert resp.status == "ok"
        assert "Rule" in resp.message

    async def test_remember_info_creates_entry_not_rule(self, daemon):
        # Mock LLM: classify as INFO, then classify skill, then extract
        responses = [
            {"response": "INFO"},  # remember classification
            {"response": json.dumps({"skill": "note", "confidence": 0.9})},  # skill classify
            {"response": json.dumps({"title": "pharmacy info"})},  # extract
            {"response": '["health"]'},  # tag suggestion
        ]
        mock_llm_responses(daemon, responses)

        resp = await daemon.handle_request(Request(
            type="command", command="remember",
            text="my pharmacy is CVS on Main Street",
        ))
        # Should create an entry, not a rule
        rows = await execute(daemon._conn, "SELECT * FROM entries ORDER BY id DESC LIMIT 1")
        assert len(rows) >= 1
        rules = await execute(daemon._conn, "SELECT * FROM rules")
        assert len(rules) == 0

    async def test_list_rules(self, daemon):
        mock_llm_responses(daemon, [{"response": "RULE"}])
        await daemon.handle_request(Request(
            type="command", command="remember", text="rule one",
        ))
        mock_llm_responses(daemon, [{"response": "RULE"}])
        await daemon.handle_request(Request(
            type="command", command="remember", text="rule two",
        ))

        resp = await daemon.handle_request(Request(type="command", command="rules"))
        assert "rule one" in resp.message
        assert "rule two" in resp.message

    async def test_show_rule(self, daemon):
        mock_llm_responses(daemon, [{"response": "RULE"}])
        await daemon.handle_request(Request(
            type="command", command="remember", text="test rule",
        ))
        rows = await execute(daemon._conn, "SELECT id FROM rules LIMIT 1")
        rule_id = rows[0]["id"]

        resp = await daemon.handle_request(Request(
            type="command", command="rules_show", args={"id": rule_id},
        ))
        assert "test rule" in resp.message

    async def test_delete_rule(self, daemon):
        mock_llm_responses(daemon, [{"response": "RULE"}])
        await daemon.handle_request(Request(
            type="command", command="remember", text="to be deleted",
        ))
        rows = await execute(daemon._conn, "SELECT id FROM rules LIMIT 1")
        rule_id = rows[0]["id"]

        resp = await daemon.handle_request(Request(
            type="command", command="rules_delete", args={"id": rule_id},
        ))
        assert "deleted" in resp.message.lower()
        rows = await execute(daemon._conn, "SELECT id FROM rules WHERE id = ?", (rule_id,))
        assert len(rows) == 0


# ── Status & Upcoming Tests ──────────────────────────────────────────────


class TestStatusAndUpcoming:
    async def test_status_returns_report(self, populated_daemon):
        d = populated_daemon
        resp = await d.handle_request(Request(type="command", command="status"))
        assert resp.status == "ok"
        assert "entries" in resp.message.lower()

    async def test_upcoming_with_no_schedules(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="upcoming"))
        assert "No upcoming" in resp.message


# ── Edge Cases ────────────────────────────────────────────────────────────


class TestEdgeCases:
    async def test_very_long_input(self, daemon):
        long_text = "a" * 5000
        entry = await add_entry(daemon, long_text, tags=[])
        assert len(entry["body"]) == 5000

    async def test_special_characters_in_input(self, daemon):
        text = """He said "it's $100" & <tagged> 'stuff' — em-dash"""
        entry = await add_entry(daemon, text, tags=["special"])
        assert entry["body"] == text

    async def test_unicode_input(self, daemon):
        text = "Meeting with Dr. Muller at Cafe Zurich"
        entry = await add_entry(daemon, text, tags=[])
        assert entry["body"] == text

    async def test_empty_list_on_fresh_db(self, daemon):
        resp = await daemon.handle_request(Request(type="list", args={}))
        assert "No entries" in resp.message

    async def test_unknown_command(self, daemon):
        resp = await daemon.handle_request(Request(type="command", command="nonexistent"))
        assert resp.status == "error"
        assert "Unknown" in resp.message

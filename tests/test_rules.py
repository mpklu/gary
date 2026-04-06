"""Tests for the rules system."""

from __future__ import annotations

import pytest

from gary import db
from gary.rules import add_rule, delete_rule, format_rules_for_prompt, get_active_rules


@pytest.fixture()
async def conn(tmp_gary_dir):
    """Create and initialize a temp database connection."""
    connection = await db.get_connection()
    await db.init_db(connection)
    yield connection
    await connection.close()


async def test_add_and_retrieve_rule(conn):
    """Should add a rule and retrieve it."""
    rule_id = await add_rule(conn, "Always be polite", "behavior")
    assert rule_id >= 1

    rules = await get_active_rules(conn)
    assert len(rules) == 1
    assert rules[0]["text"] == "Always be polite"
    assert rules[0]["type"] == "behavior"
    assert rules[0]["active"] == 1
    assert rules[0]["sensitivity"] == 2


async def test_delete_rule(conn):
    """Should delete a rule and return True; deleting again returns False."""
    rule_id = await add_rule(conn, "Temp rule", "behavior")
    assert await delete_rule(conn, rule_id) is True
    assert await delete_rule(conn, rule_id) is False

    rules = await get_active_rules(conn)
    assert len(rules) == 0


async def test_format_rules_for_prompt(conn):
    """Should format rules as a prompt string."""
    await add_rule(conn, "Rule one", "behavior")
    await add_rule(conn, "Rule two", "output")
    rules = await get_active_rules(conn)

    result = format_rules_for_prompt(rules)
    assert result == "User rules to follow:\n- Rule one\n- Rule two"


async def test_format_rules_empty():
    """Should return empty string when no rules."""
    assert format_rules_for_prompt([]) == ""

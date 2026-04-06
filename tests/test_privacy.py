"""Tests for PrivacyGuard — two-pass sensitivity check and audit logging."""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import pytest

from gary.db import execute, execute_insert, get_connection, init_db
from gary.privacy import PrivacyGuard, SensitivityResult


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
async def conn(tmp_gary_dir, mock_keychain):
    """Open and initialise a temporary database connection."""
    c = await get_connection()
    await init_db(c)
    yield c
    await c.close()


def _make_provider(sensitive: bool, reason: str, level: int) -> MagicMock:
    """Build a mock local provider whose _post returns a canned sensitivity JSON."""
    response_json = f'{{"sensitive": {"true" if sensitive else "false"}, "reason": "{reason}", "level": {level}}}'
    provider = MagicMock()
    provider._post = AsyncMock(return_value={"response": response_json})
    return provider


def _make_guard(provider, conn) -> PrivacyGuard:
    """Build a PrivacyGuard with a fixed local provider."""
    return PrivacyGuard(get_local_provider=lambda: provider, conn=conn)


async def _insert_entry(conn, sensitivity: int = 2) -> int:
    """Insert a minimal entry and return its ID."""
    return await execute_insert(
        conn,
        "INSERT INTO entries (type, title, sensitivity) VALUES (?, ?, ?)",
        ("note", "Test entry", sensitivity),
    )


# ---------------------------------------------------------------------------
# TestPrivacyGuardInputCheck
# ---------------------------------------------------------------------------


class TestPrivacyGuardInputCheck:
    """Pass 1: input text classification via local LLM."""

    async def test_non_sensitive_passes(self, conn):
        """Non-sensitive input returns is_sensitive=False and max_level below threshold."""
        provider = _make_provider(sensitive=False, reason="no sensitive info", level=1)
        guard = _make_guard(provider, conn)

        result = await guard.check_input("buy milk and eggs")

        assert isinstance(result, SensitivityResult)
        assert result.is_sensitive is False
        assert result.source == "input_check"
        assert result.max_level == 1

    async def test_sensitive_detected(self, conn):
        """Sensitive input (level >= threshold) returns is_sensitive=True."""
        provider = _make_provider(sensitive=True, reason="contains financial info", level=4)
        guard = _make_guard(provider, conn)

        result = await guard.check_input("my bank account number is 1234567890")

        assert result.is_sensitive is True
        assert result.source == "input_check"
        assert result.max_level == 4
        assert result.reason == "contains financial info"

    async def test_at_threshold_is_sensitive(self, conn):
        """Input at exactly level 3 (SENSITIVITY_THRESHOLD) triggers is_sensitive=True."""
        provider = _make_provider(sensitive=True, reason="borderline sensitive", level=3)
        guard = _make_guard(provider, conn)

        result = await guard.check_input("my income is $80k")

        assert result.is_sensitive is True
        assert result.max_level == 3

    async def test_no_local_provider_raises_runtime_error(self, conn):
        """When no local provider is available, check_input raises RuntimeError."""
        guard = PrivacyGuard(get_local_provider=lambda: None, conn=conn)

        with pytest.raises(RuntimeError, match="No local LLM provider available"):
            await guard.check_input("some text")

    async def test_bad_json_response_assumes_not_sensitive(self, conn):
        """On JSON parse failure, check_input assumes not sensitive (level 0)."""
        provider = MagicMock()
        provider._post = AsyncMock(return_value={"response": "this is not json at all"})
        guard = _make_guard(provider, conn)

        result = await guard.check_input("some text")

        assert result.is_sensitive is False
        assert result.max_level == 0
        assert result.source == "input_check"

    async def test_missing_keys_in_json_assumes_not_sensitive(self, conn):
        """On valid JSON but missing keys, check_input assumes not sensitive."""
        provider = MagicMock()
        provider._post = AsyncMock(return_value={"response": '{"category": "unknown"}'})
        guard = _make_guard(provider, conn)

        result = await guard.check_input("some text")

        assert result.is_sensitive is False
        assert result.max_level == 0


# ---------------------------------------------------------------------------
# TestPrivacyGuardEntryCheck
# ---------------------------------------------------------------------------


class TestPrivacyGuardEntryCheck:
    """Pass 2: entry sensitivity check via DB read."""

    async def test_below_threshold_passes(self, conn):
        """Entry with sensitivity < threshold returns is_sensitive=False."""
        entry_id = await _insert_entry(conn, sensitivity=2)
        guard = _make_guard(None, conn)

        result = await guard.check_entries([entry_id])

        assert result.is_sensitive is False
        assert result.source == "entry_check"
        assert result.max_level == 2

    async def test_at_threshold_triggers(self, conn):
        """Entry with sensitivity == threshold returns is_sensitive=True."""
        entry_id = await _insert_entry(conn, sensitivity=3)
        guard = _make_guard(None, conn)

        result = await guard.check_entries([entry_id])

        assert result.is_sensitive is True
        assert result.max_level == 3
        assert result.source == "entry_check"

    async def test_above_threshold_triggers(self, conn):
        """Entry with sensitivity > threshold returns is_sensitive=True."""
        entry_id = await _insert_entry(conn, sensitivity=5)
        guard = _make_guard(None, conn)

        result = await guard.check_entries([entry_id])

        assert result.is_sensitive is True
        assert result.max_level == 5

    async def test_empty_ids_returns_not_sensitive(self, conn):
        """Empty entry_ids list returns is_sensitive=False without hitting DB."""
        guard = _make_guard(None, conn)

        result = await guard.check_entries([])

        assert result.is_sensitive is False
        assert result.max_level == 0
        assert result.source == "entry_check"

    async def test_max_of_multiple_entries(self, conn):
        """check_entries uses the MAX sensitivity across all provided IDs."""
        id1 = await _insert_entry(conn, sensitivity=1)
        id2 = await _insert_entry(conn, sensitivity=4)
        id3 = await _insert_entry(conn, sensitivity=2)
        guard = _make_guard(None, conn)

        result = await guard.check_entries([id1, id2, id3])

        assert result.max_level == 4
        assert result.is_sensitive is True

    async def test_custom_threshold(self, conn):
        """Passing a custom threshold overrides SENSITIVITY_THRESHOLD."""
        entry_id = await _insert_entry(conn, sensitivity=2)
        guard = _make_guard(None, conn)

        # threshold=2 — level 2 should now trigger
        result = await guard.check_entries([entry_id], threshold=2)

        assert result.is_sensitive is True
        assert result.max_level == 2


# ---------------------------------------------------------------------------
# TestPrivacyGuardCombined
# ---------------------------------------------------------------------------


class TestPrivacyGuardCombined:
    """check_and_gate: runs both passes, returns higher-sensitivity result."""

    async def test_entry_check_wins_when_input_is_clean(self, conn):
        """Entry with high sensitivity wins over clean input text."""
        # input: level 1 (not sensitive)
        provider = _make_provider(sensitive=False, reason="no sensitive info", level=1)
        guard = _make_guard(provider, conn)

        entry_id = await _insert_entry(conn, sensitivity=4)
        result = await guard.check_and_gate("buy milk", entry_ids=[entry_id])

        assert result.is_sensitive is True
        assert result.source == "entry_check"
        assert result.max_level == 4

    async def test_input_check_wins_when_entries_are_clean(self, conn):
        """Sensitive input wins over entries with low sensitivity."""
        provider = _make_provider(sensitive=True, reason="health info", level=5)
        guard = _make_guard(provider, conn)

        entry_id = await _insert_entry(conn, sensitivity=1)
        result = await guard.check_and_gate("I have diabetes", entry_ids=[entry_id])

        assert result.is_sensitive is True
        assert result.source == "input_check"
        assert result.max_level == 5

    async def test_no_entry_ids_returns_input_result(self, conn):
        """Without entry_ids, check_and_gate returns the input check result only."""
        provider = _make_provider(sensitive=False, reason="benign", level=1)
        guard = _make_guard(provider, conn)

        result = await guard.check_and_gate("reminder to call mom")

        assert result.source == "input_check"

    async def test_tie_prefers_entry_check(self, conn):
        """When both passes return the same max_level, entry_check takes precedence."""
        provider = _make_provider(sensitive=True, reason="financial", level=3)
        guard = _make_guard(provider, conn)

        entry_id = await _insert_entry(conn, sensitivity=3)
        result = await guard.check_and_gate("income info", entry_ids=[entry_id])

        # Both are level 3; entry_check wins on tie (>=)
        assert result.source == "entry_check"
        assert result.max_level == 3


# ---------------------------------------------------------------------------
# TestPrivacyAudit
# ---------------------------------------------------------------------------


class TestPrivacyAudit:
    """Audit row insertion into privacy_audit table."""

    async def test_audit_row_inserted_correctly(self, conn):
        """log_audit inserts a row with correct fields into privacy_audit."""
        guard = _make_guard(None, conn)
        sensitivity = SensitivityResult(
            is_sensitive=False,
            reason=None,
            source="input_check",
            max_level=1,
        )

        await guard.log_audit(
            action="query",
            provider="gemini",
            sensitivity=sensitivity,
            user_decision="proceed",
        )

        rows = await execute(conn, "SELECT * FROM privacy_audit ORDER BY id DESC LIMIT 1")
        assert len(rows) == 1
        row = rows[0]
        assert row["action"] == "query"
        assert row["provider"] == "gemini"
        assert row["sensitivity_level"] == 1
        assert row["reason"] is None
        assert row["user_decision"] == "proceed"

    async def test_sensitive_proceed_logged(self, conn):
        """Sensitive interaction that the user allows is recorded with correct fields."""
        guard = _make_guard(None, conn)
        sensitivity = SensitivityResult(
            is_sensitive=True,
            reason="contains financial info",
            source="input_check",
            max_level=4,
        )

        await guard.log_audit(
            action="extract",
            provider="gemini",
            sensitivity=sensitivity,
            user_decision="proceed",
        )

        rows = await execute(conn, "SELECT * FROM privacy_audit ORDER BY id DESC LIMIT 1")
        assert len(rows) == 1
        row = rows[0]
        assert row["action"] == "extract"
        assert row["sensitivity_level"] == 4
        assert row["reason"] == "contains financial info"
        assert row["user_decision"] == "proceed"

    async def test_sensitive_cancelled_logged(self, conn):
        """Cancelled interaction is recorded with user_decision='cancelled'."""
        guard = _make_guard(None, conn)
        sensitivity = SensitivityResult(
            is_sensitive=True,
            reason="health data",
            source="entry_check",
            max_level=5,
        )

        await guard.log_audit(
            action="query",
            provider="gemini",
            sensitivity=sensitivity,
            user_decision="cancelled",
        )

        rows = await execute(conn, "SELECT * FROM privacy_audit ORDER BY id DESC LIMIT 1")
        assert len(rows) == 1
        row = rows[0]
        assert row["user_decision"] == "cancelled"
        assert row["sensitivity_level"] == 5

    async def test_multiple_audit_rows(self, conn):
        """Multiple log_audit calls each produce a separate row."""
        guard = _make_guard(None, conn)
        s = SensitivityResult(is_sensitive=False, reason=None, source="input_check", max_level=0)

        await guard.log_audit("query", "gemini", s, "proceed")
        await guard.log_audit("extract", "gemini", s, "proceed")
        await guard.log_audit("classify", "gemini", s, "cancelled")

        rows = await execute(conn, "SELECT * FROM privacy_audit ORDER BY id")
        assert len(rows) == 3
        assert rows[0]["action"] == "query"
        assert rows[1]["action"] == "extract"
        assert rows[2]["action"] == "classify"

    async def test_audit_created_at_populated(self, conn):
        """log_audit rows have a non-null created_at timestamp."""
        guard = _make_guard(None, conn)
        s = SensitivityResult(is_sensitive=False, reason=None, source="input_check", max_level=0)

        await guard.log_audit("query", "gemini", s, "proceed")

        rows = await execute(conn, "SELECT created_at FROM privacy_audit LIMIT 1")
        assert rows[0]["created_at"] is not None
        assert len(rows[0]["created_at"]) > 0

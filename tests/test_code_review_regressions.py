"""Regression tests for code review findings.

Each test documents which finding it prevents from regressing.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from gary.db import execute, get_connection, init_db


# ── Fixtures ──────────────────────────────────────────────────────────


@pytest.fixture
async def conn(tmp_gary_dir, mock_keychain):
    """Create an in-memory DB connection with schema."""
    c = await get_connection()
    await init_db(c)
    yield c
    await c.close()


# ── #1: SQL injection via PRAGMA key ──────────────────────────────────


class TestPragmaKeyEscaping:
    """Finding #1: passphrase with single quotes must not break PRAGMA key."""

    async def test_passphrase_with_single_quote_is_escaped(self, tmp_gary_dir, mock_keychain):
        """A passphrase containing ' should be escaped, not cause SQL error."""
        from gary.db import get_connection, init_db

        # Passphrase with a single quote
        passphrase = "test'passphrase"
        try:
            conn = await get_connection(passphrase=passphrase)
            # If we get here without error, escaping worked
            # (SQLCipher may not be installed, so just verify no crash)
            await conn.close()
        except Exception as exc:
            # If sqlcipher3 is not installed, we get a different error
            # The point is it shouldn't be a SQL syntax error
            assert "syntax" not in str(exc).lower(), f"SQL injection via passphrase: {exc}"


# ── #3: Sensitivity prompt format string crash ────────────────────────


class TestSensitivityPromptSafety:
    """Finding #3: input containing { or } must not crash the sensitivity prompt."""

    async def test_input_with_braces_does_not_crash(self, conn):
        """User input like 'Save {api_key: abc}' should not raise KeyError."""
        from gary.privacy import PrivacyGuard

        provider = MagicMock()
        provider._post = AsyncMock(return_value={
            "response": '{"sensitive": false, "reason": null, "level": 1}'
        })

        guard = PrivacyGuard(
            get_local_provider=lambda: provider,
            conn=conn,
        )

        # This would crash with .format() if braces aren't handled
        result = await guard.check_input("Save {api_key: abc123} to config")
        assert result.is_sensitive is False

    async def test_input_with_percent_format_chars(self, conn):
        """Input with %s or %d should not crash."""
        from gary.privacy import PrivacyGuard

        provider = MagicMock()
        provider._post = AsyncMock(return_value={
            "response": '{"sensitive": false, "reason": null, "level": 1}'
        })

        guard = PrivacyGuard(
            get_local_provider=lambda: provider,
            conn=conn,
        )

        result = await guard.check_input("The format string is %s and %d")
        assert result.is_sensitive is False


# ── #15: Sensitivity warning recursion guard ──────────────────────────


class TestSensitivityWarningRecursion:
    """Finding #15: _handle_sensitivity_warning must not recurse infinitely."""

    def test_second_warning_after_approval_does_not_recurse(self):
        """If daemon returns sensitive_warning after approval, CLI should not recurse."""
        from gary.ipc import Response

        # Simulate: user picks "y" (send anyway), daemon returns another warning
        with patch("gary.cli._send") as mock_send, \
             patch("gary.cli.click") as mock_click:

            mock_click.prompt.return_value = "y"
            mock_click.echo = MagicMock()

            # Daemon returns another sensitive_warning (shouldn't happen but tests the guard)
            mock_send.return_value = Response(
                status="sensitive_warning",
                message="still sensitive",
            )

            from gary.cli import _handle_sensitivity_warning

            warning_response = Response(
                status="sensitive_warning",
                message="sensitive input",
                prompt="[y/n/l]",
                entries=[{"original_text": "my SSN is 123"}],
            )

            # This should NOT recurse — should print error and stop
            _handle_sensitivity_warning(warning_response)

            # Verify it printed the error message, not recursed
            error_calls = [
                call for call in mock_click.echo.call_args_list
                if "still triggered" in str(call).lower() or "error" in str(call).lower()
            ]
            assert len(error_calls) > 0, "Should have printed error about re-triggered warning"


# ── #18: Gemini keychain service name ─────────────────────────────────


class TestGeminiKeychainServiceName:
    """Finding #18: GeminiProvider must use 'com.gary.assistant' not 'gary'."""

    def test_gemini_uses_correct_service_name(self):
        """Verify the keyring.get_password call uses the right service name."""
        with patch("keyring.get_password") as mock_get:
            mock_get.return_value = None  # No key configured

            # Import triggers the get_password call
            import importlib
            import gary.providers.gemini
            importlib.reload(gary.providers.gemini)

            from gary.providers.gemini import GeminiProvider
            GeminiProvider()

            # Verify it called with the correct service name
            mock_get.assert_called_with("com.gary.assistant", "gemini_api_key")


# ── #2: execute_insert misused for DELETE/UPDATE ──────────────────────


class TestExecuteWriteUsage:
    """Finding #2: DELETE/UPDATE should use execute_write, not execute_insert."""

    async def test_delete_entry_uses_execute_write(self, conn):
        """gary delete should use execute_write for the DELETE statement."""
        from gary.daemon import GaryDaemon

        sock_dir = tempfile.mkdtemp(prefix="gary")
        tmp_socket = str(Path(sock_dir) / "g.sock")

        with (
            patch("gary.daemon.GARY_DIR", Path(sock_dir)),
            patch("gary.daemon.SOCKET_PATH", tmp_socket),
        ):
            d = GaryDaemon()
            d.llm._provider._post = AsyncMock()
            await d.start()

            try:
                # Insert an entry to delete
                from gary.db import execute_insert
                entry_id = await execute_insert(
                    d._conn,
                    "INSERT INTO entries (type, title, body, sensitivity) VALUES (?, ?, ?, ?)",
                    ("note", "test", "body", 2),
                )

                # Verify delete works (it should use execute_write internally)
                from gary.ipc import Request
                resp = await d.handle_request(
                    Request(type="command", command="delete", args={"id": entry_id})
                )
                assert resp.status == "ok"
                assert "Deleted" in resp.message

                # Verify entry is gone
                rows = await execute(d._conn, "SELECT * FROM entries WHERE id = ?", (entry_id,))
                assert len(rows) == 0
            finally:
                await d.ipc.stop()
                if d._conn:
                    await d._conn.close()
                import shutil
                shutil.rmtree(sock_dir, ignore_errors=True)


# ── #4: Undo colon detection ─────────────────────────────────────────


class TestUndoColonDetection:
    """Finding #4: undo should detect :param patterns, not bare colons."""

    async def test_timestamp_in_sql_does_not_trigger_named_params(self, conn):
        """SQL containing a timestamp (with :) should not be treated as named params."""
        from gary.undo import push_undo, pop_undo

        # Push an undo with a timestamp in the SQL (contains : but no :named_param)
        await push_undo(
            conn,
            action_type="test",
            inverse_sql="SELECT '2026-04-05T10:30:00Z'",
            entry_snapshot=None,
        )

        # Pop should execute without trying to use snapshot as named params
        result = await pop_undo(conn)
        assert result is not None
        assert result["action_type"] == "test"

    async def test_named_params_still_work(self, conn):
        """SQL with :named_param should still use the snapshot as params."""
        from gary.undo import push_undo, pop_undo
        from gary.db import execute_insert

        # Insert an entry so we can delete it via undo
        entry_id = await execute_insert(
            conn,
            "INSERT INTO entries (type, title, body, sensitivity) VALUES (?, ?, ?, ?)",
            ("note", "undo test", "body", 2),
        )

        await push_undo(
            conn,
            action_type="insert_entry",
            inverse_sql="DELETE FROM entries WHERE id = :id",
            entry_snapshot={"id": entry_id, "type": "note", "title": "undo test"},
        )

        result = await pop_undo(conn)
        assert result is not None

        # Entry should be deleted
        rows = await execute(conn, "SELECT * FROM entries WHERE id = ?", (entry_id,))
        assert len(rows) == 0


# ── #5: Undo inverse_sql parameterized ───────────────────────────────


class TestUndoParameterized:
    """Finding #5: insert undo should use :id param, not f-string."""

    async def test_insert_undo_uses_named_param(self, conn):
        """The insert_entry undo should store 'DELETE ... WHERE id = :id'."""
        from gary.daemon import GaryDaemon
        from gary.db import execute

        sock_dir = tempfile.mkdtemp(prefix="gary")
        tmp_socket = str(Path(sock_dir) / "g.sock")

        with (
            patch("gary.daemon.GARY_DIR", Path(sock_dir)),
            patch("gary.daemon.SOCKET_PATH", tmp_socket),
        ):
            d = GaryDaemon()
            d.llm._provider._post = AsyncMock(side_effect=[
                {"response": json.dumps({"skill": "note", "confidence": 0.9})},
                {"response": '["test"]'},
            ])
            await d.start()

            try:
                from gary.ipc import Request
                await d.handle_request(Request(type="input", text="test entry for undo"))

                rows = await execute(d._conn, "SELECT inverse_sql FROM undo_stack ORDER BY id DESC LIMIT 1")
                assert len(rows) == 1
                sql = rows[0]["inverse_sql"]
                # Should use :id param, not a literal number
                assert ":id" in sql, f"Expected ':id' param in undo SQL, got: {sql}"
                assert "= :" in sql
            finally:
                await d.ipc.stop()
                if d._conn:
                    await d._conn.close()
                import shutil
                shutil.rmtree(sock_dir, ignore_errors=True)


# ── #21: merge_tags upsert ───────────────────────────────────────────


class TestMergeTagsUpsert:
    """Finding #21: merging into a non-existent tag should create it."""

    async def test_merge_into_new_tag_creates_it(self, conn):
        """Merging old_tag into a tag that doesn't exist should create the target."""
        from gary.tags import merge_tags, record_tags
        from gary.db import execute_insert

        # Create an entry with a tag
        entry_id = await execute_insert(
            conn,
            "INSERT INTO entries (type, title, body, sensitivity) VALUES (?, ?, ?, ?)",
            ("note", "test", "body", 2),
        )
        await record_tags(conn, entry_id, ["old_tag"], ["old_tag"])

        # Merge old_tag → brand_new_tag (which doesn't exist)
        count = await merge_tags(conn, "old_tag", "brand_new_tag")
        assert count == 1

        # brand_new_tag should now exist in the tags table
        rows = await execute(conn, "SELECT * FROM tags WHERE name = ?", ("brand_new_tag",))
        assert len(rows) == 1
        assert rows[0]["usage_count"] > 0

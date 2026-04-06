"""Integration tests for the Gary CLI (mock _send)."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from click.testing import CliRunner

from gary.cli import main
from gary.db import execute, get_connection, init_db
from gary.ipc import Request, Response


def _ok_response(message: str = "OK") -> Response:
    return Response(status="ok", message=message)


class TestCliHelp:
    def test_cli_help(self) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["--help"])
        assert result.exit_code == 0
        assert "Gary" in result.output


class TestCliInput:
    @patch("gary.cli._send", return_value=_ok_response("Hello from Gary"))
    def test_cli_input_sends_to_daemon(self, mock_send) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["hello", "world"])
        assert result.exit_code == 0
        assert "Hello from Gary" in result.output
        req = mock_send.call_args[0][0]
        assert req.type == "input"
        assert req.text == "hello world"


class TestCliFind:
    @patch("gary.cli._send", return_value=_ok_response("Found 3 results"))
    def test_cli_find(self, mock_send) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["find", "meeting", "notes"])
        assert result.exit_code == 0
        assert "Found 3 results" in result.output
        req = mock_send.call_args[0][0]
        assert req.type == "find"
        assert req.text == "meeting notes"


class TestCliUndo:
    @patch("gary.cli._send", return_value=_ok_response("Action undone"))
    def test_cli_undo(self, mock_send) -> None:
        runner = CliRunner()
        result = runner.invoke(main, ["undo"])
        assert result.exit_code == 0
        assert "Action undone" in result.output
        req = mock_send.call_args[0][0]
        assert req.type == "command"
        assert req.command == "undo"


# ── End-to-End Integration Test ────────────────────────────────────


@pytest.mark.asyncio
async def test_full_round_trip(tmp_gary_dir, mock_keychain):
    """Full integration: daemon processes input, stores entry, undo works."""
    import tempfile

    from gary.daemon import GaryDaemon

    # Use a short temp path for the socket to avoid AF_UNIX path length limits
    sock_dir = tempfile.mkdtemp(prefix="gary")
    tmp_socket = str(Path(sock_dir) / "g.sock")

    # Track call count to return different responses for classify vs extract
    call_count = 0

    async def mock_post(prompt: str) -> dict:
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # First call: classify
            return {"response": '{"skill": "subscription", "confidence": 0.95}'}
        else:
            # Second call: extract
            return {
                "response": '{"title": "Netflix", "amount": 15.99, "cycle": "monthly"}'
            }

    with (
        patch("gary.daemon.GARY_DIR", tmp_gary_dir),
        patch("gary.daemon.SOCKET_PATH", tmp_socket),
    ):
        daemon = GaryDaemon()
        daemon.llm._post = AsyncMock(side_effect=mock_post)

        try:
            await daemon.start()

            # Step 4: Send input request
            input_req = Request(type="input", text="Netflix $15.99/month")
            response = await daemon.handle_request(input_req)

            # Step 5: Verify response
            assert response.status == "ok", f"Expected ok, got: {response.status} - {response.message}"
            assert "Netflix" in response.message

            # Step 6: Query DB directly to verify entry was saved
            rows = await execute(
                daemon._conn,
                "SELECT id, type, title, body FROM entries",
            )
            assert len(rows) == 1
            row = dict(rows[0])
            assert row["type"] == "subscription"
            assert row["title"] == "Netflix"
            entry_id = row["id"]

            # Step 7: Send undo command
            undo_req = Request(type="command", command="undo")
            undo_response = await daemon.handle_request(undo_req)

            # Verify undo succeeded
            assert undo_response.status == "ok"
            assert "Undone" in undo_response.message

            # Step 8: Verify entry was deleted from DB
            rows_after = await execute(
                daemon._conn,
                "SELECT id FROM entries WHERE id = ?",
                (entry_id,),
            )
            assert len(rows_after) == 0, "Entry should have been deleted by undo"

        finally:
            # Step 9: Clean up
            await daemon.stop()
            import shutil

            shutil.rmtree(sock_dir, ignore_errors=True)

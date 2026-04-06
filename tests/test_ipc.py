"""Tests for the IPC protocol layer."""

from __future__ import annotations

import asyncio
import os
from pathlib import Path

import pytest

from gary.ipc import IpcClient, IpcServer, Request, Response


# ---------------------------------------------------------------------------
# Serialization tests
# ---------------------------------------------------------------------------


class TestRequestSerialization:
    def test_request_serialization(self):
        req = Request(type="input", text="hello world")
        json_str = req.to_json()
        restored = Request.from_json(json_str)

        assert restored.type == "input"
        assert restored.text == "hello world"
        assert restored.command == ""
        assert restored.args == {}

    def test_request_with_command(self):
        req = Request(
            type="command",
            command="search",
            args={"query": "test", "limit": 10},
        )
        json_str = req.to_json()
        restored = Request.from_json(json_str)

        assert restored.type == "command"
        assert restored.command == "search"
        assert restored.args == {"query": "test", "limit": 10}


class TestResponseSerialization:
    def test_response_serialization(self):
        resp = Response(status="ok", message="done")
        json_str = resp.to_json()
        restored = Response.from_json(json_str)

        assert restored.status == "ok"
        assert restored.message == "done"
        assert restored.entries == []
        assert restored.prompt is None

    def test_response_with_entries_and_prompt(self):
        resp = Response(
            status="confirm",
            message="proceed?",
            entries=[{"id": 1, "name": "foo"}],
            prompt="yes/no",
        )
        json_str = resp.to_json()
        restored = Response.from_json(json_str)

        assert restored.status == "confirm"
        assert restored.entries == [{"id": 1, "name": "foo"}]
        assert restored.prompt == "yes/no"


# ---------------------------------------------------------------------------
# Server / client integration tests
# ---------------------------------------------------------------------------


@pytest.fixture()
def socket_path(tmp_path: Path) -> str:
    # Use /tmp directly to keep the path short — macOS AF_UNIX limit is 104 bytes.
    import tempfile

    sock = tempfile.mktemp(prefix="gary_", suffix=".sock", dir="/tmp")
    yield sock
    # Cleanup in case test didn't remove it
    if os.path.exists(sock):
        os.unlink(sock)


async def echo_handler(request: Request) -> Response:
    """Echo the request text back as the response message."""
    return Response(status="ok", message=request.text)


class TestServerClient:
    async def test_server_client_round_trip(self, socket_path: str):
        server = IpcServer(socket_path, echo_handler)
        await server.start()

        try:
            client = IpcClient(socket_path)
            req = Request(type="input", text="ping")
            resp = await client.send(req)

            assert resp.status == "ok"
            assert resp.message == "ping"
        finally:
            await server.stop()

        assert not os.path.exists(socket_path)

    async def test_server_handles_malformed_json(self, socket_path: str):
        server = IpcServer(socket_path, echo_handler)
        await server.start()

        try:
            reader, writer = await asyncio.open_unix_connection(socket_path)
            writer.write(b"not json\n")
            await writer.drain()

            line = await reader.readline()
            resp = Response.from_json(line.decode())

            assert resp.status == "error"
            assert "Malformed" in resp.message

            writer.close()
            await writer.wait_closed()
        finally:
            await server.stop()

    async def test_server_sets_socket_permissions(self, socket_path: str):
        server = IpcServer(socket_path, echo_handler)
        await server.start()

        try:
            mode = os.stat(socket_path).st_mode & 0o777
            assert mode == 0o600
        finally:
            await server.stop()

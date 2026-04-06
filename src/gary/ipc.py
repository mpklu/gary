"""IPC protocol — Unix domain socket server and client for Gary daemon communication.

Protocol: newline-delimited JSON over Unix domain sockets.
"""

from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass, field
from typing import Awaitable, Callable


@dataclass
class Request:
    """A request from CLI to daemon."""

    type: str  # "input" | "find" | "list" | "command" | "confirm_response"
    text: str = ""
    command: str = ""
    args: dict = field(default_factory=dict)
    force_local: bool = False

    def to_json(self) -> str:
        return json.dumps(
            {
                "type": self.type,
                "text": self.text,
                "command": self.command,
                "args": self.args,
                "force_local": self.force_local,
            }
        )

    @classmethod
    def from_json(cls, data: str) -> Request:
        d = json.loads(data)
        return cls(
            type=d["type"],
            text=d.get("text", ""),
            command=d.get("command", ""),
            args=d.get("args", {}),
            force_local=d.get("force_local", False),
        )


@dataclass
class Response:
    """A response from daemon to CLI."""

    status: str  # "ok" | "error" | "confirm"
    message: str = ""
    entries: list[dict] = field(default_factory=list)
    prompt: str | None = None
    model: str | None = None

    def to_json(self) -> str:
        return json.dumps(
            {
                "status": self.status,
                "message": self.message,
                "entries": self.entries,
                "prompt": self.prompt,
                "model": self.model,
            }
        )

    @classmethod
    def from_json(cls, data: str) -> Response:
        d = json.loads(data)
        return cls(
            status=d["status"],
            message=d.get("message", ""),
            entries=d.get("entries", []),
            prompt=d.get("prompt"),
            model=d.get("model"),
        )


RequestHandler = Callable[[Request], Awaitable[Response]]


class IpcServer:
    """Async Unix domain socket server for the Gary daemon."""

    def __init__(self, socket_path: str, handler: RequestHandler) -> None:
        self.socket_path = socket_path
        self.handler = handler
        self._server: asyncio.AbstractServer | None = None

    async def start(self) -> None:
        # Remove stale socket if it exists
        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)

        self._server = await asyncio.start_unix_server(
            self._handle_connection, path=self.socket_path
        )
        os.chmod(self.socket_path, 0o600)

    async def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            await self._server.wait_closed()
            self._server = None

        if os.path.exists(self.socket_path):
            os.unlink(self.socket_path)

    async def _handle_connection(
        self,
        reader: asyncio.StreamReader,
        writer: asyncio.StreamWriter,
    ) -> None:
        try:
            while True:
                line = await reader.readline()
                if not line:
                    break

                try:
                    request = Request.from_json(line.decode())
                    response = await self.handler(request)
                except (json.JSONDecodeError, KeyError) as exc:
                    response = Response(
                        status="error",
                        message=f"Malformed request: {exc}",
                    )

                writer.write(response.to_json().encode() + b"\n")
                await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()


class IpcClient:
    """Unix domain socket client for the Gary CLI."""

    def __init__(self, socket_path: str) -> None:
        self.socket_path = socket_path

    async def send(self, request: Request) -> Response:
        reader, writer = await asyncio.open_unix_connection(self.socket_path)
        try:
            writer.write(request.to_json().encode() + b"\n")
            await writer.drain()

            line = await reader.readline()
            return Response.from_json(line.decode())
        finally:
            writer.close()
            await writer.wait_closed()

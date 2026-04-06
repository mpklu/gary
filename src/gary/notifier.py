"""macOS notification delivery via osascript."""

from __future__ import annotations

import asyncio

import structlog

log = structlog.get_logger(__name__)


def _escape(text: str, max_len: int = 200) -> str:
    """Escape special characters for AppleScript strings and cap length."""
    text = text[:max_len]
    text = text.replace("\\", "\\\\").replace('"', '\\"')
    text = text.replace("\n", " ").replace("\r", " ")
    return text


async def send_notification(title: str, body: str) -> bool:
    """Send a macOS notification using osascript.

    Args:
        title: Notification subtitle (displayed under "Gary").
        body: Notification body text.

    Returns:
        True on success, False on failure.
    """
    escaped_title = _escape(title)
    escaped_body = _escape(body)
    script = (
        f'display notification "{escaped_body}" '
        f'with title "Gary" subtitle "{escaped_title}"'
    )

    try:
        proc = await asyncio.create_subprocess_exec(
            "osascript", "-e", script,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()

        if proc.returncode == 0:
            log.info("notification_sent", title=title)
            return True
        else:
            log.error(
                "notification_failed",
                title=title,
                returncode=proc.returncode,
                stderr=stderr.decode().strip(),
            )
            return False
    except Exception:
        log.exception("notification_error", title=title)
        return False

"""Tests for notifier and scheduler modules."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ── Notifier tests ──────────────────────────────────────────────────


async def test_send_macos_notification():
    """send_notification calls osascript with the correct AppleScript."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"")
    mock_proc.returncode = 0

    with patch("gary.notifier.asyncio") as mock_asyncio:
        mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)
        mock_asyncio.subprocess = asyncio.subprocess

        from gary.notifier import send_notification

        result = await send_notification("Test Title", "Test Body")

    assert result is True
    mock_asyncio.create_subprocess_exec.assert_called_once()
    call_args = mock_asyncio.create_subprocess_exec.call_args
    assert call_args[0][0] == "osascript"
    assert call_args[0][1] == "-e"
    script = call_args[0][2]
    assert 'display notification "Test Body"' in script
    assert 'with title "Gary"' in script
    assert 'subtitle "Test Title"' in script


async def test_send_notification_escapes_quotes():
    """send_notification escapes double quotes and backslashes."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"")
    mock_proc.returncode = 0

    with patch("gary.notifier.asyncio") as mock_asyncio:
        mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)
        mock_asyncio.subprocess = asyncio.subprocess

        from gary.notifier import send_notification

        await send_notification('Say "hello"', 'Path: C:\\Users')

    script = mock_asyncio.create_subprocess_exec.call_args[0][2]
    assert r'Say \"hello\"' in script
    assert r"C:\\Users" in script


async def test_send_notification_returns_false_on_failure():
    """send_notification returns False when osascript fails."""
    mock_proc = AsyncMock()
    mock_proc.communicate.return_value = (b"", b"error msg")
    mock_proc.returncode = 1

    with patch("gary.notifier.asyncio") as mock_asyncio:
        mock_asyncio.create_subprocess_exec = AsyncMock(return_value=mock_proc)
        mock_asyncio.subprocess = asyncio.subprocess

        from gary.notifier import send_notification

        result = await send_notification("Fail", "Body")

    assert result is False


# ── Scheduler tests ─────────────────────────────────────────────────


async def test_schedule_manager_registers_job():
    """ScheduleManager.add_reminder registers a job and list_pending shows it."""
    from gary.scheduler import ScheduleManager

    manager = ScheduleManager()
    await manager.start()
    try:
        fire_time = (
            datetime.now(timezone.utc) + timedelta(hours=1)
        ).isoformat()

        job_id = await manager.add_reminder(
            schedule_id="abc123",
            entry_title="Doctor Appointment",
            fire_time_iso=fire_time,
            body="Don't forget your appointment!",
        )

        assert job_id == "reminder_abc123"
        pending = await manager.list_pending()
        assert len(pending) == 1
        assert pending[0]["id"] == "reminder_abc123"
    finally:
        await manager.stop()


async def test_schedule_manager_removes_job():
    """ScheduleManager.remove_reminder removes a scheduled job."""
    from gary.scheduler import ScheduleManager

    manager = ScheduleManager()
    await manager.start()
    try:
        fire_time = (
            datetime.now(timezone.utc) + timedelta(hours=1)
        ).isoformat()

        job_id = await manager.add_reminder(
            schedule_id="xyz789",
            entry_title="Meeting",
            fire_time_iso=fire_time,
        )

        removed = await manager.remove_reminder(job_id)
        assert removed is True

        pending = await manager.list_pending()
        assert len(pending) == 0
    finally:
        await manager.stop()


async def test_schedule_manager_remove_nonexistent():
    """ScheduleManager.remove_reminder returns False for unknown job_id."""
    from gary.scheduler import ScheduleManager

    manager = ScheduleManager()
    await manager.start()
    try:
        removed = await manager.remove_reminder("reminder_nonexistent")
        assert removed is False
    finally:
        await manager.stop()

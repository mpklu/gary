"""APScheduler v4 wrapper for scheduling reminders."""

from __future__ import annotations

from datetime import datetime

import structlog
from apscheduler import AsyncScheduler
from apscheduler.triggers.date import DateTrigger

from gary.notifier import send_notification

log = structlog.get_logger(__name__)


class ScheduleManager:
    """Manages scheduled reminder notifications via APScheduler v4."""

    def __init__(self) -> None:
        self._scheduler: AsyncScheduler | None = None
        self._jobs: dict[str, str] = {}  # job_id -> schedule_id mapping

    async def start(self) -> None:
        """Create and start the async scheduler."""
        self._scheduler = AsyncScheduler()
        await self._scheduler.__aenter__()
        await self._scheduler.start_in_background()
        log.info("scheduler_started")

    async def stop(self) -> None:
        """Stop the scheduler and clean up."""
        if self._scheduler is not None:
            await self._scheduler.__aexit__(None, None, None)
            self._scheduler = None
            self._jobs.clear()
            log.info("scheduler_stopped")

    async def add_reminder(
        self,
        schedule_id: str,
        entry_title: str,
        fire_time_iso: str,
        body: str = "",
    ) -> str:
        """Schedule a reminder notification.

        Args:
            schedule_id: Unique identifier for this schedule.
            entry_title: Title of the entry (used as notification subtitle).
            fire_time_iso: ISO 8601 datetime string for when to fire.
            body: Optional notification body text.

        Returns:
            Job ID string in the form "reminder_{schedule_id}".
        """
        if self._scheduler is None:
            raise RuntimeError("Scheduler not started")

        job_id = f"reminder_{schedule_id}"
        fire_time = datetime.fromisoformat(fire_time_iso)
        trigger = DateTrigger(run_time=fire_time)

        notification_body = body or entry_title

        schedule_id_result = await self._scheduler.add_schedule(
            send_notification,
            trigger,
            id=job_id,
            kwargs={"title": entry_title, "body": notification_body},
        )

        self._jobs[job_id] = schedule_id_result
        log.info(
            "reminder_added",
            job_id=job_id,
            fire_time=fire_time_iso,
            entry_title=entry_title,
        )
        return job_id

    async def remove_reminder(self, job_id: str) -> bool:
        """Remove a scheduled reminder.

        Args:
            job_id: The job ID returned by add_reminder.

        Returns:
            True if removed, False if not found.
        """
        if self._scheduler is None:
            raise RuntimeError("Scheduler not started")

        if job_id not in self._jobs:
            log.warning("reminder_not_found", job_id=job_id)
            return False

        try:
            await self._scheduler.remove_schedule(job_id)
        except Exception:
            log.exception("reminder_remove_error", job_id=job_id)
            return False

        del self._jobs[job_id]
        log.info("reminder_removed", job_id=job_id)
        return True

    async def list_pending(self) -> list[dict]:
        """List all pending scheduled reminders.

        Returns:
            List of dicts with schedule metadata.
        """
        if self._scheduler is None:
            return []

        schedules = await self._scheduler.get_schedules()
        result = []
        for sched in schedules:
            result.append({
                "id": sched.id,
                "task_id": sched.task_id,
                "next_fire_time": (
                    sched.next_fire_time.isoformat()
                    if sched.next_fire_time
                    else None
                ),
                "kwargs": dict(sched.kwargs) if sched.kwargs else {},
            })
        return result

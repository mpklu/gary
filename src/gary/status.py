"""Status report generator for the Gary daemon."""

from __future__ import annotations

import os
from datetime import datetime

from gary.db import DB_PATH, execute
from gary.metrics import MetricsTracker

import aiosqlite


async def generate_status(
    conn: aiosqlite.Connection,
    metrics: MetricsTracker,
    pid: int,
    start_time: datetime,
) -> str:
    """Generate a formatted status report for the daemon.

    Args:
        conn: An open database connection.
        metrics: The daemon's metrics tracker.
        pid: The daemon process ID.
        start_time: When the daemon was started.

    Returns:
        A formatted text report string.
    """
    # Query counts from DB
    entry_rows = await execute(conn, "SELECT COUNT(*) AS cnt FROM entries")
    entry_count = entry_rows[0]["cnt"]

    schedule_rows = await execute(conn, "SELECT COUNT(*) AS cnt FROM schedules")
    schedule_count = schedule_rows[0]["cnt"]

    rule_rows = await execute(
        conn, "SELECT COUNT(*) AS cnt FROM rules WHERE active = 1"
    )
    rule_count = rule_rows[0]["cnt"]

    # DB file size
    try:
        db_size_bytes = os.path.getsize(DB_PATH)
        if db_size_bytes < 1024:
            db_size = f"{db_size_bytes} B"
        elif db_size_bytes < 1024 * 1024:
            db_size = f"{db_size_bytes / 1024:.1f} KB"
        else:
            db_size = f"{db_size_bytes / (1024 * 1024):.1f} MB"
    except OSError:
        db_size = "unknown"

    # Uptime
    uptime = datetime.now() - start_time
    hours, remainder = divmod(int(uptime.total_seconds()), 3600)
    minutes, seconds = divmod(remainder, 60)
    uptime_str = f"{hours}h {minutes}m {seconds}s"

    # Metrics summary
    ms = metrics.summary()

    lines = [
        "Gary Daemon Status",
        "=" * 40,
        f"PID:              {pid}",
        f"Uptime:           {uptime_str}",
        f"DB size:          {db_size}",
        "",
        "Database",
        "-" * 40,
        f"Entries:          {entry_count}",
        f"Schedules:        {schedule_count}",
        f"Active rules:     {rule_count}",
        "",
        "LLM Metrics",
        "-" * 40,
        f"Classifications:  {ms['total_classifications']}",
        f"Fallback rate:    {ms['fallback_rate']:.1%}",
        f"Extractions:      {ms['total_extractions']}",
        f"Success rate:     {ms['extraction_success_rate']:.1%}",
        f"Retry rate:       {ms['extraction_retry_rate']:.1%}",
    ]

    return "\n".join(lines)

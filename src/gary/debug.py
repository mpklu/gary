"""Debug and diagnostic tools for Gary."""

from __future__ import annotations

import json
import platform
import re
import tarfile
import tempfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

from gary import __version__

GARY_DIR = Path.home() / ".gary"
LOG_FILE = GARY_DIR / "logs" / "daemon.log"

_ARCHITECTURE_OVERVIEW = (
    "Gary is a privacy-first personal assistant CLI+daemon. "
    "Components: asyncio daemon, Unix socket IPC, SQLCipher DB, "
    "ollama LLM, skill router, APScheduler."
)

_ANALYZE_MD = f"""\
# Gary Debug Bundle — Analysis Prompt

## Architecture Overview

{_ARCHITECTURE_OVERVIEW}

## Log Format Reference

Logs use structlog JSON format, one JSON object per line.
Each line contains at minimum: `"level"`, `"timestamp"`, `"event"` fields.
Additional context fields vary by component.

## Common Failure Patterns Checklist

- [ ] Daemon failed to start (socket already in use, port conflict)
- [ ] SQLCipher DB locked or corrupted (encryption key mismatch)
- [ ] Ollama LLM unreachable (connection refused on localhost:11434)
- [ ] Skill router classification failure (low confidence, fallback to note)
- [ ] APScheduler job missed or errored (job store stale)
- [ ] IPC socket permission denied or missing
- [ ] Keychain access denied (keyring backend unavailable)

## Questions to Answer

1. What failed?
2. Why did it fail?
3. What should be changed to fix it?
"""


async def analyze_logs(llm: object | None = None) -> str:
    """Read recent daemon logs and produce a plain-English diagnosis.

    Args:
        llm: An OllamaClient instance, or None for a simple summary.

    Returns:
        Formatted diagnostic text.
    """
    if not LOG_FILE.exists():
        return "No log file found at " + str(LOG_FILE)

    lines = LOG_FILE.read_text(encoding="utf-8").splitlines()
    recent = lines[-200:] if len(lines) > 200 else lines

    if llm is not None:
        log_content = "\n".join(recent)
        prompt = (
            "You are a systems debugger. Analyze the following Gary daemon logs "
            "and provide a plain-English diagnosis of any problems, their likely "
            "causes, and suggested fixes."
        )
        result = await llm.query(prompt, log_content)  # type: ignore[union-attr]
        return result

    # No LLM — count ERROR/WARNING levels
    counts: Counter[str] = Counter()
    for line in recent:
        try:
            obj = json.loads(line)
            level = obj.get("level", "unknown").upper()
        except (json.JSONDecodeError, AttributeError):
            # Fall back to regex for non-JSON lines
            m = re.search(r'"level"\s*:\s*"(\w+)"', line)
            level = m.group(1).upper() if m else "UNKNOWN"
        if level in ("ERROR", "WARNING"):
            counts[level] += 1

    total = len(recent)
    parts = [f"Analyzed {total} recent log lines."]
    if counts:
        for lvl in ("ERROR", "WARNING"):
            if counts[lvl]:
                parts.append(f"  {lvl}: {counts[lvl]}")
    else:
        parts.append("  No errors or warnings found.")
    return "\n".join(parts)


def export_debug_bundle(output_dir: str | None = None) -> str:
    """Create a diagnostic bundle tarball.

    Args:
        output_dir: Directory to write the tarball. Defaults to a temp directory.

    Returns:
        Absolute path to the created .tar.gz file.
    """
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    tarball_name = f"gary-debug-{today}.tar.gz"

    if output_dir is None:
        dest = Path(tempfile.mkdtemp())
    else:
        dest = Path(output_dir)
        dest.mkdir(parents=True, exist_ok=True)

    tarball_path = dest / tarball_name

    # Build bundle contents in a temporary staging directory
    with tempfile.TemporaryDirectory() as staging:
        stage = Path(staging)

        # --- logs/ ---
        logs_dir = stage / "logs"
        logs_dir.mkdir()
        if LOG_FILE.exists():
            cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
            kept: list[str] = []
            for line in LOG_FILE.read_text(encoding="utf-8").splitlines():
                try:
                    obj = json.loads(line)
                except (json.JSONDecodeError, AttributeError):
                    continue
                level = obj.get("level", "").upper()
                if level not in ("ERROR", "WARNING", "INFO"):
                    continue
                # Check timestamp
                ts_str = obj.get("timestamp", "")
                try:
                    ts = datetime.fromisoformat(ts_str)
                    if ts.tzinfo is None:
                        ts = ts.replace(tzinfo=timezone.utc)
                    if ts < cutoff:
                        continue
                except (ValueError, TypeError):
                    pass  # keep lines with unparseable timestamps
                # Redact entry content: remove 'content'/'text'/'body' fields
                for key in ("content", "text", "body"):
                    obj.pop(key, None)
                kept.append(json.dumps(obj))
            (logs_dir / "daemon.log").write_text(
                "\n".join(kept) + "\n" if kept else "", encoding="utf-8"
            )
        else:
            (logs_dir / "daemon.log").write_text(
                "# No daemon.log found\n", encoding="utf-8"
            )

        # --- config.yaml ---
        config_path = GARY_DIR / "config.yaml"
        if config_path.exists():
            (stage / "config.yaml").write_text(
                config_path.read_text(encoding="utf-8"), encoding="utf-8"
            )
        else:
            (stage / "config.yaml").write_text(
                "# No config.yaml found\n", encoding="utf-8"
            )

        # --- system_info.txt ---
        info_lines = [
            f"gary_version: {__version__}",
            f"python_version: {platform.python_version()}",
            f"platform: {platform.platform()}",
            f"machine: {platform.machine()}",
            f"generated: {datetime.now(timezone.utc).isoformat()}",
        ]
        (stage / "system_info.txt").write_text(
            "\n".join(info_lines) + "\n", encoding="utf-8"
        )

        # --- ANALYZE.md ---
        (stage / "ANALYZE.md").write_text(_ANALYZE_MD, encoding="utf-8")

        # --- Create tarball ---
        with tarfile.open(tarball_path, "w:gz") as tar:
            for item in stage.iterdir():
                tar.add(str(item), arcname=item.name)

    return str(tarball_path)

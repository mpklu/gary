"""Tests for gary.debug module."""

from __future__ import annotations

import json
import tarfile
from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture()
def fake_log_dir(tmp_path: Path):
    """Create a fake ~/.gary/logs directory with a sample daemon.log."""
    logs_dir = tmp_path / ".gary" / "logs"
    logs_dir.mkdir(parents=True)
    return logs_dir


def _write_log_lines(log_file: Path, lines: list[dict]) -> None:
    """Write a list of dicts as JSON lines to a log file."""
    log_file.write_text(
        "\n".join(json.dumps(obj) for obj in lines) + "\n",
        encoding="utf-8",
    )


@pytest.mark.asyncio
async def test_analyze_logs_without_llm(fake_log_dir: Path):
    """analyze_logs with no LLM should report ERROR/WARNING counts."""
    log_file = fake_log_dir / "daemon.log"
    lines = [
        {"level": "info", "timestamp": "2026-04-03T10:00:00Z", "event": "started"},
        {"level": "error", "timestamp": "2026-04-03T10:01:00Z", "event": "db failure"},
        {"level": "error", "timestamp": "2026-04-03T10:02:00Z", "event": "ipc timeout"},
        {"level": "warning", "timestamp": "2026-04-03T10:03:00Z", "event": "slow query"},
        {"level": "info", "timestamp": "2026-04-03T10:04:00Z", "event": "ok"},
    ]
    _write_log_lines(log_file, lines)

    with patch("gary.debug.LOG_FILE", log_file):
        from gary.debug import analyze_logs

        result = await analyze_logs(llm=None)

    assert "5" in result  # 5 lines analyzed
    assert "ERROR: 2" in result
    assert "WARNING: 1" in result


@pytest.mark.asyncio
async def test_analyze_logs_no_file(tmp_path: Path):
    """analyze_logs returns a message when no log file exists."""
    missing = tmp_path / "nonexistent.log"
    with patch("gary.debug.LOG_FILE", missing):
        from gary.debug import analyze_logs

        result = await analyze_logs(llm=None)

    assert "No log file found" in result


def test_export_creates_tarball(tmp_path: Path, fake_log_dir: Path):
    """export_debug_bundle creates a .tar.gz containing ANALYZE.md."""
    log_file = fake_log_dir / "daemon.log"
    lines = [
        {"level": "error", "timestamp": "2026-04-03T12:00:00Z", "event": "crash"},
        {"level": "info", "timestamp": "2026-04-03T12:01:00Z", "event": "restart"},
    ]
    _write_log_lines(log_file, lines)

    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("gary.debug.LOG_FILE", log_file),
        patch("gary.debug.GARY_DIR", fake_log_dir.parent),
    ):
        from gary.debug import export_debug_bundle

        path = export_debug_bundle(output_dir=str(output))

    assert path.endswith(".tar.gz")
    assert Path(path).exists()

    # Verify contents
    with tarfile.open(path, "r:gz") as tar:
        names = tar.getnames()
        assert "ANALYZE.md" in names
        assert "system_info.txt" in names
        assert "config.yaml" in names
        # logs dir may appear as "logs" or "logs/daemon.log"
        assert any("daemon.log" in n for n in names)

        # Verify ANALYZE.md content
        member = tar.extractfile("ANALYZE.md")
        assert member is not None
        content = member.read().decode("utf-8")
        assert "Gary is a privacy-first" in content
        assert "Questions to Answer" in content


def test_export_no_logs(tmp_path: Path):
    """export_debug_bundle works even when there are no logs."""
    gary_dir = tmp_path / ".gary"
    gary_dir.mkdir()

    output = tmp_path / "output"
    output.mkdir()

    with (
        patch("gary.debug.LOG_FILE", gary_dir / "logs" / "daemon.log"),
        patch("gary.debug.GARY_DIR", gary_dir),
    ):
        from gary.debug import export_debug_bundle

        path = export_debug_bundle(output_dir=str(output))

    assert Path(path).exists()
    with tarfile.open(path, "r:gz") as tar:
        names = tar.getnames()
        assert "ANALYZE.md" in names

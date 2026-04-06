"""Tests for gary.backup — age-encrypted backup and restore pipeline."""

from __future__ import annotations

import asyncio
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from gary.backup import create_backup, list_backups, verify_backup


@pytest.mark.asyncio
async def test_create_backup_produces_age_file(tmp_gary_dir, mock_keychain):
    """create_backup should produce a .age file when _age_encrypt is mocked."""
    from gary.db import get_connection, init_db

    # Set up a real (temp) database with the schema
    conn = await get_connection()
    await init_db(conn)
    await conn.execute(
        "INSERT INTO config (key, value) VALUES (?, ?)", ("test_key", "test_value")
    )
    await conn.commit()
    await conn.close()

    # Put a fake age public key in the mock keychain
    from gary.keychain import set_secret

    set_secret("age_public_key", "age1fakerecipientkey")

    backup_dir = tmp_gary_dir / "backups"

    # Mock _age_encrypt to just write the raw data to the output path
    async def fake_age_encrypt(data: bytes, public_key: str, output_path: str) -> None:
        Path(output_path).write_bytes(data)

    with patch("gary.backup._age_encrypt", side_effect=fake_age_encrypt):
        result = await create_backup(str(backup_dir))

    assert result is not None
    result_path = Path(result)
    assert result_path.exists()
    assert result_path.suffix == ".age"
    assert result_path.name.startswith("gary-backup-")

    # Verify the backup contains SQL from iterdump
    content = result_path.read_text(encoding="utf-8")
    assert "CREATE TABLE" in content or "INSERT" in content


@pytest.mark.asyncio
async def test_create_backup_returns_none_without_public_key(tmp_gary_dir, mock_keychain):
    """create_backup should return None when no age public key is in keychain."""
    from gary.db import get_connection, init_db

    conn = await get_connection()
    await init_db(conn)
    await conn.close()

    result = await create_backup(str(tmp_gary_dir / "backups"))
    assert result is None


def test_list_backups(tmp_path):
    """list_backups should return .age files newest-first, ignoring non-.age."""
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()

    # Create fake backup files with different timestamps in their names
    files = [
        "gary-backup-20260101T000000Z.age",
        "gary-backup-20260103T000000Z.age",
        "gary-backup-20260102T000000Z.age",
    ]
    for f in files:
        (backup_dir / f).write_text("fake")

    # Create a non-.age file that should be ignored
    (backup_dir / "gary-backup-20260104T000000Z.sql").write_text("not a backup")
    (backup_dir / "random.age").write_text("not matching pattern")

    result = list_backups(str(backup_dir))

    assert len(result) == 3
    # Newest first
    assert result[0].name == "gary-backup-20260103T000000Z.age"
    assert result[1].name == "gary-backup-20260102T000000Z.age"
    assert result[2].name == "gary-backup-20260101T000000Z.age"


def test_list_backups_empty_dir(tmp_path):
    """list_backups on an empty directory returns an empty list."""
    backup_dir = tmp_path / "backups"
    backup_dir.mkdir()
    assert list_backups(str(backup_dir)) == []


def test_list_backups_missing_dir(tmp_path):
    """list_backups on a non-existent directory returns an empty list."""
    assert list_backups(str(tmp_path / "nope")) == []


@pytest.mark.asyncio
async def test_verify_backup_valid(mock_keychain):
    """verify_backup should return valid=True for a valid backup."""
    from gary.keychain import set_secret

    # Set up a fake age identity path
    set_secret("age_identity_path", "/fake/identity/path")

    # Create a valid SQL dump with tables and entries
    sql_dump = """
    CREATE TABLE config (key TEXT PRIMARY KEY, value TEXT);
    CREATE TABLE entries (id INTEGER PRIMARY KEY, text TEXT);
    INSERT INTO config (key, value) VALUES ('test_key', 'test_value');
    INSERT INTO entries (id, text) VALUES (1, 'entry 1');
    INSERT INTO entries (id, text) VALUES (2, 'entry 2');
    """

    # Mock the age decrypt subprocess to return our SQL dump
    async def fake_age_decrypt(*args, **kwargs):
        class FakeProcess:
            returncode = 0

            async def communicate(self):
                return (sql_dump.encode("utf-8"), b"")

        return FakeProcess()

    with patch(
        "asyncio.create_subprocess_exec", side_effect=fake_age_decrypt
    ):
        result = await verify_backup("/fake/backup.age")

    assert result["valid"] is True
    assert "config" in result["tables"]
    assert "entries" in result["tables"]
    assert result["entry_count"] == 2  # 2 INSERT INTO entries statements
    assert result["error"] is None

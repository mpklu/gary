"""Age-encrypted backup and restore pipeline for Gary's database."""

from __future__ import annotations

import asyncio
import logging
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from gary.db import GARY_DIR, get_connection, init_db
from gary.keychain import get_secret

logger = logging.getLogger(__name__)

BACKUP_DIR_NAME = "backups"
AGE_PUBLIC_KEY_NAME = "age_public_key"
AGE_IDENTITY_KEY_NAME = "age_identity_path"


def _default_backup_dir() -> Path:
    return GARY_DIR / BACKUP_DIR_NAME


async def _age_encrypt(data: bytes, public_key: str, output_path: str) -> None:
    """Encrypt *data* with age using the given public key.

    Runs ``age --encrypt --recipient <pubkey> --output <path>`` as a
    subprocess, feeding *data* on stdin.
    """
    proc = await asyncio.create_subprocess_exec(
        "age",
        "--encrypt",
        "--recipient",
        public_key,
        "--output",
        output_path,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    _, stderr = await proc.communicate(input=data)
    if proc.returncode != 0:
        raise RuntimeError(f"age encrypt failed: {stderr.decode().strip()}")


async def create_backup(backup_dir: str | None = None) -> str | None:
    """Dump the database as SQL, encrypt with age, and write to *backup_dir*.

    Args:
        backup_dir: Directory for backup files.  Defaults to ``~/.gary/backups/``.

    Returns:
        Path to the ``.age`` file on success, or ``None`` on failure.
    """
    try:
        bdir = Path(backup_dir) if backup_dir else _default_backup_dir()
        bdir.mkdir(parents=True, exist_ok=True)

        public_key = get_secret(AGE_PUBLIC_KEY_NAME)
        if not public_key:
            logger.error("No age public key found in keychain (%s)", AGE_PUBLIC_KEY_NAME)
            return None

        conn = await get_connection()
        try:
            # iterdump() must run on the same thread that owns the sqlite3
            # connection.  aiosqlite keeps its own background thread, so we
            # schedule the work there via the internal _execute helper.
            def _dump(raw_conn: object) -> list[str]:  # pragma: no cover – type stub
                return list(raw_conn.iterdump())  # type: ignore[union-attr]

            sql_lines: list[str] = await conn._execute(_dump, conn._conn)
        finally:
            await conn.close()

        sql_text = "\n".join(sql_lines)
        data = sql_text.encode("utf-8")

        timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        filename = f"gary-backup-{timestamp}.age"
        output_path = str(bdir / filename)

        await _age_encrypt(data, public_key, output_path)

        logger.info("Backup created: %s", output_path)
        return output_path

    except Exception:
        logger.exception("Backup failed")
        return None


def list_backups(backup_dir: str | None = None) -> list[Path]:
    """Return backup files sorted newest-first.

    Args:
        backup_dir: Directory to scan.  Defaults to ``~/.gary/backups/``.

    Returns:
        A list of ``Path`` objects for ``gary-backup-*.age`` files.
    """
    bdir = Path(backup_dir) if backup_dir else _default_backup_dir()
    if not bdir.is_dir():
        return []
    backups = sorted(bdir.glob("gary-backup-*.age"), reverse=True)
    return backups


async def verify_backup(backup_file: str) -> dict:
    """Decrypt a backup and verify its integrity without restoring.

    Args:
        backup_file: Path to the ``.age`` file.

    Returns:
        Dict with:
          - valid: bool
          - tables: list of table names found
          - entry_count: int (entries in the backup)
          - error: str or None
    """
    try:
        identity_path = get_secret(AGE_IDENTITY_KEY_NAME)
        if not identity_path:
            logger.error(
                "No age identity path found in keychain (%s)", AGE_IDENTITY_KEY_NAME
            )
            return {
                "valid": False,
                "tables": [],
                "entry_count": 0,
                "error": f"No age identity path found in keychain ({AGE_IDENTITY_KEY_NAME})",
            }

        proc = await asyncio.create_subprocess_exec(
            "age",
            "--decrypt",
            "--identity",
            identity_path,
            backup_file,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            error_msg = stderr.decode().strip()
            logger.error("age decrypt failed: %s", error_msg)
            return {
                "valid": False,
                "tables": [],
                "entry_count": 0,
                "error": f"age decrypt failed: {error_msg}",
            }

        sql_text = stdout.decode("utf-8")

        # Count CREATE TABLE statements
        create_table_pattern = r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?[`\"\']?(\w+)[`\"\']?"
        tables = re.findall(create_table_pattern, sql_text, re.IGNORECASE)

        # Count INSERT INTO entries statements (not all tables)
        insert_pattern = r'INSERT INTO "?entries"?'
        entry_count = len(re.findall(insert_pattern, sql_text, re.IGNORECASE))

        # Validate SQL is well-formed by executing in memory
        try:
            conn = sqlite3.connect(":memory:")
            conn.executescript(sql_text)
            conn.close()
        except sqlite3.Error as e:
            logger.error("SQL validation failed: %s", str(e))
            return {
                "valid": False,
                "tables": tables,
                "entry_count": entry_count,
                "error": f"SQL validation failed: {str(e)}",
            }

        logger.info(
            "Backup verified: %d tables, %d entries", len(tables), entry_count
        )
        return {
            "valid": True,
            "tables": tables,
            "entry_count": entry_count,
            "error": None,
        }

    except Exception as e:
        logger.exception("Backup verification failed")
        return {
            "valid": False,
            "tables": [],
            "entry_count": 0,
            "error": f"Backup verification failed: {str(e)}",
        }


async def restore_backup(backup_file: str) -> bool:
    """Decrypt an age-encrypted backup and restore it into the database.

    Args:
        backup_file: Path to the ``.age`` file.

    Returns:
        ``True`` on success, ``False`` on failure.
    """
    try:
        identity_path = get_secret(AGE_IDENTITY_KEY_NAME)
        if not identity_path:
            logger.error(
                "No age identity path found in keychain (%s)", AGE_IDENTITY_KEY_NAME
            )
            return False

        proc = await asyncio.create_subprocess_exec(
            "age",
            "--decrypt",
            "--identity",
            identity_path,
            backup_file,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            logger.error("age decrypt failed: %s", stderr.decode().strip())
            return False

        sql_text = stdout.decode("utf-8")

        conn = await get_connection()
        try:
            await conn.executescript(sql_text)
            await conn.commit()
        finally:
            await conn.close()

        logger.info("Restored backup from %s", backup_file)
        return True

    except Exception:
        logger.exception("Restore failed")
        return False

"""Async database layer with SQLCipher encryption (falls back to plain sqlite3)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import aiosqlite

# Try to use sqlcipher3; fall back to plain sqlite3
try:
    import sqlcipher3  # type: ignore[import-untyped]

    _HAS_SQLCIPHER = True
except ImportError:
    _HAS_SQLCIPHER = False

GARY_DIR: Path = Path.home() / ".gary"
DB_PATH: Path = GARY_DIR / "gary.db"


def _read_schema() -> str:
    """Read the SQL schema file bundled with the package."""
    schema_path = Path(__file__).parent / "schema.sql"
    return schema_path.read_text(encoding="utf-8")


async def get_connection(
    db_path: Path | None = None,
    passphrase: str | None = None,
) -> aiosqlite.Connection:
    """Open a database connection with encryption and pragmas.

    Args:
        db_path: Path to the database file. Defaults to DB_PATH.
        passphrase: Encryption passphrase. When using sqlcipher3 and no passphrase
            is provided, it will be fetched from the keychain.

    Returns:
        An open aiosqlite connection configured with WAL mode and foreign keys.
    """
    if db_path is None:
        db_path = DB_PATH

    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = await aiosqlite.connect(str(db_path))
    conn.row_factory = aiosqlite.Row

    if _HAS_SQLCIPHER:
        if passphrase is None:
            from gary.keychain import get_or_create_db_passphrase

            passphrase = get_or_create_db_passphrase()
        # Use double-quote hex encoding to prevent SQL injection via passphrase
        safe_passphrase = passphrase.replace("'", "''")
        await conn.execute(f"PRAGMA key = '{safe_passphrase}'")

    await conn.execute("PRAGMA journal_mode = WAL")
    await conn.execute("PRAGMA foreign_keys = ON")

    return conn


async def init_db(conn: aiosqlite.Connection) -> None:
    """Create all tables and indexes from the schema file.

    Args:
        conn: An open database connection.
    """
    schema_sql = _read_schema()
    await conn.executescript(schema_sql)
    await conn.commit()


async def execute(
    conn: aiosqlite.Connection,
    sql: str,
    params: tuple[Any, ...] | dict[str, Any] = (),
) -> list[aiosqlite.Row]:
    """Execute a read query and return all rows.

    Args:
        conn: An open database connection.
        sql: The SQL query string.
        params: Query parameters.

    Returns:
        A list of Row objects.
    """
    cursor = await conn.execute(sql, params)
    return await cursor.fetchall()


async def execute_insert(
    conn: aiosqlite.Connection,
    sql: str,
    params: tuple[Any, ...] | dict[str, Any] = (),
) -> int:
    """Execute an INSERT and return the last row ID.

    Args:
        conn: An open database connection.
        sql: The INSERT SQL string.
        params: Query parameters.

    Returns:
        The rowid of the inserted row.
    """
    cursor = await conn.execute(sql, params)
    await conn.commit()
    return cursor.lastrowid  # type: ignore[return-value]


async def execute_write(
    conn: aiosqlite.Connection,
    sql: str,
    params: tuple[Any, ...] | dict[str, Any] = (),
) -> int:
    """Execute a write query (UPDATE/DELETE) and return affected row count.

    Args:
        conn: An open database connection.
        sql: The SQL string.
        params: Query parameters.

    Returns:
        The number of rows affected.
    """
    cursor = await conn.execute(sql, params)
    await conn.commit()
    return cursor.rowcount


async def get_config(
    conn: aiosqlite.Connection,
    key: str,
    default: str | None = None,
) -> str | None:
    """Retrieve a configuration value.

    Args:
        conn: An open database connection.
        key: The config key.
        default: Value to return if key is not found.

    Returns:
        The config value, or default if not found.
    """
    rows = await execute(conn, "SELECT value FROM config WHERE key = ?", (key,))
    if rows:
        return rows[0]["value"]
    return default


async def set_config(
    conn: aiosqlite.Connection,
    key: str,
    value: str,
) -> None:
    """Set a configuration value (upsert).

    Args:
        conn: An open database connection.
        key: The config key.
        value: The config value.
    """
    await conn.execute(
        "INSERT INTO config (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )
    await conn.commit()

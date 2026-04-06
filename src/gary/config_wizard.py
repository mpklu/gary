"""Interactive configuration wizard for Gary."""

from __future__ import annotations

import asyncio
from pathlib import Path

import click
import yaml

from gary import db

# Config keys and their defaults
CONFIG_DEFAULTS: dict[str, str] = {
    "personality_name": "Gary",
    "remind_before": "3d",
    "proactive_suggestions": "true",
    "log_level": "INFO",
    "backup_schedule": "0 3 * * *",
    "backup_directory": str(Path.home() / ".gary" / "backups"),
    "ollama_model": "llama3",
}

# Keys that should not be exported (secrets, internal state)
SECRET_KEYS: set[str] = {"db_passphrase", "age_public_key", "age_identity_path"}


async def _get_all_config(conn) -> dict[str, str]:
    """Read all config rows into a dict."""
    rows = await db.execute(conn, "SELECT key, value FROM config ORDER BY key")
    return {row["key"]: row["value"] for row in rows}


def _run_async(coro):
    """Run an async coroutine synchronously."""
    return asyncio.run(coro)


def run_config_wizard() -> None:
    """Interactive wizard that walks through all settings."""
    click.echo("=" * 50)
    click.echo("  Gary Configuration Wizard")
    click.echo("=" * 50)
    click.echo()

    async def _wizard():
        conn = await db.get_connection()
        try:
            await db.init_db(conn)

            # ── Identity ──────────────────────────────────────
            click.echo("[1/4] Identity")
            click.echo("-" * 30)
            current_name = await db.get_config(conn, "personality_name", "Gary")
            name = click.prompt(
                "  Personality name", default=current_name, show_default=True
            )
            await db.set_config(conn, "personality_name", name)
            click.echo()

            # ── Reminders ─────────────────────────────────────
            click.echo("[2/4] Reminders")
            click.echo("-" * 30)
            current_remind = await db.get_config(conn, "remind_before", "3d")
            remind_before = click.prompt(
                "  Default remind_before", default=current_remind, show_default=True
            )
            await db.set_config(conn, "remind_before", remind_before)

            current_proactive = await db.get_config(
                conn, "proactive_suggestions", "true"
            )
            proactive = click.confirm(
                "  Enable proactive suggestions?",
                default=current_proactive == "true",
            )
            await db.set_config(conn, "proactive_suggestions", str(proactive).lower())
            click.echo()

            # ── Logging ───────────────────────────────────────
            click.echo("[3/4] Logging")
            click.echo("-" * 30)
            current_level = await db.get_config(conn, "log_level", "INFO")
            log_level = click.prompt(
                "  Log level",
                default=current_level,
                show_default=True,
                type=click.Choice(
                    ["DEBUG", "INFO", "WARNING", "ERROR"], case_sensitive=False
                ),
            )
            await db.set_config(conn, "log_level", log_level.upper())
            click.echo()

            # ── Backup ────────────────────────────────────────
            click.echo("[4/4] Backup")
            click.echo("-" * 30)
            current_schedule = await db.get_config(
                conn, "backup_schedule", "0 3 * * *"
            )
            schedule = click.prompt(
                "  Backup cron schedule",
                default=current_schedule,
                show_default=True,
            )
            await db.set_config(conn, "backup_schedule", schedule)

            current_dir = await db.get_config(
                conn,
                "backup_directory",
                str(Path.home() / ".gary" / "backups"),
            )
            backup_dir = click.prompt(
                "  Backup directory", default=current_dir, show_default=True
            )
            await db.set_config(conn, "backup_directory", backup_dir)
            click.echo()

            click.echo("Configuration saved!")
        finally:
            await conn.close()

    _run_async(_wizard())


def show_config() -> None:
    """Print all current config values."""

    async def _show():
        conn = await db.get_connection()
        try:
            await db.init_db(conn)
            config = await _get_all_config(conn)

            if not config:
                click.echo("No configuration values set.")
                return

            click.echo("Current configuration:")
            click.echo("-" * 40)
            for key in sorted(config):
                if key not in SECRET_KEYS:
                    click.echo(f"  {key}: {config[key]}")
        finally:
            await conn.close()

    _run_async(_show())


def export_config(path: str) -> None:
    """Write non-secret config values as YAML to a file."""

    async def _export():
        conn = await db.get_connection()
        try:
            await db.init_db(conn)
            config = await _get_all_config(conn)
            # Filter out secrets
            safe_config = {
                k: v for k, v in config.items() if k not in SECRET_KEYS
            }
            Path(path).write_text(
                yaml.dump(safe_config, default_flow_style=False, sort_keys=True),
                encoding="utf-8",
            )
            click.echo(f"Configuration exported to {path}")
        finally:
            await conn.close()

    _run_async(_export())


def import_config(path: str) -> None:
    """Read YAML config and set values in the database."""

    async def _import():
        filepath = Path(path)
        if not filepath.exists():
            click.echo(f"File not found: {path}")
            return

        data = yaml.safe_load(filepath.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            click.echo("Invalid config file: expected a YAML mapping.")
            return

        conn = await db.get_connection()
        try:
            await db.init_db(conn)
            for key, value in data.items():
                if key in SECRET_KEYS:
                    click.echo(f"  Skipping secret key: {key}")
                    continue
                await db.set_config(conn, key, str(value))
            click.echo(f"Configuration imported from {path}")
        finally:
            await conn.close()

    _run_async(_import())

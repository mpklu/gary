"""Tests for the config wizard and CLI config commands."""

from __future__ import annotations

import yaml
import pytest

from click.testing import CliRunner

from gary import db
from gary.cli import main
from gary.config_wizard import show_config, export_config, import_config


@pytest.fixture()
async def conn(tmp_gary_dir):
    """Create and initialize a temp database connection."""
    connection = await db.get_connection()
    await db.init_db(connection)
    yield connection
    await connection.close()


class TestShowConfig:
    def test_show_config_displays_values(self, tmp_gary_dir, mock_keychain) -> None:
        """set some config via db, call show_config, verify output."""
        import asyncio

        async def _seed():
            connection = await db.get_connection()
            await db.init_db(connection)
            await db.set_config(connection, "personality_name", "Gizmo")
            await db.set_config(connection, "log_level", "DEBUG")
            await connection.close()

        asyncio.run(_seed())

        runner = CliRunner()
        result = runner.invoke(main, ["config", "show"])
        assert result.exit_code == 0
        assert "personality_name" in result.output
        assert "Gizmo" in result.output
        assert "log_level" in result.output
        assert "DEBUG" in result.output


class TestExportImportRoundTrip:
    def test_export_import_round_trip(
        self, tmp_gary_dir, tmp_path, mock_keychain
    ) -> None:
        """export to temp file, import, verify values match."""
        import asyncio

        yaml_path = str(tmp_path / "config.yaml")

        # Seed config values
        async def _seed():
            connection = await db.get_connection()
            await db.init_db(connection)
            await db.set_config(connection, "personality_name", "TestBot")
            await db.set_config(connection, "log_level", "WARNING")
            await db.set_config(connection, "backup_schedule", "0 5 * * *")
            await connection.close()

        asyncio.run(_seed())

        # Export
        runner = CliRunner()
        result = runner.invoke(main, ["config", "export", yaml_path])
        assert result.exit_code == 0
        assert "exported" in result.output.lower()

        # Verify YAML file content
        exported = yaml.safe_load(open(yaml_path, encoding="utf-8"))
        assert exported["personality_name"] == "TestBot"
        assert exported["log_level"] == "WARNING"
        assert exported["backup_schedule"] == "0 5 * * *"

        # Clear config in DB to prove import works
        async def _clear():
            connection = await db.get_connection()
            await db.init_db(connection)
            await db.execute_write(connection, "DELETE FROM config")
            await connection.close()

        asyncio.run(_clear())

        # Import
        result = runner.invoke(main, ["config", "import", yaml_path])
        assert result.exit_code == 0
        assert "imported" in result.output.lower()

        # Verify values are back
        async def _verify():
            connection = await db.get_connection()
            await db.init_db(connection)
            name = await db.get_config(connection, "personality_name")
            level = await db.get_config(connection, "log_level")
            sched = await db.get_config(connection, "backup_schedule")
            await connection.close()
            return name, level, sched

        name, level, sched = asyncio.run(_verify())
        assert name == "TestBot"
        assert level == "WARNING"
        assert sched == "0 5 * * *"


class TestConfigSetCommands:
    def test_config_name_sets_value(self, tmp_gary_dir, mock_keychain) -> None:
        """config name <value> should set personality_name."""
        import asyncio

        # Init db first
        async def _init():
            connection = await db.get_connection()
            await db.init_db(connection)
            await connection.close()

        asyncio.run(_init())

        runner = CliRunner()
        result = runner.invoke(main, ["config", "name", "Jarvis"])
        assert result.exit_code == 0
        assert "Jarvis" in result.output

        # Verify in DB
        async def _check():
            connection = await db.get_connection()
            await db.init_db(connection)
            val = await db.get_config(connection, "personality_name")
            await connection.close()
            return val

        assert asyncio.run(_check()) == "Jarvis"

    def test_config_llm_sets_value(self, tmp_gary_dir, mock_keychain) -> None:
        """config llm <value> should set ollama_model."""
        import asyncio

        async def _init():
            connection = await db.get_connection()
            await db.init_db(connection)
            await connection.close()

        asyncio.run(_init())

        runner = CliRunner()
        result = runner.invoke(main, ["config", "llm", "gemma4:e4b"])
        assert result.exit_code == 0
        assert "gemma4:e4b" in result.output

        async def _check():
            connection = await db.get_connection()
            await db.init_db(connection)
            val = await db.get_config(connection, "ollama_model")
            await connection.close()
            return val

        assert asyncio.run(_check()) == "gemma4:e4b"

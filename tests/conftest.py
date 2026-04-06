"""Shared test fixtures for Gary test suite."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest


@pytest.fixture()
def tmp_gary_dir(tmp_path: Path):
    """Patch GARY_DIR and DB_PATH to use a temporary directory."""
    gary_dir = tmp_path / ".gary"
    gary_dir.mkdir()
    db_path = gary_dir / "gary.db"

    with (
        patch("gary.db.GARY_DIR", gary_dir),
        patch("gary.db.DB_PATH", db_path),
    ):
        yield gary_dir


@pytest.fixture()
def mock_keychain():
    """Patch keyring to use an in-memory dictionary store."""
    store: dict[tuple[str, str], str] = {}

    def _get_password(service: str, key: str) -> str | None:
        return store.get((service, key))

    def _set_password(service: str, key: str, value: str) -> None:
        store[(service, key)] = value

    def _delete_password(service: str, key: str) -> None:
        try:
            del store[(service, key)]
        except KeyError:
            import keyring.errors

            raise keyring.errors.PasswordDeleteError(
                f"No password for {service}/{key}"
            )

    with (
        patch("keyring.get_password", side_effect=_get_password),
        patch("keyring.set_password", side_effect=_set_password),
        patch("keyring.delete_password", side_effect=_delete_password),
    ):
        yield store

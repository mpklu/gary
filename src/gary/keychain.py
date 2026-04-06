"""Keychain integration for secret management via the system keyring."""

from __future__ import annotations

import secrets

import keyring

SERVICE_NAME = "com.gary.assistant"


def get_secret(key: str) -> str | None:
    """Retrieve a secret from the system keychain.

    Args:
        key: The secret identifier.

    Returns:
        The secret value, or None if not found.
    """
    return keyring.get_password(SERVICE_NAME, key)


def set_secret(key: str, value: str) -> None:
    """Store a secret in the system keychain.

    Args:
        key: The secret identifier.
        value: The secret value to store.
    """
    keyring.set_password(SERVICE_NAME, key, value)


def delete_secret(key: str) -> None:
    """Remove a secret from the system keychain.

    Args:
        key: The secret identifier to delete.
    """
    try:
        keyring.delete_password(SERVICE_NAME, key)
    except keyring.errors.PasswordDeleteError:
        pass  # Already absent


def get_or_create_db_passphrase() -> str:
    """Get the database encryption passphrase, creating one if it doesn't exist.

    Generates a cryptographically secure passphrase using secrets.token_urlsafe(32)
    and stores it in the system keychain on first call.

    Returns:
        The database passphrase string.
    """
    key = "db_passphrase"
    passphrase = get_secret(key)
    if passphrase is None:
        passphrase = secrets.token_urlsafe(32)
        set_secret(key, passphrase)
    return passphrase

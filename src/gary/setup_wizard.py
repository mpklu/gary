"""First-run setup wizard for Gary."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
from pathlib import Path

import click

GARY_DIR = Path.home() / ".gary"
LAUNCH_AGENTS_DIR = Path.home() / "Library" / "LaunchAgents"
PLIST_NAME = "com.gary.daemon.plist"


def run_setup() -> None:
    """Run the interactive setup wizard (synchronous, uses click.echo for output)."""
    click.echo("=" * 50)
    click.echo("  Gary Setup Wizard")
    click.echo("=" * 50)
    click.echo()

    _step_encryption()
    _step_database()
    _step_ollama()
    _step_daemon()

    click.echo()
    click.echo("Setup complete! Gary is ready to use.")
    click.echo("Try: gary today")


def _step_encryption() -> None:
    """Step 1/4: Set up encryption keys."""
    click.echo("[1/4] Encryption")
    click.echo("-" * 30)

    # Ensure the db passphrase exists in keychain
    from gary.keychain import get_or_create_db_passphrase, set_secret

    passphrase = get_or_create_db_passphrase()
    click.echo("  Database passphrase: OK (stored in Keychain)")

    # Generate age identity key
    age_bin = shutil.which("age-keygen")
    if age_bin is None:
        click.echo("  WARNING: 'age' is not installed. Install with: brew install age")
        click.echo("  Skipping age key generation.")
        return

    identity_path = GARY_DIR / "age-identity.key"
    if identity_path.exists():
        click.echo(f"  Age identity key already exists: {identity_path}")
        # Still parse existing key to ensure keychain is populated
        _parse_and_store_age_key(identity_path, set_secret)
        return

    GARY_DIR.mkdir(parents=True, exist_ok=True)

    try:
        result = subprocess.run(
            [age_bin],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        click.echo(f"  ERROR: age-keygen failed: {exc.stderr}")
        return

    # age-keygen outputs public key as a comment to stderr and private key to stdout
    output = result.stdout + "\n" + result.stderr

    public_key = None
    private_key = None

    for line in output.splitlines():
        stripped = line.strip()
        if stripped.startswith("# public key:"):
            public_key = stripped.split("# public key:")[1].strip()
        if stripped.startswith("AGE-SECRET-KEY"):
            private_key = stripped

    if not private_key:
        click.echo("  ERROR: Could not parse private key from age-keygen output.")
        return

    # Save private key to file
    identity_path.write_text(private_key + "\n", encoding="utf-8")
    os.chmod(identity_path, 0o600)
    click.echo(f"  Age identity key saved: {identity_path}")

    # Store in keychain
    if public_key:
        set_secret("age_public_key", public_key)
        click.echo(f"  Age public key stored in Keychain: {public_key}")

    set_secret("age_identity_path", str(identity_path))
    click.echo("  Age identity path stored in Keychain.")
    click.echo()


def _parse_and_store_age_key(identity_path: Path, set_secret) -> None:
    """Parse an existing age identity file and ensure keychain entries exist."""
    content = identity_path.read_text(encoding="utf-8")
    public_key = None
    for line in content.splitlines():
        stripped = line.strip()
        if stripped.startswith("# public key:"):
            public_key = stripped.split("# public key:")[1].strip()

    if public_key:
        set_secret("age_public_key", public_key)
    set_secret("age_identity_path", str(identity_path))
    click.echo("  Keychain entries updated from existing key.")
    click.echo()


def _step_database() -> None:
    """Step 2/4: Initialize the database."""
    click.echo("[2/4] Database")
    click.echo("-" * 30)

    from gary import db

    try:
        async def _init() -> None:
            conn = await db.get_connection()
            try:
                await db.init_db(conn)
            finally:
                await conn.close()

        asyncio.run(_init())
        click.echo(f"  Database initialized: {db.DB_PATH}")
    except Exception as exc:
        click.echo(f"  ERROR: Database initialization failed: {exc}")
    click.echo()


def _step_ollama() -> None:
    """Step 3/4: Check ollama installation and recommend a model."""
    click.echo("[3/4] Ollama")
    click.echo("-" * 30)

    ollama_bin = shutil.which("ollama")
    if ollama_bin is None:
        click.echo("  WARNING: 'ollama' is not installed.")
        click.echo("  Install from: https://ollama.ai")
        click.echo()
        return

    click.echo(f"  ollama found: {ollama_bin}")

    # Detect RAM and recommend model
    from gary.hardware import detect_ram_gb, recommend_model

    ram_gb = detect_ram_gb()
    if ram_gb:
        click.echo(f"  System RAM: {ram_gb} GB")

    recommended_tag, recommended_name = recommend_model(ram_gb)
    click.echo(f"  Recommended model: {recommended_name} ({recommended_tag})")

    # Check for recommended model
    try:
        result = subprocess.run(
            ["ollama", "list"],
            capture_output=True,
            text=True,
            check=True,
        )
    except subprocess.CalledProcessError as exc:
        click.echo(f"  WARNING: Could not list ollama models: {exc.stderr}")
        click.echo()
        return

    # Check if the model base name is in the list
    if recommended_tag.split(":")[0] in result.stdout:
        click.echo(f"  {recommended_name} model: installed")
    else:
        click.echo(f"  {recommended_name} model: not found")
        if click.confirm(f"  Would you like to pull {recommended_tag} now?", default=True):
            click.echo(f"  Pulling {recommended_tag} (this may take a while)...")
            try:
                subprocess.run(
                    ["ollama", "pull", recommended_tag],
                    check=True,
                )
                click.echo(f"  {recommended_name} model: installed")
            except subprocess.CalledProcessError as exc:
                click.echo(f"  ERROR: Failed to pull {recommended_tag}: {exc}")

    # Save recommended model to config
    from gary import db

    async def _save_model():
        conn = await db.get_connection()
        try:
            await db.init_db(conn)
            await db.set_config(conn, "ollama_model", recommended_tag)
        finally:
            await conn.close()

    try:
        asyncio.run(_save_model())
        click.echo(f"  Default model set to: {recommended_tag}")
    except Exception:
        pass  # Non-fatal — config can be set later
    click.echo()


def _step_daemon() -> None:
    """Step 4/4: Generate and install the launchd daemon plist."""
    click.echo("[4/4] Daemon")
    click.echo("-" * 30)

    import sys

    # Use the Python that's currently running (which is the venv Python
    # when invoked via the gary wrapper script)
    python_path = sys.executable

    LAUNCH_AGENTS_DIR.mkdir(parents=True, exist_ok=True)
    dest_plist = LAUNCH_AGENTS_DIR / PLIST_NAME

    # Generate plist with the correct Python path
    plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.gary.daemon</string>

    <key>ProgramArguments</key>
    <array>
        <string>{python_path}</string>
        <string>-m</string>
        <string>gary.daemon</string>
    </array>

    <key>RunAtLoad</key>
    <true/>

    <key>KeepAlive</key>
    <true/>

    <key>StandardOutPath</key>
    <string>/tmp/gary-daemon-stdout.log</string>

    <key>StandardErrorPath</key>
    <string>/tmp/gary-daemon-stderr.log</string>
</dict>
</plist>
"""
    dest_plist.write_text(plist_content, encoding="utf-8")
    click.echo(f"  Plist generated: {dest_plist}")
    click.echo(f"  Using Python: {python_path}")

    # Unload first (ignore errors if not loaded)
    subprocess.run(
        ["launchctl", "unload", str(dest_plist)],
        capture_output=True,
    )

    # Load the daemon
    try:
        subprocess.run(
            ["launchctl", "load", str(dest_plist)],
            capture_output=True,
            check=True,
        )
        click.echo("  Daemon loaded via launchctl.")
    except subprocess.CalledProcessError as exc:
        click.echo(f"  WARNING: launchctl load failed: {exc.stderr}")
        click.echo("  You may need to load it manually:")
        click.echo(f"    launchctl load {dest_plist}")
    click.echo()

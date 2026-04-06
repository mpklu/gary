"""Gary CLI — thin Click client that sends requests to the daemon over Unix socket."""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import click

from gary.ipc import IpcClient, Request, Response

SOCKET_PATH = str(Path.home() / ".gary" / "gary.sock")


def _send(request: Request, spinner: bool = True) -> Response:
    """Send a request to the daemon, showing a spinner while waiting."""

    async def _do() -> Response:
        client = IpcClient(SOCKET_PATH)
        return await client.send(request)

    if not spinner or not sys.stderr.isatty():
        try:
            return asyncio.run(_do())
        except (ConnectionRefusedError, FileNotFoundError):
            click.echo("Gary daemon is not running. Start with: gary start")
            sys.exit(1)

    # Show a spinner while waiting for the response
    import threading

    result: Response | None = None
    error: Exception | None = None
    done = threading.Event()
    frames = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"

    def _run() -> None:
        nonlocal result, error
        try:
            result = asyncio.run(_do())
        except (ConnectionRefusedError, FileNotFoundError) as e:
            error = e
        finally:
            done.set()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()

    import time
    i = 0
    while not done.is_set():
        sys.stderr.write(f"\r  {frames[i % len(frames)]} Thinking...")
        sys.stderr.flush()
        time.sleep(0.1)
        i += 1

    sys.stderr.write("\r" + " " * 20 + "\r")  # clear spinner
    sys.stderr.flush()

    if error:
        click.echo("Gary daemon is not running. Start with: gary start")
        sys.exit(1)

    return result


_LOCAL_MODELS = {"ollama"}


def _handle_sensitivity_warning(response: Response) -> None:
    """Handle a sensitivity warning from the daemon."""
    click.echo("")
    choice = click.prompt(
        response.prompt or "[y = send / n = cancel / l = process locally]",
        default="n",
        show_default=False,
    )
    choice = choice.strip().lower()

    original_text = ""
    if response.entries:
        original_text = response.entries[0].get("original_text", "")

    if choice == "y":
        if original_text:
            resp = _send(Request(type="input", text=original_text, args={"sensitivity_approved": True}))
            # Don't recurse through _print_response — if daemon returns another warning, just print it
            if resp.status == "sensitive_warning":
                click.echo("Error: sensitivity check still triggered after approval. Contact support.")
            else:
                _print_response(resp)
        else:
            click.echo("Could not re-send — original text not available.")
    elif choice == "l":
        if original_text:
            resp = _send(Request(type="input", text=original_text, force_local=True))
            if resp.status == "sensitive_warning":
                click.echo("Error: sensitivity check triggered on local model. This shouldn't happen.")
            else:
                _print_response(resp)
        else:
            click.echo("Could not re-send — original text not available.")
    else:
        click.echo("Cancelled.")


def _print_response(response: Response) -> None:
    """Print a daemon response, handling confirmation prompts and sensitivity warnings."""
    if response.message:
        click.echo(response.message)

    # Show model footer for cloud models only
    if response.model and response.model not in _LOCAL_MODELS and response.status not in ("sensitive_warning",):
        click.secho(f"[model: {response.model}]", dim=True)

    if response.status == "sensitive_warning":
        _handle_sensitivity_warning(response)
    elif response.status == "confirm" and response.prompt:
        # Interactive confirmation — read user input and send back
        user_input = click.prompt(response.prompt, default="", show_default=False)
        entry = response.entries[0] if response.entries else {}
        follow_up = _send(
            Request(
                type="confirm_response",
                text=user_input,
                args={
                    "entry_id": entry.get("id"),
                    "suggested_tags": entry.get("suggested_tags", []),
                },
            ),
            spinner=False,
        )
        _print_response(follow_up)
    elif response.prompt:
        click.echo(f"\n{response.prompt}")


class GaryGroup(click.Group):
    """Custom group that treats unknown subcommands as free-text input."""

    def parse_args(self, ctx: click.Context, args: list[str]) -> list[str]:
        # If the first arg is not a known command and not an option, treat as text
        if args and args[0] not in self.commands and not args[0].startswith("-"):
            ctx.ensure_object(dict)
            ctx.obj["free_text"] = " ".join(args)
            ctx.invoked_subcommand = "*"  # prevent help from showing
            return []
        return super().parse_args(ctx, args)


@click.group(cls=GaryGroup, invoke_without_command=True)
@click.pass_context
def main(ctx: click.Context) -> None:
    """Gary — your personal AI assistant."""
    if ctx.invoked_subcommand is not None:
        # Either a real subcommand or free-text captured by GaryGroup
        free_text = (ctx.ensure_object(dict)).get("free_text")
        if free_text:
            response = _send(Request(type="input", text=free_text))
            _print_response(response)
        return
    click.echo(ctx.get_help())


@main.command()
@click.argument("query", nargs=-1, required=True)
def find(query: tuple[str, ...]) -> None:
    """Search your notes and entries."""
    response = _send(Request(type="find", text=" ".join(query)))
    _print_response(response)


@main.command("model")
@click.argument("name", required=False)
@click.option("--list", "show_list", is_flag=True, help="List all providers.")
def model(name: str | None, show_list: bool) -> None:
    """Show or switch the active LLM model.

    \b
    Examples:
      gary model                — show current model
      gary model gemini         — switch to Gemini
      gary model ollama         — switch to ollama
      gary model --list         — list all providers
    """
    if show_list:
        response = _send(Request(type="command", command="model_list"))
        _print_response(response)
    elif name:
        response = _send(Request(type="command", command="model_set", args={"name": name}))
        _print_response(response)
    else:
        response = _send(Request(type="command", command="model"))
        _print_response(response)


@main.command("list")
@click.argument("filter_tag", required=False)
@click.option("-n", "--count", default=5, show_default=True, help="Entries per page.")
@click.option("--all", "show_all", is_flag=True, help="Show all entries at once (no paging).")
@click.option("--by-tag", is_flag=True, help="Group entries by tag.")
def list_entries(filter_tag: str | None, count: int, show_all: bool, by_tag: bool) -> None:
    """List entries, optionally filtered by tag.

    \b
    Examples:
      gary list                — show entries (5 at a time)
      gary list streaming      — entries tagged "streaming"
      gary list -n 10          — 10 per page
      gary list --all          — show everything, no paging
      gary list --by-tag       — group all entries by tag

    Use 'gary tags' to see all available tags.
    """
    if by_tag:
        response = _send(Request(type="list", args={"group_by_tag": True}))
        _print_response(response)
        return

    args = {}
    if filter_tag and filter_tag != "all":
        args["tag"] = filter_tag
    if show_all:
        args["limit"] = 999
    else:
        args["limit"] = count

    offset = 0
    while True:
        args["offset"] = offset
        response = _send(Request(type="list", args=args), spinner=False)

        if not response.entries:
            if offset == 0:
                click.echo(response.message)
            break

        if response.message:
            click.echo(response.message)

        if show_all or len(response.entries) < args.get("limit", count):
            break

        # Prompt for next page
        try:
            click.echo("")
            action = click.prompt(
                "More entries? [enter=next / q=quit]",
                default="",
                show_default=False,
            )
            if action.lower() in ("q", "quit"):
                break
        except (click.Abort, EOFError):
            break

        offset += count


@main.command()
def upcoming() -> None:
    """Show upcoming events."""
    response = _send(Request(type="command", command="upcoming"))
    _print_response(response)


@main.command()
def today() -> None:
    """Show today's events."""
    response = _send(Request(type="command", command="upcoming", args={"days": 1}))
    _print_response(response)


@main.command()
@click.argument("text", nargs=-1, required=True)
def remember(text: tuple[str, ...]) -> None:
    """Remember a piece of information."""
    response = _send(Request(type="command", command="remember", text=" ".join(text)))
    _print_response(response)


@main.group(invoke_without_command=True)
@click.pass_context
def rules(ctx: click.Context) -> None:
    """Show or manage rules."""
    if ctx.invoked_subcommand is None:
        response = _send(Request(type="command", command="rules"))
        _print_response(response)


@rules.command("delete")
@click.argument("rule_id", type=int)
def rules_delete(rule_id: int) -> None:
    """Delete a rule by ID."""
    response = _send(Request(type="command", command="rules_delete", args={"id": rule_id}))
    _print_response(response)


@rules.command("show")
@click.argument("rule_id", type=int)
def rules_show(rule_id: int) -> None:
    """Show details of a specific rule."""
    response = _send(Request(type="command", command="rules_show", args={"id": rule_id}))
    _print_response(response)


@main.group(invoke_without_command=True)
@click.pass_context
def tags(ctx: click.Context) -> None:
    """Show all tags with entry counts."""
    if ctx.invoked_subcommand is None:
        response = _send(Request(type="command", command="tags"))
        _print_response(response)


@tags.command("add")
@click.argument("entry_id", type=int)
@click.argument("tag_names", nargs=-1, required=True)
def tags_add(entry_id: int, tag_names: tuple[str, ...]) -> None:
    """Add tags to an entry.

    \b
    Examples:
      gary tags add 1 streaming monthly
      gary tags add 5 "car maintenance"
    """
    response = _send(Request(type="command", command="tags_add", args={"id": entry_id, "tags": list(tag_names)}))
    _print_response(response)


@tags.command("remove")
@click.argument("entry_id", type=int)
@click.argument("tag_names", nargs=-1, required=True)
def tags_remove(entry_id: int, tag_names: tuple[str, ...]) -> None:
    """Remove tags from an entry.

    \b
    Examples:
      gary tags remove 1 streaming
      gary tags remove 5 "car maintenance"
    """
    response = _send(Request(type="command", command="tags_remove", args={"id": entry_id, "tags": list(tag_names)}))
    _print_response(response)


@tags.command("merge")
@click.argument("old_tag")
@click.argument("new_tag")
def tags_merge(old_tag: str, new_tag: str) -> None:
    """Merge one tag into another across all entries.

    \b
    Example: gary tags merge "streaming" "media"
    """
    response = _send(Request(type="command", command="tags_merge", args={"old": old_tag, "new": new_tag}))
    _print_response(response)


@tags.command("delete")
@click.argument("tag_name")
def tags_delete(tag_name: str) -> None:
    """Delete a tag from all entries and the vocabulary.

    \b
    Example: gary tags delete "obsolete-tag"
    """
    response = _send(Request(type="command", command="tags_delete", args={"name": tag_name}))
    _print_response(response)


@tags.command("prune")
def tags_prune() -> None:
    """Find and delete orphaned tags (not used by any entry).

    Walks through each orphan and asks for confirmation before deleting.
    """
    response = _send(Request(type="command", command="tags_orphans"), spinner=False)
    if response.status == "error":
        _print_response(response)
        return

    orphans = response.entries
    if not orphans:
        click.echo("No orphaned tags found.")
        return

    click.echo(f"Found {len(orphans)} orphaned tag(s):\n")
    deleted = 0
    kept = 0
    for tag in orphans:
        name = tag["name"]
        action = click.prompt(
            f"  {name} — delete?",
            type=click.Choice(["y", "n", "all", "quit"], case_sensitive=False),
            default="y",
            show_choices=True,
        )
        if action == "quit":
            break
        elif action == "all":
            # Delete this one and all remaining
            _send(Request(type="command", command="tags_delete", args={"name": name}), spinner=False)
            deleted += 1
            for remaining in orphans[orphans.index(tag) + 1:]:
                _send(Request(type="command", command="tags_delete", args={"name": remaining["name"]}), spinner=False)
                deleted += 1
            break
        elif action == "y":
            _send(Request(type="command", command="tags_delete", args={"name": name}), spinner=False)
            deleted += 1
        else:
            kept += 1

    click.echo(f"\nDone. Deleted: {deleted}, Kept: {kept}")


@main.command()
def undo() -> None:
    """Undo the last action."""
    response = _send(Request(type="command", command="undo"))
    _print_response(response)


@main.command()
@click.argument("entry_id", type=int)
def delete(entry_id: int) -> None:
    """Delete an entry by ID."""
    response = _send(Request(type="command", command="delete", args={"id": entry_id}))
    _print_response(response)


@main.command()
def status() -> None:
    """Show daemon status."""
    response = _send(Request(type="command", command="status"))
    _print_response(response)


def _daemon_is_running() -> bool:
    """Check if the daemon is reachable."""
    try:
        asyncio.run(IpcClient(SOCKET_PATH).send(Request(type="command", command="status")))
        return True
    except (ConnectionRefusedError, FileNotFoundError, OSError):
        return False


def _start_daemon_background() -> None:
    """Start the daemon as a background process."""
    import subprocess

    venv_gary = Path(sys.executable).parent / "gary"
    # Use the gary entry point from the same venv, or fall back to python -m
    if venv_gary.exists():
        cmd = [str(venv_gary), "daemon", "foreground"]
    else:
        cmd = [sys.executable, "-m", "gary.daemon"]

    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    # Wait briefly and check it didn't crash immediately
    import time
    time.sleep(1)
    if proc.poll() is not None:
        click.echo("Daemon failed to start. Check logs: ~/.gary/logs/daemon.log")
        sys.exit(1)


@main.command()
@click.option("--foreground", "-f", is_flag=True, help="Run in foreground (not backgrounded).")
def start(foreground: bool) -> None:
    """Start the Gary daemon."""
    if _daemon_is_running():
        click.echo("Gary daemon is already running.")
        return
    if foreground:
        click.echo("Starting Gary daemon (foreground, Ctrl+C to stop)...")
        from gary.__main__ import main as daemon_main
        daemon_main()
    else:
        click.echo("Starting Gary daemon...")
        _start_daemon_background()
        click.echo("Gary daemon is running.")


@main.command()
def stop() -> None:
    """Stop the Gary daemon."""
    if not _daemon_is_running():
        click.echo("Gary daemon is not running.")
        return
    response = _send(Request(type="command", command="shutdown"))
    _print_response(response)


@main.command()
@click.option("--foreground", "-f", is_flag=True, help="Run in foreground after restart.")
def restart(foreground: bool) -> None:
    """Restart the Gary daemon."""
    if _daemon_is_running():
        click.echo("Stopping Gary daemon...")
        _send(Request(type="command", command="shutdown"))
        import time
        # Wait for it to die
        for _ in range(10):
            time.sleep(0.5)
            if not _daemon_is_running():
                break
    if foreground:
        click.echo("Starting Gary daemon (foreground, Ctrl+C to stop)...")
        from gary.__main__ import main as daemon_main
        daemon_main()
    else:
        click.echo("Starting Gary daemon...")
        _start_daemon_background()
        click.echo("Gary daemon is running.")


# Keep 'gary daemon start/stop' as aliases for backward compat
@main.group()
def daemon() -> None:
    """Manage the Gary daemon (alias: use gary start/stop/restart directly)."""


@daemon.command("start")
@click.option("--foreground", "-f", is_flag=True)
def daemon_start(foreground: bool) -> None:
    """Start the Gary daemon."""
    ctx = click.get_current_context()
    ctx.invoke(start, foreground=foreground)


@daemon.command("stop")
def daemon_stop() -> None:
    """Stop the Gary daemon."""
    ctx = click.get_current_context()
    ctx.invoke(stop)


@daemon.command("foreground")
def daemon_foreground() -> None:
    """Run daemon in foreground (used internally by background start)."""
    from gary.__main__ import main as daemon_main
    daemon_main()


@main.command()
def setup() -> None:
    """Run the interactive setup wizard."""
    try:
        from gary.setup_wizard import run_setup

        run_setup()
    except ImportError:
        click.echo("Setup wizard not yet available.")


def _is_dev_build() -> bool:
    """Check if this is a dev/alpha build."""
    from gary import __version__
    return any(tag in __version__ for tag in ("a", "b", "rc", "dev"))


@main.command(hidden=not _is_dev_build())
@click.option("--yes", "-y", is_flag=True, help="Skip confirmation.")
def reset(yes: bool) -> None:
    """[DEV ONLY] Wipe all data, configs, and keys. Factory reset.

    Only available in dev/alpha builds. Removes:
    - The database (~/.gary/gary.db)
    - All backups (~/.gary/backups/)
    - All logs (~/.gary/logs/)
    - Config settings
    - Keychain entries (db passphrase, age keys)
    - The Unix socket

    Does NOT remove the source code or installed package.
    """
    if not _is_dev_build():
        click.echo("Reset is only available in dev/alpha builds.")
        return

    click.echo("This will PERMANENTLY DELETE all Gary data:")
    click.echo("  - Database (all entries, rules, tags)")
    click.echo("  - Backups")
    click.echo("  - Logs")
    click.echo("  - Keychain entries (encryption keys)")
    click.echo("")

    if not yes:
        if not click.confirm("Are you sure? This cannot be undone", default=False):
            click.echo("Cancelled.")
            return
        if not click.confirm("Really sure? Type 'yes' to confirm", default=False):
            click.echo("Cancelled.")
            return

    import shutil

    gary_dir = Path.home() / ".gary"

    # Stop daemon first
    try:
        _send(Request(type="command", command="shutdown"), spinner=False)
        import time
        time.sleep(1)
    except SystemExit:
        pass

    # Remove data files
    for item in ["gary.db", "gary.db-wal", "gary.db-shm", "gary.sock"]:
        p = gary_dir / item
        if p.exists():
            p.unlink()
            click.echo(f"  Removed {item}")

    for folder in ["backups", "logs"]:
        p = gary_dir / folder
        if p.is_dir():
            shutil.rmtree(p)
            click.echo(f"  Removed {folder}/")

    # Remove Keychain entries
    from gary.keychain import delete_secret
    for key in ["db_passphrase", "age_public_key", "age_identity_path"]:
        delete_secret(key)
    click.echo("  Removed Keychain entries")

    # Remove launchd plist
    plist = Path.home() / "Library" / "LaunchAgents" / "com.gary.daemon.plist"
    if plist.exists():
        import subprocess
        subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
        plist.unlink()
        click.echo("  Removed launchd service")

    click.echo("")
    click.echo("Factory reset complete. Run 'gary setup' to start fresh.")


@main.group(invoke_without_command=True)
@click.pass_context
def config(ctx: click.Context) -> None:
    """View or change Gary configuration."""
    if ctx.invoked_subcommand is None:
        from gary.config_wizard import run_config_wizard

        run_config_wizard()


@config.command("show")
def config_show() -> None:
    """Display all current config values."""
    from gary.config_wizard import show_config

    show_config()


@config.command("export")
@click.argument("path", type=click.Path())
def config_export(path: str) -> None:
    """Export config to a YAML file."""
    from gary.config_wizard import export_config

    export_config(path)


@config.command("import")
@click.argument("path", type=click.Path(exists=True))
def config_import(path: str) -> None:
    """Import config from a YAML file."""
    from gary.config_wizard import import_config

    import_config(path)


@config.command("name")
@click.argument("value")
def config_name(value: str) -> None:
    """Set the personality name."""
    import asyncio as _asyncio

    from gary import db as _db

    async def _set():
        conn = await _db.get_connection()
        try:
            await _db.init_db(conn)
            await _db.set_config(conn, "personality_name", value)
        finally:
            await conn.close()

    _asyncio.run(_set())
    click.echo(f"personality_name set to: {value}")


@config.command("llm")
@click.argument("value")
def config_llm(value: str) -> None:
    """Set the ollama model name (e.g., llama3, gemma4:e4b)."""
    import asyncio as _asyncio

    from gary import db as _db

    async def _set():
        conn = await _db.get_connection()
        try:
            await _db.init_db(conn)
            await _db.set_config(conn, "ollama_model", value)
        finally:
            await conn.close()

    _asyncio.run(_set())
    click.echo(f"ollama_model set to: {value}")
    click.echo("Restart the daemon for this to take effect: gary restart")


@main.group()
def backup() -> None:
    """Backup management."""


@backup.command()
@click.argument("target", default="latest")
def verify(target: str) -> None:
    """Verify a backup's integrity without restoring."""
    from gary.backup import list_backups, verify_backup

    try:
        # Determine the backup file to verify
        if target == "latest":
            backups = list_backups()
            if not backups:
                click.echo("No backups found.")
                return
            backup_file = str(backups[0])
        else:
            backup_file = target

        # Run the async verification
        result = asyncio.run(verify_backup(backup_file))

        # Print the result
        if result["valid"]:
            click.echo(f"Backup is valid: {backup_file}")
            click.echo(f"Tables: {', '.join(result['tables'])}")
            click.echo(f"Entries: {result['entry_count']}")
        else:
            click.echo(f"Backup verification failed: {result['error']}")
            sys.exit(1)

    except Exception as e:
        click.echo(f"Error verifying backup: {str(e)}")
        sys.exit(1)


@main.group()
def debug() -> None:
    """Debug and diagnostic tools."""


@debug.command()
def analyze() -> None:
    """LLM-powered log analysis."""
    from gary.debug import analyze_logs

    result = asyncio.run(analyze_logs(llm=None))
    click.echo(result)


@debug.command("export")
@click.option("-o", "--output-dir", default=None, help="Directory for the bundle.")
def export_bundle(output_dir: str | None) -> None:
    """Export diagnostic bundle."""
    from gary.debug import export_debug_bundle

    path = export_debug_bundle(output_dir=output_dir)
    click.echo(f"Debug bundle created: {path}")


@main.command()
@click.option("--model", "model_name", default=None, help="Ollama model to benchmark.")
@click.option("--compare", "compare_models", nargs=2, default=None, help="Compare two models side-by-side.")
@click.option("--compare-files", "compare_files", nargs=2, default=None,
              type=click.Path(), help="Compare two saved result JSON files.")
@click.option("--corpus", "corpus_path", default=None, type=click.Path(exists=True), help="Custom corpus file.")
@click.option("--runs", default=1, show_default=True, help="Runs per entry (majority voting).")
@click.option("--prompt-style", "prompt_style", default="default", show_default=True,
              type=click.Choice(["default", "system-prompt", "tool-calling"]),
              help="Prompt style for the model.")
@click.option("--out", "out_path", default=None, type=click.Path(), help="Save results to specific JSON path.")
def benchmark(model_name, compare_models, compare_files, corpus_path, runs, prompt_style, out_path):
    """Run the benchmark corpus against a live ollama model.

    \b
    Examples:
      gary benchmark                                  — current model, single run
      gary benchmark --model gemma4:e4b --runs 3      — 3 runs per entry
      gary benchmark --prompt-style system-prompt      — use system prompt format
      gary benchmark --compare llama3 gemma4:e4b       — side-by-side
      gary benchmark --compare-files a.json b.json     — compare saved results offline
      gary benchmark --out results.json                — save to specific path
    """
    from pathlib import Path as _Path
    from gary.benchmark import (
        format_compare, format_single, load_corpus, run_benchmark,
        save_results, collect_metadata, load_results,
    )

    # Compare saved files (offline, no ollama needed)
    if compare_files:
        r1 = load_results(_Path(compare_files[0]))
        r2 = load_results(_Path(compare_files[1]))
        click.echo(format_compare([r1, r2]))
        return

    corpus = load_corpus(_Path(corpus_path) if corpus_path else None)
    click.echo(f"Loaded {len(corpus)} test cases.\n")

    if compare_models:
        model_a, model_b = compare_models
        click.echo(f"Running benchmark: {model_a} vs {model_b} (runs={runs}, style={prompt_style})")
        click.echo("This will take a few minutes...\n")
        results = []
        for m in (model_a, model_b):
            click.echo(f"  Benchmarking {m}...")
            r = asyncio.run(run_benchmark(m, corpus, runs_per_entry=runs, prompt_style=prompt_style))
            results.append(r)
            click.echo(f"  {m} done ({r.total_time_ms}ms)\n")
        click.echo(format_compare(results))
        meta = collect_metadata(f"{model_a} vs {model_b}", runs, prompt_style, len(corpus))
        path = save_results(results, metadata=meta, path=_Path(out_path) if out_path else None)
        click.echo(f"\nResults saved to: {path}")
    else:
        target = model_name or "llama3"
        click.echo(f"Running benchmark: {target} (runs={runs}, style={prompt_style})")
        click.echo("This will take a few minutes...\n")
        r = asyncio.run(run_benchmark(target, corpus, runs_per_entry=runs, prompt_style=prompt_style))
        click.echo(format_single(r))
        meta = collect_metadata(target, runs, prompt_style, len(corpus))
        path = save_results([r], metadata=meta, path=_Path(out_path) if out_path else None)
        click.echo(f"\nResults saved to: {path}")

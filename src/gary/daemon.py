"""Gary daemon — wires all components on a single asyncio event loop."""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import structlog

from gary.db import execute, execute_insert, execute_write, get_connection, init_db, get_config, set_config
from gary.ipc import IpcServer, Request, Response
from gary.llm import LLMClient
from gary.logging_config import setup_logging
from gary.privacy import PrivacyGuard
from gary.providers import get_provider, get_local_providers, get_all_provider_names, PROVIDERS

# Import providers to trigger auto-registration
import gary.providers.ollama  # noqa: F401
try:
    import gary.providers.gemini  # noqa: F401
except ImportError:
    pass  # google-genai not installed

from gary.metrics import MetricsTracker
from gary.rules import add_rule, delete_rule, get_active_rules
from gary.scheduler import ScheduleManager
from gary.skills.router import SkillRouter
from gary.status import generate_status
from gary.undo import pop_undo, prune_old_entries, push_undo

log = structlog.get_logger(__name__)

GARY_DIR: Path = Path.home() / ".gary"
SOCKET_PATH: str = str(GARY_DIR / "gary.sock")


def _tag_like_pattern(tag_name: str) -> str:
    """Build a safe LIKE pattern for JSON tag matching, escaping wildcards."""
    escaped = tag_name.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f'%"{escaped}"%'


class GaryDaemon:
    """Central daemon that owns all components and handles IPC requests."""

    def __init__(self) -> None:
        self.llm = LLMClient()
        self.router = SkillRouter(self.llm)
        self.scheduler = ScheduleManager()
        self.metrics = MetricsTracker()
        self.ipc = IpcServer(SOCKET_PATH, self.handle_request)
        self.start_time = datetime.now()
        self._conn = None  # set in start()
        self._active_model_name = "ollama"
        self._active_provider_is_cloud = False
        self._privacy_guard = None  # set in start()

    async def start(self) -> None:
        """Initialize logging, DB, and start scheduler + IPC server."""
        setup_logging()
        GARY_DIR.mkdir(parents=True, exist_ok=True)

        self._conn = await get_connection()
        await init_db(self._conn)
        pruned = await prune_old_entries(self._conn)
        if pruned:
            log.info("pruned_old_undo_entries", count=pruned)

        # Load model config
        self._ollama_model = await get_config(self._conn, "ollama_model", "llama3")
        saved_model = await get_config(self._conn, "active_model", "ollama")
        await self._switch_model(saved_model, check_available=False)

        # Initialize privacy guard
        self._privacy_guard = PrivacyGuard(
            get_local_provider=self._get_first_local_provider,
            conn=self._conn,
        )

        await self.scheduler.start()
        await self.ipc.start()

        log.info(
            "daemon_started",
            pid=os.getpid(),
            socket=SOCKET_PATH,
        )

    async def stop(self) -> None:
        """Stop IPC server, scheduler, and close DB connection."""
        await self.ipc.stop()
        await self.scheduler.stop()

        if self._conn is not None:
            await self._conn.close()
            self._conn = None

        log.info("daemon_stopped")

    # ── Provider helpers ────────────────────────────────────────────

    def _get_first_local_provider(self):
        """Return an instance of the first available local provider, or None."""
        local_classes = get_local_providers()
        for cls in local_classes:
            try:
                return cls()
            except Exception:
                continue
        return None

    async def _switch_model(self, name: str, check_available: bool = True) -> str | None:
        """Switch active LLM provider. Returns error message or None on success."""
        if name not in PROVIDERS:
            return f"Unknown model '{name}'. Available: {', '.join(get_all_provider_names())}"

        try:
            if name == "ollama":
                provider = get_provider(name, model=getattr(self, '_ollama_model', 'llama3'))
            else:
                provider = get_provider(name)
        except Exception:
            return f"{name} not configured. Run `gary config llm` to set up."

        if check_available:
            try:
                available = await provider.is_available()
                if not available:
                    if provider.is_local:
                        return f"{name} not available. Is it running?"
                    else:
                        return f"{name} not configured. Run `gary config llm` to set up."
            except Exception:
                return f"{name} not available."

        self.llm.provider = provider
        self._active_model_name = name
        self._active_provider_is_cloud = not provider.is_local

        if self._conn:
            await set_config(self._conn, "active_model", name)

        return None

    async def handle_request(self, request: Request) -> Response:
        """Dispatch an IPC request to the appropriate handler.

        Args:
            request: The incoming request from the CLI.

        Returns:
            A Response to send back to the CLI.
        """
        try:
            match request.type:
                case "input":
                    resp = await self._handle_input(request)
                case "find":
                    resp = await self._handle_find(request)
                case "list":
                    resp = await self._handle_list(request)
                case "command":
                    resp = await self._handle_command(request)
                case "confirm_response":
                    resp = await self._handle_confirm(request)
                case _:
                    resp = Response(
                        status="error",
                        message=f"Unknown request type: {request.type}",
                    )
        except Exception as exc:
            log.exception("request_handler_error", request_type=request.type)
            resp = Response(status="error", message=str(exc))

        # Ensure model field is always set
        if resp.model is None:
            resp.model = self._active_model_name
        return resp

    # ── Confirm handling ───────────────────────────────────────────

    async def _handle_confirm(self, request: Request) -> Response:
        """Handle user's response to a confirmation prompt (e.g., tag suggestions)."""
        from gary.tags import record_tags

        entry_id = request.args.get("entry_id")
        suggested = request.args.get("suggested_tags", [])
        user_input = request.text.strip()

        if not entry_id:
            return Response(status="error", message="Missing entry_id in confirm response.")

        if not user_input or user_input.lower() in ("y", "yes", ""):
            # Accept suggestions
            accepted = suggested
        elif user_input.lower() in ("n", "no", "skip"):
            # Skip tagging
            accepted = []
        else:
            # User typed custom tags (comma or space separated)
            accepted = [t.strip().lower() for t in user_input.replace(",", " ").split() if t.strip()]

        await record_tags(self._conn, int(entry_id), suggested, accepted)

        if accepted:
            return Response(status="ok", message=f"  Tags: {', '.join(accepted)}")
        else:
            return Response(status="ok", message="  No tags added.")

    # ── Input handling ──────────────────────────────────────────────

    @staticmethod
    def _looks_like_query(text: str) -> bool:
        """Detect if input is a query (should search, not save)."""
        stripped = text.strip()
        if stripped.endswith("?"):
            return True
        lower = stripped.lower()
        first_word = lower.split()[0] if lower else ""

        # Strip contractions: "what's" → "what", "who's" → "who", etc.
        if "'" in first_word:
            first_word = first_word.split("'")[0]

        # Question words
        if first_word in {
            "when", "what", "where", "who", "how", "which",
            "is", "are", "do", "does", "did", "can", "will",
            "could", "would", "should", "has", "have", "was", "were",
        }:
            return True

        # Phrase prefixes — "tell me about...", "show me...", "list all...", etc.
        query_prefixes = (
            "tell me", "show me", "show all", "give me",
            "list all", "list my",
            "find ", "search ", "look up", "look for",
        )
        if any(lower.startswith(p) for p in query_prefixes):
            return True

        # Bare "list" with no other content = browse command, not save
        if first_word == "list":
            return True

        return False

    async def _handle_input(self, request: Request) -> Response:
        """Route input through skills, save entry, push undo.

        If the input looks like a question, redirect to search instead.
        """
        MAX_INPUT_LENGTH = 10_000  # 10 KB — prevent OOM from adversarial input
        if len(request.text) > MAX_INPUT_LENGTH:
            return Response(
                status="error",
                message=f"Input too long ({len(request.text)} chars, max {MAX_INPUT_LENGTH}).",
            )

        if self._looks_like_query(request.text):
            return await self._handle_find(request)

        # Sensitivity check for cloud models (skip if user already approved)
        sensitivity_approved = request.args.get("sensitivity_approved", False)
        if (self._active_provider_is_cloud and not request.force_local
                and not sensitivity_approved and self._privacy_guard is not None):
            try:
                sensitivity = await self._privacy_guard.check_input(request.text)
                if sensitivity.is_sensitive:
                    await self._privacy_guard.log_audit(
                        "input", self._active_model_name, sensitivity, "pending"
                    )
                    return Response(
                        status="sensitive_warning",
                        message=(
                            f"⚠ This looks sensitive ({sensitivity.reason}).\n"
                            f"  You're using a cloud model ({self._active_model_name}). Send anyway?"
                        ),
                        prompt="[y = send to cloud / n = cancel / l = process locally this time]",
                        entries=[{"original_text": request.text, "sensitivity": sensitivity.reason}],
                        model=self._active_model_name,
                    )
            except RuntimeError:
                return Response(
                    status="sensitive_warning",
                    message=(
                        "⚠ Sensitivity check unavailable — no local model running.\n"
                        f"  Cloud model ({self._active_model_name}) requires a local model for privacy checks."
                    ),
                    prompt="[s = skip check (not recommended) / l = switch to local model]",
                    model=self._active_model_name,
                )

        # If force_local, temporarily use a local provider
        original_provider = None
        if request.force_local and self._active_provider_is_cloud:
            local = self._get_first_local_provider()
            if local:
                original_provider = self.llm.provider
                self.llm.provider = local

        try:
            result = await self.router.route(request.text)

            # Record metrics
            fell_back = result.entry_type == "note" and result.classification_confidence < 0.5
            self.metrics.record_classification(
                skill=result.entry_type,
                confidence=result.classification_confidence,
                fell_back=fell_back,
            )
            self.metrics.record_extraction(
                success=bool(result.title),
                retried=False,
            )

            # Save entry to DB (tags written separately by record_tags)
            entry_id = await execute_insert(
                self._conn,
                "INSERT INTO entries (type, title, body, structured, sensitivity, tags) "
                "VALUES (?, ?, ?, ?, ?, '[]')",
                (
                    result.entry_type,
                    result.title,
                    result.body,
                    json.dumps(result.structured) if result.structured else None,
                    result.sensitivity,
                ),
            )

            # Push undo
            await push_undo(
                self._conn,
                action_type="insert_entry",
                inverse_sql="DELETE FROM entries WHERE id = :id",
                entry_snapshot={
                    "id": entry_id,
                    "type": result.entry_type,
                    "title": result.title,
                },
            )

            # Schedule reminders if any
            for sched in result.schedules:
                await execute_insert(
                    self._conn,
                    "INSERT INTO schedules (entry_id, type, cron_expr, next_fire, timezone, remind_before) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (
                        entry_id,
                        sched.get("type", "reminder"),
                        sched.get("cron_expr"),
                        sched.get("next_fire"),
                        sched.get("timezone"),
                        sched.get("remind_before"),
                    ),
                )
                if sched.get("next_fire"):
                    await self.scheduler.add_reminder(
                        schedule_id=str(entry_id),
                        entry_title=result.title,
                        fire_time_iso=sched["next_fire"],
                    )

            # Suggest tags
            from gary.tags import suggest_tags, should_auto_accept

            suggested = await suggest_tags(self._conn, request.text, self.llm)
            auto_accept = await should_auto_accept(self._conn)

            log.info(
                "entry_saved",
                entry_id=entry_id,
                entry_type=result.entry_type,
                title=result.title,
            )

            saved_msg = f"Saved {result.entry_type}: {result.title}"

            if auto_accept and suggested:
                # User's past acceptance rate is high — auto-accept silently
                from gary.tags import record_tags
                await record_tags(self._conn, entry_id, suggested, suggested)
                return Response(
                    status="ok",
                    message=f"{saved_msg}\n  Tags: {', '.join(suggested)} (auto-accepted)",
                )
            elif suggested:
                # Ask the user to confirm tags
                return Response(
                    status="confirm",
                    message=saved_msg,
                    prompt=f"Suggested tags: {', '.join(suggested)}\nAccept? [enter=yes / type tags to replace / n=skip]",
                    entries=[{"id": entry_id, "suggested_tags": suggested}],
                )
            else:
                from gary.tags import record_tags
                await record_tags(self._conn, entry_id, [], [])
                return Response(status="ok", message=saved_msg)
        finally:
            if original_provider is not None:
                self.llm.provider = original_provider

    # ── Find handling ───────────────────────────────────────────────

    async def _handle_find(self, request: Request) -> Response:
        """Search entries and use LLM to answer the question."""
        rows = await execute(
            self._conn,
            "SELECT id, type, title, body, tags, sensitivity, created_at FROM entries "
            "ORDER BY created_at DESC LIMIT 50",
        )

        # Entry-level sensitivity check for cloud models (two-pass: pass 2)
        if self._active_provider_is_cloud and rows and not request.force_local and self._privacy_guard is not None:
            entry_ids = [row["id"] for row in rows]
            try:
                entry_sensitivity = await self._privacy_guard.check_entries(entry_ids)
                if entry_sensitivity.is_sensitive:
                    await self._privacy_guard.log_audit(
                        "find", self._active_model_name, entry_sensitivity, "pending"
                    )
                    return Response(
                        status="sensitive_warning",
                        message=(
                            f"⚠ Retrieved entries contain sensitive data ({entry_sensitivity.reason}).\n"
                            f"  You're using a cloud model ({self._active_model_name}). Send anyway?"
                        ),
                        prompt="[y = send to cloud / n = cancel / l = process locally this time]",
                        entries=[{"original_text": request.text, "sensitivity": entry_sensitivity.reason}],
                        model=self._active_model_name,
                    )
            except Exception:
                pass  # Non-fatal — proceed without entry-level check

        context_parts = []
        for row in rows:
            context_parts.append(
                f"[{row['type']}] {row['title']}"
                + (f": {row['body']}" if row["body"] else "")
            )
        context = "\n".join(context_parts) if context_parts else "No entries found."

        try:
            answer = await self.llm.query(request.text, context)
            if not answer or not answer.strip():
                return Response(status="ok", message="No answer from LLM. Raw entries:\n" + context)
            return Response(status="ok", message=answer)
        except Exception as exc:
            log.error("llm_query_failed", error=str(exc))
            return Response(status="ok", message="LLM unavailable. Raw entries:\n" + context)

    # ── List handling ───────────────────────────────────────────────

    async def _handle_list(self, request: Request) -> Response:
        """List entries with optional tag/type filter, pagination, and grouping."""
        tag_filter = request.args.get("tag")
        type_filter = request.args.get("type")
        group_by_tag = request.args.get("group_by_tag", False)
        limit = request.args.get("limit", 50)
        offset = request.args.get("offset", 0)

        # Group by tag: show all entries organized under their tags
        if group_by_tag:
            return await self._list_grouped_by_tag()

        if tag_filter:
            rows = await execute(
                self._conn,
                "SELECT id, type, title, tags, created_at FROM entries "
                "WHERE tags LIKE ? ESCAPE '\\' ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (_tag_like_pattern(tag_filter), limit, offset),
            )
        elif type_filter:
            rows = await execute(
                self._conn,
                "SELECT id, type, title, tags, created_at FROM entries "
                "WHERE type = ? ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (type_filter, limit, offset),
            )
        else:
            rows = await execute(
                self._conn,
                "SELECT id, type, title, tags, created_at FROM entries "
                "ORDER BY created_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            )

        entries = [dict(row) for row in rows]
        if not entries:
            msg = "No entries found"
            if tag_filter:
                msg += f" with tag '{tag_filter}'"
            return Response(status="ok", message=msg + ".", entries=[])

        lines = []
        for e in entries:
            tags = json.loads(e["tags"]) if e.get("tags") else []
            tag_str = f" [{', '.join(tags)}]" if tags else ""
            lines.append(f"[{e['id']}] ({e['type']}) {e['title']}{tag_str}")

        return Response(
            status="ok",
            message="\n".join(lines),
            entries=entries,
        )

    async def _list_grouped_by_tag(self) -> Response:
        """List all entries grouped by tag."""
        from gary.tags import get_all_tags

        all_tags = await get_all_tags(self._conn)
        if not all_tags:
            return Response(status="ok", message="No tags yet.", entries=[])

        lines = []
        for tag in all_tags:
            tag_name = tag["name"]
            rows = await execute(
                self._conn,
                "SELECT id, type, title FROM entries WHERE tags LIKE ? ESCAPE '\\' ORDER BY created_at DESC",
                (_tag_like_pattern(tag_name),),
            )
            if not rows:
                continue
            lines.append(f"\n  {tag_name} ({len(rows)})")
            for r in rows:
                lines.append(f"    [{r['id']}] ({r['type']}) {r['title']}")

        # Also show untagged entries
        untagged = await execute(
            self._conn,
            "SELECT id, type, title FROM entries WHERE tags IS NULL OR tags = '[]' ORDER BY created_at DESC",
        )
        if untagged:
            lines.append(f"\n  (untagged) ({len(untagged)})")
            for r in untagged:
                lines.append(f"    [{r['id']}] ({r['type']}) {r['title']}")

        if not lines:
            return Response(status="ok", message="No entries found.")

        return Response(status="ok", message="\n".join(lines))

    # ── Command handling ────────────────────────────────────────────

    async def _handle_command(self, request: Request) -> Response:
        """Handle sub-commands: remember, rules, rules_delete, undo, status, upcoming."""
        match request.command:
            case "remember":
                # Ask the LLM: is this a behavioral rule or factual info?
                classify_prompt = (
                    "Classify the following text as either a RULE or INFO.\n"
                    "A RULE tells me how to behave: reminders, preferences, constraints.\n"
                    '  Examples: "always remind me 1 week before annual fees", '
                    '"never schedule before 9am"\n'
                    "INFO is factual information to store and recall later.\n"
                    '  Examples: "my pharmacy is CVS on Main St", '
                    '"the wifi password is trout2024", billing details, account info\n\n'
                    "Return ONLY one word: RULE or INFO\n\n"
                    f"Text: {request.text}\n"
                    "Classification:"
                )
                try:
                    classification = (await self.llm.query(classify_prompt, "")).strip().upper()
                except Exception:
                    classification = "RULE"  # default to rule on LLM failure

                if "INFO" in classification:
                    # Save as a note entry
                    return await self._handle_input(
                        Request(type="input", text=request.text)
                    )
                else:
                    # Save as a rule
                    rule_id = await add_rule(
                        self._conn,
                        text=request.text,
                        rule_type=request.args.get("type", "general"),
                    )
                    return Response(
                        status="ok",
                        message=f"Rule #{rule_id} saved: {request.text[:80]}...",
                    )

            case "rules":
                rules = await get_active_rules(self._conn)
                if not rules:
                    return Response(status="ok", message="No active rules.")
                lines = []
                for r in rules:
                    lines.append(f"[{r['id']}] ({r['type']}) {r['text']}")
                return Response(status="ok", message="\n".join(lines))

            case "rules_show":
                rule_id = request.args.get("id")
                if rule_id is None:
                    return Response(status="error", message="Missing rule id.")
                rows = await execute(
                    self._conn,
                    "SELECT * FROM rules WHERE id = ?",
                    (int(rule_id),),
                )
                if not rows:
                    return Response(status="error", message=f"Rule #{rule_id} not found.")
                r = rows[0]
                return Response(
                    status="ok",
                    message=f"Rule #{r['id']}\nType: {r['type']}\nActive: {r['active']}\nCreated: {r['created_at']}\n\n{r['text']}",
                )

            case "rules_delete":
                rule_id = request.args.get("id")
                if rule_id is None:
                    return Response(status="error", message="Missing rule id.")
                deleted = await delete_rule(self._conn, int(rule_id))
                if deleted:
                    return Response(
                        status="ok",
                        message=f"Rule #{rule_id} deleted.",
                    )
                return Response(
                    status="error",
                    message=f"Rule #{rule_id} not found.",
                )

            case "undo":
                result = await pop_undo(self._conn)
                if result is None:
                    return Response(status="ok", message="Nothing to undo.")
                return Response(
                    status="ok",
                    message=f"Undone: {result['action_type']}",
                )

            case "status":
                report = await generate_status(
                    self._conn,
                    self.metrics,
                    pid=os.getpid(),
                    start_time=self.start_time,
                )
                return Response(status="ok", message=report)

            case "upcoming":
                rows = await execute(
                    self._conn,
                    "SELECT s.id AS schedule_id, s.next_fire, s.type AS schedule_type, "
                    "e.id AS entry_id, e.title, e.type AS entry_type "
                    "FROM schedules s JOIN entries e ON s.entry_id = e.id "
                    "WHERE s.next_fire IS NOT NULL "
                    "ORDER BY s.next_fire ASC LIMIT 20",
                )
                if not rows:
                    return Response(status="ok", message="No upcoming schedules.")
                lines = []
                for r in rows:
                    lines.append(
                        f"[{r['schedule_id']}] {r['next_fire']} - "
                        f"({r['entry_type']}) {r['title']}"
                    )
                return Response(status="ok", message="\n".join(lines))

            case "delete":
                entry_id = request.args.get("id")
                if not entry_id:
                    return Response(status="error", message="Missing entry ID.")
                # Snapshot for undo before deleting
                rows = await execute(
                    self._conn,
                    "SELECT * FROM entries WHERE id = ?",
                    (int(entry_id),),
                )
                if not rows:
                    return Response(status="error", message=f"Entry {entry_id} not found.")
                entry = dict(rows[0])
                await execute_write(
                    self._conn,
                    "DELETE FROM entries WHERE id = ?",
                    (int(entry_id),),
                )
                # Store snapshot as JSON for undo — avoids SQL injection from entry content
                await push_undo(
                    self._conn,
                    action_type="delete_entry",
                    inverse_sql=(
                        "INSERT INTO entries (id, type, title, body, structured, sensitivity, tags) "
                        "VALUES (:id, :type, :title, :body, :structured, :sensitivity, :tags)"
                    ),
                    entry_snapshot=entry,
                )
                return Response(status="ok", message=f"Deleted: {entry['title']}")

            case "tags":
                from gary.tags import get_all_tags
                tags = await get_all_tags(self._conn)
                if not tags:
                    return Response(status="ok", message="No tags yet. Tags are created when you add entries.")
                lines = []
                for t in tags:
                    source = "  (you)" if t["suggested_by"] == "user" else ""
                    lines.append(f"  {t['name']} ({t['usage_count']}){source}")
                return Response(status="ok", message="Tags:\n" + "\n".join(lines))

            case "tags_add":
                from gary.tags import record_tags
                entry_id = request.args.get("id")
                new_tags = request.args.get("tags", [])
                if not entry_id or not new_tags:
                    return Response(status="error", message="Usage: gary tags add <entry_id> <tag> [tag...]")
                # Get current tags
                rows = await execute(self._conn, "SELECT tags FROM entries WHERE id = ?", (int(entry_id),))
                if not rows:
                    return Response(status="error", message=f"Entry {entry_id} not found.")
                current = json.loads(rows[0]["tags"]) if rows[0]["tags"] else []
                merged = list(dict.fromkeys(current + [t.lower() for t in new_tags]))
                await record_tags(self._conn, int(entry_id), current, merged)
                return Response(status="ok", message=f"Tags updated: {', '.join(merged)}")

            case "tags_remove":
                entry_id = request.args.get("id")
                rm_tags = set(t.lower() for t in request.args.get("tags", []))
                if not entry_id or not rm_tags:
                    return Response(status="error", message="Usage: gary tags remove <entry_id> <tag> [tag...]")
                rows = await execute(self._conn, "SELECT tags FROM entries WHERE id = ?", (int(entry_id),))
                if not rows:
                    return Response(status="error", message=f"Entry {entry_id} not found.")
                current = json.loads(rows[0]["tags"]) if rows[0]["tags"] else []
                updated = [t for t in current if t not in rm_tags]
                await execute_write(self._conn, "UPDATE entries SET tags = ? WHERE id = ?", (json.dumps(updated), int(entry_id)))
                removed = rm_tags & set(current)
                return Response(status="ok", message=f"Removed: {', '.join(removed)}" if removed else "No matching tags found.")

            case "tags_delete":
                from gary.tags import merge_tags
                tag_name = request.args.get("name", "")
                if not tag_name:
                    return Response(status="error", message="Usage: gary tags delete <tag>")
                # Remove from all entries
                rows = await execute(self._conn, "SELECT id, tags FROM entries WHERE tags LIKE ? ESCAPE '\\'", (_tag_like_pattern(tag_name),))
                count = 0
                for row in rows:
                    current = json.loads(row["tags"]) if row["tags"] else []
                    if tag_name in current:
                        current.remove(tag_name)
                        await execute_write(self._conn, "UPDATE entries SET tags = ? WHERE id = ?", (json.dumps(current), row["id"]))
                        count += 1
                # Remove from vocabulary
                await execute_write(self._conn, "DELETE FROM tags WHERE name = ?", (tag_name,))
                return Response(status="ok", message=f"Deleted tag '{tag_name}' (removed from {count} entries).")

            case "tags_orphans":
                # Find tags in the vocabulary that no entry uses
                all_tags = await execute(self._conn, "SELECT name FROM tags ORDER BY name")
                orphans = []
                for t in all_tags:
                    rows = await execute(
                        self._conn,
                        "SELECT id FROM entries WHERE tags LIKE ? ESCAPE '\\' LIMIT 1",
                        (_tag_like_pattern(t["name"]),),
                    )
                    if not rows:
                        orphans.append({"name": t["name"]})
                if not orphans:
                    return Response(status="ok", message="No orphaned tags.", entries=[])
                return Response(
                    status="ok",
                    message=f"Found {len(orphans)} orphaned tag(s).",
                    entries=orphans,
                )

            case "tags_merge":
                from gary.tags import merge_tags
                old = request.args.get("old", "")
                new = request.args.get("new", "")
                if not old or not new:
                    return Response(status="error", message="Usage: gary tags merge <old> <new>")
                count = await merge_tags(self._conn, old, new)
                return Response(status="ok", message=f"Merged '{old}' into '{new}' ({count} entries updated).")

            case "model":
                is_cloud = "cloud" if self._active_provider_is_cloud else "local"
                return Response(
                    status="ok",
                    message=f"Current model: {self._active_model_name} ({is_cloud})",
                    model=self._active_model_name,
                )

            case "model_set":
                name = request.args.get("name", "")
                error = await self._switch_model(name)
                if error:
                    return Response(status="error", message=error, model=self._active_model_name)
                is_cloud = "cloud" if self._active_provider_is_cloud else "local"
                return Response(
                    status="ok",
                    message=f"Switched to {name} ({is_cloud}).",
                    model=self._active_model_name,
                )

            case "model_list":
                lines = ["Models:"]
                for pname in get_all_provider_names():
                    cls = PROVIDERS[pname]
                    locality = "local" if cls.is_local else "cloud"
                    active = " ← active" if pname == self._active_model_name else ""
                    lines.append(f"  {pname:<14} {locality:<8}{active}")
                return Response(
                    status="ok",
                    message="\n".join(lines),
                    model=self._active_model_name,
                )

            case "shutdown":
                import signal
                log.info("shutdown_requested")
                os.kill(os.getpid(), signal.SIGTERM)
                return Response(status="ok", message="Gary daemon shutting down.")

            case _:
                return Response(
                    status="error",
                    message=f"Unknown command: {request.command}",
                )

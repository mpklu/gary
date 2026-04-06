# Gary Command Reference

Complete documentation of all gary commands with examples.

---

## Quick Reference

```
gary "..."                Natural language input (save or query, auto-detected)
gary find "..."           Search entries explicitly
gary list [tag]           List entries, optionally by tag
gary upcoming             Next 7 days of reminders
gary today                Today's reminders
gary remember "..."       Save a rule or info (auto-classified)
gary delete <id>          Delete an entry
gary undo                 Undo the last action
gary status               Daemon health report
gary start [-f]           Start the daemon
gary stop                 Stop the daemon
gary restart [-f]         Restart the daemon
gary setup                First-run wizard
gary reset                [DEV] Factory reset — wipe all data
gary rules                Manage rules
gary tags                 Manage tags
gary config               Configure settings
gary backup               Manage backups
gary model [name]         Show/switch LLM provider
gary model --list         List available providers
gary debug                Diagnostic tools
gary benchmark            Run model quality benchmark
```

---

## Natural Language Input

The default action. Gary auto-detects whether you're asking a question or providing information.

**Saving information:**

```bash
gary "Netflix renews on the 15th, $15.99/month"
# Saved subscription: Netflix — $15.99/mo, renews 15th
# Suggested tags: streaming, monthly
# Accept? [enter=yes / type tags to replace / n=skip]:

gary "Lisinopril 10mg, refill every 30 days from CVS"
# Saved prescription: Lisinopril 10mg

gary "need to renew car registration by April 20"
# Saved task: renew car registration, due Apr 20

gary "the wifi password at the cabin is trout2024"
# Saved note: the wifi password at the cabin is trout2024
```

**Asking questions** (auto-detected by question words, "?", "show me", "tell me", "list", etc.):

```bash
gary "when does Netflix renew?"
# Netflix renews on the 15th for $15.99/month.

gary "what medications am I taking?"
# Lisinopril 10mg, refill every 30 days from CVS.

gary "show me my subscriptions"
# [1] (subscription) Netflix — $15.99/mo

gary "tell me about my mapbox account"
# You registered a Mapbox account with your AAdvantage Citi Card...

gary "list all prescriptions"
# [2] (prescription) Lisinopril 10mg
```

---

## gary find

Explicitly search entries. Use this when the auto-detection doesn't pick up your query.

```bash
gary find "mapbox credit card"
gary find "what did I order last week"
gary find "cabin wifi"
```

---

## gary list

List entries with pagination, optional tag filtering, and grouping.

**Basic usage (paginated, 5 at a time):**

```bash
gary list                    # 5 entries at a time, enter=next page, q=quit
gary list streaming          # entries tagged "streaming" (paginated)
gary list -n 10              # 10 per page
gary list --all              # show everything, no paging
```

**Group by tag:**

```bash
gary list --by-tag
#
#   streaming (3)
#     [1] (subscription) Netflix
#     [5] (subscription) Hulu
#     [7] (note) streaming comparison
#   health (2)
#     [2] (prescription) Lisinopril
#     [8] (note) pharmacy hours
#   (untagged) (1)
#     [4] (note) random thought
```

**Output format:**

```
[1] (subscription) Netflix — $15.99/mo [streaming, monthly]
[2] (prescription) Lisinopril 10mg [health, daily]
[3] (note) cabin wifi password [travel, cabin]

More entries? [enter=next / q=quit]:
```

**Options:**

| Flag | Default | Description |
|------|---------|-------------|
| `-n, --count` | 5 | Entries per page |
| `--all` | off | Show all entries, no paging |
| `--by-tag` | off | Group entries by tag |

---

## gary upcoming

Show reminders and events for the next 7 days.

```bash
gary upcoming
# [1] 2026-04-15T09:00:00 - (subscription) Netflix renewal
# [2] 2026-04-20T09:00:00 - (task) renew car registration
```

---

## gary today

Show today's reminders and events.

```bash
gary today
```

---

## gary remember

Save a rule or information. Gary auto-classifies:

- **Rules** (behavioral directives) go to the rules table:

```bash
gary remember "always remind me 1 week before any annual fee"
# Rule #1 saved: always remind me 1 week before any annual fee

gary remember "never schedule anything before 9am"
# Rule #2 saved: never schedule anything before 9am
```

- **Information** (factual data) goes to entries:

```bash
gary remember "my pharmacy is CVS on Main Street"
# Saved note: my pharmacy is CVS on Main Street

gary remember "the garage door code is 4829"
# Saved note: the garage door code is 4829
```

---

## gary delete

Delete an entry by ID.

```bash
gary delete 5
# Deleted: cabin wifi password
```

The deletion is undoable — use `gary undo` to restore.

---

## gary undo

Undo the last action (add, edit, or delete). Persistent across daemon restarts.

```bash
gary undo
# Undid insert_entry action.
```

The undo stack holds up to 20 actions, pruned after 24 hours.

---

## gary status

Show a comprehensive daemon health report.

```bash
gary status
# Gary Status Report
#
# Daemon:        running (PID 12345, uptime: 3h 15m)
# Python:        3.12.0
# DB:            encrypted, 47 entries, 0.3 MB
# Schedules:     5 active
# Rules:         3 active
#
# LLM Quality (this session):
#   Classifications: 47
#   Fallback rate:   13%
#   Extraction success: 94%
#   Extraction retries: 6%
```

---

## Daemon Management

### gary start

Start the daemon in the background (default).

```bash
gary start              # background
gary start -f           # foreground (Ctrl+C to stop, useful for debugging)
gary start --foreground # same as -f
```

### gary stop

Stop the running daemon.

```bash
gary stop
# Gary daemon shutting down.
```

### gary restart

Stop and restart the daemon. Picks up code changes.

```bash
gary restart            # background
gary restart -f         # foreground
```

### gary daemon start/stop

Aliases for backward compatibility:

```bash
gary daemon start       # same as gary start
gary daemon stop        # same as gary stop
```

---

## Rules

### gary rules

List all active rules.

```bash
gary rules
# [1] (general) always remind me 1 week before any annual fee
# [2] (general) never schedule anything before 9am
```

### gary rules show

Show details of a specific rule.

```bash
gary rules show 1
# Rule #1
# Type: general
# Active: 1
# Created: 2026-04-03T10:30:00
#
# always remind me 1 week before any annual fee
```

### gary rules delete

Delete a rule by ID.

```bash
gary rules delete 2
# Rule #2 deleted.
```

---

## Tags

Tags are your organizational vocabulary. They're suggested by the LLM and confirmed by you.

### gary tags

List all known tags with usage counts.

```bash
gary tags
# Tags:
#   streaming (5)
#   monthly (4)
#   health (3)
#   billing (2)  (you)
#   car (1)
```

Tags marked `(you)` were created by you, not suggested by the LLM.

### gary tags add

Add tags to an entry.

```bash
gary tags add 1 streaming entertainment
# Tags updated: streaming, monthly, entertainment
```

### gary tags remove

Remove tags from an entry.

```bash
gary tags remove 1 entertainment
# Removed: entertainment
```

### gary tags delete

Delete a tag from all entries and the vocabulary.

```bash
gary tags delete "old-project"
# Deleted tag 'old-project' (removed from 3 entries).
```

### gary tags merge

Merge one tag into another across all entries. Useful for consolidating tag sprawl.

```bash
gary tags merge "streaming" "media"
# Merged 'streaming' into 'media' (5 entries updated).
```

### gary tags prune

Find and delete orphaned tags (in vocabulary but not used by any entry).

```bash
gary tags prune
# Found 3 orphaned tag(s):
#
#   old-project — delete? (y, n, all, quit) [y]: y
#   temp — delete? (y, n, all, quit) [y]: n
#   misc — delete? (y, n, all, quit) [y]: all
#
# Done. Deleted: 2, Kept: 1
```

Options per tag: `y` = delete, `n` = keep, `all` = delete all remaining, `quit` = stop.

---

## Configuration

### gary config

Interactive configuration wizard. Walks through all settings.

```bash
gary config
# Gary Configuration
# 1. Identity — Name: Gary [change? y/N]
# 2. Reminders — Default lead time: 3d [change? y/N]
# ...
```

### gary config show

Show all current settings.

```bash
gary config show
# name = Gary
# log_level = INFO
# ...
```

### gary config name

Set the personality name.

```bash
gary config name "Jarvis"
# Set name = Jarvis
```

### gary config llm

Set the LLM provider.

```bash
gary config llm "llama3"
# Set llm = llama3
```

### gary config export / import

Export settings to YAML (for migration/sharing) or import from YAML.

```bash
gary config export ~/gary-config.yaml
# Config exported to /Users/you/gary-config.yaml

gary config import ~/gary-config.yaml
# Imported 5 settings from /Users/you/gary-config.yaml
```

---

## Model Management

### gary model

Show the current LLM provider and status.

```bash
gary model
# Current model: ollama (local)
```

### gary model [name]

Switch to a different LLM provider.

```bash
gary model gemini
# Switched to gemini (cloud)
# Note: cloud providers may send data externally. See Privacy Guard below.

gary model ollama
# Switched to ollama (local)
```

If the provider is not configured, Gary will prompt you to set it up:

```bash
gary model claude
# Provider 'claude' not configured yet.
# Run: gary config llm claude
# Then set your API key in the configuration wizard.
```

### gary model --list

List all available providers, marking the current one.

```bash
gary model --list
# Available LLM providers:
#
#   * ollama (local)  — default, no setup required
#     gemini (cloud)  — requires Google API key
#     claude (cloud)  — requires Anthropic API key
```

### Privacy Guard

When switching to a cloud provider or when sending information to a cloud LLM, Gary's Privacy Guard performs a two-pass safety check:

1. **Input check:** scans your natural language request for sensitive patterns (passwords, credit cards, SSNs, etc.)
2. **Entry check:** retrieves matching entries from your local database and checks them for sensitive fields (insurance IDs, account numbers, medical data, etc.)

If sensitive data is detected, Gary displays a warning:

```bash
gary "what medications am I taking?"
#
# Privacy Warning
# ════════════════════════════════════════
# This query may involve sensitive data:
#   • medical/health information (prescriptions)
#
# Sending to cloud LLM will share:
#   [2] Lisinopril 10mg, refill every 30 days from CVS
#
# Proceed? [y=send / n=cancel / l=show details]:
```

**Options:**

| Option | Action |
|--------|--------|
| `y` | Send the data to the cloud LLM and proceed |
| `n` | Cancel the query without sending anything |
| `l` | Show full details of what will be sent |

**Note:** Privacy Guard only activates for cloud providers. Local LLM (ollama) never triggers warnings—all data stays on your machine.

---

## Backup

### gary backup now

Create an encrypted backup immediately.

```bash
gary backup now
# Backup created: ~/.gary/backups/gary-backup-20260403T030000Z.age
```

### gary backup list

List available backups.

```bash
gary backup list
# gary-backup-20260403T030000Z.age (14.2 KB)
# gary-backup-20260402T030000Z.age (13.8 KB)
```

### gary backup verify

Verify a backup's integrity without restoring.

```bash
gary backup verify latest
# Backup valid: 7 tables, 47 entries
```

### gary backup restore

Restore from a backup.

```bash
gary backup restore latest
```

---

## Debug

### gary debug analyze

LLM-powered analysis of recent daemon logs.

```bash
gary debug analyze
# Found 2 issues:
# 1. WARN: ollama timeout (3 occurrences, 2-3 AM)
#    Likely cause: backup job competing with LLM
# 2. ERROR: Telegram send failed (1 occurrence)
#    Cause: network timeout, retry succeeded
```

### gary debug export

Export a diagnostic bundle (redacted, no personal data) for analysis by external AI agents.

```bash
gary debug export
# Diagnostic bundle created: ~/.gary/debug/gary-debug-2026-04-03.tar.gz
# Contains: redacted logs, config, system info, ANALYZE.md
# Safe to share — no personal data included.
```

The bundle includes an `ANALYZE.md` prompt file that Claude Code or Gemini CLI can use to analyze the logs:

```bash
# In Claude Code:
claude "Analyze the gary debug bundle at ~/.gary/debug/gary-debug-2026-04-03.tar.gz"
```

---

## Benchmark

### gary benchmark

Run the benchmark corpus against a live ollama model to measure classification accuracy, extraction quality, sensitivity detection, and latency.

```bash
gary benchmark
# Gary Benchmark — 46 test cases (model: llama3)
#
# Classification:            29/36 (81%)
# Extraction accuracy:       22/28 (79%)
# Fallback-to-note:          7/36 (19%)
# JSON compliance (1st try): 24/36 (67%)
# Sensitivity accuracy:      7/10 (70%)
# Avg latency:               2100ms
```

### gary benchmark --model

Test a specific model:

```bash
gary benchmark --model gemma4:e4b
```

### gary benchmark --compare

Side-by-side comparison of two models. Results saved to `~/.gary/benchmarks/`.

```bash
gary benchmark --compare llama3 gemma4:e4b
# Gary Benchmark — 46 test cases
#
#                            llama3      gemma4:e4b
# Classification:            29/36 (81%) 34/36 (94%)
# Extraction accuracy:       22/28 (79%) 26/28 (93%)
# ...
```

Requires ollama running with both models pulled.

### gary benchmark --runs

Run each entry multiple times and use majority voting:

```bash
gary benchmark --model gemma4:e4b --runs 3
```

### gary benchmark --prompt-style

Select prompt format for the model:

```bash
gary benchmark --prompt-style system-prompt
gary benchmark --prompt-style tool-calling
```

### gary benchmark --out

Save results to a specific file:

```bash
gary benchmark --model llama3 --out run1.json
```

### gary benchmark --compare-files

Compare two saved result files (offline, no ollama needed):

```bash
gary benchmark --compare-files run1.json run2.json
```

---

## Setup

### gary setup

First-run interactive wizard. Run this once after installation.

```bash
gary setup
# Gary Setup Wizard
# [1/4] Encryption — creating keys, storing in Keychain
# [2/4] Database — initializing encrypted database
# [3/4] Ollama — checking for AI model
# [4/4] Daemon — installing launchd service
# Setup complete!
```

### gary reset

**Dev/alpha builds only.** Factory reset — wipes all data and starts fresh. Hidden from `--help` in release builds.

```bash
gary reset
# This will PERMANENTLY DELETE all Gary data:
#   - Database (all entries, rules, tags)
#   - Backups
#   - Logs
#   - Keychain entries (encryption keys)
#
# Are you sure? This cannot be undone [y/N]: y
# Really sure? Type 'yes' to confirm [y/N]: y
#   Removed gary.db
#   Removed backups/
#   Removed logs/
#   Removed Keychain entries
#   Removed launchd service
#
# Factory reset complete. Run 'gary setup' to start fresh.
```

Skip confirmation with `-y`:

```bash
gary reset -y
```

Only available when the version string contains `a` (alpha), `b` (beta), `rc`, or `dev`. Production builds (e.g., `1.0.0`) hide this command entirely.

# Gary

A privacy-first personal assistant that runs as a macOS daemon. Tell it anything in natural language — subscriptions, prescriptions, tasks, contacts, purchases — and it organizes, stores, and reminds you automatically.

All data is encrypted at rest. The default LLM runs locally (Llama 3 8B via ollama). Nothing leaves your machine unless you opt in.

## Features

- **Natural language input** — just tell Gary what you need to remember
- **Local LLM** — Llama 3 8B via ollama, no cloud dependency
- **Encrypted storage** — SQLCipher (AES-256) database, secrets in macOS Keychain
- **Smart skills** — subscription tracking, prescription management, task management, general notes
- **Scheduled reminders** — macOS notifications via APScheduler
- **Rules system** — persistent directives that influence Gary's behavior (`gary remember "always remind me 1 week before annual fees"`)
- **Encrypted backups** — age-encrypted, safe to store on any cloud drive
- **Undo** — persistent undo stack survives daemon crashes
- **Debug tools** — LLM-powered log analysis, exportable diagnostic bundles for external AI agents
- **Interactive config** — `gary config` walks through all settings
- **Extensible** — YAML-based skill definitions (v2+)

## Quick Start

### One-Line Install

The install script checks everything, installs what's missing, and guides you through:

```bash
git clone https://github.com/mpklu/gary.git
cd gary
bash install.sh
```

It will check/install: Homebrew, Python 3.12+, age (encryption), ollama (local AI), and the llama3 model. Every install step asks for your confirmation first.

After the script finishes, run the setup wizard:

```bash
gary setup        # creates encryption keys, initializes database, starts daemon
gary daemon start
```

### Manual Install (developers)

If you prefer to manage prerequisites yourself:

**Prerequisites:** macOS 13+, [uv](https://docs.astral.sh/uv/), [ollama](https://ollama.ai), [age](https://age-encryption.org)

```bash
git clone https://github.com/mpklu/gary.git
cd gary
uv tool install --editable . --python ">=3.12"
gary setup
gary daemon start
```

For development with tests:

```bash
uv sync --dev           # creates venv + installs all deps including test tools
uv run pytest tests/ -v # run tests inside the managed venv
```

### Use it

```bash
# Tell Gary anything
gary "Netflix renews on the 15th, $15.99/month"
gary "Lisinopril 10mg, refill every 30 days"
gary "need to renew car registration by April 20"
gary "the wifi password at the cabin is trout2024"

# Search your entries
gary find "when does Netflix renew?"
gary find "what medications am I taking?"

# Browse
gary list subscription
gary list prescription
gary upcoming
gary today

# Rules
gary remember "always remind me 1 week before any annual fee"
gary rules

# Manage
gary edit 42
gary delete 42
gary undo

# Status and config
gary status
gary config
gary config show
```

### Backup and restore

```bash
gary backup now
gary backup list
gary backup verify latest
gary backup restore latest
```

### Debug

```bash
gary debug analyze          # LLM-powered log analysis
gary debug export           # diagnostic bundle for external AI agents
```

## Architecture

```
gary CLI  <-- Unix socket -->  gary daemon
                                 |-- LLM Engine (ollama)
                                 |-- Skill Router (subscription, prescription, task, note)
                                 |-- Scheduler (APScheduler v4)
                                 |-- SQLCipher DB (encrypted)
                                 |-- Backup Manager (age encryption)
                                 |-- Rules Engine
                                 |-- Metrics Tracker
```

- **CLI** — thin Click client, sends JSON over Unix socket
- **Daemon** — single asyncio event loop, manages all components
- **Skills** — classify input, extract structured data, create entries with schedules
- **Storage** — SQLCipher encrypted SQLite, all secrets in macOS Keychain
- **Reminders** — APScheduler v4 fires macOS notifications via osascript

## Security

- Database encrypted with SQLCipher (AES-256), passphrase in macOS Keychain
- Backups encrypted with [age](https://age-encryption.org), safe to store anywhere
- Unix socket with 0600 permissions — only your user can connect
- No network listeners — daemon only makes outbound calls to local ollama
- Logs never contain entry content at INFO level or above

## Development

```bash
# Set up dev environment (creates venv, installs all dependencies)
uv sync --dev

# Run tests
uv run pytest tests/ -v

# Run with coverage
uv run pytest tests/ --cov=gary --cov-report=term-missing
```

## Roadmap

- **v2** — Telegram bot, macOS Calendar/Contacts integration, LLM provider abstraction (Claude, OpenAI), privacy guard, entry links, payment methods, learning engine
- **v3** — Google services (Drive, Calendar, Gmail, Photos), web search, MCP server, custom YAML skills with script hooks, proactive suggestions

## Uninstall

The uninstall script only removes what the installer installed (tracked in `~/.gary/install.log`):

```bash
bash uninstall.sh
```

It will ask about each component individually — you can keep things like Python or ollama if other apps use them. Your data directory (`~/.gary/`) and Keychain entries require separate explicit confirmation before removal.

## License

MIT


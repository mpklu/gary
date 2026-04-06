#!/bin/bash
# Gary — Uninstaller
# Only removes what the installer installed (tracked in ~/.gary/install.log).

set -uo pipefail

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
DIM='\033[2m'
RESET='\033[0m'

ok()   { echo -e "  ${GREEN}✓${RESET} $1"; }
info() { echo -e "  ${BLUE}→${RESET} $1"; }
warn() { echo -e "  ${YELLOW}!${RESET} $1"; }
fail() { echo -e "  ${RED}✗${RESET} $1"; }

ask() {
    local prompt="$1"
    local default="${2:-n}"
    if [[ "$default" == "y" ]]; then
        read -rp "  $prompt [Y/n] " answer
        answer="${answer:-y}"
    else
        read -rp "  $prompt [y/N] " answer
        answer="${answer:-n}"
    fi
    [[ "$answer" == "y" || "$answer" == "Y" ]]
}

GARY_DIR="$HOME/.gary"
INSTALL_LOG="$GARY_DIR/install.log"

echo ""
echo -e "${BOLD}Gary — Uninstaller${RESET}"
echo ""

if [[ ! -f "$INSTALL_LOG" ]]; then
    fail "No install log found at $INSTALL_LOG"
    echo "  Cannot determine what was installed. Nothing will be removed."
    exit 1
fi

echo "  The installer recorded these components:"
echo ""
while IFS= read -r line; do
    echo -e "    ${DIM}•${RESET} $line"
done < "$INSTALL_LOG"
echo ""

if ! ask "Proceed with uninstall?" "n"; then
    echo "  Cancelled."
    exit 0
fi

echo ""

# ─── Stop Gary daemon ────────────────────────────────────────────────────────

PLIST="$HOME/Library/LaunchAgents/com.gary.daemon.plist"
if [[ -f "$PLIST" ]]; then
    info "Stopping Gary daemon..."
    launchctl unload "$PLIST" 2>/dev/null || true
    rm -f "$PLIST"
    ok "Daemon stopped and launchd service removed"
fi

# ─── Remove components based on install log ──────────────────────────────────

while IFS= read -r entry; do
    case "$entry" in
        uv-tool:gary)
            info "Removing Gary (installed via uv)..."
            uv tool uninstall gary 2>/dev/null && ok "Gary removed" || warn "Gary not found in uv tools"
            ;;
        brew:uv)
            if ask "Remove uv (Python package manager)? Other projects may use it." "n"; then
                brew uninstall uv 2>/dev/null && ok "uv removed" || warn "Could not remove uv"
            else
                ok "Keeping uv"
            fi
            ;;
        brew:age)
            if ask "Remove age (encryption tool)?" "n"; then
                brew uninstall age 2>/dev/null && ok "age removed" || warn "Could not remove age"
            else
                ok "Keeping age"
            fi
            ;;
        cask:ollama)
            if ask "Remove ollama (local AI engine)?" "n"; then
                brew uninstall --cask ollama 2>/dev/null && ok "ollama removed" || warn "Could not remove ollama"
            else
                ok "Keeping ollama"
            fi
            ;;
        ollama-model:*)
            MODEL="${entry#ollama-model:}"
            if command -v ollama &>/dev/null; then
                if ask "Remove AI model ($MODEL)? (frees ~4.7 GB)" "n"; then
                    ollama rm "$MODEL" 2>/dev/null && ok "Model $MODEL removed" || warn "Could not remove model"
                else
                    ok "Keeping model $MODEL"
                fi
            fi
            ;;
        homebrew)
            warn "Homebrew was installed by Gary's installer, but it's likely used by other apps."
            echo "  To remove it manually: /bin/bash -c \"\$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/uninstall.sh)\""
            ;;
        gary-dir:*)
            DIR="${entry#gary-dir:}"
            info "Gary source code is at: $DIR (not removed — delete manually if desired)"
            ;;
    esac
done < "$INSTALL_LOG"

# ─── Gary data directory ─────────────────────────────────────────────────────

echo ""
echo -e "${BOLD}Gary's data directory: $GARY_DIR${RESET}"
echo ""
echo "  This contains your encrypted database, backups, logs, and keys."
echo "  If you delete it, all your stored data will be permanently lost."
echo ""

if ask "Delete Gary's data directory? (IRREVERSIBLE)" "n"; then
    if ask "Are you sure? This cannot be undone." "n"; then
        rm -rf "$GARY_DIR"
        ok "Data directory removed"
    else
        ok "Keeping data directory"
    fi
else
    ok "Keeping data directory at $GARY_DIR"
fi

# ─── Keychain entries ────────────────────────────────────────────────────────

echo ""
if ask "Remove Gary's Keychain entries (encryption keys, tokens)?" "n"; then
    security delete-generic-password -s "com.gary.assistant" -a "db_passphrase" 2>/dev/null || true
    security delete-generic-password -s "com.gary.assistant" -a "age_public_key" 2>/dev/null || true
    security delete-generic-password -s "com.gary.assistant" -a "age_identity_path" 2>/dev/null || true
    ok "Keychain entries removed"
    warn "If you kept backups, you will need the age key to restore them."
    warn "Make sure your age key is backed up in a password manager."
else
    ok "Keeping Keychain entries"
fi

echo ""
echo -e "${GREEN}${BOLD}  Uninstall complete.${RESET}"
echo ""

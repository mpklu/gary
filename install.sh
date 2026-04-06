#!/bin/bash
# Gary — Personal Assistant Installer
# Usage: bash install.sh
#
# This script checks all prerequisites and installs Gary interactively.
# Safe to re-run — skips anything already installed.

set -euo pipefail

# ─── Colors and formatting ───────────────────────────────────────────────────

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
step() { echo -e "\n${BOLD}[$1/$TOTAL_STEPS] $2${RESET}"; }

ask() {
    local prompt="$1"
    local default="${2:-y}"
    if [[ "$default" == "y" ]]; then
        read -rp "  $prompt [Y/n] " answer
        answer="${answer:-y}"
    else
        read -rp "  $prompt [y/N] " answer
        answer="${answer:-n}"
    fi
    [[ "$answer" == "y" || "$answer" == "Y" ]]
}

TOTAL_STEPS=6

# Detect system RAM in GB
detect_ram_gb() {
    local ram_bytes
    ram_bytes=$(sysctl -n hw.memsize 2>/dev/null)
    if [[ -z "$ram_bytes" ]]; then
        echo "0"
        return
    fi
    echo $((ram_bytes / 1073741824))
}

# Recommend model based on RAM
recommend_model() {
    local ram_gb=$1
    if [[ $ram_gb -ge 48 ]]; then
        echo "gemma4:26b"
    elif [[ $ram_gb -ge 24 ]]; then
        echo "gemma4:e4b"
    elif [[ $ram_gb -ge 16 ]]; then
        echo "gemma4:e2b"
    else
        echo "llama3"
    fi
}

# ─── Install log ─────────────────────────────────────────────────────────────
# Tracks what this script installs so uninstall.sh can reverse it.

GARY_DIR="$HOME/.gary"
INSTALL_LOG="$GARY_DIR/install.log"
mkdir -p "$GARY_DIR"

# Clear log on fresh install (re-run rebuilds it)
> "$INSTALL_LOG"

log_installed() {
    echo "$1" >> "$INSTALL_LOG"
}

# ─── Header ──────────────────────────────────────────────────────────────────

echo ""
echo -e "${BOLD}Gary — Personal Assistant Installer${RESET}"
echo -e "${DIM}Privacy-first. Local AI. Encrypted storage.${RESET}"
echo ""

# ─── Step 1: Check operating system ─────────────────────────────────────────

step 1 "Checking operating system"

OS="$(uname -s)"
if [[ "$OS" != "Darwin" ]]; then
    fail "Gary requires macOS. Detected: $OS"
    echo ""
    echo "  Gary uses macOS-specific features (Keychain, launchd, osascript)"
    echo "  that are not available on other operating systems."
    echo ""
    exit 1
fi
ok "macOS detected"

# Check macOS version
MACOS_VERSION="$(sw_vers -productVersion)"
MACOS_MAJOR="$(echo "$MACOS_VERSION" | cut -d. -f1)"

if [[ "$MACOS_MAJOR" -lt 13 ]]; then
    fail "macOS 13 (Ventura) or later is required. You have: $MACOS_VERSION"
    echo ""
    echo "  Gary needs macOS 13+ for Keychain APIs and security features."
    echo "  Please update your Mac before installing."
    echo ""
    exit 1
fi
ok "macOS $MACOS_VERSION"

# Check architecture
ARCH="$(uname -m)"
if [[ "$ARCH" == "arm64" ]]; then
    ok "Apple Silicon ($ARCH) — great for local AI"
elif [[ "$ARCH" == "x86_64" ]]; then
    ok "Intel ($ARCH) — local AI will be slower but works"
else
    warn "Unknown architecture: $ARCH — proceeding anyway"
fi

# ─── Step 2: Homebrew + uv ─────────────────────────────────────────────────

step 2 "Checking package managers"

# Homebrew
if command -v brew &>/dev/null; then
    ok "Homebrew is installed"
else
    warn "Homebrew is not installed"
    echo ""
    echo "  Homebrew is the standard macOS package manager. Gary uses it to"
    echo "  install a few tools (encryption, AI engine)."
    echo ""
    if ask "Install Homebrew now?"; then
        info "Installing Homebrew (this may take a minute)..."
        /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"

        # Add brew to PATH for this session
        if [[ -f "/opt/homebrew/bin/brew" ]]; then
            eval "$(/opt/homebrew/bin/brew shellenv)"
        elif [[ -f "/usr/local/bin/brew" ]]; then
            eval "$(/usr/local/bin/brew shellenv)"
        fi

        if command -v brew &>/dev/null; then
            ok "Homebrew installed"
            log_installed "homebrew"
        else
            fail "Homebrew installation failed"
            echo "  Try installing manually: https://brew.sh"
            exit 1
        fi
    else
        fail "Homebrew is required. Install it from https://brew.sh and re-run this script."
        exit 1
    fi
fi

# uv — fast Python package manager
if command -v uv &>/dev/null; then
    ok "uv is installed ($(uv --version))"
else
    echo ""
    echo "  'uv' is a fast Python package manager. It handles Python versions,"
    echo "  virtual environments, and package installation — all in one tool."
    echo ""
    if ask "Install uv via Homebrew?"; then
        info "Installing uv..."
        brew install uv
        if command -v uv &>/dev/null; then
            ok "uv installed ($(uv --version))"
            log_installed "brew:uv"
        else
            fail "uv installation failed"
            exit 1
        fi
    else
        fail "uv is required. Install with: brew install uv"
        exit 1
    fi
fi

# ─── Step 3: age (encryption tool) ─────────────────────────────────────────

step 3 "Checking age (encryption for backups)"

if command -v age &>/dev/null; then
    AGE_VERSION="$(age --version 2>&1 | head -1)"
    ok "age is installed ($AGE_VERSION)"
else
    echo ""
    echo "  'age' is a modern encryption tool. Gary uses it to encrypt your"
    echo "  backups so they're safe to store on any cloud drive."
    echo ""
    if ask "Install age via Homebrew?"; then
        info "Installing age..."
        brew install age
        if command -v age &>/dev/null; then
            ok "age installed"
            log_installed "brew:age"
        else
            fail "age installation failed"
            exit 1
        fi
    else
        warn "Skipping age. Backups will not be encrypted until you install it."
        warn "Install later with: brew install age"
    fi
fi

# ─── Step 4: ollama (local AI engine) ───────────────────────────────────────

step 4 "Checking ollama (local AI engine)"

if command -v ollama &>/dev/null; then
    ok "ollama is installed"
else
    echo ""
    echo "  ollama runs AI models locally on your Mac. Gary uses it to"
    echo "  understand your natural language input — nothing is sent to the cloud."
    echo ""
    if ask "Install ollama via Homebrew?"; then
        info "Installing ollama..."
        brew install --cask ollama
        if command -v ollama &>/dev/null; then
            ok "ollama installed"
            log_installed "cask:ollama"
        else
            # ollama cask may need the app to be opened first
            if [[ -d "/Applications/Ollama.app" ]]; then
                ok "ollama installed (open Ollama.app once to complete setup)"
                log_installed "cask:ollama"
            else
                fail "ollama installation failed"
                echo "  Try installing from https://ollama.ai"
                exit 1
            fi
        fi
    else
        fail "ollama is required for Gary to understand your input."
        echo "  Install from https://ollama.ai and re-run this script."
        exit 1
    fi
fi

# Check if ollama is running
if ! curl -s http://localhost:11434/api/tags &>/dev/null; then
    warn "ollama is installed but not running"
    info "Starting ollama..."
    if [[ -d "/Applications/Ollama.app" ]]; then
        open -a Ollama
        echo "  Waiting for ollama to start..."
        for i in {1..30}; do
            if curl -s http://localhost:11434/api/tags &>/dev/null; then
                break
            fi
            sleep 1
        done
    fi

    if curl -s http://localhost:11434/api/tags &>/dev/null; then
        ok "ollama is running"
    else
        warn "Could not start ollama automatically"
        echo "  Open Ollama.app manually, then continue."
        read -rp "  Press Enter when ollama is running... "
    fi
fi

# Detect RAM and recommend model
RAM_GB=$(detect_ram_gb)
RECOMMENDED_MODEL=$(recommend_model "$RAM_GB")
info "Detected ${RAM_GB} GB RAM — recommended model: ${RECOMMENDED_MODEL}"

if ollama list 2>/dev/null | grep -q "${RECOMMENDED_MODEL%%:*}"; then
    ok "AI model (${RECOMMENDED_MODEL}) is already downloaded"
else
    echo ""
    echo "  Gary needs to download the AI model."
    case "$RECOMMENDED_MODEL" in
        gemma4:26b) echo "  Model: Gemma 4 26B MoE (~18 GB download)" ;;
        gemma4:e4b) echo "  Model: Gemma 4 E4B (~9.6 GB download)" ;;
        gemma4:e2b) echo "  Model: Gemma 4 E2B (~7.2 GB download)" ;;
        llama3)     echo "  Model: Llama 3 8B (~4.7 GB download)" ;;
    esac
    echo "  This is a one-time download."
    echo ""
    if ask "Download the AI model now?"; then
        info "Downloading ${RECOMMENDED_MODEL} (this may take a few minutes)..."
        ollama pull "$RECOMMENDED_MODEL"
        if ollama list 2>/dev/null | grep -q "${RECOMMENDED_MODEL%%:*}"; then
            ok "AI model downloaded"
            log_installed "ollama-model:${RECOMMENDED_MODEL}"
        else
            fail "Model download failed. Try manually: ollama pull ${RECOMMENDED_MODEL}"
            exit 1
        fi
    else
        warn "Skipping model download. Gary won't work until you run: ollama pull ${RECOMMENDED_MODEL}"
    fi
fi

# ─── Step 5: Install Gary ──────────────────────────────────────────────────

step 5 "Installing Gary"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# Check if we're in the gary project directory
if [[ ! -f "$SCRIPT_DIR/pyproject.toml" ]] || ! grep -q 'name = "gary"' "$SCRIPT_DIR/pyproject.toml" 2>/dev/null; then
    fail "Cannot find Gary's pyproject.toml"
    echo "  Run this script from the gary project directory."
    exit 1
fi

# uv tool install: installs gary as a globally available command
# - creates an isolated venv automatically
# - puts the gary command on PATH (~/.local/bin or uv's tool bin)
# - handles Python version selection
info "Installing Gary with uv (this handles Python and dependencies automatically)..."
uv tool install --editable "$SCRIPT_DIR" --python ">=3.12"

log_installed "uv-tool:gary"
log_installed "gary-dir:$SCRIPT_DIR"

# Ensure uv's tool bin is on PATH
UV_TOOL_BIN="$(uv tool dir 2>/dev/null)/../bin" 2>/dev/null || true
if command -v gary &>/dev/null; then
    ok "Gary is installed and on your PATH"
else
    # uv tool install tells you to add the bin dir to PATH
    UV_BIN_DIR="$(dirname "$(uv tool run --from gary which gary 2>/dev/null)")" 2>/dev/null || true
    if [[ -n "$UV_BIN_DIR" ]]; then
        warn "Gary is installed but not on your PATH yet"
        echo "  Add this to your ~/.zshrc:"
        echo "    export PATH=\"$UV_BIN_DIR:\$PATH\""
        echo "  Then run: source ~/.zshrc"
    else
        ok "Gary is installed (restart your terminal to use the 'gary' command)"
    fi
fi

# ─── Step 6: Summary ───────────────────────────────────────────────────────

step 6 "Installation complete"

echo ""
echo -e "${GREEN}${BOLD}  All done!${RESET}"
echo ""
echo "  Next step — run the setup wizard to create your encryption keys"
echo "  and initialize Gary's database:"
echo ""
echo -e "    ${BOLD}gary setup${RESET}"
echo ""
echo "  After setup, start Gary and try it out:"
echo ""
echo -e "    ${BOLD}gary daemon start${RESET}"
echo -e "    ${BOLD}gary \"Netflix renews on the 15th, \$15.99/month\"${RESET}"
echo ""
echo -e "  ${DIM}For help: gary --help${RESET}"
echo -e "  ${DIM}Full docs: README.md${RESET}"
echo -e "  ${DIM}To uninstall: bash uninstall.sh  (from the gary directory)${RESET}"
echo ""

#!/usr/bin/env bash
# Install the workshop's command-line tools. Safe to re-run: anything already installed is left alone.
#
#   ./install_tool.sh          Databricks CLI (>= 1.0), uv, Python 3.12
#   ./install_tool.sh --all    also the Genie Code CLI (optional) and the VS Code Databricks extension
#
# macOS and Linux. On Windows, see the commands printed at the bottom of this file's output.
# Behind a proxy: export HTTPS_PROXY before running; curl, uv and brew all honour it.
set -euo pipefail

all=false
[ "${1:-}" = "--all" ] && all=true

ok()   { printf '  ok    %s\n' "$1"; }
step() { printf '\n==> %s\n' "$1"; }
warn() { printf '  WARN  %s\n' "$1"; }
fail() { printf '  FAIL  %s\n' "$1" >&2; exit 1; }
have() { command -v "$1" >/dev/null 2>&1; }

case "$(uname -s)" in
  Darwin|Linux) ;;
  *)
    cat <<'EOF'
This script supports macOS and Linux. On Windows (PowerShell):
  winget install Databricks.DatabricksCLI
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  uv python install 3.12
EOF
    exit 1
    ;;
esac

step "Prerequisites"
have curl || fail "curl is missing. Install it with your OS package manager, then re-run."
ok "curl"
if have git; then ok "git $(git --version | awk '{print $3}')"; else
  fail "git is missing. macOS: run 'xcode-select --install'. Linux: install git with your package manager."
fi

step "Databricks CLI (>= 1.0)"
if have databricks; then
  version="$(databricks --version 2>/dev/null | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1 || true)"
  if [ "${version%%.*}" -ge 1 ] 2>/dev/null; then
    ok "databricks $version"
  else
    # The legacy pip package (databricks-cli 0.x) shadows the new CLI.
    fail "found an old Databricks CLI (${version:-unknown}) at $(command -v databricks). Remove it ('pip uninstall databricks-cli'), then re-run."
  fi
elif have brew; then
  brew tap databricks/tap && brew install databricks
  ok "databricks $(databricks --version | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
else
  installer="https://raw.githubusercontent.com/databricks/setup-cli/main/install.sh"
  if [ -w /usr/local/bin ]; then curl -fsSL "$installer" | sh; else curl -fsSL "$installer" | sudo sh; fi
  ok "databricks $(databricks --version | grep -Eo '[0-9]+\.[0-9]+\.[0-9]+' | head -1)"
fi

step "uv and Python 3.12"
if ! have uv; then
  curl -LsSf https://astral.sh/uv/install.sh | sh
  export PATH="$HOME/.local/bin:$PATH"  # uv's default install dir, for the rest of this script
fi
have uv || fail "uv installed but isn't on PATH. Open a new terminal and re-run."
ok "$(uv --version)"
uv python install --quiet 3.12
ok "Python 3.12 (managed by uv)"

if $all; then
  step "Genie Code CLI (optional)"
  if have genie; then ok "genie $(genie --version 2>/dev/null | head -1)"; else
    if curl -fsSL https://github.com/databricks/genie-code-cli/releases/latest/download/install.sh | bash; then
      ok "genie installed"
    else
      warn "Genie Code CLI install failed (often the proxy). It's optional; the workshop doesn't depend on it."
    fi
  fi

  step "VS Code Databricks extension"
  if have code; then
    code --install-extension databricks.databricks >/dev/null && ok "databricks.databricks"
  else
    warn "VS Code's 'code' command isn't on PATH. In VS Code: Cmd/Ctrl+Shift+P → 'Shell Command: Install code in PATH', or install the 'Databricks' extension from the Marketplace."
  fi
fi

case ":$PATH:" in
  *":$HOME/.local/bin:"*) ;;
  *) [ -x "$HOME/.local/bin/uv" ] && warn "add ~/.local/bin to your PATH (uv lives there), then open a new terminal." ;;
esac

cat <<'EOF'

Next steps:
  databricks auth login --host <1dp-mfg-sbx host> --profile mfg-sbx
  # add under [mfg-sbx] in ~/.databrickscfg:  serverless_compute_id = auto
  uv sync
EOF

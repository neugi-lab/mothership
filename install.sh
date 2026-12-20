#!/usr/bin/env bash
# NeuGI MotherShip v0.10.13 one-command install for Linux and macOS.
# Usage: bash install.sh
#
# Finds a Python 3.10 or newer and hands over to installer.py,
# which does the real work (staged copy, SHA256SUMS package
# check, rollback checkpoint, launcher, manifest, doctor).
# No administrator rights, no network, no dependencies beyond
# the Python standard library. See INSTALL.md.
#
# Paths are data, never code: the package folder reaches
# installer.py as an argument, and the fallback launcher below
# is written with printf %q quoting, so a directory named with
# command substitution installs a launcher that runs the CLI,
# not the directory name.
set -euo pipefail
# UTF-8 stdio/file IO in Python regardless of locale
# (cp1252/C-locale crash class, audit B9).
PYTHONUTF8=1
export PYTHONUTF8
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

find_python() {
  local candidate
  for candidate in "${NEUGI_PYTHON:-}" python3 python \
      /opt/homebrew/bin/python3 /usr/local/bin/python3 \
      /usr/bin/python3; do
    [ -n "$candidate" ] || continue
    if command -v "$candidate" >/dev/null 2>&1 && \
       "$candidate" -c \
         'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
         >/dev/null 2>&1; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

if ! PYTHON="$(find_python)"; then
  echo "error: Python 3.10 or newer was not found." >&2
  case "$(uname -s)" in
    Darwin)
      echo "  The python3 from the macOS developer tools can be" >&2
      echo "  older than 3.10. Install a current Python from" >&2
      echo "  python.org or with Homebrew: brew install python" >&2
      ;;
    *)
      echo "  Install it with your package manager, for example:" >&2
      echo "    sudo apt install python3" >&2
      echo "  or download it from python.org." >&2
      ;;
  esac
  echo "  Then run: bash install.sh" >&2
  exit 2
fi

if [ -f "$HERE/installer.py" ]; then
  # ${@+"$@"} not "$@": macOS ships bash 3.2, where "$@"
# under set -u errors when no arguments were given.
exec "$PYTHON" "$HERE/installer.py" install ${@+"$@"}
fi

# Fallback for a partial copy that carries only the CLI files:
# write the small launcher directly, like earlier releases did.
# The full package always ships installer.py, so this path is a
# safety net, not the normal install. It proves nothing about
# package integrity and says so.
BIN_DIR="${NEUGI_BIN_DIR:-$HOME/.local/bin}"
mkdir -p "$BIN_DIR"
{
  printf '%s\n' '#!/bin/sh'
  printf '%s\n' 'PYTHONDONTWRITEBYTECODE=1'
  printf '%s\n' 'export PYTHONDONTWRITEBYTECODE'
  printf '%s\n' 'PYTHONUTF8=1'
  printf '%s\n' 'export PYTHONUTF8'
  printf 'exec %q %q "$@"\n' "$PYTHON" "$HERE/neugi_cli.py"
} > "$BIN_DIR/neugi-mothership"
chmod +x "$BIN_DIR/neugi-mothership"
echo "Installed (fallback launcher, package check not run):"
echo "  $BIN_DIR/neugi-mothership"
echo "Try: neugi-mothership doctor"
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "Note: $BIN_DIR is not on your PATH yet; add it or call the full path." ;;
esac

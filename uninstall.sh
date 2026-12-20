#!/usr/bin/env bash
# NeuGI MotherShip uninstall for Linux and macOS.
# Usage: bash uninstall.sh [--dry-run] [--purge-data] [--force]
#
# Hands over to installer.py, which prints the exact removal
# plan. Your data folder is kept unless --purge-data is given.
# Works from the unpacked package folder or from the installed
# copy. See INSTALL.md.
set -euo pipefail
# UTF-8 stdio/file IO in Python regardless of locale
# (cp1252/C-locale crash class, audit B9).
PYTHONUTF8=1
export PYTHONUTF8
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

find_python() {
  local candidate
  for candidate in "${NEUGI_PYTHON:-}" python3 python       /opt/homebrew/bin/python3 /usr/local/bin/python3       /usr/bin/python3; do
    [ -n "$candidate" ] || continue
    if command -v "$candidate" >/dev/null 2>&1 &&        "$candidate" -c \
         'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' \
         >/dev/null 2>&1; then
      command -v "$candidate"
      return 0
    fi
  done
  return 1
}

if ! PYTHON="$(find_python)"; then
  echo "error: Python 3.10 or newer was not found, so the" >&2
  echo "  uninstaller cannot run. Install Python from" >&2
  echo "  python.org, then run: bash uninstall.sh" >&2
  exit 2
fi

if [ ! -f "$HERE/installer.py" ]; then
  echo "error: installer.py is missing next to uninstall.sh." >&2
  echo "  Run this from the unpacked package folder, or from" >&2
  echo "  the installed copy. See INSTALL.md." >&2
  exit 2
fi

# ${@+"$@"} not "$@": macOS ships bash 3.2, where "$@"
# under set -u errors when no arguments were given.
exec "$PYTHON" "$HERE/installer.py" uninstall ${@+"$@"}

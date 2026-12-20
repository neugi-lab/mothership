#!/usr/bin/env bash
# NeuGI MotherShip rollback for Linux and macOS.
# Usage: bash rollback.sh
#
# Finds a Python 3.10 or newer and hands over to installer.py.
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
  echo "  Install it from python.org (macOS: or brew install python)," >&2
  echo "  then run: bash rollback.sh" >&2
  exit 2
fi

if [ ! -f "$HERE/installer.py" ]; then
  echo "error: installer.py is missing next to rollback.sh." >&2
  echo "  Run this from the unpacked package folder, or from" >&2
  echo "  the installed copy. See INSTALL.md." >&2
  exit 2
fi

# ${1+"$@"} pattern via ${@+"$@"}: macOS bash 3.2 errors on
# "$@" under set -u when no arguments were given.
exec "$PYTHON" "$HERE/installer.py" rollback ${@+"$@"}

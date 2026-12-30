#!/bin/sh
# NeuGI MotherShip one-line install for Linux and macOS.
#
#   curl -fsSL https://raw.githubusercontent.com/neugi-lab/mothership/main/get.sh | sh
#
# What this does, in order, with no administrator rights:
#   1. downloads the pinned release archive and its .sha256
#      sidecar over HTTPS from the project release page;
#   2. verifies the archive SHA-256 against the sidecar, and
#      against NEUGI_EXPECTED_SHA256 too when you set it
#      (the sidecar proves the download is intact; pinning
#      the hash from a second channel proves it is the
#      release you meant);
#   3. unpacks into a temporary folder and runs the package
#      installer, which stages a per-user copy, verifies
#      every file against SHA256SUMS, writes the
#      neugi-mothership launcher, and runs doctor;
#   4. runs the offline keyless demo as a smoke test
#      (skip with NEUGI_SKIP_SMOKE=1);
#   5. opens the desktop shell detached so you land in the
#      app (skip with NEUGI_NO_OPEN=1; also skipped in CI
#      and when stdout is not a terminal, so automation
#      never hangs). The installer also put a shortcut in
#      your applications menu / ~/Applications (unsigned;
#      opt out with NEUGI_NO_SHORTCUT=1, which passes
#      --no-shortcut to the installer).
#
# Re-running is safe: the installer is idempotent and keeps
# a rollback checkpoint. Your data folder is never touched.
# Uninstall later from the installed copy (the installer
# prints the exact path; on Linux it is under
# ~/.local/share/neugi-mothership/app/0.11.2-beta/, on macOS
# under ~/Library/Application Support/NeuGI MotherShip/
# app/0.11.2-beta/; data kept unless --purge-data).
#
# Overrides: NEUGI_VERSION (default v0.11.2-beta), NEUGI_REPO
# (default neugi-lab/mothership), NEUGI_BASE_URL (release
# download base, for mirrors), NEUGI_EXPECTED_SHA256,
# NEUGI_SKIP_SMOKE=1, NEUGI_NO_OPEN=1, NEUGI_NO_SHORTCUT=1.
# Installer flags pass through as arguments when the script
# is run from a file.
set -eu
# UTF-8 stdio/file IO in Python regardless of locale
# (cp1252/C-locale crash class, audit B9).
PYTHONUTF8=1
export PYTHONUTF8

VERSION="${NEUGI_VERSION:-v0.11.2-beta}"
REPO="${NEUGI_REPO:-neugi-lab/mothership}"
BASE="${NEUGI_BASE_URL:-https://github.com/$REPO/releases/download/$VERSION}"
ARCHIVE="mothership-$VERSION.tar.xz"

fail() { echo "error: $1" >&2; exit 2; }

command -v curl >/dev/null 2>&1 || fail "curl was not found. Install curl, or download the package from the release page and run bash install.sh."
command -v tar >/dev/null 2>&1 || fail "tar was not found. Install tar, or download the package from the release page and run bash install.sh."

TMP="$(mktemp -d "${TMPDIR:-/tmp}/neugi-mothership-get.XXXXXX")"
trap 'rm -rf "$TMP"' EXIT INT TERM

echo "NeuGI MotherShip $VERSION: downloading $ARCHIVE"
curl -fsSL "$BASE/$ARCHIVE" -o "$TMP/$ARCHIVE" \
  || fail "download failed: $BASE/$ARCHIVE (check the version and your network)"
curl -fsSL "$BASE/$ARCHIVE.sha256" -o "$TMP/$ARCHIVE.sha256" \
  || fail "checksum download failed: $BASE/$ARCHIVE.sha256"

if command -v sha256sum >/dev/null 2>&1; then
  ACTUAL="$(sha256sum "$TMP/$ARCHIVE" | awk '{print $1}')"
elif command -v shasum >/dev/null 2>&1; then
  ACTUAL="$(shasum -a 256 "$TMP/$ARCHIVE" | awk '{print $1}')"
else
  fail "no sha256sum or shasum found, so the download cannot be verified. Refusing to install unverified bytes."
fi
EXPECTED="$(awk 'NR==1{print $1}' "$TMP/$ARCHIVE.sha256")"
[ -n "$EXPECTED" ] || fail "checksum sidecar was empty. Refusing to install."
[ "$ACTUAL" = "$EXPECTED" ] \
  || fail "SHA-256 mismatch: archive $ACTUAL, sidecar $EXPECTED. Nothing was installed."
if [ -n "${NEUGI_EXPECTED_SHA256:-}" ]; then
  [ "$ACTUAL" = "$NEUGI_EXPECTED_SHA256" ] \
    || fail "SHA-256 $ACTUAL does not match your pinned NEUGI_EXPECTED_SHA256. Nothing was installed."
fi
echo "SHA-256 verified: $ACTUAL"

mkdir -p "$TMP/pkg"
tar -xJf "$TMP/$ARCHIVE" -C "$TMP/pkg" \
  || fail "could not unpack $ARCHIVE (needs tar with xz support)"
# The archive may carry one top folder or the files directly.
PKG="$TMP/pkg"
if [ ! -f "$PKG/install.sh" ]; then
  for d in "$TMP/pkg"/*/; do
    if [ -f "${d}install.sh" ]; then PKG="${d%/}"; break; fi
  done
fi
[ -f "$PKG/install.sh" ] \
  || fail "install.sh was not found inside $ARCHIVE. Nothing was installed."

if [ "${NEUGI_NO_SHORTCUT:-}" = "1" ]; then
  bash "$PKG/install.sh" --no-shortcut "$@"
else
  bash "$PKG/install.sh" "$@"
fi

BIN_DIR="${NEUGI_BIN_DIR:-$HOME/.local/bin}"
LAUNCHER="$BIN_DIR/neugi-mothership"
if [ "${NEUGI_SKIP_SMOKE:-}" != "1" ] && [ -x "$LAUNCHER" ]; then
  echo "Smoke test (offline, no key): neugi-mothership demo"
  "$LAUNCHER" demo >/dev/null \
    || fail "installed, but the offline demo smoke test failed. Run: $LAUNCHER doctor"
  echo "Smoke test passed."
fi
echo "Done. Next:"
echo "  neugi-mothership desktop  # desktop shell window"
echo "  neugi-mothership doctor   # health check"
echo "  neugi-mothership app      # local app in your browser"
echo "  neugi-mothership demo     # offline demo, no key"
# Auto-open the desktop shell detached: a human running the
# one-liner lands in the app; automation never hangs. Guards:
# NEUGI_NO_OPEN=1, CI=true/1, or stdout not a terminal.
NEUGI_AUTO_OPEN=1
if [ "${NEUGI_NO_OPEN:-}" = "1" ]; then NEUGI_AUTO_OPEN=0; fi
case "${CI:-}" in true|TRUE|1) NEUGI_AUTO_OPEN=0 ;; esac
if [ ! -t 1 ]; then NEUGI_AUTO_OPEN=0; fi
if [ "$NEUGI_AUTO_OPEN" = "1" ] && [ -x "$LAUNCHER" ]; then
  echo "Opening the desktop shell (NEUGI_NO_OPEN=1 skips this)..."
  "$LAUNCHER" desktop --detach \
    || echo "note: desktop shell did not auto-open; run: $LAUNCHER desktop"
fi
case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "Note: $BIN_DIR is not on this shell's PATH yet; on Linux the installer added a marked line to your shell profile (open a new terminal), on macOS add the line it printed, or call $LAUNCHER directly." ;;
esac

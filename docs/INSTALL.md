# Installing NeuGI MotherShip

MotherShip installs per-user. No administrator rights, no system
packages, no changes outside your home folder.

## Requirements

- Python 3.10 or newer on your PATH (CI currently tests
  Python 3.12 only; 3.10/3.11 are a stated floor, not a
  CI-proven matrix)
- `curl` and `tar` (Linux/macOS) or PowerShell (Windows)
- A SubQ API key for the default Savant brain, or any supported
  provider key added later in settings (BYOK). The offline demo and
  health check run without a key.

## One-line install

Linux and macOS:

```sh
curl -fsSL https://raw.githubusercontent.com/neugi-lab/mothership/main/get.sh | sh
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/neugi-lab/mothership/main/get.ps1 | iex
```

The installer, in order:

1. Downloads the pinned v0.11.1-beta release archive and its `.sha256`
   sidecar over HTTPS.
2. Verifies the archive checksum. A mismatch aborts the install.
3. Unpacks to a temporary folder and runs the package installer,
   which stages a per-user copy, verifies every file against the
   bundled checksum manifest, writes the `neugi-mothership`
   launcher, and runs the built-in doctor.
4. Runs the offline keyless demo as a smoke test
   (skip with `NEUGI_SKIP_SMOKE=1`).
5. Installs a desktop shortcut with the MotherShip icon
   (applications menu on Linux, Start Menu on Windows,
   `~/Applications` on macOS; skip with `NEUGI_NO_SHORTCUT=1`)
   and opens the app window (skip with `NEUGI_NO_OPEN=1`; CI
   and non-terminal runs skip auto-open automatically).

Re-running the one-liner is safe: the installer is idempotent,
keeps a rollback checkpoint, and never touches your data folder.

## Manual install

Download `mothership-v0.11.1-beta.tar.xz` (Linux/macOS) or
`mothership-v0.11.1-beta-windows.zip` (Windows) plus the matching
`.sha256` sidecar from the
[v0.11.1-beta release](https://github.com/neugi-lab/mothership/releases/tag/v0.11.1-beta),
verify the checksum, unpack, and run the bundled `install.sh` /
`install.ps1`.

To pin the expected archive hash from a second channel, set
`NEUGI_EXPECTED_SHA256` before running the one-liner. Mirrors can
override the download base with `NEUGI_BASE_URL`.

## First run

```sh
neugi-mothership doctor   # health check
neugi-mothership init     # starter config (fix defaults, routing, budget)
neugi-mothership app      # local app on 127.0.0.1
```

`init` writes `neugi-mothership.json` in the current folder.
`fix` reads its `fix_defaults` (allow-prefix and test commands)
when those flags are not given, `route`/`assist`/`fix` read its
routing and budget settings, and `doctor` reports what is
consumed. Explicit flags always win. The config never carries
secrets: keys stay in the vault or `SUBQ_API_KEY`.

Add your SubQ key in settings, or bring another provider key.
Keys are stored in the local vault and are only ever sent to the
provider you configured.

## Update and rollback

Update by re-running the one-liner. It downloads the pinned
release, verifies checksums, stages the new copy, and keeps a
rollback checkpoint of the previous install. Your data folder
(`~/.neugi-mothership`) is never touched by install or update.

To restore the state before the last install, run the installer
from the installed copy (paths below):

```sh
python3 installer.py status     # what is installed, and where
python3 installer.py rollback
```

## Uninstall

Run the uninstaller from the installed copy. The installer
prints the exact path at install time; typical locations are
`~/.local/share/neugi-mothership/` (Linux),
`~/Library/Application Support/NeuGI MotherShip/` (macOS), and
`%LOCALAPPDATA%\NeuGI\MotherShip\` (Windows).

```sh
python3 installer.py uninstall --dry-run   # print the plan first
python3 installer.py uninstall             # keeps your data
python3 installer.py uninstall --purge-data  # also removes data
```

Your data is kept unless you pass `--purge-data`, which
removes the data folder only: the voice pack and authority
key under `~/.neugi/` remain and are yours to delete by hand.
Uninstall
also removes the desktop shortcut and icon the install
recorded, and on Linux the marked PATH line it wrote into
your shell profile (only that line; your own lines stay).
`--dry-run` lists every file first.

## Troubleshooting

- **`neugi-mothership: command not found`.** The launcher lands
  in `~/.local/bin` (Linux/macOS). On Linux the installer writes
  one marked PATH line into the shell rc files that exist
  (`~/.bashrc`, `~/.zshrc`, fish config, `~/.profile`; it creates
  `~/.profile` when none exist), so open a new terminal after
  installing. Opt out with `--no-path` or `NEUGI_NO_PATH=1`;
  uninstall removes only the marked line. On macOS the installer
  does not edit shell profiles: `~/.local/bin` is not on the
  default zsh PATH, so add the line the installer prints. You
  can always call the launcher by its full path, which the
  installer prints.
- **Python not found, or too old.** MotherShip needs Python
  3.10+. Install it from python.org or your package manager
  (`brew install python` on macOS), then re-run the one-liner.
  On Windows, `python3` may be the Microsoft Store stub; use
  `py --version` to check the real interpreter.
- **Checksum mismatch.** The install aborts and installs
  nothing. Re-run once (a truncated download is the usual
  cause). If it persists, download the archive and `.sha256`
  sidecar from the release page and compare by hand; do not
  bypass the check.
- **The app window did not open.** Auto-open is skipped in CI,
  in non-terminal runs, and with `NEUGI_NO_OPEN=1`. Launch it
  yourself with `neugi-mothership desktop`, or
  `neugi-mothership app` for a plain loopback URL.
- **SmartScreen or Gatekeeper warns.** The shortcut and the
  Tauri shell are unsigned; signing and notarization are
  deferred until there is a signing identity to use. First
  let the installer finish its SHA-256 verification: that
  checksum, checked against the release sidecar, is the
  integrity proof for the package. Then, only for this app:
  on Windows choose **More info**, then **Run anyway**; on
  macOS right-click the app, choose **Open**, and confirm
  (or allow it under System Settings, Privacy & Security).
  Do not disable SmartScreen or Gatekeeper system-wide for
  this. See [DESKTOP.md](DESKTOP.md).
- **Doctor reports a warning.** Run `neugi-mothership doctor`
  and read the plain-language output; it names the check and
  the fix. A missing `SUBQ_API_KEY` is a warning, not a failed
  install: offline paths work without a key. The same holds for
  bubblewrap: it is optional but recommended, so a missing
  bubblewrap fence is a warning (doctor exits 0) that names the
  same-uid consequence and the fix (install bubblewrap and allow
  unprivileged user namespaces). It fails doctor only when you
  explicitly require it with `NEUGI_WORKSPACE_ISOLATION=bwrap`;
  then workspace code execution is refused until the fence
  works. The installer's health check uses the same rule, so
  the two doctors agree.
- **Anything else.** `neugi-mothership --help` lists every
  command; [USAGE.md](USAGE.md) covers day-to-day use.

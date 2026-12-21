# Desktop: shell, shortcut, auto-open, and the Tauri build

Honest status first. There are three desktop paths, and none of
them is signed or notarized yet:

| Path | What it is | Status |
| --- | --- | --- |
| Desktop shell | Chromeless app-mode window (Chrome/Edge/Brave/Chromium) over the loopback app server, Python standard library only | Works today on Linux, macOS, Windows from the normal install |
| OS shortcut | Applications-menu / Start Menu / `~/Applications` entry with the MotherShip icon, installed by the installer | Works today; unsigned, so SmartScreen/Gatekeeper may warn |
| Tauri native shell | Real native window (`src-tauri/`, Tauri v2) that spawns the installed app server and shows it | Scaffold in repo, built unsigned by CI; not yet verified on a real Mac/Windows machine, signing deferred |

Nothing here is a native IDE. The editor is the same confined
loopback editor as `neugi-mothership app --workspace .`.

## The desktop shell (today)

```sh
neugi-mothership desktop            # open the window
neugi-mothership desktop --check    # probe browser/icons/shortcut
neugi-mothership desktop --dry-run  # print the launch plan, open nothing
neugi-mothership desktop --workspace .   # with the editor
neugi-mothership desktop --detach   # open detached, return at once
```

It starts the same token-gated server as `app` on `127.0.0.1`
(ephemeral port), waits until it answers, and opens it in a
chromeless app-mode window with an isolated browser profile, so
MotherShip behaves like its own app instead of a browser tab.
No Chromium-family browser found: it falls back to your default
browser and says so. The per-run token itself is never
printed to the terminal and never enters the browser command
line. The launcher hands the UI a single-use connect code in
the URL fragment (`#connect=...`, 20 s on this auto-open
desktop path, 120 s on printed manual links); the UI exchanges
it for the token over loopback, keeps the token in tab
sessionStorage only, and scrubs the fragment immediately. The
connect code does ride in the browser command line inside its
short window; see the argv residual in docs/THREAT-MODEL.md.
Ctrl-C in that terminal stops the server.

## Shortcut and icon

The installer puts a shortcut in the standard per-user place
after a successful install:

- Linux: `~/.local/share/applications/neugi-mothership.desktop`
  (or `$XDG_DATA_HOME/applications/`), icon copied to the
  hicolor icon theme folder. It appears in the applications
  menu with the MotherShip icon.
- Windows: `NeuGI MotherShip.lnk` in the Start Menu Programs
  folder, created through PowerShell COM with the `.ico` icon.
  If PowerShell COM is unavailable, a `.bat` launcher lands in
  the same Start Menu folder instead, and the installer says so.
- macOS: `~/Applications/NeuGI MotherShip.app`, an unsigned
  bundle (launcher script + icon). Gatekeeper may warn on first
  open because signing/notarization is deferred; right-click,
  Open, is the usual unsigned-app path. Do not disable
  Gatekeeper or SmartScreen system-wide for this.

Opt out at install time with `--no-shortcut` (one-liners:
`NEUGI_NO_SHORTCUT=1`). A shortcut failure is a warning, never
a failed install. Add or repair it later any time:

```sh
neugi-mothership desktop install-shortcut
neugi-mothership desktop shortcut --out DIR   # files only, no install
```

Uninstall removes the shortcut and icon files the install
recorded (menu entry and icon on Linux, Start Menu entry on
Windows, the `.app` bundle on macOS); `uninstall --dry-run`
lists them first. A shortcut you created yourself with
`desktop shortcut --out DIR` is yours and stays.

## Auto-open after the one-liner

Yes: after `curl ... | sh` (Linux/macOS) or `irm ... | iex`
(Windows), the desktop shell opens by itself once the install
and the offline smoke test pass, detached, so the installer
returns and the app keeps serving. The window connects by
itself through the single-use connect code (20 s); the token
is not printed in that terminal (its own console window on
Windows).

It does not open when any of these hold, so automation never
hangs: `NEUGI_NO_OPEN=1`, `CI=true` (or `CI=1`), or stdout is
not a terminal / is redirected.

A direct installer run does not auto-open by default. Opt in
with `installer.py install --open` or `NEUGI_OPEN=1` (same
CI/non-terminal guards), or force off with `--no-open`.

## Tauri native shell (CI-built, unsigned)

`src-tauri/` is a Tauri v2 shell: product name
`NeuGI MotherShip`, identifier `com.neugi.mothership`, window
1440x920, bundle targets `app`/`dmg` (macOS), `nsis`/`msi`
(Windows), `deb`/`appimage` (Linux), icons generated from
`assets/neugi-mothership-icon-512.png` (plus the shipped
`favicon.ico`).

Architecture, plainly: the native binary is only a window. On
launch it spawns the installed app server
(`neugi-mothership app --port 0`), reads the ephemeral loopback
URL with its single-use connect code (20 s, spawned with
`--connect-ttl 20`) from the child's
stdout pipe, polls until the server answers, navigates the
webview to `127.0.0.1` with that code in the URL fragment, and
the page exchanges it for the per-run token over loopback
(token into tab `sessionStorage`, fragment scrubbed; the token
itself never reaches the shell or a command line),
and kills the child when the window closes. No Tauri IPC
commands are exposed to the page. Overrides:
`NEUGI_MOTHERSHIP_BIN` (launcher to spawn), or
`NEUGI_MOTHERSHIP_DIR` + `NEUGI_PYTHON` (run `neugi_cli.py`
from a folder).

Residuals, not hidden:

- It does not embed a Python runtime or the MotherShip
  package. The one-line Python install must be present first;
  sidecar packaging is deferred.
- Binaries are built by `.github/workflows/desktop.yml`
  (matrix: Ubuntu, macOS universal, Windows; manual dispatch
  or a `v*` tag) and uploaded as workflow artifacts only.
  Nothing is published automatically.
- Unsigned and not notarized: SmartScreen and Gatekeeper
  will warn. Signing certificates and Apple notarization are
  deferred until there is a signing identity to use.
- CI builds the bundles (Ubuntu, macOS universal, Windows
  matrix in `.github/workflows/desktop.yml`); that is no
  longer a first-run question. What is still unproven is a
  real Mac/Windows launch of those unsigned bundles on
  physical hardware, plus signing/notarization. Until that
  launch is measured, "native Linux/Mac/Windows" is a CI
  build target, not a proven claim. The desktop shell above
  is the path proven today. (The physical Windows reaudit of
  the app itself is a separate, closed item; see
  docs/MEASURED.md.)

## Security notes

Loopback only, per-run token, isolated browser profile for the
shell; the Tauri webview gets no filesystem/shell permissions
(capabilities are `core:default` for the main window only, and
the page talks to the local server over HTTP like the browser
UI does). Unsigned means the OS cannot verify who built the
binary; the SHA-256 checks in the installer/one-liners are the
integrity proof for the Python package, and CI artifacts carry
GitHub's build provenance, not a publisher signature.

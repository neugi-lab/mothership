# Installing NeuGI MotherShip

MotherShip installs per-user. No administrator rights, no system
packages, no changes outside your home folder.

## Requirements

- Python 3.10 or newer on your PATH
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

1. Downloads the pinned v0.9.3 release archive and its `.sha256`
   sidecar over HTTPS.
2. Verifies the archive checksum. A mismatch aborts the install.
3. Unpacks to a temporary folder and runs the package installer,
   which stages a per-user copy, verifies every file against the
   bundled checksum manifest, writes the `neugi-mothership`
   launcher, and runs the built-in doctor.
4. Runs the offline keyless demo as a smoke test
   (skip with `NEUGI_SKIP_SMOKE=1`).

Re-running the one-liner is safe: the installer is idempotent,
keeps a rollback checkpoint, and never touches your data folder.

## Manual install

Download `mothership-v0.9.3.tar.xz` (Linux/macOS) or
`mothership-v0.9.3-windows.zip` (Windows) plus the matching
`.sha256` sidecar from the
[v0.9.3 release](https://github.com/neugi-lab/mothership/releases/tag/v0.9.3),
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

## Uninstall

Run the uninstaller from the installed copy (the installer prints
the exact path). Your data is kept unless you pass `--purge-data`.

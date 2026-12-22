# Signing, provenance, and release integrity

Status first, no varnish: **nothing MotherShip ships today is
code-signed or notarized.** There is no Windows code-signing
certificate, no Apple Developer ID certificate, no notarization
credential, and no updater signing key. CI now does produce a
checked SBOM artifact and a build-provenance attestation for
desktop bundles (below); neither is a code signature. The SBOM
rides with published releases; attested desktop bundles do not
yet. SmartScreen on Windows
and Gatekeeper on macOS will warn, and the docs say so wherever
a download is offered (docs/DESKTOP.md). This page records what
integrity protection exists now, exactly what is missing, and
the concrete steps to close each gap when the owner decides to
pay for signing identities. Until then, do not describe any
build as signed, notarized, or verified by the OS.

## What protects a download today

1. The one-line installers (`get.sh`, `get.ps1`) download a
   pinned release archive (`mothership-vX.Y.Z.tar.xz`) and its
   `.sha256` sidecar over HTTPS, refuse to install on a hash
   mismatch, and accept a user-pinned `NEUGI_EXPECTED_SHA256`
   from a second channel.
2. The installer then verifies every installed file against
   `SHA256SUMS` inside the archive before first run, stages a
   per-user copy, keeps a rollback checkpoint, and runs the
   offline demo as a smoke test.
3. CI (`.github/workflows/desktop.yml`) builds the Tauri shell
   unsigned on Linux, macOS (universal), and Windows, attests
   build provenance for the bundles it produced, and uploads
   workflow artifacts only. Nothing publishes a release
   automatically; `TAURI_SIGNING_PRIVATE_KEY` is explicitly
   empty in that workflow.
4. CI (`.github/workflows/test.yml`, `provenance` job) generates
   the CycloneDX SBOM from the exact tree, validates it with
   `tools/sbom.py --check`, and uploads it as a workflow
   artifact on `main` pushes and pull requests (a release
   tag points at the tested main head, same SHA/tree).

Honest limit: the `.sha256` sidecar comes from the same origin
as the archive, so it proves the download is intact, not who
built it. Only the user-pinned hash, a signature, or a verified
attestation proves origin. That is the gap signing closes.

## Inventory: what does not exist yet

| Piece | State | Where it would live |
| --- | --- | --- |
| Windows Authenticode certificate (OV/EV or Azure Trusted Signing) | Not purchased, no identity | CI secret / cloud HSM; thumbprint in `src-tauri/tauri.conf.json` under `bundle.windows` |
| Apple Developer ID Application certificate | No Apple Developer Program membership on file | CI secret as base64 `.p12` (`APPLE_CERTIFICATE`) |
| Apple notarization credentials | None | `APPLE_ID`, app-specific `APPLE_PASSWORD`, `APPLE_TEAM_ID` CI secrets |
| Signing config in Tauri | Absent: no `certificateThumbprint`, no `signingIdentity`, no hardened-runtime entitlements file | `src-tauri/tauri.conf.json`, `src-tauri/entitlements.plist` |
| Tauri updater plugin + keypair | Not installed; no updater endpoint, no public key in config | `tauri-plugin-updater`, keypair held offline/CI secret |
| Build provenance attestation (SLSA / GitHub attestations) | Wired in CI for desktop bundles; proven by completed desktop runs (macOS attestation finder fixed after v0.10.6, green in v0.10.7 CI) | `.github/workflows/desktop.yml` (job-scoped `id-token: write`, `attestations: write`) |
| Signature over `SHA256SUMS` / release archive | None | Release assets (`.minisig` or Sigstore bundle) |
| SBOM in release assets | Generated, `--check`-validated, uploaded as a CI artifact per push/PR, and attached to published GitHub releases (since v0.10.2) | Release asset `mothership-vX.Y.Z.sbom.cdx.json` |
| Immutable release enforcement | Policy below; not yet enforced by repo settings we can verify from here | GitHub release settings + tag protection |

## Windows: Authenticode, step by step

Prerequisite (owner decision, costs money): a code-signing
identity. Current options are an OV or EV certificate from a
public CA (private key on a hardware token or cloud HSM; plain
`.pfx` files on disk are no longer issued for these), or Azure
Trusted Signing. No certificate exists today; do not put a
placeholder thumbprint in config.

Once an identity exists:

1. Store the credential only in CI secrets or the HSM service.
   Never commit a `.pfx`, token PIN, or password to this repo.
2. Configure Tauri in `src-tauri/tauri.conf.json`:

   ```json
   "bundle": {
     "windows": {
       "certificateThumbprint": "<thumbprint of the real cert>",
       "digestAlgorithm": "sha256",
       "timestampUrl": "http://timestamp.digicert.com"
     }
   }
   ```

   For Azure Trusted Signing or an HSM-backed key, use
   `bundle.windows.signCommand` pointing at the provider's
   signing CLI instead of a thumbprint. Timestamping is not
   optional: without an RFC 3161 timestamp, signatures die when
   the certificate expires.
3. Sign both the `.msi` and the NSIS `-setup.exe` (Tauri signs
   the inner binary and the installers when configured; verify
   all three, do not assume).
4. Verify on a real Windows machine before release:

   ```powershell
   Get-AuthenticodeSignature .\NeuGI-MotherShip-setup.exe
   signtool verify /pa /v .\NeuGI-MotherShip-setup.exe
   ```

   Status must be `Valid`, signer must be the expected legal
   name, and a timestamp countersignature must be present.
5. Expect SmartScreen to keep warning until the signed binary
   builds download reputation. Signing proves publisher
   identity and integrity; it does not instantly buy trust, and
   release notes must not promise otherwise.

## macOS: Developer ID signing and notarization, step by step

Prerequisite (owner decision, costs money): Apple Developer
Program membership and a **Developer ID Application**
certificate (not "Apple Development", not Mac App Store).
Nothing Apple-side exists today.

Once membership exists:

1. Export the Developer ID certificate as a password-protected
   `.p12`, base64-encode it, and store it plus the password as
   CI secrets `APPLE_CERTIFICATE` and
   `APPLE_CERTIFICATE_PASSWORD`. Store `APPLE_SIGNING_IDENTITY`
   (for example `Developer ID Application: <legal name>
   (<team id>)`), `APPLE_ID`, an app-specific password as
   `APPLE_PASSWORD`, and `APPLE_TEAM_ID` the same way. These
   are the variable names Tauri's bundler and `tauri-action`
   read; with them set, the existing workflow signs, notarizes,
   and staples without code changes.
2. Enable the hardened runtime (required for notarization) and
   add `src-tauri/entitlements.plist` with only the entitlements
   the shell actually needs. The shell spawns a local Python
   server and opens a webview; audit entitlements against that,
   do not copy a permissive template.
3. Sign the universal binary and the `.app`, notarize the
   `.dmg`, staple the ticket. Manual equivalents for checking
   CI output:

   ```sh
   codesign --verify --deep --strict --verbose=2 "NeuGI MotherShip.app"
   codesign -dv --verbose=4 "NeuGI MotherShip.app"
   xcrun notarytool submit MotherShip.dmg --apple-id "$APPLE_ID" \
     --password "$APPLE_PASSWORD" --team-id "$APPLE_TEAM_ID" --wait
   xcrun stapler staple MotherShip.dmg
   spctl -a -vv -t install MotherShip.dmg
   ```

   `spctl` must report `accepted` with source `Notarized
   Developer ID` on a real Mac before any release claims
   Gatekeeper-clean. CI-green alone is not that proof.
4. The current unsigned shortcut bundle the Python installer
   drops in `~/Applications` is a separate path from the Tauri
   `.app`; signing the Tauri build does not sign that shortcut.
   Docs must keep distinguishing them.

## Linux

There is no OS publisher signature to get. Integrity comes
from the archive hash, a signature over `SHA256SUMS` (below),
and optionally GPG-signing the `.deb` / AppImage. Do not invent
a Linux "signing" claim beyond that.

## Provenance and SBOM

Two artifacts should ride with every release from now on; both
are free and need no certificate, and both are now produced by
CI. The SBOM rides with published releases since v0.10.2;
attested desktop bundles do not yet:

1. **SBOM.** `python3 tools/sbom.py --out
   mothership-vX.Y.Z.sbom.cdx.json` emits a deterministic
   CycloneDX 1.5 inventory (file components with SHA-256, plus
   the declared Tauri/npm libraries; the Python package is
   standard-library only). Generate it from the exact tagged
   tree being released, attach it to the release, and validate
   with `python3 tools/sbom.py --check <file>`. The `provenance`
   job in `.github/workflows/test.yml` already generates,
   checks, and uploads it as the `mothership-sbom` workflow
   artifact for that exact tree; copying that artifact
   onto the GitHub release remains part of the manual,
   immutable-release publish step, deliberately not automated
   so CI can never race or replace a published asset. An SBOM
   is an inventory, not a vulnerability scan or a license
   audit.
2. **Build provenance.** `.github/workflows/desktop.yml` now
   grants the build job `id-token: write` and
   `attestations: write` (job-scoped; top level stays
   `contents: read`, so CI still cannot publish a release)
   and runs `actions/attest-build-provenance@v2` over the
   bundle files, guarded by a find step so a platform that
   produced no bundle skips attestation instead of failing.
   Each attested bundle carries a signed SLSA provenance
   statement tying it to the workflow, commit, and builder.
   Users verify with `gh attestation verify <file> --repo
   neugi-lab/mothership`. Honest limits: an attestation
   proves workflow origin only. It does not prove the code
   is safe, it is not Authenticode or notarization, and
   SmartScreen/Gatekeeper ignore it. Until a run completes
   and a release actually carries attested bundles, do not
   claim provenance beyond "built by the public workflow
   from the public tree".

3. **Signed checksums.** Sign `SHA256SUMS` (and the archive
   hash) with minisign or Sigstore cosign, publish the public
   key in this repo and on neugi.com, and teach `get.sh` /
   `get.ps1` to verify when the tool is present while still
   refusing hash mismatches when it is not. Key custody:
   offline or CI secret, rotation and revocation procedure
   written down before first use. This is the cheapest real
   origin proof and should land before paid certificates.

## Immutable releases

Policy, effective for every release from v0.9.9 onward:

- A version tag, once pushed, never moves. A release asset,
  once published, is never replaced, renamed, or deleted to
  hide a mistake. Any byte change means a new patch version.
- Enable GitHub immutable releases and tag protection rules
  for `v*` in repository settings (owner action; cannot be
  done from this tree), so the platform enforces the above
  instead of relying on discipline.
- Every release publishes, at minimum: the archive, its
  `.sha256` sidecar, `SHA256SUMS`, the SBOM, and (once they
  exist) signatures/attestations. The one-liners pin an exact
  version; `main`-branch installs are a developer path, not a
  release channel.
- `SHA256SUMS` is regenerated from the final tree at packaging
  time and checked in the same commit as the version bump, so
  the manifest and the tag cannot drift apart.

Verify a download by hand, any platform:

```sh
sha256sum -c mothership-vX.Y.Z.tar.xz.sha256   # Linux
shasum -a 256 -c mothership-vX.Y.Z.tar.xz.sha256  # macOS
```

```powershell
Get-FileHash .\mothership-vX.Y.Z.tar.xz -Algorithm SHA256
```

Compare against a hash obtained from a second channel (the
release page versus neugi.com, or a maintainer message) for
origin assurance; same-origin comparison only proves integrity.

## Auto-update: current state and safe design

There is **no auto-update today**: no updater plugin, no update
endpoint, no update signing key. Updating means re-running the
one-liner or installer, which is idempotent, verifies hashes,
and keeps a rollback checkpoint. Do not describe that as
auto-update.

If auto-update is built later, it must not ship until all of
these hold:

- Update manifests and payloads are signed with a dedicated
  key (Tauri updater keypair or minisign), and the client
  verifies the signature before replacing anything. A
  compromised download host must not be able to push code.
- The public key is pinned in the shipped binary/config; key
  rotation is signed by the old key, and a revocation path is
  documented before launch.
- Updates are opt-in or at least announced with a changelog
  and a defer option; no silent replacement of a running app.
- Downgrades are refused unless the user explicitly rolls back
  to the local checkpoint; the checkpoint/rollback path that
  exists today stays.
- The update channel serves the same immutable, hash-pinned
  artifacts as the release page. No separate mutable "latest"
  payload that bypasses `SHA256SUMS`.

## Order of work

1. SBOM attached to releases (done since v0.10.2; keep the
   manual attach in the immutable publish step).
2. Signed `SHA256SUMS` + installer verification (free, biggest
   origin-proof gain).
3. Attested desktop bundles riding with a release
   (attestation itself proven by completed desktop CI runs,
   green including macOS in v0.10.7).
4. Immutable releases + tag protection in repo settings.
5. Windows Authenticode and Apple notarization when the owner
   buys the identities; verify on real hardware; only then
   update DESKTOP.md and release copy to say signed.

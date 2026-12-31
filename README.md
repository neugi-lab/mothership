<p align="center">
  <img src="assets/neugi-mothership-icon-512.png" alt="MotherShip" width="220">
</p>

<h1 align="center">MotherShip</h1>

<p align="center">
  <strong>Your own AI agent, living on your own server. Controlled from your phone.</strong>
</p>

<p align="center">
  <img alt="Release v0.11.2-beta" src="assets/badge-release.svg">
  <img alt="Platform Linux and Windows" src="assets/badge-platform.svg">
  <img alt="By NeuGI" src="assets/badge-by-neugi.svg">
</p>

<p align="center">By <a href="https://www.neugi.com/#mothership">NeuGI</a>, Jakarta. Private, local-first Indonesian AI.</p>

Rent a small VPS, run one install command, and an AI agent moves in.
It works around the clock on hardware you own, takes orders from your
phone, and asks for your approval before anything important. Your
data stays on your machine. Cloud AI is a risk and a meter: your
invoices, stock, payroll, and contracts leave the building, and the
per-token bill never stops. MotherShip removes both.

**Built in public. Shipping in public.** v0.11.2-beta is our public
beta: live releases, fast iteration, early users on board while the
ship gets stronger every week.

## The numbers

| What | Number |
|---|---|
| Release files hash-verified | **532 files** in SHA256SUMS |
| Rust ecosystem, total peak memory | **12.1 MB** across four tools |
| WarpBrowser peak memory | **4.0 MB** vs Chrome at 646 MB |
| MotherShip core memory | **162 MB** |
| Ecosystem test suite | **15/15 green** |
| Phone pairing, first time | about **5 minutes** |
| Relay connecting phone to server | about **2.5 MB** |

![Peak memory comparison](assets/rss-chart.svg)

A small VPS runs the whole stack with room to spare. That is the
point: serious agent infrastructure on the cheap hardware people
already have, not a GPU bill.

## Start in three steps

1. **Get the latest release.** v0.11.2-beta for Linux and Windows,
   on the [Releases page](https://github.com/neugi-lab/mothership/releases).
2. **Run the one-line installer** on your VPS. It is safe to re-run:
   updating never touches your data.

   Linux and macOS:

   ```bash
   curl -fsSL https://raw.githubusercontent.com/neugi-lab/mothership/main/get.sh | sh
   ```

   Windows (PowerShell):

   ```powershell
   irm https://raw.githubusercontent.com/neugi-lab/mothership/main/get.ps1 | iex
   ```

   Both installers pin the current public beta, v0.11.2-beta, and
   verify the download against its SHA-256 sidecar before unpacking.
3. **Pair your phone.** Scan the QR code, confirm the security code,
   done in about 5 minutes. Your phone becomes the remote: send
   tasks, approve important actions, watch results come in.

Verify before you install: every release ships SHA256SUMS covering
532 files. Check the hashes, then trust the ship.

## What you get

- **Full control from your phone.** Sessions, history, and approvals
  in your pocket. Your laptop can sleep. The agent on your VPS keeps
  working.
- **Human approval gate.** The agent proposes, you decide. Important
  actions wait for your tap, and you can disconnect a device at any
  time.
- **Updates without drama.** Check for updates and update from your
  phone, or re-run the one-line installer. Your data is never
  touched by an update.
- **Proof of Done.** An agent that says "done" ships receipts:
  SHA-256 hashes of every output file, signed with Ed25519, ready
  for you to verify any time. One byte changes, you know.
- **Plain language.** Status, approvals, and the disconnect button
  are written for normal humans, not server admins.

## The ecosystem

<p align="center">
  <img src="https://raw.githubusercontent.com/neugi-lab/ship-ecosystem/main/assets/logo.png" alt="NeuGI ship ecosystem" width="420">
</p>

MotherShip sails with four Rust tools, each small enough to forget
and sharp enough to matter:

| Tool | Job | Peak memory |
|---|---|---|
| **WarpBrowser** | Reads the public web for the agent, returns clean data | 4.0 MB |
| **ShipVoyage** | Long-running coding tasks and one-command site launches, with rollback | 3.1 MB |
| **ShipDock** | Runs agent code in a jail: scrubbed env, no network by default | 2.6 MB |
| **PoD (Proof of Done)** | Signs and verifies receipts for finished work | 2.4 MB |

Together: 12.1 MB, 15/15 tests green, public code at
[neugi-lab/ship-ecosystem](https://github.com/neugi-lab/ship-ecosystem).
WarpBrowser runs about 161x lighter than Chrome in our controlled
comparison (4.0 MB vs 646 MB peak RSS).

## Public beta, full speed

v0.11.2-beta is the build we run and test daily on our own servers,
including real phone pairing, a live relay, and update checks from
the phone. Beta here means launch phase: interfaces evolve between
releases while early users shape the ship. What never changes: your
data is yours, the installer is safe to re-run, and every release
arrives with hashes you can verify.

Next on the chart: a public device table, broader platform builds,
and the road from public beta to the 1.0 release. Each milestone
ships in public, like everything so far.

## About NeuGI

MotherShip is built by [NeuGI](https://www.neugi.com/#mothership), an AI research
lab from Indonesia building private, local-first AI: data that never
leaves the office, the home, or the owner's server. Founded in
Jakarta in July 2025, shipping in public since day one.

Founder/CEO: Rangga Prayoga Hermawan, rangga@neugi.com. More at
[neugi.com/#mothership](https://www.neugi.com/#mothership). Identity: navy `#070d1f`, orange
`#ff7a1a`, bone `#f5f0e6`.

Questions and bug reports:
[Issues](https://github.com/neugi-lab/mothership/issues).

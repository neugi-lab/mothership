<p align="center">
  <img src="assets/neugi-mothership-logo.webp" alt="NeuGI MotherShip" width="520">
</p>

<h1 align="center">NeuGI MotherShip</h1>

<p align="center">
  <strong>One captain. A whole fleet behind it.</strong><br>
  The SubQ Savant-powered AI harness that points a million-token brain
  at your entire codebase, and only lets verified evidence into memory.
</p>

<p align="center">
  <a href="https://github.com/neugi-lab/mothership/releases/tag/v0.11.1-beta"><img alt="Release v0.11.1-beta" src="https://img.shields.io/badge/release-v0.11.1-beta-orange"></a>
  <a href="LICENSE"><img alt="MIT License" src="https://img.shields.io/badge/license-MIT-blue"></a>
  <img alt="Linux, macOS, Windows" src="https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey">
  <img alt="Python 3.10+" src="https://img.shields.io/badge/python-3.10%2B-yellow">
</p>

<p align="center">
  <img src="assets/mothership-ui.png" alt="NeuGI MotherShip app window: chat, files, editor, terminal, and Proof surfaces in one shell" width="920">
</p>

<p align="center">
  <strong><a href="https://github.com/neugi-lab/mothership/releases/download/v0.9.3/mothership-product-demo.mp4">Watch the 97-second product demo</a></strong>
  (recorded on an earlier build; the UI has moved on since):
  one-line install, connect, live Savant chat, Wingman, Drone, approval.
</p>

## Meet ShipMon

ShipMon lives in the MotherShip habitat: a dotted pet driven by one organism_state, in one window with Maxi, Compact, and Mini sizes. Click the pet in the header to switch size. Its status dot is honest, green alive, red heartbeat stale, no caption stuck on screen. Full introduction: [docs/SHIPMON.md](docs/SHIPMON.md). This is beta, labelled beta, with unproven native, voice mic, signing, and Mac legs stated plainly there.

## Install in one line

Linux and macOS:

```sh
curl -fsSL https://raw.githubusercontent.com/neugi-lab/mothership/main/get.sh | sh
```

Windows (PowerShell):

```powershell
irm https://raw.githubusercontent.com/neugi-lab/mothership/main/get.ps1 | iex
```

Before you run it:

- You need Python 3.10 or newer on your PATH (check with
  `python3 --version`, or `py --version` on Windows). Honest
  bound: CI currently tests Python 3.12 only, so 3.10/3.11 are a
  stated floor, not a CI-proven matrix.
- A SubQ API key powers the default Savant brain. Without one,
  the app, doctor, demo, scan, and memory still run offline.
  Other providers plug in through Settings today: one shared
  BYOK configuration for hosted providers, and each Wingman lane
  pins the main brain or that shared BYOK brain, or BYOK local
  for a loopback Ollama / LM Studio style endpoint (born
  disabled, loopback-only).

No administrator rights. The installer downloads the pinned v0.11.1-beta
release archive, verifies its SHA-256 checksum, installs per-user,
runs a health check, finishes with an offline smoke test, installs a
desktop shortcut with the MotherShip icon (applications menu on Linux,
Start Menu on Windows, `~/Applications` on macOS), and opens the app
window for you. Set `NEUGI_NO_OPEN=1` to skip auto-open (CI and
non-terminal runs skip it automatically) or `NEUGI_NO_SHORTCUT=1` to
skip the shortcut. Later launches: the shortcut, or
`neugi-mothership desktop`.
Re-running is safe: installs are idempotent, your data folder is
never touched, and uninstall keeps your data unless you purge it.

Prefer to inspect first? Download the archive and its `.sha256`
sidecar from the [v0.11.1-beta release](https://github.com/neugi-lab/mothership/releases/tag/v0.11.1-beta)
and run the bundled installer yourself. Full details in
[docs/INSTALL.md](docs/INSTALL.md).

## Quick start

The app window opens after install and connects automatically
(no token to copy). Add your SubQ key
in Settings (or set `SUBQ_API_KEY` for CLI runs), and talk to
MotherShip. Later launches: the desktop shortcut, or:

```sh
neugi-mothership desktop            # app window
neugi-mothership desktop --workspace .   # app plus editor for this folder
neugi-mothership doctor             # health check
neugi-mothership scan --repo .      # prompt-injection scan, no model call
neugi-mothership fix --repo . --task "Fix the failing test" \
  --allow-prefix src/ --test-cmd "unit=python3 -m unittest discover -s tests"
```

`fix` shows the exact diff and waits for your approval before
applying anything. Update by re-running the one-liner; it is
idempotent and keeps your data. Full guide:
[docs/USAGE.md](docs/USAGE.md) (mode glossary, first run,
keys, commands, Wingmen and Drones, voice, update and
uninstall),
[docs/INSTALL.md](docs/INSTALL.md) (install, manual install,
troubleshooting), [docs/DESKTOP.md](docs/DESKTOP.md) (shortcut,
auto-open, Tauri shell status),
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## What you can do in the first minute

Five things work from the one shell, no second app to open:

- **Start from a chip, not a blank box.** Starter chips offer
  concrete first moves (scan this repo, explain a file, plan a
  fix); after each reply, follow-up chips suggest the next
  question. One tap puts it in the composer for you to edit
  and send; typing your own always wins.
- **Ask about this page.** Browser control is experimental and
  born OFF: enable it in Settings, open the browser drawer,
  start the browser (MotherShip launches a local Chromium over
  loopback CDP, or attaches to your loopback CDP endpoint;
  takeover lets you drive by hand, resume hands it back), load
  a page, tap Ask about this page: the page title, URL, and screenshot
  status join the composer as structured context, so the agent
  knows which page you mean. Page pixels and page text are not
  pasted into chat; it does not click, submit, or log in.
- **Connect tools through one MCP card.** Settings carries a
  single MCP card: the built-in evidence server (read-only) plus
  your own custom servers over stdio or HTTP. Test runs
  `tools/list` only, so you see exactly which tools a server
  offers. Test itself never calls a tool. Execution is wired
  behind approval: chat proposes one call, MotherShip mints a
  single-use card bound to the tool name and argument hash
  (enabled, scoped, descriptor-pinned, quota-checked), and
  approving runs that exact `tools/call` once with the
  receipt recorded in Proof.
- **Talk, and cut in.** With voice on (experimental, off by
  default), a state pill always shows Listening, Thinking, or
  Speaking. Speak over a reply and barge-in stops playback;
  echo cancellation is requested first and the app reports what
  the browser actually applied, not what it asked for.
- **Clear approvals in one place.** Proof is the single review
  door: pending approvals, history, and handoffs in one list,
  with a pending-count badge on the rail so waiting work is
  visible without opening anything. Approve or send back from
  the same list; the decision stays hash-bound and single-use.

## Why MotherShip

Most agent harnesses chunk your code, embed it, and hope retrieval
finds the right pieces. MotherShip takes the opposite bet: when the
model can hold the whole thing, give it the whole thing.

- **Whole-codebase context.** MotherShip assembles your project into
  one request to [SubQ Savant](https://subq.ai), a long-context model
  built for exactly this. No chunking, no RAG, no retrieval lottery.
- **Evidence-gated memory.** Nothing enters long-term memory unless
  it can be verified verbatim against the source. Hallucinated
  "facts" about your code are rejected at the gate, not stored.
- **Approval where it matters.** Reads and analysis run freely.
  Writes, shell commands, and anything irreversible wait for a
  one-tap approval bound to the exact change by hash.
- **Savant at the center.** MotherShip is built around SubQ Savant's
  million-token context, with Snap handling fast reflex decisions and
  secrets redacted before any model request.
- **Bring your own key.** Savant is the default brain. One shared
  BYOK configuration (allowlisted host, model, vault key) plugs
  in through settings; a Wingman lane pins the main brain or
  that shared BYOK brain, it does not carry a private key.

Honest limits, current label beta: voice is tap-to-talk
half-duplex, not always-listening; physical mic and speaker
(ear gate), a real Mac install, and code signing are not yet
proven on hardware. Indonesian speech recognition accuracy is
limited, so check the transcript before sending. Details:
[docs/USAGE.md](docs/USAGE.md) and
[docs/INNOVATIONS.md](docs/INNOVATIONS.md).

## Measured, not promised

One recorded self-audit run (19 December 2026), pointed at a
snapshot of its own codebase, in one Savant request:

| Metric | Result |
| --- | --- |
| Prompt size | **1,071,526 tokens**, single request |
| Chunking / RAG | None |
| Findings produced | 4, each checked against source by hand |
| Fix flow | Hash-bound approval, then applied |
| Affected tests | RED 0/6 to **GREEN 6/6** after the fix |

The demo video linked near the top shows that run, time-lapsed. It is a
recorded run on a snapshot that is not shipped in this repo,
not a benchmark score: provenance, limits, and how to run the
analogous check on your own codebase are in
[docs/MEASURED.md](docs/MEASURED.md).

### Resource usage under full load (Windows reaudit, v0.10.7)

One recorded stress run (20 December 2026) on an 8 GB-class
Windows 10 audit machine, about 127 seconds with everything
running at once: app server (UI + API), browser control
(Chrome, 2 tabs, 12 multi-tab snapshot/network rounds),
`scan --repo` over the full repo (254 files, 118,119 lines),
the `fix` coding pipeline end to end (approval, edit, unit
tests), and a media/text `ingest` bundle. Peak working set,
sampled every 300 ms:

| Process | Peak |
| --- | --- |
| App server | 55 MB |
| Browser driver (Python) | 21 MB |
| Scan | 63 MB |
| Fix | 13 MB |
| Ingest | 50 MB |
| **Subtotal without Chrome** | **162 MB (0.16 GB)** |
| Controlled Chrome (10 processes, measured after load) | 646 MB (0.63 GB) |
| **Estimated total maximum** | **about 0.8 GB** |

No crash, OOM, or lock error: scan exited 0, ingest wrote its
bundle, the browser API stayed at 200, and `fix` finished with
its audit chain verified. The only load effect was CPU
contention (`fix` took 30.5 s concurrently versus about 6 s
alone). MotherShip itself stays under 0.1 GB; even with full
browser control the total stays under 1 GB, comfortable on an
8 GB machine. Method, sampler caveat, and limits are in
[docs/MEASURED.md](docs/MEASURED.md).

## One captain, two kinds of crew

You talk to one face: **MotherShip**. Behind it, work fans out.

- **Drones** are one-shot background tasks. You say "go", they run,
  and the result comes back as a card with activity and progress.
  No babysitting, no tab-hopping. Stopping is per Wingman lane
  plus a global fleet stop, not per Drone: queued work cancels
  and a running result is discarded, but an in-flight provider
  call may still finish and bill on your key.
- **Wingmen** are persistent lanes you create when you want a team:
  each with its own memory scope, pinning either the captain's
  main brain or the one shared BYOK brain (same BYOK config and
  vault key for every BYOK-pinned lane, no private model or key
  per lane). MotherShip orchestrates both. Mode words are
  defined once in the glossary in
  [docs/USAGE.md](docs/USAGE.md#modes-one-glossary).
- **Snap** is the reflex layer: fast routing, redaction, and approval
  decisions that never need the big brain. **Savant** is the mind:
  discussion, planning, and the million-token reads.

The interface follows the same idea: a pro-grade workspace on the
outside, a companion you can brainstorm with on the inside. Activity,
approvals, browser, and background progress live in a floating
drawer, so the main view stays clean on desktop and mobile alike.

## What's inside

- Chat with streaming, memory recall with provenance, and one-tap
  options when a decision is yours to make. Discuss, pick an
  option, tap Gas: the task runs in the background and the result
  returns as a card.
- **Workspace IDE in the same shell**, three modes for three jobs:
  Cruiser (code: files, editor, terminal with history, debugger,
  outline, problems), Frigate (vibe: prompt to preview, iterate,
  request an agent run that returns as an approval card), and
  MotherShip (orchestrate: sources, organism, approvals, evidence,
  ledger, Proof boundary). Layout is remembered per mode.
- **Full-stack loop without leaving the app:** approval-gated
  terminal (allowlist, single-use approval for code execution),
  `pip` / `npm` installs into the workspace, dev servers you can
  start, check, and stop (`serve`), and a Git panel
  (init, add explicit files, commit, push to origin, no force).
- **Multi-project:** a persistent project registry with a header
  switcher. Switching needs no restart, confinement stays one
  owner per project, and an approval card always writes in the
  project it was minted in, even after you switch.
- Workspace files, terminal, and browser control behind the approval
  gate, with race-safe writes and idempotent dispatch. Proof
  surfaces load in-shell with a loading indicator, and Memory /
  Evidence inspector refresh live from this machine when connected
  (recorded surfaces stay labelled recorded).
- **MCP through one door:** built-in read-only evidence server plus
  your own stdio or HTTP servers, born disabled, descriptor-pinned.
  HTTP servers can authenticate with `bearer_env` (you name the
  environment variable; the token is never stored or shown).
  Every `tools/call` is minted as a single-use, digest-bound
  approval card first; reject or replay executes nothing, and the
  receipt lands in Proof. A dev CLI mirrors it:
  `neugi-mothership mcp call --server ... --tool ... --args '{...}'`.
- **Egress you can audit:** browser page-egress policy with an
  audit tail, and the Python HTTP leg pins DNS: resolve once per
  hop, refuse private or metadata answers, connect to the
  validated IP with the real hostname for SNI, certificate, and
  Host. Browser page-egress has three modes: off, deny-list
  resolve-and-block, and pinned (opt-in, born off): a loopback
  CONNECT proxy resolves each host once, refuses private or
  metadata answers before connecting, and relays raw bytes so
  TLS SNI, certificate, and Host keep naming the real host.
  A dead proxy fails closed, never falls back to direct.
- **Channels, honestly labelled:** Telegram, Slack, and
  WhatsApp are wired born disabled with mandatory allowlists,
  signature-verified webhooks (Slack/WhatsApp), and inbound
  treated as untrusted; file proposals still need an approval
  card. Live provider accounts are not yet proven; the
  fixtures are.
- **Bahasa Indonesia / English:** switch language in Settings with
  no reload. Static UI coverage is 100% of eligible strings
  (444/461; the rest are proper nouns and examples), toasts
  and iframe chrome included; server-sent labels and model
  replies stay as they are, stated plainly.
  Settings copy is plain language first, technical term second.
- Voice in and out (experimental, off by default): SWARAI Duplex
  Nano System, tap-to-talk half-duplex today with local
  streaming voice-activity endpointing. Spoken replies use
  the browser/OS speech fallback today: the local SWARAI
  Nano TTS voice pack is not distributed with MotherShip
  and has no download command yet, so the synthetic-voice
  choice only takes effect on a machine where that pack
  was installed locally by hand.
  SWARAI ASR Nano is
  based on Whisper tiny by OpenAI (MIT), ggml conversion via
  whisper.cpp (MIT); NeuGI did not train the ASR weights, and
  Indonesian accuracy is limited. Models are not in the repo and
  never download silently; install the ASR model explicitly by
  running, from the installed MotherShip folder (locations in
  [docs/INSTALL.md](docs/INSTALL.md)),
  `python3 -m mothership_app.voice_keyless download-swarai-asr-nano`
  (SHA256-verified into `~/.neugi/voice-pack`, plus a whisper.cpp
  `whisper-cli` binary there or `NEUGI_WHISPER_CLI`)
- Wingman lanes pin the main brain, the one shared BYOK brain, or
  BYOK local (loopback-only local model, born disabled, anti-SSRF
  validation); keys in a local vault
- **Experimental desktop control** (off by default, warning in
  Settings): exact-call approval per action, a latched kill
  switch that burns pending cards, Proof receipts; no screen
  perception, and the Windows desktop backend is not built yet
- Secret redaction on everything that leaves the machine
- Doctor, clean install, rollback checkpoint, and uninstall that
  keeps your data

## How it uses SubQ Savant

MotherShip is built around Savant's long context:

1. The workspace is assembled locally, with secrets redacted first.
2. One request carries the whole codebase to Savant. Savant also
   accepts image input, so screenshots and diagrams join the same
   conversation.
3. Findings come back with citations. Memory accepts only evidence
   that verifies verbatim against the source files.
4. Any fix is presented for approval, bound by hash to the exact
   change, then applied and re-tested.

Snap handles the fast path as a remote decision model
(SubQ, on your key; state is secret-redacted before it
leaves this machine, and every reflex has a deterministic
local fallback when the API or key is unavailable), so
Savant is spent where depth matters: whole-project
reasoning in a single pass. Detail: docs/SNAP.md.

## Source

The full source is in this repository: the harness, Snap reflex
layer, Wingman and Drone lanes, UI, installer, and examples.
The same source ships in the v0.11.1-beta release archive
(`mothership-v0.11.1-beta.tar.xz` for Linux/macOS,
`mothership-v0.11.1-beta-windows.zip` for Windows), version-pinned;
the archive is verified against its release `.sha256` sidecar
(same origin: proves an intact download, not the publisher)
and every installed file against SHA256SUMS. Pin
`NEUGI_EXPECTED_SHA256` from a second channel for origin
proof. Unsigned: see docs/SIGNING.md.

## Repository layout

| Package | Role |
| --- | --- |
| `harness.py`, `agent_loop.py`, `neugi_cli.py` | Core harness, agent loop, CLI |
| `mothership_security_core.py` | Canonical secret-redaction engine (one copy, imported by every lane) |
| `tests/` | 1,108 tests: approval and confinement, MCP tools/call, DNS pin + CONNECT proxy, multi-project, i18n, channels, computer_use, redaction, package check, vault, CLI |
| `mothership_snap/` | Snap reflex layer: routing, redaction, approval |
| `mothership_trust/` | Authority, approvals, firewall, citations, ledger |
| `mothership_app/` | App server, chat transport, Wingman lanes, voice |
| `src-tauri/` | Tauri v2 native shell (built unsigned by CI, see docs/DESKTOP.md) |
| `mothership_gateway/` | Gateway, settings, proof certificates |
| `mothership_connectors/` | Connector runtime, MCP OAuth, webhooks |
| `mothership_surfaces/` | Cards, feed, library, memory search, persona, spaces |
| `mothership_workspace/` | Workspace tools, terminal, browser control |
| `mothership_mcp/`, `mothership_coding/`, `mothership_executor/` | MCP server, coding lane, executors |
| `mothership_counterfactual/`, `mothership_capsule/` | Counterfactual checks, context capsules |
| `ui/`, `assets/`, `examples/` | Interface, brand assets, runnable examples |
| `get.sh`, `get.ps1`, `installer.py` | One-line installer and health checks |

## Security

Found something? See [SECURITY.md](SECURITY.md). MotherShip never
sends your keys anywhere except the provider you configured, and
redacts secret-shaped content before any model request.

## License

[MIT](LICENSE) © 2026 NeuGI contributors.

<p align="center">
  Built by <a href="https://neugi.com">NeuGI</a>, founded by
  Rangga Prayoga Hermawan · Laboratorium Riset AI
</p>

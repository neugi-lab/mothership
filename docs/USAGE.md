# Using NeuGI MotherShip

MotherShip has two faces: the app window for conversation and
approvals, and the `neugi-mothership` command line for scripted
work. Both talk to the same local install and the same data
folder (`~/.neugi-mothership` by default).

## First run

After the one-line install the app window opens by itself. If it
does not, or on later days, launch it either way:

```sh
neugi-mothership desktop          # app window (chromeless)
neugi-mothership app              # same app, prints a loopback URL
neugi-mothership desktop --workspace .   # app plus editor for this folder
```

The server binds `127.0.0.1` only and the app connects
automatically: the launcher hands the per-run local token to the
UI in the URL fragment, the UI stores it only in that tab session
and scrubs the fragment. Manual token paste in Settings is only a
fallback. Ctrl-C in that terminal stops the server.

Check the install any time:

```sh
neugi-mothership doctor           # health check, plain language
neugi-mothership --version
neugi-mothership demo             # offline smoke test, no key needed
```

`demo` is a mock: it proves the deterministic gates run, calls no
model, and is not a model score.

## Add a model key

The default brain is SubQ Savant and needs your own key. Two
supported ways, pick one:

1. In the app: open Settings and store the key in the local
   vault. Keys are only ever sent to the provider you configured.
2. In the shell, for CLI runs:

   ```sh
   export SUBQ_API_KEY="..."       # Linux/macOS
   $env:SUBQ_API_KEY = "..."       # Windows PowerShell
   ```

   Or store it in the vault from the CLI (you are prompted
   without echo):

   ```sh
   neugi-mothership settings vault-put subq
   neugi-mothership settings list  # see settings, vault names, connectors
   ```

Other providers plug in through Settings (BYOK) for app chat
(allowlisted OpenAI-compatible hosts), and a Wingman lane can
pin the captain brain or the BYOK brain. Scope limit, stated
plainly: CLI `fix` whole-repo runs are Savant-only today and
refuse other provider settings rather than silently
rerouting.
Without any key, MotherShip still runs: doctor, demo, scan,
ingest, memory, and the app in dummy mode all work offline.

Never put a key in `neugi-mothership.json`, in a repo, or in
chat. The starter config is secret-free by design; the CLI
refuses secret-looking values in it.

## Everyday commands

```sh
# Scan a repo for prompt-injection content (no model call, CI-safe)
neugi-mothership scan --repo . --fail-on-findings

# Bundle a folder into an auditable local context package
neugi-mothership ingest ./my-project

# Ask the router where a task would run (no model call)
neugi-mothership route --kind classify --text "triage this bug"

# Small read-only helper tasks (live model, gated and metered)
neugi-mothership assist --kind summarize_short --file notes.md

# Keyless web research with cited sources
neugi-mothership research search "tauri v2 signing windows"
neugi-mothership research deep "compare long-context harnesses"

# Memory: only verbatim-verified evidence is stored
neugi-mothership memory list
neugi-mothership memory search "release checklist"
```

Run `neugi-mothership --help` for the full command list and
`neugi-mothership <command> --help` for each command's flags.

## Fix a repo, with approval

`fix` is the coding lane: plan, show the exact change, wait for
your approval, apply, then run the tests you named. The model
only picks from test labels you declared; it cannot invent shell
commands.

```sh
cd my-project
neugi-mothership init             # starter config, once per project
neugi-mothership fix \
  --repo . \
  --task "Fix the failing add() test" \
  --allow-prefix src/ \
  --test-cmd "unit=python3 -m unittest discover -s tests"
```

- `--allow-prefix` bounds where edits may land (repeatable).
- `--dry-run` prints the plan and changes nothing.
- `--live` uses your Savant key for the whole-repo read;
  `--mock-plan plan.json` replays a recorded plan offline.
- Approval is bound by hash to the exact diff. If the tree
  changes under it, the approval no longer applies.

On Windows use `python` or `py` in test commands if `python3`
is the Microsoft Store stub on your machine.

## Wingmen and Drones

You talk to MotherShip. Behind it:

- **Drones** are one-shot background tasks. Dispatch one from the
  app, watch activity and progress in the drawer, stop it with
  the kill switch, and read the handoff card when it lands.
- **Wingmen** are persistent lanes you create in the app's Fleet
  panel when you want a standing team: each with its own memory,
  model, and vault key. MotherShip orchestrates; you keep one
  conversation.

Approvals for writes, shell commands, and anything irreversible
appear as cards. Approve once, or reject; the decision and its
hash are recorded in approval history.

## Companion chips

An empty chat shows starter chips: short, concrete first moves
such as scanning the open repo or explaining a file. After a
reply lands, follow-up chips under it suggest the next
question. Tap a chip and its text lands in the composer
(appended to anything you already typed) for you to edit and
send; starter and follow-up chips never send on their own.
One exception: the Drone follow-up chip is an action chip and
dispatches a background Drone immediately on tap. Ignoring
chips costs nothing, and anything that writes or runs still
meets the normal approval card first.

## Ask about this page

Open the browser drawer from the rail, load the page you want
to discuss, then tap **Ask about this page**. The page title,
URL, and screenshot status are put into the composer as
structured context, and you type your question as usual
("summarize this in five bullets", "what does this error
mean", "which claims here need a source").

Limits worth knowing:

- It reads the page currently shown in the drawer, including
  pages you opened by hand during browser takeover. It does
  not click, submit forms, or sign in for you; acting on a
  page stays behind the approval gate.
- Page text and screenshot pixels are not pasted into chat.
  Raw pixels bypass the text redactor and can carry secrets,
  so the context names the page without copying it.
- Page content is untrusted input. MotherShip treats
  instructions inside a page as content to discuss, not
  commands to follow, and the prompt-injection scan applies.
- Browser agent tools (M1) exist on the local API: snapshot
  with stable element refs, find, click/fill/press by ref,
  and wait, approval-gated for external actions and paused
  during human takeover. Chat does not call them yet; that
  function-calling lane is a stated residual, and Ask about
  this page stays read-only context.

## MCP servers (one card)

Settings has one MCP card. It lists every Model Context
Protocol server MotherShip knows about, in one place:

- **Built-in evidence server.** Ships with MotherShip,
  read-only: it exposes verified evidence and memory lookup,
  and cannot write, run commands, or change files.
- **Your custom servers.** Add one with a name plus either a
  stdio command (a local program MotherShip starts and talks
  to over stdin/stdout) or an HTTP URL (a server already
  running, local or remote).

Working with the card:

1. **Add.** Name it, pick stdio or HTTP, enter the command
   (with arguments) or the URL, save. Nothing connects yet.
2. **Test.** Test connects once and runs `tools/list` only.
   You get the tool names the server offers, or a plain error
   (command not found, connection refused, bad response).
   Test never runs a tool.
3. **Toggle.** Switch a server off to keep its configuration
   without connecting to it. Switch it back on to pin the
   reviewed descriptors and make its scoped tools callable.
4. **Remove.** Deletes the entry from the card. Removing a
   custom server does not uninstall the program or stop a
   remote server; it only forgets the connection here. The
   built-in evidence server can be toggled but not removed.

Agent execution of MCP tools is wired behind approval. In
chat, the model sees only enabled, scoped-on,
descriptor-pinned tools and proposes one call at a time;
MotherShip mints a single-use approval card bound to the
tool name, the argument hash, and the pinned descriptor
hash. Approving runs that exact `tools/call` once through
the registry gate (enabled, scope, pin re-checked against a
fresh listing, per-server quota) and records the receipt
in Proof; rejecting, expiry, or a descriptor change runs
nothing. The same card can be minted directly with
`POST /api/mcp/servers/{id}/call` `{tool, arguments}` on
the token-authenticated loopback API; that route only
mints the card, it never calls the tool itself. Tool
results are untrusted data, labelled as such, and stored
arguments are scrubbed from the card once it resolves.

Warning, stdio commands: a stdio entry is a program that runs
on your machine with your permissions the moment it connects
for a test or a tool call. Add only commands you would type
in your own terminal, from sources you trust, pinned to a
version you checked. A command copied from a web page deserves
the same suspicion as a shell one-liner copied from a web
page. For HTTP servers, prefer HTTPS and a server you control;
tool descriptions returned by any server are untrusted text
and are shown to you, not obeyed.

## Proof: one review door

Proof collects everything waiting on you: pending approval
cards, approval history, and background handoffs, grouped by
intent, each with its commands, test evidence when present,
and a snapshot hash. The rail carries a badge with the pending
count, so waiting work is visible from any view; the badge
clears as you decide. Approve or send back from the list
itself. Decisions reuse the existing single-use, hash-bound
approval endpoint: if the underlying change moved, the
approval no longer applies and you review the new state.

## Voice (experimental)

Voice is off by default. Enable it in Settings under
Experimental. The voice system is the SWARAI Duplex Nano
System. Today it is tap-to-talk half-duplex: tap the mic to
start, local streaming voice-activity detection ends the turn
when you stop speaking (tap again to stop sooner), then
SWARAI ASR Nano transcribes through the redaction gate into
the composer for you to send, and replies are spoken by
the browser/OS speech fallback. That fallback is the public
path today: the local SWARAI Nano TTS voice pack is not
distributed with MotherShip and there is no download
command for it, so the synthetic voice you pick in Settings
only takes effect on a machine where that pack was
installed locally by hand; everywhere else the browser/OS
voice speaks. It is not always-listening
full duplex. SWARAI ASR Nano is
NeuGI packaging of Whisper tiny weights by OpenAI (MIT),
ggml conversion via whisper.cpp (MIT); NeuGI did not train
the ASR weights. Models are not in the repo and never
download silently; the explicit download command and its
licence notes are in the README. From the installed
MotherShip folder, `python3 -m mothership_app.voice_keyless
status` reports exactly what is present in the voice pack
(model, checksum, `whisper-cli`) and the next step; it makes
no network call. Indonesian recognition accuracy is limited;
check the transcript before sending anything that acts.

While voice is on, a state pill stays visible with one of
three states: **Listening** (mic open, your turn),
**Thinking** (transcript sent, reply being prepared), or
**Speaking** (reply playing). If the pill says Thinking, the
mic is not recording; if it says Listening, it is. To cut a
reply short, just speak: barge-in stops playback and starts
listening. Echo cancellation, noise suppression, and gain
control are requested from the browser first, and the app
reports the settings the browser actually applied, with a
plain-audio fallback only when the browser rejects the
constraints outright. On speakers without echo cancellation,
use headphones: the mic can hear the reply and interrupt it.
Physical mic and speaker behaviour (the ear gate) is not yet
proven on hardware, which is one reason the label stays
PARTIAL.

## Update, rollback, uninstall

Update by re-running the one-liner. It is idempotent, verifies
checksums, keeps a rollback checkpoint, and never touches your
data folder.

```sh
curl -fsSL https://raw.githubusercontent.com/neugi-lab/mothership/main/get.sh | sh
```

Windows: re-run the PowerShell one-liner from the README.

Rollback and uninstall run from the installed copy; the
installer prints the exact paths at install time. Typical
locations: `~/.local/share/neugi-mothership/` (Linux),
`~/Library/Application Support/NeuGI MotherShip/` (macOS),
`%LOCALAPPDATA%\NeuGI\MotherShip\` (Windows).

```sh
python3 installer.py status       # what is installed
python3 installer.py rollback     # restore pre-install state
python3 installer.py uninstall --dry-run   # print the plan first
python3 installer.py uninstall    # keeps your data
python3 installer.py uninstall --purge-data   # also removes data
```

`--purge-data` removes the data folder only; the voice pack
and authority key under `~/.neugi/` remain, delete by hand.
Uninstall removes the desktop shortcut and icon the install
recorded, and on Linux the marked PATH line in your shell
profile; `--dry-run` lists them first.
See [INSTALL.md](INSTALL.md) for install details and
[DESKTOP.md](DESKTOP.md) for the shortcut, auto-open, and the
unsigned Tauri shell.


## Fake-IP networks (TUN proxies)

Some networks synthesize 198.18.0.0/15 answers for public
hostnames (fake-IP TUN mode). MotherShip refuses those
answers by default everywhere, including the sandboxed-code
egress check (`check_egress_host(..., allow_fake_ip=False)`).
Only explicit human consent changes that:
`neugi-mothership research --allow-fake-ip search "..."`
(the flag sits on `research`, before the subcommand), or `allow_fake_ip=True` for an allowlisted
egress host. Consent covers allowlisted hostnames only; a
literal 198.18.x.x address, loopback, cloud metadata
(169.254.169.254) and other private answers stay refused
either way. If egress or research fails on such a network,
that refusal is the safe default, not a bug: opt in only on
a network you trust, since the TUN proxy then sees the
connection metadata.

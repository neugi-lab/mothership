# Using NeuGI MotherShip

MotherShip has two faces: the app window for conversation and
approvals, and the `neugi-mothership` command line for scripted
work. Both talk to the same local install and the same data
folder (`~/.neugi-mothership` by default).

## Modes: one glossary

MotherShip uses three different vocabularies, and they answer
three different questions. They are not three names for one
switch, and changing one never changes another:

1. **Intent mode** (chat and TUI): what may your next message
   do? `hybrid`, `plan`, `build`, or `discuss`.
2. **Interface mode** (editor and recorded workspace): which
   panels are in front of you? Cruiser, Frigate, or MotherShip.
3. **Fleet** (app): who does background work? A Drone or a
   Wingman. These are workers, not modes.

The same word always means the same thing below. Where a word
is reused in a second place (MotherShip the product versus
MotherShip the interface mode, Frigate the interface mode
versus a Frigate agent run), the table says so explicitly.

### Intent modes: hybrid, plan, build, discuss

The chat composer selector and the TUI/CLI `--mode` flag share
one value list, so `plan` in chat and `plan` in the TUI are the
same intent. Chat and the TUI share one home: the TUI queue,
mode, model and effort persist across restarts, build items
mint the same approval cards the GUI shows, and y/n in the
TUI decides those same cards. `/run` consumes the oldest
discuss item through the same chat transport and shared
session as the GUI; with no brain connected it says plainly
that no model ran and nothing was spent.

| Mode | Meaning | What can happen |
| --- | --- | --- |
| `hybrid` (default) | Follow the message: discuss, plan, draft, code, or propose, as asked | Chat may propose a file write or tool call, always behind an approval card. An explicit Drone command dispatches a Drone |
| `plan` | Give a concrete plan with steps and risks; claim nothing executed | Chat offers no browser or MCP tools. If the reply still contains a file proposal, it becomes an approval card only; nothing is applied without your approval. In the TUI it queues a read-only item |
| `build` | Build-ready output, not just talk | Chat may propose file writes and tool calls behind approval cards; risky actions never execute silently. In the TUI, Enter queues a build item for approval |
| `discuss` | Brainstorm and compare options; decide nothing yet | Chat executes and proposes nothing: no file cards, no tools, no Drone dispatch. Replies end with tappable options. The separate Discuss card is the same intent with an explicit exit: tap a preference, or Gas to run one option as a background task |

Keys in chat: Enter sends in the selected mode, Shift+Enter
adds a line, and Ctrl+Enter (Cmd+Enter on Mac) switches the
selector to `build` and sends. That switch is visible and
stays on `build` for later messages until you change it or
reload the page; it is not a one-message override.

Keys in the TUI (`neugi-mothership tui --mode <mode>`): the
prompt is named after the active mode, Enter queues in that
mode, `/build <text>` queues a build item for approval in
`hybrid` mode, and `q` quits. In `plan` and `discuss`, a
direct build request is refused, not silently turned into a
discussion. On a wide terminal (100+ columns) the TUI splits
2/3 chat + 1/3 multifunction rail (model/effort, queue,
recent activity, and organism/memory/checkpoint facts when
they exist on disk); narrower stays one column, and pipes,
files and `NO_COLOR` get a plain transcript with no ANSI.
Slash commands are the palette (`/` completes): `/mode`,
`/model`, `/effort`, `/status`, `/build`, `/approve`,
`/reject`, `/queue`, `/run`, `/history`, `/browser`,
`/organism`, `/memory`, `/checkpoint`, `/clear`, `/help`,
`/quit`.
Honest limits: discuss items run only when you type `/run`
(no auto-run on submit); build runs only behind its approval
card; `/browser` reports the real provider status and the
GUI drawer drives pages, the TUI does not. Project
checkpoint, evolution checkpoint and session resume are
three different things and are named separately; rollback
and resume stay in their own commands, the TUI reports
what is on disk. The GUI composer does not yet show the
TUI queue file. `neugi-mothership hybrid --discuss <text>` queues
one item the same way and prints its lane and status as JSON;
it does not run it. Despite its name, the `hybrid` command is
not a fifth mode: it reports or queues on the same core
session the TUI uses.

### Interface modes: Cruiser, Frigate, MotherShip

Cruiser, Frigate, and MotherShip are layouts. Switching
changes which panels are visible and restores the layout you
saved for that mode. It does not change the chat intent mode,
the brain, your key, or any permission: approvals stay
hash-bound and single-use in every layout. MotherShip the
interface mode is not a stronger brain than Cruiser; it is
the same product with the organism, research, evidence, and
approval panels in front of you.

| Mode | Sublabel | Use it for |
| --- | --- | --- |
| Cruiser | daily driver | Your real files: focus task, file tree, editor, search, terminal |
| Frigate | prompt to preview | Describing a change and iterating against a live preview beside the prompt |
| MotherShip | full organism | Giant-context audit work: research sources, evidence, approvals, ledger, agents |

Two surfaces share these names but not the same data. The
editor (`editor.html`, opened with `--workspace`) works on
your real, confined folder. The recorded workspace
(`workspace.html`) shows recorded claims and a recorded
terminal, not your files; its Frigate preview is local and
sandboxed, and its mode note links to the matching editor
mode for real files. Same name, same layout intent, different
data: check which surface you are on before trusting a file
or terminal you see.

In the editor's Frigate mode, **Iterate** records the prompt
and refreshes the sandboxed preview from the open buffer; no
model runs. **Request agent run** is the separate Frigate
agent run: approving its single-use card runs one capped
Savant call on your own key and returns text to review. It
edits no file for you; you apply anything you keep yourself,
in Cruiser or through chat/`fix` approval.

### Projects: the header switcher

One MotherShip can hold several projects. A project is one
folder on this machine, named by you. The header project
switcher (a dropdown beside the About button, keyboard
accessible with arrow keys) lists your projects; the `+`
button adds a folder by path, the `-` button removes the
active project from the list (files on disk are never
touched). Adding the first project opens it; adding another
never steals the switch. Switching is instant, no restart:
files, editor, terminal, LSP and debugger follow the active
project, and the active project is remembered across page
reloads and app restarts. Starting with
`neugi-mothership app --workspace <dir>` registers that
folder (keeping your chosen name for it) and makes it
active.

State stays per project. Each project has its own confined
workspace, terminal (history and single-use command
approvals), and editor task list, research restore and vibe
iterations; an approval minted in one project cannot be
spent in another. Approval cards are stamped with the
project they were minted in, shown on the card, and a
file-write card writes in its origin project even if you
switched since; if that project was removed, approving
writes nothing and says so. A dev server started in a
project keeps running under that project across switches
and stops when the project is removed or MotherShip exits.

The list persists as `projects.json` in the MotherShip home
(names and paths only, no secrets). The MotherShip home
itself, anything inside it, and any folder containing it
cannot be a project, so the vault and approval stores never
become editable workspace files. If `projects.json` is
corrupt, MotherShip fails closed: no workspace opens, the
switcher shows the reason, and the file is left untouched
for you to fix or delete. A project whose folder was moved
or deleted stays listed as missing; switching to it refuses
and the previously active project stays active.

### Fleet: Drone and Wingman

You talk to MotherShip; the fleet works behind it. Neither is
a mode you switch into.

- **Drone**: a one-shot background task. Dispatch it from the
  app, from the Drone chip, or by typing an explicit command
  such as "Run it as a Drone: <task>" in chat (any intent mode
  except `discuss`). It runs one capped model turn, hands a
  report back into chat, and is gone. The dispatch tap is the
  approval for that one turn.
- **Wingman**: a persistent lane you create in the Fleet
  panel when you want a standing team member, with its own
  name, role, memory scope, and provider pin (captain brain
  or your BYOK brain; a BYOK pin never silently falls back to
  the captain key). Zero Wingmen is the default.

A Drone or Wingman turn produces a report. It cannot approve
anything, widen its scope, or execute file, shell, or browser
actions. Each lane and the whole fleet have a kill switch;
killing stops delivery and future work, but a provider call
already sent may still finish and bill on your key.

### Frigate, chat, or `fix`: which one?

- **Chat** (`hybrid` for everyday asks, `build` when you want
  build-ready output): questions, explanations, drafts, and
  small proposed file writes that land only after you approve
  the card. Best when the conversation is the work.
- **Frigate**: visual iteration. Describe it, see the preview,
  adjust. Best for pages and UI you judge by looking. When an
  agent run proposes a file, it becomes the same file-write
  approval card chat mints (diff shown, base pinned);
  approving that second card writes it, rejecting writes
  nothing. The run itself never writes.
- **`fix`** (CLI): a whole-repo coding task with named tests.
  It plans, shows the exact diff, waits for hash-bound
  approval, applies, then runs the tests you declared.
  `--allow-prefix` bounds where edits may land. Best when the
  change must prove itself against a test suite. See
  "Fix a repo, with approval" below.
- **Cruiser**: you driving by hand, files and terminal, no
  agent in the loop.
- **Drone**: a report you want later while you keep working.
  **Wingman**: the same, but a standing lane with memory.

### Build a full-stack project in the editor

1. Ask in chat for the files. Each proposed file arrives as an
   approval card with a unified diff; approve to write it
   through the confined workspace, reject to write nothing.
2. Test from the editor terminal: `python3 -m unittest
   discover -s tests` or `npm test`. Code runs need a
   single-use approval card bound to the exact command.
3. Install dependencies the same way: `python3 -m pip install
   requests==2.32.3` installs into `.mothership-packages`
   inside the workspace (later python runs get it on
   PYTHONPATH), and `npm install` fills `node_modules`.
   Plain registry package names only; URLs, files, and index
   flags are refused. Installs need the network, so they run
   policy-only outside the no-network fence, labelled on the
   card and the result.
4. Run a dev server: `serve python3 backend.py`, `serve node
   server.js`, or `serve python3 -m http.server 8810
   --directory frontend` (bind forced to 127.0.0.1). The
   server keeps running after the command returns; `serve
   status` lists servers with their output tail, `serve stop
   [port]` ends them, and they end when MotherShip exits. A
   server that dies on startup reports its real exit code and
   output instead of pretending to serve.
5. Ship it from the Git panel (Cruiser/MotherShip modes) or
   the terminal: `git add <files>` (explicit paths only,
   `git add .` is refused so secrets are never staged by
   accident), `git commit -m "message"`, `git push` (origin
   only, no force). Each write is its own approval card; git
   write runs policy-only because it needs your git identity
   and may run hooks.

The terminal is still not a shell: no pipes, no redirects, no
free-form commands. Read-only inspection (`pwd`, `ls`, `wc`,
`head`, `tail`, `git status/diff/log/branch`, `serve
status/stop`) runs at once; everything that executes code,
touches the network, or mutates state asks first.

### Mode continuity: what sticks, what resets

| Choice | Sticks where | Resets when |
| --- | --- | --- |
| Chat intent mode | The open page; Ctrl+Enter moves it to `build` and it stays there | Page reload returns to `hybrid`. It is not synced to the TUI or editor |
| TUI/CLI `--mode` | That one invocation (default `hybrid`) | Every new `tui` or `hybrid` run starts from the flag |
| Editor interface mode | Saved in this browser, with a separate saved layout per mode | A mode hash in the URL (below) overrides the saved mode on load |
| Recorded workspace mode | Saved in this browser, with a separate saved layout per mode | Clearing browser storage returns to Cruiser. It has no mode hash of its own |
| Drone tasks, Wingman lanes | The app data folder; Wingmen persist until you kill them | A Drone ends with its handoff; it has no persistent identity |

Switching interface mode never loses the other modes' layouts:
each mode restores its own panel sizes and visibility. It
also never carries an approval across: a card approved in one
layout is the same hash-bound, single-use card in another.

### Shortcuts and mode hashes

| Where | Keys or hash | Effect |
| --- | --- | --- |
| Chat | Enter / Shift+Enter | Send in the selected intent mode / new line |
| Chat | Ctrl+Enter or Cmd+Enter | Switch selector to `build` and send |
| TUI | Enter, `/build <text>`, `q` | Queue in active mode, queue a build item, quit |
| Editor | Ctrl+Shift+M | Cycle Cruiser, Frigate, MotherShip |
| Editor | Ctrl+Alt+1, 2, 3 | Cruiser, Frigate, MotherShip directly |
| Editor | Ctrl+Shift+V / R / A / D | Frigate prompt, MotherShip source search, organism refresh, Cruiser focus task done |
| Editor | `editor.html#cruiser`, `#frigate`, `#mothership` | Open in that interface mode; the hash wins over the saved mode on load |
| Recorded workspace | Alt+M | Cycle Cruiser, Frigate, MotherShip |
| Recorded workspace | Arrow keys, Home, End on the mode switch | Move between modes; the focused mode activates |

Two hash expectations worth knowing. First, switching mode
inside the editor does not rewrite the URL hash, so reloading
a tab whose hash still says `#frigate` returns to Frigate even
if you switched to Cruiser before reloading; remove the hash
to go back to the saved mode. Second, the recorded workspace
has no mode hash: its Cruiser and Frigate notes link out to
`editor.html#cruiser` and `editor.html#frigate` for real
files, which is a surface change, not just a mode change.

## First run

After the one-line install the app window opens by itself. If it
does not, or on later days, launch it either way:

```sh
neugi-mothership desktop          # app window (chromeless)
neugi-mothership app              # same app, prints a loopback URL
neugi-mothership desktop --workspace .   # app plus editor for this folder
```

The server binds `127.0.0.1` only and the app connects
automatically: the launcher hands the UI a single-use connect
code in the URL fragment (20 s on the auto-open desktop path,
120 s on printed manual links), the UI exchanges it for the
per-run token over loopback, stores the token only in that tab
session, and scrubs the fragment. The token itself never
enters a browser command line and is never printed to the
launcher terminal. Manual token paste in Settings is only a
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

A model on this machine works too (local model, born off):
run an OpenAI-compatible server locally (Ollama at
`http://127.0.0.1:11434/v1`, LM Studio usually at
`http://127.0.0.1:1234/v1`), then in Settings turn on
"Local model on this machine (opt-in)", set the address and
the model name exactly as the server lists it, use "Check
local model" to see the server's model list, and choose
"Local model" as the brain. Chat then answers from that
local model on this machine and nothing leaves the machine;
the same redaction and empty-reply retry apply as for cloud
brains. The address is loopback-only (127.0.0.1, localhost,
or ::1): any other host is refused at save time and again at
call time, redirects are refused, and the proxy environment
is ignored, so the field cannot become a network back door.
No key is required; if your local server wants one, store it
in the vault as `local_model_api_key` and enable the
"Local model on this machine (optional key)" connector with
read scope, and it is sent only to 127.0.0.1/localhost on
this machine (::1 is keyless-only). While the opt-in is off,
MotherShip contacts nothing, not even loopback; choosing
Local model before setup blocks Savant with a labelled dummy
instead of silently sending work there. Scope limit, stated
plainly: the local brain drives app chat only today, CLI
live runs still refuse it; a dead local server is a plain
"could not reach the local model server" message, and model
quality/speed are whatever your machine serves.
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

## Organism: feedback, skills, kill switch, claims

State lives in the organism home (`~/.neugi-mothership` by
default, `--organism-home` or `NEUGI_MOTHERSHIP_HOME` to move
it): `memory.db`, `claims.db`, the skill store, the evolution
log under `evolution/`, and `organism-kill-switch.json`.

One real evolution cycle from your feedback: pin the source
file (your explicit human act), then learn a claim quoted
verbatim from it through the held-out gate (checkpoint first,
measure before/after, automatic rollback on regression).
Repeating feedback that is already learned is refused, not
counted as a new cycle.

```sh
neugi-mothership memory pin-source --source-file notes.md --by <your-name>
neugi-mothership evolve feedback --claim "report_channel = telegram" \
  --kind preference --session ses1 --source-file notes.md \
  --quote "report channel is telegram for weekly reports"
neugi-mothership evolve log        # hash-chained cycle record
neugi-mothership evolve heartbeat  # health, incl. kill switch
```

Skill promotion from the terminal: register measured evidence
(the evidence file's sha256 is pinned in the sealed registry,
bound to the skill and its exact content; authority is
labelled host-asserted, meaning you at this terminal assert
the measured outcome), then record the outcome. Three
successes in distinct sessions promote a quarantined skill;
evidence is single-use.

```sh
neugi-mothership skill register-evidence <skill> --session ses1 \
  --evidence run-1 --evidence-file run1.log --by <your-name> --success
neugi-mothership skill record <skill> --session ses1 \
  --evidence run-1 --success
```

Skill evolution from a failure (pattern absorbed from
Sentient EvoSkill, Apache-2.0; no external toolchain, the
proposer is a deterministic local rule table, with an optional
model proposer that sees only the redacted analysis, never the
raw trajectory or held-out checks, and whose sanitized steps
enter quarantine like every candidate): a recorded
failed trajectory is redacted (secrets/PII out,
instruction-like lines dropped, trajectory treated as data)
and analysed, candidate variants enter quarantine,
held-out checks you supply (never shown to the proposer)
validate them in three folds, a Pareto frontier over
held-out score vs body size picks the winner, and promotion
happens only through the normal proof gate (single-use
registered evidence + recorded outcomes in distinct
sessions). Losers stay quarantined; nothing is auto-active.

```sh
neugi-mothership skill evolve-from-failure --name api-retry \
  --session ses1 --trajectory-file failed-run.log \
  --heldout-file heldout.json
# heldout.json: [{"must_contain": ["timeout"]},
#                {"must_not_contain": ["secret"]}, ...] (>=3)
```

The organism kill switch stops the evolution tick, proactive
ticks and gated evolution cycles for this home. It is separate
from the computer-use kill switch and does not stop ordinary
chat or fix runs. Engage and re-arm are named human acts; a
corrupt switch file reads as engaged (fail-closed).

```sh
neugi-mothership evolve kill --by <your-name> --reason "stop organism"
neugi-mothership evolve rearm --by <your-name>
```

The proactive daemon is born OFF. First-run setup asks once,
with an explicit Turn on / Keep it off choice (the difference
from a traditional prompt-only harness), and the same
`proactive_daemon` setting stays in Settings, Background
helper, to change any time. Opt in either way and the app
server then
ticks locally (delta-only, anti-spam budgets, sends nothing
anywhere by itself). The kill switch above stops ticks even
while opted in.

Claims are display-only today: `claims list`, `claims
contested` and `claims as-of` read `<organism-home>/claims.db`
(temporal claim graph: active/contested, bi-temporal as-of).
No CLI command adds claims yet: a host/library populates this
store, and contested claims are shown, never hidden. The MCP
evidence server serves the same file read-only: `--claims
<path>` on `mcp serve-evidence` / `mcp serve-evidence-http`
overrides the default `<organism-home>/claims.db`.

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
  app, watch activity and progress in the drawer, and read the
  handoff card when it lands. There is no per-Drone kill switch:
  stopping is per Wingman lane plus a global fleet stop. Queued
  work cancels and a running result is discarded on completion,
  but an in-flight provider call may still finish and bill on
  your key; stopping cannot un-spend a call already sent.
- **Wingmen** are persistent lanes you create in the app's Fleet
  panel when you want a standing team: each lane has its own
  memory scope (`memory_scope`) and pins one of two brains, the
  captain's main brain or the one shared BYOK brain. It is not
  a private model or vault key per lane: every BYOK-pinned lane
  shares the same BYOK configuration and key, and a BYOK-pinned
  lane never silently falls back to the main key. MotherShip
  orchestrates; you keep one conversation. Full definitions:
  "Modes: one glossary" above.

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

Browser control is experimental and born OFF. Enable
**Experimental: browser control** in Settings first, then open
the browser drawer from the rail and start the browser: with no
`NEUGI_BROWSER_CDP_URL` configured, MotherShip launches a local
Chromium headless over loopback CDP itself (attach to your own
loopback CDP endpoint is the alternative). Load the page you
want to discuss (navigate, or take over and drive it by hand,
then resume), then tap **Ask about this page**. The page title,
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
- Browser agent tools (M1) exist on the local API and chat
  does call them: in direct chat with experimental browser
  control ON (not discuss/plan mode, not a background lane)
  the model may emit one structured browser-tool call per
  round, validated against the tool schema and run through
  the same approval gate (snapshot with stable element refs,
  find, click/fill/press by ref, wait; external actions
  approval-gated, everything paused during human takeover).
  With the toggle OFF the catalogue is not offered and a tool
  block executes nothing. Ask about this page itself stays
  read-only context.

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
   (with arguments) or the URL, save. Nothing connects yet,
   and the server starts switched off. For an HTTP server
   that needs a bearer token, also enter the NAME of the
   environment variable holding the token (never the token
   itself); only that name is stored, the value is read
   from the environment when connecting, and an unset
   variable means MotherShip refuses before sending
   anything.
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
From a terminal the same card lane is
`neugi-mothership mcp call --server <id> --tool <name>
--args '<json>'` (mints only, nothing runs) plus
`--approve` to run exactly that card once; `--json` for
machine-readable output. Custom servers must already be
tested, scoped and enabled in Settings; only the built-in
read-only evidence server is tested + pinned by a first
CLI call.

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

## Chat channels: Telegram, Slack, WhatsApp (born OFF)

All three chat channels are wired and start OFF. Telegram
long-polls with your own bot token (vault, telegram
connector, send scope, or `MOTHERSHIP_TELEGRAM_BOT_TOKEN`)
and a numeric chat id in the Telegram chat allowlist.
Slack and WhatsApp accept signed webhooks (Slack Events
API signing secret, WhatsApp Cloud API app secret plus
verify token) only with their allowlist and secrets stored
and your own public HTTPS tunnel or reverse proxy
forwarding only the webhook path to this machine; the app
binds loopback only and opens no public port. Empty
allowlist means nobody can talk to a channel. Replies are
text only, anyone not allowlisted is refused with no
reply, and risky actions still need an approval card in
the app. Full setup and honest bounds:
[docs/CHANNELS.md](CHANNELS.md).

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
answers by default everywhere: chat, discuss, fix, Frigate,
BYOK, Telegram/Slack/WhatsApp replies, MCP, connector calls,
update checks, downloads, research, and the sandboxed-code
egress check. That refusal is the safe default, not a bug.

Consent is explicit and per host, never a global toggle.
Name the exact provider hostnames you consent to, either
persistently in Settings ("Fake-IP hosts (TUN proxy
consent)", or `neugi-mothership settings set fake_ip_hosts
api.subq.ai`) or for one CLI run with repeatable
`--allow-fake-ip-host HOST` flags on `fix`, `assist`,
`models` and `research`. Only a named hostname, over https,
may then resolve into 198.18.0.0/15; every other host stays
refused, a literal 198.18.x.x address stays refused, and
loopback, cloud metadata (169.254.169.254) or any other
private answer mixed into the same resolution still poisons
it, consented host or not. Wildcards and IP addresses cannot
be consented. Research also keeps its older per-run
`research --allow-fake-ip` flag as explicit consent for that
one keyless run; prefer the per-host shape.

Risk you accept per consented host: the TUN operator sees
the connection metadata, and if there is no real TUN, a
hostile DNS answer in 198.18.0.0/15 would be connected to
as-is. TLS certificate verification for the named hostname
must still pass, so a credential can only reach a server
that proves it is that host; DNS rebinding to a private or
metadata address remains refused. Opt in only on a network
you trust, and only for hosts you actually use.

Browser pinned page-egress mode is the one labelled
exception: choosing pinned mode is itself the opt-in consent
for fake-IP answers inside the browser proxy, because
browsing hosts are arbitrary and cannot be listed in
advance. TLS stays end-to-end and private/metadata answers
still refuse the lookup there.

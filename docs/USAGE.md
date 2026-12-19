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

Other providers plug in per lane through Settings (BYOK): each
Wingman lane can carry its own model and its own vault key.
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

## Voice (experimental)

Voice is off by default. Enable it in Settings under
Experimental. The voice system is the SWARAI Duplex Nano
System. Today it is tap-to-talk half-duplex: tap the mic to
start, local streaming voice-activity detection ends the turn
when you stop speaking (tap again to stop sooner), then
SWARAI ASR Nano transcribes through the redaction gate into
the composer for you to send, and replies are spoken by
SWARAI Nano TTS in the synthetic voice you pick in Settings,
with a browser fallback otherwise. It is not always-listening
full duplex. SWARAI ASR Nano is
NeuGI packaging of Whisper tiny weights by OpenAI (MIT),
ggml conversion via whisper.cpp (MIT); NeuGI did not train
the ASR weights. Models are not in the repo and never
download silently; the explicit download command and its
licence notes are in the README. From the installed
MotherShip folder, `python -m mothership_app.voice_keyless
status` reports exactly what is present in the voice pack
(model, checksum, `whisper-cli`) and the next step; it makes
no network call. Indonesian recognition accuracy is limited;
check the transcript before sending anything that acts.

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

Uninstall does not yet remove the desktop shortcut; delete the
menu entry or `~/Applications/NeuGI MotherShip.app` by hand.
See [INSTALL.md](INSTALL.md) for install details and
[DESKTOP.md](DESKTOP.md) for the shortcut, auto-open, and the
unsigned Tauri shell.

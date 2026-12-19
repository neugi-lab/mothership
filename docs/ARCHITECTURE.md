# Architecture

MotherShip is one captain with a fleet behind it. You talk to a
single face; orchestration, memory, and approvals happen behind it.
MotherShip was created by NeuGI (neugi.com), founded by Rangga
Prayoga Hermawan. The brain it runs on (SubQ Savant by default,
or a BYOK model) is third-party; NeuGI did not train that brain.

## The two brains

- **Savant** (SubQ) is the mind: discussion, planning, and
  whole-codebase reasoning in a single long-context request.
  Image input joins the same conversation.
- **Snap** is the reflex layer: fast local routing, secret
  redaction, and approval decisions. Snap never speaks; it decides
  what needs the big brain and what never leaves the machine.

Other providers plug in per lane through settings (BYOK), with keys
held in a local vault. Savant is the default.

## Crew

- **Drones** — one-shot background tasks. Dispatch is idempotent,
  progress and activity are visible, every drone has a kill switch,
  and results return as cards.
- **Wingmen** — persistent lanes created by the user, each with its
  own memory, model, and vault key. MotherShip holds the shared
  memory and orchestrates the lanes.

## Evidence-gated memory

Long-term memory accepts only evidence that verifies verbatim
against its source. Claims that cannot be checked against the
workspace are rejected at the gate. Recall carries provenance, so
every remembered fact can be traced back to the file it came from.

## Approval gate

Reads and analysis run freely. Writes, shell commands, browser
actions with side effects, and anything irreversible require a
one-tap approval bound by hash to the exact change. What you
approve is byte-for-byte what runs.

## Local-first

Workspace, memory, settings, and keys live on your machine. The app
serves on loopback with a per-run token. Secret-shaped content is
redacted before any model request, and raw screenshots are only
sent with explicit approval.

## Interface

A pro-grade workspace outside, a companion inside: chat with
streaming and one-tap options, floating drawer for activity,
approvals, browser, and background progress, compact on mobile.
Voice (experimental, off by default) is the SWARAI Duplex Nano
System: local SWARAI Nano TTS plus SWARAI ASR Nano listening,
tap-to-talk half-duplex today with a browser fallback. SWARAI
ASR Nano is NeuGI packaging of Whisper tiny weights by OpenAI
(MIT), ggml conversion via whisper.cpp (MIT); NeuGI did not
train the ASR weights. Models are not in the repo and never
download silently.

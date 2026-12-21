# MotherShip innovations

Status: label PARTIAL. Experimental features are born OFF.
Nothing here adds a second approval system, a second memory
store, a second settings store, or a second browser; each
feature strengthens the existing owner, with one owner per
component and no parallel writers. The physical Windows
reaudit of that batch is closed (measured stress run, see
docs/MEASURED.md). Residual, unproven on hardware: mic and
speaker ear gate, real Mac install and Gatekeeper,
SmartScreen and code signing; DPAPI and Job Object proof
status is stated separately in docs/THREAT-MODEL.md.

Shipped in v0.10.0: MCP one door,
companion chips, Ask about this page, voice state pill with
AEC-first barge-in, Proof review with a pending-count badge.
Shipped earlier: review surface, browser takeover human
input, memory provenance (experimental, OFF), plan annotation
(experimental, OFF).

## MCP, one door

One MCP card in Settings owns every Model Context Protocol
server: the built-in evidence server (read-only) plus custom
servers over stdio or HTTP. Test connects and runs
`tools/list` only, then lists the tool names found.
Execution is wired behind the hash-bound approval gate:
chat proposes one call against the enabled, scoped,
descriptor-pinned catalogue, the approval card binds tool
name, argument hash, and descriptor hash, and approving
runs that exact `tools/call` once with the receipt in
Proof. Toggle keeps the configuration without connecting;
remove forgets the entry; the built-in server can be
toggled, not removed.

Why this shape: stdio fits local single-user tools, Streamable
HTTP fits hosted servers, and a tool surface the model picks
from at runtime should stay small, read-only where possible,
and screened, because tool descriptions are untrusted text
that can carry prompt injection. Splitting listing from
calling keeps the dangerous step behind approval, always.
Sources: https://x402.apistead.qd.je/guides/mcp-server-best-practices
and https://blog.wikantik.com/agenticdev/entry/building-custom-mcp-servers-auth-caching-and-safe-mutations

Limit: a stdio command runs with your permissions on connect.
The card warns, it cannot sandbox a program you chose to run.

## Companion chips

Starter chips on an empty chat, follow-up chips under a
reply, one tap puts the chip text in the composer to edit
and send; chips never auto-send.
Chips are suggestions rendered by the existing chat surface,
not a second composer and not an auto-send path; typed text
always wins, and anything that writes still hits the approval
card. The pattern matches current browser-assistant practice:
ready-made prompts grouped by intent, short follow-up chips
that can be ignored at zero cost.
Source: https://browserpilot.com/en/docs/using-the-assistant

## Ask about this page

One button in the existing browser drawer puts the page
title, URL, and screenshot status into the composer as
structured context. Page text and pixels are deliberately
not pasted into chat: raw pixels bypass the text redactor,
and a screenshot can carry secrets. Read only: no click, no
form submit, no use of the user's logins. It reuses the one
drawer and the one CDP session; browser takeover human
input (below) already proved the exclusive input-owner rule
this relies on.

## Voice state pill, barge-in AEC-first

While voice is on, one pill shows Listening, Thinking, or
Speaking, driven by the existing voice state machine, so the
user can always tell whether the mic is open. Barge-in:
`getUserMedia` requests echoCancellation, noiseSuppression,
and autoGainControl first, applied settings are reported
honestly, plain audio is the fallback only on
overconstraint. A monotonic turn_id tags VAD chunks and the
barge-in, stale frames drop whole, and a heard_chars marker
records how much of the reply was actually heard, so history
never claims the user heard words that were cut off. Voice
stays tap-to-talk half-duplex, experimental, off by default;
the ear gate on physical mic and speaker is still unproven.
Why AEC first: without it the mic hears the reply, VAD fires
on the agent's own voice, and the agent interrupts itself;
cancellation needs the playback reference before detection
can be trusted. Sources:
https://mituakter.com/dispatches/handling-barge-in-interruptions-full-duplex-voice-agents
and https://www.superteams.ai/courses/building-voice-ai-agents-in-production/14-building-the-full-duplex-pipeline/

## Proof review, pending badge

Proof is the one review door (next section). The rail now
carries a badge with the pending-approval count, read from
the same review aggregate, so waiting work is visible from
any view and clears as decisions land. One counter, one
source; no second notification system.

## Review surface (one door in Proof)

`GET /api/review` aggregates existing data only: pending
approval cards, approval history, and discuss background
tasks/handoffs. Each item carries an intent group (approval
scope prefix, or discuss topic), commands when the card scope
is workspace/terminal, test evidence when present (agent
result or task result/error), and a SHA-256 snapshot hash of
the item payload. The Proof view renders a compact review
strip above the existing proof iframe; approve and send-back
reuse the existing single-use `POST /api/decisions/resolve`
endpoint. Workspace diff is reported as unavailable: no
existing diff helper exists, and `git diff` stays behind the
approval-gated terminal instead of running during a read.

## Memory provenance (experimental, default OFF)

Setting: `experimental_memory_provenance`. When on, new
memories record provenance at write time on the existing
MemoryFTS table (migration-safe nullable columns: `version`,
`valid_from`, `valid_until`, `relation`, `related_id`).
Superseding records `relation="supersedes"`, the related id,
the next version, and ends the old row's validity. Recall
returns the provenance fields (null for rows written while
off). `GET /api/memory/explain?id=...` or
`POST /api/memory/explain {"id": ...}` returns source,
version, validity, relation and the chain. Rows written
while off honestly report `provenance_recorded: false`.
Turning the setting off stops recording; old provenance stays
readable. The Memory & persona card shows a provenance line
and a why button only when the saved memory carries fields.

Warning: experimental. Provenance is a local bookkeeping aid,
not proof that a remembered fact is true.

Revocation is not experimental and has one owner across both
memory stores in the app home: chat memory
(`chat-memory.sqlite3`) and organism memory (`memory.db`).
`memory revoke <id> --by <name>`,
`memory revoke-source <source> --by <name>`,
`POST /api/memory/revoke {"id": ..., "by": ...}`, and
`POST /api/memory/revoke-source {"source": ..., "by": ...}`
all require a named actor and a human stamp. The revocation
propagates through each store's derived/support rules, purges
chat FTS rows, and revoked records leave recall/search.

## Plan annotation (experimental, default OFF)

Setting: `experimental_plan_annotation`. When on, an approval
card created with `plan` (text or list of lines, 1..50 lines)
freezes the lines and their SHA-256 hash on the existing
decision record. `POST /api/decisions/annotate` with
`{"id": ..., "annotations": [{"line": 1, "comment": "..."}]}`
stores per-line comments, returns structured feedback, a new
plan version and version hash, and an annotation hash; the
card stays pending and single-use. Approving an annotated
card records `approved_annotation_hash` and
`approved_plan_version_hash` on the card. When the setting is
off, plans are not stored and annotation is refused. The UI
shows a comment box per plan line only on cards that carry a
frozen plan (decision card and review strip).

Warning: experimental. Annotations are feedback on the frozen
plan; they do not edit or execute the plan.

## Next shortlist (filtered: no duplicates, one owner each)

Ordered by user value over risk. Each item names its single
owner component and a measured gate; failing the gate means
it does not ship, not that the gate moves.

Shipped since this shortlist was written: MCP tool-call
receipts in Proof (approved call, receipt hash, and result
preview land beside the approval; rejected calls run nothing
and leave no receipt). It is no longer a next item.

1. **Page-context diff for Ask about this page.** Owner:
   browser drawer. Re-asking about a page that changed shows
   what changed since the last attach (added, removed,
   edited lines) instead of re-attaching the whole page.
   Value: follow-up questions on live docs and dashboards
   cost a fraction of the tokens. Risk: medium, diff noise.
   Gate: on 10 recorded page pairs, changed-line recall at
   least 95 percent, false changed lines under 5 percent,
   and attached bytes drop at least 60 percent on a
   one-paragraph change.
2. **Chips that learn from approvals.** Owner: chat surface.
   Starter and follow-up chips rank by what this user
   actually approved or sent before, stored locally, never
   sent anywhere. Value: first minute gets personal without
   a profile system. Risk: medium, stale or creepy
   suggestions. Gate: after 30 recorded sessions, at least 1
   of the top 3 chips matches the user's actual first action
   in 50 percent of sessions, and a reset control clears all
   ranking data in one tap, verified empty.
3. **Voice turn receipts.** Owner: voice state machine. Each
   voice turn records endpoint latency, barge-in cut-off
   latency, applied AEC settings, and heard_chars, shown in
   Proof next to the transcript. Value: ear-gate evidence
   becomes numbers instead of impressions. Risk: low,
   bookkeeping only. Gate: 50 scripted turns on 2 machines
   report p50 and p95 for both latencies with zero missing
   receipts, and no audio is stored, only timings and counts.
4. **Workspace diff in Proof, read-only.** Owner: review
   aggregate. Closes the known null: a bounded, redacted
   diff summary per approval item, computed without the
   approval-gated terminal. Value: reviewers stop approving
   blind. Risk: highest here, a new read path over the tree.
   Gate: diff output passes the full redaction corpus with
   zero leaks, caps at 200 lines per item with truncation
   stated, and a race test (tree changes mid-read) yields a
   stated stale marker, never a mixed diff.

## Rejected, and why

- **Second approval inbox or notification center.** Duplicates
  Proof and the pending badge; two places to decide is how
  decisions get lost.
- **Always-listening wake word.** Duplicates the voice state
  machine, adds a permanent mic before the ear gate is even
  proven, and breaks the tap-to-talk promise users opted into.
- **Auto-running MCP tools from the card (a Run button).**
  Turns `tools/list` testing into unapproved `tools/call`;
  the approval gate is the product, not friction to remove.
- **Separate browser sidebar app.** Duplicates the drawer,
  its CDP session, and the takeover input-owner rule; Ask
  about this page already lives where the page is.
- **Plugin marketplace with ratings and installs.** A second
  distribution and trust system on top of the MCP card, with
  supply-chain risk the current team cannot audit; custom
  servers the user adds deliberately cover the real need.
- **Model-generated chip auto-send or pre-filled composer
  text.** Suggestions that act without a tap duplicate the
  approval problem in miniature and erode trust in chips.

## Integration note

The `experimental_*` setting specs live in the one settings
schema in `mothership_gateway/settings.py`, beside the other
experimental specs, so the CLI settings surface and the app
surface list the same toggles with the same wiring text.
docs/EXPERIMENTAL-FEATURES.md is generated from that registry.

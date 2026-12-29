# Changelog

## v0.11.1-beta slice222 (experimental canon, PARTIAL)

- Phone fence slice222 adopted as experimental canon after
  Beto QC final PASS on the byte scope (package sha256
  d2e2fabb34ddde1caf9643e9cdee6b898a8e0e9896a2371827515dd4213750ee).
  CapabilityLease mint is not exported; takeover is the only
  caller; rewrap via string, fork, env, or self-exec is
  rejected.
- PARTIAL, not stable: residual 7e trusted in-process domain,
  keyboard IME and physical-phone WebCrypto UNVERIFIED
  (Tinydroid/Hoody Android evidence only). Fence default OFF,
  public relay PARKED. One-line installer now pins v0.11.1-beta, stays idempotent,
  user data never touched.

## v0.10.24 (audit hardening, PARTIAL candidate)

- Reaudit v0.10.23 findings classified and fixed with
  regression tests: approval queue has one sealed owner
  across TUI/GUI, MCP secret shapes and registry mode,
  claim-graph writer lock, channel singleton lock, junction
  pruning in LSP/repo-map/sandbox, confined editor fd I/O,
  stat-only safe git diff, process-group kill, rollback
  allowlist, dev-server port single owner, module registry
  deep validation, static-file race 404, origin/host port
  binding, spent-nonce pruning, rollback branch honesty,
  revoked-citation birth gate, skill snapshot load, and
  kill-switch generation lock.
- Kilo live brain is explicit opt-in; Savant stays default.
- One right drawer (Activity/Approval/Checkpoint/Browser),
  360-520px resizable, footer anchored, animated logo in
  the header only.
- PARTIAL: physical Windows junction/suite, macOS signing,
  and microphone gates remain unverified on real hardware.

## v0.10.23 (icon simplification, PARTIAL)

- Main UI speaks one icon language: header, right-panel tabs,
  checklist, browser keys, editor toolbar/debug, workspace
  chrome, feed cards, memory/inspector filters are icon +
  tooltip + aria-label + sr-only, one stroke, 36px desktop /
  42-44px mobile. Visible button text remains only where it
  carries consequence or identity: onboarding, approval and
  destructive actions, commit/push, mode and theme choices.
- Visible-text buttons: app 50 to 42 (31 after icon
  simplification, then labelled rail tabs/tiles and the
  next-step call to action added back on purpose), editor
  28 to 5, workspace 26 to 15, feed 16 to 6, memory 5 to
  0, inspector 2 to 1, index 8 to 0.
- Indonesian frame dictionary gains the new filter and role
  labels; i18n coverage pins updated honestly.
- Inner pages speak human now: editor modes are Code /
  Preview / Team everywhere (workspace included), notes are
  one sentence with technical detail behind closed
  disclosures, workspace/memory/inspector faces say Saved
  example, Checked claims, Who did what, and Evidence and
  approvals instead of recorded claims, blackboard, planner
  tiers, and seed/decay jargon. Rail labels stay visible on
  touch screens, composer modes read Chat + build (asks
  first) / Plan only / Chat only, and Getting started stays
  gone once finished or hidden. Indonesian frame dictionary
  covers the new faces (696/739 raw, rest proper names,
  samples, keyboard notation, and themes).
- CLI/TUI rebuilt for comfort: calm transcript, boxed prompt,
  slash commands with completion, history, multiline, paste,
  shift+tab mode cycling, inline y/n approval, resize-aware
  alternate screen; pipe mode stays plain with no redraw stack.
  Kitchen jargon (scope, seq, fleet, raw approval ids) leaves
  the face. Main --help is grouped, not a 35-command wall.
- Opaque provider reasoning (long alphanumeric/base64-like
  blocks) no longer appears verbatim in Thoughts; only the
  thinking duration is shown. Readable prose reasoning still
  surfaces.
- TUI and GUI now share one layout language: chat takes two
  thirds, a multifunction rail takes one third, full height.
  GUI rail tabs are Activity, Approval, Checkpoint, Browser,
  with real session/memory/helper/approval summary tiles and
  one next-step action; approval cards have exactly one home,
  the rail Approval tab (floating panels retired). The TUI
  rail (terminals 100+ columns) carries model/effort, queue,
  recent activity, and organism/memory/checkpoint facts only
  when they exist on disk; narrower terminals stay one
  column, pipes/files/NO_COLOR stay plain with no ANSI.
- Header and phone: version is plain text, update check
  lives in About and the command palette; phones get a
  readable logo and a project icon popover instead of a
  squeezed switcher. The getting-started checklist is
  collapsible icon chips in both languages. Palette actions
  (approvals, checkpoints, browser, project, update) open
  the same rail surfaces as clicking.
- Front door and runtime cards speak human: index opens with
  one sentence and one Open the app action, visible jargon
  index 10 to 0, app 29 to 1, feed 3 to 0, runtime cards
  24 to 0; technical names live behind closed details and
  the saved-example label stays honest. The wizard asks
  Keep watch between chats? and the card reads Background
  helper; opt-in is still born OFF with no pre-checked
  consent and the kill switch stays findable.
- TUI and GUI share state: the TUI queue, mode, model and
  effort persist in the same home, build items mint the
  same approval cards the GUI shows and y/n decides them
  through the same resolve path (409 already-decided is
  reported, never executed twice), and /run consumes the
  oldest discuss item through the same chat transport and
  shared session, labelled honestly when no model ran.
  Project checkpoint, evolution checkpoint and session
  resume are named separately; /browser reports the real
  provider status.
- Module gate accepts the real Kantor Lokal manifest:
  approvals.request is allowed in agent_write (the agent
  asks, a human decides) while decide/approve/reject stay
  banned. Installed module panels embed in the workspace
  with frame-src widened only to the exact loopback origin
  of an installed, consented module. Preview and install
  probe health and capabilities; capabilities that exceed
  the consented manifest refuse install with 409. The
  Custom apps card carries the install-consent flow in
  human language, never auto-install.
- Honest residuals, label stays PARTIAL: discuss items run
  only on explicit /run, the GUI composer does not yet show
  the TUI queue file, module token custody/MCP spawn and
  in-embed login are not wired, checkpoint rollback and
  stored-session resume stay in their own commands.
  Browser E2E smoke runs in CI with Playwright required; it
  was not run on the integration machine (no Playwright
  there), only its selectors were updated to the rail tabs.

## v0.10.22 (module gate + organism learning ledger, PARTIAL)

- Custom-app module gate: schema_version 2 manifest validation
  (loopback-only panel/API, secret-shaped values refused, agent
  write can never include approve/backup/restore/settings),
  named-human consent pinned to the exact permission hash,
  registry, loopback health probe without redirects.
- Organism learning from app outcomes: success/failure/human
  correction ledger per module; lessons stay quarantined
  candidates until a named human promotes them after at least
  3 measured successes; revocation removes them everywhere.
- Custom apps card in the workspace UI (installed apps, outcome
  counts, panel link, lesson candidates/active lessons).
- Kantor Lokal v0.3.0 companion app: partial payments, aging
  buckets, agent-safe audit summary, 18 MCP tools.
- Sidebar auto-collapses to the icon rail by default; hover or
  keyboard focus expands it transiently, leaving collapses it
  smooth after a short grace, and the toggle/[ pins it open.
  Only the pin persists, never a transient hover.
- UX shipping-grade shell: the one command palette gains
  fuzzy matching, recent actions, shortcut hints, and global
  search across chat, settings, and memory; organism status
  dot in the header opens one right-panel tab container
  (Activity, Approval, Checkpoint, Browser) with drag-resize
  layout remembered per project; onboarding checklist with
  real progress and skip; empty states with one real action;
  skeleton loading and 5-second undo toasts for reversible
  appearance/layout changes; density, text-size, and contrast
  settings; keyboard map (?), Alt+1-5 views, consistent focus
  ring and skip link; badges only for actionable approvals;
  one motion-token set with total reduced-motion fallback.
- Chat toolbar, icon-first: live state is a lamp dot only
  (words in tooltip/aria), the active session is a sticky
  tab, sessions open as a popup from an icon row (list, new,
  search), workspace expand/history are icons. Wider chat
  card, less chrome, no text buttons in the main UI.
- Audit v0.10.21 fixes: organism kill switch now has an API
  and icon surface in the app (named human, this app's home;
  CLI gains --home alias); daemon toggle owns its thread,
  OFF status/label are honest, manual tick refuses while
  opted out; memory revoke purges organism FTS and partial
  store failure is reported partial (CLI exit 3), chat
  memories appear in CLI list; service worker core precache
  must land or the old cache keeps serving, 404/5xx and
  hung-server fallback to cache, fonts and root aliases in
  the shell, per-version update banner on every surface with
  periodic update checks; per-operation API timeouts with
  GET-only retry and a 20s connect budget; approval list and
  badge render isolated from other panels, cap hint shown,
  card buttons disable together, 409 reads as already
  decided; tab_open never guesses a tab_id, fs list caps
  before sorting and probes Windows drives by bitmask;
  computer-use kill latch persists across restart (corrupt
  state fails closed); approval persist failure rolls the
  card back to pending and the always-grant lands only
  after the card is spent on disk.

## v0.10.21 (first-run organism opt-in, PARTIAL)

- First-run setup now asks once, explicitly, whether to wake
  the organism: Turn on background helper or Keep it off.
  Default stays OFF (born OFF, no pre-ticked consent); the
  copy states what runs locally between prompts (heartbeat,
  schedules, goal signals, digest, anti-spam limits), that
  nothing is sent anywhere by itself, and that approval
  gates still decide risky actions. Preview mode never
  claims a saved choice. The same setting remains in
  Settings, Background helper, to change any time.
- Bahasa Indonesia rail no longer flickers App/Aplikasi:
  the frame translator in theme.js now recognises its own
  applied translation as stable instead of restoring the
  English original on every observer flush. Same fix covers
  every static surface label only that walker owns.
- Checkpoint panel: right-side slide-in from the header
  icon beside Browser, restore asks for confirmation first.
- Label remains PARTIAL. Physical mic/ear, Mac/Gatekeeper,
  SmartScreen/signing, AppContainer/sandbox-exec, live
  TUN/provider-key, and same-UID residuals are not claimed.

## v0.10.20 (RustXNG experimental loopback, PARTIAL)

- Private local search setting (default OFF) now also accepts a
  user-run RustXNG instance on loopback, verified drop-in via
  MotherShip's own probe (66 results, 22 Dec 2026). RustXNG is
  AGPL-3.0-or-later and stays a separate process: never bundled,
  linked, or downloaded. Standard profile only; full profile
  engines forbid automated access. probe_rustxng_local added.
  Measured v1.2.0: RSS idle 13.9 MB vs about 134 MB SearXNG,
  median latency 1.03 s vs 0.84 s, 8-query sample.
- Label remains PARTIAL. Physical mic/ear, Mac/Gatekeeper,
  SmartScreen/signing, AppContainer/sandbox-exec, live
  TUN/provider-key, and same-UID residuals are not claimed.

## v0.10.19 (macOS CI best-known config, PARTIAL)

- Both workflows restored exactly to the last known-green
  macOS CI configuration (v0.10.14/v0.10.15, commit
  a87be99): `macos-latest` in test and desktop matrices,
  tag trigger on the test workflow, `cancel-in-progress:
  true`, and no job-level timeout or Cargo cache additions
  from v0.10.17/v0.10.18. The macos-15 pin also cancelled
  at 15 minutes, so the proven configuration wins.
- Label remains PARTIAL. Physical mic/ear, Mac/Gatekeeper,
  SmartScreen/signing, AppContainer/sandbox-exec, live
  TUN/provider-key, and same-UID residuals are not claimed.

## v0.10.18 (macOS CI runner fix, PARTIAL)

- Root cause of the 15-minute macOS cancellations was not
  job timeout: hosted `macos-latest` (macOS 26 arm64) jobs
  are cancelled queued with no runner acquired under current
  GitHub capacity constraints, which `timeout-minutes`
  cannot fix. Both workflows now pin `macos-15`.
- The test workflow no longer also triggers on release
  tags: a tag points at the main head already tested (same
  SHA/tree/SBOM), and the duplicate run only queued a second
  macOS job against scarce capacity. Desktop still builds
  on the tag; `workflow_dispatch` added for manual re-runs.
- Label remains PARTIAL. Physical mic/ear, Mac/Gatekeeper,
  SmartScreen/signing, AppContainer/sandbox-exec, live
  TUN/provider-key, and same-UID residuals are not claimed.

## v0.10.17 (CI fix-all, PARTIAL)

- Windows memory-revoke test closes its verification SQLite
  connection explicitly, so TemporaryDirectory cleanup no
  longer hits WinError 32 from a context-manager connection
  that committed but stayed open.
- Browser E2E uses the current Workspace (`files`) rail
  selector for the embedded IDE and waits for
  DOMContentLoaded instead of network idle, which live
  polling can legitimately prevent.
- CI jobs get explicit 30-60 minute budgets, tag/main runs
  no longer cancel each other, and desktop builds cache
  Cargo registry/git/target between runs.
- Label remains PARTIAL. Physical mic/ear, Mac/Gatekeeper,
  SmartScreen/signing, AppContainer/sandbox-exec, live
  TUN/provider-key, and same-UID residuals are not claimed.

## v0.10.16 (fix-all v10 + auditor UI overhaul, PARTIAL)

- Approval reconciliation: `/api/state` carries
  `pending_count` and newest-first pending cards;
  `decision.created` events carry the structured card id;
  the UI reconciles the approval list and badge from
  `/api/state` on every poll, so a missed event cannot leave
  a live card invisible.
- Browser `tab_open` always returns the created `tab_id`;
  when the first navigation fails after the tab was created,
  the error payload carries that tab id instead of losing it.
- Memory revocation has one owner across chat memory
  (`chat-memory.sqlite3`) and organism memory (`memory.db`).
  CLI `memory revoke` / `revoke-source` and API
  `POST /api/memory/revoke` / `revoke-source` require a named
  actor, use a human stamp, purge chat FTS, and exclude
  revoked records from recall/search.

- Applied the auditor UI overhaul patch on v0.10.15: one Workspace rail and Files/Editor/Terminal tabs, floating Proof panel and sidebar, Settings search/groups, project folder picker with read-only `/api/fs/list`, recent projects, EN/ID strings, and the artifact PatternError import fix.
- Desktop footer fixed at 1440x900: the chat card now reserves the full chrome stack (header, main padding, footer) and the footer clears the floating sidebar, so it renders whole inside the viewport with no page scroll or overlap; mobile layout unchanged.
- Static accessibility gate (`tests/test_a11y_static.py`, no new dependency): landmarks, skip link, accessible names, focus-visible outline, duplicate-id/aria-reference checks, and measured WCAG contrast for all five theme token sets. Live screen-reader/axe proof remains a residual.
- Label remains PARTIAL. Physical mic/ear, Mac/Gatekeeper, SmartScreen/signing, AppContainer/sandbox-exec, live TUN/provider-key, and same-UID residuals are not claimed.

## v0.10.15 (totalitas residual fix-all, PARTIAL)

- Lane D residual: discuss turns, background/fleet handoffs
  and voice-originated turns now land in the persistent
  chat session (source-tagged, one owner), restore after
  reload, and never double-append on replay; a saved
  handoff no longer renders twice after reload.
- Checkpoints are automatic before an editor save and
  after a chat turn when the tree moved (tree dedupe,
  throttle, prune cap), and ignored plus secret-shaped
  files (.env, keys, credential files) never enter a
  snapshot or get overwritten/deleted by restore-all.
- Service worker proven in real Chromium
  (tools/sw_browser_probe.py): register/activate, shell
  cache, API never cached, updated shell replaces the old
  cache, offline navigation serves the new shell.

- Windows reaudit v0.10.14 follow-ups fixed at the root: MCP
  probe timeout 5 s -> 10 s with the real server status in the
  unknown-tool message (no more masked 'unknown tool echo'),
  and python/python3/python.exe/python3.exe aliases resolve to
  the running interpreter after validation, so the Microsoft
  Store stub can no longer eat executor runs.
- Test hygiene: symlink privilege (WinError 1314) skips
  cleanly, sqlite handles close across five owners
  (WinError 32), MCP fixture abort root-caused
  (drain/threading/port-0/READY), Chromium navigation commit
  gets a fresh budget instead of the starved remainder.
- i18n: 100% of eligible static strings (444/461, 17 proper
  nouns/examples pinned), literal toasts 83 -> 0, iframe
  chrome and server-render key parity, Indonesian switch
  without reload proven in Chromium.
- Browser DNS pin via local CONNECT proxy (pinned mode,
  opt-in, born OFF): resolve once, poison rule refuses any
  private/metadata answer before connect, raw relay keeps
  SNI/cert/Host naming the real host, fail closed with no
  direct fallback, attach mode refused while pinned.
- R3 connect-code race narrowed: auto-open TTL 30 s -> 20 s
  minted at handoff, supersede per purpose, brute-force
  lockout without burning valid codes, Origin required,
  audit/Proof without code or digest; 16-thread race has
  exactly one winner. Same-uid fundamental window remains.
- WhatsApp and Slack channels wired born disabled under the
  Telegram contract: HMAC signature + allowlist mandatory,
  secrets via vault/env never leak, inbound untrusted, file
  proposals still approval cards (fixture-proven, live
  provider accounts not yet).
- computer_use experimental, default OFF with warning:
  exact-call approval per action, latched kill switch burns
  pending cards, hash-bound Proof, honest backend detection;
  AppContainer mode fail-closed in the existing isolation
  owner. No screen perception.
- Measured for this release: 1108 tests OK (9 skipped),
  package exact and secret scan in the release notes, SBOM
  attached. Residuals: physical Windows/macOS reaudit of
  this build, mic/ear gate, signing/Gatekeeper/SmartScreen
  (unsigned), live key/token/hardware proof (MCP provider,
  Telegram/Slack/WhatsApp live, Ollama), R3 same-uid window,
  Windows desktop backend. Label PARTIAL, not stable.

## v0.10.14 (residual fix-all, PARTIAL)

- DNS pinning for the Python/urllib egress leg: the shared
  transport owner (`mothership_http_transport`) no longer
  hands credential, loopback-CDP or download requests to
  urllib's re-resolving opener. Each hop resolves once
  (deadline-bounded), every answer is validated with the
  poison rule (one private/reserved/loopback/CGNAT/metadata
  answer refuses the whole lookup; loopback destinations must
  stay loopback; numeric address spellings, single-label and
  .local names refused; fake-IP TUN answers refused without
  explicit consent, https hostnames only), and the TCP
  connection is made to a validated address with TLS SNI,
  Host header and certificate hostname verification naming
  the original host, so rebinding between check and connect
  cannot move the connection. Credential legs still refuse
  redirects; download legs re-resolve, re-validate and
  re-pin every redirect hop, strip Authorization/Cookie/
  Proxy-Authorization cross-origin, and refuse https-to-http
  downgrades. Proxy environment remains ignored. The
  connector runtime, MCP HTTP client and web research legs
  already pinned this way and are unchanged. Honest residual:
  browser page-egress (M4 stage A) remains resolve-and-block,
  not pinning (Chromium re-resolves at connect); a local
  CONNECT proxy for real browser pinning is not shipped.
  Proven offline with stub resolvers, loopback servers and a
  local TLS fixture (rebinding and redirect-to-private
  refused before connect, certificate hostname mismatch
  refused); no live provider call was made.

- Multi-project switcher (21 Dec 2026, PARTIAL): a
  persistent project registry (`projects.json` in the
  MotherShip home, name + path + active id, atomic write,
  corrupt file fails closed with a human reason and is
  never overwritten) behind `GET/POST /api/projects`,
  `POST /api/projects/switch` and
  `POST /api/projects/remove`. The header switcher (native
  select, tooltip, keyboard accessible; header logo
  untouched) adds, switches and removes projects without a
  server restart; the active project survives reload and
  restart, and `app --workspace <dir>` registers and
  activates its folder. Each project owns its confined
  bundle (the one existing ConfinedWorkspace owner per
  root, terminal with its own approval store, LSP,
  debugger, DAP) plus per-project editor tasks, research
  restore and vibe iterations, so file, task and terminal
  state never leak across a switch. Approval cards are
  stamped with their origin project (inside the exact-call
  hash, shown on the card) and file-write cards execute in
  that project or refuse honestly if it was removed. The
  MotherShip home and its ancestors cannot be projects.
  Residual: folder picking is by typed path (no native
  picker), dev servers keep running under their project
  across switches by design, and physical Windows/macOS
  switcher behaviour is unproven.

- BYOK local model (21 Dec 2026, PARTIAL): app chat can now
  be driven by a real model server on this machine
  (OpenAI-compatible loopback, Ollama/LM Studio style,
  default `http://127.0.0.1:11434/v1`), extending the
  existing BYOK owner (`byok_drive`) and the one existing
  chat pipeline (same redaction holdback + empty-reply
  retry, no second chat path). Born disabled: the
  `local_model_enabled` opt-in defaults off, and chat drives
  local only with the opt-in on, a valid loopback address,
  and a model name set, with the brain chosen as Local
  model; otherwise Local model blocks Savant with a
  labelled dummy / named error, never a silent fallback.
  URL validation is loopback-only (127.0.0.1 / localhost /
  ::1, canonical forms only) at save time and call time:
  public, LAN, 0.0.0.0, and encoded loopback spellings are
  refused, redirects refused, proxy environment ignored, so
  local mode is not an SSRF back door. Health/model-list
  check in Settings ("Check local model",
  `POST /api/local-model/probe`, opt-in required) and an
  honest "local model on this machine" label in chat
  status, fleet/discuss state, and the done event. No key
  required; an optional vault key (`local_model_api_key`)
  is released only through the new `local_model` connector
  gate (read scope) pinned to 127.0.0.1/localhost (::1
  keyless-only). Streaming and non-streaming replies both
  parse through the shared parser; a dead server is the
  human `local_unreachable` error, 429 stays a hard stop.
  CLI live runs still refuse Local model (chat-only today)
  and now say so. Also fixed in the same owner: the BYOK
  cloud egress returned lazy response lines from inside a
  `with` block that closed the response before the first
  line could be read (proven empty by the local fixture;
  cloud path itself still not live-proven, no spend).
  Proof: `tests/test_byok_local.py` (16 tests) against a
  deterministic loopback fixture server: model list,
  streaming + non-streaming chat, redaction, empty-reply
  retry, public/LAN/encoded URL refusal, dead-server human
  error, optional vault key through the real gate, born-
  disabled routing. Residual: no real Ollama/LM Studio run
  on user hardware yet, CLI/agent runs not wired to local,
  Wingman lanes cannot pin local yet.

- MCP external-process + HTTP bearer lane (21 Dec 2026,
  PARTIAL): HTTP MCP servers can now name a `bearer_env`
  (the NAME of an environment variable holding the token,
  never the value) at add time in Settings or the add API;
  the registry stores only the name, the existing
  HttpTransport reads the value at connect time and refuses
  before sending anything when it is unset, egress/https/
  DNS-pin policy unchanged, custom servers still born
  disabled. New standalone fixture
  examples/mcp_fixture_server.py (stdio + bearer-auth HTTP,
  own process) and tests/test_mcp_live_provider.py prove
  tools/call end-to-end against that external process on
  both transports (mint runs nothing, approve runs once
  with Proof receipt, replay refused, wrong token 401,
  token in no stored artifact), plus an env-only opt-in
  live-provider test that skips honestly without
  MOTHERSHIP_MCP_LIVE_URL. A live third-party provider run
  still needs the user's own provider/key; label stays
  PARTIAL.

- Telegram chat channel wired, born DISABLED (21 Dec 2026,
  PARTIAL, residual lane, no version bump): long-poll
  getUpdates against api.telegram.org only while Telegram
  is ticked in Settings, the numeric chat allowlist is
  non-empty, and a bot token comes from the vault
  (telegram connector, send scope, key
  telegram_bot_token, substituted into the request path
  inside the vault gate) or
  MOTHERSHIP_TELEGRAM_BOT_TOKEN. Allowlisted text runs
  through the existing chat owner (persona, recall,
  redaction, dummy/live label) with Drone/browser/MCP
  tools off; replies text only; file proposals still
  become the existing single-use approval card and write
  nothing until approved in the app. Stranger chat ids
  refused with no reply; 429 and rejected token stop
  polling without automatic retry; disable stops the
  poll thread. Settings shows honest per-channel status
  (GET /api/channels). WhatsApp and Slack remain not
  built: controls disabled, saving refused. Proven
  offline against a local fake Telegram HTTP API (fake
  token, no external network); live use still needs the
  user's own bot token. Docs: docs/CHANNELS.md.

- i18n coverage (21 Dec 2026, PARTIAL): the one I18N owner
  now tags the static app shell (426/458 candidate rows in
  the integrated tree, 93.0%, up from 85/435 before this
  lane; not 100% and not claimed full), Settings wired
  detail for all 21 settings, choice display labels
  (stored values unchanged), common dynamic messages and
  connected/demo status paragraphs, all switching live
  without reload, default English, header logo untouched.
  Integrator fix: the lane dictionary blocks were written
  ID/EN swapped for headings/msg/state/ide; swapped back
  and locked by an orientation + English-equals-static
  gate test. Residual: Proof/Editor/Workspace iframe
  contents, server-rendered lists/cards, chat replies and
  83 literal toast strings stay English, labelled.

- Measured for this release: full suite and package
  numbers in the release notes, secret scan clean,
  SBOM attached. Residuals: physical Windows/macOS
  reaudit of this build, mic/ear gate,
  signing/Gatekeeper/SmartScreen (unsigned), browser
  DNS pin via CONNECT proxy (page-egress remains
  stage A resolve-and-block), R3 same-uid connect-code
  race (auto-open window 30 s), MCP third-party
  provider with a real key, Telegram bot live,
  Ollama/LM Studio on real hardware, i18n 93.0% not
  100%, WhatsApp/Slack channels not built,
  computer_use. Label PARTIAL, not stable.

## v0.10.13 (reaudit follow-up fix-all, PARTIAL)

- Settings plain-first + i18n (21 Dec 2026, PARTIAL):
  Settings copy leads with human language, technical term
  in parentheses (locked key store (vault), on this
  computer only (loopback), Extra tools you plug in (MCP
  servers), Websites the agent browser may contact
  (browser egress, M4) with the honest interception
  limits on the surface, Saved browser routines (browser
  skills, M5)); sense-chain plain-first with the exact
  model chain in details. Indonesian dictionary covers
  the 17 Settings labels/badges/help and card headings,
  language switch applies live without reload; long
  wired-detail text stays English and says so.

- Editor mode UX (21 Dec 2026, PARTIAL): MotherShip
  (agentic) mode no longer opens empty (right panel
  auto-opens once, summary card when closed), visible
  sublabels Cruiser·Code / Frigate·Vibe /
  MotherShip·Orchestrate, canonical mode glossary in
  docs/USAGE.md, Frigate hint, cross-mode continuity
  (file/task/terminal/approval survive switching,
  approval cards anti double-run), Frigate terminal
  closed by default, narrow mode bar without overflow,
  Arrow/Home/End with roving tabindex. Terminal command
  history: ArrowUp/Down recall with draft preservation,
  consecutive duplicates collapsed, 100 cap, memory-only
  (never persisted).

- Proof loading indicator (21 Dec 2026, PARTIAL):
  switching Proof surfaces shows an i18n loading overlay
  (role=status, aria-busy) over the previous frame until
  the target surface loads; rapid switching stays
  consistent, slow loads say so honestly.

- Proof live refresh (21 Dec 2026, PARTIAL): Memory and
  Evidence inspector fetch GET /api/proof from the connected
  local app (one shared ui/proof-live.js, Refresh from this
  machine button, auto-refresh on open). Live memories
  replace the seed export and live approval/task evidence
  renders above the recorded run; without a token the
  seed/recorded data stays labelled as such. Overview,
  Meter, Measured leaps and Recorded workspace stay
  recorded historical data (connect-src 'none').

- Full-stack dev loop (21 Dec 2026, PARTIAL): the editor
  terminal now covers the project loop behind the same
  single-use exact-argv approval cards. Dev servers:
  `serve python3 <file.py>`, `serve node <file.js>`, and
  `serve python3 -m http.server [port] [--directory dir]`
  (bind forced to 127.0.0.1) keep running after the command
  returns, with `serve status` / `serve stop [port]`, a
  startup-death honest exit report, a 4-server cap, and
  stop-on-exit. Dependencies: `python3 -m pip install
  <packages>` installs into `.mothership-packages` inside
  the workspace (PYTHONPATH wired for later python runs)
  and `npm install` / `npm ci` fill `node_modules`; plain
  registry specs only, no URLs/files/index flags. Runners:
  `node <file.js>`, `npm test`, `npm run <script>`. Git
  write: `git init`, `git add <explicit files>` (`git add
  .` refused so secrets are never staged by accident),
  `git commit -m`, `git push` (origin only, no force),
  plus a Git panel and a Build-a-project guide in the
  editor. Commands that need network, a loopback listener,
  or git identity/hooks run policy-only outside the
  no-network fence, labelled on card and result. A Frigate
  agent answer carrying a `mothership-file` block now
  becomes the same file-write approval card chat mints
  (diff, base pin); the run itself still writes nothing.

- Footer alignment: the app footer spans the main column
  box and its paragraph is exempt from the 68ch reading
  measure that stacked it into 3 left-aligned lines with
  dead space on the right under every view; balanced
  centred wrap, compact padding. Proof-surface footers
  share one compact .site-footer rhythm aligned to the
  main column edge, inspector included.

- MCP tools/call matrix + CLI lane (21 Dec 2026, PARTIAL):
  the approval semantics are now proven end-to-end against
  a deterministic stdio fixture (echo/add/boom/huge/inject/
  secret) in tests/test_mcp_tools_call.py: mint binds the
  exact call and runs nothing, approve runs once with a
  Proof receipt, reject/replay/expired/tampered-arguments/
  unknown-tool/disabled-after-mint run nothing, boom is an
  is_error receipt (no traceback), huge output is capped
  and now labelled result_truncated with its full size,
  injected instructions return as untrusted data, secret-
  shaped output is redacted in receipt and audit, and two
  cards cannot cross-approve. New thin CLI lane
  `neugi-mothership mcp call --server --tool --args
  [--approve] [--json]`: mint-only by default through the
  same card owner as chat, --approve is the terminal
  verdict running exactly that card once; only the
  first-party read-only built-in is tested + pinned by a
  first CLI call, custom servers are never auto-pinned
  from the CLI. Live third-party provider run still
  outstanding; label stays PARTIAL.

- Skill store CRLF (21 Dec 2026, PARTIAL): a skill written on
  Windows (text mode turned every LF into CRLF) parsed as
  malformed frontmatter and hashed differently from its pin,
  so every Windows skill was instantly [tampered] and the
  evolution demo crashed on its first outcome. The skill
  parser/hash now canonicalize CRLF/CR to LF (existing
  Windows stores verify; real content edits still fail
  closed), and every shipped text write pins newline="\n"
  (all 64 sites, AST gate test) so hash-chained logs, sealed
  stores, manifests and SHA256SUMS are byte-identical on
  every OS. New tests/test_newline_crlf_gate.py.

- Truncated replies + discuss timeout, auditor P1
  #2/#3/#5 (21 Dec 2026, PARTIAL): a reply cut at the
  output cap (finish_reason length/max_tokens) now keeps
  its partial text with an honest truncated marker (EN/ID)
  in streaming and non-streaming paths, and the done event
  reports truncated + surfaced_reasoning; reasoning-only
  after the one automatic retry surfaces its reasoning
  labelled instead of an empty reply (truly empty twice
  stays an honest error), and a chat error no longer wipes
  a partial answer already on screen. Thoughts redaction
  (#3) verified closed on this base: ordinary words
  survive, secret shapes stay redacted. Discuss (#5) no
  longer rides the UI's 5 s fetch timeout: 240 s timeout,
  one timeout-only retry carrying a request_id the server
  dedupes (in-flight join / result replay, failures not
  cached), so a retry runs the model once and mints one
  option set; HTTP errors incl. 429 never retry.

- File-proposal action (21 Dec 2026, PARTIAL, deep-dive
  P1 #4): a mothership-file proposal in chat no longer
  shows only Copy. The markdown fence now accepts the
  path= info string and renders a named "File proposal:
  <path> (not saved yet)" block (Copy secondary); the
  working action stays the existing single-use approval
  card, relabelled "Approve once and write" (+ Reject,
  diff + base_sha256 pin, Proof receipt). Discuss mode
  previously dropped proposals silently and
  no-workspace/refused proposals had prose only; both now
  emit a structured file_proposal event rendered as a
  disabled action with the honest reason. Nothing writes
  without its card; replay still executes nothing.

- Empty-reply + chat redaction (21 Dec 2026, PARTIAL): a
  reasoning-only live reply (thoughts arrived, answer never
  did) now retries once automatically at the next effort
  tier with a final-answer instruction; errors incl. 429
  are never retried, usage aggregates both calls, and the
  done event reports finish_reason + empty_reply_retries.
  Output budgets rise (low 512 / default 2048 / high 4096 /
  max 8192) so reasoning plus a complete code block fits.
  Chat egress/inbound redaction moves to the strong
  secret-shape layer (one owner, scrub_chunk): the full
  prose layer ate ordinary words ("full-stack, stdlib
  Python" -> wall of [REDACTED]) in prompt and thoughts;
  labelled/provider/card shapes and split-value
  continuations stay redacted, vault exact-secret gate
  unchanged, full prose layer stays on defense surfaces.

- Cek-ketinggalan batch (21 Dec 2026, PARTIAL, version stays
  0.10.12): four fix lanes integrated into one candidate
  tree. Security: browser URL validation refuses backslash,
  whitespace/control and userinfo spellings, script-bearing
  data: URLs need approval, private-literal and
  DNS-private egress is denied even under an allow rule,
  browser actions can no longer be always-allowed (use a
  host+method egress allow), safe-tier terminal git is
  argument-allowlisted per subcommand (branch is list-only),
  `.GIT` case-alias and other path aliases share one owner
  in confined_fs, secret-shape redaction is one canonical
  layer, and MCP approval cards show redacted capped
  arguments. Transport: one credential HTTP owner
  (mothership_http_transport) with no-redirect, no proxy
  environment and capped reads, MCP stdio is explicit
  UTF-8 bytes, children get PYTHONUTF8, LSP/DAP headers
  and HTTP bodies are capped with a total deadline,
  terminal/executor output is spool/file capped, Chromium
  launches sandbox-first with a labelled `--no-sandbox`
  fallback, real-OS sandbox tests exist for macOS
  sandbox-exec and Windows Job Objects (CI proves them),
  and the Tauri spawn passes a 30 s connect TTL. Docs:
  MCP OAuth 2.1 + PKCE loopback-proven stated honestly,
  token TTL, Wingman/BYOK, media seam and browser/voice
  wiring corrected with an anti-stale gate. UI: editor
  logo no longer overlaps on mobile, one IDE iframe for
  Files/Editor/Terminal, coarse-pointer targets reach
  44 px, editor tablist/tree/separator/modal follow APG,
  menu i18n has one dictionary, palette reaches Proof,
  drawer Escape works from iframes, and approval/proof
  badges share one source. PARTIAL residuals stay:
  physical mic/Mac/signing/live-key proof, DNS pinning
  with CONNECT proxy policy and full pinned HTTPS, BYOK
  local, Telegram channels, multi-project, full-content
  i18n, and computer_use as a next-dev design.

- Windows reaudit v0.10.12 closed: install from the public
  artifact, 779 tests, and every claimed delta proven live
  on Windows; label stays PARTIAL for the physical/key/
  certificate residuals. Proof surface labels in Bahasa
  Indonesia verified live in Chromium (a[data-proof]).
- docs/MCP.md no longer claims tools/call is unwired; it
  states the approval-bound lane that shipped, fixture-
  proven, live provider still outstanding.
- R3 race window narrowed on the auto-open desktop path:
  connect code TTL 30 s there, printed manual links keep
  120 s. Same-uid race residual remains, documented.

- Measured for this release: full suite and package
  numbers in the release notes, secret scan clean,
  SBOM attached. Residuals: physical Windows/macOS
  reaudit of this build, mic/ear gate,
  signing/Gatekeeper/SmartScreen (unsigned), DNS pin
  (stage A resolve-and-block only), R3 same-uid
  connect-code race (window narrowed to 30 s for
  auto-open), MCP live third-party provider,
  multi-project switcher, full i18n, chat channels /
  BYOK local / computer_use not product paths yet.
  Label PARTIAL, not stable.

## v0.10.12 (audit residuals fix-all, PARTIAL)

- Lane F1 core-security residuals:
  Win32 alias spellings (key.pem. / vault.key / .git. /
  .. / ADS colon / reserved device) are refused in the
  confined workspace and judged by canonical name in
  secret/sensitive checks, closing a secret-name bypass.
  Bubblewrap RLIMIT_NPROC is applied inside the namespace
  via prlimit (preexec application made the namespace
  clone fail EAGAIN on any host uid with >256 threads;
  probe now runs the exact run shape), and an interpreter
  prefix that is/contains the operator home is refused
  instead of auto-bound. Pre-body HTTP refusals in all
  three loopback handlers (app, webhook, MCP) drain the
  framed body bounded after replying, and Expect:
  100-continue is held until guard/auth/cap pass.
  PYTHONUTF8 is set by every ps1/bat/sh launcher and the
  CLI/desktop/installer entries reconfigure stdio to
  UTF-8/replace. M4 page egress gains DNS stage A
  resolve-and-block for hostnames resolving to private/
  metadata addresses in deny_list mode (cached, fake-IP
  TUN answers treated as synthesized-public); explicitly
  not DNS pinning. PARTIAL until physical Windows/macOS
  reaudit.

- Lane F2 product/docs/UI residuals:
  prose redaction no longer eats public model names
  (claude-sonnet-4-5, claude-opus-4, qwen3-235b), token
  counts, or token-expiry talk, while secrets in label
  position still die; docs/EXPERIMENTAL-FEATURES.md,
  docs/MCP.md, docs/SNAP.md and docs/executor.md written,
  dead .md references redirected, and a gate test fails on
  any shipped docs reference that does not exist; Snap is
  stated as remote advice with deterministic local
  fallback, and the SWARAI Nano TTS voice pack as not
  distributed yet (browser fallback is the public path);
  placeholder email/calendar/media connectors are labelled
  seams with no Enable and no key stored, and the custom
  connector button that built nothing is gone; sample
  Files/Editor/Terminal cards hide when connected and stay
  whole in preview; editor gains one h1 + skip-link,
  workspace/index one nav landmark at runtime, the app a
  footer landmark, coarse-pointer primary targets reach
  44px at the same 90% density, and Proof surface labels
  follow Bahasa Indonesia.

- R3 narrowed: launchers (desktop shell, `app` serve links,
  Tauri shell) now hand the UI a single-use connect code
  (120 s) in the URL fragment instead of the per-run token;
  the UI exchanges it over loopback
  (`POST /api/connect/exchange`), replay/expired codes are
  refused, and the token never enters a browser command
  line or a launcher terminal. Manual token paste in
  Settings still works. Residual: a same-uid attacker who
  reads the code from argv inside its window and wins the
  exchange race holds the token; the theft is visible
  because the real UI then fails to connect. PARTIAL.
- MCP tools/call wired behind approval: chat proposes one
  call against the enabled/scoped/descriptor-pinned
  catalogue (or `POST /api/mcp/servers/{id}/call` mints the
  same card), the single-use card binds tool name, argument
  hash, and descriptor hash, approving runs that exact call
  once through the registry gate with the receipt in Proof,
  and stored arguments are scrubbed on resolve. Test still
  lists tools only. PARTIAL until a live provider run.
- Dead code removed (4,489 lines): the unimported
  expansion/hard_sense/discipline/guardrails/multilingual
  chain with swarm/multimodal/score, plus
  mothership_trust/resilience; the stale trust/surfaces
  voice/space/device stubs are retired (ArtifactRegistry
  kept, real owners live in mothership_app/surfaces).
  mothership_trust/connectors stays: the CLI patterns
  listing still reads it, so it is not dead.

- Encoding class fix (brutal re-audit v0.10.11 section
  16/16b): ingest no longer crashes with UnicodeEncodeError
  on non-UTF-8 locales (Windows cp1252) writing Cyrillic /
  homoglyph text. All 139 locale-dependent text I/O sites
  in product code and 25 subprocess text-mode sites now
  carry explicit encoding="utf-8" (errors="replace" only
  for foreign input: ingest/scan reads, subprocess output);
  launchers (installer, install.sh fallback, desktop
  shortcuts) set PYTHONUTF8=1 / -X utf8 as defence in
  depth. New AST gate test fails on any new shipped text
  I/O without explicit encoding, plus an ingest Cyrillic
  regression test under a non-UTF-8 locale. PARTIAL until
  physical Windows reaudit.

- Oversize request bodies now get a readable 413 JSON
  refusal (error, limit_bytes, received_bytes) instead of
  a connection abort: the refusal is flushed, the write
  side half-closed, and the declared body drained
  (bounded 16 MiB / 5 s) before close, so the response is
  not eaten by a reset. The same owner covers 401/404
  refusals before the body is read; empty body is 400.
  Caps unchanged. PARTIAL until physical Windows reaudit.
- Tampered sealed store (settings and peers) fails closed
  with a human message and exit 2 instead of a raw
  traceback: SealedStoreError carries the path and the
  check that failed, with restore/move-aside guidance;
  the tampered file is never modified or repaired.
- A11y minor: one nav landmark (surfaces is a labelled
  group inside it), composer attach input labelled, and
  switching language to Bahasa Indonesia now actually
  relabels the rail (labels live in span.nav-text, which
  applyLanguage previously never matched), including
  Work/Proof and Collapse/Expand.
- Approval badge fixes: pendingCount counts only real
  decision cards ([data-decision]), so the empty-state
  hint no longer reads as "1 waiting"; the collapsed
  desktop rail shows the Proof badge (and Proof sheet)
  again; and the periodic approvals reconciliation also
  refreshes the badge, so one failed /api/review no
  longer leaves it stale indefinitely (sequence token
  shared with loadReview, latest read wins).
- Workspace intro popup removed. The "A local workspace,
  honestly labelled" card that covered the editor on
  first open is gone entirely: markup, CSS, dismiss
  state and JS owner deleted, no replacement overlay.
  The editor placeholder and explorer guide the first
  file open; honesty labels live in docs and Proof.

- Browser launch flaky root cause (Windows reaudit
  v0.10.10: full suite 683 tests with 1 error, browser
  module green alone): `_launch` hardcoded 20s per
  attempt, killed a live Chromium that was merely slow
  to answer `/json/version` under load, and relaunched
  cold, so a 25s cold start could never succeed despite
  40s spent; the 45s navigation budget never applied
  because CDP never came up. Fix on the existing
  browser_control owner: one total launch budget
  (default 45s, `NEUGI_BROWSER_LAUNCH_TIMEOUT_S`
  clamped 5-180s like the navigation budget), retry
  only when the process actually exited, honest error
  wording for slow-live vs exited. Five regression
  tests with a fake clock (25s slow-live succeeds in
  one launch, exited earns retry, never-ready uses
  the full budget once, exited twice fails fast,
  env clamp). PARTIAL until physical Windows reaudit.
- Browser egress (M4) gains opt-in page-egress interception,
  born OFF (`page_egress=deny_list`, Settings toggle): the
  existing CDP owner enables the Fetch domain per tab and
  the existing policy owner judges each paused
  page-initiated request. Deny rules and a
  private/link-local/reserved literal + numeric-spelling
  guard block before the network; the default is not
  applied to subresources, and takeover is recorded, never
  blocked. Measured on real Chromium: Document,
  subresources, fetch/XHR, form posts, redirect hops and
  dedicated-worker fetches pause; WebSocket handshakes,
  service-worker fetches, WebRTC/UDP and DNS prefetch do
  not. Fetch.disable and CDP disconnect release paused
  requests (fail-open). DNS answers are not pinned: a
  hostname that rebinds to a private address is judged by
  hostname only.
- Settings gains Browser egress (M4) and Browser skills
  (M5) cards on the MCP-card pattern: rule list/add/remove,
  default and page-egress toggle with counters and audit
  tail; skill list with pin status/hash/scope, toggle,
  re-approve, remove, run with held-approval resume status
  and a stopped-browser guard that does not burn run quota.
  PARTIAL.

- Logo forced-colors P0: explicit logo-motion "on"
  outranked the forced-colors block, so a High Contrast
  user who had opted into motion got the screen-blended
  WebM on a forced white background and the mandatory
  logo vanished. The forced-colors block now sits after
  the tri-state rules at equal specificity in the one
  owner file, and theme.js treats forced colours as
  no-motion for playback, not just display. WebM 404
  (fast and slow) and corrupt-200 fall back to the
  static monogram on all nine surfaces. PARTIAL until
  physical Windows High Contrast / WebView2 reaudit.

- Cross-platform CI fixes before tagging: the argv0
  prefix guard now judges the lexical prefix as well as
  the resolved one (macOS /home firmlink and Windows
  rooted-but-driveless paths slipped past the resolved
  shape), and MotherShipApp.close() releases the
  chat-memory sqlite handle, called by serve(), the
  desktop launcher, and tests (Windows WinError 32 on
  app-home cleanup).

- Measured for this release: 779 tests OK (skipped=1),
  package exact, secret scan clean, SBOM attached,
  live Chromium probe green. Residuals: physical
  Windows/macOS reaudit of this build, mic/ear gate,
  signing/Gatekeeper/SmartScreen (unsigned), DNS pin
  (stage A resolve-and-block only), R3 same-uid 120 s
  connect-code race, MCP live provider, multi-project
  switcher, full i18n, chat channels / BYOK local /
  computer_use not product paths yet. Label PARTIAL,
  not stable.

## v0.10.11 (composer send icon)

- Composer send icon is now a right-facing arrow/play
  (shaft + play head) in the same 24px stroke family as
  every other icon, replacing the hull trapezoid that
  read as neither arrow nor play. Unique from the Run
  triangle; contract test pins the new paths and bans
  the old trapezoid and arrow-up.

## v0.10.10 (logo audit fix-all)

- Header logo is mandatory branding; a two-lane audit
  (serving/SW/playback and markup/CSS/theme) found and
  fixed every confirmed defect on the existing owners,
  no duplicate component. Pre-init WebM error race: a
  fast 404/corrupt logo fired before theme.js installed
  its error listener and froze on the poster forever
  with the static fallback hidden; init now checks
  video.error / NETWORK_NO_SOURCE before first sync.
  AbortError from our own pause no longer flashes the
  static fallback. Editor/workspace blend backdrop:
  the transformed .brand stacking context showed the
  WebM baked box as a rectangle; .brand now paints the
  header panel colour so screen/multiply blends like
  every other surface. Daylight poster is the white
  monogram (black inverted to white and multiplied
  away). Logo motion tri-state in Settings (Auto follow
  system / On always animate / Off static, default
  Auto): Windows animation-effects-off users can opt
  the mandatory logo back in without changing the OS.
  Forced-colors static glyph swaps black/white monogram
  by scheme. Service worker registration has one owner
  in theme.js (was 7 inline copies plus app JS, editor
  never registered). Static MIME types are an explicit
  server map, never the Windows registry. SW cache
  refuses partial 206 responses. Logo preloads auto
  (31 KB) and static sizes match the 192/224 render box.
  New e2e gate asserts the animated logo clock advances
  on all nine surfaces.

- 683 tests OK skipped=1, package exact, secret scan
  clean, SBOM attached. Residuals: physical Windows/
  WebView2 and Mac reaudit, mic/ear gate, signing/
  Gatekeeper/SmartScreen, AppContainer/sandbox-exec,
  live-model tool run, drawer visual proof. PARTIAL.

## v0.10.9 (tabs registry race fix + measured resource usage)

- Browser tabs registry race (v0.10.7 Windows stress
  reaudit): `list_tabs` could return `[]` right after two
  `tab_open` calls. Root cause: the `/json/list` probe can
  take up to 2 s under load; a lagging probe omitted every
  target while sockets died mid-probe, and the sync drop
  phase wiped the whole registry in one call (the next
  snapshot silently reconnected into a fresh registry,
  losing tab ids, buffers, and refs). Fix on the existing
  registry owner: snapshot live/dead state before the
  probe; a probe that omits a target whose socket was
  alive when the probe started is provably stale, so the
  drop phase is skipped that call; only tabs already dead
  before the probe and missing from a complete probe are
  dropped, so real-close cleanup still works. Invariant:
  `list_tabs` never returns `[]` after the browser check
  passes. Three regression tests (lagging probe never
  wipes, probe omitting a live tab drops nothing, complete
  probe still drops a closed tab).
- Measured resource usage documented: README "Measured,
  not promised" and docs/MEASURED.md now carry the
  v0.10.7 Windows stress audit (concurrent app server,
  browser control, scan, fix, ingest for about 127 s;
  162 MB peak without Chrome, 646 MB controlled Chrome
  measured separately, about 0.8 GB rough upper bound, no
  crash/OOM/lock error), with method and sampler caveat
  stated instead of implied.
- Residuals unchanged: physical Windows/Mac reaudit of
  this build, mic/ear gate, signing/Gatekeeper/
  SmartScreen, AppContainer/sandbox-exec, live-model tool
  run, drawer visual proof. Label PARTIAL.

## v0.10.8 (reaudit fix + drawer tabs + approval persistence + browser M4/M5)

- Drawer tab strip (lane A): browser drawer shows the
  backend tab registry (title + host/path, query dropped,
  untrusted text escaped), click switches, per-tab close,
  new-tab button, all through the existing /api/browser
  manual actions; switch/open/close unlock only in human
  takeover with the same lock owner and reason, last-tab
  close refusal shown verbatim, keyboard tablist
  (arrows/Home/End/Delete, roving tabindex), strip refreshes
  after lifecycle actions. Residual: no live-Chromium
  visual proof of the strip yet.
- Decision-card persistence + Proof UI (lane B): cards and
  the Proof ledger write through to decision-cards.json in
  the app home via the existing HMAC-sealed JsonStore
  (atomic, mode 0600, fsync before/after replace); load is
  fail-closed (tampered store refuses new cards and
  surfaces the error), pending past TTL expires honestly,
  crash inside the effect window reloads uncertain/spent
  with reconcile-only, exact-call hash and Proof chain are
  re-verified on load and at resolve/consume, replay stays
  refused after restart. Proof review and approval history
  render the pinned diff (+/-, truncation), outcome state
  and ledger summary through one shared renderer.
  Approving a browser:external card from any surface runs
  the exact stored payload once through browser_action
  (payload scrubbed at terminal state); payload-less cards
  state why they cannot auto-run. Residual: seal is
  integrity not encryption (same-uid bound), no in-app
  recovery for a corrupt store, two processes on one home
  do not live-refresh each other.

- Browser M4 egress policy + M5 skill registry (lane C) in
  the new single policy owner mothership_app/browser_policy.py
  (not a second browser, sandbox or MCP registry; skill pins
  reuse PinStore/descriptor_hash in the shared mcp-pins.json):
  explicit allow/deny rules per host pattern (exact or
  *.domain) and method class (GET navigation, INTERACT
  click/type/fill/press), deny beats allow beats default,
  default stays approval (pre-M4 behaviour) and may be set
  to deny, default allow refused. Allow skips the approval
  card for that host/method, deny refuses even with a card
  minted earlier, every external decision is audited
  host/method-only in browser-audit.jsonl and recorded as
  Proof evidence on consumed cards, human takeover is
  recorded and never blocked. Skills are born disabled,
  descriptor-hash pinned (edit auto-disables until
  reapprove + toggle), scope.tools must equal the tools the
  steps use, scope.hosts bounds external hosts, only
  BROWSER_TOOL_SCHEMA tools with literal secret-free
  arguments, $snapshot:<name> refs resolved fresh; each
  step re-enters browser_action so takeover/approval/egress
  apply per step, approval-held runs resume without
  replaying earlier steps, run quota 10/min/skill. API:
  /api/browser/egress(+/rules,/default) and
  /api/browser/skills(+/<id>/toggle|reapprove|update|
  remove|run). Residual: no drawer UI yet (API + status
  summary only), page-initiated subresource egress is
  observed in the network buffer, not intercepted, DNS is
  not pinned, skill arguments are literal (no inputs/
  templating), held runs are in-memory.

- Animated logo WebM consistent on all 9 surfaces
  (app/editor/workspace/proof pages): same video+static
  markup everywhere, theme.js the single playback owner
  (reduced-motion, hidden/offscreen pause, codec/error
  fallback to static, per-theme poster), app-shell.css
  the single logo CSS owner (exact 224x28 / 192x24 box,
  no layout shift). Service worker caches monogram and
  root WebP fallbacks.
- Browser navigation on slow machines: one budget
  (default 45s, NEUGI_BROWSER_NAV_TIMEOUT_S clamped
  5-180s) covers the Page.navigate ack and the commit
  wait; an ack timeout now falls through to commit
  evidence instead of failing a navigation that lands,
  and a navigation that never commits still raises
  504. Same recovery for back/forward/reload.
- Installer symlink test skips honestly where the OS
  refuses symlink creation (Windows WinError 1314)
  instead of erroring; behaviour proof unchanged
  where symlinks can be created.

## v0.10.7 (Predator2 A-Z + Windows reaudit fix)

Label stays PARTIAL until physical reaudit.

- Browser M3 (multi-tab + console/network) in the
  existing BrowserController, no second browser/manager:
  explicit tab registry (t1, t2, ..., never reused),
  open/close/switch/list tabs, tab-scoped
  snapshot/find/click/fill/press/wait/navigate/history/
  type with no tab_id meaning the active tab (M1
  behaviour unchanged). Snapshot generations are unique
  across tabs, so a ref minted on one tab is
  [browser.stale_ref] 409 on every other tab. Human
  takeover blocks agent tools on all tabs until resume.
  Console and network are read-only per-tab ring buffers
  (200 entries, headers/post data never recorded, text
  redacted, labelled untrusted). Page-opened popups are
  adopted into the registry in launched mode only;
  attach mode never adopts the user's other tabs. The
  external-action approval gate now judges the target
  tab's URL and binds tab_id into the approval
  fingerprint. Residual: browser M4-M5 (egress policy,
  skill registry), physical Windows/Mac reaudit of M3.

- Chat browser function-calling (lane F): chat now
  consumes the one BROWSER_TOOL_SCHEMA. The wired
  providers stream text only (no native function-calling
  channel), so the model emits one structured
  mothership-tool JSON block, validated strictly against
  the schema (unknown tool/argument, wrong type, broken
  JSON or a redacted secret value executes nothing), run
  through the existing browser_action owner (one
  controller, takeover and external approval gates), with
  the result fed back to the model as fenced untrusted
  data and shown in chat; stale_ref/takeover errors are
  forwarded honestly, rounds capped at 4 per message,
  direct chat only (discuss/plan/background lanes refuse).
  Approving a browser card in chat runs the exact action
  once through /api/browser. Residual: browser must be
  started in the drawer first (no start tool in the M1
  schema), approval from the Proof list alone does not
  auto-run the action, live-model tool behaviour unproven
  until a keyed run. 19 tests with the diff/sample lane.
- File proposal diff: approval cards (chat, decision list,
  Proof review) show the unified diff against the existing
  file or as a new file, with exact +/- counts and an
  honest truncation flag; approve writes exactly the
  proposed content pinned to the diff base hash (a file
  changed, or created, since the proposal refuses instead
  of overwriting blind), reject writes nothing, and
  escaping, secret-shaped or binary targets still refuse.
- Disconnect sample restore proven both ways: connected
  shows zero still-demo labels, disconnect through the
  real markTokenStale path restores the authored sample
  text exactly in the chat view already open (wizard does
  not replace it), example card returns, reconnect hides
  again. Node logic test plus a real-Chromium e2e
  (token rotation -> polling 401) in e2e_browser_smoke.
- Approval M2 controls (lane E): every decision card mints
  an exact-call hash over action/detail/scope/binding/file
  proposal (content hash, bytes, and the lane F diff base),
  re-verified constant-time at resolve/consume; a changed
  call burns the card and executes nothing. Outcomes are
  tracked separately (pending/approved/executing/succeeded/
  failed/uncertain/not_executed); an unproven execution
  lands uncertain, spent with no replay, until a human
  reconciles it once with evidence. Requirement-evidence
  Proof ledger is hash-chained on the card and no outcome
  reads succeeded without every requirement evidenced.
  Residual: cards stay in-memory, so uncertain state does
  not survive a server restart (fail-closed).
- Default UI density is now the 90% zoom equivalent (rem
  base 14.4px, --shell-zoom .9), Rangga's best view, shipped
  in the shell instead of forcing browser zoom.
- Perf smoke thresholds calibrated to machine speed
  (tests/perf_guard.py): slow Windows machines no longer
  fail two hard 5s wall-clock smokes; algorithmic blowup
  still fails.
- Linux installer writes one marked PATH line into existing
  shell rc files (idempotent, opt-out --no-path /
  NEUGI_NO_PATH=1, uninstall removes only that line);
  uninstall removes the recorded desktop shortcut and icon;
  doctor bubblewrap semantics unified: optional warning
  rc0, explicitly required failure rc1, both doctors agree.
- Generic decision cards can no longer mint internal
  workspace:file-write / browser:external scopes without
  their payload; editor saves create nested folders inside
  the confined workspace; MCP status wording fixed.
- Docs honesty pass: INSTALL current version, MCP agent
  execution stated not wired yet, desktop token fragment,
  checksum wording, chips, BYOK scope, browser M1 residual,
  purge scope, threat-model R4.

## v0.10.6

Label stays PARTIAL. Fix-all remaining residuals from the
v0.10.4 Windows reaudit so they do not pile up: sample and
preview labels surviving connect, the browser Address field
read-only during human takeover, scan speed, and browser
agent tools milestone M1. Residual: physical Windows/Mac
reaudit (scan timing, Address takeover, browser tools),
mic and speaker ear gate, Gatekeeper, SmartScreen and
code signing, AppContainer, sandbox-exec, animated logo
without reduced-motion, browser M2-M5 (multi-tab,
console/network, egress policy, skill registry), and chat
function-calling consuming the browser schema.

- Sample/preview labels: the dynamic preview reply now
  carries data-still-demo like the static greeting,
  setDemoLabels preserves authored label text instead of
  flattening it to a plain "Preview", the chat mode badge
  resets on disconnect, and wizard badges survive the
  first transition. One owner, the existing mechanism.
  Chromium smoke: connected 0/9 demo labels visible,
  disconnect restores the authored sample text. 8 tests.
- Browser Address editable during takeover: the drawer
  lock owner dis() now owns readOnly; during takeover the
  Address field is editable with driving aria-label and
  agent-paused tooltip, the URL mirror never clobbers
  human typing, and Enter/Go uses the same manual
  navigate endpoint. Agent-driving locks it again with a
  reason.
- Scan speed: profiled hotspot was the secret-anchor
  regex and injection window pass, not file IO.
  Necessary-condition gates, lazy memoized anchors, and
  parallel per-file scanning (cap 4 workers, deterministic
  merge in original order, serial fail-closed fallback).
  Ingest+scan median 13.237s to 8.118s (1.63x) on the
  build VM, detection identical (diff 0 on frozen corpus
  and 4,147-text fuzz). Windows timing not yet measured.
  15 tests.
- Browser M1 agent tools on the existing single
  BrowserController (no second browser/manager):
  structured accessibility snapshot with stable refs
  e<generation>_<index> (hard cap + truncated flag),
  find, click/fill/press by ref, wait_for, stale refs
  return [browser.stale_ref] 409 forcing re-snapshot,
  browser.* error taxonomy, snapshot text through the
  canonical redactor labelled untrusted, human takeover
  409 on every new tool, existing approval gate for
  external actions, one BROWSER_TOOL_SCHEMA (7 tools) on
  the existing /api/browser endpoint. 16 tests including
  real Chromium snapshot, fill, click, wait, stale ref.

## v0.10.5

Label stays PARTIAL. Fix-all on the live dev-user findings
from v0.10.3/v0.10.4: chat redaction destroyed generated
code and model names, and the companion chat was never
wired to the Drone/Fleet or workspace file-write machinery
that already existed, so it truthfully denied capabilities
the product has. Residual: live-model behaviour recheck
after release, Drone is one capped turn producing a report
(no shell/browse inside a Drone), whole-file proposals
(no diff yet), approval cards in-memory, unlabelled
chunked secrets inside fenced code (auditor tradeoff so
code stays copy-pasteable), physical Windows/Mac reaudit,
mic and speaker ear gate, Gatekeeper, SmartScreen and
code signing, AppContainer, sandbox-exec, browser
address-bar editing during takeover, scan speed on the
Windows audit machine.

- Redaction is fence-aware at one choke point: inside
  fenced code only specific secret patterns die (provider
  keys, Bearer, PEM, JWT, labelled password assignment,
  Luhn cards, seed phrases, high-entropy tokens), while
  CSS, Python identifiers and model names (SubQ Savant)
  stay exact. A secret label right before a fence still
  redacts the block, streaming holdback tracks fence
  state, and real secrets in code and prose still die.
  17 new tests.
- Drone and coding chat wiring is real: the system prompt
  states the actual capabilities, the Drone chip and typed
  Drone/Gas commands dispatch through the existing Fleet
  with progress card and handoff back to chat, and file
  proposals become approval cards; approving writes
  through the same confined workspace API as the editor
  and lands in Proof/review. Reject, escaping paths,
  secret-shaped content and no-workspace write nothing.
  MotherShip chooses the confined relative path itself.
  12 new tests.
- The sample proof line in chat is hidden once connected
  (data-still-demo), matching the demo badge.

## v0.10.4

Label stays PARTIAL. Fix-all on the v0.10.3 reaudit
residuals that are provable without new hardware:
workspace overlay, repo scan speed, browser Go/takeover
reliability, voice mic contract. Residual, unproven on
hardware: physical Windows and Mac reaudit, mic and
speaker ear gate, Gatekeeper, SmartScreen and code
signing (no certificate exists), AppContainer,
sandbox-exec, bubblewrap on Predator, animated logo
without reduced-motion, browser Go on a real Windows
Chrome against the live internet.

- Browser Go root cause fixed: the CDP websocket kept
  its 10s handshake timeout for the whole session, so a
  slow page with no CDP traffic for over 10s killed the
  reader thread and reported "CDP connection lost" on a
  healthy browser (the v0.9.7 example.org failure).
  Navigation now needs commit evidence (URL change or
  this navigation's load event, registered before it
  starts), committed-but-loading returns ready="loading"
  honestly, a dead socket reattaches once to the same
  target and pings before claiming the session is back,
  and waiters never leak across navigations. Proven
  against real local Chromium: 11s slow page loads,
  takeover click/type, agent refused 409 during
  takeover, resume without re-navigation, forced socket
  drop reattaches to the same target. The drawer shows
  an honest loading state (slow pages up to 20s) and
  locks Go while loading.
- Voice mic contract hardened: a stale first VAD chunk
  no longer swallows the capture reset that arrived
  with it (the recording used to die unheard), VAD reset
  clears the while-speaking flag, heard_chars is
  clamped to what was spoken, TTS plans are validated
  and capped before synthesis, and bad speaker/mime
  types are 400s, not 500s. The UI checks the server
  voice gate before opening the mic, permission and
  no-device errors say the next step instead of falling
  back to SpeechRecognition, the state pill never says
  Listening while permission is pending or Speaking
  before audio plays, and toggling voice OFF discards
  an in-progress recording instead of transcribing it.
- Repo scan faster again with identical detection:
  22.2s to about 14s on this tree (boundary index in
  the injection window pass, anchor plan in the secret
  scan; frozen-corpus findings byte-identical, split
  and fuzz differentials zero). Windows measured 100.6s
  at v0.10.3; the proportional estimate is about 60s,
  not yet measured there.
- Workspace introduction card verified interactively
  in Chromium: compact, dismissible, dismissal
  persists across reload, menus and editor stay
  clickable while it shows.

## v0.10.3

Label stays PARTIAL. Fix-all from the v0.10.2 reaudit and the
Predator Linux install check. Residual, unproven on
hardware: physical Windows and Mac reaudit, mic and speaker
ear gate, Gatekeeper, SmartScreen and code signing (no
certificate exists), browser Go and takeover, AppContainer.
Bubblewrap was absent on the Predator machine, so executed
code there ran same-uid with the doctor warning; that is a
machine residual, not a code claim.

- Repo scan finishes: `scan --repo .` on this tree went from
  not finishing in 120s to under 30s. Ingest secret checking
  now uses the single secret_scan helper (anchor prefilter +
  windowed haystack) instead of running all 82 patterns per
  file, and the injection window pass uses a combined
  keyword precheck, a pattern index, marker prefilters and
  two-phase spans with detection semantics unchanged.
  Progress goes to stderr; oversized, binary, vendor and
  over-cap files are skipped and a limit-skipped scan is
  labelled PARTIAL.
- Default English is clean: starter/follow-up chips, the
  browser-explain prompt and wizard step text moved into the
  existing I18N dictionary (English default, Indonesian
  gated), core-session user-facing errors are English, and
  a guard test fails on new Indonesian prose outside the
  gated localization data.
- Discuss copy says what the buttons do: Prefer this only
  records a choice, Run in background (Gas) starts the
  option with the same approval rules as chat.
- Egress fake-IP consent is explicit in the sandbox check
  too (`allow_fake_ip=False` by default): only allowlisted
  hostnames resolving into 198.18.0.0/15 pass with consent;
  literal fake-IP, loopback, metadata and other private
  answers stay refused in both modes.
- Settings form is capped (1080px measure, 220px controls,
  38px control height) so columns no longer stretch giant
  on wide screens; verified by headless screenshot.
- MCP serverInfo/client version now comes from version.py
  instead of a stale 0.5.0 literal. The TUI footer honestly
  says q+Enter to quit. Served pages carry a full CSP
  header (each page's own meta policy plus
  frame-ancestors), API/SSE responses default-src 'none'.

## v0.10.2

Label stays PARTIAL. Reaudit v0.10.0 fix batch: OS sandbox,
MCP least privilege, signing provenance, E2E and property
tests. Residual, unproven on hardware: physical Windows and
Mac reaudit, mic and speaker ear gate, Gatekeeper,
SmartScreen and code signing (no certificate exists),
browser Go and takeover, AppContainer.

- Executed code isolation, one owner: Linux bubblewrap,
  macOS sandbox-exec deny-default profile with runtime probe,
  Windows Job Object limits (kill on close, process and
  memory caps, honestly not AppContainer). Required mode
  fails closed; labels say what actually ran. Egress
  allowlist check is fail-closed and denies private or
  loopback resolution unless explicitly allowed.
- MCP least privilege: every tool shows its descriptor hash
  and pin status; a changed descriptor becomes
  needs_reapprove, auto-disables the server, clears scopes,
  and blocks toggle and tool-call authorization until the
  human re-approves. Per-tool scope persists, write tools
  stay off until enabled. Test and authorization quotas,
  plus a bounded secret-free central audit log.
- Signing and provenance: desktop bundles get GitHub build
  provenance attestation in CI; every tag builds and checks
  an SBOM artifact. Still unsigned and not notarized;
  attestation proves workflow origin, not safety.
- Minor: splash viewport, settings spacing on the token
  scale, except-pass lint policy with a frozen baseline that
  only moves down. Property tests for path confinement and
  the approval parser; browser E2E covers the MCP card and
  stale-token handling.

## v0.10.1

Label stays PARTIAL. Deep recursive audit fix-all: one shell,
one tooltip, one icon language, honest CLI/TUI. Residual,
unproven on hardware: physical Windows reaudit, mic and
speaker ear gate, real Mac and Gatekeeper, SmartScreen and
code signing, browser Go.

- One tooltip layer on every surface (editor/workspace local
  layers and CSS pseudo-tooltips removed); every icon has a
  short mouseover and keyboard-focus tooltip, send/start/stop
  included. No native title tooltips on controls; locked
  controls explain themselves via aria-disabled plus tooltip.
- Fleet icon is a formation, not a saucer; send is a hull with
  a launch chevron, not a generic arrow. Refresh, close, run
  and stop each have one path and one meaning.
- Proof pages share the app header (53px, logo, status,
  version, About, theme picker in one place), one navigation
  per context, tagline lives in About, one density and token
  owner. Embedded proof no longer stacks header in header.
- Composer: attach is a real keyboard button (Stop no longer
  opens the file picker), textarea auto-grows, Enter sends,
  Ctrl+Enter builds with approval, Shift+Enter newline,
  send and stop share one 38px slot, attachments added while
  streaming survive, mic label follows state.
- CLI/TUI/inline: build mode never claims read-only, queued
  work is labelled not running, one prompt, no ANSI when
  piped, one status vocabulary, one mode list from the core
  enum, version from one source, help points at real docs.

## v0.10.0

Label stays PARTIAL. Residual, unproven on hardware: physical
Windows reaudit of this batch, mic and speaker ear gate, real
Mac install and Gatekeeper, SmartScreen and code signing.

- MCP, one door: a single MCP card in Settings lists the
  built-in evidence server (read-only) beside custom servers
  you add over stdio or HTTP. Test connects and runs
  `tools/list` only, then shows the tool names it found. The
  UI never sends `tools/call`; tools run only through the
  agent behind the existing approval gate. Toggle a server
  off to keep its config without connecting; remove deletes
  the entry. A stdio command runs on your machine with your
  permissions, so add only commands you would run yourself.
- Companion chips: starter chips on an empty chat and
  follow-up chips under a reply. One tap puts the chip text
  in the composer to edit and send; typing is never blocked
  or replaced.
- Ask about this page: one button in the browser drawer puts
  the page title, URL, and screenshot status into the
  composer as structured context. Page text and pixels are
  not pasted into chat. Read only: no click, no form submit,
  no use of your logins.
- Voice state pill: Listening, Thinking, or Speaking is always
  visible while voice is on, so a silent wait is never a
  mystery state. Barge-in stays AEC-first (echo cancellation,
  noise suppression, gain control requested, applied settings
  reported honestly, plain-audio fallback only when the
  browser rejects the constraints).
- Proof, one review door, now with a pending-count badge on
  the rail. The review list, approve, and send-back reuse the
  existing approval cards and decision endpoint; no second
  approval system was added.
- Docs: README first-minute section, USAGE walkthroughs for
  the MCP card, chips, Ask about this page, and the voice
  pill, and an INNOVATIONS update with the next shortlist,
  its measured gates, and what was rejected and why.

## v0.9.9

- Innovation batch, no race / no duplicate components
  (20 Dec, Rangga): every item strengthens an existing
  component with one owner.
- Review surface one door in Proof: GET /api/review
  aggregates existing approval cards, history and
  discuss handoffs by intent with commands, test
  evidence and a snapshot hash; approve/send-back reuse
  the existing decision endpoint. Workspace diff stays
  null with reason (no read-side helper; git is behind
  the approval-gated terminal).
- Browser takeover human input in the same drawer and
  CDP session: screenshot click (ratio-scaled), type box
  and allowlisted keys while takeover; input owner is
  exclusive (agent refused during takeover, human
  refused before it); human content is never logged
  (counts only); resume continues the same page.
- Barge-in AEC-first: getUserMedia echoCancellation /
  noiseSuppression / autoGainControl with honest
  applied-settings reporting and plain-audio fallback
  only on overconstraint; monotonic turn_id tags VAD
  chunks and barge-in, stale frames drop whole,
  heard_chars marker records how much was heard.
- Memory provenance (experimental, default OFF):
  write-time source/version/validity/relation on the
  existing MemoryFTS table, explain chain route; off
  stores nothing extra and keeps the old shape.
- Plan annotation (experimental, default OFF): approval
  cards carrying a plan freeze lines + hash, per-line
  comments return structured feedback with a new plan
  version hash; approving records the annotation hash.
- Label stays PARTIAL: physical Windows reaudit, mic /
  ear gate, Mac, signing unproven.

## v0.9.8

- Browser panel mechanism un-swapped (20 Dec, Rangga): the
  left floating rail is the bridge/menu with tooltips on
  every icon; the browser panel slides in from the right
  and pushes the chat area aside on desktop (no scrim,
  chat stays usable), overlays on small screens, drag-
  resizes by its left edge (width persisted, double-click
  resets), and its session is persistent: closing the
  panel keeps browser, page and history alive, reopening
  re-reads live state and screenshot. Back/forward/reload
  added. Duplicate 'MotherShip surfaces' nav removed from
  the drawer (reaudit v0.9.7 a11y minor).
- Global tooltip layer: CSS pseudo tooltips were clipped
  by the rail overflow, so every [data-tip] now renders
  in one fixed side-aware layer (rail right, header below,
  drawer left), hover-delayed, focus-instant, Esc/scroll
  dismisses, aria-describedby wired.
- Logo never breaks: autoplay rejection no longer swaps
  the animated WebM for a static img (retry on first
  gesture); img fallback chain theme asset -> root logo
  -> styled wordmark, never a broken glyph.
- Browser Go reliability: navigate waits on
  Page.loadEventFired with short evaluate timeouts
  instead of polling a destroyed execution context;
  dropped CDP sockets reattach to the same session.
- Mic never dead-clicks: with voice control OFF the mic
  lands on the exact Settings toggle, highlighted.
- Innovation: Ctrl/Cmd+K command palette jumps anywhere
  in the shell keyboard-only; browser history controls;
  persistent drawer width/session restore.
- Label stays PARTIAL: mic/speaker ear gate, physical
  Mac/Gatekeeper, SmartScreen/signing, and physical
  Windows reaudit of this commit remain unproven.

## v0.9.7

- Floating sidepanel, one shell (20 Dec, Rangga): the sidebar
  is a minimal retractable panel floating beside the shell,
  the bridge between Work and Proof. Proof surfaces now open
  inside the shell in a proof frame (chat, status and token
  stay alive; Expand opens the full page; hrefs remain the
  no-JS fallback), instead of jumping pages like switching
  apps. Proof surfaces carry the same floating rail injected
  by theme.js (Work + Proof, collapse persisted; editor keeps
  its IDE rail, the proof frame gets no duplicate).
- Theme readability (20 Dec, Rangga screenshots): Daylight
  Manifest was unreadable and the logo vanished on Daylight
  and Black Monogram. Root cause was body.app-shell
  redefining panel/line/ink tokens with dark literals in
  styles.css, so Daylight dark text sat on dark cards.
  Tokens now come from theme.css only, every theme defines
  ink/highlight tokens, hardcoded dark panel backgrounds in
  styles/editor/workspace follow the theme, and the header
  logo swaps black monogram on Daylight, white monogram on
  Black Monogram, animated dot-pixel webm elsewhere.

- Browser control Windows reaudit fixes (20 Dec): Chrome/
  Edge/Brave installed off-PATH are now discovered by
  install path (Program Files, LocalAppData, registry App
  Paths), same as the desktop shell; launch uses an
  explicit free loopback CDP port polled via /json/version
  with a browser log tail on failure, instead of
  --remote-debugging-port=0 + DevToolsActivePort which
  never completed on the reaudit machine; a stale tab
  token after server restart drops the Connected badge on
  the first 401, and same-tab relaunch via #token=
  hashchange reconnects with the fresh token.

Composer anti-slop follow-up (Rangga screenshot, 19 Dec night);
v0.9.6 tag and assets are not moved.

- Attach, Send, Remember, Discuss, Create Wingman, Propose
  change and Revert are icon buttons with tooltips, senada
  with mic/stop/run: one 38px square, one radius, sr-only
  labels kept. No wide text buttons inside composer rows.
- Composer controls are an aligned grid: Model wider,
  Effort/Mode equal, attach/stop icon squares, lane badge
  same control height; labels above fields, one rhythm.
- Composer fields flex with min-width 0 so inputs, selects
  and icon actions never push each other out of alignment;
  mobile keeps 42px touch targets and hides the lane badge.
- Reaudit v0.9.6 residuals: theme picker now reachable on
  every surface (injected compact select where a page had
  none; app Settings and workspace dropdown unchanged),
  meter heading matches its title (Routing & Meter), and
  decision-form submits (approval card, persona, artifact,
  goal, idea, feed prompt, publish, connector) are icon
  buttons with tooltips over aligned full-width fields.
  Wizard and approve/deny stay text: risky actions explicit.
- Live-chat reaudit fixes (20 Dec): code identifiers
  (TestCase, assertTrue, self.assertTrue, HelloWorld) and
  ordinary prose ("A man, a plan, a canal: Panama") are no
  longer eaten by bare-entropy/chunk/CSV redaction passes,
  so generated code copy-pastes clean; labelled and
  vendor-shaped secrets inside code fences still redact.
  Service worker cache name now carries the product
  version, registration bypasses the HTTP cache and updates
  immediately, and an open tab reloads once when a new
  shell takes control, so a server restart cannot leave a
  stale UI. Composer is fixed at the bottom of a
  viewport-height chat card; the log scrolls inside it and
  pins to the bottom while streaming unless scrolled up.

- Chat experience (20 Dec): replies render real markdown
  (headings, lists, tables, blockquotes, links http/https
  only) built as DOM nodes, never innerHTML from model
  text, so script/onerror/javascript: payloads stay inert
  text. Fenced code gets a language header and a Copy
  button; a copy-answer button appears when the reply
  lands. Provider reasoning (reasoning_content/reasoning/
  thinking deltas or <think> tags, split-chunk safe) now
  streams as separate thought events through the same
  redaction holdback, shown in a collapsible Thoughts
  panel the reader can open or hide mid-stream (choice
  persisted; no reasoning from the provider means no
  panel, nothing invented; thoughts never enter history
  or voice). Redaction release threshold drops 1024 to
  384 chars (256-char safety tail unchanged) so long
  replies start visibly sooner; the UI reveals chunks
  with adaptive smoothing, a live Thinking/Streaming
  elapsed status, and a one-line proof (full detail on
  hover). Short answers still arrive at stream end: the
  vault secret-echo gate buffers before first release.

## v0.9.6

Reaudit 0c098d2 follow-up, new immutable release; v0.9.5 tag
and assets are not moved.

- Embedded Workspace IDE actually displays: the app server
  sends `X-Frame-Options: SAMEORIGIN` plus CSP
  `frame-ancestors 'self'` instead of `DENY`, so the shell
  can frame its own editor.html while other origins cannot.
- No demo notification in the connected app: still-demo
  badges hide once connected (recorded/sample surfaces keep
  honest copy in their hint text); demo labels remain only
  for the file-opened, not-connected state.
- Theme picker parity: Settings in the app shell offers the
  same five themes as the workspace dropdown.
- Focus ring unified at 2px accent, 2px offset across app,
  editor, workspace and inspector; Memory Inspector copy
  drift fixed.
- Still PARTIAL, not stable: physical mic/speaker, real-Mac
  install and signing remain unverified residuals.

## v0.9.5

- CI fix for v0.9.4, shipped as a new immutable release
  instead of moving the v0.9.4 tag or replacing its assets:
  `get.ps1` ships CRLF again (a version-bump rewrite had
  made it LF-only, so `package_check` failed in a fresh git
  checkout), and the home-contract tests compare paths
  OS-correctly on Windows. Regression tests now pin both.

## v0.9.4

Combined reaudit fixes (external Windows reaudit of v0.9.3,
plus the app-shell follow-up). Releases are immutable from
here: fixes ship as a new version, tags are not moved.

- `--test-cmd` accepts Windows backslash and quoted paths;
  a missing test executable is a human error, not a traceback.
- One home contract everywhere: `NEUGI_MOTHERSHIP_HOME`
  canonical, legacy `NEUGI_HOME` honoured at lower priority,
  across app, settings, installer, and desktop launcher.
- "Measured, not promised" provenance documented in
  `docs/MEASURED.md`: recorded run, limits, and how to run
  the analogous check on your own codebase.
- The local app server owns its port exclusively on Windows
  (`SO_EXCLUSIVEADDRUSE`); a second instance on a live port
  fails with a plain message instead of hijacking requests.
  Browser-aborted connections no longer spam tracebacks.
- Mic click gives instant feedback and a visible recording
  state; start failures surface as a toast, never silence.
- App shell: retractable sidebar, 80% density, icon actions
  with tooltips, Workspace IDE embedded inside the shell,
  one-language TUI where `q` quits.
- Still unsigned: SmartScreen/Gatekeeper warnings remain,
  with per-OS steps in `docs/INSTALL.md`. Physical mic,
  speaker ear gate, and real-Mac install remain unverified
  residuals, not hidden.

## v0.9.3

- One-line install for Linux, macOS, and Windows: pinned release
  archive, SHA-256 verification, per-user install, doctor, and an
  offline smoke test. Idempotent re-runs, rollback checkpoint,
  uninstall that keeps your data.
- Whole-codebase Savant requests with evidence-gated memory:
  1,071,526 prompt tokens in a single request in the recorded
  self-audit demo.
- Wingman persistent lanes and Drone one-shot background tasks with
  activity, progress, approvals, and kill switches.
- BYOK per lane with keys in a local vault; Savant remains the
  default brain.
- Voice in and out with local speech models and barge-in.
- Floating drawer interface for activity, approvals, and browser,
  compact on mobile.

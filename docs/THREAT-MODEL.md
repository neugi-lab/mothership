# Threat Model

Status: written against v0.10.21. This document states what MotherShip defends, what it
does not, and where the residual risk sits. A control is only
listed as present if it exists in the code at that version;
anything planned is labelled planned. If this document and the
code disagree, the code wins and this document is the bug.

## Assets

1. **Vault secrets** (`vault.json` + `vault.key` in the
   MotherShip home): provider API keys (Savant, BYOK), connector
   keys. Disclosure means spending and impersonation at the
   provider, under the user's account.
2. **Workspace content**: the user's code and documents. The
   agent reads it, sends redacted parts to a model provider, and
   edits it under approval. Disclosure and silent modification
   are both losses.
3. **Human-authority key** (`~/.neugi/human-authority.key` or
   env): mints the approval stamps that gate writes, secret use,
   settings, and connector activation. Whoever holds it can
   forge "the human approved this".
4. **Local app token**: per-run bearer token for the loopback app
   server. Whoever holds it while the app runs can drive the
   full local API as the user.
5. **Connector reach**: enabled connectors can read/write/send at
   third-party services with the user's credentials. Scope creep
   here is an asset loss at the third party, not on this disk.
6. **Audit logs** (hash-chained JSONL): the evidence trail for
   egress and approvals. Tampering hides 1-5 after the fact.
7. **The machine itself**: executed test/tool commands run with
   the user's uid unless sandboxed (see Sandbox per OS).

## Adversaries

- **A1. Prompt injection / untrusted content**: text in the
  workspace, web pages, connector responses, or MCP tool output
  trying to steer the agent (exfiltrate, run commands, widen
  scopes). This is the primary adversary the design is built
  around.
- **A2. Malicious or compromised connector / provider endpoint**:
  a custom connector spec, MCP server, or BYOK endpoint that
  echoes secrets back, redirects egress, or returns hostile
  payloads.
- **A3. Local network / web attacker**: another device on the LAN,
  or a web page in the user's browser, trying to reach the
  loopback app (DNS rebinding, CSRF, port scanning).
- **A4. Offline copy attacker**: someone who obtains a copy of
  the MotherShip home directory without the running machine:
  backup, cloud sync folder, stolen disk image, shared folder,
  another local account with loose ACLs.
- **A5. Same-user malware**: arbitrary code already running as
  the user's OS account. **Out of scope as a defended boundary**
  (see Non-goals); several controls below only raise its cost.
- **A6. Supply-chain attacker**: tampered release archive,
  installer, or dependency. Partially addressed (checksums),
  not solved (unsigned builds).

## Trust boundaries

```
 user (human stamps, approval taps)
   |
   v
 [ MotherShip process ]----redacted prompts----> [ model provider ]
   |   ^        |            (Savant / BYOK / Kilo fallback)
   |   |        |
   |   |        +----gated secret injection----> [ connectors /
   |   |                                          MCP / web ]
   |   |
   |   +---- loopback HTTP + per-run token ---- [ browser UI ]
   |
   +---- reads/writes (approval-gated) -------- [ workspace ]
   |
   +---- executes test/tool commands ---------- [ sandbox or
   |                                              policy-only ]
   +---- vault.json / vault.key / audit ------- [ home dir ]
```

Every arrow crossing out of the MotherShip process is a boundary:
provider, connectors, browser UI, workspace, executed code, and
the home directory at rest. The sections below walk each one.

## Boundary: model provider

- Default brain is SubQ Savant with the user's own key; BYOK
  drives chat only to an allowlisted OpenAI-compatible host with
  the key in the vault; Kilo keyless is a labelled fallback whose
  prompts leave the machine to a third party under that
  provider's logging terms. Choosing an incomplete BYOK config
  blocks live runs instead of silently falling back to Savant.
- Secret-shaped text is redacted before model requests
  (`secret_scan.py`, Snap reflex layer). Redaction is pattern
  based: a secret in an unrecognised format, split across
  chunks, or embedded in a binary file can pass. It is a
  seatbelt, not a proof.
- **Residual (images)**: Savant accepts image input natively and
  raw image pixels are not text-redacted. A screenshot containing
  a secret sends that secret in pixels. Mitigation today is
  procedural (transcribe and redact first, or explicit approval);
  there is no OCR redaction gate in code.
- The provider itself is trusted with whatever is sent: prompts,
  redacted workspace excerpts, images. MotherShip cannot verify
  provider retention or training use; that is governed by the
  provider's terms and the user's choice of provider. Local-model
  mode is a privacy opt-in label, not a wired live brain today,
  and the settings card says so.

## Boundary: connectors and MCP

- Custom connectors (OpenAPI / MCP descriptor / docs text) start
  quarantined. Activation requires a scoped human stamp bound by
  hash to the exact operations, hosts, and scopes that were
  tested against a mock transport; the egress host is derived
  from the built request URL, never trusted from the mock.
- Egress is fail-closed: no hosts means no test and no activation
  unless a human declares `egress_none`. Private, loopback,
  link-local, metadata, and single-label hosts, and plain `http`,
  are refused unless a human stamp records the override. This is
  the SSRF defence. The Python HTTP legs are DNS-pinned: the
  connector runtime, MCP HTTP client and web research resolve
  once, refuse the whole lookup when any answer is non-public
  (poison rule), and connect to a validated address with TLS
  SNI, Host header and certificate verification naming the
  original host; the shared urllib owner
  (`mothership_http_transport`, provider/BYOK/Snap/OAuth/
  download/loopback-CDP legs) now pins the same way, refuses
  redirects on credential legs, and re-resolves, re-validates
  and re-pins every download redirect hop while stripping
  Authorization/Cookie cross-origin and refusing https-to-http
  downgrades. Nothing on those legs re-resolves between check
  and connect, so a rebinding flip cannot move the connection.
  Fake-IP TUN answers (198.18.0.0/15) fail closed without
  explicit consent on every pinned Python leg. Consent is
  per host, never global: the `fake_ip_hosts` setting or a
  one-run `--allow-fake-ip-host HOST` CLI flag registers an
  exact-hostname allowlist with the transport owner, and
  chat/discuss/fix/Frigate/BYOK/channel/MCP-OAuth/connector/
  MCP-HTTP/update/download legs all consult that one list,
  https only. A consented host whose resolution mixes in a
  private/loopback/metadata answer is still refused whole
  (rebinding shape), and TLS hostname verification still
  pins identity, so a credential cannot land on a server
  that is not the consented host. Browser
  page-egress (M4, opt-in, born OFF) has two enforcing
  modes. `deny_list` (stage A) is resolve-and-block, not
  pinning: Chromium re-resolves at connect, so a TTL-0 flip
  or a differing Chromium DoH answer can still rebind a
  page request. `pinned` (stage B) launches Chromium behind
  a loopback CONNECT proxy owned by the same transport
  module: the browser sends the original hostname, the
  proxy resolves it exactly once through the same poison
  rule (any private/metadata/non-public answer refuses the
  lookup before any connect), connects to a validated
  address, and relays raw bytes so TLS SNI/Host/certificate
  keep naming the original host end-to-end. Plain-http
  absolute-URI requests are forwarded in origin form with
  the original Host and Proxy-* headers stripped; loopback
  destinations are refused at the proxy and forced through
  it (`--proxy-bypass-list=<-loopback>`), QUIC/HTTP3 and
  non-proxied WebRTC UDP are disabled at launch, and
  WebSocket/service-worker egress traverses the proxy (and
  is pinned) even though Fetch cannot pause it for deny
  rules. Fake-IP TUN answers keep the stage A treatment in
  the browser modes (synthesized-public; mixed with a
  private answer they still poison). Fail closed: a dead
  proxy has no direct fallback in Chromium, pinned refuses
  attach mode and toggling into pinned on a browser
  launched without the proxy, and a proxy that cannot start
  refuses the launch. Residuals, stated plainly: pinned is
  opt-in and launch-only (local-dev pages do not load in
  it), deny rules still judge only what Fetch pauses, the
  proxy is reachable by same-user local processes (A5;
  through it they reach strictly less than directly), and
  physical Windows/macOS Chromium behaviour of the launch
  flags is unproven. The Python pin alone must not be
  described as covering Chromium page egress; only pinned
  mode does.
- Scope inference has a deterministic floor from operation
  name/path (delete/send/pay and friends). Untrusted hints such
  as `readOnlyHint` or a GET method can raise the floor, never
  lower it. `public` and `irreversible` are never grantable
  connector scopes.
- Secret use is gated in one place (`ConnectorCatalog.use_secret`,
  and direct `Vault.use` checks the same catalog state): connector
  enabled, scope granted, host allowlisted, purpose from a closed
  enum bound to the scope it needs. The callback receives a
  `SecretHandle`, not the raw secret; the vault injects the
  credential into one request for the gated host. Callback
  results and exceptions are checked for the secret in raw,
  encoded, split, reversed, homoglyph, and double-encoded forms
  before they propagate.
- **Residuals**: arbitrary transforms of an echoed secret (XOR,
  Caesar, custom alphabets, gap-4-plus separators) are not
  detectable by any finite variant list. Same-process
  introspection (closure cells, reading `vault.key`) defeats the
  handle; that is the same-user boundary, A5. A connector the
  user legitimately enables with send scope can send what its
  scope allows; the gate bounds scope, it does not judge intent.

## Boundary: workspace

- Workspace files are untrusted input (A1): instructions inside
  repo files, READMEs, or fetched pages are data, never commands.
  Writes, shell commands, and irreversible actions require
  approval bound by hash to the exact change, so injected text
  cannot widen an approved diff after the fact.
- Path handling rejects absolute paths, `..` traversal, and
  symlink escapes in the sandbox executor; the vault key and
  authority key must be regular files (a planted FIFO or symlink
  is refused, not followed).
- **Residual**: approval quality depends on the human reading the
  diff. A large or obfuscated approved change is approved. The
  hash binding proves the change is the one shown, not that it is
  safe.

## Boundary: vault at rest

- Entries are encrypted with an HMAC-CTR keystream and
  encrypt-then-MAC, separate subkeys for encryption and MAC, the
  MAC bound to entry name and status: a copied or renamed entry
  does not verify, and tampered ciphertext fails the tag.
- **Windows**: `vault.key` is a DPAPI envelope
  (`dpapi1:<base64>`, `CryptProtectData`, current-user scope,
  never machine scope). Copying `vault.json` + `vault.key` to
  another machine or Windows user no longer opens the vault
  (A4). Legacy plaintext key files stay readable and are
  upgraded in place on first read (atomic replace, audit-logged;
  a failed upgrade leaves the legacy file readable rather than
  bricking the vault, and logs the failure). Creating a new key
  on Windows is fail-closed: if DPAPI is unavailable, nothing is
  written, never a silent plaintext downgrade.
- **Linux/macOS**: `vault.key` remains a plaintext file, mode
  0600 enforced on every read (broader modes are refused). There
  is no stdlib binding for macOS Keychain or Linux libsecret,
  and a ctypes binding needs code-signing identity (Keychain
  ACLs) and D-Bus session handling this build does not have.
  This is a documented residual, not OS-keychain protection:
  A4 with a copy of the home directory can open the vault on
  POSIX. Planned, not present: Keychain on macOS, libsecret on
  Linux, behind the same envelope seam.
- **Residuals on every OS**: DPAPI and mode 0600 both yield to
  A5 (same-user code can call `CryptUnprotectData` or read the
  0600 file). DPAPI current-user scope also means a lost Windows
  profile makes the vault unrecoverable; keys must be re-entered
  from the provider. There is no export/backup of vault secrets,
  by design. The fixed DPAPI entropy string is domain separation
  from the source tree, not a secret.
- **Proof status (stated without overclaim)**: DPAPI logic
  (envelope format, migration, fail-closed create) is
  unit-tested with a mocked seam on non-Windows. The real
  `CryptProtectData` roundtrip test only runs on Windows
  (`tests/test_vault_dpapi.py`, `RealDpapiWindows`, skipped
  elsewhere), and the Windows CI suite runs it there; the
  physical Windows reaudit of the app batch is closed, but
  that reaudit record does not explicitly name the DPAPI
  roundtrip, so this document does not claim a physical-
  hardware DPAPI proof from it. Label: implemented, CI-run on
  Windows, physical-hardware roundtrip not explicitly
  recorded. Do not upgrade that label without a named run.

## Boundary: local app token and browser UI

- The app server binds 127.0.0.1 only and refuses non-loopback
  binds. The Host header must be loopback (DNS-rebinding
  defence, A3) and any Origin must be same-origin loopback
  (CSRF defence). API calls need the per-run token
  (`secrets.token_urlsafe(32)`, compared in constant time); the
  token is never written to disk.
- Handoff: the launcher passes a single-use connect code
  (20 s on the auto-open desktop path, minted only at
  handoff after the server answers and a browser is found;
  120 s on printed manual links, `secrets.token_urlsafe(24)`,
  only its sha256 kept server-side) once in the URL fragment
  (`#connect=...`). Fragments are not sent to the server or
  written to server logs; the UI scrubs the address bar with
  `history.replaceState` at parse time, before exchanging
  the code for the token over loopback
  (`POST /api/connect/exchange`), and moves the token to tab
  `sessionStorage`. A matching code is burned on first
  exchange, so replay and expired codes are refused with
  one identical message. Minting supersedes the previous
  unused code for the same purpose (app/editor), so a
  relaunch kills the code sitting in an old terminal
  scrollback or browser argv; the auto-open path mints no
  editor code at all. Failed exchanges are budgeted
  (10 failures in 60 s arm a 10 s lockout that burns
  nothing, does not extend under hammering, and that the
  UI retries after), and mint / exchange / replay /
  refusal land in the audit event ring and Proof
  (`connect_audit`) with purpose, ttl, age and outcome
  only, never the code or its digest. The exchange also
  requires a same-origin loopback `Origin` header: that
  stops drive-by web pages and header-less local scripts
  using it as an oracle, and it is explicitly not same-uid
  protection, because a local process can forge any Origin
  or User-Agent. The token itself never enters a browser
  command line and is never printed to the launcher
  terminal; the manual paste field in Settings still
  accepts a token a human holds.
- **Residual (argv, narrowed)**: in app-mode launch the
  fragment URL is part of the browser command line
  (`--app=http://127.0.0.1:<port>/app.html#connect=...`).
  Process command lines are visible to other processes: on
  Linux `/proc/<pid>/cmdline` is world-readable by default
  (unless `hidepid` is set), on macOS `ps` shows other
  users' arguments, and on Windows the command line is
  readable by same-user and elevated processes. What leaks
  now is only the connect code: a local attacker who reads
  it inside its window (20 s auto-open, 120 s manual) and
  wins the race to exchange it before the real UI holds
  the full local API token until the app exits, and the
  real UI then fails to connect (its code is already
  burned), which makes the theft visible, as does the
  `connect.exchanged` audit event with the code's age at
  exchange. Other same-uid reads of the same value exist:
  the printed manual link in terminal scrollback, and
  browser session-restore/profile files under the desktop
  profile if the browser persists the fragment URL before
  the UI scrubs it. Guessing is not a path (192-bit code,
  failure lockout on top). After exchange, supersede or
  expiry the copied value is worthless. This narrows R3
  from "token readable for the whole run" to a short race
  window; it does not close it against a same-uid attacker
  already watching process creation, and fundamentally
  cannot while the code travels through argv, a terminal,
  or a browser profile that the same uid can read. Closing
  it needs a protected OS IPC channel (for example a
  per-user named pipe / unix socket with peer-credential
  checks feeding the webview without a URL), which is not
  shipped; the Tauri shell today navigates to the same
  connect-code URL it reads from the server child's stdout
  pipe.
- `sessionStorage` is per-tab and cleared with the tab, but any
  script running in the app origin can read it; the CSP on app
  pages is the control that keeps foreign script out of that
  origin. A stored-XSS bug in the UI would therefore be a token
  theft, which is why UI output encoding is security-critical.

## Boundary: controlled browser (experimental)

- Browser control is born OFF. When enabled and started, with
  no `NEUGI_BROWSER_CDP_URL` MotherShip launches a local
  Chromium headless with an isolated profile under the app
  home and CDP bound to loopback; with the variable set it
  attaches to the user's own loopback CDP endpoint and never
  kills that browser. Page content is untrusted data (A1),
  external actions ask approval, and human takeover pauses
  the agent on every tab.
- **Chromium sandbox first, labelled fallback**: the launched
  Chromium starts with its renderer sandbox on. `--no-sandbox`
  is a fallback earned only by proof: two sandboxed launches
  exit before CDP answers (the root/container shape); a
  sandboxed process that is merely slow never triggers it.
  The browser status carries the honest label
  (`chromium-sandbox`, `no-sandbox-fallback (...; renderer
  sandbox OFF)`, or unknown for an attached endpoint). In the
  fallback state a renderer exploit in a hostile page runs
  with the user's uid, bounded only by the isolated profile
  and MotherShip's approval/egress gates, which do not
  contain native code: treat that state as same-user code
  execution surface and do not sign into sensitive accounts
  in it. Physical proof on each OS is still outstanding.

## Sandbox per OS (executed code)

Executed test/tool commands are the sharpest edge: approved code
still runs as somebody. Honest per-OS state:

| OS | Isolation today | Label shown |
|---|---|---|
| Linux with bubblewrap + userns | user/pid/net/ipc/uts/cgroup namespaces, uid 65534 inside, caps dropped, only sandbox dirs bind-mounted, empty `/proc`, cleared env, no network | `bwrap` (probed, not assumed) |
| Linux without bubblewrap | network namespace via `unshare` when that probe passes; otherwise env scrub + rlimits + argv policy only | `policy-only` (same-uid residual in full) |
| macOS | `sandbox-exec` deny-default profile (sandbox dirs read-write, system dirs read-only, network denied), gated by a runtime probe that must allow a write inside and refuse one outside; env scrub + rlimits + argv policy also apply | `sandbox-exec (deny-default profile, no network; same user)` when the probe passes, else `policy-only` |
| Windows (`auto`) | Job Object via ctypes (kill-on-close, active-process and per-process memory limits; timeout terminates the whole tree). NOT AppContainer: same Windows user, host filesystem open, assignment just after spawn | `job-object (not AppContainer; same-user filesystem residual)` when the probe passes, else `policy-only` |
| Windows (`isolation="appcontainer"`, explicit only) | AppContainer profile/SID + SECURITY_CAPABILITIES with no network capability, CreateProcessW/STARTUPINFOEX, sandbox dirs ACL-granted to the container SID via icacls, plus Job Object; any step failing refuses the launch | `appcontainer (...; PARTIAL, unproven on physical Windows)` when the probe passes, else refused (fail closed) |

- The bubblewrap probe runs a real minimal sandbox and checks the
  uid inside; a present binary is not treated as proof. The
  sandbox-exec and Job Object backends are likewise probe-gated.
  Where isolation is unavailable the run is labelled policy-only
  or refused per policy, never silently claimed isolated. A
  required backend (`isolation=bwrap|sandbox-exec|job-object|appcontainer`)
  on the wrong platform or with a failing probe refuses to run
  (fail closed); it never substitutes another backend silently.
- **PARTIAL, split by OS**: macOS `sandbox-exec` and Windows
  Job Object are implemented and unit-tested (profile shape,
  limit struct, selection, fail-closed refusal) and their
  runtime probes gate `auto` on the real host. Neither is
  claimed proven on physical hardware here: the closed
  physical Windows reaudit covered the app batch and does not
  by itself prove the Job Object backend, and no physical Mac
  run is recorded at all. Treat both as unproven until a
  named physical run passes; Windows additionally stays
  same-user with the filesystem open even when the probe
  passes (containment, not AppContainer). AppContainer is
  implemented as an explicit mode only (profile/SID/
  capabilities/attribute-list/CreateProcessW sequence and
  quoting unit-tested on Linux with injected fake DLLs,
  which proves logic, not containment); `auto` stays Job
  Object until a named physical Windows run proves the
  container actually refuses home reads and network.
- **Residuals**: policy-only execution is same-uid execution: the
  command can read mode-0600 files (vault key on POSIX, authority
  key), write outside the repo, and signal same-uid processes.
  Bubblewrap is namespace isolation on a shared kernel, not a VM;
  a kernel or bubblewrap escape is out of scope. On macOS the
  profile still runs as the same user (kernel file/network
  refusal outside the profile, not a separate uid). On Windows
  a Job Object is resource/process-tree containment only:
  approving a test command there is still approving same-user
  code execution with the filesystem open in `auto` mode;
  the explicit AppContainer mode is present but PARTIAL
  (unproven on physical Windows, ACL grants persist for
  the stable per-sandbox profile SID, inheritable-handle
  surface beyond the std handles is not yet audited
  physically). Egress from sandboxed code is denied by
  the backends above; where a caller explicitly allows egress,
  `check_egress_host` is the fail-closed allowlist decision
  (private/loopback answers refused unless explicitly allowed
  and allowlisted) and the caller must pin the validated
  address, since check-then-connect can rebind. Fake-IP TUN
  networks (198.18.0.0/15 synthesized answers) need the
  separate explicit `allow_fake_ip` consent, mirroring web
  research: it covers allowlisted hostnames only, a literal
  fake-IP host stays refused, and loopback, metadata and
  other private answers stay refused in both modes. Without
  that consent the default is deny, so on a fake-IP network
  egress fails closed until a human opts in.

## Privacy audit (what leaves the machine)

- **Model provider**: redacted prompts and workspace excerpts,
  plus raw images (see provider boundary). Only to the configured
  provider; BYOK hosts are allowlisted.
- **Connectors/MCP**: only gated requests to allowlisted hosts,
  egress-audited by connector + host + purpose, never the secret
  itself. Audit logs stay local.
- **Web research**: keyless search/research queries leave the
  machine to public search APIs when the user runs research and
  the setting is on. Queries can reveal intent; there is no
  query anonymisation.
- **Voice**: listening is local SWARAI ASR Nano after the
  explicit ASR download (the only voice download; models are
  not in the repo and never download silently). Spoken replies
  use the browser/OS speech fallback today: the local SWARAI
  Nano TTS voice pack is not distributed with MotherShip and
  has no download command, so local TTS speaks only where
  that pack was installed by hand. The browser
  speech-recognition/synthesis fallback may send audio to the
  browser vendor and is labelled as a fallback in settings.
- **Telemetry**: none found in the repo at this version (no
  analytics, crash-reporting, or phone-home code). If telemetry
  is ever added it must be opt-in and listed here first.
- **Downloads**: installer fetches the pinned release archive and
  verifies its SHA-256 and every installed file. Builds are
  unsigned and not notarized, so SmartScreen/Gatekeeper warnings
  are expected and the OS cannot verify the publisher; the
  checksum pins integrity against the published hash, not
  authenticity against a compromised release channel (A6).

## Human authority and audit

- Approval stamps are HMACs under the authority key, bound to
  scope + target + payload hash, single-use (spent nonces are
  persisted). A stamp minted for one setting/connector/key cannot
  be replayed against another.
- The authority key file is mode-0600-checked like the vault key
  and has the same POSIX residual: A4/A5 with the file can forge
  approvals. It is not DPAPI-protected yet; moving it behind the
  same envelope seam is planned, not present.
- Audit logs are hash-chained, so casual edits are detectable.
  A same-user attacker who rewrites the whole chain from genesis
  is not detectable locally; there is no external anchoring.

## Non-goals

- Defending against malware already running as the user's OS
  account (A5), a compromised kernel/OS, physical access to an
  unlocked machine, or a malicious provider the user configured.
- Protecting secrets the user pastes into chat, terminals, or
  other tools outside MotherShip.
- Judging whether an approved change or an in-scope connector
  action is wise. The gates prove identity, scope, and exactness;
  intent stays with the human.

## Residual summary

| # | Residual | Adversary | Status |
|---|---|---|---|
| R1 | POSIX `vault.key` plaintext 0600; home-dir copy opens vault | A4 | documented; Keychain/libsecret planned |
| R2 | DPAPI roundtrip: CI-run on Windows, physical-hardware run not explicitly recorded | n/a | implemented; do not claim physical proof without a named run |
| R3 | Single-use connect code in browser argv (20 s auto-open, minted at handoff / 120 s manual race window); token never in argv/terminal | A3/A5 local | narrowed by one-time exchange, supersede-on-relaunch, failure lockout, Origin-required exchange and mint/exchange/replay audit; same-uid race residual documented, needs protected OS IPC to close |
| R4a | macOS sandbox-exec implemented, probe-gated, no physical Mac run recorded | A1 via approved commands | PARTIAL, documented |
| R4b | Windows Job Object (`auto`) probe-gated, same-user filesystem; AppContainer explicit mode implemented, logic-tested with fake DLLs, no physical Windows containment run | A1 via approved commands | PARTIAL, documented; physical Windows proof outstanding |
| R5 | Image pixels sent unredacted to provider | A1/A2 | procedural mitigation only |
| R6 | Redaction is pattern-based; novel secret formats pass | A1 | accepted, layered with vault gating |
| R7 | Echo-check cannot catch arbitrary secret transforms | A2 | accepted, handle removes raw secret |
| R8 | Authority key not OS-protected; forgeable if copied | A4/A5 | planned behind DPAPI seam |
| R9 | Unsigned builds; checksum is integrity, not authenticity | A6 | signing deferred, labelled in install docs |
| R10 | Audit chain rewritable wholesale by same-user attacker | A5 | accepted; no external anchor |
| R11 | Controlled Chromium `--no-sandbox` fallback after two sandboxed launches exit before CDP (renderer sandbox off in that labelled state, isolated profile, loopback CDP) | A1 hostile page | sandbox-first + status label shipped; physical per-OS proof outstanding |

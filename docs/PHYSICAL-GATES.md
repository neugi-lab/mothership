# Physical gates: harness and honest checklist

Label **PARTIAL** until every gate below is proven on real
hardware with a human witness. `python3 tools/physical_gates.py`
reports what the current machine can and cannot prove; it never
claims a gate passed.

| Gate | Proof required | Not proof |
| --- | --- | --- |
| Mic | Real microphone, noisy room, transcript checked by ear, barge-in stops TTS | Fixture WAV, CI |
| Ear / AEC | Real speaker + mic in one room, echo does not self-trigger, human ear verdict | Headphones, unit test |
| Mac / Gatekeeper | Real Mac, Developer ID signed + notarized + stapled, `spctl` accepted | CI macOS runner, unsigned .app |
| SmartScreen / signing | Authenticode Valid + timestamp, real Windows download, reputation noted | `signtool` on build machine only |
| AppContainer | Real Windows run inside AppContainer, escape attempts refused | Policy code review |
| sandbox-exec | Real macOS run under sandbox profile, escape attempts refused | Linux bubblewrap result |
| Live TUN + key | Owner TUN, real key, per-host fake-IP consent ON for exact host, cost cap, chat + Frigate live | Fixture fake-IP, mock provider |
| SearXNG real | User instance on loopback, `probe_searxng_local` ok, JSON format enabled | Loopback fixture |
| SCIP | Explicit `run_scip_index` by human, index file hash recorded | Binary detected on PATH |

Rules: no gate is promoted by a green suite alone; experimental
features stay born OFF with warning/disclaimer/docs/What's New
until their gate passes; spending, certificates, and public
release each need the owner's separate approval.

v7 harness: `tools/feature_evidence.py` (local CLI/import
evidence, no key), `tools/windows_reaudit_probe.py` (targeted
SQLite-cleanup reaudit on real Windows), and
`mothership_app/connect_ipc.py` (POSIX Unix-socket connect
handoff with peer-UID check; closes argv/profile exposure,
same-UID residual and Windows named pipe remain unproven).

v8 external-gate harness: `tools/external_gates_probe.py`
emits one JSON object with a `proven` flag per external
gate, `false` unless that run produced the gate's real
evidence. SearXNG is probed via `probe_searxng_local` only
when a loopback URL is named (`--searxng-url` or
`NEUGI_SEARXNG_LOCAL_URL`); no URL means no probe and no
network, and a fixture answering JSON still needs a human
to confirm it is the user's real instance. SCIP is only
detected on PATH; it runs solely under the explicit
`--run-scip` flag through `run_scip_index`, and only a
produced index with a recorded hash proves that gate.
Live TUN + key reports environment presence only
(booleans/counts, never values), makes no provider call,
and is never proven by presence alone. Nothing is
installed and no public network is touched; the only
possible socket is the loopback instance the caller named.

Measured 2026-12-21 on the owner's Hatch VM (PARTIAL
overall; physical gates above remain unproven):

- SearXNG real: official image
  `docker.io/searxng/searxng:latest`, version
  `2026.12.20-7338ddb46`, run private loopback-only at
  `127.0.0.1:8888`. MotherShip probe returned
  `proven: true`, 20 JSON results, engine `google cse`.
  Hatch egress proxy credentials rotate between sessions,
  so a long-lived container needs its upstream proxy
  credential refreshed; loopback binding does not change.
- SCIP real: `@sourcegraph/scip-python@0.6.8` installed
  locally. MotherShip explicit run produced a
  19,219,033-byte index, SHA-256
  `10b5e05de25d73c10382b8038a498231a4184dc9dbc7f74b8a117c3c9d1fd2fc`.
  The generated index is evidence, not shipped payload.
- Live fake-IP + key: `api.subq.ai` resolved to
  `198.18.176.153`; without consent MotherShip refused,
  with exact per-host consent pinned TLS succeeded.
  Live chat answered `LIVE`, model
  `subq-savant-latest`, 801 total tokens. Live Frigate
  answered `LIVE`, same model, 251 total tokens. This
  proves the fake-IP consent transport in that
  environment; it does not prove mic, ear/AEC, Mac,
  signing, AppContainer, or sandbox-exec.

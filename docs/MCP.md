# MCP servers: what is real today

MotherShip can register MCP servers (built-in read-only ones
plus custom servers you add), test them, toggle them, scope
them, and remove them from the app card in Settings. The CLI
`neugi-mothership mcp` command does not manage that registry:
its subcommands are `status`, `serve-evidence`,
`serve-evidence-http`, `scaffold`, `promote`, and `call`
(the built-in evidence server, quarantined server scaffolds,
and one approval-card tool call). There is no
CLI `mcp register` / `test` / `toggle` / `remove`: custom
servers are reviewed, tested, scoped and enabled in Settings
only, and the CLI never auto-pins them.

The evidence server (`serve-evidence` stdio,
`serve-evidence-http` loopback) serves the organism stores
read-only. `--claims <path>` selects the temporal claim
graph database (default `<organism-home>/claims.db` when
present); `--memory` and `--ledger` do the same for
`memory.db` and `outcome-ledger.jsonl`. Claims are
display-only: serving never writes claims, and no CLI
command adds them yet.

What Test does: it connects once and runs `tools/list` only,
so you see exactly which tools a server offers. Tool
descriptions are hash-pinned at approval time; a changed
description is blocked until you re-approve it.

An HTTP server that needs a bearer token takes a
`bearer_env` at add time (Settings field or the add API):
the NAME of an environment variable holding the token,
never the token itself. Only the name is stored in the
registry; the value is read from the process environment
at connect time and sent only as the `Authorization`
header to that server's URL, under the existing egress
policy (https for non-loopback, private/metadata hosts
refused, DNS answers pinned). If the variable is unset,
MotherShip refuses before sending anything. Custom servers
are still born disabled either way. There is no vault-key
picker for MCP servers yet: env-var name is the auth lane,
plus OAuth below.

Agent execution of MCP tools is wired behind approval. In
chat the model may propose one call against an enabled,
scoped, descriptor-pinned tool; MotherShip mints a
single-use approval card bound to the tool name, the
argument hash, and the pinned descriptor hash. Approving
runs that exact `tools/call` once through the registry gate
(enabled, scope, pin re-checked against a fresh listing,
per-server quota) and records the receipt in Proof.
Rejecting, expiry, replay, or a descriptor change runs
nothing. `POST /api/mcp/servers/{id}/call` on the
token-authenticated loopback API mints the same card; it
never calls the tool itself. Tool results are untrusted
data and are labelled as such. From a terminal,
`neugi-mothership mcp call --server mothership-evidence
--tool mothership_verify_citation --args '{...}'` mints the
same card and runs nothing; adding `--approve` is your
terminal verdict and runs exactly that card once (the
first-party read-only built-in is tested + pinned as that
human act; custom servers are never auto-pinned from the
CLI). Huge results are capped in the receipt and labelled
truncated with their full size. This lane is fixture-proven
against a local stdio server (tests/test_mcp_tools_call.py:
mint/approve/reject/replay/expired/tampered/unknown/
disabled/boom/huge/inject/secret/two-card matrix plus the
CLI lane) and against the standalone external fixture in
examples/mcp_fixture_server.py running as its own process
over both stdio and bearer-authenticated HTTP
(tests/test_mcp_live_provider.py: born disabled, test lists
only, mint runs nothing, approve runs exactly one call with
a Proof receipt, replay refused, unset bearer env refuses
before any request, wrong token gets 401, token value in no
stored artifact). A live third-party provider run is still
outstanding, so the label stays PARTIAL. To measure one
yourself, opt in via environment only (no key in code):
`MOTHERSHIP_MCP_LIVE_URL=https://provider.example/mcp
MOTHERSHIP_MCP_LIVE_BEARER_ENV=NAME_OF_TOKEN_ENV_VAR
python3 -m unittest tests.test_mcp_live_provider` runs
initialize + tools/list through the same registry gates;
adding `MOTHERSHIP_MCP_LIVE_TOOL`, `MOTHERSHIP_MCP_LIVE_ARGS`
(JSON object) and `MOTHERSHIP_MCP_LIVE_APPROVE=1` also runs
one approval-card tools/call. Without the URL the live test
skips and says so.

OAuth for MCP servers is built and loopback-proven: an
OAuth 2.1 authorization-code + PKCE client
(`mothership_connectors/mcp_oauth.py`) with a mode-0600 token
store, wired into the CLI as
`neugi-mothership wiring mcp-oauth-url` (prints the
authorization URL; pending PKCE state persists for 10 minutes)
and `neugi-mothership wiring mcp-oauth-complete` (exchanges
the redirect code/state; tokens are stored, never printed).
Label stays PARTIAL: loopback-proven against local fixtures,
no live third-party authorization server run yet, so treat a
first live provider as unproven until it is measured.

See docs/USAGE.md for the step-by-step card flow and
docs/THREAT-MODEL.md for the trust bounds.

## Experimental lane-E tools on the evidence server

Two tools are born absent from the built-in evidence server and
register only while their experimental setting is ON and
configured in Settings (see docs/EXPERIMENTAL-FEATURES.md):
`mothership_code_explore` (local code graph subgraph with
file:line citations, hash staleness sync, token-budgeted) and
`mothership_local_search` (private local search through your
own SearXNG on loopback; no bundled server, no public
instance). With either toggle OFF, or its root/address empty,
the tool is not listed at all. Calls still run through the
same registry gates as every MCP tool: enabled, scoped,
descriptor-pinned, approval card, Proof receipt. PARTIAL:
fixture-proven locally; a real user SearXNG instance and a
physical Windows/macOS code-graph run are still outstanding.

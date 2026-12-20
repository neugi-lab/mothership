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

What Test does: it connects once and runs `tools/list` only,
so you see exactly which tools a server offers. Tool
descriptions are hash-pinned at approval time; a changed
description is blocked until you re-approve it.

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
CLI lane); a live third-party provider run is still
outstanding, so the label stays PARTIAL.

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

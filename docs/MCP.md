# MCP servers: what is real today

MotherShip can register MCP servers (built-in read-only ones
plus custom servers you add), test them, toggle them, scope
them, and remove them, from the app card and the CLI
(`neugi-mothership mcp`).

What Test does: it connects once and runs `tools/list` only,
so you see exactly which tools a server offers. Tool
descriptions are hash-pinned at approval time; a changed
description is blocked until you re-approve it.

What is not wired yet: agent execution of MCP tools. The UI
never calls `tools/call`, and no product path lets the agent
run an MCP tool today. The client, descriptor pinning, and
the hash-bound approval gate for a future tools/call lane
exist in code, but until that lane ships, an enabled
server's tools are listed and pinned, never executed.

OAuth token minting for MCP servers is also not built:
MotherShip cannot mint tokens for a server that needs them.

See docs/USAGE.md for the step-by-step card flow and
docs/THREAT-MODEL.md for the trust bounds.

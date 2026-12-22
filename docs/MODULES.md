# Custom apps behind the MotherShip gate

MotherShip is the companion organism that stays awake 24/7;
custom apps (office/UMKM, clinic, warehouse, POS, ...) stay
clean and sterile. The app knows nothing about models or
harnesses. MotherShip is the only gate: consent, permission,
approval, audit summary, and learning.

## Contract (schema_version 2 manifest)

Each app ships `mothership-module.json`: name, label, version,
panel (url, embed_url, health, capabilities), api_base,
permissions (read, agent_write, human_only, destructive), MCP
transport + agent_cannot, lifecycle (init, start, health, stop).

MotherShip refuses a manifest when:

- any panel/API URL is not http loopback (apps are never
  exposed directly; reach them only through the gate),
- a secret-shaped value appears anywhere in the manifest
  (tokens live in the vault, never in a manifest),
- `agent_write` includes approve, backup, restore or settings,
- `mcp.agent_cannot` does not declare all four human-only acts,
- lifecycle fields are missing.

## Consent

`POST /api/modules/preview` shows exactly what the agent may
write and returns a permission hash. `POST /api/modules/install`
needs that exact hash plus a named human. Changing permissions
changes the hash, so consent can never silently widen.

## Learning organism

Every agent outcome in an app is recorded
(`POST /api/modules/outcome`: success, failure, correction).
A lesson text becomes a quarantined candidate, never active
knowledge by itself. A named human promotes it only after at
least 3 measured successes in that module; one anecdote is not
learning. Revoking a lesson removes it from every surface.
This is how the companion gets smarter like a trained admin:
KB at install, measured outcomes after, human-gated promotion,
revocation when wrong.

## API

- `GET /api/modules` installed apps, outcome counts, lessons
- `POST /api/modules/preview|install|remove|health|outcome`
- `POST /api/modules/lesson/promote|lesson/revoke`

Health probes are loopback-only and never follow redirects.
Label: PARTIAL. Panel embed inside the workspace, per-app
sandbox process management, and multi-user staff roles are
residual work, not claimed done.

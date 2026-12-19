# MotherShip innovations: review, memory provenance, plan annotation

Status: experimental where noted, born OFF. Nothing here adds a
second approval system, a second memory store, or a second
settings store; each feature strengthens the existing owner.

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

## Integration note

The two `experimental_*` setting specs are registered into the
one settings schema from `mothership_app/app_server.py`
because this lane's edit scope excluded
`mothership_gateway/settings.py`. They can move verbatim
beside the other experimental specs there; until then the CLI
settings surface does not list them, the app surface does.

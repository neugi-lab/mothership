# Snap reflex layer: remote advice, local fallback

Snap is a decision model, not a chat model: it returns typed
answers with probabilities and generates no text. In
MotherShip it is a fast advisory reflex around the Savant
core: frugal routing, approval-risk scoring, contested-claim
recommendation, curiosity ranking, file selection, and
heartbeat triage.

Where it runs, stated plainly: the Snap decision itself is
remote. The client (`mothership_snap/client.py`) POSTs a
redacted state plus named questions to
`https://api.subq.ai/v1/systemone` on your own SubQ key.
Snap is not a local model and MotherShip does not claim
otherwise.

What is local: secret redaction before anything leaves the
machine, and a deterministic fallback for every reflex. When
the API or the key is unavailable, each reflex falls back to
its deterministic path; a probability from Snap authorizes
nothing by itself. Evidence gates, consensus, and the
approval floor for irreversible, spending, and public
actions stay deterministic code.

Vendor numbers (context size, latency, list price) are
labelled as vendor claims in the client docstring, not
measured here. Measured MotherShip numbers live in
docs/MEASURED.md.

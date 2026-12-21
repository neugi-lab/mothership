# Executor: integration contract

The executor is the bounded lane that applies an approved
change and proves it: classify the command, confine writes
to the workspace, run with a timeout, and record a receipt
the Proof surfaces can show.

Contract, in short:

- Nothing runs without the approval gate: a write, a shell
  command with side effects, or an irreversible action needs
  a single-use approval bound by hash to the exact change.
- Commands are classified before they run (`classify_argv`,
  `classify_write`); sensitive paths are refused
  (`is_sensitive_path`), and secret-shaped output is
  redacted before it enters any transcript.
- Isolation is labelled by what the host proves, never
  claimed stronger than measured: bubblewrap on Linux when
  its probe passes, `sandbox-exec` deny-default profile on
  macOS and a Job Object on Windows when their probes pass
  (both PARTIAL: implemented and probe-gated, not yet proven
  on physical Mac/Windows hardware; the Job Object is
  process-tree containment, not AppContainer, and stays
  same-user with the filesystem open), otherwise
  policy-only. Windows also has an explicit
  `isolation="appcontainer"` mode (container token, no
  network capability, ACL-granted sandbox dirs, Job Object
  on top; PARTIAL, unproven on physical Windows, never
  selected by `auto` yet). See docs/THREAT-MODEL.md for the residuals,
  including the same-uid bound.
- Every run leaves a receipt: what was approved, what ran,
  and the test result after the change.

The code lives in `mothership_executor/`; the user-facing
flow is in docs/USAGE.md and the architecture overview in
docs/ARCHITECTURE.md.

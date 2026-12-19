# Changelog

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

# Security Policy

## Reporting

Please report vulnerabilities privately to the NeuGI team via
[neugi.com](https://neugi.com) rather than opening a public issue.
Include the version, platform, and steps to reproduce. We will
acknowledge and keep you updated on the fix.

## Design commitments

- Keys live in a local vault and are sent only to the provider you
  configured.
- Secret-shaped content is redacted before any model request.
- Writes, shell commands, and irreversible actions require approval
  bound by hash to the exact change.
- The local app binds to loopback with a per-run token.
- Release archives are version-pinned and verified against a
  same-origin `.sha256` sidecar plus per-file SHA256SUMS before
  first run (intact download, not publisher proof; pin
  `NEUGI_EXPECTED_SHA256` from a second channel for that).

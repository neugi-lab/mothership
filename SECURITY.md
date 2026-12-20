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
- Outbound Python HTTP is DNS-pinned: each hop resolves once,
  every answer must be a public address (loopback only for an
  explicit loopback destination, fake-IP TUN answers only with
  explicit consent), and the connection goes to a validated
  address with TLS SNI, Host header and certificate verification
  naming the original host. Credential legs refuse redirects;
  download redirects are re-pinned per hop with credentials
  stripped cross-origin. Browser page-egress interception is
  resolve-and-block, not pinning: Chromium re-resolves at
  connect, and a local CONNECT proxy for real browser pinning
  is not shipped.
- Release archives are version-pinned and verified against a
  same-origin `.sha256` sidecar plus per-file SHA256SUMS before
  first run (intact download, not publisher proof; pin
  `NEUGI_EXPECTED_SHA256` from a second channel for that).

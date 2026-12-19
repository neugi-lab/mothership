# Contributing

Thanks for your interest in NeuGI MotherShip.

- **Bugs and ideas:** open an issue with your platform, version, and
  what you expected to happen.
- **Security reports:** see [SECURITY.md](SECURITY.md); please do
  not file them as public issues.
- **Pull requests:** keep changes focused, describe the behavior
  change, and note how you verified it.

MotherShip is built by [NeuGI](https://neugi.com).

## Code style: swallowed exceptions

In the core surfaces (`mothership_app/`, `mothership_mcp/`),
an `except: pass` must say why ignoring the error is safe:
a comment on the `except` line, between it and the `pass`,
or on the `pass` line -- or log the error instead of
passing. `python3 tools/lint_except_pass.py` enforces this
against a frozen per-file baseline of pre-existing sites
(it fails only on new unjustified sites; CI runs it).
Lower a baseline number when you remove a site; never raise
one to make CI pass. Outside the core surfaces the checker
does not gate, but the same habit applies.

## Signing and provenance

Builds are unsigned and not notarized; do not describe them
otherwise. What exists (SBOM, build-provenance attestation,
hash verification) and what is still missing is recorded in
[docs/SIGNING.md](docs/SIGNING.md).

"""LSP diagnostics seam (Lane I).

Absorbed pattern: diagnostics belong on the mutation path, not as
an optional tool the model must remember to call (Hermes post-write
LSP, Claude Code live diagnostics). Only diagnostics *introduced*
by an edit are reported (baseline diff), stale diagnostics for an
older document version are never confused with the current edit,
and a missing/flaky language server degrades honestly to
"unavailable" — it never reports a clean bill it did not earn.

This module is the seam + normalization + gating. A real provider
speaks LSP JSON-RPC (publishDiagnostics push or textDocument/
diagnostic pull) to e.g. pyright/rust-analyzer/gopls; the built-in
SyntaxProvider is an in-process Python parse check, labelled as
syntax-only. No provider = fail-closed gate when the caller
requires diagnostics.
"""
import ast
import dataclasses

from ._common import CodingError, safe_relpath

__all__ = ["Diagnostic", "normalize_lsp_diagnostics",
           "introduced_diagnostics", "SyntaxProvider", "NullProvider",
           "DiagnosticsGate"]

SEVERITIES = {1: "error", 2: "warning", 3: "information", 4: "hint"}


@dataclasses.dataclass(frozen=True)
class Diagnostic:
    path: str
    line: int          # 1-based
    column: int        # 1-based
    severity: str      # error|warning|information|hint
    message: str
    source: str = "lsp"
    code: str = ""

    def key(self):
        # Identity ignores exact position drift from the edit itself:
        # same file+severity+message+code = same pre-existing issue.
        return (self.path, self.severity, self.message, self.code)


def normalize_lsp_diagnostics(payload, uri_to_path=None):
    """Normalize one publishDiagnostics params dict (or a pull
    textDocument/diagnostic result with items) into Diagnostics.
    Malformed entries are refused, not silently dropped — a dropped
    error would fake a clean result."""
    if not isinstance(payload, dict):
        raise CodingError("diagnostics payload must be an object")
    uri = payload.get("uri", "")
    path = uri_to_path(uri) if uri_to_path else _path_from_uri(uri)
    items = payload.get("diagnostics", payload.get("items"))
    if not isinstance(items, list):
        raise CodingError("diagnostics payload has no diagnostics list")
    out = []
    for item in items:
        if not isinstance(item, dict) or "message" not in item \
                or "range" not in item:
            raise CodingError(f"malformed diagnostic entry: {item!r}")
        # Savant run1 P2: `range` was checked for presence but
        # not type, so range="x" raised AttributeError instead
        # of the promised fail-closed CodingError. Same for a
        # non-object start and bool line/character/severity
        # (bool is an int subclass; True is not line 1).
        if not isinstance(item["range"], dict):
            raise CodingError(
                f"diagnostic range is not an object: {item!r}")
        start = item["range"].get("start") or {}
        if not isinstance(start, dict):
            raise CodingError(
                f"diagnostic range.start is not an object: "
                f"{item!r}")
        line, char = start.get("line"), start.get("character")
        if isinstance(line, bool) or isinstance(char, bool) \
                or not isinstance(line, int) \
                or not isinstance(char, int) \
                or line < 0 or char < 0:
            raise CodingError(f"diagnostic without valid range: {item!r}")
        sev = item.get("severity", 1)
        if isinstance(sev, bool) or sev not in SEVERITIES:
            raise CodingError(f"unknown diagnostic severity: {sev!r}")
        out.append(Diagnostic(
            path=path, line=line + 1, column=char + 1,
            severity=SEVERITIES[sev], message=str(item["message"]),
            source=str(item.get("source", "lsp")),
            code=str(item.get("code", ""))))
    return out


def _path_from_uri(uri):
    if not isinstance(uri, str) or not uri:
        raise CodingError("diagnostics payload missing uri")
    if uri.startswith("file://"):
        uri = uri[len("file://"):]
    # Workspace-relative only; absolute URIs must go through the
    # caller's uri_to_path mapping so paths cannot leak/escape.
    return safe_relpath(uri.lstrip("/")) if not uri.startswith("/") \
        else _refuse_absolute(uri)


def _refuse_absolute(uri):
    raise CodingError(
        f"absolute diagnostic uri needs uri_to_path mapping: {uri}")


def introduced_diagnostics(baseline, after):
    """Diagnostics in `after` that were not in `baseline`
    (multiset diff on identity keys)."""
    remaining = {}
    for d in baseline:
        remaining[d.key()] = remaining.get(d.key(), 0) + 1
    fresh = []
    for d in after:
        if remaining.get(d.key(), 0) > 0:
            remaining[d.key()] -= 1
        else:
            fresh.append(d)
    return fresh


class SyntaxProvider:
    """In-process Python syntax check. Honest label: syntax only,
    no types, no imports resolution, Python files only."""
    name = "python-syntax (in-process, syntax-only)"

    def diagnose(self, path, text):
        rel = safe_relpath(path)
        if not rel.endswith(".py"):
            return {"status": "unavailable",
                    "reason": f"{self.name} covers .py only",
                    "diagnostics": []}
        try:
            ast.parse(text, filename=rel)
        except SyntaxError as exc:
            return {"status": "ok", "provider": self.name,
                    "diagnostics": [Diagnostic(
                        rel, exc.lineno or 1, exc.offset or 1,
                        "error", f"SyntaxError: {exc.msg}",
                        source=self.name)]}
        return {"status": "ok", "provider": self.name, "diagnostics": []}


class NullProvider:
    """No language server configured. Says so; never fakes clean."""
    name = "none"

    def diagnose(self, path, text):
        return {"status": "unavailable",
                "reason": "no language server configured",
                "diagnostics": []}


class DiagnosticsGate:
    """Post-edit gate: introduced errors block. If diagnostics are
    required and the provider is unavailable, that blocks too
    (fail-closed); if not required, unavailability is reported in
    the verdict instead of being hidden."""

    def __init__(self, provider, require=False, block_on=("error",)):
        self.provider, self.require = provider, require
        self.block_on = tuple(block_on)

    def check_edit(self, path, before_text, after_text,
                   before_version=None, after_version=None):
        if before_version is not None and after_version is not None \
                and after_version <= before_version:
            raise CodingError(
                "stale document version: diagnostics for an older "
                "version must not judge the current edit")
        base = self.provider.diagnose(path, before_text or "")
        after = self.provider.diagnose(path, after_text or "")
        if after["status"] != "ok":
            verdict = "block" if self.require else "unavailable"
            return {"verdict": verdict, "introduced": [],
                    "reason": after.get("reason", "provider unavailable"),
                    "provider": getattr(self.provider, "name", "?")}
        baseline = base["diagnostics"] if base["status"] == "ok" else []
        fresh = introduced_diagnostics(baseline, after["diagnostics"])
        blocking = [d for d in fresh if d.severity in self.block_on]
        return {"verdict": "block" if blocking else "pass",
                "introduced": fresh, "blocking": blocking,
                "provider": after.get("provider",
                                      getattr(self.provider, "name", "?"))}

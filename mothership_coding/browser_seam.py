"""Browser DevTools seam — honest, no fake browser (Lane I).

Absorbed patterns: browser as a first-class agent surface with
per-category approval (Cline browser, OpenHands browsing agent,
Cursor @Web). MotherShip has no real browser provider wired into
this lane, so the seam's job is honesty: declare capabilities,
queue requests behind human approval, validate/redact snapshots a
real provider returns, and refuse to fabricate DOM, console,
network or screenshot evidence. A snapshot without a provider
proof hash is data, not evidence, and is labelled as such.

When a real provider (CDP/Playwright) is integrated by the
integrator, it plugs in behind BrowserProvider and its snapshots
must carry content hashes that this seam verifies.
"""
import re
from urllib.parse import urlparse

from ._common import (CodingError, redact_secrets, require_approval,
                      sha256_text)

__all__ = ["DevToolsSeam", "validate_snapshot", "CAPABILITIES"]

CAPABILITIES = ("navigate", "dom_snapshot", "console_log",
                "network_log", "screenshot", "click", "type")
_MUTATING = ("navigate", "click", "type")


def validate_snapshot(snapshot):
    """Validate a provider snapshot's shape + proof hash.
    Returns the snapshot with secrets redacted, or refuses."""
    if not isinstance(snapshot, dict):
        raise CodingError("snapshot must be an object")
    url = snapshot.get("url")
    if not isinstance(url, str) or urlparse(url).scheme not in (
            "http", "https"):
        raise CodingError("snapshot url must be http(s)")
    _parsed_url = urlparse(url)
    if _parsed_url.username or _parsed_url.password:
        raise CodingError(
            "snapshot url carries userinfo credentials; refused")
    dom = snapshot.get("dom_text")
    if dom is not None and not isinstance(dom, str):
        raise CodingError("dom_text must be a string")
    proof = snapshot.get("proof_sha256")
    if proof is not None and not isinstance(proof, str):
        raise CodingError("proof_sha256 must be a string")
    # Savant P2 #13: proof was only checked when dom_text was
    # present, so {dom_text: None, proof_sha256: "anything"}
    # graded provider-verified. A proof with nothing to prove
    # is refused; an empty DOM must hash to the empty string.
    if proof is not None and dom is None:
        raise CodingError(
            "snapshot carries a proof hash but no dom_text; "
            "unverifiable browser evidence refused")
    if dom is not None and proof is not None \
            and proof != sha256_text(dom):
        raise CodingError(
            "snapshot proof hash does not match dom_text; "
            "unverifiable browser evidence refused")
    console = snapshot.get("console") or []
    if not isinstance(console, list) or not all(
            isinstance(c, dict) and "level" in c and "text" in c
            for c in console):
        raise CodingError("console entries need level+text")
    return {"url": url,
            "dom_text": redact_secrets(dom) if dom else None,
            "console": [{"level": c["level"],
                         "text": redact_secrets(str(c["text"])[:500])}
                        for c in console],
            "proof_sha256": proof,
            "evidence_grade": "provider-verified"
            if proof and dom is not None
            and proof == sha256_text(dom)
            else "unverified-data"}


class DevToolsSeam:
    """provider=None is the honest default: every action reports
    unavailable instead of pretending a browser exists."""

    def __init__(self, provider=None, allowed_hosts=()):
        self.provider = provider
        self.allowed_hosts = {h.lower() for h in allowed_hosts}
        self.queue = []

    def status(self):
        return {"available": self.provider is not None,
                "provider": getattr(self.provider, "name", None),
                "capabilities": list(CAPABILITIES)
                if self.provider else [],
                "note": "real browser provider wired" if self.provider
                else "no real browser provider in this lane; "
                     "requests are queued, never faked"}

    def request(self, action, url=None, provenance=None, **params):
        if action not in CAPABILITIES:
            raise CodingError(f"unknown browser action: {action}")
        host = None
        if url is not None:
            parsed = urlparse(url)
            if parsed.scheme not in ("http", "https") or not parsed.hostname:
                raise CodingError(f"invalid browser url: {url}")
            host = parsed.hostname.lower()
            if self.allowed_hosts and host not in self.allowed_hosts:
                raise CodingError(
                    f"host {host} not in browser allowlist "
                    f"{sorted(self.allowed_hosts)}")
            if re.search(r"(?i)(token|api[_-]?key|password)=", url):
                raise CodingError("credentials in URL refused")
        if action in _MUTATING:
            require_approval(
                provenance, "coding:browser", action,
                {"action": action, "url": url, "params": params},
                f"browser {action}")
        entry = {"action": action, "url": url, "params": params,
                 "status": "queued"}
        self.queue.append(entry)
        if self.provider is None:
            entry["status"] = "unavailable"
            return {**entry, "result": None,
                    "reason": "no real browser provider; not executed, "
                              "no evidence fabricated"}
        result = self.provider.execute(action, url=url, **params)
        entry["status"] = "done"
        if isinstance(result, dict) and "url" in result:
            result = validate_snapshot(result)
        return {**entry, "result": result}

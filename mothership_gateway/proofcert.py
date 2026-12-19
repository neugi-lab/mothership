"""Portable proof certificates for citations (v0.5.4 leap, staging).

The gap this closes
-------------------
Until v0.5.3 a citation verifies only against the *full source text*
(``verify_citations`` needs ``source_text``/``source_path`` and caps it
at 2 MB; the trusted registry hash-pins the whole source and still
needs the whole text to check). Three consequences:

1. A corpus larger than the cap cannot be citation-verified through
   that path at all -- yet the product's core claim is a >1M-token
   corpus in one Savant request.
2. A third party (auditor, customer, another agent over MCP) cannot
   verify a claim without being handed the entire archive. Proof and
   privacy are in tension: to prove one clause you disclose everything.
3. Verification cost is O(corpus) every time, for every claim.

The leap: succinct, portable, offline-verifiable proof certificates
---------------------------------------------------------------------
The corpus is committed once into a Merkle tree over its exact lines
(RFC 6962-style domain separation: leaf and node hashes use distinct
prefixes, so a node can never be replayed as a leaf). A human pins the
tree root -- the same human-only provenance rule as the trusted source
registry; planted text cannot pin its own root. A certificate for one
citation then carries only:

- the cited line itself (the one line being disclosed, nothing else),
- its file ref + line number, bound into the leaf preimage,
- O(log2 N) sibling hashes (the audit path),
- the leaf index and leaf count, so path length is checkable.

Anyone holding the pinned root verifies offline in O(log N) hashes,
without the corpus, without trusting the harness that issued the
certificate, and without any key. Tampering with the quote, the line,
the file, the line number, any path hash, the index, or the count
changes the folded root and fails closed. A certificate issued against
an older corpus version fails against the new pinned root (replay
across versions is a root mismatch, not a silent pass).

What this does NOT prove, stated plainly: that the pinned root itself
is the "right" corpus (that is the human pinning act, as with the
trusted registry), that the claim *interpretation* is correct (the
certificate proves the quote exists verbatim at that location; the
consensus/anti-collapse layer still judges meaning), or issuer
non-repudiation (the optional HMAC seal is a shared-secret integrity
seal, not a public-key signature -- stdlib-only is a product rule and
``hashlib``/``hmac`` are what stdlib offers; public verification needs
only the pinned root, never the seal key).

Snap seam: Snap may *rank* which claims to certify first; it never
issues, pins, or verifies. Verification is deterministic code only,
exactly like the citation gate it extends.
"""
import hashlib
import hmac
import json
import os
import pathlib
import stat
import time

CERT_VERSION = "neugi-proofcert-v1"
LEAF_PREFIX = b"neugi-leaf-v1\x00"
NODE_PREFIX = b"neugi-node-v1\x00"
MAX_LINE_BYTES = 1_000_000
MAX_PATH = 64            # 2**64 leaves is beyond any corpus; hard cap
MAX_SPAN_LINES = 10000   # lane N: span certs are bounded both ways
MIN_QUOTE_CHARS = 8      # aligned with verify_citations


class ProofError(ValueError):
    """Fail-closed proof failure; the reason is always named."""


def _sha(data):
    return hashlib.sha256(data).digest()


def _field(data):
    """Length-prefixed field: no ambiguity between field boundaries."""
    return len(data).to_bytes(8, "big") + data


def leaf_hash(source_ref, line_no, line_bytes):
    return _sha(LEAF_PREFIX + _field(source_ref.encode("utf-8"))
                + line_no.to_bytes(8, "big") + _field(line_bytes))


def node_hash(left, right):
    return _sha(NODE_PREFIX + left + right)


def split_lines(content_bytes):
    """Exact lines: split on b'\\n'; a trailing newline ends the last
    line rather than creating a phantom empty one. CR is preserved in
    the line bytes (CRLF files commit their CR; quotes must match)."""
    if not content_bytes:
        return []
    lines = content_bytes.split(b"\n")
    if content_bytes.endswith(b"\n"):
        lines.pop()
    return lines


class CorpusTree:
    """Merkle commitment over every line of every file in a corpus."""

    def __init__(self, files):
        """``files``: {source_ref: bytes}. Refs are sorted so the root
        is independent of insertion order; refs must be non-empty,
        relative-looking strings without NUL (they enter leaf
        preimages, so ambiguity here would be a forgery surface)."""
        if not files:
            raise ProofError("empty corpus: nothing to commit")
        self.entries = []          # (source_ref, line_no, line_bytes)
        self.file_meta = []
        total = 0
        for ref in sorted(files):
            if not isinstance(ref, str) or not ref.strip() \
                    or "\x00" in ref:
                raise ProofError(f"invalid source_ref {ref!r}")
            content = files[ref]
            if not isinstance(content, (bytes, bytearray)):
                raise ProofError(f"source {ref!r} must be bytes")
            content = bytes(content)
            lines = split_lines(content)
            if not lines:
                # v0.7.1 lane C (P1-6): an empty file commits
                # a sentinel leaf (line 0), so adding/removing
                # it changes the root; before, the root did
                # not commit its existence or name at all.
                self.entries.append((ref, 0, b""))
            for i, line in enumerate(lines, start=1):
                if len(line) > MAX_LINE_BYTES:
                    raise ProofError(
                        f"line too long to certify: {ref}:{i}")
                self.entries.append((ref, i, line))
            self.file_meta.append({
                "source_ref": ref,
                "sha256": hashlib.sha256(content).hexdigest(),
                "bytes": len(content), "lines": len(lines)})
            total += len(content)
        if not any(line_no for _r, line_no, _b in self.entries):
            raise ProofError("corpus has no lines to commit")
        self.total_bytes = total
        self.leaves = [leaf_hash(r, n, b) for r, n, b in self.entries]
        self.levels = [self.leaves]
        level = self.leaves
        while len(level) > 1:
            nxt = []
            for i in range(0, len(level) - 1, 2):
                nxt.append(node_hash(level[i], level[i + 1]))
            if len(level) % 2:
                nxt.append(level[-1])   # RFC 6962: odd node promoted
            self.levels.append(nxt)
            level = nxt
        self.root = level[0]
        self._index = {(r, n): i for i, (r, n, _b)
                       in enumerate(self.entries)}

    @classmethod
    def from_directory(cls, root, suffixes=None):
        root = pathlib.Path(root)
        if not root.is_dir():
            raise ProofError(f"corpus directory not found: {root}")
        files = {}
        for path in sorted(root.rglob("*")):
            # Lane N probe G: a symlinked file silently committed
            # content from OUTSIDE the corpus directory under an
            # innocent ref; the human pinning the manifest sees the
            # ref, not the target. Refuse, naming the link.
            if path.is_symlink():
                raise ProofError(
                    f"corpus contains a symlink, refusing to commit "
                    f"content outside the corpus root: "
                    f"{path.relative_to(root).as_posix()}")
            if path.is_file() and (suffixes is None
                                   or path.suffix in suffixes):
                files[path.relative_to(root).as_posix()] = \
                    path.read_bytes()
        return cls(files)

    @property
    def leaf_count(self):
        return len(self.entries)

    def manifest(self, provenance=None, created_at=None):
        """Corpus manifest. Pinning it is the human trust act."""
        return {
            "version": CERT_VERSION,
            "root": self.root.hex(),
            "leaf_count": self.leaf_count,
            "file_count": len(self.file_meta),
            "total_bytes": self.total_bytes,
            "files": self.file_meta,
            "provenance": provenance,
            "created_at": created_at if created_at is not None
            else time.time(),
        }

    def audit_path(self, index):
        """Sibling hashes bottom-up; promoted odd nodes contribute no
        sibling at that level (path length is a function of index and
        leaf_count, which the verifier recomputes independently)."""
        if not 0 <= index < self.leaf_count:
            raise ProofError("leaf index out of range")
        path, idx = [], index
        for level in self.levels[:-1]:
            if idx % 2 == 1:
                path.append(level[idx - 1].hex())
            elif idx + 1 < len(level):
                path.append(level[idx + 1].hex())
            idx //= 2
        return path

    def certify(self, source_ref, line_no, quote, claim=None,
                issued_at=None):
        """Issue a certificate for one verbatim quote on one line."""
        if isinstance(line_no, bool) or not isinstance(line_no, int):
            raise ProofError("line_no must be an integer")
        key = (source_ref, line_no)
        if key not in self._index:
            raise ProofError(
                f"no such line in corpus: {source_ref}:{line_no}")
        idx = self._index[key]
        _ref, _no, line_bytes = self.entries[idx]
        line = _decode_line(line_bytes, source_ref, line_no)
        _check_quote(quote, line, source_ref)
        return {
            "version": CERT_VERSION,
            "kind": "line",
            # D-13: the claim is not bound to the quote by this
            # certificate; label it unverified so a standalone
            # consumer never reads "verified" beside an arbitrary
            # claim. Semantic binding is the counterfactual /
            # consensus layer's job.
            "unverified_claim": claim,
            "source_ref": source_ref,
            "line_no": line_no,
            "line": line,
            "quote": quote,
            "leaf_index": idx,
            "leaf_count": self.leaf_count,
            "audit_path": self.audit_path(idx),
            "root": self.root.hex(),
            "issued_at": issued_at if issued_at is not None
            else time.time(),
        }

    def certify_span(self, source_ref, start_line, end_line, quote,
                     claim=None, issued_at=None):
        """Certificate for a quote spanning consecutive lines."""
        if isinstance(start_line, bool) \
                or isinstance(end_line, bool) \
                or not isinstance(start_line, int) \
                or not isinstance(end_line, int):
            raise ProofError("span lines must be integers")
        if end_line < start_line:
            raise ProofError("span end before start")
        if end_line - start_line + 1 > MAX_SPAN_LINES:
            raise ProofError(
                f"span exceeds {MAX_SPAN_LINES} lines")
        parts = []
        for n in range(start_line, end_line + 1):
            idx = self._index.get((source_ref, n))
            if idx is None:
                raise ProofError(
                    f"no such line in corpus: {source_ref}:{n}")
            line = _decode_line(self.entries[idx][2], source_ref, n)
            parts.append({"line_no": n, "line": line,
                          "leaf_index": idx,
                          "leaf_count": self.leaf_count,
                          "audit_path": self.audit_path(idx)})
        joined = "\n".join(p["line"] for p in parts)
        _check_quote(quote, joined, source_ref)
        return {
            "version": CERT_VERSION, "kind": "span",
            "unverified_claim": claim,
            "source_ref": source_ref, "start_line": start_line,
            "end_line": end_line, "quote": quote, "lines": parts,
            "root": self.root.hex(),
            "issued_at": issued_at if issued_at is not None
            else time.time(),
        }


def _decode_line(line_bytes, source_ref, line_no):
    try:
        return line_bytes.decode("utf-8")
    except UnicodeDecodeError:
        raise ProofError(
            f"line is not valid UTF-8, cannot certify as text: "
            f"{source_ref}:{line_no}")


def _check_quote(quote, text, source_ref):
    if not isinstance(quote, str) or len(quote.strip()) < MIN_QUOTE_CHARS:
        raise ProofError("citation quote missing or too short")
    if quote not in text:
        raise ProofError(
            f"citation quote is not verbatim in its source ({source_ref})")


def pin_manifest_stamp_payload(root, leaf_count, pinned_by):
    """Exact action a proofcert_pin stamp must bind to pin."""
    return {"action": "pin_manifest", "root": root,
            "leaf_count": leaf_count, "pinned_by": pinned_by}


def pin_manifest(manifest, pinned_by, provenance=None):
    """Human-only pinning, mirroring the trusted source registry:
    omitted/other provenance is data, not authority. The stamp
    binds root + leaf_count + pinned_by, not the root alone."""
    from mothership_trust.authority import is_human
    if not str(pinned_by or "").strip():
        raise ProofError("pinned_by is required")
    root = manifest.get("root") if isinstance(manifest, dict) else None
    _parse_hash(root, "manifest root")
    count = manifest.get("leaf_count")
    if not isinstance(count, int) or isinstance(count, bool) or count < 1:
        raise ProofError("manifest leaf_count invalid")
    if not is_human(
            provenance, "proofcert_pin", target=root,
            payload=pin_manifest_stamp_payload(
                root, count, pinned_by)):
        raise ProofError(
            "human authority stamp required: only a human can "
            "pin a corpus root (stamp bound to this exact "
            "root, leaf count and pinner)")
    return {"root": root, "leaf_count": count,
            "pinned_by": pinned_by, "provenance": "human",
            "pinned_at": time.time()}


def _parse_hash(value, what):
    if not isinstance(value, str) or len(value) != 64:
        raise ProofError(f"{what} must be a 64-char hex SHA-256")
    try:
        raw = bytes.fromhex(value)
    except ValueError:
        raise ProofError(f"{what} is not hex")
    if raw.hex() != value.lower():
        raise ProofError(f"{what} is not canonical hex")
    return raw


def expected_path_length(index, leaf_count):
    """Audit-path length is fully determined by (index, leaf_count)
    under odd-node promotion; a certificate claiming any other length
    is malformed and rejected before folding."""
    length, idx, width = 0, index, leaf_count
    while width > 1:
        if idx % 2 == 1 or idx + 1 < width:
            length += 1
        idx //= 2
        width = (width + 1) // 2
    return length


def _fold(leaf, index, leaf_count, path):
    node, idx, width, pos = leaf, index, leaf_count, 0
    while width > 1:
        if idx % 2 == 1:
            node = node_hash(path[pos], node)
            pos += 1
        elif idx + 1 < width:
            node = node_hash(node, path[pos])
            pos += 1
        idx //= 2
        width = (width + 1) // 2
    if pos != len(path):
        raise ProofError("audit path length mismatch")
    return node


_LINE_KEYS = {"version", "kind", "claim", "unverified_claim",
              "source_ref", "line_no",
              "line", "quote", "leaf_index", "leaf_count",
              "audit_path", "root", "issued_at", "seal"}
_SPAN_KEYS = {"version", "kind", "claim", "unverified_claim",
              "source_ref", "start_line",
              "end_line", "quote", "lines", "root", "issued_at", "seal"}


def _verify_line_fields(source_ref, line_no, line, leaf_index,
                        leaf_count, audit_path, pinned):
    if not isinstance(source_ref, str) or not source_ref.strip() \
            or "\x00" in source_ref:
        raise ProofError("certificate source_ref invalid")
    for name, value in (("line_no", line_no), ("leaf_index", leaf_index),
                        ("leaf_count", leaf_count)):
        if not isinstance(value, int) or isinstance(value, bool):
            raise ProofError(f"certificate {name} must be an integer")
    if line_no < 1 or leaf_count < 1 or not 0 <= leaf_index < leaf_count:
        raise ProofError("certificate index/count out of range")
    if pinned.get("leaf_count") is not None \
            and leaf_count != pinned["leaf_count"]:
        raise ProofError(
            "certificate leaf_count does not match the pinned corpus")
    if not isinstance(line, str) \
            or len(line.encode("utf-8")) > MAX_LINE_BYTES:
        raise ProofError("certificate line invalid or too long")
    if "\n" in line:
        raise ProofError("certificate line contains a newline")
    if not isinstance(audit_path, list) or len(audit_path) > MAX_PATH:
        raise ProofError("certificate audit_path invalid")
    if len(audit_path) != expected_path_length(leaf_index, leaf_count):
        raise ProofError(
            "audit path length does not match index/leaf_count")
    path = [_parse_hash(h, "audit path hash") for h in audit_path]
    leaf = leaf_hash(source_ref, line_no, line.encode("utf-8"))
    folded = _fold(leaf, leaf_index, leaf_count, path)
    if not hmac.compare_digest(folded, pinned["_root_bytes"]):
        raise ProofError(
            "proof does not fold to the pinned root "
            "(tampered, wrong corpus, or wrong pin)")


def verify_certificate(cert, pinned):
    """Verify one certificate against a human-pinned root. Needs no
    corpus, no key, no network. Fail-closed on any malformation.
    Returns a summary dict; raises ProofError with the reason."""
    if not isinstance(pinned, dict) or "root" not in pinned:
        raise ProofError("a pinned root is required to verify")
    pinned = dict(pinned)
    pinned["_root_bytes"] = _parse_hash(pinned["root"], "pinned root")
    if not isinstance(cert, dict):
        raise ProofError("certificate must be an object")
    if cert.get("version") != CERT_VERSION:
        raise ProofError("unknown certificate version")
    # The certificate's own root claim is never trusted; if present it
    # must at least agree with the pin (a mismatch means wrong corpus).
    if cert.get("root") != pinned["root"]:
        raise ProofError(
            "certificate root does not match the pinned root")
    kind = cert.get("kind")
    if kind == "line":
        if set(cert) - _LINE_KEYS:
            raise ProofError("certificate has unknown fields")
        _check_quote(cert.get("quote"), cert.get("line") or "",
                     cert.get("source_ref"))
        _verify_line_fields(
            cert.get("source_ref"), cert.get("line_no"),
            cert.get("line"), cert.get("leaf_index"),
            cert.get("leaf_count"), cert.get("audit_path"), pinned)
        return {"verified": True, "kind": "line",
                "source_ref": cert["source_ref"],
                "line_no": cert["line_no"],
                "claim_verified": False,
                "path_hashes": len(cert["audit_path"])}
    if kind == "span":
        if set(cert) - _SPAN_KEYS:
            raise ProofError("certificate has unknown fields")
        lines = cert.get("lines")
        start, end = cert.get("start_line"), cert.get("end_line")
        if not isinstance(lines, list) or not lines \
                or len(lines) > MAX_SPAN_LINES \
                or not isinstance(start, int) or isinstance(start, bool) \
                or not isinstance(end, int) or isinstance(end, bool) \
                or end - start + 1 != len(lines) or start < 1:
            raise ProofError("span certificate shape invalid")
        for offset, part in enumerate(lines):
            if not isinstance(part, dict) or set(part) - {
                    "line_no", "line", "leaf_index", "leaf_count",
                    "audit_path"}:
                raise ProofError("span line entry invalid")
            if part.get("line_no") != start + offset:
                raise ProofError("span lines are not consecutive")
            # v0.6.3 P2: leaf indices must strictly increase with
            # line order; spliced/reordered leaves each fold to
            # the root yet do not form the claimed span.
            if offset and isinstance(part.get("leaf_index"), int) \
                    and isinstance(
                        lines[offset - 1].get("leaf_index"), int) \
                    and part["leaf_index"] <= \
                    lines[offset - 1]["leaf_index"]:
                raise ProofError(
                    "span leaf indices are not increasing")
            _verify_line_fields(
                cert.get("source_ref"), part.get("line_no"),
                part.get("line"), part.get("leaf_index"),
                part.get("leaf_count"), part.get("audit_path"), pinned)
        joined = "\n".join(p["line"] for p in lines)
        _check_quote(cert.get("quote"), joined, cert.get("source_ref"))
        return {"verified": True, "kind": "span",
                "source_ref": cert["source_ref"],
                "start_line": start, "end_line": end,
                "claim_verified": False,
                "path_hashes": sum(len(p["audit_path"]) for p in lines)}
    raise ProofError(f"unknown certificate kind {kind!r}")


def verify_bundle(certs, pinned):
    """Consensus bundle: every certificate must verify; one failure
    fails the bundle (no partial credit at the gate)."""
    if not isinstance(certs, list) or not certs:
        raise ProofError("bundle must be a non-empty list")
    results = [verify_certificate(c, pinned) for c in certs]
    # Lane N probe G: the same certificate repeated is one piece of
    # evidence, however many times it is bundled. Report the
    # distinct count so a consensus layer counting bundle size
    # cannot be laundered by duplication.
    # v0.6.9 lane D: identity is the evidence itself (kind,
    # source, line/span, quote), not the whole certificate
    # JSON -- mutating unverified_claim/issued_at/seal used to
    # mint a "distinct" certificate from the same line.
    # Identity is the set of evidence locations covered, not
    # the certificate kind (v0.7.1 lane C P1-6): a line cert
    # plus a span cert over the same line, or overlapping
    # spans, cover one location set -- distinct is the union
    # size and any coverage beyond the union is duplication.
    covered = []
    for cert in certs:
        if cert.get("kind") == "span":
            covered.extend(
                (cert.get("source_ref"), line_no)
                for line_no in range(cert.get("start_line"),
                                     cert.get("end_line") + 1))
        else:
            covered.append((cert.get("source_ref"),
                            cert.get("line_no")))
    distinct = set(covered)
    # D-13: duplication is flagged at the top level, not only
    # reported -- a consensus layer counting certificates must
    # see duplicates_present and count distinct_certificates.
    return {"verified": True, "certificates": len(results),
            "distinct_certificates": len(distinct),
            "duplicates_present": len(covered) != len(distinct),
            "results": results}


# -- optional issuer seal (shared-secret integrity, NOT a signature) ---

def _canonical(cert):
    body = {k: v for k, v in cert.items() if k != "seal"}
    return json.dumps(body, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def seal_certificate(cert, key):
    if not isinstance(key, (bytes, bytearray)) or len(key) < 16:
        raise ProofError("seal key must be at least 16 bytes")
    sealed = dict(cert)
    sealed["seal"] = hmac.new(bytes(key), _canonical(cert),
                              hashlib.sha256).hexdigest()
    return sealed


def verify_seal(cert, key):
    seal = cert.get("seal") if isinstance(cert, dict) else None
    if not seal:
        raise ProofError("certificate has no seal")
    expected = hmac.new(bytes(key), _canonical(cert),
                        hashlib.sha256).hexdigest()
    if not hmac.compare_digest(seal, expected):
        raise ProofError("certificate seal mismatch")
    return True


def load_seal_key(path):
    """Seal keys live in mode-0600 files only; looser permissions are
    refused rather than silently accepted."""
    p = pathlib.Path(path).expanduser()
    if not p.is_file():
        raise ProofError(f"seal key file not found: {p}")
    mode = stat.S_IMODE(p.stat().st_mode)
    # nt: st_mode is synthesized (0666); ACL is the boundary.
    if os.name != "nt" and mode & 0o077:
        raise ProofError(
            f"seal key file permissions {oct(mode)} too open; "
            "require mode 0600")
    key = p.read_bytes().strip()
    if len(key) < 16:
        raise ProofError("seal key must be at least 16 bytes")
    return key


def certificate_bytes(cert):
    """Wire size of a certificate as compact JSON."""
    return len(json.dumps(cert, separators=(",", ":"),
                          ensure_ascii=False).encode("utf-8"))

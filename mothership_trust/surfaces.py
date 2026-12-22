"""Artifact registry (personal-agent patterns: artifacts).

Every artifact is hash-pinned with provenance, so a shared
document can be checked byte-for-byte against what the hive
produced. The old voice/space/device stubs that used to
live here are retired: voice and spaces have real owners in
mothership_app/ and mothership_surfaces/, and a stub that
contradicts them is worse than no stub. This module is the
registry only, used by the app surfaces state and the CLI
patterns listing.
"""
import hashlib
import pathlib

from ._patterns import JsonStore, PatternError, now
from .authority import provenance_label


class ArtifactRegistry:
    def __init__(self, path):
        self.store = JsonStore(path, "artifact")

    def register(self, title, file_path, provenance=None, ts=None):
        path = pathlib.Path(file_path).expanduser()
        if not path.is_file():
            raise PatternError(f"artifact file not found: {file_path}")
        if not (title or "").strip():
            raise PatternError("title is required")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        item = {"id": self.store.next_id("art"), "title": title.strip(),
                "path": str(path), "sha256": digest,
                "size": path.stat().st_size,
                # Label only: never persist stamp material
                # (nonce/signature) or a factory object.
                "provenance": provenance_label(provenance)
                if provenance is not None else "unknown",
                "status": "active", "registered_at": now(ts)}
        return self.store.put(item, "artifact_registered", ts=ts)

    def verify(self, artifact_id):
        """Byte-exact check against the pinned hash."""
        item = self.store.get(artifact_id)
        path = pathlib.Path(item["path"])
        if not path.is_file():
            return {"id": artifact_id, "ok": False, "reason": "file missing"}
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"id": artifact_id, "ok": digest == item["sha256"],
                "sha256": digest}

    def list(self):
        return self.store.all()

    def verify_audit(self):
        return self.store.verify_audit()

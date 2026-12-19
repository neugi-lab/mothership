"""Artifact registry + honest stubs (personal-agent patterns: artifacts/spaces,
voice, paired devices).

Implemented: a document/artifact registry — every artifact is
hash-pinned with provenance, so a shared document can be checked
byte-for-byte against what the hive produced. Not implemented, and
labelled as such: live spaces (shared interactive surfaces), voice
in/out, and paired-device access. Those need a host runtime, audio
stack and device pairing this stdlib slice does not have; the stubs
return an explicit unavailable status instead of pretending to work.
"""
import hashlib
import pathlib

from ._patterns import JsonStore, PatternError, now
from .authority import provenance_label

STUBS = {
    "space": "live shared space needs a host UI runtime; registry "
             "below covers durable documents only",
    "voice": "voice in/out needs an audio stack and speech models; "
             "not bundled in this stdlib slice",
    "paired_device": "device access needs pairing, transport and "
                     "per-device grants; design only, no transport",
}


def surface_status(name):
    if name == "artifact_registry":
        return {"surface": name, "status": "implemented"}
    if name in STUBS:
        return {"surface": name, "status": "not_implemented",
                "reason": STUBS[name]}
    raise PatternError(f"unknown surface {name!r}")


def require_surface(name):
    status = surface_status(name)
    if status["status"] != "implemented":
        raise PatternError(f"{name} is not implemented: {status['reason']}")
    return status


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

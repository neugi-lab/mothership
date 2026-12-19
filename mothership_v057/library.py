"""File library (personal-agent pattern: saved files / library).

A registry over files the human keeps: hash-pinned at save time,
tagged, searchable, verifiable byte-for-byte later. Removing an
entry removes the *registry row*, never the file on disk — the
library is an index, not an owner.

v0.5.8 Lane A: list/search/verify require a human stamp (paths,
hashes and sizes are not public, and verify is no longer a hash
oracle for unauthenticated callers); the save stamp is bound to
{path, sha256, title, tags} so it cannot be replayed onto another
file; validation (file exists, hash computed) runs before the
stamp is consumed; dedup/capacity are atomic.
"""
import hashlib
import pathlib

from ._common import (HostClock, JsonStore, PatternError, check_human,
                      clean, ensure_capacity, new_id, require_human,
                      sha256_text, store_transaction, tokens,
                      txn_items, txn_put)

MAX_ENTRIES = 500
MAX_TAGS = 20
MAX_FILE_BYTES = 100_000_000


class FileLibrary(HostClock):
    def __init__(self, path, clock=None):
        HostClock.__init__(self, clock)
        self.store = JsonStore(path, "library_v057")

    def save(self, file_path, title=None, tags=None, provenance=None,
             ts=None):
        if not isinstance(file_path, (str, pathlib.Path)):
            raise PatternError("file_path must be a path")
        path = pathlib.Path(file_path).expanduser()
        if not path.is_file():
            raise PatternError(f"file not found: {file_path}")
        if path.stat().st_size > MAX_FILE_BYTES:
            raise PatternError("file exceeds the library size cap")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        title = clean(title if title is not None else path.name,
                      "title", 300)
        if tags is None:
            tags = []
        if not isinstance(tags, (list, tuple)) or len(tags) > MAX_TAGS:
            raise PatternError(f"tags must be a list of <={MAX_TAGS}")
        tags = [clean(t, "tag", 60) for t in tags]
        audit_ts = self._audit_ts(ts)
        payload = {"action": "save", "path": str(path),
                   "sha256": digest, "title": title, "tags": tags}
        check_human(provenance, "library", "save a file",
                    payload=payload)

        def txn(store):
            items = txn_items(store)
            for entry in items:
                if entry["sha256"] == digest \
                        and entry["status"] == "saved":
                    return entry  # same bytes, same library entry
            ensure_capacity(len(items), MAX_ENTRIES, "library entries")
            require_human(provenance, "library", "save a file",
                          payload=payload)
            item = {"id": new_id("lib"), "title": title,
                    "path": str(path), "sha256": digest,
                    "size": path.stat().st_size, "tags": tags,
                    "status": "saved", "saved_at": self._now()}
            return txn_put(store, item, "library_file_saved",
                           ts=audit_ts)
        return store_transaction(self.store, txn)

    def list(self, tag=None, provenance=None):
        if tag is not None:
            tag = clean(tag, "tag", 60)
        require_human(provenance, "library", "list library files",
                      payload={"action": "list", "tag": tag})
        return [e for e in self.store.all() if e["status"] == "saved"
                and (tag is None or tag in e["tags"])]

    def search(self, query, provenance=None):
        if not isinstance(query, str):
            raise PatternError("search query is required")
        wanted = tokens(query)
        if not wanted:
            raise PatternError("search query is required")
        require_human(provenance, "library", "search the library",
                      payload={"action": "search",
                               "query_sha256": sha256_text(query)})
        return [e for e in self.store.all()
                if e["status"] == "saved"
                and wanted & tokens(e["title"] + " "
                                    + " ".join(e["tags"]))]

    def verify(self, entry_id, provenance=None):
        entry = self.store.get(entry_id)
        require_human(provenance, "library", "verify a library file",
                      target=entry_id, payload={"action": "verify"})
        path = pathlib.Path(entry["path"])
        if not path.is_file():
            return {"id": entry_id, "ok": False,
                    "reason": "file missing"}
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        return {"id": entry_id, "ok": digest == entry["sha256"],
                "sha256": digest}

    def remove(self, entry_id, provenance=None, ts=None):
        audit_ts = self._audit_ts(ts)
        entry = self.store.get(entry_id)
        if entry["status"] != "saved":
            raise PatternError("library entry already removed")
        payload = {"action": "remove"}
        check_human(provenance, "library",
                    "remove a library entry", target=entry_id,
                    payload=payload)
        require_human(provenance, "library",
                      "remove a library entry", target=entry_id,
                      payload=payload)
        saved = self.store.compare_and_swap(
            entry_id, "saved", dict(entry, status="removed"),
            "library_entry_removed", ts=audit_ts)
        if saved is None:
            raise PatternError("library entry state changed")
        return saved

    def verify_audit(self):
        return self.store.verify_audit()

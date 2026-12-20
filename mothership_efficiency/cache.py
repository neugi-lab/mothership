"""Hash-keyed context cache with deterministic invalidation (Stage 5).

Three layers, one mechanism:

* Corpus/ingest cache: the built context for a workspace, keyed by
  the SHA-256 of every file's content hash. Any byte change in any
  file changes the key, so a stale corpus can never be served.
* Sense cache: OCR / ASR / vision results keyed by the SHA-256 of the
  media bytes + sense kind + tool version. Same bytes, same result;
  different bytes, different key.
* Small-task result cache: a routed small-model answer keyed by
  provider + model + prompt hash, so repeating the identical small
  question costs zero tokens.

Invalidation is deterministic by construction: keys are content
hashes, there is no TTL guessing. Entries are verified on read (the
stored payload hash must match); a corrupted entry is a miss and is
deleted, never served. Hit/miss counters persist next to the cache
so the savings are measurable, not asserted.

The cache is local-only user state (default ~/.neugi-mothership/cache).
Nothing here leaves the machine.
"""
import hashlib
import json
import pathlib
import re
import time

_NAMESPACE_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,63}$')


def _check_namespace(namespace):
    # Namespace is a path component, never a path (v0.5.9 P0-2):
    # '../escape' or an absolute path used to write/delete JSON
    # outside the cache root.
    if not isinstance(namespace, str) or not _NAMESPACE_RE.match(namespace):
        raise ValueError(f'invalid cache namespace {namespace!r}')
    return namespace


def sha256_text(text):
    return hashlib.sha256(text.encode()).hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def corpus_key(files):
    """Key for an ingested corpus: [(name, lines), ...] content hash.

    Order-independent over file names, sensitive to every byte.
    """
    digest = hashlib.sha256()
    for name, lines in sorted(files):
        # Length-prefixed fields: ['a\nb'] and ['a', 'b'] must not
        # collide (v0.5.9 P2 corpus_key ambiguity).
        for field in [name] + list(lines):
            raw = str(field).encode()
            digest.update(len(raw).to_bytes(8, 'big'))
            digest.update(raw)
        digest.update(b'\xff' * 8)
    return digest.hexdigest()


def sense_key(media_bytes, sense_kind, tool_version):
    return sha256_text(
        f"{sense_kind}\0{tool_version}\0{sha256_bytes(media_bytes)}")


def small_task_key(provider, model, prompt):
    return sha256_text(f"{provider}\0{model}\0{sha256_text(prompt)}")


class ContentCache:
    """JSON entry store keyed by content hash, with hit/miss stats."""

    def __init__(self, root):
        self.root = pathlib.Path(root).expanduser()
        self.root.mkdir(parents=True, exist_ok=True)
        self.stats_path = self.root / "stats.json"
        self.stats = self._load_stats()

    def _load_stats(self):
        if self.stats_path.exists():
            try:
                stats = json.loads(self.stats_path.read_text(encoding="utf-8"))
                if isinstance(stats, dict):
                    return stats
            except (json.JSONDecodeError, ValueError):
                pass
        return {}

    def _save_stats(self):
        self.stats_path.write_text(json.dumps(self.stats, indent=1),
            encoding="utf-8", newline="\n")

    def _bump(self, namespace, field):
        bucket = self.stats.setdefault(
            namespace, {"hits": 0, "misses": 0, "puts": 0,
                        "corrupt": 0})
        bucket[field] += 1
        self._save_stats()

    def _entry_path(self, namespace, key):
        _check_namespace(namespace)
        if not isinstance(key, str) or len(key) != 64 or \
                not all(c in "0123456789abcdef" for c in key):
            raise ValueError("cache key must be a sha256 hex digest")
        folder = self.root / namespace
        folder.mkdir(parents=True, exist_ok=True)
        return folder / f"{key}.json"

    def get(self, namespace, key):
        """Return the cached payload or None. Corrupt = miss + delete."""
        path = self._entry_path(namespace, key)
        if not path.exists():
            self._bump(namespace, "misses")
            return None
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))
            payload = entry["payload"]
            if entry.get("key") != key or entry.get("payload_sha256") \
                    != sha256_text(json.dumps(payload, sort_keys=True)):
                raise ValueError("payload hash mismatch")
        except (json.JSONDecodeError, KeyError, ValueError):
            path.unlink(missing_ok=True)
            self._bump(namespace, "corrupt")
            self._bump(namespace, "misses")
            return None
        self._bump(namespace, "hits")
        return payload

    def put(self, namespace, key, payload):
        path = self._entry_path(namespace, key)
        entry = {
            "key": key, "namespace": namespace,
            "stored_at": time.time(),
            "payload_sha256": sha256_text(
                json.dumps(payload, sort_keys=True)),
            "payload": payload,
        }
        path.write_text(json.dumps(entry), encoding="utf-8", newline="\n")
        self._bump(namespace, "puts")
        return key

    def get_or_compute(self, namespace, key, compute):
        """Cache-aside: returns (payload, hit_bool)."""
        cached = self.get(namespace, key)
        if cached is not None:
            return cached, True
        payload = compute()
        self.put(namespace, key, payload)
        return payload, False

    def clear(self, namespace=None):
        removed = 0
        if namespace is not None:
            _check_namespace(namespace)
        folders = [self.root / namespace] if namespace else \
            [p for p in self.root.iterdir() if p.is_dir()]
        for folder in folders:
            if folder.is_dir():
                for entry in folder.glob("*.json"):
                    entry.unlink()
                    removed += 1
        return removed

    def summary(self):
        """Hit/miss per namespace + overall hit rate (measured)."""
        namespaces = {}
        hits = misses = 0
        for name, bucket in sorted(self.stats.items()):
            total = bucket["hits"] + bucket["misses"]
            namespaces[name] = {
                **bucket,
                "hit_rate": round(bucket["hits"] / total, 4)
                if total else None,
                "entries": len(list(
                    (self.root / name).glob("*.json")))
                if (self.root / name).is_dir() else 0,
            }
            hits += bucket["hits"]
            misses += bucket["misses"]
        total = hits + misses
        return {"namespaces": namespaces, "hits": hits,
                "misses": misses,
                "hit_rate": round(hits / total, 4) if total else None}

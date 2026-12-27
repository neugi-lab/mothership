"""Module gate: MotherShip as the 24/7 companion gate for
clean custom apps (office/UMKM, clinic, warehouse, ...).

One contract for every usecase app, schema_version 2 manifest:
the app stays sterile (no model/harness knowledge), MotherShip
validates the manifest, a named human consents to the exact
permission set (hash-pinned), health/capabilities are probed
loopback-only, and every agent outcome in the app feeds a
learning ledger. Lessons learned from outcomes stay quarantined
candidates until a named human promotes them; promotion needs
repeated measured success, never a single anecdote, and a
promoted lesson can be revoked (revocation propagates: revoked
lessons never surface again).

Fail-closed: non-loopback URLs, secret-shaped manifest values,
agent permissions that include approve/backup/restore/settings,
or a consent hash that does not match the manifest are refused.
No token is ever stored here; the app agent token lives in the
vault, this registry holds only the manifest + consent + stats.
"""
import contextlib
import hashlib
import json
import os
import pathlib
import re
import secrets
import threading
import time
import urllib.error
import urllib.request

LABEL = ("module gate: custom apps stay clean, MotherShip is "
         "the consent/permission/learning gate; PARTIAL")
SCHEMA_VERSION = 2
HUMAN_ONLY = ("approve", "backup", "restore", "settings")
_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")
_VERSION = re.compile(r"^\d+\.\d+\.\d+(-beta)?$")
_SECRET_SHAPE = re.compile(
    r"(sk-[A-Za-z0-9]{16,}|Bearer\s+[A-Za-z0-9._-]{16,}|"
    r"-----BEGIN|ghp_[A-Za-z0-9]{20,})")
_LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "::1")


class ModuleGateError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _loopback_url(value, field):
    from urllib.parse import urlparse
    if not isinstance(value, str) or not value.strip():
        raise ModuleGateError(f"manifest {field} is required")
    parsed = urlparse(value.strip())
    if parsed.scheme != "http" or parsed.hostname not in _LOOPBACK_HOSTS:
        raise ModuleGateError(
            f"manifest {field} must be http loopback, got "
            f"{value!r}; custom apps are never exposed directly")
    if parsed.username or parsed.password or parsed.query \
            or parsed.fragment:
        raise ModuleGateError(
            f"manifest {field} must not carry credentials/query")
    return value.strip()


def validate_manifest(manifest):
    """Return a normalised manifest or raise ModuleGateError."""
    if not isinstance(manifest, dict):
        raise ModuleGateError("manifest must be a JSON object")
    raw = json.dumps(manifest, sort_keys=True)
    if _SECRET_SHAPE.search(raw):
        raise ModuleGateError(
            "manifest contains a secret-shaped value; tokens "
            "live in the vault, never in a manifest")
    if manifest.get("schema_version") != SCHEMA_VERSION:
        raise ModuleGateError(
            f"manifest schema_version must be {SCHEMA_VERSION}")
    if manifest.get("kind") != "custom-app":
        raise ModuleGateError("manifest kind must be custom-app")
    name = str(manifest.get("name") or "")
    if not _NAME.match(name):
        raise ModuleGateError("manifest name must be a slug")
    version = str(manifest.get("version") or "")
    if not _VERSION.match(version):
        raise ModuleGateError("manifest version must be x.y.z")
    panel = manifest.get("panel") or {}
    if not isinstance(panel, dict):
        raise ModuleGateError("manifest panel must be an object")
    for field in ("url", "embed_url", "health", "capabilities"):
        _loopback_url(panel.get(field), f"panel.{field}")
    _loopback_url(manifest.get("api_base"), "api_base")
    perms = manifest.get("permissions") or {}
    if not isinstance(perms, dict):
        raise ModuleGateError("manifest permissions must be an object")
    for field in ("read", "agent_write", "human_only"):
        value = perms.get(field) or []
        if not isinstance(value, list) or not all(
                isinstance(p, str) for p in value):
            raise ModuleGateError(
                f"permissions.{field} must be a list of strings")
    agent_write = perms.get("agent_write") or []
    banned = set(HUMAN_ONLY) | {"approvals", "approval", "decide",
                                "reject", "delete", "cancel"}
    for perm in agent_write:
        # Exactly "approvals.request" is the safe path: the
        # agent asks, a human decides (proven E2E 22 Dec 2026:
        # request 201, agent decide 403, human approve 200).
        # Every other approvals segment (decide/approve/
        # reject/...) stays banned, as does any compound
        # containing a banned segment.
        if perm.strip().lower() == "approvals.request":
            continue
        segments = re.split(r"[./_-]", perm.lower())
        if banned.intersection(segments):
            raise ModuleGateError(
                f"agent_write must never include {perm!r}: "
                "approve/backup/restore/settings/delete/cancel "
                "are human-only or approval-required; only "
                "'approvals.request' (agent asks, human "
                "decides) is allowed")
    mcp = manifest.get("mcp") or {}
    if not isinstance(mcp, dict):
        raise ModuleGateError("manifest mcp must be an object")
    if str(mcp.get("transport") or "stdio") != "stdio":
        raise ModuleGateError("mcp.transport must be stdio")
    if not str(mcp.get("command") or "").strip():
        raise ModuleGateError("mcp.command is required")
    args = mcp.get("args") or []
    if not isinstance(args, list) or not all(
            isinstance(a, str) for a in args):
        raise ModuleGateError("mcp.args must be a list of strings")
    try:
        tools = int(mcp.get("tools") or 0)
    except (TypeError, ValueError):
        raise ModuleGateError("mcp.tools must be an integer")
    cannot = [str(c).lower() for c in (mcp.get("agent_cannot") or [])]
    missing = [c for c in HUMAN_ONLY if c not in cannot]
    if missing:
        raise ModuleGateError(
            "mcp.agent_cannot must declare human-only: "
            + ", ".join(missing))
    lifecycle = manifest.get("lifecycle") or {}
    for field in ("init", "start", "health", "stop"):
        if not str(lifecycle.get(field) or "").strip():
            raise ModuleGateError(f"lifecycle.{field} is required")
    return {
        "schema_version": SCHEMA_VERSION, "name": name,
        "label": str(manifest.get("label") or name)[:120],
        "kind": str(manifest.get("kind") or "custom-app")[:60],
        "version": version,
        "description": str(manifest.get("description") or "")[:500],
        "panel": {k: panel[k] for k in
                  ("url", "embed_url", "health", "capabilities")},
        "api_base": manifest["api_base"],
        "permissions": {
            "read": [str(p)[:80] for p in (perms.get("read") or [])],
            "agent_write": [str(p)[:80] for p in agent_write],
            "human_only": [str(p)[:80]
                           for p in (perms.get("human_only") or [])],
            "destructive": str(perms.get("destructive") or "")[:200]},
        "mcp": {"transport": "stdio",
                "command": str(mcp["command"])[:200],
                "args": [a[:200] for a in args],
                "tools": tools,
                "agent_cannot": cannot},
        "lifecycle": {k: str(lifecycle[k])[:200] for k in
                      ("init", "start", "health", "stop")},
    }


def permission_hash(manifest):
    """Hash of exactly what the human consents to."""
    norm = validate_manifest(manifest)
    payload = json.dumps(norm, sort_keys=True)
    return hashlib.sha256(payload.encode()).hexdigest()


class ModuleGate:
    """Registry + learning ledger, one JSON store, atomic 0600."""

    def __init__(self, home):
        self.home = pathlib.Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "module-gate.json"
        self._lock = threading.Lock()

    def _load(self):
        if self.path.is_symlink():
            raise ModuleGateError(
                "module registry is a symlink; refusing", 409)
        if not self.path.exists():
            return {"modules": {}, "lessons": []}
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ModuleGateError(
                f"module registry unreadable: {exc}", 409)
        if not isinstance(doc, dict) \
                or not isinstance(doc.get("modules"), dict) \
                or not isinstance(doc.get("lessons"), list):
            raise ModuleGateError("module registry malformed", 409)
        # Audit v0.10.23 #43: deep-validate here, the one
        # owner, so a corrupt entry is an honest 409 instead
        # of a KeyError that drops the HTTP connection.
        def malformed(field):
            raise ModuleGateError(
                f"module registry malformed: {field}", 409)
        for key, entry in doc["modules"].items():
            if not isinstance(entry, dict):
                malformed(f"modules.{key}")
            manifest = entry.get("manifest")
            if not isinstance(manifest, dict):
                malformed(f"modules.{key}.manifest")
            for field in ("label", "version"):
                if not isinstance(manifest.get(field), str):
                    malformed(f"modules.{key}.manifest.{field}")
            panel = manifest.get("panel")
            if not isinstance(panel, dict):
                malformed(f"modules.{key}.manifest.panel")
            for field in ("embed_url", "health"):
                if not isinstance(panel.get(field), str):
                    malformed(
                        f"modules.{key}.manifest.panel.{field}")
            for field in ("permission_hash", "installed_by"):
                if field not in entry:
                    malformed(f"modules.{key}.{field}")
            outcomes = entry.get("outcomes")
            if not isinstance(outcomes, dict) or any(
                    not isinstance(outcomes.get(k), int)
                    or isinstance(outcomes.get(k), bool)
                    for k in ("success", "failure",
                              "correction")):
                malformed(f"modules.{key}.outcomes")
        for index, lesson in enumerate(doc["lessons"]):
            if not isinstance(lesson, dict) or any(
                    not isinstance(lesson.get(k), str)
                    for k in ("id", "module", "text",
                              "status")):
                malformed(f"lessons.{index}")
        return doc

    def _save(self, doc):
        tmp = self.home / f".module-gate-{secrets.token_hex(6)}.tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8",
                           newline="\n") as handle:
                handle.write(json.dumps(doc, indent=1, sort_keys=True))
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        except BaseException:
            with contextlib.suppress(OSError):
                tmp.unlink()
            raise

    # -- install / consent -------------------------------------------
    def panel_origins(self):
        """Exact loopback origins of installed+consented module
        panels, for the page CSP frame-src. Revalidated here so
        a tampered registry can never widen framing beyond
        http loopback with an explicit port."""
        from urllib.parse import urlparse
        origins = set()
        for entry in self._load()["modules"].values():
            url = _loopback_url(
                entry["manifest"]["panel"]["embed_url"],
                "panel.embed_url")
            parsed = urlparse(url)
            if not parsed.port:
                continue
            host = parsed.hostname
            if ":" in host:
                host = f"[{host}]"
            origins.add(f"http://{host}:{parsed.port}")
        return sorted(origins)

    def _probe_url(self, url, timeout=1.5):
        """One bounded loopback GET, redirects refused.
        Returns (status, payload_dict); status 0 = unreachable."""
        from mothership_http_transport import loopback_opener

        def _refuse_redirect(newurl):
            raise ModuleGateError(
                "module probe redirect refused", 409)

        opener = loopback_opener(
            redirect_validator=_refuse_redirect)
        try:
            with opener.open(url, timeout=timeout) as resp:
                body = resp.read(65536)
                code = resp.status
        except urllib.error.HTTPError as exc:
            return exc.code, {}
        except (urllib.error.URLError, OSError, ValueError,
                ModuleGateError):
            return 0, {}
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            payload = {}
        return code, payload if isinstance(payload, dict) else {}

    def probe_manifest(self, norm):
        """Probe health + capabilities of a normalised manifest
        (F-05). Honest marking, never silent: unreachable or
        auth-gated capabilities are reported as unverified, and
        readable capabilities that declare agent_write beyond
        the consented manifest are drift the caller must refuse
        (consent would under-declare real agent power)."""
        panel = norm["panel"]
        h_code, h_body = self._probe_url(
            _loopback_url(panel["health"], "panel.health"))
        health = {
            "status": h_code,
            "ok": h_code == 200 and h_body.get("ok") is True
            and h_body.get("app") == norm["name"]
            and h_body.get("version") == norm["version"],
            "app_version": h_body.get("version"),
            "version_match":
                h_body.get("version") == norm["version"]}
        c_code, caps = self._probe_url(
            _loopback_url(panel["capabilities"],
                           "panel.capabilities"))
        capabilities = {"status": c_code, "readable": c_code == 200,
                        "auth_required": c_code in (401, 403),
                        "app": caps.get("app"),
                        "version": caps.get("version"),
                        "version_match":
                            caps.get("version") == norm["version"],
                        "drift": None}
        if c_code == 200:
            perms = caps.get("permissions") or {}
            def _set(key):
                value = perms.get(key) or []
                return {str(v) for v in value} \
                    if isinstance(value, list) else set()
            declared = norm["permissions"]
            capabilities["drift"] = {
                "agent_write_undeclared": sorted(
                    _set("agent_write")
                    - set(declared["agent_write"])),
                "agent_write_missing": sorted(
                    set(declared["agent_write"])
                    - _set("agent_write")),
                "human_only_undeclared": sorted(
                    _set("human_only")
                    - set(declared["human_only"])),
                "read_undeclared": sorted(
                    _set("agent_read") - set(declared["read"]))}
        warnings = []
        if not health["ok"]:
            warnings.append(
                "health probe did not confirm this app/version "
                f"(status {h_code}); it may not be running yet")
        if capabilities["auth_required"]:
            warnings.append(
                "capabilities need the app agent token, which "
                "the gate does not hold yet; permission drift "
                "is unverified")
        elif not capabilities["readable"]:
            warnings.append(
                "capabilities probe failed "
                f"(status {c_code}); permission drift is "
                "unverified")
        elif capabilities["drift"] and any(
                capabilities["drift"].values()):
            warnings.append(
                "capabilities drift from the manifest: "
                + json.dumps(capabilities["drift"],
                             sort_keys=True))
        return {"health": health, "capabilities": capabilities,
                "warnings": warnings}

    def preview(self, manifest):
        """What the human is asked to consent to, nothing stored."""
        norm = validate_manifest(manifest)
        return {"label": LABEL, "manifest": norm,
                "probe": self.probe_manifest(norm),
                "permission_hash": permission_hash(manifest),
                "consent_text": (
                    f"Install {norm['label']} v{norm['version']}? "
                    "Agent may write: "
                    + (", ".join(norm["permissions"]["agent_write"])
                       or "nothing")
                    + ". Human-only: approve, backup, restore, "
                      "settings. Destructive actions always ask.")}

    def install(self, manifest, consent_hash, by):
        by = str(by or "").strip()
        if not by:
            raise ModuleGateError(
                "install needs a named human consent (--by)")
        norm = validate_manifest(manifest)
        expected = permission_hash(manifest)
        if consent_hash != expected:
            raise ModuleGateError(
                "consent hash does not match this manifest; "
                "preview again and consent to what is shown", 409)
        probe = self.probe_manifest(norm)
        caps = probe["capabilities"]
        if caps["readable"]:
            if caps["app"] != norm["name"] or \
                    not caps["version_match"]:
                raise ModuleGateError(
                    "capabilities identity mismatch: app "
                    f"{caps['app']!r} version "
                    f"{caps['version']!r} != manifest "
                    f"{norm['name']!r} {norm['version']!r}", 409)
            undeclared = (caps["drift"] or {}).get(
                "agent_write_undeclared") or []
            if undeclared:
                raise ModuleGateError(
                    "capabilities declare agent_write beyond "
                    "the consented manifest: "
                    + ", ".join(undeclared)
                    + "; fix the manifest and consent again", 409)
        with self._lock:
            doc = self._load()
            existing = doc["modules"].get(norm["name"])
            if existing:
                old = tuple(int(x) for x in
                            existing["manifest"]["version"].split("."))
                new = tuple(int(x) for x in norm["version"].split("."))
                if new < old:
                    raise ModuleGateError(
                        "module downgrade refused: "
                        f"{existing['manifest']['version']} -> "
                        f"{norm['version']}", 409)
            doc["modules"][norm["name"]] = {
                "manifest": norm, "permission_hash": expected,
                "installed_by": by, "installed_at": time.time(),
                "outcomes": (existing or {}).get(
                    "outcomes", {"success": 0, "failure": 0,
                                 "correction": 0})}
            self._save(doc)
        result = self.status(norm["name"])
        result["probe"] = probe
        return result

    def remove(self, name, by):
        if not str(by or "").strip():
            raise ModuleGateError("remove needs a named human")
        with self._lock:
            doc = self._load()
            if name not in doc["modules"]:
                raise ModuleGateError(f"module {name!r} not installed", 404)
            del doc["modules"][name]
            self._save(doc)
        return {"removed": name, "label": LABEL}

    def status(self, name=None):
        doc = self._load()
        modules = []
        for key in sorted(doc["modules"]):
            if name and key != name:
                continue
            entry = doc["modules"][key]
            modules.append({
                "name": key, "label": entry["manifest"]["label"],
                "version": entry["manifest"]["version"],
                "panel_embed_url":
                    entry["manifest"]["panel"]["embed_url"],
                "permission_hash": entry["permission_hash"],
                "installed_by": entry["installed_by"],
                "outcomes": entry["outcomes"]})
        if name and not modules:
            raise ModuleGateError(f"module {name!r} not installed", 404)
        lessons = [lesson for lesson in doc["lessons"]
                   if lesson["status"] != "revoked"
                   and (not name or lesson["module"] == name)]
        return {"label": LABEL, "modules": modules,
                "lessons": lessons}

    def probe_health(self, name, timeout=3.0):
        """Loopback health probe; redirects never followed."""
        doc = self._load()
        entry = doc["modules"].get(name)
        if not entry:
            raise ModuleGateError(f"module {name!r} not installed", 404)
        url = _loopback_url(
            entry["manifest"]["panel"]["health"], "panel.health")

        from mothership_http_transport import loopback_opener

        def _refuse_redirect(newurl):
            raise ModuleGateError(
                "module health redirect refused", 409)

        opener = loopback_opener(
            redirect_validator=_refuse_redirect)
        try:
            with opener.open(url, timeout=timeout) as resp:
                body = resp.read(65536)
                code = resp.status
        except urllib.error.HTTPError as exc:
            return {"name": name, "ok": False, "status": exc.code}
        except (urllib.error.URLError, OSError, ValueError) as exc:
            return {"name": name, "ok": False,
                    "error": f"{type(exc).__name__}: {exc}"[:200]}
        try:
            payload = json.loads(body.decode("utf-8", "replace"))
        except ValueError:
            payload = {}
        return {"name": name, "ok": code == 200
                and payload.get("ok") is True
                and payload.get("app") == name
                and payload.get("version")
                == entry["manifest"]["version"],
                "status": code,
                "app_version": payload.get("version"),
                "version_match":
                    payload.get("version")
                    == entry["manifest"]["version"]}

    # -- learning ledger ---------------------------------------------
    def record_outcome(self, name, outcome, lesson=""):
        """Feed the organism: success/failure/human correction.

        A lesson text becomes a quarantined candidate, never
        active knowledge by itself."""
        if outcome not in ("success", "failure", "correction"):
            raise ModuleGateError(
                "outcome must be success, failure or correction")
        with self._lock:
            doc = self._load()
            entry = doc["modules"].get(name)
            if not entry:
                raise ModuleGateError(
                    f"module {name!r} not installed", 404)
            entry["outcomes"][outcome] += 1
            candidate = None
            text = str(lesson or "").strip()[:500]
            if text and _SECRET_SHAPE.search(text):
                raise ModuleGateError(
                    "lesson contains a secret-shaped value")
            if text:
                candidate = {
                    "id": secrets.token_hex(6), "module": name,
                    "text": text, "status": "candidate",
                    "evidence": dict(entry["outcomes"]),
                    "created_at": time.time(),
                    "promoted_by": None}
                doc["lessons"].append(candidate)
            self._save(doc)
        return {"name": name, "outcomes": entry["outcomes"],
                "lesson_candidate": candidate, "label": LABEL}

    def promote_lesson(self, lesson_id, by):
        """Human promotion, gated on repeated measured success."""
        by = str(by or "").strip()
        if not by:
            raise ModuleGateError(
                "lesson promotion needs a named human")
        with self._lock:
            doc = self._load()
            for lesson in doc["lessons"]:
                if lesson["id"] != lesson_id:
                    continue
                if lesson["status"] != "candidate":
                    raise ModuleGateError(
                        f"lesson is {lesson['status']}, not candidate",
                        409)
                outcomes = doc["modules"][lesson["module"]]["outcomes"]
                total = sum(outcomes.values())
                if total >= 5 and outcomes["failure"] > outcomes["success"]:
                    raise ModuleGateError(
                        "learning frozen: drift detected in "
                        f"{lesson['module']} (failures exceed "
                        "successes); a human must review before "
                        "any lesson is promoted", 409)
                if outcomes["success"] < 3:
                    raise ModuleGateError(
                        "promotion needs at least 3 measured "
                        f"successes in {lesson['module']}, has "
                        f"{outcomes['success']}; one anecdote is "
                        "not learning", 409)
                lesson["status"] = "promoted"
                lesson["promoted_by"] = by
                lesson["evidence"] = dict(outcomes)
                self._save(doc)
                return lesson
        raise ModuleGateError("lesson not found", 404)

    def revoke_lesson(self, lesson_id, by):
        if not str(by or "").strip():
            raise ModuleGateError("revoke needs a named human")
        with self._lock:
            doc = self._load()
            for lesson in doc["lessons"]:
                if lesson["id"] == lesson_id:
                    lesson["status"] = "revoked"
                    lesson["promoted_by"] = None
                    self._save(doc)
                    return {"revoked": lesson_id, "label": LABEL}
        raise ModuleGateError("lesson not found", 404)

    def active_lessons(self, name=None):
        doc = self._load()
        return [lesson for lesson in doc["lessons"]
                if lesson["status"] == "promoted"
                and (not name or lesson["module"] == name)]

"""Multi-project registry for the local app (one owner, one file).

This is the app's single owner of "which workspace projects
exist and which one is active": a list of human-named folders
(name + absolute path) plus the active project id, persisted
as plain JSON in the MotherShip home (``projects.json``),
written atomically (same-dir temp + fsync + os.replace) under
an in-process lock plus the portable cross-process file lock,
the same persistence shape as the MCP registry. It holds no
secrets: names and paths the human typed into the local,
token-authenticated UI.

Confinement is NOT re-implemented here. A project path is
only a root candidate; every file the editor, terminal, LSP
or debugger touches still goes through the one existing
owner, ``ConfinedWorkspace`` (mothership_workspace), which
refuses traversal, symlink escape, secret-shaped names and
Win32 alias spellings inside whichever root is active. This
registry adds only root-level sanity a folder picker owes:

- the path must exist and be a directory (resolved, so a
  symlinked root is stored as the real folder it names);
- the filesystem root itself is refused (a project is a
  folder, not the whole disk);
- the MotherShip home, anything inside it, and any ancestor
  of it are refused: the home holds the vault, settings and
  approval stores, and opening it (or a parent of it) as an
  editable workspace would put those stores one tree click
  away from the editor and the chat file-write card;
- duplicate resolved paths and duplicate names (casefolded)
  are refused, so the switcher can never show two entries
  that mean the same folder or read as the same project.

Fail-closed: a corrupt or unexpected registry file raises
``ProjectRegistryError`` with a human reason and is never
overwritten or silently reset to empty; list, add, switch
and remove all refuse until a human fixes or deletes the
file. A project whose folder was moved or deleted stays
listed with ``exists: false``; switching to it refuses with
the reason and the previously active project stays active.
"""
import json
import os
import pathlib
import secrets
import threading
import time

from mothership_portable_lock import flock_exclusive

REGISTRY_FILE = "projects.json"
MAX_PROJECTS = 50
MAX_NAME = 80
MAX_PATH = 2000


class ProjectRegistryError(ValueError):
    """Registry refusal with an HTTP status for the app layer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _clean_error(exc):
    return str(exc)[:200]


class ProjectRegistry:
    """Persistent project list + active id; see module docstring."""

    def __init__(self, home):
        self.home = pathlib.Path(home).expanduser()
        self.path = self.home / REGISTRY_FILE
        self._lock = threading.RLock()

    # -- persistence: one writer, atomic replace -------------------
    def _load(self):
        if not self.path.exists():
            return {"version": 1, "active_id": None,
                    "projects": []}
        try:
            data = json.loads(
                self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ProjectRegistryError(
                "Project registry file is unreadable "
                f"({_clean_error(exc)}); refusing to overwrite "
                "it. Fix or delete projects.json in the "
                "MotherShip home, then retry.",
                status=500) from None
        projects = data.get("projects") \
            if isinstance(data, dict) else None
        active_id = data.get("active_id") \
            if isinstance(data, dict) else None
        if not isinstance(projects, list) or not all(
                isinstance(p, dict)
                and isinstance(p.get("id"), str)
                and p["id"].startswith("proj_")
                and isinstance(p.get("name"), str)
                and p["name"].strip()
                and isinstance(p.get("path"), str)
                and p["path"].strip()
                for p in projects) \
                or not (active_id is None
                        or isinstance(active_id, str)):
            raise ProjectRegistryError(
                "Project registry file has an unexpected "
                "shape; refusing to overwrite it. Fix or "
                "delete projects.json in the MotherShip "
                "home, then retry.", status=500)
        ids = [p["id"] for p in projects]
        names = [p["name"].casefold() for p in projects]
        paths = [p["path"] for p in projects]
        if len(set(ids)) != len(ids) \
                or len(set(names)) != len(names) \
                or len(set(paths)) != len(paths):
            raise ProjectRegistryError(
                "Project registry file lists a project "
                "twice; refusing to guess which entry is "
                "real. Fix projects.json in the MotherShip "
                "home, then retry.", status=500)
        if active_id is not None and active_id not in ids:
            raise ProjectRegistryError(
                "Project registry file names an active "
                "project that is not in the list; refusing "
                "to guess. Fix projects.json in the "
                "MotherShip home, then retry.", status=500)
        return {"version": 1, "active_id": active_id,
                "projects": projects}

    def _save(self, data):
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f".projects-{os.getpid()}-"
            f"{secrets.token_hex(4)}.tmp")
        try:
            with open(tmp, "w", encoding="utf-8",
                      newline="\n") as handle:
                json.dump(data, handle, indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
        finally:
            try:
                tmp.unlink()
            except OSError:
                # Temp already replaced or gone; the registry
                # file itself is the state that matters.
                pass
        if os.name != "nt":
            try:
                dir_fd = os.open(self.home, os.O_RDONLY)
                try:
                    os.fsync(dir_fd)
                finally:
                    os.close(dir_fd)
            except OSError:
                # Directory fsync is best-effort durability;
                # the atomic replace already landed.
                pass

    def _mutate(self, fn):
        """fn(data) -> result; reload + save under both locks.

        A corrupt file raises inside _load before fn runs, so
        a mutation can never overwrite state it could not
        read (fail-closed, same rule as the MCP registry)."""
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(
                self.home / ".projects.lock",
                os.O_CREAT | os.O_RDWR, 0o600)
            try:
                flock_exclusive(lock_fd)
                data = self._load()
                result = fn(data)
                self._save(data)
                return result
            except ProjectRegistryError:
                raise
            except OSError as exc:
                raise ProjectRegistryError(
                    "Project registry could not be written "
                    f"({_clean_error(exc)})",
                    status=500) from None
            finally:
                os.close(lock_fd)

    def _read(self):
        with self._lock:
            return self._load()

    # -- validation --------------------------------------------------
    def _validate_root(self, raw_path):
        """Resolved project root, or a human refusal.

        Root-level sanity only; confinement inside the root
        stays with ConfinedWorkspace, the one existing owner."""
        if isinstance(raw_path, os.PathLike):
            raw_path = os.fspath(raw_path)
        if not isinstance(raw_path, str) \
                or not raw_path.strip():
            raise ProjectRegistryError(
                "project path must be a folder path on "
                "this machine")
        if len(raw_path) > MAX_PATH or "\x00" in raw_path:
            raise ProjectRegistryError(
                "project path is too long or contains "
                "refused characters")
        resolved = pathlib.Path(
            raw_path.strip()).expanduser().resolve()
        if not resolved.is_dir():
            raise ProjectRegistryError(
                f"project path is not a folder: {raw_path}")
        if resolved.parent == resolved:
            raise ProjectRegistryError(
                "the filesystem root cannot be a project; "
                "pick the project folder itself")
        home = self.home.resolve()
        if resolved == home or home in resolved.parents \
                or resolved in home.parents:
            raise ProjectRegistryError(
                "that folder contains (or is inside) the "
                "MotherShip home, which holds the vault "
                "and approval stores; pick the project "
                "folder itself, outside the MotherShip "
                "home", status=403)
        return resolved

    @staticmethod
    def _validate_name(raw_name, resolved):
        if raw_name is None or (isinstance(raw_name, str)
                                and not raw_name.strip()):
            name = resolved.name or "project"
        elif not isinstance(raw_name, str):
            raise ProjectRegistryError(
                "project name must be text")
        else:
            name = raw_name.strip()
        if len(name) > MAX_NAME or any(
                ord(c) < 32 for c in name):
            raise ProjectRegistryError(
                f"project name must be 1-{MAX_NAME} "
                "printable characters")
        return name

    # -- views -------------------------------------------------------
    def _view(self, data):
        projects = []
        for entry in data["projects"]:
            projects.append({
                "id": entry["id"],
                "name": entry["name"],
                "path": entry["path"],
                "active": entry["id"] == data["active_id"],
                "exists": pathlib.Path(
                    entry["path"]).is_dir(),
                "added_at": entry.get("added_at")})
        active = next(
            (p for p in projects if p["active"]), None)
        return {"projects": projects,
                "active_id": data["active_id"],
                "active": active}

    def list(self):
        return self._view(self._read())

    def get(self, project_id):
        data = self._read()
        for entry in data["projects"]:
            if entry["id"] == project_id:
                return dict(entry)
        return None

    def active(self):
        data = self._read()
        for entry in data["projects"]:
            if entry["id"] == data["active_id"]:
                return dict(entry)
        return None

    # -- mutations ---------------------------------------------------
    def add(self, raw_path, raw_name=None):
        resolved = self._validate_root(raw_path)
        name = self._validate_name(raw_name, resolved)

        def mutate(data):
            if len(data["projects"]) >= MAX_PROJECTS:
                raise ProjectRegistryError(
                    f"at most {MAX_PROJECTS} projects; "
                    "remove one before adding another",
                    status=409)
            for entry in data["projects"]:
                if entry["path"] == str(resolved):
                    raise ProjectRegistryError(
                        "that folder is already a project "
                        f"({entry['name']}); switch to it "
                        "instead of adding it twice",
                        status=409)
                if entry["name"].casefold() \
                        == name.casefold():
                    raise ProjectRegistryError(
                        f"a project named {name!r} already "
                        "exists; pick a different name",
                        status=409)
            entry = {"id": "proj_" + secrets.token_hex(6),
                     "name": name,
                     "path": str(resolved),
                     "added_at": int(time.time())}
            data["projects"].append(entry)
            # First project added while nothing is active
            # becomes active, so the switcher never leaves a
            # human staring at "no workspace" after adding
            # the folder they just picked.
            if data["active_id"] is None:
                data["active_id"] = entry["id"]
            return self._view(data)

        return self._mutate(mutate)

    def ensure_active(self, raw_path):
        """Register (if new) + activate the folder the human
        named at launch (``app --workspace <dir>``).

        The launch flag is an explicit human act, so it wins
        over the persisted active project; the registry then
        remembers it like any switcher choice. An existing
        entry for the same folder keeps its human-chosen
        name."""
        resolved = self._validate_root(raw_path)

        def mutate(data):
            entry = next(
                (p for p in data["projects"]
                 if p["path"] == str(resolved)), None)
            if entry is None:
                if len(data["projects"]) >= MAX_PROJECTS:
                    raise ProjectRegistryError(
                        f"at most {MAX_PROJECTS} projects; "
                        "remove one before adding another",
                        status=409)
                name = self._validate_name(None, resolved)
                taken = {p["name"].casefold()
                         for p in data["projects"]}
                if name.casefold() in taken:
                    name = f"{name} ({resolved.parent.name})" \
                        [:MAX_NAME]
                entry = {"id": "proj_" + secrets.token_hex(6),
                         "name": name,
                         "path": str(resolved),
                         "added_at": int(time.time())}
                data["projects"].append(entry)
            data["active_id"] = entry["id"]
            return self._view(data)

        return self._mutate(mutate)

    def set_active(self, project_id):
        def mutate(data):
            entry = next(
                (p for p in data["projects"]
                 if p["id"] == project_id), None)
            if entry is None:
                raise ProjectRegistryError(
                    "unknown project; refresh the project "
                    "list and pick again", status=404)
            if not pathlib.Path(entry["path"]).is_dir():
                raise ProjectRegistryError(
                    f"project folder no longer exists: "
                    f"{entry['path']}; the active project "
                    "was not changed", status=409)
            data["active_id"] = entry["id"]
            return self._view(data)

        return self._mutate(mutate)

    def remove(self, project_id):
        """Forget a project. Files on disk are never touched;
        removing the active project leaves none active (the
        app closes its workspace) until a human switches."""
        def mutate(data):
            entry = next(
                (p for p in data["projects"]
                 if p["id"] == project_id), None)
            if entry is None:
                raise ProjectRegistryError(
                    "unknown project; refresh the project "
                    "list and pick again", status=404)
            data["projects"] = [
                p for p in data["projects"]
                if p["id"] != project_id]
            was_active = data["active_id"] == project_id
            if was_active:
                data["active_id"] = None
            view = self._view(data)
            view["removed"] = {"id": entry["id"],
                               "name": entry["name"],
                               "was_active": was_active}
            return view

        return self._mutate(mutate)

"""Wingman lanes + Drone tasks: the fleet, wired honestly.

Design (docs/ARCHITECTURE.md crew section, owner direction 18 Dec 2026):
MotherShip is the one captain; a Drone is an automatic
one-shot background task that hands back and is gone; a
Wingman is a user-created persistent lane (name, role, memory
scope, activity, handoff history) that exists only if the
user wants a team. Zero Wingmen is the default.

What this module wires, measured by tests/test_wingman_fleet.py:

- Lane store: create / rename / kill, max 8 active lanes,
  duplicate names (case-insensitive) refused, secret-shaped
  names/roles refused. Persisted JSON under the app home;
  every mutation reloads under a thread lock + POSIX flock
  (when available) so two app instances on one home cannot
  lose each other's lanes. Windows cross-process locking is
  not proven (in-process lock still applies), stated here.
- Dispatch: one capped model turn per task through the
  injected ``run_turn(prompt, provider_pin, memory_scope)``
  (the app's chat transport: dummy labelled keyless, mock
  labelled in tests, live Savant on the main key, or BYOK
  when the lane pins BYOK and it is ready; a BYOK-pinned lane
  never silently falls back to the main key). The user's
  dispatch tap is the approval for that one turn. A Wingman
  cannot approve anything, widen scopes, or execute file /
  shell / browse actions: the runner produces a report, the
  same honest bound as Discuss background tasks.
- Idempotency: dispatch with the same idempotency_key runs
  the model once, however many concurrent taps arrive
  (duplicate billing is the failure this prevents).
- Kill switch per lane + global stop: queued tasks cancel,
  a running task's result is discarded on completion if the
  lane was killed mid-run (no orphan handoff). Honest bound:
  an in-flight provider call may still finish and bill on
  the user's key; kill stops delivery and all future work,
  it cannot un-spend a call already sent.
- Activity + handoffs per lane (capped), Drone tasks kept as
  task records only (no persistent identity), handoff result
  returns to the captain surface via state().
"""
import json
import os
import pathlib
import threading
import time
import uuid

from mothership_app.chat_transport import MOTHERSHIP_IDENTITY

try:
    import fcntl
except ImportError:  # Windows: in-process lock only.
    fcntl = None

MAX_WINGMEN = 8
MAX_NAME = 60
MAX_ROLE = 200
MAX_PROMPT = 4000
ACTIVITY_CAP = 50
HANDOFF_CAP = 20
TASK_CAP = 100
PROVIDER_PINS = ("main", "byok")


class FleetError(ValueError):
    pass


def _clean_text(value, cap, what):
    text = " ".join(str(value or "").split())
    if not text:
        raise FleetError(f"{what} is required")
    if len(text) > cap:
        raise FleetError(f"{what} is too long (max {cap} chars)")
    # Secret-shaped lane identity is refused at the door, same
    # redactor as chat egress; a name that would be redacted
    # is not stored in any form.
    from .chat_transport import redact_text
    if redact_text(text) != text:
        raise FleetError(
            f"{what} looks like it contains a secret; "
            "secrets belong in the vault, never in a lane name")
    return text


class Fleet:
    """Wingmen + Drones over one persisted store."""

    def __init__(self, home, run_turn, emit=None,
                 record_handoff=None):
        # record_handoff(session_id, text) writes the
        # delivered handoff into the persistent chat
        # session it was dispatched from (chat_sessions
        # owner); optional for lane/unit use.
        self.home = pathlib.Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "fleet.json"
        self._run_turn = run_turn
        self._emit = emit or (lambda kind, summary: None)
        self._record_handoff = record_handoff
        self._lock = threading.RLock()

    # -- persistence (reload-under-lock every mutation) -------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("wingmen", {})
                data.setdefault("tasks", {})
                data.setdefault("global_stopped", False)
                data.setdefault("stop_generation", 0)
                return data
        except (OSError, ValueError):
            pass
        return {"wingmen": {}, "tasks": {},
                "global_stopped": False,
                "stop_generation": 0}

    def _save(self, data):
        tmp = self.path.with_name(
            f".fleet-{os.getpid()}-{uuid.uuid4().hex[:8]}.tmp")
        tmp.write_text(json.dumps(data), encoding="utf-8", newline="\n")
        tmp.replace(self.path)

    def _mutate(self, fn):
        """fn(data) -> result; reload+save atomic under locks."""
        with self._lock:
            lock_fd = None
            if fcntl is not None:
                lock_fd = os.open(
                    self.home / ".fleet.lock",
                    os.O_CREAT | os.O_RDWR, 0o600)
                fcntl.flock(lock_fd, fcntl.LOCK_EX)
            try:
                data = self._load()
                result = fn(data)
                self._save(data)
                return result
            finally:
                if lock_fd is not None:
                    fcntl.flock(lock_fd, fcntl.LOCK_UN)
                    os.close(lock_fd)

    def _read(self):
        with self._lock:
            return self._load()

    # -- wingmen ------------------------------------------------
    def create_wingman(self, name, role="", provider_pin="main"):
        name = _clean_text(name, MAX_NAME, "Wingman name")
        role = _clean_text(role, MAX_ROLE, "Wingman role") \
            if str(role or "").strip() else ""
        if provider_pin not in PROVIDER_PINS:
            raise FleetError(
                "provider_pin must be 'main' (captain key) "
                "or 'byok' (your other-model key)")
        wid = "wm_" + uuid.uuid4().hex[:12]

        def fn(data):
            active = [w for w in data["wingmen"].values()
                      if w["status"] == "active"]
            if len(active) >= MAX_WINGMEN:
                raise FleetError(
                    f"fleet is full ({MAX_WINGMEN} active "
                    "Wingmen); kill one before creating more")
            if any(w["name"].lower() == name.lower()
                   for w in active):
                raise FleetError(
                    f"a Wingman named {name!r} already exists")
            if data["global_stopped"]:
                raise FleetError(
                    "global stop is on; resume the fleet first")
            wingman = {
                "id": wid, "name": name, "role": role,
                "provider_pin": provider_pin,
                "memory_scope": f"wingman-{wid[3:]}",
                "status": "active", "created_at": time.time(),
                "activity": [], "handoffs": []}
            self._activity(wingman, "created",
                           f"Wingman {name} created "
                           f"(pin {provider_pin})")
            data["wingmen"][wid] = wingman
            return dict(wingman)
        created = self._mutate(fn)
        self._emit("fleet.wingman_created",
                   f"Wingman created: {name}")
        return {"wingman": self._wingman_view(created),
                "label": f"Wingman {name} is on the fleet. "
                         "It runs only when you dispatch to "
                         "it; kill switch is on its card."}

    def rename_wingman(self, wingman_id, name):
        name = _clean_text(name, MAX_NAME, "Wingman name")

        def fn(data):
            wingman = self._get(data, wingman_id)
            if wingman["status"] != "active":
                raise FleetError("that Wingman was killed")
            if any(w["id"] != wingman_id
                   and w["status"] == "active"
                   and w["name"].lower() == name.lower()
                   for w in data["wingmen"].values()):
                raise FleetError(
                    f"a Wingman named {name!r} already exists")
            wingman["name"] = name
            self._activity(wingman, "renamed",
                           f"Renamed to {name}")
            return dict(wingman)
        renamed = self._mutate(fn)
        return {"wingman": self._wingman_view(renamed)}

    def kill_wingman(self, wingman_id):
        def fn(data):
            wingman = self._get(data, wingman_id)
            if wingman["status"] == "killed":
                return dict(wingman), 0
            wingman["status"] = "killed"
            wingman["killed_at"] = time.time()
            cancelled = 0
            for task in data["tasks"].values():
                if task.get("wingman_id") == wingman_id \
                        and task["status"] == "queued":
                    task["status"] = "cancelled"
                    task["stage"] = "cancelled"
                    task["finished_at"] = time.time()
                    cancelled += 1
            self._activity(
                wingman, "killed",
                f"Killed by captain; {cancelled} queued "
                "task(s) cancelled, running result will be "
                "discarded")
            return dict(wingman), cancelled
        wingman, cancelled = self._mutate(fn)
        self._emit("fleet.wingman_killed",
                   f"Wingman killed: {wingman['name']}")
        return {"wingman": self._wingman_view(wingman),
                "cancelled_queued": cancelled,
                "label": "Kill switch on: no new work, queued "
                         "work cancelled, a running call may "
                         "still finish on your key but its "
                         "result is discarded, never handed "
                         "off."}

    def global_stop(self):
        def fn(data):
            data["global_stopped"] = True
            # Generation: a task dispatched before this stop
            # stays discarded even if resume happens before
            # it finishes (stop->resume race).
            data["stop_generation"] = int(
                data.get("stop_generation") or 0) + 1
            cancelled = 0
            for task in data["tasks"].values():
                if task["status"] == "queued":
                    task["status"] = "cancelled"
                    task["stage"] = "cancelled"
                    task["finished_at"] = time.time()
                    cancelled += 1
            return cancelled
        cancelled = self._mutate(fn)
        self._emit("fleet.global_stop",
                   "Fleet global stop")
        return {"global_stopped": True,
                "cancelled_queued": cancelled,
                "label": "Global stop: no dispatch or Drone "
                         "runs until you resume; running "
                         "calls may finish but results are "
                         "discarded."}

    def cancel_task(self, task_id):
        """Stop one Drone/Wingman task; the lane stays alive.

        Queued cancels immediately. Running sets
        cancel_requested: finish discards the result and
        writes no handoff. An in-flight provider call may
        still finish and bill; that bound is labelled.
        """
        def fn(data):
            task = data["tasks"].get(task_id)
            if task is None:
                raise FleetError("unknown task")
            if task["status"] == "queued":
                task["status"] = "cancelled"
                task["stage"] = "cancelled"
                task["finished_at"] = time.time()
                task["error"] = "cancelled before it ran"
            elif task["status"] == "running":
                task["cancel_requested"] = True
                task["stage"] = "cancelling"
            return dict(task)
        task = self._mutate(fn)
        self._emit("fleet.task_cancelled",
                   f"Task cancelled: {task_id}")
        return {"task": self._task_view(task),
                "label": "Task stopped: result will be "
                         "discarded, no handoff. A provider "
                         "call already sent may still finish "
                         "and bill. The lane stays alive."}

    def resume(self):
        self._mutate(lambda data: data.update(
            global_stopped=False))
        return {"global_stopped": False,
                "label": "Fleet resumed. Killed Wingmen stay "
                         "killed; create a fresh lane if you "
                         "want that role back."}

    # -- dispatch / drone ----------------------------------------
    def dispatch(self, prompt, wingman_id=None,
                 idempotency_key=None, provider_pin=None,
                 session_id=None):
        """One task: Wingman lane, or Drone when no wingman."""
        prompt = " ".join(str(prompt or "").split())
        if not prompt:
            raise FleetError("task prompt is required")
        if len(prompt) > MAX_PROMPT:
            raise FleetError("task prompt is too long")
        if idempotency_key is not None and (
                not isinstance(idempotency_key, str)
                or not idempotency_key.strip()
                or len(idempotency_key) > 128):
            raise FleetError("idempotency_key is malformed")
        task_id = "task_" + uuid.uuid4().hex[:12]

        def fn(data):
            if idempotency_key:
                for task in data["tasks"].values():
                    if task.get("idempotency_key") \
                            == idempotency_key:
                        return dict(task), False
            if data["global_stopped"]:
                raise FleetError(
                    "global stop is on; resume the fleet first")
            wingman = None
            pin = provider_pin or "main"
            scope = "personal"
            if wingman_id:
                wingman = self._get(data, wingman_id)
                if wingman["status"] != "active":
                    raise FleetError(
                        "that Wingman was killed; dispatch "
                        "refused, nothing ran")
                pin = wingman["provider_pin"]
                scope = wingman["memory_scope"]
            elif pin not in PROVIDER_PINS:
                raise FleetError(
                    "provider_pin must be 'main' or 'byok'")
            if len(data["tasks"]) >= TASK_CAP:
                done = sorted(
                    (t for t in data["tasks"].values()
                     if t["status"] in ("done", "failed",
                                        "cancelled")),
                    key=lambda t: t["created_at"])
                for old in done[:len(data["tasks"])
                                - TASK_CAP + 1]:
                    del data["tasks"][old["id"]]
            task = {
                "id": task_id,
                "kind": "wingman" if wingman else "drone",
                "wingman_id": wingman_id,
                "wingman_name": (wingman or {}).get("name"),
                "prompt": prompt, "provider_pin": pin,
                "memory_scope": scope,
                "idempotency_key": idempotency_key,
                "session_id": session_id,
                "session_saved": None,
                "session_error": None,
                "status": "queued", "stage": "queued",
                "stop_generation": int(
                    data.get("stop_generation") or 0),
                "cancel_requested": False,
                "progress": 10, "created_at": time.time(),
                "finished_at": None, "result": None,
                "error": None}
            data["tasks"][task_id] = task
            if wingman:
                self._activity(wingman, "dispatch",
                               "Task dispatched: "
                               + prompt[:120])
            return dict(task), True
        task, fresh = self._mutate(fn)
        if not fresh:
            return {"task": self._task_view(task),
                    "duplicate": True,
                    "label": "Same idempotency key: the "
                             "existing task is returned, the "
                             "model was not run again."}
        self._emit("fleet.task_started",
                   f"{task['kind']} task started: "
                   + prompt[:120])
        thread = threading.Thread(
            target=self._work, args=(task["id"],), daemon=True,
            name=f"mothership-{task['id']}")
        thread.start()
        return {"task": self._task_view(task),
                "duplicate": False,
                "label": ("Drone launched: one-shot, hands "
                          "back here and is gone."
                          if task["kind"] == "drone" else
                          "Dispatched to Wingman "
                          f"{task['wingman_name']}; handoff "
                          "returns to the captain.")}

    def _work(self, task_id):
        def claim(data):
            task = data["tasks"].get(task_id)
            if task is None or task["status"] != "queued":
                return None
            task["status"] = "running"
            task["stage"] = "model working"
            task["progress"] = 60
            return dict(task)
        task = self._mutate(claim)
        if task is None:
            return
        lane = (f"Wingman {task['wingman_name']}"
                if task["kind"] == "wingman" else "Drone")
        prompt = (
            f"You are a {lane} lane inside NeuGI MotherShip, "
            "working for the captain. " + MOTHERSHIP_IDENTITY
            + " Do this one task and "
            "report the result concretely. State plainly what "
            "was and was not done; never claim files were "
            "edited, commands ran, or pages browsed unless a "
            "tool result proves it. If the task needs a "
            "file written, emit a mothership-file proposal "
            "block (see system prompt): it becomes an "
            "approval card for the captain, it is not "
            f"written yet.\nTask: {task['prompt']}")
        try:
            result = self._run_turn(
                prompt, task["provider_pin"],
                task["memory_scope"])
            answer = str(result.get("answer") or "").strip()
            if not answer:
                raise FleetError("lane turn returned empty")
            outcome = {"answer": answer,
                       "mode": result.get("mode"),
                       "model": result.get("model"),
                       "usage": result.get("usage") or {}}
            error = None
        except Exception as exc:
            outcome, error = None, str(exc)[:300]

        def finish(data):
            current = data["tasks"].get(task_id)
            if current is None:
                return "gone"
            wingman = data["wingmen"].get(
                current.get("wingman_id") or "")
            killed = data["global_stopped"] or \
                current.get("cancel_requested") or \
                int(current.get("stop_generation") or 0) < \
                int(data.get("stop_generation") or 0) or (
                wingman is not None
                and wingman["status"] == "killed")
            current["finished_at"] = time.time()
            current["progress"] = 100
            if killed:
                current["status"] = "cancelled"
                current["stage"] = "cancelled"
                current["result"] = None
                current["error"] = (
                    "discarded: lane killed / global stop "
                    "while running; no handoff delivered")
                if wingman:
                    self._activity(
                        wingman, "discarded",
                        "Running result discarded after kill")
                return "cancelled"
            if error is not None:
                current["status"] = "failed"
                current["stage"] = "failed"
                current["error"] = error
                if wingman:
                    self._activity(wingman, "failed",
                                   "Task failed: " + error[:120])
                return "failed"
            current["status"] = "done"
            current["stage"] = "done"
            current["result"] = outcome
            if current.get("session_id") and \
                    self._record_handoff is not None:
                # Inside finish: a killed/discarded result
                # never reaches here, so no orphan handoff
                # lands in the captain's session either.
                kind = ("Drone" if current["kind"] == "drone"
                        else "Wingman")
                try:
                    self._record_handoff(
                        current["session_id"],
                        f"{kind} handoff: "
                        f"{current['prompt']}\n"
                        f"{outcome['answer']}")
                    current["session_saved"] = True
                except Exception as exc:
                    current["session_saved"] = False
                    current["session_error"] = \
                        str(exc)[:300]
            if wingman:
                wingman["handoffs"] = (
                    wingman["handoffs"] + [{
                        "task_id": task_id,
                        "at": time.time(),
                        "answer": outcome["answer"][:2000],
                        "mode": outcome["mode"],
                        "model": outcome["model"]}])[
                    -HANDOFF_CAP:]
                self._activity(wingman, "handoff",
                               "Handoff delivered to captain")
            return "done"
        status = self._mutate(finish)
        self._emit(f"fleet.task_{status}",
                   f"{lane} task {status}: "
                   + task["prompt"][:120])

    # -- views ----------------------------------------------------
    @staticmethod
    def _get(data, wingman_id):
        wingman = data["wingmen"].get(wingman_id or "")
        if wingman is None:
            raise FleetError("unknown Wingman")
        return wingman

    @staticmethod
    def _activity(wingman, kind, summary):
        wingman["activity"] = (wingman["activity"] + [{
            "at": time.time(), "kind": kind,
            "summary": summary[:240]}])[-ACTIVITY_CAP:]

    @staticmethod
    def _wingman_view(wingman):
        return {k: wingman.get(k) for k in (
            "id", "name", "role", "provider_pin",
            "memory_scope", "status", "created_at",
            "killed_at", "activity", "handoffs")}

    @staticmethod
    def _task_view(task):
        return {k: task.get(k) for k in (
            "id", "kind", "wingman_id", "wingman_name",
            "prompt", "provider_pin", "status", "stage",
            "progress", "created_at", "finished_at",
            "session_id", "session_saved", "session_error",
            "result", "error")}

    def state(self):
        data = self._read()
        wingmen = sorted(data["wingmen"].values(),
                         key=lambda w: w["created_at"])
        tasks = sorted(data["tasks"].values(),
                       key=lambda t: t["created_at"],
                       reverse=True)[:20]
        return {
            "global_stopped": data["global_stopped"],
            "wingmen": [self._wingman_view(w)
                        for w in wingmen],
            "active_wingmen": sum(
                1 for w in wingmen
                if w["status"] == "active"),
            "tasks": [self._task_view(t) for t in tasks],
            "label": "MotherShip captain, one door. Drone = "
                     "one-shot background task. Wingman = "
                     "persistent lane you created (zero by "
                     "default), main key by default or BYOK "
                     "pinned, kill switch per lane plus "
                     "global stop. Lanes produce reports; "
                     "they cannot approve their own risky "
                     "actions or edit files/run shell "
                     "directly; a lane may propose a file "
                     "write as an approval card for the "
                     "captain."}

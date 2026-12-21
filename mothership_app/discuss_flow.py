"""Discuss -> one-tap options -> gas -> background -> handoff.

The companion loop the founder asked for (18 Dec 2026): brainstorm in
discuss mode with NO execution, get clickable A/B/gas options,
tap gas and the work runs in the background with visible
status/progress, the result comes back to chat as a handoff
report, and a proactive follow-through suggests the next step.

Built only from modules that already exist:

- ``mothership_core_session.CoreSession``: lane discuss is
  read-only (guard_write refuses discuss items), options are
  bound to option_id + lane + scope_hash, a preference verdict
  records without executing, an execute verdict ("gas") enters
  the build lane and still passes the approval gate (the gas
  tap is that approval, consumed once).
- ``mothership_proactive`` HandoffEngine (via ProactiveEngine):
  background jobs are queued/claimed/completed there, deduped,
  results enter only with a verified citation.
- ``FollowThrough.anticipate``: handoff_done maps to the
  prepared next-step suggestion; never executes by itself.

Honest bounds: the background worker is one capped chat turn in
build mode on the same transport as chat (dummy labelled
keyless, mock labelled in tests, live Savant on the user's own
SubQ key). It produces a report; it cannot edit files
directly (a mothership-file proposal becomes an approval
card for the captain, v0.10.5), run
shell, or browse. Options parsed from the model's OPTIONS line
are labelled ``answer``; when the answer carries none (dummy
mode always), deterministic template options are offered and
labelled ``template`` -- never presented as the model's words.
Progress percent is stage-based (queued/running/model/done),
not a time estimate.
"""
import copy
import json
import pathlib
import re
import threading
import time
import uuid

from mothership_core_session import CoreSession, Lane

MAX_TOPIC_CHARS = 2000
_OPTION_LINE = re.compile(r"(?im)^\s*OPTIONS:\s*(.+)$")
_LETTER_LINE = re.compile(
    r"(?im)^\s*(?:[A-D]|[1-4])[.)]\s+(.{4,200})$")


def extract_options(answer):
    """Options the answer itself offered, or [] (never invented)."""
    match = _OPTION_LINE.search(answer or "")
    if match:
        parts = [p.strip(" -*") for p in match.group(1).split("|")]
        parts = [p for p in parts if 3 <= len(p) <= 200]
        if len(parts) >= 2:
            return parts[:4]
    letters = [m.strip() for m in _LETTER_LINE.findall(answer or "")]
    letters = [x for x in letters if not x.upper().startswith("OPTIONS")]
    if len(letters) >= 2:
        return letters[:4]
    return []


def strip_option_line(answer):
    return _OPTION_LINE.sub("", answer or "").strip()


def template_options(topic, lang="en"):
    topic = " ".join((topic or "").split())[:90]
    if lang == "id":
        return [f"Gas: kerjakan sekarang: {topic}",
                f"Riset dulu sebelum eksekusi: {topic}",
                "Tunda, simpan sebagai catatan diskusi"]
    return [f"Do it now: {topic}",
            f"Research first, then decide: {topic}",
            "Park it as a discussion note"]


def follow_options(lang="en"):
    if lang == "id":
        return ["Lanjut: perdalam hasil ini jadi langkah berikut",
                "Ringkas hasil ini jadi catatan singkat",
                "Selesai, cukup sampai di sini"]
    return ["Continue: deepen this result into the next step",
            "Summarize this result into a short note",
            "Done, stop here"]


class DiscussFlow:
    """One discuss session + persisted options/choices/tasks."""

    def __init__(self, home, run_turn, engine, pin_citation,
                 emit=None, lang="en", record_turn=None,
                 record_handoff=None):
        # record_turn(session_id, user, assistant) and
        # record_handoff(session_id, text) write into the
        # persistent chat session owner (chat_sessions.py)
        # when the discuss call carried a session_id; both
        # are optional so lane/unit use stays session-free.
        # run_turn(prompt, composer_mode) -> dict with answer,
        # mode, model, usage (raises ValueError with a human
        # message on failure). engine: ProactiveEngine.
        # pin_citation(source_text, quote) -> citation dict.
        self.home = pathlib.Path(home)
        self.home.mkdir(parents=True, exist_ok=True)
        self.path = self.home / "discuss-flow.json"
        self._run_turn = run_turn
        self._engine = engine
        self._pin = pin_citation
        self._emit = emit or (lambda kind, summary: None)
        self._record_turn = record_turn
        self._record_handoff = record_handoff
        self.lang = lang
        self.session = CoreSession(mode="hybrid")
        self._lock = threading.Lock()
        self._store = self._load()
        # Idempotency for client retries (auditor P1 #5,
        # 21 Dec 2026): the first discuss call is a full
        # model turn and used to die on the UI's 5 s fetch
        # timeout while the server kept working; a blind
        # retry then ran the model again and minted a
        # second option set. A retry carrying the same
        # request_id now joins the in-flight call (or
        # replays its result) instead: exactly one model
        # run, one option set. Failures are not cached, so
        # a later retry after a real error re-runs honestly
        # (the UI only auto-retries on timeout, never on
        # HTTP errors such as 429).
        self._discuss_requests = {}
        self._discuss_requests_lock = threading.Lock()

    # -- persistence -------------------------------------------------
    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                data.setdefault("options", {})
                data.setdefault("choices", [])
                data.setdefault("tasks", {})
                data.setdefault("current_scope", None)
                data.setdefault("current_topic", "")
                return data
        except (OSError, ValueError):
            pass
        return {"options": {}, "choices": [], "tasks": {},
                "current_scope": None, "current_topic": ""}

    def _save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._store), encoding="utf-8",
                       newline="\n")
        tmp.replace(self.path)

    # -- discuss ------------------------------------------------------
    def discuss(self, message, request_id=None,
                session_id=None):
        message = " ".join(str(message or "").split())
        if not isinstance(request_id, str) \
                or not request_id.strip() \
                or len(request_id) > 128:
            request_id = None
        if request_id is None:
            return self._discuss_once(message, session_id)
        with self._discuss_requests_lock:
            entry = self._discuss_requests.get(request_id)
            if entry is None:
                entry = {"message": (message, session_id),
                         "event": threading.Event(),
                         "result": None, "error": None}
                self._discuss_requests[request_id] = entry
                # Bound the replay cache; in-flight entries
                # are never evicted.
                done = [k for k, v in
                        self._discuss_requests.items()
                        if v["event"].is_set()]
                for key in done[:-32]:
                    del self._discuss_requests[key]
                owner = True
            else:
                owner = False
        if entry["message"] != (message, session_id):
            raise ValueError(
                "request_id already used for a different "
                "discuss topic; send a fresh request")
        if not owner:
            # Join the in-flight (or finished) call: wait
            # for its outcome instead of running the model
            # a second time. The bound exceeds the provider
            # timeout plus the one empty-reply retry.
            if not entry["event"].wait(timeout=300):
                raise ValueError(
                    "the first discuss call is still running "
                    "after 300 seconds; check the Discuss "
                    "card before sending again")
            if entry["error"] is not None:
                raise entry["error"]
            return copy.deepcopy(entry["result"])
        try:
            result = self._discuss_once(message, session_id)
        except BaseException as exc:
            entry["error"] = exc
            entry["event"].set()
            with self._discuss_requests_lock:
                # Failures are not replayed: drop the entry
                # so a deliberate later retry re-runs.
                self._discuss_requests.pop(request_id, None)
            raise
        entry["result"] = result
        entry["event"].set()
        return copy.deepcopy(result)

    def _discuss_once(self, message, session_id=None):
        if not message:
            raise ValueError("type a discussion topic first")
        if len(message) > MAX_TOPIC_CHARS:
            raise ValueError("topic too long for one discuss turn")
        with self._lock:
            scope_hash = self.session.begin_turn(
                {"discuss": message})
            item = self.session.submit(message)
            # Lane proof: discuss can never write/execute.
            try:
                self.session.guard_write(item.item_id)
                lane_readonly = False
            except Exception:
                lane_readonly = True
        prompt = (
            message + "\n\nDiscuss and brainstorm only; do not "
            "execute anything. End your reply with one line: "
            "OPTIONS: <option A> | <option B> | <option C> "
            "with concrete next steps I can tap.")
        result = self._run_turn(prompt, "discuss")
        answer = strip_option_line(result["answer"])
        labels = extract_options(result["answer"])
        source = "answer" if labels else "template"
        if not labels:
            labels = template_options(message, self.lang)
        with self._lock:
            self.session.complete(item.item_id, reply=answer)
            offered = self.session.offer_options(
                labels, lane=Lane.DISCUSS)
            options = []
            for opt in offered:
                record = {"option_id": opt.option_id,
                          "label": opt.label, "lane": "discuss",
                          "scope_hash": scope_hash,
                          "kind": "discuss", "source": source,
                          "session_id": session_id,
                          "consumed": False, "preference": False,
                          "created_at": time.time()}
                self._store["options"][opt.option_id] = record
                options.append(record)
            self._store["current_scope"] = scope_hash
            self._store["current_topic"] = message
            self._save()
        session_saved, session_error = None, None
        if session_id and self._record_turn is not None:
            try:
                self._record_turn(session_id, message, answer)
                session_saved = True
            except Exception as exc:
                # The answer already happened; a save
                # failure is reported on the result, never
                # hidden and never a second model run.
                session_saved = False
                session_error = str(exc)[:300]
        self._emit("discuss.answered",
                   f"Discuss answered ({result['mode']}), "
                   f"{len(options)} options offered ({source})")
        return {"answer": answer, "mode": result["mode"],
                "model": result.get("model"),
                "usage": result.get("usage") or {},
                "lane": "discuss", "executed": False,
                "lane_readonly": lane_readonly,
                "scope_hash": scope_hash,
                "session_id": session_id,
                "session_saved": session_saved,
                "session_error": session_error,
                "options": options, "options_source": source,
                "label": "Discussed only; nothing ran. "
                         "Prefer this records your choice. "
                         "Run in background (Gas) starts an "
                         "option, with the same approval "
                         "rules as chat."}

    # -- choose / gas --------------------------------------------------
    def choose(self, option_id, scope_hash, execute):
        with self._lock:
            record = self._store["options"].get(option_id)
            if record is None:
                raise ValueError("unknown option; discuss again")
            if scope_hash != record["scope_hash"] or \
                    record["scope_hash"] != \
                    self._store["current_scope"]:
                raise ValueError(
                    "stale option: the discussion moved on, "
                    "nothing was executed")
            if execute and record["consumed"]:
                raise ValueError(
                    "option already gassed once; discuss again "
                    "for a fresh option")
            # Core verdict when the live session still holds the
            # option (restart rehydrates from the store above,
            # same scope/consumed rules enforced there).
            core_item = None
            try:
                core_item = self.session.verdict(
                    option_id, scope_hash, execute=bool(execute),
                    lane=Lane.DISCUSS)
            except Exception:
                core_item = None
            choice = {"option_id": option_id,
                      "label": record["label"],
                      "execute": bool(execute),
                      "at": time.time(),
                      "core_item": getattr(core_item, "item_id",
                                           None)}
            self._store["choices"].append(choice)
            if not execute:
                record["preference"] = True
                self._save()
                self._emit("discuss.choice",
                           "Preference recorded: "
                           + record["label"][:120])
                return {"choice": choice, "executed": False,
                        "label": "Preference recorded; "
                                 "nothing ran. Run in "
                                 "background (Gas) starts it."}
            record["consumed"] = True
            task_id = "bg_" + uuid.uuid4().hex[:12]
            task = {"id": task_id, "option_id": option_id,
                    "label": record["label"],
                    "topic": self._store["current_topic"],
                    "status": "queued", "progress": 10,
                    "stage": "queued", "steps": [
                        {"at": time.time(), "step": "queued"}],
                    "created_at": time.time(),
                    "session_id": record.get("session_id"),
                    "session_saved": None,
                    "session_error": None,
                    "result": None, "error": None,
                    "handoff_id": None, "follow": None}
            self._store["tasks"][task_id] = task
            self._save()
            approval_id = None
            if core_item is not None:
                pending = [a for a in
                           self.session.approval_pending()
                           if a.item_id == core_item.item_id]
                if pending:
                    # The gas tap IS the approval, consumed once.
                    self.session.approve(pending[0].approval_id)
                    approval_id = pending[0].approval_id
            task["approval_id"] = approval_id
            self._save()
        self._emit("background.started",
                   "Background task started: "
                   + record["label"][:120])
        thread = threading.Thread(
            target=self._work, args=(task_id,), daemon=True,
            name=f"mothership-{task_id}")
        thread.start()
        return {"choice": choice, "executed": True,
                "task": self._task_view(task),
                "label": "Running in the background (Gas). "
                         "Progress and the final report "
                         "appear here and in chat."}

    def _set_task(self, task_id, **fields):
        with self._lock:
            task = self._store["tasks"][task_id]
            task.update(fields)
            if "stage" in fields:
                task["steps"].append(
                    {"at": time.time(), "step": fields["stage"]})
            self._save()
            return dict(task)

    def _work(self, task_id):
        with self._lock:
            task = dict(self._store["tasks"][task_id])
        engine = self._engine()
        job = None
        try:
            job = engine.handoffs.enqueue(
                f"Background task: {task['label']} "
                f"(topic: {task['topic']})",
                dedup_key=task_id)
            self._set_task(task_id, status="running",
                           progress=40, stage="running",
                           handoff_id=job["id"])
            engine.handoffs.claim(job["id"], "discuss-flow")
            self._set_task(task_id, progress=60,
                           stage="model working")
            prompt = (
                f"Execute this chosen option and report the "
                f"result concretely: {task['label']}\n"
                f"Discussion topic: {task['topic']}\n"
                "Produce the deliverable/report itself. State "
                "plainly what was and was not done; never claim "
                "files were edited or commands ran unless a "
                "tool result proves it. If a file should be "
                "written, emit a mothership-file proposal "
                "block: it becomes an approval card, not a "
                "write.")
            result = self._run_turn(prompt, "build")
            answer = result["answer"].strip()
            if not answer:
                raise ValueError("background turn returned "
                                 "an empty result")
            choice_text = (f"User tapped Gas on option: "
                           f"{task['label']}")
            citation = self._pin(
                choice_text + f"\nTopic: {task['topic']}",
                choice_text)
            engine.handoffs.complete(job["id"], answer,
                                     [citation])
            follow = self._offer_follow(task, answer)
            session_saved, session_error = None, None
            if task.get("session_id") and \
                    self._record_handoff is not None:
                try:
                    self._record_handoff(
                        task["session_id"],
                        f"Handoff: {task['label']}\n{answer}")
                    session_saved = True
                except Exception as exc:
                    session_saved = False
                    session_error = str(exc)[:300]
            self._set_task(
                task_id, status="done", progress=100,
                session_saved=session_saved,
                session_error=session_error,
                stage="done", finished_at=time.time(),
                result={"answer": answer,
                        "mode": result["mode"],
                        "model": result.get("model"),
                        "usage": result.get("usage") or {}},
                follow=follow)
            self._emit("background.done",
                       "Background task done: "
                       + task["label"][:120])
        except Exception as exc:
            message = str(exc)[:300] or type(exc).__name__
            if job is not None:
                try:
                    engine.handoffs.fail(job["id"], message)
                except Exception:
                    pass
            self._set_task(task_id, status="failed",
                           progress=100, stage="failed",
                           finished_at=time.time(),
                           error=message)
            self._emit("background.failed",
                       "Background task failed: " + message[:120])

    def _offer_follow(self, task, answer):
        engine = self._engine()
        suggestions = engine.followthrough.anticipate([{
            "kind": "handoff_done",
            "title": task["label"]}])
        with self._lock:
            scope_hash = self.session.begin_turn(
                {"followthrough": task["id"]})
            offered = self.session.offer_options(
                follow_options(self.lang), lane=Lane.DISCUSS)
            options = []
            for opt in offered:
                record = {"option_id": opt.option_id,
                          "label": opt.label, "lane": "discuss",
                          "scope_hash": scope_hash,
                          "kind": "followthrough",
                          "source": "template",
                          "session_id": task.get("session_id"),
                          "consumed": False, "preference": False,
                          "created_at": time.time()}
                self._store["options"][opt.option_id] = record
                options.append(record)
            self._store["current_scope"] = scope_hash
            self._store["current_topic"] = task["label"]
            self._save()
        self._emit("followthrough.offered",
                   "Follow-through options offered after: "
                   + task["label"][:100])
        return {"suggestions": suggestions,
                "options": options, "scope_hash": scope_hash,
                "label": "Suggested next steps; nothing "
                         "runs until you choose Run in "
                         "background (Gas)."}

    # -- state ---------------------------------------------------------
    def _task_view(self, task):
        return {k: task.get(k) for k in (
            "id", "option_id", "label", "topic", "status",
            "progress", "stage", "steps", "created_at",
            "finished_at", "result", "error", "handoff_id",
            "session_id", "session_saved", "session_error",
            "follow")}

    def state(self):
        with self._lock:
            options = [o for o in self._store["options"].values()
                       if o["scope_hash"] ==
                       self._store["current_scope"]]
            tasks = sorted(self._store["tasks"].values(),
                           key=lambda t: t["created_at"],
                           reverse=True)[:20]
            return {
                "lane": "discuss",
                "current_topic": self._store["current_topic"],
                "scope_hash": self._store["current_scope"],
                "options": options,
                "choices": self._store["choices"][-20:],
                "tasks": [self._task_view(t) for t in tasks],
                "label": "Discuss first; nothing runs "
                         "until you choose Run in "
                         "background (Gas). The report "
                         "returns here and to chat."}

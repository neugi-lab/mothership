"""Persistent chat sessions for the local app (one owner).

Before this module the app chat was amnesiac: ``chatHistory``
lived in the page, a reload lost the conversation, and the
CLI ``SessionStore`` (mothership_organism/sessions.py) was
never wired to the app. This store is the app's single owner
of saved chat sessions: a list of sessions (id, title,
timestamps, user/assistant messages) persisted as plain JSON
in the MotherShip home (``chat-sessions.json``), written
atomically (same-dir temp + fsync + os.replace, mode 0600)
under an in-process lock plus the portable cross-process
file lock, the same persistence shape as the project and
MCP registries. It holds no secrets beyond what the human
typed into chat and what the model answered; the file is
0600 because conversations are private by default.

Confinement: a session id is only ever a lookup key into
this one file, never a path. Ids are minted here
(``chat_`` + 16 hex chars) and every caller-supplied id is
validated against that exact shape before lookup, so
traversal spellings, separators and oversized ids are
refused before they touch the store.

Caps (bounded growth, honest behaviour):
- at most ``MAX_SESSIONS`` sessions; creating one more is
  refused with the reason (delete one first), never a
  silent eviction of a conversation the human kept;
- at most ``MAX_MESSAGES`` messages per session; appending
  past the cap trims the oldest messages (rolling window),
  because refusing to record a turn that already happened
  would desync the saved chat from the screen;
- each stored message is capped at ``MAX_CONTENT`` chars
  (assistant answers are truncated to the cap; user text is
  already capped lower by chat input validation).

Turn sources: every message may carry a ``source`` tag
(chat, discuss, handoff or voice) so discuss turns,
background handoffs and voice-originated turns land in the
same session the human is looking at instead of a second
store; old files without the tag stay valid, and the
model-facing history window stays role/content only.

Title: an explicit title at create time wins; otherwise the
first user message names the session (whitespace-collapsed,
capped). An empty title means "not named yet" and the UI
labels it in the active language.

Fail-closed: a corrupt or unexpected store file raises
``ChatSessionError`` with a human reason and is never
overwritten or silently reset to empty; list, create, read,
append and delete all refuse until a human fixes or deletes
the file.
"""
import json
import os
import pathlib
import re
import secrets
import threading
import time

from mothership_portable_lock import flock_exclusive

SESSION_FILE = "chat-sessions.json"
MAX_SESSIONS = 100
MAX_MESSAGES = 200
MAX_CONTENT = 16000
MAX_TITLE = 80
# History handed back to the model: same window the UI used
# to slice client-side (last 20 turns, 4000 chars each, the
# chat_transport validation caps), now owned by the server.
HISTORY_TURNS = 20
HISTORY_CHARS = 4000
SOURCES = ("chat", "discuss", "handoff", "voice")

_ID_RE = re.compile(r"^chat_[0-9a-f]{16}$")


class ChatSessionError(ValueError):
    """Session refusal with an HTTP status for the app layer."""

    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def _clean_error(exc):
    return str(exc)[:200]


def validate_session_id(raw):
    """Exact minted shape or a refusal; never a path."""
    if not isinstance(raw, str) or not _ID_RE.match(raw):
        raise ChatSessionError(
            "chat session id must be one this app minted "
            "(chat_ plus 16 hex characters); refresh the "
            "session list and pick again")
    return raw


def title_from(text):
    """First-message title: one line, capped, honest ellipsis."""
    collapsed = " ".join(str(text or "").split())
    if len(collapsed) <= MAX_TITLE:
        return collapsed
    return collapsed[:MAX_TITLE - 1].rstrip() + "…"


def _validate_title(raw):
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raise ChatSessionError("chat session title must be text")
    title = " ".join(raw.split())
    if len(title) > MAX_TITLE or any(
            ord(c) < 32 for c in title):
        raise ChatSessionError(
            f"chat session title must be at most "
            f"{MAX_TITLE} printable characters")
    return title


def _validate_text(raw, role):
    if not isinstance(raw, str) or not raw.strip():
        raise ChatSessionError(
            f"{role} message text must not be empty")
    return raw.strip()[:MAX_CONTENT]


class ChatSessionStore:
    """Persistent chat sessions; see module docstring."""

    def __init__(self, home):
        self.home = pathlib.Path(home).expanduser()
        self.path = self.home / SESSION_FILE
        self._lock = threading.RLock()

    # -- persistence: one writer, atomic replace -------------------
    def _load(self):
        if not self.path.exists():
            return {"version": 1, "sessions": []}
        try:
            data = json.loads(
                self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            raise ChatSessionError(
                "Chat sessions file is unreadable "
                f"({_clean_error(exc)}); refusing to overwrite "
                "it. Fix or delete chat-sessions.json in the "
                "MotherShip home, then retry.",
                status=500) from None
        sessions = data.get("sessions") \
            if isinstance(data, dict) else None
        if not isinstance(sessions, list) \
                or len(sessions) > MAX_SESSIONS \
                or not all(self._session_shape(s)
                           for s in sessions):
            raise ChatSessionError(
                "Chat sessions file has an unexpected shape; "
                "refusing to overwrite it. Fix or delete "
                "chat-sessions.json in the MotherShip home, "
                "then retry.", status=500)
        ids = [s["id"] for s in sessions]
        if len(set(ids)) != len(ids):
            raise ChatSessionError(
                "Chat sessions file lists a session twice; "
                "refusing to guess which entry is real. Fix "
                "chat-sessions.json in the MotherShip home, "
                "then retry.", status=500)
        return {"version": 1, "sessions": sessions}

    @staticmethod
    def _session_shape(entry):
        if not isinstance(entry, dict):
            return False
        messages = entry.get("messages")
        return (
            isinstance(entry.get("id"), str)
            and bool(_ID_RE.match(entry["id"]))
            and isinstance(entry.get("title"), str)
            and len(entry["title"]) <= MAX_TITLE
            and isinstance(entry.get("created_at"),
                           (int, float))
            and not isinstance(entry.get("created_at"), bool)
            and isinstance(entry.get("updated_at"),
                           (int, float))
            and not isinstance(entry.get("updated_at"), bool)
            and isinstance(messages, list)
            and len(messages) <= MAX_MESSAGES
            and all(
                isinstance(m, dict)
                and m.get("role") in ("user", "assistant")
                and isinstance(m.get("content"), str)
                and m["content"].strip()
                and len(m["content"]) <= MAX_CONTENT
                and m.get("source", "chat") in SOURCES
                for m in messages))

    def _save(self, data):
        self.home.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(
            f".chat-sessions-{os.getpid()}-"
            f"{secrets.token_hex(4)}.tmp")
        try:
            fd = os.open(tmp, os.O_CREAT | os.O_EXCL
                         | os.O_WRONLY, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8",
                           newline="\n") as handle:
                json.dump(data, handle, ensure_ascii=False,
                          indent=1)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(tmp, self.path)
            if os.name != "nt":
                try:
                    os.chmod(self.path, 0o600)
                except OSError:
                    # The temp was created 0600, so the
                    # replaced file already is; chmod is
                    # belt-and-braces for odd umasks.
                    pass
        finally:
            try:
                tmp.unlink()
            except OSError:
                # Temp already replaced or gone; the store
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
        read (fail-closed, same rule as the registries)."""
        with self._lock:
            self.home.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(
                self.home / ".chat-sessions.lock",
                os.O_CREAT | os.O_RDWR, 0o600)
            try:
                flock_exclusive(lock_fd)
                data = self._load()
                result = fn(data)
                self._save(data)
                return result
            except ChatSessionError:
                raise
            except OSError as exc:
                raise ChatSessionError(
                    "Chat sessions could not be written "
                    f"({_clean_error(exc)})",
                    status=500) from None
            finally:
                os.close(lock_fd)

    def _read(self):
        with self._lock:
            return self._load()

    # -- views -------------------------------------------------------
    @staticmethod
    def _summary(entry):
        return {"id": entry["id"],
                "title": entry["title"],
                "created_at": entry["created_at"],
                "updated_at": entry["updated_at"],
                "message_count": len(entry["messages"])}

    @classmethod
    def _full(cls, entry):
        view = cls._summary(entry)
        view["messages"] = [
            {"role": m["role"], "content": m["content"],
             "source": m.get("source", "chat")}
            for m in entry["messages"]]
        return view

    @staticmethod
    def _find(data, session_id):
        for entry in data["sessions"]:
            if entry["id"] == session_id:
                return entry
        raise ChatSessionError(
            "unknown chat session; refresh the session "
            "list and pick again", status=404)

    def list_sessions(self):
        data = self._read()
        sessions = [self._summary(entry)
                    for entry in data["sessions"]]
        sessions.sort(key=lambda s: s["updated_at"],
                      reverse=True)
        return {"sessions": sessions}

    def get(self, session_id):
        session_id = validate_session_id(session_id)
        return self._full(
            self._find(self._read(), session_id))

    def history(self, session_id):
        """Model-facing history window for one session.

        Last HISTORY_TURNS messages, each capped at
        HISTORY_CHARS, exactly the shape chat_transport
        validates; the server, not the page, is the source."""
        session_id = validate_session_id(session_id)
        entry = self._find(self._read(), session_id)
        return [{"role": m["role"],
                 "content": m["content"][:HISTORY_CHARS]}
                for m in entry["messages"][-HISTORY_TURNS:]]

    # -- mutations ---------------------------------------------------
    def create(self, title=None):
        clean_title = _validate_title(title)

        def mutate(data):
            if len(data["sessions"]) >= MAX_SESSIONS:
                raise ChatSessionError(
                    f"at most {MAX_SESSIONS} saved chat "
                    "sessions; delete one before starting "
                    "another", status=409)
            now = time.time()
            entry = {"id": "chat_" + secrets.token_hex(8),
                     "title": clean_title,
                     "created_at": now,
                     "updated_at": now,
                     "messages": []}
            data["sessions"].append(entry)
            return self._full(entry)

        return self._mutate(mutate)

    @staticmethod
    def _validate_source(source):
        if source not in SOURCES:
            raise ChatSessionError(
                "chat turn source must be one of "
                + ", ".join(SOURCES))
        return source

    def append_turn(self, session_id, user_text,
                    assistant_text, source="chat"):
        """Record one completed turn atomically.

        Both messages land in one write, so a crash cannot
        leave a user message with no answer (or the reverse)
        in the saved chat. The first user message names an
        untitled session."""
        session_id = validate_session_id(session_id)
        source = self._validate_source(source)
        user = _validate_text(user_text, "user")
        assistant = _validate_text(assistant_text,
                                   "assistant")

        def mutate(data):
            entry = self._find(data, session_id)
            if not entry["title"] and not any(
                    m["role"] == "user"
                    for m in entry["messages"]):
                entry["title"] = title_from(user)
            entry["messages"].append(
                {"role": "user", "content": user,
                 "source": source})
            entry["messages"].append(
                {"role": "assistant",
                 "content": assistant, "source": source})
            if len(entry["messages"]) > MAX_MESSAGES:
                entry["messages"] = entry["messages"][
                    -MAX_MESSAGES:]
            entry["updated_at"] = time.time()
            return self._summary(entry)

        return self._mutate(mutate)

    def append_assistant(self, session_id, assistant_text,
                         source="handoff"):
        """Record one assistant-only message (a handoff).

        Background work finishes without a new user turn;
        the report still belongs in the session it was
        dispatched from, in order, under the same caps.
        It never names an untitled session (no user text)."""
        session_id = validate_session_id(session_id)
        source = self._validate_source(source)
        assistant = _validate_text(assistant_text,
                                   "assistant")

        def mutate(data):
            entry = self._find(data, session_id)
            entry["messages"].append(
                {"role": "assistant",
                 "content": assistant, "source": source})
            if len(entry["messages"]) > MAX_MESSAGES:
                entry["messages"] = entry["messages"][
                    -MAX_MESSAGES:]
            entry["updated_at"] = time.time()
            return self._summary(entry)

        return self._mutate(mutate)

    def delete(self, session_id):
        session_id = validate_session_id(session_id)

        def mutate(data):
            entry = self._find(data, session_id)
            data["sessions"] = [
                s for s in data["sessions"]
                if s["id"] != session_id]
            return {"deleted": entry["id"],
                    "title": entry["title"]}

        return self._mutate(mutate)

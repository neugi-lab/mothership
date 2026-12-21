"""Persistent chat sessions: store + API + UI contract.

Pins the overhaul lane A behaviour: saved conversations in
the MotherShip home (chat_sessions.py, one owner), atomic
JSON persistence with caps and fail-closed corruption
handling, strict session-id confinement, session_id on
/api/chat with server-owned history and turn append, the
sessions REST routes behind the same token auth, and the
UI panel (list/new/resume/delete, per-session draft
autosave, restore after reload).
"""
import json
import os
import pathlib
import stat
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from mothership_app import chat_sessions as sessions_mod
from mothership_app.app_server import MotherShipApp, make_server
from mothership_app.chat_sessions import (
    ChatSessionError, ChatSessionStore, title_from,
    validate_session_id)

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_HTML = (ROOT / "ui" / "app.html").read_text(
    encoding="utf-8")
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")
APP_CSS = (ROOT / "ui" / "app-shell.css").read_text(
    encoding="utf-8")


class StoreBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name) / "home"
        self.store = ChatSessionStore(self.home)


class StoreTest(StoreBase):
    def test_create_list_get_delete_roundtrip(self):
        created = self.store.create()
        self.assertRegex(created["id"], r"^chat_[0-9a-f]{16}$")
        self.assertEqual(created["title"], "")
        self.assertEqual(created["messages"], [])
        self.assertEqual(created["message_count"], 0)
        listed = self.store.list_sessions()["sessions"]
        self.assertEqual([s["id"] for s in listed],
                         [created["id"]])
        self.assertNotIn("messages", listed[0])
        got = self.store.get(created["id"])
        self.assertEqual(got["id"], created["id"])
        deleted = self.store.delete(created["id"])
        self.assertEqual(deleted["deleted"], created["id"])
        self.assertEqual(
            self.store.list_sessions()["sessions"], [])
        with self.assertRaises(ChatSessionError) as ctx:
            self.store.get(created["id"])
        self.assertEqual(ctx.exception.status, 404)

    def test_title_from_first_message_and_explicit_title(self):
        auto = self.store.create()
        self.store.append_turn(
            auto["id"], "  halo   dunia\nbaru  ", "jawaban")
        self.assertEqual(self.store.get(auto["id"])["title"],
                         "halo dunia baru")
        # Later turns never rename the session.
        self.store.append_turn(auto["id"], "kedua", "lagi")
        self.assertEqual(self.store.get(auto["id"])["title"],
                         "halo dunia baru")
        named = self.store.create("Judul pilihan")
        self.store.append_turn(named["id"], "halo", "hai")
        self.assertEqual(self.store.get(named["id"])["title"],
                         "Judul pilihan")
        self.assertEqual(title_from("x" * 200),
                         "x" * 79 + "…")
        with self.assertRaises(ChatSessionError):
            self.store.create("x" * 81)
        with self.assertRaises(ChatSessionError):
            self.store.create(123)

    def test_list_sorted_recent_first(self):
        first = self.store.create("pertama")
        second = self.store.create("kedua")
        self.store.append_turn(first["id"], "naik", "ke atas")
        ids = [s["id"] for s in
               self.store.list_sessions()["sessions"]]
        self.assertEqual(ids, [first["id"], second["id"]])

    def test_session_cap_refuses_not_evicts(self):
        original = sessions_mod.MAX_SESSIONS
        sessions_mod.MAX_SESSIONS = 2
        self.addCleanup(
            setattr, sessions_mod, "MAX_SESSIONS", original)
        self.store.create("satu")
        self.store.create("dua")
        with self.assertRaises(ChatSessionError) as ctx:
            self.store.create("tiga")
        self.assertEqual(ctx.exception.status, 409)
        titles = [s["title"] for s in
                  self.store.list_sessions()["sessions"]]
        self.assertEqual(sorted(titles), ["dua", "satu"])

    def test_message_cap_rolls_oldest_and_content_capped(self):
        original = sessions_mod.MAX_MESSAGES
        sessions_mod.MAX_MESSAGES = 4
        self.addCleanup(
            setattr, sessions_mod, "MAX_MESSAGES", original)
        session = self.store.create()
        for i in range(3):
            self.store.append_turn(
                session["id"], f"user-{i}", f"asst-{i}")
        messages = self.store.get(session["id"])["messages"]
        self.assertEqual(
            [m["content"] for m in messages],
            ["user-1", "asst-1", "user-2", "asst-2"])
        long_session = self.store.create()
        self.store.append_turn(
            long_session["id"], "panjang",
            "y" * (sessions_mod.MAX_CONTENT + 500))
        stored = self.store.get(
            long_session["id"])["messages"][1]["content"]
        self.assertEqual(len(stored),
                         sessions_mod.MAX_CONTENT)

    def test_history_window_is_server_owned_shape(self):
        session = self.store.create()
        for i in range(15):
            self.store.append_turn(
                session["id"], f"u{i}", "a" * 5000)
        history = self.store.history(session["id"])
        self.assertEqual(len(history),
                         sessions_mod.HISTORY_TURNS)
        self.assertTrue(all(
            len(m["content"]) <= sessions_mod.HISTORY_CHARS
            for m in history))
        self.assertEqual(history[-1]["role"], "assistant")
        # 30 stored, window keeps the last 20: u5 is first.
        self.assertEqual(history[0]["content"], "u5")

    def test_id_confinement(self):
        for bad in ("../etc/passwd", "chat_../secret",
                    "chat_0123456789ABCDEF", "chat_xyz",
                    "", None, 42, "chat_" + "a" * 100,
                    "chat_0123456789abcdef/extra",
                    "chat_0123456789abcdef\x00"):
            with self.assertRaises(ChatSessionError) as ctx:
                validate_session_id(bad)
            self.assertEqual(ctx.exception.status, 400, bad)
            with self.assertRaises(ChatSessionError):
                self.store.get(bad)
            with self.assertRaises(ChatSessionError):
                self.store.delete(bad)
        unknown = "chat_0123456789abcdef"
        with self.assertRaises(ChatSessionError) as ctx:
            self.store.get(unknown)
        self.assertEqual(ctx.exception.status, 404)

    def test_corrupt_store_fails_closed_bytes_untouched(self):
        self.home.mkdir(parents=True)
        path = self.home / "chat-sessions.json"
        path.write_text("[broken", encoding="utf-8")
        for call in (self.store.list_sessions,
                     lambda: self.store.create(),
                     lambda: self.store.get(
                         "chat_0123456789abcdef"),
                     lambda: self.store.delete(
                         "chat_0123456789abcdef"),
                     lambda: self.store.append_turn(
                         "chat_0123456789abcdef", "a", "b")):
            with self.assertRaises(ChatSessionError) as ctx:
                call()
            self.assertEqual(ctx.exception.status, 500)
        self.assertEqual(path.read_text(encoding="utf-8"),
                         "[broken")

    def test_persists_across_instances_mode_0600(self):
        session = self.store.create()
        self.store.append_turn(session["id"], "simpan",
                               "tersimpan")
        reopened = ChatSessionStore(self.home)
        got = reopened.get(session["id"])
        self.assertEqual(got["message_count"], 2)
        self.assertEqual(got["title"], "simpan")
        if os.name != "nt":
            mode = stat.S_IMODE(
                (self.home / "chat-sessions.json")
                .stat().st_mode)
            self.assertEqual(mode, 0o600)

    def test_concurrent_appends_all_land(self):
        session = self.store.create()

        def append(i):
            ChatSessionStore(self.home).append_turn(
                session["id"], f"user-{i}", f"asst-{i}")

        threads = [threading.Thread(target=append, args=(i,))
                   for i in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)
        got = self.store.get(session["id"])
        self.assertEqual(got["message_count"], 16)
        users = sorted(
            m["content"] for m in got["messages"]
            if m["role"] == "user")
        self.assertEqual(
            users, [f"user-{i}" for i in range(8)])


class AppChatSessionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = pathlib.Path(tmp.name) / "home"
        self.apps = []
        self.addCleanup(self._close_apps)

    def _close_apps(self):
        for app in self.apps:
            app.close()

    def make_app(self, **kwargs):
        app = MotherShipApp(str(self.home), **kwargs)
        self.apps.append(app)
        return app

    def test_turn_persists_and_history_comes_from_server(self):
        calls = []

        def transport(messages):
            calls.append(messages)
            yield f"jawaban-{len(calls)}"

        app = self.make_app(chat_transport_seam=transport)
        session = app.chat_session_create({})
        events = list(app.chat_events({
            "message": "pertanyaan pertama",
            "history": [], "session_id": session["id"],
            "request_id": "req-sess-1"}))
        done = events[-1]
        self.assertEqual(done["type"], "done")
        self.assertTrue(done["session_saved"])
        self.assertEqual(done["session_id"], session["id"])
        self.assertEqual(done["session_title"],
                         "pertanyaan pertama")
        # Second turn: doctored client history is ignored,
        # the saved first turn is the context.
        list(app.chat_events({
            "message": "pertanyaan kedua",
            "history": [{"role": "user",
                         "content": "DOCTORED-HISTORY"}],
            "session_id": session["id"],
            "request_id": "req-sess-2"}))
        second = json.dumps(calls[1])
        self.assertIn("pertanyaan pertama", second)
        self.assertIn("jawaban-1", second)
        self.assertNotIn("DOCTORED-HISTORY", second)
        got = app.chat_session_get(session["id"])
        self.assertEqual(got["message_count"], 4)
        # Restart: a fresh app on the same home resumes.
        app.close()
        reopened = self.make_app()
        listed = reopened.chat_sessions_list()["sessions"]
        self.assertEqual(listed[0]["id"], session["id"])
        self.assertEqual(
            reopened.chat_session_get(
                session["id"])["message_count"], 4)

    def test_replay_does_not_double_append(self):
        app = self.make_app(
            chat_transport_seam=lambda messages: iter(["ok"]))
        session = app.chat_session_create({})
        body = {"message": "sekali saja", "history": [],
                "session_id": session["id"],
                "request_id": "req-replay-1"}
        list(app.chat_events(body))
        list(app.chat_events(body))
        self.assertEqual(
            app.chat_session_get(
                session["id"])["message_count"], 2)

    def test_unknown_or_bad_session_refused_before_model(self):
        calls = []

        def transport(messages):
            calls.append(messages)
            yield "tidak boleh jalan"

        app = self.make_app(chat_transport_seam=transport)
        with self.assertRaises(ChatSessionError) as ctx:
            list(app.chat_events({
                "message": "halo", "history": [],
                "session_id": "chat_0123456789abcdef"}))
        self.assertEqual(ctx.exception.status, 404)
        with self.assertRaises(ChatSessionError) as ctx:
            list(app.chat_events({
                "message": "halo", "history": [],
                "session_id": "../../etc/passwd"}))
        self.assertEqual(ctx.exception.status, 400)
        self.assertEqual(calls, [])

    def test_channel_turn_cannot_write_into_session(self):
        app = self.make_app(
            chat_transport_seam=lambda messages: iter(["ok"]))
        session = app.chat_session_create({})
        with self.assertRaises(ChatSessionError):
            list(app.chat_events(
                {"message": "halo", "history": [],
                 "session_id": session["id"]},
                channel="telegram"))
        self.assertEqual(
            app.chat_session_get(
                session["id"])["message_count"], 0)

    def test_no_session_legacy_path_writes_no_file(self):
        app = self.make_app(
            chat_transport_seam=lambda messages: iter(["ok"]))
        events = list(app.chat_events({
            "message": "tanpa sesi",
            "history": [{"role": "user",
                         "content": "konteks lama"}]}))
        self.assertEqual(events[-1]["type"], "done")
        self.assertNotIn("session_id", events[-1])
        self.assertFalse(
            (self.home / "chat-sessions.json").exists())


class HttpChatSessionTest(unittest.TestCase):
    def test_routes_roundtrip_and_auth(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        app = MotherShipApp(
            str(pathlib.Path(tmp.name) / "home"))
        self.addCleanup(app.close)
        server = make_server(app, port=0)
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(
            lambda: (server.shutdown(),
                     server.server_close()))
        port = server.server_address[1]

        def call(method, path, body=None, token=None):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                method=method,
                data=json.dumps(body).encode()
                if body is not None else None,
                headers={
                    "Content-Type": "application/json",
                    **({"X-Neugi-Token": token}
                       if token else {})})
            try:
                with urllib.request.urlopen(
                        req, timeout=10) as resp:
                    return resp.status, resp.read()
            except urllib.error.HTTPError as exc:
                return exc.code, exc.read()

        # Same token auth as every other API route.
        for method, path, body in (
                ("GET", "/api/chat/sessions", None),
                ("POST", "/api/chat/sessions", {}),
                ("GET", "/api/chat/sessions/"
                 "chat_0123456789abcdef", None),
                ("DELETE", "/api/chat/sessions/"
                 "chat_0123456789abcdef", None)):
            status, _ = call(method, path, body)
            self.assertEqual(status, 401, (method, path))

        status, raw = call(
            "POST", "/api/chat/sessions", {}, token=app.token)
        self.assertEqual(status, 201)
        session = json.loads(raw)
        session_id = session["id"]

        status, raw = call(
            "POST", "/api/chat",
            {"message": "halo lewat http", "history": [],
             "session_id": session_id, "mode": "dummy"},
            token=app.token)
        self.assertEqual(status, 200)
        frames = [json.loads(line[6:])
                  for line in raw.decode().splitlines()
                  if line.startswith("data: ")]
        self.assertEqual(frames[-1]["type"], "done")
        self.assertTrue(frames[-1]["session_saved"])

        status, raw = call(
            "GET", "/api/chat/sessions", token=app.token)
        self.assertEqual(status, 200)
        listed = json.loads(raw)["sessions"]
        self.assertEqual(listed[0]["title"],
                         "halo lewat http")
        self.assertEqual(listed[0]["message_count"], 2)

        status, raw = call(
            "GET", f"/api/chat/sessions/{session_id}",
            token=app.token)
        self.assertEqual(status, 200)
        self.assertEqual(
            len(json.loads(raw)["messages"]), 2)

        # Confinement: bad shape 400, traversal never a path.
        status, _ = call(
            "GET", "/api/chat/sessions/nope",
            token=app.token)
        self.assertEqual(status, 400)
        status, _ = call(
            "GET", "/api/chat/sessions/..%2f..%2fetc",
            token=app.token)
        self.assertIn(status, (400, 404))
        status, _ = call(
            "DELETE", "/api/chat/sessions/..%2f..%2fetc",
            token=app.token)
        self.assertIn(status, (400, 404))
        # Unknown session on /api/chat is a clean 404 JSON.
        status, raw = call(
            "POST", "/api/chat",
            {"message": "halo", "history": [],
             "session_id": "chat_0123456789abcdef",
             "mode": "dummy"}, token=app.token)
        self.assertEqual(status, 404)
        self.assertEqual(json.loads(raw)["code"],
                         "chat_session")

        status, raw = call(
            "DELETE", f"/api/chat/sessions/{session_id}",
            token=app.token)
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(raw)["deleted"],
                         session_id)
        status, _ = call(
            "GET", f"/api/chat/sessions/{session_id}",
            token=app.token)
        self.assertEqual(status, 404)
        status, _ = call(
            "DELETE", f"/api/chat/sessions/{session_id}",
            token=app.token)
        self.assertEqual(status, 404)


class UiContractTest(unittest.TestCase):
    def test_panel_markup_and_i18n_keys(self):
        for needle in ('id="chat-sessions"',
                       'id="chat-session-new"',
                       'id="chat-session-list"',
                       'data-i18n="chatSessionsTitle"',
                       'data-i18n="chatSessionNew"',
                       'data-i18n-aria="chatSessionListAria"'):
            self.assertIn(needle, APP_HTML)
        for key in ("chatSessionsTitle", "chatSessionNew",
                    "chatSessionUntitled", "chatSessionMeta",
                    "chatSessionDeleteConfirm",
                    "chatSessionsEmpty",
                    "chatSessionNotSaved"):
            # ID + EN dictionary entries both exist.
            self.assertGreaterEqual(
                APP_JS.count(key + ":"), 2, key)

    def test_js_wires_sessions_draft_and_restore(self):
        for needle in ('"/api/chat/sessions"',
                       '"/api/chat/sessions/"',
                       '"DELETE"',
                       "session_id:chatSessionId||undefined",
                       "history:chatSessionId?[]:"
                       "chatHistory.slice(-20)",
                       '"ms-chat-session"',
                       '"ms-chat-draft:"',
                       "loadChatSessions()",
                       "saveChatDraft",
                       "restoreChatDraft",
                       "renderChatSessionMessages",
                       "data-session-resume",
                       "data-session-delete"):
            self.assertIn(needle, APP_JS)
        self.assertIn(".chat-sessions", APP_CSS)
        self.assertIn(".chat-session-row", APP_CSS)


if __name__ == "__main__":
    unittest.main()

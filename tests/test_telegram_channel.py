"""Telegram channel: polling chat channel, born DISABLED.

Deterministic and offline: a fake Telegram Bot API runs on
127.0.0.1 (real HTTP, fake token) and is injected as the
transport seam. No real token, no external network. Pins:
poll -> allowlisted message -> text reply through the
existing chat owner; stranger chat id refused with no
reply; empty allowlist / disabled polls nothing; token
(vault or environment) never reaches status, events,
settings payload or Proof; disable stops polling; a file
proposal from a Telegram turn becomes the existing
approval card and writes nothing; WhatsApp/Slack are wired
webhook channels under the same born-disabled contract
(tests/test_webhook_channels.py).
"""
import json
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mothership_app.app_server import MotherShipApp
from mothership_gateway.settings import SettingsError

# Built in pieces so the secret scanner does not
# read a fixture credential shape as a real assignment.
FAKE_BOT = "123456789" + ":" + "AAFake" + "TokenForLocalTestsOnly_12345"
ALLOWED = 424242
STRANGER = 999999


def update(update_id, chat_id, text):
    return {"update_id": update_id,
            "message": {"message_id": update_id,
                        "chat": {"id": chat_id,
                                 "type": "private"},
                        "from": {"id": chat_id,
                                 "is_bot": False},
                        "text": text}}


class FakeTelegramApi:
    """Local HTTP fake of api.telegram.org/bot<token>/..."""

    def __init__(self, updates):
        self.updates = list(updates)
        self.calls = []       # (method, payload) sans token
        self.sent = []        # sendMessage payloads
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get(
                    "Content-Length") or 0)
                payload = json.loads(
                    self.rfile.read(length) or b"{}")
                method = self.path.rsplit("/", 1)[-1]
                outer.calls.append((method, payload))
                if method == "getUpdates":
                    offset = payload.get("offset") or 0
                    result = [u for u in outer.updates
                              if u["update_id"] >= offset]
                elif method == "sendMessage":
                    outer.sent.append(payload)
                    result = {"message_id": len(outer.sent)}
                else:
                    result = {}
                body = json.dumps(
                    {"ok": True, "result": result}).encode()
                self.send_response(200)
                self.send_header("Content-Type",
                                 "application/json")
                self.send_header("Content-Length",
                                 str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def transport(self, request):
        """Product transport seam -> local fake over HTTP."""
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}" + request["path"],
            data=request["body"], method="POST",
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            return resp.status, resp.read()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


class TelegramChannelTest(unittest.TestCase):
    def make_app(self, updates=(), environ=None, seam=None,
                 workspace=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        fake = FakeTelegramApi(updates)
        self.addCleanup(fake.close)
        ws = root / "ws"
        ws.mkdir()
        app = MotherShipApp(
            str(root / "home"),
            workspace_root=str(ws) if workspace else None,
            chat_transport_seam=seam,
            telegram_transport=fake.transport,
            telegram_environ=environ if environ is not None
            else {},
            slack_environ={}, whatsapp_environ={})
        self.addCleanup(app.close)
        return app, fake, ws

    def enable(self, app, allowlist=str(ALLOWED)):
        app.set_setting("telegram_chat_allowlist", allowlist)
        app.set_setting("channels_enabled", ["Telegram"])

    def test_born_disabled_all_channels(self):
        app, fake, _ = self.make_app(
            [update(1, ALLOWED, "halo")],
            environ={"MOTHERSHIP_TELEGRAM_BOT_TOKEN":
                     FAKE_BOT})
        status = app.channels_status()
        self.assertFalse(status["telegram"]["enabled"])
        self.assertIn("born disabled",
                      status["telegram"]["label"])
        # WhatsApp/Slack are wired webhook channels now,
        # born disabled under the same contract.
        for key in ("whatsapp", "slack"):
            self.assertTrue(status[key]["built"])
            self.assertFalse(status[key]["enabled"])
            self.assertFalse(status[key]["ready"])
            self.assertIn("born disabled",
                          status[key]["label"])
        result = app.telegram_poll_once()
        self.assertEqual(result["reason"], "disabled")
        self.assertEqual(fake.calls, [])
        # Ticking a webhook channel saves, but it stays
        # idle (allowlist/secrets named missing) and its
        # webhook refuses; nothing connects.
        app.set_setting("channels_enabled",
                        ["WhatsApp", "Slack"])
        status = app.channels_status()
        for key in ("whatsapp", "slack"):
            self.assertTrue(status[key]["enabled"])
            self.assertFalse(status[key]["ready"])
            self.assertIn("allowlist is empty",
                          status[key]["label"])
        code, _ = app.channel_webhook_post(
            "slack", {}, b"{}")
        self.assertEqual(code, 503)
        code, _ = app.channel_webhook_post(
            "whatsapp", {}, b"{}")
        self.assertEqual(code, 503)

    def test_poll_allowlisted_message_gets_text_reply(self):
        app, fake, _ = self.make_app(
            [update(1, ALLOWED, "halo mothership"),
             update(2, STRANGER, "halo juga")],
            environ={"MOTHERSHIP_TELEGRAM_BOT_TOKEN":
                     FAKE_BOT})
        self.enable(app)
        result = app.telegram_poll_once()
        self.assertEqual(result["handled"], 1)
        self.assertEqual(result["refused"], 1)
        self.assertEqual(
            [c[0] for c in fake.calls],
            ["getUpdates", "sendMessage"])
        self.assertEqual(len(fake.sent), 1)
        self.assertEqual(fake.sent[0]["chat_id"], ALLOWED)
        # Dummy brain is labelled in the reply, never faked
        # as a live answer.
        self.assertIn("Dummy mode", fake.sent[0]["text"])
        # Offset advanced past both updates: a second poll
        # replays nothing.
        result = app.telegram_poll_once()
        self.assertEqual(result["handled"], 0)
        self.assertEqual(len(fake.sent), 1)

    def test_empty_allowlist_polls_nothing(self):
        app, fake, _ = self.make_app(
            [update(1, ALLOWED, "halo")],
            environ={"MOTHERSHIP_TELEGRAM_BOT_TOKEN":
                     FAKE_BOT})
        app.set_setting("channels_enabled", ["Telegram"])
        result = app.telegram_poll_once()
        self.assertEqual(result["reason"], "allowlist_empty")
        self.assertEqual(fake.calls, [])
        self.assertIn("allowlist is empty",
                      app.channels_status()
                      ["telegram"]["label"])

    def test_vault_token_path_and_no_leak(self):
        app, fake, _ = self.make_app(
            [update(1, ALLOWED, "halo")])
        # Connector enable without the send scope refuses:
        # a bot token is send-capable, never read-only.
        with self.assertRaises(SettingsError):
            app.connector_action("telegram", "enable")
        app.put_key("telegram_bot_token", FAKE_BOT)
        app.connector_action("telegram", "enable",
                             scopes=["send"])
        self.enable(app)
        result = app.telegram_poll_once()
        self.assertEqual(result["handled"], 1)
        self.assertEqual(len(fake.sent), 1)
        status = app.channels_status()["telegram"]
        self.assertEqual(status["token_source"], "vault")
        surfaces = json.dumps({
            "status": app.channels_status(),
            "settings": app.get_settings(),
            "events": app.events_since(0),
            "proof": app.proof_live_state(),
            "review": app.review_state()})
        self.assertNotIn(FAKE_BOT, surfaces)
        self.assertNotIn("AAFakeToken", surfaces)

    def test_env_token_never_in_status_or_events(self):
        app, fake, _ = self.make_app(
            [update(1, ALLOWED, "halo")],
            environ={"MOTHERSHIP_TELEGRAM_BOT_TOKEN":
                     FAKE_BOT})
        self.enable(app)
        app.telegram_poll_once()
        surfaces = json.dumps({
            "status": app.channels_status(),
            "events": app.events_since(0)})
        self.assertNotIn(FAKE_BOT, surfaces)
        self.assertEqual(
            app.channels_status()["telegram"]
            ["token_source"], "environment")

    def test_disable_stops_polling_thread(self):
        app, fake, _ = self.make_app(
            [update(1, ALLOWED, "halo")],
            environ={"MOTHERSHIP_TELEGRAM_BOT_TOKEN":
                     FAKE_BOT})
        self.enable(app)
        app.start_channels()
        deadline = time.time() + 5
        while not fake.sent and time.time() < deadline:
            time.sleep(0.05)
        self.assertEqual(len(fake.sent), 1)
        self.assertTrue(app.channels_status()
                        ["telegram"]["running"])
        app.set_setting("channels_enabled", [])
        deadline = time.time() + 5
        while app.channels_status()["telegram"]["running"] \
                and time.time() < deadline:
            time.sleep(0.05)
        self.assertFalse(app.channels_status()
                         ["telegram"]["running"])
        calls = len(fake.calls)
        time.sleep(1.2)
        self.assertEqual(len(fake.calls), calls)
        result = app.telegram_poll_once()
        self.assertEqual(result["reason"], "disabled")
        self.assertEqual(len(fake.calls), calls)

    def test_file_proposal_becomes_approval_card_only(self):
        answer = ("Here:\n```mothership-file "
                  "path=notes/a.md\nhello\n```\nDone.")
        app, fake, ws = self.make_app(
            [update(1, ALLOWED, "tulis file")],
            environ={"MOTHERSHIP_TELEGRAM_BOT_TOKEN":
                     FAKE_BOT},
            seam=lambda m: iter([answer]), workspace=True)
        self.enable(app)
        result = app.telegram_poll_once()
        self.assertEqual(result["handled"], 1)
        # Nothing written; the existing approval card waits
        # in the app and the reply says so.
        self.assertFalse((ws / "notes" / "a.md").exists())
        self.assertIn("Approval card created",
                      fake.sent[0]["text"])
        review = json.dumps(app.review_state())
        self.assertIn("notes/a.md", review)
        self.assertNotIn(FAKE_BOT, review)


if __name__ == "__main__":
    unittest.main()

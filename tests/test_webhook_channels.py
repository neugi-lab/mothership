"""Slack + WhatsApp channels: wired, born DISABLED.

Deterministic and offline: fake provider APIs run on
127.0.0.1 (real HTTP, fake tokens) behind the transport
seam, and inbound webhooks are signed fixtures. No real
token, no external network. Pins the Telegram contract on
both webhook channels: disabled/incomplete refuses with
zero network; bad signature refused before parsing;
non-allowlisted peer refused with no reply; allowlisted
text answered through the existing chat owner (dummy
labelled, file proposals become the approval card only);
provider retries deduplicated; 429 is a hard stop until
disable + re-enable; secrets (vault or environment) never
reach status, settings, events or Proof.
"""
import hashlib
import hmac
import json
import pathlib
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mothership_app.app_server import MotherShipApp, make_server
from mothership_gateway.settings import SettingsError

# Generated shapes, never literal credentials: the secret
# scanner joins quoted pieces, so fixtures are built by
# repetition instead of concatenation.
SLACK_BOT = "xoxb-" + "1" * 12 + "-" + "Fake" * 6
SLACK_SIGNING = "fake-signing-" + "s" * 16
WA_TOKEN = "EAA" + "F" * 28
WA_SECRET = "fake-app-" + "a" * 20
WA_VERIFY = "fake-verify-" + "t" * 16
SLACK_USER = "U111AAA222"
SLACK_STRANGER = "U999ZZZ888"
SLACK_DM = "D222BBB333"
SLACK_CHANNEL = "C333CCC444"
WA_NUMBER = "6281234567890"
WA_STRANGER = "6289999999999"
WA_PHONE_ID = "123456789012345"


class FakeProviderApi:
    """Local HTTP fake of slack.com / graph.facebook.com."""

    def __init__(self, kind):
        self.kind = kind
        self.calls = []   # (path, payload, auth_present)
        self.sent = []
        self.next_status = None
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                length = int(self.headers.get(
                    "Content-Length") or 0)
                payload = json.loads(
                    self.rfile.read(length) or b"{}")
                auth = self.headers.get("Authorization") or ""
                outer.calls.append(
                    (self.path, payload, auth))
                outer.sent.append(payload)
                if outer.next_status is not None:
                    status, outer.next_status = \
                        outer.next_status, None
                    body = json.dumps(
                        {"ok": False,
                         "error": "ratelimited"}).encode()
                elif outer.kind == "slack":
                    status = 200
                    body = json.dumps({"ok": True}).encode()
                else:
                    status = 200
                    body = json.dumps(
                        {"messages": [{"id": "wamid.out"}]}
                    ).encode()
                self.send_response(status)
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
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}" + request["path"],
            data=request["body"], method="POST",
            headers={k: v for k, v in
                     request["headers"].items()
                     if k.lower() != "host"})
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, resp.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read()

    def close(self):
        self.server.shutdown()
        self.server.server_close()


def slack_event(user=SLACK_USER, channel=SLACK_DM,
                text="halo mothership", ts="1700000000.000100",
                event_type="message", subtype=None):
    event = {"type": event_type, "user": user,
             "channel": channel, "ts": ts}
    if text is not None:
        event["text"] = text
    if subtype:
        event["subtype"] = subtype
    return {"type": "event_callback", "event": event}


def slack_signed(payload, secret=SLACK_SIGNING, ts=None):
    raw = json.dumps(payload).encode()
    stamp = str(int(time.time())) if ts is None else str(ts)
    sig = "v0=" + hmac.new(
        secret.encode(),
        b"v0:" + stamp.encode() + b":" + raw,
        hashlib.sha256).hexdigest()
    return raw, {"x-slack-signature": sig,
                 "x-slack-request-timestamp": stamp}


def wa_payload(messages):
    return {"object": "whatsapp_business_account",
            "entry": [{"id": "1", "changes": [{
                "field": "messages",
                "value": {"messaging_product": "whatsapp",
                          "messages": messages}}]}]}


def wa_text(number=WA_NUMBER, mid="wamid.1",
            text="halo mothership"):
    return {"from": number, "id": mid, "type": "text",
            "text": {"body": text}}


def wa_signed(payload, secret=WA_SECRET):
    raw = json.dumps(payload).encode()
    sig = "sha256=" + hmac.new(
        secret.encode(), raw, hashlib.sha256).hexdigest()
    return raw, {"x-hub-signature-256": sig}


class WebhookChannelTest(unittest.TestCase):
    def make_app(self, slack_env=None, wa_env=None, seam=None,
                 workspace=False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = pathlib.Path(tmp.name)
        slack = FakeProviderApi("slack")
        whatsapp = FakeProviderApi("whatsapp")
        self.addCleanup(slack.close)
        self.addCleanup(whatsapp.close)
        ws = root / "ws"
        ws.mkdir()
        app = MotherShipApp(
            str(root / "home"),
            workspace_root=str(ws) if workspace else None,
            chat_transport_seam=seam,
            telegram_environ={},
            slack_transport=slack.transport,
            slack_environ=slack_env if slack_env is not None
            else {},
            whatsapp_transport=whatsapp.transport,
            whatsapp_environ=wa_env if wa_env is not None
            else {})
        self.addCleanup(app.close)
        return app, slack, whatsapp, ws

    def slack_env(self):
        return {"MOTHERSHIP_SLACK_BOT_TOKEN": SLACK_BOT,
                "MOTHERSHIP_SLACK_SIGNING_SECRET":
                    SLACK_SIGNING}

    def wa_env(self):
        return {"MOTHERSHIP_WHATSAPP_ACCESS_TOKEN": WA_TOKEN,
                "MOTHERSHIP_WHATSAPP_APP_SECRET": WA_SECRET,
                "MOTHERSHIP_WHATSAPP_VERIFY_TOKEN": WA_VERIFY}

    def enable_slack(self, app, allowlist=SLACK_USER):
        app.set_setting("slack_allowlist", allowlist)
        app.set_setting("channels_enabled", ["Slack"])

    def enable_whatsapp(self, app, allowlist="+" + WA_NUMBER,
                        phone_id=WA_PHONE_ID):
        app.set_setting("whatsapp_allowlist", allowlist)
        if phone_id is not None:
            app.set_setting("whatsapp_phone_number_id",
                            phone_id)
        app.set_setting("channels_enabled", ["WhatsApp"])

    # -- Slack -------------------------------------------------
    def test_slack_born_disabled_zero_network(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        status = app.channels_status()["slack"]
        self.assertTrue(status["built"])
        self.assertFalse(status["enabled"])
        self.assertFalse(status["ready"])
        self.assertIn("born disabled", status["label"])
        raw, headers = slack_signed(slack_event())
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 503)
        self.assertEqual(slack.calls, [])
        # Ticking alone stays idle: allowlist named missing.
        app.set_setting("channels_enabled", ["Slack"])
        status = app.channels_status()["slack"]
        self.assertIn("allowlist is empty", status["label"])
        code, _ = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 503)
        self.assertEqual(slack.calls, [])

    def test_slack_bad_signature_and_stale_refused(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        self.enable_slack(app)
        raw, headers = slack_signed(
            slack_event(), secret="wrong-secret-value")
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 401)
        self.assertNotIn("halo", json.dumps(payload))
        raw, headers = slack_signed(
            slack_event(), ts=int(time.time()) - 3600)
        code, _ = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 401)
        self.assertEqual(slack.calls, [])
        self.assertEqual(
            app.channels_status()["slack"]["refused"], 2)

    def test_slack_allowlisted_answered_stranger_refused(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        self.enable_slack(app)
        raw, headers = slack_signed(slack_event(
            user=SLACK_STRANGER, ts="1700000001.000100"))
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual((code, payload["decision"]),
                         (200, "refused"))
        self.assertEqual(slack.sent, [])
        raw, headers = slack_signed(slack_event())
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual((code, payload["handled"]), (200, 1))
        self.assertEqual(len(slack.sent), 1)
        self.assertEqual(slack.sent[0]["channel"], SLACK_DM)
        self.assertIn("Dummy mode", slack.sent[0]["text"])
        self.assertEqual(slack.calls[0][0],
                         "/api/chat.postMessage")
        self.assertTrue(slack.calls[0][2].startswith(
            "Bearer "))
        # Provider retry of the same message: deduplicated.
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["decision"], "ignored")
        self.assertEqual(len(slack.sent), 1)

    def test_slack_channel_narrowing_and_user_required(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        # Channel-only allowlist lets nobody in.
        self.enable_slack(app, allowlist=SLACK_CHANNEL)
        self.assertIn("names no user id",
                      app.channels_status()["slack"]["label"])
        raw, headers = slack_signed(slack_event(
            channel=SLACK_CHANNEL))
        code, _ = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 503)
        # User + other channel: refused in this channel.
        app.set_setting(
            "slack_allowlist",
            SLACK_USER + "," + SLACK_CHANNEL)
        raw, headers = slack_signed(slack_event(
            channel=SLACK_DM, ts="1700000002.000100"))
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["decision"], "refused")
        self.assertEqual(slack.sent, [])
        raw, headers = slack_signed(slack_event(
            channel=SLACK_CHANNEL, ts="1700000003.000100"))
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["handled"], 1)

    def test_slack_handshake_and_ignored_shapes(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        self.enable_slack(app)
        raw, headers = slack_signed(
            {"type": "url_verification",
             "challenge": "chal-123"})
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual((code, payload),
                         (200, {"challenge": "chal-123"}))
        raw, headers = slack_signed(
            {"type": "url_verification",
             "challenge": "chal-123"},
            secret="wrong-secret-value")
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 401)
        self.assertNotIn("chal-123", json.dumps(payload))
        for event in (
                slack_event(subtype="bot_message",
                            ts="1700000010.000100"),
                slack_event(subtype="message_changed",
                            ts="1700000011.000100"),
                {"type": "event_callback",
                 "event": {"type": "reaction_added",
                           "user": SLACK_USER,
                           "ts": "1700000012.000100"}}):
            raw, headers = slack_signed(event)
            code, payload = app.channel_webhook_post(
                "slack", headers, raw)
            self.assertEqual(payload["decision"], "ignored")
        self.assertEqual(slack.sent, [])

    def test_slack_app_mention_and_non_text(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        self.enable_slack(app)
        raw, headers = slack_signed(slack_event(
            text="<@U0BOTBOT1> halo",
            channel=SLACK_CHANNEL,
            event_type="app_mention",
            ts="1700000020.000100"))
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["handled"], 1)
        raw, headers = slack_signed(slack_event(
            text=None, ts="1700000021.000100"))
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["decision"], "ignored")
        self.assertIn("text messages only",
                      slack.sent[-1]["text"])

    def test_slack_vault_path_and_no_leak(self):
        app, slack, _, _ = self.make_app()
        with self.assertRaises(SettingsError):
            app.connector_action("slack", "enable")
        app.put_key("slack_bot_token", SLACK_BOT)
        app.put_key("slack_signing_secret", SLACK_SIGNING)
        app.connector_action("slack", "enable",
                             scopes=["send"])
        self.enable_slack(app)
        status = app.channels_status()["slack"]
        self.assertEqual(status["token_source"], "vault")
        self.assertEqual(status["signing_source"], "vault")
        self.assertTrue(status["ready"])
        raw, headers = slack_signed(slack_event())
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["handled"], 1)
        surfaces = json.dumps({
            "status": app.channels_status(),
            "settings": app.get_settings(),
            "events": app.events_since(0),
            "proof": app.proof_live_state(),
            "review": app.review_state()})
        for secret in (SLACK_BOT, SLACK_SIGNING,
                       "FakeSlackToken"):
            self.assertNotIn(secret, surfaces)
        # Revoking the connector refuses the next webhook.
        app.connector_action("slack", "revoke")
        raw, headers = slack_signed(slack_event(
            ts="1700000030.000100"))
        code, _ = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 503)
        self.assertEqual(len(slack.sent), 1)

    def test_slack_429_hard_stop_until_reenable(self):
        app, slack, _, _ = self.make_app(
            slack_env=self.slack_env())
        self.enable_slack(app)
        slack.next_status = 429
        raw, headers = slack_signed(slack_event())
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 200)
        self.assertIn("rate limit",
                      app.channels_status()["slack"]["label"])
        raw, headers = slack_signed(slack_event(
            ts="1700000040.000100"))
        code, _ = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(code, 503)
        app.set_setting("channels_enabled", [])
        app.set_setting("channels_enabled", ["Slack"])
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["handled"], 1)

    def test_slack_file_proposal_approval_card_only(self):
        answer = ("Here:\n```mothership-file "
                  "path=notes/a.md\nhello\n```\nDone.")
        app, slack, _, ws = self.make_app(
            slack_env=self.slack_env(),
            seam=lambda m: iter([answer]), workspace=True)
        self.enable_slack(app)
        raw, headers = slack_signed(slack_event(
            text="tulis file"))
        code, payload = app.channel_webhook_post(
            "slack", headers, raw)
        self.assertEqual(payload["handled"], 1)
        self.assertFalse((ws / "notes" / "a.md").exists())
        self.assertIn("Approval card created",
                      slack.sent[0]["text"])
        self.assertIn("notes/a.md",
                      json.dumps(app.review_state()))

    # -- WhatsApp ----------------------------------------------
    def test_whatsapp_born_disabled_and_verify_gate(self):
        app, _, whatsapp, _ = self.make_app(
            wa_env=self.wa_env())
        status = app.channels_status()["whatsapp"]
        self.assertTrue(status["built"])
        self.assertIn("born disabled", status["label"])
        code, _ = app.whatsapp_webhook_verify({
            "hub.mode": "subscribe",
            "hub.verify_token": WA_VERIFY,
            "hub.challenge": "chal42"})
        self.assertEqual(code, 403)
        raw, headers = wa_signed(wa_payload([wa_text()]))
        code, _ = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(code, 503)
        self.assertEqual(whatsapp.calls, [])
        self.enable_whatsapp(app)
        code, text = app.whatsapp_webhook_verify({
            "hub.mode": "subscribe",
            "hub.verify_token": WA_VERIFY,
            "hub.challenge": "chal42"})
        self.assertEqual((code, text), (200, "chal42"))
        code, text = app.whatsapp_webhook_verify({
            "hub.mode": "subscribe",
            "hub.verify_token": "wrong-token-value",
            "hub.challenge": "chal42"})
        self.assertEqual(code, 403)
        self.assertNotIn("chal42", text)

    def test_whatsapp_missing_phone_id_idle(self):
        app, _, whatsapp, _ = self.make_app(
            wa_env=self.wa_env())
        self.enable_whatsapp(app, phone_id=None)
        self.assertIn("phone number id",
                      app.channels_status()
                      ["whatsapp"]["label"])
        raw, headers = wa_signed(wa_payload([wa_text()]))
        code, _ = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(code, 503)
        self.assertEqual(whatsapp.calls, [])

    def test_whatsapp_signature_allowlist_and_reply(self):
        app, _, whatsapp, _ = self.make_app(
            wa_env=self.wa_env())
        self.enable_whatsapp(app)
        raw, headers = wa_signed(
            wa_payload([wa_text()]),
            secret="wrong-secret-value")
        code, _ = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(code, 401)
        raw, headers = wa_signed(wa_payload([
            wa_text(number=WA_STRANGER, mid="wamid.2")]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["decision"], "refused")
        self.assertEqual(whatsapp.sent, [])
        raw, headers = wa_signed(wa_payload([wa_text()]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["handled"], 1)
        self.assertEqual(
            whatsapp.calls[0][0],
            f"/v21.0/{WA_PHONE_ID}/messages")
        self.assertEqual(whatsapp.sent[0]["to"], WA_NUMBER)
        self.assertIn("Dummy mode",
                      whatsapp.sent[0]["text"]["body"])
        # Redelivery deduplicated.
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["decision"], "ignored")
        self.assertEqual(len(whatsapp.sent), 1)
        # The full number never reaches the event stream.
        events = json.dumps(app.events_since(0))
        self.assertNotIn(WA_NUMBER, events)

    def test_whatsapp_batch_status_and_non_text(self):
        app, _, whatsapp, _ = self.make_app(
            wa_env=self.wa_env())
        self.enable_whatsapp(app)
        raw, headers = wa_signed(wa_payload([
            wa_text(mid="wamid.10", text="satu"),
            wa_text(mid="wamid.11", text="dua")]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["handled"], 2)
        self.assertEqual(len(whatsapp.sent), 2)
        statuses = {"object": "whatsapp_business_account",
                    "entry": [{"id": "1", "changes": [{
                        "field": "messages",
                        "value": {"statuses": [{
                            "id": "wamid.10",
                            "status": "delivered"}]}}]}]}
        raw, headers = wa_signed(statuses)
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["decision"], "ignored")
        image = {"from": WA_NUMBER, "id": "wamid.12",
                 "type": "image", "image": {"id": "media1"}}
        raw, headers = wa_signed(wa_payload([image]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["decision"], "ignored")
        self.assertIn("text messages only",
                      whatsapp.sent[-1]["text"]["body"])
        interactive = {
            "from": WA_NUMBER, "id": "wamid.13",
            "type": "interactive",
            "interactive": {"type": "button_reply",
                            "button_reply": {
                                "id": "approve",
                                "title": "Approve"}}}
        raw, headers = wa_signed(wa_payload([interactive]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["decision"], "ignored")
        self.assertIn("text messages only",
                      whatsapp.sent[-1]["text"]["body"])

    def test_whatsapp_vault_path_and_no_leak(self):
        app, _, whatsapp, _ = self.make_app()
        with self.assertRaises(SettingsError):
            app.connector_action("whatsapp", "enable")
        app.put_key("whatsapp_access_token", WA_TOKEN)
        app.put_key("whatsapp_app_secret", WA_SECRET)
        app.put_key("whatsapp_verify_token", WA_VERIFY)
        app.connector_action("whatsapp", "enable",
                             scopes=["send"])
        self.enable_whatsapp(app)
        status = app.channels_status()["whatsapp"]
        self.assertEqual(status["token_source"], "vault")
        self.assertEqual(status["signing_source"], "vault")
        self.assertEqual(status["verify_source"], "vault")
        self.assertTrue(status["ready"])
        code, text = app.whatsapp_webhook_verify({
            "hub.mode": "subscribe",
            "hub.verify_token": WA_VERIFY,
            "hub.challenge": "chal42"})
        self.assertEqual((code, text), (200, "chal42"))
        raw, headers = wa_signed(wa_payload([wa_text()]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["handled"], 1)
        surfaces = json.dumps({
            "status": app.channels_status(),
            "settings": app.get_settings(),
            "events": app.events_since(0),
            "proof": app.proof_live_state(),
            "review": app.review_state()})
        for secret in (WA_TOKEN, WA_SECRET, WA_VERIFY,
                       "FakeWhatsAppAccessToken"):
            self.assertNotIn(secret, surfaces)

    def test_whatsapp_file_proposal_approval_card_only(self):
        answer = ("Here:\n```mothership-file "
                  "path=notes/b.md\nhello\n```\nDone.")
        app, _, whatsapp, ws = self.make_app(
            wa_env=self.wa_env(),
            seam=lambda m: iter([answer]), workspace=True)
        self.enable_whatsapp(app)
        raw, headers = wa_signed(wa_payload([
            wa_text(text="tulis file")]))
        code, payload = app.channel_webhook_post(
            "whatsapp", headers, raw)
        self.assertEqual(payload["handled"], 1)
        self.assertFalse((ws / "notes" / "b.md").exists())
        self.assertIn("Approval card created",
                      whatsapp.sent[0]["text"]["body"])

    # -- settings + HTTP surface --------------------------------
    def test_channel_settings_validation(self):
        app, _, _, _ = self.make_app()
        with self.assertRaises(SettingsError):
            app.set_setting("slack_allowlist", "not-an-id")
        with self.assertRaises(SettingsError):
            app.set_setting("whatsapp_allowlist", "123")
        with self.assertRaises(SettingsError):
            app.set_setting("whatsapp_phone_number_id",
                            "abc")
        saved = app.set_setting(
            "whatsapp_allowlist", "+62 812-3456-7890")
        self.assertEqual(saved["value"], WA_NUMBER)
        saved = app.set_setting(
            "channels_enabled",
            ["Telegram", "WhatsApp", "Slack"])
        self.assertEqual(saved["value"],
                         ["Telegram", "WhatsApp", "Slack"])
        for key in ("slack", "whatsapp", "telegram"):
            self.assertTrue(
                app.channels_status()[key]["built"])

    def test_http_webhook_paths_and_guard_intact(self):
        app, slack, whatsapp, _ = self.make_app(
            slack_env=self.slack_env(), wa_env=self.wa_env())
        self.enable_slack(app)
        app.set_setting("whatsapp_allowlist", WA_NUMBER)
        app.set_setting("whatsapp_phone_number_id",
                        WA_PHONE_ID)
        app.set_setting("channels_enabled",
                        ["Slack", "WhatsApp"])
        server = make_server(app, port=0)
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        # Signed Slack webhook with a foreign Host (the
        # operator's tunnel): accepted, answered.
        raw, headers = slack_signed(slack_event())
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}"
            "/api/channels/slack/events",
            data=raw, method="POST",
            headers=dict(headers,
                         Host="tunnel.example.com",
                         **{"Content-Type":
                            "application/json"}))
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read())
        self.assertEqual(payload["handled"], 1)
        self.assertEqual(len(slack.sent), 1)
        # WhatsApp verify handshake over HTTP.
        url = (f"http://127.0.0.1:{port}"
               "/api/channels/whatsapp/webhook"
               "?hub.mode=subscribe&hub.verify_token="
               + WA_VERIFY + "&hub.challenge=chal42")
        with urllib.request.urlopen(url, timeout=5) as resp:
            self.assertEqual(resp.read(), b"chal42")
        # Slack path is POST-only.
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}"
            "/api/channels/slack/events", method="GET")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 405)
        # Every other route keeps token + Host guard: a
        # foreign-Host settings POST without the app token
        # is refused, webhook exemption does not leak.
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/settings",
            data=json.dumps(
                {"key": "channels_enabled",
                 "value": []}).encode(),
            method="POST",
            headers={"Host": "tunnel.example.com",
                     "Content-Type": "application/json"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertIn(ctx.exception.code, (400, 401, 403))
        self.assertEqual(
            app.settings.get("channels_enabled"),
            ["Slack", "WhatsApp"])


if __name__ == "__main__":
    unittest.main()

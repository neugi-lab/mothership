"""BYOK local: a real loopback model path, born disabled.

Proven against a deterministic OpenAI-compatible fixture
server on 127.0.0.1 (ephemeral port): model list, streaming
and non-streaming chat through the one existing chat
pipeline (redaction + empty-reply retry included), public /
LAN / encoded URLs refused, a dead server as a human error
(not a traceback), and the optional vault key released only
through the local_model connector gate. No external network,
no spend.
"""
import json
import pathlib
import shutil
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(
    0, str(pathlib.Path(__file__).resolve().parent.parent))

from mothership_app import byok_drive, chat_transport
from mothership_app.app_server import MotherShipApp
from mothership_gateway.settings import (
    SETTINGS_SCHEMA, SettingsError, validate_loopback_url)

SECRET_SHAPE = "sk-" + "a" * 32


class _Fixture(BaseHTTPRequestHandler):
    """OpenAI-compatible loopback double with a request log."""

    def log_message(self, *args):
        pass

    def _send(self, status, body, content_type):
        raw = body if isinstance(body, bytes) \
            else body.encode()
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        self.server.requests.append(
            ("GET", self.path, dict(self.headers), None))
        if self.path == "/v1/models":
            self._send(200, json.dumps({"data": [
                {"id": "fixture-model"},
                {"id": "other-model"}]}),
                "application/json")
        else:
            self._send(404, "{}", "application/json")

    def do_POST(self):
        length = int(self.headers.get("Content-Length") or 0)
        payload = json.loads(self.rfile.read(length) or b"{}")
        self.server.requests.append(
            ("POST", self.path, dict(self.headers), payload))
        if self.path != "/v1/chat/completions":
            self._send(404, "{}", "application/json")
            return
        self.server.chat_calls += 1
        reply = self.server.reply
        if self.server.empty_first \
                and self.server.chat_calls == 1:
            reply = ""
        if payload.get("stream"):
            half = max(1, len(reply) // 2)
            lines = []
            for piece in (reply[:half], reply[half:]):
                if piece:
                    lines.append("data: " + json.dumps({
                        "model": "fixture-model",
                        "choices": [{"delta": {
                            "content": piece}}]}) + "\n\n")
            lines.append("data: " + json.dumps({
                "model": "fixture-model", "choices": [],
                "usage": {"prompt_tokens": 3,
                          "completion_tokens": 4,
                          "total_tokens": 7}}) + "\n\n")
            lines.append("data: [DONE]\n\n")
            self._send(200, "".join(lines),
                       "text/event-stream")
        else:
            self._send(200, json.dumps({
                "model": "fixture-model",
                "choices": [{"message": {
                    "role": "assistant", "content": reply},
                    "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 3,
                          "completion_tokens": 4,
                          "total_tokens": 7}}),
                "application/json")


class _Server:
    def __enter__(self):
        self.httpd = ThreadingHTTPServer(
            ("127.0.0.1", 0), _Fixture)
        self.httpd.requests = []
        self.httpd.chat_calls = 0
        self.httpd.reply = "Halo dari model lokal."
        self.httpd.empty_first = False
        self.thread = threading.Thread(
            target=self.httpd.serve_forever, daemon=True)
        self.thread.start()
        self.port = self.httpd.server_address[1]
        self.base_url = f"http://127.0.0.1:{self.port}/v1"
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


def _config(server, model="fixture-model"):
    return byok_drive.validate_local(server.base_url, model)


def _dead_config():
    # Bind then release a port so connects are refused.
    import socket
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return byok_drive.validate_local(
        f"http://127.0.0.1:{port}/v1", "fixture-model")


class ValidateLocal(unittest.TestCase):
    def test_defaults_and_shapes(self):
        config = byok_drive.validate_local("", "llama3.1")
        self.assertEqual(
            config["base_url"], "http://127.0.0.1:11434/v1")
        self.assertEqual(
            config["chat_path"], "/v1/chat/completions")
        self.assertEqual(config["models_path"], "/v1/models")
        lm = byok_drive.validate_local(
            "http://127.0.0.1:1234", "qwen")
        self.assertEqual(lm["chat_path"],
                         "/v1/chat/completions")
        full = byok_drive.validate_local(
            "http://localhost:11434/v1/chat/completions", "m")
        self.assertEqual(full["models_path"], "/v1/models")
        v6 = byok_drive.validate_local(
            "http://[::1]:11434/v1", "m")
        self.assertEqual(v6["host"], "::1")

    def test_non_loopback_refused(self):
        for url in (
                "https://api.openai.com/v1",
                "http://192.168.1.5:11434/v1",
                "http://10.0.0.5:11434/v1",
                "http://0.0.0.0:11434/v1",
                "http://2130706433:11434/v1",
                "http://0x7f000001:11434/v1",
                "http://127.1:11434/v1",
                "http://example.localhost:11434/v1",
                "http://user@127.0.0.1:11434/v1",
                "http://127.0.0.1:11434/v1?x=1",
                "ftp://127.0.0.1:11434/v1"):
            with self.assertRaises(
                    (byok_drive.ByokError, SettingsError),
                    msg=url):
                byok_drive.validate_local(url, "m")
            with self.assertRaises(SettingsError, msg=url):
                validate_loopback_url(url)

    def test_model_required(self):
        with self.assertRaises(byok_drive.ByokError):
            byok_drive.validate_local(
                "http://127.0.0.1:11434/v1", "")


class BornDisabled(unittest.TestCase):
    def test_schema_defaults(self):
        self.assertFalse(
            SETTINGS_SCHEMA["local_model_enabled"]["default"])
        self.assertEqual(
            SETTINGS_SCHEMA["local_model_base_url"]["default"],
            "http://127.0.0.1:11434/v1")
        self.assertEqual(
            SETTINGS_SCHEMA["local_model_model"]["default"], "")

    def test_readiness_needs_optin_and_model_no_key(self):
        values = {"model_provider": "Local model",
                  "local_model_enabled": False,
                  "local_model_base_url":
                      "http://127.0.0.1:11434/v1",
                  "local_model_model": "llama3.1"}
        state = byok_drive.local_readiness(
            values.get, [], {})
        self.assertFalse(state["can_drive"])
        self.assertFalse(state["key_required"])
        values["local_model_enabled"] = True
        state = byok_drive.local_readiness(
            values.get, [], {})
        self.assertTrue(state["can_drive"])
        self.assertTrue(state["drives_chat"])
        self.assertFalse(state["key_will_be_sent"])
        self.assertIn("local model on this machine",
                      state["label"])


class ProbeAndStream(unittest.TestCase):
    def test_probe_lists_models(self):
        with _Server() as server:
            result = byok_drive.probe_local(_config(server))
            self.assertTrue(result["reachable"])
            self.assertEqual(
                result["models"],
                ["fixture-model", "other-model"])
            self.assertTrue(result["model_present"])
            missing = byok_drive.probe_local(
                _config(server, model="nope"))
            self.assertTrue(missing["reachable"])
            self.assertFalse(missing["model_present"])
            self.assertIn("fixture-model", missing["error"])

    def test_probe_dead_server_human_error(self):
        result = byok_drive.probe_local(_dead_config())
        self.assertFalse(result["reachable"])
        self.assertIn("is it running", result["error"])
        self.assertNotIn("Traceback", result["error"])

    def test_streaming_and_non_streaming(self):
        with _Server() as server:
            config = _config(server)
            chunks = list(byok_drive.live_local_stream(
                None, config,
                [{"role": "user", "content": "halo"}]))
            text = "".join(c.get("text", "") for c in chunks)
            self.assertEqual(text, "Halo dari model lokal.")
            self.assertEqual(
                chunks[-1]["usage"]["total_tokens"], 7)
            chunks = list(byok_drive.live_local_stream(
                None, config,
                [{"role": "user", "content": "halo"}],
                stream=False))
            text = "".join(c.get("text", "") for c in chunks)
            self.assertEqual(text, "Halo dari model lokal.")
            # Keyless: no Authorization header ever sent.
            for _m, _p, headers, _b in server.httpd.requests:
                self.assertNotIn("Authorization", headers)

    def test_dead_server_chat_error_is_human(self):
        with self.assertRaises(
                chat_transport.ChatError) as caught:
            list(byok_drive.live_local_stream(
                None, _dead_config(),
                [{"role": "user", "content": "halo"}]))
        self.assertEqual(caught.exception.code,
                         "local_unreachable")
        self.assertIn("local model server",
                      str(caught.exception))
        self.assertNotIn("Traceback", str(caught.exception))


class ChatPath(unittest.TestCase):
    def _events(self, config, **kwargs):
        return list(chat_transport.stream_chat_events(
            "halo",
            snap_client=chat_transport.DummySnapClient(),
            mode="local", local_config=config, **kwargs))

    def test_chat_answers_with_honest_label(self):
        with _Server() as server:
            events = self._events(_config(server))
            tokens = "".join(
                e["text"] for e in events
                if e["type"] == "token")
            self.assertEqual(tokens, "Halo dari model lokal.")
            done = [e for e in events
                    if e["type"] == "done"][0]
            self.assertEqual(done["mode"], "local")
            self.assertIn("local model on this machine",
                          done["label"])
            self.assertIn("nothing left this machine",
                          done["label"])

    def test_redaction_applies(self):
        with _Server() as server:
            server.httpd.reply = (
                "kuncinya " + SECRET_SHAPE + " jangan bocor")
            events = self._events(_config(server))
            tokens = "".join(
                e["text"] for e in events
                if e["type"] == "token")
            self.assertNotIn(SECRET_SHAPE, tokens)

    def test_empty_reply_retry_applies(self):
        with _Server() as server:
            server.httpd.empty_first = True
            events = self._events(_config(server))
            tokens = "".join(
                e["text"] for e in events
                if e["type"] == "token")
            self.assertEqual(tokens, "Halo dari model lokal.")
            done = [e for e in events
                    if e["type"] == "done"][0]
            self.assertEqual(done["empty_reply_retries"], 1)
            self.assertEqual(server.httpd.chat_calls, 2)

    def test_dead_server_error_event(self):
        events = self._events(_dead_config())
        errors = [e for e in events if e["type"] == "error"]
        self.assertEqual(len(errors), 1)
        self.assertEqual(errors[0]["code"],
                         "local_unreachable")
        self.assertNotIn("Traceback", errors[0]["message"])


class AppRouting(unittest.TestCase):
    def _app(self, server):
        home = tempfile.mkdtemp()
        self.addCleanup(
            shutil.rmtree, home, ignore_errors=True)
        app = MotherShipApp(home)
        self.addCleanup(app.close)
        app.set_setting("local_model_base_url",
                        server.base_url)
        app.set_setting("local_model_model", "fixture-model")
        app.set_setting("model_provider", "Local model")
        return app

    def test_public_url_refused_at_save(self):
        home = tempfile.mkdtemp()
        self.addCleanup(
            shutil.rmtree, home, ignore_errors=True)
        app = MotherShipApp(home)
        self.addCleanup(app.close)
        with self.assertRaises(SettingsError):
            app.set_setting("local_model_base_url",
                            "https://api.openai.com/v1")

    def test_born_disabled_blocks_then_drives(self):
        with _Server() as server:
            app = self._app(server)
            # Opt-in still off: dummy + brain note, no call.
            events = list(app.chat_events(
                {"message": "halo"}))
            self.assertEqual(server.httpd.chat_calls, 0)
            done = [e for e in events
                    if e["type"] == "done"][0]
            self.assertEqual(done["mode"], "dummy")
            self.assertIn("Local model chosen but not ready",
                          done["brain_note"])
            self.assertFalse(
                app.local_probe()["reachable"])
            # Opt in: probe + chat drive the fixture.
            app.set_setting("local_model_enabled", True)
            probe = app.local_probe()
            self.assertTrue(probe["reachable"])
            self.assertTrue(probe["model_present"])
            self.assertEqual(app.chat_status()["mode"],
                             "local")
            events = list(app.chat_events(
                {"message": "halo"}))
            tokens = "".join(
                e["text"] for e in events
                if e["type"] == "token")
            self.assertEqual(tokens, "Halo dari model lokal.")
            done = [e for e in events
                    if e["type"] == "done"][0]
            self.assertEqual(done["mode"], "local")

    def test_optional_vault_key_through_gate(self):
        with _Server() as server:
            app = self._app(server)
            app.set_setting("local_model_enabled", True)
            app.put_key("local_model_api_key",
                        "fixture-local-key")
            # Stored but connector not enabled: not sent.
            self.assertFalse(
                app.local_status()["key_will_be_sent"])
            app.connector_action("local_model", "enable")
            self.assertTrue(
                app.local_status()["key_will_be_sent"])
            events = list(app.chat_events(
                {"message": "halo"}))
            tokens = "".join(
                e["text"] for e in events
                if e["type"] == "token")
            self.assertEqual(tokens, "Halo dari model lokal.")
            auth = [h.get("Authorization") for _m, _p, h, _b
                    in server.httpd.requests
                    if _m == "POST"]
            self.assertEqual(
                auth, ["Bearer fixture-local-key"])


if __name__ == "__main__":
    unittest.main()

"""Real loopback webhook receiver for the channel gateway (v0.5.9).

Until v0.5.8 the gateway was a library the host wired to its own
transport, tested with a mock, and ``handle(signature_verified=…)``
took a bare bool the host could mis-wire. This module is the real
inbound half: an HTTP server that

- binds loopback only (127.0.0.1 / ::1 / localhost) — remote
  exposure is the operator's reverse-proxy/TLS act, never a
  silent 0.0.0.0 bind;
- caps body size, requires Content-Length, refuses chunked
  transfer encoding it cannot frame safely, requires JSON;
- verifies the channel signature over the raw body BEFORE any
  JSON parsing or gateway call, so an unsigned body is data that
  never reaches a session;
- normalizes Telegram / Slack / WhatsApp update shapes and the
  generic envelope into the gateway message dict, dropping
  unknown fields; attachment refs are passed as data, never
  fetched (no SSRF from payload);
- routes decision-button callbacks through the same signature
  gate; the minted authority stamp stays in-process (host pops
  it via ``pop_approvals``) and is never serialized over HTTP;
- rate-limits per source address and answers with a small JSON
  decision that never echoes secrets, session history or the
  message text back.

Honest label: a real receiver proven against loopback socket
tests. This receiver itself connects no live channel;
pointing a real provider webhook at it (through the
operator's TLS proxy, with real secrets in the mode-0600
file) is an operator act. The app's Slack/WhatsApp chat
channels (mothership_app.webhook_channels, born disabled)
reuse this module's normalization and ignore shapes behind
the app server's own signature-verified webhook paths, so
there is one provider-shape mechanism, not two.
"""
import ipaddress
import json
import os
import re
import socket
import urllib.parse
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from mothership_gateway.gateway import CHANNELS, GatewayError, \
    verify_signature
from mothership_http_refusal import (
    BodyReadTimeout, drain_refused_body, hold_expect_100,
    read_body, send_expect_100_if_pending)

LOOPBACK_HOSTS = ("127.0.0.1", "::1", "localhost")
MAX_BODY = 262_144


class ReceiverError(ValueError):
    pass


def _scalar(value):
    return value if isinstance(value, (str, int)) \
        and not isinstance(value, bool) else None


def _normalize(channel, payload):
    """Provider update shape -> gateway message dict, or None.

    Audit v0.6.1 P2-2: sub-objects were trusted (Telegram
    ``from: "oops"`` crashed on .get after signature passed, no
    reply, dedup regression). Every nested shape is type-checked;
    anything malformed returns None and the sender gets a 400
    with the message_id unburned.
    """
    if not isinstance(payload, dict):
        return None
    if channel == "telegram":
        # v0.6.2: edited_message / channel_post /
        # edited_channel_post were unrecognized (400, provider
        # retries forever). Edits get a distinct dedup id
        # (edit:<id>:<edit_date>) so an edit is not swallowed
        # as a duplicate of the original, and a replayed edit
        # still dedups. Channel posts carry no ``from``; the
        # chat id becomes user_id so the allowlist denies by
        # default unless the operator allowlisted that chat.
        for key in ("message", "edited_message", "channel_post",
                    "edited_channel_post"):
            if isinstance(payload.get(key), dict):
                msg = payload[key]
                break
        else:
            msg = None
        if msg is not None:
            sender, chat = msg.get("from"), msg.get("chat")
            if sender is not None \
                    and not isinstance(sender, dict):
                return None
            if chat is not None and not isinstance(chat, dict):
                return None
            sender, chat = sender or {}, chat or {}
            if _scalar(msg.get("message_id")) is None:
                return None
            message_id = str(msg["message_id"])
            if key.startswith("edited_"):
                message_id = "edit:%s:%s" % (
                    message_id,
                    _scalar(msg.get("edit_date")) or "")
            text = msg.get("text")
            if not isinstance(text, str):
                text = msg.get("caption")
            return {"channel": channel,
                    "user_id": str(
                        _scalar(sender.get("id"))
                        or _scalar(chat.get("id")) or ""),
                    "message_id": message_id,
                    "thread_id": str(_scalar(chat.get("id"))
                                     or "") or None,
                    "text": text if isinstance(text, str) else "",
                    "attachments": []}
    if channel == "slack" and isinstance(payload.get("event"), dict):
        event = payload["event"]
        # v0.6.2: message_changed nests the edited message;
        # distinct dedup id like Telegram edits.
        if event.get("subtype") == "message_changed" \
                and isinstance(event.get("message"), dict):
            inner = event["message"]
            if _scalar(inner.get("ts")) is None:
                return None
            return {"channel": channel,
                    "user_id": str(_scalar(inner.get("user"))
                                   or ""),
                    "message_id": "edit:%s:%s" % (
                        inner["ts"],
                        _scalar(event.get("ts")) or ""),
                    "thread_id": str(
                        _scalar(event.get("channel")) or "")
                    or None,
                    "text": str(inner.get("text") or "")
                    if isinstance(inner.get("text"),
                                  (str, type(None))) else "",
                    "attachments": []}
        if _scalar(event.get("ts")) is None:
            return None
        return {"channel": channel,
                "user_id": str(_scalar(event.get("user")) or ""),
                "message_id": str(event["ts"]),
                "thread_id": str(_scalar(event.get("channel"))
                                 or "") or None,
                "text": str(event.get("text") or "")
                if isinstance(event.get("text"), (str, type(None)))
                else "",
                "attachments": []}
    if channel == "whatsapp":
        messages = _whatsapp_messages(payload)
        return messages[0] if messages else None
    # Generic envelope (webhook channel, and the documented shape
    # for host-side adapters of the other channels).
    attachments = payload.get("attachments") or []
    if not isinstance(attachments, list) or not all(
            isinstance(a, dict) for a in attachments):
        return None
    thread_id = payload.get("thread_id")
    if thread_id is not None and _scalar(thread_id) is None:
        return None
    return {"channel": channel,
            "user_id": str(_scalar(payload.get("user_id")) or ""),
            "message_id": str(
                _scalar(payload.get("message_id")) or ""),
            "thread_id": str(thread_id)
            if thread_id is not None else None,
            "text": str(payload.get("text") or "")
            if isinstance(payload.get("text"), (str, type(None)))
            else "",
            "attachments": attachments}


def _whatsapp_messages(payload):
    """Every message in a WhatsApp payload, or [] if malformed.

    v0.6.2: only entry[0].changes[0].messages[0] was read, so
    batched messages after the first were silently dropped
    while the provider got a 200. All entries/changes/messages
    are normalized (bounded); interactive button/list replies
    carry their title as text. Any malformed member fails the
    whole payload (None upstream) rather than half-applying.
    """
    out = []
    try:
        entries = payload["entry"]
        if not isinstance(entries, list) or not entries \
                or len(entries) > 16:
            return []
        for entry in entries:
            changes = entry["changes"]
            if not isinstance(changes, list) or len(changes) > 16:
                return []
            for change in changes:
                value = change["value"]
                if not isinstance(value, dict):
                    return []
                msgs = value.get("messages")
                if msgs is None:
                    continue  # statuses-only change: no message
                if not isinstance(msgs, list) or len(msgs) > 64:
                    return []
                for msg in msgs:
                    if not isinstance(msg, dict):
                        return []
                    text = ""
                    text_obj = msg.get("text")
                    if text_obj is not None:
                        if not isinstance(text_obj, dict):
                            return []
                        text = text_obj.get("body") or ""
                    interactive = msg.get("interactive")
                    if interactive is not None:
                        if not isinstance(interactive, dict):
                            return []
                        for kind in ("button_reply",
                                     "list_reply"):
                            reply = interactive.get(kind)
                            if isinstance(reply, dict):
                                title = reply.get("title")
                                if isinstance(title, str):
                                    text = title
                    if _scalar(msg.get("id")) is None:
                        return []
                    out.append({
                        "channel": "whatsapp",
                        "user_id": str(
                            _scalar(msg.get("from")) or ""),
                        "message_id": str(msg["id"]),
                        "thread_id": None,
                        "text": text if isinstance(text, str)
                        else "",
                        "attachments": []})
    except (KeyError, IndexError, TypeError, AttributeError):
        return []
    return out


def _ignore_reason(channel, payload):
    """Known non-message provider shapes: ack, never dispatch.

    v0.6.2: WhatsApp delivery statuses, Slack bot_message
    (own-bot loop risk) and Telegram membership/reaction
    updates got 400, so providers retried them forever. They
    are acknowledged 200 with an audit entry and no session.
    """
    if not isinstance(payload, dict):
        return None
    if channel == "whatsapp" and not _whatsapp_messages(payload):
        try:
            value = payload["entry"][0]["changes"][0]["value"]
            if isinstance(value, dict) \
                    and isinstance(value.get("statuses"), list):
                return "whatsapp status receipt"
        except (KeyError, IndexError, TypeError):
            pass
        return None
    if channel == "slack":
        event = payload.get("event")
        if isinstance(event, dict) and (
                event.get("subtype") == "bot_message"
                or _scalar(event.get("bot_id")) is not None):
            return "slack bot_message"
    if channel == "telegram":
        # v0.6.3: a bot sender (own-bot loop shape, like Slack
        # bot_message) was dispatched as a user message.
        for key in ("message", "edited_message", "channel_post",
                    "edited_channel_post"):
            msg = payload.get(key)
            if isinstance(msg, dict):
                sender = msg.get("from")
                if isinstance(sender, dict) \
                        and sender.get("is_bot") is True:
                    return "telegram bot_message"
                break
    if channel == "telegram" and _scalar(
            payload.get("update_id")) is not None and not any(
            isinstance(payload.get(k), dict) for k in (
                "message", "edited_message", "channel_post",
                "edited_channel_post", "callback_query")):
        return "telegram non-message update"
    return None


def _provider_callback(channel, payload):
    """Real button shapes -> (user_id, button_id) or None.

    Audit v0.6.1 P2-13: Telegram inline buttons arrive as
    ``callback_query`` and Slack block actions as a form field
    ``payload`` JSON — both were 400/415, so the button path
    could never complete with a real provider shape (loopback
    shape-proven only; live still held).
    """
    if not isinstance(payload, dict):
        return None
    if channel == "telegram" and isinstance(
            payload.get("callback_query"), dict):
        query = payload["callback_query"]
        sender = query.get("from")
        if not isinstance(sender, dict) \
                or _scalar(sender.get("id")) is None \
                or not isinstance(query.get("data"), str) \
                or not query["data"]:
            return None
        return str(sender["id"]), query["data"]
    if channel == "slack" and payload.get("type") in (
            "block_actions", "interactive_message"):
        user = payload.get("user")
        actions = payload.get("actions")
        if not isinstance(user, dict) \
                or _scalar(user.get("id")) is None \
                or not isinstance(actions, list) or not actions \
                or not isinstance(actions[0], dict):
            return None
        button = actions[0].get("value") \
            or actions[0].get("action_id") \
            or actions[0].get("name")
        if not isinstance(button, str) or not button:
            return None
        return str(user["id"]), button
    if channel == "whatsapp":
        # v0.6.2: interactive button/list replies are decision
        # callbacks; the reply id must match a minted button.
        try:
            msg = payload["entry"][0]["changes"][0]["value"] \
                ["messages"][0]
            interactive = msg["interactive"]
            for kind in ("button_reply", "list_reply"):
                reply = interactive.get(kind)
                if isinstance(reply, dict) \
                        and isinstance(reply.get("id"), str) \
                        and reply["id"] \
                        and _scalar(msg.get("from")) is not None:
                    return str(msg["from"]), reply["id"]
        except (KeyError, IndexError, TypeError, AttributeError):
            return None
    return None


def _whatsapp_interactive_count(payload):
    count = 0
    try:
        for entry in payload["entry"]:
            for change in entry["changes"]:
                for msg in change["value"].get("messages") or []:
                    if isinstance(msg, dict) and isinstance(
                            msg.get("interactive"), dict):
                        count += 1
    except (KeyError, IndexError, TypeError, AttributeError):
        return 0
    return count


def _callback_reject_reason(channel, payload):
    """Callback shapes refused outright, never half-applied.

    v0.6.2: a Slack payload with several actions silently
    processed only the first. Slack sends one action per
    click; several actions is a crafted payload, so it is
    refused whole (fail-closed) instead of minting approvals
    for a subset.

    v0.6.3: a WhatsApp batch mixing an interactive callback
    with other messages took the callback path for
    messages[0] only and silently dropped the rest behind a
    200 (or read the callback as plain text when it was not
    first). A callback must arrive alone.
    """
    if channel == "slack" and isinstance(payload, dict) \
            and payload.get("type") in (
                "block_actions", "interactive_message"):
        actions = payload.get("actions")
        if isinstance(actions, list) and len(actions) > 1:
            return "multiple slack actions refused"
    if channel == "whatsapp" and isinstance(payload, dict):
        interactive = _whatsapp_interactive_count(payload)
        if interactive and (
                interactive > 1
                or len(_whatsapp_messages(payload)) > 1):
            return "whatsapp callback must arrive alone"
    return None


# Public names for the app chat channels
# (mothership_app.webhook_channels): same normalization and
# ignore shapes, one mechanism.
normalize_update = _normalize
whatsapp_messages = _whatsapp_messages
ignore_reason = _ignore_reason


class WebhookReceiver:
    """Loopback HTTP receiver in front of a ChannelGateway."""

    def __init__(self, gateway, secrets, host="127.0.0.1", port=0,
                 max_body=MAX_BODY, rate_per_minute=120,
                 read_timeout=10.0, trusted_proxy_hops=0):
        # A slow or stalled client must not hang a receiver
        # thread forever (the auditor P3, internal-ref): every
        # socket read/write on a connection is bounded.
        if not (read_timeout and float(read_timeout) > 0):
            raise ReceiverError("read_timeout must be positive")
        if host not in LOOPBACK_HOSTS:
            raise ReceiverError(
                "webhook receiver binds loopback only; expose it "
                "through your own TLS reverse proxy")
        if not isinstance(secrets, dict) or not secrets:
            raise ReceiverError(
                "channel secrets are required (mode-0600 file "
                "via load_channel_secrets)")
        unknown = set(secrets) - set(CHANNELS)
        if unknown:
            raise ReceiverError(
                f"unknown channels in secrets: {sorted(unknown)}")
        # Per-IP rate bucket behind a proxy (v0.6.3): the
        # receiver binds loopback, so behind the operator's
        # reverse proxy every client_address is 127.0.0.1 and
        # one noisy source starved the single shared bucket.
        # trusted_proxy_hops is the operator's explicit count
        # of proxies that append X-Forwarded-For; the bucket
        # key is then the entry those proxies appended for the
        # real client (position -hops), so a spoofed prefix
        # cannot mint fresh buckets. Default 0: XFF is ignored
        # entirely — trusting it unconfigured would let any
        # direct caller choose its own bucket. The operator
        # must ensure the proxy strips/overwrites inbound XFF
        # or appends reliably; without that, keep 0 and accept
        # the shared bucket (stated, not hidden).
        if isinstance(trusted_proxy_hops, bool) \
                or not isinstance(trusted_proxy_hops, int) \
                or not 0 <= trusted_proxy_hops <= 8:
            raise ReceiverError(
                "trusted_proxy_hops must be an int in [0, 8]")
        self.trusted_proxy_hops = trusted_proxy_hops
        self.gateway = gateway
        self._secrets = dict(secrets)
        self.host = host
        self.max_body = int(max_body)
        self.rate_per_minute = int(rate_per_minute)
        self.read_timeout = float(read_timeout)
        self._hits = {}
        self._approvals = []
        self._lock = threading.Lock()
        receiver = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"
            # P3-5: do not banner the Python version.
            server_version = "NeuGI"
            sys_version = ""
            # Bounds rfile/wfile socket operations (slowloris /
            # stalled-body clients get disconnected, not a
            # permanently hung thread).
            timeout = receiver.read_timeout

            def log_message(self, *args):  # never log bodies
                pass

            def handle_expect_100(self):
                # Body is invited only after route/rate/
                # framing/content-type/cap checks pass.
                return hold_expect_100(self)

            def send_error(self, code, message=None,
                           explain=None):
                self.close_connection = True
                super().send_error(code, message, explain)
                drain_refused_body(self)

            def _reply(self, status, payload):
                # Audit v0.6.0 P1-1: early errors (404/429/400/
                # 415/413) replied before the body was consumed
                # on a keep-alive HTTP/1.1 connection, so the
                # leftover body was parsed as the next request
                # (desync / request smuggling behind a pooling
                # reverse proxy). Every reply closes the
                # connection; a webhook receiver gains nothing
                # from keep-alive.
                body = json.dumps(payload).encode()
                self.close_connection = True
                self.send_response(status)
                self.send_header("Content-Type",
                                 "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Connection", "close")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options",
                                 "nosniff")
                self.send_header("Referrer-Policy", "no-referrer")
                self.send_header("X-Frame-Options", "DENY")
                self.end_headers()
                self.wfile.write(body)
                # Pre-body refusals (404/400/429/415/413)
                # drain the framed body bounded so the
                # close is FIN, not RST eating the reply
                # while the provider is still sending.
                # No-op once the body was consumed.
                drain_refused_body(self)

            def do_GET(self):
                if self.path.split("?", 1)[0] == "/health":
                    # P3-5: health is unauthenticated; it must
                    # not enumerate configured channels.
                    self._reply(200, {
                        "ok": True,
                        "live_channel_connected": False})
                else:
                    self._reply(404, {"ok": False,
                                      "error": "not found"})

            def do_POST(self):
                receiver._post(self)

        class Server(ThreadingHTTPServer):
            daemon_threads = True
            # Windows SO_REUSEADDR lets a second instance
            # hijack a live port (reaudit P2-4 class).
            allow_reuse_address = os.name != "nt"

            def server_bind(self):
                if os.name == "nt":
                    exclusive = getattr(
                        socket, "SO_EXCLUSIVEADDRUSE", None)
                    if exclusive is not None:
                        self.socket.setsockopt(
                            socket.SOL_SOCKET, exclusive, 1)
                super().server_bind()
            # P2-13: ::1 was in LOOPBACK_HOSTS but the default
            # AF_INET family made binding it a gaierror.
            address_family = socket.AF_INET6 \
                if host == "::1" else socket.AF_INET

            def handle_error(self, request, client_address):
                # Timed-out / reset slow clients are expected
                # noise, not a server fault: no traceback spam.
                import sys
                exc = sys.exc_info()[1]
                if isinstance(exc, (TimeoutError, ConnectionError)):
                    return
                super().handle_error(request, client_address)

        self._server = Server((host, port), Handler)
        self.port = self._server.server_address[1]
        self._thread = None

    # -- lifecycle ---------------------------------------------------
    def start(self):
        self._thread = threading.Thread(
            target=self._server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self):
        self._server.shutdown()
        self._server.server_close()
        if self._thread is not None:
            self._thread.join(timeout=5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    def pop_approvals(self):
        """Approved button results (with stamps), host-side only."""
        with self._lock:
            out, self._approvals = self._approvals, []
        return out

    # -- request path --------------------------------------------------
    def _rate_key(self, handler):
        address = handler.client_address[0]
        hops = self.trusted_proxy_hops
        if hops:
            forwarded = handler.headers.get("X-Forwarded-For")
            if isinstance(forwarded, str):
                parts = [p.strip() for p in
                         forwarded.split(",") if p.strip()]
                if len(parts) >= hops:
                    candidate = parts[-hops]
                    try:
                        return "xff:" + str(
                            ipaddress.ip_address(candidate))
                    except ValueError:
                        pass  # malformed: shared bucket
        return address

    def _rate_ok(self, address):
        now = time.time()
        with self._lock:
            # Audit v0.6.0 P2-5: _hits keys lived forever (one
            # per source IP, never evicted). Sweep expired
            # windows once the table grows, so a flood of source
            # addresses cannot grow it without bound.
            if len(self._hits) > 512:
                self._hits = {
                    addr: ts for addr, ts in self._hits.items()
                    if ts and now - ts[-1] < 60}
            hits = [t for t in self._hits.get(address, [])
                    if now - t < 60]
            if len(hits) >= self.rate_per_minute:
                self._hits[address] = hits
                return False
            hits.append(now)
            self._hits[address] = hits
            return True

    def _post(self, handler):
        # P2-13: providers append query strings; routing on the
        # raw path 404'd /webhook/webhook?src=provider.
        route = handler.path.split("?", 1)[0]
        parts = [p for p in route.split("/") if p]
        if len(parts) not in (2, 3) or parts[0] != "webhook" \
                or parts[1] not in CHANNELS \
                or (len(parts) == 3 and parts[2] != "callback"):
            handler._reply(404, {"ok": False, "error": "not found"})
            return
        channel = parts[1]
        callback = len(parts) == 3
        # Audit v0.6.0 P2-12: duplicate framing/signature headers
        # were last-one-wins here while a front proxy may read
        # the first — the two ends then see different requests.
        # Refuse duplicates outright (reply closes, P1-1).
        seen_headers = {}
        for name in handler.headers.keys():
            lowered = name.lower()
            seen_headers[lowered] = \
                seen_headers.get(lowered, 0) + 1
        if any(seen_headers.get(name, 0) > 1 for name in (
                "content-length", "content-type",
                "transfer-encoding", "host",
                "x-neugi-signature", "x-hub-signature-256",
                "x-telegram-bot-api-secret-token",
                "x-slack-signature",
                "x-slack-request-timestamp",
                "x-forwarded-for")):
            handler._reply(400, {
                "ok": False,
                "error": "duplicate framing/signature header"})
            return
        if not self._rate_ok(self._rate_key(handler)):
            handler._reply(429, {"ok": False,
                                 "error": "rate limited"})
            return
        if handler.headers.get("Transfer-Encoding"):
            handler._reply(400, {
                "ok": False,
                "error": "chunked transfer encoding refused"})
            return
        content_type = (handler.headers.get("Content-Type")
                        or "").split(";")[0].strip().lower()
        # P2-13: Slack interactive payloads are form-encoded
        # (payload=<json>); that shape is accepted on the slack
        # channel only, signature still over the raw body.
        form_encoded = content_type == \
            "application/x-www-form-urlencoded" \
            and channel == "slack"
        if content_type != "application/json" \
                and not form_encoded:
            handler._reply(415, {
                "ok": False,
                "error": "Content-Type must be application/json"})
            return
        # P2-12: int() accepted "5_2" and "+52"; a proxy that
        # rejects those frames a different request. ASCII digits
        # only, length-capped before conversion.
        raw_length = handler.headers.get("Content-Length") or ""
        if not re.fullmatch(r"[0-9]{1,10}", raw_length.strip()):
            handler._reply(400, {"ok": False,
                                 "error": "Content-Length required"})
            return
        length = int(raw_length)
        if length > self.max_body:
            handler._reply(413, {"ok": False,
                                 "error": "body over size cap"})
            return
        send_expect_100_if_pending(handler)
        try:
            body = read_body(handler, length)
        except BodyReadTimeout:
            handler._reply(408, {
                "ok": False,
                "error": "request body did not arrive "
                         "within the total deadline"})
            return
        secret = self._secrets.get(channel)
        if not secret:
            handler._reply(503, {
                "ok": False,
                "error": f"channel {channel} not configured"})
            return
        headers = {k: v for k, v in handler.headers.items()}
        if not verify_signature(channel, secret, headers, body):
            # Signature first: unsigned data never reaches the
            # gateway, a session, or downstream parsing. Audited
            # without the body; generic answer to the sender.
            self.gateway.audit.append("receiver_rejected", {
                "channel": channel,
                "reason": "signature verification failed"})
            handler._reply(401, {
                "ok": False,
                "error": "signature verification failed"})
            return
        try:
            if form_encoded:
                fields = urllib.parse.parse_qs(
                    body.decode("utf-8"), max_num_fields=16)
                payload = json.loads(
                    (fields.get("payload") or [""])[0])
            else:
                payload = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError, RecursionError):
            # P2-2: deep-nested JSON raised RecursionError past
            # the handler — 0-byte reply, no audit.
            handler._reply(400, {"ok": False,
                                 "error": "body is not JSON"})
            return
        # P2-13: Slack endpoint handshake. Answered only after
        # signature verification above; echoing the challenge
        # to an unsigned caller would prove nothing.
        if channel == "slack" and isinstance(payload, dict) \
                and payload.get("type") == "url_verification":
            challenge = payload.get("challenge")
            if isinstance(challenge, str) and len(challenge) <= 512:
                handler._reply(200, {"ok": True,
                                     "challenge": challenge})
            else:
                handler._reply(400, {
                    "ok": False, "error": "bad challenge"})
            return
        ignore = None if callback else \
            _ignore_reason(channel, payload)
        if ignore is not None:
            self.gateway.audit.append("receiver_ignored", {
                "channel": channel, "reason": ignore})
            handler._reply(200, {"ok": True,
                                 "decision": "ignored",
                                 "reason": ignore})
            return
        reject = _callback_reject_reason(channel, payload)
        if reject is not None:
            self.gateway.audit.append("receiver_rejected", {
                "channel": channel, "reason": reject})
            handler._reply(400, {"ok": False, "error": reject})
            return
        try:
            provider_cb = None if callback else \
                _provider_callback(channel, payload)
            if callback or provider_cb is not None:
                if not isinstance(payload, dict):
                    raise GatewayError(
                        "callback body must be an object")
                cb_user, cb_button = provider_cb or (
                    str(payload.get("user_id") or ""),
                    str(payload.get("button_id") or ""))
                result = self.gateway.handle_callback(
                    channel, cb_user, cb_button,
                    signature_verified=True)
                # The minted authority stamp stays in-process:
                # never serialized back over HTTP, where any
                # proxy/log could replay it.
                if result.get("authority_stamp") is not None:
                    with self._lock:
                        self._approvals.append(result)
                result = {k: v for k, v in result.items()
                          if k not in ("authority_stamp", "detail")}
            else:
                # WhatsApp batches: every message is handled,
                # none silently dropped behind a 200 (v0.6.2).
                batch = _whatsapp_messages(payload) \
                    if channel == "whatsapp" else []
                if batch:
                    result = None
                    for message in batch:
                        result = self.gateway.handle(
                            message, signature_verified=True)
                    if len(batch) > 1:
                        result = dict(result, batch=len(batch))
                else:
                    message = _normalize(channel, payload)
                    if message is None:
                        handler._reply(400, {
                            "ok": False,
                            "error": "unrecognized update shape"})
                        return
                    result = self.gateway.handle(
                        message, signature_verified=True)
        except GatewayError as exc:
            handler._reply(400, {"ok": False, "error": str(exc)})
            return
        except Exception as exc:
            # P2-2: a handler fault must still answer (generic
            # 500, no detail leak) so the provider retries; the
            # gateway marks the dedup claim failed/retryable.
            self.gateway.audit.append("receiver_error", {
                "channel": channel,
                "error_type": type(exc).__name__})
            handler._reply(500, {
                "ok": False,
                "error": "internal error; retry later"})
            return
        reply = {"ok": True,
                 "decision": result.get("decision"),
                 "reason": result.get("reason")}
        if result.get("batch"):
            reply["batch"] = result["batch"]
        if result.get("injection_flags"):
            reply["injection_flags"] = result["injection_flags"]
        handler._reply(200, reply)

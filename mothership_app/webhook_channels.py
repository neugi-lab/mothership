"""Slack + WhatsApp chat channels: webhook adapters.

Born DISABLED, same contract as the Telegram channel
(``telegram_channel.py``): nothing is accepted and nothing
is sent until a human has ticked the channel in Settings
``channels_enabled``, named at least one allowlisted peer
(Slack user id, WhatsApp number), and supplied the channel
secrets from the vault (connector enabled with send scope)
or the environment. There is no polling thread: Slack
Events API and WhatsApp Cloud API deliver by webhook, so
the app server exposes exactly two signature-verified
inbound paths (``/api/channels/slack/events`` and
``/api/channels/whatsapp/webhook``) and the operator points
their own public HTTPS tunnel/reverse proxy at those paths
only. The app still binds loopback only; MotherShip opens
no public port and ships no tunnel.

One mechanism, not two: signature verification is the
gateway's ``verify_signature`` (Slack ``v0=`` HMAC with the
5-minute replay window, WhatsApp ``X-Hub-Signature-256``
HMAC), payload normalization and non-message shapes are the
webhook receiver's, and an allowlisted text message goes to
the injected ``chat_turn`` callback the app wires to the
existing chat owner, exactly like Telegram. Inbound text is
untrusted data: channel turns get no drone dispatch and no
browser/MCP tools, and file proposals still become
single-use approval cards a human approves in the app.
Replies are text only, sent only after the explicit enable
above, to the fixed provider host (``slack.com`` /
``graph.facebook.com``).

Secret hygiene: outbound tokens ride the vault gate
(``use_secret_via_transport``) or the environment; signing
secrets never leave the vault boundary (the catalog
verifies and returns a bool) or come from the environment.
Secrets are never logged and never put in status, events or
errors; provider error text is scrubbed first. A 429 is a
hard stop (no automatic retry; disable and re-enable to
resume), a rejected token stops the same way, and provider
retries are deduplicated by message id so one message gets
at most one chat turn and one reply.

Transport seam: ``transport(request) -> (status, body)``
with request ``{method, host, path, headers, body}``, the
same shape as the Telegram channel. Tests inject local fake
provider APIs; the default transport is fixed HTTPS egress
to the spec host through the credential opener.
"""
import collections
import hmac
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from mothership_connectors.webhook_receiver import (
    ignore_reason, normalize_update, whatsapp_messages)
from mothership_gateway.gateway import verify_signature
from mothership_gateway.settings import SettingsError
from mothership_http_transport import (
    ResponseTooLarge, credential_opener, read_capped,
    read_capped_truncate)

from . import chat_transport

MAX_HISTORY_TURNS = 20
MAX_HISTORY_CHARS = 4000
RESPONSE_CAP = 1024 * 1024
MAX_SEEN_IDS = 512
RATE_PER_MINUTE = 120
# WhatsApp Cloud API version pin. Meta retires versions on
# a rolling schedule; bump deliberately after checking the
# current Graph API changelog (docs/CHANNELS.md).
GRAPH_API_VERSION = "v21.0"

SPECS = {
    "slack": {
        "label": "Slack",
        "host": "slack.com",
        "connector": "slack",
        "vault_key": "slack_bot_token",
        "signing_vault_key": "slack_signing_secret",
        "verify_vault_key": None,
        "env_token_name": "MOTHERSHIP_SLACK_BOT_TOKEN",
        "env_signing_name": "MOTHERSHIP_SLACK_SIGNING_SECRET",
        "env_verify_name": None,
        "webhook_path": "/api/channels/slack/events",
        "max_reply_chars": 3900,
        "allowlist_setting": "slack_allowlist",
        "allowlist_noun": "Slack user id",
    },
    "whatsapp": {
        "label": "WhatsApp",
        "host": "graph.facebook.com",
        "connector": "whatsapp",
        "vault_key": "whatsapp_access_token",
        "signing_vault_key": "whatsapp_app_secret",
        "verify_vault_key": "whatsapp_verify_token",
        "env_token_name": "MOTHERSHIP_WHATSAPP_ACCESS_TOKEN",
        "env_signing_name": "MOTHERSHIP_WHATSAPP_APP_SECRET",
        "env_verify_name": "MOTHERSHIP_WHATSAPP_VERIFY_TOKEN",
        "webhook_path": "/api/channels/whatsapp/webhook",
        "max_reply_chars": 4000,  # under WhatsApp's 4096
        "allowlist_setting": "whatsapp_allowlist",
        "allowlist_noun": "WhatsApp number",
    },
}

_SLACK_ID = re.compile(r"[UWCDG][A-Z0-9]{2,20}")
_SECRET_SHAPES = re.compile(
    r"xox[baprs]-[A-Za-z0-9\-]{10,}"
    r"|EAA[A-Za-z0-9]{20,}"
    r"|\b[0-9a-f]{32,}\b")
_SLACK_AUTH_ERRORS = frozenset({
    "invalid_auth", "not_authed", "token_revoked",
    "token_expired", "account_inactive"})


class ChannelError(RuntimeError):
    """Channel failure with a human, secret-free message."""


def parse_slack_allowlist(value):
    """Setting text -> tuple of Slack ids (invalid -> ())."""
    ids = []
    for part in str(value or "").split(","):
        part = part.strip().upper()
        if _SLACK_ID.fullmatch(part):
            ids.append(part)
    return tuple(dict.fromkeys(ids))


def parse_whatsapp_allowlist(value):
    """Setting text -> tuple of digit-only numbers."""
    numbers = []
    for part in str(value or "").split(","):
        digits = re.sub(r"[\s\-()]", "", part.strip())
        if digits.startswith("+"):
            digits = digits[1:]
        if re.fullmatch(r"[0-9]{7,15}", digits):
            numbers.append(digits)
    return tuple(dict.fromkeys(numbers))


def _scrub(text, secrets=(), limit=300):
    clean = chat_transport.scrub_chunk(str(text or ""))
    for secret in secrets:
        if secret:
            clean = clean.replace(secret, "[redacted]")
    clean = _SECRET_SHAPES.sub("[redacted]", clean)
    return clean[:limit] if limit else clean


def _mask_number(number):
    digits = str(number or "")
    return ("..." + digits[-4:]) if len(digits) > 4 else "..."


class WebhookChannel:
    """One webhook channel (Slack or WhatsApp) by spec."""

    def __init__(self, name, catalog=None, transport=None,
                 chat_turn=None, emit=None, environ=None):
        if name not in SPECS:
            raise ValueError(f"unknown webhook channel {name!r}")
        self.name = name
        self.spec = SPECS[name]
        self._catalog = catalog
        self._transport = transport or self._real_transport
        self._chat_turn = chat_turn
        self._emit = emit or (lambda kind, summary: None)
        self._environ = os.environ if environ is None else environ
        self._histories = {}
        self._seen = collections.OrderedDict()
        self._hits = []
        self._lock = threading.Lock()
        self._state = {
            "last_error": None, "handled": 0, "refused": 0,
            "ignored": 0, "rate_limited": False,
            "token_rejected": False}

    # -- secrets / sources ------------------------------------
    def _env(self, key):
        if not key:
            return None
        value = str(self._environ.get(key) or "").strip()
        return value or None

    def _env_secrets(self):
        return [v for v in (
            self._env(self.spec["env_token_name"]),
            self._env(self.spec["env_signing_name"]),
            self._env(self.spec["env_verify_name"])) if v]

    def _connector_card(self):
        if self._catalog is None:
            return None
        try:
            return next(
                (c for c in self._catalog.cards()
                 if c["name"] == self.spec["connector"]), None)
        except Exception:
            return None

    def _vault_ready(self, stored_field):
        card = self._connector_card()
        return bool(card and card.get("enabled")
                    and "send" in (card.get("granted_scopes")
                                   or [])
                    and card.get(stored_field))

    def token_source(self):
        if self._env(self.spec["env_token_name"]):
            return "environment"
        if self._vault_ready("key_stored"):
            return "vault"
        return None

    def signing_source(self):
        if self._env(self.spec["env_signing_name"]):
            return "environment"
        if self._vault_ready("signing_key_stored"):
            return "vault"
        return None

    def verify_source(self):
        if not self.spec["verify_vault_key"]:
            return None
        if self._env(self.spec["env_verify_name"]):
            return "environment"
        if self._vault_ready("verify_key_stored"):
            return "vault"
        return None

    # -- config / status --------------------------------------
    def _allowlist_ok(self, allowlist):
        if self.name == "slack":
            # A user id is mandatory; channel ids in the
            # list only narrow where that user may talk.
            # A channel-only list lets nobody in, on purpose:
            # allowlisting a public channel must not make
            # every member a trusted peer.
            return any(i[0] in "UW" for i in allowlist)
        return bool(allowlist)

    def _missing(self, config):
        """First missing setup piece, named, or None."""
        label = self.spec["label"]
        if not config.get("enabled"):
            return (f"OFF (born disabled): tick {label} in "
                    "Chat channels to enable")
        allowlist = tuple(config.get("allowlist") or ())
        if not allowlist:
            return (f"enabled but idle: the {label} "
                    "allowlist is empty, so nobody can talk "
                    "to it and webhooks are refused")
        if not self._allowlist_ok(allowlist):
            return ("enabled but idle: the Slack allowlist "
                    "names no user id (U...); channel ids "
                    "alone let nobody in, add your user id")
        if self.signing_source() is None:
            return (f"enabled but idle: no {label} signing "
                    "secret yet (vault "
                    + self.spec["signing_vault_key"]
                    + " with the " + self.spec["connector"]
                    + " connector enabled, or "
                    + self.spec["env_signing_name"]
                    + " in the environment); unsigned "
                    "webhooks are refused")
        if self.token_source() is None:
            return (f"enabled but idle: no {label} token "
                    "yet (vault " + self.spec["vault_key"]
                    + " with the " + self.spec["connector"]
                    + " connector enabled, or "
                    + self.spec["env_token_name"]
                    + " in the environment); nothing can "
                    "be answered")
        if self.name == "whatsapp":
            if not str(config.get("phone_number_id")
                       or "").strip():
                return ("enabled but idle: the WhatsApp "
                        "phone number id setting is empty; "
                        "replies have no sender")
            if self.verify_source() is None:
                return ("enabled but idle: no WhatsApp "
                        "verify token yet (vault "
                        "whatsapp_verify_token with the "
                        "whatsapp connector enabled, or "
                        "MOTHERSHIP_WHATSAPP_VERIFY_TOKEN "
                        "in the environment); Meta cannot "
                        "verify the webhook")
        return None

    def status(self, config):
        label = self.spec["label"]
        with self._lock:
            state = dict(self._state)
        missing = self._missing(config)
        if missing:
            text = missing
        elif state["rate_limited"]:
            text = (f"stopped: {label} rate limit (429) "
                    "hit; nothing retries on its own, "
                    "disable and re-enable to resume")
        elif state["token_rejected"]:
            text = (f"stopped: {label} rejected the "
                    "token; store a current token, then "
                    "disable and re-enable")
        else:
            text = (f"webhook ready (token from "
                    f"{self.token_source()}, signing "
                    f"secret from {self.signing_source()}); "
                    "point your public HTTPS tunnel or "
                    "reverse proxy at "
                    + self.spec["webhook_path"]
                    + " on this machine only; text replies "
                    "only, risky actions still need an "
                    "approval card in the app")
        return {
            "channel": label, "built": True,
            "enabled": bool(config.get("enabled")),
            "allowlist_count": len(
                tuple(config.get("allowlist") or ())),
            "token_source": self.token_source(),
            "signing_source": self.signing_source(),
            "verify_source": self.verify_source(),
            "ready": missing is None
            and not state["rate_limited"]
            and not state["token_rejected"],
            "running": False,
            "last_error": state["last_error"],
            "handled": state["handled"],
            "refused": state["refused"],
            "ignored": state["ignored"],
            "webhook_path": self.spec["webhook_path"],
            "label": text}

    def reset_stop(self):
        """Disable/re-enable clears a 429/rejected stop."""
        with self._lock:
            self._state["rate_limited"] = False
            self._state["token_rejected"] = False

    # -- outbound ---------------------------------------------
    def _real_transport(self, request):
        """Fixed HTTPS egress to the spec host. Never logs."""
        host = self.spec["host"]
        if request.get("host") != host:
            raise ChannelError(
                f"{self.name} transport host refused")
        body = request.get("body")
        if isinstance(body, str):
            body = body.encode("utf-8")
        req = urllib.request.Request(
            "https://" + host + request["path"],
            data=body, method=request.get("method") or "POST",
            headers={k: v for k, v in
                     (request.get("headers") or {}).items()
                     if k.lower() != "host"})
        try:
            opener = credential_opener()
            with opener.open(req, timeout=30) as resp:
                return resp.status, read_capped(
                    resp, RESPONSE_CAP)
        except urllib.error.HTTPError as exc:
            try:
                detail = read_capped_truncate(exc)
            except Exception:
                detail = b""
            return exc.code, detail
        except (urllib.error.URLError, TimeoutError, OSError,
                ResponseTooLarge):
            raise ChannelError(
                f"could not reach {self.spec['label']}; "
                "check the internet connection") from None

    def _call_api(self, path, payload):
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        token = self._env(self.spec["env_token_name"])
        if token:
            request = {
                "method": "POST", "host": self.spec["host"],
                "path": path,
                "headers": dict(
                    headers, Host=self.spec["host"],
                    Authorization="Bearer " + token),
                "body": body}
            status, raw = self._transport(request)
        elif self._catalog is not None:
            status, raw = self._catalog.use_secret_via_transport(
                self.spec["connector"], self.spec["host"],
                "send", self._transport, method="POST",
                path=path, headers=headers, body=body,
                scope="send",
                operation=f"{self.name}_reply")
        else:
            raise ChannelError("no token configured")
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", "replace")
        if isinstance(raw, dict):
            data = raw
        else:
            try:
                data = json.loads(raw or "")
            except ValueError:
                data = None
        label = self.spec["label"]
        if status == 429:
            with self._lock:
                self._state["rate_limited"] = True
                self._state["last_error"] = (
                    f"{label} rate limit (HTTP 429); "
                    "channel stopped, no automatic retry")
            raise ChannelError(self._state["last_error"])
        if self.name == "slack":
            if isinstance(data, dict) \
                    and data.get("ok") is True:
                return data
            error = ""
            if isinstance(data, dict):
                error = _scrub(data.get("error"),
                               self._env_secrets())
            if error in _SLACK_AUTH_ERRORS \
                    or status in (401, 403):
                with self._lock:
                    self._state["token_rejected"] = True
                    self._state["last_error"] = (
                        "Slack rejected the bot token"
                        + (f" ({error})" if error else "")
                        + "; channel stopped")
                raise ChannelError(self._state["last_error"])
            raise ChannelError(
                "Slack API error"
                + (f" (HTTP {status})" if status else "")
                + (": " + error if error else ""))
        # WhatsApp Cloud API
        if status in (200, 201) and isinstance(data, dict) \
                and isinstance(data.get("messages"), list) \
                and data["messages"]:
            return data
        detail = ""
        if isinstance(data, dict) \
                and isinstance(data.get("error"), dict):
            detail = _scrub(
                data["error"].get("message"),
                self._env_secrets())
        if status in (401, 403):
            with self._lock:
                self._state["token_rejected"] = True
                self._state["last_error"] = (
                    "WhatsApp rejected the access token "
                    f"(HTTP {status}); channel stopped")
            raise ChannelError(self._state["last_error"])
        raise ChannelError(
            "WhatsApp API error"
            + (f" (HTTP {status})" if status else "")
            + (": " + detail if detail else ""))

    def _send_text(self, config, peer, text):
        clean = _scrub(text, self._env_secrets(), limit=None)
        cap = self.spec["max_reply_chars"]
        chunks = [clean[i:i + cap]
                  for i in range(0, len(clean), cap)] or [""]
        for chunk in chunks:
            if not chunk:
                continue
            if self.name == "slack":
                self._call_api(
                    "/api/chat.postMessage",
                    {"channel": peer["channel_id"],
                     "text": chunk})
            else:
                phone_id = str(
                    config.get("phone_number_id") or "").strip()
                self._call_api(
                    f"/{GRAPH_API_VERSION}/{phone_id}"
                    "/messages",
                    {"messaging_product": "whatsapp",
                     "to": peer["user_id"], "type": "text",
                     "text": {"body": chunk}})

    # -- inbound ----------------------------------------------
    def _rate_ok(self):
        now = time.time()
        with self._lock:
            self._hits = [t for t in self._hits
                          if now - t < 60]
            if len(self._hits) >= RATE_PER_MINUTE:
                return False
            self._hits.append(now)
            return True

    def _signature_ok(self, headers, raw):
        secret = self._env(self.spec["env_signing_name"])
        if secret:
            return verify_signature(
                self.name, secret, headers, raw)
        if self._catalog is not None:
            return self._catalog.channel_signature_ok(
                self.spec["connector"], headers, raw)
        return False

    def _refuse(self, status, error):
        return status, {"ok": False, "error": error}

    def handle_post(self, config, headers, raw):
        """One signed webhook POST -> (http_status, payload).

        The payload never echoes message text or secrets.
        After signature verification the answer is 200 even
        for refused/ignored messages, so the provider does
        not retry (or disable the subscription) over a peer
        MotherShip deliberately does not answer.
        """
        label = self.spec["label"]
        if not self._rate_ok():
            return self._refuse(429, "rate limited")
        if self._missing(config) is not None:
            # Born disabled / incomplete setup: refuse
            # before signature work, send nothing, run
            # nothing. Generic on purpose.
            return self._refuse(
                503, f"{label} channel is not enabled")
        with self._lock:
            stopped = self._state["rate_limited"] \
                or self._state["token_rejected"]
        if stopped:
            return self._refuse(
                503, f"{label} channel is stopped")
        if not isinstance(raw, (bytes, bytearray)):
            return self._refuse(400, "body must be bytes")
        raw = bytes(raw)
        headers = {str(k).lower(): str(v)
                   for k, v in (headers or {}).items()}
        if not self._signature_ok(headers, raw):
            with self._lock:
                self._state["refused"] += 1
                self._state["last_error"] = (
                    f"{label} webhook signature "
                    "verification failed; refused")
            self._emit(
                f"channel.{self.name}.refused",
                f"{label} webhook refused: signature "
                "verification failed (nothing run, "
                "no reply sent)")
            return self._refuse(
                401, "signature verification failed")
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (ValueError, UnicodeDecodeError,
                RecursionError):
            return self._refuse(400, "body is not JSON")
        if not isinstance(payload, dict):
            return self._refuse(400, "body must be an object")
        # Slack endpoint handshake, only after signature.
        if self.name == "slack" \
                and payload.get("type") == "url_verification":
            challenge = payload.get("challenge")
            if isinstance(challenge, str) \
                    and len(challenge) <= 512:
                return 200, {"challenge": challenge}
            return self._refuse(400, "bad challenge")
        ignore = ignore_reason(self.name, payload)
        if ignore is not None:
            with self._lock:
                self._state["ignored"] += 1
            return 200, {"ok": True, "decision": "ignored",
                         "reason": ignore}
        messages = self._messages(payload)
        if messages is None:
            return self._refuse(
                400, "unrecognized update shape")
        if not messages:
            with self._lock:
                self._state["ignored"] += 1
            return 200, {"ok": True, "decision": "ignored"}
        handled = refused = ignored = 0
        for message in messages:
            outcome = self._handle_message(config, message)
            handled += outcome == "handled"
            refused += outcome == "refused"
            ignored += outcome == "ignored"
        decision = ("handled" if handled else
                    "refused" if refused else "ignored")
        return 200, {"ok": True, "decision": decision,
                     "handled": handled, "refused": refused,
                     "ignored": ignored}

    def _messages(self, payload):
        """Provider payload -> message dicts, or None."""
        if self.name == "whatsapp":
            batch = whatsapp_messages(payload)
            if not batch:
                # Statuses-only was acked above; anything
                # else unrecognized fails closed.
                return None
            interactive = self._whatsapp_interactive(payload)
            out = []
            for message in batch:
                out.append({
                    "user_id": message["user_id"],
                    "channel_id": None,
                    "message_id": message["message_id"],
                    "text": message["text"],
                    "interactive": interactive.get(
                        message["message_id"], False)})
            return out
        event = payload.get("event")
        if not isinstance(event, dict):
            return None
        if event.get("type") not in ("message", "app_mention"):
            return []
        if event.get("subtype") not in (
                None, "file_share", "thread_broadcast"):
            # Edits, deletes, joins, bot_message (acked
            # above) and friends never start a chat turn.
            return []
        message = normalize_update("slack", payload)
        if message is None:
            return None
        text = message["text"]
        # An app_mention carries the bot mention inline;
        # it is addressing, not content.
        text = re.sub(r"^\s*(<@[UW][A-Z0-9]+>\s*)+", "",
                      text)
        return [{"user_id": message["user_id"],
                 "channel_id": message["thread_id"],
                 "message_id": message["message_id"],
                 "text": text, "interactive": False}]

    @staticmethod
    def _whatsapp_interactive(payload):
        """message_id -> True for button/list replies.

        MotherShip sends no WhatsApp buttons, so an
        interactive reply is never a chat turn (and never
        an approval): it gets the text-only notice.
        """
        out = {}
        try:
            for entry in payload.get("entry") or []:
                for change in entry.get("changes") or []:
                    value = change.get("value") or {}
                    for msg in value.get("messages") or []:
                        if isinstance(msg, dict) \
                                and isinstance(
                                    msg.get("interactive"),
                                    dict):
                            out[str(msg.get("id"))] = True
        except (AttributeError, TypeError):
            return {}
        return out

    def _peer_allowed(self, config, message):
        allowlist = tuple(config.get("allowlist") or ())
        if self.name == "whatsapp":
            return message["user_id"] in allowlist
        if message["user_id"] not in allowlist:
            return False
        channels = [i for i in allowlist if i[0] in "CDG"]
        return not channels \
            or message["channel_id"] in channels

    def _peer_label(self, message):
        if self.name == "whatsapp":
            return "number " + _mask_number(
                message["user_id"])
        return f"user {message['user_id']}"

    def _handle_message(self, config, message):
        label = self.spec["label"]
        # Provider retries (Slack retry headers, WhatsApp
        # redelivery) must not re-run the chat turn or
        # re-send the reply: one message id, one turn.
        dedup_key = (message["channel_id"] or "") + ":" \
            + str(message["message_id"])
        with self._lock:
            if dedup_key in self._seen:
                self._state["ignored"] += 1
                return "ignored"
            self._seen[dedup_key] = True
            while len(self._seen) > MAX_SEEN_IDS:
                self._seen.popitem(last=False)
        if not self._peer_allowed(config, message):
            # No reply: a stranger learns nothing, not even
            # that the channel is alive. Counted + event
            # only, message text never stored or logged.
            with self._lock:
                self._state["refused"] += 1
            self._emit(
                f"channel.{self.name}.refused",
                f"{label} message refused: "
                f"{self._peer_label(message)} is not in "
                "the allowlist (no reply sent)")
            return "refused"
        text = message["text"] \
            if isinstance(message["text"], str) else ""
        if message.get("interactive") or not text.strip():
            try:
                self._send_text(
                    config, message,
                    f"MotherShip reads text messages only "
                    f"on {label}; send text and I will "
                    "answer.")
            except (ChannelError, SettingsError) as exc:
                self._note_error(exc)
            with self._lock:
                self._state["ignored"] += 1
            return "ignored"
        text = text.strip()[:chat_transport.MAX_USER_CHARS]
        peer_key = (message["channel_id"] or "") + ":" \
            + message["user_id"]
        history = list(self._histories.get(peer_key) or [])
        try:
            reply = self._chat_turn(
                text, peer_key, history,
                request_id=f"{self.name}-"
                f"{message['message_id']}"[:128])
        except Exception:
            reply = ("MotherShip could not answer that "
                     "message; nothing was run. Try again, "
                     "or open the app.")
        reply = str(reply or "").strip() or (
            "MotherShip produced no answer; nothing was run.")
        try:
            self._send_text(config, message, reply)
        except (ChannelError, SettingsError) as exc:
            # Acked to the provider (deduped above), named
            # in status; no silent retry loop.
            self._note_error(exc)
            return "ignored"
        history = (history + [
            {"role": "user",
             "content": text[:MAX_HISTORY_CHARS]},
            {"role": "assistant",
             "content": reply[:MAX_HISTORY_CHARS]}]
        )[-MAX_HISTORY_TURNS:]
        self._histories[peer_key] = history
        with self._lock:
            self._state["handled"] += 1
            self._state["last_error"] = None
        self._emit(
            f"channel.{self.name}.handled",
            f"{label} message answered for "
            f"{self._peer_label(message)} "
            f"({len(text)} chars in, {len(reply)} chars "
            "out, text only)")
        return "handled"

    def _note_error(self, exc):
        message = _scrub(exc, self._env_secrets())
        with self._lock:
            self._state["last_error"] = message

    # -- WhatsApp verification handshake ----------------------
    def handle_verify(self, config, query):
        """GET hub challenge -> (status, body_text).

        The challenge is echoed only when the channel is
        fully enabled and the verify token matches; every
        other caller gets a generic refusal.
        """
        if self.name != "whatsapp":
            return 405, "method not allowed"
        if not self._rate_ok():
            return 429, "rate limited"
        query = query or {}
        mode = query.get("hub.mode")
        given = query.get("hub.verify_token")
        challenge = query.get("hub.challenge")
        if self._missing(config) is not None \
                or mode != "subscribe" \
                or not isinstance(given, str) or not given \
                or not isinstance(challenge, str) \
                or not challenge or len(challenge) > 512:
            return 403, "verification refused"
        expected = self._env(self.spec["env_verify_name"])
        if expected:
            ok = hmac.compare_digest(
                given.encode("utf-8", "surrogatepass"),
                expected.encode("utf-8", "surrogatepass"))
        elif self._catalog is not None:
            ok = self._catalog.channel_verify_token_ok(
                self.spec["connector"], given)
        else:
            ok = False
        if not ok:
            with self._lock:
                self._state["refused"] += 1
            self._emit(
                "channel.whatsapp.refused",
                "WhatsApp webhook verification refused: "
                "verify token mismatch")
            return 403, "verification refused"
        return 200, challenge

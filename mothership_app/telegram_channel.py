"""Telegram bot channel: the polling chat channel.

Born DISABLED. Nothing polls until a human has done all of:
ticked Telegram in Settings ``channels_enabled``, named at
least one numeric chat id in ``telegram_chat_allowlist``,
and supplied a bot token from the vault (``telegram``
connector enabled with send scope, key
``telegram_bot_token``) or the
``MOTHERSHIP_TELEGRAM_BOT_TOKEN`` environment variable.
Slack and WhatsApp are the signed-webhook channels in
``webhook_channels.py``, under the same born-disabled
contract.

This module is only the channel adapter. It owns no chat
brain: an allowlisted text message is handed to the injected
``chat_turn`` callback, which the app wires to the existing
chat owner (``MotherShipApp.chat_events`` ->
``chat_transport.stream_chat_events``), so persona, memory
recall, redaction, dummy/live labelling and approval cards
are the same ones the app chat uses. Inbound text is
untrusted data: the app runs channel turns with drone
dispatch, browser tools and MCP tools off, and file
proposals still become single-use approval cards that a
human approves in the app; nothing risky runs from a
Telegram message alone. Replies are text only.

Token hygiene: the vault path substitutes the token into
the request path inside the vault gate
(``use_secret_path_template``); the environment path builds
the same path in this module. Either way the finished path
is never logged, never put in status/events/errors, and API
error text is scrubbed before it is stored. A 429 is a hard
stop (polling stops, no automatic retry); a 401 stops too.

Transport seam: ``transport(request) -> (status, body)``
where request is ``{method, host, path, headers, body}``.
Tests inject a local fake Telegram API; the default
transport is fixed HTTPS egress to api.telegram.org through
the credential opener (no redirects, no proxy env, capped
reads).
"""
import json
import os
import re
import threading
import time
import urllib.error
import urllib.request

from mothership_gateway.settings import SettingsError
from mothership_http_transport import (
    ResponseTooLarge, credential_opener, read_capped,
    read_capped_truncate)

from . import chat_transport

HOST = "api.telegram.org"
CONNECTOR = "telegram"
VAULT_KEY = "telegram_bot_token"
ENV_NAME = "MOTHERSHIP_TELEGRAM_BOT_TOKEN"
POLL_TIMEOUT_SECONDS = 25
MAX_REPLY_CHARS = 4000  # under Telegram's 4096 limit
MAX_HISTORY_TURNS = 20
MAX_HISTORY_CHARS = 4000
RESPONSE_CAP = 1024 * 1024
_TOKEN_SHAPE = re.compile(r"\d{5,}:[A-Za-z0-9_\-]{20,}")


class TelegramError(RuntimeError):
    """Channel failure with a human, token-free message."""


def parse_allowlist(value):
    """Setting text -> tuple of int chat ids (invalid -> ())."""
    ids = []
    for part in str(value or "").split(","):
        part = part.strip()
        if re.fullmatch(r"-?\d{1,20}", part or ""):
            ids.append(int(part))
    return tuple(dict.fromkeys(ids))


def _scrub(text, token="", limit=300):
    clean = chat_transport.scrub_chunk(str(text or ""))
    if token:
        clean = clean.replace(token, "[redacted]")
    clean = _TOKEN_SHAPE.sub("[redacted]", clean)
    return clean[:limit] if limit else clean


def real_transport(request):
    """Fixed HTTPS egress to api.telegram.org. Never logs."""
    if request.get("host") != HOST:
        raise TelegramError("telegram transport host refused")
    body = request.get("body")
    if isinstance(body, str):
        body = body.encode("utf-8")
    req = urllib.request.Request(
        "https://" + HOST + request["path"],
        data=body, method=request.get("method") or "POST",
        headers={k: v for k, v in
                 (request.get("headers") or {}).items()
                 if k.lower() != "host"})
    timeout = POLL_TIMEOUT_SECONDS + 15
    try:
        opener = credential_opener()
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, read_capped(resp, RESPONSE_CAP)
    except urllib.error.HTTPError as exc:
        try:
            detail = read_capped_truncate(exc)
        except Exception:
            detail = b""
        return exc.code, detail
    except (urllib.error.URLError, TimeoutError, OSError,
            ResponseTooLarge):
        # The exception text can carry the URL (and token);
        # it never leaves this function.
        raise TelegramError(
            "could not reach Telegram; check the internet "
            "connection") from None


class TelegramChannel:
    """Long-poll adapter; config is read fresh every poll."""

    def __init__(self, catalog=None, transport=None,
                 chat_turn=None, emit=None, environ=None,
                 poll_timeout=POLL_TIMEOUT_SECONDS):
        self._catalog = catalog
        self._transport = transport or real_transport
        self._chat_turn = chat_turn
        self._emit = emit or (lambda kind, summary: None)
        self._environ = os.environ if environ is None else environ
        self._poll_timeout = max(0, int(poll_timeout))
        self._offset = 0
        self._histories = {}
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self._state = {
            "running": False, "stopping": False,
            "last_poll_at": None, "last_error": None,
            "handled": 0, "refused": 0, "ignored": 0,
            "rate_limited": False, "token_rejected": False}

    # -- config / status --------------------------------------
    def _env_token(self):
        token = str(self._environ.get(ENV_NAME) or "").strip()
        return token or None

    def token_source(self):
        if self._env_token():
            return "environment"
        if self._catalog is not None:
            try:
                card = next(
                    (c for c in self._catalog.cards()
                     if c["name"] == CONNECTOR), None)
            except Exception:
                card = None
            if card and card.get("enabled") \
                    and "send" in (card.get("granted_scopes")
                                   or []) \
                    and card.get("key_stored"):
                return "vault"
        return None

    def status(self, config):
        enabled = bool(config.get("enabled"))
        allowlist = tuple(config.get("allowlist") or ())
        source = self.token_source()
        with self._lock:
            state = dict(self._state)
        if not enabled:
            label = ("OFF (born disabled): tick Telegram in "
                     "Chat channels to enable")
        elif not allowlist:
            label = ("enabled but idle: the Telegram chat "
                     "allowlist is empty, so nobody can talk "
                     "to it and nothing polls")
        elif source is None:
            label = ("enabled but idle: no bot token yet "
                     "(vault telegram_bot_token with the "
                     "telegram connector enabled, or "
                     + ENV_NAME + " in the environment)")
        elif state["rate_limited"]:
            label = ("stopped: Telegram rate limit (429) "
                     "hit; polling does not retry on its "
                     "own, disable and re-enable to resume")
        elif state["token_rejected"]:
            label = ("stopped: Telegram rejected the bot "
                     "token; store a current token, then "
                     "disable and re-enable")
        elif state["running"]:
            label = ("polling Telegram (long-poll "
                     "getUpdates, token from " + source
                     + "); text replies only, risky actions "
                     "still need an approval card in the app")
        else:
            label = ("enabled and configured (token from "
                     + source + "); polling runs while the "
                     "app server is serving")
        return {
            "channel": "Telegram", "built": True,
            "enabled": enabled,
            "allowlist_count": len(allowlist),
            "token_source": source,
            "running": state["running"],
            "stopping": state["stopping"],
            "last_poll_at": state["last_poll_at"],
            "last_error": state["last_error"],
            "handled": state["handled"],
            "refused": state["refused"],
            "ignored": state["ignored"],
            "label": label}

    # -- API call ---------------------------------------------
    def _call(self, method, payload, operation):
        """One Bot API call; returns the parsed result."""
        body = json.dumps(payload).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        token = self._env_token()
        if token:
            request = {
                "method": "POST", "host": HOST,
                "path": "/bot" + token + "/" + method,
                "headers": dict(headers, Host=HOST),
                "body": body}
            status, raw = self._transport(request)
        elif self._catalog is not None:
            status, raw = self._catalog.use_secret_path_template(
                CONNECTOR, HOST, "send", self._transport,
                method="POST",
                path_template="/bot{secret}/" + method,
                headers=headers, body=body, scope="send",
                operation=operation)
        else:
            raise TelegramError("no bot token configured")
        if isinstance(raw, (bytes, bytearray)):
            raw = raw.decode("utf-8", "replace")
        if isinstance(raw, dict):
            data = raw
        else:
            try:
                data = json.loads(raw or "")
            except ValueError:
                data = None
        if status == 429:
            with self._lock:
                self._state["rate_limited"] = True
                self._state["last_error"] = (
                    "Telegram rate limit (HTTP 429); "
                    "polling stopped, no automatic retry")
            raise TelegramError(self._state["last_error"])
        if status in (401, 403, 404):
            with self._lock:
                self._state["token_rejected"] = True
                self._state["last_error"] = (
                    "Telegram rejected the bot token "
                    f"(HTTP {status}); polling stopped")
            raise TelegramError(self._state["last_error"])
        if not isinstance(data, dict) or data.get("ok") is not True:
            detail = ""
            if isinstance(data, dict):
                detail = _scrub(data.get("description"), token)
            raise TelegramError(
                "Telegram API error"
                + (f" (HTTP {status})" if status else "")
                + (": " + detail if detail else ""))
        return data.get("result")

    def _send_text(self, chat_id, text):
        clean = _scrub(text, limit=None)
        chunks = [clean[i:i + MAX_REPLY_CHARS]
                  for i in range(0, len(clean),
                                 MAX_REPLY_CHARS)] or [""]
        for chunk in chunks:
            if chunk:
                self._call("sendMessage",
                           {"chat_id": chat_id, "text": chunk},
                           "telegram_reply")

    # -- polling ----------------------------------------------
    def poll_once(self, config):
        """One getUpdates round; deterministic for tests."""
        if not config.get("enabled"):
            return {"polled": False, "reason": "disabled",
                    "handled": 0, "refused": 0}
        allowlist = tuple(config.get("allowlist") or ())
        if not allowlist:
            with self._lock:
                self._state["last_error"] = (
                    "allowlist empty: nobody is allowed, "
                    "nothing polled")
            return {"polled": False, "reason": "allowlist_empty",
                    "handled": 0, "refused": 0}
        if self.token_source() is None:
            with self._lock:
                self._state["last_error"] = (
                    "no bot token in vault or environment; "
                    "nothing polled")
            return {"polled": False, "reason": "no_token",
                    "handled": 0, "refused": 0}
        with self._lock:
            if self._state["rate_limited"] \
                    or self._state["token_rejected"]:
                return {"polled": False, "reason": "stopped",
                        "handled": 0, "refused": 0}
        try:
            updates = self._call(
                "getUpdates",
                {"offset": self._offset,
                 "timeout": self._poll_timeout,
                 "allowed_updates": ["message"]},
                "telegram_poll")
        except (TelegramError, SettingsError) as exc:
            message = _scrub(exc)
            with self._lock:
                self._state["last_error"] = message
            return {"polled": True, "reason": "error",
                    "error": message, "handled": 0,
                    "refused": 0}
        with self._lock:
            self._state["last_poll_at"] = int(time.time())
            self._state["last_error"] = None
        handled = refused = 0
        for update in updates if isinstance(updates, list) else []:
            if not isinstance(update, dict):
                continue
            update_id = update.get("update_id")
            if isinstance(update_id, int) \
                    and not isinstance(update_id, bool):
                self._offset = max(self._offset, update_id + 1)
            outcome = self._handle_update(update, allowlist)
            handled += outcome == "handled"
            refused += outcome == "refused"
        return {"polled": True, "reason": "ok",
                "handled": handled, "refused": refused,
                "offset": self._offset}

    def _handle_update(self, update, allowlist):
        message = update.get("message")
        if not isinstance(message, dict):
            with self._lock:
                self._state["ignored"] += 1
            return "ignored"
        chat = message.get("chat")
        chat_id = chat.get("id") if isinstance(chat, dict) \
            else None
        sender = message.get("from")
        if not isinstance(chat_id, int) \
                or isinstance(chat_id, bool) \
                or (isinstance(sender, dict)
                    and sender.get("is_bot")):
            with self._lock:
                self._state["ignored"] += 1
            return "ignored"
        if chat_id not in allowlist:
            # No reply: a stranger learns nothing, not even
            # that the bot is alive. Counted + event only,
            # message text never stored or logged.
            with self._lock:
                self._state["refused"] += 1
            self._emit(
                "channel.telegram.refused",
                f"Telegram message refused: chat {chat_id} "
                "is not in the allowlist (no reply sent)")
            return "refused"
        text = message.get("text")
        if not isinstance(text, str) or not text.strip():
            self._send_text(
                chat_id,
                "MotherShip reads text messages only on "
                "Telegram; send text and I will answer.")
            with self._lock:
                self._state["ignored"] += 1
            return "ignored"
        text = text.strip()[:chat_transport.MAX_USER_CHARS]
        history = list(self._histories.get(chat_id) or [])
        update_id = update.get("update_id")
        try:
            reply = self._chat_turn(
                text, chat_id, history,
                request_id=f"telegram-{chat_id}-{update_id}")
        except Exception:
            reply = ("MotherShip could not answer that "
                     "message; nothing was run. Try again, "
                     "or open the app.")
        reply = str(reply or "").strip() or (
            "MotherShip produced no answer; nothing was run.")
        self._send_text(chat_id, reply)
        history = (history + [
            {"role": "user",
             "content": text[:MAX_HISTORY_CHARS]},
            {"role": "assistant",
             "content": reply[:MAX_HISTORY_CHARS]}]
        )[-MAX_HISTORY_TURNS:]
        self._histories[chat_id] = history
        with self._lock:
            self._state["handled"] += 1
        self._emit(
            "channel.telegram.handled",
            f"Telegram message answered for chat {chat_id} "
            f"({len(text)} chars in, {len(reply)} chars out, "
            "text only)")
        return "handled"

    # -- thread lifecycle -------------------------------------
    def start(self, config_provider):
        """Start the poll thread if config allows; idempotent."""
        with self._lock:
            if self._thread and self._thread.is_alive():
                return False
            self._state["rate_limited"] = False
            self._state["token_rejected"] = False
        self._stop.clear()

        def loop():
            with self._lock:
                self._state["running"] = True
                self._state["stopping"] = False
            try:
                while not self._stop.is_set():
                    config = config_provider()
                    if not config.get("enabled"):
                        break
                    result = self.poll_once(config)
                    if result.get("reason") in (
                            "stopped", "allowlist_empty",
                            "no_token"):
                        # Idle until config changes; the app
                        # re-syncs on every relevant save.
                        self._stop.wait(2)
                        if result.get("reason") == "stopped":
                            break
                        continue
                    # Long-poll already waited server-side;
                    # this only paces instant fake/empty
                    # returns so the loop never spins.
                    self._stop.wait(0.5)
            finally:
                with self._lock:
                    self._state["running"] = False
                    self._state["stopping"] = False

        self._thread = threading.Thread(
            target=loop, daemon=True,
            name="mothership-telegram")
        self._thread.start()
        return True

    def stop(self):
        """Stop polling; an in-flight long-poll ends first."""
        self._stop.set()
        with self._lock:
            if self._state["running"]:
                self._state["stopping"] = True
        return self._thread is not None \
            and self._thread.is_alive()

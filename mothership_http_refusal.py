"""One owner for pre-body HTTP refusal mechanics.

All three loopback HTTP handlers (app server, webhook
receiver, MCP server) refuse some requests from the headers
alone: bad Host/Origin, duplicate framing headers, chunked
transfer encoding, missing auth, bad or oversize
Content-Length. Two failure classes live in that moment:

1. Reply-then-close with unread body bytes in the socket
   receive buffer makes the kernel send RST, which can eat
   the refusal reply while the client is still sending
   (audit v0.10.11: a 2 MB oversize POST aborted on Windows
   with WinError 10053 and no 413 JSON was ever seen).
   ``drain_refused_body`` flushes the reply, half-closes
   (FIN after the reply), then drains and discards the
   declared body within byte/second caps so the close is
   clean. The caps are the anti-pin-thread bound: a huge or
   trickling body still gets cut, but only after the reply
   and FIN are already on the wire.

2. ``Expect: 100-continue``: the stdlib default
   ``handle_expect_100`` invites the body before any
   guard/auth/cap decision. ``hold_expect_100`` (the
   override body) records the expectation without sending
   100; the handler decides from the headers, refuses with
   a final reply (body never invited, nothing to drain), or
   calls ``send_expect_100_if_pending`` once the request is
   accepted and only then reads the body.

Handlers track ``_body_consumed`` (set once the body has
been read) and ``_expect_100_pending``; their reply helper
calls ``drain_refused_body`` after every reply, which is a
no-op when the body was consumed, absent, or never invited.
That makes the whole refusal class drain-safe by
construction instead of per-route memory.
"""
import socket
import time

MAX_REFUSED_DRAIN_BYTES = 16 * 1024 * 1024
MAX_REFUSED_DRAIN_SECONDS = 5.0
# Unknown-length bodies (chunked, duplicate/bad
# Content-Length): drain until EOF/cap, but do not wait the
# full deadline for a client that has finished sending and
# is holding the connection open -- a short idle gap ends
# the drain. A slow-drip sender keeps the drain alive only
# up to the total deadline above.
_UNKNOWN_IDLE_SECONDS = 1.0


def hold_expect_100(handler):
    """``handle_expect_100`` override: do not invite the
    body yet. Returning True lets dispatch proceed to the
    handler method, which refuses from the headers or sends
    the 100 itself via send_expect_100_if_pending."""
    handler._expect_100_pending = True
    return True


def send_expect_100_if_pending(handler):
    """Send the held 100 Continue, once, when the request
    has passed guard/auth/cap and the body is about to be
    read. No-op when the client never asked."""
    if not getattr(handler, "_expect_100_pending", False):
        return
    handler._expect_100_pending = False
    handler.send_response_only(100)
    handler.end_headers()
    handler.wfile.flush()


def _declared_length(handler):
    """(known_length_or_None, body_may_be_in_flight).

    A single ASCII-digit Content-Length is known. Duplicate
    Content-Length, a malformed one, or any
    Transfer-Encoding means bytes may be in flight with no
    trustworthy length. No framing headers at all means no
    body to drain."""
    headers = getattr(handler, "headers", None)
    if headers is None:
        return None, False
    lengths = headers.get_all("Content-Length") or []
    if len(lengths) == 1:
        raw = lengths[0].strip()
        if raw.isascii() and raw.isdigit() and len(raw) <= 10:
            return int(raw), int(raw) > 0
        return None, True
    if lengths or headers.get("Transfer-Encoding"):
        return None, True
    return None, False


def drain_refused_body(handler,
                       max_bytes=MAX_REFUSED_DRAIN_BYTES,
                       max_seconds=MAX_REFUSED_DRAIN_SECONDS):
    """After a refusal reply: flush, FIN, bounded drain.

    No-op when the body was already consumed, when no body
    was framed, or when Expect: 100-continue was held (the
    body was never invited; a compliant client sends
    nothing more after the final reply). Never raises: the
    reply is already sent and a vanished client is not an
    error worth a traceback."""
    if getattr(handler, "_body_consumed", False):
        return
    if getattr(handler, "_expect_100_pending", False):
        handler._expect_100_pending = False
        return
    known, in_flight = _declared_length(handler)
    if not in_flight:
        return
    try:
        handler.wfile.flush()
        handler.connection.shutdown(socket.SHUT_WR)
    except OSError:
        return
    remaining = max_bytes if known is None \
        else min(known, max_bytes)
    deadline = time.monotonic() + max_seconds
    while remaining > 0:
        wait = deadline - time.monotonic()
        if wait <= 0:
            return
        if known is None:
            wait = min(wait, _UNKNOWN_IDLE_SECONDS)
        try:
            handler.connection.settimeout(wait)
            chunk = handler.rfile.read1(min(65536, remaining))
        except OSError:
            return
        if not chunk:
            return
        remaining -= len(chunk)

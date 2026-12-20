"""One owner for outbound urllib transport mechanics.

Every leg that carries a credential (Authorization header) or
talks to a loopback control endpoint (CDP, desktop shell) must
open through ``credential_opener`` / ``open_credential`` here,
never ``urllib.request.urlopen`` directly:

- Redirects are refused. urllib's default redirect handler
  copies the Authorization header onto the redirected request,
  so a 3xx from the pinned host would hand the key to whatever
  host the Location names. Refusing turns a redirect into an
  HTTPError the caller already handles as a provider failure.
- Proxy environment is ignored (``ProxyHandler({})``). The
  default opener reads http_proxy/https_proxy and would route
  a credential-bearing request (or a loopback CDP call) through
  an environment-named proxy, in plaintext for http. A proxy
  the operator actually wants must be an explicit, reviewed
  configuration, not ambient environment.
- Response and error bodies are read through ``read_capped``
  (fail closed over the cap) or ``read_capped_truncate``
  (error-detail reads, where only a prefix is ever shown), so
  a hostile or broken endpoint cannot grow memory without
  bound before a cap elsewhere applies.

Honest limit: this is NOT pinned HTTPS. DNS is still resolved
by the stdlib at connect time (rebinding between any earlier
check and connect is not closed here), and there is no
CONNECT-proxy policy. A single-owner pinned transport (the
shape mothership_connectors.connector_runtime and the MCP
HTTP client already use for their legs) is a separate, larger
design; this module must not be described as pinning.
"""
import time
import urllib.request

# Error-detail reads only ever surface a few hundred chars;
# 64 KiB is generous headroom and bounds a hostile error body.
ERROR_BODY_CAP = 64 * 1024


class ResponseTooLarge(ValueError):
    """A capped read exceeded its byte cap (fail closed)."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers,
                         newurl):
        # Returning None makes urllib raise HTTPError for the
        # 3xx instead of following it with credentials attached.
        return None


def credential_opener():
    """Opener that refuses redirects and ignores proxy env."""
    return urllib.request.build_opener(
        _NoRedirect(), urllib.request.ProxyHandler({}))


def open_credential(request, timeout=None):
    """``urlopen`` replacement for credential/loopback legs."""
    opener = credential_opener()
    return opener.open(request, timeout=timeout)


def download_opener():
    """Proxy-free opener for credential-free downloads.

    Redirects stay enabled (CDN hops are the normal shape for
    a pinned-artifact download and no Authorization header is
    attached to leak), but proxy environment is still ignored:
    integrity comes from the caller's exact-size + SHA-256
    pin, never from the route the bytes took.
    """
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({}))


def _read_some(stream, want):
    # read1 returns after at most one raw recv, so a total
    # deadline is re-checked between drips; read(n) would loop
    # internally until n bytes or EOF under the socket timeout.
    read1 = getattr(stream, "read1", None)
    if callable(read1):
        return read1(want)
    return stream.read(want)


def read_capped(stream, cap, deadline=None):
    """Read ``stream`` whole, refusing more than ``cap`` bytes.

    Raises ResponseTooLarge past the cap (never silently
    truncates a body the caller will parse) and TimeoutError
    if ``deadline`` (monotonic) passes mid-body. The stream is
    not closed; the caller owns it.
    """
    if cap < 0:
        raise ValueError("cap must be >= 0")
    chunks, total = [], 0
    while total <= cap:
        if deadline is not None \
                and time.monotonic() >= deadline:
            raise TimeoutError(
                "response body exceeded total deadline")
        chunk = _read_some(stream, min(65536, cap + 1 - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    if total > cap:
        raise ResponseTooLarge(
            f"response body over {cap} byte cap")
    return b"".join(chunks)


def read_capped_truncate(stream, cap=ERROR_BODY_CAP):
    """Read at most ``cap`` bytes, truncating the rest.

    For error bodies: only a prefix is ever shown, so stopping
    at the cap is the honest bound; the caller closes the
    stream. Returns b"" for a missing/empty stream body.
    """
    if stream is None or cap <= 0:
        return b""
    chunks, total = [], 0
    while total < cap:
        chunk = _read_some(stream, min(65536, cap - total))
        if not chunk:
            break
        chunks.append(chunk)
        total += len(chunk)
    return b"".join(chunks)

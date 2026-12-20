"""One owner for outbound Python HTTP transport mechanics.

Every leg that carries a credential (Authorization header),
talks to a loopback control endpoint (CDP, desktop shell), or
downloads a pinned artifact must open through
``credential_opener`` / ``open_credential`` /
``download_opener`` here, never ``urllib.request.urlopen``
directly. The openers keep the urllib request/response shape
callers already handle (``Request`` in, response with
``status``/``read``/``read1``/``readline`` out, ``HTTPError``
for error statuses, ``URLError`` for transport failures) but
the wire leg is pinned, not urllib's re-resolving opener:

- DNS pinning: the hostname is resolved exactly once per hop,
  every answer is validated (poison rule, as in
  ``mothership_executor.isolation.check_egress_host`` and the
  connector runtime: one non-public answer refuses the whole
  resolution), and the TCP connection is made to one of those
  validated addresses directly. Nothing re-resolves between
  check and connect, so a TTL-0 rebinding flip cannot move
  the connection to a private/metadata address. TLS SNI and
  certificate hostname verification use the original
  hostname, and the Host header names the original host
  (with a non-default port), so pinning weakens neither.
- Destination policy: a name must resolve only to genuinely
  global addresses. Loopback destinations are the one
  existing explicit shape (literal loopback IP, ``localhost``
  or ``*.localhost``) and then every answer must be loopback,
  so a poisoned localhost answer cannot escape either.
  Private/reserved/link-local/CGNAT/metadata answers, numeric
  address spellings (``2130706433``, ``0x7f000001``,
  ``0177.0.0.1``), single-label and ``.local`` names are
  refused unless the caller passes the exact host in
  ``allow_private_hosts`` (an explicit, reviewed allowlist;
  no current caller does). Fake-IP TUN answers
  (198.18.0.0/15) are refused unless the caller passes
  ``allow_fake_ip=True`` consent, and then only for an https
  hostname (TLS identity is what pins that leg), never for a
  literal fake-IP host -- the same consent shape web research
  and ``check_egress_host`` already use.
- Credential legs refuse redirects: urllib's default redirect
  handler copies the Authorization header onto the redirected
  request, so a 3xx from the pinned host would hand the key
  to whatever host the Location names. Refusing turns a
  redirect into an HTTPError the caller already handles as a
  provider failure.
- Download legs (no credential, artifact SHA-256 pinned by
  the caller) may follow redirects, but each hop is resolved,
  validated and pinned from scratch, an https-to-http
  downgrade is refused, and Authorization/Cookie/
  Proxy-Authorization headers are stripped whenever the
  origin (scheme, host, port) changes, so a redirect can
  never carry a credential to a new host or into a private
  address.
- Proxy environment is ignored: no proxy is ever read from
  the environment, so an ambient http_proxy/https_proxy
  cannot reroute a credential-bearing request (in plaintext
  for http) or a loopback CDP call. A proxy the operator
  actually wants must be an explicit, reviewed configuration,
  not ambient environment; there is no CONNECT-proxy support
  here.
- Response and error bodies are read through ``read_capped``
  (fail closed over the cap) or ``read_capped_truncate``
  (error-detail reads, where only a prefix is ever shown), so
  a hostile or broken endpoint cannot grow memory without
  bound before a cap elsewhere applies.

Honest limits: this pins the Python legs that open through
this owner (provider/BYOK/Snap/OAuth/download/loopback-CDP).
The connector runtime, MCP HTTP client and web research legs
already pin the same way in their own owners. Browser
page-egress (browser_policy M4 stage A) is still
resolve-and-block, NOT pinning: Chromium re-resolves at
connect, and real browser pinning needs a local CONNECT
proxy that is not shipped. Scheme policy (https-only for a
given provider) stays with the calling owner; this module
pins and validates whatever http/https destination it is
given, it does not bless plaintext credential legs.
"""
import http.client
import ipaddress
import re
import socket
import ssl
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

# Error-detail reads only ever surface a few hundred chars;
# 64 KiB is generous headroom and bounds a hostile error body.
ERROR_BODY_CAP = 64 * 1024

MAX_REDIRECTS = 10
# getaddrinfo has no stdlib timeout; resolution waits on a
# daemon thread only until this bound (or the caller's socket
# timeout, whichever is smaller), so a hung resolver cannot
# hold a credential leg past a sane deadline. A global slot
# cap keeps stuck resolutions from accumulating threads;
# excess resolutions fail closed.
_DNS_WAIT_CAP_S = 30.0
_DNS_SLOTS = threading.BoundedSemaphore(16)
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")
_SENSITIVE_HEADERS = ("authorization", "cookie",
                      "proxy-authorization")
_HOST_LABEL_RE = re.compile(r"^[a-z0-9]([a-z0-9-]*[a-z0-9])?$")
_HEADER_NAME_RE = re.compile(
    r"^[!#$%&'*+\-.^_`|~0-9A-Za-z]+$")
_REDIRECT_CODES = (301, 302, 303, 307, 308)


class ResponseTooLarge(ValueError):
    """A capped read exceeded its byte cap (fail closed)."""


class PinnedEgressRefused(urllib.error.URLError):
    """Destination refused by the pinning policy (fail closed).

    A URLError subclass so every existing caller's transport
    failure handling applies unchanged.
    """


def _refuse(message):
    raise PinnedEgressRefused(message)


# ------------------------------------------------------------------
# Host / address validation (one poison rule for every hop)
# ------------------------------------------------------------------

def _normalise_host(host):
    """Lowercased, trailing-dot-stripped, IDNA hostname, or
    None when malformed. Literal IPs return their canonical
    spelling."""
    if not isinstance(host, str) or not host \
            or len(host) > 253:
        return None
    host = host.strip().lower().rstrip(".")
    if not host or "%" in host:
        # No zone ids: a scoped address names a local
        # interface, not a pinned public destination.
        return None
    try:
        # Literal first: an IPv6 literal legitimately carries
        # colons (URL parsing already stripped the brackets);
        # a zone id (%eth0) does not parse and is refused by
        # the character check below.
        return str(ipaddress.ip_address(host))
    except ValueError:
        pass
    if any(ch in host for ch in
           " \t\r\n\x00/@:%_[]*?#\\"):
        return None
    try:
        return host.encode("idna").decode("ascii")
    except (UnicodeError, ValueError):
        return None


def _is_loopback_host(host):
    """The existing explicit loopback shape: localhost,
    *.localhost, or a literal loopback IP."""
    if host == "localhost" or host.endswith(".localhost"):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _numeric_spelling(host):
    """True for address spellings a resolver may still read
    as an address (2130706433, 0x7f000001, 0177.0.0.1, 127.1)
    that are not a canonical IP literal."""
    labels = host.split(".")
    return all(re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", label)
               for label in labels)


def _embedded_ipv4(ip):
    """IPv4 addresses embedded in an IPv6 answer (mapped,
    Teredo, 6to4); each must pass the same policy."""
    if not isinstance(ip, ipaddress.IPv6Address):
        return ()
    out = []
    if ip.ipv4_mapped is not None:
        out.append(ip.ipv4_mapped)
    if ip.teredo is not None:
        out.extend(ip.teredo)
    if ip.sixtofour is not None:
        out.append(ip.sixtofour)
    return tuple(out)


def _is_public(ip):
    """Genuinely global: is_global alone misses CGNAT
    (100.64.0.0/10, incl. cloud metadata), deprecated
    site-local fec0::/10 reads is_global=True, and NAT64
    64:ff9b::/96 is reserved; keep the classic flags as a
    superset and judge embedded IPv4 forms too (parity with
    connector_runtime._resolve_validated)."""
    for candidate in (ip,) + _embedded_ipv4(ip):
        if not candidate.is_global \
                or getattr(candidate, "is_site_local", False) \
                or candidate.is_private \
                or candidate.is_loopback \
                or candidate.is_link_local \
                or candidate.is_reserved \
                or candidate.is_multicast \
                or candidate.is_unspecified:
            return False
    return True


def _resolve_bounded(host, port, timeout):
    """socket.getaddrinfo(host, port, TCP) bounded by timeout.

    Raises TimeoutError past the bound, OSError when the
    resolver fails or every resolution slot is stuck."""
    if timeout is None or timeout <= 0:
        raise TimeoutError("dns resolution deadline exceeded")
    if not _DNS_SLOTS.acquire(blocking=False):
        raise OSError("too many stuck dns resolutions; refused")
    outcome = {}

    def run():
        try:
            outcome["infos"] = socket.getaddrinfo(
                host, port, proto=socket.IPPROTO_TCP)
        except BaseException as exc:  # re-raised on caller thread
            outcome["error"] = exc
        finally:
            _DNS_SLOTS.release()

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError("dns resolution deadline exceeded")
    if "error" in outcome:
        raise outcome["error"]
    return outcome.get("infos") or []


def _normalise_answers(infos, port):
    """Resolver output -> deduplicated [(family, sockaddr)].

    Accepts getaddrinfo tuples, (family, sockaddr) pairs, or
    bare IP strings (the stub-resolver shape tests use). The
    port always comes from the URL, never the answer."""
    out, seen = [], set()
    for info in infos or ():
        if isinstance(info, str):
            ip_text, family, flow, scope = info, None, 0, 0
        elif isinstance(info, (tuple, list)) and len(info) == 5:
            family, _type, _proto, _name, sockaddr = info
            ip_text = sockaddr[0]
            flow = sockaddr[2] if len(sockaddr) > 2 else 0
            scope = sockaddr[3] if len(sockaddr) > 3 else 0
        elif isinstance(info, (tuple, list)) and len(info) == 2:
            family, sockaddr = info
            ip_text = sockaddr[0]
            flow = sockaddr[2] if len(sockaddr) > 2 else 0
            scope = sockaddr[3] if len(sockaddr) > 3 else 0
        else:
            _refuse(f"resolver returned a malformed answer: "
                    f"{info!r}")
        try:
            ip = ipaddress.ip_address(str(ip_text))
        except ValueError:
            _refuse(f"resolver returned a non-IP answer: "
                    f"{ip_text!r}")
        if isinstance(ip, ipaddress.IPv6Address):
            family = socket.AF_INET6
            sockaddr = (str(ip), port, flow, scope)
        else:
            family = socket.AF_INET
            sockaddr = (str(ip), port)
        if sockaddr not in seen:
            seen.add(sockaddr)
            out.append((family, sockaddr))
    return out


def pinned_addresses(host, port, scheme="https", resolver=None,
                     allow_fake_ip=False,
                     allow_private_hosts=(), timeout=None):
    """Resolve ``host`` once and return validated addresses.

    Returns ``[(family, sockaddr), ...]`` the caller must
    connect to directly (that is the pin). Raises
    PinnedEgressRefused when the host spelling or any answer
    fails the destination policy in the module docstring.
    ``resolver(host, port, timeout)`` is injectable for
    deterministic tests; the default is a deadline-bounded
    getaddrinfo."""
    normalised = _normalise_host(host)
    if normalised is None:
        _refuse(f"malformed egress host: {host!r}")
    host = normalised
    private_allow = set()
    for entry in allow_private_hosts or ():
        bare = _normalise_host(entry)
        if bare is not None:
            private_allow.add(bare)
    explicitly_allowed = host in private_allow
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is None:
        if _numeric_spelling(host):
            _refuse(f"numeric address spelling refused: "
                    f"{host!r}")
        labels = host.split(".")
        if any(len(label) > 63
               or not _HOST_LABEL_RE.match(label)
               for label in labels):
            _refuse(f"malformed egress host: {host!r}")
        if not explicitly_allowed and (
                len(labels) == 1
                and not _is_loopback_host(host)):
            _refuse(f"single-label egress host refused: "
                    f"{host!r}")
        if not explicitly_allowed and host.endswith(".local") \
                and not _is_loopback_host(host):
            _refuse(f"mDNS (.local) egress host refused: "
                    f"{host!r}")
    if literal is not None:
        answers = _normalise_answers([str(literal)], port)
    else:
        wait = _DNS_WAIT_CAP_S
        if timeout is not None:
            wait = min(wait, float(timeout))
        try:
            if resolver is not None:
                infos = resolver(host, port, wait)
            else:
                infos = _resolve_bounded(host, port, wait)
        except PinnedEgressRefused:
            raise
        except Exception as exc:
            _refuse(f"egress host {host!r} does not resolve: "
                    f"{type(exc).__name__}")
        answers = _normalise_answers(infos, port)
    if not answers:
        _refuse(f"egress host {host!r} does not resolve")
    loopback_host = _is_loopback_host(host)
    for _family, sockaddr in answers:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip.is_unspecified or ip.is_multicast:
            _refuse(f"egress host {host!r} resolves to "
                    f"unusable address {ip}; refused")
        if explicitly_allowed:
            continue
        if loopback_host:
            # Loopback shape: every answer must stay loopback
            # (a poisoned localhost answer must not escape to
            # a public or private address either).
            candidates = (ip,) + _embedded_ipv4(ip)
            if not all(c.is_loopback for c in candidates):
                _refuse(f"loopback host {host!r} resolves to "
                        f"non-loopback address {ip}; refused "
                        f"(rebinding shape)")
            continue
        if _is_public(ip):
            continue
        if isinstance(ip, ipaddress.IPv4Address) \
                and ip in _FAKE_IP_NET:
            if literal is not None:
                _refuse(f"literal fake-IP host {host!r} "
                        f"refused; fake-IP consent covers "
                        f"hostnames only")
            if scheme != "https":
                _refuse(f"egress host {host!r} resolves to "
                        f"fake-IP address {ip}; refused for "
                        f"plaintext http (TLS identity is what "
                        f"pins a fake-IP leg)")
            if not allow_fake_ip:
                _refuse(f"egress host {host!r} resolves to "
                        f"fake-IP address {ip} (198.18.0.0/15 "
                        f"TUN range); refused without explicit "
                        f"allow_fake_ip consent")
            continue
        _refuse(f"egress host {host!r} resolves to non-public "
                f"address {ip}; refused (rebinding shape)")
    return answers


# ------------------------------------------------------------------
# Pinned opener (urllib shape, pinned wire)
# ------------------------------------------------------------------

class _PinnedResponse:
    """http.client response wearing the urllib response shape
    callers use: status/code/msg, headers, read/read1/
    readline, geturl/info/getheader, context manager."""

    def __init__(self, conn, resp, url):
        self._conn = conn
        self._resp = resp
        self.url = url
        self.status = resp.status
        self.code = resp.status
        self.msg = resp.reason
        self.reason = resp.reason
        self.headers = resp.headers
        self.fp = resp.fp

    def read(self, amt=None):
        return self._resp.read(amt)

    def read1(self, amt=-1):
        return self._resp.read1(amt)

    def readline(self, limit=-1):
        return self._resp.readline(limit)

    def readlines(self, hint=-1):
        return self._resp.readlines(hint)

    def __iter__(self):
        return iter(self._resp)

    def getheader(self, name, default=None):
        return self._resp.getheader(name, default)

    def info(self):
        return self.headers

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status

    def close(self):
        try:
            self._resp.close()
        finally:
            self._conn.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def _request_parts(request, data):
    """(url, method, body_bytes_or_None, [(name, value)]) from
    a URL string or urllib.request.Request."""
    if isinstance(request, str):
        url, method, body, headers = request, "GET", None, []
    else:
        url = request.full_url
        method = request.get_method()
        body = request.data
        headers = list(request.headers.items())
        headers += list(request.unredirected_hdrs.items())
    if data is not None:
        body = data
        if method == "GET":
            method = "POST"
    if isinstance(body, str):
        body = body.encode("utf-8")
    elif isinstance(body, (bytearray, memoryview)):
        body = bytes(body)
    elif body is not None and not isinstance(body, bytes):
        read = getattr(body, "read", None)
        if callable(read):
            body = read()
            if isinstance(body, str):
                body = body.encode("utf-8")
        else:
            try:
                body = b"".join(
                    chunk if isinstance(chunk, bytes)
                    else bytes(chunk) for chunk in body)
            except (TypeError, ValueError):
                _refuse("request body shape is not supported")
    clean = []
    for name, value in headers:
        if isinstance(value, bytes):
            value = value.decode("latin-1")
        if not isinstance(name, str) \
                or not _HEADER_NAME_RE.match(name) \
                or not isinstance(value, str) \
                or any((ord(c) < 32 and c != "\t")
                       or ord(c) == 127 for c in value):
            _refuse(f"request header {name!r} is not a valid "
                    f"header shape; refused")
        clean.append((name, value))
    return url, method.upper(), body, clean


class _PinnedOpener:
    """OpenerDirector-shaped pinned transport. One instance
    per factory call, as before; no connection pooling, so a
    pin can never be reused across requests or hops."""

    def __init__(self, follow_redirects, resolver=None,
                 ssl_context=None, allow_fake_ip=False,
                 allow_private_hosts=()):
        self._follow = bool(follow_redirects)
        self._resolver = resolver
        self._ssl_context = ssl_context
        self._allow_fake_ip = bool(allow_fake_ip)
        self._allow_private_hosts = tuple(
            allow_private_hosts or ())
        self.addheaders = []

    def open(self, request, data=None, timeout=None):
        url, method, body, headers = _request_parts(
            request, data)
        seen = {name.lower() for name, _v in headers}
        for name, value in self.addheaders:
            if name.lower() not in seen:
                headers.append((name, value))
        current, hops = url, 0
        while True:
            resp, location = self._open_once(
                current, method, body, headers, timeout)
            if location is None:
                return resp
            # Redirect hop (download legs only; credential legs
            # raise HTTPError inside _open_once instead).
            hops += 1
            if hops > MAX_REDIRECTS:
                resp.close()
                _refuse("too many redirects")
            target = urllib.parse.urljoin(current, location)
            resp.close()
            if method == "HEAD" and resp.status == 303:
                pass  # HEAD stays HEAD (urllib parity)
            elif resp.status in (301, 302, 303) \
                    and method not in ("GET", "HEAD"):
                method, body = "GET", None
                headers = [(n, v) for n, v in headers
                           if n.lower() not in (
                               "content-length",
                               "content-type")]
            if _origin(target) != _origin(current):
                headers = [(n, v) for n, v in headers
                           if n.lower()
                           not in _SENSITIVE_HEADERS]
            current = target

    def _open_once(self, url, method, body, headers, timeout):
        """One pinned hop. Returns (response, location) where
        location is set only for a followable redirect."""
        parsed = urllib.parse.urlparse(url)
        scheme = parsed.scheme.lower()
        if scheme not in ("http", "https"):
            _refuse(f"egress scheme {scheme!r} refused; "
                    f"http/https only")
        if parsed.username or parsed.password:
            _refuse("credentials in URL are refused")
        host = _normalise_host(parsed.hostname or "")
        if host is None:
            _refuse(f"malformed egress host in URL: {url!r}")
        try:
            port = parsed.port
        except ValueError:
            _refuse("egress URL port is not valid")
        if port is None:
            port = 443 if scheme == "https" else 80
        if not 1 <= port <= 65535:
            _refuse("egress URL port is not valid")
        addresses = pinned_addresses(
            host, port, scheme=scheme,
            resolver=self._resolver,
            allow_fake_ip=self._allow_fake_ip,
            allow_private_hosts=self._allow_private_hosts,
            timeout=timeout)
        sock = self._connect_pinned(
            addresses, host, scheme, timeout)
        path = parsed.path or "/"
        if parsed.query:
            path += "?" + parsed.query
        wire = [(n, v) for n, v in headers
                if n.lower() not in ("host", "content-length")]
        names = {n.lower() for n, _v in wire}
        host_header = f"[{host}]" if ":" in host else host
        default_port = 443 if scheme == "https" else 80
        if port != default_port:
            host_header = f"{host_header}:{port}"
        wire.insert(0, ("Host", host_header))
        if "user-agent" not in names:
            wire.append((
                "User-Agent",
                f"Python-urllib/{sys.version_info.major}."
                f"{sys.version_info.minor}"))
        if "connection" not in names:
            wire.append(("Connection", "close"))
        conn = http.client.HTTPConnection(
            host, port, timeout=timeout)
        conn.sock = sock
        try:
            conn.request(method, path, body=body,
                         headers=dict(wire))
            raw_resp = conn.getresponse()
        except Exception as exc:
            conn.close()
            raise urllib.error.URLError(exc) from None
        resp = _PinnedResponse(conn, raw_resp, url)
        if self._follow and resp.status in _REDIRECT_CODES:
            location = resp.getheader("Location")
            if location:
                target = urllib.parse.urlparse(
                    urllib.parse.urljoin(url, location))
                if target.scheme.lower() not in (
                        "http", "https"):
                    resp.close()
                    _refuse("redirect to a non-http(s) URL "
                            "refused")
                if scheme == "https" \
                        and target.scheme.lower() == "http":
                    resp.close()
                    _refuse("https-to-http redirect downgrade "
                            "refused")
                return resp, location
        if resp.status >= 400 or 300 <= resp.status < 400:
            # urllib shape: error statuses (and redirects a
            # credential leg refuses to follow) surface as
            # HTTPError carrying the readable body.
            raise urllib.error.HTTPError(
                url, resp.status, resp.msg, resp.headers, resp)
        return resp, None

    def _connect_pinned(self, addresses, host, scheme,
                        timeout):
        """Socket connected to a validated address. Fallback
        across validated addresses covers connect/TLS failure
        only; once connected the request is sent exactly once.
        SNI + certificate verification name the original host,
        never the pinned IP (except an IP-literal host, where
        the IP is the name the certificate must carry)."""
        last_error = None
        for family, sockaddr in addresses:
            raw = socket.socket(family, socket.SOCK_STREAM)
            try:
                raw.settimeout(timeout)
                raw.connect(sockaddr)
                if scheme == "https":
                    context = self._ssl_context
                    if context is None:
                        context = ssl.create_default_context()
                        context.set_alpn_protocols(
                            ["http/1.1"])
                    sock = context.wrap_socket(
                        raw, server_hostname=host)
                    sock.settimeout(timeout)
                    return sock
                return raw
            except Exception as exc:
                last_error = exc
                try:
                    raw.close()
                except OSError:
                    pass
        raise urllib.error.URLError(last_error)


def _origin(url):
    parsed = urllib.parse.urlparse(url)
    scheme = parsed.scheme.lower()
    host = _normalise_host(parsed.hostname or "") or ""
    try:
        port = parsed.port
    except ValueError:
        port = None
    if port is None:
        port = 443 if scheme == "https" else 80
    return (scheme, host, port)


def credential_opener(resolver=None, ssl_context=None,
                      allow_fake_ip=False,
                      allow_private_hosts=()):
    """Pinned opener that refuses redirects and ignores proxy
    env. ``resolver``/``ssl_context`` are test seams;
    ``allow_fake_ip``/``allow_private_hosts`` are explicit
    consent shapes, off/empty by default."""
    return _PinnedOpener(
        follow_redirects=False, resolver=resolver,
        ssl_context=ssl_context, allow_fake_ip=allow_fake_ip,
        allow_private_hosts=allow_private_hosts)


def open_credential(request, timeout=None, **kwargs):
    """``urlopen`` replacement for credential/loopback legs."""
    opener = credential_opener(**kwargs)
    return opener.open(request, timeout=timeout)


def download_opener(resolver=None, ssl_context=None,
                    allow_fake_ip=False,
                    allow_private_hosts=()):
    """Pinned opener for credential-free downloads.

    Redirects stay enabled (CDN hops are the normal shape for
    a pinned-artifact download), but every hop is re-resolved,
    re-validated and re-pinned, https-to-http downgrades are
    refused, sensitive headers are stripped cross-origin, and
    proxy environment is ignored: integrity comes from the
    caller's exact-size + SHA-256 pin, never from the route
    the bytes took."""
    return _PinnedOpener(
        follow_redirects=True, resolver=resolver,
        ssl_context=ssl_context, allow_fake_ip=allow_fake_ip,
        allow_private_hosts=allow_private_hosts)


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

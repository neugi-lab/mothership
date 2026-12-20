"""OAuth 2.1 authorization-code + PKCE client for MCP (v0.5.9).

Until v0.5.8 ``HttpTransport(oauth=True)`` raised: an honest
stub. This module implements the flow the MCP authorization
spec requires, narrowly and fail-closed:

- Authorization-server metadata discovery
  (``/.well-known/oauth-authorization-server``) with issuer
  match against the configured issuer;
- authorization-code flow with PKCE S256 (``plain`` refused),
  ``state`` verified constant-time, ``iss`` response parameter
  checked when present (RFC 9207);
- token exchange and refresh-token rotation; tokens stored in a
  mode-0600 JSON file, never logged or returned in errors;
- https required everywhere except loopback (the test shape);
  redirects are never followed by the token/discovery client;
- resource indicator (RFC 8707) required and always sent, so
  the token is audience-bound to the MCP server (v0.6.3: a
  resource-less client minted unbound tokens and its bearer
  provider handed them to any destination);
- ``access_token()`` refreshes inside a 60 s expiry margin and
  refuses when no refresh token exists — the host re-runs the
  browser flow, nothing silently re-authorizes.

The browser step itself is the host's: ``authorization_url()``
returns the URL to open, ``complete(code, state, iss)`` finishes
after the redirect. Honest label: proven against a loopback
authorization server in tests; no real provider has been
authorized by this release.
"""
import base64
from mothership_portable_lock import (
    O_NOFOLLOW, fchmod_if_available, flock_exclusive)
import hashlib
import ipaddress
import json
import math
import os
import pathlib
import secrets
import socket
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from mothership_http_transport import credential_opener


class OAuthError(ValueError):
    pass


def _bearer_shape_ok(token):
    """RFC 6750 b64token shape. A token carrying whitespace or
    CRLF is a header-injection shape, not a credential; it was
    stored verbatim and crashed/reflected at header time
    (v0.6.7 lane A)."""
    import re
    return isinstance(token, str) and bool(token) \
        and re.fullmatch(r"[A-Za-z0-9\-._~+/]+=*", token) \
        is not None


def _is_loopback(host):
    host = (host or "").lower()
    return host in ("localhost", "127.0.0.1", "::1") \
        or host.endswith(".localhost")


def _ip_is_public(ip):
    return ip.is_global \
        and not getattr(ip, "is_site_local", False) \
        and not ip.is_private and not ip.is_loopback \
        and not ip.is_link_local and not ip.is_reserved \
        and not ip.is_multicast and not ip.is_unspecified


def _check_url(url, what, allow_query=True):
    parsed = urllib.parse.urlparse(url or "")
    if parsed.scheme not in ("https", "http") \
            or not parsed.hostname:
        raise OAuthError(f"{what} url must be http(s) with a host")
    if parsed.username or parsed.password or parsed.fragment:
        raise OAuthError(
            f"{what} url must not carry credentials or a fragment")
    try:
        _ = parsed.port
    except ValueError:
        # Bad/out-of-range port was accepted here and crashed
        # later in resolution/opener (v0.6.7 lane A).
        raise OAuthError(f"{what} url port is not valid") from None
    if not allow_query and parsed.query:
        raise OAuthError(f"{what} url must not carry a query")
    if parsed.scheme == "http" and not _is_loopback(parsed.hostname):
        raise OAuthError(
            f"{what} url must be https (http only on loopback)")
    # Audit v0.6.0 P1-3: metadata-supplied endpoints were only
    # scheme-checked, so a hostile/compromised authorization
    # server could point token exchange/refresh at internal
    # addresses (169.254.169.254, 10.0.0.5, CGNAT, metadata
    # hostnames) and receive code_verifier/refresh_token there.
    # A public AS never lives on a non-public address; loopback
    # stays allowed as the explicit test shape.
    host = parsed.hostname.lower().rstrip(".")
    # Encoded-IP forms (audit B5): browsers/resolvers read
    # 0177.0.0.1 / 127.1 / 0x7f.1 / 192.168.1 as loopback or
    # private addresses. The authorization endpoint is opened
    # by the browser and never resolved here, so refuse
    # non-canonical numeric hosts outright (settings
    # _check_host parity), loopback spelling included.
    labels = host.split(".")
    def _numericish(label):
        return label.isdigit() or (
            label.startswith("0x")
            and all(c in "0123456789abcdef" for c in label[2:])
            and len(label) > 2)
    if labels and _numericish(labels[-1]):
        canonical = len(labels) == 4 and all(
            label.isdigit()
            and (label == "0" or not label.startswith("0"))
            and int(label) <= 255 for label in labels)
        if not canonical:
            raise OAuthError(
                f"{what} url host is a non-canonical numeric "
                "address encoding; refused")
    if not _is_loopback(host):
        try:
            ip = ipaddress.ip_address(host)
        except ValueError:
            ip = None
        if ip is not None:
            mapped = getattr(ip, "ipv4_mapped", None)
            if not _ip_is_public(mapped or ip):
                raise OAuthError(
                    f"{what} url host is a non-public address; "
                    "refused")
        elif "." not in host or host.endswith(
                (".internal", ".local", ".home.arpa",
                 ".localhost", ".lan", ".corp", ".home",
                 ".intranet", ".onion", ".alt", ".test",
                 ".invalid")):
            raise OAuthError(
                f"{what} url host looks internal; refused")
    return parsed


def _validate_resolved(parsed, what="authorization server",
                       timeout=None):
    """Every DNS answer for a non-loopback host must be public.

    Same anti-rebinding shape as the connector runtime: a name
    answering both public and private is refused whole. This
    is the early refusal; the connection itself is pinned by
    mothership_http_transport (resolve once, validate every
    answer, connect to a validated address with SNI/Host/cert
    naming this host), so no re-resolution can move it.
    """
    host = (parsed.hostname or "").lower()
    # Bare localhost / literal loopback need no resolution;
    # a *.localhost name is only loopback if the resolver
    # says so (v0.6.9 lane A): getaddrinfo does not
    # special-case the suffix everywhere, and a public
    # answer would receive the refresh token over http.
    localhost_name = host.endswith(".localhost")
    if _is_loopback(host) and not localhost_name:
        return
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        ip = None
    if ip is not None:
        return  # literal already vetted by _check_url
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    # Bounded DNS seam (v0.6.4): getaddrinfo has no stdlib
    # timeout; the validation leg now waits only until the
    # caller's deadline. (The pinned transport resolves again
    # for its own connect and validates that answer too; the
    # connect uses only its validated addresses.)
    from mothership_gateway.settings import _resolve_bounded
    try:
        infos = _resolve_bounded(
            host, port, 15 if timeout is None else timeout)
    except TimeoutError:
        raise OAuthError(
            f"{what} host resolution exceeded its deadline"
        ) from None
    except OSError:
        raise OAuthError(
            f"{what} host does not resolve") from None
    if not infos:
        raise OAuthError(f"{what} host does not resolve")
    for _family, _type, _proto, _name, sockaddr in infos:
        answer = ipaddress.ip_address(sockaddr[0])
        mapped = getattr(answer, "ipv4_mapped", None)
        answer = mapped or answer
        if localhost_name:
            if not answer.is_loopback:
                raise OAuthError(
                    f"{what} host is a .localhost name that "
                    "does not resolve to loopback; refused")
        elif not _ip_is_public(answer):
            raise OAuthError(
                f"{what} host resolves to a non-public "
                "address; refused (rebinding shape)")


def _http_json(method, url, form=None, timeout=15):
    # Total deadline (v0.6.3): timeout used to bound each socket
    # operation only, so a slow-drip metadata/token body (one
    # byte per interval under the per-recv timeout) held the
    # call indefinitely. One deadline now bounds connect +
    # headers + body, re-checked between read1 chunks, and the
    # DNS validation leg waits only until the deadline via the
    # bounded seam (v0.6.4; the pinned transport's own
    # resolution is likewise deadline-bounded).
    if not (isinstance(timeout, (int, float))
            and not isinstance(timeout, bool)
            and math.isfinite(timeout) and timeout > 0):
        raise OAuthError("timeout must be positive finite")
    deadline = time.monotonic() + float(timeout)

    def remaining():
        left = deadline - time.monotonic()
        if left <= 0:
            raise OAuthError(
                "authorization server call exceeded its total "
                "deadline")
        return left

    _validate_resolved(_check_url(url, "authorization server"),
                       timeout=remaining())
    remaining()
    data = urllib.parse.urlencode(form).encode() if form else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = \
            "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=data, method=method,
                                 headers=headers)

    # No redirects, no proxies (audit A2): the default
    # ProxyHandler reads http_proxy/HTTP_PROXY and would
    # reroute the refresh token form post to a proxy in
    # plaintext on http. One owner: mothership_http_transport.
    opener = credential_opener()
    try:
        with opener.open(req, timeout=remaining()) as resp:
            chunks, total = [], 0
            while total <= 1_000_000:
                remaining()
                # read1: at most one raw recv, so the deadline
                # is re-checked between drips.
                chunk = resp.read1(65536) \
                    if hasattr(resp, "read1") \
                    else resp.read(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
            raw = b"".join(chunks)
    except urllib.error.HTTPError as exc:
        raise OAuthError(
            f"authorization server answered HTTP {exc.code}"
        ) from None
    except OAuthError:
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise OAuthError(
            f"authorization server unreachable: "
            f"{type(exc).__name__}") from None
    if len(raw) > 1_000_000:
        raise OAuthError("authorization server response over cap")
    try:
        payload = json.loads(raw.decode("utf-8"))
    except (ValueError, UnicodeDecodeError, RecursionError):
        raise OAuthError(
            "authorization server did not answer JSON") from None
    if not isinstance(payload, dict):
        raise OAuthError("authorization server answer not an object")
    return payload


class TokenStore:
    """Mode-0600 token file; values never leave except as bearer."""

    def __init__(self, path):
        self.path = pathlib.Path(path).expanduser()

    def load(self):
        if not self.path.exists() and not self.path.is_symlink():
            return None
        # Regular file only (v0.6.9 lane A): FIFO blocked.
        info = self.path.lstat()
        if not stat.S_ISREG(info.st_mode):
            raise OAuthError(
                "token store is not a regular file; refusing")
        if info.st_size > 262144:
            raise OAuthError("token store is too large; refusing")
        mode = stat.S_IMODE(info.st_mode)
        # nt: st_mode is synthesized (0666); ACL is the boundary.
        if os.name != "nt" and mode & 0o077:
            raise OAuthError(
                f"token store mode {mode:03o} is broader than "
                "600; refusing")
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (ValueError, OSError):
            raise OAuthError("token store is corrupt") from None
        return data if isinstance(data, dict) else None

    def save(self, tokens):
        # Audit v0.6.0 P1-4: the predictable "<name>.tmp" was
        # opened O_TRUNC without O_EXCL, so a planted symlink
        # there overwrote its target with the token JSON (and
        # left the store itself a symlink). mkstemp creates a
        # random name O_EXCL in the same directory; replace is
        # atomic and never follows a planted link.
        parent = self.path.parent
        created = not parent.exists()
        parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if created:
            try:
                os.chmod(parent, 0o700)
            except OSError:
                pass
        fd, tmp = tempfile.mkstemp(
            dir=str(parent), prefix=self.path.name + ".",
            suffix=".tmp")
        try:
            try:
                fchmod_if_available(fd, 0o600)
                os.write(fd, json.dumps(tokens).encode())
                os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise
        os.chmod(self.path, 0o600)

    def clear(self):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass


class McpOAuthClient:
    """Authorization-code + PKCE against one issuer."""

    def __init__(self, issuer, client_id, redirect_uri,
                 token_store, resource=None, scope=None,
                 timeout=15):
        _check_url(issuer, "issuer", allow_query=False)
        _check_url(redirect_uri, "redirect")
        if not isinstance(client_id, str) or not client_id:
            raise OAuthError("client_id is required")
        # Resource-required (v0.6.3, RFC 8707 / MCP spec): the
        # token must be audience-bound to one MCP server. A
        # missing/relative/credentialed/fragment resource is
        # refused at construction, not discovered at use time.
        if not isinstance(resource, str) or not resource:
            raise OAuthError(
                "resource is required: the token must be "
                "audience-bound to the MCP server (RFC 8707)")
        _check_url(resource, "resource", allow_query=False)
        if not (isinstance(timeout, (int, float))
                and not isinstance(timeout, bool)
                and math.isfinite(timeout)
                and 0 < timeout <= 120):
            raise OAuthError("timeout must be in (0, 120] seconds")
        self.issuer = issuer.rstrip("/")
        self.client_id = client_id
        self.redirect_uri = redirect_uri
        self.store = token_store
        self.resource = resource
        self.scope = scope
        self.timeout = float(timeout)
        self._metadata = None
        self._pending = None
        # P2-11: refresh was unlocked — 4 concurrent callers
        # POSTed 4 refreshes with the same old refresh_token,
        # which reuse-detection ASes may treat as theft and
        # revoke the family. Thread lock + store file lock.
        self._lock = threading.Lock()

    def _remaining(self, deadline):
        left = deadline - time.monotonic()
        if left <= 0:
            raise OAuthError(
                "authorization flow exceeded its total deadline")
        return left

    def metadata(self, deadline=None):
        if self._metadata is None:
            url = self.issuer + \
                "/.well-known/oauth-authorization-server"
            timeout = self._remaining(deadline) \
                if deadline is not None else self.timeout
            meta = _http_json("GET", url, timeout=timeout)
            if str(meta.get("issuer") or "").rstrip("/") \
                    != self.issuer:
                raise OAuthError(
                    "authorization server metadata issuer does "
                    "not match the configured issuer")
            # Endpoint origin binding (v0.7.1 lane A): a
            # hostile/compromised AS metadata document could
            # point authorization/token endpoints at a
            # loopback http service on the user's machine
            # (browser opened there with state/challenge;
            # code+verifier POSTed there) or at another
            # origin entirely. Endpoints must share the
            # issuer origin exactly; https is therefore
            # required whenever the issuer is https, and
            # loopback endpoints are possible only when the
            # issuer itself is loopback (the test shape).
            def _origin(parsed):
                port = parsed.port or (
                    443 if parsed.scheme == "https" else 80)
                return (parsed.scheme,
                        (parsed.hostname or "").lower()
                        .rstrip("."), port)
            issuer_origin = _origin(
                _check_url(self.issuer, "issuer",
                           allow_query=False))
            for key in ("authorization_endpoint", "token_endpoint"):
                endpoint = _check_url(meta.get(key), key)
                if _origin(endpoint) != issuer_origin:
                    raise OAuthError(
                        f"{key} origin does not match the "
                        "issuer origin; refusing metadata "
                        "endpoint downgrade/redirect")
            methods = meta.get("code_challenge_methods_supported")
            if methods is not None and (
                    not isinstance(methods, list)
                    or "S256" not in methods):
                raise OAuthError(
                    "authorization server does not offer PKCE "
                    "S256; refusing plain")
            self._metadata = meta
        return self._metadata

    # -- pending flow persistence (P2-14) ------------------------
    def _pending_store(self):
        return TokenStore(
            self.store.path.with_suffix(
                self.store.path.suffix + ".pending.json"))

    def _save_pending(self):
        # The CLI prints the URL and exits; pending PKCE/state
        # in memory only made the flow unfinishable. Persist
        # mode-0600 beside the token store, bound to this
        # issuer/client/resource/redirect, 600 s expiry.
        record = dict(self._pending, issuer=self.issuer,
                      client_id=self.client_id,
                      resource=self.resource,
                      redirect_uri=self.redirect_uri)
        try:
            self._pending_store().save(record)
        except OSError as exc:
            raise OAuthError(
                "could not persist the pending authorization; "
                f"{type(exc).__name__}") from None

    def _load_pending(self):
        store = self._pending_store()
        try:
            record = store.load()
        except OAuthError:
            record = None
        store.clear()  # single attempt, win or lose
        if not isinstance(record, dict):
            return None
        if record.get("issuer") != self.issuer \
                or record.get("client_id") != self.client_id \
                or record.get("resource") != self.resource \
                or record.get("redirect_uri") \
                != self.redirect_uri \
                or not isinstance(record.get("verifier"), str) \
                or not record.get("verifier") \
                or not isinstance(record.get("state"), str) \
                or not record.get("state") \
                or isinstance(record.get("created"), bool) \
                or not isinstance(record.get("created"),
                                  (int, float)):
            return None
        return record

    def authorization_url(self):
        meta = self.metadata()
        verifier = secrets.token_urlsafe(64)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(
            verifier.encode()).digest()).rstrip(b"=").decode()
        state = secrets.token_urlsafe(32)
        self._pending = {"verifier": verifier, "state": state,
                         "created": time.time()}
        self._save_pending()
        params = {
            "response_type": "code",
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "state": state,
        }
        if self.scope:
            params["scope"] = self.scope
        params["resource"] = self.resource
        # P3-3: an endpoint already carrying a query
        # (.../authorize?prompt=login) got a second "?", which
        # swallowed response_type into the prompt value.
        endpoint = meta["authorization_endpoint"]
        if endpoint.endswith(("?", "&")):
            sep = ""
        elif "?" in endpoint:
            sep = "&"
        else:
            sep = "?"
        return endpoint + sep + urllib.parse.urlencode(params)

    def complete(self, code, state, iss=None):
        # One total deadline across metadata + token exchange.
        deadline = time.monotonic() + self.timeout
        pending, self._pending = self._pending, None
        if pending is not None:
            self._pending_store().clear()
        else:
            pending = self._load_pending()
        if pending is None:
            raise OAuthError(
                "no authorization in progress; start with "
                "authorization_url()")
        if time.time() - pending["created"] > 600:
            raise OAuthError("authorization flow expired; restart")
        # P3-3: compare in bytes (non-ASCII state crashed
        # compare_digest) and type-check iss (an int crashed
        # with AttributeError); both fail as OAuthError.
        if not isinstance(state, str) \
                or not secrets.compare_digest(
                    state.encode("utf-8", "surrogatepass"),
                    pending["state"].encode("ascii")):
            raise OAuthError("state mismatch; refusing the code")
        # P2-10: iss was optional even when metadata advertised
        # RFC 9207 support — the mix-up defence was absent
        # exactly where the AS promised it.
        if self.metadata(deadline).get(
                "authorization_response_iss_parameter_supported") \
                is True and iss is None:
            raise OAuthError(
                "iss is required by this authorization server "
                "but missing; refusing the code")
        if iss is not None and (
                not isinstance(iss, str)
                or iss.rstrip("/") != self.issuer):
            raise OAuthError(
                "iss mismatch; refusing the code (mix-up shape)")
        if not isinstance(code, str) or not code:
            raise OAuthError("authorization code is missing")
        form = {"grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "client_id": self.client_id,
                "code_verifier": pending["verifier"],
                "resource": self.resource}
        return self._store_tokens(
            _http_json("POST",
                       self.metadata(deadline)["token_endpoint"],
                       form=form,
                       timeout=self._remaining(deadline)))

    def _store_tokens(self, payload):
        access = payload.get("access_token")
        if not _bearer_shape_ok(access):
            raise OAuthError(
                "token response carried no usable access_token")
        if str(payload.get("token_type", "")).lower() != "bearer":
            raise OAuthError("token_type is not Bearer; refusing")
        # P3-3: expires_in=0 meant "already expired" but became
        # 3600 via `or`; inf made the token immortal. Missing
        # keeps the 3600 default; present must be finite, >= 0,
        # and sane.
        raw_expires = payload.get("expires_in")
        if raw_expires is None:
            expires_in = 3600.0
        elif isinstance(raw_expires, bool):
            raise OAuthError("expires_in is not a number")
        else:
            try:
                expires_in = float(raw_expires)
            except (TypeError, ValueError):
                raise OAuthError(
                    "expires_in is not a number") from None
            if not math.isfinite(expires_in) \
                    or expires_in < 0 \
                    or expires_in > 10 * 366 * 86400:
                raise OAuthError(
                    "expires_in is not a sane lifetime")
        refresh = payload.get("refresh_token")
        if refresh is not None and (not isinstance(refresh, str)
                                    or any(ord(c) <= 32
                                           or ord(c) == 127
                                           for c in refresh)):
            raise OAuthError("refresh_token is not usable")
        tokens = {"access_token": access,
                  "refresh_token": payload.get("refresh_token"),
                  "expires_at": time.time() + expires_in,
                  "issuer": self.issuer,
                  "client_id": self.client_id,
                  "resource": self.resource}
        self.store.save(tokens)
        return {"authorized": True,
                "expires_at": tokens["expires_at"],
                "has_refresh_token": bool(tokens["refresh_token"])}

    def _checked_tokens(self):
        tokens = self.store.load()
        # Type-checked (v0.6.3): a stored access_token of 12345
        # was handed out as the bearer verbatim.
        if not tokens \
                or not _bearer_shape_ok(tokens.get("access_token")) \
                or (tokens.get("refresh_token") is not None
                    and not isinstance(
                        tokens["refresh_token"], str)):
            raise OAuthError(
                "not authorized; run the authorization flow")
        if tokens.get("issuer") != self.issuer:
            raise OAuthError(
                "stored token belongs to a different issuer")
        # P2-10: the stored token was not bound to client or
        # resource — the same store handed audience-A tokens to
        # a client configured for resource B. (Legacy stores
        # without client_id are tolerated once; every token
        # stored by this version carries it.)
        if tokens.get("client_id") is not None and \
                tokens["client_id"] != self.client_id:
            raise OAuthError(
                "stored token belongs to a different client_id")
        if tokens.get("resource") != self.resource:
            raise OAuthError(
                "stored token belongs to a different resource")
        try:
            expires_at = float(tokens.get("expires_at") or 0)
        except (TypeError, ValueError):
            raise OAuthError("stored token expiry is corrupt") \
                from None
        if not math.isfinite(expires_at):
            raise OAuthError("stored token expiry is corrupt")
        return tokens, expires_at

    def access_token(self):
        tokens, expires_at = self._checked_tokens()
        if time.time() < expires_at - 60:
            return tokens["access_token"]
        # P2-11: single-flight refresh. Thread lock for this
        # process, flock on a store-adjacent lock file for CLI
        # processes sharing the store; double-checked expiry
        # inside, so waiters reuse the winner's fresh token
        # instead of re-POSTing the old refresh_token.
        with self._lock:
            lock_path = self.store.path.with_suffix(
                self.store.path.suffix + ".lock")
            lock_path.parent.mkdir(parents=True, exist_ok=True)
            # Never follow a planted symlink at the predictable
            # lock path into fchmod/flock on its target
            # (v0.6.7 lane A, gateway session-lock parity).
            _flags = os.O_RDWR | os.O_CREAT
            if hasattr(os, "O_NOFOLLOW"):
                _flags |= O_NOFOLLOW
            try:
                _fd = os.open(lock_path, _flags, 0o600)
            except OSError:
                if not lock_path.is_symlink():
                    raise
                lock_path.unlink()
                _fd = os.open(lock_path, _flags | os.O_EXCL,
                              0o600)
            with os.fdopen(_fd, "a+", encoding="utf-8", newline="\n") as lock_file:
                try:
                    fchmod_if_available(lock_file.fileno(), 0o600)
                except OSError:
                    pass
                flock_exclusive(lock_file)
                tokens, expires_at = self._checked_tokens()
                if time.time() < expires_at - 60:
                    return tokens["access_token"]
                refresh = tokens.get("refresh_token")
                if not refresh:
                    raise OAuthError(
                        "access token expired and no refresh "
                        "token; re-authorize")
                deadline = time.monotonic() + self.timeout
                form = {"grant_type": "refresh_token",
                        "refresh_token": refresh,
                        "client_id": self.client_id,
                        "resource": self.resource}
                payload = _http_json(
                    "POST",
                    self.metadata(deadline)["token_endpoint"],
                    form=form,
                    timeout=self._remaining(deadline))
                if not payload.get("refresh_token"):
                    payload["refresh_token"] = refresh
                self._store_tokens(payload)
                return self.store.load()["access_token"]

    def bearer_provider(self):
        """Callable for HttpTransport(bearer_provider=...).

        Audit v0.6.1 P2-15: the bearer was handed to whatever
        URL the transport pointed at. The provider accepts the
        destination URL (HttpTransport passes its own) and
        refuses when its origin differs from the resource
        origin. v0.6.3: called without a URL it refuses — an
        unchecked destination is exactly how an audience-bound
        token leaks to the wrong server; hosts must pass it.
        """
        def provide(url=None):
            if not url or not isinstance(url, str):
                raise OAuthError(
                    "bearer destination URL is required; the "
                    "token is bound to the configured resource "
                    "origin and is not handed out unchecked")
            want = urllib.parse.urlparse(self.resource)
            got = urllib.parse.urlparse(url)

            def origin(parsed):
                try:
                    port = parsed.port or (
                        443 if parsed.scheme == "https" else 80)
                except ValueError:
                    raise OAuthError(
                        "bearer destination URL port is not "
                        "valid") from None
                return (parsed.scheme,
                        (parsed.hostname or "").lower(), port)
            if origin(want) != origin(got):
                raise OAuthError(
                    "bearer token is bound to the configured "
                    "resource origin; refusing to send it "
                    "to a different destination")
            return self.access_token()
        return provide

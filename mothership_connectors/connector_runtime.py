"""Real connector runtime transport (v0.5.9).

Until v0.5.8 a quarantine-tested custom connector could be
activated, but nothing in the tree could actually call it: the
only transport was the mock used by the quarantine test, and
catalog cards said "enabled" without saying so. This module is
the real call path, deliberately narrow:

- Only connectors the catalog currently grants (enabled, not
  revoked) and only their stored, quarantine-tested operations.
  Built-in placeholder hosts (``*.example``) are refused: a
  placeholder is never called as if it were a provider.
- Read-scope operations run under the granted scope. Write/send
  operations need a human-authority stamp bound to connector +
  operation + exact payload, consumed single-use.
- Egress host must be on the connector allowlist and pass the
  same host validation as the builder. DNS is resolved here and
  every answer must be a public address (loopback/private only
  under the recorded human ``allow_insecure_hosts`` override);
  the TCP connection is then made to a validated address
  directly — with TLS SNI/certificate hostname set to the
  approved host — so a rebinding second resolution cannot move
  the connection. Redirects are refused, never followed.
- The vault key, when the connector has one, is injected as a
  bearer header inside ``use_secret``'s gated callback; it never
  appears in the result, the audit log or an error message, and
  a response body echoing it is refused.
- Response size and time are capped; every call (allow and
  deny) is audited with host/operation/scope, never payloads
  or secrets.

Honest label: proven against loopback HTTP servers in tests
(under a recorded insecure-host override, as a local test
connector would be). Built-in connectors still sit behind
placeholder hosts and are not made live by this module; a real
provider call needs the operator's real connector definition
and key.
"""
import hashlib
import http.client
import ipaddress
import json
import socket
import time
import ssl
import urllib.parse

from mothership_trust.authority import is_human, typed_canonical
from mothership_gateway.settings import (BUILTIN_CONNECTORS,
                                      SettingsError, _check_host,
                                      _operation_scope,
                                      _quarantine_binding_ok,
                                      _resolve_bounded,
                                      _secret_in_result)

READ = "read"
MAX_RESPONSE = 2_000_000
TIMEOUT = 15


class RuntimeRefused(SettingsError):
    pass


def _is_json_native(value, _depth=0):
    if _depth > 64:
        return False
    if value is None or isinstance(value, (str, bool, int)):
        return True
    if isinstance(value, float):
        return value == value and value not in (
            float("inf"), float("-inf"))
    if isinstance(value, list):
        return all(_is_json_native(v, _depth + 1)
                   for v in value)
    if isinstance(value, dict):
        return all(isinstance(k, str)
                   and _is_json_native(v, _depth + 1)
                   for k, v in value.items())
    return False


def _payload_hash(payload):
    # Type-tagged canonical form for non-JSON-native bodies
    # (P3): default=str made {"a": {1, 2}} and {"a": "{1, 2}"}
    # hash alike, so a stamp bound to one body validated the
    # other. JSON-native bodies keep the plain canonical hash
    # existing mint sites compute; the typed form is
    # domain-prefixed so the two cannot collide.
    if _is_json_native(payload):
        return hashlib.sha256(json.dumps(
            payload, sort_keys=True, ensure_ascii=False,
            separators=(",", ":")).encode()).hexdigest()
    return hashlib.sha256(b"typed:" + json.dumps(
        typed_canonical(payload), sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":")).encode()).hexdigest()


def call_stamp_payload(connector, operation, method, url, body):
    """Exact payload a human stamp must bind for one
    write/send connector call. Mint sites use this helper."""
    return {"connector": connector, "operation": operation,
            "method": method, "url": url,
            "body_sha256": _payload_hash(body)}


def _resolve_validated(host, port, allow_insecure, timeout=None,
                       scheme="https"):
    """Resolve host; every answer must be acceptable, or refuse.

    Under the recorded insecure override loopback/private answers
    are accepted (local test connectors); without it, any
    non-public answer poisons the whole resolution — a host that
    answers both public and private is a rebinding shape.
    """
    # Bounded DNS seam (v0.6.4): resolution waits only until
    # the call deadline, not the resolver's own schedule.
    try:
        infos = _resolve_bounded(
            host, port, TIMEOUT if timeout is None else timeout)
    except TimeoutError:
        raise RuntimeRefused(
            f"egress host {host!r} resolution exceeded its "
            "deadline") from None
    except OSError as exc:
        raise RuntimeRefused(
            f"egress host {host!r} does not resolve") from exc
    if not infos:
        raise RuntimeRefused(
            f"egress host {host!r} does not resolve")
    out = []
    for family, _type, _proto, _name, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        # Audit v0.6.0 P2-8: the flag list missed CGNAT
        # 100.64/10 (incl. cloud metadata 100.100.100.200,
        # is_global=False but no classic flag set) and deprecated
        # site-local fec0::/10 (is_global=True, is_site_local).
        # Require genuinely global, keep the classic flags as a
        # superset (NAT64 64:ff9b::/96 is is_reserved).
        # Fake-IP TUN answer: accepted only for an https
        # hostname the user named in the per-host fake_ip_hosts
        # consent (one transport owner registry); every other
        # non-public answer, and any private answer mixed in,
        # still poisons the resolution.
        if not allow_insecure and scheme == "https" \
                and isinstance(ip, ipaddress.IPv4Address) \
                and ip in ipaddress.ip_network("198.18.0.0/15"):
            from mothership_http_transport import (
                fake_ip_consent_hosts)
            if host.lower().rstrip(".") \
                    in fake_ip_consent_hosts():
                out.append((family, sockaddr))
                continue
        if not allow_insecure and (
                not ip.is_global
                or getattr(ip, "is_site_local", False)
                or ip.is_private or ip.is_loopback
                or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise RuntimeRefused(
                f"egress host {host!r} resolves to non-public "
                f"address {ip}; refused (rebinding shape)")
        out.append((family, sockaddr))
    return out


class ConnectorRuntime:
    """Calls quarantine-tested connector operations for real."""

    def __init__(self, catalog, timeout=TIMEOUT,
                 max_response=MAX_RESPONSE):
        self.catalog = catalog
        self.timeout = timeout
        self.max_response = int(max_response)

    def call(self, connector, operation, params=None, query=None,
             body=None, provenance=None):
        # Audit v0.6.1 P3-1: only stamp denials were audited;
        # unknown operation / host / scope / redirect / echo /
        # oversize refusals left no line, against the module
        # claim. Every refusal now audits once, centrally
        # (host/scope when known, never payload or secret).
        context = {"connector": connector
                   if isinstance(connector, str) else "?",
                   "operation": operation
                   if isinstance(operation, str) else "?"}
        try:
            return self._call(context, connector, operation,
                              params, query, body, provenance)
        except RuntimeRefused as exc:
            self._audit_denied(context, str(exc))
            raise
        except SettingsError as exc:
            self._audit_denied(context, str(exc))
            raise RuntimeRefused(str(exc)) from exc

    def _audit_denied(self, context, reason):
        try:
            self.catalog.audit.append(
                "connector_call_denied",
                dict(context, reason=reason[:300]))
        except Exception:
            pass  # audit fault must not mask the refusal

    def _call(self, context, connector, operation, params=None,
              query=None, body=None, provenance=None):
        if params is not None and not isinstance(params, dict):
            raise RuntimeRefused("params must be an object")
        if query is not None and not isinstance(query, dict):
            raise RuntimeRefused("query must be an object")
        params = dict(params or {})
        query = dict(query or {})
        granted = self.catalog._granted(connector) \
            if isinstance(connector, str) else None
        if granted is None:
            raise RuntimeRefused(
                f"connector {connector!r} is not enabled")
        (scopes, hosts, vault_key, egress_none, operations,
         allow_insecure) = granted
        # Audit v0.6.1 P2-6/7: the quarantine binding was never
        # re-verified at call time, and builtin hosts/scopes came
        # from the store record, not the spec — a mutated record
        # (tested_hash="deadbeef", builtin hosts=["evil..."])
        # became real egress. The runtime re-verifies both.
        # v0.6.3: settings.use_secret/Vault.use now re-verify
        # the same binding (the V062 residual), and the check
        # here is strict — a stripped tested flag/hash used to
        # pass because only tested=False / a present-but-wrong
        # hash were refused.
        if connector in BUILTIN_CONNECTORS:
            spec = BUILTIN_CONNECTORS[connector]
            if not set(hosts) <= set(spec["hosts"]) or \
                    not set(scopes) <= set(spec["scopes"]):
                raise RuntimeRefused(
                    "stored builtin hosts/scopes exceed the "
                    "builtin spec; refusing the tampered record")
        else:
            item = self.catalog._custom_item(connector) \
                if hasattr(self.catalog, "_custom_item") else None
            store = getattr(self.catalog, "store", None)
            if not _quarantine_binding_ok(
                    item, key=getattr(store, "_key", None)):
                raise RuntimeRefused(
                    "connector changed after its quarantine "
                    "test (tested_hash mismatch); test it again")
        op = next((o for o in operations
                   if isinstance(o, dict)
                   and o.get("name") == operation), None)
        if op is None:
            raise RuntimeRefused(
                f"unknown operation {operation!r} for connector "
                f"{connector!r}")
        # Audit v0.6.0 P0-1/P1-2: never trust the stored label.
        # The effective scope is the stored scope raised by the
        # deterministic floor over name/path/URL/method, on every
        # path — previously the floor only ran inside use_secret,
        # so a connector without a vault key (or a mislabelled
        # stored operation, e.g. DELETE as "read", GET /kirim)
        # executed send/delete as read with no stamp.
        scope = _operation_scope(operations, operation)
        if scope is None:
            raise RuntimeRefused(
                f"operation {operation!r} has no usable scope")
        if scope not in scopes:
            raise RuntimeRefused(
                f"scope {scope!r} was not granted to this "
                "connector")
        if egress_none or not hosts:
            raise RuntimeRefused(
                "this connector has no approved egress host; "
                "there is nothing real to call")
        url = self._build_url(op, params, query)
        parsed = urllib.parse.urlparse(url)
        host = (parsed.hostname or "").lower()
        if host.endswith((".example", ".test", ".invalid")) \
                or host in ("example.com", "example.org",
                            "example.net"):
            raise RuntimeRefused(
                f"host {host!r} is a placeholder, not a provider; "
                "bind a real connector definition first")
        if host not in hosts:
            raise RuntimeRefused(
                f"egress to {host!r} is outside the approved "
                "hosts for this connector")
        _check_host(host, parsed.scheme, bool(allow_insecure))
        context.update(host=host, scope=scope)
        payload = call_stamp_payload(
            connector, operation, op.get("method"), url, body)
        # Audit v0.6.0 P3-4: a stamp carrying no target/payload
        # binds nothing (wildcard within the scope) — the claim
        # "bound to connector + operation + exact payload" only
        # holds if this gate requires all three to be present.
        stamp_bound = isinstance(provenance, dict) \
            and provenance.get("target") == operation \
            and isinstance(provenance.get("payload_hash"), str) \
            and bool(provenance.get("payload_hash"))
        if scope != READ and not (stamp_bound and is_human(
                provenance, f"connector:{connector}",
                target=operation, payload=payload)):
            raise RuntimeRefused(
                f"{scope} operation {operation!r} needs your "
                "approval tap for this exact call")

        def transport(request):
            # Fixed pinned egress: the vault injected the
            # credential into this finished request; the
            # request-spec author (this runtime's caller) never
            # held the raw secret.
            return self._request(op, url, parsed, host,
                                 bool(allow_insecure), body, None,
                                 prepared=request)

        if vault_key:
            # Connector scopes are read/write/send; the vault
            # purpose vocabulary matches those three exactly.
            purpose = scope if scope in ("read", "write", "send") \
                else "connector"
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            headers = {"Accept": "application/json",
                       "User-Agent": "NeuGI-MotherShip/0.5.9"}
            data = None
            if body is not None:
                try:
                    data = json.dumps(body)
                except (TypeError, ValueError,
                        RecursionError):
                    raise RuntimeRefused(
                        "request body is not JSON-serializable"
                    ) from None
                if len(data.encode()) > 1_048_576:
                    raise RuntimeRefused(
                        "request body exceeds 1 MiB cap")
                headers["Content-Type"] = "application/json"
            result = self.catalog.use_secret(
                connector, host, purpose,
                lambda handle: handle.request(
                    transport,
                    method=op.get("method") or "GET",
                    path=path, headers=headers, body=data),
                scope=scope, operation=operation)
        else:
            result = self._request(op, url, parsed, host,
                                   bool(allow_insecure), body,
                                   None)
        self.catalog.audit.append("connector_call", {
            "connector": connector, "operation": operation,
            "host": host, "scope": scope,
            "status": result["status"]})
        return result

    def _build_url(self, op, params, query):
        url = op.get("url")
        if not url or not isinstance(url, str):
            raise RuntimeRefused(
                "operation has no absolute URL to call")
        # Scalar discipline (v0.6.9 lane A): None/bool/list/
        # dict parameter values were str()-ified into the
        # URL ("None", "['a']", "{'x': 1}") — a type-confused
        # call the approval stamp then bound as if intended.
        import math as _math
        for label, mapping in (("parameter", params),
                               ("query", query)):
            for key, value in (mapping or {}).items():
                if not isinstance(key, str) or not key or not (
                        isinstance(value, str)
                        or (isinstance(value, (int, float))
                            and not isinstance(value, bool)
                            and _math.isfinite(value))):
                    raise RuntimeRefused(
                        f"{label} {key!r} must be a string or "
                        "finite number")
        # P3-5: a stored URL with userinfo/fragment sent a
        # spoofed Host header and swallowed the query into the
        # fragment. The builder refuses these; the runtime must
        # not trust the record either.
        stored = urllib.parse.urlparse(url)
        if stored.username or stored.password or stored.fragment:
            raise RuntimeRefused(
                "operation URL carries userinfo or a fragment; "
                "refused")
        # v0.6.3: the stored path itself could carry an encoded
        # dot-segment (/v1/%2e%2e/items) that an upstream which
        # normalises paths serves outside the quarantined
        # operation; parameter values were checked, the stored
        # path was not. Backslashes count as separators too.
        decoded_path = stored.path or ""
        for _ in range(8):
            segments = decoded_path.replace("\\", "/").split("/")
            if any(seg in (".", "..") for seg in segments):
                raise RuntimeRefused(
                    "operation URL path carries a dot-segment; "
                    "refused")
            unquoted = urllib.parse.unquote(decoded_path)
            if unquoted == decoded_path:
                break
            decoded_path = unquoted
        else:
            segments = decoded_path.replace("\\", "/").split("/")
            if any(seg in (".", "..") for seg in segments):
                raise RuntimeRefused(
                    "operation URL path carries a dot-segment; "
                    "refused")
        for key, value in params.items():
            token = "{" + key + "}"
            if token not in url:
                raise RuntimeRefused(
                    f"parameter {key!r} is not in the operation URL")
            # Audit v0.6.0 P2-9: quote(safe="") does not escape
            # ".", so id=".." reached the wire as a dot-segment
            # and "../../admin" as ..%2F..%2Fadmin — an upstream
            # that normalises dot-segments (and decodes %2F)
            # serves a path outside the quarantined operation.
            decoded = str(value)
            for _ in range(8):
                segments = decoded.replace("\\", "/").split("/")
                if any(seg in (".", "..") for seg in segments):
                    raise RuntimeRefused(
                        f"parameter {key!r} carries a dot-segment; "
                        "refused")
                unquoted = urllib.parse.unquote(decoded)
                if unquoted == decoded:
                    break
                decoded = unquoted
            else:
                segments = decoded.replace("\\", "/").split("/")
                if any(seg in (".", "..") for seg in segments):
                    raise RuntimeRefused(
                        f"parameter {key!r} carries a dot-segment; "
                        "refused")
            url = url.replace(
                token, urllib.parse.quote(str(value), safe=""))
        if "{" in url or "}" in url:
            raise RuntimeRefused(
                "operation URL still has unfilled parameters")
        if query:
            # Parameter pollution (P3): a caller key already
            # in the stored URL would duplicate it
            # (?scope=read&scope=admin); upstreams that take
            # the last value would see the caller's.
            existing = {
                k for k, _ in urllib.parse.parse_qsl(
                    stored.query, keep_blank_values=True)}
            clash = existing & {str(k) for k in query}
            if clash:
                raise RuntimeRefused(
                    "query keys already present in the "
                    f"operation URL: {sorted(clash)}")
            sep = "&" if "?" in url else "?"
            url = url + sep + urllib.parse.urlencode(
                {str(k): str(v) for k, v in query.items()})
        if len(url.encode()) > 8192:
            raise RuntimeRefused(
                "operation URL exceeds 8192 byte cap")
        return url

    def _request(self, op, url, parsed, host, allow_insecure,
                 body, secret, prepared=None):
        # Audit v0.6.1 P3-2: timeout was per-recv only, so a
        # slow-drip body (1 byte / 0.15 s, timeout=1) held the
        # call 5.9 s and a 2 MB drip far longer. One total
        # deadline now bounds connect+TLS+headers+body.
        deadline = time.monotonic() + float(self.timeout)

        def remaining():
            left = deadline - time.monotonic()
            if left <= 0:
                raise RuntimeRefused(
                    "connector call exceeded its total deadline")
            return left

        try:
            port = parsed.port or (443 if parsed.scheme == "https"
                                   else 80)
        except ValueError:
            raise RuntimeRefused(
                "operation URL port is not valid") from None
        method = op.get("method") or "GET"
        if not isinstance(method, str) or not method.isascii() \
                or not method.replace("-", "").isalnum() \
                or not method.isupper():
            raise RuntimeRefused(
                "operation method is not a valid HTTP method")
        addresses = _resolve_validated(
            host, port, allow_insecure, timeout=remaining(),
            scheme=parsed.scheme)
        family, sockaddr = addresses[0]
        raw = socket.socket(family, socket.SOCK_STREAM)
        raw.settimeout(remaining())
        try:
            raw.connect(sockaddr)
            if parsed.scheme == "https":
                context = ssl.create_default_context()
                sock = context.wrap_socket(raw,
                                           server_hostname=host)
            else:
                sock = raw
            sock.settimeout(remaining())
            conn = http.client.HTTPConnection(
                host, port, timeout=remaining())
            conn.sock = sock
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            if prepared is not None:
                # Vault-injected finished request: headers
                # already carry the credential; only the Host
                # is corrected to netloc (with port) here.
                headers = dict(prepared["headers"])
                headers["Host"] = parsed.netloc
                data = prepared["body"]
                if isinstance(data, str):
                    data = data.encode()
                method = prepared["method"]
                path = prepared["path"]
            else:
                headers = {"Host": parsed.netloc,
                           "Accept": "application/json",
                           "User-Agent": "NeuGI-MotherShip/0.5.9"}
                data = None
            if prepared is None and body is not None:
                try:
                    data = json.dumps(body).encode()
                except (TypeError, ValueError, RecursionError):
                    raise RuntimeRefused(
                        "request body is not JSON-serializable"
                    ) from None
                if len(data) > 1_048_576:
                    raise RuntimeRefused(
                        "request body exceeds 1 MiB cap")
                headers["Content-Type"] = "application/json"
            if secret:
                headers["Authorization"] = "Bearer " + secret
            conn.request(method, path,
                         body=data, headers=headers)
            resp = conn.getresponse()
            if 300 <= resp.status < 400:
                raise RuntimeRefused(
                    f"connector endpoint answered redirect "
                    f"{resp.status}; redirects are refused, "
                    "never followed with credentials")
            chunks, total = [], 0
            while not resp.isclosed():
                sock.settimeout(remaining())
                # read1: at most one raw recv, so the deadline
                # is re-checked between drips (read(n) would
                # internally loop recv until n bytes arrive).
                chunk = resp.read1(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > self.max_response:
                    raise RuntimeRefused(
                        "connector response over size cap")
            raw_body = b"".join(chunks)
            text = raw_body.decode("utf-8", errors="replace")
            try:
                parsed_body = json.loads(text) if text else None
            except RecursionError:
                # P3-2: deep-JSON response is refused, not
                # handed to the caller as raw nested text.
                raise RuntimeRefused(
                    "connector response JSON is nested too "
                    "deeply; refused") from None
            except ValueError:
                parsed_body = text
            # Audit v0.6.0 P1-6: exact-substring missed the key
            # split across JSON fields ({"a": key[:8], "b":
            # key[8:]}). Check the parsed body values-only (no
            # envelope host/url leaves, no field names between
            # chunks) plus the raw text, encoded variants too.
            if secret and (secret in text
                           or _secret_in_result(secret,
                                                parsed_body)
                           or _secret_in_result(secret, text)):
                raise RuntimeRefused(
                    "connector response echoed the vault key; "
                    "refused")
            return {"status": resp.status, "host": host,
                    "url": url, "body": parsed_body}
        except RuntimeRefused:
            raise
        except (OSError, http.client.HTTPException,
                ValueError) as exc:
            # ValueError covers http.client.InvalidURL and
            # header/path shapes the wire layer rejects; these
            # crashed unaudited before (v0.6.7 lane A).
            raise RuntimeRefused(
                f"connector call failed: {type(exc).__name__}"
            ) from exc
        finally:
            try:
                raw.close()
            except OSError:
                pass

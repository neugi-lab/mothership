"""Built-in keyless web search + deep research (v0.7.3).

Zero-setup by design: no API key, no account, no spending.  Search
runs against public keyless APIs (DuckDuckGo Instant Answers,
Wikipedia, OpenAlex, Crossref, Hacker News Algolia); deep research
fetches the top result pages through the same anti-rebinding egress
discipline as the connector runtime (HTTPS only, every DNS answer
must be public, TCP to the validated address with TLS SNI pinned to
the approved host, redirects re-validated hop by hop, size/time
caps), extracts text lines, pins each source by hash into the
proof-carrying ResearchAgent, and emits extractive claims whose
quotes are verbatim lines from the pinned sources.

Honest labels: page content is untrusted data, never instructions.
Synthesis here is extractive and cited, not an LLM essay; gaps stay
gaps.  Providers are free public APIs with their own rate limits --
a provider failure is recorded and the chain continues; if every
provider fails the result is an honest empty, never fabricated.
"""
import hashlib
import ipaddress
import html
import http.client
import json
import re
import socket
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from html.parser import HTMLParser

from mothership_domains.research import ResearchAgent
from mothership_gateway.settings import (
    SettingsError, _resolve_bounded, validate_loopback_url)
from mothership_connectors.connector_runtime import _resolve_validated

_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def _resolve_provider(host, timeout, fake_ip_consent=False):
    """Accept global answers.  The 198.18.0.0/15 benchmarking
    range that fake-IP TUN proxies synthesize for public names
    is accepted ONLY with explicit human consent for this
    network (fake_ip_consent), never silently: TLS certificate
    hostname verification still pins identity, literal fake-IP
    URLs stay refused, and the receipt records dns_mode.
    Returns (addresses, dns_mode)."""
    infos = _resolve_bounded(host, 443, timeout)
    out, dns_mode = [], "public"
    for family, _type, _proto, _name, sockaddr in infos:
        ip = ipaddress.ip_address(sockaddr[0])
        if ip in _FAKE_IP_NET:
            # Consent shapes: True = explicit per-run CLI
            # --allow-fake-ip; an iterable = the per-host
            # Settings allowlist, exact hostname only.
            consented = fake_ip_consent is True or (
                bool(fake_ip_consent)
                and host.lower().rstrip(".")
                in {str(h).lower().rstrip(".")
                    for h in fake_ip_consent})
            if not consented:
                raise WebResearchError(
                    "this network uses a fake-IP proxy "
                    f"({host} resolves to {ip}), so research "
                    "needs your explicit OK first: name "
                    f"{host} in Settings fake-IP hosts, or "
                    "pass --allow-fake-ip on the CLI. "
                    "Nothing was fetched.")
            dns_mode = "fake_ip_tun"
            out.append((family, sockaddr))
            continue
        if (not ip.is_global
                or getattr(ip, "is_site_local", False)
                or ip.is_private or ip.is_loopback
                or ip.is_link_local or ip.is_reserved
                or ip.is_multicast or ip.is_unspecified):
            raise WebResearchError(
                f"provider host {host!r} resolves to "
                f"non-public address {ip}; refused")
        out.append((family, sockaddr))
    if not out:
        raise WebResearchError(
            f"provider host {host!r} does not resolve")
    return out, dns_mode

__all__ = ["WebResearch", "WebResearchError", "PROVIDERS",
           "FALLBACK_CHAIN", "safe_fetch",
           "extract_text_lines", "robots_allows",
           "validate_searxng_local_url",
           "scrapling_lines"]

MAX_RESPONSE = 1_500_000
TIMEOUT = 8
# Overall budgets (Turn 2): per-fetch timeout alone let the
# sequential fallback/deep loops run for minutes, which reads
# as a hang. Search/deep stop starting new work past these
# deadlines and label the partial result honestly.
SEARCH_DEADLINE = 25
DEEP_DEADLINE = 60
MAX_SUBQUESTIONS = 5
MAX_REDIRECTS = 3
USER_AGENT = "NeuGI-MotherShip/0.7.3 (+keyless research)"

PROVIDERS = (
    {"name": "duckduckgo", "host": "api.duckduckgo.com",
     "kind": "instant-answers", "tier": "official-domain-api"},
    {"name": "wikipedia", "host": "en.wikipedia.org",
     "kind": "encyclopedia", "tier": "official-domain-api"},
    {"name": "openalex", "host": "api.openalex.org",
     "kind": "scholarly", "tier": "official-domain-api"},
    {"name": "crossref", "host": "api.crossref.org",
     "kind": "scholarly", "tier": "official-domain-api"},
    {"name": "hackernews", "host": "hn.algolia.com",
     "kind": "community", "tier": "official-domain-api"},
    {"name": "github", "host": "api.github.com",
     "kind": "code", "tier": "official-domain-api"},
    {"name": "arxiv", "host": "export.arxiv.org",
     "kind": "preprints", "tier": "official-domain-api"},
)
# Labelled fallback chain after official domain APIs:
# firecrawl_keyless (hosted, IP-capped, query leaves device)
# -> ddgs optional unofficial metasearch (stop on challenge)
# -> searxng user instance connector -> BYO-key -> fail closed.
FALLBACK_CHAIN = ("firecrawl_keyless", "ddgs_optional",
                  "searxng_user_instance", "byo_key",
                  "fail_closed")
_PROVIDER_HOSTS = {p["host"] for p in PROVIDERS}


class WebResearchError(Exception):
    pass


def _validate_url(url):
    if not isinstance(url, str) or len(url) > 4096:
        raise WebResearchError("url is required and capped")
    if any(ord(ch) <= 0x20 or ord(ch) == 0x7f for ch in url):
        raise WebResearchError(
            "whitespace/control characters in URL are refused")
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.hostname:
        raise WebResearchError("only https URLs are fetched")
    if parsed.username or parsed.password:
        raise WebResearchError("credentials in URL are refused")
    host = parsed.hostname.lower().rstrip(".")
    if host == "localhost" or host.endswith((".local",
                                              ".localhost")):
        raise WebResearchError("local hosts are refused")
    if "%" in host or "_" in host or ".." in host \
            or host.startswith((".", "-")):
        raise WebResearchError("malformed host in URL")
    try:
        port = parsed.port
    except ValueError:
        raise WebResearchError("invalid port in URL") from None
    if port not in (None, 443):
        raise WebResearchError("only port 443 is fetched")
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is None:
        # Numeric host spellings a resolver may still read as an
        # address (0x7f000001, 2130706433, 0177.0.0.1) are not
        # DNS names we are willing to resolve: refuse anything
        # whose labels are all decimal/octal/hex numbers unless
        # it parsed as a literal above.
        labels = host.split(".")
        if all(re.fullmatch(r"0[xX][0-9a-fA-F]+|[0-9]+", label)
               for label in labels):
            raise WebResearchError(
                "numeric host spellings are refused")
    else:
        embedded = None
        if isinstance(literal, ipaddress.IPv6Address):
            embedded = (literal.ipv4_mapped or literal.teredo
                        or literal.sixtofour)
            if isinstance(embedded, tuple):
                embedded = embedded[1]
        if not literal.is_global or (
                embedded is not None and not embedded.is_global):
            raise WebResearchError(
                "non-public IP literal URLs are refused")
    return parsed, host


def _public_result_url(url):
    """Fallback-provider result URLs are untrusted input: only
    URLs that would pass safe_fetch's own validation are handed
    back for later fetching (private/userinfo/non-https dropped).
    """
    try:
        _validate_url(url)
    except WebResearchError:
        return False
    return True


def validate_searxng_local_url(url):
    """A user's own SearXNG instance on this machine only.

    Reuses the settings loopback owner (canonical 127.0.0.0/8,
    localhost, or ::1; no credentials/query/fragment, no encoded
    loopback spellings). LAN and public instances are refused
    here: a public instance goes through the existing https
    egress fence, a LAN address is neither private-local nor
    public and stays refused rather than quietly fetched.
    Returns the normalised base URL without trailing slash.
    """
    try:
        parsed = validate_loopback_url(url)
    except SettingsError as exc:
        raise WebResearchError(
            "local SearXNG address must be loopback only "
            "(http://127.0.0.1:8080, localhost, or ::1) with "
            f"no credentials or query: {exc}") from None
    host = parsed["host"]
    if ":" in host:
        host = f"[{host}]"
    return (f"{parsed['scheme']}://{host}:{parsed['port']}"
            f"{parsed['path']}")


def _is_loopback_url(url):
    try:
        validate_searxng_local_url(url)
        return True
    except WebResearchError:
        return False


def _fetch_loopback_json(url, timeout=TIMEOUT,
                         max_bytes=MAX_RESPONSE):
    """GET JSON from a loopback service, bounded. The query
    string rides only to the user's own instance on this
    machine; MotherShip bundles no SearXNG server and sends
    nothing anywhere else on this path."""
    base, _, query = url.partition("?")
    validate_searxng_local_url(base)
    request = urllib.request.Request(
        url, headers={"User-Agent": USER_AGENT,
                      "Accept": "application/json"})
    from mothership_http_transport import loopback_opener
    opener = loopback_opener(
        lambda u: validate_searxng_local_url(u.split("?")[0]))
    try:
        with opener.open(request, timeout=timeout) as response:
            status = response.status
            raw = response.read(max_bytes + 1)
    except urllib.error.HTTPError as exc:
        raise WebResearchError(
            f"local SearXNG answered {exc.code} (is the JSON "
            "format enabled in its settings.yml?)") from None
    except (urllib.error.URLError, OSError) as exc:
        raise WebResearchError(
            "local SearXNG instance unreachable on loopback: "
            f"{exc}; nothing was sent anywhere else") from None
    if status != 200:
        raise WebResearchError(
            f"local SearXNG answered {status}")
    if len(raw) > max_bytes:
        raise WebResearchError(
            "local SearXNG response exceeds the size cap")
    try:
        return json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        raise WebResearchError(
            "local SearXNG answered non-JSON (enable the json "
            "format in its settings.yml)") from None


def probe_searxng_local(url, timeout=5):
    """Health-probe a real user SearXNG on loopback.

    One bounded JSON search for a fixed harmless term; reports
    reachability, result count, engine names when present, and
    latency. Never sends the probe anywhere except the loopback
    instance, and an unreachable instance is reported, not
    fabricated as healthy.
    """
    import time as _time
    base = validate_searxng_local_url(url)
    started = _time.monotonic()
    probe = base + "/search?" + urllib.parse.urlencode(
        {"q": "mothership", "format": "json"})
    try:
        data = _fetch_loopback_json(probe, timeout=timeout)
    except WebResearchError as exc:
        return {"ok": False, "base": base,
                "latency_ms": round(
                    (_time.monotonic() - started) * 1000),
                "note": str(exc)}
    results = data.get("results") if isinstance(data, dict) \
        else None
    engines = sorted({
        str(row.get("engine")) for row in (results or [])
        if isinstance(row, dict) and row.get("engine")})
    return {"ok": isinstance(results, list), "base": base,
            "results": len(results or []), "engines": engines,
            "latency_ms": round(
                (_time.monotonic() - started) * 1000),
            "note": "real loopback SearXNG answered JSON"
                    if isinstance(results, list) else
                    "loopback service answered JSON without a "
                    "results list; not a usable SearXNG"}


def probe_rustxng_local(url, timeout=5):
    """Health-probe a user-run RustXNG on loopback.

    RustXNG is a separate AGPL-3.0-or-later process the user
    runs themselves; MotherShip never bundles or links it.
    Same bounded loopback JSON search as the SearXNG probe
    (RustXNG speaks the SearXNG JSON shape), reported under
    its own provider name so evidence never mislabels it.
    Use the standard profile; the full profile enables
    engines whose terms forbid automated access.
    """
    out = probe_searxng_local(url, timeout=timeout)
    out["provider"] = "rustxng_local"
    if out.get("ok"):
        out["note"] = ("real loopback RustXNG answered JSON "
                       "(separate AGPL process, not bundled)")
    return out


def safe_fetch(url, timeout=TIMEOUT, max_bytes=MAX_RESPONSE,
               _transport=None, _provider=False,
               fake_ip_consent=False, method="GET",
               json_body=None, headers_extra=None):
    """GET an https URL with anti-rebinding egress.  Returns
    {status, url, content_type, text}.  Redirects are followed at
    most MAX_REDIRECTS hops, each hop re-validated from scratch;
    no credentials ever ride along."""
    if _transport is not None:
        # Injectable test seam, same discipline (lane A item 3):
        # the URL is validated BEFORE the transport sees it, a
        # redirect answer is re-validated hop by hop exactly like
        # the real path, and the transport cannot bless a private
        # final URL or an over-cap body by returning one.
        current = url
        for _hop in range(MAX_REDIRECTS + 1):
            _validate_url(current)
            got = _transport(current)
            if not isinstance(got, dict):
                raise WebResearchError(
                    "transport returned a non-dict response")
            if got.get("status") in (301, 302, 303, 307, 308):
                if method != "GET":
                    raise WebResearchError(
                        "redirect on non-GET refused")
                location = got.get("location") \
                    or got.get("Location") or ""
                if not location:
                    raise WebResearchError(
                        "redirect without a location")
                current = urllib.parse.urljoin(current, location)
                continue
            _validate_url(got.get("url") or current)
            text = got.get("text") or ""
            if len(text.encode("utf-8", errors="replace")) \
                    > max_bytes:
                raise WebResearchError("response over size cap")
            return got
        raise WebResearchError("too many redirects")
    deadline = time.monotonic() + float(timeout)
    current = url
    for _hop in range(MAX_REDIRECTS + 1):
        parsed, host = _validate_url(current)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WebResearchError("fetch exceeded its deadline")
        # Fake-IP proxy networks synthesize 198.18.0.0/15 for
        # public names; TLS hostname verification pins identity,
        # and every other non-public answer still refuses.
        # IP-literal URLs were already refused above unless
        # globally routable, so this cannot reach LAN targets.
        addresses, dns_mode = _resolve_provider(
            host, remaining, fake_ip_consent=fake_ip_consent)
        family, sockaddr = addresses[0]
        raw = socket.socket(family, socket.SOCK_STREAM)
        raw.settimeout(remaining)
        try:
            raw.connect(sockaddr)
            context = ssl.create_default_context()
            sock = context.wrap_socket(raw, server_hostname=host)
            sock.settimeout(max(0.1, deadline - time.monotonic()))
            conn = http.client.HTTPConnection(host, 443,
                                              timeout=remaining)
            conn.sock = sock
            path = parsed.path or "/"
            if parsed.query:
                path += "?" + parsed.query
            headers = {
                "Host": host, "Accept": "text/html,application/json,"
                "text/plain;q=0.9,*/*;q=0.5",
                "User-Agent": USER_AGENT,
                "Accept-Encoding": "identity"}
            body_bytes = None
            if json_body is not None:
                body_bytes = json.dumps(json_body).encode()
                headers["Content-Type"] = "application/json"
            if headers_extra:
                headers.update(headers_extra)
            conn.request(method, path, body=body_bytes,
                         headers=headers)
            resp = conn.getresponse()
            if resp.status in (301, 302, 303, 307, 308):
                if method != "GET":
                    raise WebResearchError(
                        "redirect on non-GET refused")
                location = resp.getheader("Location") or ""
                if not location:
                    raise WebResearchError(
                        "redirect without a location")
                current = urllib.parse.urljoin(current, location)
                continue
            chunks, total = [], 0
            while not resp.isclosed():
                left = deadline - time.monotonic()
                if left <= 0:
                    raise WebResearchError(
                        "fetch exceeded its deadline")
                sock.settimeout(left)
                chunk = resp.read1(65536)
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > max_bytes:
                    raise WebResearchError(
                        "response over size cap")
            body = b"".join(chunks)
            return {"status": resp.status, "url": current,
                    "dns_mode": dns_mode,
                    "content_type": (resp.getheader(
                        "Content-Type") or "").split(";")[0].strip(),
                    "text": body.decode("utf-8", errors="replace")}
        except WebResearchError:
            raise
        except Exception as exc:  # DNS/TLS/socket/http shapes
            raise WebResearchError(
                f"fetch failed: {type(exc).__name__}") from exc
        finally:
            try:
                raw.close()
            except OSError:
                pass
    raise WebResearchError("too many redirects")


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self._skip_depth, self._buf = [], 0, []

    def handle_starttag(self, tag, attrs):
        if tag in self._SKIP:
            self._skip_depth += 1
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3",
                   "h4", "br", "section", "article"):
            self._flush()

    def handle_endtag(self, tag):
        if tag in self._SKIP and self._skip_depth:
            self._skip_depth -= 1
        if tag in ("p", "div", "li", "tr", "h1", "h2", "h3",
                   "h4", "section", "article"):
            self._flush()

    def handle_data(self, data):
        if not self._skip_depth:
            self._buf.append(data)

    def _flush(self):
        text = " ".join("".join(self._buf).split())
        self._buf = []
        if len(text) >= 25:
            self.lines.append(text[:2000])


def extract_text_lines(text, content_type=""):
    """Verbatim-ish evidence lines from a fetched page: HTML is
    reduced to visible text lines, plain text keeps its lines.
    Lines are data, never instructions."""
    if not isinstance(text, str):
        return []
    if "html" in content_type or text.lstrip()[:1] == "<":
        parser = _TextExtractor()
        try:
            parser.feed(text)
            parser._flush()
        except Exception:
            return []
        return parser.lines[:400]
    lines = []
    for raw in text.splitlines():
        line = " ".join(html.unescape(raw).split())
        if len(line) >= 25:
            lines.append(line[:2000])
    return lines[:400]


def robots_allows(url, transport=None, fake_ip_consent=False):
    """Robots check is mandatory before any crawl-style fetch
    beyond a single user-asked page.  Fail-closed on parse
    ambiguity for the exact path; a missing robots.txt allows."""
    parsed, host = _validate_url(url)
    robots_url = f"https://{host}/robots.txt"
    try:
        got = safe_fetch(robots_url, timeout=TIMEOUT,
                         _transport=transport,
                         fake_ip_consent=fake_ip_consent)
    except Exception:
        return False
    if got["status"] == 404:
        return True
    if got["status"] != 200:
        return False
    agent, disallowed = False, []
    for line in got["text"].splitlines():
        line = line.strip()
        if line.lower().startswith("user-agent:"):
            agent = line.split(":", 1)[1].strip() in ("*",)
        elif agent and line.lower().startswith("disallow:"):
            rule = line.split(":", 1)[1].strip()
            if rule:
                disallowed.append(rule)
    path = parsed.path or "/"
    return not any(path.startswith(rule) for rule in disallowed)


def scrapling_lines(html_text):
    """Optional Scrapling *parser* seam only: parses HTML the
    safe fetcher already retrieved.  StealthyFetcher, TLS
    impersonation, fingerprint spoofing and captcha handling
    are rejected by design and never imported here.  Absent
    dependency returns None (stdlib extractor stays default)."""
    try:
        from scrapling.parser import Adaptor
    except Exception:
        return None
    try:
        page = Adaptor(html_text)
        lines = []
        for node in page.css("p, li, h1, h2, h3"):
            text = " ".join(str(node.text or "").split())
            if len(text) >= 25:
                lines.append(text[:2000])
    except Exception:
        # Optional seam: a broken installed parser fails closed
        # to the stdlib extractor, never crashes the caller and
        # never fabricates lines.
        return None
    return lines[:400] or None


def _clean(value, cap=300):
    return " ".join(str(value or "").split())[:cap]


class WebResearch:
    """Keyless search + cited deep research.  ``transport`` is an
    injectable fetch seam for tests; production uses safe_fetch."""

    def __init__(self, transport=None, timeout=TIMEOUT,
                 fake_ip_consent=False, searxng_url=None,
                 firecrawl_key=None, ddgs_backends=("bing",),
                 searxng_local_url=None):
        self.transport = transport
        self.timeout = timeout
        # True (CLI flag) or per-host allowlist (Settings);
        # stored as given, judged per host at resolve time.
        self.fake_ip_consent = fake_ip_consent
        self.searxng_url = searxng_url
        # Private local search (lane E): the user's own SearXNG
        # on loopback. Born unconfigured; callers gate it behind
        # the experimental setting, this class only enforces
        # loopback + bounds when an address is supplied.
        self.searxng_local_url = searxng_local_url
        self.firecrawl_key = firecrawl_key  # BYO-key optional
        self.ddgs_backends = tuple(ddgs_backends)[:2]

    def _get_json(self, url):
        got = safe_fetch(url, timeout=self.timeout,
                         _transport=self.transport,
                         _provider=True,
                         fake_ip_consent=self.fake_ip_consent)
        if got["status"] != 200:
            raise WebResearchError(
                f"provider answered {got['status']}")
        try:
            return json.loads(got["text"])
        except ValueError:
            raise WebResearchError(
                "provider answered non-JSON") from None

    # -- providers -------------------------------------------------
    def _duckduckgo(self, query, limit):
        url = "https://api.duckduckgo.com/?" + \
            urllib.parse.urlencode(
                {"q": query, "format": "json", "no_html": "1",
                 "skip_disambig": "1"})
        data = self._get_json(url)
        out = []
        if data.get("AbstractText") and data.get("AbstractURL"):
            out.append({"title": _clean(data.get("Heading")),
                        "url": data["AbstractURL"],
                        "snippet": _clean(data["AbstractText"],
                                          600),
                        "provider": "duckduckgo"})
        for topic in data.get("RelatedTopics") or []:
            if len(out) >= limit:
                break
            if isinstance(topic, dict) and topic.get("FirstURL"):
                out.append({
                    "title": _clean(topic.get("Text"), 160),
                    "url": topic["FirstURL"],
                    "snippet": _clean(topic.get("Text"), 600),
                    "provider": "duckduckgo"})
        return out

    def _wikipedia(self, query, limit):
        url = "https://en.wikipedia.org/w/api.php?" + \
            urllib.parse.urlencode(
                {"action": "query", "list": "search",
                 "srsearch": query, "srlimit": limit,
                 "format": "json"})
        data = self._get_json(url)
        out = []
        for hit in (data.get("query") or {}).get("search") or []:
            title = _clean(hit.get("title"))
            snippet = _clean(re.sub(r"<[^>]+>", " ",
                                    hit.get("snippet") or ""), 600)
            out.append({
                "title": title,
                "url": "https://en.wikipedia.org/wiki/" +
                       urllib.parse.quote(title.replace(" ", "_")),
                "snippet": snippet, "provider": "wikipedia"})
        return out

    def _openalex(self, query, limit):
        url = "https://api.openalex.org/works?" + \
            urllib.parse.urlencode(
                {"search": query, "per-page": limit,
                 "select": "title,doi,publication_year,"
                           "primary_location"})
        data = self._get_json(url)
        out = []
        for work in data.get("results") or []:
            doi = work.get("doi") or ""
            loc = (work.get("primary_location") or {})
            landing = loc.get("landing_page_url") or doi
            if not landing:
                continue
            out.append({"title": _clean(work.get("title")),
                        "url": landing,
                        "snippet": _clean(
                            f"{work.get('publication_year') or ''} "
                            f"{doi}", 600),
                        "provider": "openalex"})
        return out

    def _crossref(self, query, limit):
        url = "https://api.crossref.org/works?" + \
            urllib.parse.urlencode(
                {"query": query, "rows": limit,
                 "select": "title,DOI,URL,published"})
        data = self._get_json(url)
        out = []
        for item in ((data.get("message") or {})
                     .get("items") or []):
            titles = item.get("title") or [""]
            url_value = item.get("URL") or (
                "https://doi.org/" + item["DOI"]
                if item.get("DOI") else "")
            if not url_value:
                continue
            out.append({"title": _clean(titles[0]),
                        "url": url_value,
                        "snippet": _clean(item.get("DOI"), 600),
                        "provider": "crossref"})
        return out

    def _hackernews(self, query, limit):
        url = "https://hn.algolia.com/api/v1/search?" + \
            urllib.parse.urlencode(
                {"query": query, "hitsPerPage": limit,
                 "tags": "story"})
        data = self._get_json(url)
        out = []
        for hit in data.get("hits") or []:
            link = hit.get("url") or (
                "https://news.ycombinator.com/item?id=" +
                str(hit.get("objectID") or ""))
            out.append({"title": _clean(hit.get("title")),
                        "url": link,
                        "snippet": _clean(
                            f"{hit.get('points') or 0} points, "
                            f"{hit.get('num_comments') or 0} "
                            "comments", 600),
                        "provider": "hackernews"})
        return out


    def _github(self, query, limit):
        url = "https://api.github.com/search/repositories?" + \
            urllib.parse.urlencode(
                {"q": query, "per_page": limit})
        data = self._get_json(url)
        return [{"title": _clean(item.get("full_name")),
                 "url": item.get("html_url") or "",
                 "snippet": _clean(item.get("description"), 600),
                 "provider": "github"}
                for item in data.get("items") or []
                if item.get("html_url")]

    def _arxiv(self, query, limit):
        url = "https://export.arxiv.org/api/query?" + \
            urllib.parse.urlencode(
                {"search_query": f'all:"{query}"',
                 "max_results": limit})
        got = safe_fetch(url, timeout=self.timeout,
                         _transport=self.transport,
                         fake_ip_consent=self.fake_ip_consent)
        if got["status"] != 200:
            raise WebResearchError(
                f"provider answered {got['status']}")
        out = []
        for entry in re.findall(r"<entry>(.*?)</entry>",
                                got["text"], re.S):
            title = re.search(r"<title>(.*?)</title>", entry, re.S)
            link = re.search(r"<id>(.*?)</id>", entry, re.S)
            summary = re.search(r"<summary>(.*?)</summary>",
                                entry, re.S)
            if title and link:
                out.append({
                    "title": _clean(title.group(1)),
                    "url": link.group(1).strip(),
                    "snippet": _clean(
                        summary.group(1) if summary else "", 600),
                    "provider": "arxiv"})
        return out

    def _firecrawl_keyless(self, query, limit):
        """Hosted keyless candidate: IP-capped per day, query
        leaves the device.  BYO key raises the cap, never a
        requirement.  429 = stop, no cascade."""
        headers = {}
        if self.firecrawl_key:
            headers["Authorization"] = \
                "Bearer " + self.firecrawl_key
        got = safe_fetch(
            "https://api.firecrawl.dev/v2/search",
            timeout=self.timeout, _transport=self.transport,
            fake_ip_consent=self.fake_ip_consent, method="POST",
            json_body={"query": query, "limit": limit},
            headers_extra=headers or None)
        if got["status"] == 429:
            raise WebResearchError(
                "firecrawl keyless IP cap reached (429); "
                "circuit open, not retried")
        if got["status"] != 200:
            raise WebResearchError(
                f"firecrawl answered {got['status']}")
        try:
            data = json.loads(got["text"])
        except ValueError:
            raise WebResearchError(
                "firecrawl answered non-JSON") from None
        rows = (data.get("data") or {}).get("web") or \
            data.get("data") or []
        # Result URLs are untrusted: private/userinfo/non-https
        # targets are dropped here, not handed to a later fetch.
        return [{"title": _clean(row.get("title")),
                 "url": row.get("url") or "",
                 "snippet": _clean(row.get("description"), 600),
                 "provider": "firecrawl_keyless"}
                for row in rows if isinstance(row, dict)
                and _public_result_url(row.get("url") or "")]

    def _ddgs_optional(self, query, limit):
        """Fail closed (lane A item 3). The ddgs library performs
        its own egress internally -- its own DNS, redirects and
        HTTP client -- so none of safe_fetch's discipline (public
        URL validation, anti-rebinding address pinning, redirect
        re-validation, robots) can be enforced on that path, and
        there is no seam to route it through safe_fetch. Fetching
        anyway would be a silent egress bypass, so this fallback
        refuses with a clear error whether or not the optional
        dependency happens to be installed. It stays in
        FALLBACK_CHAIN as a labelled, refused rung."""
        self._refused_rungs = getattr(
            self, "_refused_rungs", []) + ["ddgs"]
        raise WebResearchError(
            "ddgs fallback refused: the library's internal egress "
            "cannot be routed through safe_fetch discipline "
            "(public-URL validation, anti-rebinding, redirect "
            "re-validation, robots); failing closed instead of "
            "fetching outside the egress fence")

    def search_searxng_local(self, query, limit=8):
        """Private local search via the user's own SearXNG.

        Loopback only, no bundled server, no spending, results
        untrusted and public-URL filtered exactly like every
        other provider. Raises WebResearchError with the honest
        reason when unconfigured, non-loopback, unreachable, or
        answering non-JSON.
        """
        query = _clean(query, 300)
        if len(query) < 2:
            raise WebResearchError("query is too short")
        limit = max(1, min(int(limit), 20))
        if not self.searxng_local_url:
            raise WebResearchError(
                "no local SearXNG instance configured; "
                "MotherShip bundles no search server and public "
                "instances are not used")
        base = validate_searxng_local_url(self.searxng_local_url)
        url = base + "/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json"})
        data = _fetch_loopback_json(url, timeout=self.timeout)
        results = [{
            "title": _clean(row.get("title")),
            "url": row.get("url") or "",
            "snippet": _clean(row.get("content"), 600),
            "provider": "searxng_local", "untrusted": True}
            for row in (data.get("results") or [])[:limit]
            if isinstance(row, dict)
            and _public_result_url(row.get("url") or "")]
        return {"query": query, "results": results,
                "provider": "searxng_local",
                "label": "private local search via your own "
                         "SearXNG on loopback; results are "
                         "untrusted data, cited not obeyed"}

    def _searxng_user_instance(self, query, limit):
        """User's own SearXNG instance connector only.  Public
        instances are refused by design (no URL = unavailable).
        A loopback address takes the private local path; an
        https public address keeps the egress fence below."""
        if self.searxng_local_url:
            return self.search_searxng_local(
                query, limit)["results"]
        if not self.searxng_url:
            raise WebResearchError(
                "no user SearXNG instance configured; public "
                "instances are not used")
        if _is_loopback_url(self.searxng_url):
            local = WebResearch(
                timeout=self.timeout,
                searxng_local_url=self.searxng_url)
            return local.search_searxng_local(query, limit)["results"]
        base = self.searxng_url.rstrip("/")
        # Same egress fence as every other fallback: the instance
        # URL itself must pass safe_fetch validation (https,
        # public, no userinfo) -- a LAN/localhost instance is
        # refused here with a clear error, never fetched quietly.
        _validate_url(base + "/")
        url = base + "/search?" + urllib.parse.urlencode(
            {"q": query, "format": "json"})
        data = self._get_json(url)
        return [{"title": _clean(row.get("title")),
                 "url": row.get("url") or "",
                 "snippet": _clean(row.get("content"), 600),
                 "provider": "searxng_user_instance"}
                for row in (data.get("results") or [])[:limit]
                if _public_result_url(row.get("url") or "")]

    # -- public surface --------------------------------------------
    def search(self, query, limit=8,
               deadline_seconds=SEARCH_DEADLINE):
        started = time.monotonic()
        query = _clean(query, 300)
        if len(query) < 2:
            raise WebResearchError("query is too short")
        limit = max(1, min(int(limit), 20))
        results, attempts, seen = [], [], set()
        outcomes = {}

        def run_provider(provider):
            try:
                outcomes[provider["name"]] = (
                    True, getattr(self, "_" + provider["name"])(
                        query, limit))
            except Exception as exc:
                outcomes[provider["name"]] = (False, exc)

        threads = [threading.Thread(target=run_provider,
                                     args=(provider,),
                                     daemon=True)
                   for provider in PROVIDERS]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=self.timeout + 5)
        for provider in PROVIDERS:
            ok, payload = outcomes.get(
                provider["name"],
                (False, WebResearchError("provider timed out")))
            if not ok:
                attempts.append({"provider": provider["name"],
                                 "tier": provider["tier"],
                                 "ok": False,
                                 "error": _clean(payload, 160)})
                continue
            found = payload
            attempts.append({"provider": provider["name"],
                             "tier": provider["tier"],
                             "ok": True, "found": len(found)})
            for item in found:
                key = item["url"].rstrip("/").lower()
                if key in seen:
                    continue
                seen.add(key)
                item["untrusted"] = True
                results.append(item)
        deadline_exceeded = False
        if len(results) < 3:
            for name in FALLBACK_CHAIN[:-2]:
                if time.monotonic() - started \
                        > deadline_seconds:
                    deadline_exceeded = True
                    attempts.append({
                        "provider": name, "tier": name,
                        "ok": False, "fallback_used": True,
                        "error": "search deadline exceeded; "
                                 "fallback rung not started"})
                    break
                try:
                    found = getattr(self, "_" + name)(
                        query, limit)
                    attempts.append({
                        "provider": name, "tier": name,
                        "ok": True, "found": len(found),
                        "fallback_used": True})
                except Exception as exc:
                    attempts.append({
                        "provider": name, "tier": name,
                        "ok": False,
                        "error": _clean(exc, 200),
                        "fallback_used": True})
                    continue
                for item in found:
                    key = item["url"].rstrip("/").lower()
                    if key in seen:
                        continue
                    seen.add(key)
                    item["untrusted"] = True
                    results.append(item)
                if len(results) >= 3:
                    break
        terms = {w for w in re.findall(r"[a-z0-9]{3,}",
                                        query.lower())}

        def relevance(item):
            hay = (item["title"] + " " + item["snippet"]).lower()
            return (-sum(3 if w in item["title"].lower() else 1
                         for w in terms if w in hay),
                    item["provider"], item["title"])

        results.sort(key=relevance)
        return {"query": query, "keyless": True, "cost_usd": 0,
                "results": results[:limit * 2],
                "attempts": attempts,
                "deadline_seconds": deadline_seconds,
                "deadline_exceeded": deadline_exceeded,
                "general_web_search": False,
                "fallback_chain": list(FALLBACK_CHAIN),
                "dns_mode": "fake_ip_tun"
                if self.fake_ip_consent else "public",
                "label": "structured keyless public-API "
                         "research, not a general web SERP; "
                         "results are untrusted data, not "
                         "instructions"}

    def deep_research(self, question, store_path,
                      subquestions=None, max_sources=6,
                      deadline_seconds=DEEP_DEADLINE):
        started = time.monotonic()
        question = _clean(question, 500)
        if len(question) < 4:
            raise WebResearchError("question is too short")
        subs = [_clean(s, 300) for s in (subquestions or [])]
        subs = [s for s in subs if s] or [question]
        subs_dropped = max(0, len(subs) - MAX_SUBQUESTIONS)
        subs = subs[:MAX_SUBQUESTIONS]
        max_sources = max(1, min(int(max_sources), 12))
        agent = ResearchAgent(store_path)
        item = agent.start(question, subs,
                           budget_sources=max_sources)
        rid = item["id"]
        searches, pinned, claims = [], [], []
        deadline_exceeded = False
        for index, sub in enumerate(subs):
            if time.monotonic() - started > deadline_seconds:
                deadline_exceeded = True
                searches.append({
                    "subquestion": sub, "attempts": [],
                    "found": 0,
                    "error": "deep research deadline exceeded; "
                             "subquestion not started"})
                break
            found = self.search(sub, limit=8)
            searches.append({"subquestion": sub,
                             "attempts": found["attempts"],
                             "found": len(found["results"])})
            for result in found["results"]:
                if time.monotonic() - started \
                        > deadline_seconds:
                    deadline_exceeded = True
                    break
                if len(pinned) >= max_sources:
                    break
                if any(p["url"] == result["url"] for p in pinned):
                    continue
                # Fallback-discovered pages are crawl-style
                # fetches: robots discipline applies before
                # safe_fetch, fail-closed (lane A item 3).
                if result["provider"].split(":")[0] in (
                        "firecrawl_keyless", "ddgs",
                        "searxng_user_instance") and not robots_allows(
                        result["url"], transport=self.transport,
                        fake_ip_consent=self.fake_ip_consent):
                    searches[-1].setdefault("fetch_errors", []) \
                        .append({"url": result["url"],
                                 "error": "robots.txt disallows "
                                          "or is unverifiable; "
                                          "fallback fetch refused"})
                    continue
                try:
                    page = safe_fetch(
                        result["url"], timeout=self.timeout,
                        _transport=self.transport,
                        fake_ip_consent=self.fake_ip_consent)
                except Exception as exc:
                    searches[-1].setdefault("fetch_errors", []) \
                        .append({"url": result["url"],
                                 "error": _clean(exc, 160)})
                    continue
                if page["status"] != 200:
                    continue
                lines = extract_text_lines(
                    page["text"], page.get("content_type", ""))
                if not lines:
                    continue
                source_text = "\n".join(lines)
                ref = result["url"]
                agent.add_source(rid, ref, source_text,
                                 retrieved_via="keyless-web:"
                                               + result["provider"])
                digest = hashlib.sha256(
                    source_text.encode()).hexdigest()
                pinned.append({"url": ref,
                               "title": result["title"],
                               "provider": result["provider"],
                               "source_sha256": digest,
                               "lines": len(lines)})
                # Extractive claim: the most query-relevant
                # verbatim line, cited to the pinned source.
                terms = {t for t in re.findall(r"[a-z0-9]{4,}",
                                               sub.lower())}
                def line_score(line):
                    low = line.lower()
                    hits = sum(1 for term in terms if term in low)
                    return (hits, 1 if len(line) >= 80 else 0,
                            min(len(line), 600))

                best = max(lines, key=line_score)
                if terms and line_score(best)[0] < min(
                        2, len(terms)):
                    continue
                # Fetched web text is pinned evidence, never a
                # trusted source: the claim is extractive and
                # cited_untrusted, quote checked verbatim
                # against the fetched lines here.  It does not
                # enter ResearchAgent.add_claim, whose verified
                # status requires a human-registered trusted
                # source -- a fetched page cannot bless itself.
                quote = best[:500]
                assert quote in source_text
                claims.append({
                    "text": quote, "status": "cited_untrusted",
                    "subquestion_index": index,
                    "citations": [{
                        "source_ref": ref,
                        "source_sha256": digest,
                        "quote": quote,
                        "quote_sha256": hashlib.sha256(
                            quote.encode()).hexdigest()}]})
        synthesis = agent.synthesis(rid)
        return {"question": question, "keyless": True,
                "cost_usd": 0, "research_id": rid,
                "searches": searches, "sources": pinned,
                "claims": claims, "synthesis": synthesis,
                "subquestions_dropped_over_cap": subs_dropped,
                "deadline_seconds": deadline_seconds,
                "deadline_exceeded": deadline_exceeded,
                "audit_ok": agent.verify_audit(),
                "label": "extractive cited synthesis; page "
                         "content is untrusted data; gaps stay "
                         "gaps, never filled"}

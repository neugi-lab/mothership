"""Update checker: one owner for release detection.

Checks the latest stable GitHub release of neugi-lab/mothership.
No user/machine identifier is sent; ETag caching keeps the hourly
check cheap, and any network failure is quiet (last cache wins).
Detection only: downloading/installing stays with the installer
and its approval flow, never a silent side effect of a check.
"""
import json
import re
import threading
import time
import urllib.error
import urllib.request

from mothership_http_transport import (
    credential_opener, read_capped)

RELEASES_URL = ("https://api.github.com/repos/neugi-lab/"
                "mothership/releases/latest")
RELEASE_PAGE_PREFIX = ("https://github.com/neugi-lab/mothership/"
                       "releases/")
CHECK_INTERVAL_SECONDS = 3600
_SEMVER = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")


def parse_semver(text):
    match = _SEMVER.match(str(text or "").strip())
    if not match:
        return None
    return tuple(int(part) for part in match.groups())


def _fetch(etag):
    headers = {"Accept": "application/vnd.github+json",
               "User-Agent": "neugi-mothership-update-check"}
    if etag:
        headers["If-None-Match"] = etag
    request = urllib.request.Request(RELEASES_URL,
                                     headers=headers)
    try:
        # One transport owner: DNS-pinned, proxy env ignored,
        # redirects refused (api.github.com answers directly;
        # a redirect is a quiet failure, cache wins), body
        # read capped fail-closed.
        opener = credential_opener()
        with opener.open(request, timeout=5) as resp:
            return (resp.status, resp.headers.get("ETag"),
                    json.loads(read_capped(
                        resp, 262144).decode("utf-8")))
    except urllib.error.HTTPError as exc:
        if exc.code == 304:
            return 304, etag, None
        raise


class UpdateChecker:
    """Cached, thread-safe latest-release detection."""

    def __init__(self, fetch=None, clock=time.time):
        self._fetch = fetch or _fetch
        self._clock = clock
        self._lock = threading.Lock()
        self._etag = None
        self._latest = None       # (version_tuple, "x.y.z", url)
        self._checked_at = None   # epoch of last successful check

    def status(self, current_version, *, enabled=True,
               force=False):
        """Return update state for ``current_version``.

        Auto checks respect ``enabled`` and the hourly cache;
        a manual check (``force``) always runs, even when the
        auto-check setting is off. Failures never raise and
        never flip a known-available update back to hidden.
        """
        current = parse_semver(current_version)
        now = self._clock()
        with self._lock:
            fresh = (self._checked_at is not None and
                     now - self._checked_at <
                     CHECK_INTERVAL_SECONDS)
            if force or (enabled and not fresh):
                self._check_locked(now)
            latest, checked = self._latest, self._checked_at
        available = bool(
            current and latest and latest[0] > current)
        return {
            "current_version": str(current_version),
            "latest_version": latest[1] if latest else None,
            "update_available": available,
            "release_url": latest[2] if available else None,
            "checked_at": checked,
            "auto_check": bool(enabled),
        }

    def _check_locked(self, now):
        try:
            code, etag, payload = self._fetch(self._etag)
        except Exception:
            return  # quiet: keep cache, retry next interval
        if code == 304:
            self._checked_at = now
            return
        if code != 200 or not isinstance(payload, dict):
            return
        if payload.get("draft") or payload.get("prerelease"):
            self._checked_at = now
            return
        version = parse_semver(payload.get("tag_name"))
        url = str(payload.get("html_url") or "")
        if not version or not url.startswith(RELEASE_PAGE_PREFIX):
            return
        self._etag = etag
        self._latest = (version,
                        ".".join(str(p) for p in version), url)
        self._checked_at = now

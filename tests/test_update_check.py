"""Update checker: detection only, quiet failures, hourly cache."""
import io
import json
import unittest
import urllib.error
from unittest import mock

from mothership_app import update_check
from mothership_app.update_check import UpdateChecker, parse_semver

URL = ("https://github.com/neugi-lab/mothership/releases/"
       "tag/v0.10.17")


def payload(tag="v0.10.17", **over):
    data = {"tag_name": tag, "html_url": URL,
            "draft": False, "prerelease": False}
    data.update(over)
    return data


class UpdateCheckTests(unittest.TestCase):
    def checker(self, results, clock=None):
        calls = []

        def fetch(etag):
            calls.append(etag)
            result = results[min(len(calls) - 1,
                                 len(results) - 1)]
            if isinstance(result, Exception):
                raise result
            return result

        now = [1000.0]
        return (UpdateChecker(fetch=fetch,
                              clock=lambda: now[0]),
                calls, now)

    def test_semver_parse(self):
        self.assertEqual(parse_semver("v1.2.3"), (1, 2, 3))
        self.assertIsNone(parse_semver("v1.2"))
        self.assertIsNone(parse_semver("nightly"))

    def test_newer_stable_shows_arrow(self):
        checker, _, _ = self.checker([(200, "e1", payload())])
        status = checker.status("0.10.15")
        self.assertTrue(status["update_available"])
        self.assertEqual(status["latest_version"], "0.10.17")
        self.assertEqual(status["release_url"], URL)

    def test_same_or_older_hidden(self):
        checker, _, _ = self.checker(
            [(200, "e1", payload("v0.10.15"))])
        self.assertFalse(
            checker.status("0.10.15")["update_available"])

    def test_prerelease_ignored(self):
        checker, _, _ = self.checker(
            [(200, "e1", payload(prerelease=True))])
        self.assertFalse(
            checker.status("0.10.15")["update_available"])

    def test_hourly_cache_and_manual_force(self):
        checker, calls, now = self.checker(
            [(200, "e1", payload()), (304, "e1", None)])
        checker.status("0.10.15")
        checker.status("0.10.15")          # cached, no fetch
        self.assertEqual(len(calls), 1)
        now[0] += 3601
        checker.status("0.10.15")          # hourly recheck
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[1], "e1")   # ETag sent
        checker.status("0.10.15", force=True)
        self.assertEqual(len(calls), 3)

    def test_auto_off_manual_still_checks(self):
        checker, calls, _ = self.checker([(200, "e1", payload())])
        status = checker.status("0.10.15", enabled=False)
        self.assertEqual(len(calls), 0)
        self.assertFalse(status["update_available"])
        status = checker.status("0.10.15", enabled=False,
                                force=True)
        self.assertTrue(status["update_available"])

    def test_network_failure_quiet_keeps_cache(self):
        checker, _, now = self.checker(
            [(200, "e1", payload()), OSError("down")])
        self.assertTrue(
            checker.status("0.10.15")["update_available"])
        now[0] += 3601
        self.assertTrue(
            checker.status("0.10.15")["update_available"])

    def test_foreign_url_rejected(self):
        checker, _, _ = self.checker(
            [(200, "e1", payload(html_url="https://evil.example/x"))])
        self.assertFalse(
            checker.status("0.10.15")["update_available"])


    def test_fetch_routes_through_transport_owner(self):
        # _fetch must open via credential_opener (pinned owner),
        # send the ETag, cap-read the body, and map 304 quietly.
        seen = {}

        class Resp(io.BytesIO):
            status = 200
            headers = {"ETag": "e9"}

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

        class Opener:
            def open(self, request, timeout=None):
                seen["url"] = request.full_url
                seen["etag"] = request.headers.get(
                    "If-none-match")
                seen["timeout"] = timeout
                return Resp(json.dumps(payload()).encode())

        with mock.patch.object(
                update_check, "credential_opener",
                return_value=Opener()):
            code, etag, data = update_check._fetch("e1")
        self.assertEqual((code, etag), (200, "e9"))
        self.assertEqual(data["tag_name"], "v0.10.17")
        self.assertEqual(seen["url"],
                         update_check.RELEASES_URL)
        self.assertEqual(seen["etag"], "e1")
        self.assertEqual(seen["timeout"], 5)

        class NotModified:
            def open(self, request, timeout=None):
                raise urllib.error.HTTPError(
                    request.full_url, 304, "not modified",
                    {}, None)

        with mock.patch.object(
                update_check, "credential_opener",
                return_value=NotModified()):
            self.assertEqual(update_check._fetch("e1"),
                             (304, "e1", None))


if __name__ == "__main__":
    unittest.main()

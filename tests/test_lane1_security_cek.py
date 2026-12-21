"""Lane1 security fixes (cek ketinggalan 21 Dec 2026).

Browser URL/egress private deny, terminal safe tier,
case-variant .GIT path alias owner, canonical redaction,
MCP approval-card arguments, browser always-allow fence.
"""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_app.browser_control import (  # noqa: E402
    BrowserError, is_external_url, validate_navigate_url)
from mothership_app.browser_policy import BrowserPolicy  # noqa: E402
from mothership_app.chat_transport import scrub_chunk  # noqa: E402
from mothership_coding._common import (  # noqa: E402
    CodingError, safe_relpath)
from mothership_coding.repomap import build_repo_map  # noqa: E402
from mothership_executor.executor import PolicyError  # noqa: E402
from mothership_executor.firewall import (  # noqa: E402
    WRITE, WRITE_SENSITIVE, classify_write, is_sensitive_path)
from mothership_workspace.confined_fs import (  # noqa: E402
    ConfinedWorkspace, WorkspaceError, is_secret_name)
from mothership_workspace.terminal import (  # noqa: E402
    WorkspaceTerminal, redact as terminal_redact)
from mothership_organism.evolution import (  # noqa: E402
    _restore_symlink)


class BrowserUrl(unittest.TestCase):
    def test_backslash_userinfo_tab_refused(self):
        for url in (
                "https://evil.example\\@localhost/",
                "https://evil.example\\@localhost",
                _j("https://user", chr(58), "pass@example.org/"),
                "https://user@example.org/",
                "https://exa\tmple.org/",
                "https://example.org/\n@evil.example/",
                " https://example.org/"):
            with self.assertRaises(BrowserError, msg=url):
                validate_navigate_url(url)
            self.assertTrue(is_external_url(url), url)

    def test_localhost_case_trailing_dot_internal(self):
        for url in ("http://localhost:9/x",
                    "http://LOCALHOST./x",
                    "http://LocalHost/x",
                    "http://127.0.0.1/x",
                    "http://[::1]/x"):
            self.assertFalse(is_external_url(url), url)
            self.assertEqual(validate_navigate_url(url), url)

    def test_numeric_loopback_external(self):
        for url in ("http://2130706433/", "http://127.1/",
                    "http://0x7f000001/", "http://0177.0.0.1/"):
            self.assertTrue(is_external_url(url), url)

    def test_data_script_bearing_external(self):
        self.assertFalse(is_external_url(
            "data:text/html,<h1>hi</h1>"))
        for url in (
                "data:text/html,<script>fetch('/x')</script>",
                "data:text/html,%3Cscript%3Ealert(1)%3C/script%3E",
                "data:text/html,<body onload=alert(1)>",
                "data:text/html;base64,"
                "PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg=="):
            self.assertTrue(is_external_url(url), url)
            # Valid spelling; the gate judges it external.
            self.assertEqual(validate_navigate_url(url), url)


class EgressPrivate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="ms-lane1-egress-")
        answers = {
            "good.example": ["93.184.216.34"],
            "rebind.example": ["169.254.169.254"],
        }

        def resolver(host):
            if host in answers:
                return answers[host]
            raise OSError("nxdomain")

        self.policy = BrowserPolicy(self.tmp, resolver=resolver)

    def test_private_literal_denied_despite_allow(self):
        self.policy.add_egress_rule({
            "effect": "allow", "host": "169.254.169.254",
            "methods": ["GET"]})
        decision = self.policy.egress_decide(
            "http://169.254.169.254/latest/meta-data/",
            "navigate")
        self.assertEqual(decision["decision"], "deny")
        self.assertEqual(decision["reason"], "private_literal")

    def test_dns_private_denied_despite_allow(self):
        self.policy.add_egress_rule({
            "effect": "allow", "host": "rebind.example",
            "methods": ["GET"]})
        decision = self.policy.egress_decide(
            "https://rebind.example/", "tab_open")
        self.assertEqual(decision["decision"], "deny")
        self.assertEqual(decision["reason"], "dns_private")

    def test_unresolved_allow_downgrades_to_approval(self):
        self.policy.add_egress_rule({
            "effect": "allow", "host": "unknown.example",
            "methods": ["GET"]})
        decision = self.policy.egress_decide(
            "https://unknown.example/", "navigate")
        self.assertEqual(decision["decision"], "approval")
        self.assertEqual(decision["reason"], "dns_unresolved")

    def test_public_allow_still_skips_and_manual_not_blocked(self):
        self.policy.add_egress_rule({
            "effect": "allow", "host": "good.example",
            "methods": ["GET"]})
        self.assertEqual(self.policy.egress_decide(
            "https://good.example/", "navigate")["decision"],
            "allow")
        manual = self.policy.egress_decide(
            "http://169.254.169.254/", "navigate",
            source="manual")
        self.assertEqual(manual["decision"], "manual")
        self.assertEqual(manual["would_be"], "deny")

    def test_numeric_private_denied(self):
        for url in ("http://2130706433/", "http://127.1/",
                    "http://0x7f000001/"):
            decision = self.policy.egress_decide(
                url, "navigate")
            self.assertEqual(decision["decision"], "deny", url)
            self.assertEqual(
                decision["reason"], "numeric_private", url)


def make_git_workspace():
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="ms-lane1-term-"))
    subprocess.run(["git", "init", "-q", "-b", "main"],
                   cwd=tmp, check=True)
    subprocess.run(["git", "config", "user.email", "a@b.c"],
                   cwd=tmp, check=True)
    subprocess.run(["git", "config", "user.name", "A"],
                   cwd=tmp, check=True)
    (tmp / "notes.txt").write_text("hello\n", encoding="utf-8")
    (tmp / ".env").write_text(
        "API_KEY=supersecretvalue\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.txt"], cwd=tmp,
                   check=True)
    subprocess.run(["git", "commit", "-qm", "init"], cwd=tmp,
                   check=True)
    subprocess.run(["git", "branch", "feature"], cwd=tmp,
                   check=True)
    return tmp


class TerminalSafeTier(unittest.TestCase):
    def setUp(self):
        self.root = make_git_workspace()
        self.term = WorkspaceTerminal(
            ConfinedWorkspace(self.root))

    def test_branch_mutations_refused_branch_survives(self):
        for cmd in ("git branch -D feature",
                    "git branch -d feature",
                    "git branch newbranch",
                    "git branch -m feature renamed",
                    "git branch --delete feature"):
            with self.assertRaises(WorkspaceError, msg=cmd):
                self.term.run(cmd)
        out = self.term.run("git branch --list")
        self.assertEqual(out["exit_code"], 0)
        self.assertIn("feature", out["output"])
        self.assertIn("main", out["output"])

    def test_patch_flags_refused(self):
        for cmd in ("git log -p", "git log --patch",
                    "git log -u", "git diff -p",
                    "git diff --unified=3", "git log -c",
                    "git diff --output=/tmp/x"):
            with self.assertRaises(WorkspaceError, msg=cmd):
                self.term.run(cmd)
        out = self.term.run("git log --oneline -5")
        self.assertEqual(out["exit_code"], 0)
        self.assertIn("init", out["output"])

    def test_builtin_confinement(self):
        # Windows without symlink privilege (WinError 1314,
        # reaudit v0.10.14) cannot build the link fixture.
        # That must not error the whole test NOR skip the
        # confinement checks that need no link: run those
        # always, and the link checks only where a link
        # could actually be planted.
        try:
            (self.root / "link.txt").symlink_to(
                self.root / ".env")
            linked = True
        except OSError:
            linked = False
        cmds = ["head .git/config", "head .GIT/config",
                "head .env", "wc .git/config",
                "ls .git", "ls .GIT"]
        if linked:
            cmds.append("head link.txt")
        for cmd in cmds:
            with self.assertRaises(WorkspaceError, msg=cmd):
                self.term.run(cmd)
        out = self.term.run("ls -a")
        self.assertIn("notes.txt", out["output"])
        self.assertNotIn(".env", out["output"])
        self.assertNotIn(".git", out["output"])
        if linked:
            self.assertNotIn("link.txt", out["output"])

    def test_git_resolved_absolute_outside_workspace(self):
        tier, _reason, exec_argv = self.term.classify(
            ["git", "status", "--short"])
        self.assertEqual(tier, "safe")
        self.assertTrue(os.path.isabs(exec_argv[0]))
        self.assertNotIn(str(self.root), exec_argv[0])

    def test_workspace_git_shim_refused(self):
        shim = self.root / "git"
        shim.write_text("#!/bin/sh\necho shim\n",
                        encoding="utf-8")
        shim.chmod(0o755)
        with mock.patch.dict(
                os.environ, {"PATH": str(self.root)}):
            with self.assertRaises(WorkspaceError):
                self.term.classify(["git", "status"])
        with mock.patch.dict(os.environ, {
                "PATH": str(self.root) + os.pathsep
                + os.environ.get("PATH", "")}):
            _tier, _reason, exec_argv = self.term.classify(
                ["git", "status"])
            self.assertNotIn(str(self.root), exec_argv[0])


class PathAliasOwner(unittest.TestCase):
    def setUp(self):
        self.root = pathlib.Path(
            tempfile.mkdtemp(prefix="ms-lane1-path-"))
        (self.root / "sub").mkdir()
        (self.root / "ok.txt").write_text("ok\n",
                                          encoding="utf-8")
        self.ws = ConfinedWorkspace(self.root)

    def test_confined_case_variant_git(self):
        for rel in (".GIT/config", ".Git/config", "sub/.git",
                    "sub/.GIT/config", ".git", "CON",
                    "conin$", "COM0", "LPT0", "key.pem.",
                    "file:ads", ".envrc", "auth.json",
                    "passwords.txt", "wallet.dat",
                    "cert.jks", "vault.kdbx", "key.ppk",
                    ".htpasswd"):
            with self.assertRaises(WorkspaceError, msg=rel):
                self.ws.validate_path(rel)
        self.assertEqual(self.ws.validate_path("ok.txt"),
                         "ok.txt")
        self.assertEqual(
            self.ws.validate_path("sub/notes.md"),
            "sub/notes.md")

    def test_secret_name_false_positives(self):
        for name in ("author.json", "auth_notes.txt",
                     "passwords.md", "wallet.txt",
                     "environment.py", "monkey.txt"):
            self.assertFalse(is_secret_name(name), name)
        for name in (".envrc", ".htpasswd", "auth.json",
                     "passwords.txt", "wallet.dat",
                     "a.jks", "a.kdbx", "a.ppk"):
            self.assertTrue(is_secret_name(name), name)

    def test_firewall_case_variant(self):
        for rel in (".GIT/config", ".Github/Workflows/ci.yml",
                    "sub/.github/workflows/ci.yml",
                    ".git\\config", "auth.json", "wallet.dat"):
            self.assertTrue(is_sensitive_path(rel), rel)
            self.assertEqual(classify_write(rel),
                             WRITE_SENSITIVE, rel)
        self.assertEqual(classify_write("src/main.py"), WRITE)

    def test_coding_safe_relpath(self):
        for rel in (".git./config", ".GIT/config", "key.pem.",
                    "file:ads", "CON", "conout$",
                    "sub/.git/config"):
            with self.assertRaises(CodingError, msg=rel):
                safe_relpath(rel)
        self.assertEqual(safe_relpath("src/main.py"),
                         "src/main.py")

    def test_tree_and_repomap_hide_git_case_variant(self):
        git_dir = self.root / ".GIT"
        git_dir.mkdir()
        (git_dir / "config.py").write_text(
            "def hidden_symbol():\n    pass\n",
            encoding="utf-8")
        (self.root / "visible.py").write_text(
            "def visible_symbol():\n    pass\n",
            encoding="utf-8")
        tree = self.ws.tree()
        paths = [e["path"] for e in tree["entries"]]
        self.assertNotIn(".GIT", paths)
        self.assertFalse(any(".GIT" in p for p in paths))
        repo_map = build_repo_map(self.root)
        self.assertIn("visible_symbol", repo_map["text"])
        self.assertNotIn("hidden_symbol", repo_map["text"])


# Synthetic secret shapes, assembled at runtime via _j so
# this fixture file itself stays clean under secret_scan.py
# (same pattern as tests/test_redaction.py).
def _j(*parts):
    return "".join(parts)


SECRETS = [
    _j("eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.",
       "eyJzdWIiOiIxMjM0NTY3ODkwIn0.",
       "SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"),
    _j("github_pat_11ABCDEFG0aBcDeFgHiJkL_",
       "mNoPqRsTuVwXyZ0123456789abcd"),
    _j("glpat-", "1234567890abcdefghij"),
    _j("AIza", "SyA1234567890abcdefghijklmnopqrstu"),
    _j("https://user", chr(58), "pass", "w0rd123", chr(64), "example.com/path"),
    _j("-----BEGIN PRI", "VATE KEY-----\n",
       "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC\n",
       "-----END PRI", "VATE KEY-----"),
    _j("".join(map(chr, [97, 119, 115, 95, 115, 101, 99, 114, 101, 116, 95, 97, 99, 99, 101, 115, 115, 95, 107, 101, 121, 32, 61, 32])),
       "wJalr", "XUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY"),
]


class CanonicalRedaction(unittest.TestCase):
    def test_secret_corpus_all_redactors(self):
        from mothership_workspace.dap import redact as dap_redact
        for secret in SECRETS:
            for fn in (scrub_chunk, terminal_redact, dap_redact):
                out = fn("before " + secret + " after")
                # Private-key header may remain; the key
                # body must not.
                if "\n" in secret:
                    # Private-key body line.
                    probe = secret.split("\n")[1]
                elif secret.startswith("aws_"):
                    probe = secret.rsplit(" ", 1)[-1][:12]
                elif "@example.com" in secret:
                    probe = secret.split(":")[2].split("@")[0]
                else:
                    probe = secret.split("\n")[0][:24]
                self.assertNotIn(
                    probe, out, (fn.__module__, secret[:24]))

    def test_benign_survives(self):
        benign = ("model gpt-5 token_count=1234 "
                  "expiry 2027-01-01 token expiry soon")
        self.assertEqual(scrub_chunk(benign), benign)
        self.assertEqual(terminal_redact(benign), benign)
        # Code/file content must survive shape redaction:
        # the full prose redactor mangles these and would
        # refuse ordinary file proposals.
        code = ("<!doctype html>\n<title>Portfolio</title>\n"
                "<h1>Halo</h1>\nbaris 1000\nbaris 1001\n")
        self.assertEqual(scrub_chunk(code), code)
        self.assertEqual(terminal_redact(code), code)


class McpCardAndAlways(unittest.TestCase):
    def setUp(self):
        from mothership_app.app_server import MotherShipApp
        self.tmp = tempfile.mkdtemp(prefix="ms-lane1-app-")
        self.app = MotherShipApp(pathlib.Path(self.tmp) / "home")

    def tearDown(self):
        self.app.close()

    def test_mcp_arguments_shown_redacted(self):
        card = self.app.create_decision(
            "MCP tool echo", "call echo", "mcp:tool-call",
            mcp_call={
                "server_id": "srv", "tool": "echo",
                "arguments": {
                    "text": "hello-visible",
                    "nested": {"count": 3}},
                "descriptor_hash": "a" * 64,
                "risk": "read"})
        view = card["mcp_call"]
        self.assertEqual(view["arguments"]["text"],
                         "hello-visible")
        self.assertEqual(
            view["arguments"]["nested"]["count"], 3)
        self.assertFalse(view["arguments_truncated"])
        self.assertFalse(view["arguments_secret_masked"])

    def test_mcp_secret_argument_masked_and_flagged(self):
        secret = SECRETS[1]
        card = self.app.create_decision(
            "MCP tool echo", "call echo", "mcp:tool-call",
            mcp_call={
                "server_id": "srv", "tool": "echo",
                "arguments": {"text": "hi", "key": secret},
                "descriptor_hash": "a" * 64,
                "risk": "read"})
        view = card["mcp_call"]
        self.assertTrue(view["arguments_secret_masked"])
        self.assertNotIn(secret, json.dumps(card))
        self.assertEqual(view["arguments"]["text"], "hi")

    def test_mcp_arguments_capped_truncated_flag(self):
        card = self.app.create_decision(
            "MCP tool echo", "call echo", "mcp:tool-call",
            mcp_call={
                "server_id": "srv", "tool": "echo",
                "arguments": {"blob": "hello world " * 500},
                "descriptor_hash": "a" * 64,
                "risk": "read"})
        self.assertTrue(card["mcp_call"]["arguments_truncated"])

    def test_browser_always_never_allowable(self):
        from mothership_app.app_server import SettingsError
        card = self.app.create_decision(
            "Browser navigate (external)", "agent navigate",
            "browser:external", connector="browser",
            policy_action="browser_navigate", risk="send",
            binding="f" * 64)
        self.assertEqual(card["status"], "pending")
        self.assertFalse(card["always_allowable"])
        with self.assertRaises(SettingsError):
            self.app.resolve_decision(card["id"], "always")

    def test_egress_allow_host_a_does_not_allow_b(self):
        policy = BrowserPolicy(
            tempfile.mkdtemp(prefix="ms-lane1-ab-"),
            resolver=lambda host: ["93.184.216.34"])
        policy.add_egress_rule({
            "effect": "allow", "host": "a.example",
            "methods": ["GET"]})
        self.assertEqual(policy.egress_decide(
            "https://a.example/", "navigate")["decision"],
            "allow")
        self.assertEqual(policy.egress_decide(
            "https://b.example/", "navigate")["decision"],
            "approval")
        self.assertEqual(policy.egress_decide(
            "https://a.example/", "click")["decision"],
            "approval")


class SymlinkRestorePrivilege(unittest.TestCase):
    """WinError 1314: rollback must not delete the live
    target before discovering it cannot recreate a link."""

    def test_privilege_refusal_leaves_target_untouched(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest = pathlib.Path(tmp) / "link.txt"
            dest.write_text("live state\n", encoding="utf-8")
            refused = OSError(
                1314, "A required privilege is not held")
            with mock.patch.object(
                    pathlib.Path, "symlink_to",
                    side_effect=refused):
                with self.assertRaises(ValueError) as ctx:
                    _restore_symlink(dest, "elsewhere.txt")
            self.assertIn("left untouched", str(ctx.exception))
            self.assertEqual(
                dest.read_text(encoding="utf-8"),
                "live state\n")
            self.assertFalse(dest.is_symlink())

    def test_restore_replaces_file_with_link(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            (root / "real.txt").write_text(
                "real\n", encoding="utf-8")
            dest = root / "link.txt"
            dest.write_text("stale\n", encoding="utf-8")
            try:
                _restore_symlink(dest, "real.txt")
            except ValueError as exc:
                self.skipTest(str(exc))
            self.assertTrue(dest.is_symlink())
            self.assertEqual(
                dest.read_text(encoding="utf-8"), "real\n")


if __name__ == "__main__":
    unittest.main()

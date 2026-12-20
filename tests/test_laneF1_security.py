"""Lane F1 core-security residuals (audit 20 Dec 2026).

Five classes, each with the regression that would have
caught the original: Win32 alias confinement bypass,
bwrap RLIMIT_NPROC clone order + argv0 prefix widening,
pre-body HTTP refusal drain + Expect 100-continue across
all three loopback handlers, stdio/launcher encoding, and
M4 DNS stage A resolve-and-block (not pinning). PARTIAL
until physical Windows/macOS reaudit.
"""
import json
import os
import pathlib
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_workspace.confined_fs import (  # noqa: E402
    ConfinedWorkspace, WorkspaceError, is_secret_name)
from mothership_executor import isolation  # noqa: E402
from mothership_executor.firewall import (  # noqa: E402
    WRITE_SENSITIVE, classify_write)
from mothership_app.browser_policy import BrowserPolicy  # noqa: E402


class AliasConfinement(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self.tmp.name)
        (self.root / "key.pem").write_text(
            "secret", encoding="utf-8")
        (self.root / "notes.md").write_text(
            "hi", encoding="utf-8")
        self.ws = ConfinedWorkspace(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_secret_name_canonical(self):
        for name in ("key.pem", "key.pem.", "key.pem ",
                     "vault.key.", "vault.key..",
                     "key.pem:ads", ".env.", ".env ",
                     "credentials.", "id_rsa."):
            self.assertTrue(is_secret_name(name), name)
        for name in ("notes.md", "archive.tar.gz",
                     "my notes.md", "monkey.txt",
                     "keyboard.md"):
            self.assertFalse(is_secret_name(name), name)

    def test_validate_path_refuses_alias_spellings(self):
        for path in ("key.pem.", "vault.key.", "vault.key ",
                     "key.pem:ads", ".git./config",
                     ".git /config", "../key.pem",
                     ".. /key.pem", ".../key.pem",
                     "dir. /file.txt", "CON", "nul.txt",
                     "com1.md", "notes.md.", "notes.md "):
            with self.assertRaises(WorkspaceError, msg=path):
                self.ws.validate_path(path)

    def test_legit_names_still_work(self):
        for path in ("notes.md", "archive.tar.gz",
                     "my notes.md", "dir.with.dots/file.txt",
                     ".hidden/file.txt", "a..b.txt",
                     "spaced dir/file name.md"):
            self.assertEqual(
                self.ws.validate_path(path), path)
        self.assertEqual(
            self.ws.read_file("notes.md")["text"], "hi")
        out = self.ws.write_file(
            "dir.with.dots/new file.md", "x",
            create_parents=True)
        self.assertTrue(out["created"])

    def test_read_write_alias_never_touches_secret(self):
        for path in ("key.pem.", "key.pem:ads"):
            with self.assertRaises(WorkspaceError):
                self.ws.read_file(path)
            with self.assertRaises(WorkspaceError):
                self.ws.write_file(path, "pwned")
        self.assertEqual(
            (self.root / "key.pem").read_text(
                encoding="utf-8"), "secret")

    def test_tree_hides_alias_dirs_and_secret_files(self):
        git = self.root / ".git."
        git.mkdir()
        (git / "config").write_text("x", encoding="utf-8")
        (self.root / "vault.key.").write_text(
            "x", encoding="utf-8")
        entries = {e["path"]: e
                   for e in self.ws.tree()["entries"]}
        self.assertNotIn(".git.", entries)
        self.assertNotIn(".git./config", entries)
        if os.name == "nt":
            # Win32 strips trailing dots on create, so the
            # alias names cannot exist on disk: what landed
            # is .git/ and vault.key, and both must still be
            # hidden / non-editable under their real names.
            self.assertNotIn(".git", entries)
            self.assertNotIn(".git/config", entries)
            self.assertFalse(entries["vault.key"]["editable"])
        else:
            self.assertFalse(entries["vault.key."]["editable"])
        self.assertFalse(entries["key.pem"]["editable"])
        self.assertTrue(entries["notes.md"]["editable"])

    def test_same_class_canonical_checks(self):
        self.assertEqual(classify_write("key.pem."),
                         WRITE_SENSITIVE)
        self.assertEqual(classify_write(".git./config"),
                         WRITE_SENSITIVE)
        import real_workflow
        self.assertTrue(real_workflow._is_secret_rel(
            ("key.pem.",)))
        self.assertTrue(real_workflow._is_secret_rel(
            (".git.", "config")))
        self.assertFalse(real_workflow._is_secret_rel(
            ("notes.md",)))


class PrefixWideningGuard(unittest.TestCase):
    def test_home_bin_refused(self):
        home = pathlib.Path.home()
        for argv in ([str(home / "bin" / "python")],
                     [str(home / "python")],
                     [str(pathlib.Path(
                         "/", "home", "someone", "bin",
                         "python"))],
                     [str(pathlib.Path(
                         "/", "Users", "someone", "bin",
                         "python"))],
                     # macOS firmlink shape of the home dir
                     # of another account (built from parts
                     # so secret_scan sees no home path).
                     [str(pathlib.Path(
                         "/", "System", "Volumes", "Data",
                         "home", "someone", "bin",
                         "python"))],
                     ["/bin/python"]):
            # /bin/python prefix is / (refused); home cases
            # refuse as home/ancestor.
            self.assertIsNotNone(
                isolation.argv0_prefix_refused(argv), argv)

    def test_venv_and_toolcache_allowed(self):
        home = pathlib.Path.home()
        self.assertIsNone(isolation.argv0_prefix_refused(
            [str(home / "proj" / ".venv" / "bin" / "python")]))
        self.assertIsNone(isolation.argv0_prefix_refused(
            ["/opt/hostedtoolcache/Python/3.12/x64/bin/python"]))
        self.assertIsNone(isolation.argv0_prefix_refused(
            ["python3"]))
        self.assertIsNone(isolation.argv0_prefix_refused(
            ["/usr/bin/python3"]))

    def test_explicit_bind_is_consent(self):
        home = pathlib.Path.home()
        argv = [str(home / "bin" / "python")]
        self.assertIsNone(isolation.argv0_prefix_refused(
            argv, extra_ro_binds=(str(home),)))

    def test_builders_refuse_home_prefix(self):
        home = pathlib.Path.home()
        argv = [str(home / "bin" / "python"), "-c", "pass"]
        with tempfile.TemporaryDirectory() as td:
            if shutil.which("bwrap"):
                with self.assertRaises(ValueError):
                    isolation.build_bwrap_argv(
                        argv, td, td, td, {})
            with self.assertRaises(ValueError):
                isolation.build_sandbox_profile(
                    argv, td, td, td)


@unittest.skipUnless(
    sys.platform.startswith("linux")
    and isolation.bwrap_available(),
    "bubblewrap unavailable on this host")
class BwrapNprocOrder(unittest.TestCase):
    def test_prlimit_inside_namespace(self):
        with tempfile.TemporaryDirectory() as td:
            wrapped = isolation.build_bwrap_argv(
                ["python3", "-c", "pass"], td, td, td,
                {"PATH": "/usr/bin:/bin"})
            if isolation.bwrap_nproc_enforced():
                self.assertIn("/usr/bin/prlimit", wrapped)
                self.assertIn(
                    f"--nproc={isolation.BWRAP_NPROC_LIMIT}",
                    wrapped)
                # prlimit wraps the command, after bwrap's
                # own "--" separator.
                self.assertLess(
                    wrapped.index("--"),
                    wrapped.index("/usr/bin/prlimit"))

    def test_run_with_busy_host_uid(self):
        # Regression: preexec RLIMIT_NPROC=256 before the
        # bwrap clone failed EAGAIN once the host uid held
        # >256 threads. Spawn that many here, then run code
        # through the real executor; the limit must read
        # back 256 inside the namespace (uid nobody).
        from mothership_executor import ExecPolicy, GitSandbox
        stop = threading.Event()
        threads = [threading.Thread(
            target=stop.wait, daemon=True)
            for _ in range(300)]
        for thread in threads:
            thread.start()
        try:
            with GitSandbox(
                    task_id="laneF1-nproc",
                    policy=ExecPolicy(
                        allow_code_execution=True)) as sb:
                result = sb.run([
                    "python3", "-c",
                    "import resource;"
                    "print(resource.getrlimit("
                    "resource.RLIMIT_NPROC))"])
            self.assertTrue(result.ok, result.to_dict())
            self.assertEqual(result.isolation, "bwrap")
            self.assertIn("(256, 256)", result.stdout)
        finally:
            stop.set()
            for thread in threads:
                thread.join(timeout=2)


def raw_exchange(port, head, body=b"", chunk=65536,
                 delay=0.0, read_timeout=10.0):
    """Send head+body (body in chunks), read to EOF.
    Returns (response_bytes, send_error_or_None)."""
    sock = socket.create_connection(("127.0.0.1", port),
                                    timeout=read_timeout)
    send_error = None
    try:
        sock.sendall(head)
        view = memoryview(body)
        while view:
            piece, view = view[:chunk], view[chunk:]
            sock.sendall(piece)
            if delay:
                time.sleep(delay)
    except OSError as exc:
        send_error = exc
    chunks = []
    try:
        while True:
            data = sock.recv(65536)
            if not data:
                break
            chunks.append(data)
    except OSError as exc:
        send_error = send_error or exc
    finally:
        sock.close()
    return b"".join(chunks), send_error


def head_bytes(method, path, port, headers):
    lines = [f"{method} {path} HTTP/1.1",
             f"Host: 127.0.0.1:{port}"]
    lines += [f"{k}: {v}" for k, v in headers.items()]
    return ("\r\n".join(lines) + "\r\n\r\n").encode()


class AppRefusalDrain(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from mothership_app.app_server import (
            MotherShipApp, make_server)
        cls.tmp = tempfile.mkdtemp(prefix="ms-laneF1-app-")
        cls.app = MotherShipApp(
            pathlib.Path(cls.tmp) / "home")
        cls.server = make_server(cls.app, port=0)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(
            target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.app.close()
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def test_guard_refusal_drains_large_body(self):
        body = b"x" * (2 * 1024 * 1024)
        head = head_bytes("POST", "/api/persona", self.port, {
            "Origin": "http://evil.example",
            "Content-Type": "application/json",
            "Content-Length": str(len(body))})
        response, error = raw_exchange(
            self.port, head, body, delay=0.001)
        self.assertIsNone(error)
        self.assertIn(b"403", response.split(b"\r\n")[0])
        self.assertIn(b"bad origin", response)

    def test_bad_content_length_drains(self):
        body = b"y" * (512 * 1024)
        head = head_bytes("POST", "/api/persona", self.port, {
            "X-Neugi-Token": self.app.token,
            "Content-Type": "application/json",
            "Content-Length": "5_0"})
        response, error = raw_exchange(self.port, head, body)
        self.assertIsNone(error)
        self.assertIn(b"400", response.split(b"\r\n")[0])
        self.assertIn(b"bad length", response)

    def test_duplicate_and_chunked_refusals_drain(self):
        body = b"z" * (256 * 1024)
        dup = (f"POST /api/persona HTTP/1.1\r\n"
               f"Host: 127.0.0.1:{self.port}\r\n"
               f"Content-Length: {len(body)}\r\n"
               f"Content-Length: {len(body)}\r\n\r\n").encode()
        response, error = raw_exchange(self.port, dup, body)
        self.assertIsNone(error)
        self.assertIn(b"duplicate header", response)
        chunked_body = (b"%x\r\n" % len(body)) + body + \
            b"\r\n0\r\n\r\n"
        head = head_bytes("POST", "/api/persona", self.port, {
            "Transfer-Encoding": "chunked",
            "Content-Type": "application/json"})
        response, error = raw_exchange(
            self.port, head, chunked_body)
        self.assertIsNone(error)
        self.assertIn(b"transfer encoding refused", response)

    def test_expect_100_refused_without_inviting_body(self):
        head = head_bytes("POST", "/api/persona", self.port, {
            "Content-Type": "application/json",
            "Content-Length": str(2 * 1024 * 1024),
            "Expect": "100-continue"})
        started = time.monotonic()
        response, error = raw_exchange(self.port, head)
        self.assertIsNone(error)
        self.assertLess(time.monotonic() - started, 5)
        self.assertIn(b"401", response.split(b"\r\n")[0])
        self.assertNotIn(b"100 Continue", response)

    def test_expect_100_sent_after_acceptance(self):
        payload = b"{}"
        head = head_bytes(
            "POST", "/api/proactive/tick", self.port, {
                "X-Neugi-Token": self.app.token,
                "Content-Type": "application/json",
                "Content-Length": str(len(payload)),
                "Expect": "100-continue"})
        sock = socket.create_connection(
            ("127.0.0.1", self.port), timeout=10)
        try:
            sock.sendall(head)
            interim = sock.recv(4096)
            self.assertIn(b"100", interim.split(b"\r\n")[0])
            sock.sendall(payload)
            chunks = []
            while True:
                data = sock.recv(65536)
                if not data:
                    break
                chunks.append(data)
            self.assertIn(b"200",
                          b"".join(chunks).split(b"\r\n")[0])
        finally:
            sock.close()


class WebhookMcpRefusalDrain(unittest.TestCase):
    def test_webhook_413_and_404_drain(self):
        from mothership_connectors.webhook_receiver import (
            WebhookReceiver)
        from mothership_gateway.gateway import ChannelGateway
        with tempfile.TemporaryDirectory() as td:
            gateway = ChannelGateway(pathlib.Path(td), {})
            receiver = WebhookReceiver(
                gateway, {"telegram": "test-secret"})
            receiver.start()
            try:
                body = b"x" * (2 * 1024 * 1024)
                head = head_bytes(
                    "POST", "/webhook/telegram",
                    receiver.port, {
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body))})
                response, error = raw_exchange(
                    receiver.port, head, body, delay=0.001)
                self.assertIsNone(error)
                self.assertIn(b"413",
                              response.split(b"\r\n")[0])
                head = head_bytes(
                    "POST", "/nope", receiver.port, {
                        "Content-Type": "application/json",
                        "Content-Length": str(len(body))})
                response, error = raw_exchange(
                    receiver.port, head, body)
                self.assertIsNone(error)
                self.assertIn(b"404",
                              response.split(b"\r\n")[0])
                # Expect: refusal before body invited.
                head = head_bytes(
                    "POST", "/webhook/telegram",
                    receiver.port, {
                        "Content-Type": "text/plain",
                        "Content-Length": str(len(body)),
                        "Expect": "100-continue"})
                response, error = raw_exchange(
                    receiver.port, head)
                self.assertIsNone(error)
                self.assertIn(b"415",
                              response.split(b"\r\n")[0])
                self.assertNotIn(b"100 Continue", response)
            finally:
                receiver.stop()

    def test_mcp_401_413_drain_and_expect(self):
        from mothership_mcp.server import McpServer
        server = McpServer("laneF1").serve_http(
            port=0, auth_token="test-token")
        port = server.server_address[1]
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        try:
            body = b"x" * (1024 * 1024)
            head = head_bytes("POST", "/mcp", port, {
                "Content-Type": "application/json",
                "Content-Length": str(len(body))})
            response, error = raw_exchange(
                port, head, body, delay=0.001)
            self.assertIsNone(error)
            self.assertIn(b"401", response.split(b"\r\n")[0])
            self.assertIn(b"WWW-Authenticate", response)
            big = b"y" * (2 * 1024 * 1024)
            head = head_bytes("POST", "/mcp", port, {
                "Authorization": "Bearer test-token",
                "Content-Type": "application/json",
                "Content-Length": str(len(big))})
            response, error = raw_exchange(port, head, big)
            self.assertIsNone(error)
            self.assertIn(b"413", response.split(b"\r\n")[0])
            head = head_bytes("POST", "/mcp", port, {
                "Content-Type": "application/json",
                "Content-Length": str(len(big)),
                "Expect": "100-continue"})
            response, error = raw_exchange(port, head)
            self.assertIsNone(error)
            self.assertIn(b"401", response.split(b"\r\n")[0])
            self.assertNotIn(b"100 Continue", response)
        finally:
            server.shutdown()
            server.server_close()


class StdioEncoding(unittest.TestCase):
    def test_every_launcher_sets_pythonutf8(self):
        for name in ("install.ps1", "get.ps1", "doctor.ps1",
                     "rollback.ps1", "uninstall.ps1",
                     "install.bat", "doctor.bat",
                     "rollback.bat", "uninstall.bat",
                     "install.sh", "doctor.sh", "get.sh",
                     "rollback.sh", "uninstall.sh"):
            text = (ROOT / name).read_text(
                encoding="utf-8", errors="replace")
            self.assertIn("PYTHONUTF8", text, name)

    def test_entries_reconfigure_stdio(self):
        for name in ("neugi_cli.py", "mothership_desktop.py",
                     "installer.py"):
            text = (ROOT / name).read_text(encoding="utf-8")
            self.assertIn("reconfigure(encoding=\"utf-8\"",
                          text, name)
            self.assertIn("errors=\"replace\"", text, name)

    def test_cyrillic_print_under_cp1252_stdio(self):
        code = (
            "import neugi_cli, mothership_desktop, installer\n"
            "for mod in (neugi_cli, mothership_desktop,"
            " installer):\n"
            "    mod._reconfigure_stdio_utf8()\n"
            "print('\\u0444\\u0430\\u0439\\u043b-\\u0455.txt')\n")
        env = dict(os.environ,
                   PYTHONIOENCODING="cp1252:strict",
                   PYTHONUTF8="0",
                   PYTHONDONTWRITEBYTECODE="1")
        proc = subprocess.run(
            [sys.executable, "-c", code], cwd=ROOT, env=env,
            capture_output=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("файл-ѕ.txt".encode("utf-8"),
                      proc.stdout)


class DnsResolveAndBlock(unittest.TestCase):
    def make_policy(self, answers, calls=None):
        tmp = tempfile.mkdtemp(prefix="ms-laneF1-dns-")
        self.addCleanup(shutil.rmtree, tmp, True)

        def resolver(host):
            if calls is not None:
                calls.append(host)
            value = answers.get(host, [])
            if isinstance(value, Exception):
                raise value
            return list(value)

        policy = BrowserPolicy(tmp, resolver=resolver)
        policy.set_page_egress_mode({"mode": "deny_list"})
        return policy

    def decide(self, policy, url, **kwargs):
        return policy.page_egress_decide(
            url, kwargs.pop("method", "GET"),
            kwargs.pop("rtype", "XHR"),
            kwargs.pop("redirected", False),
            source=kwargs.pop("source", "agent"))

    def test_private_and_mixed_answers_block(self):
        policy = self.make_policy({
            "evil.example": ["127.0.0.1"],
            "meta.example": ["169.254.169.254"],
            "mixed.example": ["93.184.216.34", "10.0.0.5"],
            "mapped.example": ["::ffff:127.0.0.1"],
        })
        for host in ("evil", "meta", "mixed", "mapped"):
            decision = self.decide(
                policy, f"https://{host}.example/x")
            self.assertEqual(decision["decision"], "block",
                             host)
            self.assertEqual(decision["reason"],
                             "dns_private", host)

    def test_public_fakeip_and_unresolved_continue(self):
        policy = self.make_policy({
            "cdn.example": ["93.184.216.34"],
            "tun.example": ["198.18.0.53"],
            "gone.example": OSError("NXDOMAIN"),
            "empty.example": [],
        })
        for host in ("cdn", "tun", "gone", "empty"):
            decision = self.decide(
                policy, f"https://{host}.example/x")
            self.assertEqual(decision["decision"],
                             "continue", host)

    def test_fakeip_mixed_with_private_blocks(self):
        policy = self.make_policy({
            "sneaky.example": ["198.18.0.53", "192.168.1.1"]})
        decision = self.decide(
            policy, "https://sneaky.example/x")
        self.assertEqual(decision["decision"], "block")

    def test_cache_and_naive_rebinding_flip(self):
        answers = {"flip.example": ["93.184.216.34"]}
        calls = []
        policy = self.make_policy(answers, calls)
        for _ in range(5):
            self.assertEqual(self.decide(
                policy, "https://flip.example/x"
                )["decision"], "continue")
        self.assertEqual(len(calls), 1)  # cached burst
        # Expire the cache: the flipped (rebound) answer
        # is re-judged and blocks.
        policy._dns_cache.clear()
        answers["flip.example"] = ["127.0.0.1"]
        self.assertEqual(self.decide(
            policy, "https://flip.example/x"
            )["decision"], "block")

    def test_manual_direct_and_off_never_block(self):
        calls = []
        policy = self.make_policy(
            {"evil.example": ["127.0.0.1"]}, calls)
        manual = self.decide(
            policy, "https://evil.example/x",
            source="manual")
        self.assertEqual(manual["decision"], "continue")
        self.assertEqual(manual["would_be"], "block")
        direct = self.decide(
            policy, "https://evil.example/",
            rtype="Document")
        self.assertEqual(direct["decision"], "continue")
        redirected = self.decide(
            policy, "https://evil.example/",
            rtype="Document", redirected=True)
        self.assertEqual(redirected["decision"], "block")
        policy.set_page_egress_mode({"mode": "off"})
        before = len(calls)
        off = self.decide(policy, "https://evil.example/x")
        self.assertEqual(off["decision"], "continue")
        self.assertEqual(len(calls), before)  # no resolve


if __name__ == "__main__":
    unittest.main()

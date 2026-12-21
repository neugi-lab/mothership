"""Multi-project switcher: registry + API + UI contract.

Deterministic, two temp workspaces. Pins: persistent
name+path registry in the MotherShip home, list/add/switch/
remove without a server restart, reads/writes only in the
active project, traversal and secret names still refused by
the one existing ConfinedWorkspace owner in every project,
terminal approvals and approval cards bound to their origin
project, active project surviving an app restart, and a
corrupt registry failing closed with a human reason while
its bytes stay untouched.
"""
import json
import pathlib
import tempfile
import threading
import unittest
import urllib.error
import urllib.request

from mothership_app.app_server import MotherShipApp, make_server
from mothership_app.project_registry import (
    ProjectRegistry, ProjectRegistryError)
from mothership_workspace import WorkspaceError

ROOT = pathlib.Path(__file__).resolve().parent.parent
APP_HTML = (ROOT / "ui" / "app.html").read_text(
    encoding="utf-8")
APP_JS = (ROOT / "ui" / "mothership-app.js").read_text(
    encoding="utf-8")
APP_CSS = (ROOT / "ui" / "app-shell.css").read_text(
    encoding="utf-8")
EDITOR_HTML = (ROOT / "ui" / "editor.html").read_text(
    encoding="utf-8")


class MultiProjectBase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = pathlib.Path(tmp.name)
        self.home = self.root / "home"
        self.alpha = self.root / "alpha"
        self.beta = self.root / "beta"
        self.alpha.mkdir()
        self.beta.mkdir()
        (self.alpha / "note.txt").write_text(
            "alpha note\n", encoding="utf-8", newline="\n")
        (self.beta / "note.txt").write_text(
            "beta note\n", encoding="utf-8", newline="\n")
        (self.alpha / "run.py").write_text(
            "print('alpha')\n", encoding="utf-8")
        (self.beta / "run.py").write_text(
            "print('beta')\n", encoding="utf-8")
        self.apps = []
        self.addCleanup(self._close_apps)

    def _close_apps(self):
        for app in self.apps:
            app.close()

    def make_app(self, **kwargs):
        app = MotherShipApp(str(self.home), **kwargs)
        self.apps.append(app)
        return app

    def add_both(self, app):
        app.project_add(
            {"path": str(self.alpha), "name": "Alpha"})
        view = app.project_add(
            {"path": str(self.beta), "name": "Beta"})
        ids = {p["name"]: p["id"]
               for p in view["projects"]}
        return ids["Alpha"], ids["Beta"]


class RegistryTest(MultiProjectBase):
    def test_add_list_switch_remove_persist(self):
        registry = ProjectRegistry(self.home)
        view = registry.add(str(self.alpha), "Alpha")
        # First project auto-activates.
        self.assertEqual(view["active"]["name"], "Alpha")
        view = registry.add(str(self.beta), "Beta")
        # Adding never steals the active switch.
        self.assertEqual(view["active"]["name"], "Alpha")
        beta_id = view["projects"][1]["id"]
        view = registry.set_active(beta_id)
        self.assertEqual(view["active"]["name"], "Beta")
        # A fresh instance (restart) reads the same state.
        again = ProjectRegistry(self.home).list()
        self.assertEqual(again["active"]["name"], "Beta")
        self.assertEqual(
            [p["path"] for p in again["projects"]],
            [str(self.alpha.resolve()),
             str(self.beta.resolve())])
        view = registry.remove(beta_id)
        self.assertTrue(view["removed"]["was_active"])
        self.assertIsNone(view["active_id"])
        # Files on disk are never touched by remove.
        self.assertTrue((self.beta / "note.txt").exists())

    def test_add_validation_refusals(self):
        registry = ProjectRegistry(self.home)
        with self.assertRaises(ProjectRegistryError):
            registry.add(str(self.root / "missing"))
        with self.assertRaises(ProjectRegistryError):
            registry.add(str(self.alpha / "note.txt"))
        with self.assertRaises(ProjectRegistryError):
            registry.add("/")
        # The MotherShip home and its ancestors are refused:
        # the vault/approval stores must never become an
        # editable workspace.
        self.home.mkdir(parents=True, exist_ok=True)
        with self.assertRaises(ProjectRegistryError):
            registry.add(str(self.home))
        with self.assertRaises(ProjectRegistryError):
            registry.add(str(self.root))
        registry.add(str(self.alpha), "Alpha")
        with self.assertRaises(ProjectRegistryError):
            registry.add(str(self.alpha), "Other")
        with self.assertRaises(ProjectRegistryError):
            registry.add(str(self.beta), "alpha")

    def test_corrupt_registry_fails_closed_untouched(self):
        self.home.mkdir(parents=True, exist_ok=True)
        path = self.home / "projects.json"
        path.write_text("{not json", encoding="utf-8")
        registry = ProjectRegistry(self.home)
        for call in (registry.list,
                     lambda: registry.add(str(self.alpha)),
                     lambda: registry.set_active("proj_x"),
                     lambda: registry.remove("proj_x")):
            with self.assertRaises(
                    ProjectRegistryError) as ctx:
                call()
            self.assertEqual(ctx.exception.status, 500)
            self.assertIn("projects.json", str(ctx.exception))
        self.assertEqual(
            path.read_text(encoding="utf-8"), "{not json")

    def test_unexpected_shape_and_dangling_active_refused(self):
        self.home.mkdir(parents=True, exist_ok=True)
        path = self.home / "projects.json"
        path.write_text(json.dumps(
            {"version": 1, "active_id": "proj_ghost",
             "projects": []}), encoding="utf-8")
        with self.assertRaises(ProjectRegistryError):
            ProjectRegistry(self.home).list()


class AppSwitcherTest(MultiProjectBase):
    def test_switch_reads_writes_only_active_project(self):
        app = self.make_app()
        alpha_id, beta_id = self.add_both(app)
        self.assertEqual(
            app.ws_read("note.txt")["text"], "alpha note\n")
        app.project_switch({"id": beta_id})
        self.assertEqual(
            app.ws_read("note.txt")["text"], "beta note\n")
        app.ws_write("only-beta.txt", "beta only\n")
        self.assertTrue(
            (self.beta / "only-beta.txt").exists())
        self.assertFalse(
            (self.alpha / "only-beta.txt").exists())
        app.project_switch({"id": alpha_id})
        with self.assertRaises(WorkspaceError):
            app.ws_read("only-beta.txt")
        status = app.ws_status()
        self.assertEqual(status["project"]["name"], "Alpha")
        self.assertEqual(
            app.live_state()["active_project"]["name"],
            "Alpha")

    def test_traversal_and_secret_refused_in_every_project(self):
        app = self.make_app()
        _alpha_id, beta_id = self.add_both(app)
        for switch_to in (None, beta_id):
            if switch_to:
                app.project_switch({"id": switch_to})
            with self.assertRaises(WorkspaceError):
                app.ws_read("../beta/note.txt")
            with self.assertRaises(WorkspaceError):
                app.ws_write("../escape.txt", "x")
            with self.assertRaises(WorkspaceError):
                app.ws_read(".env")
            with self.assertRaises(WorkspaceError):
                app.ws_write("key.pem", "x")
        self.assertFalse((self.root / "escape.txt").exists())

    def test_terminal_approval_does_not_cross_projects(self):
        app = self.make_app()
        alpha_id, beta_id = self.add_both(app)
        pending = app.ws_terminal_run("python3 run.py")
        self.assertEqual(
            pending["status"], "approval_required")
        approval_id = pending["approval"]["id"]
        app.project_switch({"id": beta_id})
        # The approval minted in Alpha is unknown in Beta:
        # consuming it there refuses and runs nothing.
        with self.assertRaises(WorkspaceError):
            app.ws_terminal_run(
                "python3 run.py", approval_id)
        app.project_switch({"id": alpha_id})
        ran = app.ws_terminal_run(
            "python3 run.py", approval_id)
        self.assertEqual(ran["status"], "ran")
        self.assertIn("alpha", ran["output"])

    def test_approval_card_writes_in_origin_project(self):
        app = self.make_app()
        _alpha_id, beta_id = self.add_both(app)
        card = app.create_decision(
            "Write file card.txt",
            "Chat proposed writing card.txt",
            "workspace:file-write",
            file_write={"path": "card.txt",
                        "content": "from alpha\n"})
        self.assertEqual(card["project_name"], "Alpha")
        self.assertIn("project Alpha", card["effect"])
        # Switch away, then approve: the write still lands
        # in Alpha, never in the now-active Beta.
        app.project_switch({"id": beta_id})
        resolved = app.resolve_decision(
            card["id"], "approve")
        self.assertTrue(resolved["agent_result"]["saved"])
        self.assertEqual(
            (self.alpha / "card.txt").read_text(
                encoding="utf-8"), "from alpha\n")
        self.assertFalse((self.beta / "card.txt").exists())

    def test_card_for_removed_project_writes_nothing(self):
        app = self.make_app()
        alpha_id, beta_id = self.add_both(app)
        card = app.create_decision(
            "Write file card.txt",
            "Chat proposed writing card.txt",
            "workspace:file-write",
            file_write={"path": "card.txt",
                        "content": "from alpha\n"})
        app.project_switch({"id": beta_id})
        app.project_remove({"id": alpha_id})
        resolved = app.resolve_decision(
            card["id"], "approve")
        self.assertFalse(resolved["agent_result"]["saved"])
        self.assertIn(
            "removed", resolved["agent_result"]["error"])
        self.assertFalse((self.alpha / "card.txt").exists())
        self.assertFalse((self.beta / "card.txt").exists())

    def test_active_project_survives_restart(self):
        app = self.make_app()
        _alpha_id, beta_id = self.add_both(app)
        app.project_switch({"id": beta_id})
        app.close()
        # No --workspace on the next launch: the persisted
        # active project reopens by itself.
        reopened = self.make_app()
        self.assertEqual(
            reopened.ws_status()["project"]["name"], "Beta")
        self.assertEqual(
            reopened.ws_read("note.txt")["text"],
            "beta note\n")

    def test_workspace_flag_registers_and_wins(self):
        app = self.make_app()
        _alpha_id, beta_id = self.add_both(app)
        app.project_switch({"id": beta_id})
        app.close()
        flagged = self.make_app(
            workspace_root=str(self.alpha))
        self.assertEqual(
            flagged.ws_status()["project"]["name"], "Alpha")
        names = [p["name"] for p in
                 flagged.projects_list()["projects"]]
        self.assertEqual(names, ["Alpha", "Beta"])

    def test_remove_active_closes_workspace(self):
        app = self.make_app()
        alpha_id, _beta_id = self.add_both(app)
        app.project_remove({"id": alpha_id})
        self.assertFalse(app.ws_status()["open"])
        with self.assertRaises(WorkspaceError):
            app.ws_read("note.txt")

    def test_switch_to_vanished_folder_keeps_active(self):
        app = self.make_app()
        _alpha_id, beta_id = self.add_both(app)
        (self.beta / "note.txt").unlink()
        (self.beta / "run.py").unlink()
        self.beta.rmdir()
        with self.assertRaises(
                (ProjectRegistryError, WorkspaceError)):
            app.project_switch({"id": beta_id})
        self.assertEqual(
            app.ws_status()["project"]["name"], "Alpha")
        listed = {p["name"]: p for p in
                  app.projects_list()["projects"]}
        self.assertFalse(listed["Beta"]["exists"])

    def test_corrupt_registry_app_fails_closed_human(self):
        self.home.mkdir(parents=True, exist_ok=True)
        path = self.home / "projects.json"
        path.write_text("[broken", encoding="utf-8")
        app = self.make_app()
        status = app.ws_status()
        self.assertFalse(status["open"])
        self.assertIn("projects.json", status["detail"])
        with self.assertRaises(ProjectRegistryError):
            app.projects_list()
        with self.assertRaises(ProjectRegistryError):
            app.project_add({"path": str(self.alpha)})
        self.assertEqual(
            path.read_text(encoding="utf-8"), "[broken")


class HttpProjectsTest(MultiProjectBase):
    def test_routes_roundtrip_and_auth(self):
        app = self.make_app()
        server = make_server(app, port=0)
        thread = threading.Thread(
            target=server.serve_forever, daemon=True)
        thread.start()
        # shutdown alone leaks the listening socket
        # (ResourceWarning); close it too.
        self.addCleanup(
            lambda: (server.shutdown(),
                     server.server_close()))
        port = server.server_address[1]

        def call(method, path, body=None, token=None):
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}{path}",
                method=method,
                data=json.dumps(body).encode()
                if body is not None else None,
                headers={
                    "Content-Type": "application/json",
                    **({"X-Neugi-Token": token}
                       if token else {})})
            try:
                with urllib.request.urlopen(
                        req, timeout=10) as resp:
                    return resp.status, json.loads(
                        resp.read())
            except urllib.error.HTTPError as exc:
                return exc.code, json.loads(exc.read())

        status, _ = call("GET", "/api/projects")
        self.assertEqual(status, 401)
        status, view = call(
            "POST", "/api/projects",
            {"path": str(self.alpha), "name": "Alpha"},
            token=app.token)
        self.assertEqual(status, 201)
        self.assertEqual(view["active"]["name"], "Alpha")
        status, view = call(
            "POST", "/api/projects",
            {"path": str(self.beta), "name": "Beta"},
            token=app.token)
        beta_id = view["projects"][1]["id"]
        status, view = call(
            "POST", "/api/projects/switch",
            {"id": beta_id}, token=app.token)
        self.assertEqual(status, 200)
        self.assertEqual(view["active"]["name"], "Beta")
        status, view = call(
            "GET", "/api/ws/file?path=note.txt",
            token=app.token)
        self.assertEqual(view["text"], "beta note\n")
        status, view = call(
            "POST", "/api/projects/remove",
            {"id": beta_id}, token=app.token)
        self.assertEqual(status, 200)
        self.assertIsNone(view["active_id"])
        status, view = call(
            "POST", "/api/projects/switch",
            {"id": "proj_nope"}, token=app.token)
        self.assertEqual(status, 404)


class UiContractTest(unittest.TestCase):
    def test_header_switcher_keyboard_tooltip_logo_intact(self):
        # Native select: keyboard accessible by construction.
        self.assertIn(
            '<select id="project-switcher"', APP_HTML)
        self.assertIn(
            'aria-label="Active project"', APP_HTML)
        self.assertIn("data-tip=\"Switch project", APP_HTML)
        self.assertIn('id="project-add-open"', APP_HTML)
        self.assertIn('id="project-remove"', APP_HTML)
        self.assertIn('id="project-popover"', APP_HTML)
        self.assertIn('id="project-path"', APP_HTML)
        # The header logo pair is untouched by the switcher.
        self.assertIn(
            'class="header-logo header-logo-video"',
            APP_HTML)
        self.assertIn(
            'class="header-logo header-logo-static"',
            APP_HTML)
        self.assertLess(
            APP_HTML.index("header-logo-video"),
            APP_HTML.index("project-switcher"))

    def test_js_wires_api_and_reloads_ide_on_switch(self):
        for needle in ('"/api/projects"',
                       '"/api/projects/switch"',
                       '"/api/projects/remove"',
                       "loadProjects()",
                       "reloadIdeFrame()",
                       "card.project_name"):
            self.assertIn(needle, APP_JS)
        self.assertIn("#project-switcher", APP_CSS)

    def test_editor_state_scoped_per_project(self):
        self.assertIn(
            '"neugi-editor-tasks:"+projectScope',
            EDITOR_HTML)
        self.assertIn(
            '"neugi-researcher-state:"+projectScope',
            EDITOR_HTML)
        self.assertIn(
            '"neugi-vibe-iterations:"+projectScope',
            EDITOR_HTML)
        self.assertIn("st.project", EDITOR_HTML)


if __name__ == "__main__":
    unittest.main()

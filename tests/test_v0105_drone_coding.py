"""v0.10.5 lane B: chat companion wired to Drone + coding.

Proven live failure: the "Run it as a Drone" chip only
filled the composer, the model denied having a background
tool, "apa lo bisa coding" got a denial, and a chosen
folder still ended with "cannot write file in chat" --
while Fleet dispatch, Discuss Gas, the workspace file API
and approval cards all existed unwired from chat.

These tests pin the wiring, one owner per function:
Drone chip/typed command -> Fleet.dispatch; mothership-file
proposal -> existing decision card -> ws_write (workspace
API owner) -> Proof/review entry; system prompt states the
real capabilities and the denial copy stays gone.
"""
import pathlib
import tempfile
import time
import unittest

from mothership_app import chat_actions, chat_transport
from mothership_app.app_server import MotherShipApp

ROOT = pathlib.Path(__file__).resolve().parent.parent

DENIALS = (
    "chat itself executes nothing",
    "no tool to spawn",
    "cannot run code",
    "cannot write files",
    "tidak bisa coding",
    "tidak dapat menulis file",
)


def wait_for(predicate, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        value = predicate()
        if value:
            return value
        time.sleep(0.05)
    return predicate()


class CapabilityPromptTest(unittest.TestCase):
    def system(self, mode="hybrid", workspace_open=True):
        messages = chat_transport.build_messages(
            {}, [], [], "halo", composer_mode=mode,
            workspace_open=workspace_open,
            workspace_root_name="myws" if workspace_open
            else None)
        return messages[0]["content"]

    def test_prompt_states_real_capabilities(self):
        for mode in ("hybrid", "build", "plan", "discuss"):
            prompt = self.system(mode)
            self.assertIn("Run it as a Drone", prompt, mode)
            self.assertIn("background", prompt, mode)
            self.assertIn("mothership-file path=", prompt, mode)
            self.assertIn("approval card", prompt, mode)
            self.assertIn("confined workspace", prompt, mode)
            self.assertIn("myws", prompt, mode)
            self.assertIn("never ask the user to "
                          "pick a folder", prompt, mode)
            for denial in DENIALS:
                self.assertNotIn(denial, prompt.lower(), mode)

    def test_prompt_without_workspace_is_honest(self):
        prompt = self.system(workspace_open=False)
        self.assertIn("No workspace is open", prompt)
        self.assertIn("app --workspace", prompt)
        self.assertIn("mothership-file path=", prompt)
        for denial in DENIALS:
            self.assertNotIn(denial, prompt.lower())

    def test_dummy_capability_answer_no_denial(self):
        for persona, question in (
                ({"language": "id"}, "apa lo bisa coding?"),
                ({"language": "en"}, "can you code?")):
            reply = chat_transport.dummy_reply_text(
                persona, [], question, workspace_open=True)
            self.assertIn("Drone", reply)
            self.assertIn("approval", reply.lower())
            for denial in DENIALS:
                self.assertNotIn(denial, reply.lower())


class DroneCommandParseTest(unittest.TestCase):
    HISTORY = [{"role": "user", "content": "buatkan rencana"},
               {"role": "assistant",
                "content": "Rencana: langkah satu dua tiga."}]

    def test_chip_wording_carries_last_answer(self):
        task = chat_actions.drone_command(
            "Run it as a Drone: work on your last answer in "
            "the background and report back to this chat.",
            self.HISTORY)
        self.assertIn("langkah satu dua tiga", task)
        task_id = chat_actions.drone_command(
            "Jalankan sebagai Drone: kerjakan jawaban "
            "terakhir di background dan laporkan hasilnya "
            "ke chat ini.", self.HISTORY)
        self.assertIn("langkah satu dua tiga", task_id)

    def test_typed_task_and_gas(self):
        self.assertEqual(
            chat_actions.drone_command(
                "Run it as a Drone: audit the README", []),
            "audit the README")
        self.assertEqual(
            chat_actions.drone_command(
                "Run in background (Gas): riset kompetitor",
                []),
            "riset kompetitor")

    def test_ordinary_chat_is_not_a_command(self):
        for text in ("what is a drone?",
                     "explain the drone chip please",
                     "apa lo bisa coding?",
                     "Run it as a Drone: work on your last "
                     "answer"):
            self.assertIsNone(
                chat_actions.drone_command(text, []), text)


class ChatWiringTest(unittest.TestCase):
    def make_app(self, transport, workspace=True):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        home = pathlib.Path(tmp.name) / "home"
        ws = pathlib.Path(tmp.name) / "ws"
        ws.mkdir()
        app = MotherShipApp(
            str(home),
            workspace_root=str(ws) if workspace else None,
            chat_transport_seam=transport)
        # Windows: sqlite handle must close before rmtree
        # (addCleanup is LIFO, so this runs before tmp).
        self.addCleanup(app.close)
        return app, ws

    def test_drone_chip_text_dispatches_and_hands_off(self):
        calls = []

        def transport(messages):
            calls.append(messages)
            yield "Drone report: rencana selesai dikerjakan."

        app, _ws = self.make_app(transport)
        events = list(app.chat_events({
            "message": "Run it as a Drone: work on your "
                       "last answer in the background and "
                       "report back to this chat.",
            "history": [
                {"role": "user", "content": "buatkan rencana"},
                {"role": "assistant",
                 "content": "Rencana: langkah satu dua."}],
            "request_id": "req-drone-1"}))
        action = [e for e in events if e["type"] == "action"]
        self.assertEqual(len(action), 1)
        task = action[0]["task"]
        self.assertEqual(task["kind"], "drone")
        self.assertIn(task["status"], ("queued", "running"))
        self.assertEqual(events[-1]["mode"], "drone")
        # Handoff: task runs on the background thread and
        # the result lands in Fleet state for the chat UI.
        done = wait_for(lambda: [
            t for t in app.fleet_state()["tasks"]
            if t["id"] == task["id"]
            and t["status"] == "done"])
        self.assertTrue(done, app.fleet_state()["tasks"])
        self.assertIn("Drone report",
                      done[0]["result"]["answer"])
        self.assertEqual(done[0]["result"]["mode"], "mock")
        # The model was called once, as the Drone turn,
        # carrying the last answer -- never as a chat turn
        # that could deny the machinery.
        self.assertEqual(len(calls), 1)
        self.assertIn("langkah satu dua",
                      calls[0][-1]["content"])
        # Replay of the same send dispatches nothing twice.
        replay = list(app.chat_events({
            "message": "Run it as a Drone: work on your "
                       "last answer in the background and "
                       "report back to this chat.",
            "history": [
                {"role": "assistant",
                 "content": "Rencana: langkah satu dua."}],
            "request_id": "req-drone-1"}))
        self.assertEqual(
            [e for e in replay if e["type"] == "action"][0]
            ["task"]["id"], task["id"])
        self.assertEqual(len(app.fleet_state()["tasks"]), 1)

    def test_discuss_gas_still_runs_background(self):
        def transport(messages):
            prompt = messages[-1]["content"]
            if "OPTIONS:" in prompt:
                yield ("Ide bagus.\nOPTIONS: Kerjakan A | "
                       "Riset B | Tunda C")
            else:
                yield "Hasil background: A selesai."

        app, _ws = self.make_app(transport)
        discussed = app.discuss_turn(
            {"message": "bagaimana strategi rilis?"})
        self.assertFalse(discussed["executed"])
        option = discussed["options"][0]
        chosen = app.discuss_choose({
            "option_id": option["option_id"],
            "scope_hash": discussed["scope_hash"],
            "execute": True})
        self.assertTrue(chosen["executed"])
        task_id = chosen["task"]["id"]
        done = wait_for(lambda: [
            t for t in app.discuss_state()["tasks"]
            if t["id"] == task_id and t["status"] == "done"])
        self.assertTrue(done, app.discuss_state()["tasks"])
        self.assertIn("A selesai",
                      done[0]["result"]["answer"])
        self.assertIsNotNone(done[0]["follow"])

    def test_file_proposal_approval_writes_confined(self):
        content = ("<!doctype html>\n<title>Portfolio</title>\n"
                   "<h1>Halo</h1>\n")

        def transport(messages):
            # The live prompt must teach the protocol.
            assert "mothership-file path=" in \
                messages[0]["content"]
            yield ("Siap, ini portofolionya:\n"
                   "```mothership-file "
                   "path=portfolio/index.html\n"
                   + content + "```\n")

        app, ws = self.make_app(transport)
        events = list(app.chat_events({
            "message": "buatkan halaman portfolio",
            "history": [], "request_id": "req-file-1"}))
        approvals = [e for e in events
                     if e["type"] == "approval"]
        self.assertEqual(len(approvals), 1)
        card = approvals[0]["card"]
        self.assertEqual(card["scope"], "workspace:file-write")
        self.assertEqual(card["file_write"]["path"],
                         "portfolio/index.html")
        self.assertNotIn("content", card["file_write"])
        target = ws / "portfolio" / "index.html"
        self.assertFalse(target.exists(),
                         "proposal must not write pre-approval")
        resolved = app.resolve_decision(card["id"], "approve")
        self.assertEqual(resolved["status"], "approved")
        result = resolved["agent_result"]
        self.assertTrue(result["saved"])
        self.assertTrue(result["created"])
        self.assertEqual(target.read_text(encoding="utf-8"), content)
        # Proof entry: review aggregate + activity event.
        review = app.review_state()
        item = [i for i in review["items"]
                if i["id"] == card["id"]][0]
        self.assertEqual(item["test_evidence"]["path"],
                         "portfolio/index.html")
        kinds = [e["kind"] for e in
                 app.events_since(0)["events"]]
        self.assertIn("proof.file_write", kinds)
        self.assertIn("workspace.saved", kinds)
        # Single-use: the same card can never write again.
        with self.assertRaises(Exception):
            app.resolve_decision(card["id"], "approve")

    def test_reject_and_refusals_write_nothing(self):
        answers = iter([
            "```mothership-file path=notes/a.md\nisi\n```",
            "```mothership-file path=../evil.md\nisi\n```",
            "```mothership-file path=notes/b.md\n"
            "api_key = \"sk-1234567890abcdefghij\"\n```",
        ])

        def transport(messages):
            yield next(answers)

        app, ws = self.make_app(transport)
        events = list(app.chat_events(
            {"message": "tulis file", "history": []}))
        card = [e for e in events
                if e["type"] == "approval"][0]["card"]
        app.resolve_decision(card["id"], "reject")
        self.assertFalse((ws / "notes" / "a.md").exists())
        for message in ("tulis lagi", "tulis lagi 2"):
            events = list(app.chat_events(
                {"message": message, "history": []}))
            self.assertEqual(
                [e for e in events if e["type"] == "approval"],
                [])
            text = "".join(e.get("text", "") for e in events
                           if e["type"] == "token")
            self.assertIn("Nothing was written", text)
        self.assertFalse((ws.parent / "evil.md").exists())
        self.assertFalse((ws / "notes" / "b.md").exists())

    def test_no_workspace_proposal_is_honest(self):
        def transport(messages):
            yield ("```mothership-file path=index.html\n"
                   "<h1>x</h1>\n```")

        app, _ws = self.make_app(transport, workspace=False)
        events = list(app.chat_events(
            {"message": "buatkan index", "history": []}))
        self.assertEqual(
            [e for e in events if e["type"] == "approval"], [])
        text = "".join(e.get("text", "") for e in events
                       if e["type"] == "token")
        self.assertIn("no workspace is open", text)
        self.assertIn("app --workspace", text)


class UiWiringTest(unittest.TestCase):
    def test_chip_and_card_are_real_actions(self):
        js = (ROOT / "ui" / "mothership-app.js").read_text(
            encoding="utf-8")
        self.assertEqual(js.count('action:"drone"'), 2)
        self.assertIn("runDroneFromChat", js)
        self.assertIn('fleetAction({action:"dispatch"', js)
        self.assertIn("renderChatApprovalCard", js)
        self.assertIn('event.type==="approval"', js)
        self.assertIn("/api/decisions/resolve", js)
        self.assertIn("Drone running in background", js)

    def test_sample_proof_line_hidden_when_connected(self):
        html = (ROOT / "ui" / "app.html").read_text(
            encoding="utf-8")
        self.assertIn(
            '<div class="proof" data-still-demo '
            'data-i18n="sampleProofLine">Sample line',
            html)
        self.assertIn("body.ms-connected [data-still-demo]",
                      html)


if __name__ == "__main__":
    unittest.main()

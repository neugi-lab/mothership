"""Approvals badge must not count the empty-state hint.

BRUTAL-REPORT-v0.10.11 section 6: the approvals button read
"Open approvals panel, 1 waiting" while /api/state returned
decisions: [] and pending: 0, because #decision-list held a
single .hint child ("No pending approval cards.") and
pendingCount() in ui/theme.js counted every child that was
not .state-empty. The badge lit up with nothing to approve.

Fix pinned here: pendingCount() counts only real approval
cards, the direct children carrying data-decision (the markup
decisionCardHtml emits in ui/mothership-app.js). The .hint
empty render and the .state-empty block never count; real
pending cards count exactly.
"""
import json
import pathlib
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
THEME = (UI / "theme.js").read_text(encoding="utf-8")
APP = (UI / "mothership-app.js").read_text(encoding="utf-8")

NODE_PROBE = r"""
const fs = require("fs");
const spec = JSON.parse(fs.readFileSync(process.argv[2],
  "utf8"));
function child(classes, attrs) {
  return {
    classList: {contains: c => classes.includes(c)},
    hasAttribute: a => Object.prototype.hasOwnProperty
      .call(attrs || {}, a),
    getAttribute: a => (attrs || {})[a] ?? null,
  };
}
const hint = () => child(["hint"]);
const stateEmpty = () => child(["state-empty"]);
const card = id => child(["card"], {"data-decision": id});
let decisionList = null;
eval(spec.pendingCount);
const cases = {
  empty: [],
  hint_only: [hint()],
  state_empty_only: [stateEmpty()],
  hint_and_state_empty: [hint(), stateEmpty()],
  one_card: [card("d1")],
  two_cards: [card("d1"), card("d2")],
  two_cards_hint_sibling: [card("d1"), hint(), card("d2")],
};
const out = {};
for (const [name, kids] of Object.entries(cases)) {
  decisionList = {children: kids};
  out[name] = pendingCount();
}
decisionList = null;
out.no_list = pendingCount();
console.log(JSON.stringify(out));
"""


class ApprovalsBadgeHintTest(unittest.TestCase):
    def test_card_and_empty_markup_contract(self):
        # Real cards carry data-decision; the empty render is a
        # bare .hint paragraph. If either markup changes, the
        # badge counter must change with it.
        self.assertIn('data-decision="${esc(d.id)}"', APP)
        self.assertIn(
            '`<p class="hint">No pending approval cards.</p>`',
            APP)

    def test_pending_count_counts_cards_only(self):
        match = re.search(
            r"function pendingCount\(\) \{.*?\n  \}",
            THEME, re.S)
        self.assertIsNotNone(match, "pendingCount not found")
        body = match.group(0)
        # The buggy shape: every non-.state-empty child counts,
        # which counts the .hint empty render as 1 waiting.
        self.assertNotIn(
            'return !c.classList.contains("state-empty")', body)
        self.assertIn('c.hasAttribute("data-decision")', body)

    def test_pending_count_behaviour(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not available")
        match = re.search(
            r"function pendingCount\(\) \{.*?\n  \}",
            THEME, re.S)
        self.assertIsNotNone(match, "pendingCount not found")
        spec = {"pendingCount": match.group(0)}
        with tempfile.TemporaryDirectory() as tmp:
            spec_path = pathlib.Path(tmp) / "spec.json"
            harness = pathlib.Path(tmp) / "harness.js"
            spec_path.write_text(json.dumps(spec),
                                 encoding="utf-8")
            harness.write_text(NODE_PROBE, encoding="utf-8")
            proc = subprocess.run(
                [node, str(harness), str(spec_path)],
                capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(json.loads(proc.stdout), {
            "empty": 0,
            "hint_only": 0,
            "state_empty_only": 0,
            "hint_and_state_empty": 0,
            "one_card": 1,
            "two_cards": 2,
            "two_cards_hint_sibling": 2,
            "no_list": 0,
        })


if __name__ == "__main__":
    unittest.main()

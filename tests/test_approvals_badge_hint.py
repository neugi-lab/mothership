"""Approvals badge: one source, /api/review pending_count.

BRUTAL-REPORT-v0.10.11 section 6: the approvals button read
"Open approvals panel, 1 waiting" while /api/state returned
decisions: [] and pending: 0, because theme.js counted
#decision-list children. The first fix counted only real
data-decision cards; the 21 Dec lane-UI fix removes that
second source entirely. mothership-app.js setProofBadge()
publishes the /api/review pending_count as the
ms-approval-count event (same number as the Proof badge),
and theme.js only listens. The badge can no longer disagree
with the review payload or count an empty-state hint.
"""
import pathlib
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
UI = ROOT / "ui"
THEME = (UI / "theme.js").read_text(encoding="utf-8")
APP = (UI / "mothership-app.js").read_text(encoding="utf-8")


class ApprovalsBadgeHintTest(unittest.TestCase):
    def test_card_and_empty_markup_contract(self):
        self.assertIn('data-decision="${esc(d.id)}"', APP)
        self.assertIn(
            '`<p class="hint">${esc(uiText("noPendingCards"))}'
            '</p>`', APP)
        self.assertIn(
            'noPendingCards:"No pending approval cards."', APP)

    def test_one_badge_source(self):
        # Publisher: setProofBadge emits the review count.
        self.assertIn('"ms-approval-count"', APP)
        self.assertIn("document.body.dataset.approvalCount",
                      APP)
        # Subscriber: theme.js listens, never counts cards.
        self.assertIn(
            'addEventListener("ms-approval-count"', THEME)
        self.assertNotIn("function pendingCount", THEME)
        self.assertNotIn('hasAttribute("data-decision")',
                         THEME)
        self.assertNotIn('$("#decision-list")', THEME)


if __name__ == "__main__":
    unittest.main()

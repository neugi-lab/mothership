"""Deterministic property-style tests (seeded random, no deps).

Two invariants that must hold for every generated input, not
just the hand-picked examples in the unit suites:

1. Path confinement: SandboxExecutor writes and ConfinedDir
   walks either fail closed or land strictly inside the root.
   A sentinel directory outside the root must never change,
   including through a planted symlink.
2. Approval parser: action_risk_floor is deterministic,
   case/separator invariant, never laundered by a read verb
   in front of a high-risk verb, and effective_risk never
   returns below the floor or below a valid claimed risk.

Fixed seeds: a failure reproduces byte-for-byte.
"""
import os
import pathlib
import random
import string
import tempfile
import unittest

from mothership_portable_lock import ConfinedDir
from mothership_trust.approvals import (
    RISKS, action_risk_floor, effective_risk)
from sandbox_executor import SandboxError, SandboxExecutor

SEVERITY = {"read": 0, "write": 1, "send": 2, "delete": 3,
            "public": 4, "spending": 5, "irreversible": 6}
SEGMENTS = ["a", "b", "dir", "file.txt", "..", ".", "",
            "...", "a b", "a\\b", "C:", "~", "x" * 40,
            "applied", "audit.jsonl", ".hidden", "a..b"]
KEY_CHARS = string.ascii_lowercase + string.digits + "_.-/\\ "
TOKENS = ["read", "list", "get", "file", "user", "record",
          "delete", "send", "email", "pay", "invoice",
          "publish", "post", "write", "update", "and",
          "zzqxw", "frobnicate", "message", "chat"]


def _tree(root):
    return sorted(
        str(p.relative_to(root))
        for p in pathlib.Path(root).rglob("*"))


class PathConfinementPropertyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = pathlib.Path(self.tmp.name)
        self.root = base / "sandbox"
        self.outside = base / "outside"
        self.outside.mkdir(parents=True)
        (self.outside / "sentinel.txt").write_text(
            "untouched", encoding="utf-8")
        self.executor = SandboxExecutor(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def assert_outside_untouched(self):
        self.assertEqual(_tree(self.outside), ["sentinel.txt"])
        self.assertEqual(
            (self.outside / "sentinel.txt").read_text(
                encoding="utf-8"), "untouched")

    def test_random_rel_paths_never_escape(self):
        rng = random.Random(20261220)
        for _ in range(300):
            rel = "/".join(rng.choice(SEGMENTS)
                           for _ in range(rng.randint(1, 4)))
            if rng.random() < 0.2:
                rel = "/" + rel
            try:
                self.executor._atomic_write(rel, b"data")
            except (SandboxError, OSError, ValueError):
                pass
            else:
                # A successful write resolves inside the root.
                written = (self.root / rel).resolve()
                self.assertTrue(
                    written == self.root.resolve()
                    or self.root.resolve()
                    in written.parents, rel)
            self.assert_outside_untouched()

    def test_random_safe_path_result_always_inside(self):
        rng = random.Random(4242)
        for _ in range(300):
            rel = "/".join(rng.choice(SEGMENTS)
                           for _ in range(rng.randint(1, 5)))
            try:
                result = self.executor._safe_path(rel)
            except SandboxError:
                continue
            self.assertTrue(
                result == self.root.resolve()
                or self.root.resolve() in result.parents, rel)

    def test_symlink_escape_always_refused(self):
        link = self.root / "escape"
        try:
            link.symlink_to(
                self.outside, target_is_directory=True)
        except OSError as exc:
            # WinError 1314 without symlink privilege
            # (reaudit v0.10.14): fixture unbuildable here.
            # Developer-Mode Windows CAN create it, so try
            # first instead of blanket-skipping on nt.
            self.skipTest(
                f"cannot create symlink here: {exc}")
        rng = random.Random(777)
        for _ in range(50):
            rel = "escape/" + "/".join(
                rng.choice(["a", "b.txt", "sub", "..", "."])
                for _ in range(rng.randint(1, 3)))
            with self.assertRaises(
                    (SandboxError, OSError), msg=rel):
                self.executor._atomic_write(rel, b"data")
            self.assert_outside_untouched()

    def test_random_keys_never_write_outside(self):
        rng = random.Random(1357)
        for _ in range(200):
            key = "".join(rng.choice(KEY_CHARS)
                          for _ in range(rng.randint(0, 24)))
            try:
                self.executor.set_key(key, "value")
            except SandboxError:
                continue
            # Accepted keys are grammar-clean and materialize
            # only under applied/ inside the root.
            self.assertRegex(key, r"^[a-z0-9_.-]+$")
            self.assertTrue(
                (self.root / "applied"
                 / f"{key}.json").exists(), key)
            self.assert_outside_untouched()

    def test_confined_dir_random_parts(self):
        rng = random.Random(9001)
        for _ in range(200):
            parts = tuple(rng.choice(SEGMENTS + ["\x00x"])
                          for _ in range(rng.randint(0, 3)))
            try:
                confined = ConfinedDir(
                    self.root, parts, create=True)
            except (OSError, ValueError):
                continue
            confined.close()
            for part in parts:
                self.assertNotIn(part, ("", ".", ".."))
                self.assertNotIn("/", part)
            self.assert_outside_untouched()


class ApprovalParserPropertyTest(unittest.TestCase):
    def actions(self, rng, count=400):
        for _ in range(count):
            yield "_".join(rng.choice(TOKENS)
                           for _ in range(rng.randint(1, 4)))

    def test_floor_deterministic_and_in_risks(self):
        rng = random.Random(20261220)
        for action in self.actions(rng):
            floor = action_risk_floor(action)
            self.assertIn(floor, RISKS, action)
            self.assertEqual(floor, action_risk_floor(action))

    def test_case_and_separator_invariance(self):
        rng = random.Random(31337)
        for action in self.actions(rng):
            floor = action_risk_floor(action)
            self.assertEqual(
                floor, action_risk_floor(action.upper()), action)
            self.assertEqual(
                floor,
                action_risk_floor(action.replace("_", "-")),
                action)
            self.assertEqual(
                floor,
                action_risk_floor(action.replace("_", " ")),
                action)

    def test_effective_never_below_floor_or_claimed(self):
        rng = random.Random(2718)
        for action in self.actions(rng):
            floor = action_risk_floor(action)
            for claimed in RISKS:
                eff = effective_risk(action, claimed)
                self.assertGreaterEqual(
                    SEVERITY[eff], SEVERITY[floor],
                    (action, claimed))
                self.assertGreaterEqual(
                    SEVERITY[eff], SEVERITY[claimed],
                    (action, claimed))
            self.assertEqual(
                effective_risk(action, "bogus-risk"), floor)
            self.assertEqual(
                effective_risk(action, None), floor)

    def test_read_verb_never_launders_high_risk_verb(self):
        rng = random.Random(161)
        for action in self.actions(rng):
            for verb, minimum in (("delete", "delete"),
                                  ("pay", "spending"),
                                  ("publish", "public")):
                combined = f"read_and_{verb}_{action}"
                self.assertGreaterEqual(
                    SEVERITY[action_risk_floor(combined)],
                    SEVERITY[minimum], combined)
                appended = f"{action}_and_{verb}"
                self.assertGreaterEqual(
                    SEVERITY[action_risk_floor(appended)],
                    SEVERITY[minimum], appended)

    def test_public_downgrade_never_launders_other_verbs(self):
        # Regression: both public downgrades used to erase a
        # delete/send verb riding beside the public noun.
        cases = {"read_delete_posting": "delete",
                 "get_delete_public": "delete",
                 "delete_post_message": "delete",
                 "read_and_delete_email_post": "delete",
                 "read_send_posting": "send",
                 "read_posting": "read",
                 "post_message": "send",
                 "publish_post": "public"}
        for action, expected in cases.items():
            self.assertEqual(action_risk_floor(action), expected,
                             action)
        # The gateway copy of the floor had the same bug.
        from mothership_gateway.gateway import (
            action_risk_floor as gateway_floor)
        for action, expected in cases.items():
            self.assertEqual(gateway_floor(action), expected,
                             action)
        # And the settings connector-scope copy.
        from mothership_gateway.settings import _scope_floor
        for action, expected in cases.items():
            self.assertEqual(_scope_floor(action, ""), expected,
                             action)

    def test_unknown_verb_position_floors_at_write(self):
        rng = random.Random(555)
        for _ in range(100):
            gibberish = "".join(
                rng.choice("bcdfghjklmnpqrstvwxz")
                for _ in range(rng.randint(4, 10)))
            # A lone unknown verb is never treated as read.
            self.assertGreaterEqual(
                SEVERITY[action_risk_floor(gibberish)],
                SEVERITY["write"], gibberish)
            self.assertGreaterEqual(
                SEVERITY[action_risk_floor(
                    f"{gibberish}_and_read")],
                SEVERITY["write"], gibberish)


if __name__ == "__main__":
    unittest.main()

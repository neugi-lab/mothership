"""Newline gate + CRLF skill store (deep-dive v0.10.12 P1 #1).

On Windows, text-mode writes translate every ``\\n`` to ``\\r\\n``
unless ``newline="\\n"`` is pinned. The skill store read SKILL.md
as raw bytes and split on ``"---\\n"``, so a skill written on
Windows parsed as malformed frontmatter, hashed differently
from its pin, and was instantly [tampered]; the evolution demo
crashed on its first recorded outcome. The same class sat in
~60 shipped text writes (hash-chained logs, sealed stores,
manifests, SHA256SUMS), where CRLF bytes make hashes and
byte-identity platform-dependent.

Fix pinned here: (1) every shipped text-write site passes
``newline="\\n"`` so the bytes on disk are exactly the string
built, on every OS; (2) the skill parser/hash canonicalize
CRLF/CR to LF, so an existing Windows-written store verifies
like the LF original while a real content edit still fails
closed.
"""
import ast
import pathlib
import re
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from mothership_organism.skills import SkillGateError, SkillStore

# (relative path, call kind) -> reason a reviewer can check.
# No allowlisted sites: every shipped text write pins
# newline pinned LF (discuss_flow pinned at P1 integration).
ALLOWLIST = {}

_MODE_RE = re.compile(r"[rwax+bt]{1,4}")


def _const(node):
    if isinstance(node, ast.Constant) \
            and isinstance(node.value, str):
        return node.value
    return None


def violations_in_source(source, rel="<synthetic>"):
    """[(rel, line, kind)] text-write calls without newline pin."""
    found = []
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        kws = {k.arg: k.value for k in node.keywords if k.arg}
        kind = mode = None
        if isinstance(func, ast.Attribute) \
                and func.attr == "write_text":
            kind, mode = "write_text", "w"
        elif isinstance(func, ast.Attribute) \
                and func.attr in ("open", "fdopen"):
            if "mode" in kws:
                mode = _const(kws["mode"])
            else:
                args = node.args[1:3] if func.attr == "fdopen" \
                    or (isinstance(func.value, ast.Name)
                        and func.value.id in ("io", "codecs")) \
                    else node.args[:2]
                for arg in args:
                    value = _const(arg)
                    if value and _MODE_RE.fullmatch(value):
                        mode = value
                        break
            kind = func.attr
            if mode is None:
                continue
        elif isinstance(func, ast.Name) and func.id == "open":
            mode = _const(kws["mode"]) if "mode" in kws else (
                _const(node.args[1]) if len(node.args) > 1
                else "r")
            kind = "open"
            if mode is None:
                continue
        elif isinstance(func, ast.Attribute) and func.attr in (
                "NamedTemporaryFile", "TemporaryFile"):
            mode = _const(kws["mode"]) if "mode" in kws else (
                _const(node.args[0]) if node.args else "w+b")
            kind = func.attr
            if mode is None:
                continue
        else:
            continue
        if not mode or "b" in mode:
            continue  # binary: bytes are already exact
        if not any(c in mode for c in "wax+"):
            continue  # read-only: universal newlines on read
        pin = _const(kws["newline"]) if "newline" in kws else None
        if pin not in ("\n", ""):
            found.append((rel, node.lineno, kind))
    return found


def shipped_violations():
    found = []
    for path in sorted(ROOT.rglob("*.py")):
        rel = path.relative_to(ROOT)
        if rel.parts[0] == "tests" or "__pycache__" in rel.parts:
            continue
        found.extend(violations_in_source(
            path.read_text(encoding="utf-8"), str(rel)))
    return found


def _crlfify(root):
    """Rewrite every text store file as Windows text mode would
    have written it: LF -> CRLF on disk."""
    for path in sorted(pathlib.Path(root).rglob("*")):
        if path.is_file() and path.suffix in (
                ".md", ".json", ".jsonl", ".anchor"):
            path.write_bytes(path.read_bytes()
                             .replace(b"\r\n", b"\n")
                             .replace(b"\n", b"\r\n"))


class NewlineGate(unittest.TestCase):
    def test_every_shipped_text_write_pins_newline(self):
        used = set()
        bad = []
        for rel, line, kind in shipped_violations():
            if (rel, kind) in ALLOWLIST:
                used.add((rel, kind))
            else:
                bad.append(f"{rel}:{line} {kind}")
        self.assertEqual(
            bad, [],
            "text write without newline=\"\\n\" (Windows would "
            "write CRLF; hash-chained/sealed/manifest bytes "
            "must be platform-identical):\n" + "\n".join(bad))
        stale = set(ALLOWLIST) - used
        self.assertEqual(
            stale, set(), f"stale newline allowlist: {stale}")

    def test_scanner_flags_and_clears_the_right_calls(self):
        flagged = [
            "open(p, 'w', encoding='utf-8')\n",
            "p.write_text(t, encoding='utf-8')\n",
            "p.open('a', encoding='utf-8')\n",
            "import os\nos.fdopen(fd, 'w', encoding='utf-8')\n",
            "open(p, 'w', encoding='utf-8', newline=None)\n",
            "open(p, 'w', encoding='utf-8', newline='\\r\\n')\n",
        ]
        for src in flagged:
            self.assertTrue(violations_in_source(src), src)
        clean = [
            "open(p, 'w', encoding='utf-8', newline='\\n')\n",
            "p.write_text(t, encoding='utf-8', newline='\\n')\n",
            "open(p, 'wb')\n",
            "open(p, encoding='utf-8')\n",
            "p.read_text(encoding='utf-8')\n",
        ]
        for src in clean:
            self.assertEqual(violations_in_source(src), [], src)


class CrlfSkillStore(unittest.TestCase):
    def _store_with_skill(self, tmp):
        root = pathlib.Path(tmp) / "store"
        store = SkillStore(root)
        store.propose("demo-skill", "does a thing",
                      "# Steps\n\n1. one\n2. two\n", "sess-1")
        return root, store

    def test_windows_written_store_verifies_not_tampered(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _store = self._store_with_skill(tmp)
            _crlfify(root)
            reopened = SkillStore(root)
            self.assertEqual(
                reopened.index(),
                [{"name": "demo-skill",
                  "description": "does a thing",
                  "state": "quarantine"}])
            self.assertTrue(reopened.audit()["ok"])
            self.assertTrue(reopened.verify("demo-skill"))
            self.assertIn(
                "1. one",
                reopened.load("demo-skill",
                              allow_quarantine=True))

    def test_outcome_on_crlf_store_works_and_self_heals_lf(self):
        # The evolution-demo crash: record_outcome verifies
        # first, which raised on the CRLF frontmatter.
        with tempfile.TemporaryDirectory() as tmp:
            root, _store = self._store_with_skill(tmp)
            _crlfify(root)
            reopened = SkillStore(root)
            reopened.register_evidence(
                "sess-2", "evidence:crlf:1", True)
            meta = reopened.record_outcome(
                "demo-skill", True, "sess-2", "evidence:crlf:1")
            self.assertEqual(len(meta["outcomes"]), 1)
            skill_md = (root / "skills" / "demo-skill"
                        / "SKILL.md").read_bytes()
            self.assertNotIn(b"\r\n", skill_md)
            self.assertTrue(SkillStore(root).verify("demo-skill"))

    def test_genuine_tamper_in_crlf_store_still_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root, _store = self._store_with_skill(tmp)
            _crlfify(root)
            skill_md = root / "skills" / "demo-skill" / "SKILL.md"
            skill_md.write_bytes(skill_md.read_bytes().replace(
                b"1. one", b"1. evil"))
            reopened = SkillStore(root)
            self.assertEqual(reopened.index()[0]["state"],
                             "tampered")
            self.assertFalse(reopened.audit()["ok"])
            with self.assertRaises(SkillGateError):
                reopened.verify("demo-skill")

    def test_crlf_body_proposes_with_same_hash_as_lf(self):
        with tempfile.TemporaryDirectory() as tmp:
            lf = SkillStore(pathlib.Path(tmp) / "lf")
            crlf = SkillStore(pathlib.Path(tmp) / "crlf")
            a = lf.propose("s", "d", "# A\n\nbody\n", "sess")
            b = crlf.propose("s", "d", "# A\r\n\r\nbody\r\n",
                             "sess")
            self.assertEqual(a["content_sha256"],
                             b["content_sha256"])
            self.assertTrue(crlf.verify("s"))


class EvolutionDemoCrlf(unittest.TestCase):
    def test_demo_then_crlf_store_still_audits_ok(self):
        from mothership_evolution import run_seeded_adaptation
        with tempfile.TemporaryDirectory() as tmp:
            result = run_seeded_adaptation(
                pathlib.Path(tmp) / "demo")
            self.assertEqual(result["heldout_after"]["score"], 1.0)
            stores = list(pathlib.Path(tmp).rglob("skills-root"))
            self.assertTrue(stores)
            for store_root in stores:
                _crlfify(store_root)
                audit = SkillStore(store_root).audit()
                self.assertTrue(audit["ok"], audit)
                self.assertEqual(audit["tampered"], [])


if __name__ == "__main__":
    unittest.main()

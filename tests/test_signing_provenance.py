"""Signing/provenance wiring guards (Lane C, v0.10.1).

These tests pin the honest state docs/SIGNING.md describes:
provenance attestation + checked SBOM in CI, no code signing,
no CI release publishing, splash viewport, settings spacing
tokens, and the except-pass baseline gate. Text-level workflow
assertions on purpose: the repo is standard-library only, so
no YAML parser is available in CI.
"""

import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


def load_lint():
    spec = importlib.util.spec_from_file_location(
        "lint_except_pass", ROOT / "tools" / "lint_except_pass.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class DesktopAttestationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workflow = read(".github/workflows/desktop.yml")

    def test_attestation_permissions_job_scoped(self):
        self.assertIn("id-token: write", self.workflow)
        self.assertIn("attestations: write", self.workflow)
        # CI must still be unable to publish a release.
        self.assertNotIn("contents: write", self.workflow)

    def test_attest_step_guarded_on_bundles_existing(self):
        self.assertIn(
            "actions/attest-build-provenance@v2", self.workflow)
        self.assertIn(
            "if: steps.bundles.outputs.found == 'true'",
            self.workflow)
        self.assertIn("subject-path:", self.workflow)

    def test_bundle_finder_portable_to_macos_bash32(self):
        # v0.10.6 desktop run 50564794433: the macOS job died
        # at "Find bundles to attest" because macOS runners
        # ship bash 3.2, which has no globstar. The finder
        # must stay find-based, and attestation must consume
        # the exact list the finder printed.
        self.assertNotIn("shopt -s", self.workflow)
        self.assertIn(
            "find src-tauri/target -type f", self.workflow)
        self.assertIn(
            "subject-path: ${{ steps.bundles.outputs.files }}",
            self.workflow)

    def test_still_unsigned(self):
        self.assertIn(
            'TAURI_SIGNING_PRIVATE_KEY: ""', self.workflow)


class SbomCiTest(unittest.TestCase):
    def test_test_workflow_generates_checks_uploads_sbom(self):
        workflow = read(".github/workflows/test.yml")
        self.assertIn("tools/sbom.py", workflow)
        self.assertIn("--check mothership.sbom.cdx.json", workflow)
        self.assertIn("name: mothership-sbom", workflow)
        # Best-known green config (v0.10.14/v0.10.15): test
        # runs on main and on release tags, macos-latest.
        self.assertIn("branches: [main]", workflow)
        self.assertIn('tags: ["v*"]', workflow)
        self.assertIn("macos-latest", workflow)
        self.assertNotIn("contents: write", workflow)

    def test_no_release_publishing_workflow(self):
        workflows = sorted(
            p.name for p in
            (ROOT / ".github" / "workflows").glob("*.yml"))
        self.assertEqual(workflows, ["desktop.yml", "test.yml"])

    def test_sbom_generate_and_check_round_trip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "version.py").write_text(
                '__version__ = "0.0.0"\n', encoding="utf-8")
            out = root / "sbom.json"
            gen = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "sbom.py"),
                 "--root", tmp, "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(gen.returncode, 0, gen.stderr)
            check = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "sbom.py"),
                 "--check", str(out)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertIn("CycloneDX", out.read_text(
                encoding="utf-8"))

    def test_sbom_counts_nested_target_fixture_not_build_output(self):
        # Reaudit v7.1: SBOM claimed 400, auditor regenerated
        # 402. Root cause was excluding every directory named
        # target at any depth, which dropped the shipped
        # examples/self-audit/target fixture. Build output is
        # only target/dist/node_modules at root or src-tauri.
        import json
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "version.py").write_text(
                '__version__ = "0.0.0"\n', encoding="utf-8")
            for rel in ("examples/self-audit/target/ledger.py",
                        "target/build.bin",
                        "src-tauri/target/build.bin",
                        "node_modules/pkg/index.js",
                        "SHA256SUMS"):
                path = root / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x\n", encoding="utf-8")
            out = root / "sbom.json"
            gen = subprocess.run(
                [sys.executable, str(ROOT / "tools" / "sbom.py"),
                 "--root", tmp, "--out", str(out)],
                capture_output=True, text=True, encoding="utf-8", errors="replace")
            self.assertEqual(gen.returncode, 0, gen.stderr)
            names = {c["name"] for c in
                     json.loads(out.read_text(encoding="utf-8"))
                     ["components"] if c["type"] == "file"}
            self.assertIn("examples/self-audit/target/ledger.py",
                          names)
            self.assertIn("SHA256SUMS", names)
            self.assertNotIn("target/build.bin", names)
            self.assertNotIn("src-tauri/target/build.bin", names)
            self.assertNotIn("node_modules/pkg/index.js", names)


class SigningDocHonestyTest(unittest.TestCase):
    def test_doc_keeps_unsigned_and_origin_only_limits(self):
        doc = read("docs/SIGNING.md")
        self.assertIn("nothing MotherShip ships today is", doc)
        self.assertIn("code-signed or notarized", doc)
        self.assertIn("proves workflow origin only", doc)
        self.assertIn("proven by completed desktop runs", doc)
        self.assertIn("attested desktop bundles do not", doc)
        self.assertNotIn("Sketch, not yet applied", doc)


class SplashAndSettingsTest(unittest.TestCase):
    def test_splash_has_viewport_meta(self):
        splash = read("src-tauri/splash/index.html")
        self.assertIn(
            '<meta name="viewport" '
            'content="width=device-width, initial-scale=1">',
            splash)

    def test_settings_spacing_uses_tokens(self):
        css = read("ui/app-shell.css")
        self.assertIn("--space-sm:8px;", css)
        self.assertIn(
            "body.app-shell .setting{padding:var(--space-sm) 0;"
            "gap:var(--card-gap)}", css)
        self.assertIn(
            "body.app-shell #view-settings.active"
            "{gap:var(--card-gap)}", css)


class ExceptPassLintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.lint = load_lint()

    def test_bare_site_detected(self):
        sites = self.lint.scan_source(
            "try:\n    x()\nexcept OSError:\n    pass\n")
        self.assertEqual(sites, [(3, False)])

    def test_comment_justifies(self):
        for source in (
                "try:\n    x()\nexcept OSError:  # best effort\n"
                "    pass\n",
                "try:\n    x()\nexcept OSError:\n"
                "    # already gone; nothing to clean up\n"
                "    pass\n",
                "try:\n    x()\nexcept OSError:\n"
                "    pass  # best effort\n"):
            sites = self.lint.scan_source(source)
            self.assertEqual(sites, [(3, True)], source)

    def test_logged_handler_not_counted(self):
        sites = self.lint.scan_source(
            "try:\n    x()\nexcept OSError:\n"
            "    log.warning('nope')\n")
        self.assertEqual(sites, [])

    def test_new_site_over_baseline_fails(self):
        found = {"mothership_app/new.py": [(1, False)]}
        _, _, failures = self.lint.check(found)
        self.assertEqual(
            failures, [("mothership_app/new.py", 1, 0)])

    def test_core_tree_within_baseline(self):
        found = self.lint.scan_tree(ROOT)
        total, unjustified, failures = self.lint.check(found)
        self.assertEqual(failures, [])
        self.assertLessEqual(
            unjustified, sum(self.lint.BASELINE.values()))
        self.assertGreaterEqual(total, unjustified)

    def test_policy_documented(self):
        self.assertIn(
            "tools/lint_except_pass.py", read("CONTRIBUTING.md"))


if __name__ == "__main__":
    unittest.main()

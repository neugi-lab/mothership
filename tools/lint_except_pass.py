#!/usr/bin/env python3
"""Lint bare ``except: pass`` sites in the core surfaces.

Policy (CONTRIBUTING.md): silently swallowing an exception in
``mothership_app`` / ``mothership_mcp`` must carry a comment on
the ``except`` line, between it and the ``pass``, or on the
``pass`` line explaining why ignoring it is safe -- or log it
instead of passing. Existing unjustified sites are grandfathered
in BASELINE below (per-file counts, frozen at v0.10.1); the
checker fails only when a file exceeds its baseline, i.e. a NEW
unjustified site appears. Shrinking a baseline is welcome: lower
the number in the same change that removes the site. Raising a
baseline to make CI pass is not.

Usage:
  python3 tools/lint_except_pass.py [--root DIR] [--report]
  python3 tools/lint_except_pass.py PATH [PATH ...]

With explicit PATHs the baseline does not apply: any unjustified
site fails. Exit 0 = within baseline, 1 = new site(s), 2 = error.
"""

import argparse
import ast
import io
import sys
import tokenize
from pathlib import Path

CORE_DIRS = ("mothership_app", "mothership_mcp")

# Unjustified except-pass counts per file at v0.10.1. Only ever
# lower these (see module docstring).
BASELINE = {
    "mothership_app/app_server.py": 3,
    "mothership_app/browser_control.py": 4,
    "mothership_app/discuss_flow.py": 2,
    "mothership_app/mcp_registry.py": 2,
    "mothership_app/voice_keyless.py": 3,
    "mothership_app/wingman.py": 1,
    "mothership_mcp/client.py": 5,
    "mothership_mcp/launch.py": 1,
}


def _comment_lines(source):
    lines = set()
    try:
        tokens = tokenize.generate_tokens(
            io.StringIO(source).readline)
        for tok in tokens:
            if tok.type == tokenize.COMMENT:
                lines.add(tok.start[0])
    except (tokenize.TokenError, SyntaxError):
        pass
    return lines


def scan_source(source, name="<source>"):
    """Return list of (lineno, justified) except-pass sites."""
    tree = ast.parse(source, filename=name)
    comments = _comment_lines(source)
    sites = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.ExceptHandler):
            continue
        if len(node.body) != 1 or not isinstance(
                node.body[0], ast.Pass):
            continue
        pass_line = node.body[0].lineno
        justified = any(
            line in comments
            for line in range(node.lineno, pass_line + 1))
        sites.append((node.lineno, justified))
    return sorted(sites)


def scan_tree(root, dirs=CORE_DIRS):
    """Map relative posix path -> list of (lineno, justified)."""
    root = Path(root)
    found = {}
    for dirname in dirs:
        base = root / dirname
        if not base.is_dir():
            continue
        for path in sorted(base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            sites = scan_source(
                path.read_text(encoding="utf-8"), str(path))
            if sites:
                found[path.relative_to(root).as_posix()] = sites
    return found


def check(found, baseline=BASELINE):
    """Return (total, unjustified, failures) for a scan result.

    failures is a list of (path, unjustified, allowed) for files
    over baseline.
    """
    total = sum(len(sites) for sites in found.values())
    unjustified = 0
    failures = []
    for path, sites in sorted(found.items()):
        bad = sum(1 for _, ok in sites if not ok)
        unjustified += bad
        allowed = baseline.get(path, 0)
        if bad > allowed:
            failures.append((path, bad, allowed))
    return total, unjustified, failures


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".",
                        help="repo root (default: cwd)")
    parser.add_argument("--report", action="store_true",
                        help="list every site, not just failures")
    parser.add_argument("paths", nargs="*",
                        help="explicit files/dirs; baseline off")
    args = parser.parse_args(argv)

    if args.paths:
        found = {}
        for raw in args.paths:
            path = Path(raw)
            files = (sorted(path.rglob("*.py"))
                     if path.is_dir() else [path])
            for file in files:
                sites = scan_source(
                    file.read_text(encoding="utf-8"), str(file))
                if sites:
                    found[file.as_posix()] = sites
        baseline = {}
    else:
        found = scan_tree(args.root)
        baseline = BASELINE

    total, unjustified, failures = check(found, baseline)
    if args.report:
        for path, sites in sorted(found.items()):
            for lineno, justified in sites:
                mark = "justified" if justified else "bare"
                print(f"{path}:{lineno}: except-pass ({mark})")
    print(f"except-pass in core surfaces: {total} total, "
          f"{unjustified} without a justifying comment, "
          f"baseline allows {sum(baseline.values())}")
    for path, bad, allowed in failures:
        print(f"FAIL {path}: {bad} unjustified except-pass, "
              f"baseline {allowed} -- add a comment saying why "
              f"ignoring is safe, or log instead of pass",
              file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())

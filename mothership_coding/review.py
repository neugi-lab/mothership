"""Structured diff review (Lane I).

Absorbed patterns: /review + automated PR review (Codex, Cursor
Bugbot), deterministic guardrails before model opinion (SWE-agent
ACI, OpenHands security analyzer — deterministic first, because an
LLM analyzer can be injected by the diff it reads). Every finding
quotes the exact diff line verbatim with file+line, so a finding is
proof-carrying: the reviewer cannot invent a line that is not in
the diff. Verdict: block (must fix / human decision), warn, pass.
A model-written review may be layered on top by the integrator,
but it can never remove a deterministic block.
"""
import re

from ._common import CodingError, redact_secrets

__all__ = ["review_diff", "parse_unified_diff"]

_SECRET = re.compile(
    r"(?i)(api[_-]?key|secret|token|password)\s*[:=]\s*['\"][^'\"]{8,}['\"]"
    r"|\b(sk-[A-Za-z0-9_-]{16,}|ghp_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b")
_RISKY = [
    (re.compile(r"\beval\s*\(|\bexec\s*\("), "eval/exec of dynamic code"),
    (re.compile(r"shell\s*=\s*True"), "subprocess shell=True"),
    (re.compile(r"\bos\.system\s*\("), "os.system shell call"),
    (re.compile(r"pickle\.loads?\s*\("), "pickle deserialization"),
    (re.compile(r"verify\s*=\s*False"), "TLS verification disabled"),
    (re.compile(r"rm\s+-rf\s+/"), "recursive delete from root"),
    (re.compile(r"curl[^|]*\|\s*(sh|bash)"), "curl piped to shell"),
]
_TODO = re.compile(r"\b(TODO|FIXME|XXX|HACK)\b")
_TEST_PATH = re.compile(r"(^|/)(tests?|spec)(/|_)|(_test|test_|\.test\.|\.spec\.)")


def parse_unified_diff(diff_text):
    """Parse into [{file, added:[(lineno,text)], removed:[...]}].
    Malformed input refuses rather than reviewing a guess."""
    if not isinstance(diff_text, str) or not diff_text.strip():
        raise CodingError("empty diff refused")
    files, current, new_line = [], None, 0
    in_hunk = False
    remain_old = remain_new = 0
    pending_old = None
    for raw in diff_text.splitlines():
        # File headers only outside a hunk (P2-5): inside a hunk
        # an added line whose content starts with "++" arrives as
        # "++++eval(...)" and is content, not a header; the old
        # parser skipped it and the risky line was never reviewed.
        if not in_hunk and raw.startswith("--- "):
            old_path = raw[4:].strip()
            pending_old = old_path[2:] \
                if old_path.startswith("a/") else old_path
        elif not in_hunk and raw.startswith("+++ "):
            path = raw[4:].strip()
            path = path[2:] if path.startswith("b/") else path
            current = {"file": path, "old_file": pending_old,
                       "added": [], "removed": []}
            pending_old = None
            files.append(current)
        elif raw.startswith("@@"):
            m = re.search(
                r"-(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))?", raw)
            if not m or current is None:
                raise CodingError(f"malformed hunk header: {raw}")
            new_line = int(m.group(3))
            remain_old = int(m.group(2) or 1)
            remain_new = int(m.group(4) or 1)
            in_hunk = True
        elif raw.startswith("diff --git "):
            in_hunk = False
        elif current is not None and in_hunk \
                and raw.startswith("+"):
            current["added"].append((new_line, raw[1:]))
            new_line += 1
            remain_new -= 1
        elif current is not None and in_hunk \
                and raw.startswith("-"):
            current["removed"].append((None, raw[1:]))
            remain_old -= 1
        elif current is not None and in_hunk \
                and raw.startswith(" "):
            new_line += 1
            remain_old -= 1
            remain_new -= 1
        if in_hunk and remain_old <= 0 and remain_new <= 0:
            in_hunk = False
    if not files:
        raise CodingError("no file hunks found in diff")
    return files


def review_diff(diff_text, max_added_lines=800):
    files = parse_unified_diff(diff_text)
    findings = []

    def add(severity, rule, file, line, quote, message):
        findings.append({"severity": severity, "rule": rule,
                         "file": file, "line": line,
                         "quote": redact_secrets(quote.strip()[:200]),
                         "message": message})

    total_added = sum(len(f["added"]) for f in files)
    source_changed, tests_changed = [], []
    for f in files:
        path = f["file"]
        if path == "/dev/null":
            # Whole-file deletion: judge it by the OLD path, so
            # deleting a test file outright cannot skip the
            # test-deletion guard by naming /dev/null.
            path = f.get("old_file") or path
            if path == "/dev/null":
                continue
        # Savant run1 P2: test-file identity came only from
        # the new path (old_file consulted only for
        # /dev/null), so renaming a test file to a non-test
        # path skipped the test-deletion guard entirely.
        # Either side being a test path makes it a test
        # change and arms the guard.
        old_path = f.get("old_file") or ""
        is_test = bool(_TEST_PATH.search(path)
                       or (old_path != "/dev/null"
                           and _TEST_PATH.search(old_path)))
        (tests_changed if is_test
         else source_changed).append(path)
        if f["removed"] and is_test:
            # Test deletion blocks on test/assert counts alone
            # (Savant P1 #8): deleting tests and adding the same
            # number of filler lines used to pass because the
            # guard also demanded a net line decrease. Filler --
            # including trivial ``assert True`` padding and
            # comment lines mentioning assert -- is not a
            # replacement test.
            def _counts(lines):
                defs = asserts = 0
                for _ln, text in lines:
                    stripped = text.strip()
                    if not stripped or stripped.startswith(
                            ("#", "//", "*")):
                        continue
                    if re.search(r"\bdef test_|\btest\s*\(|"
                                 r"\bit\s*\(", text):
                        defs += 1
                    if re.search(r"\bassert\b|\bexpect\s*\(",
                                 text) and not re.search(
                            r"\bassert\s+(True|1)\s*(#.*)?$",
                            stripped):
                        asserts += 1
                return defs, asserts

            removed_defs, removed_asserts = _counts(f["removed"])
            added_defs, added_asserts = _counts(f["added"])
            if removed_defs > added_defs \
                    or removed_asserts > added_asserts \
                    or (not f["added"] and any(
                        text.strip()
                        for _ln, text in f["removed"])):
                add("block", "test-deletion", path, None,
                    f["removed"][0][1],
                    "test file content deleted without equivalent "
                    "replacement; deleting tests to go green is "
                    "refused")
        for lineno, text in f["added"]:
            if _SECRET.search(text):
                add("block", "secret-in-diff", path, lineno, text,
                    "possible secret committed in diff")
            for pat, why in _RISKY:
                if pat.search(text):
                    add("block", "risky-api", path, lineno, text, why)
            if _TODO.search(text):
                add("warn", "todo-added", path, lineno, text,
                    "TODO/FIXME added; track it or resolve it")
            if len(text) > 240:
                add("warn", "very-long-line", path, lineno, text[:80],
                    "added line over 240 chars; readability/minified?")
    if source_changed and not tests_changed:
        add("warn", "no-test-change", source_changed[0], None,
            source_changed[0],
            "source changed with no test change; state why existing "
            "tests cover it")
    if total_added > max_added_lines:
        add("warn", "large-diff", files[0]["file"], None,
            f"{total_added} added lines",
            f"diff adds {total_added} lines (cap {max_added_lines}); "
            "split for reviewability")
    verdict = ("block" if any(f["severity"] == "block" for f in findings)
               else "warn" if findings else "pass")
    return {"verdict": verdict, "findings": findings,
            "files": [f["file"] for f in files],
            "added_lines": total_added,
            "removed_lines": sum(len(f["removed"]) for f in files),
            "note": "deterministic review; a model review may add "
                    "findings but never remove a block"}

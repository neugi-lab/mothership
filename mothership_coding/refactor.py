"""Safe refactor: verified rename (Lane I).

Absorbed patterns: IDE/LSP rename semantics (rename the symbol,
not the string), preview-diff-before-apply (Cline/Codex), and
parse verification after edit (LSP diagnostics loop). Python
renames go through the tokenizer, so only NAME tokens change —
strings, comments, attribute names and keyword-argument
names are untouched, and the result must re-parse. Collision
with an existing name in any touched file refuses the rename.
Non-Python files are refused rather than word-boundary-guessed:
an unverified rename is worse than none (a real LSP provider can
extend this seam per language).

The rename produces a PatchSet; applying it still needs the
hash-bound human approval from patch.py. Nothing here writes.
"""
import ast
import io
import keyword
import pathlib
import re
import tokenize

from ._common import CodingError, resolve_in_workspace, safe_relpath
from .patch import PatchSet, replace_exact

__all__ = ["plan_rename"]

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


def _rename_in_text(text, old, new, rel):
    """Token-level rename. Returns (new_text, count)."""
    try:
        tokens = list(tokenize.generate_tokens(
            io.StringIO(text).readline))
    except tokenize.TokenError as exc:
        raise CodingError(f"{rel} does not tokenize: {exc}")
    lines = text.splitlines(keepends=True)
    edits, count = [], 0
    prev_sig = None
    for idx, tok in enumerate(tokens):
        if tok.type == tokenize.NAME and tok.string == old:
            # Attribute names (c.old) and keyword-argument names
            # (f(old=1)) are another object's API, not this
            # symbol (P2-4); renaming them breaks callers.
            nxt = next((t for t in tokens[idx + 1:]
                        if t.type not in (tokenize.NL,
                                          tokenize.COMMENT,
                                          tokenize.INDENT,
                                          tokenize.DEDENT)),
                       None)
            is_attribute = prev_sig is not None and \
                prev_sig.type == tokenize.OP and \
                prev_sig.string == "."
            is_kwarg = nxt is not None and \
                nxt.type == tokenize.OP and nxt.string == "=" and \
                prev_sig is not None and prev_sig.string in ("(", ",")
            if not is_attribute and not is_kwarg:
                edits.append(tok)
                count += 1
        if tok.type not in (tokenize.NL, tokenize.COMMENT,
                            tokenize.INDENT, tokenize.DEDENT,
                            tokenize.NEWLINE):
            prev_sig = tok
    # Apply right-to-left so offsets stay valid.
    for tok in sorted(edits, key=lambda t: (t.start[0], t.start[1]),
                      reverse=True):
        row, col = tok.start
        line = lines[row - 1]
        assert line[col:col + len(old)] == old
        lines[row - 1] = line[:col] + new + line[col + len(old):]
    return "".join(lines), count


def plan_rename(root, files, old, new):
    """Plan a symbol rename across Python files.

    Returns {patch_set, preview_diff, occurrences, files_touched}.
    Refuses: invalid/keyword names, old==new, non-Python files,
    name collisions, files that do not parse before or after,
    and renames with zero occurrences (nothing to do is an error,
    not a silent success)."""
    root = pathlib.Path(root).resolve()
    if not _IDENT.match(old or "") or not _IDENT.match(new or ""):
        raise CodingError("old/new must be valid identifiers")
    if keyword.iskeyword(old) or keyword.iskeyword(new):
        raise CodingError("cannot rename to/from a Python keyword")
    if old == new:
        raise CodingError("old == new is a no-op; refused")
    if not files:
        raise CodingError("rename needs at least one file")
    ops, occurrences, touched = [], 0, []
    for rel in files:
        rel = safe_relpath(rel)
        if not rel.endswith(".py"):
            raise CodingError(
                f"verified rename covers Python only; {rel} refused "
                "(needs an LSP provider for its language)")
        target = resolve_in_workspace(root, rel, must_exist=True)
        text = target.read_text(encoding="utf-8")
        try:
            ast.parse(text, filename=rel)
        except SyntaxError as exc:
            raise CodingError(f"{rel} does not parse before rename: {exc}")
        # Collision: new name already a NAME token in this file.
        names = {tok.string for tok in tokenize.generate_tokens(
            io.StringIO(text).readline) if tok.type == tokenize.NAME}
        if new in names:
            raise CodingError(
                f"rename collision: {new!r} already exists in {rel}")
        new_text, count = _rename_in_text(text, old, new, rel)
        if count == 0:
            continue
        try:
            ast.parse(new_text, filename=rel)
        except SyntaxError as exc:
            raise CodingError(f"{rel} would not parse after rename: {exc}")
        # Whole-file exact replace: old text occurs once by
        # construction (the entire file), hash-bound via PatchSet.
        ops.append(replace_exact(rel, text, new_text))
        occurrences += count
        touched.append(rel)
    if occurrences == 0:
        raise CodingError(f"symbol {old!r} not found in given files")
    patch_set = PatchSet(root, ops)
    return {"patch_set": patch_set,
            "preview_diff": patch_set.preview_diff(),
            "occurrences": occurrences, "files_touched": touched,
            "old": old, "new": new}

"""Token-frugal repo map (Lane I).

Absorbed pattern: Aider's repo map — extract symbol definitions and
references, rank files with personalized PageRank biased toward the
files being edited, render signatures only (bodies elided), fit to
a token budget. Reimplemented from the idea with stdlib only:
Python via ast, other languages via conservative regex signatures
(labelled lower-confidence). No tree-sitter dependency, no
embeddings index (Cursor-style indexing stays TUNDA: cost/privacy).

The map is an index for choosing what to read next, never proof of
what code does; every entry carries file+line so claims can be
verified by reading the real lines. Content hashes invalidate the
cache key when any file changes.
"""
import ast
import pathlib
import re

from ._common import CodingError, estimate_tokens, sha256_bytes

__all__ = ["build_repo_map", "extract_symbols"]

_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
              "dist", "build", ".tox", ".mypy_cache"}
_PY = {".py"}
_GENERIC = {".js", ".jsx", ".ts", ".tsx", ".go", ".rs", ".java",
            ".c", ".h", ".cpp", ".hpp", ".rb", ".php"}
_GENERIC_DEF = re.compile(
    r"^\s*(?:export\s+)?(?:async\s+)?(?:function|func|fn|class|"
    r"interface|struct|enum|trait|type|def)\s+([A-Za-z_][\w]*)")
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")


def _py_symbols(text):
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [], set()
    defs, refs = [], set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            args = ", ".join(a.arg for a in node.args.args)
            defs.append((node.name, node.lineno,
                         f"def {node.name}({args})"))
        elif isinstance(node, ast.ClassDef):
            defs.append((node.name, node.lineno, f"class {node.name}"))
        elif isinstance(node, ast.Name):
            refs.add(node.id)
        elif isinstance(node, ast.Attribute):
            refs.add(node.attr)
    return defs, refs


def _generic_symbols(text):
    defs, refs = [], set(_IDENT.findall(text))
    for i, line in enumerate(text.splitlines(), 1):
        m = _GENERIC_DEF.match(line)
        if m:
            defs.append((m.group(1), i, line.strip()[:100]))
    return defs, refs


def extract_symbols(path, text):
    suffix = pathlib.Path(path).suffix.lower()
    if suffix in _PY:
        return _py_symbols(text)
    if suffix in _GENERIC:
        return _generic_symbols(text)
    return [], set()


def _pagerank(nodes, edges, personalization, damping=0.85, iters=60):
    """Personalized PageRank, power iteration, stdlib only."""
    n = len(nodes)
    if n == 0:
        return {}
    rank = {node: 1.0 / n for node in nodes}
    pers_total = sum(personalization.values()) or 1.0
    pers = {node: personalization.get(node, 0.0) / pers_total
            for node in nodes}
    out_weight = {node: sum(edges.get(node, {}).values()) for node in nodes}
    for _ in range(iters):
        dangling = sum(rank[node] for node in nodes
                       if out_weight[node] == 0)
        new = {}
        for node in nodes:
            incoming = sum(
                rank[src] * w / out_weight[src]
                for src, outs in edges.items()
                for dst, w in outs.items() if dst == node)
            new[node] = (1 - damping) * pers[node] + damping * (
                incoming + dangling * pers[node])
        if max(abs(new[k] - rank[k]) for k in nodes) < 1e-9:
            rank = new
            break
        rank = new
    return rank


def build_repo_map(root, focus_files=(), token_budget=1024,
                   max_files=2000, max_file_bytes=512_000):
    """Ranked signature map fitting ~token_budget estimated tokens.

    Returns dict with rendered text, entries (file/line/signature/
    rank), cache_key (hash of all scanned contents), and honest
    metadata (estimate label, files scanned/skipped)."""
    root = pathlib.Path(root).resolve()
    if not root.is_dir():
        raise CodingError("repo map root is not a directory")
    if token_budget < 16:
        raise CodingError("token_budget too small to be meaningful")
    focus = {str(f).replace("\\", "/") for f in focus_files}
    files, skipped = [], 0
    from mothership_workspace.confined_fs import (
        alias_component, is_secret_name, is_skip_dir_name)
    for path in sorted(root.rglob("*")):
        parts = path.relative_to(root).parts
        if any(is_skip_dir_name(part)
               or alias_component(part) for part in parts):
            continue
        if is_secret_name(path.name):
            continue
        if not path.is_file() or path.is_symlink():
            continue
        if path.suffix.lower() not in _PY | _GENERIC:
            continue
        if len(files) >= max_files:
            skipped += 1
            continue
        files.append(path)
    per_file, hashes = {}, []
    for path in files:
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        hashes.append(rel + ":" + sha256_bytes(data))
        if len(data) > max_file_bytes or b"\x00" in data:
            skipped += 1
            continue
        try:
            text = data.decode("utf-8")
        except UnicodeDecodeError:
            skipped += 1
            continue
        defs, refs = extract_symbols(rel, text)
        per_file[rel] = {"defs": defs, "refs": refs}
    defines = {}
    for rel, info in per_file.items():
        for name, _line, _sig in info["defs"]:
            defines.setdefault(name, set()).add(rel)
    edges = {rel: {} for rel in per_file}
    for rel, info in per_file.items():
        for ref in info["refs"]:
            for dst in defines.get(ref, ()):
                if dst == rel:
                    weight = 0.1
                else:
                    weight = 1.0
                    if rel in focus:
                        weight *= 50.0   # Aider: chat-file refs dominate
                    if len(ref) >= 8 and ("_" in ref or
                                          any(c.isupper() for c in ref)):
                        weight *= 10.0   # specific identifiers
                    if len(defines[ref]) > 5:
                        weight *= 0.1    # too generic
                    if ref.startswith("_"):
                        weight *= 0.1
                edges[rel][dst] = edges[rel].get(dst, 0.0) + weight
    personalization = {rel: (100.0 / max(1, len(focus)) if rel in focus
                             else 1.0) for rel in per_file}
    ranks = _pagerank(list(per_file), edges, personalization)
    entries = []
    for rel, info in per_file.items():
        for name, line, sig in info["defs"]:
            entries.append({"file": rel, "line": line, "name": name,
                            "signature": sig,
                            "rank": round(ranks.get(rel, 0.0), 6)})
    entries.sort(key=lambda e: (-e["rank"], e["file"], e["line"]))
    rendered, used = [], 0
    for entry in entries:
        line = f"{entry['file']}:{entry['line']}: {entry['signature']}"
        cost = estimate_tokens(line + "\n")
        if used + cost > token_budget and rendered:
            continue
        rendered.append(line)
        used += cost
        if used >= token_budget:
            break
    return {"text": "\n".join(rendered),
            "entries": entries[:len(rendered)],
            "estimated_tokens": used,
            "token_estimate_note": "chars/4 estimate, not a tokenizer count",
            "files_scanned": len(per_file), "files_skipped": skipped,
            "cache_key": sha256_bytes("\n".join(hashes).encode())}

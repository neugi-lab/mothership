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
import os
import pathlib
import re
import shutil

from ._common import CodingError, estimate_tokens, sha256_bytes

__all__ = ["build_repo_map", "extract_symbols",
           "census_code_graph", "sync_code_graph",
           "explore_code_graph", "measure_code_graph_saving"]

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


def _scan_files(root, max_files=2000):
    """The one file census for repo map + code graph: same skip
    dirs, secret-name refusal, symlink refusal, language set."""
    from mothership_portable_lock import is_reparse_point
    from mothership_workspace.confined_fs import (
        alias_component, is_secret_name, is_skip_dir_name)
    files, skipped = [], 0
    # os.walk with pruning: rglob descends into Windows
    # junctions (is_symlink False) and indexed outside files
    # (audit v0.10.23 #16).
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(
            d for d in dirnames
            if not is_skip_dir_name(d)
            and not alias_component(d)
            and not is_reparse_point(pathlib.Path(dirpath) / d))
        for name in sorted(filenames):
            path = pathlib.Path(dirpath) / name
            if alias_component(name) or is_secret_name(name):
                continue
            if is_reparse_point(path) or not path.is_file():
                continue
            if path.suffix.lower() not in _PY | _GENERIC:
                continue
            if len(files) >= max_files:
                skipped += 1
                continue
            files.append(path)
    return files, skipped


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
    files, skipped = _scan_files(root, max_files)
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


# -- local code graph (lane E, SpannerCG pattern absorbed) ----------
# Census -> index -> sync -> explore, reimplemented locally with
# stdlib only: no Spanner/Omni dependency, no embeddings, no
# network. Python symbols/calls/imports come from the CPython AST
# (compiler-verified syntax; a call edge is labelled ast-verified
# only when the callee resolves to exactly one in-repo definition
# or a same-file definition, otherwise it stays a named reference
# with lower confidence). Other languages keep the conservative
# regex signatures above, labelled regex. If a SCIP indexer binary
# happens to be installed it is reported, never required and never
# run implicitly: indexing stays an explicit human act.
# Every rendered line carries file:line; the graph is an index for
# choosing what to read next, never proof of behaviour. Content
# hashes make staleness detectable: sync_code_graph re-censuses
# hashes only and names changed/added/removed files.


def _py_graph(rel, text):
    """Symbols, call edges, import edges for one Python file."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return [], [], [], {}
    symbols, calls, imports, refs = [], [], [], {}

    def visit(node, scope):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef)):
                qual = f"{scope}.{child.name}" if scope \
                    else child.name
                args = ", ".join(a.arg for a in child.args.args)
                symbols.append({
                    "id": f"{rel}:{child.lineno}:{qual}",
                    "name": child.name, "qualname": qual,
                    "kind": "function", "file": rel,
                    "line": child.lineno,
                    "signature": f"def {qual}({args})",
                    "confidence": "ast-verified"})
                visit(child, qual)
            elif isinstance(child, ast.ClassDef):
                qual = f"{scope}.{child.name}" if scope \
                    else child.name
                symbols.append({
                    "id": f"{rel}:{child.lineno}:{qual}",
                    "name": child.name, "qualname": qual,
                    "kind": "class", "file": rel,
                    "line": child.lineno,
                    "signature": f"class {qual}",
                    "confidence": "ast-verified"})
                visit(child, qual)
            elif isinstance(child, ast.Import):
                for alias in child.names:
                    imports.append((alias.name, child.lineno, 0))
                visit(child, scope)
            elif isinstance(child, ast.ImportFrom):
                imports.append((child.module or "",
                                child.lineno, child.level or 0))
                for alias in child.names:
                    refs.setdefault(alias.name, child.lineno)
                visit(child, scope)
            elif isinstance(child, ast.Call):
                func = child.func
                callee = None
                if isinstance(func, ast.Name):
                    callee = func.id
                elif isinstance(func, ast.Attribute):
                    callee = func.attr
                if callee:
                    calls.append({
                        "caller_scope": scope or "<module>",
                        "callee": callee, "file": rel,
                        "line": child.lineno})
                    refs.setdefault(callee, child.lineno)
                visit(child, scope)
            else:
                if isinstance(child, ast.Name):
                    refs.setdefault(child.id, child.lineno)
                elif isinstance(child, ast.Attribute):
                    refs.setdefault(child.attr, child.lineno)
                visit(child, scope)

    visit(tree, "")
    return symbols, calls, imports, refs


def _module_to_file(module, level, from_rel, known_files):
    """Resolve a Python import to an in-repo file, or None."""
    if level:
        base = pathlib.PurePosixPath(from_rel).parent
        for _ in range(level - 1):
            base = base.parent
        parts = [p for p in base.parts if p not in (".", "")]
        if module:
            parts += module.split(".")
    else:
        if not module:
            return None
        parts = module.split(".")
    for end in range(len(parts), 0, -1):
        candidate = "/".join(parts[:end]) + ".py"
        if candidate in known_files:
            return candidate
        candidate = "/".join(parts[:end]) + "/__init__.py"
        if candidate in known_files:
            return candidate
    return None


def census_code_graph(root, max_files=2000, max_file_bytes=512_000):
    """Census + index: symbols, call/dependency edges, hashes.

    Returns a JSON-shaped graph dict. ``cache_key`` hashes every
    scanned file's content hash, so any edit changes the key.
    """
    root = pathlib.Path(root).resolve()
    if not root.is_dir():
        raise CodingError("code graph root is not a directory")
    files, skipped = _scan_files(root, max_files)
    file_info, texts = {}, {}
    for path in files:
        rel = path.relative_to(root).as_posix()
        data = path.read_bytes()
        file_info[rel] = {
            "sha256": sha256_bytes(data), "bytes": len(data),
            "language": "python" if path.suffix.lower() in _PY
            else path.suffix.lower().lstrip(".")}
        if len(data) > max_file_bytes or b"\x00" in data:
            skipped += 1
            continue
        try:
            texts[rel] = data.decode("utf-8")
        except UnicodeDecodeError:
            skipped += 1
    symbols, pending_calls, pending_imports = [], [], []
    refs_by_file = {}
    for rel, text in sorted(texts.items()):
        if rel.endswith(".py"):
            syms, calls, imports, refs = _py_graph(rel, text)
            pending_calls += calls
            pending_imports += [(rel, m, line, level)
                                 for m, line, level in imports]
        else:
            defs, refs = extract_symbols(rel, text)
            syms = [{"id": f"{rel}:{line}:{name}", "name": name,
                     "qualname": name, "kind": "symbol",
                     "file": rel, "line": line,
                     "signature": sig, "confidence": "regex"}
                    for name, line, sig in defs]
        symbols += syms
        refs_by_file[rel] = refs if isinstance(refs, dict) else {}
    by_name = {}
    for sym in symbols:
        by_name.setdefault(sym["name"], []).append(sym)
    by_qual = {(s["file"], s["qualname"]): s for s in symbols}
    edges = []
    for sym in symbols:
        edges.append({"kind": "defines", "src": sym["file"],
                      "dst": sym["id"], "file": sym["file"],
                      "line": sym["line"],
                      "confidence": sym["confidence"]})
    for call in pending_calls:
        caller = by_qual.get((call["file"], call["caller_scope"]))
        candidates = by_name.get(call["callee"], [])
        same_file = [c for c in candidates
                     if c["file"] == call["file"]]
        if len(same_file) == 1:
            target, confidence = same_file[0], "ast-verified"
        elif len(candidates) == 1:
            target, confidence = candidates[0], "ast-verified"
        elif candidates:
            target, confidence = None, "ambiguous-name"
        else:
            target, confidence = None, "external-or-builtin"
        edges.append({
            "kind": "calls",
            "src": caller["id"] if caller else call["file"],
            "dst": target["id"] if target
            else f"name:{call['callee']}",
            "callee": call["callee"], "file": call["file"],
            "line": call["line"], "confidence": confidence})
    known = set(file_info)
    for rel, module, line, level in pending_imports:
        target = _module_to_file(module, level, rel, known)
        edges.append({
            "kind": "imports", "src": rel,
            "dst": target or f"module:{module}",
            "module": module, "file": rel, "line": line,
            "confidence": "ast-verified" if target
            else "external-or-unresolved"})
    for rel, refs in refs_by_file.items():
        for ref in sorted(refs):
            ref_line = refs[ref]
            candidates = by_name.get(ref, [])
            if len(candidates) == 1 \
                    and candidates[0]["file"] != rel:
                edges.append({
                    "kind": "references", "src": rel,
                    "dst": candidates[0]["id"], "name": ref,
                    "file": rel, "line": ref_line,
                    "confidence": "name-unique"})
    # Dedupe repeated call/reference occurrences: one edge per
    # (kind, src, dst) with an occurrence count and the first
    # cited line, so explore answers stay token-frugal.
    deduped, seen_edges = [], {}
    for edge in edges:
        key = (edge["kind"], edge["src"], edge["dst"])
        if key in seen_edges:
            seen_edges[key]["count"] += 1
            continue
        edge = dict(edge, count=1)
        seen_edges[key] = edge
        deduped.append(edge)
    edges = deduped
    scip_bin = shutil.which("scip") or shutil.which("scip-python")
    cache_key = sha256_bytes("\n".join(
        f"{rel}:{info['sha256']}"
        for rel, info in sorted(file_info.items())).encode())
    return {
        "schema": "neugi-code-graph/v1", "root": str(root),
        "cache_key": cache_key, "files": file_info,
        "symbols": symbols, "edges": edges,
        "counts": {"files": len(file_info),
                   "files_indexed": len(texts),
                   "files_skipped": skipped,
                   "symbols": len(symbols), "edges": len(edges),
                   "calls": sum(1 for e in edges
                                if e["kind"] == "calls"),
                   "imports": sum(1 for e in edges
                                  if e["kind"] == "imports")},
        "scip": {"available": bool(scip_bin),
                 "binary": scip_bin,
                 "note": "SCIP indexer detected but not run "
                         "implicitly; run_scip_index is the "
                         "explicit human act"
                 if scip_bin else
                 "no SCIP indexer on PATH; Python references "
                 "are CPython-AST verified, other languages "
                 "regex-labelled"},
        "whole_estimated_tokens": sum(
            estimate_tokens(text) for text in texts.values()),
        "token_estimate_note":
            "chars/4 estimate, not a tokenizer count"}


def run_scip_index(root, out_path=None, timeout=120,
                   runner=None, which=None):
    """Explicit human act: run an installed SCIP indexer once.

    Never called implicitly by census/explore. The binary is
    resolved from PATH (scip-python preferred for Python trees,
    then scip), argv is fixed (no shell, no caller flags), the
    output must land inside the workspace root, and the result
    is reported with size+hash. Missing binary is an honest
    refusal, not a fabricated index.
    """
    import subprocess
    root = pathlib.Path(root).resolve()
    if not root.is_dir():
        raise CodingError("code graph root is not a directory")
    which = which or shutil.which
    binary = which("scip-python") or which("scip")
    if not binary:
        return {"ok": False, "available": False,
                "note": "no SCIP indexer on PATH; install "
                        "scip-python/scip explicitly, MotherShip "
                        "bundles none and runs none implicitly"}
    out = pathlib.Path(out_path).expanduser() if out_path \
        else root / "index.scip"
    if not out.is_absolute():
        out = root / out
    out = out.resolve()
    if root not in out.parents and out.parent != root:
        raise CodingError(
            "SCIP output must stay inside the workspace root")
    if pathlib.Path(binary).name.startswith("scip-python"):
        try:
            from version import __version__ as project_version
        except Exception:
            project_version = "0.0.0+unknown"
        argv = [binary, "index", "--cwd", str(root),
                "--output", str(out),
                "--project-name", "mothership",
                "--project-version", str(project_version)]
    else:
        argv = [binary, "index", "--output", str(out)]
    run = runner or (lambda a: subprocess.run(
        a, cwd=str(root), capture_output=True, text=True,
        timeout=timeout, encoding="utf-8", errors="replace"))
    try:
        proc = run(argv)
    except Exception as exc:
        return {"ok": False, "available": True,
                "binary": binary,
                "note": f"SCIP indexer failed to run: {exc}"}
    if getattr(proc, "returncode", 1) != 0 or not out.is_file() \
            or out.stat().st_size == 0:
        return {"ok": False, "available": True,
                "binary": binary,
                "returncode": getattr(proc, "returncode", None),
                "note": "SCIP indexer produced no index file; "
                        "AST/regex graph remains the index"}
    data = out.read_bytes()
    return {"ok": True, "available": True, "binary": binary,
            "output": str(out), "bytes": len(data),
            "sha256": sha256_bytes(data),
            "note": "explicit SCIP index run; graph answers "
                    "still cite file:line and label confidence"}


def sync_code_graph(root, graph, max_files=2000):
    """Staleness check: re-census hashes, name what changed."""
    root = pathlib.Path(root).resolve()
    if not root.is_dir():
        raise CodingError("code graph root is not a directory")
    files, _skipped = _scan_files(root, max_files)
    now = {}
    for path in files:
        rel = path.relative_to(root).as_posix()
        now[rel] = sha256_bytes(path.read_bytes())
    before = {rel: info["sha256"]
              for rel, info in (graph.get("files") or {}).items()}
    changed = sorted(rel for rel in now.keys() & before.keys()
                     if now[rel] != before[rel])
    added = sorted(now.keys() - before.keys())
    removed = sorted(before.keys() - now.keys())
    return {"fresh": not (changed or added or removed),
            "changed": changed, "added": added,
            "removed": removed,
            "stale_files": changed + added + removed}


def explore_code_graph(root, query, token_budget=1024, depth=2,
                       graph=None, max_files=2000):
    """One-door explore: relevant subgraph with file:line cites.

    Seeds are symbols/files matching the query tokens; BFS over
    call/import/reference/define edges (both directions) to
    ``depth`` hops; rendering fits ``token_budget`` estimated
    tokens and says so when truncated. A supplied graph is
    staleness-checked against the tree first and the result
    carries the verdict: stale answers are labelled, never
    silently presented as current.
    """
    if not isinstance(query, str) or not query.strip():
        raise CodingError("explore query is required")
    if token_budget < 16:
        raise CodingError("token_budget too small to be meaningful")
    if not isinstance(depth, int) or isinstance(depth, bool) \
            or not 0 <= depth <= 4:
        raise CodingError("depth must be an int within [0, 4]")
    staleness = None
    if graph is None:
        graph = census_code_graph(root, max_files=max_files)
        staleness = {"fresh": True, "changed": [], "added": [],
                     "removed": [], "stale_files": []}
    else:
        staleness = sync_code_graph(root, graph,
                                    max_files=max_files)
    tokens = [t.lower() for t in re.findall(
        r"[A-Za-z_][A-Za-z0-9_]{1,}", query)]
    symbols = {s["id"]: s for s in graph["symbols"]}
    seeds = set()
    seeded_files = set()
    for sym in graph["symbols"]:
        if any(t in sym["qualname"].lower() for t in tokens):
            seeds.add(sym["id"])
            seeded_files.add(sym["file"])
    # File-name seeds only where no symbol matched, otherwise
    # one exact symbol would drag in every symbol of its file.
    for rel in graph["files"]:
        if rel not in seeded_files and any(
                t in rel.lower() for t in tokens):
            seeds.add(rel)
    adjacency = {}
    file_symbols = {}
    for edge in graph["edges"]:
        if edge["kind"] == "defines":
            file_symbols.setdefault(edge["src"], []).append(
                edge["dst"])
            continue
        adjacency.setdefault(edge["src"], []).append(edge)
        adjacency.setdefault(edge["dst"], []).append(edge)
    reached = set(seeds)
    for seed in list(seeds):
        reached.update(file_symbols.get(seed, ()))
    frontier = set(reached)
    chosen_edges, chosen_ids = [], set()
    for _hop in range(depth):
        nxt = set()
        for node in frontier:
            for edge in adjacency.get(node, ()):
                other = edge["dst"] if edge["src"] == node \
                    else edge["src"]
                marker = id(edge)
                if marker not in chosen_ids:
                    chosen_ids.add(marker)
                    chosen_edges.append(edge)
                if other not in reached:
                    reached.add(other)
                    # Expand only through symbols: file/module/
                    # name nodes are terminals, otherwise one
                    # import edge fans out to a whole file and
                    # depth-2 reaches most of the repo.
                    if other in symbols:
                        nxt.add(other)
        frontier = nxt
        if not frontier:
            break
    chosen_symbols = [symbols[n] for n in sorted(reached)
                      if n in symbols]

    def seed_score(sym):
        qual = sym["qualname"].lower()
        name = sym["name"].lower()
        score = 0
        for token in tokens:
            if token == qual or token == name:
                score += 100
            elif token in qual:
                score += 40
            elif token in sym["file"].lower():
                score += 5
        return -score

    # Exact-name seeds render first so a tight token budget is
    # spent on the asked-for symbol and its nearest evidence,
    # not on whichever file sorts first alphabetically.
    chosen_symbols.sort(
        key=lambda s: (seed_score(s), s["file"], s["line"]))
    lines, used, truncated = [], 0, False
    for sym in chosen_symbols:
        line = (f"{sym['file']}:{sym['line']}: "
                f"{sym['signature']} [{sym['confidence']}]")
        cost = estimate_tokens(line + "\n")
        if used + cost > token_budget and lines:
            truncated = True
            continue
        lines.append(line)
        used += cost
    edge_lines = []
    for edge in chosen_edges:
        if edge["kind"] == "defines":
            continue
        line = (f"{edge['file']}:{edge['line']}: {edge['src']} "
                f"-{edge['kind']}-> {edge['dst']} "
                f"[{edge['confidence']}]")
        cost = estimate_tokens(line + "\n")
        if used + cost > token_budget and lines:
            truncated = True
            continue
        edge_lines.append(line)
        used += cost
    return {
        "query": query, "text": "\n".join(lines + edge_lines),
        "symbols": chosen_symbols,
        "edges": [e for e in chosen_edges
                  if e["kind"] != "defines"],
        "seeds": sorted(seeds), "depth": depth,
        "estimated_tokens": used, "token_budget": token_budget,
        "truncated": truncated,
        "whole_estimated_tokens":
            graph["whole_estimated_tokens"],
        "files_in_graph": graph["counts"]["files"],
        "cache_key": graph["cache_key"],
        "staleness": staleness, "scip": graph["scip"],
        "token_estimate_note": graph["token_estimate_note"],
        "label": "local code graph index (experimental); "
                 "verify by reading the cited file:line"}


def measure_code_graph_saving(root, query, token_budget=1024,
                              depth=2, max_files=2000):
    """Before/after measurement on a real tree, honestly labelled.

    Before: reading every indexed file whole (estimated tokens,
    one tool call per file). After: one explore call returning
    the subgraph. Estimates are chars/4, never tokenizer counts,
    and no vendor percentage is claimed as our result.
    """
    graph = census_code_graph(root, max_files=max_files)
    explored = explore_code_graph(
        root, query, token_budget=token_budget, depth=depth,
        graph=graph, max_files=max_files)
    whole = graph["whole_estimated_tokens"]
    sub = explored["estimated_tokens"]
    return {
        "query": query,
        "files_indexed": graph["counts"]["files_indexed"],
        "symbols": graph["counts"]["symbols"],
        "edges": graph["counts"]["edges"],
        "whole_estimated_tokens": whole,
        "subgraph_estimated_tokens": sub,
        "estimated_token_ratio": round(sub / whole, 4)
        if whole else None,
        "tool_calls_before": graph["counts"]["files_indexed"],
        "tool_calls_after": 1,
        "truncated": explored["truncated"],
        "token_estimate_note": graph["token_estimate_note"]}

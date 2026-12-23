"""A real, small Language Server Protocol implementation.

Scope, honestly: Python only, stdlib only. It speaks actual
LSP JSON-RPC with ``Content-Length`` framing over stdio
(``python3 -m mothership_workspace.lsp [--workspace <dir>]``)
and the same handler backs the loopback HTTP bridge the editor
UI uses. Implemented methods:

- ``initialize`` / ``initialized`` / ``shutdown`` / ``exit``
- ``textDocument/didOpen`` / ``didChange`` (full sync) /
  ``didClose``, publishing real diagnostics: Python syntax
  errors from ``compile()`` with exact line/column,
  scope-aware undefined-name hints (labelled as hints,
  severity Information, because a name may come from a star
  import or dynamic scope), and, when a workspace root is
  bound, cross-file import diagnostics (a name imported from
  a workspace module that does not define it, or a relative /
  workspace-package import that resolves to no file);
- ``textDocument/documentSymbol`` (functions/classes/methods
  from the AST, with ranges);
- ``textDocument/definition``: same-file definitions plus
  cross-file definitions through imports (``from pkg.mod
  import name``, relative imports, re-export chains, and
  ``module.name`` attribute access) resolved inside the
  confined workspace root only;
- ``textDocument/references``: occurrences in the defining
  file plus files that import the symbol (directly, aliased,
  or via its module). Unrelated same-name locals in files
  with no import relation are not counted;
- ``textDocument/hover`` and ``textDocument/completion``;
- pull diagnostics: ``textDocument/diagnostic`` and
  ``workspace/diagnostic`` over the confined index.

Not implemented, and ``initialize`` does not claim them:
rename, formatting, semantic tokens, type checking, other
languages. Without ``--workspace`` the stdio server only ever
sees text the client sends it (cross-file queries then cover
open documents only); with a workspace, every file read goes
through the confined root: absolute paths, ``..`` escapes
(including percent-encoded ones), symlink escapes, ``.git``
internals, and secret-shaped files are refused, and the index
never follows symlinks.
"""
import ast
import builtins
import json
import keyword
import os
import pathlib
import re
import sys
import urllib.parse

from mothership_portable_lock import is_reparse_point

from .confined_fs import (MAX_FILE_BYTES, ConfinedWorkspace,
                          WorkspaceError, alias_component,
                          is_secret_name, is_skip_dir_name)

SERVER_NAME = "neugi-mothership-lsp"
MAX_INDEX_FILES = 500
MAX_REFERENCES = 500
MAX_MESSAGE_BYTES = 4 * 1024 * 1024
_SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv",
              "venv", ".mypy_cache", ".pytest_cache"}
# LSP enum values used below.
_SEVERITY_ERROR = 1
_SEVERITY_WARNING = 2
_SEVERITY_INFORMATION = 3
_SYMBOL_KIND = {"function": 12, "method": 6, "class": 5,
                "variable": 13}
_COMPLETION_KIND = {"keyword": 14, "function": 3, "class": 7,
                    "variable": 6, "module": 9}
_MODULE_DUNDERS = {"__name__", "__file__", "__doc__",
                   "__package__", "__loader__", "__spec__",
                   "__builtins__", "__cached__", "__all__"}
_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def _range(line, col, end_line=None, end_col=None):
    return {"start": {"line": line, "character": col},
            "end": {"line": line if end_line is None else end_line,
                    "character": col + 1 if end_col is None
                    else end_col}}


def _node_range(node):
    return _range(node.lineno - 1, node.col_offset,
                  (node.end_lineno or node.lineno) - 1,
                  node.end_col_offset or node.col_offset + 1)


class PythonLanguageServer:
    def __init__(self, workspace=None):
        # workspace: a ConfinedWorkspace or None. When bound,
        # cross-file queries index .py files under its root
        # (open documents overlay disk content).
        self.workspace = workspace
        self.documents = {}   # uri -> {"text", "version"}
        self.initialized = False
        self.shutdown_requested = False
        self._parse_cache = {}  # rel -> (stamp, entry)
        self._index_truncated = False

    # -- transport-independent dispatch -----------------------
    def handle(self, message):
        """One JSON-RPC message in, list of messages out.
        A malformed message gets a JSON-RPC error, never a
        crashed server."""
        if not isinstance(message, dict):
            return [self._error(None, -32600, "invalid request")]
        method = message.get("method")
        msg_id = message.get("id")
        params = message.get("params") or {}
        if not isinstance(params, dict):
            params = {}
        handler = {
            "initialize": self._initialize,
            "initialized": lambda p: (None, []),
            "shutdown": self._shutdown,
            "exit": lambda p: (None, []),
            "textDocument/didOpen": self._did_open,
            "textDocument/didChange": self._did_change,
            "textDocument/didClose": self._did_close,
            "workspace/didChangeWatchedFiles":
                self._did_change_watched,
            "textDocument/documentSymbol": self._symbols,
            "textDocument/definition": self._definition,
            "textDocument/references": self._references,
            "textDocument/hover": self._hover,
            "textDocument/completion": self._completion,
            "textDocument/diagnostic": self._pull_diagnostic,
            "workspace/diagnostic": self._workspace_diagnostic,
        }.get(method)
        if handler is None:
            if msg_id is None:
                return []
            return [self._error(
                msg_id, -32601,
                f"method not implemented by {SERVER_NAME}: "
                f"{method}")]
        try:
            result, notifications = handler(params)
        except WorkspaceError as exc:
            if msg_id is None:
                return []
            return [self._error(msg_id, -32602, str(exc))]
        except Exception as exc:  # keep the server alive
            if msg_id is None:
                return []
            return [self._error(
                msg_id, -32603,
                f"internal error: {type(exc).__name__}: "
                f"{exc}"[:300])]
        out = list(notifications or [])
        if msg_id is not None:
            out.append({"jsonrpc": "2.0", "id": msg_id,
                        "result": result})
        return out

    def _error(self, msg_id, code, text):
        return {"jsonrpc": "2.0", "id": msg_id,
                "error": {"code": code, "message": text}}

    # -- lifecycle --------------------------------------------
    def _initialize(self, params):
        self.initialized = True
        scope = (
            "Python only; syntax + scope-aware undefined-name "
            "hint diagnostics, symbols, hover, completion, "
            "and cross-file definition/references through "
            "imports inside the confined workspace. No rename, "
            "formatting, type checking, or other languages."
            if self.workspace is not None else
            "Python only; syntax + scope-aware undefined-name "
            "hint diagnostics, symbols, hover, completion, "
            "definition/references over open documents. No "
            "workspace root bound, so no files are read from "
            "disk. No rename, formatting, type checking, or "
            "other languages.")
        return ({
            "capabilities": {
                "textDocumentSync": 1,  # full
                "documentSymbolProvider": True,
                "definitionProvider": True,
                "referencesProvider": True,
                "hoverProvider": True,
                "completionProvider": {
                    "triggerCharacters": ["."]},
                "diagnosticProvider": {
                    "interFileDependencies": True,
                    "workspaceDiagnostics": True},
            },
            "serverInfo": {"name": SERVER_NAME,
                           "version": "0.2.0"},
            "neugiHonestScope": scope,
        }, [])

    def _shutdown(self, params):
        self.shutdown_requested = True
        return None, []

    # -- uri / confinement ------------------------------------
    def _rel_from_uri(self, uri):
        """Workspace-relative posix path for a document uri.
        With a bound workspace only ``workspace:///<rel>`` is
        accepted and the confined resolver refuses escapes,
        symlinks, and secret-shaped names. Without one the
        uri is opaque client data (nothing is read from disk)
        and only its path tail keys the open-document index."""
        if not isinstance(uri, str) or not uri:
            raise WorkspaceError("document uri required")
        if self.workspace is not None:
            if not uri.startswith("workspace:///"):
                raise WorkspaceError(
                    "LSP documents must use "
                    "workspace:///<path> inside the confined "
                    "root", status=403)
            rel = urllib.parse.unquote(
                uri[len("workspace:///"):])
            _candidate, normalized = \
                self.workspace._resolve(rel)
            return normalized
        path = urllib.parse.unquote(
            urllib.parse.urlparse(uri).path or uri)
        return path.lstrip("/") or uri

    def _uri_for_rel(self, rel, index):
        entry = index.get(rel) or {}
        if entry.get("uri"):
            return entry["uri"]
        return "workspace:///" + urllib.parse.quote(rel)

    # -- workspace index --------------------------------------
    def _index(self):
        """rel -> {text, tree, uri} for workspace .py files,
        with open documents overlaying disk content. Symlinked
        files/directories, secret-shaped names, skip dirs,
        binary/oversize files are never indexed."""
        index = {}
        self._index_truncated = False
        if self.workspace is not None:
            root = self.workspace.root
            for dirpath, dirnames, filenames in os.walk(root):
                dirnames[:] = sorted(
                    d for d in dirnames
                    if not is_skip_dir_name(d)
                    and not alias_component(d)
                    and not is_reparse_point(
                        pathlib.Path(dirpath) / d))
                for name in sorted(filenames):
                    if not name.endswith(".py") or \
                            alias_component(name) or \
                            is_secret_name(name):
                        continue
                    full = pathlib.Path(dirpath) / name
                    if is_reparse_point(full):
                        continue
                    rel = full.relative_to(root).as_posix()
                    if len(index) >= MAX_INDEX_FILES:
                        self._index_truncated = True
                        break
                    try:
                        stat = full.stat()
                    except OSError:
                        continue
                    if stat.st_size > MAX_FILE_BYTES:
                        continue
                    stamp = (stat.st_mtime_ns, stat.st_size)
                    cached = self._parse_cache.get(rel)
                    if cached and cached[0] == stamp:
                        index[rel] = cached[1]
                        continue
                    try:
                        text = full.read_bytes().decode("utf-8")
                    except (OSError, UnicodeDecodeError):
                        continue
                    if "\x00" in text:
                        continue
                    entry = {"text": text, "uri": None,
                             "tree": _parse(text)}
                    self._parse_cache[rel] = (stamp, entry)
                    index[rel] = entry
                if self._index_truncated:
                    break
        for uri, doc in self.documents.items():
            try:
                rel = self._rel_from_uri(uri)
            except WorkspaceError:
                continue
            if rel.endswith(".py"):
                index[rel] = {"text": doc["text"], "uri": uri,
                              "tree": _parse(doc["text"])}
        return index

    # -- documents + diagnostics ------------------------------
    def _diagnostics_for(self, rel, text, index):
        return diagnose(text, rel=rel, index=index)

    def _publish(self, uri, index=None):
        doc = self.documents.get(uri)
        if doc is None:
            diagnostics = []
        else:
            if index is None:
                index = self._index()
            try:
                rel = self._rel_from_uri(uri)
            except WorkspaceError:
                rel = None
            diagnostics = self._diagnostics_for(
                rel, doc["text"], index)
        return {"jsonrpc": "2.0",
                "method": "textDocument/publishDiagnostics",
                "params": {"uri": uri,
                           "diagnostics": diagnostics}}

    def _publish_all_open(self):
        # Cross-file diagnostics: editing helper.py can create
        # or clear a problem in main.py, so every open document
        # is republished against the fresh index.
        index = self._index()
        return [self._publish(uri, index)
                for uri in list(self.documents)]

    def _did_open(self, params):
        doc = params.get("textDocument") or {}
        if not isinstance(doc, dict):
            return None, []
        uri, text = doc.get("uri"), doc.get("text")
        if isinstance(uri, str) and isinstance(text, str):
            self._rel_from_uri(uri)  # confinement check
            self.documents[uri] = {
                "text": text, "version": doc.get("version")}
            return None, self._publish_all_open()
        return None, []

    def _did_change(self, params):
        doc = params.get("textDocument") or {}
        if not isinstance(doc, dict):
            return None, []
        uri = doc.get("uri")
        changes = params.get("contentChanges")
        if not isinstance(uri, str) or \
                not isinstance(changes, list) or not changes:
            return None, []
        last = changes[-1]
        if not isinstance(last, dict) or \
                not isinstance(last.get("text"), str):
            return None, []
        self._rel_from_uri(uri)
        version = doc.get("version")
        current = self.documents.get(uri) or {}
        old_version = current.get("version")
        if isinstance(version, int) and \
                not isinstance(version, bool) and \
                isinstance(old_version, int) and \
                version <= old_version:
            return None, []  # stale change; never judge by it
        self.documents[uri] = {"text": last["text"],
                               "version": version}
        return None, self._publish_all_open()

    def _did_close(self, params):
        doc = params.get("textDocument") or {}
        uri = doc.get("uri") if isinstance(doc, dict) else None
        self.documents.pop(uri, None)
        notes = [{"jsonrpc": "2.0",
                  "method": "textDocument/publishDiagnostics",
                  "params": {"uri": uri, "diagnostics": []}}]
        notes.extend(self._publish_all_open())
        return None, notes

    def _did_change_watched(self, params):
        self._parse_cache.clear()
        return None, self._publish_all_open()

    def _pull_diagnostic(self, params):
        uri = (params.get("textDocument") or {}).get("uri")
        index = self._index()
        rel = self._rel_from_uri(uri)
        text = (self.documents.get(uri) or {}).get("text")
        if text is None:
            text = (index.get(rel) or {}).get("text", "")
        return {"kind": "full",
                "items": self._diagnostics_for(rel, text, index)}, []

    def _workspace_diagnostic(self, params):
        index = self._index()
        items = []
        for rel in sorted(index):
            items.append({
                "uri": self._uri_for_rel(rel, index),
                "kind": "full",
                "items": self._diagnostics_for(
                    rel, index[rel]["text"], index)})
        return {"items": items,
                "neugiIndexTruncated": self._index_truncated}, []

    # -- queries ----------------------------------------------
    def _doc_and_word(self, params):
        doc = params.get("textDocument") or {}
        uri = doc.get("uri") if isinstance(doc, dict) else None
        text = (self.documents.get(uri) or {}).get("text")
        if text is None and isinstance(params.get("text"), str):
            text = params["text"]  # HTTP bridge convenience
        position = params.get("position") or {}
        if not isinstance(position, dict):
            position = {}
        line_no = position.get("line", 0)
        char = position.get("character", 0)
        if isinstance(line_no, bool) or \
                isinstance(char, bool) or \
                not isinstance(line_no, int) or \
                not isinstance(char, int) or \
                line_no < 0 or char < 0:
            return uri, text, None, 0, 0, ""
        lines = (text or "").splitlines()
        word, line = None, ""
        if line_no < len(lines):
            line = lines[line_no]
            char = min(char, len(line))
            start = char
            while start > 0 and (line[start - 1].isalnum()
                                 or line[start - 1] == "_"):
                start -= 1
            end = char
            while end < len(line) and (line[end].isalnum()
                                       or line[end] == "_"):
                end += 1
            word = line[start:end] or None
            if word and not (word[0].isalpha()
                             or word[0] == "_"):
                word = None
        return uri, text, word, line_no, char, line

    def _symbols(self, params):
        uri = (params.get("textDocument") or {}).get("uri")
        text = (self.documents.get(uri) or {}).get("text")
        if text is None and isinstance(params.get("text"), str):
            text = params["text"]
        return document_symbols(text or ""), []

    def _definition(self, params):
        uri, text, word, line_no, char, line = \
            self._doc_and_word(params)
        if uri:
            self._rel_from_uri(uri)
        if not word or text is None:
            return None, []
        index = self._index()
        rel = self._rel_from_uri(uri) if uri else None
        if rel is not None and rel not in index:
            index[rel] = {"text": text, "uri": uri,
                          "tree": _parse(text)}
        targets = _resolve_definition(
            index, rel, text, word, line, char)
        if not targets:
            return None, []
        locations = [{
            "uri": self._uri_for_rel(t_rel, index),
            "range": symbol["selectionRange"]}
            for t_rel, symbol in targets]
        return (locations[0] if len(locations) == 1
                else locations), []

    def _references(self, params):
        uri, text, word, line_no, char, line = \
            self._doc_and_word(params)
        if uri:
            self._rel_from_uri(uri)
        if not word or text is None:
            return [], []
        index = self._index()
        rel = self._rel_from_uri(uri) if uri else None
        if rel is not None and rel not in index:
            index[rel] = {"text": text, "uri": uri,
                          "tree": _parse(text)}
        context = params.get("context") or {}
        include_decl = context.get("includeDeclaration", True) \
            if isinstance(context, dict) else True
        locations = find_references(
            index, rel, text, word, line, char,
            include_declaration=bool(include_decl))
        return [{
            "uri": self._uri_for_rel(loc_rel, index),
            "range": loc_range}
            for loc_rel, loc_range in locations], []

    def _hover(self, params):
        uri, text, word, _line_no, char, line = \
            self._doc_and_word(params)
        if not word:
            return None, []
        if text:
            index = self._index()
            rel = self._rel_from_uri(uri) if uri else None
            if rel is not None and rel not in index:
                index[rel] = {"text": text, "uri": uri,
                              "tree": _parse(text)}
            targets = _resolve_definition(
                index, rel, text, word, line, char)
            if targets:
                t_rel, symbol = targets[0]
                value = f"```python\n{symbol['detail']}\n```"
                if symbol.get("doc"):
                    value += f"\n\n{symbol['doc']}"
                if t_rel and t_rel != rel:
                    value += f"\n\nDefined in `{t_rel}`."
                return {"contents": {
                    "kind": "markdown", "value": value}}, []
        if word in keyword.kwlist:
            return {"contents": {
                "kind": "markdown",
                "value": f"Python keyword `{word}`"}}, []
        builtin = getattr(builtins, word, None)
        if builtin is not None and getattr(builtin, "__doc__", None):
            first = builtin.__doc__.strip().splitlines()[0]
            return {"contents": {
                "kind": "markdown",
                "value": f"```python\n{word}\n```\n\n{first}"}}, []
        return None, []

    def _completion(self, params):
        uri, text, _word, _line, _char, _line_text = \
            self._doc_and_word(params)
        items = []
        for name in keyword.kwlist:
            items.append({"label": name,
                          "kind": _COMPLETION_KIND["keyword"]})
        for name in dir(builtins):
            if not name.startswith("_"):
                items.append({
                    "label": name,
                    "kind": _COMPLETION_KIND["function"]})
        if text:
            seen = set()
            for symbol in _definitions(text):
                seen.add(symbol["name"])
                items.append({
                    "label": symbol["name"],
                    "kind": _COMPLETION_KIND.get(
                        symbol["kind_name"],
                        _COMPLETION_KIND["variable"]),
                    "detail": symbol["detail"]})
            # Symbols from workspace modules this file imports.
            index = self._index()
            rel = self._rel_from_uri(uri) if uri else None
            tree = _parse(text)
            if tree is not None and rel is not None:
                for imp in _imports(tree):
                    mod_rel = _module_to_rel(
                        index, imp["module"], rel, imp["level"])
                    if not mod_rel or mod_rel == rel:
                        continue
                    entry = index.get(mod_rel) or {}
                    for symbol in _all_definitions(
                            entry.get("text", "")):
                        if symbol["qualname"] != symbol["name"] \
                                or symbol["name"] in seen:
                            continue
                        seen.add(symbol["name"])
                        items.append({
                            "label": symbol["name"],
                            "kind": _COMPLETION_KIND.get(
                                symbol["kind_name"],
                                _COMPLETION_KIND["variable"]),
                            "detail": f"{symbol['detail']} "
                                      f"({mod_rel})"})
        return {"isIncomplete": False, "items": items}, []


# -- parsing helpers ----------------------------------------------

def _parse(text):
    try:
        return ast.parse(text)
    except (SyntaxError, ValueError):
        return None


def _imports(tree):
    """Top-level and nested imports: [{module, level,
    names:[(name, asname, node)], node, kind}]"""
    out = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.append({
                "kind": "import", "module": None, "level": 0,
                "node": node,
                "names": [(a.name, a.asname, node)
                          for a in node.names]})
        elif isinstance(node, ast.ImportFrom):
            out.append({
                "kind": "from", "module": node.module,
                "level": node.level, "node": node,
                "names": [(a.name, a.asname, node)
                          for a in node.names]})
    return out


def _module_candidates(parts):
    if not parts:
        return []
    base = "/".join(parts)
    return [base + ".py", base + "/__init__.py"]


def _module_to_rel(index, dotted, from_rel, level=0):
    """Resolve a dotted module to an index rel path, or None.
    Relative imports resolve against the importing file's
    package; absolute imports also try a unique ``src/``-style
    suffix match. Nothing outside the index is ever returned."""
    if level:
        package = (from_rel or "").split("/")[:-1]
        if level - 1 > len(package):
            return None
        parts = package[:len(package) - (level - 1)]
        if dotted:
            parts = parts + dotted.split(".")
    elif dotted:
        parts = dotted.split(".")
    else:
        return None
    if any(not p.isidentifier() for p in parts):
        return None
    for candidate in _module_candidates(parts):
        if candidate in index:
            return candidate
    if not level:
        suffixes = ["/" + c for c in _module_candidates(parts)]
        matches = sorted(
            rel for rel in index
            if any(rel.endswith(s) for s in suffixes))
        if len(matches) == 1:
            return matches[0]
    return None


def _top_level_names(entry):
    """Names a module provides: definitions, assignments, and
    names it imports (re-exports). None if it star-imports
    (unknowable statically)."""
    tree = (entry or {}).get("tree")
    if tree is None:
        return set()
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.ClassDef)):
            names.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                for sub in ast.walk(target):
                    if isinstance(sub, ast.Name):
                        names.add(sub.id)
        elif isinstance(node, ast.AnnAssign) and \
                isinstance(node.target, ast.Name):
            names.add(node.target.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add((alias.asname
                           or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name == "*":
                    return None
                names.add(alias.asname or alias.name)
    return names


def _resolve_definition(index, rel, text, word, line, char):
    """[(rel, symbol)] for ``word`` used in ``rel``. Import-
    aware first; a word imported from outside the workspace
    resolves to nothing rather than an unrelated same-name
    definition."""
    tree = _parse(text)
    if tree is None or rel is None:
        return [(rel, s) for s in _all_definitions(text)
                if s["name"] == word][:1] if rel else []
    # Attribute access: base.chain.word
    word_start = char
    while word_start > 0 and (line[word_start - 1].isalnum()
                              or line[word_start - 1] == "_"):
        word_start -= 1
    prefix = line[:word_start]
    attr = re.search(
        r"([A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)*)"
        r"\.$", prefix)
    if attr:
        chain = attr.group(1).split(".")
        resolved = _resolve_attribute(
            index, rel, tree, chain, word)
        if resolved is not None:
            return resolved
    # Imported name / module alias.
    for imp in _imports(tree):
        for name, asname, _node in imp["names"]:
            local = asname or (
                name.split(".")[0] if imp["kind"] == "import"
                else name)
            if local != word or name == "*":
                continue
            if imp["kind"] == "import":
                mod_rel = _module_to_rel(
                    index, name, rel, 0)
                if mod_rel:
                    return [(mod_rel, _module_symbol(mod_rel))]
                return []  # external module; do not guess
            mod_rel = _module_to_rel(
                index, imp["module"], rel, imp["level"])
            if imp["module"] is None and imp["level"]:
                # from . import name -> submodule or package def
                pkg_rel = _module_to_rel(
                    index, None, rel, imp["level"])
                sub = _module_to_rel(
                    index, name, rel, imp["level"])
                if sub:
                    return [(sub, _module_symbol(sub))]
                mod_rel = pkg_rel
            if not mod_rel:
                return []  # imported from outside workspace
            found = _definition_in_module(
                index, mod_rel, name, visited=set())
            if found:
                return found
            sub = _module_to_rel(
                index, (imp["module"] + "." + name)
                if imp["module"] else name, rel, imp["level"])
            if sub:
                return [(sub, _module_symbol(sub))]
            return []
    # Same-file definitions (all of them if ambiguous).
    same = [s for s in _all_definitions(text)
            if s["name"] == word]
    if same:
        top = [s for s in same
               if s["qualname"] == s["name"]]
        chosen = top or same
        return [(rel, s) for s in chosen]
    # Workspace fallback: top-level definitions elsewhere.
    found = []
    for other_rel in sorted(index):
        if other_rel == rel:
            continue
        for symbol in _all_definitions(
                index[other_rel]["text"]):
            if symbol["name"] == word and \
                    symbol["qualname"] == symbol["name"]:
                found.append((other_rel, symbol))
    return found


def _module_symbol(rel):
    return {"name": rel, "kind_name": "module",
            "qualname": rel, "detail": f"module {rel}",
            "doc": "", "range": _range(0, 0, 0, 0),
            "selectionRange": _range(0, 0, 0, 0),
            "children": []}


def _definition_in_module(index, mod_rel, name, visited):
    """Definition of ``name`` in module ``mod_rel``, following
    re-export imports one chain at a time."""
    if mod_rel in visited or len(visited) > 8:
        return []
    visited = visited | {mod_rel}
    entry = index.get(mod_rel)
    if entry is None:
        return []
    for symbol in _all_definitions(entry["text"]):
        if symbol["name"] == name and \
                symbol["qualname"] == symbol["name"]:
            return [(mod_rel, symbol)]
    tree = entry.get("tree")
    if tree is not None:
        for imp in _imports(tree):
            if imp["kind"] != "from":
                continue
            for iname, asname, _node in imp["names"]:
                if (asname or iname) != name or iname == "*":
                    continue
                target = _module_to_rel(
                    index, imp["module"], mod_rel, imp["level"])
                if target:
                    return _definition_in_module(
                        index, target, iname, visited)
    return []


def _resolve_attribute(index, rel, tree, chain, word):
    """base.chain.word where base is an imported module alias.
    Returns [] when the base is imported from outside the
    workspace (no guessing), None when base is not an import
    at all (caller falls through)."""
    base = chain[0]
    for imp in _imports(tree):
        for name, asname, _node in imp["names"]:
            if imp["kind"] == "import":
                local = asname or name.split(".")[0]
                if local != base:
                    continue
                dotted = name if asname else base
                parts = dotted.split(".") + chain[1:]
                mod_rel = _module_to_rel(
                    index, ".".join(parts), rel, 0)
                if not mod_rel:
                    return []
                found = _definition_in_module(
                    index, mod_rel, word, visited=set())
                return found
            local = asname or name
            if local != base:
                continue
            # from pkg import mod [as base]; base.word
            if imp["module"]:
                dotted = imp["module"] + "." + name
            else:
                dotted = name
            mod_rel = _module_to_rel(
                index, dotted, rel, imp["level"])
            if not mod_rel:
                return []
            for extra in chain[1:]:
                nxt = _module_to_rel(
                    index, dotted + "." + extra, rel,
                    imp["level"])
                if not nxt:
                    return []
                dotted = dotted + "." + extra
                mod_rel = nxt
            return _definition_in_module(
                index, mod_rel, word, visited=set())
    return None


def find_references(index, rel, text, word, line, char,
                    include_declaration=True):
    """[(rel, range)] references to the symbol ``word``
    denotes in ``rel``: defining file plus importing files."""
    targets = _resolve_definition(index, rel, text, word,
                                  line, char)
    if not targets:
        # Cursor may sit on the definition itself in a file
        # whose symbol _resolve_definition returned via the
        # same-file path already; nothing else to do.
        return []
    out = []
    seen = set()

    def add(loc_rel, loc_range):
        key = (loc_rel, loc_range["start"]["line"],
               loc_range["start"]["character"])
        if key not in seen and len(out) < MAX_REFERENCES:
            seen.add(key)
            out.append((loc_rel, loc_range))

    for target_rel, symbol in targets:
        name = symbol["name"]
        if symbol["kind_name"] == "module":
            continue
        if include_declaration:
            add(target_rel, symbol["selectionRange"])
        for file_rel in sorted(index):
            entry = index[file_rel]
            tree = entry.get("tree")
            if tree is None:
                continue
            local_names, module_bases = _reference_bindings(
                index, file_rel, tree, target_rel, name)
            if file_rel == target_rel:
                local_names = local_names | {name}
            if not local_names and not module_bases:
                continue
            for node in ast.walk(tree):
                if isinstance(node, ast.Name) and \
                        isinstance(node.ctx, ast.Load) and \
                        node.id in local_names:
                    if _shadowed(tree, node, node.id) and \
                            file_rel == target_rel:
                        continue
                    add(file_rel, _node_range(node))
                elif isinstance(node, ast.Attribute) and \
                        node.attr == name and \
                        _attribute_base(node) in module_bases:
                    end_line = (node.end_lineno or node.lineno) - 1
                    end_col = node.end_col_offset or 0
                    add(file_rel, _range(
                        end_line, end_col - len(name),
                        end_line, end_col))
            # The import statement itself is a reference.
            lines = entry["text"].splitlines()
            for imp in _imports(tree):
                for iname, asname, node in imp["names"]:
                    local = asname or iname
                    if local in local_names and \
                            file_rel != target_rel:
                        rng = _find_in_line(
                            lines, node.lineno - 1,
                            asname or iname)
                        if rng:
                            add(file_rel, rng)
    out.sort(key=lambda item: (
        item[0], item[1]["start"]["line"],
        item[1]["start"]["character"]))
    return out


def _reference_bindings(index, file_rel, tree, target_rel, name):
    """Local names / module attribute bases in ``file_rel``
    that denote ``name`` defined in ``target_rel``."""
    local_names, module_bases = set(), set()
    for imp in _imports(tree):
        for iname, asname, _node in imp["names"]:
            if imp["kind"] == "from":
                mod_rel = _module_to_rel(
                    index, imp["module"], file_rel, imp["level"])
                if imp["module"] is None and imp["level"]:
                    mod_rel = _module_to_rel(
                        index, None, file_rel, imp["level"])
                if mod_rel == target_rel and iname == name:
                    local_names.add(asname or iname)
                elif mod_rel and iname != "*":
                    # Re-export chain: from pkg import greet
                    # where pkg/__init__ re-exports core.greet.
                    found = _definition_in_module(
                        index, mod_rel, iname, visited=set())
                    if found and found[0][0] == target_rel and \
                            found[0][1]["name"] == name:
                        local_names.add(asname or iname)
                # from pkg import mod; mod.name
                dotted = (imp["module"] + "." + iname) \
                    if imp["module"] else iname
                if _module_to_rel(index, dotted, file_rel,
                                  imp["level"]) == target_rel:
                    module_bases.add(asname or iname)
            else:
                if _module_to_rel(index, iname, file_rel,
                                  0) == target_rel:
                    module_bases.add(
                        asname or iname.split(".")[0]
                        if "." not in iname else asname)
                    if asname is None and "." in iname:
                        module_bases.add(iname)
    module_bases.discard(None)
    return local_names, module_bases


def _attribute_base(node):
    parts = []
    current = node.value
    while isinstance(current, ast.Attribute):
        parts.append(current.attr)
        current = current.value
    if isinstance(current, ast.Name):
        parts.append(current.id)
        return ".".join(reversed(parts))
    return None


def _shadowed(tree, target_node, name):
    """True when ``target_node`` sits in a function scope that
    binds ``name`` locally (parameter/assignment/import), so
    the load is not the module-level symbol."""
    found = []

    def visit(node, shadowed):
        if node is target_node:
            found.append(shadowed)
            return True
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.Lambda)):
            binds = _function_bindings(node)
            inner = name in binds and \
                name not in _declared(node, "global")
            for child in ast.iter_child_nodes(node):
                if visit(child, shadowed or inner):
                    return True
            return False
        for child in ast.iter_child_nodes(node):
            if visit(child, shadowed):
                return True
        return False

    visit(tree, False)
    return bool(found and found[0])


def _find_in_line(lines, line_no, word):
    if not (0 <= line_no < len(lines)):
        return None
    match = re.search(
        r"\b" + re.escape(word) + r"\b", lines[line_no])
    if not match:
        return None
    return _range(line_no, match.start(), line_no, match.end())


# -- diagnostics ----------------------------------------------------

def diagnose(text, rel=None, index=None):
    """Real diagnostics: syntax errors, scope-aware
    undefined-name hints, and (with an index) cross-file
    workspace import problems."""
    try:
        tree = ast.parse(text)
    except SyntaxError as exc:
        line = max((exc.lineno or 1) - 1, 0)
        col = max((exc.offset or 1) - 1, 0)
        return [{"range": _range(line, col),
                 "severity": _SEVERITY_ERROR,
                 "source": SERVER_NAME,
                 "message": f"SyntaxError: {exc.msg}"}]
    diagnostics = _undefined_name_hints(tree)
    if index is not None and rel is not None:
        diagnostics.extend(
            _import_diagnostics(tree, rel, index))
    diagnostics.sort(key=lambda d: (
        d["range"]["start"]["line"],
        d["range"]["start"]["character"]))
    return diagnostics[:100]


def _import_diagnostics(tree, rel, index):
    out = []

    def warn(node, message):
        out.append({
            "range": _node_range(node),
            "severity": _SEVERITY_WARNING,
            "source": SERVER_NAME, "message": message})

    # Packages present in the workspace (top-level component).
    local_tops = {r.split("/")[0] for r in index
                  if "/" in r} | {
        r[:-3] for r in index if r.endswith(".py")
        and "/" not in r}
    for imp in _imports(tree):
        node = imp["node"]
        if imp["kind"] == "import":
            for name, _asname, _n in imp["names"]:
                if _module_to_rel(index, name, rel, 0):
                    continue
                if name.split(".")[0] in local_tops and \
                        "." in name:
                    warn(node,
                         f"unresolved workspace import "
                         f"'{name}': no such module in the "
                         "workspace")
            continue
        module, level = imp["module"], imp["level"]
        mod_rel = _module_to_rel(index, module, rel, level) \
            if module else _module_to_rel(
                index, None, rel, level)
        if mod_rel is None:
            if level:
                warn(node,
                     "unresolved relative import: no such "
                     "module in the workspace")
            elif module and module.split(".")[0] in local_tops:
                warn(node,
                     f"unresolved workspace import "
                     f"'{module}': no such module in the "
                     "workspace")
            continue
        provided = _top_level_names(index.get(mod_rel))
        if provided is None:
            continue  # star import there; unknowable
        for name, _asname, _n in imp["names"]:
            if name == "*" or name in provided:
                continue
            dotted = (module + "." + name) if module else name
            if _module_to_rel(index, dotted, rel, level):
                continue  # submodule import
            warn(node,
                 f"'{name}' is not defined in {mod_rel} "
                 "(workspace import)")
    return out


def _declared(node, kind):
    names = set()
    for child in ast.walk(node):
        if kind == "global" and isinstance(child, ast.Global):
            names.update(child.names)
        if kind == "nonlocal" and \
                isinstance(child, ast.Nonlocal):
            names.update(child.names)
    return names


def _scope_bindings(body):
    """Names bound directly in a scope body, not descending
    into nested functions/classes (comprehension targets are
    their own scope; walrus inside a comprehension binds here)."""
    names = set()

    def visit(node):
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef,
                             ast.ClassDef)):
            names.add(node.name)
            return
        if isinstance(node, ast.Lambda):
            return
        if isinstance(node, (ast.ListComp, ast.SetComp,
                             ast.DictComp, ast.GeneratorExp)):
            for child in ast.iter_child_nodes(node):
                if isinstance(child, ast.NamedExpr):
                    visit(child)
            # walrus targets anywhere inside bind this scope
            for sub in ast.walk(node):
                if isinstance(sub, ast.NamedExpr) and \
                        isinstance(sub.target, ast.Name):
                    names.add(sub.target.id)
            return
        if isinstance(node, ast.Name) and isinstance(
                node.ctx, (ast.Store, ast.Del)):
            names.add(node.id)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                names.add((alias.asname
                           or alias.name).split(".")[0])
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                if alias.name != "*":
                    names.add(alias.asname or alias.name)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchAs) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchStar) and node.name:
            names.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            names.add(node.rest)
        for child in ast.iter_child_nodes(node):
            visit(child)

    for stmt in body:
        visit(stmt)
    return names


def _function_bindings(node):
    names = set()
    args = node.args
    for arg in list(args.posonlyargs) + list(args.args) + \
            list(args.kwonlyargs):
        names.add(arg.arg)
    if args.vararg:
        names.add(args.vararg.arg)
    if args.kwarg:
        names.add(args.kwarg.arg)
    if isinstance(node, (ast.FunctionDef,
                         ast.AsyncFunctionDef)):
        names |= _scope_bindings(node.body)
    return names


def _undefined_name_hints(tree):
    star_import = any(
        isinstance(node, ast.ImportFrom) and
        any(a.name == "*" for a in node.names)
        for node in tree.body)
    future_annotations = any(
        isinstance(node, ast.ImportFrom) and
        node.module == "__future__" and
        any(a.name == "annotations" for a in node.names)
        for node in tree.body)
    module_bindings = _scope_bindings(tree.body)
    hints = []
    seen = set()

    def report(node):
        if star_import or node.id in seen:
            return
        seen.add(node.id)
        hints.append({
            "range": _node_range(node),
            "severity": _SEVERITY_INFORMATION,
            "source": SERVER_NAME,
            "message": f"hint: '{node.id}' is not defined "
                       "in this file (it may come from a "
                       "star import or dynamic scope)"})

    def resolves(name, scopes):
        if name in dir(builtins) or name in _MODULE_DUNDERS:
            return True
        for kind, bindings in reversed(scopes):
            if kind == "class" and scopes[-1][0] == "function":
                continue  # methods do not see class scope
            if name in bindings:
                return True
        return name in module_bindings

    def visit(node, scopes):
        if isinstance(node, ast.Name) and \
                isinstance(node.ctx, ast.Load):
            if not resolves(node.id, scopes):
                report(node)
            return
        if isinstance(node, (ast.FunctionDef,
                             ast.AsyncFunctionDef)):
            for deco in node.decorator_list:
                visit(deco, scopes)
            visit_signature(node.args, scopes)
            if node.returns and not future_annotations:
                visit(node.returns, scopes)
            bindings = _function_bindings(node)
            globals_ = _declared(node, "global")
            bindings -= globals_
            inner = scopes + [("function", bindings)]
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, ast.Lambda):
            visit_signature(node.args, scopes)
            inner = scopes + [("function",
                               _function_bindings(node))]
            visit(node.body, inner)
            return
        if isinstance(node, ast.ClassDef):
            for deco in node.decorator_list:
                visit(deco, scopes)
            for base in node.bases:
                visit(base, scopes)
            for kw in node.keywords:
                visit(kw.value, scopes)
            inner = scopes + [("class",
                               _scope_bindings(node.body))]
            for stmt in node.body:
                visit(stmt, inner)
            return
        if isinstance(node, (ast.ListComp, ast.SetComp,
                             ast.DictComp, ast.GeneratorExp)):
            bindings = set()
            for gen in node.generators:
                for sub in ast.walk(gen.target):
                    if isinstance(sub, ast.Name):
                        bindings.add(sub.id)
            # First iterable is evaluated in the enclosing scope.
            visit(node.generators[0].iter, scopes)
            inner = scopes + [("comprehension", bindings)]
            for gen in node.generators[1:]:
                visit(gen.iter, inner)
            for gen in node.generators:
                for cond in gen.ifs:
                    visit(cond, inner)
            if isinstance(node, ast.DictComp):
                visit(node.key, inner)
                visit(node.value, inner)
            else:
                visit(node.elt, inner)
            return
        if isinstance(node, ast.AnnAssign) and \
                future_annotations:
            visit(node.target, scopes)
            if node.value:
                visit(node.value, scopes)
            return
        for child in ast.iter_child_nodes(node):
            visit(child, scopes)

    def visit_signature(args, scopes):
        for arg in list(args.posonlyargs) + list(args.args) + \
                list(args.kwonlyargs):
            if arg.annotation and not future_annotations:
                visit(arg.annotation, scopes)
        for default in list(args.defaults) + \
                [d for d in args.kw_defaults if d]:
            visit(default, scopes)

    for stmt in tree.body:
        visit(stmt, [])
    return hints


# -- symbols --------------------------------------------------------

def _definitions(text):
    """Function/class/method symbols (documentSymbol shape)."""
    return [s for s in _all_definitions(text)
            if s["kind_name"] in ("function", "method", "class")]


def _all_definitions(text):
    tree = _parse(text)
    if tree is None:
        return []
    lines = text.splitlines()
    out = []

    def selection(node, keyword_len):
        line = lines[node.lineno - 1] \
            if node.lineno - 1 < len(lines) else ""
        start = line.find(node.name,
                          node.col_offset + keyword_len)
        if start < 0:
            start = node.col_offset + keyword_len
        return _range(node.lineno - 1, start,
                      node.lineno - 1, start + len(node.name))

    def visit(node, prefix, in_class, top_level):
        for child in ast.iter_child_nodes(node):
            if isinstance(child, (ast.FunctionDef,
                                  ast.AsyncFunctionDef)):
                kind_name = "method" if in_class else "function"
                args = ", ".join(
                    a.arg for a in child.args.args)
                doc = ast.get_docstring(child)
                keyword_len = 10 if isinstance(
                    child, ast.AsyncFunctionDef) else 4
                out.append({
                    "name": child.name, "kind_name": kind_name,
                    "qualname": prefix + child.name,
                    "detail": f"def {prefix}{child.name}({args})",
                    "doc": doc.splitlines()[0] if doc else "",
                    "range": _node_range(child),
                    "selectionRange": selection(
                        child, keyword_len),
                    "children": []})
                visit(child, prefix + child.name + ".",
                      False, False)
            elif isinstance(child, ast.ClassDef):
                doc = ast.get_docstring(child)
                out.append({
                    "name": child.name, "kind_name": "class",
                    "qualname": prefix + child.name,
                    "detail": f"class {prefix}{child.name}",
                    "doc": doc.splitlines()[0] if doc else "",
                    "range": _node_range(child),
                    "selectionRange": selection(child, 6),
                    "children": []})
                visit(child, prefix + child.name + ".",
                      True, False)
            elif top_level and isinstance(
                    child, (ast.Assign, ast.AnnAssign)):
                targets = child.targets if isinstance(
                    child, ast.Assign) else [child.target]
                for target in targets:
                    if isinstance(target, ast.Name):
                        out.append({
                            "name": target.id,
                            "kind_name": "variable",
                            "qualname": target.id,
                            "detail": f"{target.id} = ...",
                            "doc": "",
                            "range": _node_range(child),
                            "selectionRange":
                                _node_range(target),
                            "children": []})
            else:
                visit(child, prefix, in_class, False)

    visit(tree, "", False, True)
    return out


def document_symbols(text):
    return [{"name": s["name"],
             "detail": s["detail"],
             "kind": _SYMBOL_KIND[s["kind_name"]],
             "range": s["range"],
             "selectionRange": s["selectionRange"],
             "children": []}
            for s in _definitions(text)]


# -- stdio transport (real LSP framing) -------------------------

# Header block bounds: one line, the count, and the total.
# A peer that never sends the blank line (or sends a 5 MB
# single header) must be cut off, not buffered whole.
MAX_HEADER_LINE_BYTES = 8192
MAX_HEADER_COUNT = 32
MAX_HEADER_TOTAL_BYTES = 65536


def read_message(stream):
    """One LSP/DAP framed message, or None (EOF/refused).

    Fail-closed on framing abuse: oversize header line,
    too many/total header bytes, a header line without a
    colon, or a duplicate Content-Length (two lengths frame
    two different bodies; last-one-wins is a desync shape)
    all refuse the message and end the stream.
    """
    headers = {}
    total = 0
    while True:
        line = stream.readline(MAX_HEADER_LINE_BYTES + 1)
        if not line:
            return None
        total += len(line)
        if len(line) > MAX_HEADER_LINE_BYTES \
                or total > MAX_HEADER_TOTAL_BYTES \
                or len(headers) >= MAX_HEADER_COUNT:
            return None
        line = line.strip()
        if not line:
            break
        name, sep, value = line.partition(b":")
        if not sep or not name.strip():
            return None
        key = name.strip().lower()
        if key == b"content-length" and key in headers:
            return None
        headers[key] = value.strip()
    raw_length = headers.get(b"content-length", b"")
    if not raw_length.isdigit():
        return None
    length = int(raw_length)
    if length <= 0 or length > MAX_MESSAGE_BYTES:
        return None
    body = stream.read(length)
    if len(body) < length:
        return None
    try:
        return json.loads(body.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None


def write_message(stream, message):
    body = json.dumps(message).encode("utf-8")
    stream.write(b"Content-Length: %d\r\n\r\n" % len(body))
    stream.write(body)
    stream.flush()


def serve_stdio(stdin=None, stdout=None, workspace=None):
    stdin = stdin or sys.stdin.buffer
    stdout = stdout or sys.stdout.buffer
    server = PythonLanguageServer(workspace=workspace)
    while True:
        message = read_message(stdin)
        if message is None:
            return 0
        if not isinstance(message, dict):
            continue
        for outgoing in server.handle(message):
            write_message(stdout, outgoing)
        if message.get("method") == "exit":
            return 0 if server.shutdown_requested else 1


if __name__ == "__main__":
    _workspace = None
    _argv = sys.argv[1:]
    if "--workspace" in _argv:
        _pos = _argv.index("--workspace")
        if _pos + 1 >= len(_argv):
            print("usage: python3 -m mothership_workspace.lsp "
                  "[--workspace <dir>]", file=sys.stderr)
            raise SystemExit(2)
        _workspace = ConfinedWorkspace(_argv[_pos + 1])
    raise SystemExit(serve_stdio(workspace=_workspace))

"""MCP stdio launch authorization: approval before code execution.

A stdio MCP server is someone else's program. Tool-call approval
arrives too late for it — by the time a tool is called, the server
process has already run with the user's privileges. So launch itself
is gated: an external stdio server starts only after a human has
approved its exact launch descriptor, scoped to that server.

The descriptor pins server name, full argv, working directory,
environment variable names plus a hash of each value (values are
never stored plain — they may be secrets), the SHA-256 of every
argv element that is an existing file, the resolved ``-m`` module
and its package tree, the entry script's static local import closure, and
the trees/files named by code-path environment variables
(PYTHONPATH, NODE_PATH, LD_PRELOAD, LD_LIBRARY_PATH), each tree
bounded and truncation recorded in the descriptor. Changing any
of those changes the descriptor hash and the old approval no
longer covers the launch: default-deny until a human re-approves.

Site-packages imports are pinned too: every top-level import in
the entry/module closure that resolves into the launched
interpreter's site-packages (derived from the argv[0] prefix,
plus sysconfig/site dirs when argv[0] is this interpreter, plus
the user site under HOME) contributes its package tree hash,
every ``*.pth``/sitecustomize startup file in those dirs is
hashed, and an import that resolves nowhere is recorded
unresolved so installing it later changes the descriptor.
Honest bound: stdlib internals (bound only by the interpreter
binary hash), shared libraries the interpreter loads, dynamic
imports, and files a server reads at runtime are not pinned.
Approve only servers whose tree you control.
Approvals may carry scopes and an allowed-tool list, may expire,
and are revocable; every approve/revoke/decision lands in the
hash-chained audit log. Approval creation needs a human stamp
bound to this server + descriptor digest + scopes/tools/expiry;
planted text in a workspace cannot approve launching the
program it names.
"""
import hashlib
import json
import os
import pathlib
import shutil
import sys

from mothership_trust._patterns import JsonStore, now

from .protocol import McpError
from mothership_trust.authority import is_human, provenance_label

LAUNCH_SCOPES = ("launch", "read", "write", "send", "delete",
                 "admin")


class LaunchApprovalRequired(McpError):
    """No scoped human approval covers this exact launch."""


def _file_hash(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


_TREE_MAX_FILES = 2000
_TREE_MAX_BYTES = 64 * 1024 * 1024
_TREE_SKIP_DIRS = frozenset((
    "__pycache__", ".git", ".hg", ".svn", ".venv", "venv"))
_CODE_SUFFIXES = frozenset((
    ".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".bash",
    ".json", ".toml", ".yaml", ".yml", ".cfg", ".ini",
    ".so", ".dll", ".dylib"))


def _tree_hash(root):
    """Bounded hash of the code tree under ``root``.

    Returns {"sha256": ..., "files": n, "truncated": bool}.
    Symlinks are recorded by target, never followed into
    directory trees. Truncation is part of the descriptor, so
    a tree that grows past the cap changes the digest even
    though later files are not individually hashed."""
    root = pathlib.Path(root)
    digest = hashlib.sha256()
    count = 0
    total = 0
    truncated = False
    if root.is_file() or root.is_symlink():
        candidates = [root]
    elif root.is_dir():
        candidates = []
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in _TREE_SKIP_DIRS
                and not (pathlib.Path(dirpath) / d).is_symlink())
            for filename in sorted(filenames):
                path = pathlib.Path(dirpath) / filename
                if path.suffix.lower() in _CODE_SUFFIXES \
                        or os.access(path, os.X_OK):
                    candidates.append(path)
    else:
        return {"sha256": None, "files": 0, "truncated": False}
    for path in candidates:
        if count >= _TREE_MAX_FILES or total >= _TREE_MAX_BYTES:
            truncated = True
            break
        try:
            rel = str(path.relative_to(root)) \
                if root.is_dir() else path.name
        except ValueError:
            rel = path.name
        digest.update(rel.encode())
        digest.update(b"\0")
        if path.is_symlink():
            digest.update(b"link:")
            digest.update(os.readlink(path).encode())
            target = path.resolve()
            if target.is_file():
                digest.update(_file_hash(target).encode())
        else:
            try:
                size = path.stat().st_size
            except OSError:
                truncated = True
                continue
            total += size
            if total > _TREE_MAX_BYTES:
                truncated = True
                break
            digest.update(_file_hash(path).encode())
        digest.update(b"\0")
        count += 1
    if len(candidates) > count:
        truncated = True
    return {"sha256": digest.hexdigest(), "files": count,
            "truncated": truncated}


def _entry_closure(entry):
    """Static local import closure of an entry script.

    Hashing the whole entry directory pinned state files
    (launch.json, pins.json) that legitimately change after
    approval, so the descriptor never matched twice. The
    closure pins the code that can run: Python imports
    resolved beside the entry, JS relative imports, shell
    ``source`` lines. Dynamic imports are not resolved --
    stated in the module docstring bound."""
    import ast
    import re
    entry = pathlib.Path(entry)
    seen = {}
    queue = [entry]
    truncated = False
    imports = set()
    while queue:
        path = queue.pop()
        try:
            resolved = path.resolve()
        except OSError:
            truncated = True
            continue
        if resolved in seen or not resolved.is_file():
            continue
        if len(seen) >= _TREE_MAX_FILES:
            truncated = True
            break
        seen[resolved] = _file_hash(resolved)
        suffix = resolved.suffix.lower()
        try:
            text = resolved.read_text(
                encoding="utf-8", errors="replace")
        except OSError:
            truncated = True
            continue
        candidates = []
        if suffix == ".py":
            try:
                tree = ast.parse(text)
            except SyntaxError:
                truncated = True
                continue
            modules = []
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    modules.extend(
                        alias.name for alias in node.names)
                elif isinstance(node, ast.ImportFrom):
                    if node.level:
                        base = resolved.parent
                        for _ in range(node.level - 1):
                            base = base.parent
                        if node.module:
                            modules.append(
                                (base, node.module))
                        else:
                            modules.extend(
                                (base, alias.name)
                                for alias in node.names)
                    elif node.module:
                        modules.append(node.module)
            for module in modules:
                if isinstance(module, str):
                    top = module.split(".")[0]
                    if top.isidentifier():
                        imports.add(top)
                if isinstance(module, tuple):
                    base, name = module
                else:
                    base, name = resolved.parent, module
                parts = [part for part in name.split(".")
                         if part]
                for cut in range(len(parts), 0, -1):
                    candidate = base.joinpath(*parts[:cut])
                    candidates.append(
                        candidate.with_suffix(".py"))
                    candidates.append(
                        candidate / "__init__.py")
        elif suffix in (".js", ".mjs", ".cjs"):
            for match in re.finditer(
                    r"""(?:from\s+|require\(\s*|import\(\s*)"""
                    r"""['"](\.[^'"]+)['"]""", text):
                target = resolved.parent / match.group(1)
                candidates.append(target)
                for ext in (".js", ".mjs", ".cjs", ".json"):
                    candidates.append(
                        target.with_suffix(ext))
                candidates.append(target / "index.js")
        elif suffix in (".sh", ".bash"):
            for match in re.finditer(
                    r"(?m)^\s*(?:source|\.)\s+(\S+)", text):
                candidates.append(
                    resolved.parent / match.group(1).strip(
                        "'\""))
        for candidate in candidates:
            if candidate.is_file():
                queue.append(candidate)
    digest = hashlib.sha256()
    for path in sorted(seen, key=str):
        digest.update(str(path).encode())
        digest.update(b"\0")
        digest.update(seen[path].encode())
        digest.update(b"\0")
    return {"sha256": digest.hexdigest(),
            "files": len(seen), "truncated": truncated,
            "imports": sorted(imports)[:256]}


def _resolve_module(module, cwd, env):
    """Resolve ``python -m a.b.c`` to (module file, package
    root) against cwd + PYTHONPATH (+ sys.path when the
    server env does not set PYTHONPATH). None if unresolved:
    the descriptor records that honestly instead of pinning
    nothing silently."""
    parts = [p for p in module.split(".") if p]
    if not parts or not all(p.isidentifier() for p in parts):
        return None
    search = []
    if cwd:
        search.append(pathlib.Path(cwd).expanduser())
    pythonpath = (env or {}).get("PYTHONPATH")
    if pythonpath:
        for entry in pythonpath.split(os.pathsep):
            if entry:
                search.append(pathlib.Path(entry).expanduser())
    else:
        search.extend(pathlib.Path(p) for p in sys.path if p)
    search.append(pathlib.Path.cwd())
    for base in search:
        if not base.is_absolute() and cwd:
            base = pathlib.Path(cwd).expanduser() / base
        candidate = base.joinpath(*parts)
        module_file = candidate.with_suffix(".py")
        package_init = candidate / "__init__.py"
        if package_init.is_file():
            return package_init, candidate
        if module_file.is_file():
            root = base / parts[0] if len(parts) > 1 \
                else module_file.parent
            return module_file, root
        if candidate.is_dir():
            # Namespace package: the directory is the code.
            return candidate, candidate
    return None


def approve_stamp_payload(name, digest, scopes, allowed_tools,
                          expires_at):
    """Exact payload a human stamp must bind to approve a
    launch (audit A4). Mint sites use this helper."""
    return {"action": "approve", "server": name,
            "descriptor_sha256": digest,
            "scopes": sorted(set(scopes or [])),
            "allowed_tools": (sorted(allowed_tools)
                              if allowed_tools is not None
                              else None),
            "expires_at": expires_at}


def check_stamp_payload(name, digest):
    """Exact payload a human stamp must bind to pass the launch
    check for one descriptor (target-only binding let a stamp
    for a server name check any changed descriptor)."""
    return {"action": "check_launch", "server": name,
            "descriptor_sha256": digest}


def _site_packages_dirs(command, cwd, env):
    """Site-packages dirs the launched interpreter will search.

    Derived, in order: the argv[0] prefix layout
    (``<prefix>/bin/python`` -> ``<prefix>/lib/python*/``
    ``site-packages``, lib64 and Windows Lib variants); this
    interpreter's sysconfig/site dirs when argv[0] resolves to
    ``sys.executable``; and the user site under HOME (the child
    env inherits HOME) unless PYTHONNOUSERSITE is set. Only
    existing dirs, deduplicated. A venv/conda prefix layout
    that matches none of these records imports unresolved
    instead of silently unpinned."""
    dirs = []

    def add(path):
        try:
            path = pathlib.Path(path).expanduser()
        except (TypeError, ValueError):
            return
        if path.is_dir() and path not in dirs:
            dirs.append(path)

    argv0 = command[0] if command else ""
    exe = pathlib.Path(argv0).expanduser()
    if not exe.is_absolute() and cwd:
        exe = pathlib.Path(cwd).expanduser() / exe
    if not exe.is_file() and os.sep not in argv0:
        resolved = shutil.which(
            argv0,
            path=(env or {}).get("PATH") or os.environ.get("PATH"))
        if resolved:
            exe = pathlib.Path(resolved)
    if exe.is_file():
        prefix = exe.parent.parent \
            if exe.parent.name in ("bin", "Scripts") \
            else exe.parent
        for pattern in ("lib/python*/site-packages",
                        "lib64/python*/site-packages",
                        "Lib/site-packages"):
            for found in sorted(prefix.glob(pattern)):
                add(found)
        try:
            same = exe.resolve() == pathlib.Path(
                sys.executable).resolve()
        except OSError:
            same = False
        # A venv python is usually a symlink to the base
        # interpreter; without include-system-site-packages it
        # does not search the base site-packages, so pinning
        # them would only false-deny on unrelated changes.
        pyvenv = prefix / "pyvenv.cfg"
        if same and pyvenv.is_file():
            try:
                cfg = pyvenv.read_text(
                    encoding="utf-8", errors="replace").lower()
            except OSError:
                cfg = ""
            if "include-system-site-packages = true" not in cfg:
                same = False
        if same:
            import sysconfig
            paths = sysconfig.get_paths()
            add(paths.get("purelib"))
            add(paths.get("platlib"))
            try:
                import site
                for found in site.getsitepackages():
                    add(found)
            except Exception:
                pass
    if not (env or {}).get("PYTHONNOUSERSITE"):
        home = (env or {}).get("HOME") or os.environ.get("HOME")
        if home:
            for found in sorted(pathlib.Path(home).glob(
                    ".local/lib/python*/site-packages")):
                add(found)
    return dirs


def _pin_site_packages(code_trees, command, cwd, env, imports,
                       local_bases):
    """Bind site-packages code into ``code_trees``.

    For each top-level import that is not stdlib and does not
    resolve beside the entry/cwd or on PYTHONPATH (those trees
    are already pinned): pin the resolved package/module tree
    in site-packages, or record it unresolved so a later
    install changes the descriptor. Startup files (*.pth,
    sitecustomize, usercustomize) in every derived
    site-packages dir are hashed whether or not an import
    names them, because the interpreter executes them before
    the server code runs."""
    site_dirs = _site_packages_dirs(command, cwd, env)
    for site_dir in site_dirs:
        digest = hashlib.sha256()
        startup = sorted(site_dir.glob("*.pth")) + [
            site_dir / name for name in
            ("sitecustomize.py", "usercustomize.py")
            if (site_dir / name).is_file()]
        for path in startup:
            digest.update(path.name.encode())
            digest.update(b"\0")
            try:
                digest.update(path.read_bytes())
            except OSError:
                digest.update(b"<unreadable>")
            digest.update(b"\0")
        tag = hashlib.sha256(
            str(site_dir).encode()).hexdigest()[:16]
        code_trees[f"site-packages-startup:{tag}"] = {
            "sha256": digest.hexdigest(),
            "files": len(startup), "truncated": False}
    pythonpath_bases = []
    for entry in ((env or {}).get("PYTHONPATH") or "").split(
            os.pathsep):
        if entry:
            base = pathlib.Path(entry).expanduser()
            if not base.is_absolute() and cwd:
                base = pathlib.Path(cwd).expanduser() / base
            pythonpath_bases.append(base)
    stdlib = getattr(sys, "stdlib_module_names", frozenset())
    for name in sorted(set(imports))[:256]:
        if name in stdlib:
            continue

        def resolves(base):
            return (base / f"{name}.py").is_file() \
                or (base / name / "__init__.py").is_file()

        if any(resolves(base)
               for base in list(local_bases)
               + pythonpath_bases):
            continue
        found = None
        for site_dir in site_dirs:
            package = site_dir / name
            module = site_dir / f"{name}.py"
            if (package / "__init__.py").is_file() \
                    or package.is_dir():
                found = package
                break
            if module.is_file():
                found = module
                break
            extensions = sorted(site_dir.glob(f"{name}*.so")) \
                + sorted(site_dir.glob(f"{name}*.pyd"))
            if extensions:
                found = extensions[0]
                break
        if found is None:
            code_trees[f"site-packages:{name}"] = {
                "sha256": None, "files": 0, "truncated": False,
                "unresolved": True}
        else:
            code_trees[f"site-packages:{name}"] = \
                _tree_hash(found)


def server_descriptor(name, command, cwd=None, env=None):
    """Canonical launch descriptor for one external stdio server."""
    if not isinstance(name, str) or not name.strip():
        raise McpError("MCP server name is required")
    if not command or not all(isinstance(c, str) and c
                              for c in command):
        raise McpError("stdio command must be a non-empty argv")
    if env is not None and (not isinstance(env, dict) or not all(
            isinstance(k, str) and isinstance(v, str)
            for k, v in env.items())):
        raise McpError("stdio env must map strings to strings")
    if cwd is not None and not isinstance(cwd, (str, os.PathLike)):
        raise McpError("stdio cwd must be a path")
    files = {}
    for index, element in enumerate(command):
        path = pathlib.Path(element).expanduser()
        if not path.is_absolute() and cwd:
            # Relative argv paths resolve against the server's
            # working directory, not the client's.
            path = pathlib.Path(cwd).expanduser() / path
        if not path.is_file() and index == 0 and os.sep not in element:
            # Bare executable name: pin what PATH actually resolves
            # to, so a PATH swap changes the descriptor.
            resolved = shutil.which(
                element,
                path=(env or {}).get("PATH") or os.environ.get("PATH"))
            if resolved:
                path = pathlib.Path(resolved)
        if path.is_file():
            files[element] = _file_hash(path)
    env = env or {}
    # v0.5.4 P0-4: pin a hash of every env VALUE (secrets are
    # hashed, never stored plain). Changing LD_PRELOAD/PYTHONPATH
    # after approval changes the descriptor digest.
    env_value_sha256 = {
        k: hashlib.sha256(str(v).encode()).hexdigest()
        for k, v in sorted(env.items())}
    # Code trees (audit A3): hashing only argv files left the
    # code that actually runs unpinned -- a rewritten -m
    # module or an edited import of the entry script kept
    # `allow`. Pin the resolved module/package tree, the
    # entry script's directory tree, and code-path env trees.
    code_trees = {}
    closure_imports = []
    local_bases = []
    if cwd:
        local_bases.append(pathlib.Path(cwd).expanduser())
    for index, element in enumerate(command):
        if element == "-m" and index + 1 < len(command):
            resolved = _resolve_module(
                command[index + 1], cwd, env)
            if resolved is None:
                code_trees[f"module:{command[index + 1]}"] = {
                    "sha256": None, "files": 0,
                    "truncated": False, "unresolved": True}
            else:
                module_file, package_root = resolved
                code_trees[f"module:{command[index + 1]}"] = \
                    _tree_hash(package_root)
                if module_file.is_file():
                    code_trees[
                        f"module-file:{command[index + 1]}"] = {
                        "sha256": _file_hash(module_file),
                        "files": 1, "truncated": False}
                    if module_file.suffix.lower() == ".py":
                        closure = _entry_closure(module_file)
                        code_trees[
                            f"module-closure:"
                            f"{command[index + 1]}"] = closure
                        closure_imports.extend(
                            closure.get("imports") or [])
                        local_bases.append(
                            module_file.parent)
    for element in command[1:]:
        path = pathlib.Path(element).expanduser()
        if not path.is_absolute() and cwd:
            path = pathlib.Path(cwd).expanduser() / path
        is_entry = path.is_file() and path.suffix.lower() in (
            ".py", ".js", ".mjs", ".cjs", ".sh", ".bash")
        if path.is_file() and not is_entry:
            # Console-script entry (no suffix, python shebang):
            # its imports run exactly like a .py entry's.
            try:
                with open(path, "rb") as handle:
                    first = handle.readline(256)
                is_entry = first.startswith(b"#!") \
                    and b"python" in first
            except OSError:
                is_entry = False
        if is_entry:
            closure = _entry_closure(path)
            code_trees[f"entry-closure:{element}"] = closure
            closure_imports.extend(closure.get("imports") or [])
            local_bases.append(path.parent)
    # Site-packages pinning: imports the closure could not
    # resolve locally are bound to the launched interpreter's
    # site-packages trees (or recorded unresolved), and .pth/
    # sitecustomize startup code is hashed.
    _pin_site_packages(code_trees, command, cwd, env,
                       closure_imports, local_bases)
    for key in ("PYTHONPATH", "NODE_PATH", "LD_LIBRARY_PATH"):
        value = env.get(key)
        if value:
            for entry in value.split(os.pathsep):
                if entry:
                    # Hash the entry: raw env values (paths can
                    # carry secrets) never enter the descriptor.
                    tag = hashlib.sha256(
                        entry.encode()).hexdigest()[:16]
                    code_trees[f"env:{key}:{tag}"] = \
                        _tree_hash(
                            pathlib.Path(entry).expanduser())
    preload = env.get("LD_PRELOAD")
    if preload:
        for entry in preload.replace(":", " ").split():
            tag = hashlib.sha256(
                entry.encode()).hexdigest()[:16]
            code_trees[f"env:LD_PRELOAD:{tag}"] = _tree_hash(
                pathlib.Path(entry).expanduser())
    # Code-option env vars (v0.6.9 lane A): the value hash
    # pinned the string, not the file it names, so rewriting
    # the NODE_OPTIONS --require hook / PYTHONSTARTUP /
    # BASH_ENV / RUBYOPT file kept the old approval. Pin
    # every existing path-like token in those values
    # (relative tokens resolve against the server cwd).
    import shlex
    for key in ("NODE_OPTIONS", "PYTHONSTARTUP", "BASH_ENV",
                "ENV", "RUBYOPT", "PERL5OPT", "PERL5LIB",
                "RUBYLIB", "CLASSPATH", "JAVA_TOOL_OPTIONS",
                "_JAVA_OPTIONS", "JDK_JAVA_OPTIONS",
                "PYTHONHOME", "LUA_PATH", "LUA_CPATH"):
        value = env.get(key)
        if not value:
            continue
        try:
            tokens = shlex.split(value)
        except ValueError:
            tokens = value.split()
        candidates = []
        for token in tokens:
            for piece in token.replace(":", " ").split():
                piece = piece.split("=", 1)[-1] \
                    if "=" in piece else piece
                for prefix in ("--require", "-require", "-r",
                               "-I", "-javaagent:", "-agentpath:"):
                    if piece.startswith(prefix) \
                            and len(piece) > len(prefix):
                        piece = piece[len(prefix):].lstrip("=")
                        break
                if "/" in piece or piece.endswith(
                        (".py", ".js", ".mjs", ".cjs", ".sh",
                         ".rb", ".pl", ".pm", ".jar", ".so")):
                    candidates.append(piece)
        for entry in candidates[:32]:
            path = pathlib.Path(entry).expanduser()
            if not path.is_absolute() and cwd:
                path = pathlib.Path(cwd).expanduser() / path
            if path.exists():
                tag = hashlib.sha256(
                    entry.encode()).hexdigest()[:16]
                code_trees[f"env:{key}:{tag}"] = \
                    _tree_hash(path)
    # Argv elements naming directories (a server root passed
    # as an argument) and env values naming existing files
    # (config/hook paths under arbitrary variable names) are
    # code the launch can read/execute; bind them too, or
    # rewriting them keeps the old approval (lane B).
    for element in command[1:]:
        path = pathlib.Path(element).expanduser()
        if not path.is_absolute() and cwd:
            path = pathlib.Path(cwd).expanduser() / path
        if path.is_dir() and not path.is_symlink():
            code_trees[f"argv-dir:{element}"] = _tree_hash(path)
    env_file_count = 0
    for key, value in sorted(env.items()):
        for token in value.replace(os.pathsep, " ").split():
            if env_file_count >= 64:
                break
            piece = token.split("=", 1)[-1] \
                if "=" in token else token
            if "/" not in piece:
                continue
            path = pathlib.Path(piece).expanduser()
            if not path.is_absolute() and cwd:
                path = pathlib.Path(cwd).expanduser() / path
            if path.is_file():
                tag = hashlib.sha256(
                    piece.encode()).hexdigest()[:16]
                code_trees[f"env-file:{key}:{tag}"] = \
                    _tree_hash(path)
                env_file_count += 1
    return {"name": name, "command": list(command),
            # Canonical absolute cwd (v0.6.7 lane A): a relative
            # cwd pinned as-is meant the same approval covered
            # different directories as the client's own cwd
            # moved. Existing relative-cwd approvals stop
            # matching and need human re-approval (fail-closed).
            "cwd": str(pathlib.Path(cwd).expanduser().resolve())
            if cwd else None,
            "env_keys": sorted(env.keys()),
            "env_value_sha256": env_value_sha256,
            "file_sha256": files,
            "code_trees": code_trees}


def descriptor_digest(descriptor):
    return hashlib.sha256(json.dumps(
        descriptor, sort_keys=True).encode()).hexdigest()


class LaunchGate:
    """Persistent scoped launch approvals, pinned by descriptor."""

    def __init__(self, path):
        self.store = JsonStore(path, "mcp_launch_approval")

    # -- human approval --------------------------------------------------
    def approve(self, name, command, cwd=None, env=None,
                approved_by=None, provenance=None,
                scopes=("launch",), allowed_tools=None,
                expires_at=None, ts=None, _consume=True):
        # Stamp check happens below, once the descriptor
        # digest exists to bind it to (audit A4).
        if not isinstance(approved_by, str) \
                or not approved_by.strip():
            raise McpError("approved_by is required")
        if isinstance(scopes, (str, bytes)) \
                or not isinstance(scopes, (list, tuple, set)):
            raise McpError("scopes must be a list of scope names")
        scopes = sorted(set(scopes or []))
        if "launch" not in scopes or any(
                s not in LAUNCH_SCOPES for s in scopes):
            raise McpError(
                f"scopes must include 'launch' and be a subset of "
                f"{LAUNCH_SCOPES}")
        if allowed_tools is not None and (
                isinstance(allowed_tools, (str, bytes))
                or not isinstance(allowed_tools,
                                  (list, tuple, set))
                or not all(isinstance(t, str) and t
                           for t in allowed_tools)):
            # sorted("read_file") stored single characters and
            # silently denied every tool (v0.6.7 lane A).
            raise McpError(
                "allowed_tools must be a list of tool names")
        if expires_at is not None:
            import math
            if isinstance(expires_at, bool) or not isinstance(
                    expires_at, (int, float)) \
                    or not math.isfinite(expires_at):
                raise McpError("expires_at must be a timestamp")
            if expires_at <= now(ts):
                raise McpError("expires_at must be in the future")
        descriptor = server_descriptor(name, command, cwd=cwd,
                                       env=env)
        digest = descriptor_digest(descriptor)
        if not is_human(
                provenance, "mcp_launch", consume=_consume,
                target=name,
                payload=approve_stamp_payload(
                    name, digest, scopes, allowed_tools,
                    expires_at)):
            raise McpError(
                f"{provenance_label(provenance)} provenance is data, not authority: "
                "only a human can approve launching an MCP server")
        existing = self._active(name, ts=ts)
        if existing is not None \
                and existing["descriptor_sha256"] == digest \
                and existing["scopes"] == scopes \
                and existing["allowed_tools"] == (
                    sorted(allowed_tools)
                    if allowed_tools is not None else None) \
                and existing["expires_at"] == expires_at:
            return existing  # identical approval already active
        # Same descriptor, different scopes/tools/expiry: the
        # new terms supersede (audit B1). Returning the old
        # record silently ignored a human restricting the
        # server -- never report success for a restriction
        # that did not take effect.
        if existing is not None:
            # A new pin supersedes the old one outright; revoking
            # the new approval must not resurrect the old descriptor.
            existing.update(status="superseded",
                            superseded_at=now(ts))
            self.store.put(existing, "mcp_launch_superseded", ts=ts)
        item = {"id": self.store.next_id("launch"), "name": name,
                "descriptor": descriptor,
                "descriptor_sha256": digest, "scopes": scopes,
                "allowed_tools": (sorted(allowed_tools)
                                  if allowed_tools is not None
                                  else None),
                "approved_by": approved_by, "approved_at": now(ts),
                "expires_at": expires_at, "status": "active"}
        return self.store.put(item, "mcp_launch_approved", ts=ts)

    def revoke(self, name, revoked_by, provenance=None, ts=None):
        if not is_human(
                provenance, "mcp_launch", target=name,
                payload={"action": "revoke", "server": name}):
            raise McpError(
                "only a human can revoke a launch approval")
        if not (revoked_by or "").strip():
            raise McpError("revoked_by is required")
        item = self._active(name, ts=ts)
        if item is None:
            raise McpError(f"no active launch approval for {name!r}")
        item.update(status="revoked", revoked_by=revoked_by,
                    revoked_at=now(ts))
        return self.store.put(item, "mcp_launch_revoked", ts=ts)

    def _active(self, name, ts=None):
        at = now(ts)
        active = [item for item in self.store.all()
                  if item["name"] == name
                  and item["status"] == "active"
                  and (item["expires_at"] is None
                       or item["expires_at"] > at)]
        return active[-1] if active else None

    def has_approval(self, name, ts=None):
        return self._active(name, ts=ts) is not None

    # -- the gate ----------------------------------------------------------
    def check(self, name, command, cwd=None, env=None,
              provenance=None, ts=None):
        """Decision dict; allow only on an exact descriptor match."""
        descriptor = server_descriptor(name, command, cwd=cwd,
                                       env=env)
        digest = descriptor_digest(descriptor)

        def decide(decision, reason, approval=None):
            record = {"server": name, "decision": decision,
                      "reason": reason,
                      "descriptor_sha256": digest,
                      "approval_id": approval["id"]
                      if approval else None,
                      "scopes": approval["scopes"]
                      if approval else [],
                      "allowed_tools": approval["allowed_tools"]
                      if approval else None}
            self.store.audit.append("mcp_launch_decision", record,
                                    ts=ts)
            return record

        if not is_human(provenance, "mcp_launch", consume=False,
                        target=name,
                        payload=check_stamp_payload(name, digest)):
            return decide("deny", f"{provenance_label(provenance)} provenance is "
                                  "not human authority")
        approval = self._active(name, ts=ts)
        if approval is None:
            return decide("deny", "no scoped launch approval for "
                                  f"server {name!r} (default-deny)")
        if approval["descriptor_sha256"] != digest:
            return decide(
                "deny",
                f"launch descriptor for {name!r} does not match "
                "its approved pin (command/cwd/env/files changed); "
                "a human must re-approve the new descriptor",
                approval)
        return decide("allow", "scoped launch approval matches "
                               "the pinned descriptor", approval)

    def require(self, name, command, cwd=None, env=None,
                provenance=None, ts=None):
        decision = self.check(name, command, cwd=cwd, env=env,
                              provenance=provenance, ts=ts)
        if decision["decision"] != "allow":
            raise LaunchApprovalRequired(decision["reason"])
        return decision

    def verify_audit(self):
        return self.store.verify_audit()

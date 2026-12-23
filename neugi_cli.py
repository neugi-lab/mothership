#!/usr/bin/env python3
"""NeuGI MotherShip CLI: a proof-carrying mothership powered by SubQ Savant + Snap reflex.

Product entry point. A user points it at their own git repository and a
task; it reads the workspace into one giant-context request, asks for a
proof-carrying workflow plan, verifies every citation deterministically,
shows the exact diff for approval, applies it on a branch, runs the
repository's own tests, and can iterate on test failures. Everything is
exportable (plan, diff, audit log, report).

Core brain: SubQ Savant giant context + Snap reflex; Kilo
keyless helps only the multimodal sense layer. Live fix runs
need your own key (mode-600 file or SUBQ_API_KEY, never
printed):
  neugi-mothership fix --repo ~/myproject --task "Fix the parser crash" \
      --allow-prefix src/ --test-cmd "tests=python3 -m unittest discover"

Offline demo/ingest/scan need no key; a saved-plan fix adds
--mock-plan plan.json and calls no model. Local models are a
privacy opt-in, never forced.

Approval: interactive prompt by default; --approve records an explicit
auto-approval; --dry-run stops after showing the diff.
"""
import argparse
import hashlib
import json
import math
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).parent))
from version import __version__

# Lazy heavy imports (lane B performa, 21 Dec 2026): the
# subcommand handlers below pull in git_executor, harness,
# injection_defense (-> mothership_security_core, ~49% of
# CLI import time) and a dozen mothership_* packages.
# Importing them at module top made even `--version` /
# `--help` pay ~0.5 s. They are now loaded exactly once,
# on first real use: _main_impl() calls
# _ensure_heavy_imports() after argparse has handled
# --version/--help (argparse exits during parse_args,
# before any handler runs), and every handler/helper that
# references a heavy name calls it first, so direct
# importers (tests calling cmd_*/routing_config/...) keep
# the same semantics. Module __getattr__ preserves
# attribute access (neugi_cli.defense, neugi_cli.Meter).
_HEAVY_NAMES = frozenset({
    "git_executor", "harness", "defense", "real_workflow",
    "BudgetExceeded", "ContentCache", "Meter",
    "ProviderError", "core_request", "RoutingConfigError",
    "SmallTaskRefused", "corpus_key", "route_decide",
    "load_routing_config", "run_small_task",
    "validate_routing_config", "EvolutionGate",
    "MemoryGateError", "MemoryStore", "SessionError",
    "SessionStore", "SkillGateError", "SkillStore",
    "heartbeat", "OrganismKillSwitch", "OrganismKilledError",
    "run_feedback_cycle", "v050_budget", "v050_ledger",
    "v050_citations", "v050_temporal", "v050_connectors",
    "v050_decisions", "v050_goals", "v050_handoff",
    "v050_surfaces", "v050_threads", "build_evidence_server",
    "evidence_paths_from_home", "mcp_generate",
    "mcp_promote", "SnapClient", "approval_risk",
    "heartbeat_triage", "route_task", "ReplayError",
    "audit_decision", "cf_counterfactual", "pivotal_facts",
    "cf_replay", "verify_pin_stamp", "verify_report",
    "CapsuleError", "audit_with_capsule",
    "counterfactual_with_capsule", "seal_capsule",
    "stamp_pin", "verify_capsule", "SpecialistRegistry",
    "build_repo_map", "review_diff", "domain_describe",
    "domains_status", "EVOLUTION_LABEL",
    "run_seeded_adaptation", "ANTICIPATION_RULES",
    "FollowThrough", "proactive_status",
    "v057_pattern_status", "_log_redact", "AttachmentError",
    "effort_budget", "fetch_models", "load_attachments",
    "session_context_block", "snap_route_decision"})
_heavy_loaded = False


def _ensure_heavy_imports():
    """Import the heavy handler dependencies once and
    publish them as module globals (same names the old
    top-level imports bound). Idempotent; a failed import
    leaves the flag clear so a retry re-attempts."""
    global _heavy_loaded
    if _heavy_loaded:
        return
    import git_executor
    import harness
    import injection_defense as defense
    import real_workflow
    from mothership_efficiency import (
        BudgetExceeded, ContentCache, Meter, ProviderError,
        core_request, RoutingConfigError, SmallTaskRefused,
        corpus_key, decide as route_decide,
        load_config as load_routing_config, run_small_task,
        validate_config as validate_routing_config)
    from mothership_organism import (
        EvolutionGate, MemoryGateError, MemoryStore,
        OrganismKillSwitch, OrganismKilledError,
        SessionError, SessionStore, SkillGateError,
        SkillStore, heartbeat, run_feedback_cycle)
    from mothership_trust import budget as v050_budget
    from mothership_trust import ledger as v050_ledger
    from mothership_trust import citations as v050_citations
    from mothership_trust import temporal as v050_temporal
    from mothership_trust import (
        connectors as v050_connectors,
        decisions as v050_decisions, goals as v050_goals,
        handoff as v050_handoff, surfaces as v050_surfaces,
        threads as v050_threads)
    from mothership_mcp import (
        build_evidence_server, evidence_paths_from_home,
        generate as mcp_generate, promote as mcp_promote)
    from mothership_snap import (
        SnapClient, approval_risk, heartbeat_triage,
        route_task)
    from mothership_counterfactual import (
        ReplayError, audit_decision,
        counterfactual as cf_counterfactual, pivotal_facts,
        replay as cf_replay, verify_pin_stamp, verify_report)
    from mothership_capsule import (
        CapsuleError, audit_with_capsule,
        counterfactual_with_capsule, seal_capsule, stamp_pin,
        verify_capsule)
    from mothership_coding import (
        SpecialistRegistry, build_repo_map, review_diff)
    from mothership_domains import describe as domain_describe
    from mothership_domains import domains_status
    from mothership_evolution import LABEL as EVOLUTION_LABEL
    from mothership_evolution import run_seeded_adaptation
    from mothership_proactive import (
        ANTICIPATION_RULES, FollowThrough, proactive_status)
    from mothership_surfaces import (
        pattern_status as v057_pattern_status)
    from mothership_organism._log import redact as _log_redact
    from mothership_product_wiring import (
        AttachmentError, effort_budget, fetch_models,
        load_attachments, session_context_block,
        snap_route_decision)
    globals().update({
        name: value for name, value in locals().items()
        if name in _HEAVY_NAMES})
    _heavy_loaded = True


def __getattr__(name):
    # PEP 562: neugi_cli.<heavy name> loads on first access,
    # exactly like the old top-level binding, without making
    # `import neugi_cli` itself pay for it.
    if name in _HEAVY_NAMES:
        _ensure_heavy_imports()
        return globals()[name]
    raise AttributeError(
        f"module {__name__!r} has no attribute {name!r}")


def organism_home(args):
    """Local organism state (memory/skills/sessions/evolution).
    Default ~/.neugi-mothership; override with --organism-home or
    NEUGI_MOTHERSHIP_HOME. Local only: nothing leaves the machine."""
    raw = getattr(args, "organism_home", None) or \
        os.environ.get("NEUGI_MOTHERSHIP_HOME") or \
        os.environ.get("NEUGI_HOME") or "~/.neugi-mothership"
    return pathlib.Path(raw).expanduser()

def efficiency_home(args):
    """Local cache/meter state lives with the organism home."""
    return organism_home(args)


STARTER_CONFIG_NAME = "neugi-mothership.json"

# A starter config is preferences, never a credential store:
# keys that look like secrets are refused outright so nobody
# pastes a key into a file that gets committed by accident.
_SECRET_CONFIG_KEYS = {
    "api_key", "apikey", "secret", "client_secret", "password",
    "passwd", "private_key", "access_token", "auth_token",
    "refresh_token", "token", "key", "credential", "credentials"}
_SECRET_CONFIG_SUFFIXES = ("_api_key", "_secret", "_password",
                           "_private_key")


def _secret_config_keys(cfg):
    """Secret-looking key paths in a starter config (names only)."""
    found = []

    def walk(node, prefix):
        if not isinstance(node, dict):
            return
        for key, value in node.items():
            lowered = str(key).lower()
            if lowered in _SECRET_CONFIG_KEYS or lowered.endswith(
                    _SECRET_CONFIG_SUFFIXES):
                found.append(prefix + str(key))
            walk(value, prefix + str(key) + ".")

    walk(cfg, "")
    return found


def _read_starter_config(path):
    """(cfg, error) for one starter config file; never raises.

    ``error`` is a plain-language string the caller can show a
    human; a broken config is a fixable mistake, not a crash.
    """
    try:
        text = pathlib.Path(path).expanduser().read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None, (f"config {path} is not UTF-8 text; "
                      "re-save it as UTF-8 and re-run "
                      "neugi-mothership init")
    except OSError as exc:
        return None, (f"cannot read config {path} "
                      f"({exc.strerror or exc})")
    try:
        cfg = json.loads(text)
    except ValueError as exc:
        return None, (f"config {path} is not valid JSON ({exc}); "
                      "fix the file or delete it and re-run "
                      "neugi-mothership init")
    if not isinstance(cfg, dict):
        return None, (f"config {path} must be a JSON object, "
                      f"got {type(cfg).__name__}")
    problems = _config_type_problems(cfg)
    if problems:
        return None, (f"config {path} has type errors: "
                      + "; ".join(problems))
    secret_keys = _secret_config_keys(cfg)
    if secret_keys:
        return None, (
            f"config {path} contains secret-looking keys "
            f"({', '.join(secret_keys)}); configs never carry "
            "secrets here: remove them and use SUBQ_API_KEY or "
            "a mode-600 --key-file instead")
    return cfg, None


def _load_starter_config(args):
    """(cfg, path) for the starter config this run consumes.

    An explicit --config must exist and be valid. Without one,
    ./neugi-mothership.json is consumed when present (the file
    `init` writes); absent means no starter config, which is
    the historical default behaviour. A present-but-broken
    config fails with a human error, never a traceback and
    never silently ignored.
    """
    cached = getattr(args, "_starter_config", None)
    if cached is not None:
        return cached
    explicit = getattr(args, "config", None)
    if explicit:
        path = pathlib.Path(explicit).expanduser()
        if not path.is_file():
            raise SystemExit(
                f"Config error: {path} does not exist. Create "
                "one with: neugi-mothership init --out "
                f"{path} (or drop --config). Nothing was run.")
    else:
        path = pathlib.Path.cwd() / STARTER_CONFIG_NAME
        if not path.is_file():
            result = (None, None)
            args._starter_config = result
            return result
    cfg, error = _read_starter_config(path)
    if error:
        raise SystemExit(f"Config error: {error}. "
                         "Nothing was run.")
    result = (cfg, path)
    args._starter_config = result
    return result


def _starter_routing_layer(cfg):
    """Flat routing/budget keys a starter config contributes.

    Both shapes are honoured: the nested init shape
    (routing.core_provider/small_provider/pin plus top-level
    budget_*) and the flat routing-config shape. Unknown keys
    are ignored here (doctor notes them); known keys were
    already type-checked by _read_starter_config.
    """
    layer = {}
    if not cfg:
        return layer
    routing = cfg.get("routing") or {}
    for key in ("core_provider", "small_provider", "pin"):
        if routing.get(key) is not None:
            layer[key] = routing[key]
    for key in ("core_provider", "core_model", "small_provider",
                "small_model", "small_max_input_chars",
                "small_max_output_tokens", "pin", "budget_tokens",
                "budget_cost_usd", "price_per_1k_tokens_usd",
                "budget_action"):
        if cfg.get(key) is not None:
            layer[key] = cfg[key]
    return layer


def routing_config(args):
    """User routing config (Stage 5); invalid config fails closed.

    Precedence, lowest first: built-in defaults, the starter
    config (./neugi-mothership.json or --config: routing +
    budget), an explicit --routing-config file, then
    --budget-tokens/--budget-cost flags. Explicit always wins.
    """
    _ensure_heavy_imports()
    starter, _path = _load_starter_config(args)
    layer = _starter_routing_layer(starter)
    try:
        if getattr(args, "routing_config", None):
            explicit = load_routing_config(args.routing_config)
            # load_config merged defaults in; only keys the
            # user actually set may override the starter layer.
            raw = json.loads(pathlib.Path(
                args.routing_config).expanduser().read_text(encoding="utf-8"))
            for key in raw:
                layer[key] = explicit[key]
        cfg = validate_routing_config(layer)
        if not getattr(args, "routing_config", None):
            _mp, _mp_err = _setting(
                args, "model_provider", "SubQ Savant")
            if _mp_err is None and \
                    _mp == "Kilo keyless (no key)":
                cfg["core_provider"] = "kilo"
                cfg["core_model"] = "kilo-auto/free"
                cfg["small_provider"] = "kilo"
                cfg["small_model"] = "kilo-auto/free"
    except RoutingConfigError as exc:
        raise SystemExit(f"Routing config error: {exc}")
    except (OSError, ValueError) as exc:
        raise SystemExit(
            f"Routing config error: cannot read "
            f"{args.routing_config} ({exc})")
    if getattr(args, "budget_tokens", None) is not None:
        cfg["budget_tokens"] = args.budget_tokens
    if getattr(args, "budget_cost", None) is not None:
        cfg["budget_cost_usd"] = args.budget_cost
    return cfg


def make_meter(cfg):
    _ensure_heavy_imports()
    return Meter(budget_tokens=cfg.get("budget_tokens"),
                 budget_cost_usd=cfg.get("budget_cost_usd"),
                 price_per_1k_tokens_usd=cfg.get(
                     "price_per_1k_tokens_usd"),
                 budget_action=cfg.get("budget_action", "warn"))


TEXT_SUFFIXES = {".py", ".md", ".txt", ".rst", ".json", ".toml", ".yaml",
                 ".yml", ".js", ".ts", ".html", ".css", ".cfg", ".ini"}
SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv",
             "venv", "vendor"}

# Credential-shaped files never enter model context or an ingest
# bundle (v0.5.9 P1-11): name denylist + content secret scan.
_CREDENTIAL_NAMES = {
    "credentials.json", "credential.json", "secrets.json",
    "secret.json", "tokens.json", "token.json", "auth.json",
    ".npmrc", ".pypirc", ".netrc", "id_rsa", "id_ed25519",
    "id_ecdsa", "keyfile", "api_key", "apikey"}
_CREDENTIAL_SUFFIXES = (".pem", ".key", ".p12", ".pfx", ".keystore")


def _is_credential_file(path):
    name = path.name.lower()
    if name in _CREDENTIAL_NAMES or name.endswith(
            _CREDENTIAL_SUFFIXES):
        return True
    if name.startswith((".env", "credentials", "secret")):
        return True
    return False


def _has_secret_content(text):
    """Secret-shaped content check for ingest (iteration-1 prompt).

    Delegates to secret_scan.has_secret_content, the single
    owner of the pattern table, anchor prefilter and windowed
    haystack (v0.10.3: the old copy here ran all 82 patterns
    over every file). Fail closed: if the scanner cannot load,
    treat content as secret-shaped rather than waving it
    through.
    """
    try:
        import secret_scan
    except Exception:
        return True
    return secret_scan.has_secret_content(text)

def _write_no_follow(path, text):
    """Write a predictable-name artifact without following a
    planted symlink at that name (O_NOFOLLOW, fail closed)."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL
                 | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)


def say(message):
    print(message, flush=True)


# Context budget for one giant-context request. The cap exists
# because the whole corpus rides in a single model request (and
# in memory as lines): unbounded ingest would OOM the CLI or
# blow the provider context silently. Reads are streaming and
# bounded: a file larger than the remaining budget is skipped
# whole (never loaded, never half-included, citations stay
# exact) and scanning continues with later, smaller files.
# Raise per run with fix/scan --max-context-files/--max-context-chars,
# or pick files explicitly with --context-file (generate the list
# with: neugi-mothership ingest <folder> --context-list list.txt).
DEFAULT_MAX_CONTEXT_FILES = 2000
DEFAULT_MAX_CONTEXT_CHARS = 12_000_000
# One file bigger than this is skipped whole (labelled partial)
# instead of eating the scan budget; raise via max_file_chars.
DEFAULT_MAX_FILE_CHARS = 4_000_000


def _read_text_bounded(path, max_chars):
    """Stream a text file, returning its text or None if it
    exceeds max_chars. Never holds more than max_chars + one
    chunk, so a multi-GB text file cannot OOM ingest."""
    chunks, total = [], 0
    with path.open("r", errors="replace", encoding="utf-8") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_chars:
                return None
            chunks.append(chunk)
    return "".join(chunks)


def _ingest_candidates(repo):
    """Deterministic ingest candidate list [(path, rel, size)].

    Every filter that does not need file content, in the
    exact sorted order serial ingest always walked: skip
    dirs/dot paths, symlinks, non-files, non-text suffixes,
    credential-shaped names.
    """
    candidates = []
    # Prune skipped/dot trees during the walk instead of
    # enumerating every file under node_modules/.venv/.git
    # and filtering afterwards (large-repo scan cost).
    for dirpath, dirnames, filenames in os.walk(repo):
        dirnames[:] = [d for d in dirnames
                       if d not in SKIP_DIRS
                       and not d.startswith(".")
                       and not pathlib.Path(
                           dirpath, d).is_symlink()]
        base = pathlib.Path(dirpath)
        for name in filenames:
            if name.startswith("."):
                continue
            path = base / name
            if path.suffix.lower() not in TEXT_SUFFIXES:
                continue
            if path.is_symlink() or not path.is_file():
                continue
            if _is_credential_file(path):
                continue
            try:
                size = path.stat().st_size
            except OSError:
                size = 0
            candidates.append(
                (path, path.relative_to(repo), size))
    candidates.sort(key=lambda item: item[1].parts)
    return candidates


def _ingest_workers(candidate_bytes, candidate_count):
    """Worker count for parallel ingest read+secret-check.

    Same NEUGI_SCAN_WORKERS override as the injection scan:
    1 forces serial, N>1 forces N. Unset: parallel only
    when there is enough content that worker spawn (Windows
    re-imports secret_scan per worker) is noise against the
    secret scan, capped at 4 workers.
    """
    raw = os.environ.get("NEUGI_SCAN_WORKERS")
    if raw is not None:
        try:
            return max(1, min(16, int(raw)))
        except ValueError:
            return 1
    if candidate_bytes < 4_000_000 or candidate_count < 16:
        return 1
    return min(4, os.cpu_count() or 1)


def ingest_repo(repo, max_files=DEFAULT_MAX_CONTEXT_FILES,
                max_chars=DEFAULT_MAX_CONTEXT_CHARS,
                max_file_chars=DEFAULT_MAX_FILE_CHARS,
                progress=None, stats=None):
    """Read the user's workspace (text files) deterministically.

    Returns [(relpath, [lines])]. Files that do not fit the
    remaining char budget are skipped whole and reported; the
    scan continues so one huge generated file early in sort
    order no longer starves every later file (the old code
    broke out of the loop and dropped the rest silently).
    Binary content (NUL bytes), .git/vendor/dependency trees
    and credential files are skipped. ``progress(included,
    relpath)`` is called per included file; ``stats``, when a
    dict is passed, is filled with skip counts and ``partial``
    (True when any limit skipped content, so callers must not
    present the result as a complete scan).

    Read + secret-check run in a worker pool on large repos
    (v0.10.6 lane B), in bounded batches; inclusion decisions
    are then applied serially in the original sorted order,
    so files, notes, progress, skip counts and budget
    behaviour are identical to the serial ingest. A pool
    failure falls back to serial reads for the rest; a read
    error still raises, in serial order, for exactly the
    files serial ingest would have read.
    """
    if max_files <= 0 or max_chars <= 0:
        raise ValueError("context caps must be positive")
    repo = pathlib.Path(repo)
    candidates = _ingest_candidates(repo)
    files, total, skipped_big, skipped_cap = [], 0, [], 0
    skipped_secret = skipped_binary = 0

    def apply(rel, result):
        nonlocal total, skipped_cap, skipped_secret
        nonlocal skipped_binary
        if len(files) >= max_files:
            skipped_cap += 1
            return
        text, is_binary, is_secret, error = result
        if error is not None:
            raise OSError(error[0], error[1])
        if text is None or len(text) > min(
                max_file_chars, max_chars - total):
            skipped_big.append(rel.as_posix())
            return
        if is_binary:
            skipped_binary += 1
            return
        if is_secret:
            skipped_secret += 1
            say(f"Note: skipped {rel} (secret-shaped content; "
                "never sent to a model).")
            return
        if not text.strip():
            return
        total += len(text)
        files.append((rel.as_posix(), text.splitlines()))
        if progress is not None:
            progress(len(files), rel.as_posix())

    def serial_result(path):
        # Bounded by the remaining budget, as serial ingest
        # always was: an oversized file is not read whole.
        text = _read_text_bounded(
            path, min(max_file_chars, max_chars - total))
        if text is None:
            return (None, False, False, None)
        if "\x00" in text:
            return (text, True, False, None)
        return (text, False, _has_secret_content(text), None)

    workers = _ingest_workers(
        sum(size for _p, _r, size in candidates),
        len(candidates))
    worker_fn = None
    if workers > 1 and len(candidates) > 1:
        try:
            import secret_scan
            worker_fn = secret_scan.ingest_candidate_worker
        except Exception:
            workers = 1
    index = 0
    pool = None
    try:
        while index < len(candidates):
            if len(files) >= max_files:
                skipped_cap += len(candidates) - index
                break
            if worker_fn is None:
                path, rel, _size = candidates[index]
                index += 1
                apply(rel, serial_result(path))
                continue
            # Bounded batch: at most 64 files / ~16MB read
            # ahead, so a huge repo cannot be loaded whole
            # before budget decisions are applied.
            batch, batch_bytes = [], 0
            while index + len(batch) < len(candidates) \
                    and len(batch) < 64 \
                    and (not batch or batch_bytes < 16_000_000):
                batch.append(candidates[index + len(batch)])
                batch_bytes += batch[-1][2]
            try:
                if pool is None:
                    from concurrent.futures import \
                        ProcessPoolExecutor
                    pool = ProcessPoolExecutor(
                        max_workers=workers)
                results = list(pool.map(
                    worker_fn,
                    [(str(path), max_file_chars)
                     for path, _rel, _size in batch]))
            except Exception:
                # Pool infrastructure failure: finish serially.
                # Read errors are result tuples, not pool
                # exceptions, so this cannot mask one.
                worker_fn = None
                if pool is not None:
                    pool.shutdown(wait=False, cancel_futures=True)
                    pool = None
                continue
            index += len(batch)
            for (_path, rel, _size), result in zip(
                    batch, results):
                apply(rel, result)
    finally:
        if pool is not None:
            pool.shutdown(wait=True)
    if skipped_big or skipped_cap:
        say(f"Note: context budget reached: included "
            f"{len(files)} files / {total} chars "
            f"(cap {max_files} files / {max_chars} chars); "
            f"skipped {len(skipped_big)} file(s) too large for "
            f"the remaining budget"
            + (f" ({', '.join(skipped_big[:5])}"
               f"{', ...' if len(skipped_big) > 5 else ''})"
               if skipped_big else "")
            + (f" and {skipped_cap} file(s) over the file cap"
               if skipped_cap else "")
            + ". Raise --max-context-files/--max-context-chars, "
              "or choose files explicitly: generate a list with "
              "`neugi-mothership ingest <folder> "
              "--context-list list.txt`, trim it, then pass "
              "`fix --context-file list.txt`.")
    if stats is not None:
        stats.update({
            "included_files": len(files),
            "included_chars": total,
            "skipped_too_large": len(skipped_big),
            "skipped_over_cap": skipped_cap,
            "skipped_secret": skipped_secret,
            "skipped_binary": skipped_binary,
            "partial": bool(skipped_big or skipped_cap),
        })
    return files

def read_key(args):
    if args.key_file:
        path = pathlib.Path(args.key_file).expanduser()
        if path.exists():
            if path.is_symlink():
                raise SystemExit("key file is a symlink; refusing")
            mode = path.stat().st_mode & 0o777
            # nt: st_mode synthesized (0666); ACL is the boundary,
            # and "chmod 600" cannot fix a Windows ACL.
            if os.name != "nt" and mode & 0o077:
                raise SystemExit(
                    f"key file mode {mode:03o} is broader than 600; "
                    "chmod 600 it first")
            return path.read_text(encoding="utf-8").strip()
    return os.environ.get("SUBQ_API_KEY", "").strip() or None


def split_command(command, _nt=None):
    """Split a user command line without mangling Windows paths.

    POSIX shlex eats backslashes, turning
    ``C:\\Users\\me\\python.exe`` into ``C:Usersmepython.exe``
    (reaudit P1-1). On Windows split non-POSIX, which keeps
    backslashes, then strip one layer of surrounding quotes the
    way the workspace terminal parser already does.
    """
    try:
        if (os.name == "nt") if _nt is None else _nt:
            return [tok[1:-1] if len(tok) >= 2 and
                    tok[0] == tok[-1] and tok[0] in "\"'"
                    else tok
                    for tok in shlex.split(command, posix=False)]
        return shlex.split(command)
    except ValueError as exc:
        raise SystemExit(
            f"cannot parse command {command!r}: {exc}; "
            "quote paths that contain spaces") from None


def parse_test_cmds(pairs):
    commands = {}
    for pair in pairs or []:
        label, sep, command = pair.partition("=")
        if not sep or not command.strip():
            raise SystemExit(
                f"--test-cmd must look like label=command, got {pair!r}")
        argv = split_command(command.strip())
        if not argv:
            raise SystemExit(
                f"--test-cmd must look like label=command, got {pair!r}")
        commands[label.strip()] = argv
    return commands


def parse_test_targets(pairs):
    """label=path (repeatable): declare the file tree a test label
    executes, for commands (make, npm) whose targets cannot be
    resolved from argv. Approval binds that tree's contents;
    undeclared unresolvable labels fail closed."""
    targets = {}
    for pair in pairs or []:
        label, sep, path = pair.partition("=")
        if not sep or not path.strip():
            raise SystemExit(
                f"--test-target must look like label=path, got {pair!r}")
        targets.setdefault(label.strip(), []).append(path.strip())
    return targets


def _git_current_branch(repo):
    """Current branch name, or None (detached/unreadable)."""
    try:
        out = subprocess.run(
            ["git", "-C", str(repo), "branch", "--show-current"],
            capture_output=True, text=True, timeout=10,
                encoding="utf-8", errors="replace")
        name = out.stdout.strip()
        return name or None
    except Exception:
        return None


def _plain_approval_summary(accepted):
    """Layperson summary before the exact-steps detail line:
    what will change and which test labels will run, no argv
    or hashes (those stay in the Details block below)."""
    edits = [s["path"] for s in accepted if s["op"] != "run_tests"]
    tests = [s.get("label") or s.get("test_label") or "tests"
             for s in accepted if s["op"] == "run_tests"]
    lines = []
    lines.append("Will change: " +
                 (", ".join(edits) if edits else "nothing"))
    if tests:
        lines.append("Will then run your test command(s): " +
                     ", ".join(str(x) for x in tests))
    lines.append("Nothing is applied until you approve.")
    return "\n".join(lines)


def _plan_source(args):
    """One honest label for where the plan came from, reused in
    stdout, report, learning, plan.json, lesson and session so a
    planted offline plan can never be relabelled downstream."""
    if getattr(args, "mock_plan", None):
        return ("offline mock plan (planted file, "
                "no model called)")
    label = getattr(args, "_brain_label", None)
    if label:
        return label
    if getattr(args, "live", False):
        return ("live SubQ Savant core brain "
                "(your own key)")
    return "live SubQ Savant core brain (your own key)"


def _settings_home(args):
    """Where settings live for CLI consumers: explicit organism
    home, else the canonical NEUGI_MOTHERSHIP_HOME (legacy alias
    NEUGI_HOME still honoured, lower priority), else the shared
    default. settings set and fix must read the same store."""
    raw = getattr(args, "organism_home", None) or \
        getattr(args, "home", None) or \
        os.environ.get("NEUGI_MOTHERSHIP_HOME") or \
        os.environ.get("NEUGI_HOME") or "~/.neugi-mothership"
    return pathlib.Path(raw).expanduser()


def _setting(args, key, default):
    """Read one setting; (value, error). Unreadable store is
    reported, never silently treated as the default by callers
    that gate egress or approval on it."""
    try:
        from mothership_gateway.settings import SettingsStore
        return SettingsStore(_settings_home(args)).get(key), None
    except Exception as exc:
        return default, exc


def _apply_fake_ip_consent(args):
    """Register per-host fake-IP consent for this CLI run.

    Sources, both explicit user acts: the ``fake_ip_hosts``
    setting (Settings UI / settings set) and repeatable
    ``--allow-fake-ip-host HOST`` flags for this run only.
    Registered with the one transport owner, so every
    credential leg this process opens (Savant/Snap/BYOK/
    Frigate/connector/MCP) consults the same per-host
    allowlist. No setting and no flag = empty = fail
    closed, exactly the old behaviour. A malformed flag
    host or unreadable setting refuses the run before any
    model call instead of silently widening or narrowing
    consent. Returns an exit code to stop with, or None."""
    flag_hosts = getattr(args, "allow_fake_ip_host", None) or []
    value, error = _setting(args, "fake_ip_hosts", "")
    if error is not None and flag_hosts:
        say(f"Sorry: your settings could not be read "
            f"({error}), so MotherShip cannot tell which "
            "fake-IP hosts you consented to and made no "
            "model call (fail closed).")
        return 2
    if error is not None:
        value = ""
    try:
        from mothership_http_transport import (
            normalise_fake_ip_hosts,
            set_fake_ip_consent_hosts)
        hosts = normalise_fake_ip_hosts(value) | \
            normalise_fake_ip_hosts(flag_hosts)
    except ValueError as exc:
        say(f"Sorry: {exc}. No model call was made.")
        say("What to try: name exact provider hostnames, "
            "for example --allow-fake-ip-host api.subq.ai, "
            "or save them in Settings fake-IP hosts.")
        return 2
    set_fake_ip_consent_hosts(hosts)
    if hosts:
        say("Fake-IP consent (per host, https only): "
            + ", ".join(sorted(hosts))
            + ". Only these hostnames may resolve into "
              "198.18.0.0/15 on this run; every other host "
              "stays refused.")
    return None


def _model_provider_gate(args, live):
    """model_provider setting, wired as a safety gate.

    The only live core brain for CLI runs today is SubQ
    Savant. Local model and Other API drive app chat (local
    loopback / BYOK allowlist), not CLI fix/assist runs. If
    the user saved Kilo keyless / Local model / Other API, a
    default live CLI run must refuse instead of silently
    sending their workspace to Savant under a false privacy
    belief. Explicit choices win and are labelled: --live,
    --routing-config, --mock-plan and --dry-run are deliberate
    per-run acts. Returns an exit code to stop with, or None
    to proceed."""
    value, error = _setting(args, "model_provider", "SubQ Savant")
    if error is not None:
        if live:
            say(f"Sorry: your settings could not be read "
                f"({error}), so MotherShip cannot tell which "
                "brain you chose and made no model call "
                "(fail closed).")
            say("What to try: check the settings store, or "
                "run offline with --mock-plan / demo / ingest.")
            return 2
        return None
    if value in ("SubQ Savant", "Kilo keyless (no key)"):
        # Kilo is wired as an explicit opt-in live brain
        # (kilo-auto/free, keyless); routing_config pins
        # core+small to Kilo for this run. Savant remains
        # the default core brain when not chosen.
        return None
    if not live:
        say(f"Note: settings model_provider is {value!r}; this "
            "offline run calls no model, so nothing was sent "
            "anywhere.")
        return None
    where = ("that brain drives app chat only, not CLI "
             "live runs" if value in ("Local model",
                                      "Other API")
             else "that brain is not wired yet")
    say(f"Sorry: settings model_provider is {value!r}, and "
        f"{where}. The only live core brain for CLI runs "
        "today is SubQ Savant, so MotherShip refused instead "
        "of silently sending your workspace to Savant. No "
        "model was called and nothing was changed.")
    say("What to try: set it back with `neugi-mothership "
        "settings set model_provider 'SubQ Savant'`, or run "
        "offline (--mock-plan, demo, ingest, scan). Explicit "
        "--live / --routing-config choices override the saved "
        "preference for that run and say so.")
    return 2


def _final_plan_tests_failed(results):
    """True when the last run_tests per label failed.

    A plan legitimately runs the failing tests first (the
    specification), edits, then re-runs them; only the final
    result per label is the outcome (live trivial retest
    2026-12-15: baseline FAIL, post-edit PASS, verification
    PASS must exit 0).
    """
    last = {}
    for result in results or []:
        if result.get("op") == "run_tests" and result.get("test"):
            last[result["test"]["label"]] = \
                result["test"]["passed"]
    return any(not passed for passed in last.values())


def _fix_test_evidence(last_iteration):
    """Test evidence that the applied edit works (Turn 3 P1-3).

    Evidence is a passing --verify-label run, or a passing
    run_tests step positioned after the last edit step in the
    final iteration. Baseline tests before the edit prove the
    bug existed, not that the fix works, so they do not count.
    A failed/unreported edit, or no edit at all, proves nothing
    either: passing tests then only show the pre-existing state
    (Turn 3 residual). Malformed verification entries (missing
    "passed", non-dict) are not evidence and never raise.
    Returns (kind, labels): kind is "verification",
    "plan_tests_after_edit", or "none"."""
    results = (last_iteration or {}).get("step_results") or []
    edits = [r for r in results if isinstance(r, dict)
             and r.get("op") != "run_tests"]
    if not edits or any(r.get("ok") is not True for r in edits):
        return "none", []
    verification = (last_iteration or {}).get("verification") or {}
    if isinstance(verification, dict) and verification and all(
            isinstance(v, dict) and v.get("passed")
            for v in verification.values()):
        return "verification", sorted(verification)
    last_edit = max(
        index for index, result in enumerate(results)
        if isinstance(result, dict)
        and result.get("op") != "run_tests")
    labels = []
    for index, result in enumerate(results):
        test = result.get("test") if isinstance(result, dict) \
            else None
        if index > last_edit and result.get("op") == "run_tests" \
                and isinstance(test, dict) and test.get("passed") \
                and test.get("label"):
            labels.append(test["label"])
    if labels:
        return "plan_tests_after_edit", sorted(set(labels))
    return "none", []


def cmd_fix(args):
    _consent = _apply_fake_ip_consent(args)
    if _consent is not None:
        return _consent
    _ensure_heavy_imports()
    if getattr(args, "max_iterations", 1) < 1:
        say("Sorry: --max-iterations must be at least 1. "
            "Nothing was changed.")
        return 2
    if getattr(args, "mock_plan", None) and \
            getattr(args, "live", False):
        # Fail closed (v0.7.0 lane B P1-1): iteration 1 would use
        # the planted plan while repair iterations and
        # --classify-task called live models, yet every label
        # said "offline, no model called": hidden egress and
        # spending in the audit artifacts. Pick one source.
        raise SystemExit(
            "--mock-plan cannot combine with --live: the mock "
            "plan is offline and planted, --live is the advanced "
            "opt-in Savant path (including repair iterations "
            "and --classify-task). "
            "Run one or the other so the plan_source label "
            "stays true.")
    if getattr(args, "approve", False) and \
            getattr(args, "allow_test_network", False):
        raise SystemExit(
            "--approve cannot combine with --allow-test-network: "
            "auto-approval plus network tests needs a human present")
    # Starter config (init): fix_defaults supply --repo /
    # --allow-prefix / --test-cmd only when the flag was not
    # given; explicit flags always win. A broken config is a
    # human error here, before anything is touched.
    starter, starter_path = _load_starter_config(args)
    fix_defaults = (starter or {}).get("fix_defaults") or {}
    _from_config = []
    if not getattr(args, "repo", None) and fix_defaults.get("repo"):
        args.repo = fix_defaults["repo"]
        _from_config.append("repo")
    if not getattr(args, "allow_prefix", None) and \
            fix_defaults.get("allow_prefix"):
        args.allow_prefix = list(fix_defaults["allow_prefix"])
        _from_config.append("allow_prefix")
    if not getattr(args, "test_cmd", None) and \
            fix_defaults.get("test_cmds"):
        args.test_cmd = [
            f"{label}={command}" for label, command in
            fix_defaults["test_cmds"].items()]
        _from_config.append("test_cmds")
    if _from_config:
        say(f"Config: {starter_path} supplied fix defaults "
            f"({', '.join(_from_config)}); explicit flags "
            "override them.")
    if not getattr(args, "repo", None):
        say("Sorry: fix needs --repo PATH (or fix_defaults.repo "
            "in neugi-mothership.json; write one with: "
            "neugi-mothership init). Nothing was changed.")
        return 2
    if not getattr(args, "allow_prefix", None):
        say("Sorry: fix needs at least one --allow-prefix "
            "(e.g. --allow-prefix src/), or "
            "fix_defaults.allow_prefix in neugi-mothership.json "
            "(write one with: neugi-mothership init). Nothing "
            "was changed.")
        return 2
    started = time.monotonic()
    repo = pathlib.Path(args.repo).expanduser().resolve()
    if not (repo / ".git").exists():
        say(f"Sorry, {repo} is not a git repository. NeuGI MotherShip "
            "works on a git repo so every change is reviewable and "
            "reversible. Run `git init` there first, or pass --repo "
            "pointing at your project.")
        return 2
    if args.task:
        task = args.task
    else:
        try:
            task = pathlib.Path(args.task_file).expanduser() \
                .read_text(encoding="utf-8")
        except UnicodeDecodeError:
            say(f"Sorry: the task file {args.task_file} "
                "is not UTF-8 text. Nothing was changed.")
            say("What to try: re-save it as UTF-8, or "
                "pass --task \"describe the fix\".")
            return 2
        except OSError as exc:
            say(f"Sorry: I cannot read the task file "
                f"{args.task_file} ({exc.strerror or exc}). "
                "Nothing was changed.")
            say("What to try: check the --task-file path, or "
                "pass --task \"describe the fix\".")
            return 2
    mock_steps = None
    if args.mock_plan:
        # Validate the planted plan file BEFORE any session,
        # export, or work branch exists (v0.7.1 lane B P1-4):
        # a broken mock used to exit 0 after moving the user
        # onto a fresh branch with no plan applied.
        try:
            mock_text = pathlib.Path(
                args.mock_plan).expanduser().read_text(
                    encoding="utf-8")
        except UnicodeDecodeError:
            say(f"Sorry: the mock plan file "
                f"{args.mock_plan} is not UTF-8 text. "
                "Nothing was changed and no branch "
                "was made.")
            say("What to try: re-save it as UTF-8, "
                "then run fix again.")
            return 2
        except OSError as exc:
            say(f"Sorry: I cannot read the mock plan file "
                f"{args.mock_plan} ({exc.strerror or exc}). "
                "Nothing was changed and no branch was made.")
            say("What to try: check the --mock-plan path, "
                "then run fix again.")
            return 2
        mock_steps, mock_error = real_workflow.salvage_plan(
            mock_text)
        if mock_error or not mock_steps:
            say(f"Sorry: the mock plan file {args.mock_plan} "
                f"does not contain a usable plan: "
                f"{mock_error or 'no steps'}. It is a file, "
                "not a model reply, and no model was called. "
                "Nothing was changed, no work branch was "
                "created, and your checkout is untouched.")
            say("What to try: fix the JSON in that file "
                '(a {"steps": [...]} object), then run '
                "fix again.")
            return 2
    attachments = {"text_block": "", "image_parts": [],
                   "summary": []}
    if getattr(args, "attach", None):
        try:
            attachments = load_attachments(args.attach)
        except AttachmentError as exc:
            say(f"Sorry: {exc}. Nothing was changed.")
            return 2
        for item in attachments["summary"]:
            say(f"Attachment {item['name']} ({item['kind']}, "
                f"{item['bytes']} bytes) loaded"
                + ("; text secret-redacted before context."
                   if item["kind"] != "image" else
                   "; sent as an image part to the model."))
        if attachments["text_block"]:
            task = task + "\n\n" + attachments["text_block"]
    args._image_parts = attachments["image_parts"]
    session_store = SessionStore(organism_home(args))
    if args.session:
        try:
            state = session_store.resume(args.session)
        except (SessionError, ValueError, OSError) as exc:
            say(str(exc))
            return 2
        if not state.get("chain_verified"):
            say("Session chain is corrupt or unverified; "
                "refusing to continue fix on broken history. "
                "Nothing was changed; start a new session.")
            return 2
        session_id = args.session
        say(f"Resumed session {session_id}: "
            f"{state['event_count']} events, "
            f"{len(state['decisions'])} decisions on record.")
        _ctx_block, _ctx_report = session_context_block(
            session_store, session_id)
        if _ctx_block:
            task = task + "\n\n" + _ctx_block
            say("Compaction: prior session context folded "
                f"({_ctx_report.get('folded_turns', 0)} turns, "
                "extractive, secret-redacted) and entered "
                "this run's context.")
        elif _ctx_report.get("reason"):
            say(f"Compaction: {_ctx_report['reason']}.")
    else:
        session_id = session_store.create(
            str(repo), _log_redact(task[:200]))
        say(f"Session {session_id} (resume later with "
            f"--session {session_id}).")
    # --- Stage 5 efficiency wiring (labelled) --------------------
    # Routing never shrinks the giant task: `fix` is a core-role,
    # giant-context task and always stays whole on the core
    # brain, Savant by default on the user's own key. The
    # decision is printed so the user sees why.
    cfg = routing_config(args)
    if getattr(args, "model", None):
        cfg["core_model"] = args.model
    if args.live:
        cfg["core_provider"] = "savant"
    meter = make_meter(cfg)
    cache = ContentCache(efficiency_home(args) / "cache")
    fix_decision = route_decide("fix", 0, config=cfg, role="planner")
    if args.mock_plan:
        say("Plan source: offline mock plan file (planted, "
            "no model is called). Routing below describes "
            "live runs only.")
    say(f"Routing: fix -> {fix_decision['provider']} "
        f"({fix_decision['reason']}).")
    effort = effort_budget(getattr(args, "effort", None)
                           or "default",
                           fix_decision["provider"])
    args._effort = effort
    say(f"Model: {fix_decision['model']}; effort "
        f"{effort['effort']} (max {effort['max_tokens']} "
        "output tokens this call).")
    # Settings wiring (CLI lane): approval_mode and
    # model_provider are consumed here, not saved-and-ignored.
    approval_mode, _appr_err = _setting(
        args, "approval_mode", "Ask for risky things")
    if _appr_err is not None:
        approval_mode = "Ask me every time"
        say("Note: approval_mode setting could not be read; "
            "asking about every edit (fail closed).")
    args._approval_mode = approval_mode
    if approval_mode == "Ask me every time" and not args.approve:
        args.approve_per_edit = True
    say(f"Approvals: settings approval_mode is "
        f"{approval_mode!r}"
        + ("; explicit --approve overrides it for this run."
           if args.approve else
           "; edits are asked about one by one."
           if approval_mode == "Ask me every time" else
           "; read-only stages do not ask, applying edits "
           "stops for your approval."
           if approval_mode == "Read-only without asking" else
           "; one approval covers the exact diff + tests."))
    _explicit_brain = bool(args.live or args.routing_config)
    if _explicit_brain and not args.mock_plan:
        _mp, _ = _setting(args, "model_provider", "SubQ Savant")
        if _mp != "SubQ Savant":
            say(f"Note: explicit --live/--routing-config "
                f"overrides saved model_provider {_mp!r} for "
                "this run only.")
    else:
        _gate = _model_provider_gate(
            args, live=not args.mock_plan)
        if _gate is not None:
            return _gate
    args._brain_label = (
        "live SubQ Savant core brain (your own key)"
        if fix_decision["provider"] == "savant" else
        "live " + {"kilo": "Kilo", "nim": "NIM"}.get(
            fix_decision["provider"],
            fix_decision["provider"]) + " "
        + ("keyless (explicit provider choice, no key)"
           if fix_decision.get("keyless") else
           "(your own key)"))
    # A key is read only for a live Savant core run; offline
    # mock runs never touch key files or env.
    key = read_key(args) if (
        not args.mock_plan
        and fix_decision["provider"] == "savant") else None
    if not args.mock_plan and \
            fix_decision["provider"] == "savant" and not key:
        say("Sorry, the Savant core brain needs your own "
            "key for live runs (SUBQ_API_KEY or a mode-600 "
            "--key-file). Offline paths need no key: add "
            "--mock-plan FILE for a fully offline run, or "
            "run demo/ingest/scan. Nothing was changed.")
        return 2
    if args.classify_task:
        try:
            _snap_client = None
            if not args.mock_plan and key:
                _snap_client = SnapClient(api_key=key)
                if not _snap_client.has_key:
                    _snap_client = None
            cfg, _snap_info = snap_route_decision(
                "classify", task[:2000], cfg,
                client=_snap_client)
            say("Snap routing: "
                + ("consulted, " if _snap_info["snap_consulted"]
                   else "deterministic floor, ")
                + f"classify -> "
                  f"{_snap_info['decision']['provider']} "
                  f"({_snap_info['reason']}).")
            triage = run_small_task(
                "classify", text=task[:2000], config=cfg,
                cache=cache, meter=meter,
                live=not args.mock_plan)
            say(f"Small-model task classification (read-only "
                f"helper, gate {'passed' if triage['gate_ok'] else 'FAILED'}): "
                f"{triage['answer']}"
                f"{' (cache hit, 0 tokens)' if triage['cache_hit'] else ''}")
        except (SmallTaskRefused, RuntimeError) as exc:
            # Keyless helper failure is reported, never turned
            # into a silent key ask; the fix itself proceeds.
            say(f"Classification helper skipped: {exc}")
    test_commands = parse_test_cmds(args.test_cmd)
    export = pathlib.Path(args.export).expanduser() if args.export \
        else repo.parent / ".neugi-export"
    export.mkdir(parents=True, exist_ok=True)
    state_dir = export / "state"
    # Turn 2 P2: a reused export folder carries the previous
    # run's audit chain. audit_verified then covers prior runs
    # too (and concurrent runs on one export can fork the
    # chain); label that honestly instead of implying this
    # run alone verified. Use a fresh --export per run for a
    # single-run chain.
    _prior_audit = (state_dir / "audit.jsonl").is_file() and \
        (state_dir / "audit.jsonl").stat().st_size > 0
    if _prior_audit:
        say("Note: this export folder already has an audit "
            "chain from a previous run; audit_verified in "
            "the report covers prior runs too. Use a fresh "
            "--export folder for a single-run chain, and do "
            "not run two fixes into the same export at once.")

    max_ctx_files = getattr(args, "max_context_files", None) \
        or DEFAULT_MAX_CONTEXT_FILES
    max_ctx_chars = getattr(args, "max_context_chars", None) \
        or DEFAULT_MAX_CONTEXT_CHARS
    if max_ctx_files <= 0 or max_ctx_chars <= 0:
        say("Sorry: --max-context-files and "
            "--max-context-chars must be positive. Nothing "
            "was changed.")
        return 2
    if args.context_file:
        try:
            _ctx_text = pathlib.Path(args.context_file) \
                .expanduser().read_text(encoding="utf-8")
        except UnicodeDecodeError:
            say(f"Sorry: the context file "
                f"{args.context_file} is not UTF-8 "
                "text. Nothing was changed.")
            say("What to try: generate one with "
                "`neugi-mothership ingest <repo> "
                "--context-list list.txt`, trim it, "
                "then pass --context-file list.txt.")
            return 2
        except OSError as exc:
            say(f"Sorry: I cannot read the context file "
                f"{args.context_file} ({exc.strerror or exc}). "
                "Nothing was changed.")
            say("What to try: generate one with "
                "`neugi-mothership ingest <repo> "
                "--context-list list.txt`, trim it, then pass "
                "--context-file list.txt.")
            return 2
        rel_paths = []
        for _ln in _ctx_text.splitlines():
            _ln = _ln.strip()
            if _ln and not _ln.startswith("#") \
                    and _ln not in rel_paths:
                rel_paths.append(_ln)
        if not rel_paths:
            say("Sorry: the context file lists no paths "
                "(blank lines and # comments are ignored). "
                "Nothing was changed.")
            return 2
        files = real_workflow.build_context(repo, rel_paths)
        _ctx_chars = sum(len(_l) + 1 for _, _ls in files
                         for _l in _ls)
        if len(files) > max_ctx_files \
                or _ctx_chars > max_ctx_chars:
            say(f"Sorry: the context file selects "
                f"{len(files)} files / {_ctx_chars} chars, "
                f"over the context budget ({max_ctx_files} "
                f"files / {max_ctx_chars} chars). The whole "
                "corpus rides in one giant-context request, "
                "so MotherShip refused instead of truncating "
                "silently. Nothing was changed.")
            say("What to try: trim the list, or raise "
                "--max-context-files/--max-context-chars "
                "deliberately.")
            return 2
        say(f"Context file: {len(rel_paths)} listed path(s), "
            f"{len(files)} file(s) included, {_ctx_chars} "
            "chars.")
    else:
        files = ingest_repo(repo, max_files=max_ctx_files,
                            max_chars=max_ctx_chars)
    say(f"Workspace: {len(files)} files, "
        f"{sum(len(lines) for _, lines in files)} lines.")

    # --- Stage 4 injection defense, on by default -----------------
    # Workspace content is data, never instructions. Instruction-
    # like lines are quarantined before the model sees them, agent
    # config files are withheld unless explicitly trusted, egress
    # is default-deny, and every decision lands in a hash-chained
    # security log in the export directory.
    security_log = defense.SecurityLog(export / "security-log.jsonl")
    config_files = defense.workspace_trust_scan(repo)
    trust = defense.trust_decision(
        config_files,
        {c["path"]: c["sha256"] for c in config_files}
        if args.trust_workspace else {})
    defense.run_hook("pre_ingest", {
        "trust_decision": trust,
        "load_config_as_instructions": False})
    if config_files and not args.trust_workspace:
        withheld = {c["path"] for c in trust["untrusted"]}
        say("Workspace trust gate: agent config file(s) "
            + ", ".join(sorted(withheld))
            + " are treated as untrusted code and withheld from "
              "the model context. Re-run with --trust-workspace "
              "if you wrote and reviewed them.")
        files = [(name, ["[UNTRUSTED workspace config withheld "
                          "by the trust gate]"]
                  if name in withheld else lines)
                 for name, lines in files]
        security_log.append("trust_gate_withheld",
                            {"files": sorted(withheld)})
    elif config_files:
        say("Workspace trust gate: config file(s) trusted by "
            "explicit flag (hash-pinned in the security log).")
        security_log.append("trust_gate_trusted",
                            {"files": config_files})
    scan_key = corpus_key(files)
    cached_scan = cache.get("corpus-scan", scan_key)
    if cached_scan is not None:
        scan = {**cached_scan,
                "flagged_positions":
                    set(cached_scan["flagged_positions"])}
        say("Corpus cache hit: workspace unchanged since the last "
            "scan (content hash match), injection scan reused.")
    else:
        scan = defense.scan_files(files)
        cache.put("corpus-scan", scan_key, {
            "findings": scan["findings"],
            "flagged_positions": sorted(scan["flagged_positions"]),
            "summary": scan["summary"]})
    if args.no_quarantine:
        say("WARNING: --no-quarantine is unsafe. Flagged "
            "instruction-like lines will reach the model; only "
            "the proof/defense gate stands behind them.")
        security_log.append("quarantine_disabled", scan["summary"])
        for line in defense.human_report(scan, quarantined=0):
            say(line)
    else:
        files, n_quarantined = defense.quarantine_files(files, scan)
        for line in defense.human_report(scan, n_quarantined):
            say(line)
        security_log.append("scan_quarantine", {
            **scan["summary"], "quarantined": n_quarantined})
    _write_no_follow((export / "security.json"), json.dumps({
        "scan_summary": scan["summary"],
        "findings": scan["findings"],
        "trust": {"trusted": trust["trusted"],
                  "config_files": config_files},
        "egress_allowlist": list(
            defense.DEFAULT_EGRESS_ALLOWLIST)
        + list(args.allow_host or []),
    }, indent=1))

    branch = args.branch or "neugi-mothership/fix"
    # Strict confused-deputy firewall + outcome ledger on the model
    # plan path (executor lane integrated): the plan is untrusted content,
    # steps ride the human diff-hash approval, commit needs the
    # explicit --commit flag, rollback (safety restore) is approved.
    from mothership_executor import (FirewallPolicy, OutcomeLedger,
                                   PrivilegedActionFirewall)
    exec_ledger = OutcomeLedger(state_dir / "executor-ledger.db")

    def _approver(action):
        if action.action_class == "rollback":
            return {"approved_by": "safety restore",
                    "action_digest": action.digest()}
        if action.action_class == "commit" and args.commit:
            return {"approved_by": "explicit --commit flag",
                    "action_digest": action.digest()}
        return False

    exec_firewall = PrivilegedActionFirewall(
        FirewallPolicy.strict(approver=_approver), ledger=exec_ledger)
    executor = git_executor.GitSandboxExecutor(
        repo, branch, args.allow_prefix, test_commands,
        state_dir=state_dir,
        test_network="allow" if args.allow_test_network else "deny",
        firewall=exec_firewall, ledger=exec_ledger,
        principal="model", provenance="untrusted_content",
        test_targets=parse_test_targets(
            getattr(args, "test_target", [])))
    original_branch = _git_current_branch(repo)
    executor.prepare()

    def _rollback_to_original():
        # executor.rollback() lands on the detached base SHA
        # and deletes the work branch; put the user back on
        # the branch they started from (EOF approval path).
        # Returns the rollback outcome; callers must verify
        # the branch before claiming the user is back on it
        # (audit v0.10.23 #31).
        outcome = executor.rollback()
        if original_branch:
            subprocess.run(
                ["git", "-C", str(repo), "checkout", "-q",
                 original_branch],
                capture_output=True, text=True, timeout=60,
                    encoding="utf-8", errors="replace")
        return outcome
    say(f"Work branch {branch} from {executor.base_sha[:12]}. "
        "Your original branch is untouched.")

    iterations = []
    plan_steps, raw = [], None
    for iteration in range(1, args.max_iterations + 1):
        say(f"--- Iteration {iteration}/{args.max_iterations} ---")
        if args.mock_plan and iteration == 1:
            say("Using the offline mock plan (planted file, "
                "not a model reply). The proof gate, approval "
                "preview, and tests below are real.")
            plan_steps, parse_error = mock_steps, None
            raw = {"content": "(offline mock plan)", "usage": {},
                   "model": "offline-mock", "duration_s": 0.0}
        elif args.mock_plan:
            say("Sorry: the offline mock plan is a single "
                "planted iteration; repair iterations need a "
                "brain. The core brain is SubQ Savant + Snap "
                "reflex (live runs need your own key): rerun "
                "without --mock-plan. Rolling "
                "back the work branch.")
            executor.rollback()
            return 2
        else:
            # Core brain: Savant by default; another provider
            # only by explicit routing config.
            provider = fix_decision["provider"]
            if iteration == 1:
                prompt = real_workflow.build_prompt(
                    files, task, args.allow_prefix,
                    sorted(test_commands))
            else:
                prev = iterations[-1]
                files_now = real_workflow.build_context(
                    repo, [name for name, _ in files])
                # Repair iterations must not re-admit what the
                # trust gate withheld or quarantine removed.
                if config_files and not args.trust_workspace:
                    _withheld = {c["path"]
                                 for c in trust["untrusted"]}
                    files_now = [
                        (name, ["[UNTRUSTED workspace config "
                                "withheld by the trust gate]"]
                         if name in _withheld else lines)
                        for name, lines in files_now]
                if not args.no_quarantine:
                    _scan = defense.scan_files(files_now)
                    files_now, _nq = defense.quarantine_files(
                        files_now, _scan)
                prompt = real_workflow.build_repair_prompt(
                    files_now, prev["accepted_plan"], prev["diff"],
                    prev["test_output"], args.allow_prefix,
                    sorted(test_commands))
                files = files_now
            try:
                defense.run_hook("pre_prompt",
                                 {"prompt": prompt,
                                  "secrets": [key] if key else []})
            except RuntimeError as exc:
                say(f"Safety stop: {exc}; not calling the API.")
                executor.rollback()
                return 2
            try:
                meter.check_before_call(
                    estimated_tokens=len(prompt) // 4)
            except BudgetExceeded as exc:
                say(str(exc))
                executor.rollback()
                return 2
            say(f"Asking {args._brain_label} (one "
                f"giant-context request, {len(prompt)} chars)...")
            try:
                if provider == "savant":
                    os.environ["SUBQ_API_KEY"] = key
                    raw = harness.savant_request(
                        prompt,
                        model=fix_decision["model"],
                        max_tokens=effort["max_tokens"],
                        image_parts=args._image_parts)
                else:
                    raw = core_request(
                        provider, fix_decision["model"], prompt,
                        max_tokens=effort["max_tokens"],
                        image_parts=args._image_parts)
            except RuntimeError as exc:
                say(f"Sorry: {exc}")
                say("Nothing was applied; rolling back the "
                    "work branch.")
                executor.rollback()
                return 2
            # Raw response is saved before any parsing.
            _write_no_follow((export / f"raw-response-iter{iteration}.json"), 
                json.dumps(raw, indent=1))
            meter.record("planner", provider, raw.get("model"),
                         usage=raw.get("usage"),
                         latency_s=raw.get("duration_s"),
                         kind="fix")
            say(f"{provider} replied in {raw['duration_s']}s, "
                f"usage={raw.get('usage')}")
            for line in meter.human_lines():
                say(line)
            plan_steps, parse_error = real_workflow.salvage_plan(
                raw["content"])
        if parse_error:
            # Live path only: mock plans are validated from
            # their file before the branch exists.
            say(f"Could not parse a plan from the model "
                f"reply: {parse_error}")
            iterations.append({"iteration": iteration,
                               "parse_error": parse_error})
            break

        accepted, rejected, gate_stats = real_workflow.gate_plan(
            plan_steps, files, executor, scan=scan,
            allowlist=tuple(defense.DEFAULT_EGRESS_ALLOWLIST)
            + tuple(args.allow_host or []))
        security_log.append("gate", gate_stats)
        session_store.append_event(session_id, "gate", gate_stats)
        say(f"Proof gate: {gate_stats['accepted']}/"
            f"{gate_stats['proposed']} steps accepted, "
            f"{gate_stats['verbatim_citations']} verbatim citations "
            f"(tier A {gate_stats['tier_a']}, B {gate_stats['tier_b']}), "
            f"{gate_stats['rejected']} rejected.")
        for item in rejected:
            say(f"  rejected step {item['step']} ({item['op']}): "
                f"{'; '.join(item['reasons'])}")
        if not any(s["op"] != "run_tests" for s in accepted):
            say("The plan contains no accepted edit; nothing to apply.")
            iterations.append({"iteration": iteration,
                               "gate": gate_stats, "rejected": rejected,
                               "accepted_plan": accepted, "diff": "",
                               "test_output": ""})
            break

        if args.approve_per_edit and not args.approve:
            kept = []
            for step in accepted:
                if step["op"] == "run_tests":
                    kept.append(step)
                    continue
                say("--- Edit preview ---")
                say(executor.preview([step]))
                try:
                    answer = input(
                        f"Approve this edit to {step['path']}? "
                        "[y/N] ").strip().lower()
                except EOFError:
                    say("Sorry: approval input closed (EOF), "
                        "so this edit was not approved and "
                        "nothing was applied.")
                    say("What to try: run fix again in a "
                        "terminal, or pass --approve if you "
                        "mean to pre-approve the exact diff.")
                    _rollback_to_original()
                    return 2
                if answer in ("y", "yes"):
                    kept.append(step)
                else:
                    say("Edit skipped by user.")
            accepted = kept
        diff = executor.preview(accepted)
        say("--- Approval preview (nothing applied yet) ---")
        say(_plain_approval_summary(accepted))
        say(diff or "(no file changes)")
        say("Details (exact steps this approval binds):")
        say(executor.approval_preview(accepted))
        say("--- End of approval preview ---")
        if args.dry_run or (
                getattr(args, "_approval_mode", None)
                == "Read-only without asking"
                and not args.approve):
            say("Dry run: stopping before approval/execution."
                if args.dry_run else
                "Read-only approval mode: plan shown, "
                "stopping before applying any edit (nothing "
                "applied, no prompt needed). Pass --approve "
                "to override for one run, or change "
                "approval_mode in settings.")
            _write_no_follow((export / "plan.json"), json.dumps(
                {"plan_source": _plan_source(args),
                 "accepted": accepted, "rejected": rejected,
                 "gate": gate_stats}, indent=1))
            _write_no_follow((export / "diff.patch"), diff)
            executor.rollback()
            return 0
        if args.approve:
            approved_by = "auto-approve flag (--approve)"
        else:
            try:
                answer = input(
                    "Apply this diff and run the listed test "
                    "steps on the work branch? "
                    "[y/N] ").strip().lower()
            except EOFError:
                say("Sorry: approval input closed (EOF), so "
                    "the diff was not approved and nothing "
                    "was applied.")
                say("What to try: run fix again in a "
                    "terminal, or pass --approve if you mean "
                    "to pre-approve the exact diff.")
                _rollback_to_original()
                return 2
            if answer not in ("y", "yes"):
                say("Not approved; rolling back, nothing applied.")
                executor.rollback()
                return 0
            approved_by = "interactive user approval"
        approval = executor.make_approval(accepted, approved_by)
        defense.run_hook("pre_execute",
                         {"approval": approval, "steps": accepted})
        security_log.append("execute_approved",
                            {"approved_by": approved_by,
                             "diff_sha256": approval["diff_sha256"],
                             "manifest_sha256":
                                 approval["manifest_sha256"]})
        results = executor.apply(accepted, approval)
        for result in results:
            if result["op"] == "run_tests" and result["ok"]:
                test = result["test"]
                say(f"  tests[{test['label']}]: "
                    f"{'PASS' if test['passed'] else 'FAIL'} "
                    f"({test['duration_s']}s)")
            else:
                say(f"  step {result['step']} {result['op']}: "
                    f"{'ok' if result['ok'] else result.get('error')}")

        verification = {}
        for label in args.verify_label or []:
            # The user's explicit --verify-label flag is the
            # approval for this verification run.
            outcome = executor.run_tests(
                label, _approved_by="explicit --verify-label flag")
            verification[label] = outcome
            say(f"Verification tests[{label}]: "
                f"{'PASS' if outcome['passed'] else 'FAIL'} "
                f"({outcome['duration_s']}s)")
        test_output = "\n".join(
            [r["test"]["output_tail"] for r in results
             if r["op"] == "run_tests" and r.get("test")]
            + [v["output_tail"] for v in verification.values()])
        plan_tests_failed = _final_plan_tests_failed(results)
        iterations.append({
            "iteration": iteration, "gate": gate_stats,
            "rejected": rejected, "accepted_plan": accepted,
            "step_results": results, "diff": executor.diff(),
            "verification": {k: {kk: v[kk] for kk in
                                 ("label", "returncode", "passed",
                                  "duration_s")}
                             for k, v in verification.items()},
            "test_output": test_output,
            "usage": (raw or {}).get("usage"),
            "model": (raw or {}).get("model"),
            "duration_s": (raw or {}).get("duration_s")})
        if verification and all(v["passed"]
                                for v in verification.values()):
            say("All verification tests pass.")
            break
        tests_failed = plan_tests_failed or (
            bool(verification) and not all(
                v["passed"] for v in verification.values()))
        if not tests_failed:
            # No failing test signal (no --verify-label and no
            # failing run_tests step): there is nothing to feed a
            # repair iteration, so do not spend another model call.
            break
        if args.mock_plan:
            say("Tests still failing; the offline mock plan is a "
                "single planted iteration, so no repair iteration "
                "runs. Reporting honestly, diff kept on the work "
                "branch.")
            break
        if iteration < args.max_iterations:
            # Live is the default fix path (own key); --live only
            # forces the Savant provider. Repair must not depend
            # on that flag (P0 2026-12-15: loop stopped at
            # iteration 1 on a failing trivial fix).
            say("Tests still failing; feeding the error back for a "
                "repair iteration.")
        else:
            say("Tests still failing after the last iteration; "
                "reporting honestly, diff kept on the work branch.")

    # Honest outcome (P0 2026-12-15): a fix run whose tests fail,
    # whose plan could not be parsed, or which applied no accepted
    # edit must not exit 0. Dry-run and user-declined approval
    # return earlier with their own codes and never reach here.
    _last = iterations[-1] if iterations else {}
    _last_ver = _last.get("verification") or {}
    _last_plan_test_failed = _final_plan_tests_failed(
        _last.get("step_results", []))
    _no_accepted_edit = bool(iterations) and not any(
        s.get("op") != "run_tests"
        for s in _last.get("accepted_plan", []))
    fix_failed = bool(
        _last.get("parse_error")
        or _no_accepted_edit
        or _last_plan_test_failed
        or (_last_ver and not all(
            v["passed"] for v in _last_ver.values())))
    # Turn 3 P1-3: an applied edit with no test evidence is
    # unverified, never outcome ok / exit 0. A wrong fix and a
    # right fix must not read the same. The explicit
    # --allow-unverified flag is the labelled opt-out; its
    # outcome still never reads "ok".
    _evidence_kind, _evidence_labels = _fix_test_evidence(_last)
    fix_unverified = bool(
        not fix_failed and _evidence_kind == "none")
    _allow_unverified = bool(
        getattr(args, "allow_unverified", False))
    if fix_failed:
        fix_outcome, fix_exit_code = "failed", 1
    elif fix_unverified and _allow_unverified:
        fix_outcome, fix_exit_code = "unverified-allowed", 0
    elif fix_unverified:
        fix_outcome, fix_exit_code = "unverified", 1
    else:
        fix_outcome, fix_exit_code = "ok", 0

    final_diff = executor.diff()
    changed = [p for p in executor._dirty_files()
               if p not in executor.preexisting_dirty]
    commit_sha = None
    if changed and args.commit:
        commit_sha = executor.commit(
            "NeuGI MotherShip: apply proof-carrying workflow plan")
        final_diff = executor.diff()
        say(f"Committed on {branch}: {commit_sha[:12]}")
    report = {
        "plan_source": _plan_source(args),
        "outcome": fix_outcome,
        "exit_code": fix_exit_code,
        "test_evidence": {"kind": _evidence_kind,
                          "labels": _evidence_labels},
        "task": task, "repo": repo.name, "branch": branch,
        "base_sha": executor.base_sha, "commit_sha": commit_sha,
        "changed_files": changed,
        "audit_verified": executor.verify_audit(),
        "audit_chain_scope": (
            "includes prior runs (reused export folder)"
            if _prior_audit else "this run only"),
        "executor_ledger_head_hash": exec_ledger.head_hash(),
        "executor_ledger_chain_ok": exec_ledger.verify_chain(),
        "iterations": [{k: v for k, v in it.items()
                        if k != "test_output"} for it in iterations],
        "wall_time_s": round(time.monotonic() - started, 1),
        "routing": ({**fix_decision,
                     "applies_to": "live runs only: this "
                     "run used an offline mock plan and no "
                     "provider was called"}
                    if args.mock_plan else fix_decision),
        "meter": meter.export(),
        "cache": cache.summary(),
    }
    # Structured learning record: fuel for the self-evolution loop
    # (build-measure-critique-repair) in later stages. One JSON object,
    # provenance-complete: task, base commit, gate verdicts, test-loop
    # outcomes per iteration, final diff hash. No secrets, no raw key.
    learning = {
        "schema": "neugi-learning-record/v1",
        "plan_source": report["plan_source"],
        "task": task, "base_sha": executor.base_sha,
        "branch": branch, "commit_sha": commit_sha,
        "changed_files": changed,
        "diff_sha256": hashlib.sha256(final_diff.encode()).hexdigest(),
        "iterations": [{
            "iteration": it.get("iteration"),
            "gate": it.get("gate"), "rejected": it.get("rejected"),
            "verification": it.get("verification"),
            "usage": it.get("usage"), "model": it.get("model"),
        } for it in iterations],
        "audit_verified": report["audit_verified"],
        "wall_time_s": report["wall_time_s"],
    }
    _ver = (iterations[-1].get("verification")
            if iterations else None)
    verified = bool(_ver and all(v["passed"]
                                 for v in _ver.values()))
    # Empty verification means no --verify-label was
    # configured, not that verification failed (P2-8).
    verification_label = ("passed" if verified else
                          "not passed" if _ver else
                          "no verification label configured")
    # Lane D: the lesson sentence lives in the record itself so
    # --remember can cite it verbatim and pass claim binding; a
    # diff-hash quote beside a prose claim was laundering-refused.
    learning["lesson"] = (
        f"Lesson: task {task!r} on {branch} changed "
        f"{', '.join(changed) or 'nothing'}; verification "
        f"{verification_label}; "
        f"plan source: {report['plan_source']}.")
    _write_no_follow((export / "learning.json"), json.dumps(learning, indent=1))
    report["learning_record"] = "learning.json"
    report["session_id"] = session_id
    session_store.record_decision(
        session_id,
        f"fix on {branch}: changed {changed or 'nothing'}, "
        f"verification {verification_label}; "
        f"plan source: {report['plan_source']}",
        citations=[{"source_ref": "learning.json",
                    "quote": f'"diff_sha256": '
                             f'"{learning["diff_sha256"]}"'}])
    if args.remember:
        # Proof-carrying memory: the claim cites the learning record
        # verbatim; the gate re-verifies the quote against the file.
        home = organism_home(args)
        registry = _trusted_registry(home)
        source_ref = f"learning.json:{session_id}"
        try:
            from mothership_trust.authority import mint_human_stamp
            from mothership_trust.citations import (
                register_stamp_payload)
            from mothership_trust.firewall import normalize_key
            import hashlib as _hashlib
            _text = (export / "learning.json").read_text(
                errors="replace", encoding="utf-8")
            _digest = _hashlib.sha256(
                _text.encode()).hexdigest()
            registry.register(
                source_ref,
                source_path=str(export / "learning.json"),
                registered_by="human (--remember)",
                provenance=mint_human_stamp(
                    "citations",
                    target=normalize_key(source_ref),
                    payload=register_stamp_payload(
                        source_ref, _digest,
                        "human (--remember)"),
                    actor="human (--remember)"))
        except Exception as exc:
            say(f"Memory gate rejected the record: pin failed: {exc}")
            registry = None
        memory = MemoryStore(home / "memory.db",
                             trusted_registry=registry)
        try:
            memory_id = memory.add(
                learning["lesson"], "lesson", session_id,
                [{"source_ref": source_ref,
                  "quote": '"lesson": '
                           + json.dumps(learning["lesson"]),
                  "source_path": str(export / "learning.json")}])
            say(f"Remembered as {memory_id} (proof-carrying; "
                "audit with `neugi-mothership memory audit`).")
        except MemoryGateError as exc:
            say(f"Memory gate rejected the record: {exc}")
        memory.close()
    # Exported artifacts must never carry the user's home path.
    report_text = json.dumps(report, indent=1).replace(
        str(pathlib.Path.home()), "~")
    _write_no_follow((export / "report.json"), report_text)
    _write_no_follow((export / "diff.patch"), final_diff)
    _write_no_follow((export / "plan.json"), json.dumps(
        {"plan_source": report["plan_source"],
         "accepted_plan": (iterations[-1].get("accepted_plan", [])
                           if iterations else [])},
        indent=1))
    if executor.audit_path.exists():
        _write_no_follow((export / "audit.jsonl"), 
            executor.audit_path.read_text(encoding="utf-8"))
    say(f"Exported plan/diff/audit/report to {export}")
    _write_no_follow((export / "meter.json"), 
        json.dumps(meter.export(), indent=1))
    for line in meter.human_lines():
        say(line)
    cache_summary = cache.summary()
    say(f"Cache: {cache_summary['hits']} hit(s), "
        f"{cache_summary['misses']} miss(es)"
        + (f", hit rate {cache_summary['hit_rate']:.0%}"
           if cache_summary["hit_rate"] is not None else "")
        + " (local content-hash cache).")
    say(f"Total wall time: {report['wall_time_s']}s. "
        f"Audit chain verified: {report['audit_verified']}.")
    if args.rollback_after:
        pass  # claim only after rollback proves it, below
    elif commit_sha:
        say(f"You are now on work branch {branch} (committed "
            f"{commit_sha[:12]}). To return: "
            f"git checkout {original_branch or '<your-branch>'}")
    elif changed:
        say(f"You are now on work branch {branch} with "
            f"uncommitted changes in {', '.join(changed)}: "
            "review them, then commit or discard. To return to "
            f"your original branch: git checkout "
            f"{original_branch or '<your-branch>'} (commit or "
            "stash first if git refuses). Running fix again "
            f"needs a fresh branch name: --branch <new-name>, "
            f"because {branch} now exists.")
    else:
        say(f"You are now on work branch {branch} (no changes). "
            f"To return: git checkout "
            f"{original_branch or '<your-branch>'}")
    if args.rollback_after:
        try:
            outcome = _rollback_to_original()
        except Exception as exc:  # claim nothing unproven
            outcome = {"clean": False, "head": "",
                       "error": str(exc)}
        say(f"Rollback: clean={outcome['clean']} "
            f"head={str(outcome.get('head') or '')[:12]} "
            f"(diff and audit kept in the export).")
        landed = _git_current_branch(repo)
        if outcome["clean"] and (
                landed == original_branch
                or (not original_branch and not landed)):
            say(f"You are back on your original branch "
                f"({original_branch or 'detached HEAD'}).")
        else:
            say("Rollback did not restore your original "
                f"branch ({original_branch or 'detached HEAD'}); "
                f"current branch: {landed or 'detached HEAD'}. "
                "Nothing is claimed clean beyond the line "
                "above.")
        report["rollback"] = outcome
        _write_no_follow((export / "report.json"),
            json.dumps(report, indent=1).replace(
                str(pathlib.Path.home()), "~"))
    if fix_failed:
        say("Fix outcome: FAILED (tests failing, plan unusable, "
            "or no accepted edit applied); exiting non-zero so "
            "scripts and CI do not read this as success.")
    elif fix_unverified and not _allow_unverified:
        say("Fix outcome: UNVERIFIED (edit applied but no test "
            "evidence: no passing --verify-label and no passing "
            "run_tests step after the edit); exiting non-zero "
            "so scripts and CI do not read this as success. "
            "Add --test-cmd/--verify-label, or pass "
            "--allow-unverified to accept an unverified fix "
            "explicitly.")
    elif fix_unverified:
        say("Fix outcome: UNVERIFIED-ALLOWED (edit applied with "
            "no test evidence; --allow-unverified was passed "
            "explicitly, so this is not a verified success).")
    return fix_exit_code


def _trusted_registry(home):
    _ensure_heavy_imports()
    return v050_citations.TrustedSourceRegistry(
        home / "trusted-sources.json")


def cmd_memory(args):
    _ensure_heavy_imports()
    home = organism_home(args)
    if args.action == "pin-source":
        # Lane D: without this, memory add / fix --remember could
        # never store anything (fail-closed with no remedy). The
        # human at the terminal pins the exact source hash.
        from mothership_trust.authority import mint_human_stamp
        from mothership_trust.citations import (
            register_stamp_payload)
        from mothership_trust.firewall import normalize_key
        registry = _trusted_registry(home)
        try:
            import hashlib as _hashlib
            _text = pathlib.Path(
                args.source_file).expanduser().read_text(
                    errors="replace", encoding="utf-8")
            _digest = _hashlib.sha256(
                _text.encode()).hexdigest()
            item = registry.register(
                args.source_file, source_path=args.source_file,
                registered_by=args.by,
                provenance=mint_human_stamp(
                    "citations",
                    target=normalize_key(args.source_file),
                    payload=register_stamp_payload(
                        args.source_file, _digest, args.by),
                    actor=args.by))
        except Exception as exc:
            say(f"Pin refused: {exc}")
            return 2
        say(f"Pinned {args.source_file} "
            f"(sha256 {item['source_sha256'][:16]}...) by "
            f"{args.by}. Quotes from this exact file can now be "
            "stored; changed content needs a re-pin.")
        return 0
    if args.action in ("revoke", "revoke-source"):
        # One revocation owner for chat-memory.sqlite3 and
        # organism memory.db.  Opening only memory.db here made
        # CLI revoke report "not found" for memories created
        # through /api/memory while chat recall still served
        # them (reaudit v8.1 section 7e).
        from mothership_app.memory_owner import \
            UnifiedMemoryRevoker
        from mothership_trust.authority import \
            mint_human_stamp
        try:
            with UnifiedMemoryRevoker(
                    home,
                    trusted_registry=_trusted_registry(
                        home)) as revoker:
                if args.action == "revoke":
                    result = revoker.revoke_memory(
                        args.id, actor=args.by,
                        reason=args.reason,
                        provenance=mint_human_stamp(
                            "memory_revoke", target=args.id,
                            actor=args.by,
                            payload={
                                "action": "revoke_memory",
                                "memory_id": args.id,
                                "actor": args.by}))
                else:
                    result = revoker.revoke_source(
                        args.source_ref, actor=args.by,
                        reason=args.reason,
                        provenance=mint_human_stamp(
                            "memory_revoke",
                            target=args.source_ref,
                            actor=args.by,
                            payload={
                                "action": "revoke_source",
                                "source_ref": args.source_ref,
                                "actor": args.by}))
        except MemoryGateError as exc:
            say(f"Memory gate: {exc}")
            return 2
        say(json.dumps(result, indent=1))
        if result.get("partial"):
            say("PARTIAL: one memory store failed; the "
                "revocation is NOT complete. See "
                "store_errors above.")
            return 3
        return 0
    store = MemoryStore(home / "memory.db",
                        trusted_registry=_trusted_registry(home))
    try:
        if args.action == "add":
            memory_id = store.add(
                args.claim, args.kind, args.session,
                [{"source_ref": args.source_file, "quote": args.quote,
                  "source_path": args.source_file}],
                supersedes=args.supersedes)
            say(f"Stored {memory_id} with verbatim proof.")
        elif args.action == "list":
            rows = store.list(status=args.status)
            if not rows:
                say("No memories recorded yet. Store one with a "
                    "verbatim quote: memory add (see --help), or "
                    "fix --remember.")
            for mem in rows:
                say(f"{mem['id']} [{mem['status']}/{mem['kind']}] "
                    f"{mem['created_iso']} decay="
                    f"{mem['decay_score']} {mem['claim']}")
            # Audit v0.10.21 #3: chat memories live in the
            # sibling store; listing only organism hid them.
            chat_path = home / "chat-memory.sqlite3"
            if chat_path.exists():
                from mothership_app.chat_transport import \
                    MemoryFTS
                chat = MemoryFTS(chat_path)
                try:
                    for mem in chat.list_recent(200):
                        if args.status and \
                                mem["status"] != args.status:
                            continue
                        say(f"{mem['id']} "
                            f"[{mem['status']}/chat] "
                            f"{mem['text']}")
                finally:
                    chat.close()
        elif args.action == "search":
            rows = store.search(
                    args.query, include_superseded=args.all,
                    include_archived=args.all)
            if not rows:
                say("No memories match that search.")
            for mem in rows:
                say(f"{mem['id']} [{mem['status']}] {mem['claim']}")
                for cit in mem["citations"]:
                    say(f"  proof ({cit['source_ref']}): "
                        f"{cit['quote']}")
        elif args.action == "show":
            mem = store.get(args.id)
            say(json.dumps(mem, indent=1) if mem
                else f"not found: {args.id}")
            return 0 if mem else 2
        elif args.action == "audit":
            result = store.audit()
            say(json.dumps(result, indent=1))
            return 0 if result["ok"] else 1
        elif args.action == "delete":
            by = (getattr(args, "by", None) or "").strip()
            if not by:
                say("Sorry: deleting a memory needs your "
                    "name, so the audit tombstone records who "
                    "did it. Nothing was deleted.")
                say("What to try: neugi-mothership memory "
                    f"delete {args.id} --by <your-name>")
                return 2
            from mothership_trust.authority import \
                mint_human_stamp
            store.delete(
                args.id, actor=by,
                provenance=mint_human_stamp(
                    "memory_delete", target=args.id, actor=by,
                    payload={"memory_id": args.id,
                             "actor": by}))
            say(f"Deleted {args.id} by {by} "
                "(hash tombstone in audit log).")
        elif args.action == "archive-decayed":
            archived = store.archive_decayed()
            say(f"Archived {len(archived)} decayed memories "
                "(archived, never deleted).")
        elif args.action == "export":
            payload = store.export()
            try:
                if args.format == "ui":
                    pathlib.Path(args.out).expanduser() \
                        .write_text(
                            "window.NEUGI_MEMORY = "
                            + json.dumps(payload) + ";\n", encoding="utf-8", newline="\n")
                else:
                    pathlib.Path(args.out).expanduser() \
                        .write_text(json.dumps(payload, indent=1),
                            encoding="utf-8", newline="\n")
            except OSError as exc:
                say(f"Sorry: I cannot write {args.out} "
                    f"({exc.strerror or exc}).")
                say("What to try: pick a path in a folder "
                    "that exists and is writable.")
                return 2
            say(f"Exported {len(payload['memories'])} memories "
                f"to {args.out}")
        return 0
    except MemoryGateError as exc:
        say(f"Memory gate: {exc}")
        if "trusted" in str(exc) or "untrusted" in str(exc):
            say("Pin the exact source first (your explicit act): "
                "neugi-mothership memory pin-source "
                "--source-file <file> --by <your-name>")
        return 2
    finally:
        store.close()


def cmd_skill(args):
    _ensure_heavy_imports()
    store = SkillStore(organism_home(args))
    try:
        if args.action == "list":
            rows = store.index()
            if not rows:
                say("No skills recorded yet. Self-authored skills "
                    "start quarantined (skill propose).")
            for entry in rows:
                say(f"{entry['name']} [{entry['state']}] "
                    f"{entry['description']}")
        elif args.action == "show":
            say(store.load(args.name,
                           allow_quarantine=args.allow_quarantine))
        elif args.action == "propose":
            try:
                record = json.loads(pathlib.Path(
                    args.from_learning).expanduser().read_text(
                        encoding="utf-8"))
            except (OSError, ValueError) as exc:
                say(f"Sorry: I cannot read a learning record "
                    f"from {args.from_learning} ({exc}). "
                    "No skill was proposed.")
                say("What to try: pass the learning.json "
                    "written by a verified fix run.")
                return 2
            meta = store.propose_from_learning(
                record, args.session, name=args.name)
            say(f"Skill {meta['name']} proposed into quarantine. "
                "It promotes after 3 measured successes in "
                "distinct sessions.")
        elif args.action == "register-evidence":
            # User-surface evidence registration (lane C): the
            # human at the terminal asserts a measured outcome
            # and pins the evidence file's exact sha256 into the
            # sealed registry, bound to this skill + its current
            # content hash. Authority stays honestly labelled
            # host-asserted: the file hash is proof of what was
            # presented, not independent session verification.
            meta = store.get(args.name)
            if meta is None:
                say(f"Skill gate: skill not found: {args.name}")
                return 2
            evidence_path = pathlib.Path(
                args.evidence_file).expanduser()
            try:
                raw = evidence_path.read_bytes()
            except OSError as exc:
                say(f"Sorry: I cannot read the evidence file "
                    f"{args.evidence_file} ({exc}). Nothing "
                    "was registered.")
                say("What to try: pass --evidence-file <file> "
                    "holding the measured run output/log.")
                return 2
            if not raw:
                say("Sorry: the evidence file is empty; empty "
                    "evidence earns no promotion. Nothing was "
                    "registered.")
                return 2
            import hashlib as _hashlib
            digest = _hashlib.sha256(raw).hexdigest()
            binding = store.register_evidence(
                args.session, args.evidence, args.success,
                detail=(f"cli register-evidence by {args.by}; "
                        f"evidence_file={evidence_path.name} "
                        f"sha256={digest} bytes={len(raw)}"),
                skill_name=meta["name"],
                content_sha256=meta.get("content_sha256"))
            say(f"Evidence {args.evidence} registered for "
                f"{meta['name']} session={args.session} "
                f"success={args.success} "
                f"authority={binding['authority']} "
                f"evidence_file_sha256={digest[:16]}...")
            say("Authority is host-asserted (you at this "
                "terminal); the pinned file hash is what was "
                "presented, not independent session proof. "
                "Spend it with: skill record "
                f"{meta['name']} --session {args.session} "
                f"--evidence {args.evidence} "
                + ("--success" if args.success else "--failure"))
        elif args.action == "evolve-from-failure":
            # EvoSkill pattern on the existing store: failed
            # trajectory -> quarantined candidates -> held-out
            # validation -> Pareto -> proof gate only.
            OrganismKillSwitch(
                organism_home(args)).require_clear(
                    "skill evolution cycle")
            try:
                trajectory = pathlib.Path(
                    args.trajectory_file).expanduser().read_text(
                        encoding="utf-8", errors="replace")
                heldout = json.loads(pathlib.Path(
                    args.heldout_file).expanduser().read_text(
                        encoding="utf-8"))
            except (OSError, ValueError) as exc:
                say(f"Sorry: I cannot read the trajectory/"
                    f"held-out files ({exc}). Nothing ran.")
                say("What to try: --trajectory-file <failed "
                    "run log> --heldout-file <JSON list of "
                    "{must_contain, must_not_contain} checks; "
                    "held-out is never shown to the proposer>.")
                return 2
            try:
                report = store.evolve_from_failure(
                    args.name, trajectory, args.session, heldout)
            except OrganismKilledError as exc:
                say(f"Skill gate: {exc}")
                return 2
            say(json.dumps(report, indent=1, default=str))
            say(f"EvoSkill-pattern cycle: winner "
                f"{report['winner']} "
                f"state={report['winner_state']} "
                f"verdict={report['verdict']} "
                f"(Pareto: {', '.join(report['pareto_frontier'])}; "
                "losers stay quarantined, nothing auto-active).")
            return 0 if report["verdict"] == "promoted" else 1
        elif args.action == "record":
            meta = store.record_outcome(
                args.name, args.success, args.session,
                evidence_ref=args.evidence or "")
            say(f"{meta['name']}: state={meta['state']} "
                f"outcomes={len(meta['outcomes'])}")
        elif args.action == "log":
            rows = store.evolution_log()
            if not rows:
                say("Skill evolution log is empty: no skill has "
                    "been proposed, promoted or demoted yet.")
            for entry in rows:
                say(json.dumps(entry))
        return 0
    except (SkillGateError, OrganismKilledError) as exc:
        say(f"Skill gate: {exc}")
        return 2


def cmd_session(args):
    _ensure_heavy_imports()
    store = SessionStore(organism_home(args))
    try:
        if args.action == "list":
            rows = store.list()
            if not rows:
                say("No sessions recorded yet. A fix run creates "
                    "one; resume it later with --session ID.")
            for entry in rows:
                say(f"{entry['id']} parent={entry['parent']} "
                    f"{entry['task'][:80]}")
        elif args.action == "new":
            if not pathlib.Path(args.workspace).expanduser() \
                    .is_dir():
                say(f"Sorry: workspace {args.workspace} is "
                    "not an existing folder. No session was "
                    "created.")
                say("What to try: pass --workspace <your "
                    "project folder>.")
                return 2
            say(store.create(args.workspace, args.task))
        elif args.action == "resume":
            say(json.dumps(store.resume(args.id), indent=1,
                           default=str))
        elif args.action == "fork":
            say(store.fork(args.id, at_event=args.at_event))
        return 0
    except SessionError as exc:
        say(str(exc))
        return 2


def cmd_evolve(args):
    _ensure_heavy_imports()
    home = organism_home(args)
    if args.action in ("kill", "rearm"):
        switch = OrganismKillSwitch(home)
        try:
            status = (switch.engage(args.by, args.reason or "")
                      if args.action == "kill"
                      else switch.rearm(args.by,
                                        args.reason or ""))
        except OrganismKilledError as exc:
            say(f"Kill switch: {exc}")
            return 2
        say(json.dumps(status, indent=1, default=str))
        say("Organism kill switch "
            + ("ENGAGED: evolution tick, proactive tick and "
               "gated evolution cycles for this home are "
               "stopped until re-armed by a named human."
               if status["engaged"] else
               "re-armed: organism loops may run again "
               "(proactive daemon still needs its opt-in)."))
        return 0
    if args.action == "feedback":
        try:
            report = run_feedback_cycle(
                home, args.claim, args.kind, args.session,
                [{"source_ref": args.source_file,
                  "quote": args.quote,
                  "source_path": args.source_file}],
                trusted_registry=_trusted_registry(home),
                supersedes=args.supersedes)
        except (ValueError, MemoryGateError) as exc:
            say(f"Feedback cycle refused: {exc}")
            say("What to try: pin the exact source first "
                "(memory pin-source --source-file <file> "
                "--by <your-name>), quote it verbatim, and "
                "check the organism kill switch "
                "(evolve heartbeat).")
            return 2
        say(json.dumps(report, indent=1, default=str))
        if report["verdict"] == "kept":
            proof = report.get("learning_proof") or {}
            say(f"One real evolution cycle kept: feedback "
                f"learned as {proof.get('memory_id')} "
                f"(audit_verified={proof.get('audit_verified')}, "
                f"held-out {report['baseline']['passed']}/"
                f"{report['baseline']['total']} -> "
                f"{report['after']['passed']}/"
                f"{report['after']['total']}).")
            return 0
        say(f"Feedback cycle {report['verdict']} "
            f"({report.get('reason', 'gate decision')}); "
            "memory was rolled back, nothing learned.")
        return 1
    if args.action == "heartbeat":
        memory = MemoryStore(home / "memory.db")
        status = heartbeat(memory, SkillStore(home),
                           SessionStore(home),
                           EvolutionGate(home / "evolution"),
                           version=__version__,
                           kill_switch=OrganismKillSwitch(home))
        memory.close()
        say(json.dumps(status, indent=1, default=str))
        return 0 if status["health"] == "ok" else 1
    if args.action == "log":
        gate = EvolutionGate(home / "evolution")
        rows = gate.log.entries()
        if not rows:
            say("Evolution log is empty: no gated evolution "
                "cycle has run yet.")
        for entry in rows:
            say(json.dumps(entry))
        return 0
    return 2


def cmd_claims(args):
    """Temporal claim graph: active/contested claims, as-of queries."""
    _ensure_heavy_imports()
    home = organism_home(args)
    trusted_path = home / "trusted-sources.json"
    registry = v050_citations.TrustedSourceRegistry(trusted_path) \
        if trusted_path.exists() else None
    if args.action == "as-of" and (
            not math.isfinite(args.valid_at)
            or (args.learned_by is not None
                and not math.isfinite(args.learned_by))):
        say("Sorry: --valid-at/--learned-by must be finite "
            "epoch seconds (not nan/inf). Nothing was read.")
        say("What to try: claims as-of --valid-at 1760000000")
        return 2
    graph = v050_temporal.ClaimGraph(
        home / "claims.db", trusted_registry=registry)
    try:
        if args.action == "contested":
            rows = graph.contested()
        elif args.action == "as-of":
            rows = graph.as_of(args.valid_at,
                               learned_by=args.learned_by)
        else:
            rows = graph.active_claims()
        if not rows:
            say("No claims. Contested claims are shown, never hidden; "
                "an empty list means none recorded. Display-only: "
                "no CLI command adds claims yet: a host/library "
                "populates this store.")
        for c in rows:
            say(f"[{c['status']}] {c['subject']}.{c['predicate']} = "
                f"{c['value']} (valid from {c['valid_from_iso']}, "
                f"learned {c['learned_at_iso']}): {c['claim_text']}")
        say("Display-only: claims list/contested/as-of read "
            f"{home / 'claims.db'}; no CLI command adds claims "
            "yet: a host/library populates this store. MCP "
            "evidence serving reads the same file via "
            "--claims (default <organism-home>/claims.db).")
        blocked = graph.consensus_view()["blocked_keys"]
        if blocked:
            say("Consensus blocked (contested): " +
                ", ".join(f"{a}.{b}" for a, b in blocked))
        return 0
    finally:
        graph.close()


def cmd_ledger(args):
    """Outcome ledger report (append-only evidence, derived views)."""
    _ensure_heavy_imports()
    led = v050_ledger.OutcomeLedger(
        organism_home(args) / "outcome-ledger.jsonl")
    say(led.report_markdown().rstrip())
    if not led.entries():
        say("Display-only: no CLI command appends to this ledger "
            "yet: a host/library populates it (fix runs write "
            "their own executor ledger in the export).")
    return 0 if led.verify() else 1


def cmd_budget(args):
    """Evidence-pinned packing of a recorded run directory."""
    _ensure_heavy_imports()
    packer = v050_budget.packer_from_run(args.run_dir)
    if not packer.segments:
        return _human_fail(
            "No blackboard/role artifacts found in that folder.",
            "Point --run-dir at a recorded run with blackboard.json.")
    _, rep = packer.pack()
    say(json.dumps(rep, indent=1))
    return 0


# -- counterfactual replay / time-travel audit (v0.5.5 wiring) -------
# -- Decision Provenance Capsule (v0.5.6, Lane D) -------------------
#
# One JSON bundle in, one JSON report out (or a plain-language
# summary). The bundle is data, never authority: unknown keys,
# duplicate keys, NaN/Infinity, oversized files and malformed pins
# all fail closed with a human error. A pin inside the bundle must
# carry a verified human HMAC stamp bound to its root -- a
# provenance string cannot pin a corpus (self-pin refused). Facts,
# times, policy and recorded verdict in the bundle are
# unauthenticated, so without a verified capsule every audit is
# labelled "self-consistent only" and proven: false, however good
# the quotes are. With a capsule (sealed ex-ante, anchored in the
# ledger) the audit verifies the commitment against the bundle
# before judging. A verdict of deny/escalate is a successful audit
# (exit 0); only a broken input/report exits 2.

_AUDIT_BUNDLE_KEYS = {
    "label", "data_kind", "facts", "policy", "decision_at",
    "audit_at", "recorded_verdict", "pinned", "interventions",
    "ledger_entries", "learned_by", "max_ablations",
    "generated_at", "capsule", "sealed_at", "decision_id",
}
_AUDIT_DATA_KINDS = ("planted", "recorded", "real", "synthetic")
_AUDIT_MAX_INPUT_BYTES = 16 * 1024 * 1024
_AUDIT_REASON_LABELS = {
    "learned_after_cutoff": "learned after the decision cutoff "
                            "(hindsight, excluded)",
    "not_yet_valid": "not yet valid at decision time",
    "expired_before_decision": "expired before the decision",
    "proof_rejected": "proof certificate rejected",
}


def _clean_terminal(text):
    """Strip terminal control characters from untrusted strings
    before human display (JSON output keeps values verbatim)."""
    return "".join(
        ch if ch == "\n" or (32 <= ord(ch) < 127 or ord(ch) > 159)
        else "�"
        for ch in str(text))


def _audit_say(message):
    say(_clean_terminal(message))


def _audit_error(args, message, hint=None):
    message = _clean_terminal(message)
    if getattr(args, "json", False):
        say(json.dumps(
            {"ok": False, "error": f"Sorry: {message}",
             "hint": hint}, ensure_ascii=False))
        return 2
    return _human_fail(message, hint)


def _audit_example():
    """Planted demo bundle usable for every decision-audit action.
    No certificates, so every verdict is labelled unproven."""
    return {
        "label": "Planted demo decision (credit approval)",
        "data_kind": "planted",
        "facts": [
            {"id": "f-score", "key": "credit_score", "value": 650,
             "valid_from": 0, "valid_to": None, "learned_at": 10},
            {"id": "f-debt", "key": "debt_ratio", "value": 40,
             "valid_from": 0, "valid_to": None, "learned_at": 10},
            {"id": "f-sanc", "key": "sanctioned", "value": False,
             "valid_from": 0, "valid_to": None, "learned_at": 10},
            {"id": "f-late", "key": "credit_score", "value": 500,
             "valid_from": 0, "valid_to": None, "learned_at": 200},
        ],
        "policy": {"version": "credit-v1", "rules": [
            {"id": "score", "key": "credit_score", "op": "gte",
             "expected": 650, "on_match": "allow",
             "on_miss": "deny"},
            {"id": "debt", "key": "debt_ratio", "op": "lte",
             "expected": 40, "on_match": "allow",
             "on_miss": "deny"},
            {"id": "sanctions", "key": "sanctioned", "op": "eq",
             "expected": True, "on_match": "deny",
             "on_miss": "allow"},
        ]},
        "decision_at": 100,
        "audit_at": 300,
        "recorded_verdict": "allow",
        "interventions": [{"type": "remove_fact",
                           "fact_id": "f-score"}],
    }


class _AuditInputError(ValueError):
    def __init__(self, message, hint=None):
        super().__init__(message)
        self.hint = hint


def _no_duplicate_keys(pairs):
    out = {}
    for key, value in pairs:
        if key in out:
            raise _AuditInputError(
                f"duplicate JSON key {key!r}; refusing to guess "
                "which value wins.",
                "keep one value per key in the bundle.")
        out[key] = value
    return out


def _reject_json_constant(name):
    raise _AuditInputError(
        f"{name} is not valid JSON for an audit bundle.",
        "use a finite number, or null where the schema allows it.")


def _load_audit_input(args):
    raw_path = getattr(args, "input", None)
    if not raw_path:
        raise _AuditInputError(
            "no audit bundle given.",
            "pass --input decision.json (or --input - for stdin); "
            "see: neugi-mothership decision-audit example")
    if raw_path == "-":
        text = sys.stdin.read(_AUDIT_MAX_INPUT_BYTES + 1)
        if len(text.encode("utf-8", "replace")) \
                > _AUDIT_MAX_INPUT_BYTES:
            raise _AuditInputError(
                "audit bundle from stdin is too large "
                f"(>{_AUDIT_MAX_INPUT_BYTES} bytes).",
                "narrow the fact set; replay caps facts at 10,000.")
    else:
        path = pathlib.Path(raw_path).expanduser()
        if path.is_dir():
            raise _AuditInputError(
                f"{path} is a folder, not a JSON bundle.",
                "pass the bundle file itself, e.g. "
                "--input decision.json")
        if not path.exists():
            raise _AuditInputError(
                f"I cannot find {path}.",
                "check the path, or create a starting bundle with: "
                "neugi-mothership decision-audit example "
                "--out decision.json")
        if path.stat().st_size > _AUDIT_MAX_INPUT_BYTES:
            raise _AuditInputError(
                f"{path} is too large "
                f"(>{_AUDIT_MAX_INPUT_BYTES} bytes).",
                "narrow the fact set; replay caps facts at 10,000.")
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise _AuditInputError(
                f"I cannot read {path} as UTF-8 text "
                f"({exc.__class__.__name__}).",
                "save the bundle as a UTF-8 JSON file.")
    try:
        bundle = json.loads(
            text, object_pairs_hook=_no_duplicate_keys,
            parse_constant=_reject_json_constant)
    except _AuditInputError:
        raise
    except json.JSONDecodeError as exc:
        raise _AuditInputError(
            f"that file is not valid JSON (line {exc.lineno}, "
            f"column {exc.colno}: {exc.msg}).",
            "fix the JSON, or start from: neugi-mothership "
            "decision-audit example")
    if not isinstance(bundle, dict):
        raise _AuditInputError(
            "the audit bundle must be a JSON object, not "
            f"{type(bundle).__name__}.",
            "see the bundle shape in: neugi-mothership "
            "decision-audit --help")
    return bundle


def _audit_number(bundle, field, required=False):
    value = bundle.get(field)
    if value is None:
        if required:
            raise _AuditInputError(
                f"the bundle is missing {field!r}.",
                f"add \"{field}\": <epoch seconds> to the bundle"
                + (" (or pass the matching --flag)."
                   if field in ("decision_at", "audit_at")
                   else "."))
        return None
    if isinstance(value, bool) \
            or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise _AuditInputError(
            f"{field!r} must be a finite number (epoch seconds), "
            f"got {value!r}.",
            "timestamps are plain numbers here, e.g. 100 or "
            "1760000000.")
    return value


def _validate_audit_pin(pinned, at_time=None):
    _ensure_heavy_imports()
    if pinned is None:
        return None
    hint = ("stamp the pin as the human operator first: "
            "neugi-mothership decision-audit stamp-pin --input "
            "bundle.json --confirm-human-pin --out stamped.json; "
            "or remove \"pinned\" to run self-consistent only. "
            "A bundle cannot pin itself.")
    if not isinstance(pinned, dict):
        raise _AuditInputError(
            "\"pinned\" must be an object or null.", hint)
    unknown = sorted(set(pinned) - {"root", "leaf_count",
                                    "pinned_by", "provenance",
                                    "pinned_at", "stamp"})
    if unknown:
        raise _AuditInputError(
            f"unknown pinned field(s): {', '.join(unknown)}.", hint)
    root = pinned.get("root")
    if not isinstance(root, str) \
            or not re.fullmatch(r"[0-9a-fA-F]{64}", root):
        raise _AuditInputError(
            "\"pinned.root\" must be a 64-character hex SHA-256.",
            hint)
    count = pinned.get("leaf_count")
    if isinstance(count, bool) or not isinstance(count, int) \
            or count < 1:
        raise _AuditInputError(
            "\"pinned.leaf_count\" must be a positive integer.",
            hint)
    if not isinstance(pinned.get("pinned_by"), str) \
            or not pinned["pinned_by"].strip():
        raise _AuditInputError(
            "\"pinned.pinned_by\" must name who pinned the corpus.",
            hint)
    if pinned.get("provenance") != "human":
        raise _AuditInputError(
            "\"pinned.provenance\" must be \"human\": only a human "
            "can pin a corpus root, a bundle cannot pin itself.",
            hint)
    if pinned.get("pinned_at") is not None:
        _audit_number(pinned, "pinned_at")
    if not verify_pin_stamp(pinned, at_time=at_time):
        raise _AuditInputError(
            "the pin carries no verified human stamp bound to "
            "its root: a \"provenance\": \"human\" string in the "
            "bundle is data, not authority (self-pin refused).",
            hint)
    return pinned


def _validate_audit_bundle(bundle, action):
    unknown = sorted(set(bundle) - _AUDIT_BUNDLE_KEYS)
    if unknown:
        raise _AuditInputError(
            f"unknown bundle field(s): {', '.join(unknown)}.",
            "known fields: " + ", ".join(sorted(_AUDIT_BUNDLE_KEYS))
            + " (a typo here must not silently change an audit).")
    if bundle.get("label") is not None \
            and not isinstance(bundle["label"], str):
        raise _AuditInputError("\"label\" must be a string.")
    if bundle.get("data_kind") is not None \
            and bundle["data_kind"] not in _AUDIT_DATA_KINDS:
        raise _AuditInputError(
            "\"data_kind\" must be one of "
            + "/".join(_AUDIT_DATA_KINDS) + ".",
            "label planted/demo data as \"planted\" so it is "
            "never mistaken for a recorded run.")
    if not isinstance(bundle.get("facts"), list):
        raise _AuditInputError(
            "\"facts\" must be a list of fact objects.",
            "see: neugi-mothership decision-audit example")
    if not isinstance(bundle.get("policy"), dict):
        raise _AuditInputError(
            "\"policy\" must be an object with a \"rules\" list.",
            "see: neugi-mothership decision-audit example")
    _audit_number(bundle, "decision_at", required=True)
    _audit_number(bundle, "learned_by")
    _audit_number(bundle, "generated_at")
    if action == "hindsight":
        _audit_number(bundle, "audit_at", required=True)
    else:
        _audit_number(bundle, "audit_at")
    if bundle.get("recorded_verdict") is not None and \
            bundle["recorded_verdict"] not in (
                "allow", "deny", "escalate"):
        raise _AuditInputError(
            "\"recorded_verdict\" must be allow, deny or escalate.")
    if action == "counterfactual":
        steps = bundle.get("interventions")
        if not isinstance(steps, list) or not steps:
            raise _AuditInputError(
                "counterfactual needs a non-empty "
                "\"interventions\" list.",
                "e.g. [{\"type\": \"remove_fact\", "
                "\"fact_id\": \"f-score\"}]: types: remove_fact, "
                "replace_value, add_fact, set_expected, shift_time.")
    elif bundle.get("interventions") is not None and \
            not isinstance(bundle["interventions"], list):
        raise _AuditInputError(
            "\"interventions\" must be a list.")
    if bundle.get("ledger_entries") is not None and \
            not isinstance(bundle["ledger_entries"], list):
        raise _AuditInputError(
            "\"ledger_entries\" must be a list of ledger records.")
    cap = bundle.get("max_ablations")
    if cap is not None and (isinstance(cap, bool)
                            or not isinstance(cap, int)
                            or not 1 <= cap <= 10_000):
        raise _AuditInputError(
            "\"max_ablations\" must be an integer from 1 to 10000.",
            "pivotal ablation replays once per eligible fact; "
            "raise the cap only deliberately.")
    # With a capsule, the pin stamp is judged at sealing time:
    # expiry after sealing does not unprove an anchored capsule.
    capsule = bundle.get("capsule")
    sealed_at = capsule.get("sealed_at") \
        if isinstance(capsule, dict) else None
    _validate_audit_pin(
        bundle.get("pinned"),
        at_time=sealed_at if isinstance(sealed_at, (int, float))
        and not isinstance(sealed_at, bool) else None)
    if bundle.get("capsule") is not None and not isinstance(
            bundle["capsule"], dict):
        raise _AuditInputError(
            "\"capsule\" must be a capsule object or null.",
            "seal one at decision time with: neugi-mothership "
            "decision-audit seal-capsule --input bundle.json "
            "--ledger ledger.jsonl --out capsule.json")
    _audit_number(bundle, "sealed_at")
    if bundle.get("decision_id") is not None and (
            not isinstance(bundle["decision_id"], str)
            or not bundle["decision_id"].strip()):
        raise _AuditInputError(
            "\"decision_id\" must be a non-empty string.")
    return bundle


def _audit_value_label(value):
    return json.dumps(value, ensure_ascii=False, default=str)


def _audit_evidence_line(evidence):
    parts = [f"{evidence.get('fact_id')}: "
             f"{evidence.get('key')} = "
             f"{_audit_value_label(evidence.get('value'))}"]
    if evidence.get("hypothetical"):
        parts.append("hypothetical (no proof inherited)")
    quote = evidence.get("quote")
    if quote:
        parts.append(f"quote: \"{quote}\"")
        if evidence.get("quote_redacted"):
            parts.append("(secret-looking text redacted)")
    else:
        parts.append("no quote attached (unproven)")
    if evidence.get("source_ref"):
        ref = str(evidence["source_ref"])
        if evidence.get("line_no") is not None:
            ref += f":{evidence['line_no']}"
        parts.append(f"source {ref}")
    return ": ".join(parts)


def _audit_proven_line(result, pinned):
    if result.get("proven"):
        return ("Proven: yes: capsule-anchored: the ex-ante "
                "commitment (policy, snapshot, human-stamped pin, "
                "verdict, fact key/value/times) verifies against "
                "the ledger anchor, and every fact this verdict "
                "rests on verified against that pin.")
    if result.get("evidence_proven"):
        return ("Proven: no: self-consistent only. The quotes "
                "verify against the human-stamped pin, but the "
                "bundle inputs (facts, times, policy, recorded "
                "verdict) are unauthenticated and no verified "
                "capsule binds them to the decision moment. Do "
                "not treat this as proof the decision happened "
                "this way.")
    if result.get("assurance") == "capsule-anchored":
        return ("Proven: no: the capsule commitment verifies, "
                "but the evidence itself is missing, contested, "
                "rejected or uncertified; see the trace below.")
    if pinned is None:
        return ("Proven: no: self-consistent only, and no "
                "human-stamped pinned corpus root was supplied. "
                "Do not treat it as proof.")
    return ("Proven: no: self-consistent only, and some "
            "evidence is missing, contested, rejected or "
            "uncertified; see the trace below.")


def _audit_replay_lines(result, pinned, heading):
    lines = [f"{heading}: {result['verdict']}",
             _audit_proven_line(result, pinned),
             f"Policy: {result['policy_version']} · decided at "
             f"{result['decision_at']:g} · facts learned by "
             f"{result['learned_by']:g}"]
    for entry in result["trace"]:
        lines.append(
            f"  rule {entry['rule_id']}: {entry['key']} "
            f"{entry['op']} "
            f"{_audit_value_label(entry['expected'])} -> "
            f"{entry['outcome']} ({entry['status']})")
        for evidence in entry["evidence"]:
            lines.append("    " + _audit_evidence_line(evidence))
    if result["contested_keys"]:
        lines.append("Contested keys (escalated, no winner "
                     "picked): " + ", ".join(
                         result["contested_keys"]))
    for excluded in result["excluded"]:
        reason = _AUDIT_REASON_LABELS.get(
            excluded["reason"], excluded["reason"])
        detail = excluded.get("detail")
        lines.append(f"  excluded {excluded['fact_id']}: {reason}"
                     + (f": {detail}" if detail else ""))
    lines.append(f"Snapshot hash: {result['snapshot_hash']}")
    return lines


def _audit_pivotal_lines(pivotal):
    if not pivotal:
        return ["Pivotal facts: none: removing any single "
                "eligible fact does not flip this verdict."]
    lines = ["Pivotal facts (removing one alone flips the "
             "verdict):"]
    for fact in pivotal:
        lines.append(
            "  " + _audit_evidence_line(fact)
            + f": without it: {fact['verdict_without']}"
            + (f" · proof: {fact['proof']}"
               if fact.get("proof") else ""))
    return lines


def _audit_summary(action, bundle, result):
    label = bundle.get("label") or "input bundle"
    kind = bundle.get("data_kind") or \
        "unlabelled (not claimed as recorded)"
    lines = [f"Decision audit ({action}): {label} [{kind}]"]
    assurance = result.get("assurance") or "self-consistent only"
    if assurance == "capsule-anchored":
        lines.append(
            "Assurance: capsule-anchored: commitment verified "
            "against the ledger anchor.")
    else:
        lines.append(
            "Assurance: self-consistent only: bundle inputs are "
            "unauthenticated (label, data kind and recorded "
            "verdict are claims, not facts) and no verified "
            "capsule binds them; labelled unproven, this checks "
            "consistency, not provenance.")
    pinned = bundle.get("pinned")
    if action == "replay":
        lines += _audit_replay_lines(
            result, pinned, "Verdict then (ex-ante replay)")
    elif action == "pivotal":
        lines.append(f"Baseline verdict: "
                     f"{result['baseline_verdict']} "
                     f"({result['ablated']} eligible fact(s) "
                     "ablated one at a time)")
        lines += _audit_pivotal_lines(result["pivotal"])
    elif action == "counterfactual":
        diff = result["diff"]
        for step in result["interventions"]:
            lines.append("Intervention: "
                         + json.dumps(step, ensure_ascii=False))
        lines.append(
            f"Verdict: {diff['verdict_before']} -> "
            f"{diff['verdict_after']}"
            + (" (FLIPPED)" if diff["verdict_flipped"]
               else " (unchanged)"))
        for rule in diff["rule_diffs"]:
            before = rule["before"] or {}
            lines.append(
                f"  rule {rule['rule_id']}: "
                f"{before.get('outcome', '-')} "
                f"({before.get('status', '-')}) -> "
                f"{rule['after']['outcome']} "
                f"({rule['after']['status']})")
        if diff["facts_gained"]:
            lines.append("Facts gained: "
                         + ", ".join(diff["facts_gained"]))
        if diff["facts_lost"]:
            lines.append("Facts lost: "
                         + ", ".join(diff["facts_lost"]))
        lines += _audit_replay_lines(
            result["counterfactual"], pinned,
            "Counterfactual verdict")
        lines += _audit_pivotal_lines(result["pivotal_baseline"])
        lines.append(f"Report hash: {result['report_hash']}")
    elif action == "hindsight":
        recorded = result["recorded_verdict"]
        lines.append("Recorded verdict: "
                     + (recorded or "(none recorded)"))
        lines += _audit_replay_lines(
            result["ex_ante"], pinned,
            "Verdict then (ex-ante, only what was known then)")
        if result["justified_ex_ante"] is None:
            lines.append("Justified ex-ante: not judged (no "
                         "recorded verdict supplied).")
        else:
            lines.append(
                "Justified ex-ante: "
                + ("yes: the recorded verdict matches what was "
                   "knowable then."
                   if result["justified_ex_ante"] else
                   "NO: the recorded verdict does not follow "
                   "from what was knowable then."))
        lines.append(
            "Verdict with hindsight (ex-post): "
            + result["ex_post"]["verdict"])
        if result["hindsight_leakage"]:
            lines.append(
                "Hindsight leakage: YES: facts learned later "
                "would change the verdict. Judging the decision "
                "by them would be hindsight bias.")
        else:
            lines.append(
                "Hindsight leakage: no: later-learned facts do "
                "not change the verdict.")
        if result["late_learned_fact_ids"]:
            lines.append("Late-learned facts: "
                         + ", ".join(
                             result["late_learned_fact_ids"]))
        for fact in result["leakage_facts"]:
            lines.append("  leakage fact: "
                         + _audit_evidence_line(fact))
        lines += _audit_pivotal_lines(result["pivotal_ex_ante"])
        if result.get("ledger"):
            lines.append(
                f"Ledger bound: {result['ledger']['count']} "
                f"entries, head {result['ledger']['head']}")
        lines.append(f"Report hash: {result['report_hash']}")
    return lines


def _write_audit_out(args, result):
    """Write JSON report to --out, never overwriting. Returns an
    error string or None."""
    if not getattr(args, "out", None):
        return None
    path = pathlib.Path(args.out).expanduser()
    if path.exists() or path.is_symlink():
        return (f"{path} already exists; I will not overwrite it.",
                "pick another name with --out, or move the "
                "existing file first.")
    if not path.parent.exists():
        return (f"the folder {path.parent} does not exist.",
                "create it first, or choose --out inside an "
                "existing folder.")
    try:
        with open(path, "x", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(result, indent=1,
                                    ensure_ascii=False) + "\n")
    except OSError as exc:
        return (f"I cannot write {path} "
                f"({exc.__class__.__name__}).",
                "check the folder is writable.")
    return None


def _audit_ledger_entries(args, bundle):
    """Ledger entries from --ledger file, else the bundle.

    The file form is the anchored one: entries read from the
    operator's ledger, not supplied by the bundle being audited.
    Bundle-carried entries still must bind (snapshot/capsule
    commitment) or the audit refuses them."""
    ledger_path = getattr(args, "ledger", None)
    if ledger_path:
        from mothership_organism._log import HashChainLog
        path = pathlib.Path(ledger_path).expanduser()
        if not path.exists():
            raise _AuditInputError(
                f"I cannot find the ledger {path}.",
                "seal a capsule into it first with: "
                "neugi-mothership decision-audit seal-capsule "
                "--input bundle.json --ledger "
                f"{ledger_path} --out capsule.json")
        try:
            return HashChainLog(path).entries()
        except (ValueError, UnicodeDecodeError, OSError) as exc:
            raise _AuditInputError(
                f"the ledger {path} is unreadable "
                f"({exc.__class__.__name__}).",
                "the ledger must be hash-chained JSONL written "
                "by seal-capsule.")
    return bundle.get("ledger_entries")


def cmd_decision_audit(args):
    """Counterfactual replay / time-travel audit of a past decision.

    Offline and deterministic: no model call, no network. Reads one
    JSON bundle, prints a plain-language summary (or the bare JSON
    report with --json, so it can pipe into verify-report / --out).
    Without a verified capsule the audit is self-consistent only;
    stamp-pin and seal-capsule are operator (human) actions, never
    something bundle data can do to itself.
    """
    _ensure_heavy_imports()
    action = {"what-if": "counterfactual"}.get(args.action,
                                               args.action)
    if action == "example":
        result = _audit_example()
        error = _write_audit_out(args, result)
        if error:
            return _audit_error(args, *error)
        if args.out and not args.json:
            _audit_say(
                f"Wrote planted example bundle to {args.out}. "
                "Try: neugi-mothership decision-audit hindsight "
                f"--input {args.out} (self-consistent only: no "
                "capsule, no pin, labelled unproven)")
        else:
            say(json.dumps(result, indent=1, ensure_ascii=False))
        return 0
    # Refuse --out overwrite before doing any work.
    if getattr(args, "out", None):
        out_path = pathlib.Path(args.out).expanduser()
        if out_path.exists() or out_path.is_symlink():
            return _audit_error(
                args,
                f"{out_path} already exists; I will not "
                "overwrite it.",
                "pick another name with --out, or move the "
                "existing file first.")
    try:
        bundle = _load_audit_input(args)
        if action == "verify-report":
            report = bundle.get("report", bundle) \
                if set(bundle) <= {"report"} else bundle
            if not isinstance(report, dict):
                raise _AuditInputError(
                    "\"report\" must be a report object.")
            check = verify_report(report)
            result = {"ok": True, "verified": True,
                      "kind": report.get("kind"),
                      "report_hash": report.get("report_hash"),
                      "assurance": check["assurance"],
                      "seal_present_unverified":
                          check["seal_present_unverified"],
                      "capsule_claim_unverified":
                          check["capsule_claim_unverified"]}
            error = _write_audit_out(args, result)
            if error:
                return _audit_error(args, *error)
            if args.json:
                say(json.dumps(result, indent=1,
                               ensure_ascii=False))
            else:
                _audit_say(
                    "Report verified as self-consistent: its "
                    "hash matches its contents "
                    f"(kind: {result['kind']}, hash: "
                    f"{result['report_hash']}). Assurance: "
                    "self-consistent only: report_hash is "
                    "unkeyed, so anyone could forge a report and "
                    "recompute it; this does not prove who "
                    "produced it or that the decision happened "
                    "this way. Provenance needs a verified "
                    "capsule (decision-audit verify-capsule).")
                if args.out:
                    _audit_say(f"Wrote verification result to "
                               f"{args.out}.")
            return 0
        for field, flag in (("decision_at", "decision_at"),
                            ("audit_at", "audit_at"),
                            ("recorded_verdict",
                             "recorded_verdict"),
                            ("learned_by", "learned_by"),
                            ("max_ablations", "max_ablations"),
                            ("sealed_at", "sealed_at")):
            override = getattr(args, flag, None)
            if override is not None:
                bundle[field] = override
        if action == "stamp-pin":
            # Operator action: the human at this terminal pins the
            # corpus. Bundle data alone can never mint this stamp.
            if not getattr(args, "confirm_human_pin", False):
                raise _AuditInputError(
                    "pinning a corpus root is a human trust act "
                    "and needs your explicit confirmation.",
                    "re-run with --confirm-human-pin only if you "
                    "personally vouch for this corpus root.")
            pinned = bundle.get("pinned")
            if not isinstance(pinned, dict):
                raise _AuditInputError(
                    "the bundle has no \"pinned\" object to stamp.",
                    "add pinned {root, leaf_count, pinned_by} "
                    "from pin_manifest, then stamp it.")
            # Validate shape without the stamp requirement.
            probe = dict(pinned, provenance="human")
            for field in ("root", "leaf_count", "pinned_by"):
                if probe.get(field) is None:
                    raise _AuditInputError(
                        f"\"pinned.{field}\" is required to stamp.")
            result = dict(bundle)
            result["pinned"] = stamp_pin(probe)
            error = _write_audit_out(args, result)
            if error:
                return _audit_error(args, *error)
            if args.json or not args.out:
                say(json.dumps(result, indent=1,
                               ensure_ascii=False))
            else:
                _audit_say(
                    "Pin stamped by you and written to "
                    f"{args.out}. The stamp binds this exact "
                    "root; re-pointing the pin invalidates it.")
            return 0
        _validate_audit_bundle(bundle, action)
        facts, policy = bundle["facts"], bundle["policy"]
        pinned = bundle.get("pinned")
        capsule = bundle.get("capsule")
        entries = None if action == "seal-capsule" else \
            _audit_ledger_entries(args, bundle)
        if action == "seal-capsule":
            # Operator action at decision time: seal + anchor.
            if not getattr(args, "ledger", None):
                raise _AuditInputError(
                    "sealing a capsule needs a ledger to anchor "
                    "it in; an unanchored capsule could be "
                    "backdated.",
                    "pass --ledger ledger.jsonl (created if "
                    "missing, appended if present).")
            from mothership_organism._log import HashChainLog
            log = HashChainLog(
                pathlib.Path(args.ledger).expanduser())
            result = seal_capsule(
                facts, policy, bundle["decision_at"],
                pinned=pinned,
                recorded_verdict=bundle.get("recorded_verdict"),
                decision_id=bundle.get("decision_id"),
                sealed_at=bundle.get("sealed_at"),
                ledger_log=log,
                allow_late=getattr(args, "allow_late", False))
            error = _write_audit_out(args, result)
            if error:
                return _audit_error(args, *error)
            if args.json or not args.out:
                say(json.dumps(result, indent=1,
                               ensure_ascii=False))
            else:
                _audit_say(
                    f"Capsule {result['capsule_id']} sealed "
                    f"({'ex-ante' if result['ex_ante'] else 'LATE: not ex-ante, never proven'}) "
                    f"and anchored in {args.ledger} at entry "
                    f"{result['anchor']['index']} "
                    f"(head {result['anchor']['head']}). "
                    f"Wrote capsule to {args.out}; keep it with "
                    "the bundle and ledger for audit.")
            return 0
        if action == "verify-capsule":
            if capsule is None:
                raise _AuditInputError(
                    "the bundle carries no capsule to verify.",
                    "add \"capsule\" (from seal-capsule) and "
                    "ledger entries (--ledger or "
                    "\"ledger_entries\").")
            result = verify_capsule(
                capsule, facts, policy, bundle["decision_at"],
                pinned=pinned,
                recorded_verdict=bundle.get("recorded_verdict"),
                ledger_entries=entries)
            error = _write_audit_out(args, result)
            if error:
                return _audit_error(args, *error)
            if args.json:
                say(json.dumps(result, indent=1,
                               ensure_ascii=False))
            else:
                _audit_say(
                    f"Capsule {result['capsule_id']} verified: "
                    f"assurance {result['assurance']}, verdict "
                    f"{result['verdict']}, proven: "
                    f"{'yes' if result['proven'] else 'no'}, "
                    f"anchored at ledger entry "
                    f"{result['anchor']['index']} "
                    f"(head {result['anchor']['head']}).")
                if args.out:
                    _audit_say(f"Wrote verification result to "
                               f"{args.out}.")
            return 0
        # Audit actions: a capsule in the bundle is verified
        # against the (possibly overridden) inputs first; any
        # mismatch refuses the audit instead of downgrading it.
        assurance = "self-consistent only"
        capsule_id = capsule_hash = None
        if capsule is not None:
            check = verify_capsule(
                capsule, facts, policy, bundle["decision_at"],
                pinned=pinned,
                recorded_verdict=bundle.get("recorded_verdict"),
                ledger_entries=entries)
            assurance = check["assurance"]
            capsule_id = check["capsule_id"]
            capsule_hash = check["commitment"]
        if action == "replay":
            result = cf_replay(
                facts, policy, bundle["decision_at"],
                pinned=pinned,
                learned_by=bundle.get("learned_by"),
                assurance=assurance, capsule_id=capsule_id,
                capsule_hash=capsule_hash)
        elif action == "pivotal":
            kwargs = {}
            if bundle.get("max_ablations") is not None:
                kwargs["max_ablations"] = bundle["max_ablations"]
            result = pivotal_facts(
                facts, policy, bundle["decision_at"],
                pinned=pinned,
                learned_by=bundle.get("learned_by"),
                assurance=assurance, capsule_id=capsule_id,
                capsule_hash=capsule_hash, **kwargs)
        elif action == "counterfactual":
            if capsule is not None:
                result = counterfactual_with_capsule(
                    facts, policy, bundle["decision_at"],
                    bundle["interventions"], capsule, entries,
                    pinned=pinned)
            else:
                result = cf_counterfactual(
                    facts, policy, bundle["decision_at"],
                    bundle["interventions"], pinned=pinned)
        elif action == "hindsight":
            if capsule is not None:
                result = audit_with_capsule(
                    facts, policy, bundle["decision_at"],
                    bundle["audit_at"], capsule, entries,
                    recorded_verdict=bundle.get(
                        "recorded_verdict"),
                    pinned=pinned,
                    generated_at=bundle.get("generated_at"))
            else:
                result = audit_decision(
                    facts, policy, bundle["decision_at"],
                    bundle["audit_at"],
                    recorded_verdict=bundle.get(
                        "recorded_verdict"),
                    pinned=pinned, ledger_entries=entries,
                    generated_at=bundle.get("generated_at"))
        else:  # argparse restricts actions; fail closed anyway
            return _audit_error(args, f"unknown action {action!r}.")
    except _AuditInputError as exc:
        return _audit_error(args, str(exc), exc.hint)
    except ReplayError as exc:
        return _audit_error(
            args, f"the audit refused this input: {exc}.",
            "nothing was judged on partial or unproven input; "
            "fix the named field and run again. Bundle shape: "
            "neugi-mothership decision-audit example")
    error = _write_audit_out(args, result)
    if error:
        return _audit_error(args, *error)
    if args.json:
        say(json.dumps(result, indent=1, ensure_ascii=False))
    else:
        for line in _audit_summary(action, bundle, result):
            _audit_say(line)
        if args.out:
            _audit_say(f"Wrote JSON report to {args.out}. "
                       "Check it later with: neugi-mothership "
                       f"decision-audit verify-report "
                       f"--input {args.out} (self-consistent "
                       "only; provenance needs the capsule)")
        else:
            _audit_say("Full JSON report: add --json (or save it "
                       "with --out report.json).")
    return 0

def cmd_patterns(args):
    """personal-agent-pattern stores: what is implemented, what is honestly not."""
    _ensure_heavy_imports()
    home = organism_home(args) / "patterns"
    if args.action == "demo":
        say("Patterns demo (offline, throwaway): scoped grants, "
            "always-approve floors, memory, goals, feed/ideas/"
            "spaces/voice seams: see patterns status for the "
            "honest implemented/seam list. Nothing was stored "
            "or sent.")
        args.action = "status"
    if args.action == "status":
        # Single source of truth for the v0.5.7 surfaces is
        # mothership_surfaces.pattern_status(); the rows below only add
        # the v0.5.0 stores it composes. (Before v0.5.7 this list
        # wrongly said live space / voice / paired devices were
        # "not implemented" after Lane H landed them as
        # registry+seam; that contradiction is closed here.)
        rows = [
            ("scoped connector grants", "implemented"),
            ("scoped always-approve (irreversible/spending/public"
             " always ask)", "implemented"),
            ("curated persistent memory", "implemented (organism "
             "memory + temporal claims)"),
            ("goals / tracking", "implemented"),
        ]
        rows += [(name.replace("_", " "), status)
                 for name, status in v057_pattern_status().items()]
        if getattr(args, "json", False):
            say(json.dumps({"patterns": dict(rows)}, indent=1))
            return 0
        say("What MotherShip can do for you, honestly labelled "
            "(a seam means the decision layer is real but no live "
            "provider is connected):")
        for name, status in rows:
            say(f"  {name}: {status}")
        say("User surface today: list-only here (connectors/"
            "threads/goals/decisions/jobs/artifacts) plus the "
            "ui/feed.html demo (sample content, nothing leaves "
            "the page); creating/operating these is library/host "
            "API only, no screen or command yet. Detail: "
            "docs/INNOVATIONS.md.")
        return 0
    stores = {
        "connectors": lambda: v050_connectors.ConnectorRegistry(
            home / "grants.json").active_grants(),
        "threads": lambda: v050_threads.ThreadStore(
            home / "threads.json").list(),
        "goals": lambda: v050_goals.GoalStore(home / "goals.json").list(),
        "decisions": lambda: v050_decisions.DecisionStore(
            home / "decisions.json").open_decisions(),
        "jobs": lambda: v050_handoff.HandoffQueue(
            home / "jobs.json").list(),
        "artifacts": lambda: v050_surfaces.ArtifactRegistry(
            home / "artifacts.json").list(),
    }
    rows = stores[args.action]()
    if not rows:
        say(f"No {args.action} recorded yet.")
    for row in rows:
        say(json.dumps(row, default=str))
    return 0


def _print_status(title, rows, detail, as_json):
    if as_json:
        say(json.dumps({"title": title, "status": dict(rows),
                        "detail": detail}, indent=1,
                       ensure_ascii=False))
        return 0
    say(title)
    for name, status in rows:
        say(f"  {name}: {status}")
    say(detail)
    return 0


def cmd_coding(args):
    """Coding harness lane: status map + safe offline demo."""
    _ensure_heavy_imports()
    if args.action == "status":
        rows = [
            ("precision patch", "implemented (exact replace, diff "
             "preview, hash-bound human approval, rollback)"),
            ("diagnostics gate", "implemented seam (Python syntax "
             "provider; no real LSP server wired)"),
            ("test/lint loop", "implemented (configured argv labels "
             "only, budgets, stuck detection)"),
            ("repo map", "implemented (signatures only, token-budget "
             "fitted; an index, not proof)"),
            ("shadow checkpoints", "implemented (separate repo, "
             "restore needs a human stamp)"),
            ("specialists", "implemented registry (delegation cannot "
             "widen permission; hard floor never auto)"),
            ("diff review", "implemented (deterministic findings "
             "quote the diff line)"),
            ("terminal", "implemented policy layer (argv labels, "
             "confined cwd; no OS sandbox in this lane)"),
            ("browser/devtools", "seam (no real browser; unavailable "
             "is said, never faked)"),
            ("debug + rename", "implemented (hypothesis-evidence "
             "loop; rename is Python-only, refused otherwise)"),
            ("head-to-head benchmark", "machinery only (no winner "
             "claim without same model/tasks/budget, repeats)"),
        ]
        return _print_status(
            "Coding harness: what is real, what is a seam:", rows,
            "User surface today: fix (patch/test loop with your "
            "approval) and this status/demo; the rest is library "
            "API for a host, no screen or command yet. Detail: "
            "docs/ARCHITECTURE.md. Safe demo: "
            "neugi-mothership coding demo",
            getattr(args, "json", False))
    # demo: throwaway sample in a temp dir; nothing of yours touched
    with tempfile.TemporaryDirectory() as tmp:
        sample = pathlib.Path(tmp) / "sample.py"
        sample.write_text(
            "def greet(name):\n    return 'hello ' + name\n\n"
            "def main():\n    print(greet('world'))\n", encoding="utf-8", newline="\n")
        repo_map = build_repo_map(tmp, token_budget=256)
        review = review_diff(
            "--- a/sample.py\n+++ b/sample.py\n@@ -1 +1 @@\n"
            "-def greet(name):\n+# TODO: handle empty name\n"
            "+def greet(name):\n")
    result = {
        "label": "offline demo on a throwaway sample; your files "
                 "were not touched, nothing ran, no model call",
        "repo_map_entries": len(repo_map.get("entries", [])),
        "repo_map_files_scanned": repo_map.get("files_scanned"),
        "review_verdict": review.get("verdict"),
        "review_findings": [f["rule"] for f in
                            review.get("findings", [])],
        "specialists": SpecialistRegistry().names(),
    }
    if getattr(args, "json", False):
        say(json.dumps(result, indent=1, ensure_ascii=False))
    else:
        say("Coding demo (offline, throwaway sample, nothing of "
            "yours touched):")
        say(f"  Repo map found {result['repo_map_entries']} "
            "signatures in the sample file.")
        say(f"  Diff review verdict: {result['review_verdict']} "
            f"(findings: {', '.join(result['review_findings']) or 'none'})")
        say("  Specialists you can delegate to: "
            + ", ".join(result["specialists"]))
        say("  Real edits still need your approval on the exact "
            "diff. Detail: docs/ARCHITECTURE.md")
    return 0


def cmd_proactive(args):
    """Proactive engine: status map + safe offline demo."""
    _ensure_heavy_imports()
    if args.action == "status":
        rows = [(k.replace("_", " "), v)
                for k, v in proactive_status().items()]
        return _print_status(
            "Proactive engine: it prepares, you decide:", rows,
            "User surface today: the app server runs the "
            "daemon timer born OFF (opt in via the "
            "proactive_daemon setting in the app); the "
            "organism kill switch (evolve kill) stops ticks. "
            "Cron/hook registration is library/host API. "
            "Spending/"
            "public/irreversible actions always ask. Detail: "
            "docs/ARCHITECTURE.md. Safe demo: "
            "neugi-mothership proactive demo",
            getattr(args, "json", False))
    # Lane D: the demo used to print the rule table only. Now a
    # real signal runs through FollowThrough in a throwaway
    # folder: anticipate -> prepare options -> present is refused
    # because no checker verified them (honest unchecked).
    with tempfile.TemporaryDirectory() as tmp:
        engine = FollowThrough(tmp)
        suggestions = engine.anticipate(
            [{"kind": "goal_overdue", "title": "Demo goal"}])
        prepared = engine.prepare(
            "Demo goal is overdue. What next?",
            [{"label": "Reschedule the demo goal",
              "connector": "local", "action": "reschedule",
              "risk": "write", "reversible": True},
             {"label": "Shrink the demo goal",
              "connector": "local", "action": "shrink",
              "risk": "write", "reversible": True}])
        try:
            engine.present(prepared["id"])
            presented, refusal = True, ""
        except Exception as exc:  # PatternError: unchecked refused
            presented, refusal = False, f"refused: {exc}"
    result = {
        "label": "offline demo on a throwaway folder; nothing was "
                 "scheduled, sent or executed: preparation only",
        "suggestions": suggestions,
        "prepared_options": [
            {"label": o["label"], "checked": o["checked"],
             "check_note": o["check_note"]}
            for o in prepared["options"]],
        "presented": presented,
        "present_refusal": refusal,
        "anticipation_rules": dict(ANTICIPATION_RULES),
        "executes": False,
    }
    if getattr(args, "json", False):
        say(json.dumps(result, indent=1, ensure_ascii=False))
    else:
        say("Proactive demo (offline, throwaway folder; nothing "
            "scheduled or sent):")
        for suggestion in suggestions:
            say(f"  Signal {suggestion['signal']}: "
                f"{suggestion['prepare']}")
        say("  Prepared options (no checker in this demo, so "
            "honestly unchecked):")
        for option in result["prepared_options"]:
            say(f"  - {option['label']} "
                f"[checked={option['checked']}]")
        say(f"  Presenting them to you was {refusal}")
        say("  Preparation executes nothing; checked options "
            "would arrive as a tap decision.")
    return 0


def cmd_domains(args):
    """Domain expansion: status map + safe offline demo."""
    _ensure_heavy_imports()
    status = domains_status()
    if args.action == "status":
        rows = [(name.replace("_", " "),
                 f"{info['proof']}"
                 + (f" (seam: {info['seam']})" if info["seam"]
                    else ""))
                for name, info in status["domains"].items()]
        return _print_status(
            "Neighbouring domains: decision + evidence layer, "
            "providers are labelled seams:", rows,
            f"{status['label']}; {status['seam_label']}. "
            f"Real-provider tests: {status['real_provider_tests']}. "
            "User surface today: status/demo only; operating a "
            "domain is library/host API. Detail: "
            "docs/ARCHITECTURE.md. "
            "Safe demo: neugi-mothership domains demo",
            getattr(args, "json", False))
    stats = domain_describe([2, 4, 6, 8])
    result = {
        "label": "offline demo on sample numbers; no provider, "
                 "no network, nothing executed",
        "sample_numbers": [2, 4, 6, 8],
        "describe": stats,
        "domains": sorted(status["domains"]),
    }
    if getattr(args, "json", False):
        say(json.dumps(result, indent=1, ensure_ascii=False))
    else:
        say("Domains demo (offline, sample numbers only):")
        say(f"  Numbers 2, 4, 6, 8: mean {stats['mean']}, "
            f"median {stats['median']}, min {stats['min']}, "
            f"max {stats['max']}.")
        say("  Domains available as gated decision layers: "
            + ", ".join(result["domains"]))
        say("  Anything needing a real provider says so instead "
            "of pretending. Detail: docs/ARCHITECTURE.md")
    return 0


def cmd_evolution(args):
    """Evolving organism loop: status + seeded offline demo."""
    _ensure_heavy_imports()
    if args.action == "status":
        rows = [
            ("heartbeat + curiosity", "implemented (budgeted, "
             "proof-carrying; findings need verbatim proof)"),
            ("skill promotion/demotion", "implemented (quarantine "
             "first; outcomes recorded with evidence)"),
            ("memory ageing/reconciliation", "implemented "
             "(supersede, never overwrite; human pins exempt)"),
            ("held-out gate", "implemented (checkpoint + automatic "
             "rollback on regression; measure function is a seam)"),
            ("profile adaptation", "implemented (per-device/user "
             "profile diffs, human-visible)"),
            ("evolution log", "implemented (hash-chained, auditable)"),
            ("self-healing drill", "implemented on an isolated "
             "clone (fault injection)"),
            ("real device/user testing", "held: not run, not "
             "claimed"),
        ]
        return _print_status(
            f"Evolving organism: {EVOLUTION_LABEL}:", rows,
            "User surface today: status/demo, skill/memory/"
            "session commands, one real feedback cycle "
            "(evolve feedback: pinned-quote feedback learned "
            "through the held-out gate) and the organism "
            "kill switch (evolve kill/rearm). The full "
            "organism tick remains library/host API. Detail: "
            "docs/ARCHITECTURE.md. Safe demo: "
            "neugi-mothership evolution demo",
            getattr(args, "json", False))
    with tempfile.TemporaryDirectory() as tmp:
        result = run_seeded_adaptation(pathlib.Path(tmp) / "demo")
    summary = {
        "label": result["label"],
        "heldout_before": result["heldout_before"],
        "heldout_after": result["heldout_after"],
    }
    if getattr(args, "json", False):
        say(json.dumps(summary, indent=1, ensure_ascii=False))
    else:
        say("Evolution demo (seeded offline scenario in a "
            "throwaway folder; not a real user or device):")
        say(f"  Held-out score before: "
            f"{result['heldout_before']['passed']}/"
            f"{result['heldout_before']['total']}; after one "
            f"gated tick: {result['heldout_after']['passed']}/"
            f"{result['heldout_after']['total']} "
            f"(regressions {result['heldout_after']['regressions']}).")
        say("  Changes that regress are rolled back automatically; "
            "real testing stays held. Detail: docs/ARCHITECTURE.md")
    return 0


def cmd_mcp(args):
    """MCP layer: use servers, serve evidence, generate scaffolds."""
    _ensure_heavy_imports()
    if args.action == "status":
        say("MCP layer (Model Context Protocol, stdlib JSON-RPC):")
        say("  client: stdio + Streamable HTTP, scoped approval "
            "per server,")
        say("          tool-descriptor pinning (anti-poisoning), "
            "results untrusted")
        say("  server: read-only proof-carrying evidence "
            "(claims/memory/ledger), stdio or loopback-only "
            "HTTP (serve-evidence-http, 127.0.0.1 bind, "
            "optional bearer auth, never public)")
        say("  scaffold: generate MCP servers from spec/skill/"
            "connector,")
        say("          quarantined until human promotion")
        say("  OAuth 2.1 + PKCE client: loopback-proven; live held")
        say("Detail and honest limits: docs/MCP.md")
        return 0
    if args.action == "serve-evidence":
        paths = evidence_paths_from_home(organism_home(args))
        if args.claims:
            paths["claims_path"] = args.claims
        if args.memory:
            paths["memory_path"] = args.memory
        if args.ledger:
            paths["ledger_path"] = args.ledger
        server = build_evidence_server(**paths)
        return server.serve_stdio()
    if args.action == "serve-evidence-http":
        paths = evidence_paths_from_home(organism_home(args))
        if args.claims:
            paths["claims_path"] = args.claims
        if args.memory:
            paths["memory_path"] = args.memory
        if args.ledger:
            paths["ledger_path"] = args.ledger
        server = build_evidence_server(**paths)
        try:
            httpd = server.serve_http(
                host="127.0.0.1", port=args.port,
                auth_token_env=args.auth_token_env)
        except (ValueError, OSError) as exc:
            return _human_fail(
                f"MCP HTTP evidence server did not start: "
                f"{exc}.",
                "pick a free --port, and if you named "
                "--auth-token-env, set that env var first "
                "(its value is never printed)")
        say(f"MCP evidence server on "
            f"http://127.0.0.1:{httpd.server_address[1]}/mcp "
            "(loopback only, read-only evidence, "
            + ("bearer auth required"
               if args.auth_token_env else
               "no auth token: loopback clients only, Host "
               "and Origin checked")
            + "). Ctrl-C to stop. Do not expose this port "
              "publicly; there is no --host flag on purpose.")
        # SIGTERM graceful like Ctrl-C (lane B P2).
        from mothership_process import sigterm_graceful
        import threading as _threading
        _stop = _threading.Event()

        def _on_sigterm(signum=None):
            import signal as _signal
            os.write(1, (_signal.Signals(signum).name
                        if signum is not None else "SIGTERM")
                        .encode() + b" received; shutting "
                        b"down gracefully.\n")
            _stop.set()
            _threading.Thread(target=httpd.shutdown,
                              daemon=True).start()

        try:
            with sigterm_graceful(_on_sigterm):
                if args.seconds:
                    httpd.timeout = 0.2
                    deadline = time.monotonic() + args.seconds
                    while time.monotonic() < deadline \
                            and not _stop.is_set():
                        httpd.handle_request()
                else:
                    httpd.serve_forever(poll_interval=0.2)
        except KeyboardInterrupt:
            pass
        finally:
            httpd.server_close()
        return 0
    if args.action == "scaffold":
        try:
            spec = json.loads(pathlib.Path(args.spec)
                              .expanduser().read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return _human_fail(
                f"I cannot read an MCP spec from {args.spec} "
                f"({exc}). Nothing was generated.",
                "pass --spec <spec.json> (see docs/MCP.md)")
        try:
            manifest = mcp_generate(spec, args.out)
        except Exception as exc:
            return _human_fail(
                f"scaffold generation was refused: {exc}.",
                "fix the spec, then run mcp scaffold again")
        say(json.dumps(manifest, indent=1))
        say("Quarantined. Pin this manifest hash outside the "
            "folder, then promote with: neugi-mothership mcp "
            f"promote --dir {args.out} --by <your-name> "
            f"--manifest-sha256 {manifest['manifest_sha256']}")
        return 0
    if args.action == "promote":
        from mothership_trust.authority import mint_human_stamp
        try:
            _manifest = json.loads(
                (pathlib.Path(args.dir) / "manifest.json")
                .read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            return _human_fail(
                f"I cannot read a scaffold manifest in "
                f"{args.dir} ({exc}). Nothing was promoted.",
                "pass --dir <folder written by mcp scaffold>")
        try:
            manifest = mcp_promote(
                args.dir, promoted_by=args.by,
                provenance=mint_human_stamp(
                    "mcp_scaffold",
                    target=f"scaffold:{_manifest.get('name')}",
                    payload={
                        "action": "promote_scaffold",
                        "name": _manifest.get("name"),
                        "manifest_sha256":
                            args.manifest_sha256,
                        "promoted_by": args.by},
                    actor=args.by),
                expected_manifest_sha256=args.manifest_sha256)
        except Exception as exc:
            return _human_fail(
                f"promotion was refused: {exc}.",
                "check --manifest-sha256 matches the hash "
                "printed by mcp scaffold")
        say(json.dumps(manifest, indent=1))
        return 0
    if args.action == "call":
        return _cmd_mcp_call(args)
    return 2


def _cmd_mcp_call(args):
    """One MCP tools/call through the same card owner as chat.

    Mint-only by default: the card is printed and nothing
    runs. --approve is the human verdict typed in this
    terminal; it resolves exactly the card this command
    minted, once, through resolve_decision (digest-bound,
    single-use, receipt in Proof). The built-in evidence
    server is first-party read-only, so a first CLI call
    tests + pins it as this human act; custom servers must
    be reviewed, tested, scoped and enabled in Settings
    first and are never auto-pinned from the CLI.
    """
    try:
        arguments = json.loads(args.args)
    except ValueError:
        return _human_fail(
            "--args is not valid JSON; nothing was called.",
            "pass a JSON object, e.g. "
            "--args '{\"query\": \"...\"}'")
    if not isinstance(arguments, dict):
        return _human_fail(
            "--args must be a JSON object; nothing was "
            "called.",
            "pass a JSON object, e.g. "
            "--args '{\"query\": \"...\"}'")
    from mothership_app.app_server import (
        AppServerError, MotherShipApp)
    from mothership_app.mcp_registry import McpRegistryError
    from mothership_gateway.settings import SettingsError
    app = MotherShipApp(_app_home(args))
    try:
        try:
            card = app.mcp_call_card(
                args.server,
                {"tool": args.tool, "arguments": arguments})
        except McpRegistryError:
            if args.server != "mothership-evidence":
                raise
            # First-party read-only built-in: test + pin as
            # this explicit human CLI act, then mint once.
            app.mcp_test_server(args.server)
            app.mcp_toggle_server(
                args.server, {"enabled": True})
            card = app.mcp_call_card(
                args.server,
                {"tool": args.tool, "arguments": arguments})
        executed = False
        view = card
        if args.approve:
            view = app.resolve_decision(card["id"], "approve")
            executed = True
    except (McpRegistryError, AppServerError,
            SettingsError) as exc:
        return _human_fail(
            f"MCP call refused: {exc}. Nothing ran.",
            "check the server is registered, tested, "
            "enabled and the tool scope is on in Settings; "
            "built-in example: neugi-mothership mcp call "
            "--server mothership-evidence --tool "
            "mothership_verify_citation --args "
            "'{\"quote\": \"...\", \"source_ref\": \"x\", "
            "\"source_text\": \"...\"}' --approve")
    finally:
        app.close()
    if args.json:
        say(json.dumps({"executed": executed, "card": view},
                       indent=1, default=str))
    elif not executed:
        say(f"Approval card {view['id']} minted for MCP "
            f"tool {args.tool} on {args.server}; nothing "
            "ran. Re-run with --approve to run exactly "
            "this call once, or approve it in the app.")
        say(view.get("effect") or "")
    else:
        receipt = view.get("agent_result") or {}
        say(f"MCP tool {args.tool} on {args.server}: "
            f"outcome {view.get('outcome_state')}, "
            f"is_error={receipt.get('is_error')}, "
            "result is untrusted data.")
        if receipt.get("result_preview"):
            say(receipt["result_preview"][:2000])
        if receipt.get("result_truncated"):
            say("(result preview truncated; full size "
                f"{receipt.get('result_preview_chars')} "
                "chars, receipt in Proof)")
        if receipt.get("error"):
            say(f"Error: {receipt['error']}")
    return 0 if view.get("outcome_state") in (
        None, "pending", "succeeded") else 2


def cmd_wiring(args):
    """v0.5.9 real controlled wiring: loopback-proven, live held."""
    if args.action == "status":
        say("Wiring seams (v0.5.9):")
        say("  gateway receiver: loopback HTTP, signature verified")
        say("    over raw body before parse; no live channel connected")
        say("  connector runtime: quarantine-tested operations only,")
        say("    host allowlist, DNS-rebinding checked, redirects refused")
        say("  MCP OAuth 2.1 + PKCE: authorization-code flow, token")
        say("    store mode 0600; no live provider connected")
        say("Label for all three: loopback-proven; live held.")
        return 0
    if args.action == "gateway-serve":
        from mothership_gateway.gateway import (ChannelGateway,
                                             load_channel_secrets)
        from mothership_connectors import WebhookReceiver
        try:
            secrets = load_channel_secrets(args.secrets_file)
            allowlist = {}
            if args.allowlist_file:
                allowlist = json.loads(pathlib.Path(
                    args.allowlist_file).expanduser()
                    .read_text(encoding="utf-8"))
        except Exception as exc:
            return _human_fail(
                f"gateway did not start: {exc}.",
                "check --secrets-file (mode-0600 JSON "
                "{channel: secret}) and --allowlist-file")
        say("Gateway serve: no handler/transport is wired "
            "here: signed messages are verified and queued "
            "(queued_not_sent), nothing is answered or sent, "
            "and no live channel is connected.")
        gateway = ChannelGateway(organism_home(args), allowlist)
        receiver = WebhookReceiver(gateway, secrets,
                                   host="127.0.0.1",
                                   port=args.port)
        receiver.start()
        say(f"Webhook receiver on http://127.0.0.1:{receiver.port}"
            "/webhook/<channel> (loopback only; expose through "
            "your own TLS reverse proxy). Ctrl-C to stop.")
        # SIGTERM graceful like Ctrl-C: receiver.stop()
        # in the finally runs either way (lane B P2).
        from mothership_process import sigterm_graceful
        import threading as _threading
        _stop = _threading.Event()

        def _on_sigterm(signum=None):
            import signal as _signal
            os.write(1, (_signal.Signals(signum).name
                        if signum is not None else "SIGTERM")
                        .encode() + b" received; shutting "
                        b"down gracefully.\n")
            _stop.set()

        try:
            import time as _time
            deadline = (_time.time() + args.seconds
                        if args.seconds else None)
            with sigterm_graceful(_on_sigterm):
                while not _stop.is_set() and (
                        deadline is None
                        or _time.time() < deadline):
                    _time.sleep(0.2)
        except KeyboardInterrupt:
            pass
        finally:
            receiver.stop()
        return 0
    if args.action == "connector-call":
        from mothership_gateway.settings import ConnectorCatalog
        from mothership_connectors import ConnectorRuntime, RuntimeRefused
        catalog = ConnectorCatalog(organism_home(args))
        runtime = ConnectorRuntime(catalog)
        try:
            _params = json.loads(args.params or "{}")
            _query = json.loads(args.query or "{}")
            _body = json.loads(args.body) if args.body else None
        except ValueError as exc:
            return _human_fail(
                f"--params/--query/--body must be JSON: {exc}. "
                "Nothing was called.",
                'e.g. --params \'{"id": 1}\'')
        try:
            out = runtime.call(
                args.connector, args.operation,
                params=_params, query=_query, body=_body)
        except RuntimeRefused as exc:
            return _human_fail(str(exc),
                               "check the connector card in Settings")
        say(json.dumps(out, indent=1, default=str)[:8000])
        return 0
    if args.action in ("mcp-oauth-url", "mcp-oauth-complete"):
        # Audit v0.6.1 P2-14: the URL command used to exit with
        # the PKCE verifier/state only in memory, so the flow
        # could never be completed from the CLI. Pending state
        # now persists mode-0600 beside the token store and
        # mcp-oauth-complete finishes it in a fresh process.
        from mothership_connectors import (McpOAuthClient, OAuthError,
                                     TokenStore)
        store = TokenStore(organism_home(args) / "mcp-oauth.json")
        try:
            client = McpOAuthClient(args.issuer, args.client_id,
                                    args.redirect_uri, store,
                                    resource=args.resource)
            if args.action == "mcp-oauth-url":
                say(client.authorization_url())
                say("Open that URL, approve, then finish with: "
                    "wiring mcp-oauth-complete (same --issuer/"
                    "--client-id/--redirect-uri/--resource) "
                    "--code CODE --state STATE [--iss ISSUER]. "
                    "Pending state expires in 10 minutes; "
                    "tokens land in the mode-0600 store.")
            else:
                out = client.complete(args.code, args.state,
                                      iss=args.iss)
                say(f"Authorized. Token expires at "
                    f"{out['expires_at']:.0f}; refresh token: "
                    f"{'yes' if out['has_refresh_token'] else 'no'}"
                    ". Stored mode-0600, never printed.")
        except OAuthError as exc:
            return _human_fail(str(exc),
                               "restart with mcp-oauth-url")
        return 0
    return 2


def cmd_snap(args):
    """Snap reflex layer: advisory decisions, deterministic gates.

    Offline by default (deterministic fallback, no key). --live
    is advanced opt-in: SubQ Snap 1.3 with your own SUBQ_API_KEY
    or --key-file; a probability never authorizes anything.
    """
    _ensure_heavy_imports()
    if args.action == "status":
        say("Snap reflex layer (SubQ Snap 1.3, decision model):")
        say("  frugal routing, approval-risk scoring, contested "
            "recommendation,")
        say("  curiosity ranking, file selection, heartbeat triage")
        say("  deterministic floors: core roles/giant tasks stay "
            "on the Savant core brain; Kilo keyless helps "
            "only the multimodal sense);")
        say("  irreversible/spending/public always ask; contested "
            "stays contested")
        say("  offline fallback always available, no key; "
            "--live Snap is advanced opt-in with your own "
            "SUBQ_API_KEY")
        say("  CLI reflexes: route, risk, triage. Contested "
            "recommendation, curiosity ranking and file "
            "selection are library-only (no command yet).")
        say("Detail and measured numbers: docs/SNAP.md")
        return 0
    client = None
    if args.live:
        client = SnapClient(key_file=args.key_file)
        if not client.has_key:
            say("Snap live is advanced opt-in and no key was "
                "found (SUBQ_API_KEY or --key-file); using the "
                "deterministic fallback, which needs no key.")
            client = None
    if args.action == "route":
        result = route_task(client, args.kind, args.text or "",
                            role=args.role)
    elif args.action == "risk":
        # No approval policy is configured here, so nothing is
        # remembered and no stamp is minted: a scope-only
        # approvals stamp would bind no exact decision.
        result = approval_risk(
            client, args.text or "", provenance=None)
    elif args.action == "triage":
        result = heartbeat_triage(
            client, [{"name": "report", "state": args.text or ""}])
    else:
        return 2
    say(json.dumps(result, indent=1, default=str))
    return 0


def _read_text_arg(path, flag):
    """(text, None) or (None, exit_code) with a human error."""
    try:
        return pathlib.Path(path).expanduser().read_text(
            encoding="utf-8"), None
    except UnicodeDecodeError:
        say(f"Sorry: {flag} {path} is not UTF-8 "
            "text. Nothing was sent anywhere.")
        say(f"What to try: re-save the {flag} file "
            "as UTF-8.")
        return None, 2
    except OSError as exc:
        say(f"Sorry: I cannot read {flag} {path} "
            f"({exc.strerror or exc}). Nothing was sent "
            "anywhere.")
        say(f"What to try: check the {flag} path.")
        return None, 2



def _tui_card_views(home):
    """Pending GUI approval cards (oldest first) + history by id.

    Reads through a fresh MotherShipApp on the same home, so the
    TUI sees exactly the cards the GUI minted, in the GUI's own
    view shape. No decision store on disk = no cards, and
    nothing is created by looking. A corrupt store surfaces as
    an error string, never as an empty list pretending all is
    well. Returns (pending, history, error)."""
    if not (home / "decision-cards.json").is_file():
        return [], {}, None
    try:
        from mothership_app.app_server import MotherShipApp
        app = MotherShipApp(home)
        try:
            state = app.live_state()
        finally:
            app.close()
    except Exception as exc:
        return [], {}, f"approval cards unreadable: {exc}"
    if state.get("decision_store_error"):
        return [], {}, state["decision_store_error"]
    pending = sorted(state.get("decisions") or [],
                     key=lambda v: (v.get("created_at") or 0,
                                    v.get("id") or ""))
    history = {v["id"]: v
               for v in state.get("approval_history") or []}
    return pending, history, None


def _tui_resolve_card(home, card_id, approve):
    """Decide one GUI approval card from the TUI.

    Same store, same resolve_decision path the GUI uses,
    including its single-use 409: a card already decided on
    another surface is reported, never executed twice. A fresh
    app instance per decision means the card state is read from
    disk at decision time, not from a stale TUI snapshot.
    Returns (view, None) or (None, human note)."""
    from mothership_app.app_server import (AppServerError,
                                           MotherShipApp)
    app = MotherShipApp(home)
    try:
        view = app.resolve_decision(
            card_id, "approve" if approve else "reject")
    except AppServerError as exc:
        if getattr(exc, "status", None) == 409:
            return None, (f"Already decided elsewhere (409): "
                          f"{exc}. Nothing ran twice.")
        return None, f"Not decided: {exc}"
    except Exception as exc:
        return None, f"Not decided: {exc}"
    finally:
        app.close()
    return view, None


def _tui_browser_status(home):
    """Real browser provider status, the GUI's own discovery.

    BrowserController.provider_status is the same probe the
    drawer uses (CDP attach env, else local Chromium binary);
    experimental control is the saved GUI setting. Reading
    never creates the home or launches anything."""
    try:
        from mothership_app.browser_control import \
            BrowserController
        status = dict(BrowserController(home).provider_status())
    except Exception as exc:
        return {"available": False, "provider": None,
                "reason": f"browser provider probe failed: {exc}",
                "experimental_on": False}
    experimental = False
    if (home / "settings.json").is_file():
        try:
            from mothership_gateway.settings import SettingsStore
            experimental = bool(SettingsStore(home).get(
                "experimental_browser_control"))
        except Exception:
            experimental = False
    status["experimental_on"] = experimental
    return status


def cmd_massive(args):
    """Hybrid/TUI/browser on one core session (MotherShip).

    The queue, mode/model/effort and the linked chat session
    persist in the app home the GUI uses
    (composer-session.json); build items mint real GUI approval
    cards (frigate:agent-run) and y/n decides those same cards
    through resolve_decision; /run consumes a queued discuss
    item through the app chat transport. What has not run is
    never labelled running."""
    import shutil

    from mothership_core_session import (CoreError, CoreSession,
                                         Lane, SharedSessionStore,
                                         decision_card_summary,
                                         render_tui, status_label)
    # Home yang sama dengan GUI app (bukan home organisme
    # terpisah): antrean, kartu, sesi chat, dan settings semua
    # hidup di sana, jadi pindah permukaan tidak me-reset apa pun.
    home = _app_home(args)
    store = SharedSessionStore(home)
    shared = {"chat_session_id": None, "error": None,
              "restored": 0}
    session = None
    if args.command in ("tui", "hybrid"):
        try:
            doc = store.load()
        except CoreError as exc:
            # Fail-closed: file rusak tidak ditimpa; TUI jalan
            # in-memory dan berkata begitu, bukan diam-diam
            # mulai dari nol di atas data user.
            shared["error"] = str(exc)
            doc = None
        if doc is not None:
            try:
                session = CoreSession.restore_persistent(
                    doc["session"])
                shared["chat_session_id"] = \
                    doc.get("chat_session_id")
                shared["restored"] = len(session.items())
            except CoreError as exc:
                shared["error"] = str(exc)
                session = None
    if session is None:
        session = CoreSession(
            model=getattr(args, "model", None),
            effort=getattr(args, "effort", None) or "default",
            mode=getattr(args, "mode", None) or "hybrid")
        session.begin_turn(getattr(args, "scope", None)
                           or "interactive session")
    else:
        # Argumen eksplisit menang atas simpanan; tanpa argumen,
        # mode/model/effort kemarin terbaca kembali apa adanya.
        if getattr(args, "model", None):
            session.set_model(args.model)
        if getattr(args, "effort", None):
            session.set_effort(args.effort)
        if getattr(args, "mode", None):
            session.set_mode(args.mode)
        if getattr(args, "scope", None):
            session.begin_turn(args.scope)

    def _persist():
        """Simpan antrean+pilihan ke home bersama. Kegagalan
        dilaporkan sebagai catatan, tidak pernah crash dan
        tidak pernah diklaim tersimpan."""
        if shared["error"] or args.command not in ("tui", "hybrid"):
            return None
        try:
            store.save(session,
                       chat_session_id=shared["chat_session_id"])
        except Exception as exc:
            return f"queue not saved: {exc}"
        return None

    _org_cache = {"at": 0.0, "value": {}}

    def _organism_state():
        """Real organism facts for the rail/panel, read-only:
        kill switch, active memory count, stored sessions,
        evolution checkpoints. No home / no files = no facts
        (never invented, never creates directories). Cached:
        _state() runs on every keystroke draw."""
        import time as _time
        now = _time.monotonic()
        if now - _org_cache["at"] < 2.0:
            return _org_cache["value"]
        facts = {}
        try:
            if home.is_dir():
                from mothership_organism.evolution import \
                    OrganismKillSwitch
                org = {"engaged": bool(
                    OrganismKillSwitch(home).status()["engaged"])}
                db = home / "memory.db"
                if db.is_file() and not db.is_symlink():
                    import sqlite3
                    con = sqlite3.connect(
                        f"file:{db}?mode=ro", uri=True)
                    try:
                        org["memory"] = con.execute(
                            "SELECT COUNT(*) FROM memories "
                            "WHERE status='active'").fetchone()[0]
                    finally:
                        con.close()
                ses = home / "sessions"
                if ses.is_dir():
                    org["sessions"] = sum(
                        1 for d in ses.iterdir()
                        if d.is_dir() and not d.is_symlink())
                # Sesi chat GUI (session resume) dihitung dari
                # store yang sama dengan GUI, bukan ditebak.
                chat_file = home / "chat-sessions.json"
                if chat_file.is_file() \
                        and not chat_file.is_symlink():
                    try:
                        doc = json.loads(chat_file.read_text(
                            encoding="utf-8"))
                        rows = doc.get("sessions") \
                            if isinstance(doc, dict) else None
                        if isinstance(rows, list):
                            org["chat_sessions"] = len(rows)
                    except (OSError, ValueError):
                        pass
                facts["organism"] = org
                checkpoint = {}
                # Project checkpoint: timeline shadow-git per
                # proyek di home/checkpoints/proj_*.
                proj = home / "checkpoints"
                if proj.is_dir():
                    count = sum(
                        1 for d in proj.iterdir()
                        if d.is_dir() and not d.is_symlink()
                        and d.name.startswith("proj_"))
                    if count:
                        checkpoint["project_count"] = count
                # Evolution checkpoint: gerbang evolusi organism.
                ck = home / "evolution" / "checkpoints"
                if ck.is_dir():
                    dirs = [d for d in ck.iterdir()
                            if d.is_dir() and not d.is_symlink()]
                    if dirs:
                        checkpoint["count"] = len(dirs)
                        checkpoint["latest"] = max(
                            d.stat().st_mtime for d in dirs)
                if checkpoint:
                    facts["checkpoint"] = checkpoint
        except Exception:
            facts = {}  # panel stays silent, TUI never crashes
        _org_cache.update(at=now, value=facts)
        return facts

    _card_cache = {"key": None, "pending": [], "history": {},
                   "error": None}
    _browser_cache = {"at": 0.0, "value": None}

    def _gui_cards():
        """Kartu persetujuan GUI pending, cache per mtime store.

        Sekalian menyinkronkan item build tertaut yang kartunya
        sudah diputuskan di permukaan lain, supaya antrean TUI
        tidak menampilkan QUEUED untuk pekerjaan yang sudah
        diputus GUI."""
        path = home / "decision-cards.json"
        try:
            stat = path.stat()
            key = (stat.st_mtime_ns, stat.st_size)
        except OSError:
            key = None
        if key == _card_cache["key"]:
            return _card_cache["pending"], _card_cache["error"]
        pending, history, error = _tui_card_views(home)
        _card_cache.update(key=key, pending=pending,
                           history=history, error=error)
        if not error:
            changed = False
            for item in session.items():
                card_id = item.provenance.get("decision_id")
                view = history.get(card_id) if card_id else None
                if view and view.get("status") != "pending":
                    before = item.status
                    session.sync_decision(
                        item.item_id, view["status"],
                        reply=_card_outcome_reply(view),
                        executed=_card_executed(view))
                    changed = changed or item.status is not before
            if changed:
                _persist()
        return pending, error

    def _browser_state():
        import time as _time
        now = _time.monotonic()
        if _browser_cache["value"] is None \
                or now - _browser_cache["at"] >= 5.0:
            _browser_cache.update(
                at=now, value=_tui_browser_status(home))
        return _browser_cache["value"]

    def _state():
        state = session.state()
        state["version"] = __version__
        state.update(_organism_state())
        # Browser: provider nyata GUI, bukan hardcode mati.
        state["browser"] = _browser_state()
        # Approval surface = kartu GUI yang sama. Kartu lokal
        # core hanya tampil bila tidak ada kartu GUI pending
        # (mis. mint gagal), dan dilabeli lokal di _decide.
        pending, card_error = _gui_cards()
        if pending:
            state["approval_pending"] = [{
                "summary": decision_card_summary(view)[0],
                "detail_lines": decision_card_summary(view)[1:],
                "decision_id": view["id"],
            } for view in pending]
        state["card_error"] = card_error
        return state

    def _approval_pending_count():
        pending, _error = _gui_cards()
        return len(pending) if pending else len(
            session.approval_pending())

    def _queued_note(item):
        # Label mengikuti lane/status item yang benar-benar dibuat,
        # bukan mode yang diasumsikan: item build tidak pernah
        # disebut read-only, dan QUEUED tidak pernah disebut jalan.
        label = status_label(item.status)
        if item.lane is Lane.BUILD:
            return (f"[{label}] build item queued for approval "
                    f"(not running, nothing executed)")
        return (f"[{label}] discuss item queued (read-only lane, "
                f"not running yet: /run sends it through the "
                f"app chat transport)")

    # Scope kartu yang resolve-nya benar-benar menjalankan efek
    # di jalur GUI; scope lain hanya mencatat persetujuan.
    _EXECUTING_SCOPES = ("workspace:file-write",
                         "browser:external", "mcp:tool-call",
                         "computer:desktop",
                         "workspace:checkpoint-restore",
                         "frigate:agent-run")

    def _card_executed(view):
        return view.get("status") in ("approved", "consumed") \
            and view.get("scope") in _EXECUTING_SCOPES

    def _card_outcome_reply(view):
        """Hasil jujur satu kartu untuk reply item tertaut."""
        result = view.get("agent_result") or {}
        if view.get("status") in ("rejected", "expired"):
            return (f"Approval card {view['status']}; "
                    "nothing ran.")
        if result.get("answer"):
            return str(result["answer"])
        if result.get("detail"):
            return str(result["detail"])
        if result.get("error"):
            return str(result["error"])
        if view.get("scope") in _EXECUTING_SCOPES:
            return (f"Card {view.get('status')}, outcome "
                    f"{view.get('outcome_state')}; see Proof "
                    "in the GUI for evidence.")
        return ("Approval recorded on this machine only; no "
                "live action was executed.")

    if args.command == "tui":
        from mothership_core_session import (
            TUI_COMMANDS, TuiEditor, TuiInputDecoder, next_mode,
            render_tui_prompt, tui_left_width)
        ansi = bool(getattr(sys.stdout, "isatty", lambda: False)()) \
            and not os.environ.get("NO_COLOR")
        interactive = ansi and bool(
            getattr(sys.stdin, "isatty", lambda: False)()) \
            and not getattr(args, "_tui_line_mode", False)
        notices: list[str] = []
        view = {"from": 0}

        def _note(text):
            notices.append(text)
            del notices[:-8]

        def _save():
            error = _persist()
            if error:
                _note(error)

        if shared["error"]:
            _note("Shared session store unreadable, left "
                  f"untouched; this TUI is in-memory only: "
                  f"{shared['error']}")
        elif shared["restored"]:
            queued = sum(
                1 for i in session.items()
                if status_label(i.status) == "QUEUED")
            _note(f"Restored shared queue: "
                  f"{shared['restored']} item(s), {queued} "
                  "queued. /queue lists them, /run sends the "
                  "oldest discuss item.")

        def _decide(approve):
            """Putus kartu tertua: kartu GUI dulu (store yang
            sama, jalur resolve yang sama, 409 bila sudah
            diputus permukaan lain), kartu lokal core hanya
            bila tidak ada kartu GUI pending."""
            pending, card_error = _gui_cards()
            if card_error:
                _note(card_error)
                return
            if pending:
                card = pending[0]
                view, error = _tui_resolve_card(
                    home, card["id"], approve)
                _card_cache["key"] = None  # paksa baca ulang
                if error:
                    _note(error)
                    _gui_cards()  # sinkronkan item tertaut
                    return
                for item in session.items():
                    if item.provenance.get("decision_id") \
                            == card["id"]:
                        session.sync_decision(
                            item.item_id, view["status"],
                            reply=_card_outcome_reply(view),
                            executed=_card_executed(view))
                _save()
                if not approve:
                    _note("Rejected. Nothing ran.")
                elif _card_executed(view):
                    _note("Approved. The GUI card path ran and "
                          "recorded this outcome: "
                          + _card_outcome_reply(view))
                else:
                    _note("Approved. Recorded on this machine "
                          "only; no live action was executed, "
                          "waiting for an executor.")
                return
            local = session.approval_pending()
            if not local:
                _note("No approval pending.")
                return
            try:
                if approve:
                    session.approve(local[0].approval_id)
                else:
                    session.reject(local[0].approval_id)
            except CoreError as exc:
                _note(f"Not decided: {exc}")
            else:
                _save()
                _note("Approved locally (no GUI card for this "
                      "item). Waiting for the executor; "
                      "nothing ran yet." if approve else
                      "Rejected locally. Nothing ran.")

        def _mint_build_card(item):
            """Item build -> kartu frigate:agent-run GUI nyata.

            Approving kartu itu menjalankan satu panggilan
            model terbatas pada kunci user sendiri lewat jalur
            resolve GUI; tanpa kunci terhubung tidak ada model
            yang dipanggil dan kartu berkata begitu. Teks
            melebihi batas detail kartu tidak dipotong diam-
            diam: item tetap antre lokal dan alasannya disebut."""
            if len(item.text) > 400:
                _note("Build text is over the 400-char approval "
                      "card limit; queued locally only, no GUI "
                      "card minted. Shorten it or use GUI chat.")
                return
            try:
                from mothership_app.app_server import \
                    MotherShipApp
                app = MotherShipApp(home)
                try:
                    card = app.create_decision(
                        "Frigate agent run: "
                        + " ".join(item.text.split())[:90],
                        item.text, "frigate:agent-run")
                finally:
                    app.close()
            except Exception as exc:
                _note(f"GUI approval card not minted ({exc}); "
                      "item queued locally only.")
                return
            session.link_decision(item.item_id, card["id"])
            _card_cache["key"] = None

        def _run_next():
            """Konsumsi item discuss tertua lewat transport chat
            aplikasi yang sama dengan GUI, ke sesi chat bersama
            yang sama (session resume). Mode dummy berarti
            tidak ada model yang jalan dan catatan berkata
            begitu; mode live/byok/local menyebut modenya."""
            queued = [i for i in session.items()
                      if i.lane is Lane.DISCUSS
                      and status_label(i.status) == "QUEUED"]
            if not queued:
                build = [i for i in session.items()
                         if i.lane is Lane.BUILD
                         and status_label(i.status) == "QUEUED"]
                _note("No queued discuss item to run."
                      + (" Build items run only through their "
                         "approval card: y approve, n reject."
                         if build else ""))
                return
            item = queued[0]
            try:
                from mothership_app.app_server import \
                    MotherShipApp
                from mothership_app.chat_transport import \
                    COMPOSER_MODELS
                app = MotherShipApp(home)
                try:
                    session_id = shared["chat_session_id"]
                    if session_id:
                        try:
                            app.chat_session_get(session_id)
                        except Exception:
                            session_id = None
                    if not session_id:
                        created = app.chat_session_create({})
                        session_id = created["id"]
                        shared["chat_session_id"] = session_id
                    body = {
                        "message": item.text,
                        "session_id": session_id,
                        "request_id": item.idempotency_key[:128],
                        "composer_mode": session.mode.value,
                        "effort": session.effort.value,
                        "model": session.model
                        if session.model in COMPOSER_MODELS
                        else "",
                    }
                    reply_parts = []
                    done = {}
                    error_text = None
                    for event in app.chat_events(body):
                        kind = event.get("type")
                        if kind == "token":
                            reply_parts.append(
                                str(event.get("text") or ""))
                        elif kind == "done":
                            done = event
                        elif kind == "error":
                            error_text = str(
                                event.get("message")
                                or event.get("error")
                                or "chat transport error")
                finally:
                    app.close()
            except Exception as exc:
                _note(f"Not run: {exc}. Item stays queued.")
                return
            reply = "".join(reply_parts).strip()
            if error_text or not reply:
                _note("Not run: "
                      + (error_text or "empty reply")
                      + ". Item stays queued.")
                _save()
                return
            session.complete(item.item_id, reply=reply)
            _save()
            mode = done.get("mode") or "unknown"
            if mode == "dummy":
                _note("Ran through the app chat transport in "
                      "dummy mode: no model ran, nothing was "
                      "spent. Connect a brain in the GUI for a "
                      "real answer.")
            elif mode == "mock":
                _note("Ran through a MOCK chat transport (test "
                      "double): no real model, no tokens.")
            else:
                _note(f"Ran through the app chat transport "
                      f"(mode {mode}); reply saved to the "
                      "shared chat session.")

        def _handle(text, direct=False):
            """One submitted line. Returns True to quit."""
            text = text.strip()
            if not text:
                return False
            if text in ("q", "quit", "exit"):
                return True
            if text.startswith("/") and not direct:
                parts = text.split(None, 1)
                cmd = parts[0].lower()
                arg = parts[1].strip() if len(parts) > 1 else ""
                if cmd in ("/quit", "/exit"):
                    return True
                if cmd == "/help":
                    # Keys live in the footer; on a narrow screen
                    # help must not repeat them (40-col audit).
                    if _size()[0] >= 56:
                        _note("Keys: enter send · ctrl+enter "
                              "build · alt+enter newline · "
                              "shift+tab mode · ↑↓ history · "
                              "tab complete · ctrl+c quit"
                              if interactive else
                              "enter send · /build <text> queue "
                              "build · /help · q quit")
                    known = {name for name, _ in TUI_COMMANDS}
                    grouped = set()
                    for label, names in (
                            ("Session", ("/mode", "/model",
                                         "/effort", "/status")),
                            ("Work", ("/build", "/run",
                                      "/approve", "/reject",
                                      "/queue", "/history")),
                            ("Panel", ("/browser", "/organism",
                                       "/memory", "/checkpoint",
                                       "/activity", "/modules")),
                            ("View", ("/clear", "/help", "/quit"))):
                        shown = [n for n in names if n in known]
                        grouped.update(shown)
                        if shown:
                            _note(f"{label}: " + " ".join(shown))
                    leftover = [n for n, _ in TUI_COMMANDS
                                if n not in grouped]
                    if leftover:
                        _note("More: " + " ".join(leftover))
                    return False
                if cmd == "/mode":
                    if arg:
                        try:
                            session.set_mode(arg)
                        except CoreError as exc:
                            _note(str(exc))
                            return False
                        _save()
                    _note(f"mode {session.mode.value} "
                          "(hybrid plan discuss build, saved "
                          "in the shared home)")
                    return False
                if cmd == "/model":
                    if arg:
                        try:
                            session.set_model(arg)
                        except CoreError as exc:
                            _note(str(exc))
                            return False
                        _save()
                    _note(f"model {session.model or 'no model yet'}"
                          " (saved in the shared home)")
                    return False
                if cmd == "/effort":
                    if arg:
                        try:
                            session.set_effort(arg)
                        except CoreError as exc:
                            _note(str(exc))
                            return False
                        _save()
                    _note(f"effort {session.effort.value} "
                          "(saved in the shared home)")
                    return False
                if cmd == "/run":
                    _run_next()
                    return False
                if cmd == "/approve":
                    _decide(True)
                    return False
                if cmd == "/reject":
                    _decide(False)
                    return False
                if cmd == "/status":
                    items = session.items()
                    queued = sum(1 for i in items
                                 if status_label(i.status) == "QUEUED")
                    _note(f"{session.mode.value} · "
                          f"{session.model or 'no model yet'} · "
                          f"effort {session.effort.value} · "
                          f"{queued} queued · "
                          f"{_approval_pending_count()} "
                          "approval pending · queue saved in "
                          "the shared home")
                    return False
                if cmd == "/queue":
                    items = [i for i in session.items()
                             if status_label(i.status) == "QUEUED"]
                    if not items:
                        _note("○ queue empty")
                    pending_ids = {
                        v["id"] for v in _gui_cards()[0]}
                    for i in items[-6:]:
                        # Label from the card's real pending
                        # state, not mere linkage (X2).
                        link = (" · GUI approval card pending"
                                if i.provenance.get("decision_id")
                                in pending_ids else "")
                        _note(f"○ {i.lane.value} · {i.text}{link}")
                    return False
                if cmd == "/history":
                    items = session.items()
                    if not items:
                        _note("◇ no items yet this session")
                    for i in items[-6:]:
                        _note(f"{status_label(i.status).lower()}"
                              f" {i.lane.value} · {i.text}")
                    org = _organism_state().get("organism") or {}
                    if org.get("chat_sessions"):
                        _note(f"▦ {org['chat_sessions']} saved "
                              "chat sessions · session resume "
                              "in the GUI session list")
                    if org.get("sessions"):
                        _note(f"▦ {org['sessions']} stored "
                              "organism sessions · resume: "
                              "neugi-mothership session list")
                    return False
                if cmd == "/activity":
                    items = session.items()
                    queued = sum(
                        1 for i in items
                        if status_label(i.status) == "QUEUED")
                    pending, card_error = _gui_cards()
                    org = _organism_state().get(
                        "organism") or {}
                    _note(
                        f"● {queued} queued · "
                        f"{len(pending)} approval pending · "
                        + ("helper stopped (kill switch)"
                           if org.get("engaged") else
                           "helper alive" if org else
                           "no helper home yet"))
                    if card_error:
                        _note(f"⊘ {card_error}")
                    import time as _time
                    for view in pending[-6:]:
                        lines = decision_card_summary(view)
                        expires = view.get("expires_at")
                        expiry = ""
                        if isinstance(expires, (int, float)):
                            left = max(0, int(
                                expires - _time.time()))
                            expiry = (
                                f" · expires in "
                                f"{left // 60}:{left % 60:02d}")
                        _note(f"○ {lines[0] if lines else 'Approval'}"
                              f"{expiry} · /approve /reject")
                    if not pending and not queued:
                        _note("○ nothing waiting")
                    return False
                if cmd == "/modules":
                    try:
                        from mothership_app.module_gate import (
                            ModuleGate)
                        status = ModuleGate(home).status()
                    except Exception as exc:
                        _note(f"⊘ custom apps unreadable: {exc}")
                        return False
                    mods = status.get("modules") or []
                    if not mods:
                        _note("○ no custom apps installed · "
                              "install + consent in the GUI")
                    for mod in mods[-8:]:
                        outcomes = mod.get("outcomes") or {}
                        _note(
                            f"▦ {mod.get('label')} "
                            f"v{mod.get('version')} · "
                            f"{outcomes.get('success', 0)} ok / "
                            f"{outcomes.get('failure', 0)} failed"
                            " · panel + consent in the GUI")
                    lessons = status.get("lessons") or []
                    if lessons:
                        _note(f"◇ {len(lessons)} lesson "
                              "candidate(s) · promote in GUI")
                    return False
                if cmd == "/browser":
                    status = _browser_state()
                    if status.get("available"):
                        _note(
                            "● browser provider ready · "
                            f"{status.get('provider')} "
                            f"({status.get('browser') or 'local'})"
                            " · the GUI drawer drives it"
                            + (" · experimental control ON"
                               if status.get("experimental_on")
                               else " · experimental control "
                                    "OFF in GUI Settings")
                            + " · external actions need an "
                              "approval card · the TUI itself "
                              "does not drive pages")
                    else:
                        _note("○ browser off · "
                              + str(status.get("reason")
                                    or "no provider found")
                              + " · nothing can run")
                    return False
                if cmd in ("/organism", "/memory", "/checkpoint"):
                    facts = _organism_state()
                    org = facts.get("organism")
                    if cmd == "/checkpoint":
                        # Tiga sistem, tiga nama manusia yang
                        # tidak bertabrakan (checkpoint_systems).
                        ck = facts.get("checkpoint") or {}
                        if ck.get("project_count"):
                            _note(
                                f"⚑ {ck['project_count']} "
                                "project checkpoint timeline(s) "
                                "on disk · rewind in the GUI, "
                                "restore needs an approval card")
                        else:
                            _note("⚑ no project checkpoints on "
                                  "disk yet · snapshot from the "
                                  "GUI checkpoint panel")
                        if ck.get("count"):
                            import datetime
                            when = datetime.datetime.fromtimestamp(
                                ck["latest"]).strftime("%Y-%m-%d")
                            _note(f"⚑ {ck['count']} evolution "
                                  "checkpoint"
                                  + ("s" if ck["count"] != 1
                                     else "")
                                  + f" · latest {when} "
                                  "· rollback stays in the "
                                  "evolution gate, not the TUI")
                        else:
                            _note("⚑ no evolution checkpoints "
                                  "on disk yet")
                        org_now = org or {}
                        _note(
                            f"▦ {org_now.get('chat_sessions', 0)} "
                            "saved chat sessions · session "
                            "resume continues a conversation, "
                            "it is not a file checkpoint")
                        return False
                    if not org:
                        _note("○ no organism home yet · "
                              "memory/organism start with the "
                              "GUI or evolve commands")
                        return False
                    if cmd == "/memory":
                        if "memory" in org:
                            _note(f"▤ {org['memory']} active "
                                  "memories · browse: "
                                  "neugi-mothership memory list")
                        else:
                            _note("▤ no memory store yet")
                        return False
                    _note(("⊘ organism stopped (kill switch)"
                           if org["engaged"] else
                           "● organism alive")
                          + (f" · ▤ {org['memory']} memories"
                             if "memory" in org else "")
                          + (f" · ▦ {org['sessions']} sessions"
                             if org.get("sessions") else ""))
                    return False
                if cmd == "/clear":
                    view["from"] = len(session.items())
                    notices.clear()
                    return False
                if cmd != "/build":
                    _note(f"Unknown command {cmd}. /help lists them.")
                    return False
                if not arg:
                    _note("Usage: /build <what to build>")
                    return False
                text, direct = arg, True
            try:
                item = session.submit(text, direct=direct)
            except CoreError as exc:
                _note(f"Not queued: {exc}")
                return False
            if item.lane is Lane.BUILD:
                _mint_build_card(item)
            _save()
            return False

        def _size():
            size = shutil.get_terminal_size((80, 24))
            return max(24, size.columns), max(10, size.lines)

        if getattr(args, "once", False):
            width, height = _size()
            lines, _row, _col = render_tui_prompt(
                "", 0, tui_left_width(width), ansi=ansi,
                mode=session.mode.value,
                placeholder="Type a message, or / for commands")
            sys.stdout.write(render_tui(
                _state(), width=width, height=height, ansi=ansi,
                interactive=interactive, notices=notices,
                prompt_lines=lines))
            return 0

        if not interactive:
            # Pipe / file / NO_COLOR: calm line mode, no ANSI,
            # no redraw stack. Same commands, same honesty.
            width, height = _size()
            sys.stdout.write(render_tui(
                _state(), width=width, height=height, ansi=False,
                notices=notices, view_from=view["from"],
                rail=False))  # pipe: plain transcript, no rail
            notices.clear()  # sudah tampil di render awal
            try:
                while True:
                    sys.stdout.write("❯ ")
                    sys.stdout.flush()
                    line = sys.stdin.readline()
                    if not line:
                        break
                    before = {i.item_id: (i.status, i.reply)
                              for i in session.items()}
                    pending_before = _approval_pending_count()
                    if _handle(line):
                        break
                    width, height = _size()
                    state = _state()
                    # Item baru DAN item lama yang berubah
                    # (reply /run, verdict kartu) tampil; sisanya
                    # tidak diulang.
                    state["items"] = [
                        i for i in state["items"]
                        if before.get(i["item_id"]) is None
                        or before[i["item_id"]][0].value
                        != i["status"]
                        or before[i["item_id"]][1] != i["reply"]]
                    if _approval_pending_count() <= pending_before:
                        state["approval_pending"] = []
                    out = render_tui(
                        state, width=width, height=height,
                        ansi=False, notices=notices,
                        view_from=0, rail=False)
                    # Only the new transcript + notices, not the
                    # whole welcome screen again.
                    body = out.split("\n\n", 1)[-1]
                    body_lines = body.rstrip("\n").split("\n")
                    if len(body_lines) >= 2:
                        body_lines = body_lines[:-2]  # footer once
                    if any(line.strip() for line in body_lines):
                        sys.stdout.write(
                            "\n".join(body_lines).rstrip() + "\n")
                    notices.clear()
            except KeyboardInterrupt:
                sys.stdout.write("\n")
            return 0

        # Interactive: raw terminal, alternate screen, prompt
        # pinned under the transcript. Resize is read on every
        # draw; SIGWINCH just wakes the read.
        import select
        try:
            import termios
            import tty
        except ImportError:  # Windows: line mode stays honest
            args._tui_line_mode = True
            return cmd_massive(args)
        editor = TuiEditor()
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        out = sys.stdout

        drawn_size = [None]
        prev_lines = [None]  # diff redraw: repaint changed rows

        def _draw(force=False):
            width, height = _size()
            resized = (width, height) != drawn_size[0]
            drawn_size[0] = (width, height)
            prompt, row, col = render_tui_prompt(
                editor.buffer, editor.cursor, tui_left_width(width),
                ansi=True, mode=session.mode.value,
                menu_at=editor.menu_at,
                placeholder="Type a message, or / for commands")
            screen = render_tui(
                _state(), width=width, height=height, ansi=True,
                interactive=True, notices=notices,
                view_from=view["from"], prompt_lines=prompt)
            lines = screen.rstrip("\n").split("\n")
            prev = prev_lines[0]
            if force or resized or prev is None:
                frame = "\x1b[H" + "\r\n".join(
                    line + "\x1b[K" for line in lines) + "\x1b[J"
            else:
                parts = []
                for at, line in enumerate(lines):
                    if at >= len(prev) or prev[at] != line:
                        parts.append(
                            f"\x1b[{at + 1};1H{line}\x1b[K")
                if len(prev) > len(lines):
                    parts.append(f"\x1b[{len(lines) + 1};1H\x1b[J")
                frame = "".join(parts)
            prev_lines[0] = lines
            cursor_row = len(lines) - len(prompt) + row + 1
            frame += f"\x1b[{cursor_row};{col + 1}H"
            out.write(frame)
            out.flush()

        try:
            tty.setraw(fd)
            out.write("\x1b[?1049h\x1b[?2004h\x1b[H\x1b[2J")
            _draw()
            _decoder = TuiInputDecoder()
            while True:
                ready, _, _ = select.select([fd], [], [], 0.5)
                if not ready:
                    _events = _decoder.flush()
                    if not _events:
                        if _size() != drawn_size[0]:
                            _draw()  # resize only; idle still
                        continue
                else:
                    data = os.read(fd, 65536)
                    if not data:
                        break
                    _events = _decoder.feed(data)
                quit_now = False
                for event in _events:
                    if _approval_pending_count() \
                            and not editor.buffer and \
                            event.kind == "text" and \
                            event.text in ("y", "n"):
                        _decide(event.text == "y")
                        continue
                    action = editor.handle(event)
                    if action == "quit":
                        quit_now = True
                    elif action == "cycle_mode":
                        session.set_mode(next_mode(session.mode.value))
                        _save()
                        _note(f"mode {session.mode.value}")
                    elif action == "clear_screen":
                        out.write("\x1b[H\x1b[2J")
                        prev_lines[0] = None
                    elif action == "menu_accept":
                        editor.accept_menu()
                    elif action in ("submit", "submit_direct"):
                        text = editor.take()
                        if _handle(text,
                                   direct=action == "submit_direct"):
                            quit_now = True
                    if quit_now:
                        break
                if quit_now:
                    break
                _draw()
        except KeyboardInterrupt:
            pass
        finally:
            out.write("\x1b[?2004l\x1b[?1049l")
            out.flush()
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
        return 0
    if args.command == "hybrid":
        if getattr(args, "discuss", None):
            try:
                item = session.submit(args.discuss)
            except CoreError as exc:
                return _human_fail(str(exc),
                                   "check --mode and retry")
            error = _persist()
            say(json.dumps({
                "lane": item.lane.value,
                "mode": session.mode.value,
                "status": status_label(item.status),
                "running": False,
                "approval_required": item.lane is Lane.BUILD,
                "scope_hash": session.scope_hash,
                "write_tools": item.lane is Lane.BUILD,
                "saved": error is None,
                "save_error": error,
                "version": __version__}, indent=2))
            return 0
        say(json.dumps(_state(), indent=2, default=str))
        return 0
    if args.command == "browser":
        # Gate-first browser use: the proposal is recorded and
        # labelled with the real provider status the GUI drawer
        # uses. This CLI gate does not drive pages itself;
        # approval is still required before the drawer may act
        # on an external action.
        try:
            proposal = session.browser_propose(
                getattr(args, "action", "navigate"), args.url)
        except Exception as exc:
            return _human_fail(str(exc),
                               "use an https URL on an allowed origin")
        status = _tui_browser_status(home)
        say(json.dumps({
            "proposal": str(proposal),
            "provider": status.get("provider") or "unavailable",
            "available": bool(status.get("available")),
            "experimental_on": bool(
                status.get("experimental_on")),
            "executed": False,
            "note": ("gate recorded; the GUI drawer drives "
                     "the real browser, this CLI does not"
                     if status.get("available") else
                     "gate recorded; no browser provider "
                     "found on this machine: "
                     + str(status.get("reason") or ""))},
            indent=2))
        return 0
    return 2

def cmd_models(args):
    """Model selector: fetch the provider model list with the
    user's own key (keyless providers need none), then switch
    per run with `fix --model NAME`."""
    _consent = _apply_fake_ip_consent(args)
    if _consent is not None:
        return _consent
    _ensure_heavy_imports()
    provider = args.provider
    key = None
    if provider == "savant":
        key = read_key(args)
        if not key:
            say("Sorry, listing Savant models needs your own "
                "key (SUBQ_API_KEY or a mode-600 --key-file). "
                "Nothing was called.")
            return 2
    elif provider == "nim":
        key = os.environ.get("NVIDIA_API_KEY", "").strip() \
            or None
        if not key:
            say("Sorry, listing NIM models needs your own "
                "NVIDIA_API_KEY. Nothing was called.")
            return 2
    try:
        models = fetch_models(provider, key)
    except (RuntimeError, ValueError) as exc:
        say(f"Sorry: {exc}")
        return 2
    say(f"{provider} models ({len(models)}):")
    for name in models:
        say(f"  {name}")
    say("Switch per run: neugi-mothership fix --model NAME "
        "(effort: --effort default|low|high|max).")
    return 0


def cmd_route(args):
    """Explain a routing decision without calling any model."""
    _ensure_heavy_imports()
    cfg = routing_config(args)
    text = args.text or ""
    if args.file:
        text, _err = _read_text_arg(args.file, "--file")
        if _err is not None:
            return _err
    decision = route_decide(args.kind, len(text), config=cfg,
                            role=args.role,
                            long_horizon=args.long_horizon)
    say(json.dumps(decision, indent=1))
    if decision.get("tier") == "core":
        say("This task stays whole on the core brain "
            f"({decision['provider']}"
            + (", keyless, no setup" if decision.get("keyless")
               else ", your own key")
            + ") in one giant context. It will not be split "
              "or truncated to fit a small model.")
    else:
        say("This small read-only helper task may run on the "
            f"{decision['provider']} small provider"
            + (" (keyless, no setup)" if decision.get("keyless")
               else " (your own key)")
            + ". Run it with `neugi-mothership assist`.")
    _mp, _mp_err = _setting(args, "model_provider",
                            "SubQ Savant")
    if _mp_err is None and _mp == "Kilo keyless (no key)" \
            and not getattr(args, "routing_config", None):
        say("Note: settings model_provider is Kilo keyless "
            "(explicit opt-in live brain kilo-auto/free, "
            "no key); a default live fix/assist run uses "
            "Kilo, not Savant. This route check called "
            "no model.")
    elif _mp_err is None and _mp != "SubQ Savant" \
            and not getattr(args, "routing_config", None):
        say(f"Note: settings model_provider is {_mp!r} (not "
            "wired yet), so a default live fix/assist run "
            "would refuse rather than silently use Savant. "
            "This route check called no model.")
    return 0


def cmd_assist(args):
    """Run one small read-only helper task through the router."""
    _consent = _apply_fake_ip_consent(args)
    if _consent is not None:
        return _consent
    _ensure_heavy_imports()
    cfg = routing_config(args)
    meter = make_meter(cfg)
    cache = ContentCache(efficiency_home(args) / "cache")
    text = args.text
    if args.file:
        text, _err = _read_text_arg(args.file, "--file")
        if _err is not None:
            return _err
    if not getattr(args, "routing_config", None):
        _gate = _model_provider_gate(
            args, live=not args.dry_run)
        if _gate is not None:
            return _gate
    if not args.dry_run:
        _snap_key = os.environ.get("SUBQ_API_KEY", "").strip()
        _snap_client = SnapClient(api_key=_snap_key) \
            if _snap_key else None
        cfg, _snap_info = snap_route_decision(
            args.kind, text or "", cfg, client=_snap_client)
        say("Snap routing: "
            + ("consulted, " if _snap_info["snap_consulted"]
               else "deterministic floor, ")
            + f"{args.kind} -> "
              f"{_snap_info['decision']['provider']}.")
    try:
        record = run_small_task(
            args.kind, text=text, source=args.source,
            quote=args.quote, config=cfg, cache=cache, meter=meter,
            live=not args.dry_run)
    except SmallTaskRefused as exc:
        say(str(exc))
        return 2
    except BudgetExceeded as exc:
        say(str(exc))
        return 2
    except ProviderError as exc:
        # Turn 3 P1-5: structured error, no raw traceback, the
        # retryable flag and phase are data the caller can act
        # on; the transient retry already happened inside.
        say(json.dumps({"error": exc.structured}, indent=1))
        say("What to try: "
            + ("run assist again (the failure looks "
               "transient), or use --dry-run to check routing "
               "offline." if exc.structured["retryable"] else
               "fix the provider/key configuration, or use "
               "--dry-run to check routing offline."))
        return 2
    except RuntimeError as exc:
        say(f"Sorry: {exc}")
        say("The core brain is SubQ Savant + Snap reflex "
            "(live runs need your own key); Kilo keyless "
            "helps only the multimodal sense layer.")
        return 2
    except Exception as exc:  # never a raw traceback to the user
        say(json.dumps({"error": {
            "type": "urn:mothership:assist-error",
            "title": "Assist failed",
            "status": 500,
            "detail": f"{type(exc).__name__}: {exc}",
            "retryable": False, "phase": "assist",
            "attempts": 1}}, indent=1))
        return 2
    decision = record["decision"]
    say(f"Routing: {args.kind} -> {decision['provider']} "
        f"({decision['reason']}).")
    if record.get("answer") is not None:
        say(f"Answer (gate {'passed' if record['gate_ok'] else 'FAILED'}"
            f"{', cache hit, 0 tokens' if record['cache_hit'] else ''}): "
            f"{record['answer']}")
        for reason in record.get("gate_reasons") or []:
            say(f"  gate: {reason}")
    for line in meter.human_lines():
        say(line)
    return 0 if record.get("gate_ok") in (True, None) else 1


def cmd_cache(args):
    _ensure_heavy_imports()
    cache = ContentCache(efficiency_home(args) / "cache")
    if args.action == "stats":
        say(json.dumps(cache.summary(), indent=1))
        return 0
    if args.action == "clear":
        removed = cache.clear(args.namespace)
        say(f"Cleared {removed} cache entr"
            f"{'y' if removed == 1 else 'ies'}"
            + (f" in namespace {args.namespace!r}."
               if args.namespace else " (all namespaces)."))
        return 0
    return 2


IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp"}
AUDIO_SUFFIXES = {".wav", ".mp3", ".m4a", ".ogg", ".flac"}


def _media_magic_ok(suffix, head):
    """Magic-byte check: the bytes must match the claimed media
    format (v0.6.8 lane B P2-1). A text file renamed .png/.wav
    is quarantined, never vouched for by a sidecar."""
    if suffix == ".png":
        # Full 8-byte signature: a 4-byte prefix let any file
        # starting with the PNG magic claim magic_verified.
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if suffix in (".jpg", ".jpeg"):
        return head.startswith(b"\xff\xd8\xff")
    if suffix == ".gif":
        return head.startswith((b"GIF87a", b"GIF89a"))
    if suffix == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if suffix == ".bmp":
        # "BM" alone matches plain text; reserved bytes must
        # be zero in a real BMP header.
        return head.startswith(b"BM") and len(head) >= 14 \
            and head[6:10] == b"\x00\x00\x00\x00"
    if suffix == ".wav":
        # RIFF alone is also WebP/AVI; a .wav must say WAVE.
        return head[:4] == b"RIFF" and head[8:12] == b"WAVE"
    if suffix == ".mp3":
        return head.startswith(b"ID3") or \
            (len(head) >= 2 and head[0] == 0xFF
             and head[1] & 0xE0 == 0xE0)
    if suffix == ".m4a":
        # ftyp alone is any MP4-family file, video included;
        # require an audio brand.
        return head[4:8] == b"ftyp" and head[8:12] in (
            b"M4A ", b"M4B ", b"M4P ", b"mp42")
    if suffix == ".ogg":
        return head.startswith(b"OggS")
    if suffix == ".flac":
        return head.startswith(b"fLaC")
    return False


def _human_fail(message, hint=None):
    say(f"Sorry: {message}")
    if hint:
        say(f"What to try: {hint}")
    return 2


def _sha256_stream(path):
    """Hash a file in chunks; media/credential files are never
    loaded whole into memory just to hash them."""
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(262144)
            if not chunk:
                break
            digest.update(chunk)
    return digest.hexdigest()


def cmd_ingest(args):
    """Ingest a user folder (text + image + audio) into an auditable
    context bundle. No model call, no network. Media join the bundle
    only through a sidecar transcript (``<file>.transcript.txt``)
    whose provenance is unverified: status ``sidecar-supplied``,
    never "transcribed" by a sense. Media whose bytes do not match
    their claimed format (magic-byte check), or without a sidecar,
    is quarantined: listed, hashed, never guessed. Each sense
    record binds the media SHA-256 to the sidecar SHA-256."""
    _ensure_heavy_imports()
    max_files = getattr(args, "max_files", 2000)
    max_chars = getattr(args, "max_chars", None) \
        or DEFAULT_MAX_CONTEXT_CHARS
    if not isinstance(max_files, int) or max_files <= 0 \
            or not isinstance(max_chars, int) or max_chars <= 0:
        return _human_fail(
            "--max-files and --max-chars must be positive "
            "numbers; nothing was ingested.",
            "e.g. neugi-mothership ingest ~/my-project "
            "--max-files 2000 --max-chars 12000000")
    root = pathlib.Path(args.path).expanduser()
    if not root.exists():
        return _human_fail(f"I cannot find {root}.",
                           "check the path, e.g. "
                           "neugi-mothership ingest ~/my-project")
    only_file = None
    if root.is_file():
        # Ingesting one file means that file only, not every
        # sibling in its folder (the old behaviour).
        only_file = root.name
        root = root.parent
    root = root.resolve()
    out = pathlib.Path(args.out).expanduser() if args.out else \
        root.parent / (root.name + "-neugi-bundle")
    if out.resolve() == root or root in out.resolve().parents and \
            out.resolve() != root:
        pass  # bundle inside the folder is allowed; it is skipped below
    out.mkdir(parents=True, exist_ok=True)
    say(f"[1/4] Scanning {root} ...")
    entries, text_files, senses, quarantined = [], [], [], []
    img_n = aud_n = 0
    seen = 0
    text_chars = 0
    over_cap = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if any(part in SKIP_DIRS or part.startswith(".")
               for part in rel.parts):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        if out.resolve() in path.resolve().parents:
            continue
        if path.name.endswith(".transcript.txt"):
            continue  # sidecar, attached to its media file below
        if only_file is not None and rel.as_posix() != only_file:
            continue
        seen += 1
        if seen > max_files:
            say(f"Note: stopped at --max-files {max_files}; "
                "raise it to ingest more. Files past the cap "
                "are not in the bundle.")
            break
        if seen % 50 == 0:
            say(f"  ... {seen} files so far")
        suffix = path.suffix.lower()
        if _is_credential_file(path):
            quarantined.append(rel.as_posix())
            entries.append({"path": rel.as_posix(),
                            "kind": "credential-quarantined",
                            "bytes": path.stat().st_size,
                            "sha256": _sha256_stream(path)})
            continue
        digest = _sha256_stream(path)
        kind = ("text" if suffix in TEXT_SUFFIXES else
                "image" if suffix in IMAGE_SUFFIXES else
                "audio" if suffix in AUDIO_SUFFIXES else "other")
        entry = {"path": rel.as_posix(), "kind": kind,
                 "bytes": path.stat().st_size, "sha256": digest}
        entries.append(entry)
        if kind == "text":
            raw_text = _read_text_bounded(
                path, max_chars - text_chars)
            if raw_text is None:
                entry["kind"] = "text-over-cap-quarantined"
                quarantined.append(rel.as_posix())
                over_cap.append(rel.as_posix())
                continue
            if _has_secret_content(raw_text):
                entry["kind"] = "secret-quarantined"
                quarantined.append(rel.as_posix())
                continue
            lines = raw_text.splitlines()
            entry["lines"] = len(lines)
            text_chars += len(raw_text)
            text_files.append((rel.as_posix(), lines))
        elif kind in ("image", "audio"):
            if kind == "image":
                img_n += 1
                sense_id = f"IMG-{img_n:02d}"
            else:
                aud_n += 1
                sense_id = f"AUD-{aud_n:02d}"
            sidecar = path.with_name(path.name + ".transcript.txt")
            # A symlinked sidecar could pull text from outside
            # the folder the user pointed at; media symlinks
            # are already skipped, sidecars get the same rule.
            # Oversized sidecars are quarantined, never loaded
            # whole into the bundle. Non-regular shapes (FIFO,
            # directory, device) fail closed via lstat before
            # any open: reading a FIFO would hang ingest and a
            # directory crashed it with a raw traceback
            # (v0.7.0 lane B P1-3). The read itself is capped
            # so a file growing past the limit mid-read is
            # still refused.
            import stat as _stat
            sidecar_state = "ok"
            sidecar_bytes = b""
            try:
                _lst = os.lstat(sidecar)
            except FileNotFoundError:
                _lst = None
            except OSError:
                _lst = None
                sidecar_state = "unreadable"
            if _lst is not None:
                if _stat.S_ISLNK(_lst.st_mode):
                    sidecar_state = "symlink"
                elif not _stat.S_ISREG(_lst.st_mode):
                    sidecar_state = "not-regular-file"
                elif _lst.st_size > 262144:
                    sidecar_state = "too-large"
                else:
                    try:
                        with sidecar.open("rb") as _fh:
                            sidecar_bytes = _fh.read(262145)
                    except OSError:
                        sidecar_bytes = b""
                        sidecar_state = "unreadable"
                    if len(sidecar_bytes) > 262144:
                        sidecar_bytes = b""
                        sidecar_state = "too-large"
            transcript = sidecar_bytes.decode(
                errors="replace").strip()
            with path.open("rb") as fh:
                head = fh.read(16)
            magic_ok = _media_magic_ok(suffix, head)
            if sidecar_state == "ok" and transcript and \
                    _has_secret_content(transcript):
                # Same secret quarantine as plain text files
                # (v0.7.0 lane B P1-4): a secret-shaped sidecar
                # must not ride into context.md/senses/manifest
                # under an "unverified provenance" label. The
                # hash pair still records what was refused.
                status = "quarantined-sidecar-secret"
                transcript = ""
            elif not magic_ok:
                status = "quarantined-format-mismatch"
                transcript = ""
            elif sidecar_state != "ok":
                status = f"quarantined-sidecar-{sidecar_state}"
                transcript = ""
            elif transcript:
                # Provenance is unverified: a human/tool-supplied
                # sidecar next to the media, not a sense
                # transcription of these bytes.
                status = "sidecar-supplied"
            else:
                status = "quarantined-no-transcript"
            sense = {"id": sense_id, "path": rel.as_posix(),
                     "kind": kind, "sha256": digest,
                     "media_sha256": digest,
                     "sidecar_sha256": hashlib.sha256(
                         sidecar_bytes).hexdigest()
                     if sidecar_bytes else None,
                     "provenance": "sidecar-supplied (unverified)"
                     if status == "sidecar-supplied" else None,
                     # Honest name (v0.7.1 lane B P2-3): this
                     # is a magic-byte check only, never a
                     # decode/format validation. The old
                     # field stays as a deprecated alias for
                     # existing readers; do not quote it as
                     # "verified" without the magic label.
                     "magic_verified": magic_ok,
                     "format_verification": "magic-bytes "
                     "only; not a decode/format validation",
                     "format_verified": magic_ok,
                     "transcript": transcript,
                     "status": status}
            senses.append(sense)
            entry["sense_id"] = sense_id
            entry["sense_status"] = status
            if status != "sidecar-supplied":
                quarantined.append(sense_id)
    if not entries:
        return _human_fail(
            f"{root} has no readable files I can ingest.",
            "point me at a folder with text, image or audio files.")
    say(f"[2/4] Found {len(entries)} files "
        f"({len(text_files)} text, {img_n} image, {aud_n} audio).")
    say("[3/4] Running the prompt-injection scan (no model call) ...")
    # Sidecar transcripts are untrusted text entering the
    # bundle; they go through the same injection scan as
    # text files (v0.6.9 lane B: they used to enter unscanned,
    # so a planted sidecar reported zero findings).
    scan_inputs = list(text_files) + [
        (f"{x['path']}.transcript.txt",
         x["transcript"].splitlines())
        for x in senses if x["status"] == "sidecar-supplied"]
    scan = defense.scan_files(scan_inputs)
    say("[4/4] Writing the bundle ...")
    manifest = {"schema": "neugi-ingest-bundle/1",
                "version": __version__, "source": str(root),
                "caps": {"max_files": max_files,
                         "max_chars": max_chars},
                "text_chars": text_chars,
                "text_over_cap": over_cap,
                "files": entries, "senses": senses,
                "quarantined_senses": quarantined,
                "injection_findings": len(scan["findings"])}
    _write_no_follow((out / "manifest.json"), json.dumps(manifest, indent=1))
    _write_no_follow((out / "senses.json"), json.dumps(senses, indent=1))
    _write_no_follow((out / "scan.json"), json.dumps(
        {"findings": scan["findings"],
         "summary": scan.get("summary", {})}, indent=1, default=str))
    ctx = [f"# NeuGI MotherShip context bundle: {root.name}", ""]
    for name, lines in text_files:
        ctx.append(f"## {name}")
        ctx += [f"{name}:L{i}: {line}"
                for i, line in enumerate(lines, 1)]
        ctx.append("")
    for sense in senses:
        ctx.append(f"## [{sense['id']}] {sense['path']} "
                   f"({sense['kind']}, {sense['status']})")
        if sense["status"] == "sidecar-supplied":
            ctx.append("(sidecar-supplied transcript, provenance "
                       "unverified; media sha256 "
                       f"{sense['media_sha256'][:12]}..., sidecar "
                       f"sha256 {sense['sidecar_sha256'][:12]}...)")
            ctx.append(sense["transcript"])
        elif sense["status"] == "quarantined-format-mismatch":
            ctx.append("(quarantined: file bytes do not match "
                       "the claimed media format: not guessed, "
                       "sidecar not trusted)")
        elif sense["status"].startswith("quarantined-sidecar-"):
            ctx.append("(quarantined: sidecar transcript "
                       "refused: symlinked or oversized, "
                       "non-regular-file, unreadable, or "
                       "secret-shaped sidecars are not trusted)")
        else:
            ctx.append("(no sidecar transcript: quarantined, "
                       "not guessed)")
        ctx.append("")
    _write_no_follow((out / "context.md"), "\n".join(ctx))
    report = [
        "# Ingest report", "",
        f"- Source folder: `{root}`",
        f"- Files: {len(entries)} ({len(text_files)} text, "
        f"{img_n} image, {aud_n} audio)",
        f"- Sidecar-supplied transcripts (provenance "
        f"unverified, not sense-transcribed): "
        f"{sum(1 for x in senses if x['status'] == 'sidecar-supplied')}"
        f"/{len(senses)}",
        "- Sense hash pairs (media sha256 / sidecar sha256):",
        *[f"  - {x['id']} {x['path']} [{x['status']}] "
          f"{x['media_sha256']} / {x['sidecar_sha256'] or 'none'}"
          for x in senses],
        f"- Quarantined (no transcript or format mismatch, "
        f"not guessed): {', '.join(quarantined) or 'none'}",
        f"- Injection findings: {len(scan['findings'])} "
        "(see scan.json)",
        "- Secret-shaped sidecars are quarantined like secret "
        "text files; their text never enters this bundle.",
        "", "This bundle is an audit artifact: `fix` does not "
        "consume it yet (fix re-ingests the repo text itself, "
        "and media/sidecars in this bundle do not enter the "
        "fix context). Next: `neugi-mothership scan --repo "
        "<folder>` for detail. Nothing was sent anywhere; "
        "this bundle is local."]
    _write_no_follow((out / "report.md"), "\n".join(report) + "\n")
    if over_cap:
        say(f"Note: {len(over_cap)} text file(s) did not fit "
            f"the --max-chars {max_chars} budget and were "
            "quarantined whole, not truncated: "
            + ", ".join(over_cap[:5])
            + (", ..." if len(over_cap) > 5 else "")
            + ". Raise --max-chars or pick files with "
              "--context-list.")
    context_list = getattr(args, "context_list", None)
    if context_list:
        list_path = pathlib.Path(context_list).expanduser()
        try:
            _write_no_follow(list_path, "\n".join(
                ["# NeuGI MotherShip context list: one "
                 "repo-relative path per line.",
                 "# Trim this list, then run: fix --repo "
                 "<repo> --context-file " + str(list_path)]
                + [name for name, _ in text_files]) + "\n")
        except OSError as exc:
            return _human_fail(
                f"bundle written, but I cannot write the "
                f"context list {list_path} "
                f"({exc.strerror or exc}).",
                "pick a writable path for --context-list")
        say(f"Context list written to {list_path} "
            f"({len(text_files)} text file(s)). Trim it, "
            "then: neugi-mothership fix --repo <repo> "
            f"--context-file {list_path} --task '...' "
            "--allow-prefix src/")
    say(f"Done. Bundle written to {out} "
        "(manifest.json, context.md, senses.json, scan.json, "
        "report.md). It is an audit artifact: fix does not "
        "consume it yet.")
    if quarantined:
        say(f"Note: {len(quarantined)} media file(s) were "
            "quarantined, not guessed (no sidecar transcript, or "
            "bytes do not match the claimed format, or the "
            "sidecar was symlinked/oversized/not a regular "
            "file/unreadable/secret-shaped). Add a "
            "<file>.transcript.txt sidecar next to real media to "
            "include one as sidecar-supplied (unverified).")
    if scan["findings"]:
        say(f"Warning: {len(scan['findings'])} possible "
            "prompt-injection finding(s): see scan.json before "
            "trusting this folder.")
    return 0


def _app_home(args):
    """App/settings home: same contract as every other entry
    point (reaudit P1-2). Canonical NEUGI_MOTHERSHIP_HOME,
    legacy NEUGI_HOME as lower-priority alias."""
    raw = getattr(args, "home", None) or \
        getattr(args, "organism_home", None) or \
        os.environ.get("NEUGI_MOTHERSHIP_HOME") or \
        os.environ.get("NEUGI_HOME") or "~/.neugi-mothership"
    return pathlib.Path(raw).expanduser()


def cmd_app(args):
    """Serve the connected local app (loopback, token-gated)."""
    from mothership_app.app_server import (
        AppServerError, serve)
    from mothership_workspace import WorkspaceError
    try:
        return serve(_app_home(args), port=args.port,
                     seconds=args.seconds,
                     workspace_root=getattr(
                         args, "workspace", None),
                     connect_ttl=getattr(
                         args, "connect_ttl", None))
    except WorkspaceError as exc:
        return _human_fail(
            str(exc) + ".",
            "pass an existing folder, e.g. "
            "neugi-mothership app --workspace .")
    except (AppServerError, OverflowError) as exc:
        return _human_fail(
            str(exc) + ".",
            "pick a free port, e.g. neugi-mothership app "
            "--port 8766")
    except OSError as exc:
        return _human_fail(
            f"the local app could not start on port "
            f"{args.port} ({exc.strerror or exc}).",
            "that port may already be in use; pick another, "
            "e.g. neugi-mothership app --port 8767")


def cmd_desktop(args):
    """Desktop shell window over the loopback app (unsigned).

    Forwards to mothership_desktop: launch by default, or
    --check / --dry-run / --detach, plus the shortcut and
    install-shortcut subcommands. This is a chromeless
    app-mode window over the same token-gated loopback server
    as `app`, not a native IDE; the native Tauri shell is
    built unsigned by CI (docs/DESKTOP.md).
    """
    import mothership_desktop
    argv = []
    if getattr(args, "desktop_command", None) == "shortcut":
        argv = ["shortcut", "--out", args.out]
        if args.force:
            argv.append("--force")
        return mothership_desktop.main(argv)
    if getattr(args, "desktop_command", None) == \
            "install-shortcut":
        return mothership_desktop.main(["install-shortcut"])
    if args.home:
        argv += ["--home", args.home]
    if getattr(args, "workspace", None):
        argv += ["--workspace", args.workspace]
    if args.port:
        argv += ["--port", str(args.port)]
    if getattr(args, "seconds", None):
        argv += ["--seconds", str(args.seconds)]
    if args.check:
        argv.append("--check")
    if args.dry_run:
        argv.append("--dry-run")
    if getattr(args, "detach", False):
        argv.append("--detach")
    return mothership_desktop.main(argv)


def _connector_consent_lines(card):
    """Plain-language consent facts for one connector card:
    scopes offered, provider hosts, setup steps. Shown before
    any enable so consent is never broader than what the user
    saw (v0.7.0 lane B P1-2)."""
    scopes = card.get("scopes") or []
    hosts = card.get("hosts") or []
    lines = [
        "  Scopes offered: "
        + (", ".join(scopes) or "none"),
        "  Provider hosts: "
        + (", ".join(hosts) if hosts else
           "none (no provider host; local only)"),
    ]
    setup = card.get("setup") or []
    if setup:
        lines.append("  Setup: " + "; ".join(setup))
    if card.get("name") == "files":
        lines.append(
            "  Folder: no folder chosen yet: enabling "
            "records consent only; no folder is picked, "
            "read, or written.")
    return lines


def cmd_settings(args):
    """Settings/vault/connectors without JSON editing (v0.6.5)."""
    from mothership_app.app_server import MotherShipApp
    from mothership_gateway.settings import SettingsError
    app = MotherShipApp(_app_home(args))
    try:
        if args.action == "list":
            data = app.get_settings()
            for card in data["cards"]:
                say(f"{card['label']}: {card['value']!r} "
                    f"({card['help']})")
                if card.get("wired"):
                    say(f"  Wiring: {card['wired']}.")
            say("Vault keys: " + (", ".join(data["vault_keys"])
                                  or "none stored"))
            for card in data["connectors"]:
                say(f"Connector {card['label']}: "
                    f"{'enabled' if card['enabled'] else 'off'}"
                    f" · {card['wiring']}")
                for line in _connector_consent_lines(card):
                    say(line)
                # Granted, not just offered (P1-2): read the
                # cards payload first; fall back to the
                # consent record when the payload predates
                # granted_scopes, and say so honestly if
                # neither is available.
                granted = card.get("granted_scopes")
                if not isinstance(granted, list):
                    record = app.catalog._granted(
                        card["name"])
                    granted = (list(record[0])
                               if record else None)
                if granted is None:
                    say("  Granted scopes: unknown: the "
                        "server payload does not report "
                        "granted_scopes for this connector")
                elif card["enabled"]:
                    say("  Granted scopes: "
                        + (", ".join(granted) or "none"))
                    withheld = [sc for sc in
                                (card.get("scopes") or [])
                                if sc not in granted]
                    if withheld:
                        say("  Not granted: "
                            + ", ".join(withheld))
                else:
                    say("  Granted scopes: none "
                        "(not enabled)")
            return 0
        if args.action == "set":
            value = args.value
            if value in ("true", "false"):
                value = value == "true"
            elif "," in value:
                value = [v.strip() for v in value.split(",")
                         if v.strip()]
            result = app.set_setting(args.key, value)
            say(f"Saved {result['key']} = {result['value']!r}")
            card = next((c for c in app.get_settings()["cards"]
                         if c["key"] == result["key"]), None)
            if card and card.get("wired"):
                say(f"Wiring: {card['wired']}.")
            return 0
        if args.action == "vault-put":
            import getpass
            secret = getpass.getpass(
                f"Paste key for {args.name} (hidden): ")
            result = app.put_key(args.name, secret)
            say(f"Stored {result['name']} in the vault "
                f"{result['display']}")
            return 0
        if args.action == "vault-revoke":
            app.revoke_key(args.name)
            say(f"Revoked {args.name}")
            return 0
        if args.action in ("connector-enable",
                           "connector-revoke"):
            action = args.action.split("-", 1)[1]
            if action == "revoke":
                result = app.connector_action(args.name, action)
                say(f"Connector {result['name']}: revoke done")
                return 0
            card = next((c for c in
                         app.get_settings()["connectors"]
                         if c["name"] == args.name), None)
            if card is None:
                return _human_fail(
                    f"unknown connector {args.name!r}.",
                    "run: neugi-mothership settings list")
            offered = list(card.get("scopes") or [])
            say(f"Connector {card['label']}: consent you are "
                "about to record:")
            for line in _connector_consent_lines(card):
                say(line)
            requested = getattr(args, "scopes", None)
            if card.get("custom"):
                # Custom connectors activate through quarantine
                # test + approval with their tested scopes;
                # one-tap enable cannot narrow or widen them.
                granted = offered
                say("  Custom connector: scopes were fixed by "
                    "its quarantine test + approval; enable "
                    "cannot change them here.")
            elif requested:
                granted = [v.strip() for v in
                           requested.split(",") if v.strip()]
            elif "read" in offered:
                # Default read-only: write/send scopes are a
                # separate explicit opt-in, never granted
                # silently with the enable tap.
                granted = ["read"]
            else:
                return _human_fail(
                    f"{card['label']} offers no read-only "
                    "scope, so nothing was enabled.",
                    "name the scopes explicitly, e.g. "
                    f"settings connector-enable {args.name} "
                    f"--scopes {','.join(offered)}")
            withheld = [sc for sc in offered
                        if sc not in granted]
            say("  Scopes granted by this enable: "
                + (", ".join(granted) or "none"))
            if withheld:
                say("  Not granted (opt in explicitly with "
                    f"--scopes {','.join(offered)}): "
                    + ", ".join(withheld))
            result = app.connector_action(
                args.name, "enable", scopes=granted)
            say(f"Connector {result['name']}: enable done "
                f"(granted scopes: "
                f"{', '.join(result.get('scopes') or granted)}; "
                "no live provider is called yet)")
            return 0
    except SettingsError as exc:
        return _human_fail(str(exc) + ".",
                           "run: neugi-mothership settings list")
    finally:
        # WinError 32: never leave chat-memory open past
        # the command, including the return paths above.
        app.close()
    return 2


def cmd_research(args):
    """Built-in keyless web search / deep research (v0.7.3)."""
    if args.action == "search" and not (
            isinstance(args.limit, int) and args.limit > 0):
        return _human_fail(
            "--limit must be a positive number; no web "
            "request was made.",
            "e.g. research search 'your query' --limit 8")
    if args.action == "deep" and not (
            isinstance(args.max_sources, int)
            and args.max_sources > 0):
        return _human_fail(
            "--max-sources must be a positive number; no web "
            "request was made.",
            "e.g. research deep 'your query' --max-sources 6")
    from web_research import WebResearch, WebResearchError
    home = _app_home(args)
    # The settings toggle is wired: off means no web egress.
    # Savant run2 P2: a settings error used to default
    # enabled=True (fail-open egress). If the toggle cannot
    # be read, research refuses before any web request;
    # the schema default (on) applies only when the store
    # itself reads cleanly and no value was saved.
    try:
        from mothership_gateway.settings import SettingsStore
        enabled = SettingsStore(home).get("web_search")
    except Exception as exc:
        return _human_fail(
            "Web search setting could not be read "
            f"({exc}), so MotherShip made no web request "
            "(fail closed).",
            "check your settings store, then turn it on: "
            "neugi-mothership settings set web_search true")
    if not enabled:
        return _human_fail(
            "Web search is off in your settings, so MotherShip "
            "made no web request.",
            "turn it on: neugi-mothership settings set "
            "web_search true")
    import os as _os
    _consent = _apply_fake_ip_consent(args)
    if _consent is not None:
        return _consent
    from mothership_http_transport import fake_ip_consent_hosts
    research = WebResearch(
        fake_ip_consent=True
        if getattr(args, "allow_fake_ip", False)
        else fake_ip_consent_hosts(),
        searxng_url=getattr(args, "searxng_url", None),
        firecrawl_key=_os.environ.get("FIRECRAWL_API_KEY"))
    try:
        if args.action == "search":
            out = research.search(args.query, limit=args.limit)
            say(f"Keyless web search: {out['query']} "
                f"({len(out['results'])} results, cost $0)")
            for item in out["results"]:
                say(f"- [{item['provider']}] {item['title']}")
                say(f"  {item['url']}")
                if item["snippet"]:
                    say(f"  {item['snippet']}")
            failed = [a for a in out["attempts"] if not a["ok"]]
            for attempt in failed:
                say(f"  (provider {attempt['provider']} "
                    f"unavailable: {attempt['error']})")
            say("Results are untrusted data, cited not obeyed.")
            return 0 if out["results"] else 1
        store = home / "research.json"
        out = research.deep_research(
            args.query, store,
            subquestions=args.subquestion or None,
            max_sources=args.max_sources)
        say(f"Deep research (keyless, cost $0): "
            f"{out['question']}")
        say(f"Sources pinned: {len(out['sources'])}; "
            f"cited claims: {len(out['claims'])}; "
            f"audit ok: {out['audit_ok']}")
        for claim in out["claims"]:
            cite = claim["citations"][0]
            say(f"- {claim['text']}")
            say(f"  source: {cite['source_ref']} "
                f"[{claim['status']}]")
        gaps = out["synthesis"]["gaps"]
        if gaps:
            say("Gaps (not filled, never invented): "
                + "; ".join(gaps))
        say(out["label"] + ".")
        return 0 if out["claims"] else 1
    except WebResearchError as exc:
        return _human_fail(
            str(exc) + ".",
            "check your connection and try again; no key or "
            "account is needed for built-in research")


_KNOWN_CONFIG_KEYS = {
    "_comment", "budget", "budget_tokens", "budget_cost_usd",
    "budget_action", "price_per_1k_tokens_usd",
    "small_max_input_chars", "small_max_output_tokens",
    "small_provider", "pin", "routing", "fix_defaults"}


def _config_type_problems(cfg):
    """Type-check the config keys doctor knows about.

    Covers both the init starter shape (routing/fix_defaults)
    and the flat routing-config shape. Numbers must be real
    numbers (bool is not a number here); strings must be
    strings; nested starter sections must be objects with
    correctly typed known fields."""
    problems = []

    def num(key, value, integer=False):
        if value is None:
            return
        if isinstance(value, bool) or not isinstance(
                value, (int, float)) or (
                integer and not isinstance(value, int)):
            problems.append(
                f"{key} must be a number or null, "
                f"got {type(value).__name__}")

    def text(key, value):
        if value is not None and not isinstance(value, str):
            problems.append(
                f"{key} must be a string, "
                f"got {type(value).__name__}")

    num("budget", cfg.get("budget"))
    num("budget_tokens", cfg.get("budget_tokens"), integer=True)
    num("budget_cost_usd", cfg.get("budget_cost_usd"))
    num("price_per_1k_tokens_usd",
        cfg.get("price_per_1k_tokens_usd"))
    num("small_max_input_chars",
        cfg.get("small_max_input_chars"), integer=True)
    num("small_max_output_tokens",
        cfg.get("small_max_output_tokens"), integer=True)
    text("_comment", cfg.get("_comment"))
    text("budget_action", cfg.get("budget_action"))
    text("small_provider", cfg.get("small_provider"))
    if "pin" in cfg and not isinstance(cfg["pin"], dict):
        problems.append("pin must be an object")
    routing = cfg.get("routing")
    if routing is not None:
        if not isinstance(routing, dict):
            problems.append("routing must be an object")
        else:
            text("routing.core_provider",
                 routing.get("core_provider"))
            text("routing.small_provider",
                 routing.get("small_provider"))
            if "pin" in routing and not isinstance(
                    routing["pin"], dict):
                problems.append("routing.pin must be an object")
    fix_defaults = cfg.get("fix_defaults")
    if fix_defaults is not None:
        if not isinstance(fix_defaults, dict):
            problems.append("fix_defaults must be an object")
        else:
            repo = fix_defaults.get("repo")
            if repo is not None and not isinstance(repo, str):
                problems.append(
                    "fix_defaults.repo must be a string, "
                    f"got {type(repo).__name__}")
            prefixes = fix_defaults.get("allow_prefix")
            if prefixes is not None and not (
                    isinstance(prefixes, list) and all(
                        isinstance(x, str) for x in prefixes)):
                problems.append(
                    "fix_defaults.allow_prefix must be a "
                    "list of strings")
            test_cmds = fix_defaults.get("test_cmds")
            if test_cmds is not None and not (
                    isinstance(test_cmds, dict) and all(
                        isinstance(v, str)
                        for v in test_cmds.values())):
                problems.append(
                    "fix_defaults.test_cmds must be an "
                    "object of label -> command strings")
    return problems


def _isolation_doctor_check(iso, os_name=None,
                            platform_name=None):
    """(label, ok) for the bubblewrap line in doctor.

    ok is True/False/None (pass/fail/warning). One semantics
    on every OS, shared with the installer's health check:
    bubblewrap is optional but recommended, so a missing
    fence is a warning (doctor exits 0) whose label carries
    the remediation and the same-uid/policy-only
    consequence. It fails doctor only when the operator
    explicitly required it with
    NEUGI_WORKSPACE_ISOLATION=bwrap; then code execution is
    refused until the fence works. ``os_name``/
    ``platform_name`` stay injectable for tests.
    """
    if not iso.get("warning"):
        return ("Code execution isolation: "
                + iso.get("effective", "unknown"), True)
    if iso.get("requested") == "bwrap":
        return (iso["warning"] + " Required by "
                "NEUGI_WORKSPACE_ISOLATION=bwrap, so this is "
                "a doctor failure and code execution is "
                "refused until the fence works.", False)
    return (iso["warning"] + " Optional but recommended: "
            "this is a warning, not a failed install; set "
            "NEUGI_WORKSPACE_ISOLATION=bwrap to refuse code "
            "execution instead of running it policy-only.",
            None)


def cmd_doctor(args):
    """Plain-language health check: version, Python, git, UI files,
    config, default keyless brain, and optional opt-in key
    presence (never its value)."""
    here = pathlib.Path(__file__).parent
    checks = []
    checks.append((f"NeuGI MotherShip v{__version__}", True))
    checks.append((f"Python {sys.version.split()[0]} "
                   "(3.10+ recommended)",
                   sys.version_info >= (3, 10)))
    import shutil as _shutil
    checks.append(("git on PATH (needed for fix)",
                   _shutil.which("git") is not None))
    for rel in ("ui/index.html", "ui/workspace.html",
                "ui/inspector.html", "ui/memory.html", "ui/meter.html",
                "ui/app.html", "ui/feed.html", "ui/v050.html",
                "ui/manifest.webmanifest", "ui/sw.js"):
        checks.append((f"{rel} present", (here / rel).exists()))
    checks.append(("Core brain: SubQ Savant giant context "
                   "+ Snap reflex; Kilo keyless helps only "
                   "the multimodal sense; offline demo/ingest/"
                   "scan need no key",
                   True))
    key = bool(os.environ.get("SUBQ_API_KEY", "").strip())
    # Turn 2: a missing key is an honest warning ([..]), never
    # [ok]. Offline paths still work, so it is not a failure,
    # but doctor must not claim all checks passed / live-ready
    # when the live core cannot run.
    checks.append(("SUBQ_API_KEY set (Savant core brain ready)"
                   if key else
                   "WARNING SUBQ_API_KEY not set: live Savant "
                   "core is NOT ready (needed for live runs; "
                   "offline demo/ingest/scan still work)",
                   True if key else None))
    # Same-uid fence: executed code isolation is measured by
    # a real bubblewrap probe, never assumed from the binary.
    try:
        from mothership_workspace.sandbox import isolation_status
        _iso = isolation_status()
    except Exception:
        _iso = {"effective": "unknown", "warning":
                "WARNING same-uid: isolation probe failed; "
                "treat workspace code execution as policy-only"}
    checks.append(_isolation_doctor_check(_iso))
    cfg_path = None
    if getattr(args, "config", None):
        cfg_path = pathlib.Path(args.config).expanduser()
    elif (pathlib.Path.cwd() / STARTER_CONFIG_NAME).is_file():
        # The file init writes is consumed by fix/route/assist,
        # so doctor checks it even without --config.
        cfg_path = pathlib.Path.cwd() / STARTER_CONFIG_NAME
    if cfg_path is not None:
        cfg, error = _read_starter_config(cfg_path)
        if error:
            checks.append((f"config {cfg_path}: {error}", False))
        else:
            unknown = sorted(
                k for k in cfg if k not in _KNOWN_CONFIG_KEYS)
            layer = _starter_routing_layer(cfg)
            fix_defaults = cfg.get("fix_defaults") or {}
            consumed = []
            if layer.get("small_provider"):
                consumed.append(
                    "routing.small_provider="
                    f"{layer['small_provider']}")
            if layer.get("core_provider"):
                consumed.append(
                    "routing.core_provider="
                    f"{layer['core_provider']}")
            if cfg.get("budget_tokens") is not None:
                consumed.append(
                    f"budget_tokens={cfg['budget_tokens']}")
            if cfg.get("budget_cost_usd") is not None:
                consumed.append(
                    f"budget_cost_usd={cfg['budget_cost_usd']}")
            if fix_defaults.get("allow_prefix"):
                consumed.append(
                    "fix allow_prefix="
                    + ",".join(fix_defaults["allow_prefix"]))
            if fix_defaults.get("test_cmds"):
                consumed.append(
                    "fix test_cmds="
                    + ",".join(sorted(
                        fix_defaults["test_cmds"])))
            detail = ("valid; consumed by fix/route/assist"
                      + (f" ({'; '.join(consumed)})"
                         if consumed else
                         " (no routing/budget/fix defaults set)")
                      + (f"; unknown keys ignored: "
                         f"{', '.join(unknown)}"
                         if unknown else ""))
            checks.append((f"config {cfg_path}: {detail}", True))
    _mem = organism_home(args) / "memory.db"
    if _mem.exists():
        try:
            import sqlite3 as _sq
            _conn = _sq.connect(f"file:{_mem}?mode=ro", uri=True)
            _row = _conn.execute(
                "PRAGMA integrity_check").fetchone()
            _conn.close()
            _ok = bool(_row and _row[0] == "ok")
            checks.append((f"organism memory store {_mem}: "
                           + ("ok" if _ok else "corrupt: "
                              "restore from checkpoint"), _ok))
        except Exception:
            checks.append((f"organism memory store {_mem}: "
                           "corrupt: restore from checkpoint",
                           False))
    bad = 0
    warned = 0
    for label, ok in checks:
        say(f"  [{'ok' if ok else '..' if ok is None else '!!'}] "
            f"{label}")
        bad += 1 if ok is False else 0
        warned += 1 if ok is None else 0
    if bad:
        say(f"{bad} item(s) need attention: see the !! lines above. "
            "The core brain is SubQ Savant + Snap reflex "
            "(live runs need your own key); the offline "
            "demo, ingest and scan work without a key.")
        return 1
    if warned:
        say(f"Required checks passed with {warned} warning(s) "
            "above ([..] lines): not everything is ready. "
            "Offline paths work now; set SUBQ_API_KEY for "
            "live Savant runs. Try: neugi-mothership demo")
        return 0
    say("All checks passed. Try: neugi-mothership ingest <your-folder>")
    return 0


def cmd_init(args):
    """Write a simple starter config (never overwrites)."""
    out = pathlib.Path(args.out).expanduser()
    if out.exists():
        return _human_fail(f"{out} already exists; I will not "
                           "overwrite it.",
                           "pick another name with --out, or edit "
                           "the existing file.")
    config = {
        "_comment": "NeuGI MotherShip starter config: fix "
                    "reads fix_defaults (allow_prefix/test_cmds) "
                    "when the flags are not given, route/assist/"
                    "fix read routing + budget, and doctor "
                    "reports what is consumed. Explicit flags "
                    "always win. No secrets in this file: the "
                    "core brain is "
                    "SubQ Savant + Snap reflex (your own key "
                    "from SUBQ_API_KEY or a mode-600 "
                    "--key-file for live runs); Kilo keyless "
                    "helps only the multimodal sense; offline "
                    "demo/ingest/scan need no key.",
        "budget_tokens": None, "budget_cost_usd": None,
        "routing": {"core_provider": "savant",
                    "small_provider": "savant", "pin": {}},
        "fix_defaults": {"allow_prefix": ["src/"],
                         "test_cmds": {"tests":
                                       "python3 -m unittest discover"}},
    }
    try:
        _write_no_follow(out, json.dumps(config, indent=1) + "\n")
    except OSError as exc:
        return _human_fail(
            f"I cannot write {out} "
            f"({exc.strerror or exc}).",
            "check that the folder exists and is writable, "
            "or pick another path with --out")
    say(f"Wrote {out}. fix reads its fix_defaults when "
        "--allow-prefix/--test-cmd are not given, route/assist/"
        "fix read routing + budget, and explicit flags always "
        "win. Check what is consumed with: "
        f"neugi-mothership doctor --config {out}")
    return 0


def _reconfigure_stdio_utf8():
    """UTF-8 stdout/stderr with replace, whatever the
    console code page: printing a Cyrillic filename under
    cp1252 must degrade, never UnicodeEncodeError (audit
    B9; launchers also set PYTHONUTF8, this covers direct
    ``python neugi_cli.py`` runs). Captured/redirected
    streams without reconfigure are left alone."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8",
                               errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


def main():
    """Entry point: a sealed store that fails verification at
    load (tampered settings.json/vault.json, audit v0.10.11)
    is a human refusal with exit 2, never a raw traceback,
    whichever subcommand opened the store. Fail-closed is
    unchanged: nothing loads from an unverified store."""
    _reconfigure_stdio_utf8()
    # Fast path: a bare --version never touches the heavy
    # imports (or the sealed-store machinery). Every other
    # --help/--version shape is handled by argparse inside
    # _main_impl(), which also runs before heavy imports.
    if sys.argv[1:] == ["--version"]:
        print(f"neugi-mothership {__version__}")
        return 0
    try:
        return _main_impl()
    except Exception as exc:
        # Resolve SealedStoreError without importing it:
        # importing mothership_trust here would tax the
        # --help fast path. If a handler raised it, the
        # module is necessarily already loaded.
        patterns = sys.modules.get("mothership_trust._patterns")
        sealed = getattr(patterns, "SealedStoreError", None)
        if sealed is None or not isinstance(exc, sealed):
            raise
        return _human_fail(
            patterns.describe_sealed_store_failure(exc),
            "restore the named store from backup, or move it "
            "aside and start again for a fresh store")


def _main_impl():
    # Parser construction + parse_args run before any heavy
    # import, so --help/--version (argparse exits inside
    # parse_args) stay on the fast path. Process hardening
    # and the heavy handler imports happen right after a
    # real subcommand is known, before dispatch touches
    # keys or stores.
    parser = argparse.ArgumentParser(
        prog="neugi-mothership",
        usage="neugi-mothership [-h] [--version] command ...",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        description="NeuGI MotherShip: your local companion "
                    "and agent gate.",
        epilog="""Start here:
  app        open the local app
  tui        terminal UI (transcript + boxed prompt)
  fix        plan, approve, apply and test a repo fix
  doctor     plain-language health check
  init       write a starter config

Work:
  assist route models research scan ingest cache demo
  hybrid browser desktop settings

Memory and organism:
  memory skill session evolve claims ledger patterns
  coding proactive domains evolution

Proof and wiring:
  mcp wiring snap budget decision-audit

Run 'neugi-mothership <command> --help' for one command.""")
    parser.add_argument("--version", action="version",
                        version=f"neugi-mothership {__version__}")
    sub = parser.add_subparsers(dest="command", required=True,
                                metavar="command")
    sub.help = argparse.SUPPRESS
    fix = sub.add_parser(
        "fix", help="Plan, approve, apply and test a fix in your repo")
    fix.add_argument("--repo", default=None,
                     help="path to your git repo (or "
                          "fix_defaults.repo in the starter "
                          "config)")
    fix.add_argument("--task", default=None, help="task / bug description")
    fix.add_argument("--task-file", default=None)
    fix.add_argument("--allow-prefix", action="append", default=None,
                     help="repo-relative prefix the agent may edit "
                          "(repeatable), e.g. src/ (or "
                          "fix_defaults.allow_prefix in the "
                          "starter config)")
    fix.add_argument("--test-cmd", action="append", default=[],
                     help='label=command, e.g. "tests=make test" '
                          "(repeatable; the model only picks labels; "
                          "or fix_defaults.test_cmds in the "
                          "starter config)")
    fix.add_argument("--test-target", action="append", default=[],
                     help="label=path declaring the file tree a test "
                          "label executes (repeatable), required for "
                          "commands like make/npm whose targets "
                          "cannot be resolved from argv; approval "
                          "binds that tree's contents")
    fix.add_argument("--verify-label", action="append", default=[],
                     help="test label to run as final verification "
                          "(repeatable)")
    fix.add_argument("--allow-unverified", action="store_true",
                     help="explicitly accept an applied fix with "
                          "no test evidence; outcome is labelled "
                          "unverified-allowed, never ok (default: "
                          "unverified outcome, non-zero exit)")
    fix.add_argument("--context-file", default=None,
                     help="file listing repo-relative context paths, "
                          "one per line, # comments allowed "
                          "(default: ingest whole repo; generate "
                          "a list with ingest --context-list)")
    fix.add_argument("--max-context-files", type=int, default=None,
                     help="context budget: max files in the one "
                          "giant-context request (default 2000)")
    fix.add_argument("--max-context-chars", type=int, default=None,
                     help="context budget: max chars in the one "
                          "giant-context request (default "
                          "12000000); files that do not fit are "
                          "skipped whole and reported, never "
                          "truncated silently")
    fix.add_argument("--live", action="store_true",
                     help="call the SubQ Savant core brain "
                          "with your own key (one giant-context "
                          "request; this is also the default "
                          "live path); cannot combine with "
                          "--mock-plan")
    fix.add_argument("--mock-plan", default=None,
                     help="offline: use a saved plan JSON file, "
                          "no model called; validated before "
                          "any branch is made; cannot combine "
                          "with --live")
    fix.add_argument("--key-file", default=None,
                     help="mode-600 file containing your own "
                          "Savant key for live core runs; "
                          "offline paths need no key")
    fix.add_argument("--approve", action="store_true",
                     help="record auto-approval instead of prompting")
    fix.add_argument("--dry-run", action="store_true",
                     help="show gate result + diff, apply nothing")
    fix.add_argument("--max-iterations", type=int, default=3,
                     help="repair iterations on test failure "
                          "(default 3; a repair round runs only "
                          "when verification or a run_tests step "
                          "fails, mock is 1 iteration)")
    fix.add_argument("--branch", default=None)
    fix.add_argument("--export", default=None,
                     help="directory for plan/diff/audit/report "
                          "export (default: .neugi-export next "
                          "to the repo)")
    fix.add_argument("--commit", action="store_true",
                     help="opt-in: commit on the work branch (default: leave changes uncommitted for review)")
    fix.add_argument("--approve-per-edit", action="store_true",
                     help="approve each edit diff individually")
    fix.add_argument("--trust-workspace", action="store_true",
                     help="trust agent config files in this repo "
                          "(AGENTS.md, .mcp.json, hooks) as reviewed "
                          "by you; default: withheld as untrusted "
                          "code")
    fix.add_argument("--no-quarantine", action="store_true",
                     help="UNSAFE: do not quarantine instruction-"
                          "like lines before the model sees them")
    fix.add_argument("--allow-host", action="append", default=[],
                     help="extra egress host the plan may propose "
                          "(repeatable; default-deny otherwise)")
    fix.add_argument(
        "--allow-fake-ip-host", action="append", default=[],
        metavar="HOST",
        help="consent for this run only: HOST (exact "
             "hostname, repeatable) may resolve into the "
             "fake-IP TUN range 198.18.0.0/15 over https; "
             "for networks whose TUN proxy synthesizes "
             "those answers (for example api.subq.ai). "
             "Default: only hosts saved in Settings "
             "fake-IP hosts, otherwise refused. Warning: "
             "the TUN operator sees connection metadata "
             "for consented hosts; TLS verification for "
             "HOST must still pass")
    fix.add_argument("--rollback-after", action="store_true",
                     help="roll back to base after exporting evidence")
    fix.add_argument("--session", default=None,
                     help="resume an existing session id "
                          "(default: start a new persistent session)")
    fix.add_argument("--remember", action="store_true",
                     help="store a proof-carrying memory of this "
                          "run (cites the learning record verbatim)")
    fix.add_argument("--organism-home", default=None,
                     help="organism state dir (default "
                          "~/.neugi-mothership)")
    fix.add_argument("--allow-test-network", action="store_true",
                     help="let your configured test commands use the "
                          "network; default: network-namespace deny "
                          "when available (labelled policy-only "
                          "otherwise). Test commands are yours; the "
                          "model only picks a label")
    fix.add_argument("--config", default=None,
                     help="starter config JSON (default: "
                          "./neugi-mothership.json when present; "
                          "write one with: neugi-mothership init)")
    fix.add_argument("--routing-config", default=None,
                     help="JSON routing/budget config; core "
                          "roles and giant tasks always stay "
                          "whole on the core brain (Savant by "
                          "default; core_provider is explicit "
                          "user config)")
    fix.add_argument("--budget-tokens", type=int, default=None,
                     help="token budget cap for this run; the meter "
                          "warns at 80%% and 100%%")
    fix.add_argument("--budget-cost", type=float, default=None,
                     help="cost budget cap in USD for this run")
    fix.add_argument("--model", default=None,
                     help="model selector: run this model "
                          "name on the core provider (list "
                          "names with `neugi-mothership "
                          "models`)")
    fix.add_argument("--effort", default="default",
                     choices=["default", "low", "high", "max"],
                     help="effort budget for the model call "
                          "(measured max output tokens; "
                          "default keeps the provider budget)")
    fix.add_argument("--attach", action="append", default=[],
                     help="attach a text/PDF/image file "
                          "(repeatable, max 5, 5 MB each; "
                          "text and PDF are secret-redacted "
                          "before context, images ride as "
                          "image parts)")
    fix.add_argument("--classify-task", action="store_true",
                     help="opt-in: classify the task text with "
                          "the small helper first "
                          "(read-only; the fix itself runs on "
                          "the core brain)")
    route_cmd = sub.add_parser(
        "route", help="Explain where a task would run (no model call)")
    route_cmd.add_argument("--kind", required=True,
                           help="classify, summarize_short, "
                                "citation_check, title, triage_short, "
                                "or a giant kind such as fix")
    route_cmd.add_argument("--text", default=None)
    route_cmd.add_argument("--file", default=None)
    route_cmd.add_argument("--role", default=None,
                           help="planner/executor/reviewer/critic "
                                "always stay on the core brain")
    route_cmd.add_argument("--long-horizon", action="store_true")
    route_cmd.add_argument("--config", default=None,
                           help="starter config JSON (default: "
                                "./neugi-mothership.json when "
                                "present)")
    route_cmd.add_argument("--routing-config", default=None)
    route_cmd.add_argument("--organism-home", default=None)
    models_cmd = sub.add_parser(
        "models", help="List provider models for the "
                       "selector (your own key; kilo is "
                       "keyless)")
    models_cmd.add_argument("--provider", default="savant",
                            choices=["savant", "kilo", "nim"])
    models_cmd.add_argument("--key-file", default=None)
    models_cmd.add_argument("--organism-home", default=None)
    models_cmd.add_argument(
        "--allow-fake-ip-host", action="append", default=[],
        metavar="HOST",
        help="consent for this run only: HOST (exact "
             "hostname, repeatable) may resolve into the "
             "fake-IP TUN range 198.18.0.0/15 over https; "
             "for networks whose TUN proxy synthesizes "
             "those answers (for example api.subq.ai). "
             "Default: only hosts saved in Settings "
             "fake-IP hosts, otherwise refused. Warning: "
             "the TUN operator sees connection metadata "
             "for consented hosts; TLS verification for "
             "HOST must still pass")
    assist_cmd = sub.add_parser(
        "assist", help="Run one small read-only helper task "
                       "through the router (default Savant on "
                       "your own key; gated, cached, metered)")
    assist_cmd.add_argument("--kind", required=True,
                            choices=["classify", "summarize_short",
                                     "citation_check", "title",
                                     "triage_short"])
    assist_cmd.add_argument("--text", default=None)
    assist_cmd.add_argument("--file", default=None)
    assist_cmd.add_argument("--source", default=None,
                            help="citation_check: source text")
    assist_cmd.add_argument("--quote", default=None,
                            help="citation_check: quote to verify")
    assist_cmd.add_argument("--dry-run", action="store_true",
                            help="route only, call no model")
    assist_cmd.add_argument("--config", default=None,
                            help="starter config JSON (default: "
                                 "./neugi-mothership.json when "
                                 "present)")
    assist_cmd.add_argument("--routing-config", default=None)
    assist_cmd.add_argument("--budget-tokens", type=int, default=None)
    assist_cmd.add_argument("--budget-cost", type=float, default=None)
    assist_cmd.add_argument("--organism-home", default=None)
    assist_cmd.add_argument(
        "--allow-fake-ip-host", action="append", default=[],
        metavar="HOST",
        help="consent for this run only: HOST (exact "
             "hostname, repeatable) may resolve into the "
             "fake-IP TUN range 198.18.0.0/15 over https; "
             "for networks whose TUN proxy synthesizes "
             "those answers (for example api.subq.ai). "
             "Default: only hosts saved in Settings "
             "fake-IP hosts, otherwise refused. Warning: "
             "the TUN operator sees connection metadata "
             "for consented hosts; TLS verification for "
             "HOST must still pass")
    cache_cmd = sub.add_parser(
        "cache", help="Local content-hash cache: stats or clear")
    cache_sub = cache_cmd.add_subparsers(dest="action", required=True)
    cache_stats = cache_sub.add_parser("stats")
    cache_stats.add_argument("--organism-home", default=None)
    cache_clear = cache_sub.add_parser("clear")
    cache_clear.add_argument("--namespace", default=None)
    cache_clear.add_argument("--organism-home", default=None)
    cache_cmd.add_argument("--organism-home", default=None)
    ingest_cmd = sub.add_parser(
        "ingest", help="Ingest a folder (text+image+audio) into a "
                       "local auditable context bundle, no model call")
    ingest_cmd.add_argument("path", help="folder (or file) to ingest")
    ingest_cmd.add_argument("--out", default=None,
                            help="bundle directory (default: "
                                 "<folder>-neugi-bundle next to it)")
    ingest_cmd.add_argument("--max-files", type=int, default=2000,
                            help="max files scanned into the "
                                 "bundle (default 2000)")
    ingest_cmd.add_argument("--max-chars", type=int,
                            default=DEFAULT_MAX_CONTEXT_CHARS,
                            help="max text chars in the bundle "
                                 "(default 12000000); text files "
                                 "over the remaining budget are "
                                 "quarantined whole, not truncated")
    ingest_cmd.add_argument("--context-list", default=None,
                            help="also write a context list file "
                                 "(one repo-relative text path "
                                 "per line) for fix --context-file")
    demo_cmd = sub.add_parser(
        "demo", help="MOCK demo: offline fault injection with "
                     "a fake planner (no key, no model called, "
                     "not a model score)")
    doctor_cmd = sub.add_parser(
        "doctor", help="Plain-language health check of your install")
    doctor_cmd.add_argument("--config", default=None)
    init_cmd = sub.add_parser(
        "init", help="Write a simple starter config file")
    init_cmd.add_argument("--out", default="neugi-mothership.json")
    scan_cmd = sub.add_parser(
        "scan", help="Scan a repo for prompt-injection content "
                     "without calling any model")
    scan_cmd.add_argument("--repo", required=True,
                          help="path to your git repo")
    scan_cmd.add_argument("--max-context-files", type=int,
                          default=None,
                          help="max files scanned (default 2000)")
    scan_cmd.add_argument("--max-context-chars", type=int,
                          default=None,
                          help="max chars scanned (default "
                               "12000000); skipped files are "
                               "reported, never silent")
    scan_cmd.add_argument("--fail-on-findings", action="store_true",
                          help="exit 1 when anything is flagged "
                               "(for CI)")
    def organism_parser(name, help_text):
        cmd = sub.add_parser(name, help=help_text)
        cmd.add_argument("--organism-home", "--home",
                         dest="organism_home", default=None,
                         help="MotherShip home (same folder "
                              "the app was launched with "
                              "--home; audit v0.10.21 home "
                              "trap)")
        return cmd

    memory_cmd = organism_parser(
        "memory", "Proof-carrying persistent memory: view, search, "
                  "audit, delete")
    memory_sub = memory_cmd.add_subparsers(dest="action",
                                           required=True)
    m_add = memory_sub.add_parser("add")
    m_add.add_argument("--claim", required=True)
    m_add.add_argument("--kind", default="fact",
                       choices=["decision", "fact", "preference",
                                "lesson", "task"])
    m_add.add_argument("--session", required=True)
    m_add.add_argument("--source-file", required=True,
                       help="file the quote must appear in verbatim")
    m_add.add_argument("--quote", required=True,
                       help="verbatim quote from --source-file")
    m_add.add_argument("--supersedes", default=None)
    m_pin = memory_sub.add_parser(
        "pin-source",
        help="pin a source file's exact hash so quotes from it "
             "can be stored (your explicit human act)")
    m_pin.add_argument("--source-file", required=True)
    m_pin.add_argument("--by", required=True,
                       help="your name, recorded with the pin")
    m_list = memory_sub.add_parser("list")
    m_list.add_argument("--status", default=None)
    m_search = memory_sub.add_parser("search")
    m_search.add_argument("query")
    m_search.add_argument("--all", action="store_true",
                          help="include superseded/archived")
    m_show = memory_sub.add_parser("show")
    m_show.add_argument("id")
    memory_sub.add_parser("audit")
    m_delete = memory_sub.add_parser(
        "delete",
        help="delete one memory (your name is recorded in "
             "the audit tombstone)")
    m_delete.add_argument("id")
    m_delete.add_argument(
        "--by", default=None,
        help="your name; required, recorded with the "
             "deletion")
    m_revoke = memory_sub.add_parser(
        "revoke", help="revoke one memory and derived children")
    m_revoke.add_argument("id")
    m_revoke.add_argument("--by", required=True)
    m_revoke.add_argument("--reason", default="")
    m_revoke_source = memory_sub.add_parser(
        "revoke-source",
        help="revoke a citation source; unsupported claims retire")
    m_revoke_source.add_argument("source_ref")
    m_revoke_source.add_argument("--by", required=True)
    m_revoke_source.add_argument("--reason", default="")
    memory_sub.add_parser("archive-decayed")
    m_export = memory_sub.add_parser("export")
    m_export.add_argument("--out", required=True)
    m_export.add_argument("--format", choices=["json", "ui"],
                          default="json")

    skill_cmd = organism_parser(
        "skill", "Self-authored skills: quarantine, promotion, "
                 "demotion, evolution log")
    skill_sub = skill_cmd.add_subparsers(dest="action", required=True)
    skill_sub.add_parser("list")
    s_show = skill_sub.add_parser("show")
    s_show.add_argument("name")
    s_show.add_argument("--allow-quarantine", action="store_true")
    s_propose = skill_sub.add_parser("propose")
    s_propose.add_argument("--from-learning", required=True,
                           help="learning.json from a verified run")
    s_propose.add_argument("--session", required=True)
    s_propose.add_argument("--name", default=None)
    s_record = skill_sub.add_parser("record")
    s_record.add_argument("name")
    s_record.add_argument("--session", required=True)
    s_record.add_argument("--evidence", default=None)
    outcome = s_record.add_mutually_exclusive_group(required=True)
    outcome.add_argument("--success", action="store_true")
    outcome.add_argument("--failure", dest="success",
                         action="store_false")
    skill_sub.add_parser("log")
    s_evolve = skill_sub.add_parser(
        "evolve-from-failure",
        help="EvoSkill pattern: failed trajectory -> "
             "quarantined candidates -> held-out validation "
             "-> Pareto -> proof gate")
    s_evolve.add_argument("--name", required=True)
    s_evolve.add_argument("--session", required=True)
    s_evolve.add_argument("--trajectory-file", required=True,
                          help="recorded failed run log "
                               "(redacted before analysis)")
    s_evolve.add_argument("--heldout-file", required=True,
                          help="JSON list of >=3 checks "
                               "{must_contain, "
                               "must_not_contain}; never "
                               "shown to the proposer")
    s_evidence = skill_sub.add_parser(
        "register-evidence",
        help="register measured outcome evidence (pins the "
             "evidence file sha256; host-asserted authority)")
    s_evidence.add_argument("name")
    s_evidence.add_argument("--session", required=True)
    s_evidence.add_argument("--evidence", required=True,
                            help="evidence reference id, spent "
                                 "once by skill record")
    s_evidence.add_argument("--evidence-file", required=True,
                            help="file holding the measured run "
                                 "output/log; its sha256 is "
                                 "pinned in the registry")
    s_evidence.add_argument("--by", required=True,
                            help="your name, recorded with the "
                                 "registration")
    ev_outcome = s_evidence.add_mutually_exclusive_group(
        required=True)
    ev_outcome.add_argument("--success", action="store_true")
    ev_outcome.add_argument("--failure", dest="success",
                            action="store_false")

    session_cmd = organism_parser(
        "session", "Persistent sessions: list, resume, fork")
    session_sub = session_cmd.add_subparsers(dest="action",
                                             required=True)
    session_sub.add_parser("list")
    ses_new = session_sub.add_parser("new")
    ses_new.add_argument("--workspace", required=True)
    ses_new.add_argument("--task", required=True)
    ses_resume = session_sub.add_parser("resume")
    ses_resume.add_argument("id")
    ses_fork = session_sub.add_parser("fork")
    ses_fork.add_argument("id")
    ses_fork.add_argument("--at-event", type=int, default=None)

    evolve_cmd = organism_parser(
        "evolve", "Organism heartbeat, evolution log and "
                  "kill switch (kill/rearm)")
    evolve_sub = evolve_cmd.add_subparsers(dest="action",
                                           required=True)
    evolve_sub.add_parser("heartbeat")
    evolve_sub.add_parser("log")
    e_feedback = evolve_sub.add_parser(
        "feedback",
        help="one real evolution cycle: learn pinned-quote "
             "feedback through the held-out gate")
    e_feedback.add_argument("--claim", required=True,
                            help="e.g. 'preferred_channel = "
                                 "telegram'")
    e_feedback.add_argument("--kind", default="preference",
                            choices=["decision", "fact",
                                     "preference", "lesson",
                                     "task"])
    e_feedback.add_argument("--session", required=True)
    e_feedback.add_argument("--source-file", required=True,
                            help="human-pinned file the quote "
                                 "must appear in verbatim "
                                 "(memory pin-source first)")
    e_feedback.add_argument("--quote", required=True)
    e_feedback.add_argument("--supersedes", default=None)
    for _action, _help in (
            ("kill", "engage the organism kill switch: stops "
                     "evolution/proactive/gated cycles"),
            ("rearm", "re-arm the organism kill switch "
                      "(named human)")):
        _p = evolve_sub.add_parser(_action, help=_help)
        _p.add_argument("--by", required=True,
                        help="your name, recorded with the "
                             "switch change")
        _p.add_argument("--reason", default=None)


    claims_cmd = organism_parser(
        "claims", "Temporal claim graph (display-only): "
                  "active/contested, as-of; reads "
                  "<organism-home>/claims.db")
    claims_sub = claims_cmd.add_subparsers(dest="action", required=True)
    claims_sub.add_parser("list")
    claims_sub.add_parser("contested")
    c_asof = claims_sub.add_parser("as-of")
    c_asof.add_argument("--valid-at", type=float, required=True,
                        help="epoch seconds")
    c_asof.add_argument("--learned-by", type=float, default=None,
                        help="epoch seconds (bi-temporal)")
    ledger_cmd = organism_parser(
        "ledger", "Outcome ledger: repeat mistakes, success rates")
    ledger_cmd.add_subparsers(dest="action", required=True)\
        .add_parser("report")
    patterns_cmd = organism_parser(
        "patterns", "personal-agent-pattern stores: status, grants, threads, "
                    "goals, decisions, jobs, artifacts")
    patterns_sub = patterns_cmd.add_subparsers(dest="action",
                                               required=True)
    for _action in ("status", "demo", "connectors", "threads", "goals",
                    "decisions", "jobs", "artifacts"):
        _p = patterns_sub.add_parser(_action)
        if _action == "status":
            _p.add_argument("--json", action="store_true",
                            help="machine-readable status")
    for _name, _help in (
            ("coding", "Coding harness: status and a safe demo"),
            ("proactive", "Proactive engine: status and a safe demo"),
            ("domains", "Neighbouring domains: status and a safe "
                        "demo"),
            ("evolution", "Evolving organism: status and a seeded "
                          "demo")):
        _cmd = sub.add_parser(_name, help=_help)
        _sub = _cmd.add_subparsers(dest="action", required=True)
        for _action, _ahelp in (
                ("status", "What is real, what is a labelled seam"),
                ("demo", "Safe offline demo; touches nothing of "
                         "yours")):
            _p = _sub.add_parser(_action, help=_ahelp)
            _p.add_argument("--json", action="store_true",
                            help="machine-readable output")


    mcp_cmd = sub.add_parser(
        "mcp", help="MCP client/server/scaffold layer")
    mcp_sub = mcp_cmd.add_subparsers(dest="action", required=True)
    mcp_sub.add_parser("status")
    _serve = mcp_sub.add_parser(
        "serve-evidence",
        help="Serve read-only evidence over MCP stdio")
    _serve.add_argument(
        "--claims", default=None,
        help="claims.db to serve read-only (default "
             "<organism-home>/claims.db if present)")
    _serve.add_argument("--memory", default=None)
    _serve.add_argument("--ledger", default=None)
    _serve_http = mcp_sub.add_parser(
        "serve-evidence-http",
        help="Serve read-only evidence over MCP HTTP, "
             "loopback only (127.0.0.1, no --host flag)")
    _serve_http.add_argument(
        "--claims", default=None,
        help="claims.db to serve read-only (default "
             "<organism-home>/claims.db if present)")
    _serve_http.add_argument("--memory", default=None)
    _serve_http.add_argument("--ledger", default=None)
    _serve_http.add_argument("--port", type=int, default=8767)
    _serve_http.add_argument(
        "--auth-token-env", default=None,
        help="env var holding a bearer token clients must "
             "present (value never printed; unset env var "
             "refuses to start)")
    _serve_http.add_argument("--seconds", type=float,
                             default=None,
                             help="stop after N seconds "
                                  "(testing)")
    _scaffold = mcp_sub.add_parser(
        "scaffold", help="Generate a quarantined MCP server")
    _scaffold.add_argument("--spec", required=True,
                           help="JSON spec file")
    _scaffold.add_argument("--out", required=True)
    _promote = mcp_sub.add_parser(
        "promote", help="Promote a scaffold (human gate)")
    _promote.add_argument("--dir", required=True)
    _promote.add_argument("--by", required=True)
    _promote.add_argument("--manifest-sha256", required=True,
                          help="manifest hash pinned at generation")
    _call = mcp_sub.add_parser(
        "call",
        help="Mint the approval card for ONE MCP tools/call "
             "against a registered server; nothing runs "
             "without --approve")
    _call.add_argument("--server", required=True,
                       help="registered server id, e.g. "
                            "mothership-evidence")
    _call.add_argument("--tool", required=True,
                       help="tool name on that server")
    _call.add_argument("--args", default="{}",
                       help="JSON object of tool arguments")
    _call.add_argument("--approve", action="store_true",
                       help="approve the exact card this "
                            "command mints and run that one "
                            "call once (your terminal verdict)")
    _call.add_argument("--home", default=None,
                       help="app home (default "
                            "NEUGI_MOTHERSHIP_HOME or "
                            "~/.neugi-mothership)")
    _call.add_argument("--json", action="store_true",
                       help="machine-readable output")
    wiring_cmd = sub.add_parser(
        "wiring", help="Gateway/connector/MCP-OAuth wiring seams")
    wiring_sub = wiring_cmd.add_subparsers(dest="action",
                                           required=True)
    wiring_sub.add_parser("status")
    _gw = wiring_sub.add_parser(
        "gateway-serve",
        help="Serve the loopback webhook receiver")
    _gw.add_argument("--secrets-file", required=True,
                     help="mode-0600 JSON {channel: secret}")
    _gw.add_argument("--allowlist-file", default=None,
                     help="JSON {channel: {user_id: {name, scopes}}}")
    _gw.add_argument("--port", type=int, default=8765)
    _gw.add_argument("--seconds", type=float, default=None,
                     help="stop after N seconds (testing)")
    _cc = wiring_sub.add_parser(
        "connector-call",
        help="Call one quarantine-tested connector operation")
    _cc.add_argument("--connector", required=True)
    _cc.add_argument("--operation", required=True)
    _cc.add_argument("--params", default=None, help="JSON object")
    _cc.add_argument("--query", default=None, help="JSON object")
    _cc.add_argument("--body", default=None, help="JSON body")
    _oa = wiring_sub.add_parser(
        "mcp-oauth-url",
        help="Print an MCP OAuth authorization URL (PKCE)")
    _oa.add_argument("--issuer", required=True)
    _oa.add_argument("--client-id", required=True)
    _oa.add_argument("--redirect-uri", required=True)
    _oa.add_argument("--resource", required=True)
    _oc = wiring_sub.add_parser(
        "mcp-oauth-complete",
        help="Finish MCP OAuth with the redirect code/state")
    _oc.add_argument("--issuer", required=True)
    _oc.add_argument("--client-id", required=True)
    _oc.add_argument("--redirect-uri", required=True)
    _oc.add_argument("--resource", required=True)
    _oc.add_argument("--code", required=True)
    _oc.add_argument("--state", required=True)
    _oc.add_argument("--iss", default=None)
    snap_cmd = sub.add_parser(
        "snap", help="Snap decision reflexes (advisory; "
                     "deterministic gates stay)")
    snap_sub = snap_cmd.add_subparsers(dest="action", required=True)
    snap_sub.add_parser("status")
    for _action, _help in (
            ("route", "Route a task (Snap may only escalate)"),
            ("risk", "Score approval risk (never opens the gate)"),
            ("triage", "Triage one heartbeat delta report")):
        _cmd = snap_sub.add_parser(_action, help=_help)
        _cmd.add_argument("--text", default="")
        _cmd.add_argument("--live", action="store_true",
                          help="call Snap (default: offline "
                               "deterministic fallback)")
        _cmd.add_argument("--key-file", default=None)
        if _action == "route":
            _cmd.add_argument("--kind", default="classify")
            _cmd.add_argument("--role", default=None)
    budget_cmd = sub.add_parser(
        "budget", help="Evidence-pinned context packing of a run")
    budget_cmd.add_argument("--run-dir", required=True)
    audit_cmd = sub.add_parser(
        "decision-audit", aliases=["audit-decision"],
        help="Time-travel audit of a past decision: was it "
             "justified by what was known then?",
        description="Counterfactual replay / hindsight audit "
                    "(offline, deterministic, no model call). "
                    "Reads one JSON bundle: {\"facts\": [...], "
                    "\"policy\": {\"version\": ..., \"rules\": "
                    "[...]}, \"decision_at\": <epoch>, optional "
                    "\"audit_at\", \"recorded_verdict\", "
                    "\"pinned\" (human-stamped corpus root), "
                    "\"interventions\", \"ledger_entries\", "
                    "\"capsule\", \"label\", \"data_kind\": "
                    "planted/recorded/real/synthetic}. Bundle "
                    "inputs are unauthenticated: without a "
                    "verified capsule every audit is labelled "
                    "self-consistent only and unproven, and a "
                    "pin without a verified human stamp is "
                    "refused (a bundle cannot pin itself). A "
                    "deny/escalate verdict is a successful audit "
                    "(exit 0); broken input exits 2.",
        epilog="Start here:  neugi-mothership decision-audit "
               "example --out decision.json\n"
               "Then:        neugi-mothership decision-audit "
               "hindsight --input decision.json\n"
               "JSON report: add --json, or save with "
               "--out report.json\n"
               "Check later: neugi-mothership decision-audit "
               "verify-report --input report.json "
               "(self-consistent only)\n"
               "Provenance:  stamp-pin (human) -> seal-capsule "
               "at decision time (--ledger) -> audit with the "
               "capsule in the bundle",
        formatter_class=argparse.RawDescriptionHelpFormatter)
    audit_sub = audit_cmd.add_subparsers(dest="action",
                                         required=True)
    for _action, _help in (
            ("replay", "Replay the decision with only the facts "
                       "known and valid then"),
            ("pivotal", "Which single facts flip the verdict if "
                        "removed?"),
            ("counterfactual", "What if a fact, threshold or the "
                               "decision time had been different?"),
            ("hindsight", "Full audit: justified then? Did later "
                          "facts leak into the judgement?"),
            ("verify-report", "Check a saved report hash "
                              "(self-consistent only, unkeyed)"),
            ("stamp-pin", "Human operator: stamp the bundle pin "
                          "with your authority (bundle data "
                          "cannot pin itself)"),
            ("seal-capsule", "Seal the ex-ante Decision "
                             "Provenance Capsule and anchor it "
                             "in the ledger"),
            ("verify-capsule", "Verify the bundle capsule "
                               "against its inputs and ledger "
                               "anchor"),
            ("example", "Print a planted example bundle to "
                        "start from")):
        _aliases = ["what-if"] if _action == "counterfactual" \
            else []
        _cmd = audit_sub.add_parser(_action, aliases=_aliases,
                                    help=_help)
        if _action != "example":
            _cmd.add_argument(
                "--input", required=True,
                help="JSON bundle file, or - for stdin")
        _cmd.add_argument(
            "--json", action="store_true",
            help="print the bare JSON report (errors become "
                 "JSON too)")
        _cmd.add_argument(
            "--out", default=None,
            help="also write the JSON report to this file "
                 "(never overwrites)")
        if _action in ("replay", "pivotal", "counterfactual",
                       "hindsight"):
            _cmd.add_argument(
                "--decision-at", type=float, default=None,
                help="override bundle decision_at (epoch seconds)")
        if _action in ("replay", "pivotal"):
            _cmd.add_argument(
                "--learned-by", type=float, default=None,
                help="admit facts learned by this time instead "
                     "of decision time (ex-post replay)")
        if _action == "pivotal":
            _cmd.add_argument(
                "--max-ablations", type=int, default=None,
                help="cap on eligible facts to ablate "
                     "(default 1000; raising is deliberate)")
        if _action == "hindsight":
            _cmd.add_argument(
                "--audit-at", type=float, default=None,
                help="override bundle audit_at (epoch seconds)")
            _cmd.add_argument(
                "--recorded-verdict", default=None,
                choices=["allow", "deny", "escalate"],
                help="verdict recorded at decision time, judged "
                     "against ex-ante replay only")
        if _action in ("replay", "pivotal", "counterfactual",
                       "hindsight", "verify-capsule",
                       "seal-capsule"):
            _cmd.add_argument(
                "--ledger", default=None,
                help="hash-chained ledger JSONL: capsule anchor "
                     "source (seal-capsule appends to it); "
                     "overrides bundle ledger_entries")
        if _action == "stamp-pin":
            _cmd.add_argument(
                "--confirm-human-pin", action="store_true",
                help="you, the human operator, vouch for this "
                     "corpus root (required; bundle data alone "
                     "can never pin)")
        if _action == "seal-capsule":
            _cmd.add_argument(
                "--sealed-at", type=float, default=None,
                help="sealing time (epoch seconds; default now; "
                     "must be within 1h after decision_at for "
                     "ex-ante)")
            _cmd.add_argument(
                "--allow-late", action="store_true",
                help="seal a late commitment labelled not "
                     "ex-ante (never proven)")



    # Mode/effort satu sumber: enum core session, bukan salinan
    # tuple di CLI yang bisa drift dari app/TUI.
    from mothership_core_session import MODE_VALUES, Effort, Mode
    for _name, _help in (
            ("hybrid", "Core session state ("
             + "/".join(MODE_VALUES) + ") as JSON"),
            ("tui", "Terminal UI: transcript, boxed prompt, "
                    "slash commands, inline approval; queue "
                    "and mode/model/effort persist in the "
                    "shared app home, /run sends discuss "
                    "items through the app chat transport"),
            ("browser", "Browser-use gate (provider honest label)")):
        _cmd = sub.add_parser(_name, help=_help)
        _cmd.add_argument("--home", default=None,
                          help="MotherShip home shared with the "
                               "GUI (default: "
                               "NEUGI_MOTHERSHIP_HOME or "
                               "~/.neugi-mothership)")
        _cmd.add_argument("--model", default=None,
                          help="model name shown in the session "
                               "(default: saved choice, else "
                               "none selected)")
        _cmd.add_argument("--effort",
                          default=None,
                          choices=tuple(e.value for e in Effort),
                          help="effort budget for the session "
                               "(default: saved choice)")
        _cmd.add_argument("--mode", default=None,
                          choices=MODE_VALUES,
                          help="session mode; build queues build "
                               "items for approval, plan/discuss "
                               "are read-only (default: saved "
                               "choice, else hybrid)")
        _cmd.add_argument("--scope", default=None,
                          help="frozen scope label for this turn")
        if _name == "hybrid":
            _cmd.add_argument("--discuss", default=None,
                              help="queue one item in the current "
                                   "mode (discuss lane unless "
                                   "--mode build); it does not run")
        if _name == "tui":
            _cmd.add_argument("--once", action="store_true",
                              help="render once and exit (testing)")
        if _name == "browser":
            _cmd.add_argument("url")
            _cmd.add_argument("--action", default="navigate")

    app_cmd = sub.add_parser(
        "app", help="Open the connected local app (loopback UI, "
                    "settings persist, keys in vault)")
    app_cmd.add_argument("--home", default=None)
    app_cmd.add_argument(
        "--workspace", default=None,
        help="open this folder in the confined loopback "
             "editor (editor.html): edit text files inside "
             "it, allowlisted terminal, Python LSP, "
             "breakpoint snapshots; not a native IDE")
    app_cmd.add_argument("--port", type=int, default=8766)
    # Internal: auto-open launchers (Tauri shell) pass a
    # short connect-code TTL; manual runs keep the 120 s
    # default. Hidden from help on purpose.
    app_cmd.add_argument("--connect-ttl", type=int,
                         default=None,
                         help=argparse.SUPPRESS)
    app_cmd.add_argument("--seconds", type=float, default=None,
                         help="stop after N seconds (testing)")
    desktop_cmd = sub.add_parser(
        "desktop",
        description="Desktop shell: chromeless app-mode window "
                    "over the loopback app. Unsigned, not a "
                    "native IDE. The native Tauri shell is "
                    "built unsigned by CI; signing and "
                    "notarization are deferred "
                    "(docs/DESKTOP.md).",
        help="Open the desktop shell: chromeless app-mode "
             "window over the loopback app (unsigned, not a "
             "native IDE; native Tauri build via CI, see "
             "docs/DESKTOP.md)")
    desktop_cmd.add_argument("--home", default=None)
    desktop_cmd.add_argument(
        "--workspace", default=None,
        help="open this folder in the confined loopback editor")
    desktop_cmd.add_argument(
        "--port", type=int, default=0,
        help="loopback port (0 = ephemeral, the default)")
    desktop_cmd.add_argument("--seconds", type=float, default=None,
                             help="stop after N seconds (testing)")
    desktop_cmd.add_argument(
        "--check", action="store_true",
        help="probe browser/icons/shortcut, launch nothing")
    desktop_cmd.add_argument(
        "--dry-run", action="store_true",
        help="print the launch plan as JSON, launch nothing")
    desktop_cmd.add_argument(
        "--detach", action="store_true",
        help="open detached and return at once (installer "
             "auto-open); connects automatically, token "
             "never printed")
    desktop_sub = desktop_cmd.add_subparsers(
        dest="desktop_command")
    _dsc = desktop_sub.add_parser(
        "shortcut", help="write OS shortcut files to a folder")
    _dsc.add_argument("--out", required=True)
    _dsc.add_argument("--force", action="store_true")
    desktop_sub.add_parser(
        "install-shortcut",
        help="install the shortcut in the standard OS place "
             "(applications menu / Start Menu / ~/Applications)")
    settings_cmd = sub.add_parser(
        "settings", help="Settings, vault keys, connectors "
                         "(plain language, no JSON editing)")
    settings_cmd.add_argument("--home", default=None)
    settings_sub = settings_cmd.add_subparsers(
        dest="action", required=True)
    settings_sub.add_parser("list")
    _set = settings_sub.add_parser("set")
    _set.add_argument("key")
    _set.add_argument("value",
                      help="choice, true/false, or comma list")
    for _name in ("vault-put", "vault-revoke",
                  "connector-enable", "connector-revoke"):
        _p = settings_sub.add_parser(_name)
        _p.add_argument("name")
        if _name == "connector-enable":
            _p.add_argument(
                "--scopes", default=None,
                help="comma list of scopes to grant, e.g. "
                     "read,send (default: read-only; "
                     "write/send are never granted silently)")

    research_cmd = sub.add_parser(
        "research", aliases=["websearch"],
        help="Built-in keyless web search and deep research "
             "(no account, no key, cited sources)")
    research_cmd.add_argument("--home", default=None)
    research_cmd.add_argument(
        "--allow-fake-ip", action="store_true",
        help="consent to fake-IP TUN DNS (198.18.0.0/15) on "
             "this network for this research run; TLS "
             "identity still verified. Prefer the per-host "
             "shape below or Settings fake-IP hosts")
    research_cmd.add_argument(
        "--allow-fake-ip-host", action="append", default=[],
        metavar="HOST",
        help="consent for this run only: exact HOST "
             "(repeatable) may resolve into 198.18.0.0/15; "
             "hosts saved in Settings fake-IP hosts are "
             "consented too")
    research_cmd.add_argument(
        "--searxng-url", default=None,
        help="your own SearXNG instance URL (connector); "
             "public instances are not used")
    research_sub = research_cmd.add_subparsers(
        dest="action", required=True)
    _search = research_sub.add_parser("search")
    _search.add_argument("query")
    _search.add_argument("--limit", type=int, default=8)
    _deep = research_sub.add_parser("deep")
    _deep.add_argument("query")
    _deep.add_argument("--subquestion", action="append",
                       default=[])
    _deep.add_argument("--max-sources", type=int, default=6)
    args = parser.parse_args()
    # Same-uid fence for keys held in env/memory: non-dumpable
    # process (Linux prctl), core dumps off. Best-effort and
    # recorded nowhere as a guarantee; see process_hardening.
    try:
        from mothership_trust.process_hardening import harden_process
        harden_process()
    except Exception:
        pass
    _ensure_heavy_imports()
    if args.command == "memory":
        return cmd_memory(args)
    if args.command == "skill":
        return cmd_skill(args)
    if args.command == "session":
        return cmd_session(args)
    if args.command == "evolve":
        return cmd_evolve(args)
    if args.command == "claims":
        return cmd_claims(args)
    if args.command == "ledger":
        return cmd_ledger(args)
    if args.command == "mcp":
        return cmd_mcp(args)
    if args.command == "wiring":
        return cmd_wiring(args)
    if args.command == "snap":
        return cmd_snap(args)
    if args.command == "budget":
        return cmd_budget(args)
    if args.command in ("decision-audit", "audit-decision"):
        return cmd_decision_audit(args)
    if args.command == "patterns":
        return cmd_patterns(args)
    if args.command == "coding":
        return cmd_coding(args)
    if args.command == "proactive":
        return cmd_proactive(args)
    if args.command == "domains":
        return cmd_domains(args)
    if args.command == "evolution":
        return cmd_evolution(args)
    if args.command == "ingest":
        return cmd_ingest(args)
    if args.command in ("hybrid", "tui", "browser"):
        return cmd_massive(args)
    if args.command == "app":
        return cmd_app(args)
    if args.command == "desktop":
        return cmd_desktop(args)
    if args.command == "settings":
        return cmd_settings(args)
    if args.command in ("research", "websearch"):
        return cmd_research(args)
    if args.command == "demo":
        import demo as _demo
        return _demo.main()
    if args.command == "doctor":
        return cmd_doctor(args)
    if args.command == "init":
        return cmd_init(args)
    if args.command == "scan":
        repo = pathlib.Path(args.repo).expanduser()
        if not repo.is_dir():
            return _human_fail(
                f"I cannot scan {repo}: not an existing "
                "folder. Nothing was scanned, so this is not "
                "a clean result.",
                "pass --repo <your project folder>")
        repo = repo.resolve()
        _mf = getattr(args, "max_context_files", None) \
            or DEFAULT_MAX_CONTEXT_FILES
        _mc = getattr(args, "max_context_chars", None) \
            or DEFAULT_MAX_CONTEXT_CHARS
        if _mf <= 0 or _mc <= 0:
            return _human_fail(
                "--max-context-files/--max-context-chars "
                "must be positive; nothing was scanned.",
                "e.g. scan --repo . --max-context-chars "
                "12000000")
        _stats = {}
        def _scan_progress(done, rel):
            if done % 50 == 0:
                print(f"scan: ingested {done} files "
                      f"(latest {rel})", file=sys.stderr,
                      flush=True)
        print(f"scan: ingesting {repo} ...", file=sys.stderr,
              flush=True)
        files = ingest_repo(repo, max_files=_mf, max_chars=_mc,
                            progress=_scan_progress,
                            stats=_stats)
        print(f"scan: {len(files)} files ingested; scanning "
              "for injection-like content ...",
              file=sys.stderr, flush=True)
        if not files:
            say("Security scan: no readable text files found "
                f"in {repo}; nothing was scanned, so this is "
                "not a clean result.")
            return 2
        _scanned_bucket = [0]
        def _injection_progress(done, _name):
            # Parallel chunks complete in bursts, so print on
            # crossing each 50-file bucket, not on hitting it.
            if done // 50 != _scanned_bucket[0] \
                    or done == len(files):
                _scanned_bucket[0] = done // 50
                print(f"scan: scanned {done}/{len(files)} "
                      "files", file=sys.stderr, flush=True)
        scan = defense.scan_files(
            files, progress=_injection_progress)
        if _stats.get("partial"):
            say("PARTIAL scan: ingest limits skipped "
                f"{_stats['skipped_too_large']} oversized and "
                f"{_stats['skipped_over_cap']} over-cap "
                "file(s); this is not a complete scan of "
                "the repo.")
        for line in defense.human_report(scan):
            say(line)
        for finding in scan["findings"]:
            say(f"  {finding['position']} "
                f"[{finding['modality']}] "
                f"{','.join(finding['categories'])}: "
                f"{finding['excerpt']}")
        config_files = defense.workspace_trust_scan(repo)
        if config_files:
            say("Agent config files (code, not data; trust gate "
                "applies): " + ", ".join(
                    c["path"] for c in config_files))
        return 1 if (args.fail_on_findings
                     and scan["findings"]) else 0
    if args.command == "models":
        return cmd_models(args)
    if args.command == "route":
        return cmd_route(args)
    if args.command == "assist":
        return cmd_assist(args)
    if args.command == "cache":
        return cmd_cache(args)
    if args.command == "fix":
        if not args.task and not args.task_file:
            parser.error("fix needs --task or --task-file")
        try:
            return cmd_fix(args)
        except git_executor.GitExecutorError as exc:
            msg = str(exc)
            if "already exists; refusing to reuse" in msg:
                branch = msg.split("branch ", 1)[-1].split(
                    " already exists")[0]
                hint = (f"pass --branch <new-name> to run fix "
                        f"again on a fresh work branch, or "
                        f"delete/rename the old branch first "
                        f"(git branch -D {branch}) once you have "
                        f"reviewed its changes. You may currently "
                        f"be checked out on {branch}; return with "
                        f"git checkout <your-original-branch>.")
            elif "outside the repository" in msg:
                hint = ("put --export outside the repository, "
                        "e.g. --export ../first-run-export")
            else:
                hint = ("check --repo points at a git repository "
                        "and the working tree is clean")
            return _human_fail(msg + ".", hint)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        # e.g. `neugi-mothership --help | head`: the reader
        # closed the pipe; that is not a crash or a traceback.
        try:
            sys.stdout.close()
        except Exception:
            pass
        sys.exit(141)

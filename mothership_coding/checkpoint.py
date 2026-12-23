"""Shadow-git checkpoints + restore (Lane I).

Absorbed pattern: Gemini CLI / Cline checkpointing — snapshot the
workspace into a *separate* shadow git repository before edits, so
restore/rewind never touches the project's own history, branches
or index. Restore-files and restore-all are distinct operations;
every restore needs a human stamp bound to the checkpoint id and
the exact file list, and a fresh safety checkpoint of the current
state is taken first so a restore is itself undoable.

Fail-closed: no git binary, shadow dir inside the workspace, or a
checkpoint id that does not resolve in the shadow repo all refuse.
The project's .git is excluded from snapshots and never written.

Ignored and secret files never enter a snapshot (21 Dec 2026
lane D, reversing the old ``add -f``): the workspace .gitignore
is respected, and secret-shaped paths (.env*, *.pem/*.key,
SSH private keys, credential files, .aws/.ssh dirs) are
excluded even when nothing ignores them. A path that becomes
ignored or secret-shaped after an older snapshot is untracked
from the shadow index on the next snapshot, restore-all never
deletes or overwrites ignored/secret files, and an explicit
restore of a secret path refuses. Trade-off, stated plainly:
an ignored file is outside the rewind timeline by design, so
restore-all leaves its current content exactly as it is.
"""
import os
import pathlib
import stat
import shutil
import subprocess

from ._common import CodingError, require_approval, safe_relpath

__all__ = ["ShadowCheckpoints"]

_EXCLUDES = [".git", "__pycache__", "node_modules", ".venv",
             "*.pyc", ".DS_Store"]
# Secret-shaped paths: excluded from every snapshot even
# when the workspace does not ignore them. .env.example is
# excluded too (safe side; templates are cheap to recreate,
# a leaked real .env in a shadow repo is not).
_SECRET_EXCLUDES = [
    ".env", ".env.*", "**/.env", "**/.env.*",
    "*.pem", "*.key", "*.p12", "*.pfx",
    "id_rsa*", "id_ed25519*", "id_ecdsa*", "id_dsa*",
    ".netrc", ".git-credentials", ".npmrc", ".pypirc",
    "credentials.json", "service-account*.json",
    ".aws/", ".ssh/", "**/.aws/", "**/.ssh/"]
_SECRET_BASENAMES = {".netrc", ".git-credentials", ".npmrc",
                     ".pypirc", "credentials.json"}
_SECRET_SUFFIXES = (".pem", ".key", ".p12", ".pfx")
_SECRET_PREFIXES = ("id_rsa", "id_ed25519", "id_ecdsa",
                    "id_dsa", "service-account")


def _is_secret(rel):
    parts = [part for part in str(rel).split("/") if part]
    if not parts:
        return False
    if any(part in (".aws", ".ssh") for part in parts):
        return True
    base = parts[-1]
    return (base == ".env" or base.startswith(".env.")
            or base in _SECRET_BASENAMES
            or base.endswith(_SECRET_SUFFIXES)
            or base.startswith(_SECRET_PREFIXES))




class ShadowCheckpoints:
    def __init__(self, workspace, shadow_dir, max_checkpoints=50):
        self.workspace = pathlib.Path(workspace).resolve()
        self.shadow = pathlib.Path(shadow_dir).resolve()
        if not self.workspace.is_dir():
            raise CodingError("workspace is not a directory")
        if self.shadow == self.workspace or self.workspace in \
                self.shadow.parents:
            raise CodingError(
                "shadow dir must live outside the workspace "
                "(otherwise snapshots snapshot themselves)")
        if shutil.which("git") is None:
            raise CodingError("git binary not found; checkpoints "
                              "unavailable (fail-closed)")
        if max_checkpoints < 1:
            raise CodingError("max_checkpoints must be positive")
        self.max_checkpoints = max_checkpoints
        self.shadow.mkdir(parents=True, exist_ok=True)
        if not (self.shadow / "HEAD").exists():
            self._git("init", "--bare", str(self.shadow), raw=True)
        # The shadow repo is ours: keep its info/exclude at
        # the current exclude set, so a shadow created by an
        # older version gains the secret patterns too.
        info = self.shadow / "info"
        info.mkdir(exist_ok=True)
        exclude_file = info / "exclude"
        existing = exclude_file.read_text(
            encoding="utf-8", errors="replace") \
            if exclude_file.exists() else ""
        lines = [line.strip() for line in
                 existing.splitlines() if line.strip()]
        for pattern in _EXCLUDES + _SECRET_EXCLUDES:
            if pattern not in lines:
                lines.append(pattern)
        exclude_file.write_text(
            "\n".join(lines) + "\n", encoding="utf-8",
            newline="\n")

    def _git(self, *args, raw=False, check=True,
             stdin=None):
        env = {k: os.environ[k] for k in
               ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
        env.update({"GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_CONFIG_GLOBAL": os.devnull,
                    "GIT_TERMINAL_PROMPT": "0",
                    "GIT_AUTHOR_NAME": "NeuGI MotherShip",
                    "GIT_AUTHOR_EMAIL": "mothership@localhost",
                    "GIT_COMMITTER_NAME": "NeuGI MotherShip",
                    "GIT_COMMITTER_EMAIL": "mothership@localhost"})
        neutral = ["-c", "core.hooksPath=" + os.devnull,
                   "-c", "diff.external=", "-c", "core.fsmonitor=",
                   "-c", "core.pager=cat",
                   "-c", "protocol.ext.allow=never"]
        cmd = ["git"] + neutral if raw else [
            "git", f"--git-dir={self.shadow}",
            f"--work-tree={self.workspace}"] + neutral
        proc = subprocess.run(cmd + list(args), capture_output=True,
                              text=True, env=env, timeout=120,
                              input=stdin,
                                  encoding="utf-8", errors="replace")
        if check and proc.returncode != 0:
            raise CodingError(
                f"shadow git {' '.join(args[:2])} failed: "
                f"{proc.stderr.strip()[:300]}")
        return proc

    def _ignored(self, paths):
        """Subset of paths git ignores right now.

        --no-index: a path tracked by an older snapshot but
        ignored today still counts, so it can be untracked
        instead of riding along forever."""
        paths = [p for p in paths if p]
        if not paths:
            return set()
        proc = self._git(
            "check-ignore", "-z", "--no-index", "--stdin",
            check=False, stdin="\x00".join(paths) + "\x00")
        if proc.returncode not in (0, 1):
            return set()
        return set(proc.stdout.split("\x00")) - {""}

    def _through_reparse(self, cached):
        """Paths whose ancestor chain inside the workspace
        contains a symlink or Windows junction/reparse point.
        git add -A follows junctions as directories, so a
        junction to outside the workspace would otherwise
        snapshot (and later restore) files outside it."""
        bad = []
        root = self.workspace
        for rel in cached:
            cur = (root / rel).parent
            while cur != root and root in cur.parents:
                try:
                    info = cur.lstat()
                except OSError:
                    break
                reparse = bool(
                    getattr(info, "st_file_attributes", 0)
                    & getattr(stat,
                              "FILE_ATTRIBUTE_REPARSE_POINT", 0))
                if reparse or stat.S_ISLNK(info.st_mode):
                    bad.append(rel)
                    break
                cur = cur.parent
        return bad

    def _stage(self):
        """Stage the snapshot tree: ignored + secret out.

        No -f and no pathspec excludes (git refuses an
        add whose explicit pathspec names an ignored
        path): workspace .gitignore plus the shadow
        info/exclude (which carries the secret patterns,
        refreshed on every open) decide what is ignored,
        and the sweep below untracks anything secret or
        newly ignored that an older snapshot tracked. A
        path an older snapshot tracked that is ignored or
        secret-shaped today is removed from the shadow
        index only (rm --cached; the worktree file is
        never touched)."""
        self._git("add", "-A", "--", ".")
        cached = [p for p in self._git(
            "ls-files", "-z", "--cached").stdout.split("\x00")
            if p]
        ignored = self._ignored(cached)
        drop = [p for p in cached
                if p in ignored or _is_secret(p)]
        drop += [p for p in self._through_reparse(cached)
                 if p not in drop]
        for at in range(0, len(drop), 200):
            self._git("rm", "--cached", "-q", "-f",
                      "--ignore-unmatch", "--",
                      *drop[at:at + 200])

    def snapshot(self, label="checkpoint"):
        """Commit current workspace state to the shadow repo.
        Returns the checkpoint id (commit hash). Identical state
        still creates a labelled checkpoint (empty commit) so the
        timeline matches the agent's steps. Ignored and
        secret-shaped files are never included."""
        if not isinstance(label, str) or not label.strip():
            raise CodingError("checkpoint label required")
        self._stage()
        self._git("commit", "--allow-empty", "-m", label.strip()[:200])
        cid = self._git("rev-parse", "HEAD").stdout.strip()
        # Pruning rewrites kept commit ids; return the post-prune
        # HEAD id so the id handed back always resolves (P0-1).
        return self._prune() or cid

    def auto_snapshot(self, label="Auto checkpoint"):
        """Snapshot only when the tree actually changed.

        Returns the new checkpoint id, or None when the
        staged tree is byte-identical to the newest
        checkpoint (the common chat-turn case: nothing in
        the workspace moved, so the timeline must not fill
        with empty auto rows). Same ignore/secret rules and
        same prune cap as a manual snapshot."""
        if not isinstance(label, str) or not label.strip():
            raise CodingError("checkpoint label required")
        self._stage()
        tree = self._git("write-tree").stdout.strip()
        head = self._git("rev-parse", "--verify", "-q",
                         "HEAD^{tree}", check=False)
        if head.returncode == 0 and \
                head.stdout.strip() == tree:
            # Shadow index only; the worktree is untouched.
            self._git("reset", "-q", check=False)
            return None
        self._git("commit", "-m", label.strip()[:200])
        cid = self._git("rev-parse", "HEAD").stdout.strip()
        return self._prune() or cid

    def list(self, limit=20):
        proc = self._git("log", f"-{int(limit)}",
                         "--format=%H%x09%ct%x09%s", check=False)
        if proc.returncode != 0:
            return []
        out = []
        for line in proc.stdout.splitlines():
            parts = line.split("\t", 2)
            if len(parts) == 3:
                out.append({"id": parts[0], "ts": int(parts[1]),
                            "label": parts[2]})
        return out

    def _resolve(self, checkpoint_id):
        if not isinstance(checkpoint_id, str) \
                or not checkpoint_id.strip():
            raise CodingError("checkpoint id required")
        proc = self._git("rev-parse", "--verify",
                         f"{checkpoint_id.strip()}^{{commit}}",
                         check=False)
        if proc.returncode != 0:
            raise CodingError(
                f"checkpoint does not exist in shadow repo: "
                f"{checkpoint_id}")
        return proc.stdout.strip()

    def restore(self, checkpoint_id, provenance, files=None):
        """Restore files (or whole workspace when files=None) from a
        checkpoint. Human stamp bound to {checkpoint, files}; a
        safety snapshot of the current state is taken first and its
        id returned, so the restore can itself be undone."""
        cid = self._resolve(checkpoint_id)
        rel_files = None
        if files is not None:
            if not files:
                raise CodingError("restore files list is empty")
            rel_files = [safe_relpath(f) for f in files]
            secret = [f for f in rel_files if _is_secret(f)]
            if secret:
                raise CodingError(
                    "checkpoint restore refuses secret-shaped "
                    "paths (" + ", ".join(secret[:3]) + "); "
                    "secrets live outside the timeline")
        if rel_files is not None:
            through = self._through_reparse(rel_files)
            if through:
                raise CodingError(
                    "checkpoint restore refuses paths through "
                    "a junction/symlink (" +
                    ", ".join(through[:3]) +
                    "); refusing to write outside the workspace")
        else:
            in_ckpt_early = [p for p in self._git(
                "ls-tree", "-r", "-z", "--name-only", cid
            ).stdout.split("\x00") if p]
            through = self._through_reparse(in_ckpt_early)
            if through:
                raise CodingError(
                    "checkpoint restore refuses paths through "
                    "a junction/symlink (" +
                    ", ".join(through[:3]) +
                    "); refusing to write outside the workspace")
        require_approval(
            provenance, "coding:restore", cid,
            {"checkpoint": cid, "files": rel_files},
            "restore from checkpoint")
        # Safety snapshot with pruning suspended (P0-1): prune
        # rewrites kept ids, and the checkpoint being restored
        # must still resolve afterwards. Prune once at the end;
        # the returned safety id is the post-prune id.
        old_max = self.max_checkpoints
        self.max_checkpoints = old_max + 1000000
        try:
            safety = self.snapshot(
                f"pre-restore safety (before {cid[:12]})")
        finally:
            self.max_checkpoints = old_max
        if rel_files is None:
            # Remove files added since the checkpoint, then
            # check out. -z parsing: names with spaces
            # survive. --exclude-standard + the secret
            # filter: ignored and secret-shaped files are
            # outside the timeline, so restore-all never
            # deletes or overwrites them (lane D). Symlinks
            # added since are removed, not left behind,
            # unless they are ignored/secret paths.
            current = {p for p in self._git(
                "ls-files", "-z", "--others", "--cached",
                "--exclude-standard"
            ).stdout.split("\x00") if p
                and not _is_secret(p)}
            for dirpath, dirnames, filenames in os.walk(
                    self.workspace):
                rel_dir = pathlib.Path(dirpath).relative_to(
                    self.workspace)
                from mothership_portable_lock import (
                    is_reparse_point)
                dirnames[:] = [d for d in dirnames
                               if d not in (".git", "__pycache__",
                                            "node_modules", ".venv",
                                            ".aws", ".ssh")
                               and not is_reparse_point(
                                   pathlib.Path(dirpath) / d)]
                for name in list(dirnames) + list(filenames):
                    cand = pathlib.Path(dirpath) / name
                    if cand.is_symlink() or is_reparse_point(cand):
                        rel = ((rel_dir / name).as_posix()
                               if str(rel_dir) != "."
                               else name)
                        if not _is_secret(rel):
                            current.add(rel)
            current -= self._ignored(sorted(current))
            in_ckpt = {p for p in self._git(
                "ls-tree", "-r", "-z", "--name-only", cid
            ).stdout.split("\x00") if p}
            # An older checkpoint may still hold a path that
            # is secret-shaped or ignored today: it is not
            # written back over the current file.
            checkout_files = sorted(
                p for p in in_ckpt - self._ignored(
                    sorted(in_ckpt))
                if not _is_secret(p))
            for extra in sorted(current - in_ckpt):
                from mothership_workspace.confined_fs import (
                    is_git_component)
                if any(is_git_component(seg)
                       for seg in extra.split("/")):
                    continue
                target = self.workspace / extra
                from mothership_portable_lock import (
                    is_reparse_point)
                if is_reparse_point(target) \
                        and not target.is_symlink():
                    # Junction: remove the link itself only,
                    # never descend into its target.
                    try:
                        target.rmdir()
                    except OSError:
                        pass
                elif target.is_symlink() or target.is_file():
                    # Never unlink through a reparse ancestor.
                    if not self._through_reparse([extra]):
                        target.unlink()
            # A path that is a symlink now but a file in the
            # checkpoint must not be written through.
            for rel in checkout_files:
                target = self.workspace / rel
                from mothership_portable_lock import (
                    is_reparse_point)
                if target.is_symlink():
                    target.unlink()
                elif is_reparse_point(target):
                    try:
                        target.rmdir()
                    except OSError:
                        pass
            for at in range(0, len(checkout_files), 200):
                self._git("checkout", cid, "--",
                          *checkout_files[at:at + 200])
        else:
            for at in range(0, len(rel_files), 200):
                self._git("checkout", cid, "--",
                          *rel_files[at:at + 200])
        safety = self._prune() or safety
        return {"restored_from": cid, "files": rel_files,
                "safety_checkpoint": safety}

    def _prune(self):
        """Cap history length without touching the workspace.

        P0-1: the old prune ran ``checkout --orphan`` with
        ``--work-tree=<workspace>``, writing an old checkpoint
        over live work and orphaning the newest checkpoint id.
        Now: build a new root commit from the oldest kept tree
        with ``commit-tree`` (plumbing; no work-tree writes),
        replay the kept commits' trees/messages/parents on top,
        then ``update-ref`` the branch. The newest tree — and
        therefore the id ``snapshot()`` just returned — is
        preserved byte-for-byte, and no workspace file is read
        or written by pruning. Best-effort: pruning never fails
        a snapshot; on any error the branch is left as it was.
        """
        try:
            count = int(self._git("rev-list", "--count", "HEAD")
                        .stdout.strip() or 0)
            if count <= self.max_checkpoints:
                return None
            branch = self._git(
                "symbolic-ref", "--short", "HEAD",
                check=False).stdout.strip() or "master"
            kept = self._git(
                "rev-list", "--reverse",
                f"-{self.max_checkpoints}", "HEAD"
            ).stdout.split()
            if not kept:
                return None
            parent = None
            for commit in kept:
                tree = self._git(
                    "rev-parse", f"{commit}^{{tree}}").stdout.strip()
                message = self._git(
                    "log", "-1", "--format=%B", commit).stdout
                args = ["commit-tree", tree]
                if parent is not None:
                    args += ["-p", parent]
                args += ["-m", message.strip() or "checkpoint"]
                parent = self._git(*args).stdout.strip()
            # Only move the branch once the whole chain exists.
            self._git("update-ref", f"refs/heads/{branch}", parent)
            self._git("reflog", "expire", "--expire=now", "--all",
                      check=False)
            self._git("gc", "--prune=now", "--quiet", check=False)
            return parent
        except Exception:
            return None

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
"""
import os
import pathlib
import shutil
import subprocess

from ._common import CodingError, require_approval, safe_relpath

__all__ = ["ShadowCheckpoints"]

_EXCLUDES = [".git", "__pycache__", "node_modules", ".venv", "*.pyc"]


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
            info = self.shadow / "info"
            info.mkdir(exist_ok=True)
            (info / "exclude").write_text(
                "\n".join(_EXCLUDES) + "\n", encoding="utf-8", newline="\n")

    def _git(self, *args, raw=False, check=True):
        env = {k: os.environ[k] for k in
               ("PATH", "HOME", "LANG", "TMPDIR") if k in os.environ}
        env.update({"GIT_CONFIG_NOSYSTEM": "1",
                    "GIT_AUTHOR_NAME": "NeuGI MotherShip",
                    "GIT_AUTHOR_EMAIL": "mothership@localhost",
                    "GIT_COMMITTER_NAME": "NeuGI MotherShip",
                    "GIT_COMMITTER_EMAIL": "mothership@localhost"})
        cmd = ["git"] if raw else [
            "git", f"--git-dir={self.shadow}",
            f"--work-tree={self.workspace}"]
        proc = subprocess.run(cmd + list(args), capture_output=True,
                              text=True, env=env, timeout=120,
                                  encoding="utf-8", errors="replace")
        if check and proc.returncode != 0:
            raise CodingError(
                f"shadow git {' '.join(args[:2])} failed: "
                f"{proc.stderr.strip()[:300]}")
        return proc

    def snapshot(self, label="checkpoint"):
        """Commit current workspace state to the shadow repo.
        Returns the checkpoint id (commit hash). Identical state
        still creates a labelled checkpoint (empty commit) so the
        timeline matches the agent's steps."""
        if not isinstance(label, str) or not label.strip():
            raise CodingError("checkpoint label required")
        # -f: workspace .gitignore must not hide files from the
        # checkpoint (P1-9 restore-all left ignored files changed).
        # Our own excludes stay excluded via pathspec magic.
        self._git("add", "-A", "-f", "--", ".",
                  ":(exclude).git", ":(exclude).git/**",
                  ":(exclude)**/.git", ":(exclude)**/.git/**",
                  ":(exclude)__pycache__", ":(exclude)**/__pycache__",
                  ":(exclude)node_modules",
                  ":(exclude)**/node_modules", ":(exclude).venv",
                  ":(exclude)**/.venv", ":(exclude)*.pyc",
                  ":(exclude)**/*.pyc")
        self._git("commit", "--allow-empty", "-m", label.strip()[:200])
        cid = self._git("rev-parse", "HEAD").stdout.strip()
        # Pruning rewrites kept commit ids; return the post-prune
        # HEAD id so the id handed back always resolves (P0-1).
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
            # Remove files added since the checkpoint, then check
            # out. -z parsing (P1-9): names with spaces survive;
            # no --exclude-standard, so ignored files are seen;
            # symlinks added since are removed, not left behind.
            current = set(self._git(
                "ls-files", "-z", "--others", "--cached",
                "--exclude=.git", "--exclude=**/.git",
                "--exclude=__pycache__",
                "--exclude=**/__pycache__",
                "--exclude=node_modules",
                "--exclude=**/node_modules",
                "--exclude=.venv", "--exclude=**/.venv",
                "--exclude=*.pyc", "--exclude=**/*.pyc"
            ).stdout.split("\x00")) - {""}
            # ls-files never lists a symlink-to-dir as a file in
            # some states; walk the tree for symlinks explicitly.
            for dirpath, dirnames, filenames in os.walk(
                    self.workspace):
                rel_dir = pathlib.Path(dirpath).relative_to(
                    self.workspace)
                dirnames[:] = [d for d in dirnames
                               if d not in (".git", "__pycache__",
                                            "node_modules", ".venv")]
                for name in list(dirnames) + list(filenames):
                    cand = pathlib.Path(dirpath) / name
                    if cand.is_symlink():
                        current.add(
                            (rel_dir / name).as_posix()
                            if str(rel_dir) != "." else name)
            in_ckpt = set(self._git(
                "ls-tree", "-r", "-z", "--name-only", cid
            ).stdout.split("\x00")) - {""}
            for extra in sorted(current - in_ckpt):
                from mothership_workspace.confined_fs import (
                    is_git_component)
                if any(is_git_component(seg)
                       for seg in extra.split("/")):
                    continue
                target = self.workspace / extra
                if target.is_symlink() or target.is_file():
                    target.unlink()
            # A path that is a symlink now but a file in the
            # checkpoint must not be written through.
            for rel in sorted(in_ckpt):
                target = self.workspace / rel
                if target.is_symlink():
                    target.unlink()
            self._git("checkout", cid, "--", ".")
        else:
            self._git("checkout", cid, "--", *rel_files)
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

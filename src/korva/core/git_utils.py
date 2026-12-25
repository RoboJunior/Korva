"""Lightweight subprocess wrappers for Git metadata and incremental diffs."""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any


def _run_git(repo_root: Path, args: list[str]) -> str | None:
    """Execute a git command inside `repo_root` and return stdout or None."""
    try:
        proc = subprocess.run(
            ["git", *args],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return proc.stdout.strip()


def is_git_repo(repo_root: Path) -> bool:
    """Return True if `repo_root` is inside a valid Git working tree."""
    return _run_git(repo_root, ["rev-parse", "--is-inside-work-tree"]) == "true"


def get_head_commit(repo_root: Path) -> str:
    """Return the short HEAD commit SHA or `'uncommitted'` if unavailable."""
    sha = _run_git(repo_root, ["rev-parse", "--short=12", "HEAD"])
    return sha or "uncommitted"


def get_current_branch(repo_root: Path) -> str:
    """Return the current Git branch name or `'detached'` if unavailable."""
    branch = _run_git(repo_root, ["rev-parse", "--abbrev-ref", "HEAD"])
    return branch or "detached"


def get_staged_files(repo_root: Path) -> list[str]:
    """Return repo-relative paths of currently staged (added/modified) files."""
    out = _run_git(repo_root, ["diff", "--cached", "--name-only", "--diff-filter=ACM"])
    if not out:
        return []
    return sorted(
        line.strip().replace("\\", "/") for line in out.splitlines() if line.strip()
    )


def get_working_diff_stats(
    repo_root: Path, since_commit: str | None = None
) -> dict[str, Any]:
    """Return changed file paths and approximate changed line count since checkpoint."""
    files: set[str] = set()
    changed_lines = 0

    def _parse_numstat(output: str | None) -> None:
        nonlocal changed_lines
        if not output:
            return
        for line in output.splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                added, deleted, path = parts
                if added.isdigit():
                    changed_lines += int(added)
                if deleted.isdigit():
                    changed_lines += int(deleted)
                files.add(path.strip().replace("\\", "/"))

    if since_commit and since_commit != "uncommitted":
        _parse_numstat(
            _run_git(repo_root, ["diff", "--numstat", f"{since_commit}..HEAD"])
        )
    _parse_numstat(_run_git(repo_root, ["diff", "--numstat"]))
    _parse_numstat(_run_git(repo_root, ["diff", "--cached", "--numstat"]))

    untracked = (
        _run_git(repo_root, ["ls-files", "--others", "--exclude-standard"]) or ""
    )
    for line in untracked.splitlines():
        rel = line.strip().replace("\\", "/")
        if not rel or rel.startswith(".korva/"):
            continue
        files.add(rel)
        abs_p = repo_root / rel
        if abs_p.exists() and abs_p.is_file():
            changed_lines += abs_p.read_bytes().count(b"\n") + 1

    return {
        "changed_files": sorted(files),
        "changed_lines": changed_lines,
    }


def get_changed_files_since(repo_root: Path, since_commit: str) -> list[str] | None:
    """Return repo-relative paths changed since `since_commit` plus working tree."""
    if not since_commit or since_commit == "uncommitted":
        return None
    committed = _run_git(repo_root, ["diff", "--name-only", f"{since_commit}..HEAD"])
    if committed is None:
        return None
    unstaged = _run_git(repo_root, ["diff", "--name-only"]) or ""
    staged = _run_git(repo_root, ["diff", "--cached", "--name-only"]) or ""
    untracked = (
        _run_git(repo_root, ["ls-files", "--others", "--exclude-standard"]) or ""
    )
    paths = {
        line.strip().replace("\\", "/")
        for block in (committed, unstaged, staged, untracked)
        for line in block.splitlines()
        if line.strip()
    }
    return sorted(paths)

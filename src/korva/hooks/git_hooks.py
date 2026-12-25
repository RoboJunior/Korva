"""Cross-platform project-level Git hook installer (`core.hooksPath`)."""

from __future__ import annotations

import os
import stat
import subprocess
from pathlib import Path

from korva.core.git_utils import is_git_repo
from korva.core.models import HookEntry, HooksFile
from korva.core.paths import FactoryPaths


def _render_hook_script(entries: list[HookEntry], hook_name: str) -> str:
    lines = [
        "#!/bin/sh",
        f"# Managed by korva ({hook_name}) do not edit manually.",
    ]
    for entry in entries:
        if entry.blocking:
            lines.append(f"{entry.command} || exit $?")
        else:
            lines.append(f"{entry.command} >/dev/null 2>&1 || true")
    return "\n".join(lines) + "\n"


def install_git_hooks(paths: FactoryPaths, hooks: HooksFile) -> list[Path]:
    """Write versioned hook scripts under `.korva/hooks/` and wire Git."""
    hooks_dir = paths.factory_dir / "hooks"
    hooks_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    mapping = [
        ("pre-commit", hooks.git_pre_commit),
        ("post-commit", hooks.git_post_commit),
    ]
    for hook_name, entries in mapping:
        if not entries:
            continue
        hook_path = hooks_dir / hook_name
        hook_path.write_text(
            _render_hook_script(entries, hook_name),
            encoding="utf-8",
            newline="\n",
        )
        if os.name != "nt":
            mode = hook_path.stat().st_mode
            hook_path.chmod(mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        written.append(hook_path)

    if written and is_git_repo(paths.repo_root):
        subprocess.run(
            ["git", "config", "core.hooksPath", ".korva/hooks"],
            cwd=paths.repo_root,
            capture_output=True,
            check=False,
            timeout=5,
        )
    return written

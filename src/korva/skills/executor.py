"""Restricted-environment subprocess executor and verifier for code-based skills."""

from __future__ import annotations

import os
import shlex
import subprocess
import sys
from typing import Any

from korva.core.paths import FactoryPaths
from korva.skills.registry import LoadedSkill

SAFE_ENV_KEYS = frozenset(
    {
        "PATH",
        "SYSTEMROOT",
        "PATHEXT",
        "COMSPEC",
        "WINDIR",
        "TEMP",
        "TMP",
        "HOME",
        "USERPROFILE",
        "LANG",
        "LC_ALL",
        "PYTHONIOENCODING",
    }
)


def build_restricted_env(allow_env: list[str]) -> dict[str, str]:
    """Build a stripped environment preventing accidental credential leakage."""
    allowed = SAFE_ENV_KEYS | set(allow_env)
    env = {
        key: val
        for key, val in os.environ.items()
        if key.upper() in allowed or key in allowed
    }
    env["PYTHONIOENCODING"] = "utf-8"
    env["SF_SANDBOXED"] = "1"
    return env


def _build_command(skill: LoadedSkill, args: list[str]) -> list[str]:
    entry = str(skill.entrypoint_path)
    runtime = skill.manifest.runtime
    if runtime == "python":
        return [sys.executable, entry, *args]
    if runtime == "powershell":
        return [
            "powershell",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            entry,
            *args,
        ]
    return ["sh", entry, *args]


def run_skill(
    paths: FactoryPaths,
    skill: LoadedSkill,
    *,
    args: list[str] | None = None,
    dry_run: bool = False,
) -> dict[str, Any]:
    """Execute a validated skill in a restricted, timeout-enforced subprocess."""
    entry_path = skill.entrypoint_path
    if not entry_path.exists():
        raise FileNotFoundError(f"Skill entrypoint not found: {entry_path}")

    # Prevent path traversal outside skill_dir
    if skill.skill_dir not in entry_path.parents and entry_path != skill.skill_dir:
        raise ValueError(
            f"Skill entrypoint '{skill.manifest.entrypoint}' escapes skill directory."
        )

    cmd = _build_command(skill, args or [])
    if dry_run:
        return {
            "status": "dry_run",
            "skill_id": skill.manifest.id,
            "scope": skill.resolved_scope,
            "command": cmd,
            "timeout_seconds": skill.manifest.timeout_seconds,
            "cwd": str(paths.repo_root),
        }

    env = build_restricted_env(skill.manifest.allow_env)
    env["KORVA_REPO_ROOT"] = str(paths.repo_root)
    try:
        proc = subprocess.run(
            cmd,
            cwd=paths.repo_root,
            env=env,
            capture_output=True,
            text=True,
            timeout=skill.manifest.timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        return {
            "status": "timeout",
            "skill_id": skill.manifest.id,
            "exit_code": 124,
            "stdout": str(exc.stdout or ""),
            "stderr": (f"Skill exceeded timeout of {skill.manifest.timeout_seconds}s."),
        }

    return {
        "status": "ok" if proc.returncode == 0 else "failed",
        "skill_id": skill.manifest.id,
        "scope": skill.resolved_scope,
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }


def test_skill(skill: LoadedSkill) -> dict[str, Any]:
    """Run a skill's configured verification test command before approval."""
    test_cmd = skill.manifest.test_command
    if not test_cmd:
        return {
            "status": "skipped",
            "skill_id": skill.manifest.id,
            "exit_code": 0,
            "message": "No test_command configured in skill.yaml.",
        }

    parts = shlex.split(test_cmd)
    if parts and parts[0] == "pytest":
        parts = [sys.executable, "-m", "pytest", *parts[1:]]
    elif parts and parts[0] == "python":
        parts = [sys.executable, *parts[1:]]

    env = build_restricted_env(skill.manifest.allow_env)
    env["PYTHONPATH"] = str(skill.skill_dir)
    proc = subprocess.run(
        parts,
        cwd=skill.skill_dir,
        env=env,
        capture_output=True,
        text=True,
        timeout=max(30, skill.manifest.timeout_seconds),
        check=False,
    )
    return {
        "status": "passed" if proc.returncode == 0 else "failed",
        "skill_id": skill.manifest.id,
        "exit_code": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr,
    }

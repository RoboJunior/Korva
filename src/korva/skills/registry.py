"""Discover, load, and scaffold project and universal code-based skills."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

import yaml

from korva.core.models import SkillManifest, SkillRuntime
from korva.core.paths import FactoryPaths
from korva.core.state import save_yaml_model


@dataclass(frozen=True)
class LoadedSkill:
    """A validated skill manifest paired with its directory on disk."""

    manifest: SkillManifest
    skill_dir: Path
    resolved_scope: Literal["project", "universal"]

    @property
    def entrypoint_path(self) -> Path:
        """Return absolute path to the skill's executable script."""
        return (self.skill_dir / self.manifest.entrypoint).resolve()


def discover_skills(paths: FactoryPaths) -> dict[str, LoadedSkill]:
    """Load skills from universal then project dirs (project overrides universal)."""
    found: dict[str, LoadedSkill] = {}
    search_roots: list[tuple[Literal["project", "universal"], Path]] = [
        ("universal", paths.universal_skills_dir),
        ("project", paths.skills_dir),
    ]
    for scope_name, root in search_roots:
        if not root.exists():
            continue
        for candidate in sorted(root.iterdir()):
            manifest_file = candidate / "skill.yaml"
            if not candidate.is_dir() or not manifest_file.exists():
                continue
            raw = yaml.safe_load(manifest_file.read_text(encoding="utf-8"))
            if not raw:
                continue
            manifest = SkillManifest.model_validate(raw)
            found[manifest.id] = LoadedSkill(
                manifest=manifest,
                skill_dir=candidate.resolve(),
                resolved_scope=scope_name,
            )
    return found


def scaffold_skill(
    paths: FactoryPaths,
    *,
    skill_id: str,
    description: str,
    runtime: SkillRuntime = "python",
    scope: Literal["project", "universal"] = "project",
) -> LoadedSkill:
    """Create a starter skill directory with `skill.yaml`, script, and smoke test."""
    base_dir = paths.universal_skills_dir if scope == "universal" else paths.skills_dir
    skill_dir = base_dir / skill_id
    skill_dir.mkdir(parents=True, exist_ok=True)

    if runtime == "python":
        entrypoint = "run.py"
        script_body = (
            '"""KORVA code-based skill."""\n\n'
            "from __future__ import annotations\n\n"
            "import sys\n\n\n"
            "def main(argv: list[str]) -> int:\n"
            '    """Run skill logic."""\n'
            '    print(f"Skill executed with args: {argv}")\n'
            "    return 0\n\n\n"
            'if __name__ == "__main__":\n'
            "    raise SystemExit(main(sys.argv[1:]))\n"
        )
        test_body = (
            '"""Verification test for code-based skill."""\n\n'
            "from run import main\n\n\n"
            "def test_skill_smoke() -> None:\n"
            "    assert main([]) == 0\n"
        )
        (skill_dir / "test_run.py").write_text(test_body, encoding="utf-8")
        test_cmd: str | None = "pytest test_run.py"
    elif runtime == "powershell":
        entrypoint = "run.ps1"
        script_body = 'Write-Output "Skill executed"\nexit 0\n'
        test_cmd = None
    else:
        entrypoint = "run.sh"
        script_body = '#!/bin/sh\necho "Skill executed"\nexit 0\n'
        test_cmd = None

    (skill_dir / entrypoint).write_text(script_body, encoding="utf-8", newline="\n")
    manifest = SkillManifest(
        id=skill_id,
        description=description,
        scope=scope,
        entrypoint=entrypoint,
        runtime=runtime,
        test_command=test_cmd,
    )
    save_yaml_model(skill_dir / "skill.yaml", manifest)
    return LoadedSkill(
        manifest=manifest, skill_dir=skill_dir.resolve(), resolved_scope=scope
    )

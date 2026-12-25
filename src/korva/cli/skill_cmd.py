"""`korva skill` CLI commands for sandboxed project and universal code-based skills."""

from __future__ import annotations

import json
import shlex
from pathlib import Path
from typing import Literal

import typer
from rich.console import Console
from rich.table import Table

from korva.core.models import SkillRuntime
from korva.core.paths import FactoryPaths
from korva.skills.executor import run_skill, test_skill
from korva.skills.registry import discover_skills, scaffold_skill

skill_app = typer.Typer(
    help="Discover, scaffold, test, and run sandboxed code-based skills.",
    no_args_is_help=True,
)
console = Console()


@skill_app.command("list")
def skill_list_cmd(
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List available project and universal code-based skills."""
    paths = FactoryPaths.discover(repo)
    skills = discover_skills(paths)
    rows = [
        {
            "id": s.manifest.id,
            "scope": s.resolved_scope,
            "runtime": s.manifest.runtime,
            "entrypoint": s.manifest.entrypoint,
            "description": s.manifest.description,
            "triggers": s.manifest.triggers,
        }
        for s in skills.values()
    ]
    if as_json:
        typer.echo(json.dumps({"count": len(rows), "skills": rows}, indent=2))
        return
    table = Table(title=f"Code-Based Skills ({len(rows)})")
    table.add_column("ID", style="cyan")
    table.add_column("Scope")
    table.add_column("Runtime")
    table.add_column("Description")
    for r in rows:
        table.add_row(
            str(r["id"]),
            str(r["scope"]),
            str(r["runtime"]),
            str(r["description"]),
        )
    console.print(table)


@skill_app.command("add")
def skill_add_cmd(
    skill_id: str = typer.Argument(..., help="Skill slug ID (e.g. check_api_auth)."),
    desc: str = typer.Option(..., "--desc", help="Short description of the skill."),
    runtime: SkillRuntime = typer.Option(
        "python", "--runtime", help="Runtime: python | shell | powershell."
    ),
    scope: Literal["project", "universal"] = typer.Option(
        "project", "--scope", help="Scope: project | universal."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Scaffold a new code-based skill with `skill.yaml`, script, and test."""
    paths = FactoryPaths.discover(repo)
    loaded = scaffold_skill(
        paths,
        skill_id=skill_id,
        description=desc,
        runtime=runtime,
        scope=scope,
    )
    payload = {
        "status": "created",
        "id": loaded.manifest.id,
        "scope": loaded.resolved_scope,
        "skill_dir": str(loaded.skill_dir),
        "entrypoint": str(loaded.entrypoint_path),
    }
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
    else:
        console.print(
            f"[green]Created skill[/green] `{loaded.manifest.id}` at {loaded.skill_dir}"
        )


@skill_app.command("test")
def skill_test_cmd(
    skill_id: str = typer.Argument(..., help="Skill ID to verify."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Run a skill's verification tests in a restricted environment."""
    paths = FactoryPaths.discover(repo)
    skill = discover_skills(paths).get(skill_id)
    if not skill:
        typer.echo(f"Skill not found: {skill_id}", err=True)
        raise typer.Exit(code=1)
    res = test_skill(skill)
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(f"Skill `{skill_id}` test status: {res['status']}")
        if res.get("stdout"):
            console.print(res["stdout"])
        if res.get("stderr"):
            console.print(f"[red]{res['stderr']}[/red]")
    if res["exit_code"] != 0:
        raise typer.Exit(code=int(res["exit_code"]))


@skill_app.command("run")
def skill_run_cmd(
    skill_id: str = typer.Argument(..., help="Skill ID to execute."),
    args: str = typer.Option("", "--args", help="Optional arguments string."),
    dry_run: bool = typer.Option(
        False, "--dry-run", help="Print command & sandbox config without executing."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Execute a code-based skill in a timeout-enforced, stripped-env subprocess."""
    paths = FactoryPaths.discover(repo)
    skill = discover_skills(paths).get(skill_id)
    if not skill:
        typer.echo(f"Skill not found: {skill_id}", err=True)
        raise typer.Exit(code=1)
    parsed_args = shlex.split(args) if args else []
    res = run_skill(paths, skill, args=parsed_args, dry_run=dry_run)
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        if res.get("stdout"):
            typer.echo(res["stdout"].rstrip())
        if res.get("stderr"):
            typer.echo(res["stderr"].rstrip(), err=True)
    if not dry_run and res.get("exit_code", 0) != 0:
        raise typer.Exit(code=int(res["exit_code"]))

"""`korva policy` CLI commands for executable Policy-as-Python scripts."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import typer
from rich.console import Console
from rich.table import Table

from korva.core.paths import FactoryPaths
from korva.governance.policy_scripts import (
    discover_policy_scripts,
    scaffold_policy_script,
    test_policy_script,
)

policy_app = typer.Typer(
    help="List, scaffold, and test executable Python policy scripts (`check_*.py`).",
    no_args_is_help=True,
)
console = Console()


@policy_app.command("list")
def policy_list_cmd(
    staging: bool = typer.Option(
        False, "--staging", help="List staged policy scripts awaiting approval."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List active or staged executable policy scripts and their metadata."""
    paths = FactoryPaths.discover(repo)
    target_dir = paths.staged_policies_dir if staging else paths.policies_dir
    scripts = discover_policy_scripts(target_dir)
    rows = [
        {
            "id": s.meta.id,
            "title": s.meta.title,
            "severity": s.meta.severity,
            "locked": s.meta.locked,
            "applies_to": s.meta.applies_to,
            "script": s.script_path.name,
            "has_test": s.test_path is not None,
            "sha256": s.sha256[:16],
        }
        for s in scripts
    ]
    if as_json:
        typer.echo(json.dumps({"count": len(rows), "policies": rows}, indent=2))
        return
    table = Table(
        title=f"Executable Policy Scripts ({'staging' if staging else 'active'})"
    )
    table.add_column("ID", style="cyan")
    table.add_column("Severity")
    table.add_column("Locked")
    table.add_column("Test")
    table.add_column("Title")
    for r in rows:
        table.add_row(
            str(r["id"]),
            str(r["severity"]),
            "yes" if r["locked"] else "no",
            "[green]yes[/green]" if r["has_test"] else "[red]missing[/red]",
            str(r["title"]),
        )
    console.print(table)


@policy_app.command("add")
def policy_add_cmd(
    policy_id: str = typer.Argument(..., help="Policy slug ID (e.g. forbid-print)."),
    title: str = typer.Option(..., "--title", help="Human-readable rule title."),
    severity: Literal["error", "warning", "info"] = typer.Option(
        "error", "--severity", help="Rule severity: error | warning | info."
    ),
    applies_to: str = typer.Option(
        "src/**/*.py", "--applies-to", help="Comma-separated file globs."
    ),
    staging: bool = typer.Option(
        True,
        "--staging/--active",
        help="Write into `.local/staging/policies/` (default) for approval.",
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Scaffold a PEP 8 `check_<id>.py` policy script + companion pass/fail test."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    target_dir = paths.staged_policies_dir if staging else paths.policies_dir
    script_path, test_path = scaffold_policy_script(
        target_dir,
        policy_id=policy_id,
        title=title,
        severity=severity,
        applies_to=applies_to,
    )
    payload = {
        "status": "created",
        "id": policy_id,
        "staging": staging,
        "script_path": str(script_path),
        "test_path": str(test_path),
    }
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
    else:
        console.print(
            f"[green]Created policy script[/green] `{script_path.name}` + "
            f"`{test_path.name}`."
        )


@policy_app.command("test")
def policy_test_cmd(
    staging: bool = typer.Option(
        False, "--staging", help="Test staged policy scripts awaiting approval."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Run companion `test_check_*.py` verification tests for all policy scripts."""
    paths = FactoryPaths.discover(repo)
    target_dir = paths.staged_policies_dir if staging else paths.policies_dir
    scripts = discover_policy_scripts(target_dir)
    results = [test_policy_script(s) for s in scripts]
    all_passed = all(r["passed"] for r in results)

    payload = {"passed": all_passed, "count": len(results), "results": results}
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
    else:
        for r in results:
            badge = "[green]PASS[/green]" if r["passed"] else "[red]FAIL[/red]"
            console.print(f"{badge} {r['script']} ({r['policy_id']})")
            if not r["passed"] and r.get("error"):
                console.print(f"  {r['error']}")
    if not all_passed:
        raise typer.Exit(code=1)

"""`korva check` deterministic compliance, AST boundary, secret & SARIF CLI."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Literal

import typer
from rich.console import Console
from rich.table import Table

from korva.core.paths import FactoryPaths
from korva.governance.ast_rules import CheckFinding
from korva.governance.runner import run_compliance_check
from korva.governance.sarif import findings_to_sarif
from korva.graph.store import GraphStore

console = Console()


def check_command(
    staged: bool = typer.Option(
        False, "--staged", help="Check only Git-staged files (for pre-commit)."
    ),
    files: str = typer.Option(
        "", "--files", help="Comma-separated repo-relative paths to check."
    ),
    ci: bool = typer.Option(
        False, "--ci", help="CI mode: fail on warnings, drift, and org-lock issues."
    ),
    fast: bool = typer.Option(
        False, "--fast", help="Fast mode for PostEdit hooks (skip drift/org checks)."
    ),
    output_format: Literal["text", "json", "sarif"] = typer.Option(
        "text", "--format", help="Output format: text | json | sarif."
    ),
    as_json: bool = typer.Option(False, "--json", help="Shortcut for `--format json`."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
) -> None:
    """Run deterministic AST boundaries, secret scan, and adapter drift checks."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    file_list = [f.strip() for f in files.split(",") if f.strip()] or None

    with GraphStore(paths.graph_db) as store:
        report = run_compliance_check(
            paths,
            store,
            files=file_list,
            staged=staged,
            ci=ci,
            fast=fast,
        )

    findings: list[CheckFinding] = report["findings"]
    fmt = "json" if as_json else output_format

    if fmt == "sarif":
        typer.echo(json.dumps(findings_to_sarif(findings), indent=2))
    elif fmt == "json":
        payload = {
            "passed": report["passed"],
            "error_count": report["error_count"],
            "warning_count": report["warning_count"],
            "findings": [f.to_dict() for f in findings],
        }
        typer.echo(json.dumps(payload, indent=2))
    elif not findings:
        console.print("[green]All compliance checks passed (0 findings).[/green]")
    else:
        table = Table(
            title=(
                f"KORVA Check "
                f"{report['error_count']} errors, {report['warning_count']} warnings"
            )
        )
        table.add_column("Severity")
        table.add_column("Rule", style="cyan")
        table.add_column("Location")
        table.add_column("Message")
        for f in findings:
            sev = (
                f"[red]{f.severity}[/red]"
                if f.severity == "error"
                else f"[yellow]{f.severity}[/yellow]"
            )
            table.add_row(sev, f.rule_id, f"{f.file_path}:{f.line}", f.message)
        console.print(table)

    if not report["passed"]:
        raise typer.Exit(code=1)

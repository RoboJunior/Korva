"""`kova validate`, `kova review`, `kova approve`, and `kova status` CLI commands."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel

from kova.core.paths import FactoryPaths
from kova.core.state import load_config, load_state
from kova.governance.validator import (
    approve_staging,
    build_review_summary,
    validate_governance,
)
from kova.graph.store import GraphStore

console = Console()


def validate_command(
    staging: bool = typer.Option(
        False, "--staging", help="Validate `.local/staging/` instead of active files."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Validate governance YAML schemas, secret hygiene, and locked org policies."""
    paths = FactoryPaths.discover(repo)
    res = validate_governance(paths, staging=staging)
    if as_json:
        typer.echo(json.dumps(res.to_dict(), indent=2))
    elif res.valid:
        console.print(
            f"[green]Validation passed[/green] ({res.target_dir}): "
            f"{res.summary.get('policies_count', 0)} policies "
            f"({res.summary.get('locked_policies_count', 0)} locked), "
            f"{res.summary.get('architecture_rules_count', 0)} architecture rules, "
            f"{res.summary.get('hooks_count', 0)} hooks."
        )
        for warn in res.warnings:
            console.print(f"[yellow]Warning:[/yellow] {warn}")
    else:
        console.print("[red]Validation failed:[/red]")
        for err in res.errors:
            console.print(f"  - {err}")

    if not res.valid:
        raise typer.Exit(code=1)


def review_command(
    summary: bool = typer.Option(
        True, "--summary/--full", help="Show concise approval summary card."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Display a clean approval card for staged governance configs."""
    paths = FactoryPaths.discover(repo)
    data = build_review_summary(paths)
    if as_json:
        typer.echo(json.dumps(data, indent=2))
        return

    pols = data["policies"]
    locked_cnt = sum(1 for p in pols if p.get("locked"))
    arch = data["architecture_rules"]
    hooks = data["hooks"]
    hook_cnt = sum(
        len(hooks.get(k, []))
        for k in ("git_pre_commit", "git_post_commit", "agent_post_edit", "agent_stop")
    )
    status_line = "[green]VALID[/green]" if data["valid"] else "[red]INVALID[/red]"

    lines = [
        f"[bold cyan]Approval Review ({data['source'].upper()})[/bold cyan] "
        f" {status_line}",
        f"Project: [bold]{data['project_name']}[/bold] ({data['mode']})",
        f"Agents:  {', '.join(data['agents'])}",
        f"Policies: {len(pols)} total ({locked_cnt} locked org rules)",
        f"Architecture Boundaries: {len(arch)} rule(s)",
        f"Hooks: {hook_cnt} configured",
    ]
    if not summary and pols:
        lines.append("\n[bold]Policies:[/bold]")
        for p in pols:
            lines.append(f"  - [{p['severity']}] {p['id']}: {p['title']}")
    if data["errors"]:
        lines.append("\n[red]Errors blocking approval:[/red]")
        for err in data["errors"]:
            lines.append(f"  - {err}")
    console.print(Panel.fit("\n".join(lines), border_style="cyan"))


def approve_command(
    skip_hooks: bool = typer.Option(
        False, "--skip-hooks", help="Skip installing Git hooks during approval."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Approve staged governance, activate agent adapters, and install project hooks."""
    paths = FactoryPaths.discover(repo)
    try:
        res = approve_staging(paths, install_hooks=not skip_hooks)
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    if as_json:
        typer.echo(json.dumps(res, indent=2))
        return
    console.print(
        Panel.fit(
            f"[bold green]KOVA Activated "
            f"({res['project_name']})[/bold green]\n"
            f"State:   ACTIVE\n"
            f"Synced:  {', '.join(res['synced_adapter_files'])}\n"
            f"Hooks:   {', '.join(res['installed_hooks']) or 'none'}\n"
            f"Policies indexed: {res['policies_indexed']}",
            border_style="green",
        )
    )


def status_command(
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Show onboarding status, org baseline, enabled agents, and graph stats."""
    paths = FactoryPaths.discover(repo)
    config = load_config(paths)
    if not config:
        payload = {"initialized": False, "repo_root": str(paths.repo_root)}
        if as_json:
            typer.echo(json.dumps(payload, indent=2))
        else:
            console.print(
                "[yellow]KOVA is not initialized in this repo.[/yellow] "
                "Run `kova init` to get started."
            )
        return

    state = load_state(paths)
    graph_stats = {}
    if paths.graph_db.exists():
        with GraphStore(paths.graph_db) as store:
            graph_stats = store.get_stats()

    payload = {
        "initialized": True,
        "project_name": config.project_name,
        "mode": config.mode,
        "status": state.status,
        "agents": config.agents,
        "org": config.org.model_dump() if config.org else None,
        "approved_at": state.approved_at,
        "graph_stats": graph_stats,
    }
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
        return

    badge = (
        "[green]ACTIVE[/green]"
        if state.status == "ACTIVE"
        else "[yellow]PENDING_ONBOARDING[/yellow]"
    )
    console.print(
        Panel.fit(
            f"[bold]{config.project_name}[/bold] ({config.mode}) {badge}\n"
            f"Agents: {', '.join(config.agents)}\n"
            f"Org:    {config.org.repo if config.org else 'none'}\n"
            f"Graph:  {graph_stats.get('files', 0)} files, "
            f"{graph_stats.get('nodes_total', 0)} nodes, "
            f"{graph_stats.get('edges_total', 0)} edges "
            f"({graph_stats.get('enriched_nodes', 0)} enriched)",
            border_style="cyan",
        )
    )

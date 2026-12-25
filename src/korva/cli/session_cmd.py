"""`korva session` CLI commands for diff digests, Stop-hook nudges, and saving."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console

from korva.core.models import SessionSaveInput
from korva.core.paths import FactoryPaths
from korva.graph.store import GraphStore
from korva.session.tracker import (
    check_session_nudge,
    compute_session_diff,
    save_session,
)

session_app = typer.Typer(
    help="Track session evolution, run Stop-hook checks, and save session learnings.",
    no_args_is_help=True,
)
console = Console()


@session_app.command("diff")
def session_diff_cmd(
    no_refresh: bool = typer.Option(
        False, "--no-refresh", help="Skip incremental AST refresh before diffing."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Show files, AST symbol deltas, touched hubs & stale memories since last save."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        data = compute_session_diff(paths, store, refresh_ast=not no_refresh)
    if as_json:
        typer.echo(json.dumps(data, indent=2))
    else:
        console.print_json(data=data)


@session_app.command("check")
def session_check_cmd(
    nudge: bool = typer.Option(
        False, "--nudge", help="Print a concise agent nudge only if threshold met."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Sub-50ms Stop-hook signal gate checking for unlogged meaningful changes."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        res = check_session_nudge(paths, store)
    if as_json:
        typer.echo(json.dumps(res, indent=2))
        return
    if nudge:
        if res["should_nudge"]:
            typer.echo(res["message"])
        return
    if res["should_nudge"]:
        console.print(f"[yellow]{res['message']}[/yellow]")
    else:
        console.print("[green]No unlogged significant changes.[/green]")


def _load_session_json(raw: str) -> Any:
    """Parse inline JSON, `@file.json`, `-` (stdin), or over-escaped `\\"` JSON."""
    text = raw.strip()
    if text == "-":
        text = sys.stdin.read().strip()
    elif text.startswith("@"):
        text = Path(text[1:]).read_text(encoding="utf-8").strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        if '\\"' in text:
            return json.loads(text.replace('\\"', '"'))
        raise


@session_app.command("save")
def session_save_cmd(
    data_json: str | None = typer.Option(
        None,
        "--data",
        help="JSON payload, `@file.json`, or `-` (stdin) matching SessionSaveInput.",
    ),
    summary: str | None = typer.Option(
        None, "--summary", help="Short session summary (used when `--data` omitted)."
    ),
    agent: str = typer.Option("coding-agent", "--agent", help="Agent identifier."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Scrub, write timestamped session JSON, and persist structured learnings."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    try:
        if data_json:
            payload = SessionSaveInput.model_validate(_load_session_json(data_json))
        elif summary:
            payload = SessionSaveInput(summary=summary, agent=agent)
        else:
            raise ValueError("Provide either `--data '{...}'` or `--summary '...'`.")
    except Exception as exc:
        typer.echo(f"Invalid session payload: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    with GraphStore(paths.graph_db) as store:
        res = save_session(paths, store, payload)
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(
            f"[green]Session saved[/green] ({res['session_id']}): "
            f"{res['saved']['features']} features, "
            f"{res['saved']['decisions']} decisions, "
            f"{res['saved']['pitfalls']} pitfalls, "
            f"{res['saved']['preferences']} preferences."
        )

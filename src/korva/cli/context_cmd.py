"""`korva context` command for token-budgeted unified F3 context retrieval."""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.console import Console

from korva.core.paths import FactoryPaths
from korva.graph.query import build_context_pack
from korva.graph.store import GraphStore

console = Console()


def context_command(
    query: str | None = typer.Argument(None, help="Optional topic or task query."),
    files: str = typer.Option(
        "", "--files", help="Comma-separated repo-relative paths."
    ),
    depth: int = typer.Option(2, "--depth", help="Graph neighborhood hop depth."),
    max_tokens: int = typer.Option(1500, "--max-tokens", help="Strict token budget."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit compact JSON output."),
) -> None:
    """Assemble a token-budgeted F3 context pack from code, docs, and flows."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    file_list = [f.strip() for f in files.split(",") if f.strip()]
    with GraphStore(paths.graph_db) as store:
        pack = build_context_pack(
            store,
            query=query,
            files=file_list or None,
            depth=depth,
            max_tokens=max_tokens,
        )
    if as_json:
        typer.echo(json.dumps(pack, indent=2))
    else:
        console.print_json(data=pack)

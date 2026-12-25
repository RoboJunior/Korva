"""`korva visualize` CLI commands for lightweight static graph visualization."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel

from korva.visualizer.builder import generate_static_visualizer

visualize_app = typer.Typer(
    help="Generate standalone interactive architecture visualizations.",
    no_args_is_help=True,
)
console = Console()


@visualize_app.command("graph")
def visualize_graph_cmd(
    output: Path | None = typer.Option(
        None,
        "--out",
        "-o",
        help=("Optional output HTML path (defaults to .korva/.local/graph.html)."),
    ),
    refresh: bool = typer.Option(
        False,
        "--refresh",
        help="Incrementally refresh AST & docs before generating the visualization.",
    ),
    no_browser: bool = typer.Option(
        False, "--no-browser", help="Generate the HTML file without opening a browser."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
) -> None:
    """Build a standalone static HTML knowledge graph and open it locally."""
    html_path = generate_static_visualizer(
        repo=repo,
        output_path=output,
        refresh=refresh,
        open_browser=not no_browser,
    )
    console.print(
        Panel.fit(
            "[bold white]KORVA[/bold white] "
            "[dim]Engineering Intelligence Graph[/dim]\n"
            f"File: [bold cyan]{html_path}[/bold cyan]\n"
            f"URI:  [dim]{html_path.as_uri()}[/dim]",
            border_style="blue",
        )
    )

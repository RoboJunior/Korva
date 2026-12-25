"""Root Typer CLI entrypoint (`kova`) for KOVA."""

from __future__ import annotations

import typer

from kova import __version__
from kova.cli.approve_cmd import (
    approve_command,
    review_command,
    status_command,
    validate_command,
)
from kova.cli.check_cmd import check_command
from kova.cli.context_cmd import context_command
from kova.cli.graph_cmd import graph_app
from kova.cli.init_cmd import agents_app, init_command, setup_command
from kova.cli.memory_cmd import memory_app, promote_command
from kova.cli.policy_cmd import policy_app
from kova.cli.session_cmd import session_app
from kova.cli.skill_cmd import skill_app
from kova.cli.visualize_cmd import visualize_app

app = typer.Typer(
    name="kova",
    help=(
        "KOVA: Open-source engineering intelligence platform, local knowledge "
        "graph, and deterministic governance CLI for AI coding agents."
    ),
    no_args_is_help=True,
)
app.command("init")(init_command)
app.command("setup")(setup_command)
app.command("validate")(validate_command)
app.command("review")(review_command)
app.command("approve")(approve_command)
app.command("status")(status_command)
app.command("check")(check_command)
app.command("promote")(promote_command)
app.command("context")(context_command)
app.add_typer(agents_app, name="agents")
app.add_typer(graph_app, name="graph")
app.add_typer(policy_app, name="policy")
app.add_typer(session_app, name="session")
app.add_typer(memory_app, name="memory")
app.add_typer(skill_app, name="skill")
app.add_typer(visualize_app, name="visualize")


@app.command("version")
def version_cmd() -> None:
    """Print the installed kova version."""
    typer.echo(f"kova {__version__}")

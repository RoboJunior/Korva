"""Root Typer CLI entrypoint (`korva`) for KORVA."""

from __future__ import annotations

import typer

from korva import __version__
from korva.cli.approve_cmd import (
    approve_command,
    review_command,
    status_command,
    validate_command,
)
from korva.cli.check_cmd import check_command
from korva.cli.context_cmd import context_command
from korva.cli.graph_cmd import graph_app
from korva.cli.init_cmd import agents_app, init_command, setup_command
from korva.cli.memory_cmd import memory_app, promote_command
from korva.cli.policy_cmd import policy_app
from korva.cli.session_cmd import session_app
from korva.cli.skill_cmd import skill_app
from korva.cli.visualize_cmd import visualize_app

app = typer.Typer(
    name="korva",
    help=(
        "KORVA: Open-source engineering intelligence platform, local knowledge "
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
    """Print the installed korva version."""
    typer.echo(f"korva {__version__}")

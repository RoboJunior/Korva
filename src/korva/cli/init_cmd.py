"""`korva init`, `korva setup`, and `korva agents` CLI commands."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

from korva.adapters.base import AdapterContext
from korva.adapters.registry import (
    ADAPTERS,
    detect_installed_agents,
    normalize_agent_names,
    sync_adapters,
)
from korva.core.models import (
    ArchitectureFile,
    FactoryConfig,
    FactoryState,
    PoliciesFile,
)
from korva.core.org_sync import OrgBaseline, sync_org_baseline
from korva.core.paths import FactoryPaths
from korva.core.state import (
    load_config,
    load_governance_bundle,
    load_state,
    save_config,
    save_governance_bundle,
    save_state,
)
from korva.governance.validator import sync_policies_to_graph
from korva.graph.ast_indexer import refresh_code_graph
from korva.graph.doc_indexer import refresh_doc_graph
from korva.graph.enrichment import hydrate_enrichments_from_memory
from korva.graph.store import GraphStore
from korva.hooks.git_hooks import install_git_hooks
from korva.onboarding.detector import (
    build_default_hooks,
    build_default_standards,
    detect_repo_stack,
)
from korva.onboarding.runbook import (
    render_graph_guide_md,
    render_onboard_md,
)

agents_app = typer.Typer(
    help="Inspect or add coding-agent adapters for this repository.",
    no_args_is_help=True,
)
console = Console()


def _prompt_agents_interactive() -> list[str]:
    """Interactively ask the user which coding agent(s) they or their team use."""
    detected = set(detect_installed_agents())
    ordered_names = list(ADAPTERS)
    console.print("\n[bold cyan]Which coding agent(s) are you using?[/bold cyan]")
    default_indices: list[str] = []
    for idx, name in enumerate(ordered_names, start=1):
        adapter = ADAPTERS[name]
        tag = ""
        if name == "universal":
            tag = " [dim](always included)[/dim]"
            default_indices.append(str(idx))
        elif name in detected:
            tag = " [green](detected)[/green]"
            default_indices.append(str(idx))
        console.print(f"  [bold]{idx}.[/bold] {adapter.label}{tag}")

    default_str = ",".join(default_indices)
    raw = typer.prompt(
        "Select numbers or names (comma-separated, or 'all')",
        default=default_str,
    )
    chosen: list[str] = []
    for token in raw.split(","):
        tok = token.strip()
        if not tok:
            continue
        if tok.isdigit():
            pos = int(tok) - 1
            if 0 <= pos < len(ordered_names):
                chosen.append(ordered_names[pos])
            else:
                raise typer.BadParameter(f"Selection out of range: {tok}")
        else:
            chosen.append(tok)
    return normalize_agent_names(chosen)


def init_command(
    org: str | None = typer.Option(
        None,
        "--org",
        help="Optional company/org standards Git URL or local directory path.",
    ),
    org_ref: str = typer.Option(
        "main", "--org-ref", help="Git branch, tag, or commit for `--org`."
    ),
    docs: Path | None = typer.Option(
        None, "--docs", help="Optional documentation folder (MD, TXT, PDF, DOCX)."
    ),
    agents: str | None = typer.Option(
        None,
        "--agents",
        help=(
            "Comma-separated coding agents "
            "(antigravity,claude-code,cursor,copilot,universal,all)."
        ),
    ),
    non_interactive: bool = typer.Option(
        False,
        "--non-interactive",
        help="Skip interactive prompts and use auto-detected/provided values.",
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Initialize KORVA, select coding agents, and prepare onboarding."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()

    # 1. Select coding agents (explicit flag, auto-detected, or interactive prompt)
    if agents is not None:
        try:
            selected_agents = normalize_agent_names(agents.split(","))
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    elif non_interactive or as_json:
        selected_agents = detect_installed_agents()
    else:
        selected_agents = _prompt_agents_interactive()

    # 2. Optional interactive org prompt if not passed and running interactively
    org_source = org
    if org_source is None and not non_interactive and not as_json and agents is None:
        entered = typer.prompt(
            "Company/Org standards Git URL or local path (Enter to skip)",
            default="",
            show_default=False,
        ).strip()
        if entered:
            org_source = entered

    # 3. Sync optional `--org` baseline
    org_baseline: OrgBaseline | None = None
    if org_source:
        try:
            org_baseline = sync_org_baseline(paths, org_source, ref=org_ref)
        except Exception as exc:
            typer.echo(f"Failed to sync --org '{org_source}': {exc}", err=True)
            raise typer.Exit(code=1) from exc

    # 4. Detect repo stack (greenfield vs brownfield) & build AST + doc graph
    stack = detect_repo_stack(paths.repo_root)
    with GraphStore(paths.graph_db) as store:
        code_stats = refresh_code_graph(paths, store)
        doc_stats = refresh_doc_graph(paths, store, docs_dir=docs)
        hydrate_enrichments_from_memory(paths, store)
        if org_baseline:
            sync_policies_to_graph(store, org_baseline.policies)
        graph_stats = store.get_stats()
        doc_sections = store.get_nodes_by_kind("doc_section", limit=30)

    # 5. Assemble config & initial staged governance files
    config = FactoryConfig(
        project_name=paths.repo_root.name,
        mode=stack.mode,
        org=org_baseline.config if org_baseline else None,
        agents=selected_agents,
    )
    save_config(paths, config)

    policies = org_baseline.policies if org_baseline else PoliciesFile()
    standards = build_default_standards(
        stack, base=org_baseline.standards if org_baseline else None
    )
    architecture = org_baseline.architecture if org_baseline else ArchitectureFile()
    hooks = build_default_hooks(base=org_baseline.hooks if org_baseline else None)

    save_governance_bundle(
        paths.staging_dir,
        policies=policies,
        standards=standards,
        architecture=architecture,
        hooks=hooks,
    )
    if org_baseline and org_baseline.policy_scripts_dir:
        paths.staged_policies_dir.mkdir(parents=True, exist_ok=True)
        for py_file in sorted(org_baseline.policy_scripts_dir.glob("*.py")):
            shutil.copy2(py_file, paths.staged_policies_dir / py_file.name)

    # 6. Write GRAPH_GUIDE.md & tailored ONBOARD.md
    paths.graph_guide_md.write_text(
        render_graph_guide_md(), encoding="utf-8", newline="\n"
    )
    paths.onboard_md.write_text(
        render_onboard_md(
            config=config,
            stack=stack,
            policies=policies,
            graph_stats=graph_stats,
            doc_sections=doc_sections,
        ),
        encoding="utf-8",
        newline="\n",
    )

    # 7. Compile selected coding-agent adapters in PENDING_ONBOARDING state
    ctx = AdapterContext(
        repo_root=paths.repo_root,
        config=config,
        status="PENDING_ONBOARDING",
        policies=policies,
        standards=standards,
        architecture=architecture,
        hooks=hooks,
    )
    adapter_hashes = sync_adapters(ctx)

    state = FactoryState(
        status="PENDING_ONBOARDING",
        docs_dir=str(docs) if docs else None,
        adapter_hashes=adapter_hashes,
    )
    save_state(paths, state)

    result: dict[str, Any] = {
        "status": "PENDING_ONBOARDING",
        "project_name": config.project_name,
        "mode": stack.mode,
        "agents": selected_agents,
        "org": config.org.model_dump() if config.org else None,
        "generated_files": sorted(adapter_hashes),
        "onboard_md": str(paths.onboard_md),
        "graph_guide_md": str(paths.graph_guide_md),
        "code_indexed": code_stats["updated_files"],
        "docs_indexed": doc_stats["updated_docs"],
        "graph_stats": graph_stats,
    }
    if as_json:
        typer.echo(json.dumps(result, indent=2))
        return

    agents_list = ", ".join(selected_agents)
    files_list = ", ".join(sorted(adapter_hashes))
    console.print(
        Panel.fit(
            f"[bold cyan]KORVA Initialized ({stack.mode})[/bold cyan]\n"
            f"Agents configured: [bold green]{agents_list}[/bold green]\n"
            f"Generated files:   [dim]{files_list}[/dim]\n"
            f"Knowledge Graph:   {graph_stats['nodes_total']} nodes, "
            f"{graph_stats['edges_total']} edges\n\n"
            "[bold]Next step:[/bold]\n"
            "Open your coding agent and describe what you want to build or review.\n"
            "It will automatically read onboarding rules, draft your setup,\n"
            "and ask you to approve right in chat.",
            border_style="cyan",
        )
    )


def setup_command(
    agent: str | None = typer.Option(
        None,
        "--agent",
        help="Optional coding agent adapter to sync (e.g. antigravity, claude-code).",
    ),
    local: bool = typer.Option(
        False,
        "--local",
        help="Install `--agent` locally only (hidden via .git/info/exclude).",
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Post-clone teammate setup: hydrate graph.db, install hooks, and wire agent."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    config = load_config(paths)
    if not config:
        typer.echo("Project is not initialized. Run `korva init` first.", err=True)
        raise typer.Exit(code=1)

    state = load_state(paths)
    policies, standards, architecture, hooks = load_governance_bundle(paths.factory_dir)

    with GraphStore(paths.graph_db) as store:
        code_stats = refresh_code_graph(paths, store)
        doc_stats = refresh_doc_graph(paths, store)
        mem_stats = hydrate_enrichments_from_memory(paths, store)
        sync_policies_to_graph(store, policies)

    installed_hooks = [
        p.relative_to(paths.repo_root).as_posix()
        for p in install_git_hooks(paths, hooks)
    ]

    local_files: list[str] = []
    if agent:
        try:
            target_agents = normalize_agent_names([agent])
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
        ctx = AdapterContext(
            repo_root=paths.repo_root,
            config=config,
            status=state.status,
            policies=policies,
            standards=standards,
            architecture=architecture,
            hooks=hooks,
        )
        written = sync_adapters(ctx, agent_names=target_agents, local_only=local)
        local_files = sorted(written)

    summary = {
        "project_name": config.project_name,
        "status": state.status,
        "installed_hooks": installed_hooks,
        "synced_agent_files": local_files,
        **code_stats,
        **doc_stats,
        **mem_stats,
    }
    if as_json:
        typer.echo(json.dumps(summary, indent=2))
        return
    console.print(
        f"[green]Setup complete[/green] for [bold]{config.project_name}[/bold]: "
        f"hooks={len(installed_hooks)}, "
        f"hydrated_enrichments={mem_stats['hydrated_enrichments']}, "
        f"hydrated_flows={mem_stats['hydrated_flows']}."
    )


@agents_app.command("list")
def agents_list_cmd(
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List supported coding-agent adapters and whether they are enabled/detected."""
    paths = FactoryPaths.discover(repo)
    config = load_config(paths)
    enabled = set(config.agents) if config else set()
    detected = set(detect_installed_agents())

    rows = [
        {
            "name": name,
            "label": adapter.label,
            "enabled": name in enabled,
            "detected_on_machine": name in detected,
        }
        for name, adapter in ADAPTERS.items()
    ]
    if as_json:
        typer.echo(json.dumps({"agents": rows}, indent=2))
        return

    table = Table(title="Coding-Agent Adapters")
    table.add_column("Name", style="cyan")
    table.add_column("Target Files")
    table.add_column("Enabled")
    table.add_column("Detected")
    for row in rows:
        table.add_row(
            str(row["name"]),
            str(row["label"]),
            "[green]yes[/green]" if row["enabled"] else "no",
            "[green]yes[/green]" if row["detected_on_machine"] else "no",
        )
    console.print(table)


@agents_app.command("add")
def agents_add_cmd(
    name: str = typer.Argument(
        ..., help="Adapter name (e.g. antigravity, claude-code)."
    ),
    local: bool = typer.Option(
        False,
        "--local",
        help="Write adapter locally only (exclude via .git/info/exclude).",
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Add and sync a coding-agent adapter for the project or locally."""
    paths = FactoryPaths.discover(repo)
    config = load_config(paths)
    if not config:
        typer.echo("Project is not initialized. Run `korva init` first.", err=True)
        raise typer.Exit(code=1)

    try:
        normalized = normalize_agent_names([name])
    except ValueError as exc:
        typer.echo(str(exc), err=True)
        raise typer.Exit(code=1) from exc

    state = load_state(paths)
    base_dir = (
        paths.staging_dir
        if state.status == "PENDING_ONBOARDING"
        and (paths.staging_dir / "policies.yaml").exists()
        else paths.factory_dir
    )
    policies, standards, architecture, hooks = load_governance_bundle(base_dir)

    if not local:
        config.agents = normalize_agent_names([*config.agents, *normalized])
        save_config(paths, config)

    ctx = AdapterContext(
        repo_root=paths.repo_root,
        config=config,
        status=state.status,
        policies=policies,
        standards=standards,
        architecture=architecture,
        hooks=hooks,
    )
    written = sync_adapters(ctx, agent_names=normalized, local_only=local)
    if not local:
        state.adapter_hashes.update(written)
        save_state(paths, state)

    payload = {
        "added": [a for a in normalized if a != "universal"] or normalized,
        "local_only": local,
        "written_files": sorted(written),
    }
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
        return
    console.print(
        f"[green]Synced agent adapter[/green]: {', '.join(sorted(written))}"
        + (" (local only)" if local else "")
    )

"""`korva graph` CLI commands for indexing, progressive retrieval, and enrichment."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import typer
from rich.console import Console
from rich.table import Table

from korva.core.models import (
    EnrichBatchInput,
    EnrichmentInput,
    FlowInput,
    FlowStepInput,
    SemanticLinkInput,
    SemanticRelation,
)
from korva.core.paths import FactoryPaths
from korva.governance.validator import sync_active_policies_to_graph
from korva.graph.ast_indexer import refresh_code_graph
from korva.graph.doc_indexer import refresh_doc_graph
from korva.graph.enrichment import (
    apply_business_flow,
    apply_enrichment_batch,
    apply_node_enrichment,
    apply_semantic_link,
    hydrate_enrichments_from_memory,
)
from korva.graph.query import (
    analyze_impact,
    build_project_brief,
    build_repo_map,
    inspect_node,
    search_graph,
    slice_node_code,
)
from korva.graph.store import GraphStore
from korva.memory.manager import hydrate_memories_from_disk

graph_app = typer.Typer(
    help="Build, query, slice, and semantically enrich the unified knowledge graph.",
    no_args_is_help=True,
)
flow_app = typer.Typer(
    help="Manage end-to-end business flows across graph nodes.",
    no_args_is_help=True,
)
graph_app.add_typer(flow_app, name="flow")

console = Console()


def _emit(payload: dict[str, Any] | list[Any], as_json: bool) -> None:
    if as_json:
        typer.echo(json.dumps(payload, indent=2))
    else:
        console.print_json(data=payload)


def _open_store(repo: Path | None) -> tuple[FactoryPaths, GraphStore]:
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    return paths, GraphStore(paths.graph_db)


@graph_app.command("reset")
def reset_cmd(
    hard: bool = typer.Option(
        False,
        "--hard",
        help="Also delete team-shared enrichments, semantic links, and flows JSONL.",
    ),
    docs: Path | None = typer.Option(None, "--docs", help="Optional docs directory."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit compact JSON output."),
) -> None:
    """Wipe local `graph.db` and rebuild the knowledge graph from scratch."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()

    for suffix in ("", "-wal", "-shm"):
        db_file = Path(f"{paths.graph_db}{suffix}")
        if db_file.exists():
            db_file.unlink()

    cleared_memory: list[str] = []
    if hard:
        for mem_file in (
            paths.enrichments_jsonl,
            paths.semantic_edges_jsonl,
            paths.flows_jsonl,
        ):
            if mem_file.exists():
                mem_file.unlink()
                cleared_memory.append(mem_file.name)

    with GraphStore(paths.graph_db) as store:
        code_stats = refresh_code_graph(paths, store, full=True)
        doc_stats = refresh_doc_graph(paths, store, docs_dir=docs, full=True)
        mem_stats = hydrate_enrichments_from_memory(paths, store)
        pol_count = sync_active_policies_to_graph(paths, store)
        memory_counts = hydrate_memories_from_disk(paths, store)
        graph_stats = store.get_stats()

    summary: dict[str, Any] = {
        "status": "reset",
        "hard": hard,
        "cleared_memory_files": cleared_memory,
        **code_stats,
        **doc_stats,
        **mem_stats,
        "policies_synced": pol_count,
        "memories_hydrated": memory_counts,
        "stats": graph_stats,
    }
    if as_json:
        typer.echo(json.dumps(summary, indent=2))
        return
    console.print(
        f"[green]Graph reset complete[/green] ({'hard' if hard else 'soft'}): "
        f"{graph_stats['files']} files, {graph_stats['nodes_total']} nodes, "
        f"{graph_stats['edges_total']} edges."
    )


@graph_app.command("refresh")
def refresh_cmd(
    full: bool = typer.Option(False, "--full", help="Force full re-index."),
    docs: Path | None = typer.Option(None, "--docs", help="Optional docs directory."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit compact JSON output."),
    quiet: bool = typer.Option(False, "--quiet", help="Suppress stdout output."),
) -> None:
    """Incrementally index AST code, docs, and hydrate team-shared enrichments."""
    paths, store = _open_store(repo)
    with store:
        code_stats = refresh_code_graph(paths, store, full=full)
        doc_stats = refresh_doc_graph(paths, store, docs_dir=docs, full=full)
        mem_stats = hydrate_enrichments_from_memory(paths, store)
        pol_count = sync_active_policies_to_graph(paths, store)
        memory_counts = hydrate_memories_from_disk(paths, store)
        graph_stats = store.get_stats()
        summary: dict[str, Any] = {
            "repo_root": str(paths.repo_root),
            **code_stats,
            **doc_stats,
            **mem_stats,
            "policies_synced": pol_count,
            "memories_hydrated": memory_counts,
            "stats": graph_stats,
        }
    if quiet:
        return
    if as_json:
        typer.echo(json.dumps(summary, indent=2))
        return
    console.print(
        f"[green]Graph refreshed[/green]: {code_stats['updated_files']} code files "
        f"updated, {doc_stats['updated_docs']} docs updated, "
        f"{graph_stats['nodes_total']} nodes, "
        f"{graph_stats['edges_total']} edges."
    )


@graph_app.command("brief")
def brief_cmd(
    max_tokens: int = typer.Option(
        2600, "--max-tokens", help="Target token budget for the one-shot project brief."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """One-shot full project dossier (stack, README, layers, endpoints & hubs)."""
    paths, store = _open_store(repo)
    with store:
        data = build_project_brief(paths.repo_root, store, max_tokens=max_tokens)
    _emit(data, as_json)


@graph_app.command("map")
def map_cmd(
    top_hubs: int = typer.Option(12, "--top-hubs", help="Number of top hub nodes."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Level 0: Compact repo architecture map, hubs, endpoints, models, and flows."""
    _, store = _open_store(repo)
    with store:
        data = build_repo_map(store, top_hubs=top_hubs)
    if as_json:
        typer.echo(json.dumps(data, indent=2))
        return
    stats = data["stats"]
    console.print(
        f"[bold]Repository Graph Map[/bold] {stats['files']} files, "
        f"{stats['nodes_total']} nodes, {stats['edges_total']} edges "
        f"({stats['enriched_nodes']} enriched, {stats['stale_enrichments']} stale)"
    )
    table = Table(title="Top Hub Symbols")
    table.add_column("ID", style="cyan")
    table.add_column("Kind")
    table.add_column("In-Deg", justify="right")
    table.add_column("Tokens", justify="right")
    for hub in data["top_hubs"]:
        table.add_row(
            str(hub["id"]),
            str(hub["kind"]),
            str(hub.get("in_degree", 0)),
            str(hub.get("token_estimate", 0)),
        )
    console.print(table)


@graph_app.command("search")
def search_cmd(
    query: str = typer.Argument(..., help="Search across code, docs, and enrichments."),
    kind: str = typer.Option("all", "--kind", help="Filter by node kind."),
    limit: int = typer.Option(15, "--limit", help="Maximum results."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Level 1: Unified FTS5 search across AST symbols, docs, flows, and tags."""
    _, store = _open_store(repo)
    with store:
        data = search_graph(store, query, kind=kind, limit=limit)
    _emit(data, as_json)


@graph_app.command("inspect")
def inspect_cmd(
    identifier: str = typer.Argument(
        ..., help="Node ID, symbol, or comma-separated batch of IDs."
    ),
    depth: int = typer.Option(2, "--depth", help="Neighborhood hop depth."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Level 2: Inspect one or more symbols' signatures, callers, callees & tests."""
    targets = [t.strip() for t in identifier.split(",") if t.strip()]
    _, store = _open_store(repo)
    with store:
        if len(targets) > 1:
            results = [inspect_node(store, item, depth=depth) for item in targets]
            _emit({"batch": True, "count": len(results), "results": results}, as_json)
            return
        data = inspect_node(store, targets[0] if targets else identifier, depth=depth)
    if "error" in data:
        typer.echo(json.dumps(data) if as_json else f"Error: {data['error']}", err=True)
        raise typer.Exit(code=1)
    _emit(data, as_json)


@graph_app.command("slice")
def slice_cmd(
    identifier: str = typer.Argument(
        ..., help="Node ID, symbol, or comma-separated batch of IDs."
    ),
    with_types: bool = typer.Option(
        False, "--with-types", help="Include source definitions of referenced schemas."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Level 3: Fetch ONLY exact line spans of one or more symbols (+ schemas)."""
    targets = [t.strip() for t in identifier.split(",") if t.strip()]
    paths, store = _open_store(repo)
    with store:
        if len(targets) > 1:
            results = [
                slice_node_code(paths.repo_root, store, item, with_types=with_types)
                for item in targets
            ]
            _emit({"batch": True, "count": len(results), "results": results}, as_json)
            return
        data = slice_node_code(
            paths.repo_root,
            store,
            targets[0] if targets else identifier,
            with_types=with_types,
        )
    if "error" in data:
        typer.echo(json.dumps(data) if as_json else f"Error: {data['error']}", err=True)
        raise typer.Exit(code=1)
    _emit(data, as_json)


@graph_app.command("impact")
def impact_cmd(
    identifier: str = typer.Argument(..., help="Node ID, qualified name, or symbol."),
    depth: int = typer.Option(3, "--depth", help="Transitive blast-radius hop depth."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Analyze blast radius: impacted callers, API endpoints, and tests to run."""
    _, store = _open_store(repo)
    with store:
        data = analyze_impact(store, identifier, depth=depth)
    if "error" in data:
        typer.echo(json.dumps(data) if as_json else f"Error: {data['error']}", err=True)
        raise typer.Exit(code=1)
    _emit(data, as_json)


@graph_app.command("enrich-queue")
def enrich_queue_cmd(
    top: int = typer.Option(15, "--top", help="Maximum unenriched/stale hubs."),
    include_stale: bool = typer.Option(
        True, "--include-stale/--no-stale", help="Include stale enrichments."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Return top high-leverage hub nodes needing coding-agent semantic enrichment."""
    _, store = _open_store(repo)
    with store:
        candidates = store.query_enrichment_candidates(
            limit=top, include_stale=include_stale
        )
    payload = {"count": len(candidates), "candidates": candidates}
    _emit(payload, as_json)


@graph_app.command("enrich-batch")
def enrich_batch_cmd(
    data_json: str = typer.Option(
        ...,
        "--data",
        help="Batch JSON, `@file.json`, or `-` (stdin) with enrichments, links, flows.",
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """One-shot batch apply for node enrichments, runtime links, and business flows."""
    paths, store = _open_store(repo)
    try:
        raw = _load_json_arg(data_json)
        payload = EnrichBatchInput.model_validate(raw)
    except Exception as exc:
        typer.echo(f"Invalid enrich-batch payload: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    with store:
        res = apply_enrichment_batch(paths, store, payload)
    _emit(res, as_json)


@graph_app.command("enrich")
def enrich_cmd(
    node_id: str = typer.Argument(..., help="Target node ID or symbol name."),
    summary: str = typer.Option(..., "--summary", help="Business purpose summary."),
    tags: str = typer.Option("", "--tags", help="Comma-separated search synonyms."),
    invariant: list[str] = typer.Option(
        [], "--invariant", help="Critical behavioral invariant (repeatable)."
    ),
    agent: str = typer.Option("coding-agent", "--agent", help="Agent identifier."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Attach a scrubbed, searchable semantic enrichment to a graph node."""
    paths, store = _open_store(repo)
    tag_list = [t.strip() for t in tags.split(",") if t.strip()]
    payload = EnrichmentInput(
        node_id=node_id,
        semantic_summary=summary,
        domain_tags=tag_list,
        invariants=invariant,
        agent=agent,
    )
    with store:
        try:
            res = apply_node_enrichment(paths, store, payload)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    _emit(res, as_json)


@graph_app.command("link")
def link_cmd(
    source_id: str = typer.Option(..., "--from", help="Source node ID or symbol."),
    target_id: str = typer.Option(..., "--to", help="Target node ID or symbol."),
    relation: SemanticRelation = typer.Option(
        ...,
        "--rel",
        help="Semantic/runtime relation (e.g. TRIGGERS_ASYNC, CALLS_HTTP).",
    ),
    reason: str = typer.Option(..., "--reason", help="Why these nodes are connected."),
    channel: str | None = typer.Option(None, "--channel", help="Topic/URL/queue name."),
    agent: str = typer.Option("coding-agent", "--agent", help="Agent identifier."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Add an implicit runtime or semantic edge that static AST cannot see."""
    paths, store = _open_store(repo)
    payload = SemanticLinkInput(
        source_id=source_id,
        target_id=target_id,
        relation=relation,
        reason=reason,
        channel=channel,
        agent=agent,
    )
    with store:
        try:
            res = apply_semantic_link(paths, store, payload)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    _emit(res, as_json)


@flow_app.command("list")
def flow_list_cmd(
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List all end-to-end business flows."""
    _, store = _open_store(repo)
    with store:
        flows = store.list_flows()
    _emit({"count": len(flows), "flows": flows}, as_json)


@flow_app.command("show")
def flow_show_cmd(
    flow_id: str = typer.Argument(
        ..., help="Flow ID (with or without `flow:` prefix)."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Show ordered steps and code locations for one end-to-end business flow."""
    _, store = _open_store(repo)
    with store:
        flow = store.get_flow(flow_id)
    if not flow:
        typer.echo(f"Flow not found: {flow_id}", err=True)
        raise typer.Exit(code=1)
    _emit(flow, as_json)


def _load_json_arg(raw: str) -> Any:
    """Parse inline JSON, `@path.json`, `-` (stdin), or over-escaped `\\"` JSON."""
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


@flow_app.command("add")
def flow_add_cmd(
    flow_id: str = typer.Option(..., "--id", help="Slug ID (e.g. webhook-retry)."),
    name: str = typer.Option(..., "--name", help="Human-readable flow name."),
    summary: str = typer.Option(..., "--summary", help="Flow purpose summary."),
    steps_json: str | None = typer.Option(
        None,
        "--steps",
        help=(
            "JSON array, `@file.json`, or `-` (stdin): "
            '\'[{"node_id":"...","note":"..."}]\''
        ),
    ),
    step: list[str] = typer.Option(
        [],
        "--step",
        help="Repeatable zero-JSON step formatted as 'node_id|note'.",
    ),
    tags: str = typer.Option("", "--tags", help="Comma-separated domain tags."),
    agent: str = typer.Option("coding-agent", "--agent", help="Agent identifier."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Create or update an end-to-end business flow across graph nodes."""
    paths, store = _open_store(repo)
    try:
        steps: list[FlowStepInput] = []
        if steps_json:
            raw_steps = _load_json_arg(steps_json)
            steps.extend(FlowStepInput.model_validate(item) for item in raw_steps)
        for item in step:
            if "|" in item:
                nid, note = item.split("|", 1)
                steps.append(FlowStepInput(node_id=nid.strip(), note=note.strip()))
            elif item.strip():
                steps.append(FlowStepInput(node_id=item.strip(), note=""))
        if not steps:
            raise ValueError(
                "Provide `--steps '[...]'` or repeatable `--step 'id|note'`."
            )
        payload = FlowInput(
            id=flow_id,
            name=name,
            summary=summary,
            domain_tags=[t.strip() for t in tags.split(",") if t.strip()],
            steps=steps,
            agent=agent,
        )
    except Exception as exc:
        typer.echo(f"Invalid flow input: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    with store:
        try:
            res = apply_business_flow(paths, store, payload)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    _emit(res, as_json)

"""`korva memory` and `korva promote` CLI commands for continuous codebase learning."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Literal

import typer
from rich.console import Console
from rich.table import Table

from korva.core.models import (
    DecisionRecord,
    FeatureRecord,
    MemoryKind,
    PitfallRecord,
    PreferenceRecord,
)
from korva.core.paths import FactoryPaths
from korva.graph.store import GraphStore
from korva.memory.manager import (
    compact_memories,
    link_memory_nodes,
    link_memory_nodes_batch,
    list_memories,
    promote_to_universal,
    save_memory_record,
    supersede_memory,
    verify_memory,
)

memory_app = typer.Typer(
    help="Manage project & universal features, decisions, pitfalls, and preferences.",
    no_args_is_help=True,
)
console = Console()


@memory_app.command("list")
def memory_list_cmd(
    kind: str = typer.Option(
        "all", "--kind", help="Filter: all|feature|decision|pitfall|preference."
    ),
    scope: str = typer.Option("all", "--scope", help="Filter: all|project|universal."),
    include_superseded: bool = typer.Option(
        False, "--include-superseded", help="Include superseded historical items."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """List persisted codebase learnings."""
    paths = FactoryPaths.discover(repo)
    items = list_memories(
        paths, kind=kind, scope=scope, include_superseded=include_superseded
    )
    if as_json:
        typer.echo(json.dumps({"count": len(items), "items": items}, indent=2))
        return
    table = Table(title=f"KORVA Memory ({len(items)})")
    table.add_column("Kind", style="cyan")
    table.add_column("ID")
    table.add_column("Scope")
    table.add_column("Trust")
    table.add_column("Summary / Title")
    for item in items:
        label = str(item.get("title") or item.get("rule", ""))[:70]
        table.add_row(
            str(item["kind"]),
            str(item["id"]),
            str(item.get("storage_scope", "project")),
            str(item.get("trust", "auto_observed")),
            label,
        )
    console.print(table)


@memory_app.command("add")
def memory_add_cmd(
    kind: MemoryKind = typer.Option(
        ..., "--type", help="Memory type: feature|decision|pitfall|preference."
    ),
    item_id: str = typer.Option(..., "--id", help="Slug identifier."),
    title: str = typer.Option("", "--title", help="Short title."),
    text: str = typer.Option(
        ..., "--text", help="Summary, rationale, root cause, or preference rule."
    ),
    prevention: str = typer.Option(
        "", "--prevention", help="Prevention step (for pitfalls)."
    ),
    rejected: list[str] = typer.Option(
        [], "--rejected", help="Rejected alternative (repeatable, for decisions)."
    ),
    affects: list[str] = typer.Option(
        [],
        "--affects",
        help="Affected code node ID, symbol, or file path (repeatable).",
    ),
    motivated_by: list[str] = typer.Option(
        [],
        "--motivated-by",
        help="Causal trigger node ID (e.g. pit:..., feat:..., dec:...) (repeatable).",
    ),
    enforced_by: list[str] = typer.Option(
        [],
        "--enforced-by",
        help="Policy or preference node ID enforcing this item (repeatable).",
    ),
    prevented_by: list[str] = typer.Option(
        [],
        "--prevented-by",
        help="Decision/policy/preference preventing this pitfall (repeatable).",
    ),
    flow: list[str] = typer.Option(
        [],
        "--flow",
        help="Related business flow ID (for features, repeatable).",
    ),
    supersedes: str | None = typer.Option(
        None, "--supersedes", help="Older memory ID superseded by this record."
    ),
    scope: Literal["project", "universal"] = typer.Option(
        "project", "--scope", help="Storage scope: project or universal."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Record a single scrubbed, validated memory item into JSONL and `graph.db`."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    record: FeatureRecord | DecisionRecord | PitfallRecord | PreferenceRecord
    try:
        if kind == "feature":
            record = FeatureRecord(
                id=item_id,
                title=title or item_id,
                summary=text,
                affected_nodes=affects,
                related_flows=flow,
                motivated_by=motivated_by,
                enforced_by=enforced_by,
                scope=scope,
                supersedes=supersedes,
            )
        elif kind == "decision":
            record = DecisionRecord(
                id=item_id,
                title=title or item_id,
                rationale=text,
                rejected_alternatives=rejected,
                affected_nodes=affects,
                motivated_by=motivated_by,
                enforced_by=enforced_by,
                scope=scope,
                supersedes=supersedes,
            )
        elif kind == "pitfall":
            record = PitfallRecord(
                id=item_id,
                title=title or item_id,
                root_cause=text,
                prevention=prevention or text,
                affected_nodes=affects,
                motivated_by=motivated_by,
                prevented_by=prevented_by,
                scope=scope,
                supersedes=supersedes,
            )
        else:
            record = PreferenceRecord(
                id=item_id,
                rule=text,
                context=title,
                affected_nodes=affects,
                motivated_by=motivated_by,
                enforced_by=enforced_by,
                scope=scope,
                supersedes=supersedes,
            )
    except Exception as exc:
        typer.echo(f"Invalid memory input: {exc}", err=True)
        raise typer.Exit(code=1) from exc

    with GraphStore(paths.graph_db) as store:
        res = save_memory_record(paths, store, kind, record)
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(f"[green]Recorded {kind}[/green] `{res['node_id']}`.")


@memory_app.command("link")
def memory_link_cmd(
    source_id: str = typer.Argument(
        ..., help="Source memory ID (e.g. dec:use-sqlite, feat:..., pit:..., pref:...)."
    ),
    target_id: str = typer.Argument(
        ..., help="Target code node, file path, policy, flow, or memory ID."
    ),
    relation: str = typer.Option(
        "AFFECTS",
        "--relation",
        "-r",
        help="Causal link type: AFFECTS|MOTIVATED_BY|ENFORCED_BY|PREVENTED_BY.",
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Link an existing memory to code, policies, flows, or other memories."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        try:
            res = link_memory_nodes(paths, store, source_id, target_id, relation)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(
            f"[green]Linked[/green] `{res['source_id']}` "
            f"--[{res['relation']}]--> `{res['target_id']}`."
        )


def _load_memory_json(raw: str) -> Any:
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


@memory_app.command("link-batch")
def memory_link_batch_cmd(
    data_json: str | None = typer.Option(
        None,
        "--data",
        help=(
            "JSON array or `{links:[...]}` payload, `@file.json`, or `-` (stdin) "
            "with `{source, target, relation}` items."
        ),
    ),
    link_spec: list[str] = typer.Option(
        [],
        "--link",
        "-l",
        help=(
            "Repeatable shorthand `source|target|RELATION` "
            "(RELATION defaults to AFFECTS), zero JSON quoting required."
        ),
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """One-shot batch linking of memories to code, policies, flows, or each other."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()

    items: list[dict[str, Any]] = []
    if data_json:
        try:
            parsed = _load_memory_json(data_json)
        except Exception as exc:
            typer.echo(f"Invalid JSON payload: {exc}", err=True)
            raise typer.Exit(code=1) from exc
        if isinstance(parsed, dict) and isinstance(parsed.get("links"), list):
            items.extend(parsed["links"])
        elif isinstance(parsed, list):
            items.extend(parsed)
        else:
            typer.echo(
                'Expected a JSON list of link objects or `{"links": [...]}`.',
                err=True,
            )
            raise typer.Exit(code=1)

    for raw_spec in link_spec:
        parts = [p.strip() for p in raw_spec.split("|")]
        if len(parts) < 2 or not parts[0] or not parts[1]:
            typer.echo(
                f"Invalid --link '{raw_spec}'. Expected `source|target|RELATION`.",
                err=True,
            )
            raise typer.Exit(code=1)
        items.append(
            {
                "source": parts[0],
                "target": parts[1],
                "relation": parts[2] if len(parts) >= 3 and parts[2] else "AFFECTS",
            }
        )

    if not items:
        typer.echo("Provide `--data @links.json` or at least one `--link`.", err=True)
        raise typer.Exit(code=1)

    with GraphStore(paths.graph_db) as store:
        res = link_memory_nodes_batch(paths, store, items)

    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(
            f"[green]Batch linked[/green] {res['linked_count']} memory edge(s)"
            + (f" ({len(res['errors'])} error(s))." if res["errors"] else ".")
        )
        for err in res["errors"]:
            console.print(f"  [yellow]- {err}[/yellow]")
    if res["linked_count"] == 0 and res["errors"]:
        raise typer.Exit(code=1)


@memory_app.command("verify")
def memory_verify_cmd(
    memory_id: str = typer.Argument(..., help="Memory ID to mark as verified."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Promote an `auto_observed` memory record to `verified`."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        try:
            res = verify_memory(paths, store, memory_id)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    typer.echo(json.dumps(res, indent=2) if as_json else f"Verified {res['node_id']}.")


@memory_app.command("supersede")
def memory_supersede_cmd(
    old_id: str = typer.Argument(..., help="Outdated memory ID."),
    by_id: str = typer.Option(..., "--by", help="Newer memory ID replacing it."),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Mark an outdated memory record as superseded by a newer one."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        try:
            res = supersede_memory(paths, store, old_id, by_id)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    typer.echo(
        json.dumps(res, indent=2)
        if as_json
        else f"Superseded {res['old_id']} -> {res['superseded_by']}."
    )


@memory_app.command("compact")
def memory_compact_cmd(
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Archive superseded memories and keep project memory files lean."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        res = compact_memories(paths, store)
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(
            f"[green]Compacted memory[/green]: kept={res['kept_active']}, "
            f"archived={res['archived_superseded']}."
        )


def promote_command(
    item_id: str = typer.Argument(..., help="Project memory or skill ID to promote."),
    scope: Literal["universal"] = typer.Option(
        "universal", "--scope", help="Target promotion scope (`universal`)."
    ),
    repo: Path | None = typer.Option(None, "--repo", help="Target repository root."),
    as_json: bool = typer.Option(False, "--json", help="Emit JSON output."),
) -> None:
    """Sanitize and promote a project memory or skill into `~/.korva/`."""
    _ = scope
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()
    with GraphStore(paths.graph_db) as store:
        try:
            res = promote_to_universal(paths, store, item_id)
        except ValueError as exc:
            typer.echo(str(exc), err=True)
            raise typer.Exit(code=1) from exc
    if as_json:
        typer.echo(json.dumps(res, indent=2))
    else:
        console.print(
            f"[green]Promoted {res['item_type']}[/green] `{res['id']}` -> "
            f"{res['destination']}"
        )

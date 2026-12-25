"""Standalone enterprise static HTML graph visualizer builder."""

from __future__ import annotations

import json
import webbrowser
from collections import Counter, defaultdict
from importlib import resources
from pathlib import Path
from typing import Any

from korva.core.paths import FactoryPaths
from korva.governance.validator import sync_active_policies_to_graph
from korva.graph.ast_indexer import refresh_code_graph
from korva.graph.doc_indexer import refresh_doc_graph
from korva.graph.enrichment import hydrate_enrichments_from_memory
from korva.graph.store import GraphStore
from korva.memory.manager import hydrate_memories_from_disk

PAYLOAD_PLACEHOLDER = "__KORVA_GRAPH_PAYLOAD__"
MAX_SLICE_LINES = 80
HOTSPOT_COMPLEXITY_THRESHOLD = 8


def _load_ui_template() -> str:
    """Load the bundled single-page HTML template."""
    return (
        resources.files("korva.visualizer")
        .joinpath("ui.html")
        .read_text(encoding="utf-8")
    )


def _read_source_snippets(
    repo_root: Path, nodes: list[dict[str, Any]]
) -> dict[str, str]:
    """Extract compact numbered source snippets for code/doc nodes offline."""
    file_cache: dict[str, list[str]] = {}
    snippets: dict[str, str] = {}

    for node in nodes:
        file_path = node.get("file_path")
        start = node.get("start_line")
        end = node.get("end_line") or start
        if not file_path or not start or node["kind"] in ("package", "module"):
            continue

        rel = str(file_path)
        if rel not in file_cache:
            abs_path = repo_root / rel
            if abs_path.exists() and abs_path.is_file():
                file_cache[rel] = abs_path.read_text(
                    encoding="utf-8", errors="ignore"
                ).splitlines()
            else:
                file_cache[rel] = []

        lines = file_cache[rel]
        if not lines:
            continue

        start_idx = max(1, int(start))
        raw_end = int(end) if end is not None else start_idx
        end_idx = min(len(lines), raw_end)
        truncated = False
        if end_idx - start_idx + 1 > MAX_SLICE_LINES:
            end_idx = start_idx + MAX_SLICE_LINES - 1
            truncated = True

        numbered = [f"{ln}: {lines[ln - 1]}" for ln in range(start_idx, end_idx + 1)]
        if truncated:
            numbered.append(f"... ({raw_end - end_idx} more lines omitted)")
        snippets[str(node["id"])] = "\n".join(numbered)

    return snippets


def _detect_module_cycles(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> list[list[str]]:
    """Detect circular dependency cycles among modules using Tarjan SCC."""
    mod_by_file = {
        str(n["file_path"]): str(n["id"])
        for n in nodes
        if n["kind"] == "module" and n.get("file_path")
    }
    node_to_mod: dict[str, str] = {}
    for n in nodes:
        fp = n.get("file_path")
        if fp and str(fp) in mod_by_file:
            node_to_mod[str(n["id"])] = mod_by_file[str(fp)]

    adj: dict[str, set[str]] = defaultdict(set)
    for e in edges:
        if e["relation"] in ("CONTAINS", "HAS_METHOD", "HAS_FIELD", "TESTS"):
            continue
        sm = node_to_mod.get(str(e["source"]))
        tm = node_to_mod.get(str(e["target"]))
        if sm and tm and sm != tm:
            adj[sm].add(tm)

    index_counter = 0
    indices: dict[str, int] = {}
    lowlinks: dict[str, int] = {}
    stack: list[str] = []
    on_stack: set[str] = set()
    cycles: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal index_counter
        indices[v] = index_counter
        lowlinks[v] = index_counter
        index_counter += 1
        stack.append(v)
        on_stack.add(v)

        for w in sorted(adj.get(v, ())):
            if w not in indices:
                strongconnect(w)
                lowlinks[v] = min(lowlinks[v], lowlinks[w])
            elif w in on_stack:
                lowlinks[v] = min(lowlinks[v], indices[w])

        if lowlinks[v] == indices[v]:
            scc: list[str] = []
            while True:
                w = stack.pop()
                on_stack.remove(w)
                scc.append(w)
                if w == v:
                    break
            if len(scc) > 1:
                cycles.append(sorted(scc))

    for mod_id in sorted(mod_by_file.values()):
        if mod_id not in indices:
            strongconnect(mod_id)
    return cycles


def _build_module_rollup_edges(
    nodes: list[dict[str, Any]], edges: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Bundle symbol-level edges into clean weighted module-to-module arteries (L1)."""
    mod_by_file = {
        str(n["file_path"]): str(n["id"])
        for n in nodes
        if n["kind"] == "module" and n.get("file_path")
    }
    node_map: dict[str, str] = {}
    for n in nodes:
        nid = str(n["id"])
        kind = str(n["kind"])
        if kind in (
            "endpoint",
            "doc_section",
            "flow",
            "env_var",
            "policy",
            "feature",
            "decision",
            "pitfall",
            "preference",
        ):
            node_map[nid] = nid
        elif n.get("file_path") and str(n["file_path"]) in mod_by_file:
            node_map[nid] = mod_by_file[str(n["file_path"])]

    buckets: dict[tuple[str, str], dict[str, Any]] = {}
    for e in edges:
        rel = str(e["relation"])
        if rel in ("CONTAINS", "HAS_METHOD", "HAS_FIELD"):
            continue
        src = node_map.get(str(e["source"]))
        dst = node_map.get(str(e["target"]))
        if not src or not dst or src == dst:
            continue
        key = (src, dst)
        if key not in buckets:
            buckets[key] = {
                "source": src,
                "target": dst,
                "count": 0,
                "relations": Counter(),
                "origin": str(e["origin"]),
            }
        buckets[key]["count"] += 1
        buckets[key]["relations"][rel] += 1
        if e["origin"] == "agent_enriched":
            buckets[key]["origin"] = "agent_enriched"

    bundled: list[dict[str, Any]] = []
    for item in buckets.values():
        rel_counts: Counter[str] = item["relations"]
        top_rel = rel_counts.most_common(1)[0][0]
        bundled.append(
            {
                "source": item["source"],
                "target": item["target"],
                "relation": top_rel,
                "count": item["count"],
                "breakdown": dict(rel_counts),
                "origin": item["origin"],
            }
        )
    return bundled


def _build_enterprise_health(
    repo_name: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
    l1_edges: list[dict[str, Any]],
    stats: dict[str, Any],
) -> dict[str, Any]:
    """Compute plain-English architecture summary and enterprise health telemetry."""
    layer_counts = Counter(
        str(n["layer"]) for n in nodes if n["kind"] == "module" and n.get("layer")
    )
    hub_candidates = [
        n
        for n in nodes
        if n["kind"] in ("class", "data_model", "function", "method", "endpoint")
    ]
    hub_candidates.sort(key=lambda n: int(n.get("in_degree") or 0), reverse=True)
    top_hubs = [
        {
            "id": n["id"],
            "name": n["name"],
            "kind": n["kind"],
            "layer": n.get("layer", "app"),
            "file_path": n.get("file_path") or "",
            "in_degree": int(n.get("in_degree") or 0),
        }
        for n in hub_candidates[:8]
    ]

    l1_in_counts: Counter[str] = Counter()
    node_by_id = {str(n["id"]): n for n in nodes}
    layer_flows: Counter[tuple[str, str]] = Counter()
    for e in l1_edges:
        src = str(e["source"])
        dst = str(e["target"])
        l1_in_counts[dst] += int(e.get("count") or 1)
        sn = node_by_id.get(src)
        dn = node_by_id.get(dst)
        if sn and dn:
            sl = str(sn.get("layer") or "app")
            dl = str(dn.get("layer") or "app")
            if sl != dl:
                layer_flows[(sl, dl)] += int(e.get("count") or 1)

    top_module_hubs = [
        {
            "id": mid,
            "name": str(node_by_id[mid]["name"]),
            "layer": str(node_by_id[mid].get("layer") or "app"),
            "incoming_weight": weight,
        }
        for mid, weight in l1_in_counts.most_common(8)
        if mid in node_by_id and node_by_id[mid]["kind"] == "module"
    ]

    cycles = _detect_module_cycles(nodes, edges)
    cycle_node_ids = sorted({mid for cyc in cycles for mid in cyc})

    hotspots = [
        str(n["id"])
        for n in nodes
        if n["kind"] in ("function", "method")
        and int(n.get("complexity") or 1) >= HOTSPOT_COMPLEXITY_THRESHOLD
    ]
    callable_total = sum(1 for n in nodes if n["kind"] in ("function", "method"))

    enrichable_total = sum(
        1
        for n in nodes
        if n["kind"]
        in ("module", "class", "data_model", "endpoint", "function", "method")
    )
    enriched_count = int(stats.get("enriched_nodes", 0))
    stale_count = int(stats.get("stale_enrichments", 0))
    coverage_pct = (
        round((enriched_count / enrichable_total) * 100) if enrichable_total > 0 else 0
    )

    hotspot_ratio = (len(hotspots) / callable_total) if callable_total > 0 else 0.0
    cycle_penalty = min(35, len(cycles) * 12)
    hotspot_penalty = min(30, round(hotspot_ratio * 85))
    stale_penalty = min(15, stale_count * 3)
    health_score = max(
        15, min(100, 100 - cycle_penalty - hotspot_penalty - stale_penalty)
    )

    headline = (
        f"{repo_name} spans {stats['files']} indexed files across "
        f"{len(layer_counts) or 1} architectural layers "
        f"({stats['nodes_total']} nodes, {stats['edges_total']} links)."
    )
    if top_hubs:
        primary = top_hubs[0]
        headline += (
            f" Core hub: '{primary['name']}' ({primary['in_degree']} incoming links)."
        )

    return {
        "headline": headline,
        "health_score": health_score,
        "layer_breakdown": dict(layer_counts),
        "layer_flows": [
            {"from": sl, "to": dl, "weight": w}
            for (sl, dl), w in layer_flows.most_common(12)
        ],
        "top_hubs": top_hubs,
        "top_module_hubs": top_module_hubs,
        "cycles": cycles,
        "cycle_node_ids": cycle_node_ids,
        "hotspot_node_ids": hotspots,
        "enrichment_coverage_pct": coverage_pct,
        "enriched_count": enriched_count,
        "stale_count": stale_count,
        "enrichable_total": enrichable_total,
    }


def build_visualizer_payload(paths: FactoryPaths, store: GraphStore) -> dict[str, Any]:
    """Read directly from `GraphStore` and build the embedded enterprise payload."""
    file_layers = {
        str(row["path"]): str(row["layer"]) for row in store.list_indexed_files()
    }
    nodes: list[dict[str, Any]] = []
    node_ids: set[str] = set()
    child_counts: Counter[str] = Counter()
    mod_max_complexity: dict[str, int] = {}
    mod_hotspot_counts: Counter[str] = Counter()

    raw_nodes = store.list_all_active_nodes()
    for item in raw_nodes:
        fp = item.get("file_path")
        if fp and item["kind"] not in ("module", "package"):
            mid = f"mod:{fp}"
            child_counts[mid] += 1
            comp = int(item.get("complexity") or 1)
            mod_max_complexity[mid] = max(mod_max_complexity.get(mid, 1), comp)
            if (
                item["kind"] in ("function", "method")
                and comp >= HOTSPOT_COMPLEXITY_THRESHOLD
            ):
                mod_hotspot_counts[mid] += 1

    for item in raw_nodes:
        file_path = item.get("file_path")
        kind = str(item["kind"])
        if file_path:
            item["layer"] = file_layers.get(str(file_path), "virtual")
        elif kind == "flow":
            item["layer"] = "flow"
        elif kind in ("feature", "decision", "pitfall", "preference"):
            item["layer"] = "memory"
        elif kind == "policy":
            item["layer"] = "governance"
        else:
            item["layer"] = "virtual"
        if item["kind"] == "module":
            mid = str(item["id"])
            item["symbol_count"] = child_counts.get(mid, 0)
            item["max_complexity"] = mod_max_complexity.get(mid, 1)
            item["hotspot_count"] = mod_hotspot_counts.get(mid, 0)
        nodes.append(item)
        node_ids.add(str(item["id"]))

    edges: list[dict[str, Any]] = []
    for erow in store.list_all_edges():
        src = str(erow["source_id"])
        dst = str(erow["target_id"])
        if src not in node_ids or dst not in node_ids:
            continue
        edges.append(
            {
                "source": src,
                "target": dst,
                "relation": str(erow["relation"]),
                "origin": str(erow["origin"]),
                "confidence": float(erow["confidence"]),
                "line": int(erow["callsite_line"] or 0),
                "metadata": erow["metadata"],
            }
        )

    stats = store.get_stats()
    l1_bundled_edges = _build_module_rollup_edges(nodes, edges)
    overview = _build_enterprise_health(
        paths.repo_root.name, nodes, edges, l1_bundled_edges, stats
    )

    return {
        "repo_name": paths.repo_root.name,
        "repo_root": str(paths.repo_root),
        "stats": stats,
        "overview": overview,
        "nodes": nodes,
        "edges": edges,
        "l1_edges": l1_bundled_edges,
        "flows": store.list_flows(),
        "snippets": _read_source_snippets(paths.repo_root, nodes),
    }


def generate_static_visualizer(
    repo: Path | None = None,
    *,
    output_path: Path | None = None,
    refresh: bool = False,
    open_browser: bool = True,
) -> Path:
    """Build a standalone static HTML knowledge graph visualizer and optionally open."""
    paths = FactoryPaths.discover(repo)
    paths.ensure_local_dirs()

    with GraphStore(paths.graph_db) as store:
        if refresh or store.get_stats()["files"] == 0:
            refresh_code_graph(paths, store)
            refresh_doc_graph(paths, store)
            hydrate_enrichments_from_memory(paths, store)
            sync_active_policies_to_graph(paths, store)
            hydrate_memories_from_disk(paths, store)
        payload = build_visualizer_payload(paths, store)

    safe_json = json.dumps(payload, separators=(",", ":")).replace("</", "<\\/")
    html = _load_ui_template().replace(PAYLOAD_PLACEHOLDER, safe_json)

    target = (output_path or (paths.local_dir / "graph.html")).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(html, encoding="utf-8")

    if open_browser:
        webbrowser.open(target.as_uri())

    return target

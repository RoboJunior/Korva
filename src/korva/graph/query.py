"""Progressive 4-level on-demand graph retrieval (map -> search -> inspect -> slice)."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import yaml

from korva.graph.store import GraphStore
from korva.onboarding.detector import detect_repo_stack

IMPACT_RELATIONS = [
    "CALLS",
    "USES_TYPE",
    "RETURNS_TYPE",
    "INHERITS",
    "IMPLEMENTS",
    "IMPORTS_SYMBOL",
    "HANDLED_BY",
    "TRIGGERS_ASYNC",
    "CALLS_HTTP",
    "TESTS",
]


_MEMORY_KINDS = frozenset({"feature", "decision", "pitfall", "preference"})


def _summarize_causal_links(store: GraphStore, node_id: str) -> dict[str, list[str]]:
    """Return compact outgoing & inverse causal links explaining a memory's WHY."""
    links: dict[str, list[str]] = {}
    out_edges = store.get_outgoing_edges(
        node_id,
        relations=[
            "AFFECTS",
            "MOTIVATED_BY",
            "ENFORCED_BY",
            "PREVENTED_BY",
            "SUPERSEDES",
            "GOVERNS",
        ],
    )
    in_edges = store.get_incoming_edges(
        node_id,
        relations=["MOTIVATED_BY", "ENFORCED_BY", "PREVENTED_BY", "SUPERSEDES"],
    )
    for edge in out_edges:
        key = str(edge["relation"]).lower()
        links.setdefault(key, []).append(str(edge["target_id"]))
    inv_map = {
        "MOTIVATED_BY": "motivated",
        "ENFORCED_BY": "enforces",
        "PREVENTED_BY": "prevents",
        "SUPERSEDES": "superseded_by",
    }
    for edge in in_edges:
        rel = str(edge["relation"])
        inv = inv_map.get(rel, f"incoming_{rel.lower()}")
        links.setdefault(inv, []).append(str(edge["source_id"]))
    return links


def _compact_memory_entry(store: GraphStore, node: dict[str, Any]) -> dict[str, Any]:
    """Build a compact memory summary including its causal links & reinforcement."""
    nid = str(node["id"])
    meta = node.get("metadata") or {}
    entry: dict[str, Any] = {
        "id": nid,
        "kind": node["kind"],
        "title": node["name"],
        "summary": str(node.get("summary") or "")[:240],
        "reinforced": int(meta.get("reinforced_count") or 1),
    }
    causal = _summarize_causal_links(store, nid)
    if causal:
        entry["causal_links"] = causal
    return entry


def _compact_node(node: dict[str, Any]) -> dict[str, Any]:
    """Return a token-efficient summary card for a graph node."""
    card: dict[str, Any] = {
        "id": node["id"],
        "kind": node["kind"],
        "name": node["name"],
        "file_path": node["file_path"],
    }
    if node.get("start_line"):
        card["lines"] = f"{node['start_line']}-{node['end_line']}"
    if node.get("signature"):
        compact_sig = " ".join(str(node["signature"]).split())
        card["signature"] = (
            compact_sig if len(compact_sig) <= 160 else f"{compact_sig[:157]}..."
        )
    if node.get("token_estimate"):
        card["token_estimate"] = node["token_estimate"]
    if node.get("in_degree"):
        card["in_degree"] = node["in_degree"]
    if node.get("enrichment"):
        enr = node["enrichment"]
        card["semantic_summary"] = enr["semantic_summary"]
        if enr["domain_tags"]:
            card["domain_tags"] = enr["domain_tags"]
        if enr["invariants"]:
            card["invariants"] = enr["invariants"]
        if enr["stale"]:
            card["enrichment_stale"] = True
    elif node.get("summary"):
        card["summary"] = str(node["summary"])[:200]
    return card


def _detect_compose_services(repo_root: Path) -> list[str]:
    """Extract service names from docker-compose.yml/compose.yml if present."""
    for fname in (
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
    ):
        fpath = repo_root / fname
        if not fpath.exists():
            continue
        try:
            raw = yaml.safe_load(fpath.read_text(encoding="utf-8", errors="ignore"))
        except yaml.YAMLError:
            continue
        if isinstance(raw, dict) and isinstance(raw.get("services"), dict):
            return sorted(str(k) for k in raw["services"])
    return []


def build_project_brief(
    repo_root: Path,
    store: GraphStore,
    *,
    max_tokens: int = 2600,
) -> dict[str, Any]:
    """
    One-Shot Project Dossier for broad 'explain this project / architecture' queries.
    Combines stack, docker services, README overview, layer/module summaries,
    endpoints + handler call chains, top hubs with connections, models, env vars,
    flows, and policies in a SINGLE compact JSON response.
    """
    stack = detect_repo_stack(repo_root)
    stats = store.get_stats()
    all_nodes = store.list_all_active_nodes()
    node_by_id = {str(n["id"]): n for n in all_nodes}
    file_layers = {
        str(row["path"]): str(row["layer"]) for row in store.list_indexed_files()
    }

    # 1. README / Top Doc Overview (prevents agent from reading README.md separately)
    doc_overview: list[dict[str, str]] = []
    readme_chars = 0
    for doc in store.get_nodes_by_kind("doc_section", limit=15):
        fp = str(doc.get("file_path") or "")
        if "readme" not in fp.lower() and len(doc_overview) >= 4:
            continue
        snippet = str(doc.get("summary") or "").strip()[:360]
        if not snippet or readme_chars + len(snippet) > 1400:
            continue
        doc_overview.append(
            {
                "file": fp,
                "heading": str(doc.get("signature") or doc["name"]),
                "excerpt": snippet,
            }
        )
        readme_chars += len(snippet)

    # 2. Architecture by Layer: modules + key symbols + summaries (skip empty __init__)
    symbols_by_file: dict[str, list[str]] = defaultdict(list)
    for n in all_nodes:
        node_fp = n.get("file_path")
        if node_fp and n["kind"] in ("class", "data_model", "function", "endpoint"):
            symbols_by_file[str(node_fp)].append(str(n["name"]))

    layers: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for n in all_nodes:
        if n["kind"] != "module":
            continue
        fp = str(n.get("file_path") or "")
        syms = symbols_by_file.get(fp, [])
        if n["name"] == "__init__" and not syms:
            continue
        layer = file_layers.get(fp, "app")
        entry: dict[str, Any] = {
            "id": n["id"],
            "file": fp,
            "symbols": syms[:8],
        }
        enr = n.get("enrichment")
        if enr:
            entry["purpose"] = enr["semantic_summary"][:200]
        elif n.get("summary"):
            entry["purpose"] = str(n["summary"])[:180]
        layers[layer].append(entry)

    # 3. API Endpoints with their resolved handler + 1-hop callees
    endpoints: list[dict[str, Any]] = []
    for ep in store.get_nodes_by_kind("endpoint", limit=30):
        ep_id = str(ep["id"])
        handlers = store.get_outgoing_edges(ep_id, relations=["HANDLED_BY"])
        handler_info: dict[str, Any] = {}
        if handlers:
            h_id = str(handlers[0]["target_id"])
            h_node = node_by_id.get(h_id)
            callees = [
                str(e["target_id"]).split("::")[-1]
                for e in store.get_outgoing_edges(h_id, relations=["CALLS"])[:6]
            ]
            handler_info = {
                "handler_id": h_id,
                "file": h_node["file_path"] if h_node else None,
                "calls": callees,
            }
        endpoints.append(
            {
                "endpoint": ep["name"],
                "file": ep["file_path"],
                "summary": str(ep.get("summary") or "")[:160],
                **handler_info,
            }
        )

    # 4. Top Hubs with resolved incoming/outgoing connections (avoids N inspect calls!)
    top_hubs: list[dict[str, Any]] = []
    for hub in store.get_hubs(limit=10):
        hid = str(hub["id"])
        callers = [
            str(e["source_id"]).split("::")[-1]
            for e in store.get_incoming_edges(
                hid, relations=["CALLS", "IMPORTS_SYMBOL", "TESTS"]
            )[:6]
        ]
        callees = [
            str(e["target_id"]).split("::")[-1]
            for e in store.get_outgoing_edges(
                hid, relations=["CALLS", "USES_TYPE", "READS_ENV", "TRIGGERS_ASYNC"]
            )[:6]
        ]
        card = _compact_node(hub)
        card["called_by"] = callers
        card["depends_on"] = callees
        top_hubs.append(card)

    # 5. Data Models, Env Vars, Flows, and Policies
    models = [
        {"id": m["id"], "name": m["name"], "file": m["file_path"]}
        for m in store.get_nodes_by_kind("data_model", limit=25)
    ]
    env_vars = [n["name"] for n in store.get_nodes_by_kind("env_var", limit=40)]
    flows = [
        {
            "id": f["id"],
            "name": f["name"],
            "summary": f["summary"],
            "steps": [
                {"node": s["target_node_id"], "note": s["step_note"]}
                for s in f.get("steps", [])
            ],
        }
        for f in store.list_flows()
    ]
    policies = [
        {"id": p["id"], "title": p["name"], "rule": p["summary"][:180]}
        for p in store.get_nodes_by_kind("policy", limit=20)
    ]
    recent_evolution = {
        "features": [
            _compact_memory_entry(store, n)
            for n in store.get_nodes_by_kind("feature", limit=6)
        ],
        "decisions": [
            _compact_memory_entry(store, n)
            for n in store.get_nodes_by_kind("decision", limit=8)
        ],
        "pitfalls": [
            _compact_memory_entry(store, n)
            for n in store.get_nodes_by_kind("pitfall", limit=8)
        ],
        "preferences": [
            _compact_memory_entry(store, n)
            for n in store.get_nodes_by_kind("preference", limit=8)
        ],
    }

    brief: dict[str, Any] = {
        "project": repo_root.name,
        "mode": stack.mode,
        "stack": {
            "languages": stack.languages,
            "frameworks": stack.frameworks,
            "linters": stack.linters,
            "type_checkers": stack.type_checkers,
            "test_runners": stack.test_runners,
            "ci": stack.ci_systems,
            "compose_services": _detect_compose_services(repo_root),
        },
        "stats": stats,
        "readme_overview": doc_overview,
        "recent_evolution": recent_evolution,
        "architecture_by_layer": dict(sorted(layers.items())),
        "endpoints": endpoints,
        "top_hubs": top_hubs,
        "data_models": models,
        "env_vars": env_vars,
        "business_flows": flows,
        "policies": policies,
    }

    # Trim layer lists gently only if huge repo exceeds budget
    budget_chars = max(2000, max_tokens * 4)
    if len(json.dumps(brief)) > budget_chars:
        for layer, items in brief["architecture_by_layer"].items():
            brief["architecture_by_layer"][layer] = items[:12]
        brief["truncated_layers"] = True

    brief["estimated_tokens"] = len(json.dumps(brief)) // 4
    return brief


def build_repo_map(store: GraphStore, *, top_hubs: int = 12) -> dict[str, Any]:
    """Level 0: Compact architectural skeleton for fast project onboarding."""
    stats = store.get_stats()
    layers: dict[str, list[str]] = defaultdict(list)
    for frow in store.list_indexed_files(file_type="code"):
        layers[str(frow["layer"])].append(str(frow["path"]))

    hubs = [_compact_node(n) for n in store.get_hubs(limit=top_hubs)]
    endpoints = [
        _compact_node(n) for n in store.get_nodes_by_kind("endpoint", limit=40)
    ]
    models = [_compact_node(n) for n in store.get_nodes_by_kind("data_model", limit=30)]
    env_vars = [n["name"] for n in store.get_nodes_by_kind("env_var", limit=50)]
    flows = [
        {
            "id": f["id"],
            "name": f["name"],
            "summary": f["summary"],
            "step_count": len(f.get("steps", [])),
        }
        for f in store.list_flows()
    ]
    docs = [
        {
            "id": d["id"],
            "file_path": d["file_path"],
            "heading": d["signature"] or d["name"],
            "token_estimate": d["token_estimate"],
        }
        for d in store.get_nodes_by_kind("doc_section", limit=30)
    ]

    return {
        "stats": stats,
        "layers": {layer: paths for layer, paths in sorted(layers.items())},
        "top_hubs": hubs,
        "endpoints": endpoints,
        "data_models": models,
        "env_vars": env_vars,
        "business_flows": flows,
        "doc_sections": docs,
    }


def search_graph(
    store: GraphStore, query: str, *, kind: str = "all", limit: int = 15
) -> dict[str, Any]:
    """Level 1: Unified FTS5 search across code AST, docs, flows, and enrichments."""
    matches = store.search_fts(query, kind=kind, limit=limit)
    return {
        "query": query,
        "kind": kind,
        "count": len(matches),
        "results": [_compact_node(n) for n in matches],
    }


def inspect_node(
    store: GraphStore, identifier: str, *, depth: int = 2
) -> dict[str, Any]:
    """Level 2: Detailed symbol card with resolved incoming/outgoing connections."""
    node = store.resolve_identifier(identifier)
    if not node:
        return {"error": f"Symbol or node not found: {identifier}"}

    node_id = str(node["id"])
    incoming = store.get_incoming_edges(node_id)
    outgoing = store.get_outgoing_edges(node_id)

    def summarize_edges(
        edges: list[dict[str, Any]], key: str
    ) -> dict[str, list[dict[str, Any]]]:
        grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for edge in edges:
            peer_id = str(edge[key])
            peer = store.get_node(peer_id)
            entry: dict[str, Any] = {
                "node_id": peer_id,
                "name": peer["name"] if peer else peer_id,
                "kind": peer["kind"] if peer else "external",
                "file_path": peer["file_path"] if peer else None,
                "confidence": edge["confidence"],
                "origin": edge["origin"],
            }
            if edge["callsite_line"]:
                entry["line"] = edge["callsite_line"]
            if edge["metadata"]:
                entry["metadata"] = edge["metadata"]
            grouped[str(edge["relation"])].append(entry)
        return dict(grouped)

    # Multi-hop neighborhood preview for depth >= 2
    extended_neighbors: list[dict[str, Any]] = []
    if depth >= 2:
        visited: set[str] = {node_id}
        frontier: deque[tuple[str, int]] = deque([(node_id, 0)])
        while frontier and len(extended_neighbors) < 25:
            cur_id, cur_depth = frontier.popleft()
            if cur_depth >= depth:
                continue
            for edge in store.get_outgoing_edges(cur_id) + store.get_incoming_edges(
                cur_id
            ):
                if edge["relation"] in ("CONTAINS", "HAS_METHOD", "DEPENDS_EXTERNAL"):
                    continue
                nxt = (
                    edge["target_id"]
                    if edge["source_id"] == cur_id
                    else edge["source_id"]
                )
                if nxt in visited:
                    continue
                visited.add(nxt)
                nxt_node = store.get_node(nxt)
                if nxt_node and cur_depth + 1 >= 2:
                    extended_neighbors.append(
                        {
                            "hop": cur_depth + 1,
                            "via_relation": edge["relation"],
                            "node": _compact_node(nxt_node),
                        }
                    )
                frontier.append((nxt, cur_depth + 1))

    return {
        "node": node,
        "incoming": summarize_edges(incoming, "source_id"),
        "outgoing": summarize_edges(outgoing, "target_id"),
        "extended_neighborhood": extended_neighbors,
    }


def slice_node_code(
    repo_root: Path,
    store: GraphStore,
    identifier: str,
    *,
    with_types: bool = False,
) -> dict[str, Any]:
    """Level 3: Fetch ONLY exact source lines for a node (+ optional type schemas)."""
    node = store.resolve_identifier(identifier)
    if not node:
        return {"error": f"Node not found: {identifier}"}
    if not node.get("file_path") or not node.get("start_line"):
        return {
            "symbol": _compact_node(node),
            "code": node.get("summary", ""),
            "related_types": [],
        }

    def read_span(file_path: str, start: int, end: int) -> str:
        abs_path = repo_root / file_path
        if not abs_path.exists():
            return f"<source file not found: {file_path}>"
        lines = abs_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        snippet = lines[max(0, start - 1) : end]
        return "\n".join(
            f"{idx}: {line}" for idx, line in enumerate(snippet, start=start)
        )

    result: dict[str, Any] = {
        "symbol": _compact_node(node),
        "code": read_span(
            str(node["file_path"]),
            int(node["start_line"]),
            int(node["end_line"] or node["start_line"]),
        ),
        "related_types": [],
    }

    if with_types:
        seen: set[str] = {str(node["id"])}
        type_edges = store.get_outgoing_edges(
            str(node["id"]), relations=["USES_TYPE", "RETURNS_TYPE", "INHERITS"]
        )
        for edge in type_edges:
            tid = str(edge["target_id"])
            if tid in seen:
                continue
            seen.add(tid)
            tnode = store.get_node(tid)
            if tnode and tnode.get("file_path") and tnode.get("start_line"):
                result["related_types"].append(
                    {
                        "relation": edge["relation"],
                        "symbol": _compact_node(tnode),
                        "code": read_span(
                            str(tnode["file_path"]),
                            int(tnode["start_line"]),
                            int(tnode["end_line"] or tnode["start_line"]),
                        ),
                    }
                )

    return result


def analyze_impact(
    store: GraphStore, identifier: str, *, depth: int = 3
) -> dict[str, Any]:
    """Compute transitive blast radius (callers, endpoints, tests) before editing."""
    root = store.resolve_identifier(identifier)
    if not root:
        return {"error": f"Node not found: {identifier}"}

    root_id = str(root["id"])
    visited: set[str] = {root_id}
    queue: deque[tuple[str, int, str]] = deque([(root_id, 0, "root")])

    impacted_symbols: list[dict[str, Any]] = []
    impacted_endpoints: list[dict[str, Any]] = []
    impacted_tests: list[dict[str, Any]] = []

    while queue:
        cur_id, hop, _ = queue.popleft()
        if hop >= depth:
            continue
        for edge in store.get_incoming_edges(cur_id, relations=IMPACT_RELATIONS):
            src_id = str(edge["source_id"])
            if src_id in visited:
                continue
            visited.add(src_id)
            src_node = store.get_node(src_id)
            if not src_node:
                continue
            entry = {
                "hop": hop + 1,
                "via_relation": edge["relation"],
                "node": _compact_node(src_node),
            }
            if src_node["kind"] == "test":
                impacted_tests.append(entry)
            elif src_node["kind"] == "endpoint":
                impacted_endpoints.append(entry)
            else:
                impacted_symbols.append(entry)
            queue.append((src_id, hop + 1, str(edge["relation"])))

    return {
        "target": _compact_node(root),
        "depth": depth,
        "impacted_endpoints": impacted_endpoints,
        "impacted_tests": impacted_tests,
        "impacted_symbols": impacted_symbols,
        "total_impacted": (
            len(impacted_endpoints) + len(impacted_tests) + len(impacted_symbols)
        ),
    }


def build_context_pack(
    store: GraphStore,
    *,
    query: str | None = None,
    files: list[str] | None = None,
    depth: int = 2,
    max_tokens: int = 1500,
) -> dict[str, Any]:
    """Assemble a strictly token-budgeted unified F3 context pack for coding agents."""
    char_budget = max(400, max_tokens * 4)
    used_chars = 0
    truncated = False

    pack: dict[str, Any] = {
        "query": query,
        "files": files or [],
        "max_tokens": max_tokens,
        "policies": [],
        "flows": [],
        "code_nodes": [],
        "doc_sections": [],
        "memories": [],
        "truncated": False,
    }

    def try_add(bucket: str, item: dict[str, Any]) -> bool:
        nonlocal used_chars, truncated
        cost = len(json.dumps(item))
        if used_chars + cost > char_budget:
            truncated = True
            return False
        pack[bucket].append(item)
        used_chars += cost
        return True

    # 1. Policies first (scoped to target files when `--files` provided)
    norm_target_files = [
        f.strip().replace("\\", "/").lstrip("./") for f in (files or []) if f.strip()
    ]
    all_policies = store.get_nodes_by_kind("policy", limit=30)
    if norm_target_files:

        def _policy_matches_files(pol_node: dict[str, Any]) -> bool:
            meta = pol_node.get("metadata") or {}
            if meta.get("locked"):
                return True
            globs = list(meta.get("applies_to") or ["**/*"])
            for rel in norm_target_files:
                for pat in globs:
                    if (
                        fnmatch(rel, pat)
                        or (pat.startswith("**/") and fnmatch(rel, pat[3:]))
                        or ("/**/" in pat and fnmatch(rel, pat.replace("/**/", "/")))
                    ):
                        return True
            return False

        selected_policies = [p for p in all_policies if _policy_matches_files(p)]
    else:
        selected_policies = all_policies

    for pol in selected_policies:
        if not try_add("policies", _compact_node(pol)):
            pack["truncated"] = True
            return pack

    # 2. Seed nodes from explicit files + FTS query
    seeds: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    if files:
        norm_files = [f.strip().replace("\\", "/") for f in files if f.strip()]
        for node in store.get_nodes_in_files(norm_files):
            if node["id"] not in seen_ids:
                seeds.append(node)
                seen_ids.add(str(node["id"]))
    if query:
        for node in store.search_fts(query, limit=15):
            if node["id"] not in seen_ids:
                seeds.append(node)
                seen_ids.add(str(node["id"]))
    if not seeds:
        for node in store.get_hubs(limit=10):
            if node["id"] not in seen_ids:
                seeds.append(node)
                seen_ids.add(str(node["id"]))

    # 3. Expand direct neighbors up to `depth`
    expanded = list(seeds)
    frontier: deque[tuple[str, int]] = deque([(str(n["id"]), 0) for n in seeds[:8]])
    while frontier and len(expanded) < 35:
        cur_id, hop = frontier.popleft()
        if hop >= depth:
            continue
        for edge in store.get_outgoing_edges(cur_id) + store.get_incoming_edges(cur_id):
            if edge["relation"] in ("CONTAINS", "DEPENDS_EXTERNAL"):
                continue
            peer_id = (
                str(edge["target_id"])
                if edge["source_id"] == cur_id
                else str(edge["source_id"])
            )
            if peer_id in seen_ids:
                continue
            peer = store.get_node(peer_id)
            if peer:
                seen_ids.add(peer_id)
                expanded.append(peer)
                frontier.append((peer_id, hop + 1))

    # 4. Pack into buckets under token budget
    for node in expanded:
        kind = node["kind"]
        if kind in _MEMORY_KINDS:
            if not try_add("memories", _compact_memory_entry(store, node)):
                break
            continue
        bucket = (
            "flows"
            if kind == "flow"
            else "doc_sections"
            if kind == "doc_section"
            else "code_nodes"
        )
        if not try_add(bucket, _compact_node(node)):
            break

    pack["truncated"] = truncated
    pack["estimated_tokens"] = used_chars // 4
    return pack

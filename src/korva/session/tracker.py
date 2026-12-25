"""Track repo evolution across sessions and nudge agents only on real signal."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from korva.core.git_utils import (
    get_current_branch,
    get_head_commit,
    get_working_diff_stats,
)
from korva.core.models import (
    EdgeRecord,
    SessionLog,
    SessionSaveInput,
    utc_now_iso,
)
from korva.core.paths import FactoryPaths
from korva.core.scrubber import scrub_text
from korva.core.state import load_state, save_state
from korva.graph.ast_indexer import refresh_code_graph
from korva.graph.store import GraphStore
from korva.memory.manager import (
    hydrate_memories_from_disk,
    save_memory_record,
)

SIGNAL_MIN_FILES = 2
SIGNAL_MIN_LINES = 30
CORE_HUB_IN_DEGREE = 5


def _current_code_symbol_ids(store: GraphStore) -> list[str]:
    nodes = store.list_code_nodes_for_lookup()
    return sorted(
        str(n["id"])
        for n in nodes
        if n["kind"] in ("class", "data_model", "function", "method", "endpoint")
    )


def compute_session_diff(
    paths: FactoryPaths, store: GraphStore, *, refresh_ast: bool = True
) -> dict[str, Any]:
    """
    Deterministically compute what changed since the last saved session:
    changed files/lines, added/deleted AST symbols, touched Core Hubs, and stale docs.
    """
    if refresh_ast:
        refresh_code_graph(paths, store)

    state = load_state(paths)
    git_stats = get_working_diff_stats(paths.repo_root, state.last_session_commit)
    changed_files: list[str] = list(git_stats["changed_files"])
    changed_lines = int(git_stats["changed_lines"])

    current_symbols = set(_current_code_symbol_ids(store))
    prev_symbols = set(state.last_session_symbol_ids)
    added_symbols = sorted(current_symbols - prev_symbols) if prev_symbols else []
    deleted_symbols = sorted(prev_symbols - current_symbols) if prev_symbols else []

    touched_hubs: list[dict[str, Any]] = []
    stale_enrichments: list[str] = []
    affected_memories: list[dict[str, Any]] = []
    seen_mem: set[str] = set()

    if changed_files:
        for node in store.get_nodes_in_files(changed_files):
            nid = str(node["id"])
            if int(node.get("in_degree") or 0) >= CORE_HUB_IN_DEGREE:
                touched_hubs.append(
                    {
                        "id": nid,
                        "name": node["name"],
                        "in_degree": node["in_degree"],
                    }
                )
            enr = node.get("enrichment")
            if enr and enr.get("stale"):
                stale_enrichments.append(nid)
            for edge in store.get_incoming_edges(nid, relations=["AFFECTS"]):
                mid = str(edge["source_id"])
                if mid not in seen_mem:
                    seen_mem.add(mid)
                    mnode = store.get_node(mid)
                    if mnode and mnode["status"] == "active":
                        affected_memories.append(
                            {
                                "id": mid,
                                "kind": mnode["kind"],
                                "title": mnode["name"],
                            }
                        )

    return {
        "since_commit": state.last_session_commit or "initial",
        "current_commit": get_head_commit(paths.repo_root),
        "branch": get_current_branch(paths.repo_root),
        "changed_files": changed_files,
        "changed_file_count": len(changed_files),
        "changed_lines": changed_lines,
        "added_symbols": added_symbols[:25],
        "deleted_symbols": deleted_symbols[:25],
        "touched_hubs": touched_hubs[:15],
        "stale_enrichments": stale_enrichments[:15],
        "affected_memories": affected_memories[:15],
    }


def check_session_nudge(paths: FactoryPaths, store: GraphStore) -> dict[str, Any]:
    """Sub-50ms Stop-hook signal gate: nudge only when meaningful changes occurred."""
    diff = compute_session_diff(paths, store, refresh_ast=False)
    reasons: list[str] = []
    if diff["changed_file_count"] >= SIGNAL_MIN_FILES:
        reasons.append(f"{diff['changed_file_count']} files changed")
    if diff["changed_lines"] >= SIGNAL_MIN_LINES:
        reasons.append(f"{diff['changed_lines']} lines changed")
    if diff["added_symbols"] or diff["deleted_symbols"]:
        reasons.append(
            f"{len(diff['added_symbols'])} added / "
            f"{len(diff['deleted_symbols'])} deleted symbols"
        )
    if diff["touched_hubs"]:
        reasons.append(f"{len(diff['touched_hubs'])} core hub(s) modified")

    should_nudge = len(reasons) > 0
    message = ""
    if should_nudge:
        message = (
            f"[korva] Meaningful changes detected ({', '.join(reasons)}). "
            "Before finishing, record key features, trade-off decisions, pitfalls, "
            "or preferences via ONE call: `korva session save --json '{...}'` "
            "(run `korva session diff --json` if you need the exact symbol delta)."
        )

    return {
        "should_nudge": should_nudge,
        "reasons": reasons,
        "message": message,
        "diff": diff,
    }


def _resolve_touched_module_ids(
    store: GraphStore, touched_files: list[str], *, limit: int = 8
) -> list[str]:
    """Map changed repo file paths to existing `mod:*` node IDs."""
    mod_ids: list[str] = []
    seen: set[str] = set()
    for raw_path in touched_files:
        norm = raw_path.strip().replace("\\", "/").lstrip("./")
        if not norm:
            continue
        node = store.resolve_identifier(f"mod:{norm}") or store.resolve_identifier(norm)
        if node and str(node["id"]) not in seen:
            seen.add(str(node["id"]))
            mod_ids.append(str(node["id"]))
            if len(mod_ids) >= limit:
                break
    return mod_ids


def _shares_scope(a_nodes: list[str], b_nodes: list[str], single_topic: bool) -> bool:
    if single_topic:
        return True
    if not a_nodes or not b_nodes:
        return False
    return bool(set(a_nodes) & set(b_nodes))


def save_session(
    paths: FactoryPaths, store: GraphStore, payload: SessionSaveInput
) -> dict[str, Any]:
    """Scrub, write timestamped session JSON, wire causal learnings, update state."""
    paths.ensure_local_dirs()
    now_dt = datetime.now(UTC)
    ts_slug = now_dt.strftime("%Y-%m-%dT%H-%M-%SZ")
    session_id = f"sess-{now_dt.strftime('%Y%m%d-%H%M%S')}"
    head_commit = get_head_commit(paths.repo_root)
    branch = get_current_branch(paths.repo_root)

    clean_summary, redacted = scrub_text(payload.summary)
    diff_stats = get_working_diff_stats(paths.repo_root, None)
    touched = payload.touched_files or list(diff_stats["changed_files"])
    touched_modules = _resolve_touched_module_ids(store, touched)

    # Zero-orphan auto-binding: attach touched code modules if affected_nodes omitted
    for feat in payload.features:
        if not feat.affected_nodes and touched_modules:
            feat.affected_nodes = list(touched_modules)
    for dec in payload.decisions:
        if not dec.affected_nodes and touched_modules:
            dec.affected_nodes = list(touched_modules)
    for pit in payload.pitfalls:
        if not pit.affected_nodes and touched_modules:
            pit.affected_nodes = list(touched_modules)
    for pref in payload.preferences:
        if not pref.affected_nodes and pref.scope == "project" and touched_modules:
            pref.affected_nodes = list(touched_modules[:5])

    # Organic intra-session causal linking so decisions/pitfalls/features/preferences
    # automatically form a traversable WHY chain over time.
    single_feat = len(payload.features) == 1
    single_pit = len(payload.pitfalls) == 1
    single_dec = len(payload.decisions) == 1

    for dec in payload.decisions:
        if not dec.motivated_by:
            for pit in payload.pitfalls:
                if _shares_scope(dec.affected_nodes, pit.affected_nodes, single_pit):
                    dec.motivated_by.append(f"pit:{pit.id}")
            for feat in payload.features:
                if _shares_scope(dec.affected_nodes, feat.affected_nodes, single_feat):
                    dec.motivated_by.append(f"feat:{feat.id}")

    for pit in payload.pitfalls:
        if not pit.prevented_by:
            for dec in payload.decisions:
                if _shares_scope(pit.affected_nodes, dec.affected_nodes, single_dec):
                    pit.prevented_by.append(f"dec:{dec.id}")
        if not pit.motivated_by:
            for feat in payload.features:
                if _shares_scope(pit.affected_nodes, feat.affected_nodes, single_feat):
                    pit.motivated_by.append(f"feat:{feat.id}")

    for pref in payload.preferences:
        if not pref.motivated_by:
            for dec in payload.decisions:
                if _shares_scope(pref.affected_nodes, dec.affected_nodes, single_dec):
                    pref.motivated_by.append(f"dec:{dec.id}")
            if not pref.motivated_by:
                for pit in payload.pitfalls:
                    if _shares_scope(
                        pref.affected_nodes, pit.affected_nodes, single_pit
                    ):
                        pref.motivated_by.append(f"pit:{pit.id}")

    saved_counts = {
        "features": 0,
        "decisions": 0,
        "pitfalls": 0,
        "preferences": 0,
    }
    links_added = 0
    unresolved_refs: list[str] = []

    for feat in payload.features:
        res = save_memory_record(paths, store, "feature", feat)
        redacted.extend(res["redacted_secrets"])
        saved_counts["features"] += 1
    for dec in payload.decisions:
        res = save_memory_record(paths, store, "decision", dec)
        redacted.extend(res["redacted_secrets"])
        saved_counts["decisions"] += 1
    for pit in payload.pitfalls:
        res = save_memory_record(paths, store, "pitfall", pit)
        redacted.extend(res["redacted_secrets"])
        saved_counts["pitfalls"] += 1
    for pref in payload.preferences:
        res = save_memory_record(paths, store, "preference", pref)
        redacted.extend(res["redacted_secrets"])
        saved_counts["preferences"] += 1

    # Pass 2: re-wire all cross-memory edges now that every node exists in graph.db
    hydrate_memories_from_disk(paths, store)

    # Apply any explicit semantic cross-links submitted with the session
    for link in payload.links:
        src = store.resolve_identifier(link.source_id)
        dst = store.resolve_identifier(link.target_id)
        if not src or not dst:
            unresolved_refs.append(
                f"{link.relation}:{link.source_id}->{link.target_id}"
            )
            continue
        clean_reason, found = scrub_text(link.reason)
        redacted.extend(found)
        store.upsert_semantic_edge(
            EdgeRecord(
                source_id=str(src["id"]),
                target_id=str(dst["id"]),
                relation=link.relation,
                origin="agent_enriched",
                metadata={"reason": clean_reason, "agent": link.agent},
            )
        )
        links_added += 1
    if links_added:
        store.recompute_node_degrees()

    log = SessionLog(
        session_id=session_id,
        timestamp=utc_now_iso(),
        agent=payload.agent,
        branch=branch,
        base_commit=head_commit,
        touched_files=touched,
        summary=clean_summary,
        features=payload.features,
        decisions=payload.decisions,
        pitfalls=payload.pitfalls,
        preferences=payload.preferences,
    )
    session_file = paths.sessions_dir / f"{ts_slug}.json"
    session_file.write_text(log.model_dump_json(indent=2) + "\n", encoding="utf-8")

    # Update checkpoint so Stop hook resets cleanly
    state = load_state(paths)
    state.last_session_commit = head_commit
    state.last_session_at = log.timestamp
    state.last_session_symbol_ids = _current_code_symbol_ids(store)
    save_state(paths, state)

    return {
        "status": "session_saved",
        "session_id": session_id,
        "session_file": str(session_file),
        "saved": saved_counts,
        "links_added": links_added,
        "unresolved_refs": unresolved_refs,
        "redacted_secrets": sorted(set(redacted)),
    }

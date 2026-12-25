"""Layer-B coding-agent semantic enrichment, runtime links, and business flows."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from korva.core.models import (
    EdgeRecord,
    EnrichBatchInput,
    EnrichmentInput,
    EnrichmentRecord,
    FlowInput,
    SemanticLinkInput,
    utc_now_iso,
)
from korva.core.paths import FactoryPaths
from korva.core.scrubber import scrub_text
from korva.graph.store import GraphStore


def apply_node_enrichment(
    paths: FactoryPaths, store: GraphStore, payload: EnrichmentInput
) -> dict[str, Any]:
    """Validate, scrub, store, and persist a semantic enrichment for a graph node."""
    node = store.resolve_identifier(payload.node_id)
    if not node:
        raise ValueError(f"Graph node not found: {payload.node_id}")

    canonical_id = str(node["id"])
    clean_summary, redacted = scrub_text(payload.semantic_summary)
    clean_invariants: list[str] = []
    for inv in payload.invariants:
        cleaned_inv, inv_redacted = scrub_text(inv)
        redacted.extend(inv_redacted)
        if cleaned_inv.strip():
            clean_invariants.append(cleaned_inv.strip())

    clean_tags = sorted(
        {tag.strip().lower() for tag in payload.domain_tags if tag.strip()}
    )
    file_sha = (
        store.get_file_hash(node["file_path"]) if node.get("file_path") else "virtual"
    ) or "unknown"

    record = EnrichmentRecord(
        node_id=canonical_id,
        semantic_summary=clean_summary,
        domain_tags=clean_tags,
        invariants=clean_invariants,
        enriched_file_sha=file_sha,
        enriched_by_agent=payload.agent,
        enriched_at=utc_now_iso(),
    )
    store.upsert_enrichment(record)
    _upsert_jsonl_record(
        paths.enrichments_jsonl, key_field="node_id", item=record.model_dump()
    )
    return {
        "status": "enriched",
        "node_id": canonical_id,
        "domain_tags": clean_tags,
        "redacted_secrets": sorted(set(redacted)),
    }


def apply_semantic_link(
    paths: FactoryPaths, store: GraphStore, payload: SemanticLinkInput
) -> dict[str, Any]:
    """Validate, scrub, and persist an implicit runtime or semantic edge."""
    src_node = store.resolve_identifier(payload.source_id)
    dst_node = store.resolve_identifier(payload.target_id)
    if not src_node:
        raise ValueError(f"Source node not found: {payload.source_id}")
    if not dst_node:
        raise ValueError(f"Target node not found: {payload.target_id}")

    clean_reason, redacted = scrub_text(payload.reason)
    metadata: dict[str, Any] = {"reason": clean_reason, "agent": payload.agent}
    if payload.channel:
        metadata["channel"] = payload.channel

    edge = EdgeRecord(
        source_id=str(src_node["id"]),
        target_id=str(dst_node["id"]),
        relation=payload.relation,
        origin="agent_enriched",
        confidence=1.0,
        callsite_line=0,
        metadata=metadata,
    )
    store.upsert_semantic_edge(edge)
    store.recompute_node_degrees()

    edge_key = f"{edge.source_id}|{edge.relation}|{edge.target_id}"
    serialized = edge.model_dump()
    serialized["edge_key"] = edge_key
    _upsert_jsonl_record(
        paths.semantic_edges_jsonl, key_field="edge_key", item=serialized
    )
    return {
        "status": "linked",
        "source_id": edge.source_id,
        "relation": edge.relation,
        "target_id": edge.target_id,
        "redacted_secrets": sorted(set(redacted)),
    }


def apply_business_flow(
    paths: FactoryPaths, store: GraphStore, payload: FlowInput
) -> dict[str, Any]:
    """Validate, scrub, and persist an end-to-end business flow spanning graph nodes."""
    clean_summary, redacted = scrub_text(payload.summary)
    clean_tags = sorted(
        {tag.strip().lower() for tag in payload.domain_tags if tag.strip()}
    )

    resolved_steps: list[tuple[str, str]] = []
    for step in payload.steps:
        node = store.resolve_identifier(step.node_id)
        if not node:
            raise ValueError(f"Flow step node not found: {step.node_id}")
        clean_note, note_redacted = scrub_text(step.note)
        redacted.extend(note_redacted)
        resolved_steps.append((str(node["id"]), clean_note))

    store.upsert_flow(
        flow_id=payload.id,
        name=payload.name,
        summary=clean_summary,
        domain_tags=clean_tags,
        steps=resolved_steps,
        agent=payload.agent,
    )

    flow_record = {
        "id": payload.id,
        "name": payload.name,
        "summary": clean_summary,
        "domain_tags": clean_tags,
        "steps": [
            {"node_id": node_id, "note": note} for node_id, note in resolved_steps
        ],
        "agent": payload.agent,
        "updated_at": utc_now_iso(),
    }
    _upsert_jsonl_record(paths.flows_jsonl, key_field="id", item=flow_record)
    return {
        "status": "flow_saved",
        "flow_id": f"flow:{payload.id}",
        "step_count": len(resolved_steps),
        "redacted_secrets": sorted(set(redacted)),
    }


def apply_enrichment_batch(
    paths: FactoryPaths, store: GraphStore, payload: EnrichBatchInput
) -> dict[str, Any]:
    """Apply enrichments, runtime links, and business flows in ONE batch call."""
    enriched_ids: list[str] = []
    linked_edges: list[dict[str, str]] = []
    saved_flows: list[str] = []
    errors: list[str] = []
    redacted: set[str] = set()

    for item in payload.enrichments:
        if item.agent == "coding-agent" and payload.agent != "coding-agent":
            item = item.model_copy(update={"agent": payload.agent})
        try:
            res = apply_node_enrichment(paths, store, item)
            enriched_ids.append(str(res["node_id"]))
            redacted.update(res.get("redacted_secrets", []))
        except ValueError as exc:
            errors.append(f"enrichment[{item.node_id}]: {exc}")

    for link in payload.links:
        if link.agent == "coding-agent" and payload.agent != "coding-agent":
            link = link.model_copy(update={"agent": payload.agent})
        try:
            res = apply_semantic_link(paths, store, link)
            linked_edges.append(
                {
                    "source_id": str(res["source_id"]),
                    "relation": str(res["relation"]),
                    "target_id": str(res["target_id"]),
                }
            )
            redacted.update(res.get("redacted_secrets", []))
        except ValueError as exc:
            errors.append(f"link[{link.source_id}->{link.target_id}]: {exc}")

    for flow in payload.flows:
        if flow.agent == "coding-agent" and payload.agent != "coding-agent":
            flow = flow.model_copy(update={"agent": payload.agent})
        try:
            res = apply_business_flow(paths, store, flow)
            saved_flows.append(str(res["flow_id"]))
            redacted.update(res.get("redacted_secrets", []))
        except ValueError as exc:
            errors.append(f"flow[{flow.id}]: {exc}")

    return {
        "status": "batch_applied" if not errors else "partial_success",
        "enriched_count": len(enriched_ids),
        "linked_count": len(linked_edges),
        "flows_count": len(saved_flows),
        "enriched_nodes": enriched_ids,
        "linked_edges": linked_edges,
        "saved_flows": saved_flows,
        "redacted_secrets": sorted(redacted),
        "errors": errors,
    }


def hydrate_enrichments_from_memory(
    paths: FactoryPaths, store: GraphStore
) -> dict[str, int]:
    """Load team-shared JSONL enrichments, semantic links, and flows into SQLite."""
    loaded_enrichments = 0
    if paths.enrichments_jsonl.exists():
        for obj in _read_jsonl(paths.enrichments_jsonl):
            record = EnrichmentRecord.model_validate(obj)
            store.upsert_enrichment(record)
            loaded_enrichments += 1

    loaded_edges = 0
    if paths.semantic_edges_jsonl.exists():
        for obj in _read_jsonl(paths.semantic_edges_jsonl):
            obj.pop("edge_key", None)
            edge = EdgeRecord.model_validate(obj)
            store.upsert_semantic_edge(edge)
            loaded_edges += 1

    loaded_flows = 0
    if paths.flows_jsonl.exists():
        for obj in _read_jsonl(paths.flows_jsonl):
            steps = [(s["node_id"], s.get("note", "")) for s in obj.get("steps", [])]
            store.upsert_flow(
                flow_id=obj["id"],
                name=obj["name"],
                summary=obj["summary"],
                domain_tags=obj.get("domain_tags", []),
                steps=steps,
                agent=obj.get("agent", "coding-agent"),
            )
            loaded_flows += 1

    if loaded_edges > 0:
        store.recompute_node_degrees()

    from korva.memory.manager import hydrate_memories_from_disk

    mem_counts = hydrate_memories_from_disk(paths, store)

    return {
        "hydrated_enrichments": loaded_enrichments,
        "hydrated_edges": loaded_edges,
        "hydrated_flows": loaded_flows,
        "hydrated_memories": sum(mem_counts.values()),
    }


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.strip():
            records.append(json.loads(line))
    return records


def _upsert_jsonl_record(path: Path, *, key_field: str, item: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict[str, Any]] = {}
    if path.exists():
        for obj in _read_jsonl(path):
            key = str(obj.get(key_field, ""))
            if key:
                existing[key] = obj
    existing[str(item[key_field])] = item
    lines = [json.dumps(val, sort_keys=True) for val in existing.values()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

"""Manage structured features, decisions, pitfalls, preferences, and promotion."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from korva.core.git_utils import get_head_commit
from korva.core.models import (
    DecisionRecord,
    EdgeRecord,
    FeatureRecord,
    MemoryKind,
    NodeRecord,
    PitfallRecord,
    PreferenceRecord,
    utc_now_iso,
)
from korva.core.paths import FactoryPaths
from korva.core.scrubber import scrub_text
from korva.graph.store import GraphStore

MEMORY_FILES: dict[MemoryKind, str] = {
    "feature": "features.jsonl",
    "decision": "decisions.jsonl",
    "pitfall": "pitfalls.jsonl",
    "preference": "preferences.jsonl",
}

MEMORY_PREFIXES: dict[MemoryKind, str] = {
    "feature": "feat:",
    "decision": "dec:",
    "pitfall": "pit:",
    "preference": "pref:",
}


def _read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write_jsonl(path: Path, items: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if not items:
        path.write_text("", encoding="utf-8")
        return
    path.write_text(
        "\n".join(json.dumps(item, sort_keys=True) for item in items) + "\n",
        encoding="utf-8",
    )


_MERGE_LIST_FIELDS = (
    "affected_nodes",
    "related_flows",
    "motivated_by",
    "enforced_by",
    "prevented_by",
    "rejected_alternatives",
)


def _merge_unique(existing: list[Any], incoming: list[Any]) -> list[Any]:
    seen: set[str] = set()
    merged: list[Any] = []
    for item in [*existing, *incoming]:
        key = str(item)
        if key and key not in seen:
            seen.add(key)
            merged.append(item)
    return merged


def _upsert_jsonl(path: Path, item: dict[str, Any]) -> dict[str, Any]:
    """Upsert into JSONL while organically merging links & reinforcing count."""
    existing_map = {str(obj["id"]): obj for obj in _read_jsonl(path) if "id" in obj}
    item_id = str(item["id"])
    prev = existing_map.get(item_id)
    merged = dict(item)
    if prev:
        for field in _MERGE_LIST_FIELDS:
            if field in prev or field in item:
                merged[field] = _merge_unique(
                    list(prev.get(field) or []), list(item.get(field) or [])
                )
        if prev.get("created_at"):
            merged["created_at"] = prev["created_at"]
        if prev.get("trust") == "verified":
            merged["trust"] = "verified"
        merged["reinforced_count"] = int(prev.get("reinforced_count") or 1) + 1
        merged["updated_at"] = utc_now_iso()
    else:
        merged.setdefault("reinforced_count", 1)
    existing_map[item_id] = merged
    _write_jsonl(path, list(existing_map.values()))
    return merged


def _memory_file_for(paths: FactoryPaths, kind: MemoryKind, scope: str) -> Path:
    base = paths.universal_memory_dir if scope == "universal" else paths.memory_dir
    return base / MEMORY_FILES[kind]


def _node_id_for(kind: MemoryKind, raw_id: str) -> str:
    prefix = MEMORY_PREFIXES[kind]
    return raw_id if raw_id.startswith(prefix) else f"{prefix}{raw_id}"


def _scrub_record_fields(
    kind: MemoryKind, record: dict[str, Any]
) -> tuple[dict[str, Any], list[str]]:
    redacted: list[str] = []
    cleaned = dict(record)
    for key in ("title", "summary", "rationale", "root_cause", "prevention", "rule"):
        if isinstance(cleaned.get(key), str):
            val, found = scrub_text(cleaned[key])
            cleaned[key] = val
            redacted.extend(found)
    if isinstance(cleaned.get("rejected_alternatives"), list):
        new_alts: list[str] = []
        for alt in cleaned["rejected_alternatives"]:
            val, found = scrub_text(str(alt))
            new_alts.append(val)
            redacted.extend(found)
        cleaned["rejected_alternatives"] = new_alts
    return cleaned, sorted(set(redacted))


def _upsert_memory_node_only(
    store: GraphStore, kind: MemoryKind, data: dict[str, Any]
) -> str:
    node_id = _node_id_for(kind, str(data["id"]))
    title = str(data.get("title") or data.get("rule", "")[:80])
    if kind == "feature":
        summary = str(data.get("summary", ""))
    elif kind == "decision":
        alts = data.get("rejected_alternatives") or []
        alt_txt = f" Rejected: {'; '.join(alts)}." if alts else ""
        summary = f"{data.get('rationale', '')}{alt_txt}"
    elif kind == "pitfall":
        summary = (
            f"Root cause: {data.get('root_cause', '')} "
            f"| Prevention: {data.get('prevention', '')}"
        )
    else:
        ctx = str(data.get("context", "")).strip()
        rule_txt = str(data.get("rule", ""))
        summary = f"{rule_txt} (Context: {ctx})" if ctx else rule_txt

    store.upsert_node(
        NodeRecord(
            id=node_id,
            kind=kind,
            name=title,
            qualified_name=node_id,
            summary=summary[:800],
            metadata=data,
            trust_level=data.get("trust", "auto_observed"),
            status=data.get("status", "active"),
        )
    )
    return node_id


def _wire_memory_edges(
    store: GraphStore, kind: MemoryKind, data: dict[str, Any]
) -> tuple[str, list[str]]:
    """Wire AFFECTS, MOTIVATED_BY, ENFORCED_BY, PREVENTED_BY, and SUPERSEDES edges."""
    node_id = _node_id_for(kind, str(data["id"]))
    unresolved: list[str] = []

    def link_refs(refs: list[Any], relation: str) -> None:
        for ref in refs:
            raw_ref = str(ref).strip()
            if not raw_ref:
                continue
            target = store.resolve_identifier(raw_ref)
            if not target:
                unresolved.append(f"{relation}:{raw_ref}")
                continue
            target_id = str(target["id"])
            if target_id == node_id:
                continue
            store.upsert_semantic_edge(
                EdgeRecord(
                    source_id=node_id,
                    target_id=target_id,
                    relation=relation,
                    origin="agent_enriched",
                    metadata={"memory_kind": kind},
                )
            )

    link_refs(list(data.get("affected_nodes") or []), "AFFECTS")
    link_refs(list(data.get("related_flows") or []), "AFFECTS")
    link_refs(list(data.get("motivated_by") or []), "MOTIVATED_BY")
    link_refs(list(data.get("enforced_by") or []), "ENFORCED_BY")
    link_refs(list(data.get("prevented_by") or []), "PREVENTED_BY")

    # Handle SUPERSEDES lifecycle link
    supersedes_raw = data.get("supersedes")
    if supersedes_raw:
        old_id = _node_id_for(kind, str(supersedes_raw))
        old_node = store.get_node(old_id) or store.resolve_identifier(
            str(supersedes_raw)
        )
        if old_node:
            old_nid = str(old_node["id"])
            store.upsert_node(
                NodeRecord(
                    id=old_nid,
                    kind=old_node["kind"],
                    name=old_node["name"],
                    qualified_name=old_node["qualified_name"],
                    summary=old_node["summary"],
                    metadata=old_node["metadata"],
                    trust_level=old_node["trust_level"],
                    status="superseded",
                )
            )
            store.upsert_semantic_edge(
                EdgeRecord(
                    source_id=node_id,
                    target_id=old_nid,
                    relation="SUPERSEDES",
                    origin="agent_enriched",
                )
            )
        else:
            unresolved.append(f"SUPERSEDES:{supersedes_raw}")

    return node_id, unresolved


def _sync_memory_item_to_graph(
    store: GraphStore, kind: MemoryKind, data: dict[str, Any]
) -> tuple[str, list[str]]:
    _upsert_memory_node_only(store, kind, data)
    return _wire_memory_edges(store, kind, data)


def save_memory_record(
    paths: FactoryPaths,
    store: GraphStore,
    kind: MemoryKind,
    record: FeatureRecord | DecisionRecord | PitfallRecord | PreferenceRecord,
) -> dict[str, Any]:
    """Scrub, merge links, save to JSONL, link into `graph.db`, and apply supersedes."""
    raw = record.model_dump(mode="json")
    if "commit_sha" in raw and not raw.get("commit_sha"):
        raw["commit_sha"] = get_head_commit(paths.repo_root)

    cleaned, redacted = _scrub_record_fields(kind, raw)
    target_file = _memory_file_for(paths, kind, str(cleaned.get("scope", "project")))
    merged = _upsert_jsonl(target_file, cleaned)

    # If this supersedes an older record in JSONL, mark it superseded on disk too
    if merged.get("supersedes"):
        _mark_superseded_in_jsonl(target_file, str(merged["supersedes"]))

    node_id, unresolved = _sync_memory_item_to_graph(store, kind, merged)
    store.recompute_node_degrees()
    return {
        "status": "saved",
        "kind": kind,
        "id": merged["id"],
        "node_id": node_id,
        "scope": merged.get("scope", "project"),
        "reinforced_count": merged.get("reinforced_count", 1),
        "unresolved_refs": unresolved,
        "redacted_secrets": redacted,
    }


def _mark_superseded_in_jsonl(path: Path, old_id: str) -> bool:
    items = _read_jsonl(path)
    changed = False
    bare_old = old_id.split(":", 1)[-1]
    for item in items:
        if str(item.get("id")) in (old_id, bare_old):
            item["status"] = "superseded"
            changed = True
    if changed:
        _write_jsonl(path, items)
    return changed


def hydrate_memories_from_disk(
    paths: FactoryPaths, store: GraphStore
) -> dict[str, int]:
    """Two-pass load of project & universal JSONL memories and causal edges."""
    counts = {"features": 0, "decisions": 0, "pitfalls": 0, "preferences": 0}
    loaded_items: list[tuple[MemoryKind, dict[str, Any]]] = []
    for scope_dir in (paths.universal_memory_dir, paths.memory_dir):
        if not scope_dir.exists():
            continue
        for kind, filename in MEMORY_FILES.items():
            fpath = scope_dir / filename
            for item in _read_jsonl(fpath):
                _upsert_memory_node_only(store, kind, item)
                loaded_items.append((kind, item))
                counts[f"{kind}s"] += 1

    # Pass 2: wire all causal & AFFECTS edges now that every memory node exists
    for kind, item in loaded_items:
        _wire_memory_edges(store, kind, item)
    if loaded_items:
        store.recompute_node_degrees()
    return counts


_LINK_FIELD_BY_RELATION: dict[str, str] = {
    "AFFECTS": "affected_nodes",
    "MOTIVATED_BY": "motivated_by",
    "ENFORCED_BY": "enforced_by",
    "PREVENTED_BY": "prevented_by",
}


def link_memory_nodes(
    paths: FactoryPaths,
    store: GraphStore,
    source_id: str,
    target_id: str,
    relation: str = "AFFECTS",
    *,
    recompute: bool = True,
) -> dict[str, Any]:
    """Persist a causal or code link on an existing memory record and sync graph."""
    rel = relation.upper()
    if rel not in _LINK_FIELD_BY_RELATION:
        raise ValueError(
            f"Unsupported memory link relation '{relation}'. "
            f"Choose one of: {', '.join(sorted(_LINK_FIELD_BY_RELATION))}."
        )
    field_name = _LINK_FIELD_BY_RELATION[rel]
    bare_src = source_id.split(":", 1)[-1]

    target = store.resolve_identifier(target_id)
    if not target:
        raise ValueError(f"Target node not found in graph: {target_id}")
    resolved_target_id = str(target["id"])

    for scope_dir in (paths.memory_dir, paths.universal_memory_dir):
        if not scope_dir.exists():
            continue
        for kind, fname in MEMORY_FILES.items():
            fpath = scope_dir / fname
            items = _read_jsonl(fpath)
            for item in items:
                full_id = _node_id_for(kind, str(item.get("id", "")))
                if str(item.get("id")) == bare_src or full_id == source_id:
                    existing = list(item.get(field_name) or [])
                    item[field_name] = _merge_unique(existing, [resolved_target_id])
                    item["updated_at"] = utc_now_iso()
                    _write_jsonl(fpath, items)
                    node_id, _ = _sync_memory_item_to_graph(store, kind, item)
                    if recompute:
                        store.recompute_node_degrees()
                    return {
                        "status": "linked",
                        "source_id": node_id,
                        "target_id": resolved_target_id,
                        "relation": rel,
                    }

    raise ValueError(f"Memory record not found: {source_id}")


def link_memory_nodes_batch(
    paths: FactoryPaths,
    store: GraphStore,
    links: list[dict[str, Any]],
) -> dict[str, Any]:
    """Persist and wire many memory causal/code links in ONE single pass."""
    linked: list[dict[str, Any]] = []
    errors: list[str] = []

    for idx, entry in enumerate(links):
        src = str(entry.get("source") or entry.get("source_id") or "").strip()
        dst = str(entry.get("target") or entry.get("target_id") or "").strip()
        rel = str(entry.get("relation") or "AFFECTS").strip()
        if not src or not dst:
            errors.append(
                f"links[{idx}]: missing 'source'/'source_id' or 'target'/'target_id'."
            )
            continue
        try:
            res = link_memory_nodes(paths, store, src, dst, rel, recompute=False)
            linked.append(res)
        except ValueError as exc:
            errors.append(f"links[{idx}] ({src}->{dst}): {exc}")

    if linked:
        store.recompute_node_degrees()

    return {
        "status": "batch_linked" if not errors else "partial",
        "linked_count": len(linked),
        "linked": linked,
        "errors": errors,
    }


def list_memories(
    paths: FactoryPaths,
    *,
    kind: str = "all",
    include_superseded: bool = False,
    scope: str = "all",
) -> list[dict[str, Any]]:
    """List persisted memories from project and/or universal JSONL stores."""
    dirs: list[tuple[str, Path]] = []
    if scope in ("all", "project"):
        dirs.append(("project", paths.memory_dir))
    if scope in ("all", "universal"):
        dirs.append(("universal", paths.universal_memory_dir))

    results: list[dict[str, Any]] = []
    for scope_name, base_dir in dirs:
        for mkind, fname in MEMORY_FILES.items():
            if kind != "all" and mkind != kind:
                continue
            for item in _read_jsonl(base_dir / fname):
                if not include_superseded and item.get("status") == "superseded":
                    continue
                results.append({"kind": mkind, "storage_scope": scope_name, **item})
    return results


def verify_memory(
    paths: FactoryPaths, store: GraphStore, memory_id: str
) -> dict[str, Any]:
    """Promote a memory record from `auto_observed` to `verified`."""
    bare = memory_id.split(":", 1)[-1]
    for kind, fname in MEMORY_FILES.items():
        fpath = paths.memory_dir / fname
        items = _read_jsonl(fpath)
        for item in items:
            if str(item.get("id")) in (memory_id, bare):
                item["trust"] = "verified"
                _write_jsonl(fpath, items)
                node_id, _ = _sync_memory_item_to_graph(store, kind, item)
                store.recompute_node_degrees()
                return {"status": "verified", "kind": kind, "node_id": node_id}
    raise ValueError(f"Memory record not found: {memory_id}")


def supersede_memory(
    paths: FactoryPaths, store: GraphStore, old_id: str, new_id: str
) -> dict[str, Any]:
    """Mark `old_id` superseded by `new_id` on disk and in `graph.db`."""
    bare_old = old_id.split(":", 1)[-1]
    bare_new = new_id.split(":", 1)[-1]
    for kind, fname in MEMORY_FILES.items():
        fpath = paths.memory_dir / fname
        items = _read_jsonl(fpath)
        found_old = False
        for item in items:
            if str(item.get("id")) in (old_id, bare_old):
                item["status"] = "superseded"
                found_old = True
            if str(item.get("id")) in (new_id, bare_new):
                item["supersedes"] = bare_old
        if found_old:
            _write_jsonl(fpath, items)
            hydrate_memories_from_disk(paths, store)
            return {
                "status": "superseded",
                "kind": kind,
                "old_id": bare_old,
                "superseded_by": bare_new,
            }
    raise ValueError(f"Memory record not found: {old_id}")


def compact_memories(paths: FactoryPaths, store: GraphStore) -> dict[str, int]:
    """Archive superseded records and deduplicate project memory JSONL files."""
    archive_dir = paths.sessions_dir / "archive"
    archive_dir.mkdir(parents=True, exist_ok=True)
    archived = 0
    kept = 0
    for _kind, fname in MEMORY_FILES.items():
        fpath = paths.memory_dir / fname
        items = _read_jsonl(fpath)
        if not items:
            continue
        active = [i for i in items if i.get("status") != "superseded"]
        superseded = [i for i in items if i.get("status") == "superseded"]
        if superseded:
            arch_file = archive_dir / fname
            prev = _read_jsonl(arch_file)
            _write_jsonl(arch_file, prev + superseded)
            archived += len(superseded)
        _write_jsonl(fpath, active)
        kept += len(active)
    hydrate_memories_from_disk(paths, store)
    return {"kept_active": kept, "archived_superseded": archived}


def promote_to_universal(
    paths: FactoryPaths, store: GraphStore, item_id: str
) -> dict[str, Any]:
    """Sanitize and promote a project memory or skill to `~/.korva/`."""
    bare = item_id.split(":", 1)[-1]

    # 1. Check project memories first
    for kind, fname in MEMORY_FILES.items():
        fpath = paths.memory_dir / fname
        for item in _read_jsonl(fpath):
            if str(item.get("id")) in (item_id, bare):
                promoted, redacted = _scrub_record_fields(kind, item)
                promoted["scope"] = "universal"
                promoted["trust"] = "verified"
                # Generalize by removing project-specific node/file bindings
                for field in ("affected_nodes", "related_flows"):
                    if field in promoted:
                        promoted[field] = []
                promoted.pop("commit_sha", None)
                dest = paths.universal_memory_dir / fname
                _upsert_jsonl(dest, promoted)
                _sync_memory_item_to_graph(store, kind, promoted)
                store.recompute_node_degrees()
                return {
                    "status": "promoted",
                    "item_type": f"memory:{kind}",
                    "id": promoted["id"],
                    "destination": str(dest),
                    "redacted_secrets": redacted,
                }

    # 2. Check project code-based skills
    skill_src = paths.skills_dir / bare
    if skill_src.exists() and (skill_src / "skill.yaml").exists():
        dest_dir = paths.universal_skills_dir / bare
        dest_dir.parent.mkdir(parents=True, exist_ok=True)
        if dest_dir.exists():
            shutil.rmtree(dest_dir)
        shutil.copytree(skill_src, dest_dir)
        return {
            "status": "promoted",
            "item_type": "skill",
            "id": bare,
            "destination": str(dest_dir),
            "redacted_secrets": [],
        }

    raise ValueError(f"No project memory or skill found with id '{item_id}'.")

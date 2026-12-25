"""Embedded SQLite + FTS5 storage backend for the unified knowledge graph."""

from __future__ import annotations

import json
import re
import sqlite3
from collections.abc import Iterator
from importlib import resources
from pathlib import Path
from typing import Any

from korva.core.models import (
    EdgeRecord,
    EnrichmentRecord,
    NodeRecord,
    RawRefRecord,
    utc_now_iso,
)

STRUCTURAL_RELATIONS = ("CONTAINS", "HAS_METHOD", "HAS_FIELD", "HANDLED_BY")
FTS_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")


def _load_schema_sql() -> str:
    """Load the bundled `schema.sql` DDL script."""
    return (
        resources.files("korva.graph")
        .joinpath("schema.sql")
        .read_text(encoding="utf-8")
    )


def _sanitize_fts_query(query: str) -> str:
    """Convert arbitrary user/agent search text into a safe FTS5 MATCH expression."""
    tokens = FTS_TOKEN_RE.findall(query)
    if not tokens:
        return ""
    return " OR ".join(f'"{tok}"*' for tok in tokens[:16])


class GraphStore:
    """SQLite + FTS5 persistence layer for deterministic and enriched graph data."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(str(self.db_path))
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_load_schema_sql())
        self._conn.commit()

    def __enter__(self) -> GraphStore:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def close(self) -> None:
        """Close the underlying SQLite connection."""
        self._conn.close()

    # ------------------------------------------------------------------
    # File index helpers
    # ------------------------------------------------------------------
    def get_file_hash(self, rel_path: str) -> str | None:
        """Return stored SHA-256 hash for `rel_path`, or None if unindexed."""
        row = self._conn.execute(
            "SELECT sha256 FROM file_index WHERE path = ?", (rel_path,)
        ).fetchone()
        return str(row["sha256"]) if row else None

    def list_indexed_files(self, file_type: str | None = None) -> list[dict[str, Any]]:
        """List all indexed files, optionally filtered by `file_type`."""
        if file_type:
            rows = self._conn.execute(
                "SELECT * FROM file_index WHERE file_type = ? ORDER BY path",
                (file_type,),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM file_index ORDER BY path"
            ).fetchall()
        return [dict(row) for row in rows]

    def remove_file(self, rel_path: str) -> None:
        """Remove a deleted file and its deterministic nodes/edges/refs."""
        with self._conn:
            node_ids = [
                row["id"]
                for row in self._conn.execute(
                    "SELECT id FROM nodes WHERE file_path = ?", (rel_path,)
                ).fetchall()
            ]
            if node_ids:
                placeholders = ",".join("?" for _ in node_ids)
                self._conn.execute(
                    f"DELETE FROM edges WHERE origin = 'ast' AND "
                    f"(source_id IN ({placeholders}) OR target_id IN ({placeholders}))",
                    (*node_ids, *node_ids),
                )
                self._conn.execute(
                    f"DELETE FROM nodes_fts WHERE id IN ({placeholders})", node_ids
                )
                self._conn.execute(
                    f"DELETE FROM nodes WHERE id IN ({placeholders})", node_ids
                )
            self._conn.execute("DELETE FROM raw_refs WHERE file_path = ?", (rel_path,))
            self._conn.execute("DELETE FROM file_index WHERE path = ?", (rel_path,))

    # ------------------------------------------------------------------
    # Deterministic file graph writes (preserves Layer B enrichments!)
    # ------------------------------------------------------------------
    def replace_file_graph(
        self,
        *,
        rel_path: str,
        sha256: str,
        file_type: str,
        language: str,
        layer: str,
        loc: int,
        commit_sha: str,
        nodes: list[NodeRecord],
        direct_edges: list[EdgeRecord],
        raw_refs: list[RawRefRecord],
    ) -> None:
        """Atomically replace deterministic AST/doc graph entries for one file."""
        now = utc_now_iso()
        with self._conn:
            old_ids = [
                row["id"]
                for row in self._conn.execute(
                    "SELECT id FROM nodes WHERE file_path = ?", (rel_path,)
                ).fetchall()
            ]
            if old_ids:
                placeholders = ",".join("?" for _ in old_ids)
                self._conn.execute(
                    f"DELETE FROM edges WHERE origin = 'ast' AND "
                    f"source_id IN ({placeholders})",
                    old_ids,
                )
                self._conn.execute(
                    f"DELETE FROM nodes_fts WHERE id IN ({placeholders})", old_ids
                )
                self._conn.execute(
                    f"DELETE FROM nodes WHERE id IN ({placeholders})", old_ids
                )
            self._conn.execute("DELETE FROM raw_refs WHERE file_path = ?", (rel_path,))

            self._conn.execute(
                """
                INSERT INTO file_index (
                    path, sha256, file_type, language, layer, loc,
                    last_commit, indexed_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET
                    sha256 = excluded.sha256,
                    file_type = excluded.file_type,
                    language = excluded.language,
                    layer = excluded.layer,
                    loc = excluded.loc,
                    last_commit = excluded.last_commit,
                    indexed_at = excluded.indexed_at
                """,
                (rel_path, sha256, file_type, language, layer, loc, commit_sha, now),
            )

            for node in nodes:
                self._upsert_node_row(node)
            for edge in direct_edges:
                self._upsert_edge_row(edge)
            for ref in raw_refs:
                self._conn.execute(
                    """
                    INSERT INTO raw_refs (
                        file_path, source_id, ref_kind, raw_name, alias_hint, line_no
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ref.file_path,
                        ref.source_id,
                        ref.ref_kind,
                        ref.raw_name,
                        ref.alias_hint,
                        ref.line_no,
                    ),
                )

    def upsert_node(self, node: NodeRecord) -> None:
        """Insert or update a single node and refresh its FTS5 entry."""
        with self._conn:
            self._upsert_node_row(node)

    def ensure_package_node(self, pkg_rel_path: str, layer: str) -> str:
        """Ensure a `package` node exists for `pkg_rel_path` and return its ID."""
        pkg_id = f"pkg:{pkg_rel_path}"
        name = Path(pkg_rel_path).name or "root"
        existing = self._conn.execute(
            "SELECT id FROM nodes WHERE id = ?", (pkg_id,)
        ).fetchone()
        if not existing:
            self.upsert_node(
                NodeRecord(
                    id=pkg_id,
                    kind="package",
                    name=name,
                    qualified_name=pkg_rel_path,
                    metadata={"layer": layer},
                )
            )
        return pkg_id

    def ensure_virtual_node(
        self, node_id: str, kind: str, name: str, metadata: dict[str, Any] | None = None
    ) -> None:
        """Ensure a virtual node (such as `env_var` or `exception`) exists."""
        existing = self._conn.execute(
            "SELECT id FROM nodes WHERE id = ?", (node_id,)
        ).fetchone()
        if not existing:
            with self._conn:
                self._upsert_node_row(
                    NodeRecord(
                        id=node_id,
                        kind=kind,  # type: ignore[arg-type]
                        name=name,
                        qualified_name=name,
                        metadata=metadata or {},
                    )
                )

    def _upsert_node_row(self, node: NodeRecord) -> None:
        self._conn.execute(
            """
            INSERT INTO nodes (
                id, kind, name, qualified_name, parent_id, file_path,
                start_line, end_line, signature, summary, metadata_json,
                in_degree, out_degree, complexity, token_estimate,
                trust_level, status, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                kind = excluded.kind,
                name = excluded.name,
                qualified_name = excluded.qualified_name,
                parent_id = excluded.parent_id,
                file_path = excluded.file_path,
                start_line = excluded.start_line,
                end_line = excluded.end_line,
                signature = excluded.signature,
                summary = excluded.summary,
                metadata_json = excluded.metadata_json,
                complexity = excluded.complexity,
                token_estimate = excluded.token_estimate,
                trust_level = excluded.trust_level,
                status = excluded.status,
                updated_at = excluded.updated_at
            """,
            (
                node.id,
                node.kind,
                node.name,
                node.qualified_name,
                node.parent_id,
                node.file_path,
                node.start_line,
                node.end_line,
                node.signature,
                node.summary,
                json.dumps(node.metadata, sort_keys=True),
                node.in_degree,
                node.out_degree,
                node.complexity,
                node.token_estimate,
                node.trust_level,
                node.status,
                node.updated_at,
            ),
        )
        self._sync_fts_row(node.id)

    def _upsert_edge_row(self, edge: EdgeRecord) -> None:
        self._conn.execute(
            """
            INSERT OR REPLACE INTO edges (
                source_id, target_id, relation, origin, confidence,
                callsite_line, metadata_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                edge.source_id,
                edge.target_id,
                edge.relation,
                edge.origin,
                edge.confidence,
                edge.callsite_line,
                json.dumps(edge.metadata, sort_keys=True),
            ),
        )

    def _sync_fts_row(self, node_id: str) -> None:
        row = self._conn.execute(
            """
            SELECT
                n.id, n.kind, n.name, n.qualified_name, n.signature, n.summary,
                COALESCE(e.semantic_summary, '') AS semantic_summary,
                COALESCE(e.domain_tags, '[]') AS domain_tags,
                COALESCE(e.invariants, '[]') AS invariants
            FROM nodes n
            LEFT JOIN node_enrichments e ON e.node_id = n.id
            WHERE n.id = ?
            """,
            (node_id,),
        ).fetchone()
        self._conn.execute("DELETE FROM nodes_fts WHERE id = ?", (node_id,))
        if not row:
            return
        tags_text = " ".join(json.loads(row["domain_tags"]))
        inv_text = " ".join(json.loads(row["invariants"]))
        self._conn.execute(
            """
            INSERT INTO nodes_fts (
                id, kind, name, qualified_name, signature, summary,
                semantic_summary, domain_tags, invariants
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row["id"],
                row["kind"],
                row["name"],
                row["qualified_name"],
                row["signature"],
                row["summary"],
                row["semantic_summary"],
                tags_text,
                inv_text,
            ),
        )

    # ------------------------------------------------------------------
    # Pass-2 Linker helpers
    # ------------------------------------------------------------------
    def iter_raw_refs(self) -> Iterator[dict[str, Any]]:
        """Yield all unresolved Pass-1 references."""
        cursor = self._conn.execute("SELECT * FROM raw_refs")
        for row in cursor:
            yield dict(row)

    def list_code_nodes_for_lookup(self) -> list[dict[str, Any]]:
        """Return lightweight symbol rows used to construct the Pass-2 symbol table."""
        rows = self._conn.execute(
            """
            SELECT id, kind, name, qualified_name, parent_id, file_path
            FROM nodes
            WHERE kind IN (
                'module', 'class', 'method', 'function',
                'data_model', 'exception', 'test'
            )
            """
        ).fetchall()
        return [dict(row) for row in rows]

    def replace_resolved_edges(self, edges: list[EdgeRecord]) -> None:
        """Replace Pass-2 resolved edges while preserving structural and agent edges."""
        placeholders = ",".join("?" for _ in STRUCTURAL_RELATIONS)
        with self._conn:
            self._conn.execute(
                f"DELETE FROM edges WHERE origin = 'ast' "
                f"AND relation NOT IN ({placeholders})",
                STRUCTURAL_RELATIONS,
            )
            for edge in edges:
                self._upsert_edge_row(edge)

    def recompute_node_degrees(self) -> None:
        """Recompute non-structural `in_degree` and `out_degree` hub scores."""
        placeholders = ",".join("?" for _ in STRUCTURAL_RELATIONS)
        with self._conn:
            self._conn.execute("UPDATE nodes SET in_degree = 0, out_degree = 0")
            self._conn.execute(
                f"""
                UPDATE nodes
                SET in_degree = (
                    SELECT COUNT(DISTINCT source_id)
                    FROM edges
                    WHERE target_id = nodes.id
                      AND relation NOT IN ({placeholders})
                ),
                out_degree = (
                    SELECT COUNT(DISTINCT target_id)
                    FROM edges
                    WHERE source_id = nodes.id
                      AND relation NOT IN ({placeholders})
                )
                """,
                (*STRUCTURAL_RELATIONS, *STRUCTURAL_RELATIONS),
            )

    # ------------------------------------------------------------------
    # Layer B: Semantic enrichments, runtime links & business flows
    # ------------------------------------------------------------------
    def upsert_enrichment(self, record: EnrichmentRecord) -> None:
        """Insert or update a coding-agent semantic enrichment and sync FTS5."""
        with self._conn:
            self._conn.execute(
                """
                INSERT INTO node_enrichments (
                    node_id, semantic_summary, domain_tags, invariants,
                    enriched_file_sha, enriched_by_agent, trust_level, enriched_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    semantic_summary = excluded.semantic_summary,
                    domain_tags = excluded.domain_tags,
                    invariants = excluded.invariants,
                    enriched_file_sha = excluded.enriched_file_sha,
                    enriched_by_agent = excluded.enriched_by_agent,
                    trust_level = excluded.trust_level,
                    enriched_at = excluded.enriched_at
                """,
                (
                    record.node_id,
                    record.semantic_summary,
                    json.dumps(record.domain_tags),
                    json.dumps(record.invariants),
                    record.enriched_file_sha,
                    record.enriched_by_agent,
                    record.trust_level,
                    record.enriched_at,
                ),
            )
            self._sync_fts_row(record.node_id)

    def upsert_semantic_edge(self, edge: EdgeRecord) -> None:
        """Insert or update an agent-enriched runtime/semantic edge."""
        with self._conn:
            self._upsert_edge_row(edge)

    def upsert_flow(
        self,
        *,
        flow_id: str,
        name: str,
        summary: str,
        domain_tags: list[str],
        steps: list[tuple[str, str]],
        agent: str,
    ) -> None:
        """Create or update an end-to-end business flow node and its ordered steps."""
        node_id = f"flow:{flow_id}"
        now = utc_now_iso()
        with self._conn:
            self._upsert_node_row(
                NodeRecord(
                    id=node_id,
                    kind="flow",
                    name=name,
                    qualified_name=node_id,
                    summary=summary,
                    metadata={"domain_tags": domain_tags, "step_count": len(steps)},
                    trust_level="auto_observed",
                    updated_at=now,
                )
            )
            self._conn.execute(
                """
                INSERT INTO node_enrichments (
                    node_id, semantic_summary, domain_tags, invariants,
                    enriched_file_sha, enriched_by_agent, trust_level, enriched_at
                )
                VALUES (?, ?, ?, '[]', 'virtual', ?, 'auto_observed', ?)
                ON CONFLICT(node_id) DO UPDATE SET
                    semantic_summary = excluded.semantic_summary,
                    domain_tags = excluded.domain_tags,
                    enriched_by_agent = excluded.enriched_by_agent,
                    enriched_at = excluded.enriched_at
                """,
                (node_id, summary, json.dumps(domain_tags), agent, now),
            )
            self._conn.execute("DELETE FROM flow_steps WHERE flow_id = ?", (node_id,))
            self._conn.execute(
                "DELETE FROM edges WHERE source_id = ? AND relation = 'FLOW_STEP'",
                (node_id,),
            )
            for idx, (target_id, note) in enumerate(steps, start=1):
                self._conn.execute(
                    """
                    INSERT INTO flow_steps (
                        flow_id, step_order, target_node_id, step_note
                    )
                    VALUES (?, ?, ?, ?)
                    """,
                    (node_id, idx, target_id, note),
                )
                self._upsert_edge_row(
                    EdgeRecord(
                        source_id=node_id,
                        target_id=target_id,
                        relation="FLOW_STEP",
                        origin="agent_enriched",
                        callsite_line=idx,
                        metadata={"note": note},
                    )
                )
            self._sync_fts_row(node_id)

    # ------------------------------------------------------------------
    # Query & progressive retrieval primitives
    # ------------------------------------------------------------------
    def _row_to_node_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        data: dict[str, Any] = {
            "id": row["id"],
            "kind": row["kind"],
            "name": row["name"],
            "qualified_name": row["qualified_name"],
            "parent_id": row["parent_id"],
            "file_path": row["file_path"],
            "start_line": row["start_line"],
            "end_line": row["end_line"],
            "signature": row["signature"],
            "summary": row["summary"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
            "in_degree": row["in_degree"],
            "out_degree": row["out_degree"],
            "complexity": row["complexity"],
            "token_estimate": row["token_estimate"],
            "trust_level": row["trust_level"],
            "status": row["status"],
        }
        if row["semantic_summary"] is not None:
            current_sha = row["current_file_sha"]
            enriched_sha = row["enriched_file_sha"]
            stale = bool(
                current_sha
                and enriched_sha != "virtual"
                and current_sha != enriched_sha
            )
            data["enrichment"] = {
                "semantic_summary": row["semantic_summary"],
                "domain_tags": json.loads(row["domain_tags"] or "[]"),
                "invariants": json.loads(row["invariants"] or "[]"),
                "enriched_by_agent": row["enriched_by_agent"],
                "enriched_at": row["enriched_at"],
                "stale": stale,
            }
        return data

    def _select_node_base(self) -> str:
        return """
            SELECT
                n.*,
                e.semantic_summary,
                e.domain_tags,
                e.invariants,
                e.enriched_file_sha,
                e.enriched_by_agent,
                e.enriched_at,
                f.sha256 AS current_file_sha
            FROM nodes n
            LEFT JOIN node_enrichments e ON e.node_id = n.id
            LEFT JOIN file_index f ON f.path = n.file_path
        """

    def get_node(self, node_id: str) -> dict[str, Any] | None:
        """Fetch a single node with enrichment and live staleness info."""
        row = self._conn.execute(
            f"{self._select_node_base()} WHERE n.id = ?", (node_id,)
        ).fetchone()
        return self._row_to_node_dict(row) if row else None

    def resolve_identifier(self, identifier: str) -> dict[str, Any] | None:
        """Resolve an exact node ID, file path, prefixed slug, or symbol name."""
        cleaned = identifier.strip()
        if not cleaned:
            return None
        exact = self.get_node(cleaned)
        if exact:
            return exact

        # Normalize path separators and check common node-ID prefixes
        norm = cleaned.replace("\\", "/").lstrip("./")
        if norm != cleaned:
            exact_norm = self.get_node(norm)
            if exact_norm:
                return exact_norm

        for prefix in ("mod:", "feat:", "dec:", "pit:", "pref:", "pol:", "flow:"):
            candidate = self.get_node(f"{prefix}{norm}")
            if candidate:
                return candidate

        row = self._conn.execute(
            f"""
            {self._select_node_base()}
            WHERE n.qualified_name = ?
               OR n.qualified_name LIKE ?
               OR n.name = ?
               OR (n.kind = 'module' AND n.file_path = ?)
            ORDER BY
                CASE WHEN n.qualified_name = ? THEN 0
                     WHEN n.kind = 'module' AND n.file_path = ? THEN 1
                     WHEN n.name = ? THEN 2
                     ELSE 3 END,
                n.in_degree DESC
            LIMIT 1
            """,
            (
                cleaned,
                f"%::{cleaned}",
                cleaned,
                norm,
                cleaned,
                norm,
                cleaned,
            ),
        ).fetchone()
        return self._row_to_node_dict(row) if row else None

    def search_fts(
        self, query: str, *, kind: str | None = None, limit: int = 15
    ) -> list[dict[str, Any]]:
        """Full-text search across AST symbols, docs, policies, and enrichments."""
        fts_expr = _sanitize_fts_query(query)
        if not fts_expr:
            return []
        params: list[Any] = [fts_expr]
        kind_clause = ""
        if kind and kind != "all":
            kind_clause = "AND n.kind = ?"
            params.append(kind)
        params.append(limit)
        rows = self._conn.execute(
            f"""
            SELECT
                n.*,
                e.semantic_summary,
                e.domain_tags,
                e.invariants,
                e.enriched_file_sha,
                e.enriched_by_agent,
                e.enriched_at,
                f.sha256 AS current_file_sha,
                bm25(nodes_fts) AS rank
            FROM nodes_fts
            JOIN nodes n ON n.id = nodes_fts.id
            LEFT JOIN node_enrichments e ON e.node_id = n.id
            LEFT JOIN file_index f ON f.path = n.file_path
            WHERE nodes_fts MATCH ? AND n.status = 'active' {kind_clause}
            ORDER BY rank, n.in_degree DESC
            LIMIT ?
            """,
            params,
        ).fetchall()
        return [self._row_to_node_dict(row) for row in rows]

    def get_outgoing_edges(
        self, node_id: str, relations: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """Return outgoing edges from `node_id`."""
        if relations:
            placeholders = ",".join("?" for _ in relations)
            rows = self._conn.execute(
                f"SELECT * FROM edges WHERE source_id = ? "
                f"AND relation IN ({placeholders}) ORDER BY relation, callsite_line",
                (node_id, *relations),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM edges WHERE source_id = ? "
                "ORDER BY relation, callsite_line",
                (node_id,),
            ).fetchall()
        return [self._edge_row_to_dict(row) for row in rows]

    def get_incoming_edges(
        self, node_id: str, relations: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """Return incoming edges pointing to `node_id`."""
        if relations:
            placeholders = ",".join("?" for _ in relations)
            rows = self._conn.execute(
                f"SELECT * FROM edges WHERE target_id = ? "
                f"AND relation IN ({placeholders}) ORDER BY relation, callsite_line",
                (node_id, *relations),
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM edges WHERE target_id = ? "
                "ORDER BY relation, callsite_line",
                (node_id,),
            ).fetchall()
        return [self._edge_row_to_dict(row) for row in rows]

    @staticmethod
    def _edge_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "source_id": row["source_id"],
            "target_id": row["target_id"],
            "relation": row["relation"],
            "origin": row["origin"],
            "confidence": row["confidence"],
            "callsite_line": row["callsite_line"],
            "metadata": json.loads(row["metadata_json"] or "{}"),
        }

    def get_nodes_by_kind(self, kind: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return active nodes of a given kind ordered by hub centrality."""
        rows = self._conn.execute(
            f"""
            {self._select_node_base()}
            WHERE n.kind = ? AND n.status = 'active'
            ORDER BY n.in_degree DESC, n.qualified_name ASC
            LIMIT ?
            """,
            (kind, limit),
        ).fetchall()
        return [self._row_to_node_dict(row) for row in rows]

    def get_nodes_in_files(self, file_paths: list[str]) -> list[dict[str, Any]]:
        """Return active nodes defined inside any of `file_paths`."""
        if not file_paths:
            return []
        placeholders = ",".join("?" for _ in file_paths)
        rows = self._conn.execute(
            f"""
            {self._select_node_base()}
            WHERE n.file_path IN ({placeholders}) AND n.status = 'active'
            ORDER BY n.file_path, n.start_line
            """,
            file_paths,
        ).fetchall()
        return [self._row_to_node_dict(row) for row in rows]

    def get_hubs(self, limit: int = 15) -> list[dict[str, Any]]:
        """Return the highest-centrality code symbols and modules."""
        rows = self._conn.execute(
            f"""
            {self._select_node_base()}
            WHERE n.kind IN (
                'module', 'class', 'method', 'function', 'data_model', 'endpoint'
            )
              AND n.status = 'active'
            ORDER BY n.in_degree DESC, n.complexity DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [self._row_to_node_dict(row) for row in rows]

    def query_enrichment_candidates(
        self, *, limit: int = 15, include_stale: bool = True
    ) -> list[dict[str, Any]]:
        """Rank unenriched or stale high-value hub nodes for coding-agent enrichment."""
        stale_clause = (
            "OR (f.sha256 IS NOT NULL AND e.enriched_file_sha != f.sha256)"
            if include_stale
            else ""
        )
        rows = self._conn.execute(
            f"""
            {self._select_node_base()}
            WHERE n.kind IN (
                'endpoint', 'module', 'class', 'data_model', 'function', 'method'
            )
              AND n.status = 'active'
              AND (e.node_id IS NULL {stale_clause})
            ORDER BY
                CASE n.kind
                    WHEN 'endpoint' THEN 0
                    WHEN 'module' THEN 1
                    WHEN 'class' THEN 2
                    WHEN 'data_model' THEN 3
                    ELSE 4
                END,
                n.in_degree DESC,
                n.complexity DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [self._row_to_node_dict(row) for row in rows]

    def list_flows(self) -> list[dict[str, Any]]:
        """List all end-to-end business flows with their ordered step summaries."""
        flows = self.get_nodes_by_kind("flow", limit=100)
        for flow in flows:
            steps = self._conn.execute(
                """
                SELECT step_order, target_node_id, step_note
                FROM flow_steps
                WHERE flow_id = ?
                ORDER BY step_order
                """,
                (flow["id"],),
            ).fetchall()
            flow["steps"] = [dict(step) for step in steps]
        return flows

    def get_flow(self, flow_id: str) -> dict[str, Any] | None:
        """Fetch one business flow by raw ID or `flow:<id>` with resolved steps."""
        full_id = flow_id if flow_id.startswith("flow:") else f"flow:{flow_id}"
        flow = self.get_node(full_id)
        if not flow:
            return None
        steps = self._conn.execute(
            """
            SELECT step_order, target_node_id, step_note
            FROM flow_steps
            WHERE flow_id = ?
            ORDER BY step_order
            """,
            (full_id,),
        ).fetchall()
        resolved_steps = []
        for step in steps:
            target = self.get_node(step["target_node_id"])
            resolved_steps.append(
                {
                    "step_order": step["step_order"],
                    "node_id": step["target_node_id"],
                    "note": step["step_note"],
                    "file_path": target["file_path"] if target else None,
                    "lines": (
                        f"{target['start_line']}-{target['end_line']}"
                        if target and target["start_line"]
                        else None
                    ),
                    "signature": target["signature"] if target else "",
                }
            )
        flow["steps"] = resolved_steps
        return flow

    def list_all_active_nodes(self) -> list[dict[str, Any]]:
        """Return all active graph nodes with enrichment and live staleness info."""
        rows = self._conn.execute(
            f"{self._select_node_base()} WHERE n.status = 'active' "
            "ORDER BY n.in_degree DESC, n.qualified_name ASC"
        ).fetchall()
        return [self._row_to_node_dict(row) for row in rows]

    def list_all_edges(self) -> list[dict[str, Any]]:
        """Return all edges stored in the knowledge graph."""
        rows = self._conn.execute(
            "SELECT * FROM edges ORDER BY relation, source_id, target_id"
        ).fetchall()
        return [self._edge_row_to_dict(row) for row in rows]

    def get_stats(self) -> dict[str, Any]:
        """Return aggregate graph statistics."""
        kind_counts = {
            row["kind"]: row["cnt"]
            for row in self._conn.execute(
                "SELECT kind, COUNT(*) AS cnt FROM nodes WHERE status = 'active' "
                "GROUP BY kind"
            ).fetchall()
        }
        edge_counts = {
            row["relation"]: row["cnt"]
            for row in self._conn.execute(
                "SELECT relation, COUNT(*) AS cnt FROM edges GROUP BY relation"
            ).fetchall()
        }
        enriched_count = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM node_enrichments"
        ).fetchone()["cnt"]
        stale_count = self._conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM node_enrichments e
            JOIN nodes n ON n.id = e.node_id
            JOIN file_index f ON f.path = n.file_path
            WHERE e.enriched_file_sha != 'virtual'
              AND e.enriched_file_sha != f.sha256
            """
        ).fetchone()["cnt"]
        file_count = self._conn.execute(
            "SELECT COUNT(*) AS cnt FROM file_index"
        ).fetchone()["cnt"]
        return {
            "files": file_count,
            "nodes_total": sum(kind_counts.values()),
            "nodes_by_kind": kind_counts,
            "edges_total": sum(edge_counts.values()),
            "edges_by_relation": edge_counts,
            "enriched_nodes": enriched_count,
            "stale_enrichments": stale_count,
        }

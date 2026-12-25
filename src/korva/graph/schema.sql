-- Unified KORVA Knowledge Graph Schema (SQLite + FTS5)
PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS file_index (
    path         TEXT PRIMARY KEY,
    sha256       TEXT NOT NULL,
    file_type    TEXT NOT NULL,
    language     TEXT,
    layer        TEXT DEFAULT 'unknown',
    loc          INTEGER DEFAULT 0,
    last_commit  TEXT,
    indexed_at   TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS nodes (
    id             TEXT PRIMARY KEY,
    kind           TEXT NOT NULL,
    name           TEXT NOT NULL,
    qualified_name TEXT NOT NULL,
    parent_id      TEXT,
    file_path      TEXT,
    start_line     INTEGER,
    end_line       INTEGER,
    signature      TEXT DEFAULT '',
    summary        TEXT DEFAULT '',
    metadata_json  TEXT DEFAULT '{}',
    in_degree      INTEGER DEFAULT 0,
    out_degree     INTEGER DEFAULT 0,
    complexity     INTEGER DEFAULT 1,
    token_estimate INTEGER DEFAULT 0,
    trust_level    TEXT DEFAULT 'deterministic',
    status         TEXT DEFAULT 'active',
    updated_at     TEXT NOT NULL
);

-- Layer B: Coding-Agent Semantic Enrichments (intentionally no CASCADE delete
-- so enrichments survive deterministic AST refreshes and detect staleness via SHA).
CREATE TABLE IF NOT EXISTS node_enrichments (
    node_id            TEXT PRIMARY KEY,
    semantic_summary   TEXT NOT NULL,
    domain_tags        TEXT DEFAULT '[]',
    invariants         TEXT DEFAULT '[]',
    enriched_file_sha  TEXT NOT NULL,
    enriched_by_agent  TEXT DEFAULT '',
    trust_level        TEXT DEFAULT 'auto_observed',
    enriched_at        TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS flow_steps (
    flow_id        TEXT NOT NULL,
    step_order     INTEGER NOT NULL,
    target_node_id TEXT NOT NULL,
    step_note      TEXT DEFAULT '',
    PRIMARY KEY (flow_id, step_order)
);

CREATE TABLE IF NOT EXISTS edges (
    source_id      TEXT NOT NULL,
    target_id      TEXT NOT NULL,
    relation       TEXT NOT NULL,
    origin         TEXT DEFAULT 'ast',
    confidence     REAL DEFAULT 1.0,
    callsite_line  INTEGER DEFAULT 0,
    metadata_json  TEXT DEFAULT '{}',
    PRIMARY KEY (source_id, target_id, relation, callsite_line)
);

CREATE TABLE IF NOT EXISTS raw_refs (
    file_path      TEXT NOT NULL,
    source_id      TEXT NOT NULL,
    ref_kind       TEXT NOT NULL,
    raw_name       TEXT NOT NULL,
    alias_hint     TEXT DEFAULT '',
    line_no        INTEGER DEFAULT 0
);

CREATE INDEX IF NOT EXISTS idx_nodes_file ON nodes(file_path);
CREATE INDEX IF NOT EXISTS idx_nodes_kind ON nodes(kind);
CREATE INDEX IF NOT EXISTS idx_nodes_parent ON nodes(parent_id);
CREATE INDEX IF NOT EXISTS idx_nodes_hub ON nodes(in_degree DESC);
CREATE INDEX IF NOT EXISTS idx_edges_source ON edges(source_id, relation);
CREATE INDEX IF NOT EXISTS idx_edges_target ON edges(target_id, relation);
CREATE INDEX IF NOT EXISTS idx_edges_origin ON edges(origin);
CREATE INDEX IF NOT EXISTS idx_raw_refs_file ON raw_refs(file_path);

CREATE VIRTUAL TABLE IF NOT EXISTS nodes_fts USING fts5(
    id UNINDEXED,
    kind,
    name,
    qualified_name,
    signature,
    summary,
    semantic_summary,
    domain_tags,
    invariants,
    tokenize='porter unicode61'
);

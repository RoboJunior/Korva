"""Pydantic v2 data models for the knowledge graph, enrichments, and governance."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

NodeKind = Literal[
    "package",
    "module",
    "class",
    "method",
    "function",
    "endpoint",
    "data_model",
    "env_var",
    "exception",
    "test",
    "doc_section",
    "policy",
    "decision",
    "pitfall",
    "feature",
    "preference",
    "skill",
    "flow",
]

TrustLevel = Literal["deterministic", "verified", "auto_observed"]
RecordStatus = Literal["active", "superseded", "deprecated"]
SemanticRelation = Literal[
    "TRIGGERS_ASYNC",
    "CALLS_HTTP",
    "READS_QUEUE",
    "WRITES_CACHE",
    "DESCRIBES",
    "GOVERNS",
    "AFFECTS",
    "MOTIVATED_BY",
    "PREVENTED_BY",
    "ENFORCED_BY",
    "SUPERSEDES",
    "RELATES_TO",
    "SEMANTICALLY_RELATED",
]


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(UTC).isoformat()


class NodeRecord(BaseModel):
    """A node stored in the unified SQLite knowledge graph."""

    id: str
    kind: NodeKind
    name: str
    qualified_name: str
    parent_id: str | None = None
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    signature: str = ""
    summary: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)
    in_degree: int = 0
    out_degree: int = 0
    complexity: int = 1
    token_estimate: int = 0
    trust_level: TrustLevel = "deterministic"
    status: RecordStatus = "active"
    updated_at: str = Field(default_factory=utc_now_iso)


class EdgeRecord(BaseModel):
    """A directed relationship between two graph nodes."""

    source_id: str
    target_id: str
    relation: str
    origin: Literal["ast", "agent_enriched", "policy"] = "ast"
    confidence: float = 1.0
    callsite_line: int = 0
    metadata: dict[str, Any] = Field(default_factory=dict)


class RawRefRecord(BaseModel):
    """An unresolved Pass-1 AST reference linked during Pass 2."""

    file_path: str
    source_id: str
    ref_kind: Literal["import", "call", "base", "type", "raise", "env"]
    raw_name: str
    alias_hint: str = ""
    line_no: int = 0


class EnrichmentInput(BaseModel):
    """Validated input for coding-agent semantic enrichment of a graph node."""

    node_id: str
    semantic_summary: str = Field(..., min_length=8, max_length=800)
    domain_tags: list[str] = Field(default_factory=list, max_length=20)
    invariants: list[str] = Field(default_factory=list, max_length=15)
    agent: str = "coding-agent"


class EnrichmentRecord(BaseModel):
    """Persisted semantic enrichment attached to a graph node."""

    node_id: str
    semantic_summary: str
    domain_tags: list[str] = Field(default_factory=list)
    invariants: list[str] = Field(default_factory=list)
    enriched_file_sha: str
    enriched_by_agent: str = "coding-agent"
    trust_level: Literal["verified", "auto_observed"] = "auto_observed"
    enriched_at: str = Field(default_factory=utc_now_iso)


class SemanticLinkInput(BaseModel):
    """Validated input for adding an implicit runtime or semantic graph edge."""

    source_id: str
    target_id: str
    relation: SemanticRelation
    reason: str = Field(..., min_length=4, max_length=400)
    channel: str | None = None
    agent: str = "coding-agent"


class FlowStepInput(BaseModel):
    """One ordered step in an end-to-end business flow."""

    node_id: str
    note: str = ""


class FlowInput(BaseModel):
    """Validated input for an end-to-end business flow spanning multiple nodes."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    name: str = Field(..., min_length=3, max_length=120)
    summary: str = Field(..., min_length=8, max_length=800)
    domain_tags: list[str] = Field(default_factory=list, max_length=15)
    steps: list[FlowStepInput] = Field(..., min_length=1)
    agent: str = "coding-agent"


class EnrichBatchInput(BaseModel):
    """One-shot batch payload for enrichments, runtime links, and business flows."""

    agent: str = "coding-agent"
    enrichments: list[EnrichmentInput] = Field(default_factory=list)
    links: list[SemanticLinkInput] = Field(default_factory=list)
    flows: list[FlowInput] = Field(default_factory=list)


# ----------------------------------------------------------------------
# Milestone 2: Governance, Org Baseline, Hooks, and Onboarding Schemas
# ----------------------------------------------------------------------
GovernanceScope = Literal["org", "project", "universal"]
EnforcementKind = Literal[
    "deterministic_tool", "ast_rule", "custom_script", "agent_guideline"
]
SeverityLevel = Literal["error", "warning", "info"]
OnboardingStatus = Literal["PENDING_ONBOARDING", "ACTIVE"]
RepoMode = Literal["brownfield", "greenfield"]


class OrgConfig(BaseModel):
    """Pinned organization/company standards repository configuration."""

    repo: str
    ref: str = "main"
    locked_policy_ids: list[str] = Field(default_factory=list)
    locked_policy_script_hashes: dict[str, str] = Field(default_factory=dict)


class PolicyScriptMeta(BaseModel):
    """Metadata parsed from the top docstring of a `policies/check_*.py` script."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(..., min_length=3, max_length=160)
    severity: SeverityLevel = "error"
    locked: bool = False
    applies_to: list[str] = Field(default_factory=lambda: ["**/*"])
    timeout_seconds: int = Field(default=15, ge=1, le=120)


class FactoryConfig(BaseModel):
    """Canonical `.korva/config.yaml` project configuration."""

    version: int = 1
    project_name: str
    mode: RepoMode = "brownfield"
    org: OrgConfig | None = None
    agents: list[str] = Field(default_factory=lambda: ["universal"])
    context_max_tokens: int = 1500
    graph_depth: int = 2


class PolicyRule(BaseModel):
    """A compliance or engineering policy rule."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(..., min_length=3, max_length=160)
    description: str = Field(..., min_length=5, max_length=800)
    severity: SeverityLevel = "error"
    scope: GovernanceScope = "project"
    locked: bool = False
    enforcement: EnforcementKind = "agent_guideline"
    applies_to: list[str] = Field(default_factory=lambda: ["**/*"])
    source_ref: str | None = None
    source_hash: str | None = None


class PoliciesFile(BaseModel):
    """Schema for `.korva/policies.yaml`."""

    rules: list[PolicyRule] = Field(default_factory=list)


class StandardsFile(BaseModel):
    """Schema for `.korva/standards.yaml`."""

    languages: list[str] = Field(default_factory=list)
    linters: list[str] = Field(default_factory=list)
    formatters: list[str] = Field(default_factory=list)
    type_checkers: list[str] = Field(default_factory=list)
    test_runners: list[str] = Field(default_factory=list)
    commit_format: str = "conventional"
    guidelines: list[str] = Field(default_factory=list)


class ArchitectureRule(BaseModel):
    """Deterministic AST import-boundary rule between repository globs."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    description: str = Field(..., min_length=5, max_length=400)
    from_glob: str
    forbid_import_glob: str
    severity: Literal["error", "warning"] = "error"
    locked: bool = False


class ArchitectureFile(BaseModel):
    """Schema for `.korva/architecture.yaml`."""

    rules: list[ArchitectureRule] = Field(default_factory=list)


class HookEntry(BaseModel):
    """A single project-level Git or coding-agent lifecycle hook."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    command: str
    blocking: bool = True


class HooksFile(BaseModel):
    """Schema for `.korva/hooks.yaml`."""

    git_pre_commit: list[HookEntry] = Field(default_factory=list)
    git_post_commit: list[HookEntry] = Field(default_factory=list)
    agent_post_edit: list[HookEntry] = Field(default_factory=list)
    agent_stop: list[HookEntry] = Field(default_factory=list)


class FactoryState(BaseModel):
    """Local lifecycle state tracked in `.korva/.local/state.json`."""

    status: OnboardingStatus = "PENDING_ONBOARDING"
    initialized_at: str = Field(default_factory=utc_now_iso)
    approved_at: str | None = None
    docs_dir: str | None = None
    adapter_hashes: dict[str, str] = Field(default_factory=dict)
    last_session_commit: str | None = None
    last_session_at: str | None = None
    last_session_symbol_ids: list[str] = Field(default_factory=list)


# ----------------------------------------------------------------------
# Milestone 3: Continuous Session Learning, Memory & Code-Based Skills
# ----------------------------------------------------------------------
MemoryKind = Literal["feature", "decision", "pitfall", "preference"]
SkillRuntime = Literal["python", "shell", "powershell"]


class FeatureRecord(BaseModel):
    """Structured memory of a key feature implemented or changed."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(..., min_length=3, max_length=160)
    summary: str = Field(..., min_length=5, max_length=800)
    affected_nodes: list[str] = Field(default_factory=list)
    related_flows: list[str] = Field(default_factory=list)
    motivated_by: list[str] = Field(default_factory=list)
    enforced_by: list[str] = Field(default_factory=list)
    scope: Literal["project", "universal"] = "project"
    trust: Literal["verified", "auto_observed"] = "auto_observed"
    status: RecordStatus = "active"
    supersedes: str | None = None
    commit_sha: str | None = None
    reinforced_count: int = 1
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str | None = None


class DecisionRecord(BaseModel):
    """Structured architectural/trade-off decision record (ADR)."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(..., min_length=3, max_length=160)
    rationale: str = Field(..., min_length=5, max_length=800)
    rejected_alternatives: list[str] = Field(default_factory=list)
    affected_nodes: list[str] = Field(default_factory=list)
    motivated_by: list[str] = Field(default_factory=list)
    enforced_by: list[str] = Field(default_factory=list)
    scope: Literal["project", "universal"] = "project"
    trust: Literal["verified", "auto_observed"] = "auto_observed"
    status: RecordStatus = "active"
    supersedes: str | None = None
    commit_sha: str | None = None
    reinforced_count: int = 1
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str | None = None


class PitfallRecord(BaseModel):
    """Structured bug root-cause and prevention memory."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    title: str = Field(..., min_length=3, max_length=160)
    root_cause: str = Field(..., min_length=5, max_length=600)
    prevention: str = Field(..., min_length=5, max_length=600)
    affected_nodes: list[str] = Field(default_factory=list)
    motivated_by: list[str] = Field(default_factory=list)
    prevented_by: list[str] = Field(default_factory=list)
    scope: Literal["project", "universal"] = "project"
    trust: Literal["verified", "auto_observed"] = "auto_observed"
    status: RecordStatus = "active"
    supersedes: str | None = None
    commit_sha: str | None = None
    reinforced_count: int = 1
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str | None = None


class PreferenceRecord(BaseModel):
    """Learned developer or team coding convention/preference."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9-]*$")
    rule: str = Field(..., min_length=5, max_length=600)
    context: str = ""
    affected_nodes: list[str] = Field(default_factory=list)
    motivated_by: list[str] = Field(default_factory=list)
    enforced_by: list[str] = Field(default_factory=list)
    scope: Literal["project", "universal"] = "project"
    trust: Literal["verified", "auto_observed"] = "auto_observed"
    status: RecordStatus = "active"
    supersedes: str | None = None
    reinforced_count: int = 1
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str | None = None


class SessionSaveInput(BaseModel):
    """Validated payload submitted by the coding agent at session end."""

    summary: str = Field(..., min_length=5, max_length=1000)
    agent: str = "coding-agent"
    touched_files: list[str] = Field(default_factory=list)
    features: list[FeatureRecord] = Field(default_factory=list)
    decisions: list[DecisionRecord] = Field(default_factory=list)
    pitfalls: list[PitfallRecord] = Field(default_factory=list)
    preferences: list[PreferenceRecord] = Field(default_factory=list)
    links: list[SemanticLinkInput] = Field(default_factory=list)


class SessionLog(BaseModel):
    """Timestamped episodic session artifact saved under `.local/sessions/`."""

    session_id: str
    timestamp: str
    agent: str
    branch: str
    base_commit: str
    touched_files: list[str] = Field(default_factory=list)
    summary: str
    features: list[FeatureRecord] = Field(default_factory=list)
    decisions: list[DecisionRecord] = Field(default_factory=list)
    pitfalls: list[PitfallRecord] = Field(default_factory=list)
    preferences: list[PreferenceRecord] = Field(default_factory=list)


SkillTrigger = Literal["manual", "pre-commit", "post-edit", "ci"]


def _default_skill_triggers() -> list[SkillTrigger]:
    return ["manual"]


class SkillManifest(BaseModel):
    """Strict Pydantic manifest for project or universal code-based skills."""

    id: str = Field(..., pattern=r"^[a-z0-9][a-z0-9_-]*$")
    version: str = "1.0.0"
    description: str = Field(..., min_length=5, max_length=400)
    scope: Literal["project", "universal"] = "project"
    entrypoint: str
    runtime: SkillRuntime = "python"
    triggers: list[SkillTrigger] = Field(default_factory=_default_skill_triggers)
    file_globs: list[str] = Field(default_factory=lambda: ["**/*"])
    timeout_seconds: int = Field(default=15, ge=1, le=300)
    allow_network: bool = False
    allow_env: list[str] = Field(default_factory=list)
    read_only: bool = True
    test_command: str | None = None

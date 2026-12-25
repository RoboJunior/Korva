"""Integration tests for the 2-pass AST graph, doc indexer, enrichment, and queries."""

from __future__ import annotations

from pathlib import Path

from korva.core.models import (
    EnrichmentInput,
    FlowInput,
    FlowStepInput,
    SemanticLinkInput,
)
from korva.core.paths import FactoryPaths
from korva.graph.ast_indexer import refresh_code_graph
from korva.graph.doc_indexer import refresh_doc_graph
from korva.graph.enrichment import (
    apply_business_flow,
    apply_node_enrichment,
    apply_semantic_link,
    hydrate_enrichments_from_memory,
)
from korva.graph.query import (
    analyze_impact,
    build_context_pack,
    build_repo_map,
    inspect_node,
    search_graph,
    slice_node_code,
)
from korva.graph.store import GraphStore


def _create_sample_repo(root: Path) -> FactoryPaths:
    (root / "src" / "domain").mkdir(parents=True)
    (root / "src" / "infra").mkdir(parents=True)
    (root / "src" / "services").mkdir(parents=True)
    (root / "src" / "api").mkdir(parents=True)
    (root / "tests").mkdir(parents=True)
    (root / "frontend").mkdir(parents=True)
    (root / "docs").mkdir(parents=True)

    (root / "src" / "domain" / "models.py").write_text(
        '''"""Domain schemas and exceptions."""
from pydantic import BaseModel


class PaymentError(Exception):
    """Raised when webhook settlement fails."""


class WebhookPayload(BaseModel):
    """Inbound Stripe webhook payload."""
    event_id: str
    amount_cents: int
''',
        encoding="utf-8",
    )

    (root / "src" / "infra" / "repo.py").write_text(
        '''"""Persistence adapter for webhooks."""
from src.domain.models import WebhookPayload


class WebhookRepo:
    """Stores idempotent webhook records."""

    def save(self, payload: WebhookPayload) -> bool:
        """Persist event_id if unseen."""
        return bool(payload.event_id)
''',
        encoding="utf-8",
    )

    (root / "src" / "services" / "webhook_service.py").write_text(
        '''"""Business logic for webhook ingestion."""
import os
from src.domain.models import PaymentError, WebhookPayload
from src.infra.repo import WebhookRepo


class WebhookService:
    """Coordinates validation and storage of incoming webhooks."""

    def __init__(self, repo: WebhookRepo) -> None:
        self.repo = repo

    def process(self, payload: WebhookPayload) -> bool:
        """Validate secret and store webhook payload."""
        secret = os.getenv("STRIPE_WEBHOOK_SECRET")
        if not secret or payload.amount_cents < 0:
            raise PaymentError("invalid webhook")
        return self.repo.save(payload)
''',
        encoding="utf-8",
    )

    (root / "src" / "api" / "routes.py").write_text(
        '''"""HTTP routes for webhook ingestion."""
from src.domain.models import WebhookPayload
from src.services.webhook_service import WebhookService


class WebhookController:
    def __init__(self, svc: WebhookService) -> None:
        self.svc = svc

    @router.post("/v1/webhooks")
    def ingest(self, payload: WebhookPayload) -> dict:
        """Accept inbound Stripe webhooks."""
        ok = self.svc.process(payload)
        return {"ok": ok}
''',
        encoding="utf-8",
    )

    (root / "tests" / "test_webhooks.py").write_text(
        '''"""Unit tests for webhook processing."""
from src.domain.models import WebhookPayload
from src.infra.repo import WebhookRepo
from src.services.webhook_service import WebhookService


def test_process_webhook() -> None:
    svc = WebhookService(WebhookRepo())
    payload = WebhookPayload(event_id="evt_1", amount_cents=500)
    assert svc.process(payload) is True
''',
        encoding="utf-8",
    )

    (root / "frontend" / "client.ts").write_text(
        """export interface WebhookSummary {
  eventId: string;
  ok: boolean;
}

export function fetchWebhookStatus(id: string): WebhookSummary {
  const baseUrl = process.env.API_BASE_URL;
  return { eventId: id + String(baseUrl), ok: true };
}
""",
        encoding="utf-8",
    )

    (root / "docs" / "webhooks.md").write_text(
        """# Webhook Architecture

Overview of inbound payment event handling.

## Idempotency Rules

Every event_id must be persisted before invoking downstream settlement jobs.
""",
        encoding="utf-8",
    )

    paths = FactoryPaths(repo_root=root, universal_dir=root / ".universal")
    paths.ensure_local_dirs()
    return paths


def test_two_pass_ast_linking_and_progressive_retrieval(tmp_path: Path) -> None:
    paths = _create_sample_repo(tmp_path)
    with GraphStore(paths.graph_db) as store:
        code_stats = refresh_code_graph(paths, store)
        doc_stats = refresh_doc_graph(paths, store)

        assert code_stats["updated_files"] == 6
        assert code_stats["resolved_edges"] > 0
        assert doc_stats["updated_docs"] == 1

        # Level 0: Repo map
        repo_map = build_repo_map(store)
        assert any(ep["id"] == "ep:POST:/v1/webhooks" for ep in repo_map["endpoints"])
        assert "STRIPE_WEBHOOK_SECRET" in repo_map["env_vars"]
        assert "API_BASE_URL" in repo_map["env_vars"]
        assert any(m["name"] == "WebhookPayload" for m in repo_map["data_models"])
        assert any(m["name"] == "WebhookSummary" for m in repo_map["data_models"])

        # Level 2: Inspect WebhookService.process connections
        inspected = inspect_node(store, "WebhookService.process", depth=2)
        assert "error" not in inspected
        outgoing = inspected["outgoing"]
        incoming = inspected["incoming"]

        callee_ids = {e["node_id"] for e in outgoing.get("CALLS", [])}
        assert "sym:src/infra/repo.py::WebhookRepo.save" in callee_ids

        type_ids = {e["node_id"] for e in outgoing.get("USES_TYPE", [])}
        assert "sym:src/domain/models.py::WebhookPayload" in type_ids

        raised_ids = {e["node_id"] for e in outgoing.get("RAISES", [])}
        assert "sym:src/domain/models.py::PaymentError" in raised_ids

        env_ids = {e["node_id"] for e in outgoing.get("READS_ENV", [])}
        assert "env:STRIPE_WEBHOOK_SECRET" in env_ids

        caller_ids = {e["node_id"] for e in incoming.get("CALLS", [])}
        assert "sym:src/api/routes.py::WebhookController.ingest" in caller_ids

        # Level 3: Surgical slice with related types
        sliced = slice_node_code(
            paths.repo_root, store, "WebhookService.process", with_types=True
        )
        assert "def process(self, payload: WebhookPayload)" in sliced["code"]
        assert "class WebhookService" not in sliced["code"]
        related_names = {t["symbol"]["name"] for t in sliced["related_types"]}
        assert "WebhookPayload" in related_names

        # Impact analysis from WebhookRepo.save -> bubbles up to POST /v1/webhooks!
        impact = analyze_impact(store, "WebhookRepo.save", depth=4)
        ep_ids = {item["node"]["id"] for item in impact["impacted_endpoints"]}
        assert "ep:POST:/v1/webhooks" in ep_ids


def test_semantic_enrichment_staleness_and_team_hydration(tmp_path: Path) -> None:
    paths = _create_sample_repo(tmp_path)
    with GraphStore(paths.graph_db) as store:
        refresh_code_graph(paths, store)
        refresh_doc_graph(paths, store)

        # Agent enriches WebhookService.process with synonyms & accidental secret
        res = apply_node_enrichment(
            paths,
            store,
            EnrichmentInput(
                node_id="WebhookService.process",
                semantic_summary=(
                    "Handles Stripe billing reconciliation using "
                    "sk_test_1234567890abcdefgh safely."
                ),
                domain_tags=["invoice-settlement", "idempotency"],
                invariants=["Must check STRIPE_WEBHOOK_SECRET before saving"],
                agent="antigravity",
            ),
        )
        assert "STRIPE_KEY" in res["redacted_secrets"]

        # FTS5 immediately finds node by semantic synonym not in code!
        found = search_graph(store, "invoice settlement")
        assert any(
            r["id"] == "sym:src/services/webhook_service.py::WebhookService.process"
            for r in found["results"]
        )

        # Add implicit runtime edge & business flow
        apply_semantic_link(
            paths,
            store,
            SemanticLinkInput(
                source_id="WebhookService.process",
                target_id="fetchWebhookStatus",
                relation="TRIGGERS_ASYNC",
                reason="Broadcasts webhook processed status to frontend dashboard",
                channel="ws:webhooks",
            ),
        )
        apply_business_flow(
            paths,
            store,
            FlowInput(
                id="webhook-ingestion",
                name="Webhook Ingestion Flow",
                summary="Inbound Stripe webhook through service to repo persistence.",
                domain_tags=["stripe", "billing"],
                steps=[
                    FlowStepInput(node_id="ep:POST:/v1/webhooks", note="HTTP ingress"),
                    FlowStepInput(
                        node_id="WebhookService.process", note="Validate & dispatch"
                    ),
                    FlowStepInput(node_id="WebhookRepo.save", note="Idempotent store"),
                ],
            ),
        )
        flow = store.get_flow("webhook-ingestion")
        assert flow is not None
        assert len(flow["steps"]) == 3

        # Modify file -> refresh AST -> enrichment survives AND is flagged stale!
        svc_file = tmp_path / "src" / "services" / "webhook_service.py"
        svc_file.write_text(
            svc_file.read_text(encoding="utf-8") + "\n# minor comment edit\n",
            encoding="utf-8",
        )
        refresh_code_graph(paths, store)
        node = store.resolve_identifier("WebhookService.process")
        assert node is not None
        assert node["enrichment"]["stale"] is True
        assert "sk_test_" not in node["enrichment"]["semantic_summary"]

        # Context pack respects token budget
        pack = build_context_pack(store, query="idempotency", max_tokens=600)
        assert pack["estimated_tokens"] <= 650
        assert len(pack["code_nodes"]) + len(pack["doc_sections"]) >= 1

    # Simulate fresh teammate clone: delete graph.db and hydrate from Git JSONL!
    paths.graph_db.unlink()
    with GraphStore(paths.graph_db) as fresh_store:
        refresh_code_graph(paths, fresh_store)
        hydrated = hydrate_enrichments_from_memory(paths, fresh_store)
        assert hydrated["hydrated_enrichments"] == 1
        assert hydrated["hydrated_edges"] == 1
        assert hydrated["hydrated_flows"] == 1
        assert fresh_store.get_flow("webhook-ingestion") is not None

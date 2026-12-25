"""Deterministic AST import-boundary enforcement backed by `graph.db`."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from fnmatch import fnmatch
from typing import Any

from korva.core.models import ArchitectureFile
from korva.graph.store import GraphStore


@dataclass(frozen=True)
class CheckFinding:
    """A single deterministic compliance, security, architecture, or drift finding."""

    rule_id: str
    category: str
    severity: str
    file_path: str
    line: int
    message: str

    def to_dict(self) -> dict[str, Any]:
        """Serialize finding for JSON output."""
        return asdict(self)


def check_architecture_boundaries(
    store: GraphStore,
    architecture: ArchitectureFile,
    *,
    target_files: list[str] | None = None,
) -> list[CheckFinding]:
    """Evaluate `architecture.yaml` import-boundary rules against `graph.db` edges."""
    if not architecture.rules:
        return []

    target_set = set(target_files) if target_files is not None else None
    all_nodes = {str(n["id"]): n for n in store.list_all_active_nodes()}
    findings: list[CheckFinding] = []
    seen: set[tuple[str, str, str, int]] = set()

    for edge in store.list_all_edges():
        if edge["relation"] not in ("IMPORTS_MODULE", "IMPORTS_SYMBOL"):
            continue
        src_node = all_nodes.get(str(edge["source_id"]))
        dst_node = all_nodes.get(str(edge["target_id"]))
        if not src_node or not dst_node:
            continue
        src_path = str(src_node.get("file_path") or "")
        dst_path = str(dst_node.get("file_path") or "")
        if not src_path or not dst_path or src_path == dst_path:
            continue
        if target_set is not None and src_path not in target_set:
            continue

        line_no = int(edge.get("callsite_line") or 1)
        for rule in architecture.rules:
            if fnmatch(src_path, rule.from_glob) and fnmatch(
                dst_path, rule.forbid_import_glob
            ):
                key = (rule.id, src_path, dst_path, line_no)
                if key in seen:
                    continue
                seen.add(key)
                findings.append(
                    CheckFinding(
                        rule_id=rule.id,
                        category="architecture",
                        severity=rule.severity,
                        file_path=src_path,
                        line=line_no,
                        message=(
                            f"Forbidden import '{dst_path}' from '{src_path}': "
                            f"{rule.description}"
                        ),
                    )
                )
    return findings

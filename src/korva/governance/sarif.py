"""SARIF 2.1.0 report formatter for GitHub Code Scanning and GitLab CI."""

from __future__ import annotations

from typing import Any

from korva import __version__
from korva.governance.ast_rules import CheckFinding

SARIF_LEVELS = {
    "error": "error",
    "warning": "warning",
    "info": "note",
}


def findings_to_sarif(findings: list[CheckFinding]) -> dict[str, Any]:
    """Convert `CheckFinding` list into a valid SARIF 2.1.0 JSON document."""
    rules_map: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []

    for finding in findings:
        if finding.rule_id not in rules_map:
            rules_map[finding.rule_id] = {
                "id": finding.rule_id,
                "name": finding.rule_id,
                "shortDescription": {"text": f"[{finding.category}] {finding.rule_id}"},
                "defaultConfiguration": {
                    "level": SARIF_LEVELS.get(finding.severity, "warning")
                },
            }
        results.append(
            {
                "ruleId": finding.rule_id,
                "level": SARIF_LEVELS.get(finding.severity, "warning"),
                "message": {"text": finding.message},
                "locations": [
                    {
                        "physicalLocation": {
                            "artifactLocation": {"uri": finding.file_path},
                            "region": {"startLine": max(1, finding.line)},
                        }
                    }
                ],
            }
        )

    return {
        "$schema": "https://json.schemastore.org/sarif-2.1.0.json",
        "version": "2.1.0",
        "runs": [
            {
                "tool": {
                    "driver": {
                        "name": "korva",
                        "version": __version__,
                        "rules": list(rules_map.values()),
                    }
                },
                "results": results,
            }
        ],
    }

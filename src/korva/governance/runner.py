"""Orchestrate deterministic compliance checks (`korva check`)."""

from __future__ import annotations

from typing import Any

from korva.core.git_utils import get_staged_files
from korva.core.paths import FactoryPaths
from korva.core.scrubber import scrub_text
from korva.core.state import (
    load_config,
    load_governance_bundle,
    load_state,
)
from korva.governance.ast_rules import (
    CheckFinding,
    check_architecture_boundaries,
)
from korva.governance.drift import check_adapter_drift
from korva.governance.policy_scripts import (
    compute_file_sha256,
    discover_policy_scripts,
    run_policy_scripts,
)
from korva.governance.validator import validate_governance
from korva.graph.ast_indexer import refresh_code_graph
from korva.graph.store import GraphStore


def _scan_files_for_secrets(
    paths: FactoryPaths, rel_files: list[str]
) -> list[CheckFinding]:
    findings: list[CheckFinding] = []
    for rel in rel_files:
        abs_path = paths.repo_root / rel
        if not abs_path.exists() or not abs_path.is_file():
            continue
        if abs_path.stat().st_size > 1_000_000:
            continue
        lines = abs_path.read_text(encoding="utf-8", errors="ignore").splitlines()
        for idx, line in enumerate(lines, start=1):
            _, detected = scrub_text(line)
            if detected:
                findings.append(
                    CheckFinding(
                        rule_id="no-hardcoded-secrets",
                        category="security",
                        severity="error",
                        file_path=rel,
                        line=idx,
                        message=(
                            f"Potential secret detected ({', '.join(detected)}) "
                            f"at {rel}:{idx}."
                        ),
                    )
                )
    return findings


def run_compliance_check(
    paths: FactoryPaths,
    store: GraphStore,
    *,
    files: list[str] | None = None,
    staged: bool = False,
    ci: bool = False,
    fast: bool = False,
) -> dict[str, Any]:
    """Run AST boundary checks, secret scanning, drift checks, and org-lock checks."""
    paths.ensure_local_dirs()
    refresh_code_graph(paths, store)

    target_files: list[str] | None = None
    if files:
        target_files = [f.strip().replace("\\", "/") for f in files if f.strip()]
    elif staged:
        target_files = get_staged_files(paths.repo_root)

    _, _, architecture, _ = load_governance_bundle(paths.factory_dir)
    findings: list[CheckFinding] = []

    # 1. Deterministic AST architecture import boundaries
    findings.extend(
        check_architecture_boundaries(store, architecture, target_files=target_files)
    )

    # 2. Deterministic secret scan on target (or all indexed) files
    scan_paths = (
        target_files
        if target_files is not None
        else [str(row["path"]) for row in store.list_indexed_files()]
    )
    findings.extend(_scan_files_for_secrets(paths, scan_paths))

    # 3. Executable Policy-as-Python scripts (`.korva/policies/check_*.py`)
    config = load_config(paths)
    if config and config.org and config.org.locked_policy_script_hashes:
        for script_name, expected_sha in sorted(
            config.org.locked_policy_script_hashes.items()
        ):
            sfile = paths.policies_dir / script_name
            if not sfile.exists() or compute_file_sha256(sfile) != expected_sha:
                findings.append(
                    CheckFinding(
                        rule_id="locked-org-policy-script",
                        category="governance",
                        severity="error",
                        file_path=f".korva/policies/{script_name}",
                        line=1,
                        message=(
                            f"Locked org policy script '{script_name}' is missing "
                            "or modified (SHA-256 mismatch)."
                        ),
                    )
                )

    if paths.policies_dir.exists():
        try:
            scripts = discover_policy_scripts(paths.policies_dir)
            findings.extend(run_policy_scripts(paths, scripts, scan_paths))
        except Exception as exc:
            findings.append(
                CheckFinding(
                    rule_id="policy-script-metadata",
                    category="policy_script",
                    severity="error",
                    file_path=".korva/policies",
                    line=1,
                    message=f"Failed to load policy scripts: {exc}",
                )
            )

    # 4. Adapter drift & active governance validation (skipped in --fast mode)
    if not fast:
        state = load_state(paths)
        if state.status == "ACTIVE":
            findings.extend(check_adapter_drift(paths, state))
        if ci and paths.config_yaml.exists():
            val = validate_governance(paths, staging=False)
            for err in val.errors:
                findings.append(
                    CheckFinding(
                        rule_id="governance-validation",
                        category="governance",
                        severity="error",
                        file_path=".korva/policies.yaml",
                        line=1,
                        message=err,
                    )
                )

    error_count = sum(1 for f in findings if f.severity == "error")
    warning_count = sum(1 for f in findings if f.severity == "warning")
    passed = error_count == 0 and (not ci or warning_count == 0)

    return {
        "passed": passed,
        "error_count": error_count,
        "warning_count": warning_count,
        "findings": findings,
    }

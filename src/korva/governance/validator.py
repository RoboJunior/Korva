"""Validate staged/active governance configs, enforce org locks, and approve."""

from __future__ import annotations

import re
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from korva.adapters.base import AdapterContext
from korva.adapters.registry import sync_adapters
from korva.core.models import (
    ArchitectureFile,
    EdgeRecord,
    HooksFile,
    NodeRecord,
    PoliciesFile,
    StandardsFile,
    utc_now_iso,
)
from korva.core.paths import FactoryPaths
from korva.core.scrubber import scrub_text
from korva.core.state import (
    load_config,
    load_governance_bundle,
    load_state,
    save_governance_bundle,
    save_state,
)
from korva.governance.policy_scripts import (
    LoadedPolicyScript,
    _match_globs,
    compute_file_sha256,
    discover_policy_scripts,
    test_policy_script,
)
from korva.graph.store import GraphStore
from korva.hooks.git_hooks import install_git_hooks

UNSAFE_HOOK_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("destructive-rm", re.compile(r"\brm\s+-rf\s+[/~]")),
    ("pipe-to-shell", re.compile(r"\b(?:curl|wget)\b[^|]*\|\s*(?:sh|bash)\b")),
)


@dataclass
class ValidationResult:
    """Structured result from validating staged or active governance files."""

    valid: bool
    target_dir: str
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        """Serialize validation result for `--json` output."""
        return {
            "valid": self.valid,
            "target_dir": self.target_dir,
            "errors": self.errors,
            "warnings": self.warnings,
            "summary": self.summary,
        }


def validate_governance(
    paths: FactoryPaths, *, staging: bool = False
) -> ValidationResult:
    """Validate YAML schemas, secret hygiene, hook safety, and locked org rules."""
    target_dir = paths.staging_dir if staging else paths.factory_dir
    errors: list[str] = []
    warnings: list[str] = []

    config = load_config(paths)
    if not config:
        return ValidationResult(
            valid=False,
            target_dir=str(target_dir),
            errors=["Project is not initialized. Run `korva init` first."],
        )

    # 1. Secret scan on raw YAML files before parsing
    for fname in ("policies.yaml", "standards.yaml", "architecture.yaml", "hooks.yaml"):
        fpath = target_dir / fname
        if fpath.exists():
            raw_text = fpath.read_text(encoding="utf-8", errors="ignore")
            _, detected = scrub_text(raw_text)
            if detected:
                errors.append(
                    f"Potential secret detected in {fname}: {', '.join(detected)}. "
                    "Remove credentials before approving."
                )

    # 2. Strict Pydantic schema validation
    try:
        policies, standards, architecture, hooks = load_governance_bundle(target_dir)
    except ValidationError as exc:
        for err in exc.errors():
            loc = ".".join(str(part) for part in err["loc"])
            errors.append(f"Schema error at {loc}: {err['msg']}")
        return ValidationResult(
            valid=False,
            target_dir=str(target_dir),
            errors=errors,
            warnings=warnings,
        )

    # 3. Enforce locked organization compliance policies
    policy_by_id = {rule.id: rule for rule in policies.rules}
    if config.org and config.org.locked_policy_ids:
        for locked_id in config.org.locked_policy_ids:
            rule = policy_by_id.get(locked_id)
            if not rule:
                errors.append(
                    f"Locked org policy '{locked_id}' was removed. "
                    "Organization-locked rules cannot be deleted."
                )
            elif not rule.locked:
                errors.append(
                    f"Locked org policy '{locked_id}' had `locked: true` disabled."
                )
            elif rule.severity != "error":
                errors.append(
                    f"Locked org policy '{locked_id}' severity weakened to "
                    f"'{rule.severity}' (must remain 'error')."
                )

    # 4. Validate executable Policy-as-Python scripts (`policies/check_*.py`)
    policies_dir = target_dir / "policies"
    scripts: list[LoadedPolicyScript] = []
    if policies_dir.exists():
        try:
            scripts = discover_policy_scripts(policies_dir)
        except Exception as exc:
            errors.append(f"Invalid policy script metadata: {exc}")

    # Enforce SHA-256 locks on org-provided locked policy scripts
    if config.org and config.org.locked_policy_script_hashes:
        for script_name, expected_sha in sorted(
            config.org.locked_policy_script_hashes.items()
        ):
            script_file = policies_dir / script_name
            if not script_file.exists():
                errors.append(f"Locked org policy script '{script_name}' is missing.")
            elif compute_file_sha256(script_file) != expected_sha:
                errors.append(
                    f"Locked org policy script '{script_name}' was modified "
                    "(SHA-256 mismatch). Org-locked scripts cannot be altered."
                )

    for script in scripts:
        _, found_secrets = scrub_text(
            script.script_path.read_text(encoding="utf-8", errors="ignore")
        )
        if found_secrets:
            errors.append(
                f"Potential secret detected in policy script "
                f"'{script.script_path.name}': {', '.join(found_secrets)}."
            )
        if staging:
            test_res = test_policy_script(script)
            if not test_res["passed"]:
                detail = test_res.get("error") or test_res.get("stdout") or "failed"
                errors.append(
                    f"Policy script '{script.script_path.name}' failed verification "
                    f"tests: {detail}"
                )

    # 5. Inspect hook commands for unsafe shell patterns
    all_hooks = (
        hooks.git_pre_commit
        + hooks.git_post_commit
        + hooks.agent_post_edit
        + hooks.agent_stop
    )
    for hook in all_hooks:
        for label, pattern in UNSAFE_HOOK_PATTERNS:
            if pattern.search(hook.command):
                errors.append(
                    f"Unsafe hook command in '{hook.id}' ({label}): {hook.command}"
                )

    if (
        not policies.rules
        and not scripts
        and not architecture.rules
        and not standards.guidelines
    ):
        warnings.append(
            "No custom policies, architecture rules, or guidelines configured yet."
        )

    summary = {
        "project_name": config.project_name,
        "mode": config.mode,
        "agents": config.agents,
        "policies_count": len(policies.rules) + len(scripts),
        "policy_scripts_count": len(scripts),
        "locked_policies_count": sum(1 for r in policies.rules if r.locked)
        + sum(1 for s in scripts if s.meta.locked),
        "architecture_rules_count": len(architecture.rules),
        "hooks_count": len(all_hooks),
        "linters": standards.linters,
        "formatters": standards.formatters,
        "type_checkers": standards.type_checkers,
        "test_runners": standards.test_runners,
    }
    return ValidationResult(
        valid=len(errors) == 0,
        target_dir=str(target_dir),
        errors=errors,
        warnings=warnings,
        summary=summary,
    )


def build_review_summary(paths: FactoryPaths) -> dict[str, Any]:
    """Build a human-readable approval card from `.local/staging/` (or active)."""
    use_staging = (paths.staging_dir / "policies.yaml").exists()
    source_dir = paths.staging_dir if use_staging else paths.factory_dir
    validation = validate_governance(paths, staging=use_staging)
    config = load_config(paths)
    policies, standards, architecture, hooks = load_governance_bundle(source_dir)
    scripts = (
        discover_policy_scripts(source_dir / "policies")
        if (source_dir / "policies").exists()
        else []
    )

    return {
        "source": "staging" if use_staging else "active",
        "valid": validation.valid,
        "errors": validation.errors,
        "warnings": validation.warnings,
        "project_name": config.project_name if config else paths.repo_root.name,
        "mode": config.mode if config else "unknown",
        "org": config.org.model_dump() if (config and config.org) else None,
        "agents": config.agents if config else ["universal"],
        "policies": [r.model_dump() for r in policies.rules],
        "policy_scripts": [
            {
                "id": s.meta.id,
                "title": s.meta.title,
                "severity": s.meta.severity,
                "locked": s.meta.locked,
                "applies_to": s.meta.applies_to,
                "script": s.script_path.name,
                "has_test": s.test_path is not None,
            }
            for s in scripts
        ],
        "standards": standards.model_dump(),
        "architecture_rules": [r.model_dump() for r in architecture.rules],
        "hooks": hooks.model_dump(),
    }


def sync_policies_to_graph(store: GraphStore, policies: PoliciesFile) -> int:
    """Store approved policies as `policy` nodes & wire `GOVERNS` edges to modules."""
    code_modules = [
        n for n in store.get_nodes_by_kind("module", limit=2000) if n.get("file_path")
    ]
    count = 0
    for rule in policies.rules:
        pol_id = f"pol:{rule.id}"
        store.upsert_node(
            NodeRecord(
                id=pol_id,
                kind="policy",
                name=rule.title,
                qualified_name=pol_id,
                summary=rule.description,
                metadata={
                    "severity": rule.severity,
                    "scope": rule.scope,
                    "locked": rule.locked,
                    "enforcement": rule.enforcement,
                    "applies_to": rule.applies_to,
                    "source_ref": rule.source_ref,
                },
                trust_level="verified",
            )
        )

        # Deterministically wire GOVERNS edges to governed code modules
        is_catch_all = all(p in ("**/*", "*", "**") for p in rule.applies_to)
        matched = [
            mod
            for mod in code_modules
            if _match_globs(str(mod["file_path"]), rule.applies_to)
        ]
        # Avoid flooding giant repos with 100 edges for universal catch-all policies
        limit = 8 if (is_catch_all and len(matched) > 12) else 25
        for mod in matched[:limit]:
            store.upsert_semantic_edge(
                EdgeRecord(
                    source_id=pol_id,
                    target_id=str(mod["id"]),
                    relation="GOVERNS",
                    origin="policy",
                    metadata={"applies_to": rule.applies_to},
                )
            )
        count += 1
    if count:
        store.recompute_node_degrees()
    return count


def sync_active_policies_to_graph(paths: FactoryPaths, store: GraphStore) -> int:
    """Re-hydrate all active YAML + executable Python policy scripts into `graph.db`."""
    config = load_config(paths)
    policies, _, _, _ = load_governance_bundle(paths.factory_dir)
    active_scripts = discover_policy_scripts(paths.policies_dir)
    locked_org_names = (
        set(config.org.locked_policy_script_hashes)
        if (config and config.org)
        else set()
    )
    merged_rules = list(policies.rules)
    existing_ids = {r.id for r in merged_rules}
    for script in active_scripts:
        if script.meta.id not in existing_ids:
            scope = "org" if script.script_path.name in locked_org_names else "project"
            merged_rules.append(script.to_policy_rule(scope=scope))
            existing_ids.add(script.meta.id)
    return sync_policies_to_graph(store, PoliciesFile(rules=merged_rules))


def approve_staging(
    paths: FactoryPaths, *, install_hooks: bool = True
) -> dict[str, Any]:
    """Validate staging, activate `.korva/`, sync adapters, install hooks."""
    use_staging = (paths.staging_dir / "policies.yaml").exists()
    validation = validate_governance(paths, staging=use_staging)
    if not validation.valid:
        raise ValueError(
            "Validation failed cannot approve:\n- " + "\n- ".join(validation.errors)
        )

    config = load_config(paths)
    if not config:
        raise ValueError("Project not initialized. Run `korva init` first.")

    source_dir: Path = paths.staging_dir if use_staging else paths.factory_dir
    policies: PoliciesFile
    standards: StandardsFile
    architecture: ArchitectureFile
    hooks: HooksFile
    policies, standards, architecture, hooks = load_governance_bundle(source_dir)

    # 1. Promote validated governance files & executable policy scripts
    save_governance_bundle(
        paths.factory_dir,
        policies=policies,
        standards=standards,
        architecture=architecture,
        hooks=hooks,
    )
    staged_scripts_dir = source_dir / "policies"
    if use_staging and staged_scripts_dir.exists():
        paths.policies_dir.mkdir(parents=True, exist_ok=True)
        for py_file in sorted(staged_scripts_dir.glob("*.py")):
            shutil.copy2(py_file, paths.policies_dir / py_file.name)

    active_scripts = discover_policy_scripts(paths.policies_dir)
    locked_org_names = (
        set(config.org.locked_policy_script_hashes) if config.org else set()
    )
    merged_rules = list(policies.rules)
    existing_ids = {r.id for r in merged_rules}
    for script in active_scripts:
        if script.meta.id not in existing_ids:
            scope = "org" if script.script_path.name in locked_org_names else "project"
            merged_rules.append(script.to_policy_rule(scope=scope))
            existing_ids.add(script.meta.id)
    effective_policies = PoliciesFile(rules=merged_rules)

    # 2. Index approved policies (YAML + executable scripts) into graph.db
    with GraphStore(paths.graph_db) as store:
        indexed_policies = sync_policies_to_graph(store, effective_policies)

    # 3. Compile all enabled coding-agent adapters in ACTIVE mode
    ctx = AdapterContext(
        repo_root=paths.repo_root,
        config=config,
        status="ACTIVE",
        policies=effective_policies,
        standards=standards,
        architecture=architecture,
        hooks=hooks,
    )
    adapter_hashes = sync_adapters(ctx)

    # 4. Install project Git hooks
    installed_hooks = (
        [
            str(p.relative_to(paths.repo_root).as_posix())
            for p in install_git_hooks(paths, hooks)
        ]
        if install_hooks
        else []
    )

    # 5. Transition state to ACTIVE and remove temporary ONBOARD.md
    state = load_state(paths)
    state.status = "ACTIVE"
    state.approved_at = utc_now_iso()
    state.adapter_hashes = adapter_hashes
    save_state(paths, state)

    removed_onboard = False
    if paths.onboard_md.exists():
        paths.onboard_md.unlink()
        removed_onboard = True

    return {
        "status": "ACTIVE",
        "project_name": config.project_name,
        "policies_indexed": indexed_policies,
        "policy_scripts_activated": [s.script_path.name for s in active_scripts],
        "synced_adapter_files": sorted(adapter_hashes),
        "installed_hooks": installed_hooks,
        "removed_onboard_md": removed_onboard,
    }

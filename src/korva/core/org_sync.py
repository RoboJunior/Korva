"""Organization baseline sync (`--org`) with locked compliance rule extraction."""

from __future__ import annotations

import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path

from korva.core.models import (
    ArchitectureFile,
    HooksFile,
    OrgConfig,
    PoliciesFile,
    StandardsFile,
)
from korva.core.paths import FactoryPaths
from korva.core.state import load_governance_bundle
from korva.governance.policy_scripts import discover_policy_scripts


@dataclass(frozen=True)
class OrgBaseline:
    """Loaded organization standards bundle and locked compliance policy IDs."""

    config: OrgConfig
    source_dir: Path
    policies: PoliciesFile
    standards: StandardsFile
    architecture: ArchitectureFile
    hooks: HooksFile
    policy_scripts_dir: Path | None = None


def _resolve_org_directory(paths: FactoryPaths, org_source: str, ref: str) -> Path:
    """Resolve a local path or clone/fetch a remote Git org standards repository."""
    local_candidate = Path(org_source)
    if local_candidate.exists() and local_candidate.is_dir():
        return local_candidate.resolve()

    slug = hashlib.sha256(org_source.encode("utf-8")).hexdigest()[:12]
    cache_dir = paths.org_cache_dir / slug
    cache_dir.parent.mkdir(parents=True, exist_ok=True)

    if cache_dir.exists() and (cache_dir / ".git").exists():
        subprocess.run(
            ["git", "fetch", "--all", "--tags"],
            cwd=cache_dir,
            capture_output=True,
            check=True,
            timeout=30,
        )
    else:
        subprocess.run(
            ["git", "clone", org_source, str(cache_dir)],
            capture_output=True,
            check=True,
            timeout=60,
        )

    if ref:
        subprocess.run(
            ["git", "checkout", ref],
            cwd=cache_dir,
            capture_output=True,
            check=True,
            timeout=15,
        )
    return cache_dir


def sync_org_baseline(
    paths: FactoryPaths, org_source: str, *, ref: str = "main"
) -> OrgBaseline:
    """Load an organization baseline from a local directory or Git repository."""
    source_dir = _resolve_org_directory(paths, org_source, ref)
    # Support org repos storing files either at root or under `.korva/`
    bundle_dir = (
        source_dir / ".korva" if (source_dir / ".korva").exists() else source_dir
    )
    policies, standards, architecture, hooks = load_governance_bundle(bundle_dir)

    # Mark all rules originating from the org baseline with scope='org'
    locked_ids: list[str] = []
    for rule in policies.rules:
        rule.scope = "org"
        if rule.locked:
            locked_ids.append(rule.id)

    org_policies_dir = bundle_dir / "policies"
    locked_script_hashes: dict[str, str] = {}
    if org_policies_dir.exists():
        for script in discover_policy_scripts(org_policies_dir):
            if script.meta.locked:
                locked_script_hashes[script.script_path.name] = script.sha256

    org_cfg = OrgConfig(
        repo=org_source,
        ref=ref,
        locked_policy_ids=sorted(set(locked_ids)),
        locked_policy_script_hashes=locked_script_hashes,
    )
    return OrgBaseline(
        config=org_cfg,
        source_dir=bundle_dir,
        policies=policies,
        standards=standards,
        architecture=architecture,
        hooks=hooks,
        policy_scripts_dir=org_policies_dir if org_policies_dir.exists() else None,
    )

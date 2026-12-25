"""Filesystem path resolution for project and universal KORVA scopes."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class FactoryPaths:
    """Resolved paths for a repository's KORVA workspace."""

    repo_root: Path
    universal_dir: Path

    @classmethod
    def discover(cls, start: Path | None = None) -> FactoryPaths:
        """Find the nearest repository root or fall back to the start directory."""
        base = (start or Path.cwd()).resolve()
        repo_root = base
        for candidate in (base, *base.parents):
            if (candidate / ".korva").exists() or (candidate / ".git").exists():
                repo_root = candidate
                break
        universal_dir = Path.home() / ".korva"
        return cls(repo_root=repo_root, universal_dir=universal_dir)

    @property
    def factory_dir(self) -> Path:
        """Return `<repo>/.korva`."""
        return self.repo_root / ".korva"

    @property
    def local_dir(self) -> Path:
        """Return `<repo>/.korva/.local` (gitignored machine cache)."""
        return self.factory_dir / ".local"

    @property
    def graph_db(self) -> Path:
        """Return path to the unified SQLite knowledge graph database."""
        return self.local_dir / "graph.db"

    @property
    def docs_cache_dir(self) -> Path:
        """Return directory for extracted markdown copies of binary docs."""
        return self.local_dir / "docs_cache"

    @property
    def sessions_dir(self) -> Path:
        """Return directory for timestamped session JSON logs."""
        return self.local_dir / "sessions"

    @property
    def staging_dir(self) -> Path:
        """Return directory for staged configs awaiting human approval."""
        return self.local_dir / "staging"

    @property
    def memory_dir(self) -> Path:
        """Return Git-tracked memory directory under `.korva/memory`."""
        return self.factory_dir / "memory"

    @property
    def enrichments_jsonl(self) -> Path:
        """Return Git-tracked semantic node enrichments file."""
        return self.memory_dir / "enrichments.jsonl"

    @property
    def flows_jsonl(self) -> Path:
        """Return Git-tracked end-to-end business flows file."""
        return self.memory_dir / "flows.jsonl"

    @property
    def semantic_edges_jsonl(self) -> Path:
        """Return Git-tracked agent-discovered runtime/semantic edges file."""
        return self.memory_dir / "semantic_edges.jsonl"

    @property
    def decisions_jsonl(self) -> Path:
        """Return Git-tracked architectural decisions file."""
        return self.memory_dir / "decisions.jsonl"

    @property
    def pitfalls_jsonl(self) -> Path:
        """Return Git-tracked pitfalls and gotchas file."""
        return self.memory_dir / "pitfalls.jsonl"

    @property
    def features_jsonl(self) -> Path:
        """Return Git-tracked implemented features log."""
        return self.memory_dir / "features.jsonl"

    @property
    def preferences_jsonl(self) -> Path:
        """Return Git-tracked team coding preferences file."""
        return self.memory_dir / "preferences.jsonl"

    @property
    def skills_dir(self) -> Path:
        """Return project-level code-based skills directory."""
        return self.factory_dir / "skills"

    @property
    def universal_memory_dir(self) -> Path:
        """Return universal memory directory (`~/.korva/memory`)."""
        return self.universal_dir / "memory"

    @property
    def universal_skills_dir(self) -> Path:
        """Return universal skills directory (`~/.korva/skills`)."""
        return self.universal_dir / "skills"

    @property
    def config_yaml(self) -> Path:
        """Return `<repo>/.korva/config.yaml`."""
        return self.factory_dir / "config.yaml"

    @property
    def policies_yaml(self) -> Path:
        """Return `<repo>/.korva/policies.yaml`."""
        return self.factory_dir / "policies.yaml"

    @property
    def policies_dir(self) -> Path:
        """Return `<repo>/.korva/policies` for executable policy scripts."""
        return self.factory_dir / "policies"

    @property
    def staged_policies_dir(self) -> Path:
        """Return `.local/staging/policies` for drafted policy scripts."""
        return self.staging_dir / "policies"

    @property
    def standards_yaml(self) -> Path:
        """Return `<repo>/.korva/standards.yaml`."""
        return self.factory_dir / "standards.yaml"

    @property
    def architecture_yaml(self) -> Path:
        """Return `<repo>/.korva/architecture.yaml`."""
        return self.factory_dir / "architecture.yaml"

    @property
    def hooks_yaml(self) -> Path:
        """Return `<repo>/.korva/hooks.yaml`."""
        return self.factory_dir / "hooks.yaml"

    @property
    def onboard_md(self) -> Path:
        """Return temporary `<repo>/.korva/ONBOARD.md` runbook."""
        return self.factory_dir / "ONBOARD.md"

    @property
    def graph_guide_md(self) -> Path:
        """Return `<repo>/.korva/GRAPH_GUIDE.md` navigation playbook."""
        return self.factory_dir / "GRAPH_GUIDE.md"

    @property
    def state_json(self) -> Path:
        """Return `<repo>/.korva/.local/state.json`."""
        return self.local_dir / "state.json"

    @property
    def org_cache_dir(self) -> Path:
        """Return `<universal>/org_cache` for cached `--org` repositories."""
        return self.universal_dir / "org_cache"

    def ensure_local_dirs(self) -> None:
        """Create required `.local` directories and protect them with `.gitignore`."""
        for directory in (
            self.factory_dir,
            self.local_dir,
            self.docs_cache_dir,
            self.sessions_dir,
            self.staging_dir,
            self.memory_dir,
        ):
            directory.mkdir(parents=True, exist_ok=True)
        gitignore = self.local_dir / ".gitignore"
        if not gitignore.exists():
            gitignore.write_text("*\n", encoding="utf-8")

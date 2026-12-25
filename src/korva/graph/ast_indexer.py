"""Incremental code graph orchestrator (Pass 1 AST + Pass 2 Linker)."""

from __future__ import annotations

import hashlib
from pathlib import Path

from korva.core.git_utils import get_head_commit
from korva.core.models import EdgeRecord
from korva.core.paths import FactoryPaths
from korva.graph.languages.base import BaseLanguageExtractor, infer_layer
from korva.graph.languages.python_lang import PythonAstExtractor
from korva.graph.languages.typescript_lang import TypeScriptAstExtractor
from korva.graph.resolver import GraphLinker
from korva.graph.store import GraphStore

IGNORED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        ".venv",
        "venv",
        "env",
        "node_modules",
        "__pycache__",
        ".korva",
        ".mypy_cache",
        ".pytest_cache",
        ".ruff_cache",
        "dist",
        "build",
        ".next",
        ".turbo",
        "coverage",
    }
)


def build_default_extractors() -> dict[str, BaseLanguageExtractor]:
    """Return mapping of file extension -> Tree-sitter AST extractor."""
    extractors: list[BaseLanguageExtractor] = [
        PythonAstExtractor(),
        TypeScriptAstExtractor(),
    ]
    registry: dict[str, BaseLanguageExtractor] = {}
    for extractor in extractors:
        for ext in extractor.extensions:
            registry[ext] = extractor
    return registry


def discover_source_files(repo_root: Path, extensions: set[str]) -> list[Path]:
    """Walk `repo_root` skipping ignored directories and return matching files."""
    matched: list[Path] = []
    for path in sorted(repo_root.rglob("*")):
        if not path.is_file():
            continue
        rel_parts = path.relative_to(repo_root).parts
        if any(part in IGNORED_DIRS or part.startswith(".") for part in rel_parts[:-1]):
            continue
        if path.suffix.lower() in extensions:
            matched.append(path)
    return matched


def refresh_code_graph(
    paths: FactoryPaths,
    store: GraphStore,
    *,
    full: bool = False,
) -> dict[str, int]:
    """Incrementally index code files into `store` and run the Pass-2 symbol linker."""
    extractors = build_default_extractors()
    commit_sha = get_head_commit(paths.repo_root)
    files = discover_source_files(paths.repo_root, set(extractors))
    current_rel_paths: set[str] = set()

    updated = 0
    skipped = 0
    for abs_path in files:
        rel_path = abs_path.relative_to(paths.repo_root).as_posix()
        current_rel_paths.add(rel_path)
        raw_bytes = abs_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()

        if not full and store.get_file_hash(rel_path) == digest:
            skipped += 1
            continue

        extractor = extractors[abs_path.suffix.lower()]
        extracted = extractor.extract(rel_path, raw_bytes)
        layer = infer_layer(rel_path)
        pkg_rel = Path(rel_path).parent.as_posix()
        pkg_rel = "." if pkg_rel == "" else pkg_rel
        pkg_id = store.ensure_package_node(pkg_rel, layer)

        mod_id = f"mod:{rel_path}"
        extracted.direct_edges.append(
            EdgeRecord(source_id=pkg_id, target_id=mod_id, relation="CONTAINS")
        )

        store.replace_file_graph(
            rel_path=rel_path,
            sha256=digest,
            file_type="code",
            language=extractor.language,
            layer=layer,
            loc=raw_bytes.count(b"\n") + 1,
            commit_sha=commit_sha,
            nodes=extracted.nodes,
            direct_edges=extracted.direct_edges,
            raw_refs=extracted.raw_refs,
        )
        updated += 1

    # Prune deleted code files
    removed = 0
    for indexed in store.list_indexed_files(file_type="code"):
        if indexed["path"] not in current_rel_paths:
            store.remove_file(indexed["path"])
            removed += 1

    resolved_edges = 0
    if updated > 0 or removed > 0 or full:
        linker = GraphLinker(store)
        resolved_edges = linker.resolve_all()["resolved_edges"]

    return {
        "updated_files": updated,
        "skipped_files": skipped,
        "removed_files": removed,
        "resolved_edges": resolved_edges,
    }

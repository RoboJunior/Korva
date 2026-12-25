"""Deterministic repository stack, framework, and tooling detector."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from korva.core.models import (
    HookEntry,
    HooksFile,
    RepoMode,
    StandardsFile,
)
from korva.graph.ast_indexer import (
    build_default_extractors,
    discover_source_files,
)


@dataclass(frozen=True)
class DetectedStack:
    """Auto-detected repository profile used to bootstrap onboarding."""

    mode: RepoMode
    code_file_count: int
    languages: list[str] = field(default_factory=list)
    frameworks: list[str] = field(default_factory=list)
    linters: list[str] = field(default_factory=list)
    formatters: list[str] = field(default_factory=list)
    type_checkers: list[str] = field(default_factory=list)
    test_runners: list[str] = field(default_factory=list)
    ci_systems: list[str] = field(default_factory=list)


def detect_repo_stack(repo_root: Path) -> DetectedStack:
    """Inspect manifests and source files deterministically to profile a repo."""
    extractors = build_default_extractors()
    code_files = discover_source_files(repo_root, set(extractors))
    mode: RepoMode = "greenfield" if len(code_files) == 0 else "brownfield"

    languages: set[str] = set()
    for path in code_files:
        ext = path.suffix.lower()
        if ext == ".py":
            languages.add("python")
        elif ext in (".ts", ".tsx"):
            languages.add("typescript")
        elif ext in (".js", ".jsx", ".mjs", ".cjs"):
            languages.add("javascript")

    frameworks: set[str] = set()
    linters: set[str] = set()
    formatters: set[str] = set()
    type_checkers: set[str] = set()
    test_runners: set[str] = set()
    ci_systems: set[str] = set()

    pyproject = repo_root / "pyproject.toml"
    if pyproject.exists():
        languages.add("python")
        text = pyproject.read_text(encoding="utf-8", errors="ignore").lower()
        for fw_key, fw_label in (
            ("fastapi", "FastAPI"),
            ("django", "Django"),
            ("flask", "Flask"),
            ("typer", "Typer"),
            ("pydantic", "Pydantic"),
            ("sqlalchemy", "SQLAlchemy"),
        ):
            if fw_key in text:
                frameworks.add(fw_label)
        if "ruff" in text:
            linters.add("ruff")
            formatters.add("ruff")
        if "black" in text:
            formatters.add("black")
        if "flake8" in text:
            linters.add("flake8")
        if "mypy" in text:
            type_checkers.add("mypy")
        if "pyright" in text:
            type_checkers.add("pyright")
        if "pytest" in text:
            test_runners.add("pytest")

    pkg_json = repo_root / "package.json"
    if pkg_json.exists():
        try:
            pkg = json.loads(pkg_json.read_text(encoding="utf-8", errors="ignore"))
        except json.JSONDecodeError:
            pkg = {}
        deps = {
            **pkg.get("dependencies", {}),
            **pkg.get("devDependencies", {}),
        }
        dep_names = {k.lower() for k in deps}
        if "typescript" in dep_names:
            languages.add("typescript")
            type_checkers.add("tsc")
        else:
            languages.add("javascript")
        for fw_key, fw_label in (
            ("next", "Next.js"),
            ("react", "React"),
            ("express", "Express"),
            ("@nestjs/core", "NestJS"),
            ("vue", "Vue"),
        ):
            if fw_key in dep_names:
                frameworks.add(fw_label)
        if "eslint" in dep_names:
            linters.add("eslint")
        if "prettier" in dep_names:
            formatters.add("prettier")
        if "vitest" in dep_names:
            test_runners.add("vitest")
        if "jest" in dep_names:
            test_runners.add("jest")

    if (repo_root / ".github" / "workflows").exists():
        ci_systems.add("github-actions")
    if (repo_root / ".gitlab-ci.yml").exists():
        ci_systems.add("gitlab-ci")

    return DetectedStack(
        mode=mode,
        code_file_count=len(code_files),
        languages=sorted(languages),
        frameworks=sorted(frameworks),
        linters=sorted(linters),
        formatters=sorted(formatters),
        type_checkers=sorted(type_checkers),
        test_runners=sorted(test_runners),
        ci_systems=sorted(ci_systems),
    )


def build_default_standards(
    stack: DetectedStack, base: StandardsFile | None = None
) -> StandardsFile:
    """Merge auto-detected repo tooling into a clean baseline `StandardsFile`."""
    org = base or StandardsFile()
    return StandardsFile(
        languages=sorted(set(org.languages) | set(stack.languages)),
        linters=sorted(set(org.linters) | set(stack.linters)),
        formatters=sorted(set(org.formatters) | set(stack.formatters)),
        type_checkers=sorted(set(org.type_checkers) | set(stack.type_checkers)),
        test_runners=sorted(set(org.test_runners) | set(stack.test_runners)),
        commit_format=org.commit_format,
        guidelines=list(org.guidelines),
    )


def build_default_hooks(base: HooksFile | None = None) -> HooksFile:
    """Create default project Git and agent hooks merged with any org baseline."""
    org = base or HooksFile()
    pre = list(org.git_pre_commit)
    post = list(org.git_post_commit)
    agent_post = list(org.agent_post_edit)
    agent_stop = list(org.agent_stop)
    if not any(h.id == "korva-graph-refresh" for h in post):
        post.append(
            HookEntry(
                id="korva-graph-refresh",
                command="korva graph refresh --quiet",
                blocking=False,
            )
        )
    if not any(h.id == "korva-check-staged" for h in pre):
        pre.append(
            HookEntry(
                id="korva-check-staged",
                command="korva check --staged",
                blocking=True,
            )
        )
    if not any(h.id == "korva-session-guard" for h in agent_stop):
        agent_stop.append(
            HookEntry(
                id="korva-session-guard",
                command="korva session check --nudge",
                blocking=False,
            )
        )
    return HooksFile(
        git_pre_commit=pre,
        git_post_commit=post,
        agent_post_edit=agent_post,
        agent_stop=agent_stop,
    )

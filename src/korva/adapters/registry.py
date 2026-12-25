"""Coding-agent adapter registry, auto-detection, and local/team sync."""

from __future__ import annotations

from pathlib import Path

from korva.adapters.antigravity import AntigravityAdapter
from korva.adapters.base import AdapterContext, BaseAgentAdapter
from korva.adapters.claude import ClaudeCodeAdapter
from korva.adapters.copilot import CopilotAdapter
from korva.adapters.cursor import CursorAdapter
from korva.adapters.universal import UniversalAdapter

ADAPTERS: dict[str, BaseAgentAdapter] = {
    "universal": UniversalAdapter(),
    "antigravity": AntigravityAdapter(),
    "claude-code": ClaudeCodeAdapter(),
    "cursor": CursorAdapter(),
    "copilot": CopilotAdapter(),
}

AGENT_ALIASES: dict[str, str] = {
    "all": "all",
    "universal": "universal",
    "codex": "universal",
    "gemini": "universal",
    "antigravity": "antigravity",
    "agy": "antigravity",
    "claude": "claude-code",
    "claude-code": "claude-code",
    "cursor": "cursor",
    "copilot": "copilot",
    "github-copilot": "copilot",
}


def normalize_agent_names(names: list[str]) -> list[str]:
    """Normalize aliases, expand `all`, and always include `universal` first."""
    resolved: list[str] = ["universal"]
    for raw in names:
        key = raw.strip().lower()
        if not key:
            continue
        mapped = AGENT_ALIASES.get(key)
        if not mapped:
            valid = ", ".join(sorted(ADAPTERS))
            raise ValueError(f"Unknown coding agent '{raw}'. Valid options: {valid}")
        if mapped == "all":
            for name in ADAPTERS:
                if name not in resolved:
                    resolved.append(name)
        elif mapped not in resolved:
            resolved.append(mapped)
    return resolved


def detect_installed_agents() -> list[str]:
    """Return adapter names auto-detected on the current developer machine."""
    detected: list[str] = ["universal"]
    for name, adapter in ADAPTERS.items():
        if name != "universal" and adapter.detect_installed():
            detected.append(name)
    return detected


def _append_git_info_exclude(repo_root: Path, rel_paths: list[str]) -> None:
    """Hide local-only personal adapter files via `.git/info/exclude`."""
    exclude_file = repo_root / ".git" / "info" / "exclude"
    if not exclude_file.parent.exists():
        return
    existing = (
        exclude_file.read_text(encoding="utf-8").splitlines()
        if exclude_file.exists()
        else []
    )
    existing_set = set(existing)
    added = [p for p in rel_paths if p not in existing_set]
    if added:
        content = "\n".join([*existing, *added]) + "\n"
        exclude_file.write_text(content, encoding="utf-8", newline="\n")


def sync_adapters(
    ctx: AdapterContext,
    *,
    agent_names: list[str] | None = None,
    local_only: bool = False,
) -> dict[str, str]:
    """Compile and write all selected coding-agent adapters; return hash map."""
    selected = (
        normalize_agent_names(agent_names)
        if agent_names is not None
        else normalize_agent_names(ctx.config.agents)
    )
    written: dict[str, str] = {}
    for name in selected:
        adapter = ADAPTERS[name]
        if local_only and name == "universal":
            continue
        written.update(adapter.sync(ctx))

    if local_only and written:
        _append_git_info_exclude(ctx.repo_root, list(written))

    return written

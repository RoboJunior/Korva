"""Claude Code thin adapter (`CLAUDE.md` + optional `.claude/settings.json`)."""

from __future__ import annotations

import hashlib
import json
from shutil import which
from typing import Any

from korva.adapters.base import (
    AdapterContext,
    BaseAgentAdapter,
    write_stamped_file,
)


class ClaudeCodeAdapter(BaseAgentAdapter):
    """Generates `CLAUDE.md` (`@AGENTS.md`) and `.claude/settings.json` hooks."""

    name = "claude-code"
    label = "Claude Code (CLAUDE.md + .claude/settings.json)"

    def detect_installed(self) -> bool:
        return which("claude") is not None

    def sync(self, ctx: AdapterContext) -> dict[str, str]:
        written: dict[str, str] = {}
        claude_md = ctx.repo_root / "CLAUDE.md"
        written["CLAUDE.md"] = write_stamped_file(claude_md, "@AGENTS.md\n")

        if ctx.status == "ACTIVE" and (
            ctx.hooks.agent_post_edit or ctx.hooks.agent_stop
        ):
            settings_rel = ".claude/settings.json"
            settings_path = ctx.repo_root / settings_rel
            settings_path.parent.mkdir(parents=True, exist_ok=True)
            existing: dict[str, Any] = {}
            if settings_path.exists():
                try:
                    existing = json.loads(settings_path.read_text(encoding="utf-8"))
                except json.JSONDecodeError:
                    existing = {}

            hooks_obj: dict[str, Any] = dict(existing.get("hooks", {}))
            if ctx.hooks.agent_post_edit:
                hooks_obj["PostToolUse"] = [
                    {
                        "matcher": "Edit|Write",
                        "hooks": [
                            {"type": "command", "command": h.command}
                            for h in ctx.hooks.agent_post_edit
                        ],
                    }
                ]
            if ctx.hooks.agent_stop:
                hooks_obj["Stop"] = [
                    {
                        "hooks": [
                            {"type": "command", "command": h.command}
                            for h in ctx.hooks.agent_stop
                        ]
                    }
                ]
            existing["hooks"] = hooks_obj
            rendered = json.dumps(existing, indent=2) + "\n"
            settings_path.write_text(rendered, encoding="utf-8", newline="\n")
            written[settings_rel] = hashlib.sha256(
                rendered.encode("utf-8")
            ).hexdigest()[:16]

        return written

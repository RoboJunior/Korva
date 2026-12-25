"""GitHub Copilot adapter (`.github/copilot-instructions.md`)."""

from __future__ import annotations

from kova.adapters.base import (
    AdapterContext,
    BaseAgentAdapter,
    write_stamped_file,
)


class CopilotAdapter(BaseAgentAdapter):
    """Generates `.github/copilot-instructions.md` with inline graph-first rules."""

    name = "copilot"
    label = "GitHub Copilot (.github/copilot-instructions.md)"

    def detect_installed(self) -> bool:
        return False

    def sync(self, ctx: AdapterContext) -> dict[str, str]:
        if ctx.status == "PENDING_ONBOARDING":
            body = (
                "# KOVA Onboarding Pending\n\n"
                "Read `.kova/ONBOARD.md` (on-demand) BEFORE writing "
                "code or staging configs. Never run `kova approve` without "
                "explicit user confirmation.\n"
            )
        else:
            body = (
                "# KOVA Graph-First Rules\n\n"
                "Follow `AGENTS.md`: use `kova graph brief --json` (overview) or "
                "`kova context` / `kova graph search` (targeted) instead of "
                "`grep`/`glob`/full reads. Read `.kova/GRAPH_GUIDE.md` "
                "only on-demand.\n"
            )
        rel_path = ".github/copilot-instructions.md"
        digest = write_stamped_file(ctx.repo_root / rel_path, body)
        return {rel_path: digest}

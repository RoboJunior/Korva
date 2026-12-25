"""GitHub Copilot adapter (`.github/copilot-instructions.md`)."""

from __future__ import annotations

from korva.adapters.base import (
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
                "# KORVA Onboarding Pending\n\n"
                "Read `.korva/ONBOARD.md` (on-demand) BEFORE writing "
                "code or staging configs. Never run `korva approve` without "
                "explicit user confirmation.\n"
            )
        else:
            body = (
                "# KORVA Graph-First Rules\n\n"
                "Follow `AGENTS.md`: use `korva graph brief --json` (overview) or "
                "`korva context` / `korva graph search` (targeted) instead of "
                "`grep`/`glob`/full reads. Read `.korva/GRAPH_GUIDE.md` "
                "only on-demand.\n"
            )
        rel_path = ".github/copilot-instructions.md"
        digest = write_stamped_file(ctx.repo_root / rel_path, body)
        return {rel_path: digest}

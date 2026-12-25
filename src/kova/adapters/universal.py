"""Canonical universal `AGENTS.md` 2-state compiler."""

from __future__ import annotations

from kova.adapters.base import (
    AdapterContext,
    BaseAgentAdapter,
    write_stamped_file,
)


def _render_pending_body(ctx: AdapterContext) -> str:
    lines = [
        "# [KOVA: ONBOARDING REQUIRED]",
        "",
        f"Repository `{ctx.config.project_name}` is awaiting onboarding approval.",
        "**BEFORE writing code or staging configs**, read "
        "`.kova/ONBOARD.md` (on-demand) and follow it:",
        "1. Run `kova graph brief --json` once if code/docs exist.",
        "2. Interview the developer on desired guidelines/policies AND "
        "proactively suggest concrete additions with rationale.",
        "3. Draft `.local/staging/` only after their answers, validate via "
        "`kova validate --staging --json`, and show `kova review --summary` in chat.",
        "4. Run `kova approve` **ONLY** after explicit user confirmation.",
    ]
    return "\n".join(lines) + "\n"


def _render_active_body(ctx: AdapterContext) -> str:
    if ctx.policies.rules:
        pol_tags = ", ".join(
            f"`{r.id}`{' [LOCKED]' if r.locked else ''}" for r in ctx.policies.rules
        )
        policy_line = (
            f"- **Policies ({len(ctx.policies.rules)}):** {pol_tags} "
            "load relevant rules via `kova context --files <paths>` & enforce "
            "via `kova check --staged --json`."
        )
    else:
        policy_line = "- **Policies:** none configured yet."

    if ctx.architecture.rules:
        arch_tags = "; ".join(
            f"`{r.id}` (`{r.from_glob}` !-> `{r.forbid_import_glob}`)"
            for r in ctx.architecture.rules
        )
        arch_line = f"- **AST Boundaries ({len(ctx.architecture.rules)}):** {arch_tags}"
    else:
        arch_line = "- **AST Boundaries:** none configured yet."

    std = ctx.standards
    tool_parts = [
        f"lang={','.join(std.languages) or 'any'}",
        f"lint={','.join(std.linters) or 'none'}",
        f"fmt={','.join(std.formatters) or 'none'}",
        f"types={','.join(std.type_checkers) or 'none'}",
        f"tests={','.join(std.test_runners) or 'none'}",
        f"commits={std.commit_format}",
    ]
    lines = [
        f"# KOVA Active Workspace Rules (`{ctx.config.project_name}`)",
        "",
        "## 1. Graph-First Navigation (MANDATORY)",
        "Never start with `ls`, `dir`, `find`, `glob`, `grep`, or full-file reads.",
        "- **Broad overview** (*explain project / architecture*): run **ONE** call: "
        "`kova graph brief --json`.",
        "- **Targeted work** (batch IDs with commas): "
        f'`kova context "<task>" --files <paths> '
        f"--max-tokens {ctx.config.context_max_tokens} --json`, "
        '`kova graph search "<q>" --json`, '
        "`kova graph inspect <id1,id2> --depth 2 --json`, "
        "`kova graph slice <id1,id2> --with-types --json`, "
        "`kova graph impact <id> --depth 3 --json`.",
        "",
        "## 2. On-Demand Governance & Standards Index",
        policy_line,
        arch_line,
        f"- **Tooling:** `{' | '.join(tool_parts)}`",
    ]
    if std.guidelines:
        compact_guides = "; ".join(g.rstrip(".") for g in std.guidelines[:4])
        extra = (
            f" (+{len(std.guidelines) - 4} more in `.kova/standards.yaml`)"
            if len(std.guidelines) > 4
            else ""
        )
        lines.append(f"- **Guidelines:** {compact_guides}{extra}")

    lines.extend(
        [
            "",
            "## 3. Session Learning & Guardrails (On-Demand Playbook)",
            "- Before finishing meaningful edits: run `kova check --staged --json`, "
            "`kova graph refresh --quiet`, and save causal learnings in ONE call "
            "via `kova session save --data @file.json`.",
            "- Read `.kova/GRAPH_GUIDE.md` **only on-demand** when "
            "you need batch enrichment (`enrich-batch`) or causal memory "
            "linking (`memory link-batch`) syntax.",
            "- **NEVER** run `kova approve` or `kova promote` without explicit "
            "developer confirmation.",
        ]
    )
    return "\n".join(lines) + "\n"


class UniversalAdapter(BaseAgentAdapter):
    """Generates the canonical root `AGENTS.md` file (Codex, Gemini CLI, OpenCode)."""

    name = "universal"
    label = "Universal (AGENTS.md Codex, Gemini CLI, OpenCode)"

    def detect_installed(self) -> bool:
        return True

    def sync(self, ctx: AdapterContext) -> dict[str, str]:
        body = (
            _render_pending_body(ctx)
            if ctx.status == "PENDING_ONBOARDING"
            else _render_active_body(ctx)
        )
        target = ctx.repo_root / "AGENTS.md"
        digest = write_stamped_file(target, body)
        return {"AGENTS.md": digest}

"""Render `.korva/ONBOARD.md` and `.korva/GRAPH_GUIDE.md`."""

from __future__ import annotations

from typing import Any

from korva.core.models import FactoryConfig, PoliciesFile
from korva.onboarding.detector import DetectedStack


def render_graph_guide_md() -> str:
    """Return the detailed Agent Graph Navigation Playbook (`GRAPH_GUIDE.md`)."""
    lines = [
        "# KORVA Agent Graph Navigation Playbook",
        "",
        "> Navigate this codebase using the local Knowledge Graph (`korva graph ...`) "
        "instead of blind `glob`, `grep`, or full-file reads (~85-90% fewer tokens).",
        "",
        "## The 5 Golden Laws of Graph Navigation",
        "1. **One-shot broad questions:** For *explain this project / overview / "
        "architecture*, run **ONE call**: `korva graph brief --json`. Do NOT chain "
        "8 separate inspect/search/read calls after it.",
        "2. **Search before `grep`:** For targeted questions, run `korva graph search "
        '"<concept>" --json` first (searches code, tags, docs, and flows).',
        "3. **Batch inspections:** Run `korva graph inspect <id1,id2> --depth 2 "
        "--json` to inspect multiple related symbols in a single call.",
        "4. **Batch surgical slices:** Use `korva graph slice <id1,id2> --with-types "
        "--json` to read ONLY exact symbol lines + schemas instead of whole files.",
        "5. **Check blast radius first:** Run `korva graph impact <id> --depth 3 "
        "--json` before refactoring any shared class, model, endpoint, or function.",
        "",
        "## Quick Decision Matrix",
        "| Goal | Command |",
        "| :--- | :--- |",
        "| **One-shot** full project explanation | `korva graph brief --json` |",
        "| Lightweight repo skeleton | `korva graph map --json` |",
        '| Find specific feature, symbol, or doc | `korva graph search "<q>" --json` |',
        "| Inspect 1+ symbols (comma-separated) | `korva graph inspect a,b --json` |",
        "| Slice 1+ symbols + schemas | `korva graph slice a,b --with-types` |",
        "| Blast radius & impacted tests | `korva graph impact <id> --depth 3` |",
        '| Pre-task context pack | `korva context "<task>" --files a.py --json` |',
        "| Business flows | `korva graph flow list` / `korva graph flow show <id>` |",
        "",
        "## When to Fall Back to `grep` / `read_file`",
        "Use `grep`/`read_file` for exact UI copy, log strings, CSS classes, "
        "non-code configs (`Dockerfile`, CI YAML), or short files (< 80 lines).",
        "",
        '## Graph Enrichment Protocol ("Leave the Graph Smarter")',
        "- After editing code, run `korva graph refresh --quiet`.",
        "- **ONE-SHOT Batch Enrich + Link + Flows (PREFERRED):** Submit all "
        "enrichments, runtime links, and business flows in ONE call instead of "
        "running commands one by one:",
        "  `korva graph enrich-batch --data @.korva/.local/enrich.json` "
        "(or `--data -` via stdin) with keys `enrichments`, `links`, `flows`.",
        "- Single-item commands are still available for quick one-offs: "
        "`korva graph enrich`, `korva graph link`, "
        "`korva graph flow add --step 'id|note'`.",
        "",
        "## Growing the Causal Memory Graph Over Time",
        "- Save features, decisions, pitfalls, and preferences together via ONE "
        "`korva session save --data @session.json` call.",
        "- Always link **WHY** things exist: set `affected_nodes` (code/modules), "
        "`related_flows` (on features), `motivated_by` (`pit:...` or `feat:...` "
        "that triggered a decision/preference), `prevented_by` (`dec:...` or "
        "`pol:...` preventing a pitfall), and `enforced_by` (`pol:...` or "
        "`pref:...`). Re-saving an existing ID merges new links and increments "
        "its reinforcement count automatically.",
        "- Connect older memories in ONE shot with `korva memory link-batch "
        "--data @links.json` (or repeatable `--link 'src|dst|MOTIVATED_BY'`), "
        "or single-item `korva memory link <src> <dst> --relation "
        "AFFECTS|MOTIVATED_BY|ENFORCED_BY|PREVENTED_BY`.",
    ]
    return "\n".join(lines) + "\n"


def render_onboard_md(
    *,
    config: FactoryConfig,
    stack: DetectedStack,
    policies: PoliciesFile,
    graph_stats: dict[str, Any],
    doc_sections: list[dict[str, Any]],
) -> str:
    """Render a consultative Brownfield or Greenfield onboarding runbook."""
    has_docs = len(doc_sections) > 0
    locked_rules = [r for r in policies.rules if r.locked]
    locked_block = (
        "\n".join(
            f"  - `{r.id}` ({r.severity}, {r.enforcement}): {r.title}"
            for r in locked_rules
        )
        if locked_rules
        else "  - None"
    )
    docs_block = (
        "\n".join(
            f"- `{d['file_path']}` **{d['name']}** (~{d.get('token_estimate', 0)} tok)"
            for d in doc_sections[:20]
        )
        if has_docs
        else (
            "- **NO SOURCE DOCS PROVIDED** You MUST interview the developer "
            "conversationally to gather all guidelines, policies, architecture "
            "rules, and standards BEFORE drafting `.local/staging/`."
        )
    )

    org_line = (
        f"`{config.org.repo}` (ref: `{config.org.ref}`)"
        if config.org
        else "None (standalone project)"
    )

    consultative_block = [
        "## 4. Consultative Onboarding Conversation (MANDATORY BEFORE DRAFTING)",
        (
            "**Source Docs Status:** `NONE PROVIDED` Do NOT guess or silently "
            "write staging YAML yet! Start an interactive, friendly conversation "
            "with the developer FIRST."
            if not has_docs
            else (
                "**Source Docs Status:** `INGESTED` Read the docs first, "
                "summarize what you extracted, then hold a short conversation "
                "to fill any gaps and confirm additions."
            )
        ),
        "",
        "### Topics to Discuss Conversationally With the Developer",
        "Cover these areas naturally (grouped concisely so it feels like a "
        "tech-lead kickoff, not a rigid form):",
        "1. **Coding Guidelines & Style:** Formatting/linting rules (PEP 8 / "
        "Ruff / ESLint / Prettier), strict typing (`mypy`/`tsc`), naming, "
        "error-handling patterns, logging format, and commit conventions.",
        "2. **Policies & Compliance:** Security expectations (secret scanning, "
        "auth rules, PII/GDPR/SOC2/HIPAA/PCI, banned libraries, license rules).",
        "3. **Architecture & Layer Boundaries:** Target folder layout and "
        "strict AST import rules (e.g., `domain/` must not import `infra/`, "
        "`api/` must call `services/` not DB repos directly).",
        "4. **Testing, Hooks & Custom Skills:** Test coverage bar, what checks "
        "should block `pre-commit` vs CI, and any repeatable code-based skills.",
        "",
        "### Proactive Principal-Engineer Recommendations (REQUIRED)",
        "Do **NOT** just ask blank open-ended questions! For this project's "
        "stack and goals, **proactively suggest 3-6 concrete additions** and "
        "briefly explain **why each one helps** in this exact scenario. Example:",
        '- *"Since this uses Python + FastAPI, I recommend adding an AST rule '
        "blocking `api/` from importing `repositories/` directly this keeps "
        'business logic testable and prevents route bloat."*',
        '- *"Adding `no-hardcoded-secrets` on `pre-commit` prevents accidental '
        'API key leaks before code ever leaves your laptop."*',
        '- *"Enabling `ruff` + `mypy --strict` catches formatting drift and '
        'type bugs across multiple coding agents automatically."*',
        "Ask the developer which suggestions they want to keep, modify, or skip, "
        "and what extra guidelines of their own they want added.",
    ]

    if stack.mode == "brownfield":
        steps = [
            "1. **Inspect Existing Codebase (One-Shot):** Run `korva graph brief "
            "--json` once to understand the repo's stack, layers, endpoints, "
            "hubs, and any ingested docs.",
            "2. **Hold the Onboarding Conversation & Propose Recommendations:** "
            "Wait for the developer's input on guidelines, policies, boundaries, "
            "standards, and your proactive suggestions (Section 4) BEFORE "
            "drafting configs.",
            "3. **One-Shot Hub Enrichment, Links & Flows:** After aligning "
            "with the developer, run `korva graph enrich-queue --top 15 --json`, "
            "inspect the top hubs, and submit ALL node enrichments, implicit "
            "async/HTTP links, and 1-3 core business flows in **ONE single call** "
            "via `korva graph enrich-batch --data @enrich.json` (do NOT call "
            "`enrich`/`link`/`flow add` one by one!).",
            "4. **Write Executable Policy Scripts & Staged Configs:** For every "
            "enforceable compliance/coding rule agreed upon, create a tested "
            "Python policy script via `korva policy add <id> --title '...' "
            "--staging` (implementing `check(files, repo_root)` in "
            "`.local/staging/policies/check_<id>.py` + pass/fail tests in "
            "`test_check_<id>.py`). Also update `standards.yaml`, "
            "`architecture.yaml`, and `hooks.yaml` while preserving all "
            "locked org rules/scripts.",
            "5. **Validate Strictly:** Run `korva validate --staging --json` and "
            "fix any schema or org-lock errors until exit code 0.",
            "6. **Present Approval Summary In-Chat:** Run `korva review --summary`, "
            "show the full summary in chat, and ask for explicit approval.",
            "7. **Activate After Explicit Confirmation:** Only once the "
            "developer confirms in chat, run `korva approve`.",
        ]
    else:
        steps = [
            "1. **Review Any Ingested Specs/PRDs:** If docs exist, run "
            '`korva graph search "<topic>" --kind doc_section --json`.',
            "2. **Hold the Day-0 Onboarding Conversation & Propose Inputs:** "
            "Using the developer's opening message (and honoring locked Org "
            "rules), ask about their desired guidelines, stack, architecture "
            "boundaries, compliance, and testing bar AND proactively suggest "
            "tailored best-practice rules explaining *why* each helps (Section 4). "
            "Wait for their response BEFORE drafting staging files.",
            "3. **Write Day-0 Executable Policy Scripts & Configs:** For every "
            "enforceable compliance/coding rule agreed upon, create a tested "
            "Python policy script via `korva policy add <id> --title '...' "
            "--staging` (with `check_<id>.py` + pass/fail `test_check_<id>.py`). "
            "Also update `standards.yaml`, `architecture.yaml`, and `hooks.yaml`.",
            "4. **Validate Strictly:** Run `korva validate --staging --json` until "
            "exit code 0.",
            "5. **Present Approval Summary In-Chat:** Run `korva review --summary`, "
            "display the Day-0 blueprint in chat, and ask the developer to "
            "approve.",
            "6. **Activate After Explicit Confirmation:** Once the developer "
            "confirms in chat, run `korva approve` then start scaffolding and "
            "building the project under the active rules.",
        ]

    tooling = (
        f"linters=`{', '.join(stack.linters) or 'none'}`, "
        f"formatters=`{', '.join(stack.formatters) or 'none'}`, "
        f"types=`{', '.join(stack.type_checkers) or 'none'}`, "
        f"tests=`{', '.join(stack.test_runners) or 'none'}`"
    )
    nodes_total = graph_stats.get("nodes_total", 0)
    edges_total = graph_stats.get("edges_total", 0)

    lines = [
        "# KORVA Project Onboarding Runbook",
        "> Temporary file generated by `korva init`. Deleted automatically by "
        "`korva approve`.",
        "",
        "## 1. Verified Repository Snapshot",
        f"- **Project:** `{config.project_name}`",
        f"- **Mode:** `{stack.mode}` ({stack.code_file_count} source files indexed)",
        f"- **Source Docs Provided:** `{'yes' if has_docs else 'no'}`",
        f"- **Enabled Coding Agents:** `{', '.join(config.agents)}`",
        f"- **Org Baseline:** {org_line}",
        f"- **Detected Languages:** `{', '.join(stack.languages) or 'none yet'}`",
        f"- **Detected Frameworks:** `{', '.join(stack.frameworks) or 'none yet'}`",
        f"- **Detected Tooling:** {tooling}",
        f"- **Knowledge Graph:** {nodes_total} nodes, {edges_total} edges",
        "",
        "## 2. Locked Organization Policies (DO NOT WEAKEN OR REMOVE)",
        locked_block,
        "",
        "## 3. Ingested Documentation Sections",
        docs_block,
        "",
        *consultative_block,
        "",
        "## 5. Step-by-Step Onboarding Playbook",
        *steps,
        "",
        "## 6. Strict Guardrails",
        "- **NEVER silently skip the onboarding conversation** especially when "
        "no source docs were provided. Always ask the developer and offer "
        "helpful, concrete recommendations with rationale first.",
        "- **NEVER run `korva approve` without explicit confirmation in chat.**",
        "- Keep guidelines concise and pair rules with deterministic tools or "
        "AST boundary checks whenever possible.",
    ]
    return "\n".join(lines) + "\n"

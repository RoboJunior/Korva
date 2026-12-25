<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/RoboJunior/Kova/main/assets/brand/kova-lockup-horizontal-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/RoboJunior/Kova/main/assets/brand/kova-lockup-horizontal.svg" />
    <img alt="KOVA Engineering Intelligence for AI Coding Agents" src="https://raw.githubusercontent.com/RoboJunior/Kova/main/assets/brand/kova-lockup-horizontal.svg" width="240" />
  </picture>
</p>

<p align="center">
  <strong>Local knowledge graph, causal memory, and deterministic guardrails for AI coding agents.</strong><br/>
  100% local · Zero API keys · Zero background servers · Works with Antigravity, Claude Code, Cursor, Codex &amp; Copilot.
</p>

---

## Why KOVA?

When a team uses AI coding agents across a real codebase, three problems hit immediately:

1. **Agents waste tokens guessing:** They run `ls`, `glob`, `grep`, and read entire files just to trace how a function is connected.
2. **Every agent writes code differently:** Prose rules in random markdown files drift out of sync or get ignored.
3. **Engineering decisions get lost:** Git tells you *what* lines changed, not *why* a trade-off was made, what alternatives were rejected, or what pitfall caused it.

**KOVA fixes all three locally on your machine:**
- Indexes your code (Python, TypeScript, JavaScript via **Tree-sitter AST**) and docs (`.md`, `.txt`, `.rst`, `.pdf`, `.docx`) into a fast local **SQLite + FTS5 Knowledge Graph** (`.kova/.local/graph.db`).
- Gives every coding agent **one-shot project briefs** and **surgical, token-budgeted context** (~85–90% fewer exploration tokens).
- Enforces team rules **deterministically** via AST import boundaries, secret scanning, and tested **Policy-as-Python** scripts (`kova check`).
- Grows a **causal memory graph** over time (`pitfall → decision → policy/preference → code`) committed cleanly in Git alongside your code.
- Generates a standalone offline **Interactive Architecture Studio** (`kova visualize graph`) zero servers, zero open ports.

```text
Your Repo (Code + Docs + Git)
         │
         ▼  Tree-sitter AST + Doc Indexer + Policy Scripts
   .kova/.local/graph.db  ◄──►  .kova/memory/*.jsonl (Git-tracked)
         │
         ├──► Lean on-demand adapters (AGENTS.md, Antigravity, Claude, Cursor, Copilot)
         ├──► Deterministic guardrails (`kova check --staged` / SARIF CI)
         └──► Standalone offline visual studio (`kova visualize graph`)
```

---

## Install

Requires **Python 3.11+**.

```bash
# Recommended: install globally with uv
uv tool install "kova[docs]"

# Or with pip / pipx
pip install "kova[docs]"
```

*(Omit `[docs]` if you don't need PDF/DOCX document parsing.)*

Verify installation:

```bash
kova version
```

---

## Quick Start

### 1. On an Existing Project

```bash
cd /path/to/your-project

# Step 1: Initialize KOVA (asks which coding agents you use, indexes AST + docs)
kova init

# Optional: pull locked company/team standards & ingest docs
# kova init --org git@company.com:eng/standards.git --docs ./docs

# Step 2: Open the interactive Architecture Studio in your browser
kova visualize graph
```

**What happens next (no copy-pasting required):**
1. Open your coding agent (**Antigravity, Claude Code, Cursor, Codex, or Copilot**) and say *"Onboard this project"*.
2. Your agent automatically reads `.kova/ONBOARD.md`, interviews you on the guidelines/policies you want (and proactively suggests stack-specific safeguards), drafts configs into `.kova/.local/staging/`, and validates them with `kova validate --staging`.
3. Review the summary in chat and reply **"approve"** → your agent runs `kova approve`, activating `.kova/`, switching agent rules to `ACTIVE`, and installing Git hooks.

---

### 2. On a Brand-New Project (Greenfield)

```bash
mkdir my-new-service && cd my-new-service
git init

# KOVA detects 0 source files and starts Day-0 consultative onboarding
kova init --docs ./docs
```

Open your coding agent to align on stack, folder boundaries, and policies before writing the first line of code.

---

### 3. Teammate Cloning an Already-Configured Repo

```bash
git clone <repo-url> && cd <repo>

# Builds local graph.db, hydrates team memory & enrichments, and installs Git hooks
kova setup

# Optional: add your own coding agent locally without modifying tracked Git files
kova setup --agent cursor --local
```

---

## Everyday Commands

### Explore & Retrieve Context (Used by You & Your Coding Agents)

```bash
# One-shot full architecture dossier (stack, layers, endpoints, hubs, recent evolution)
kova graph brief --json

# Pre-task context pack scoped strictly to the files you're about to edit
kova context "payment retries" --files src/billing/retry.py --json

# Search symbols, docs, flows, and past decisions/pitfalls
kova graph search "authentication" --json

# Inspect connections (supports comma-separated batch IDs)
kova graph inspect "GraphStore,FactoryPaths" --depth 2 --json

# Read only exact function lines + referenced types (no whole-file reads)
kova graph slice "GraphStore.resolve_identifier" --with-types --json

# Upstream blast radius & impacted tests before refactoring
kova graph impact "FactoryPaths" --depth 3 --json

# Refresh graph after pulling or editing code
kova graph refresh
```

### Enforce Policies & Architecture Boundaries

```bash
# Scaffold an executable Policy-as-Python rule + mandatory pass/fail unit test
kova policy add forbid-print --title "Use structured logging instead of print()" --applies-to "src/**/*.py"

# Run policy unit tests
kova policy test

# Run all compliance checks (AST boundaries, secrets, policy scripts, adapter drift)
kova check --staged             # Fast pre-commit check
kova check --ci --format sarif  # SARIF 2.1.0 report for GitHub Code Scanning
```

### Grow Causal Engineering Memory Over Time

```bash
# See changed files, AST symbol deltas, touched hubs, and stale enrichments
kova session diff --json

# Save features, trade-off decisions, pitfalls, and preferences in one call
kova session save --data @session.json --json

# Batch-link existing memories to code, policies, flows, or each other
kova memory link-batch \
  --link "dec:zero-llm|pit:latency-spike|MOTIVATED_BY" \
  --link "dec:zero-llm|pol:no-llm-hotpath|ENFORCED_BY" \
  --link "feat:compaction|src/compaction/budget.py|AFFECTS"

# Promote a reusable lesson or skill to your personal cross-repo library (~/.kova/)
kova promote <id> --scope universal
```

### Visualize Your Architecture Offline

```bash
# Generates a standalone offline HTML studio (.kova/.local/graph.html)
kova visualize graph --refresh
```

Features **C4 zoom levels (`L1` / `L2` / `L3`)**, dedicated **`FLOW` / `MEMORY` / `GOVERNANCE`** lanes, **3 layout engines** (Swimlanes, ELK.js Orthogonal DAG, D3 Force), **Blast Radius** hop highlighting, **Shortest-Path Tracer (`A → B`)**, **3-Column Ego View**, **Cycle & Hotspot detection**, **`Ctrl+K` Command Palette**, and **PNG / SVG export**.

---

## What Gets Committed to Git vs. Local-Only

| Path | Git-Tracked? | Purpose |
| :--- | :---: | :--- |
| `.kova/config.yaml`, `standards.yaml`, `architecture.yaml`, `hooks.yaml` | Yes | Shared project rules, AST boundaries & tooling config |
| `.kova/policies/check_*.py` & `test_check_*.py` | Yes | Tested, deterministic Python compliance scripts |
| `.kova/memory/*.jsonl` | Yes | Team enrichments, business flows, features, decisions, pitfalls & preferences |
| `.kova/skills/` | Yes | Sandboxed, reusable project automation scripts |
| `AGENTS.md`, `.agents/rules/kova.md`, `CLAUDE.md`, `.cursor/rules/kova.mdc` | Yes *(or `--local`)* | Ultra-lean (~180 tok) on-demand agent pointers |
| `.kova/.local/` (`graph.db`, `graph.html`, `sessions/`, `staging/`) | **No (gitignored)** | Machine-local SQLite cache, visual studio HTML & raw session logs |

---

## FAQ

- **Does KOVA need an OpenAI/Anthropic/Gemini API key?**
  No. KOVA is 100% deterministic local Python. Your existing coding agent provides all semantic reasoning by calling `kova` CLI commands.
- **Does KOVA run a background server or MCP daemon?**
  No. Every command finishes and exits immediately; even the interactive visualizer is a single offline HTML file.
- **Does KOVA replace Git or GitHub?**
  No. Git/GitHub remains your source of truth for version control, branches, and PR reviews. KOVA adds the queryable AST graph, causal memory, and deterministic guardrails on top of Git.

For deep walkthroughs including custom policy scripts, CI/CD SARIF integration, reusable skills, and visualizer metrics, see the **[Developer Guide](https://github.com/RoboJunior/Kova/blob/main/docs/DEVELOPER_GUIDE.md)**.

---

## Development

```bash
uv venv
uv pip install -e ".[dev,docs]"

ruff check src tests
ruff format --check src tests
mypy src
pytest -v
```

## License

MIT see [LICENSE](LICENSE).

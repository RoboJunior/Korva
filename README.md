<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/brand/korva-lockup-horizontal-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/brand/korva-lockup-horizontal.svg" />
    <img alt="KORVA Engineering Intelligence for AI Coding Agents" src="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/brand/korva-lockup-horizontal.svg" width="240" />
  </picture>
</p>

<p align="center">
  <strong>Local knowledge graph, causal memory, and deterministic guardrails for AI coding agents.</strong><br/>
  100% local · Zero API keys · Zero background servers · Works with Antigravity, Claude Code, Cursor, Codex &amp; Copilot.
</p>

---

## See KORVA in Action

### 1. Surgical Agent Context & Deterministic Guardrails (`~88% Fewer Tokens`)
Instead of letting AI agents burn context windows on blind `grep`, `glob`, and full-file reads, `korva context --files` returns only the relevant policies, past pitfalls, decisions, and code symbols in one shot, while `korva check --staged` enforces AST boundaries and tested Python policy scripts deterministically.

<p align="center">
  <img alt="KORVA CLI Context Pack and Token Savings" src="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/media/korva-cli-workflow.png" width="820" />
</p>

### 2. Offline Interactive Architecture Studio (`korva visualize graph`)
Generate a standalone offline HTML architecture studio mapping `API`, `SERVICE`, `CORE`, `FLOW`, `MEMORY`, and `GOVERNANCE` swimlanes with zero background servers or open ports.

<p align="center">
  <img alt="KORVA Architecture Studio L1 Swimlanes" src="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/media/korva-studio-architecture.png" width="820" />
</p>

### 3. Instant Multi-Hop Blast Radius Before Refactoring
Spot every impacted endpoint, module, business flow, test, and policy before your agent touches a shared core hub.

<p align="center">
  <img alt="KORVA Multi-Hop Blast Radius Analysis" src="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/media/korva-blast-radius.png" width="820" />
</p>

### 4. Evolving Causal Engineering Memory (`Pitfall → Decision → Policy → Code`)
Git records *what* lines changed; KORVA records *why*. Link pitfalls, architectural decisions, rejected alternatives, preferences, and enforcing Python policy scripts directly to code so future agent sessions learn from past lessons.

<p align="center">
  <img alt="KORVA Causal Memory Graph and Inspector" src="https://raw.githubusercontent.com/RoboJunior/Korva/main/assets/media/korva-causal-memory.png" width="820" />
</p>

---

## Why KORVA?

When a team uses AI coding agents across a real codebase, three problems hit immediately:

1. **Agents waste tokens guessing:** They run `ls`, `glob`, `grep`, and read entire files just to trace how a function is connected.
2. **Every agent writes code differently:** Prose rules in random markdown files drift out of sync or get ignored.
3. **Engineering decisions get lost:** Git tells you *what* lines changed, not *why* a trade-off was made, what alternatives were rejected, or what pitfall caused it.

**KORVA fixes all three locally on your machine:**
- Indexes your code (Python, TypeScript, JavaScript via **Tree-sitter AST**) and docs (`.md`, `.txt`, `.rst`, `.pdf`, `.docx`) into a fast local **SQLite + FTS5 Knowledge Graph** (`.korva/.local/graph.db`).
- Gives every coding agent **one-shot project briefs** and **surgical, token-budgeted context** (~85–90% fewer exploration tokens).
- Enforces team rules **deterministically** via AST import boundaries, secret scanning, and tested **Policy-as-Python** scripts (`korva check`).
- Grows a **causal memory graph** over time (`pitfall → decision → policy/preference → code`) committed cleanly in Git alongside your code.
- Generates a standalone offline **Interactive Architecture Studio** (`korva visualize graph`) zero servers, zero open ports.

```text
Your Repo (Code + Docs + Git)
         │
         ▼  Tree-sitter AST + Doc Indexer + Policy Scripts
   .korva/.local/graph.db  ◄──►  .korva/memory/*.jsonl (Git-tracked)
         │
         ├──► Lean on-demand adapters (AGENTS.md, Antigravity, Claude, Cursor, Copilot)
         ├──► Deterministic guardrails (`korva check --staged` / SARIF CI)
         └──► Standalone offline visual studio (`korva visualize graph`)
```

---

## Install

Requires **Python 3.11+**.

```bash
# Recommended: install globally with uv
uv tool install "korva[docs]"

# Or with pip / pipx
pip install "korva[docs]"
```

*(Omit `[docs]` if you don't need PDF/DOCX document parsing.)*

Verify installation:

```bash
korva version
```

---

## Quick Start

### 1. On an Existing Project

```bash
cd /path/to/your-project

# Step 1: Initialize KORVA (asks which coding agents you use, indexes AST + docs)
korva init

# Optional: pull locked company/team standards & ingest docs
# korva init --org git@company.com:eng/standards.git --docs ./docs

# Step 2: Open the interactive Architecture Studio in your browser
korva visualize graph
```

**What happens next (no copy-pasting required):**
1. Open your coding agent (**Antigravity, Claude Code, Cursor, Codex, or Copilot**) and say *"Onboard this project"*.
2. Your agent automatically reads `.korva/ONBOARD.md`, interviews you on the guidelines/policies you want (and proactively suggests stack-specific safeguards), drafts configs into `.korva/.local/staging/`, and validates them with `korva validate --staging`.
3. Review the summary in chat and reply **"approve"** → your agent runs `korva approve`, activating `.korva/`, switching agent rules to `ACTIVE`, and installing Git hooks.

---

### 2. On a Brand-New Project (Greenfield)

```bash
mkdir my-new-service && cd my-new-service
git init

# KORVA detects 0 source files and starts Day-0 consultative onboarding
korva init --docs ./docs
```

Open your coding agent to align on stack, folder boundaries, and policies before writing the first line of code.

---

### 3. Teammate Cloning an Already-Configured Repo

```bash
git clone <repo-url> && cd <repo>

# Builds local graph.db, hydrates team memory & enrichments, and installs Git hooks
korva setup

# Optional: add your own coding agent locally without modifying tracked Git files
korva setup --agent cursor --local
```

---

## Everyday Commands

### Explore & Retrieve Context (Used by You & Your Coding Agents)

```bash
# One-shot full architecture dossier (stack, layers, endpoints, hubs, recent evolution)
korva graph brief --json

# Pre-task context pack scoped strictly to the files you're about to edit
korva context "payment retries" --files src/billing/retry.py --json

# Search symbols, docs, flows, and past decisions/pitfalls
korva graph search "authentication" --json

# Inspect connections (supports comma-separated batch IDs)
korva graph inspect "GraphStore,FactoryPaths" --depth 2 --json

# Read only exact function lines + referenced types (no whole-file reads)
korva graph slice "GraphStore.resolve_identifier" --with-types --json

# Upstream blast radius & impacted tests before refactoring
korva graph impact "FactoryPaths" --depth 3 --json

# Refresh graph after pulling or editing code
korva graph refresh
```

### Enforce Policies & Architecture Boundaries

```bash
# Scaffold an executable Policy-as-Python rule + mandatory pass/fail unit test
korva policy add forbid-print --title "Use structured logging instead of print()" --applies-to "src/**/*.py"

# Run policy unit tests
korva policy test

# Run all compliance checks (AST boundaries, secrets, policy scripts, adapter drift)
korva check --staged             # Fast pre-commit check
korva check --ci --format sarif  # SARIF 2.1.0 report for GitHub Code Scanning
```

### Grow Causal Engineering Memory Over Time

```bash
# See changed files, AST symbol deltas, touched hubs, and stale enrichments
korva session diff --json

# Save features, trade-off decisions, pitfalls, and preferences in one call
korva session save --data @session.json --json

# Batch-link existing memories to code, policies, flows, or each other
korva memory link-batch \
  --link "dec:zero-llm|pit:latency-spike|MOTIVATED_BY" \
  --link "dec:zero-llm|pol:no-llm-hotpath|ENFORCED_BY" \
  --link "feat:compaction|src/compaction/budget.py|AFFECTS"

# Promote a reusable lesson or skill to your personal cross-repo library (~/.korva/)
korva promote <id> --scope universal
```

### Visualize Your Architecture Offline

```bash
# Generates a standalone offline HTML studio (.korva/.local/graph.html)
korva visualize graph --refresh
```

Features **C4 zoom levels (`L1` / `L2` / `L3`)**, dedicated **`FLOW` / `MEMORY` / `GOVERNANCE`** lanes, **3 layout engines** (Swimlanes, ELK.js Orthogonal DAG, D3 Force), **Blast Radius** hop highlighting, **Shortest-Path Tracer (`A → B`)**, **3-Column Ego View**, **Cycle & Hotspot detection**, **`Ctrl+K` Command Palette**, and **PNG / SVG export**.

---

## What Gets Committed to Git vs. Local-Only

| Path | Git-Tracked? | Purpose |
| :--- | :---: | :--- |
| `.korva/config.yaml`, `standards.yaml`, `architecture.yaml`, `hooks.yaml` | Yes | Shared project rules, AST boundaries & tooling config |
| `.korva/policies/check_*.py` & `test_check_*.py` | Yes | Tested, deterministic Python compliance scripts |
| `.korva/memory/*.jsonl` | Yes | Team enrichments, business flows, features, decisions, pitfalls & preferences |
| `.korva/skills/` | Yes | Sandboxed, reusable project automation scripts |
| `AGENTS.md`, `.agents/rules/korva.md`, `CLAUDE.md`, `.cursor/rules/korva.mdc` | Yes *(or `--local`)* | Ultra-lean (~180 tok) on-demand agent pointers |
| `.korva/.local/` (`graph.db`, `graph.html`, `sessions/`, `staging/`) | **No (gitignored)** | Machine-local SQLite cache, visual studio HTML & raw session logs |

---

## FAQ

- **Does KORVA need an OpenAI/Anthropic/Gemini API key?**
  No. KORVA is 100% deterministic local Python. Your existing coding agent provides all semantic reasoning by calling `korva` CLI commands.
- **Does KORVA run a background server or MCP daemon?**
  No. Every command finishes and exits immediately; even the interactive visualizer is a single offline HTML file.
- **Does KORVA replace Git or GitHub?**
  No. Git/GitHub remains your source of truth for version control, branches, and PR reviews. KORVA adds the queryable AST graph, causal memory, and deterministic guardrails on top of Git.

For deep walkthroughs including custom policy scripts, CI/CD SARIF integration, reusable skills, and visualizer metrics, see the **[Developer Guide](https://github.com/RoboJunior/Korva/blob/main/docs/DEVELOPER_GUIDE.md)**.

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

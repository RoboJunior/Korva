# KORVA Developer Guide

This guide explains how to adopt **`korva` (`korva`)** in your own repository, how its files fit into Git, how to explore and visualize your codebase, how to enforce Policy-as-Python guardrails, and how to integrate `korva` into CI/CD.

---

## 1. Installation

KORVA requires **Python 3.11+**.

```bash
# Recommended: install globally as a self-contained CLI tool via uv
uv tool install "korva[docs]"

# Or install with pip
pip install "korva[docs]"

# Confirm installation
korva version
```

> **Tip (Local Contributors):** If you are modifying `korva` itself, install it in editable mode so every edit takes effect globally without reinstalling:
> ```bash
> uv tool install --editable --force ".[docs]"
> ```

---

## 2. How KORVA Organizes Files in Your Repo

When you run `korva init` inside your project, KORVA creates a clean separation between **team-shared files (committed to Git)** and **machine-local caches (gitignored)**:

```text
your-repo/
├── .korva/
│   ├── config.yaml               # Committed: team agents, org baseline, settings
│   ├── GRAPH_GUIDE.md            # Committed: on-demand agent navigation playbook
│   ├── architecture.yaml         # Committed: layer boundaries & AST import rules
│   ├── standards.yaml            # Committed: tooling, linters, formatting & guidelines
│   ├── policies/                 # Committed: executable Policy-as-Python scripts & tests
│   ├── memory/                   # Committed: features, decisions, pitfalls, preferences, flows
│   ├── skills/                   # Committed: reusable verified automation scripts
│   └── .local/                   # GITIGNORED: never committed!
│       ├── graph.db              # Local SQLite + FTS5 AST knowledge graph
│       ├── graph.html            # Generated interactive Architecture Studio HTML
│       ├── staging/              # Pre-approval drafts during onboarding
│       └── sessions/             # Local session change digests
├── AGENTS.md                     # Generated lean index (if universal/Codex selected)
├── CLAUDE.md                     # Generated thin pointer (if Claude Code selected)
├── .agents/rules/korva.md         # Generated thin pointer (if Antigravity selected)
├── .cursor/rules/korva.mdc        # Generated thin pointer (if Cursor selected)
└── .github/copilot-instructions.md  # Generated thin pointer (if Copilot selected)
```

---

## 3. Onboarding an Existing Project

### Step 1: Initialize and Index

```bash
cd /path/to/your-project

# Interactive mode: prompts for coding agents and optional --org standards repo
korva init

# Non-interactive mode: specify agents and documentation directory up front
korva init \
  --agents antigravity,claude-code,cursor \
  --docs ./docs \
  --org git@github.com:your-org/factory-standards.git
```

What happens under the hood:
1. Detects your tech stack (Python / TypeScript / JavaScript, frameworks, test runners).
2. Runs the 2-pass Tree-sitter AST indexer and symbol resolver into `.korva/.local/graph.db`.
3. Ingests documentation files (`.md`, `.txt`, `.rst`, plus `.pdf`/`.docx` when `[docs]` is installed).
4. Generates your selected coding-agent rule files in `PENDING_ONBOARDING` mode.

### Step 2: Complete Guided Onboarding With Your Coding Agent

Open your coding agent and chat naturally (for example: *"Onboard this project"*). Your agent will:
1. Read `korva graph brief --json` and inspect top architectural hubs.
2. Enrich key modules/classes via `korva graph enrich-batch`.
3. Draft architectural import boundaries and governance policies into `.korva/.local/staging/`.
4. Run `korva validate --staging` and present `korva review --summary` in chat.
5. Once you reply **"approve"**, the agent runs `korva approve`, activating rules and installing Git hooks (`pre-commit` runs `korva check --staged`, `post-commit` runs `korva graph refresh --quiet`).

### Step 3: Teammate Setup After `git clone`

Teammates do **not** run `korva init`. They run:

```bash
# Rebuilds local graph.db, hydrates team memory/enrichments, and installs Git hooks
korva setup

# Optional: add a personal coding agent adapter locally without modifying Git
korva setup --agent copilot --local
```

---

## 4. Exploring Your Codebase With the Knowledge Graph

Instead of grepping randomly or feeding entire 800-line files into an LLM, use progressive zoom commands. Every command supports `--json` for scripts and agents.

```bash
# 1. High-level architectural overview (layers, stack, endpoints, top hubs)
korva graph brief --max-tokens 2600 --json

# 2. Layer-by-layer module map
korva graph map --json

# 3. Full-text + symbol search across code, docstrings, and enrichments
korva graph search "payment webhook" --json

# 4. Inspect a symbol's callers, callees, complexity, and metadata
#    (Pass comma-separated IDs or names to inspect multiple nodes in one call)
korva graph inspect "OrderService,InvoiceModel" --depth 2 --json

# 5. Slice exact source lines + referenced type definitions (saves ~85% tokens)
korva graph slice "OrderService.create_order" --with-types --json

# 6. Compute upstream blast radius before refactoring a shared model or helper
korva graph impact "OrderModel" --depth 3 --json

# 7. Assemble a strictly token-budgeted context pack for a task
korva context "fix retry backoff in webhook dispatcher" --max-tokens 1500 --json
```

---

## 5. Interactive Enterprise Knowledge Graph Studio

Generate and open a standalone visual map of your architecture at any time:

```bash
# Refresh AST & docs, rebuild .korva/.local/graph.html, and open in browser
korva visualize graph --refresh

# Export to a custom path without launching a browser (e.g., to share in an RFC or PR)
korva visualize graph --out ./architecture-snapshot.html --no-browser
```

### How to Read & Navigate the Studio

| Feature | How to Use It | Why It Matters |
| :--- | :--- | :--- |
| **C4 Levels (`1`, `2`, `3`)** | Switch between `L1` Architecture, `L2` Components, and `L3` Code (or double-click any module card to drill into its internals). | Prevents hairball overload start at modules, drill into code only where needed. |
| **3 Layout Engines (`L`)** | Switch between **Lanes** (architectural swimlanes), **ELK DAG** (orthogonal topological flow), and **Force** (D3 cluster constellation). | Lanes clarify layering; ELK DAG reveals left-to-right execution hierarchy; Force reveals organic clusters. |
| **Command Palette (`Ctrl+K`)** | Fuzzy-search nodes, filter by facets (`kind:module`, `layer:core`, `complexity:>=8`, `stale:true`), or run quick actions. | Jump to any symbol in a 1,000-node codebase in under 1 second. |
| **Shortest Path (`⚡ Path A→B`)** | Click `Path A→B` (or right-click any node → *Trace Shortest Path From Here…*), then click a target node. | Animates the exact dependency chain connecting any two components. |
| **3-Column Isolated Flow** | Select any card → **Isolate 3-Column Dependency Flow** (or right-click → *Ego*). | Shows **Incoming Callers** (left) → **Selected Node** (center) → **Outgoing Dependencies** (right) with zero crossing lines. |
| **Blast Radius** | Select any card → **Blast Radius** to trigger a 3-hop upstream shockwave (`HOP 1`, `HOP 2`, `HOP 3`). | Immediately see every module, endpoint, and test affected by changing a component. |
| **Health, Hubs & Hotspots** | Click the **Health Ring** (`Insights`), `★ Core Hubs`, `● Cycles`, or `▲ Hotspots` in the top subbar. | Spot circular dependencies, high fan-in pillars, and high-complexity refactoring targets at a glance. |
| **Export (`PNG` / `SVG`)** | Top-right **Export** menu downloads a 2× PNG or clean scalable Vector SVG. | Drop crisp architecture diagrams straight into PRs, Notion, or Confluence. |

### Understanding Health Score, Core Hubs & Hotspots

- **Health Score (`0–100`):** Starts at `100` and deducts for circular module dependencies (Tarjan SCC, up to `-35`), hotspot density across callables (up to `-30`), and stale semantic enrichments (up to `-15`).
- **Core Hubs (`HUB`):** Ranked by non-structural `in_degree` (distinct callers/importers/type-users). High fan-in = highest blast radius.
- **Hotspots (`▲N`):** Functions/methods with Tree-sitter cyclomatic complexity `>= 8` (counting branching constructs like `if`, `elif`, `for`, `while`, `except`, boolean ops, ternaries, and `match`/`case`). Modules surface `hotspot_count` directly in `L1`.

---

## 6. Governance, Policy-as-Python & CI/CD

### Adding an Executable Policy-as-Python Rule

Policies are plain Python scripts stored under `.korva/policies/` with companion pass/fail unit tests.

```bash
# Scaffold a new policy script + test suite
korva policy add no_print_in_src \
  --description "Disallow bare print() calls inside src/ (use structured logger)" \
  --severity error

# Run policy unit tests to verify your rule catches bad code and allows clean code
korva policy test no_print_in_src

# List all active policies (including locked --org company policies)
korva policy list
```

Example policy check script (`.korva/policies/check_no_print_in_src.py`):

```python
"""
POLICY_ID: no_print_in_src
SEVERITY: error
DESCRIPTION: Disallow bare print() calls inside src/; use the structured logger.
"""

from pathlib import Path
import re


def check(repo_root: Path, changed_files: list[str]) -> list[dict[str, object]]:
    """Return a list of violation dicts for any disallowed print() call."""
    violations: list[dict[str, object]] = []
    pattern = re.compile(r"(?<!\.)\bprint\s*\(")

    for rel_path in changed_files:
        # Only inspect Python files inside src/
        if not rel_path.startswith("src/") or not rel_path.endswith(".py"):
            continue
        file_path = repo_root / rel_path
        if not file_path.exists():
            continue
        for line_no, line in enumerate(
            file_path.read_text(encoding="utf-8", errors="ignore").splitlines(),
            start=1,
        ):
            if pattern.search(line) and not line.lstrip().startswith("#"):
                violations.append(
                    {
                        "file": rel_path,
                        "line": line_no,
                        "message": "Avoid bare print() in src/; use logging instead.",
                    }
                )
    return violations
```

### Running Checks Locally and in GitHub Actions (SARIF)

```bash
# Local pre-commit check (automatically wired into .git/hooks/pre-commit on `korva approve`)
korva check --staged

# Full repository compliance audit in CI with SARIF output
korva check --ci --format sarif > korva-results.sarif
```

Example GitHub Actions workflow (`.github/workflows/governance.yml`):

```yaml
name: Architecture & Policy Governance

on: [pull_request, push]

jobs:
  korva-check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: "3.12"

      - name: Install KORVA
        run: pip install korva

      - name: Refresh Graph & Run Compliance Checks (SARIF)
        run: |
          korva graph refresh
          korva check --ci --format sarif > korva-results.sarif

      - name: Upload SARIF to GitHub Code Scanning
        if: always()
        uses: github/codeql-action/upload-sarif@v3
        with:
          sarif_file: korva-results.sarif
```

---

## 7. Causal Engineering Memory & Reusable Skills

Capture *why* architectural decisions were made and *how* pitfalls were prevented, directly linked to the code nodes they affect in your Knowledge Graph:

```bash
# Record an architectural decision (ADR) linked to the affected module/symbol
korva memory add decision \
  --title "Use SQLite WAL + FTS5 for local graph storage" \
  --rationale "Zero external database setup and sub-10ms symbol queries offline" \
  --rejected "Neo4j sidecar container,In-memory JSON dump" \
  --affects "mod:src/my_app/graph/store.py"

# Record a recurring pitfall so coding agents never repeat it
korva memory add pitfall \
  --title "Avoid blocking sync HTTP calls inside FastAPI async routes" \
  --root-cause "requests.get() stalled the asyncio event loop under load" \
  --prevention "Use httpx.AsyncClient with explicit timeouts" \
  --affects "mod:src/my_app/api/webhooks.py"

# Promote a reusable engineering lesson to your personal ~/.korva/ vault
korva promote <memory-id> --scope universal
```

Create and run tested project automation skills:

```bash
# Register a new reusable skill script
korva skill add db_migrate_check --description "Verify Alembic migrations have no head conflicts"

# Validate the skill's test suite and execute it
korva skill test db_migrate_check
korva skill run db_migrate_check
```

---

## 8. Troubleshooting & Resetting Local Cache

```bash
# Soft reset: clears local graph.db and rebuilds cleanly from AST + team memory
korva graph reset --soft
korva graph refresh --full

# Check overall repository onboarding & graph health status
korva status
```

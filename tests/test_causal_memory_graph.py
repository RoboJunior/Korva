"""End-to-end tests for the evolving Causal Memory & Policy Knowledge Graph."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from kova.cli.app import app
from kova.core.paths import FactoryPaths
from kova.graph.store import GraphStore
from kova.visualizer.builder import build_visualizer_payload

runner = CliRunner()


def test_causal_memory_graph_auto_links_grows_and_survives_reset(
    tmp_path: Path,
) -> None:
    # 1. Build a mini project with two modules
    (tmp_path / "src" / "compaction").mkdir(parents=True)
    (tmp_path / "src" / "compaction" / "budget.py").write_text(
        "def calc_budget(limit: int) -> int:\n    return max(0, limit - 100)\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "compaction" / "sieve.py").write_text(
        "from src.compaction.budget import calc_budget\n\n"
        "def run_sieve(limit: int) -> int:\n    return calc_budget(limit)\n",
        encoding="utf-8",
    )
    repo_arg = str(tmp_path)

    # Init + add a scoped policy + approve
    assert (
        runner.invoke(
            app, ["init", "--agents", "universal", "--repo", repo_arg, "--json"]
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            [
                "policy",
                "add",
                "no-llm-hotpath",
                "--title",
                "Never call LLMs in compaction hotpath",
                "--applies-to",
                "src/compaction/**/*.py",
                "--staging",
                "--repo",
                repo_arg,
                "--json",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app, ["approve", "--skip-hooks", "--repo", repo_arg, "--json"]
        ).exit_code
        == 0
    )

    # 2. Save Session 1 with feature + pitfall + decision + preference
    # Notice: bare file path on decision & omitted affected_nodes on feature/preference!
    sess1 = tmp_path / "sess1.json"
    sess1.write_text(
        json.dumps(
            {
                "summary": "Implemented deterministic compaction budget & sieve",
                "touched_files": ["src/compaction/budget.py"],
                "features": [
                    {
                        "id": "context-compaction",
                        "title": "Deterministic Context Compaction",
                        "summary": "Compresses traces under 5ms without LLM calls.",
                    }
                ],
                "pitfalls": [
                    {
                        "id": "llm-latency-spike",
                        "title": "LLM compaction caused 4s tail latency",
                        "root_cause": (
                            "Calling an LLM inside compaction stalled requests."
                        ),
                        "prevention": "Keep compaction strictly deterministic.",
                        "affected_nodes": ["src/compaction/budget.py"],
                    }
                ],
                "decisions": [
                    {
                        "id": "zero-llm-compaction",
                        "title": "Use deterministic 4-stage compaction",
                        "rationale": "Guarantees sub-5ms predictable latency.",
                        "rejected_alternatives": ["LLM-based summarization"],
                        "affected_nodes": ["src/compaction/budget.py"],
                    }
                ],
                "preferences": [
                    {
                        "id": "prefer-pure-budget-math",
                        "rule": "Keep token budgeting pure and side-effect free.",
                        "context": "Compaction pipeline",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res1 = runner.invoke(
        app,
        ["session", "save", "--data", f"@{sess1}", "--repo", repo_arg, "--json"],
    )
    assert res1.exit_code == 0, res1.stdout

    # 3. Explicitly link decision -> ENFORCED_BY -> policy script via `kova memory link`
    link_res = runner.invoke(
        app,
        [
            "memory",
            "link",
            "dec:zero-llm-compaction",
            "pol:no-llm-hotpath",
            "--relation",
            "ENFORCED_BY",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert link_res.exit_code == 0, link_res.stdout

    # 4. Save Session 2 reinforcing the SAME feature with a new module (organic growth!)
    sess2 = tmp_path / "sess2.json"
    sess2.write_text(
        json.dumps(
            {
                "summary": "Extended context compaction to sieve stage",
                "touched_files": ["src/compaction/sieve.py"],
                "features": [
                    {
                        "id": "context-compaction",
                        "title": "Deterministic Context Compaction",
                        "summary": "Compresses traces under 5ms with sieve stage.",
                        "affected_nodes": ["src/compaction/sieve.py"],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    res2 = runner.invoke(
        app,
        ["session", "save", "--data", f"@{sess2}", "--repo", repo_arg, "--json"],
    )
    assert res2.exit_code == 0, res2.stdout

    # 5. Soft reset `graph.db` and verify ALL causal links + policy GOVERNS survive!
    reset_res = runner.invoke(app, ["graph", "reset", "--repo", repo_arg, "--json"])
    assert reset_res.exit_code == 0, reset_res.stdout

    # 6. Verify causal edges, organic growth, context pack, and visualizer L1 rollup
    paths = FactoryPaths.discover(tmp_path)
    with GraphStore(paths.graph_db) as store:
        feat_node = store.get_node("feat:context-compaction")
        assert feat_node is not None
        assert feat_node["metadata"]["reinforced_count"] == 2
        feat_targets = {
            e["target_id"]
            for e in store.get_outgoing_edges(
                "feat:context-compaction", relations=["AFFECTS"]
            )
        }
        assert "mod:src/compaction/budget.py" in feat_targets
        assert "mod:src/compaction/sieve.py" in feat_targets

        dec_out = {
            (e["relation"], e["target_id"])
            for e in store.get_outgoing_edges("dec:zero-llm-compaction")
        }
        assert ("AFFECTS", "mod:src/compaction/budget.py") in dec_out
        assert ("MOTIVATED_BY", "pit:llm-latency-spike") in dec_out
        assert ("MOTIVATED_BY", "feat:context-compaction") in dec_out
        assert ("ENFORCED_BY", "pol:no-llm-hotpath") in dec_out

        pit_out = {
            (e["relation"], e["target_id"])
            for e in store.get_outgoing_edges("pit:llm-latency-spike")
        }
        assert ("PREVENTED_BY", "dec:zero-llm-compaction") in pit_out
        assert ("MOTIVATED_BY", "feat:context-compaction") in pit_out

        pref_out = {
            (e["relation"], e["target_id"])
            for e in store.get_outgoing_edges("pref:prefer-pure-budget-math")
        }
        assert ("MOTIVATED_BY", "dec:zero-llm-compaction") in pref_out
        assert ("AFFECTS", "mod:src/compaction/budget.py") in pref_out

        pol_out = {
            (e["relation"], e["target_id"])
            for e in store.get_outgoing_edges("pol:no-llm-hotpath")
        }
        assert ("GOVERNS", "mod:src/compaction/budget.py") in pol_out
        assert ("GOVERNS", "mod:src/compaction/sieve.py") in pol_out

        payload = build_visualizer_payload(paths, store)
        nodes_by_id = {n["id"]: n for n in payload["nodes"]}
        assert nodes_by_id["feat:context-compaction"]["layer"] == "memory"
        assert nodes_by_id["dec:zero-llm-compaction"]["layer"] == "memory"
        assert nodes_by_id["pol:no-llm-hotpath"]["layer"] == "governance"
        l1_pairs = {
            (e["source"], e["target"], e["relation"]) for e in payload["l1_edges"]
        }
        assert (
            "dec:zero-llm-compaction",
            "pit:llm-latency-spike",
            "MOTIVATED_BY",
        ) in l1_pairs
        assert (
            "feat:context-compaction",
            "mod:src/compaction/sieve.py",
            "AFFECTS",
        ) in l1_pairs
        assert (
            "pol:no-llm-hotpath",
            "mod:src/compaction/budget.py",
            "GOVERNS",
        ) in l1_pairs

    # 7. Verify `kova context` surfaces all 4 memory kinds with inline causal_links
    ctx_res = runner.invoke(
        app,
        [
            "context",
            "compaction budget",
            "--files",
            "src/compaction/budget.py",
            "--max-tokens",
            "3000",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert ctx_res.exit_code == 0, ctx_res.stdout
    ctx_data = json.loads(ctx_res.stdout)
    mem_by_id = {m["id"]: m for m in ctx_data["memories"]}
    assert "dec:zero-llm-compaction" in mem_by_id
    assert "feat:context-compaction" in mem_by_id
    assert "pit:llm-latency-spike" in mem_by_id
    assert "pref:prefer-pure-budget-math" in mem_by_id
    assert "causal_links" in mem_by_id["dec:zero-llm-compaction"]
    assert (
        "pit:llm-latency-spike"
        in mem_by_id["dec:zero-llm-compaction"]["causal_links"]["motivated_by"]
    )


def test_memory_link_batch_via_file_and_shorthand_flags(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "alpha.py").write_text("def a() -> int:\n    return 1\n")
    (tmp_path / "src" / "beta.py").write_text("def b() -> int:\n    return 2\n")
    repo_arg = str(tmp_path)

    assert (
        runner.invoke(
            app, ["init", "--agents", "universal", "--repo", repo_arg, "--json"]
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app, ["approve", "--skip-hooks", "--repo", repo_arg, "--json"]
        ).exit_code
        == 0
    )

    # Create two standalone memories with no initial links
    assert (
        runner.invoke(
            app,
            [
                "memory",
                "add",
                "--type",
                "decision",
                "--id",
                "use-batch-linking",
                "--title",
                "Batch link memories",
                "--text",
                "Avoid per-link CLI overhead by supporting one-shot batch linking.",
                "--repo",
                repo_arg,
                "--json",
            ],
        ).exit_code
        == 0
    )
    assert (
        runner.invoke(
            app,
            [
                "memory",
                "add",
                "--type",
                "pitfall",
                "--id",
                "slow-loop-calls",
                "--title",
                "Looping CLI calls is slow",
                "--text",
                "Calling CLI one by one wastes agent turns.",
                "--repo",
                repo_arg,
                "--json",
            ],
        ).exit_code
        == 0
    )

    # Batch-link via JSON file + repeatable --link flags in ONE command
    links_file = tmp_path / "links.json"
    links_file.write_text(
        json.dumps(
            {
                "links": [
                    {
                        "source": "dec:use-batch-linking",
                        "target": "pit:slow-loop-calls",
                        "relation": "MOTIVATED_BY",
                    },
                    {
                        "source": "dec:use-batch-linking",
                        "target": "src/alpha.py",
                        "relation": "AFFECTS",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    batch_res = runner.invoke(
        app,
        [
            "memory",
            "link-batch",
            "--data",
            f"@{links_file}",
            "--link",
            "pit:slow-loop-calls|src/beta.py|AFFECTS",
            "--link",
            "pit:slow-loop-calls|dec:use-batch-linking|PREVENTED_BY",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert batch_res.exit_code == 0, batch_res.stdout
    batch_data = json.loads(batch_res.stdout)
    assert batch_data["status"] == "batch_linked"
    assert batch_data["linked_count"] == 4
    assert batch_data["errors"] == []

    # Verify links survive a full soft reset of graph.db!
    assert (
        runner.invoke(app, ["graph", "reset", "--repo", repo_arg, "--json"]).exit_code
        == 0
    )
    paths = FactoryPaths.discover(tmp_path)
    with GraphStore(paths.graph_db) as store:
        dec_out = {
            (e["relation"], e["target_id"])
            for e in store.get_outgoing_edges("dec:use-batch-linking")
        }
        assert ("MOTIVATED_BY", "pit:slow-loop-calls") in dec_out
        assert ("AFFECTS", "mod:src/alpha.py") in dec_out
        pit_out = {
            (e["relation"], e["target_id"])
            for e in store.get_outgoing_edges("pit:slow-loop-calls")
        }
        assert ("AFFECTS", "mod:src/beta.py") in pit_out
        assert ("PREVENTED_BY", "dec:use-batch-linking") in pit_out

"""End-to-end CLI tests for `korva graph` and `korva context` commands."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from korva.cli.app import app

runner = CliRunner()


def test_cli_end_to_end_workflow(tmp_path: Path) -> None:
    (tmp_path / "app.py").write_text(
        '''"""Sample module."""
def helper(x: int) -> int:
    """Double x."""
    return x * 2

def main() -> int:
    """Entry point calling helper."""
    return helper(21)
''',
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text(
        "# Sample App\n\n## Usage\n\nCall main() to compute answer.\n",
        encoding="utf-8",
    )

    repo_arg = str(tmp_path)

    res = runner.invoke(app, ["graph", "refresh", "--repo", repo_arg, "--json"])
    assert res.exit_code == 0
    refresh_data = json.loads(res.stdout)
    assert refresh_data["updated_files"] == 1
    assert refresh_data["updated_docs"] == 1

    res = runner.invoke(app, ["graph", "map", "--repo", repo_arg, "--json"])
    assert res.exit_code == 0
    map_data = json.loads(res.stdout)
    assert map_data["stats"]["files"] == 2

    res = runner.invoke(app, ["graph", "inspect", "main", "--repo", repo_arg, "--json"])
    assert res.exit_code == 0
    inspect_data = json.loads(res.stdout)
    callees = [e["node_id"] for e in inspect_data["outgoing"].get("CALLS", [])]
    assert "sym:app.py::helper" in callees

    res = runner.invoke(app, ["graph", "slice", "helper", "--repo", repo_arg, "--json"])
    assert res.exit_code == 0
    slice_data = json.loads(res.stdout)
    assert "return x * 2" in slice_data["code"]
    assert "def main" not in slice_data["code"]

    res = runner.invoke(
        app,
        [
            "graph",
            "enrich",
            "helper",
            "--summary",
            "Doubles numeric scoring input for ranking calculations.",
            "--tags",
            "scoring,multiplier",
            "--invariant",
            "Input must be non-negative",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert res.exit_code == 0

    res = runner.invoke(
        app, ["graph", "search", "multiplier", "--repo", repo_arg, "--json"]
    )
    assert res.exit_code == 0
    search_data = json.loads(res.stdout)
    assert search_data["count"] >= 1
    assert search_data["results"][0]["name"] == "helper"

    res = runner.invoke(app, ["context", "scoring", "--repo", repo_arg, "--json"])
    assert res.exit_code == 0
    ctx_data = json.loads(res.stdout)
    assert len(ctx_data["code_nodes"]) >= 1

    # One-shot project brief (stack, docker services, README, layers & hubs)
    (tmp_path / "docker-compose.yml").write_text(
        "services:\n  api:\n    image: python:3.12\n  redis:\n    image: redis:7\n",
        encoding="utf-8",
    )
    res = runner.invoke(app, ["graph", "brief", "--repo", repo_arg, "--json"])
    assert res.exit_code == 0
    brief_data = json.loads(res.stdout)
    assert brief_data["project"] == tmp_path.name
    assert brief_data["stack"]["compose_services"] == ["api", "redis"]
    assert len(brief_data["readme_overview"]) >= 1
    assert len(brief_data["top_hubs"]) >= 1

    # Batch inspect & batch slice in ONE call
    res = runner.invoke(
        app, ["graph", "inspect", "main,helper", "--repo", repo_arg, "--json"]
    )
    assert res.exit_code == 0
    batch_insp = json.loads(res.stdout)
    assert batch_insp["batch"] is True
    assert batch_insp["count"] == 2

    res = runner.invoke(
        app, ["graph", "slice", "main,helper", "--repo", repo_arg, "--json"]
    )
    assert res.exit_code == 0
    batch_slice = json.loads(res.stdout)
    assert batch_slice["batch"] is True
    assert batch_slice["count"] == 2

    # Flow add: handles over-escaped JSON `\"` AND zero-JSON repeatable `--step`
    res = runner.invoke(
        app,
        [
            "graph",
            "flow",
            "add",
            "--id",
            "escaped-flow",
            "--name",
            "Escaped Flow",
            "--summary",
            "Tests auto-healing of over-escaped shell JSON.",
            "--steps",
            r"[{\"node_id\":\"main\",\"note\":\"Entry\"}]",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stdout

    res = runner.invoke(
        app,
        [
            "graph",
            "flow",
            "add",
            "--id",
            "simple-flow",
            "--name",
            "Simple Flow",
            "--summary",
            "Tests zero-JSON repeatable --step flags.",
            "--step",
            "main|Entry point",
            "--step",
            "helper|Computes result",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stdout
    assert json.loads(res.stdout)["step_count"] == 2

    # Soft reset rebuilds graph.db while hydrating JSONL flows/enrichments
    soft_reset = runner.invoke(app, ["graph", "reset", "--repo", repo_arg, "--json"])
    assert soft_reset.exit_code == 0, soft_reset.stdout
    assert json.loads(soft_reset.stdout)["hydrated_flows"] >= 1

    # Hard reset wipes enrichments & flows too
    hard_reset = runner.invoke(
        app, ["graph", "reset", "--hard", "--repo", repo_arg, "--json"]
    )
    assert hard_reset.exit_code == 0, hard_reset.stdout
    hard_data = json.loads(hard_reset.stdout)
    assert hard_data["hard"] is True
    assert hard_data["hydrated_flows"] == 0

    res = runner.invoke(app, ["version"])
    assert res.exit_code == 0
    assert "korva" in res.stdout

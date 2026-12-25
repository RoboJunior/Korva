"""Tests for Policy-as-Python (`korva policy`) and `korva graph enrich-batch`."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from korva.cli.app import app

runner = CliRunner()


def test_executable_policy_script_test_gate_check_sarif_and_org_sha_lock(
    tmp_path: Path,
) -> None:
    # 1. Create an org baseline with a LOCKED executable Python policy script
    org_dir = tmp_path / "org-standards"
    (org_dir / "policies").mkdir(parents=True)
    (org_dir / "policies" / "check_no_eval.py").write_text(
        '''"""
id: forbid-eval
title: Never use eval() in production code
severity: error
locked: true
applies_to: src/**/*.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def check(files: list[str], repo_root: Path) -> list[dict[str, object]]:
    findings: list[dict[str, object]] = []
    for rel in files:
        text = (repo_root / rel).read_text(encoding="utf-8", errors="ignore")
        for idx, line in enumerate(text.splitlines(), start=1):
            if "eval(" in line:
                findings.append(
                    {"file": rel, "line": idx, "message": "Forbidden eval()"}
                )
    return findings


if __name__ == "__main__":
    payload = json.loads(sys.stdin.read() or "{}")
    res = check(payload.get("files", []), Path(payload.get("repo_root", ".")))
    print(json.dumps(res))
''',
        encoding="utf-8",
    )
    (org_dir / "policies" / "test_check_no_eval.py").write_text(
        """from pathlib import Path
from check_no_eval import check


def test_catches_eval(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("eval('1+1')\\n", encoding="utf-8")
    assert len(check(["bad.py"], tmp_path)) == 1


def test_allows_safe(tmp_path: Path) -> None:
    good = tmp_path / "good.py"
    good.write_text("x = 2\\n", encoding="utf-8")
    assert check(["good.py"], tmp_path) == []
""",
        encoding="utf-8",
    )

    # 2. Target project repo
    repo = tmp_path / "service-repo"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "worker.py").write_text(
        'def run(expr: str) -> object:\n    print("debug")\n    return eval(expr)\n',
        encoding="utf-8",
    )
    repo_arg = str(repo)

    init_res = runner.invoke(
        app,
        [
            "init",
            "--org",
            str(org_dir),
            "--agents",
            "universal",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert init_res.exit_code == 0, init_res.stdout
    init_data = json.loads(init_res.stdout)
    assert "check_no_eval.py" in init_data["org"]["locked_policy_script_hashes"]

    # 3. Scaffold a project-level policy script in staging via `korva policy add`
    add_res = runner.invoke(
        app,
        [
            "policy",
            "add",
            "forbid-print",
            "--title",
            "Use structured logging instead of print()",
            "--applies-to",
            "src/**/*.py",
            "--staging",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert add_res.exit_code == 0, add_res.stdout
    add_data = json.loads(add_res.stdout)
    # Customize script & test to catch `print(`
    script_p = Path(add_data["script_path"])
    test_p = Path(add_data["test_path"])
    script_p.write_text(
        script_p.read_text(encoding="utf-8").replace(
            "TODO_FORBIDDEN_PATTERN", "print("
        ),
        encoding="utf-8",
    )
    test_p.write_text(
        test_p.read_text(encoding="utf-8").replace("TODO_FORBIDDEN_PATTERN", "print("),
        encoding="utf-8",
    )

    # 4. Tampering with locked org script MUST fail `korva validate --staging`!
    staged_org_script = (
        repo / ".korva" / ".local" / "staging" / "policies" / "check_no_eval.py"
    )
    orig_org_code = staged_org_script.read_text(encoding="utf-8")
    staged_org_script.write_text(orig_org_code + "\n# tampered\n", encoding="utf-8")
    tamper_val = runner.invoke(
        app, ["validate", "--staging", "--repo", repo_arg, "--json"]
    )
    assert tamper_val.exit_code == 1
    assert "SHA-256 mismatch" in tamper_val.stdout

    # Restore locked org script -> validate & approve pass!
    staged_org_script.write_text(orig_org_code, encoding="utf-8")
    ok_val = runner.invoke(app, ["validate", "--staging", "--repo", repo_arg, "--json"])
    assert ok_val.exit_code == 0, ok_val.stdout

    approve_res = runner.invoke(
        app, ["approve", "--skip-hooks", "--repo", repo_arg, "--json"]
    )
    assert approve_res.exit_code == 0, approve_res.stdout
    app_data = json.loads(approve_res.stdout)
    assert set(app_data["policy_scripts_activated"]) == {
        "check_forbid_print.py",
        "check_no_eval.py",
    }

    # Verify AGENTS.md compiled BOTH script rules automatically!
    agents_md = (repo / "AGENTS.md").read_text(encoding="utf-8")
    assert "forbid-eval" in agents_md
    assert "forbid-print" in agents_md

    # 5. Run `korva check --json` -> executes BOTH Python policy scripts cleanly!
    chk = runner.invoke(app, ["check", "--repo", repo_arg, "--json"])
    assert chk.exit_code == 1
    report = json.loads(chk.stdout)
    triggered = {f["rule_id"] for f in report["findings"]}
    assert "forbid-eval" in triggered
    assert "forbid-print" in triggered

    # 6. `korva policy list` & `korva policy test`
    plist = runner.invoke(app, ["policy", "list", "--repo", repo_arg, "--json"])
    assert plist.exit_code == 0
    assert json.loads(plist.stdout)["count"] == 2

    ptest = runner.invoke(app, ["policy", "test", "--repo", repo_arg, "--json"])
    assert ptest.exit_code == 0
    assert json.loads(ptest.stdout)["passed"] is True


def test_one_shot_graph_enrich_batch(tmp_path: Path) -> None:
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "ingest.py").write_text(
        "def ingest_event(evt: str) -> str:\n    return evt\n", encoding="utf-8"
    )
    (tmp_path / "src" / "worker.py").write_text(
        "def process_async(evt: str) -> None:\n    pass\n", encoding="utf-8"
    )
    repo_arg = str(tmp_path)

    assert (
        runner.invoke(app, ["graph", "refresh", "--repo", repo_arg, "--json"]).exit_code
        == 0
    )

    batch_file = tmp_path / "enrich_payload.json"
    batch_file.write_text(
        json.dumps(
            {
                "agent": "antigravity",
                "enrichments": [
                    {
                        "node_id": "ingest_event",
                        "semantic_summary": (
                            "Validates and enqueues incoming webhook payloads."
                        ),
                        "domain_tags": ["webhook", "ingress"],
                        "invariants": ["Must validate signature before enqueueing"],
                    },
                    {
                        "node_id": "process_async",
                        "semantic_summary": (
                            "Background consumer persisting webhook events."
                        ),
                        "domain_tags": ["worker", "async"],
                        "invariants": ["Idempotent on event_id"],
                    },
                ],
                "links": [
                    {
                        "source_id": "ingest_event",
                        "target_id": "process_async",
                        "relation": "TRIGGERS_ASYNC",
                        "reason": "Dispatches webhook event over queue",
                        "channel": "queue:webhooks",
                    }
                ],
                "flows": [
                    {
                        "id": "webhook-pipeline",
                        "name": "Webhook Ingestion Pipeline",
                        "summary": (
                            "End-to-end async webhook ingestion and worker persistence."
                        ),
                        "domain_tags": ["webhook"],
                        "steps": [
                            {"node_id": "ingest_event", "note": "HTTP entry"},
                            {"node_id": "process_async", "note": "Async worker"},
                        ],
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    res = runner.invoke(
        app,
        [
            "graph",
            "enrich-batch",
            "--data",
            f"@{batch_file}",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stdout
    data = json.loads(res.stdout)
    assert data["status"] == "batch_applied"
    assert data["enriched_count"] == 2
    assert data["linked_count"] == 1
    assert data["flows_count"] == 1
    assert data["errors"] == []

    # Verify search immediately hits semantic tags & flow exists!
    search_res = runner.invoke(
        app, ["graph", "search", "ingress", "--repo", repo_arg, "--json"]
    )
    assert search_res.exit_code == 0
    assert any(
        r["name"] == "ingest_event" for r in json.loads(search_res.stdout)["results"]
    )


def test_policy_script_stdlib_fallback_runner(tmp_path: Path, monkeypatch) -> None:
    """Verify `test_policy_script` still passes/fails cleanly without pytest."""
    from korva.governance import policy_scripts

    policies_dir = tmp_path / "policies"
    policy_scripts.scaffold_policy_script(
        policies_dir,
        policy_id="no-todo",
        title="No TODO_FORBIDDEN_PATTERN",
        applies_to="**/*.py",
    )
    loaded = policy_scripts.discover_policy_scripts(policies_dir)
    assert len(loaded) == 1

    monkeypatch.setattr(policy_scripts.importlib.util, "find_spec", lambda _name: None)
    monkeypatch.setattr(policy_scripts, "_find_repo_venv_pytest", lambda _p: None)
    monkeypatch.setattr(policy_scripts.shutil, "which", lambda _cmd: None)

    ok = policy_scripts.test_policy_script(loaded[0])
    assert ok["passed"] is True, ok
    assert "stdlib runner" in ok["stdout"]

    # Ensure a broken test actually fails under the stdlib runner
    assert loaded[0].test_path is not None
    loaded[0].test_path.write_text(
        "def test_broken() -> None:\n    assert False, 'boom'\n",
        encoding="utf-8",
    )
    bad = policy_scripts.test_policy_script(loaded[0])
    assert bad["passed"] is False
    assert "boom" in bad["stderr"]

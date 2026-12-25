"""Tests for Milestone 3: session learning, memory lifecycle, `korva check`, skills."""

from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

from typer.testing import CliRunner

from korva.cli.app import app

runner = CliRunner()


def _init_git_repo(repo: Path) -> None:
    subprocess.run(["git", "init"], cwd=repo, capture_output=True, check=True)
    subprocess.run(
        ["git", "config", "user.email", "dev@example.com"],
        cwd=repo,
        capture_output=True,
        check=True,
    )
    subprocess.run(
        ["git", "config", "user.name", "Test Dev"],
        cwd=repo,
        capture_output=True,
        check=True,
    )


def test_continuous_session_learning_superseding_and_brief_recall(
    tmp_path: Path,
) -> None:
    _init_git_repo(tmp_path)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "billing.py").write_text(
        '''"""Billing service."""


def charge(amount: int) -> bool:
    """Charge customer."""
    return amount > 0
''',
        encoding="utf-8",
    )
    subprocess.run(["git", "add", "."], cwd=tmp_path, capture_output=True, check=True)
    subprocess.run(
        ["git", "commit", "-m", "initial"],
        cwd=tmp_path,
        capture_output=True,
        check=True,
    )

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

    # Save rich session learnings (feature, decision, pitfall with secret, pref)
    session_payload = {
        "summary": "Implemented Stripe billing charge validation.",
        "agent": "antigravity",
        "features": [
            {
                "id": "feat-billing-charge",
                "title": "Billing Charge Validation",
                "summary": "Validates positive charge amounts before billing.",
                "affected_nodes": ["charge"],
            }
        ],
        "decisions": [
            {
                "id": "dec-use-sqlite",
                "title": "Use embedded SQLite",
                "rationale": "Zero daemon overhead on dev laptops.",
                "rejected_alternatives": ["Neo4j Docker container"],
                "affected_nodes": ["charge"],
            }
        ],
        "pitfalls": [
            {
                "id": "pit-stripe-key",
                "title": "Never log Stripe key",
                "root_cause": "Accidental log of sk_test_1234567890abcdefgh in error.",
                "prevention": "Always redact credentials before logging.",
                "affected_nodes": ["charge"],
            }
        ],
        "preferences": [
            {
                "id": "pref-typed-results",
                "rule": "Return typed dataclasses instead of throwing in validators.",
            }
        ],
    }
    save_res = runner.invoke(
        app,
        [
            "session",
            "save",
            "--data",
            json.dumps(session_payload),
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert save_res.exit_code == 0, save_res.stdout
    save_data = json.loads(save_res.stdout)
    assert save_data["saved"] == {
        "features": 1,
        "decisions": 1,
        "pitfalls": 1,
        "preferences": 1,
    }
    assert "STRIPE_KEY" in save_data["redacted_secrets"]
    assert Path(save_data["session_file"]).exists()

    # One-shot brief immediately surfaces learned recent_evolution!
    brief_res = runner.invoke(app, ["graph", "brief", "--repo", repo_arg, "--json"])
    assert brief_res.exit_code == 0
    brief = json.loads(brief_res.stdout)
    assert len(brief["recent_evolution"]["features"]) == 1
    assert len(brief["recent_evolution"]["decisions"]) == 1
    assert len(brief["recent_evolution"]["pitfalls"]) == 1
    assert len(brief["recent_evolution"]["preferences"]) == 1

    # Inspecting `charge` shows AFFECTS incoming edges from our decision & pitfall
    insp_res = runner.invoke(
        app, ["graph", "inspect", "charge", "--repo", repo_arg, "--json"]
    )
    assert insp_res.exit_code == 0
    insp = json.loads(insp_res.stdout)
    affects = {e["node_id"] for e in insp["incoming"].get("AFFECTS", [])}
    assert "dec:dec-use-sqlite" in affects
    assert "pit:pit-stripe-key" in affects

    # Simulate manual dev edits -> session diff & Stop-hook nudge detect new symbol!
    (tmp_path / "src" / "billing.py").write_text(
        (tmp_path / "src" / "billing.py").read_text(encoding="utf-8")
        + "\n\ndef refund(amount: int) -> bool:\n    return amount > 0\n",
        encoding="utf-8",
    )
    (tmp_path / "src" / "extra.py").write_text("VALUE = 42\n", encoding="utf-8")

    diff_res = runner.invoke(app, ["session", "diff", "--repo", repo_arg, "--json"])
    assert diff_res.exit_code == 0
    diff_data = json.loads(diff_res.stdout)
    assert "sym:src/billing.py::refund" in diff_data["added_symbols"]

    nudge_res = runner.invoke(
        app, ["session", "check", "--nudge", "--repo", repo_arg, "--json"]
    )
    assert nudge_res.exit_code == 0
    assert json.loads(nudge_res.stdout)["should_nudge"] is True

    # Supersede old decision & compact memory
    add_res = runner.invoke(
        app,
        [
            "memory",
            "add",
            "--type",
            "decision",
            "--id",
            "dec-use-duckdb",
            "--title",
            "Switch analytics to DuckDB",
            "--text",
            "Better analytical queries.",
            "--supersedes",
            "dec-use-sqlite",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert add_res.exit_code == 0, add_res.stdout

    compact_res = runner.invoke(
        app, ["memory", "compact", "--repo", repo_arg, "--json"]
    )
    assert compact_res.exit_code == 0
    assert json.loads(compact_res.stdout)["archived_superseded"] == 1


def test_deterministic_compliance_check_ast_rules_secrets_drift_and_sarif(
    tmp_path: Path,
) -> None:
    (tmp_path / "src" / "domain").mkdir(parents=True)
    (tmp_path / "src" / "infra").mkdir(parents=True)
    (tmp_path / "src" / "infra" / "db.py").write_text(
        "def query_db() -> list[str]:\n    return []\n", encoding="utf-8"
    )
    (tmp_path / "src" / "domain" / "order.py").write_text(
        "from src.infra.db import query_db\n\n"
        'API_TOKEN = "sk_test_1234567890abcdefgh"\n\n'
        "def load_orders() -> list[str]:\n    return query_db()\n",
        encoding="utf-8",
    )

    repo_arg = str(tmp_path)
    assert (
        runner.invoke(
            app, ["init", "--agents", "universal", "--repo", repo_arg, "--json"]
        ).exit_code
        == 0
    )

    # Add strict AST architecture rule forbidding domain -> infra imports
    staged_arch = tmp_path / ".korva" / ".local" / "staging" / "architecture.yaml"
    staged_arch.write_text(
        """rules:
  - id: domain-no-infra
    description: Domain layer must never import infrastructure layer.
    from_glob: "src/domain/**"
    forbid_import_glob: "src/infra/**"
    severity: error
""",
        encoding="utf-8",
    )
    assert (
        runner.invoke(
            app, ["approve", "--skip-hooks", "--repo", repo_arg, "--json"]
        ).exit_code
        == 0
    )

    # Manually tamper with AGENTS.md to trigger drift detection too
    agents_md = tmp_path / "AGENTS.md"
    agents_md.write_text(
        agents_md.read_text(encoding="utf-8") + "\n# manual shadow edit\n",
        encoding="utf-8",
    )

    # Run `korva check --json` -> catches AST violation, secret leak, AND adapter drift!
    chk = runner.invoke(app, ["check", "--repo", repo_arg, "--json"])
    assert chk.exit_code == 1
    report = json.loads(chk.stdout)
    rule_ids = {f["rule_id"] for f in report["findings"]}
    assert "domain-no-infra" in rule_ids
    assert "no-hardcoded-secrets" in rule_ids
    assert "adapter-drift" in rule_ids

    # Verify SARIF 2.1.0 output for CI integration
    sarif_res = runner.invoke(app, ["check", "--format", "sarif", "--repo", repo_arg])
    assert sarif_res.exit_code == 1
    sarif = json.loads(sarif_res.stdout)
    assert sarif["version"] == "2.1.0"
    assert len(sarif["runs"][0]["results"]) >= 3


def test_sandboxed_code_based_skill_lifecycle(tmp_path: Path, monkeypatch) -> None:
    repo_arg = str(tmp_path)
    add_res = runner.invoke(
        app,
        [
            "skill",
            "add",
            "check_env_sandbox",
            "--desc",
            "Verify secret env vars are stripped in sandbox",
            "--runtime",
            "python",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert add_res.exit_code == 0, add_res.stdout

    # Run built-in smoke test
    test_res = runner.invoke(
        app, ["skill", "test", "check_env_sandbox", "--repo", repo_arg, "--json"]
    )
    assert test_res.exit_code == 0
    assert json.loads(test_res.stdout)["status"] == "passed"

    # Replace entrypoint to prove parent secret env vars are NOT leaked to skill!
    entry = tmp_path / ".korva" / "skills" / "check_env_sandbox" / "run.py"
    entry.write_text(
        'import os\nprint(os.environ.get("SUPER_SECRET_TOKEN", "STRIPPED"))\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("SUPER_SECRET_TOKEN", "do-not-leak-me")
    assert os.environ["SUPER_SECRET_TOKEN"] == "do-not-leak-me"

    run_res = runner.invoke(
        app, ["skill", "run", "check_env_sandbox", "--repo", repo_arg, "--json"]
    )
    assert run_res.exit_code == 0, run_res.stdout
    run_data = json.loads(run_res.stdout)
    assert run_data["stdout"].strip() == "STRIPPED"

    dry_res = runner.invoke(
        app,
        [
            "skill",
            "run",
            "check_env_sandbox",
            "--dry-run",
            "--repo",
            repo_arg,
            "--json",
        ],
    )
    assert dry_res.exit_code == 0
    assert json.loads(dry_res.stdout)["status"] == "dry_run"

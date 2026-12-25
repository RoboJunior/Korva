"""Tests for Milestone 2: interactive init, org locks, adapters, validate & approve."""

from __future__ import annotations

import json
from pathlib import Path

from typer.testing import CliRunner

from korva.cli.app import app

runner = CliRunner()


def _create_org_baseline(org_dir: Path) -> None:
    org_dir.mkdir(parents=True, exist_ok=True)
    (org_dir / "policies.yaml").write_text(
        """rules:
  - id: no-hardcoded-secrets
    title: No Hardcoded Secrets
    description: Credentials must never be committed in code or configs.
    severity: error
    locked: true
    enforcement: deterministic_tool
""",
        encoding="utf-8",
    )
    (org_dir / "standards.yaml").write_text(
        """languages: [python]
linters: [ruff]
formatters: [ruff]
type_checkers: [mypy]
test_runners: [pytest]
commit_format: conventional
guidelines:
  - Follow PEP 8 with strict type annotations.
""",
        encoding="utf-8",
    )


def test_interactive_init_asks_user_for_coding_agent(tmp_path: Path) -> None:
    (tmp_path / "main.py").write_text(
        "def run() -> None:\n    pass\n", encoding="utf-8"
    )

    # Simulate selecting 2 (Antigravity) and 3 (Claude Code), then Enter to skip org
    res = runner.invoke(
        app,
        ["init", "--repo", str(tmp_path)],
        input="2,3\n\n",
    )
    assert res.exit_code == 0, res.stdout
    assert "Which coding agent(s) are you using?" in res.stdout
    assert (tmp_path / "AGENTS.md").exists()
    assert (tmp_path / ".agents" / "rules" / "korva.md").exists()
    assert (tmp_path / "CLAUDE.md").exists()
    assert (tmp_path / ".korva" / "ONBOARD.md").exists()
    assert (tmp_path / ".korva" / "GRAPH_GUIDE.md").exists()
    assert "ONBOARDING REQUIRED" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")


def test_greenfield_detection_in_empty_repo(tmp_path: Path) -> None:
    res = runner.invoke(
        app,
        ["init", "--agents", "antigravity", "--repo", str(tmp_path), "--json"],
    )
    assert res.exit_code == 0, res.stdout
    data = json.loads(res.stdout)
    assert data["mode"] == "greenfield"
    assert data["status"] == "PENDING_ONBOARDING"
    assert set(data["agents"]) == {"universal", "antigravity"}

    onboard_text = (tmp_path / ".korva" / "ONBOARD.md").read_text(encoding="utf-8")
    assert "NO SOURCE DOCS PROVIDED" in onboard_text
    assert "Consultative Onboarding Conversation" in onboard_text
    assert "Proactive Principal-Engineer Recommendations" in onboard_text


def test_org_locked_policy_enforcement_and_full_approval_flow(tmp_path: Path) -> None:
    org_dir = tmp_path / "company-org"
    _create_org_baseline(org_dir)

    repo_dir = tmp_path / "payments-api"
    (repo_dir / "src").mkdir(parents=True)
    (repo_dir / "docs").mkdir(parents=True)
    (repo_dir / "src" / "app.py").write_text(
        "def charge(amount: int) -> bool:\n    return amount > 0\n",
        encoding="utf-8",
    )
    (repo_dir / "docs" / "security.md").write_text(
        "# Security Policy\n\n## Payments\n\nValidate every payment amount.\n",
        encoding="utf-8",
    )

    # 1. Initialize with --org, --docs, and all coding agents
    res = runner.invoke(
        app,
        [
            "init",
            "--org",
            str(org_dir),
            "--docs",
            str(repo_dir / "docs"),
            "--agents",
            "all",
            "--repo",
            str(repo_dir),
            "--json",
        ],
    )
    assert res.exit_code == 0, res.stdout
    init_data = json.loads(res.stdout)
    assert init_data["mode"] == "brownfield"
    assert init_data["org"]["locked_policy_ids"] == ["no-hardcoded-secrets"]
    assert (repo_dir / "AGENTS.md").exists()
    assert (repo_dir / "CLAUDE.md").exists()
    assert (repo_dir / ".agents" / "rules" / "korva.md").exists()
    assert (repo_dir / ".cursor" / "rules" / "korva.mdc").exists()
    assert (repo_dir / ".github" / "copilot-instructions.md").exists()

    # 2. Tamper with staging by removing the locked org rule -> validation MUST fail!
    staged_policies = repo_dir / ".korva" / ".local" / "staging" / "policies.yaml"
    original_policies = staged_policies.read_text(encoding="utf-8")
    staged_policies.write_text("rules: []\n", encoding="utf-8")

    bad_val = runner.invoke(
        app, ["validate", "--staging", "--repo", str(repo_dir), "--json"]
    )
    assert bad_val.exit_code == 1
    assert "no-hardcoded-secrets" in bad_val.stdout

    bad_approve = runner.invoke(
        app, ["approve", "--repo", str(repo_dir), "--skip-hooks"]
    )
    assert bad_approve.exit_code == 1

    # 3. Restore valid staged policies -> validate, review, and approve succeed!
    staged_policies.write_text(original_policies, encoding="utf-8")

    ok_val = runner.invoke(
        app, ["validate", "--staging", "--repo", str(repo_dir), "--json"]
    )
    assert ok_val.exit_code == 0, ok_val.stdout

    rev = runner.invoke(app, ["review", "--repo", str(repo_dir), "--json"])
    assert rev.exit_code == 0
    rev_data = json.loads(rev.stdout)
    assert rev_data["valid"] is True
    assert len(rev_data["policies"]) == 1

    approved = runner.invoke(app, ["approve", "--repo", str(repo_dir), "--json"])
    assert approved.exit_code == 0, approved.stdout
    app_data = json.loads(approved.stdout)
    assert app_data["status"] == "ACTIVE"
    assert app_data["removed_onboard_md"] is True
    assert app_data["policies_indexed"] == 1

    # Verify ONBOARD.md deleted and AGENTS.md switched to ACTIVE rules
    assert not (repo_dir / ".korva" / "ONBOARD.md").exists()
    active_agents_md = (repo_dir / "AGENTS.md").read_text(encoding="utf-8")
    assert "Active Workspace Rules" in active_agents_md
    assert "no-hardcoded-secrets" in active_agents_md
    assert "ONBOARDING REQUIRED" not in active_agents_md

    # Verify hooks generated and status reports ACTIVE
    assert (repo_dir / ".korva" / "hooks" / "post-commit").exists()
    status_res = runner.invoke(app, ["status", "--repo", str(repo_dir), "--json"])
    assert status_res.exit_code == 0
    assert json.loads(status_res.stdout)["status"] == "ACTIVE"


def test_local_only_agent_adapter_uses_git_exclude(tmp_path: Path) -> None:
    (tmp_path / ".git" / "info").mkdir(parents=True)
    (tmp_path / "mod.py").write_text("x = 1\n", encoding="utf-8")

    res = runner.invoke(
        app, ["init", "--agents", "universal", "--repo", str(tmp_path), "--json"]
    )
    assert res.exit_code == 0

    add_res = runner.invoke(
        app,
        ["agents", "add", "cursor", "--local", "--repo", str(tmp_path), "--json"],
    )
    assert add_res.exit_code == 0, add_res.stdout
    assert (tmp_path / ".cursor" / "rules" / "korva.mdc").exists()
    exclude = (tmp_path / ".git" / "info" / "exclude").read_text(encoding="utf-8")
    assert ".cursor/rules/korva.mdc" in exclude

"""Executable Policy-as-Python-Scripts discovery, test gate, and sandbox runner."""

from __future__ import annotations

import ast
import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import yaml

from korva.core.models import PolicyRule, PolicyScriptMeta
from korva.core.paths import FactoryPaths
from korva.governance.ast_rules import CheckFinding
from korva.skills.executor import build_restricted_env


@dataclass(frozen=True)
class LoadedPolicyScript:
    """A discovered executable policy script paired with its parsed metadata."""

    meta: PolicyScriptMeta
    script_path: Path
    test_path: Path | None
    sha256: str

    def to_policy_rule(self, *, scope: str = "project") -> PolicyRule:
        """Project script metadata as a `PolicyRule` for `AGENTS.md` and `graph.db`."""
        return PolicyRule(
            id=self.meta.id,
            title=self.meta.title,
            description=(
                f"Enforced deterministically by `{self.script_path.name}` "
                f"on `{', '.join(self.meta.applies_to)}`."
            ),
            severity=self.meta.severity,
            scope="org" if scope == "org" else "project",
            locked=self.meta.locked,
            enforcement="custom_script",
            applies_to=list(self.meta.applies_to),
            source_ref=self.script_path.name,
            source_hash=self.sha256[:16],
        )


def compute_file_sha256(path: Path) -> str:
    """Return full SHA-256 hex digest of `path`."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


def parse_policy_script_meta(script_path: Path) -> PolicyScriptMeta:
    """Parse YAML metadata from a policy script's module docstring without executing."""
    source = script_path.read_text(encoding="utf-8")
    tree = ast.parse(source, filename=str(script_path))
    docstring = ast.get_docstring(tree)
    if not docstring:
        raise ValueError(
            f"Policy script '{script_path.name}' is missing a metadata docstring."
        )
    try:
        raw = yaml.safe_load(docstring)
    except yaml.YAMLError:
        # Auto-heal unquoted glob wildcards like `applies_to: **/*.py` (YAML treats
        # leading `*` as an alias token).
        healed_lines = []
        for ln in docstring.splitlines():
            stripped = ln.lstrip()
            if stripped.startswith("applies_to:"):
                key, _, val = ln.partition(":")
                v = val.strip()
                if v and v[0] not in ('"', "'", "["):
                    ln = f'{key}: "{v}"'
            healed_lines.append(ln)
        raw = yaml.safe_load("\n".join(healed_lines))
    if not isinstance(raw, dict):
        raise ValueError(
            f"Policy script '{script_path.name}' docstring must be valid YAML mapping "
            "(id, title, severity, locked, applies_to)."
        )
    if isinstance(raw.get("applies_to"), str):
        raw["applies_to"] = [
            p.strip() for p in raw["applies_to"].split(",") if p.strip()
        ]
    return PolicyScriptMeta.model_validate(raw)


def discover_policy_scripts(policies_dir: Path) -> list[LoadedPolicyScript]:
    """Discover all `check_*.py` policy scripts inside `policies_dir`."""
    if not policies_dir.exists():
        return []
    loaded: list[LoadedPolicyScript] = []
    for script in sorted(policies_dir.glob("check_*.py")):
        meta = parse_policy_script_meta(script)
        candidate_test = policies_dir / f"test_{script.name}"
        loaded.append(
            LoadedPolicyScript(
                meta=meta,
                script_path=script.resolve(),
                test_path=candidate_test.resolve() if candidate_test.exists() else None,
                sha256=compute_file_sha256(script),
            )
        )
    return loaded


_STDLIB_TEST_HARNESS = """
import importlib.util
import inspect
import sys
import tempfile
import traceback
import unittest
from pathlib import Path

test_file = Path(sys.argv[1])
spec = importlib.util.spec_from_file_location(test_file.stem, test_file)
if spec is None or spec.loader is None:
    print(f"Cannot load test module: {test_file}", file=sys.stderr)
    sys.exit(2)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

passed = 0
failed = 0

suite = unittest.defaultTestLoader.loadTestsFromModule(mod)
if suite.countTestCases() > 0:
    res = unittest.TextTestRunner(verbosity=1).run(suite)
    passed += res.testsRun - len(res.failures) - len(res.errors)
    failed += len(res.failures) + len(res.errors)

for name, obj in inspect.getmembers(mod, inspect.isfunction):
    if not name.startswith("test_"):
        continue
    sig = inspect.signature(obj)
    try:
        if "tmp_path" in sig.parameters:
            with tempfile.TemporaryDirectory() as td:
                obj(Path(td))
        else:
            obj()
        passed += 1
    except Exception:
        failed += 1
        print(f"FAILED {test_file.name}::{name}", file=sys.stderr)
        traceback.print_exc()

if passed == 0 and failed == 0:
    print(f"No tests collected in {test_file.name}", file=sys.stderr)
    sys.exit(5)

print(f"{passed} passed, {failed} failed in {test_file.name} (stdlib runner)")
sys.exit(1 if failed else 0)
""".strip()


def _find_repo_venv_pytest(test_path: Path) -> Path | None:
    """Locate a repo-local `.venv` pytest executable if present near `test_path`."""
    for parent in test_path.parents:
        for rel in (
            Path(".venv") / "Scripts" / "pytest.exe",
            Path(".venv") / "bin" / "pytest",
        ):
            candidate = parent / rel
            if candidate.exists():
                return candidate
        if (parent / ".korva").exists():
            break
    return None


def _resolve_test_command(test_path: Path) -> list[str]:
    """Use `pytest` when available (runtime, repo `.venv`, or PATH), else stdlib."""
    if importlib.util.find_spec("pytest") is not None:
        return [sys.executable, "-m", "pytest", "-q", str(test_path)]
    venv_pytest = _find_repo_venv_pytest(test_path)
    if venv_pytest is not None:
        return [str(venv_pytest), "-q", str(test_path)]
    global_pytest = shutil.which("pytest")
    if global_pytest is not None:
        return [global_pytest, "-q", str(test_path)]
    return [sys.executable, "-c", _STDLIB_TEST_HARNESS, str(test_path)]


def test_policy_script(script: LoadedPolicyScript) -> dict[str, Any]:
    """Run the mandatory companion `test_check_*.py` suite in a restricted env."""
    if not script.test_path or not script.test_path.exists():
        return {
            "passed": False,
            "policy_id": script.meta.id,
            "script": script.script_path.name,
            "error": (
                f"Missing companion test file 'test_{script.script_path.name}'. "
                "Every executable policy script requires a pass/fail verification test."
            ),
        }

    env = build_restricted_env([])
    env["PYTHONPATH"] = str(script.script_path.parent)
    cmd = _resolve_test_command(script.test_path)
    try:
        proc = subprocess.run(
            cmd,
            cwd=script.script_path.parent,
            env=env,
            capture_output=True,
            text=True,
            timeout=max(30, script.meta.timeout_seconds),
            check=False,
        )
    except subprocess.TimeoutExpired:
        return {
            "passed": False,
            "policy_id": script.meta.id,
            "script": script.script_path.name,
            "error": f"Policy test timed out after {script.meta.timeout_seconds}s.",
        }

    return {
        "passed": proc.returncode == 0,
        "policy_id": script.meta.id,
        "script": script.script_path.name,
        "test_file": script.test_path.name,
        "exit_code": proc.returncode,
        "stdout": proc.stdout.strip(),
        "stderr": proc.stderr.strip(),
    }


def _match_globs(rel_path: str, globs: list[str]) -> bool:
    for pattern in globs:
        if fnmatch(rel_path, pattern):
            return True
        if pattern.startswith("**/") and fnmatch(rel_path, pattern[3:]):
            return True
        if "/**/" in pattern and fnmatch(rel_path, pattern.replace("/**/", "/")):
            return True
    return False


def run_policy_scripts(
    paths: FactoryPaths,
    scripts: list[LoadedPolicyScript],
    candidate_files: list[str],
) -> list[CheckFinding]:
    """Execute approved policy scripts in stripped-env subprocesses."""
    findings: list[CheckFinding] = []
    env = build_restricted_env([])
    env["KORVA_REPO_ROOT"] = str(paths.repo_root)

    for script in scripts:
        matched_files = [
            rel for rel in candidate_files if _match_globs(rel, script.meta.applies_to)
        ]
        if not matched_files:
            continue

        stdin_payload = json.dumps(
            {
                "files": matched_files,
                "repo_root": str(paths.repo_root),
                "graph_db": str(paths.graph_db),
            }
        )
        try:
            proc = subprocess.run(
                [sys.executable, str(script.script_path)],
                cwd=paths.repo_root,
                input=stdin_payload,
                env=env,
                capture_output=True,
                text=True,
                timeout=script.meta.timeout_seconds,
                check=False,
            )
        except subprocess.TimeoutExpired:
            findings.append(
                CheckFinding(
                    rule_id=script.meta.id,
                    category="policy_script",
                    severity="error",
                    file_path=f".korva/policies/{script.script_path.name}",
                    line=1,
                    message=(
                        f"Policy script '{script.script_path.name}' timed out after "
                        f"{script.meta.timeout_seconds}s."
                    ),
                )
            )
            continue

        if proc.returncode != 0:
            err_msg = (proc.stderr or proc.stdout).strip()[:300]
            findings.append(
                CheckFinding(
                    rule_id=script.meta.id,
                    category="policy_script",
                    severity="error",
                    file_path=f".korva/policies/{script.script_path.name}",
                    line=1,
                    message=f"Policy script failed (exit {proc.returncode}): {err_msg}",
                )
            )
            continue

        raw_out = proc.stdout.strip()
        if not raw_out:
            continue
        try:
            items = json.loads(raw_out)
        except json.JSONDecodeError as exc:
            findings.append(
                CheckFinding(
                    rule_id=script.meta.id,
                    category="policy_script",
                    severity="error",
                    file_path=f".korva/policies/{script.script_path.name}",
                    line=1,
                    message=f"Policy script returned invalid JSON: {exc}",
                )
            )
            continue

        if isinstance(items, list):
            for entry in items:
                if not isinstance(entry, dict):
                    continue
                findings.append(
                    CheckFinding(
                        rule_id=script.meta.id,
                        category="policy_script",
                        severity=str(entry.get("severity") or script.meta.severity),
                        file_path=str(entry.get("file") or matched_files[0]),
                        line=int(entry.get("line") or 1),
                        message=str(entry.get("message") or script.meta.title),
                    )
                )

    return findings


def scaffold_policy_script(
    target_dir: Path,
    *,
    policy_id: str,
    title: str,
    severity: str = "error",
    applies_to: str = "src/**/*.py",
    forbid_substring: str = "TODO_FORBIDDEN_PATTERN",
) -> tuple[Path, Path]:
    """Scaffold a PEP 8 compliant `check_<id>.py` policy script + companion test."""
    target_dir.mkdir(parents=True, exist_ok=True)
    slug = policy_id.replace("-", "_")
    script_path = target_dir / f"check_{slug}.py"
    test_path = target_dir / f"test_check_{slug}.py"

    script_code = f'''"""
id: {policy_id}
title: {json.dumps(title)}
severity: {severity}
locked: false
applies_to: {json.dumps(applies_to)}
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def check(files: list[str], repo_root: Path) -> list[dict[str, object]]:
    """Return violations for files breaching `{policy_id}`."""
    findings: list[dict[str, object]] = []
    for rel in files:
        abs_path = repo_root / rel
        if not abs_path.exists():
            continue
        for idx, line in enumerate(
            abs_path.read_text(encoding="utf-8", errors="ignore").splitlines(),
            start=1,
        ):
            if "{forbid_substring}" in line:
                findings.append(
                    {{
                        "file": rel,
                        "line": idx,
                        "message": "{title}",
                    }}
                )
    return findings


if __name__ == "__main__":
    payload = json.loads(sys.stdin.read() or "{{}}")
    out = check(payload.get("files", []), Path(payload.get("repo_root", ".")))
    print(json.dumps(out))
'''

    test_code = f'''"""Pass/fail verification tests for `check_{slug}.py`."""

from __future__ import annotations

from pathlib import Path

from check_{slug} import check


def test_catches_violation(tmp_path: Path) -> None:
    bad = tmp_path / "bad.py"
    bad.write_text("# contains {forbid_substring}\\n", encoding="utf-8")
    findings = check(["bad.py"], tmp_path)
    assert len(findings) == 1


def test_allows_compliant_code(tmp_path: Path) -> None:
    good = tmp_path / "good.py"
    good.write_text("x = 1\\n", encoding="utf-8")
    assert check(["good.py"], tmp_path) == []
'''

    script_path.write_text(script_code, encoding="utf-8", newline="\n")
    test_path.write_text(test_code, encoding="utf-8", newline="\n")
    return script_path, test_path

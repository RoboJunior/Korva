"""Tests for the standalone enterprise static graph visualizer."""

from __future__ import annotations

import json
import re
from pathlib import Path

from typer.testing import CliRunner

from korva.cli.app import app
from korva.visualizer.builder import (
    PAYLOAD_PLACEHOLDER,
    generate_static_visualizer,
)

runner = CliRunner()


def test_static_visualizer_builds_enterprise_html_with_cycles_and_l1_bundles(
    tmp_path: Path,
) -> None:
    (tmp_path / "alpha.py").write_text(
        '''"""Alpha module."""
from beta import step_b


def step_a(x: int) -> int:
    """Call beta."""
    return step_b(x)
''',
        encoding="utf-8",
    )
    (tmp_path / "beta.py").write_text(
        '''"""Beta module creating a circular dependency with alpha."""
from alpha import step_a


def step_b(x: int) -> int:
    """Call alpha back when x > 0."""
    return step_a(x - 1) if x > 0 else 0
''',
        encoding="utf-8",
    )

    out_file = generate_static_visualizer(
        repo=tmp_path, refresh=True, open_browser=False
    )
    assert out_file.exists()
    html = out_file.read_text(encoding="utf-8")

    # Verify enterprise branding, C4 switcher, minimap, ELK DAG, command palette & SVG
    assert "KORVA" in html
    assert 'class="brand-logo"' in html
    assert 'id="minimapCanvas"' in html
    assert 'data-c4="L1"' in html
    assert 'id="layoutElkBtn"' in html
    assert 'id="cmdModal"' in html
    assert 'id="exportSvgBtn"' in html
    assert 'id="insightsModal"' in html
    assert "Enterprise Graph Guide" in html
    assert PAYLOAD_PLACEHOLDER not in html

    # Extract embedded JSON payload and verify L1 bundles, health score, cycles & slices
    match = re.search(r"window\.__KORVA_GRAPH__\s*=\s*(\{.*\});", html)
    assert match is not None
    payload = json.loads(match.group(1).replace("<\\/", "</"))
    assert payload["repo_name"] == tmp_path.name
    assert len(payload["l1_edges"]) >= 2
    assert len(payload["overview"]["cycles"]) == 1
    assert 0 <= payload["overview"]["health_score"] <= 100
    assert isinstance(payload["overview"]["top_module_hubs"], list)
    assert isinstance(payload["overview"]["layer_flows"], list)
    assert set(payload["overview"]["cycle_node_ids"]) == {
        "mod:alpha.py",
        "mod:beta.py",
    }
    mod_alpha = next(n for n in payload["nodes"] if n["id"] == "mod:alpha.py")
    assert "max_complexity" in mod_alpha
    assert "hotspot_count" in mod_alpha
    assert "return step_b(x)" in payload["snippets"]["sym:alpha.py::step_a"]


def test_visualize_cli_static_command(tmp_path: Path) -> None:
    (tmp_path / "hello.py").write_text(
        'def greet(name: str) -> str:\n    return f"hi {name}"\n',
        encoding="utf-8",
    )
    custom_out = tmp_path / "my-graph.html"
    res = runner.invoke(
        app,
        [
            "visualize",
            "graph",
            "--repo",
            str(tmp_path),
            "--out",
            str(custom_out),
            "--no-browser",
        ],
    )
    assert res.exit_code == 0
    assert custom_out.exists()
    assert "KORVA Engineering Intelligence Graph" in res.stdout
    assert "Zero background server" not in res.stdout

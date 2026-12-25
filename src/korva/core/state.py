"""Read/write helpers for Factory YAML configurations and local lifecycle state."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TypeVar

import yaml
from pydantic import BaseModel

from korva.core.models import (
    ArchitectureFile,
    FactoryConfig,
    FactoryState,
    HooksFile,
    PoliciesFile,
    StandardsFile,
)
from korva.core.paths import FactoryPaths

TModel = TypeVar("TModel", bound=BaseModel)


def load_yaml_model(path: Path, model_cls: type[TModel]) -> TModel:
    """Load and validate a YAML file into `model_cls` (or return defaults if absent)."""
    if not path.exists():
        return model_cls()
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if raw is None:
        return model_cls()
    return model_cls.model_validate(raw)


def save_yaml_model(path: Path, model: BaseModel) -> None:
    """Serialize a Pydantic model cleanly to UTF-8 YAML."""
    path.parent.mkdir(parents=True, exist_ok=True)
    data = model.model_dump(mode="json", exclude_none=True)
    text = yaml.safe_dump(data, sort_keys=False, allow_unicode=True)
    path.write_text(text, encoding="utf-8")


def load_config(paths: FactoryPaths) -> FactoryConfig | None:
    """Load `.korva/config.yaml` if initialized, else None."""
    if not paths.config_yaml.exists():
        return None
    raw = yaml.safe_load(paths.config_yaml.read_text(encoding="utf-8"))
    if not raw:
        return None
    return FactoryConfig.model_validate(raw)


def save_config(paths: FactoryPaths, config: FactoryConfig) -> None:
    """Persist `.korva/config.yaml`."""
    save_yaml_model(paths.config_yaml, config)


def load_state(paths: FactoryPaths) -> FactoryState:
    """Load `.korva/.local/state.json` or infer defaults."""
    if not paths.state_json.exists():
        status = "PENDING_ONBOARDING" if paths.onboard_md.exists() else "ACTIVE"
        return FactoryState(status=status)  # type: ignore[arg-type]
    raw = json.loads(paths.state_json.read_text(encoding="utf-8"))
    return FactoryState.model_validate(raw)


def save_state(paths: FactoryPaths, state: FactoryState) -> None:
    """Persist `.korva/.local/state.json`."""
    paths.ensure_local_dirs()
    paths.state_json.write_text(
        state.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )


def load_governance_bundle(
    base_dir: Path,
) -> tuple[PoliciesFile, StandardsFile, ArchitectureFile, HooksFile]:
    """Load policies, standards, architecture, and hooks YAML files from `base_dir`."""
    return (
        load_yaml_model(base_dir / "policies.yaml", PoliciesFile),
        load_yaml_model(base_dir / "standards.yaml", StandardsFile),
        load_yaml_model(base_dir / "architecture.yaml", ArchitectureFile),
        load_yaml_model(base_dir / "hooks.yaml", HooksFile),
    )


def save_governance_bundle(
    base_dir: Path,
    *,
    policies: PoliciesFile,
    standards: StandardsFile,
    architecture: ArchitectureFile,
    hooks: HooksFile,
) -> None:
    """Persist all four governance YAML files into `base_dir`."""
    base_dir.mkdir(parents=True, exist_ok=True)
    save_yaml_model(base_dir / "policies.yaml", policies)
    save_yaml_model(base_dir / "standards.yaml", standards)
    save_yaml_model(base_dir / "architecture.yaml", architecture)
    save_yaml_model(base_dir / "hooks.yaml", hooks)

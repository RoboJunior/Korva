"""Base interfaces and helpers shared across language AST extractors."""

from __future__ import annotations

import math
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field

from korva.core.models import EdgeRecord, NodeRecord, RawRefRecord

TYPE_IDENT_RE = re.compile(r"\b[A-Z][A-Za-z0-9_]*\b")
BUILTIN_TYPES = frozenset(
    {
        "Any",
        "Callable",
        "Dict",
        "FrozenSet",
        "Iterable",
        "Iterator",
        "List",
        "Literal",
        "Mapping",
        "None",
        "Optional",
        "Sequence",
        "Set",
        "Tuple",
        "Union",
        "Promise",
        "Record",
        "Partial",
        "Required",
        "Readonly",
        "Array",
        "Map",
        "Date",
        "Error",
        "Object",
        "String",
        "Number",
        "Boolean",
    }
)


@dataclass
class ExtractedFile:
    """Pass-1 deterministic AST extraction result for a single source file."""

    nodes: list[NodeRecord] = field(default_factory=list)
    direct_edges: list[EdgeRecord] = field(default_factory=list)
    raw_refs: list[RawRefRecord] = field(default_factory=list)


class BaseLanguageExtractor(ABC):
    """Abstract base class for Tree-sitter language AST extractors."""

    language: str
    extensions: tuple[str, ...]

    @abstractmethod
    def extract(self, rel_path: str, source: bytes) -> ExtractedFile:
        """Parse `source` for `rel_path` and return structural nodes and raw refs."""


def estimate_tokens(byte_length: int) -> int:
    """Estimate token count for a source snippet using the ~4 chars/token heuristic."""
    return max(1, math.ceil(byte_length / 4))


def extract_named_types(annotation: str) -> list[str]:
    """Extract custom PascalCase type identifiers from a type annotation string."""
    found = [
        ident
        for ident in TYPE_IDENT_RE.findall(annotation)
        if ident not in BUILTIN_TYPES
    ]
    return list(dict.fromkeys(found))


def infer_layer(rel_path: str) -> str:
    """Infer an architectural layer tag from a repository-relative file path."""
    lower = rel_path.lower()
    parts = set(lower.split("/"))
    if (
        "tests" in parts
        or "test" in parts
        or "__tests__" in parts
        or lower.endswith(("_test.py", ".test.ts", ".spec.ts", ".test.js", ".spec.js"))
    ):
        return "tests"
    if parts & {"api", "routes", "routers", "controllers", "endpoints", "http"}:
        return "api"
    if parts & {"services", "service", "usecases", "workflows"}:
        return "service"
    if parts & {"domain", "models", "schemas", "entities"}:
        return "domain"
    if parts & {"infra", "infrastructure", "repositories", "repo", "db", "adapters"}:
        return "infra"
    if parts & {"cli", "commands"}:
        return "cli"
    if parts & {"core", "graph", "utils", "common", "shared"}:
        return "core"
    return "app"

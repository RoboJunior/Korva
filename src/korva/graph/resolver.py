"""Pass-2 deterministic symbol linker for cross-file graph edges and hub metrics."""

from __future__ import annotations

from collections import defaultdict
from typing import Any

from korva.core.models import EdgeRecord
from korva.graph.store import GraphStore


class GraphLinker:
    """Resolves Pass-1 `raw_refs` into typed cross-file edges with confidence scores."""

    def __init__(self, store: GraphStore) -> None:
        self._store = store

    def resolve_all(self) -> dict[str, int]:
        """Resolve all stored raw refs, replace Pass-2 edges, and recompute degrees."""
        nodes = self._store.list_code_nodes_for_lookup()
        all_ids: set[str] = {n["id"] for n in nodes}
        test_ids: set[str] = {n["id"] for n in nodes if n["kind"] == "test"}

        module_by_dotted: dict[str, str] = {}
        symbols_by_module_and_name: dict[tuple[str, str], str] = {}
        symbols_by_name: dict[str, list[str]] = defaultdict(list)
        methods_by_class_and_name: dict[tuple[str, str], list[str]] = defaultdict(list)

        for n in nodes:
            if n["kind"] == "module":
                qname = n["qualified_name"]
                module_by_dotted[qname] = n["id"]
                if qname.startswith("src."):
                    module_by_dotted[qname.removeprefix("src.")] = n["id"]
                if n["file_path"]:
                    stem = n["file_path"].rsplit(".", 1)[0].replace("/", ".")
                    module_by_dotted[stem] = n["id"]
                    if stem.startswith("src."):
                        module_by_dotted[stem.removeprefix("src.")] = n["id"]
            else:
                symbols_by_name[n["name"]].append(n["id"])
                if n["file_path"]:
                    mod_id = f"mod:{n['file_path']}"
                    symbols_by_module_and_name[(mod_id, n["name"])] = n["id"]
                if "::" in n["qualified_name"]:
                    local_qual = n["qualified_name"].split("::", 1)[1]
                    symbols_by_name[local_qual].append(n["id"])
                    if "." in local_qual:
                        cls_part, meth_part = local_qual.split(".", 1)
                        methods_by_class_and_name[(cls_part, meth_part)].append(n["id"])

        raw_refs = list(self._store.iter_raw_refs())
        import_tables: dict[str, dict[str, str]] = defaultdict(dict)
        resolved_edges: list[EdgeRecord] = []

        # Step 1: Resolve imports first so per-file alias tables are complete
        for ref in raw_refs:
            if ref["ref_kind"] != "import":
                continue
            self._resolve_import_ref(
                ref,
                module_by_dotted,
                symbols_by_module_and_name,
                import_tables,
                resolved_edges,
            )

        # Step 2: Resolve calls, bases, types, raises, and env vars
        for ref in raw_refs:
            kind = ref["ref_kind"]
            if kind == "import":
                continue
            source_id = ref["source_id"]
            line_no = int(ref["line_no"] or 0)

            if kind == "env":
                env_id = f"env:{ref['raw_name']}"
                self._store.ensure_virtual_node(
                    env_id, "env_var", ref["raw_name"], {"key_name": ref["raw_name"]}
                )
                resolved_edges.append(
                    EdgeRecord(
                        source_id=source_id,
                        target_id=env_id,
                        relation="READS_ENV",
                        confidence=1.0,
                        callsite_line=line_no,
                    )
                )
                continue

            file_imports = import_tables.get(ref["file_path"], {})
            candidate = ref["alias_hint"] or ref["raw_name"]
            target_id, confidence = self._resolve_symbol(
                candidate=candidate,
                file_path=ref["file_path"],
                file_imports=file_imports,
                all_ids=all_ids,
                symbols_by_module_and_name=symbols_by_module_and_name,
                symbols_by_name=symbols_by_name,
                methods_by_class_and_name=methods_by_class_and_name,
            )
            if not target_id or target_id == source_id:
                continue

            relation = self._edge_relation(kind, source_id in test_ids)
            resolved_edges.append(
                EdgeRecord(
                    source_id=source_id,
                    target_id=target_id,
                    relation=relation,
                    confidence=confidence,
                    callsite_line=line_no,
                )
            )

        self._store.replace_resolved_edges(resolved_edges)
        self._store.recompute_node_degrees()
        return {"resolved_edges": len(resolved_edges)}

    def _resolve_import_ref(
        self,
        ref: dict[str, Any],
        module_by_dotted: dict[str, str],
        symbols_by_module_and_name: dict[tuple[str, str], str],
        import_tables: dict[str, dict[str, str]],
        resolved_edges: list[EdgeRecord],
    ) -> None:
        raw_name = str(ref["raw_name"])
        alias = str(ref["alias_hint"] or "")
        file_path = str(ref["file_path"])
        source_id = str(ref["source_id"])
        line_no = int(ref["line_no"] or 0)

        if "::" in raw_name:
            mod_name, sym_name = raw_name.split("::", 1)
            mod_id = self._match_module(mod_name, module_by_dotted)
            if mod_id:
                resolved_edges.append(
                    EdgeRecord(
                        source_id=source_id,
                        target_id=mod_id,
                        relation="IMPORTS_MODULE",
                        confidence=1.0,
                        callsite_line=line_no,
                    )
                )
                sym_id = symbols_by_module_and_name.get((mod_id, sym_name))
                if sym_id:
                    resolved_edges.append(
                        EdgeRecord(
                            source_id=source_id,
                            target_id=sym_id,
                            relation="IMPORTS_SYMBOL",
                            confidence=1.0,
                            callsite_line=line_no,
                        )
                    )
                    import_tables[file_path][alias or sym_name] = sym_id
                else:
                    sub_mod = self._match_module(
                        f"{mod_name}.{sym_name}", module_by_dotted
                    )
                    if sub_mod:
                        import_tables[file_path][alias or sym_name] = sub_mod
                        resolved_edges.append(
                            EdgeRecord(
                                source_id=source_id,
                                target_id=sub_mod,
                                relation="IMPORTS_MODULE",
                                confidence=1.0,
                                callsite_line=line_no,
                            )
                        )
                return
            ext_pkg = mod_name.split(".")[0]
        else:
            mod_id = self._match_module(raw_name, module_by_dotted)
            if mod_id:
                resolved_edges.append(
                    EdgeRecord(
                        source_id=source_id,
                        target_id=mod_id,
                        relation="IMPORTS_MODULE",
                        confidence=1.0,
                        callsite_line=line_no,
                    )
                )
                import_tables[file_path][alias or raw_name.split(".")[-1]] = mod_id
                return
            ext_pkg = raw_name.split(".")[0]

        if ext_pkg:
            ext_id = f"ext:{ext_pkg}"
            resolved_edges.append(
                EdgeRecord(
                    source_id=source_id,
                    target_id=ext_id,
                    relation="DEPENDS_EXTERNAL",
                    confidence=1.0,
                    callsite_line=line_no,
                )
            )

    @staticmethod
    def _match_module(mod_name: str, module_by_dotted: dict[str, str]) -> str | None:
        if mod_name in module_by_dotted:
            return module_by_dotted[mod_name]
        if f"src.{mod_name}" in module_by_dotted:
            return module_by_dotted[f"src.{mod_name}"]
        return None

    @staticmethod
    def _resolve_symbol(
        *,
        candidate: str,
        file_path: str,
        file_imports: dict[str, str],
        all_ids: set[str],
        symbols_by_module_and_name: dict[tuple[str, str], str],
        symbols_by_name: dict[str, list[str]],
        methods_by_class_and_name: dict[tuple[str, str], list[str]],
    ) -> tuple[str | None, float]:
        # 1. Exact symbol in the same file
        same_file = f"sym:{file_path}::{candidate}"
        if same_file in all_ids:
            return same_file, 1.0

        # 2. Direct match through file import alias table
        parts = candidate.split(".")
        head = parts[0]
        if head in file_imports:
            imported = file_imports[head]
            if len(parts) == 1:
                return imported, 1.0
            rest = ".".join(parts[1:])
            if imported.startswith("mod:"):
                sym = symbols_by_module_and_name.get((imported, rest))
                if sym:
                    return sym, 1.0
            else:
                member = f"{imported}.{rest}"
                if member in all_ids:
                    return member, 1.0

        # 3. Class.method lookup (e.g. from typed self.attr hint)
        if len(parts) == 2:
            meth_matches = methods_by_class_and_name.get((parts[0], parts[1]), [])
            if len(meth_matches) == 1:
                return meth_matches[0], 0.9

        # 4. Unique repo-wide symbol name (scoped heuristic)
        matches = symbols_by_name.get(candidate, [])
        if len(matches) == 1:
            return matches[0], 0.7
        return None, 0.0

    @staticmethod
    def _edge_relation(ref_kind: str, is_test_source: bool) -> str:
        if ref_kind == "call":
            return "TESTS" if is_test_source else "CALLS"
        mapping = {
            "base": "INHERITS",
            "type": "USES_TYPE",
            "raise": "RAISES",
        }
        return mapping.get(ref_kind, "CALLS")

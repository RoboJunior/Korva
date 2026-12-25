"""Rich Tree-sitter AST extractor for Python source files."""

from __future__ import annotations

import re
from pathlib import Path

import tree_sitter_python as tspython
from tree_sitter import Language, Node, Parser

from korva.core.models import EdgeRecord, NodeRecord, RawRefRecord
from korva.graph.languages.base import (
    BaseLanguageExtractor,
    ExtractedFile,
    estimate_tokens,
    extract_named_types,
)

PY_LANGUAGE = Language(tspython.language())

ROUTE_DECORATOR_RE = re.compile(
    r"@[\w.]+\.(get|post|put|patch|delete|options|head|route|api_route)\s*"
    r"\(\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)
MODEL_BASES = frozenset(
    {"BaseModel", "Base", "DeclarativeBase", "SQLModel", "Model", "TypedDict"}
)
BRANCH_NODES = frozenset(
    {
        "if_statement",
        "elif_clause",
        "for_statement",
        "while_statement",
        "except_clause",
        "boolean_operator",
        "conditional_expression",
        "match_statement",
        "case_clause",
    }
)


def _node_text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")


def _clean_docstring(raw: str) -> str:
    stripped = raw.strip()
    for quote in ('"""', "'''", '"', "'"):
        if stripped.startswith(quote) and stripped.endswith(quote):
            stripped = stripped[len(quote) : -len(quote)]
            break
    return " ".join(stripped.split())[:360]


class PythonAstExtractor(BaseLanguageExtractor):
    """Extracts Python modules, classes, methods, endpoints, models, and refs."""

    language = "python"
    extensions = (".py",)

    def __init__(self) -> None:
        self._parser = Parser(PY_LANGUAGE)

    def extract(self, rel_path: str, source: bytes) -> ExtractedFile:
        """Parse a Python module and emit rich structural nodes and Pass-1 refs."""
        tree = self._parser.parse(source)
        root = tree.root_node
        out = ExtractedFile()

        mod_id = f"mod:{rel_path}"
        parent_dir = Path(rel_path).parent.as_posix()
        pkg_id = f"pkg:{'.' if parent_dir == '' else parent_dir}"
        dotted = self._rel_path_to_dotted(rel_path)

        out.nodes.append(
            NodeRecord(
                id=mod_id,
                kind="module",
                name=Path(rel_path).stem,
                qualified_name=dotted,
                parent_id=pkg_id,
                file_path=rel_path,
                start_line=1,
                end_line=root.end_point.row + 1,
                summary=self._extract_docstring(root, source),
                metadata={"language": "python"},
                token_estimate=estimate_tokens(len(source)),
            )
        )

        for child in root.children:
            if child.type == "import_statement":
                self._extract_import_stmt(child, rel_path, mod_id, source, out)
            elif child.type == "import_from_statement":
                self._extract_from_import(child, rel_path, mod_id, source, out)
            elif child.type in (
                "class_definition",
                "function_definition",
                "decorated_definition",
            ):
                self._extract_definition(child, rel_path, mod_id, source, out)

        return out

    def _extract_import_stmt(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        line_no = node.start_point.row + 1
        for child in node.named_children:
            if child.type == "dotted_name":
                target = _node_text(child, source)
                alias = target.split(".")[0]
                out.raw_refs.append(
                    RawRefRecord(
                        file_path=rel_path,
                        source_id=mod_id,
                        ref_kind="import",
                        raw_name=target,
                        alias_hint=alias,
                        line_no=line_no,
                    )
                )
            elif child.type == "aliased_import":
                name_node = child.child_by_field_name("name")
                alias_node = child.child_by_field_name("alias")
                if name_node:
                    target = _node_text(name_node, source)
                    alias = (
                        _node_text(alias_node, source)
                        if alias_node
                        else target.split(".")[0]
                    )
                    out.raw_refs.append(
                        RawRefRecord(
                            file_path=rel_path,
                            source_id=mod_id,
                            ref_kind="import",
                            raw_name=target,
                            alias_hint=alias,
                            line_no=line_no,
                        )
                    )

    def _extract_from_import(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        line_no = node.start_point.row + 1
        module_node = node.child_by_field_name("module_name")
        if not module_node:
            return
        raw_mod = _node_text(module_node, source)
        resolved_mod = self._resolve_relative_module(rel_path, raw_mod)

        seen_module = False
        for child in node.named_children:
            if child == module_node:
                seen_module = True
                continue
            if not seen_module:
                continue
            if child.type == "dotted_name":
                sym = _node_text(child, source)
                out.raw_refs.append(
                    RawRefRecord(
                        file_path=rel_path,
                        source_id=mod_id,
                        ref_kind="import",
                        raw_name=f"{resolved_mod}::{sym}",
                        alias_hint=sym,
                        line_no=line_no,
                    )
                )
            elif child.type == "aliased_import":
                name_node = child.child_by_field_name("name")
                alias_node = child.child_by_field_name("alias")
                if name_node:
                    sym = _node_text(name_node, source)
                    alias = _node_text(alias_node, source) if alias_node else sym
                    out.raw_refs.append(
                        RawRefRecord(
                            file_path=rel_path,
                            source_id=mod_id,
                            ref_kind="import",
                            raw_name=f"{resolved_mod}::{sym}",
                            alias_hint=alias,
                            line_no=line_no,
                        )
                    )

    def _extract_definition(
        self,
        node: Node,
        rel_path: str,
        parent_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        decorators, actual = self._unwrap_decorated(node, source)
        if actual.type == "class_definition":
            self._extract_class(
                node, actual, decorators, rel_path, parent_id, source, out
            )
        elif actual.type == "function_definition":
            self._extract_callable(
                node,
                actual,
                decorators,
                rel_path,
                parent_id,
                class_name=None,
                source=source,
                out=out,
                self_types={},
            )

    def _extract_class(
        self,
        outer: Node,
        actual: Node,
        decorators: list[str],
        rel_path: str,
        parent_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        name_node = actual.child_by_field_name("name")
        if not name_node:
            return
        name = _node_text(name_node, source)
        cls_id = f"sym:{rel_path}::{name}"
        bases = self._extract_bases(actual, source)
        fields = self._extract_class_fields(actual, source)
        is_exception = name.endswith(("Error", "Exception")) or any(
            b.endswith(("Error", "Exception")) for b in bases
        )
        is_model = any(b.split(".")[-1] in MODEL_BASES for b in bases) or any(
            "dataclass" in dec for dec in decorators
        )
        kind = "exception" if is_exception else ("data_model" if is_model else "class")
        sig = f"class {name}({', '.join(bases)})" if bases else f"class {name}"

        out.nodes.append(
            NodeRecord(
                id=cls_id,
                kind=kind,  # type: ignore[arg-type]
                name=name,
                qualified_name=f"{rel_path}::{name}",
                parent_id=parent_id,
                file_path=rel_path,
                start_line=outer.start_point.row + 1,
                end_line=outer.end_point.row + 1,
                signature=sig,
                summary=self._extract_docstring(actual, source),
                metadata={
                    "bases": bases,
                    "decorators": decorators,
                    "fields": fields,
                },
                token_estimate=estimate_tokens(outer.end_byte - outer.start_byte),
            )
        )
        out.direct_edges.append(
            EdgeRecord(
                source_id=parent_id,
                target_id=cls_id,
                relation="CONTAINS",
                callsite_line=outer.start_point.row + 1,
            )
        )

        for base in bases:
            out.raw_refs.append(
                RawRefRecord(
                    file_path=rel_path,
                    source_id=cls_id,
                    ref_kind="base",
                    raw_name=base,
                    line_no=outer.start_point.row + 1,
                )
            )
        for field_type in fields.values():
            for tname in extract_named_types(field_type):
                out.raw_refs.append(
                    RawRefRecord(
                        file_path=rel_path,
                        source_id=cls_id,
                        ref_kind="type",
                        raw_name=tname,
                        line_no=outer.start_point.row + 1,
                    )
                )

        # Pre-scan __init__ so all sibling methods see self.<attr> type bindings
        self_types: dict[str, str] = {
            fname: types[0]
            for fname, ftype in fields.items()
            if (types := extract_named_types(ftype))
        }
        body = actual.child_by_field_name("body")
        if not body:
            return

        methods: list[tuple[Node, Node, list[str]]] = []
        for member in body.children:
            if member.type in ("function_definition", "decorated_definition"):
                m_decs, m_actual = self._unwrap_decorated(member, source)
                if m_actual.type == "function_definition":
                    m_name_node = m_actual.child_by_field_name("name")
                    if m_name_node and _node_text(m_name_node, source) == "__init__":
                        self_types.update(
                            self._extract_init_self_types(m_actual, source)
                        )
                    methods.append((member, m_actual, m_decs))

        for member, m_actual, m_decs in methods:
            self._extract_callable(
                member,
                m_actual,
                m_decs,
                rel_path,
                cls_id,
                class_name=name,
                source=source,
                out=out,
                self_types=self_types,
            )

    def _extract_callable(
        self,
        outer: Node,
        actual: Node,
        decorators: list[str],
        rel_path: str,
        parent_id: str,
        *,
        class_name: str | None,
        source: bytes,
        out: ExtractedFile,
        self_types: dict[str, str],
    ) -> None:
        name_node = actual.child_by_field_name("name")
        if not name_node:
            return
        name = _node_text(name_node, source)
        params_node = actual.child_by_field_name("parameters")
        ret_node = actual.child_by_field_name("return_type")
        params_txt = _node_text(params_node, source) if params_node else "()"
        ret_txt = _node_text(ret_node, source) if ret_node else ""
        is_async = _node_text(actual, source).lstrip().startswith("async ")

        qual = f"{class_name}.{name}" if class_name else name
        sym_id = f"sym:{rel_path}::{qual}"
        is_test = name.startswith("test_") and "test" in rel_path.lower()
        kind = "test" if is_test else ("method" if class_name else "function")
        sig = (
            f"{'async ' if is_async else ''}def {name}{params_txt}"
            f"{f' -> {ret_txt}' if ret_txt else ''}"
        )

        param_types = self._extract_param_types(params_node, source)
        out.nodes.append(
            NodeRecord(
                id=sym_id,
                kind=kind,  # type: ignore[arg-type]
                name=name,
                qualified_name=f"{rel_path}::{qual}",
                parent_id=parent_id,
                file_path=rel_path,
                start_line=outer.start_point.row + 1,
                end_line=outer.end_point.row + 1,
                signature=sig,
                summary=self._extract_docstring(actual, source),
                metadata={
                    "decorators": decorators,
                    "is_async": is_async,
                    "visibility": "private" if name.startswith("_") else "public",
                    "param_types": param_types,
                    "return_type": ret_txt,
                },
                complexity=self._compute_complexity(actual),
                token_estimate=estimate_tokens(outer.end_byte - outer.start_byte),
            )
        )
        out.direct_edges.append(
            EdgeRecord(
                source_id=parent_id,
                target_id=sym_id,
                relation="HAS_METHOD" if class_name else "CONTAINS",
                callsite_line=outer.start_point.row + 1,
            )
        )

        for dec in decorators:
            match = ROUTE_DECORATOR_RE.search(dec)
            if match:
                method = match.group(1).upper()
                route_path = match.group(2)
                ep_id = f"ep:{method}:{route_path}"
                out.nodes.append(
                    NodeRecord(
                        id=ep_id,
                        kind="endpoint",
                        name=f"{method} {route_path}",
                        qualified_name=ep_id,
                        parent_id=parent_id,
                        file_path=rel_path,
                        start_line=outer.start_point.row + 1,
                        end_line=outer.end_point.row + 1,
                        signature=dec,
                        summary=self._extract_docstring(actual, source),
                        metadata={"http_method": method, "route_path": route_path},
                        token_estimate=25,
                    )
                )
                out.direct_edges.append(
                    EdgeRecord(
                        source_id=ep_id,
                        target_id=sym_id,
                        relation="HANDLED_BY",
                        callsite_line=outer.start_point.row + 1,
                    )
                )

        # Type references from signature
        all_type_strings = list(param_types.values()) + ([ret_txt] if ret_txt else [])
        for raw_type in all_type_strings:
            for tname in extract_named_types(raw_type):
                out.raw_refs.append(
                    RawRefRecord(
                        file_path=rel_path,
                        source_id=sym_id,
                        ref_kind="type",
                        raw_name=tname,
                        line_no=outer.start_point.row + 1,
                    )
                )

        local_types = {
            pname: types[0]
            for pname, ptype in param_types.items()
            if (types := extract_named_types(ptype))
        }
        self._walk_body(
            actual.child_by_field_name("body"),
            rel_path,
            sym_id,
            source,
            self_types,
            local_types,
            out,
        )

    def _walk_body(
        self,
        body: Node | None,
        rel_path: str,
        sym_id: str,
        source: bytes,
        self_types: dict[str, str],
        local_types: dict[str, str],
        out: ExtractedFile,
    ) -> None:
        if not body:
            return
        stack: list[Node] = [body]
        while stack:
            cur = stack.pop()
            line_no = cur.start_point.row + 1
            if cur.type == "call":
                self._extract_call_ref(
                    cur, rel_path, sym_id, source, self_types, local_types, line_no, out
                )
            elif cur.type == "subscript":
                text = _node_text(cur, source)
                if text.startswith("os.environ["):
                    key_match = re.search(r"\[\s*['\"]([^'\"]+)['\"]\s*\]", text)
                    if key_match:
                        out.raw_refs.append(
                            RawRefRecord(
                                file_path=rel_path,
                                source_id=sym_id,
                                ref_kind="env",
                                raw_name=key_match.group(1),
                                line_no=line_no,
                            )
                        )
            elif cur.type == "raise_statement" and cur.named_children:
                exc = _node_text(cur.named_children[0], source).split("(")[0].strip()
                if exc:
                    out.raw_refs.append(
                        RawRefRecord(
                            file_path=rel_path,
                            source_id=sym_id,
                            ref_kind="raise",
                            raw_name=exc,
                            line_no=line_no,
                        )
                    )
            stack.extend(cur.children)

    def _extract_call_ref(
        self,
        call_node: Node,
        rel_path: str,
        sym_id: str,
        source: bytes,
        self_types: dict[str, str],
        local_types: dict[str, str],
        line_no: int,
        out: ExtractedFile,
    ) -> None:
        fn_node = call_node.child_by_field_name("function")
        if not fn_node:
            return
        call_text = _node_text(fn_node, source)
        if call_text in ("os.getenv", "os.environ.get", "getenv"):
            args = call_node.child_by_field_name("arguments")
            if args and args.named_children:
                key = _node_text(args.named_children[0], source).strip("\"'")
                if key:
                    out.raw_refs.append(
                        RawRefRecord(
                            file_path=rel_path,
                            source_id=sym_id,
                            ref_kind="env",
                            raw_name=key,
                            line_no=line_no,
                        )
                    )
            return

        alias_hint = ""
        if call_text.startswith("self."):
            parts = call_text.split(".")
            if len(parts) == 3 and parts[1] in self_types:
                alias_hint = f"{self_types[parts[1]]}.{parts[2]}"
        elif "." in call_text:
            head, rest = call_text.split(".", 1)
            if head in local_types:
                alias_hint = f"{local_types[head]}.{rest}"

        out.raw_refs.append(
            RawRefRecord(
                file_path=rel_path,
                source_id=sym_id,
                ref_kind="call",
                raw_name=call_text,
                alias_hint=alias_hint,
                line_no=line_no,
            )
        )

    @staticmethod
    def _unwrap_decorated(node: Node, source: bytes) -> tuple[list[str], Node]:
        if node.type != "decorated_definition":
            return [], node
        decorators: list[str] = []
        actual = node
        for child in node.children:
            if child.type == "decorator":
                decorators.append(_node_text(child, source).strip())
            elif child.type in ("class_definition", "function_definition"):
                actual = child
        return decorators, actual

    @staticmethod
    def _extract_docstring(node: Node, source: bytes) -> str:
        body = node.child_by_field_name("body") or node
        for child in body.children:
            if (
                child.type == "expression_statement"
                and child.children
                and child.children[0].type == "string"
            ):
                return _clean_docstring(_node_text(child.children[0], source))
            if child.type not in ("comment", "newline"):
                break
        return ""

    @staticmethod
    def _extract_bases(cls_node: Node, source: bytes) -> list[str]:
        superclasses = cls_node.child_by_field_name("superclasses")
        if not superclasses:
            return []
        bases = []
        for child in superclasses.named_children:
            if child.type in ("identifier", "attribute", "subscript"):
                bases.append(_node_text(child, source).split("[")[0])
        return bases

    @staticmethod
    def _extract_class_fields(cls_node: Node, source: bytes) -> dict[str, str]:
        fields: dict[str, str] = {}
        body = cls_node.child_by_field_name("body")
        if not body:
            return fields
        for child in body.children:
            if child.type == "expression_statement" and child.children:
                inner = child.children[0]
                if inner.type == "assignment":
                    left = inner.child_by_field_name("left")
                    type_node = inner.child_by_field_name("type")
                    if left and type_node:
                        fields[_node_text(left, source)] = _node_text(type_node, source)
        return fields

    @staticmethod
    def _extract_param_types(params_node: Node | None, source: bytes) -> dict[str, str]:
        result: dict[str, str] = {}
        if not params_node:
            return result
        for child in params_node.named_children:
            if child.type in ("typed_parameter", "typed_default_parameter"):
                type_node = child.child_by_field_name("type")
                name_node = child.child_by_field_name("name")
                if not name_node and child.named_children:
                    name_node = child.named_children[0]
                if name_node and type_node:
                    result[_node_text(name_node, source)] = _node_text(
                        type_node, source
                    )
        return result

    def _extract_init_self_types(
        self, init_node: Node, source: bytes
    ) -> dict[str, str]:
        param_types = self._extract_param_types(
            init_node.child_by_field_name("parameters"), source
        )
        resolved_params = {
            pname: types[0]
            for pname, ptype in param_types.items()
            if (types := extract_named_types(ptype))
        }
        bindings: dict[str, str] = {}
        body = init_node.child_by_field_name("body")
        if not body:
            return bindings
        for child in body.children:
            if child.type == "expression_statement" and child.children:
                assign = child.children[0]
                if assign.type == "assignment":
                    left = assign.child_by_field_name("left")
                    right = assign.child_by_field_name("right")
                    type_node = assign.child_by_field_name("type")
                    if left and _node_text(left, source).startswith("self."):
                        attr = _node_text(left, source).split(".", 1)[1]
                        if type_node:
                            types = extract_named_types(_node_text(type_node, source))
                            if types:
                                bindings[attr] = types[0]
                        elif right:
                            rhs = _node_text(right, source).strip()
                            if rhs in resolved_params:
                                bindings[attr] = resolved_params[rhs]
        return bindings

    @staticmethod
    def _compute_complexity(node: Node) -> int:
        score = 1
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.type in BRANCH_NODES:
                score += 1
            stack.extend(cur.children)
        return score

    @staticmethod
    def _rel_path_to_dotted(rel_path: str) -> str:
        clean = rel_path.removesuffix(".py")
        if clean.endswith("/__init__"):
            clean = clean[: -len("/__init__")]
        return clean.replace("/", ".")

    @staticmethod
    def _resolve_relative_module(rel_path: str, raw_mod: str) -> str:
        if not raw_mod.startswith("."):
            return raw_mod
        dots = len(raw_mod) - len(raw_mod.lstrip("."))
        remainder = raw_mod.lstrip(".")
        parts = Path(rel_path).parent.as_posix().split("/")
        parts = [p for p in parts if p and p != "."]
        up = max(0, dots - 1)
        base_parts = parts[: len(parts) - up] if up <= len(parts) else []
        if remainder:
            base_parts.extend(remainder.split("."))
        return ".".join(base_parts)

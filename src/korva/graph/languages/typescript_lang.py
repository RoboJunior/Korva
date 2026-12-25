"""Rich Tree-sitter AST extractor for TypeScript and JavaScript source files."""

from __future__ import annotations

import re
from pathlib import Path

import tree_sitter_javascript as tsjavascript
import tree_sitter_typescript as tstypescript
from tree_sitter import Language, Node, Parser

from korva.core.models import EdgeRecord, NodeRecord, RawRefRecord
from korva.graph.languages.base import (
    BaseLanguageExtractor,
    ExtractedFile,
    estimate_tokens,
    extract_named_types,
)

TS_LANGUAGE = Language(tstypescript.language_typescript())
TSX_LANGUAGE = Language(tstypescript.language_tsx())
JS_LANGUAGE = Language(tsjavascript.language())

ROUTE_CALL_RE = re.compile(
    r"^(?:app|router)\.(get|post|put|patch|delete)\s*\(\s*['\"]([^'\"]+)['\"]",
    re.IGNORECASE,
)
BRANCH_NODES = frozenset(
    {
        "if_statement",
        "for_statement",
        "for_in_statement",
        "while_statement",
        "catch_clause",
        "ternary_expression",
        "switch_case",
        "binary_expression",
    }
)


def _node_text(node: Node, source: bytes) -> str:
    return source[node.start_byte : node.end_byte].decode("utf-8", errors="ignore")


class TypeScriptAstExtractor(BaseLanguageExtractor):
    """Extracts TS/JS modules, classes, interfaces, methods, routes, and refs."""

    language = "typescript"
    extensions = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")

    def __init__(self) -> None:
        self._parsers = {
            ".ts": Parser(TS_LANGUAGE),
            ".tsx": Parser(TSX_LANGUAGE),
            ".js": Parser(JS_LANGUAGE),
            ".jsx": Parser(JS_LANGUAGE),
            ".mjs": Parser(JS_LANGUAGE),
            ".cjs": Parser(JS_LANGUAGE),
        }

    def extract(self, rel_path: str, source: bytes) -> ExtractedFile:
        """Parse a TypeScript or JavaScript file into graph nodes and raw refs."""
        ext = Path(rel_path).suffix.lower()
        parser = self._parsers.get(ext, self._parsers[".ts"])
        tree = parser.parse(source)
        root = tree.root_node
        out = ExtractedFile()

        mod_id = f"mod:{rel_path}"
        parent_dir = Path(rel_path).parent.as_posix()
        pkg_id = f"pkg:{'.' if parent_dir == '' else parent_dir}"

        out.nodes.append(
            NodeRecord(
                id=mod_id,
                kind="module",
                name=Path(rel_path).stem,
                qualified_name=rel_path.rsplit(".", 1)[0].replace("/", "."),
                parent_id=pkg_id,
                file_path=rel_path,
                start_line=1,
                end_line=root.end_point.row + 1,
                metadata={
                    "language": "typescript" if ext in (".ts", ".tsx") else "javascript"
                },
                token_estimate=estimate_tokens(len(source)),
            )
        )

        for child in root.children:
            self._visit_top_level(child, rel_path, mod_id, source, out)

        return out

    def _visit_top_level(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        if node.type == "import_statement":
            self._extract_import(node, rel_path, mod_id, source, out)
            return
        if node.type == "export_statement":
            for child in node.named_children:
                self._visit_top_level(child, rel_path, mod_id, source, out)
            return
        if node.type == "class_declaration":
            self._extract_class(node, rel_path, mod_id, source, out)
        elif node.type in ("interface_declaration", "type_alias_declaration"):
            self._extract_type_model(node, rel_path, mod_id, source, out)
        elif node.type == "function_declaration":
            self._extract_function(node, rel_path, mod_id, None, source, out)
        elif node.type == "lexical_declaration":
            self._extract_const_arrow(node, rel_path, mod_id, source, out)
        elif node.type == "expression_statement":
            self._extract_top_expr(node, rel_path, mod_id, source, out)

    def _extract_import(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        src_node = node.child_by_field_name("source")
        if not src_node:
            return
        raw_src = _node_text(src_node, source).strip("\"'")
        resolved_mod = self._resolve_ts_module(rel_path, raw_src)
        line_no = node.start_point.row + 1

        specifiers: list[tuple[str, str]] = []
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.type == "import_specifier":
                name_n = cur.child_by_field_name("name")
                alias_n = cur.child_by_field_name("alias")
                if name_n:
                    orig = _node_text(name_n, source)
                    alias = _node_text(alias_n, source) if alias_n else orig
                    specifiers.append((orig, alias))
            elif cur.type == "import_clause":
                for c in cur.named_children:
                    if c.type == "identifier":
                        ident = _node_text(c, source)
                        specifiers.append((ident, ident))
            stack.extend(cur.children)

        if not specifiers:
            out.raw_refs.append(
                RawRefRecord(
                    file_path=rel_path,
                    source_id=mod_id,
                    ref_kind="import",
                    raw_name=resolved_mod,
                    alias_hint=Path(raw_src).stem,
                    line_no=line_no,
                )
            )
            return

        for orig, alias in specifiers:
            out.raw_refs.append(
                RawRefRecord(
                    file_path=rel_path,
                    source_id=mod_id,
                    ref_kind="import",
                    raw_name=f"{resolved_mod}::{orig}",
                    alias_hint=alias,
                    line_no=line_no,
                )
            )

    def _extract_class(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        name_n = node.child_by_field_name("name")
        if not name_n:
            return
        name = _node_text(name_n, source)
        cls_id = f"sym:{rel_path}::{name}"
        out.nodes.append(
            NodeRecord(
                id=cls_id,
                kind="class",
                name=name,
                qualified_name=f"{rel_path}::{name}",
                parent_id=mod_id,
                file_path=rel_path,
                start_line=node.start_point.row + 1,
                end_line=node.end_point.row + 1,
                signature=f"class {name}",
                token_estimate=estimate_tokens(node.end_byte - node.start_byte),
            )
        )
        out.direct_edges.append(
            EdgeRecord(
                source_id=mod_id,
                target_id=cls_id,
                relation="CONTAINS",
                callsite_line=node.start_point.row + 1,
            )
        )
        body = node.child_by_field_name("body")
        if body:
            for member in body.named_children:
                if member.type == "method_definition":
                    self._extract_function(member, rel_path, cls_id, name, source, out)

    def _extract_type_model(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        name_n = node.child_by_field_name("name")
        if not name_n:
            return
        name = _node_text(name_n, source)
        sym_id = f"sym:{rel_path}::{name}"
        out.nodes.append(
            NodeRecord(
                id=sym_id,
                kind="data_model",
                name=name,
                qualified_name=f"{rel_path}::{name}",
                parent_id=mod_id,
                file_path=rel_path,
                start_line=node.start_point.row + 1,
                end_line=node.end_point.row + 1,
                signature=_node_text(node, source).splitlines()[0][:140],
                token_estimate=estimate_tokens(node.end_byte - node.start_byte),
            )
        )
        out.direct_edges.append(
            EdgeRecord(
                source_id=mod_id,
                target_id=sym_id,
                relation="CONTAINS",
                callsite_line=node.start_point.row + 1,
            )
        )

    def _extract_function(
        self,
        node: Node,
        rel_path: str,
        parent_id: str,
        class_name: str | None,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        name_n = node.child_by_field_name("name")
        if not name_n:
            return
        name = _node_text(name_n, source)
        params_n = node.child_by_field_name("parameters")
        ret_n = node.child_by_field_name("return_type")
        params_txt = _node_text(params_n, source) if params_n else "()"
        ret_txt = _node_text(ret_n, source) if ret_n else ""
        qual = f"{class_name}.{name}" if class_name else name
        sym_id = f"sym:{rel_path}::{qual}"
        kind = "method" if class_name else "function"

        out.nodes.append(
            NodeRecord(
                id=sym_id,
                kind=kind,  # type: ignore[arg-type]
                name=name,
                qualified_name=f"{rel_path}::{qual}",
                parent_id=parent_id,
                file_path=rel_path,
                start_line=node.start_point.row + 1,
                end_line=node.end_point.row + 1,
                signature=f"{name}{params_txt}{ret_txt}",
                complexity=self._complexity(node),
                token_estimate=estimate_tokens(node.end_byte - node.start_byte),
            )
        )
        out.direct_edges.append(
            EdgeRecord(
                source_id=parent_id,
                target_id=sym_id,
                relation="HAS_METHOD" if class_name else "CONTAINS",
                callsite_line=node.start_point.row + 1,
            )
        )

        for tname in extract_named_types(params_txt + " " + ret_txt):
            out.raw_refs.append(
                RawRefRecord(
                    file_path=rel_path,
                    source_id=sym_id,
                    ref_kind="type",
                    raw_name=tname,
                    line_no=node.start_point.row + 1,
                )
            )
        self._walk_body(node.child_by_field_name("body"), rel_path, sym_id, source, out)

    def _extract_const_arrow(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        for decl in node.named_children:
            if decl.type != "variable_declarator":
                continue
            name_n = decl.child_by_field_name("name")
            val_n = decl.child_by_field_name("value")
            if not name_n or not val_n or val_n.type != "arrow_function":
                continue
            name = _node_text(name_n, source)
            sym_id = f"sym:{rel_path}::{name}"
            params_n = val_n.child_by_field_name("parameters")
            params_txt = _node_text(params_n, source) if params_n else "()"
            out.nodes.append(
                NodeRecord(
                    id=sym_id,
                    kind="function",
                    name=name,
                    qualified_name=f"{rel_path}::{name}",
                    parent_id=mod_id,
                    file_path=rel_path,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    signature=f"const {name} = {params_txt} => ...",
                    complexity=self._complexity(val_n),
                    token_estimate=estimate_tokens(node.end_byte - node.start_byte),
                )
            )
            out.direct_edges.append(
                EdgeRecord(
                    source_id=mod_id,
                    target_id=sym_id,
                    relation="CONTAINS",
                    callsite_line=node.start_point.row + 1,
                )
            )
            self._walk_body(
                val_n.child_by_field_name("body"), rel_path, sym_id, source, out
            )

    def _extract_top_expr(
        self,
        node: Node,
        rel_path: str,
        mod_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        text = _node_text(node, source).strip()
        match = ROUTE_CALL_RE.match(text)
        if match:
            method, route_path = match.group(1).upper(), match.group(2)
            ep_id = f"ep:{method}:{route_path}"
            out.nodes.append(
                NodeRecord(
                    id=ep_id,
                    kind="endpoint",
                    name=f"{method} {route_path}",
                    qualified_name=ep_id,
                    parent_id=mod_id,
                    file_path=rel_path,
                    start_line=node.start_point.row + 1,
                    end_line=node.end_point.row + 1,
                    signature=text.splitlines()[0][:120],
                    metadata={"http_method": method, "route_path": route_path},
                    token_estimate=25,
                )
            )
            out.direct_edges.append(
                EdgeRecord(
                    source_id=mod_id,
                    target_id=ep_id,
                    relation="CONTAINS",
                    callsite_line=node.start_point.row + 1,
                )
            )

    def _walk_body(
        self,
        body: Node | None,
        rel_path: str,
        sym_id: str,
        source: bytes,
        out: ExtractedFile,
    ) -> None:
        if not body:
            return
        stack = [body]
        while stack:
            cur = stack.pop()
            line_no = cur.start_point.row + 1
            if cur.type == "call_expression":
                fn_n = cur.child_by_field_name("function")
                if fn_n:
                    out.raw_refs.append(
                        RawRefRecord(
                            file_path=rel_path,
                            source_id=sym_id,
                            ref_kind="call",
                            raw_name=_node_text(fn_n, source),
                            line_no=line_no,
                        )
                    )
            elif cur.type == "member_expression":
                txt = _node_text(cur, source)
                if txt.startswith("process.env."):
                    key = txt.removeprefix("process.env.").split(".")[0]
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
            stack.extend(cur.children)

    @staticmethod
    def _complexity(node: Node) -> int:
        score = 1
        stack = [node]
        while stack:
            cur = stack.pop()
            if cur.type in BRANCH_NODES:
                score += 1
            stack.extend(cur.children)
        return score

    @staticmethod
    def _resolve_ts_module(rel_path: str, raw_src: str) -> str:
        if not raw_src.startswith("."):
            return raw_src
        base = Path(rel_path).parent
        joined = (base / raw_src).as_posix()
        parts: list[str] = []
        for part in joined.split("/"):
            if part in ("", "."):
                continue
            if part == ".." and parts:
                parts.pop()
            else:
                parts.append(part)
        return ".".join(parts)

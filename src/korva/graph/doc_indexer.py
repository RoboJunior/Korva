"""Deterministic document indexer splitting MD, TXT, PDF, and DOCX into graph nodes."""

from __future__ import annotations

import hashlib
import re
from pathlib import Path

from korva.core.git_utils import get_head_commit
from korva.core.models import EdgeRecord, NodeRecord
from korva.core.paths import FactoryPaths
from korva.graph.ast_indexer import IGNORED_DIRS
from korva.graph.languages.base import estimate_tokens
from korva.graph.store import GraphStore

DOC_EXTENSIONS = frozenset({".md", ".markdown", ".txt", ".rst", ".pdf", ".docx"})
HEADING_RE = re.compile(r"^(#{1,4})\s+(.+?)\s*$")
SLUG_RE = re.compile(r"[^a-z0-9]+")


def _slugify(text: str) -> str:
    slug = SLUG_RE.sub("-", text.lower()).strip("-")
    return slug[:60] or "section"


def _extract_pdf_markdown(pdf_path: Path) -> str:
    """Extract plain markdown sections per page from a PDF using optional `pypdf`."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "PDF indexing requires optional dependency 'pypdf'. "
            "Install with: pip install 'korva[docs]'"
        ) from exc

    reader = PdfReader(str(pdf_path))
    parts: list[str] = [f"# {pdf_path.stem}"]
    for idx, page in enumerate(reader.pages, start=1):
        text = (page.extract_text() or "").strip()
        if text:
            parts.append(f"\n## Page {idx}\n{text}")
    return "\n".join(parts) + "\n"


def _extract_docx_markdown(docx_path: Path) -> str:
    """Extract headings and paragraphs from a DOCX file using optional `python-docx`."""
    try:
        from docx import Document
    except ImportError as exc:
        raise RuntimeError(
            "DOCX indexing requires optional dependency 'python-docx'. "
            "Install with: pip install 'korva[docs]'"
        ) from exc

    doc = Document(str(docx_path))
    lines: list[str] = []
    for para in doc.paragraphs:
        text = para.text.strip()
        if not text:
            continue
        style_name = (para.style.name or "").lower() if para.style else ""
        if style_name.startswith("heading "):
            level_str = style_name.removeprefix("heading ").strip()
            level = int(level_str) if level_str.isdigit() else 2
            lines.append(f"{'#' * min(4, max(1, level))} {text}")
        else:
            lines.append(text)
    if not lines:
        return f"# {docx_path.stem}\n"
    return "\n\n".join(lines) + "\n"


def _split_markdown_sections(
    rel_path: str, markdown_text: str, source_hash: str
) -> list[NodeRecord]:
    """Split markdown text into `doc_section` nodes preserving heading hierarchy."""
    lines = markdown_text.splitlines()
    sections: list[tuple[str, str, int, int, list[str]]] = []
    heading_stack: list[tuple[int, str]] = []
    cur_title = Path(rel_path).stem
    cur_path = cur_title
    cur_start = 1
    cur_lines: list[str] = []

    def flush(end_line: int) -> None:
        body = "\n".join(cur_lines).strip()
        if body or sections:
            sections.append((cur_title, cur_path, cur_start, end_line, list(cur_lines)))

    for idx, line in enumerate(lines, start=1):
        match = HEADING_RE.match(line)
        if match:
            if cur_lines:
                flush(idx - 1)
            level = len(match.group(1))
            title = match.group(2).strip()
            while heading_stack and heading_stack[-1][0] >= level:
                heading_stack.pop()
            heading_stack.append((level, title))
            cur_title = title
            cur_path = " > ".join(h[1] for h in heading_stack)
            cur_start = idx
            cur_lines = []
        else:
            cur_lines.append(line)

    flush(max(1, len(lines)))

    nodes: list[NodeRecord] = []
    seen_slugs: dict[str, int] = {}
    for title, heading_path, start_line, end_line, body_lines in sections:
        base_slug = _slugify(title)
        count = seen_slugs.get(base_slug, 0)
        seen_slugs[base_slug] = count + 1
        slug = base_slug if count == 0 else f"{base_slug}-{count + 1}"
        body_text = "\n".join(body_lines).strip()
        nodes.append(
            NodeRecord(
                id=f"doc:{rel_path}#{slug}",
                kind="doc_section",
                name=title,
                qualified_name=f"{rel_path}#{slug}",
                file_path=rel_path,
                start_line=start_line,
                end_line=end_line,
                signature=heading_path,
                summary=body_text[:1200],
                metadata={
                    "heading_path": heading_path,
                    "source_doc": rel_path,
                    "source_hash": source_hash,
                },
                token_estimate=estimate_tokens(len(body_text.encode("utf-8"))),
            )
        )
    return nodes


def discover_doc_files(repo_root: Path, docs_dir: Path | None = None) -> list[Path]:
    """Find documentation files inside `docs_dir` or standard repo locations."""
    search_root = docs_dir.resolve() if docs_dir else repo_root
    matched: list[Path] = []
    if not search_root.exists():
        return matched
    for path in sorted(search_root.rglob("*")):
        if not path.is_file():
            continue
        try:
            rel_parts = path.relative_to(repo_root).parts
        except ValueError:
            rel_parts = path.parts
        if any(part in IGNORED_DIRS or part.startswith(".") for part in rel_parts[:-1]):
            continue
        if path.suffix.lower() in DOC_EXTENSIONS:
            matched.append(path)
    return matched


def refresh_doc_graph(
    paths: FactoryPaths,
    store: GraphStore,
    *,
    docs_dir: Path | None = None,
    full: bool = False,
) -> dict[str, int]:
    """Deterministically ingest documentation files into `doc_section` graph nodes."""
    paths.ensure_local_dirs()
    commit_sha = get_head_commit(paths.repo_root)
    doc_files = discover_doc_files(paths.repo_root, docs_dir=docs_dir)
    current_rel_paths: set[str] = set()

    updated = 0
    skipped = 0
    errors = 0

    for abs_path in doc_files:
        try:
            rel_path = abs_path.relative_to(paths.repo_root).as_posix()
        except ValueError:
            rel_path = abs_path.name
        current_rel_paths.add(rel_path)

        raw_bytes = abs_path.read_bytes()
        digest = hashlib.sha256(raw_bytes).hexdigest()
        if not full and store.get_file_hash(rel_path) == digest:
            skipped += 1
            continue

        ext = abs_path.suffix.lower()
        try:
            if ext == ".pdf":
                text = _extract_pdf_markdown(abs_path)
                cache_path = paths.docs_cache_dir / f"{_slugify(rel_path)}.md"
                cache_path.write_text(text, encoding="utf-8")
            elif ext == ".docx":
                text = _extract_docx_markdown(abs_path)
                cache_path = paths.docs_cache_dir / f"{_slugify(rel_path)}.md"
                cache_path.write_text(text, encoding="utf-8")
            else:
                text = raw_bytes.decode("utf-8", errors="ignore")
        except RuntimeError:
            errors += 1
            continue

        section_nodes = _split_markdown_sections(rel_path, text, digest)
        edges: list[EdgeRecord] = []
        store.replace_file_graph(
            rel_path=rel_path,
            sha256=digest,
            file_type="doc",
            language=ext.lstrip("."),
            layer="docs",
            loc=text.count("\n") + 1,
            commit_sha=commit_sha,
            nodes=section_nodes,
            direct_edges=edges,
            raw_refs=[],
        )
        updated += 1

    removed = 0
    if docs_dir is None:
        for indexed in store.list_indexed_files(file_type="doc"):
            if indexed["path"] not in current_rel_paths:
                store.remove_file(indexed["path"])
                removed += 1

    return {
        "updated_docs": updated,
        "skipped_docs": skipped,
        "removed_docs": removed,
        "doc_errors": errors,
    }

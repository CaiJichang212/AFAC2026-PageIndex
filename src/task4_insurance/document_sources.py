"""Document source resolution for multidomain A-list ingestion.

This module is intentionally decoupled from :mod:`task4_insurance.config` and
:mod:`task4_insurance.domains` at import time so it can be safely imported from
either of them without creating circular imports.
"""

from __future__ import annotations

import html as html_lib
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, TYPE_CHECKING

import pymupdf

if TYPE_CHECKING:  # pragma: no cover - import only for type checking
    from .domains import DomainSpec  # noqa: F401


PARSER_VERSION = "logical-pages-v1"


SourceType = Literal["pdf", "txt", "html"]


# Target length (in characters) for one logical page in TXT/HTML.
_TARGET_PAGE_MIN = 1200
_TARGET_PAGE_MAX = 1800


class DocumentSourceConfig(Protocol):
    domain: str
    raw_doc_dir: Path
    questions_path: Path
    split: str
    domain_spec: Any


@dataclass(frozen=True)
class DocumentSource:
    doc_id: str
    path: Path
    source_type: SourceType


def _resolve_pdf_stem(raw_dir: Path, doc_id: str) -> Path:
    if not raw_dir.exists():
        raise ValueError(
            f"Raw doc directory does not exist: {raw_dir} (doc_id={doc_id!r})"
        )
    matches = [
        p
        for p in raw_dir.iterdir()
        if p.is_file() and p.suffix.lower() == ".pdf" and p.stem == doc_id
    ]
    if len(matches) > 1:
        raise ValueError(
            f"Duplicate doc_id {doc_id!r} in {raw_dir}: "
            f"{[m.name for m in matches]}"
        )
    if not matches:
        raise ValueError(
            f"doc_id {doc_id!r} has no matching PDF in {raw_dir}"
        )
    return matches[0]


def _resolve_question_referenced_mixed(
    raw_dir: Path, doc_id: str, domain: str
) -> DocumentSource:
    txt_path = raw_dir / "txt" / f"{doc_id}.txt"
    if txt_path.is_file():
        return DocumentSource(doc_id=doc_id, path=txt_path, source_type="txt")

    html_path = raw_dir / "html" / f"{doc_id}.html"
    if html_path.is_file():
        return DocumentSource(doc_id=doc_id, path=html_path, source_type="html")

    pdf_path = raw_dir / "attachments" / f"{doc_id}.pdf"
    if pdf_path.is_file():
        return DocumentSource(doc_id=doc_id, path=pdf_path, source_type="pdf")

    raise ValueError(
        f"Unable to resolve doc_id {doc_id!r} for domain {domain!r}: "
        f"no matching txt/html/pdf under {raw_dir}"
    )


def resolve_document_source(
    config: DocumentSourceConfig, doc_id: str
) -> DocumentSource:
    """Locate the canonical source file for ``doc_id`` within ``config``.

    The strategy is dispatched based on ``config.domain_spec.doc_id_strategy``.
    """

    strategy = config.domain_spec.doc_id_strategy
    raw_dir = config.raw_doc_dir

    if strategy == "insurance_range":
        path = raw_dir / f"{doc_id}.pdf"
        return DocumentSource(doc_id=doc_id, path=path, source_type="pdf")

    if strategy == "pdf_stem":
        path = _resolve_pdf_stem(raw_dir, doc_id)
        return DocumentSource(doc_id=doc_id, path=path, source_type="pdf")

    if strategy == "question_referenced_mixed":
        return _resolve_question_referenced_mixed(
            raw_dir, doc_id, config.domain
        )

    raise ValueError(
        f"Unknown doc_id_strategy {strategy!r} for domain {config.domain!r}"
    )


# ---------------------------------------------------------------------------
# Parsing entry point
# ---------------------------------------------------------------------------


def parse_document(
    source: DocumentSource, summary_keywords: tuple[str, ...]
) -> dict[str, Any]:
    """Parse ``source`` into a PageIndex-compatible cached document dict."""

    if source.source_type == "pdf":
        pages = _extract_pdf_pages(source.path)
    elif source.source_type == "txt":
        pages = _extract_txt_pages(source.path)
    elif source.source_type == "html":
        pages = _extract_html_pages(source.path)
    else:  # pragma: no cover - guarded by Literal type
        raise ValueError(
            f"Unsupported source_type {source.source_type!r} for {source.path}"
        )

    if not pages:
        raise ValueError(
            f"Parser produced no pages for source {source.path}"
        )

    page_texts = [page["content"] for page in pages]
    repeated_header_lines = _detect_repeated_header_lines(page_texts)
    structure: list[dict[str, Any]] = []
    for page_num, page_text in enumerate(page_texts, start=1):
        title = _page_title(
            page_text, page_num, skip_lines=repeated_header_lines
        )
        summary = _page_summary(page_text, summary_keywords)
        structure.append(
            {
                "title": title,
                "node_id": str(page_num - 1).zfill(4),
                "start_index": page_num,
                "end_index": page_num,
                "summary": summary,
            }
        )

    return {
        "type": "pdf",
        "source_type": source.source_type,
        "parser_version": PARSER_VERSION,
        "path": str(source.path),
        "doc_name": source.path.name,
        "doc_description": "",
        "page_count": len(pages),
        "pages": pages,
        "structure": structure,
    }


# ---------------------------------------------------------------------------
# PDF extraction (migrated from pageindex_adapter.py)
# ---------------------------------------------------------------------------


def _extract_pdf_pages(source_path: Path) -> list[dict[str, Any]]:
    doc = pymupdf.open(str(source_path))
    try:
        pages = [
            {"page": index + 1, "content": (page.get_text() or "").strip()}
            for index, page in enumerate(doc)
        ]
    finally:
        doc.close()
    if not pages:
        raise ValueError(f"PDF parser produced no pages for {source_path}")
    return pages


def _page_title(
    page_text: str,
    page_num: int,
    *,
    skip_lines: frozenset[str] | None = None,
) -> str:
    skip_lines = skip_lines or frozenset()
    fallback: str | None = None
    for line in page_text.splitlines():
        normalized = _normalize_text(line)
        if not normalized:
            continue
        if normalized in skip_lines:
            continue
        # Prefer the first content line that contains Chinese characters; fall
        # back to the first non-empty / non-skip line (e.g. for English pages
        # or table-only pages).
        if re.search(r"[一-龥]", normalized):
            return normalized[:80]
        if fallback is None:
            fallback = normalized
    if fallback is not None:
        return fallback[:80]
    return f"Page {page_num}"


def _detect_repeated_header_lines(
    page_texts: list[str],
    *,
    min_occurrence_ratio: float = 0.4,
    min_pages: int = 5,
) -> frozenset[str]:
    """Detect header/footer lines that appear as the first non-empty line on many pages.

    For long PDFs (e.g. financial annual reports) the same page header repeats
    on every page, swallowing the title slot and giving every page the same
    structure summary anchor. This helper identifies those repeated first
    lines so callers can skip them when picking a real title.
    """
    if len(page_texts) < min_pages:
        return frozenset()
    counts: dict[str, int] = {}
    for text in page_texts:
        for line in text.splitlines():
            normalized = _normalize_text(line)
            if not normalized:
                continue
            if not _is_header_candidate(normalized):
                break
            counts[normalized] = counts.get(normalized, 0) + 1
            break
    threshold = max(min_pages, int(len(page_texts) * min_occurrence_ratio))
    return frozenset(
        line for line, occurrences in counts.items() if occurrences >= threshold
    )


def _is_header_candidate(line: str) -> bool:
    if len(line) > 60:
        return False
    if not re.search(r"[一-龥]", line):
        return False
    return True


def _page_summary(page_text: str, keywords: tuple[str, ...]) -> str:
    lines = [_normalize_text(line) for line in page_text.splitlines()]
    lines = [line for line in lines if line]
    if not lines:
        return ""

    fragments: list[str] = []
    seen: set[str] = set()

    def add_fragment(fragment: str) -> None:
        if not fragment or fragment in seen:
            return
        seen.add(fragment)
        fragments.append(fragment)

    for line in lines[:3]:
        add_fragment(line[:120])

    for line in lines:
        if _looks_important(line, keywords):
            add_fragment(line[:160])
        if len(" | ".join(fragments)) >= 420:
            break

    summary = " | ".join(fragments)
    return summary[:480]


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def _looks_important(line: str, keywords: tuple[str, ...]) -> bool:
    if any(keyword in line for keyword in keywords):
        return True
    if any(token in line for token in ("=", "%", "比例", "公式")):
        return True
    return bool(
        re.search(r"\d", line)
        and any(token in line for token in ("元", "万", "年", "%"))
    )


# ---------------------------------------------------------------------------
# TXT extraction
# ---------------------------------------------------------------------------


_TXT_HEADING_RE = re.compile(
    r"^\s*第[一二三四五六七八九十百千万零〇0-9]+(?:章|节|条)"
)


def _read_text_file(path: Path) -> str:
    """Read a text file with reasonable encoding fallbacks."""
    for encoding in ("utf-8", "utf-8-sig", "gb18030", "gbk"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    # Last resort: replace undecodable bytes
    return path.read_text(encoding="utf-8", errors="replace")


def _extract_txt_pages(source_path: Path) -> list[dict[str, Any]]:
    raw = _read_text_file(source_path)
    if not raw or not raw.strip():
        raise ValueError(f"TXT parser produced no content for {source_path}")

    lines = raw.splitlines()
    # Identify document title / lead lines (used to ensure page 1 quality).
    lead_lines: list[str] = []
    idx = 0
    while idx < len(lines) and len(lead_lines) < 6:
        stripped = lines[idx].strip()
        if stripped:
            lead_lines.append(stripped)
        idx += 1

    # Split into segments based on chapter/article headings while preserving
    # the heading line as the start of the next segment.
    segments: list[str] = []
    current: list[str] = []
    for line in lines:
        if _TXT_HEADING_RE.match(line) and current and any(
            seg.strip() for seg in current
        ):
            segments.append("\n".join(current).strip())
            current = [line]
        else:
            current.append(line)
    if current:
        tail = "\n".join(current).strip()
        if tail:
            segments.append(tail)

    if not segments:
        # No structural headings detected; treat the whole file as one segment.
        segments = [raw.strip()]

    # Further chunk overly long segments by paragraph so each logical page
    # stays within the target length range.
    chunks: list[str] = []
    for segment in segments:
        chunks.extend(_chunk_text(segment))

    chunks = [chunk for chunk in chunks if chunk.strip()]
    if not chunks:
        raise ValueError(f"TXT parser produced no content for {source_path}")

    # Ensure page 1 contains the document title / lead context to make
    # 施行日期 / 修订日期 类问题可被召回.
    first_chunk = chunks[0]
    lead_text = "\n".join(lead_lines).strip()
    if lead_text and lead_text not in first_chunk:
        candidate = f"{lead_text}\n\n{first_chunk}"
        if len(candidate) <= _TARGET_PAGE_MAX + len(lead_text):
            chunks[0] = candidate
        else:
            chunks.insert(0, lead_text)

    return [
        {"page": index + 1, "content": chunk.strip()}
        for index, chunk in enumerate(chunks)
    ]


def _chunk_text(text: str) -> list[str]:
    """Split ``text`` into 1200-1800 char chunks along paragraph boundaries."""
    text = text.strip()
    if not text:
        return []
    if len(text) <= _TARGET_PAGE_MAX:
        return [text]

    # Split by blank-line paragraphs first; if still too long, fall back to
    # single line splits.
    paragraphs = [p for p in re.split(r"\n\s*\n", text) if p.strip()]
    if len(paragraphs) <= 1:
        paragraphs = [p for p in text.split("\n") if p.strip()]

    chunks: list[str] = []
    buffer: list[str] = []
    buffer_len = 0
    for paragraph in paragraphs:
        para = paragraph.strip()
        if not para:
            continue
        # If a single paragraph is itself longer than the max, hard-split it.
        if len(para) > _TARGET_PAGE_MAX:
            if buffer:
                chunks.append("\n".join(buffer).strip())
                buffer = []
                buffer_len = 0
            for start in range(0, len(para), _TARGET_PAGE_MAX):
                chunks.append(para[start : start + _TARGET_PAGE_MAX])
            continue
        if buffer_len + len(para) + 1 > _TARGET_PAGE_MAX and buffer_len >= _TARGET_PAGE_MIN:
            chunks.append("\n".join(buffer).strip())
            buffer = [para]
            buffer_len = len(para)
        else:
            buffer.append(para)
            buffer_len += len(para) + 1
    if buffer:
        tail = "\n".join(buffer).strip()
        if tail:
            chunks.append(tail)
    return chunks


# ---------------------------------------------------------------------------
# HTML extraction
# ---------------------------------------------------------------------------


_META_TAG_RE = re.compile(
    r"<meta\s+[^>]*name=\"(?P<name>[^\"]+)\"[^>]*content=(?P<quote>['\"])(?P<content>.*?)(?P=quote)[^>]*/?>",
    re.IGNORECASE | re.DOTALL,
)
_TITLE_TAG_RE = re.compile(r"<title[^>]*>(.*?)</title>", re.IGNORECASE | re.DOTALL)
_SCRIPT_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.IGNORECASE | re.DOTALL)
_STYLE_RE = re.compile(r"<style\b[^>]*>.*?</style>", re.IGNORECASE | re.DOTALL)
_COMMENT_RE = re.compile(r"<!--.*?-->", re.DOTALL)
_TAG_RE = re.compile(r"<[^>]+>")
_BODY_RE = re.compile(r"<body\b[^>]*>(.*?)</body>", re.IGNORECASE | re.DOTALL)
_CONTAINER_RE = re.compile(
    r"<div[^>]*(?:class|id)=\"[^\"]*(?:TRS_Editor|detail-news|detail|content)[^\"]*\"[^>]*>",
    re.IGNORECASE,
)


def _extract_html_pages(source_path: Path) -> list[dict[str, Any]]:
    raw = _read_text_file(source_path)
    if not raw or not raw.strip():
        raise ValueError(f"HTML parser produced no content for {source_path}")

    # Pull metadata before stripping tags.
    meta: dict[str, str] = {}
    for match in _META_TAG_RE.finditer(raw):
        name = match.group("name").strip()
        content = html_lib.unescape(match.group("content")).strip()
        if name and content and name not in meta:
            meta[name] = content

    title_match = _TITLE_TAG_RE.search(raw)
    page_title = ""
    if title_match:
        page_title = _html_to_text(title_match.group(1))

    article_title = meta.get("ArticleTitle") or page_title
    pub_date = meta.get("PubDate", "")
    column_name = meta.get("ColumnName", "")

    # Remove scripts / styles / comments.
    cleaned = _SCRIPT_RE.sub(" ", raw)
    cleaned = _STYLE_RE.sub(" ", cleaned)
    cleaned = _COMMENT_RE.sub(" ", cleaned)

    body_text = _select_html_body(cleaned)
    body_text = _html_to_text(body_text)

    # Filter very short navigation lines (likely menu items).
    body_lines = []
    for line in body_text.splitlines():
        stripped = line.strip()
        if not stripped:
            continue
        if len(stripped) < 8 and not re.search(r"[一-龥]", stripped):
            continue
        body_lines.append(stripped)

    if not body_lines:
        raise ValueError(f"HTML parser produced no content for {source_path}")

    body_clean = "\n".join(body_lines).strip()
    if not body_clean:
        raise ValueError(f"HTML parser produced no content for {source_path}")

    # Build header block with title / pub date / column for page 1.
    header_parts: list[str] = []
    if article_title:
        header_parts.append(article_title)
    if pub_date:
        header_parts.append(f"发布日期：{pub_date}")
    if column_name:
        header_parts.append(f"栏目：{column_name}")
    header_block = "\n".join(header_parts)

    chunks = _chunk_text(body_clean)
    if not chunks:
        raise ValueError(f"HTML parser produced no content for {source_path}")

    if header_block:
        first = chunks[0]
        candidate = f"{header_block}\n\n{first}"
        if len(candidate) <= _TARGET_PAGE_MAX + len(header_block):
            chunks[0] = candidate
        else:
            chunks.insert(0, header_block)

    return [
        {"page": index + 1, "content": chunk.strip()}
        for index, chunk in enumerate(chunks)
    ]


def _select_html_body(cleaned_html: str) -> str:
    """Pick the most likely main-content region from a cleaned HTML string."""
    container_match = _CONTAINER_RE.search(cleaned_html)
    if container_match:
        # Take from the container start to the end-of-body and let tag
        # stripping flatten everything; this conservatively keeps the body
        # tail rather than trying to balance nested div tags.
        start = container_match.start()
        body_match = _BODY_RE.search(cleaned_html)
        end = body_match.end() if body_match else len(cleaned_html)
        return cleaned_html[start:end]

    body_match = _BODY_RE.search(cleaned_html)
    if body_match:
        return body_match.group(1)
    return cleaned_html


def _html_to_text(fragment: str) -> str:
    text = _TAG_RE.sub("\n", fragment)
    text = html_lib.unescape(text)
    # Collapse runs of whitespace within lines but keep newlines.
    cleaned_lines = []
    for line in text.splitlines():
        line = re.sub(r"[\t\u3000 ]+", " ", line).strip()
        if line:
            cleaned_lines.append(line)
    return "\n".join(cleaned_lines)

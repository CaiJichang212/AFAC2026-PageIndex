from __future__ import annotations

import json
import re
import sys
import time
import uuid
from pathlib import Path
from typing import Any

import pymupdf

from .config import AppConfig
from .domains import domain_pdf_path, iter_domain_doc_ids
from .agent import RetrievalGuard


class PageIndexAdapter:
    def __init__(self, config: AppConfig):
        self.config = config
        self.config.configure_openai_compatible_env()
        if str(config.pageindex_source_dir) not in sys.path:
            sys.path.insert(0, str(config.pageindex_source_dir))
        from pageindex import PageIndexClient

        self.client = PageIndexClient(
            model=config.pageindex_model,
            retrieve_model=config.pageindex_model,
            workspace=str(config.pageindex_workspace),
        )
        self.manifest = self._load_manifest()

    def prepare_index(self, *, force: bool = False, doc_ids: list[str] | tuple[str, ...] | set[str] | None = None) -> dict[str, Any]:
        docs = self.manifest.setdefault("documents", {})
        target_doc_ids = _normalize_doc_ids(self.config, doc_ids)
        for doc_id in target_doc_ids:
            source_path = domain_pdf_path(self.config, doc_id).resolve()
            entry = docs.get(doc_id)
            pageindex_doc_id = entry.get("pageindex_doc_id") if isinstance(entry, dict) else None
            reusable = (
                not force
                and pageindex_doc_id in self.client.documents
                and entry
                and entry.get("source_path") == str(source_path)
            )
            if not reusable:
                pageindex_doc_id = self._index_pdf(source_path)
            docs[doc_id] = {
                "source_path": str(source_path),
                "pageindex_doc_id": pageindex_doc_id,
                "indexed_at": entry.get("indexed_at") if reusable and entry else time.time(),
            }
            self._save_manifest()
        return self.manifest

    def scoped(self, allowed_doc_ids: list[str] | set[str] | tuple[str, ...]) -> "QuestionScopedPageIndex":
        return QuestionScopedPageIndex(self, allowed_doc_ids)

    def get_structure(self, contest_doc_id: str) -> Any:
        pageindex_doc_id = self._pageindex_doc_id(contest_doc_id)
        return json.loads(self.client.get_document_structure(pageindex_doc_id))

    def get_pages(self, contest_doc_id: str, pages: str) -> list[dict[str, Any]]:
        pageindex_doc_id = self._pageindex_doc_id(contest_doc_id)
        raw = json.loads(self.client.get_page_content(pageindex_doc_id, pages))
        if isinstance(raw, dict) and "error" in raw:
            raise RuntimeError(raw["error"])
        return raw

    def _pageindex_doc_id(self, contest_doc_id: str) -> str:
        entry = self.manifest.get("documents", {}).get(str(contest_doc_id))
        if not entry:
            raise KeyError(f"Document {contest_doc_id!r} is not indexed; run prepare-index first")
        return str(entry["pageindex_doc_id"])

    def _load_manifest(self) -> dict[str, Any]:
        if not self.config.pageindex_manifest_path.exists():
            return {"domain": self.config.domain, "documents": {}}
        data = json.loads(self.config.pageindex_manifest_path.read_text(encoding="utf-8"))
        existing = data.get("domain")
        if existing is None:
            if self.config.domain == "insurance":
                data["domain"] = "insurance"
                self.manifest = data
                self._save_manifest()
                return data
            raise ValueError(
                f"Legacy manifest without domain at {self.config.pageindex_manifest_path}; "
                f"cannot reuse for domain={self.config.domain!r}"
            )
        if existing != self.config.domain:
            raise ValueError(
                f"Manifest at {self.config.pageindex_manifest_path} declares domain={existing!r}, "
                f"but config requested domain={self.config.domain!r}"
            )
        return data

    def _save_manifest(self) -> None:
        self.config.pageindex_manifest_path.parent.mkdir(parents=True, exist_ok=True)
        self.config.pageindex_manifest_path.write_text(json.dumps(self.manifest, ensure_ascii=False, indent=2), encoding="utf-8")

    def _index_pdf(self, source_path: Path) -> str:
        doc_id = str(uuid.uuid4())
        doc = self._build_lightweight_pdf_doc(source_path)
        doc["id"] = doc_id
        self.client.documents[doc_id] = doc
        self.client._save_doc(doc_id)
        return doc_id

    def _build_lightweight_pdf_doc(self, source_path: Path) -> dict[str, Any]:
        pages = _extract_pdf_pages(source_path)
        page_texts = [page["content"] for page in pages]
        summary_keywords = self.config.domain_spec.summary_keywords
        repeated_header_lines = _detect_repeated_header_lines(page_texts)
        structure = []
        for page_num, page_text in enumerate(page_texts, start=1):
            title = _page_title(page_text, page_num, skip_lines=repeated_header_lines)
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
            "path": str(source_path),
            "doc_name": source_path.name,
            "doc_description": "",
            "page_count": len(page_texts),
            "pages": pages,
            "structure": structure,
        }


class QuestionScopedPageIndex:
    def __init__(self, adapter: PageIndexAdapter, allowed_doc_ids: list[str] | set[str] | tuple[str, ...]):
        self.adapter = adapter
        self.guard = RetrievalGuard({str(doc_id) for doc_id in allowed_doc_ids})

    def get_structure(self, doc_id: str) -> Any:
        self.guard.validate_doc_ids([doc_id])
        return self.adapter.get_structure(doc_id)

    def get_pages(self, doc_id: str, pages: str) -> list[dict[str, Any]]:
        self.guard.validate_doc_ids([doc_id])
        return self.adapter.get_pages(doc_id, pages)


def _normalize_doc_ids(config: AppConfig, doc_ids: list[str] | tuple[str, ...] | set[str] | None) -> list[str]:
    allowed_doc_ids = set(iter_domain_doc_ids(config))
    if doc_ids is None:
        return list(iter_domain_doc_ids(config))

    normalized: list[str] = []
    seen: set[str] = set()
    for doc_id in [str(value) for value in doc_ids]:
        if doc_id not in allowed_doc_ids:
            raise ValueError(f"{config.domain} doc_id {doc_id!r} is not registered for this domain")
        if doc_id not in seen:
            seen.add(doc_id)
            normalized.append(doc_id)
    return normalized


def _extract_pdf_pages(source_path: Path) -> list[dict[str, Any]]:
    doc = pymupdf.open(str(source_path))
    try:
        return [{"page": index + 1, "content": (page.get_text() or "").strip()} for index, page in enumerate(doc)]
    finally:
        doc.close()


def _page_title(page_text: str, page_num: int, *, skip_lines: frozenset[str] | None = None) -> str:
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
    return frozenset(line for line, occurrences in counts.items() if occurrences >= threshold)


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
    return bool(re.search(r"\d", line) and any(token in line for token in ("元", "万", "年", "%")))

from __future__ import annotations

import json
import sys
import time
import uuid
from pathlib import Path
from typing import Any

from .config import AppConfig
from .domains import domain_pdf_path, iter_domain_doc_ids
from .agent import RetrievalGuard
from .document_sources import (
    DocumentSource,
    parse_document,
    _detect_repeated_header_lines,
    _page_title,
)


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
        """Compatibility wrapper around :func:`parse_document` for PDF sources."""
        source = DocumentSource(
            doc_id=Path(source_path).stem,
            path=Path(source_path),
            source_type="pdf",
        )
        return parse_document(source, self.config.domain_spec.summary_keywords)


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


# Re-export helpers from document_sources so legacy tests/callers can keep
# importing them from this module. The actual implementations live in
# document_sources.py after the multidomain migration.
__all__ = [
    "PageIndexAdapter",
    "QuestionScopedPageIndex",
    "_detect_repeated_header_lines",
    "_page_title",
]

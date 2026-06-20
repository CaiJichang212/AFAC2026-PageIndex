"""Document source resolution for multidomain A-list ingestion.

This module is intentionally decoupled from :mod:`task4_insurance.config` and
:mod:`task4_insurance.domains` at import time so it can be safely imported from
either of them without creating circular imports.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol, TYPE_CHECKING

if TYPE_CHECKING:  # pragma: no cover - import only for type checking
    from .domains import DomainSpec  # noqa: F401


PARSER_VERSION = "logical-pages-v1"


SourceType = Literal["pdf", "txt", "html"]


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


def parse_document(source: DocumentSource, summary_keywords: tuple[str, ...]):
    """Parse ``source`` into logical pages. Implemented in Task 2."""

    raise NotImplementedError(
        "parse_document is implemented in Task 2 of the multidomain plan"
    )

from pathlib import Path

import pytest

from task4_insurance.config import AppConfig
from task4_insurance.document_sources import (
    PARSER_VERSION,
    DocumentSource,
    parse_document,
    resolve_document_source,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
RAW_ROOT = REPO_ROOT / "data" / "public_dataset_upload" / "raw"

PDF_CONTRACT_PATH = RAW_ROOT / "financial_contracts" / "text01.pdf"
PDF_REGULATORY_ATTACHMENT = (
    RAW_ROOT / "regulatory" / "attachments" / "csrc_0009_att1.pdf"
)
TXT_REGULATORY = (
    RAW_ROOT
    / "regulatory"
    / "txt"
    / "strict_v3_017_中华人民共和国反洗钱法.txt"
)
HTML_REGULATORY = RAW_ROOT / "regulatory" / "html" / "csrc_0271.html"


def _assert_shape(parsed, *, source_type: str) -> None:
    assert parsed["type"] == "pdf"
    assert parsed["source_type"] == source_type
    assert parsed["parser_version"] == PARSER_VERSION
    assert parsed["page_count"] == len(parsed["pages"]) >= 1
    assert parsed["structure"], "structure must not be empty"
    assert len(parsed["structure"]) == len(parsed["pages"])
    for idx, (page, node) in enumerate(
        zip(parsed["pages"], parsed["structure"]), start=1
    ):
        assert page["page"] == idx
        assert isinstance(page["content"], str)
        assert node["start_index"] == idx
        assert node["end_index"] == idx
        assert "title" in node
        assert "summary" in node


def test_parse_document_pdf_financial_contract():
    source = DocumentSource(
        doc_id="text01", path=PDF_CONTRACT_PATH, source_type="pdf"
    )
    parsed = parse_document(source, ("发行人", "评级"))

    _assert_shape(parsed, source_type="pdf")
    assert parsed["doc_name"] == PDF_CONTRACT_PATH.name


def test_parse_document_pdf_regulatory_attachment():
    source = DocumentSource(
        doc_id="csrc_0009_att1",
        path=PDF_REGULATORY_ATTACHMENT,
        source_type="pdf",
    )
    parsed = parse_document(source, ())

    _assert_shape(parsed, source_type="pdf")


def test_parse_document_txt_anti_money_laundering():
    source = DocumentSource(
        doc_id="strict_v3_017_中华人民共和国反洗钱法",
        path=TXT_REGULATORY,
        source_type="txt",
    )
    parsed = parse_document(source, ("应当", "不得"))

    _assert_shape(parsed, source_type="txt")

    full_text = "\n".join(p["content"] for p in parsed["pages"])
    assert "第一条" in full_text
    assert "第二十八条" in full_text
    # Page 1 should include the document title or revision/date heading so
    # 施行日期 / 修订日期 类问题可被召回。
    page1 = parsed["pages"][0]["content"]
    assert "反洗钱" in page1


def test_parse_document_html_csrc_decision():
    source = DocumentSource(
        doc_id="csrc_0271", path=HTML_REGULATORY, source_type="html"
    )
    parsed = parse_document(source, ("处罚",))

    _assert_shape(parsed, source_type="html")

    full_text = "\n".join(p["content"] for p in parsed["pages"])
    assert "中国证监会行政处罚决定书（苏亚金诚）" in full_text

    page1 = parsed["pages"][0]["content"]
    assert "<script" not in page1
    assert "function check" not in page1


def test_parse_document_summary_uses_keywords():
    source = DocumentSource(
        doc_id="strict_v3_017_中华人民共和国反洗钱法",
        path=TXT_REGULATORY,
        source_type="txt",
    )
    parsed = parse_document(source, ("应当",))

    page1_summary = parsed["structure"][0]["summary"]
    full_text = "\n".join(p["content"] for p in parsed["pages"])
    # If "应当" appears in the document, summary mechanism should contain it
    # somewhere in the structure summaries.
    if "应当" in full_text:
        joined = " | ".join(node["summary"] for node in parsed["structure"])
        assert "应当" in joined
    assert isinstance(page1_summary, str)


def test_resolve_and_parse_regulatory_three_sources():
    config = AppConfig.default(domain="regulatory")

    pdf_source = resolve_document_source(config, "csrc_0009_att1")
    assert pdf_source.source_type == "pdf"
    pdf_parsed = parse_document(pdf_source, ())
    assert pdf_parsed["source_type"] == "pdf"

    txt_source = resolve_document_source(
        config, "strict_v3_017_中华人民共和国反洗钱法"
    )
    assert txt_source.source_type == "txt"
    txt_parsed = parse_document(txt_source, ())
    assert txt_parsed["source_type"] == "txt"

    html_source = resolve_document_source(config, "csrc_0271")
    assert html_source.source_type == "html"
    html_parsed = parse_document(html_source, ())
    assert html_parsed["source_type"] == "html"


def test_parse_document_raises_for_empty_txt(tmp_path):
    empty = tmp_path / "empty.txt"
    empty.write_text("", encoding="utf-8")
    source = DocumentSource(doc_id="empty", path=empty, source_type="txt")
    with pytest.raises(ValueError, match="empty.txt"):
        parse_document(source, ())


# ---------------------------------------------------------------------------
# _is_reusable_entry unit tests (Task 3)
# ---------------------------------------------------------------------------


def _make_source(tmp_path, *, source_type="pdf", suffix=".pdf"):
    path = tmp_path / f"doc{suffix}"
    path.write_bytes(b"")
    return DocumentSource(doc_id="doc", path=path, source_type=source_type)


def test_is_reusable_entry_returns_false_when_no_pageindex_doc(tmp_path):
    from task4_insurance.pageindex_adapter import _is_reusable_entry

    source = _make_source(tmp_path)
    entry = {
        "source_path": str(source.path.resolve()),
        "source_type": "pdf",
        "parser_version": PARSER_VERSION,
        "pageindex_doc_id": "uuid",
    }
    assert (
        _is_reusable_entry(
            entry,
            source,
            allow_legacy_pdf_without_metadata=False,
            has_pageindex_doc=False,
        )
        is False
    )


def test_is_reusable_entry_returns_false_for_missing_entry(tmp_path):
    from task4_insurance.pageindex_adapter import _is_reusable_entry

    source = _make_source(tmp_path)
    assert (
        _is_reusable_entry(
            None,
            source,
            allow_legacy_pdf_without_metadata=True,
            has_pageindex_doc=True,
        )
        is False
    )


def test_is_reusable_entry_strict_match_requires_source_type_and_version(
    tmp_path,
):
    from task4_insurance.pageindex_adapter import _is_reusable_entry

    source = _make_source(tmp_path, source_type="html", suffix=".html")
    base_entry = {
        "source_path": str(source.path.resolve()),
        "source_type": "html",
        "parser_version": PARSER_VERSION,
        "pageindex_doc_id": "uuid",
    }
    assert _is_reusable_entry(
        base_entry,
        source,
        allow_legacy_pdf_without_metadata=False,
        has_pageindex_doc=True,
    )

    # parser_version mismatch must invalidate reuse.
    bad_version = {**base_entry, "parser_version": "logical-pages-v0"}
    assert not _is_reusable_entry(
        bad_version,
        source,
        allow_legacy_pdf_without_metadata=False,
        has_pageindex_doc=True,
    )

    # source_type mismatch must invalidate reuse.
    bad_type = {**base_entry, "source_type": "txt"}
    assert not _is_reusable_entry(
        bad_type,
        source,
        allow_legacy_pdf_without_metadata=False,
        has_pageindex_doc=True,
    )

    # source_path mismatch must invalidate reuse.
    bad_path = {**base_entry, "source_path": "/somewhere/else.html"}
    assert not _is_reusable_entry(
        bad_path,
        source,
        allow_legacy_pdf_without_metadata=False,
        has_pageindex_doc=True,
    )


def test_is_reusable_entry_accepts_legacy_pdf_when_allowed(tmp_path):
    from task4_insurance.pageindex_adapter import _is_reusable_entry

    source = _make_source(tmp_path)
    legacy_entry = {
        "source_path": str(source.path.resolve()),
        "pageindex_doc_id": "uuid",
        # No source_type / parser_version (legacy schema).
    }
    assert _is_reusable_entry(
        legacy_entry,
        source,
        allow_legacy_pdf_without_metadata=True,
        has_pageindex_doc=True,
    )
    # Strict mode (new domains) must reject the same legacy entry.
    assert not _is_reusable_entry(
        legacy_entry,
        source,
        allow_legacy_pdf_without_metadata=False,
        has_pageindex_doc=True,
    )


def test_is_reusable_entry_legacy_only_for_pdf_sources(tmp_path):
    from task4_insurance.pageindex_adapter import _is_reusable_entry

    # A TXT source with a legacy entry must never be considered reusable; the
    # legacy carve-out exists only for PDF.
    source = _make_source(tmp_path, source_type="txt", suffix=".txt")
    legacy_entry = {
        "source_path": str(source.path.resolve()),
        "pageindex_doc_id": "uuid",
    }
    assert not _is_reusable_entry(
        legacy_entry,
        source,
        allow_legacy_pdf_without_metadata=True,
        has_pageindex_doc=True,
    )

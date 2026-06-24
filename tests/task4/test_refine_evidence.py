from __future__ import annotations

from task4_insurance.question_loader import Question
from task4_insurance.retrieval import (
    REFINE_DICTS,
    RetrievalSelection,
    refine_evidence,
)


class _FakeIndex:
    """In-memory index that mimics StructureIndex contract."""

    def __init__(self, doc_id: str, pages: list[dict]):
        self._doc_id = doc_id
        self._pages = pages
        self._structure = [
            {"title": f"page {p['page']}", "summary": "", "start_index": p["page"], "end_index": p["page"]}
            for p in pages
        ]

    def get_structure(self, doc_id: str):
        if doc_id != self._doc_id:
            return []
        return self._structure

    def get_pages(self, doc_id: str, pages: str):
        if doc_id != self._doc_id:
            return []
        wanted: set[int] = set()
        for piece in pages.split(","):
            piece = piece.strip()
            if not piece:
                continue
            if "-" in piece:
                lo, hi = piece.split("-", 1)
                wanted.update(range(int(lo), int(hi) + 1))
            else:
                wanted.add(int(piece))
        return [p for p in self._pages if p["page"] in wanted]


def _question(doc_id: str = "text01") -> Question:
    return Question(
        qid="fc_a_010",
        domain="financial_contracts",
        split="A",
        question="违约金计算公式是否包含 150%？",
        options={
            "A": "违约金 = 本金 × 票面利率 × 150% × 违约天数 / 365",
            "B": "其他",
            "C": "其他",
            "D": "其他",
        },
        answer_format="multi",
        type="多选题",
        doc_ids=[doc_id],
    )


def test_refine_returns_within_caps_and_dedup():
    pages = [
        {"page": 1, "content": "封面页，无关词。"},
        {"page": 2, "content": "目录。"},
        {"page": 175, "content": "违约金 = 本金 × 票面利率 × 150% × 违约天数 / 365。"},
        {"page": 215, "content": "提示：违约金条款"},
        {"page": 220, "content": "无关页。"},
    ]
    index = _FakeIndex("text01", pages)
    question = _question()
    prev = [RetrievalSelection(doc_id="text01", pages="1-2", reason="prev")]
    judgements = {
        "A": {"status": "unknown", "missing_premises": ["违约金 150%"]},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    extra = refine_evidence(question, index, prev, judgements,
                            max_extra_pages=6, max_extra_chars=8000)

    # 1) all returned doc_id is in question.doc_ids
    assert all(sel.doc_id in question.doc_ids for sel in extra)
    # 2) total extra page count ≤ 6
    total_pages = sum(
        sum(1 for piece in sel.pages.split(",") if piece.strip())
        for sel in extra
    )
    assert total_pages <= 6
    # 3) pages 1 / 2 (already in prev) must not reappear
    extra_pages: set[int] = set()
    for sel in extra:
        for piece in sel.pages.split(","):
            piece = piece.strip()
            if "-" in piece:
                lo, hi = piece.split("-", 1)
                extra_pages.update(range(int(lo), int(hi) + 1))
            elif piece:
                extra_pages.add(int(piece))
    assert 1 not in extra_pages and 2 not in extra_pages
    # 4) 应当命中含 150% 关键词的 page 175
    assert 175 in extra_pages


def test_refine_respects_char_budget():
    big_text = "违约金 " + "x" * 5000
    pages = [
        {"page": 10, "content": big_text + " 150%"},
        {"page": 20, "content": big_text + " 150%"},
        {"page": 30, "content": big_text + " 150%"},
    ]
    index = _FakeIndex("text01", pages)
    question = _question()
    judgements = {
        "A": {"status": "unknown", "missing_premises": ["违约金 150%"]},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    extra = refine_evidence(question, index, [], judgements,
                            max_extra_pages=6, max_extra_chars=8000)
    extra_pages: list[int] = []
    for sel in extra:
        for piece in sel.pages.split(","):
            piece = piece.strip()
            if "-" in piece:
                lo, hi = piece.split("-", 1)
                extra_pages.extend(range(int(lo), int(hi) + 1))
            elif piece:
                extra_pages.append(int(piece))
    total_chars = sum(len(pages[i]["content"]) for i, p in enumerate(pages) if p["page"] in extra_pages)
    assert total_chars <= 8000 + len(big_text)  # 允许最后一页过界但不能继续追加


def test_refine_returns_empty_when_no_unknown():
    pages = [{"page": 1, "content": "x"}]
    index = _FakeIndex("text01", pages)
    question = _question()
    judgements = {
        "A": {"status": "true"},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    assert refine_evidence(question, index, [], judgements) == []


def test_refine_dicts_cover_five_domains():
    assert set(REFINE_DICTS.keys()) == {
        "insurance",
        "financial_reports",
        "financial_contracts",
        "regulatory",
        "research",
    }


def test_refine_skips_fallback_prev_selections():
    """fallback prev_selections (reason starts with 'fallback:') must NOT mask
    page numbers from refine. Without this, when retrieve_evidence returns no
    real signal, refine would lose access to pages 1-2 even if they are the
    only place the keyword exists."""
    pages = [
        {"page": 1, "content": "保险责任：……违约金 150% 在此页。"},
        {"page": 2, "content": "释义。"},
        {"page": 3, "content": "其他。"},
    ]
    index = _FakeIndex("text01", pages)
    question = _question()
    fallback = [RetrievalSelection(doc_id="text01", pages="1-2",
                                   reason="fallback: model returned no valid page selections")]
    judgements = {
        "A": {"status": "unknown", "missing_premises": ["违约金 150%"]},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    extra = refine_evidence(question, index, fallback, judgements, max_extra_pages=6, max_extra_chars=8000)
    extra_pages: set[int] = set()
    for sel in extra:
        for piece in sel.pages.split(","):
            piece = piece.strip()
            if piece:
                extra_pages.add(int(piece))
    # 页 1 应当被纳入（因为它是 fallback，不是真证据）
    assert 1 in extra_pages


def test_refine_char_budget_strictly_caps_total():
    """When max_extra_chars is binding, total picked content should not exceed it
    unless we are still on the very first page (the always-allow-first guard)."""
    long_text = "违约金 " + "x" * 10000  # 10k 字符
    pages = [
        {"page": i, "content": long_text} for i in range(10, 16)
    ]
    index = _FakeIndex("text01", pages)
    question = _question()
    judgements = {
        "A": {"status": "unknown", "missing_premises": ["违约金 150%"]},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    extra = refine_evidence(question, index, [], judgements, max_extra_pages=6, max_extra_chars=8000)
    extra_pages_count = sum(
        sum(1 for piece in sel.pages.split(",") if piece.strip())
        for sel in extra
    )
    # 由于每页 10k > 8k 预算，第一页拉完后第二页就应该被阻断
    assert extra_pages_count == 1

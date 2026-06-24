from __future__ import annotations

from task4_insurance.fact_cache import FactCache, FactEntry


def test_write_and_lookup_hit():
    cache = FactCache("financial_reports")
    written = cache.write(
        qid="fin_a_007",
        doc_id="annual_catl_2025_report",
        fact_kind="cash_dividend_per_10",
        term="每10股派息69.57元",
        page=117,
        snippet="每10股派息数（元）（含税）69.57",
        status="true",
        confidence="high",
    )
    assert written is True
    hits = cache.lookup("annual_catl_2025_report", "每10股派息69.57元")
    assert len(hits) == 1
    assert isinstance(hits[0], FactEntry)
    assert hits[0].page == 117
    assert hits[0].status == "true"


def test_write_rejects_unknown_status():
    cache = FactCache("regulatory")
    ok = cache.write(
        qid="reg_a_001",
        doc_id="strict_v3_008",
        fact_kind="law_clause_seq",
        term="第二十七条",
        page=10,
        snippet="...",
        status="unknown",
        confidence="high",
    )
    assert ok is False
    assert cache.lookup("strict_v3_008", "第二十七条") == []


def test_write_rejects_low_confidence():
    cache = FactCache("research")
    ok = cache.write(
        qid="res_a_003",
        doc_id="pack2_text01",
        fact_kind="cagr_12",
        term="12% CAGR",
        page=4,
        snippet="...",
        status="true",
        confidence="low",
    )
    assert ok is False


def test_reset_clears_cache():
    cache = FactCache("insurance")
    cache.write(
        qid="ins_a_001", doc_id="2", fact_kind="liability", term="保险责任",
        page=1, snippet="snippet", status="true", confidence="medium",
    )
    cache.reset()
    assert cache.lookup("2", "保险责任") == []


def test_render_for_prompt_caps_entries_and_chars():
    cache = FactCache("financial_contracts")
    long_snippet = "违约金 = 本金 × 票面利率 × 150% × 违约天数 / 365 ……" + "x" * 500
    for i in range(8):
        cache.write(
            qid=f"fc_a_{i:03d}",
            doc_id="text03",
            fact_kind=f"k_{i}",
            term=f"违约金{i}",
            page=175 + i,
            snippet=long_snippet,
            status="true",
            confidence="high",
        )
    rendered = cache.render_for_prompt(
        doc_ids=["text03"],
        terms=[f"违约金{i}" for i in range(8)],
        max_entries=5,
        max_chars_per_entry=200,
    )
    # 最多 5 条
    assert rendered.count("doc=") <= 5
    # 每条片段不超 200 字符（不包含元信息）
    lines = [line for line in rendered.splitlines() if line.startswith("[")]
    for line in lines:
        # 取 ":" 之后的部分作为 snippet 估计
        snippet_part = line.split(":", 1)[-1]
        assert len(snippet_part) <= 200 + 20  # 允许 20 字符元信息浮动


def test_write_dedupes_same_qid_same_page():
    cache = FactCache("financial_contracts")
    args = dict(
        qid="fc_a_010", doc_id="text03", fact_kind="option_A",
        term="违约金条款", page=175,
        snippet="snippet", status="true", confidence="high",
    )
    assert cache.write(**args) is True
    # 第二次相同 (qid, page) 应被拒绝
    assert cache.write(**args) is False
    hits = cache.lookup("text03", "违约金条款")
    assert len(hits) == 1


def test_write_keeps_distinct_qid_same_term():
    cache = FactCache("financial_contracts")
    base = dict(
        doc_id="text03", fact_kind="option_A",
        term="违约金条款", page=175,
        snippet="snippet", status="true", confidence="high",
    )
    assert cache.write(qid="fc_a_010", **base) is True
    assert cache.write(qid="fc_a_011", **base) is True
    hits = cache.lookup("text03", "违约金条款")
    assert {h.qid for h in hits} == {"fc_a_010", "fc_a_011"}

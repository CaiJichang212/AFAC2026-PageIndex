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


# ---------- Task 6: lookup_by_doc / render_by_doc / TERM_EQUIVALENCE ----------


def test_lookup_by_doc_returns_all_terms():
    cache = FactCache("financial_reports")
    cache.write(qid="fin_a_007", doc_id="annual_catl_2025_report",
                fact_kind="k1", term="每10股派息 69.57 元", page=117,
                snippet="...", status="true", confidence="high")
    cache.write(qid="fin_a_019", doc_id="annual_catl_2025_report",
                fact_kind="k2", term="净利润 50%", page=58,
                snippet="...", status="true", confidence="high")
    entries = cache.lookup_by_doc("annual_catl_2025_report")
    assert len(entries) == 2
    assert {e.term for e in entries} == {"每10股派息 69.57 元", "净利润 50%"}


def test_render_for_prompt_uses_term_equivalence_in_research():
    """research 域：写入 '客户资金杠杆'，用同义词 '除客户资金杠杆' 查应命中。"""

    cache = FactCache("research")
    cache.write(qid="res_a_006", doc_id="pack2_text10",
                fact_kind="leverage", term="客户资金杠杆", page=1,
                snippet="2008-2025Q1-3 客户资金杠杆 1.56→4.09 倍",
                status="true", confidence="high")
    rendered = cache.render_for_prompt(
        doc_ids=["pack2_text10"],
        terms=["除客户资金杠杆"],
        max_entries=5,
        max_chars_per_entry=200,
    )
    assert rendered, "research 域应通过 TERM_EQUIVALENCE 命中同义词"
    assert "客户资金杠杆" in rendered


def test_term_equivalence_isolated_per_domain():
    """同样的 term 在 financial_contracts 域不能命中 research 的同义映射。"""

    cache = FactCache("financial_contracts")
    cache.write(qid="fc_a_001", doc_id="text01",
                fact_kind="leverage", term="客户资金杠杆", page=1,
                snippet="...", status="true", confidence="high")
    rendered = cache.render_for_prompt(
        doc_ids=["text01"],
        terms=["除客户资金杠杆"],
        max_entries=5,
        max_chars_per_entry=200,
    )
    # financial_contracts 没有该等价映射 → 不应命中
    assert rendered == ""


def test_render_by_doc_respects_max_entries():
    cache = FactCache("financial_contracts")
    for i in range(10):
        cache.write(qid=f"fc_a_{i:03d}", doc_id="text03",
                    fact_kind=f"k{i}", term=f"违约金{i}", page=170 + i,
                    snippet=f"snippet {i}", status="true", confidence="high")
    rendered = cache.render_by_doc(
        doc_ids=["text03"], max_entries=5, max_chars_per_entry=200,
    )
    assert rendered.count("doc=") == 5


def test_render_by_doc_filters_unknown_doc_id():
    cache = FactCache("financial_contracts")
    cache.write(qid="fc_a_001", doc_id="text03",
                fact_kind="k", term="X", page=1,
                snippet="snippet", status="true", confidence="high")
    rendered = cache.render_by_doc(doc_ids=["text99"])
    assert rendered == ""

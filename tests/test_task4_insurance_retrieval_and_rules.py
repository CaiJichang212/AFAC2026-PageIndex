from __future__ import annotations

from task4_insurance.agent import answer_question
from task4_insurance.config import AppConfig
from task4_insurance.pageindex_adapter import PageIndexAdapter
from task4_insurance.question_loader import Question
from task4_insurance.retrieval import (
    BM25PageIndex,
    PageRecord,
    _retrieval_profile,
    build_query_plan,
    expand_page_window,
    retrieve_evidence,
)
from task4_insurance.rules import audit_option_judgements


def _contains_page(pages: str, target: int) -> bool:
    for chunk in pages.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            start, end = chunk.split("-", 1)
            if int(start) <= target <= int(end):
                return True
            continue
        if int(chunk) == target:
            return True
    return False


def _build_doc(doc_name: str) -> dict:
    config = AppConfig.default()
    adapter = object.__new__(PageIndexAdapter)
    adapter.config = config
    return PageIndexAdapter._build_lightweight_pdf_doc(adapter, config.raw_insurance_dir / doc_name)


class FakeIndex:
    def __init__(self, docs: dict[str, dict]):
        self.docs = docs

    def get_structure(self, doc_id: str):
        return self.docs[doc_id]["structure"]

    def get_pages(self, doc_id: str, pages: str):
        selected = []
        for page in self.docs[doc_id]["pages"]:
            if _contains_page(pages, int(page["page"])):
                selected.append(page)
        return selected


class FakeLLM:
    def __init__(self, responses: dict[str, list[dict]]):
        self.responses = {stage: list(items) for stage, items in responses.items()}
        self.model_name = "fake-ark-code"
        self.calls: list[tuple[str, str, dict]] = []

    def complete_json(self, stage: str, qid: str, payload: dict):
        self.calls.append((stage, qid, payload))
        bucket = self.responses.get(stage, [])
        if not bucket:
            raise AssertionError(f"Unexpected LLM stage: {stage}")
        return bucket.pop(0), {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}, {"stage": stage}


def test_page_summary_keeps_formula_and_keywords():
    doc = _build_doc("2.pdf")

    summary = doc["structure"][8]["summary"]

    assert "现金价值" in summary
    assert "个人账户价值" in summary
    assert "退保费用" in summary


def test_retrieve_evidence_can_match_baodan_daikuan_to_jiekuan_page():
    doc = _build_doc("2.pdf")
    index = FakeIndex({"2": doc})
    question = Question(
        qid="ins_a_007",
        domain="insurance",
        split="A",
        question="关于“保单贷款”，以下哪些说法正确？",
        options={
            "A": "平安智盈金生允许保单贷款，最高为现金价值的80%",
            "B": "国寿增益宝允许保单贷款，最高为现金价值扣除欠款后的80%",
            "C": "平安富鸿金生若按个人养老金制度投保，则不允许保单贷款",
            "D": "平安富鸿金生无论何种投保方式，均不允许保单贷款",
        },
        answer_format="multi",
        type="推理判断",
        doc_ids=["2"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "2" and _contains_page(selection.pages, 7) for selection in selections)
    assert any("借款" in selection.reason or "保单贷款" in selection.reason for selection in selections)


def test_retrieve_evidence_can_match_cash_value_formula_page():
    doc = _build_doc("2.pdf")
    index = FakeIndex({"2": doc})
    question = Question(
        qid="ins_a_010",
        domain="insurance",
        split="A",
        question="关于“现金价值”的表述，下列哪些产品的条款中明确给出了具体的计算方法或公式？",
        options={
            "A": "平安智盈金生（给出了不同保单年度的比例公式）",
            "B": "国寿增益宝（现金价值=个人账户价值-退保费用）",
            "C": "平安安佑福重疾险（保单年度末现金价值载明，未给公式）",
            "D": "平安富鸿金生（保单年度末现金价值载明，未给公式）",
        },
        answer_format="multi",
        type="推理判断",
        doc_ids=["2"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "2" and _contains_page(selection.pages, 9) for selection in selections)


def test_retrieve_evidence_can_match_disease_name_page():
    doc = _build_doc("4.pdf")
    index = FakeIndex({"4": doc})
    question = Question(
        qid="ins_a_014",
        domain="insurance",
        split="A",
        question="赵某因意外事故导致双耳失聪，他投保了以下哪些产品可以获得赔付？",
        options={
            "A": "平安安佑福重疾险（双耳失聪属于重大疾病）",
            "B": "平安e生保（住院医疗可赔付相关治疗费用）",
            "C": "平安预防接种意外险（与预防接种无关，不赔）",
            "D": "众安营运交通意外险（意外伤残，按伤残等级赔付）",
        },
        answer_format="multi",
        type="推理判断",
        doc_ids=["4"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "4" and _contains_page(selection.pages, 4) for selection in selections)


def test_retrieve_evidence_recovers_doc1_exemption_page_for_ins_a_005():
    doc = _build_doc("1.pdf")
    index = FakeIndex({"1": doc})
    question = Question(
        qid="ins_a_005",
        domain="insurance",
        split="A",
        question="下列哪些情形属于相应保险产品的免责范围？",
        options={"A": "平安智盈金生：被保险人因酒后驾驶导致失能失智护理状态"},
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["1"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "1" and _contains_page(selection.pages, 6) for selection in selections)


def test_retrieve_evidence_recovers_doc2_grace_period_page_for_ins_a_012():
    doc = _build_doc("2.pdf")
    index = FakeIndex({"2": doc})
    question = Question(
        qid="ins_a_012",
        domain="insurance",
        split="A",
        question="关于“宽限期”后合同效力中止的处理，下列哪些产品的条款中明确：效力中止期间发生保险事故，保险人不承担保险责任？",
        options={"A": "国寿增益宝"},
        answer_format="multi",
        type="事实查询",
        doc_ids=["2"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "2" and _contains_page(selection.pages, 6) for selection in selections)


def test_retrieve_evidence_recovers_doc16_hesitation_page_for_ins_a_019():
    doc = _build_doc("16.pdf")
    index = FakeIndex({"16": doc})
    question = Question(
        qid="ins_a_019",
        domain="insurance",
        split="A",
        question="假设四款产品的投保人均在犹豫期内解除合同，则以下哪些产品会退还全部已交保险费？",
        options={"D": "平安富鸿金生"},
        answer_format="multi",
        type="事实查询",
        doc_ids=["16"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "16" and _contains_page(selection.pages, 4) for selection in selections)


def test_retrieve_evidence_limits_no_exact_match_fallback_to_home_pages():
    doc = _build_doc("4.pdf")
    index = FakeIndex({"4": doc})
    question = Question(
        qid="ins_a_008",
        domain="insurance",
        split="A",
        question="关于“特定药品费用”的报销，下列哪些说法符合条款规定？",
        options={"B": "平安安佑福重疾险不涵盖院外特定药品费用"},
        answer_format="multi",
        type="比较分析",
        doc_ids=["4"],
    )

    selections = retrieve_evidence(question, index)

    assert selections == [type(selections[0])(doc_id="4", pages="1-2", reason="混合检索未命中强特征，回退到首页附近页码")]


def test_expand_page_window_adds_neighbor_pages():
    assert expand_page_window([9], page_count=12, radius=1) == "8-10"


def test_query_plan_keeps_option_fact_terms_for_exemption_question():
    question = Question(
        qid="ins_a_005",
        domain="insurance",
        split="A",
        question="下列哪些情形属于相应保险产品的免责范围？",
        options={
            "A": "平安智盈金生：被保险人因酒后驾驶导致失能失智护理状态",
            "B": "平安安佑福重疾险：被保险人因感染艾滋病病毒（非输血、职业、器官移植）导致重大疾病",
        },
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["1", "4"],
    )

    plan = build_query_plan(question)

    assert "酒后驾驶" in plan.option_queries["A"].terms
    assert "失能失智" in plan.option_queries["A"].terms
    assert "责任免除" in plan.risk_terms


def test_bm25_page_index_ranks_exact_clause_terms_first():
    pages = [
        PageRecord(doc_id="1", page=1, text="目录 保险责任 犹豫期", structure_text=""),
        PageRecord(doc_id="1", page=6, text="责任免除 被保险人因酒后驾驶导致失能失智护理状态", structure_text=""),
        PageRecord(doc_id="1", page=11, text="犹豫期 退还保险费", structure_text=""),
    ]
    index = BM25PageIndex(pages)

    results = index.search(["酒后驾驶", "失能失智", "责任免除"], top_k=2)

    assert [item.page for item in results] == [6, 1]
    assert results[0].bm25_score > results[1].bm25_score


def test_medical_compensation_rule_rejects_overpaying_option():
    question = Question(
        qid="ins_a_003",
        domain="insurance",
        split="A",
        question="李某因白血病复发住院，总费用8万元，医保报销3万元，自费5万元。假设所有费用均属保险责任，则三家保险公司共应赔付多少？",
        options={
            "A": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "B": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "C": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "D": "无法确定，因众安免赔额和复发类型未知",
        },
        answer_format="mcq",
        type="推理判断",
        doc_ids=["3", "5", "6"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "calculation": "合计13.5万", "support_refs": [], "missing_premises": []},
            "B": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.final_statuses["A"] == "false"
    assert audit.needs_self_check is True
    assert any("实际自费" in issue.message for issue in audit.issues)


def test_ambiguous_medical_question_falls_back_to_uncertainty_option():
    question = Question(
        qid="ins_a_003",
        domain="insurance",
        split="A",
        question="李某因白血病复发住院，总费用8万元，医保报销3万元，自费5万元。假设所有费用均属保险责任，则三家保险公司共应赔付多少？",
        options={
            "A": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "B": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "C": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "D": "无法确定，因众安免赔额和复发类型未知",
        },
        answer_format="mcq",
        type="推理判断",
        doc_ids=["3", "5", "6"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "false", "calculation": "题干已给出免赔额和复发类型", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.recommended_answer == "D"


def test_medical_overpay_conflict_recommends_uncertainty_option_when_only_uncertainty_remains():
    question = Question(
        qid="ins_a_003",
        domain="insurance",
        split="A",
        question="李某因白血病复发住院，总费用8万元，医保报销3万元，自费5万元。假设所有费用均属保险责任，则三家保险公司共应赔付多少？",
        options={
            "A": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "B": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "C": "众安：赔付5万；平安e生保：4.5万；太保：4万；合计13.5万",
            "D": "无法确定，因众安免赔额和复发类型未知",
        },
        answer_format="mcq",
        type="推理判断",
        doc_ids=["3", "5", "6"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.final_statuses["A"] == "false"
    assert audit.final_statuses["B"] == "false"
    assert audit.final_statuses["C"] == "false"
    assert audit.recommended_answer == "D"


def test_medical_compensation_rule_rejects_missing_commercial_deduction():
    question = Question(
        qid="ins_a_006",
        domain="insurance",
        split="A",
        question="王某投保了平安e生保和太保团体百万医疗。王某本人发生医疗费用2万元，医保报销8000元；其配偶发生医疗费用1.5万元，医保报销6000元。",
        options={
            "A": "e生保赔付1.1万元，太保赔付0.2万元，合计1.3万元",
            "B": "e生保赔付0.2万元，太保赔付0.9万元，合计1.1万元",
            "C": "e生保赔付1.1万元，太保赔付0万元，合计1.1万元",
            "D": "e生保赔付0.2万元，太保赔付0万元，合计0.2万元",
        },
        answer_format="mcq",
        type="推理判断",
        doc_ids=["5", "6"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "calculation": "e生保1.1万，太保0.2万", "support_refs": [], "missing_premises": []},
            "B": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "true", "calculation": "e生保1.1万，太保0万", "support_refs": [], "missing_premises": []},
            "D": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.final_statuses["A"] == "false"
    assert audit.final_statuses["C"] == "true"
    assert audit.needs_self_check is True


def test_ins_a_006_falls_back_to_zero_taibao_option_when_model_marks_all_false():
    question = Question(
        qid="ins_a_006",
        domain="insurance",
        split="A",
        question="王某投保了平安e生保（计划一：免赔额1万元，家庭共享）和太保团体百万医疗（免赔额1万元）。王某家庭三人同时参保e生保计划一，共享免赔额。",
        options={
            "A": "e生保赔付1.1万元，太保赔付0.2万元，合计1.3万元",
            "B": "e生保赔付0.2万元，太保赔付0.9万元，合计1.1万元",
            "C": "e生保赔付1.1万元，太保赔付0万元，合计1.1万元",
            "D": "e生保赔付0.2万元，太保赔付0万元，合计0.2万元",
        },
        answer_format="mcq",
        type="推理判断",
        doc_ids=["5", "6"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.recommended_answer == "C"


def test_multi_unknown_statuses_do_not_become_recommended_answer():
    question = Question(
        qid="ins_a_012",
        domain="insurance",
        split="A",
        question="关于“宽限期”后合同效力中止的处理，下列哪些产品的条款中明确：效力中止期间发生保险事故，保险人不承担保险责任？",
        options={"A": "国寿增益宝", "B": "太保团体百万医疗", "C": "平安家财险", "D": "平安食品安全责任险"},
        answer_format="multi",
        type="事实查询",
        doc_ids=["2", "6", "11", "14"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.recommended_answer == ""
    # 2026-06-24 pipeline overhaul: multi 全 unknown 必须触发 refine/self_check，
    # 不再保持 needs_self_check=False（spec §S1.2）。同时检查新加的 issue code。
    assert audit.needs_self_check is True
    assert any(issue.code == "multi_all_unknown" for issue in audit.issues)


def test_premise_rule_rejects_transport_option_without_trigger_facts():
    question = Question(
        qid="ins_a_014",
        domain="insurance",
        split="A",
        question="赵某因意外事故导致双耳失聪，他投保了以下哪些产品可以获得赔付？",
        options={
            "A": "平安安佑福重疾险（双耳失聪属于重大疾病）",
            "B": "平安e生保（住院医疗可赔付相关治疗费用）",
            "C": "平安预防接种意外险（与预防接种无关，不赔）",
            "D": "众安营运交通意外险（意外伤残，按伤残等级赔付）",
        },
        answer_format="multi",
        type="推理判断",
        doc_ids=["4", "5", "7", "8"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.final_statuses["D"] == "false"
    assert any("触发前提" in issue.message for issue in audit.issues)


def test_transport_rule_allows_explicit_bus_accident_facts():
    question = Question(
        qid="ins_a_017",
        domain="insurance",
        split="A",
        question="某被保险人同时拥有国寿增益宝、众安白血病医疗险、众安营运交通意外险、平安家财险。以下哪些事故会导致相应产品的赔付？",
        options={"C": "众安营运交通意外险：乘坐公交车发生车祸导致伤残"},
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["8"],
    )

    audit = audit_option_judgements(
        question,
        {"C": {"status": "true", "support_refs": [{"doc_id": "8", "pages": "2-3"}], "missing_premises": [], "calculation": ""}},
    )

    assert audit.final_statuses["C"] == "true"
    assert audit.issues == []


def test_formula_question_rejects_options_explicitly_saying_no_formula():
    question = Question(
        qid="ins_a_010",
        domain="insurance",
        split="A",
        question="关于“现金价值”的表述，下列哪些产品的条款中明确给出了具体的计算方法或公式？",
        options={
            "A": "平安智盈金生（给出了不同保单年度的比例公式）",
            "B": "国寿增益宝（现金价值=个人账户价值-退保费用）",
            "C": "平安安佑福重疾险（保单年度末现金价值载明，未给公式）",
            "D": "平安富鸿金生（保单年度末现金价值载明，未给公式）",
        },
        answer_format="multi",
        type="事实查询",
        doc_ids=["1", "2", "4", "16"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "unknown", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.final_statuses["D"] == "false"
    assert audit.recommended_answer == ""


def test_negative_coverage_option_turns_true_when_model_explanation_says_not_covered():
    question = Question(
        qid="ins_a_008",
        domain="insurance",
        split="A",
        question="关于“特定药品费用”的报销，下列哪些说法符合条款规定？",
        options={"B": "平安安佑福重疾险不涵盖院外特定药品费用"},
        answer_format="multi",
        type="比较分析",
        doc_ids=["4"],
    )

    audit = audit_option_judgements(
        question,
        {
            "B": {
                "status": "false",
                "support_refs": [],
                "missing_premises": ["条款仅包含重大疾病及身故保障，未提及院外特定药品费用责任"],
                "calculation": "",
            }
        },
    )

    assert audit.final_statuses["B"] == "true"
    assert audit.recommended_answer == "B"


def test_negative_coverage_option_turns_true_when_false_judgement_uses_wrong_product_refs():
    question = Question(
        qid="ins_a_008",
        domain="insurance",
        split="A",
        question="关于“特定药品费用”的报销，下列哪些说法符合条款规定？",
        options={"B": "平安安佑福重疾险不涵盖院外特定药品费用"},
        answer_format="multi",
        type="比较分析",
        doc_ids=["3", "4", "5"],
    )

    audit = audit_option_judgements(
        question,
        {
            "B": {
                "status": "false",
                "support_refs": [{"doc_id": "5", "pages": "10-12"}],
                "missing_premises": [],
                "calculation": "",
            }
        },
    )

    assert audit.final_statuses["B"] == "true"
    assert audit.recommended_answer == "B"


def test_leukemia_recurrence_hospitalization_scenario_is_payable_when_model_marks_unknown_for_general_limits():
    question = Question(
        qid="ins_a_017",
        domain="insurance",
        split="A",
        question="某被保险人同时拥有国寿增益宝、众安白血病医疗险、众安营运交通意外险、平安家财险。以下哪些事故会导致相应产品的赔付？",
        options={"B": "众安白血病医疗险：白血病复发住院"},
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["3"],
    )

    audit = audit_option_judgements(
        question,
        {
            "B": {
                "status": "unknown",
                "support_refs": [{"doc_id": "3", "pages": "1-3"}],
                "missing_premises": ["未明确是否为首次复发", "未明确是否在等待期后确诊"],
                "calculation": "条款列明急性白血病首次复发并住院治疗的费用可赔付",
            }
        },
    )

    assert audit.final_statuses["B"] == "true"
    assert audit.recommended_answer == "B"


def test_payable_product_question_rejects_options_that_explicitly_say_not_payable():
    question = Question(
        qid="ins_a_011",
        domain="insurance",
        split="A",
        question="李某同时投保了众安白血病医疗险、平安e生保、太保团体百万医疗、众安营运交通意外险。某日李某因车祸导致骨折住院，总费用5万元，医保报销2万元。以下哪些产品可以赔付？",
        options={
            "A": "众安白血病医疗险（仅保障白血病复发，不赔骨折）",
            "B": "平安e生保（一般医疗保险金可赔付）",
        },
        answer_format="multi",
        type="推理判断",
        doc_ids=["3", "5"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "support_refs": [{"doc_id": "3", "pages": "2"}], "missing_premises": [], "calculation": "选项描述不赔骨折属实"},
            "B": {"status": "true", "support_refs": [{"doc_id": "5", "pages": "3-4"}], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.final_statuses["A"] == "false"
    assert audit.final_statuses["B"] == "true"
    assert audit.recommended_answer == "B"


def test_answer_question_triggers_self_check_when_rules_find_hard_conflict():
    doc4 = {
        "structure": [{"title": "双耳失聪", "node_id": "0000", "start_index": 1, "end_index": 1, "summary": "双耳失聪属于重大疾病"}],
        "pages": [{"page": 1, "content": "双耳失聪属于重大疾病"}],
    }
    doc5 = {
        "structure": [{"title": "住院医疗", "node_id": "0000", "start_index": 1, "end_index": 1, "summary": "住院医疗可以赔付治疗费用"}],
        "pages": [{"page": 1, "content": "住院医疗可以赔付治疗费用"}],
    }
    doc7 = {
        "structure": [{"title": "预防接种", "node_id": "0000", "start_index": 1, "end_index": 1, "summary": "预防接种相关意外"}],
        "pages": [{"page": 1, "content": "预防接种相关意外"}],
    }
    doc8 = {
        "structure": [{"title": "营运交通工具", "node_id": "0000", "start_index": 1, "end_index": 1, "summary": "持有效客票乘坐营运交通工具，在交通工具内发生事故"}],
        "pages": [{"page": 1, "content": "持有效客票乘坐营运交通工具，在交通工具内发生事故"}],
    }
    question = Question(
        qid="ins_a_014",
        domain="insurance",
        split="A",
        question="赵某因意外事故导致双耳失聪，他投保了以下哪些产品可以获得赔付？",
        options={
            "A": "平安安佑福重疾险（双耳失聪属于重大疾病）",
            "B": "平安e生保（住院医疗可赔付相关治疗费用）",
            "C": "平安预防接种意外险（与预防接种无关，不赔）",
            "D": "众安营运交通意外险（意外伤残，按伤残等级赔付）",
        },
        answer_format="multi",
        type="推理判断",
        doc_ids=["4", "5", "7", "8"],
    )
    llm = FakeLLM(
        {
            "answer": [
                {
                    "answer": "ABD",
                    "option_judgements": {
                        "A": {"status": "true", "support_refs": [{"doc_id": "4", "pages": "1"}], "missing_premises": [], "calculation": ""},
                        "B": {"status": "true", "support_refs": [{"doc_id": "5", "pages": "1"}], "missing_premises": [], "calculation": ""},
                        "C": {"status": "false", "support_refs": [{"doc_id": "7", "pages": "1"}], "missing_premises": [], "calculation": ""},
                        "D": {"status": "true", "support_refs": [{"doc_id": "8", "pages": "1"}], "missing_premises": [], "calculation": ""},
                    },
                    "evidence_refs": [{"doc_id": "8", "pages": "1"}],
                    "calculation": "",
                    "confidence": "medium",
                }
            ],
            "self_check": [
                {
                    "answer": "AB",
                    "option_judgements": {
                        "A": {"status": "true", "support_refs": [{"doc_id": "4", "pages": "1"}], "missing_premises": [], "calculation": ""},
                        "B": {"status": "true", "support_refs": [{"doc_id": "5", "pages": "1"}], "missing_premises": [], "calculation": ""},
                        "C": {"status": "false", "support_refs": [{"doc_id": "7", "pages": "1"}], "missing_premises": [], "calculation": ""},
                        "D": {"status": "false", "support_refs": [{"doc_id": "8", "pages": "1"}], "missing_premises": ["题干未出现营运交通工具/有效客票/交通工具内"], "calculation": ""},
                    },
                    "evidence_refs": [{"doc_id": "4", "pages": "1"}, {"doc_id": "5", "pages": "1"}],
                    "calculation": "",
                    "confidence": "high",
                }
            ],
        }
    )

    result = answer_question(question, FakeIndex({"4": doc4, "5": doc5, "7": doc7, "8": doc8}), llm)

    assert result.answer == "AB"
    assert [stage for stage, _, _ in llm.calls] == ["answer", "self_check"]


def test_build_query_plan_for_financial_reports_includes_core_finance_terms():
    question = Question(
        qid="fin_a_001",
        domain="financial_reports",
        split="A",
        question="根据比亚迪连续两年的年度报告，下列关于公司经营业绩变化的描述中，哪些是准确的？",
        options={
            "A": "2025 年营业收入较 2024 年实现增长",
            "B": "2025 年归属于上市公司股东的净利润出现下滑",
            "C": "2025 年经营活动产生的现金流量净额优于 2024 年",
            "D": "2025 年研发投入占营业收入的比例较 2024 年有所下降",
        },
        answer_format="multi",
        type="财务指标对比分析",
        doc_ids=["annual_byd_2024_report", "annual_byd_2025_report"],
    )

    plan = build_query_plan(question)
    full_terms = set(plan.global_terms)
    for option in plan.option_queries.values():
        full_terms.update(option.terms)

    assert "营业收入" in full_terms
    assert "归属于上市公司股东的净利润" in full_terms
    assert "经营活动产生的现金流量净额" in full_terms
    assert "研发投入" in full_terms


def test_retrieve_evidence_uses_financial_default_per_doc_limit():
    structure = []
    pages_data = []
    for page in range(1, 13):
        title = f"page {page}"
        if page == 5:
            content = "主要会计数据和财务指标 营业收入 归属于上市公司股东的净利润"
        elif page == 9:
            content = "利润分配预案 现金分红 每10股派发"
        else:
            content = f"普通内容 {page}"
        structure.append({
            "title": title,
            "node_id": str(page - 1).zfill(4),
            "start_index": page,
            "end_index": page,
            "summary": content,
        })
        pages_data.append({"page": page, "content": content})

    index = FakeIndex({"annual_byd_2024_report": {"structure": structure, "pages": pages_data}})
    question = Question(
        qid="fin_a_001_synthetic",
        domain="financial_reports",
        split="A",
        question="比亚迪 2024 年报的营业收入和经营活动产生的现金流量净额是多少？",
        options={
            "A": "营业收入 8000 亿，经营活动产生的现金流量净额 1500 亿",
            "B": "其他",
        },
        answer_format="mcq",
        type="财务指标",
        doc_ids=["annual_byd_2024_report"],
    )

    selections = retrieve_evidence(question, index)

    assert any(_contains_page(s.pages, 5) for s in selections)
    assert any(s.doc_id == "annual_byd_2024_report" for s in selections)
    # 默认 per_doc_limit=6（来自 DomainSpec.financial_reports），page 9 也应被命中
    assert any(_contains_page(s.pages, 9) for s in selections)

    # 把 per_doc_limit 显式调到 1，top1=page 5；财报 radius=2 时窗口为 3-7，
    # 不应包含 9。
    limited = retrieve_evidence(question, index, per_doc_limit=1)
    assert not any(_contains_page(s.pages, 9) for s in limited)


def test_audit_for_financial_reports_does_not_trigger_insurance_rules():
    from task4_insurance.rules import audit_option_judgements
    question = Question(
        qid="fin_a_001",
        domain="financial_reports",
        split="A",
        question="比亚迪 2025 年营业收入与 2024 年相比的变化？",
        options={
            "A": "营业收入实现增长",
            "B": "营业收入下降",
            "C": "无法确定",
            "D": "持平",
        },
        answer_format="mcq",
        type="财务指标",
        doc_ids=["annual_byd_2024_report", "annual_byd_2025_report"],
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "calculation": "", "support_refs": [], "missing_premises": []},
            "B": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "C": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
            "D": {"status": "false", "calculation": "", "support_refs": [], "missing_premises": []},
        },
    )

    assert audit.final_statuses["A"] == "true"
    assert audit.final_statuses["B"] == "false"
    assert audit.issues == []
    assert audit.needs_self_check is False
    assert audit.recommended_answer == ""


def test_audit_rejects_unknown_domain():
    from task4_insurance.rules import audit_option_judgements
    question = Question(
        qid="x_a_001",
        domain="unknown_domain",
        split="A",
        question="?",
        options={"A": "a", "B": "b"},
        answer_format="mcq",
        type="x",
        doc_ids=["1"],
    )
    import pytest
    with pytest.raises(ValueError, match="domain"):
        audit_option_judgements(question, {"A": {"status": "true"}, "B": {"status": "false"}})


def _all_terms(plan):
    terms = set(plan.global_terms)
    for option in plan.option_queries.values():
        terms.update(option.terms)
    return terms


def test_build_query_plan_for_financial_contracts_includes_rating_and_underwriter():
    question = Question(
        qid="fc_a_001",
        domain="financial_contracts",
        split="A",
        question="text01 的主体信用评级是多少？发行规模是多少？主承销商是谁？",
        options={
            "A": "主体信用评级 AAA，发行规模 10 亿元，主承销商为 中信证券股份有限公司",
            "B": "主体信用评级 AA+，发行规模 5 亿元，主承销商为 国泰君安证券股份有限公司",
            "C": "无法确定",
            "D": "其他",
        },
        answer_format="mcq",
        type="债券合同",
        doc_ids=["text01"],
    )

    plan = build_query_plan(question)
    terms = _all_terms(plan)

    assert "主体信用评级" in terms
    assert "主承销商" in terms
    assert "发行规模" in terms


def test_build_query_plan_for_regulatory_includes_term_and_workdays():
    question = Question(
        qid="reg_a_001",
        domain="regulatory",
        split="A",
        question="根据《管理办法》第三十二条，金融机构应当在 30 个工作日内提交差异报告，不得拒绝核对。",
        options={
            "A": "金融机构应当在 30 个工作日内提交差异报告",
            "B": "金融机构不得拒绝核对",
            "C": "其他",
            "D": "无法确定",
        },
        answer_format="multi",
        type="监管法规",
        doc_ids=["csrc_0001"],
    )

    plan = build_query_plan(question)
    terms = _all_terms(plan)

    assert "第三十二条" in terms
    assert "不得" in terms
    assert "应当" in terms
    # 期限 30 个工作日，允许拆分匹配
    assert any("30" in term for term in terms)
    assert any("工作日" in term for term in terms)


def test_build_query_plan_for_research_includes_year_and_cagr():
    question = Question(
        qid="res_a_001",
        domain="research",
        split="A",
        question="2025 年 ICT 行业市场规模和 CAGR 分别是多少？",
        options={
            "A": "2025 年市场规模 1500 亿元，CAGR 为 15%",
            "B": "2025 年市场规模 800 亿元，CAGR 为 8%",
            "C": "无法确定",
            "D": "其他",
        },
        answer_format="mcq",
        type="行业研报",
        doc_ids=["pack2_text01"],
    )

    plan = build_query_plan(question)
    terms = _all_terms(plan)

    assert "CAGR" in terms
    assert "2025" in terms
    assert "市场规模" in terms
    assert "亿元" in terms


def _make_synthetic_doc(pages_data):
    structure = []
    for page in pages_data:
        structure.append({
            "title": f"page {page['page']}",
            "node_id": str(page["page"] - 1).zfill(4),
            "start_index": page["page"],
            "end_index": page["page"],
            "summary": page["content"],
        })
    return {"structure": structure, "pages": pages_data}


def test_retrieve_evidence_for_financial_contracts_hits_rating_page():
    doc = _make_synthetic_doc([
        {"page": 1, "content": "封面 募集说明书 text01"},
        {"page": 2, "content": "目录 各章节标题"},
        {"page": 3, "content": "发行人 ABC 集团有限公司 主体信用评级 AAA 主承销商 中信证券股份有限公司 发行规模 10 亿元"},
        {"page": 4, "content": "其他无关内容"},
    ])
    index = FakeIndex({"text01": doc})
    question = Question(
        qid="fc_a_002",
        domain="financial_contracts",
        split="A",
        question="text01 的主体信用评级是多少？主承销商是谁？",
        options={
            "A": "主体信用评级 AAA，主承销商为 中信证券股份有限公司",
            "B": "主体信用评级 AA+，主承销商为 其他机构",
        },
        answer_format="mcq",
        type="债券合同",
        doc_ids=["text01"],
    )

    selections = retrieve_evidence(question, index)

    assert any(s.doc_id == "text01" and _contains_page(s.pages, 3) for s in selections)


def test_retrieve_evidence_for_regulatory_hits_workdays_page():
    doc = _make_synthetic_doc([
        {"page": 1, "content": "中华人民共和国 管理办法 总则"},
        {"page": 2, "content": "第三十二条 金融机构应当在 30 个工作日内提交差异报告，不得拒绝核对"},
        {"page": 3, "content": "附则"},
    ])
    index = FakeIndex({"csrc_0001": doc})
    question = Question(
        qid="reg_a_002",
        domain="regulatory",
        split="A",
        question="根据《管理办法》，金融机构应在多少个工作日内提交差异报告？",
        options={
            "A": "30 个工作日",
            "B": "60 个工作日",
        },
        answer_format="mcq",
        type="监管法规",
        doc_ids=["csrc_0001"],
    )

    selections = retrieve_evidence(question, index)

    assert any(s.doc_id == "csrc_0001" and _contains_page(s.pages, 2) for s in selections)


def test_retrieve_evidence_for_research_hits_market_size_page():
    doc = _make_synthetic_doc([
        {"page": 1, "content": "封面 ICT 行业研究报告"},
        {"page": 2, "content": "2025 年 ICT 行业市场规模 1500 亿元 CAGR 15% 同比增长 12%"},
        {"page": 3, "content": "风险提示"},
    ])
    index = FakeIndex({"pack2_text01": doc})
    question = Question(
        qid="res_a_002",
        domain="research",
        split="A",
        question="2025 年 ICT 行业市场规模和 CAGR 分别是多少？",
        options={
            "A": "2025 年市场规模 1500 亿元，CAGR 为 15%",
            "B": "2025 年市场规模 800 亿元，CAGR 为 8%",
        },
        answer_format="mcq",
        type="行业研报",
        doc_ids=["pack2_text01"],
    )

    selections = retrieve_evidence(question, index)

    assert any(s.doc_id == "pack2_text01" and _contains_page(s.pages, 2) for s in selections)


def _generic_question(domain: str, answer_format: str, options: dict[str, str], *, doc_ids: list[str] | None = None) -> Question:
    return Question(
        qid=f"{domain}_a_gen",
        domain=domain,
        split="A",
        question="generic audit test",
        options=options,
        answer_format=answer_format,
        type="generic",
        doc_ids=doc_ids or ["text01"],
    )


def test_generic_audit_for_financial_contracts_multi_recommends_true_letters():
    question = _generic_question(
        "financial_contracts",
        "multi",
        {"A": "a", "B": "b", "C": "c", "D": "d"},
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
            "C": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.recommended_answer == "AC"


def test_generic_audit_for_regulatory_tf_multi_true_triggers_self_check():
    question = _generic_question(
        "regulatory",
        "tf",
        {"A": "a", "B": "b"},
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.needs_self_check is True
    assert audit.recommended_answer == ""


def test_generic_audit_for_research_mcq_single_true_recommends_letter():
    question = _generic_question(
        "research",
        "mcq",
        {"A": "a", "B": "b", "C": "c", "D": "d"},
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.recommended_answer == "A"


def test_generic_audit_keeps_financial_reports_no_recommendation():
    question = _generic_question(
        "financial_reports",
        "mcq",
        {"A": "a", "B": "b", "C": "c", "D": "d"},
        doc_ids=["annual_byd_2024_report"],
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.recommended_answer == ""
    assert audit.issues == []


def test_generic_audit_normalizes_invalid_status():
    question = _generic_question(
        "research",
        "mcq",
        {"A": "a", "B": "b"},
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "probably true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.final_statuses["A"] == "unknown"


def test_generic_audit_flags_out_of_scope_support_ref():
    question = _generic_question(
        "regulatory",
        "mcq",
        {"A": "a", "B": "b"},
        doc_ids=["csrc_0271"],
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {
                "status": "true",
                "support_refs": [{"doc_id": "csrc_9999", "pages": "1"}],
                "missing_premises": [],
                "calculation": "",
            },
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.needs_self_check is True
    assert any(issue.code == "out_of_scope_evidence_ref" for issue in audit.issues)


def test_generic_audit_flags_out_of_scope_top_level_evidence_refs():
    question = _generic_question(
        "research",
        "mcq",
        {"A": "a", "B": "b"},
        doc_ids=["pack2_text01"],
    )
    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "true", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
        evidence_refs=[{"doc_id": "foo", "pages": "1"}],
    )

    assert audit.needs_self_check is True
    assert any(issue.code == "out_of_scope_evidence_ref" for issue in audit.issues)


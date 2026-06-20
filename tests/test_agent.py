import json

import pytest

from task4_insurance.agent import (
    OpenAICompatibleLLM,
    PageSelection,
    RetrievalGuard,
    answer_question,
    normalize_answer,
)
from task4_insurance.question_loader import Question
from task4_insurance.rules import RuleAuditResult


def test_retrieval_guard_rejects_doc_ids_outside_question_scope():
    guard = RetrievalGuard({"1", "2"})

    assert guard.validate_doc_ids(["2", "1", "2"]) == ["2", "1"]

    with pytest.raises(ValueError, match="outside allowed doc_ids"):
        guard.validate_doc_ids(["1", "3"])


@pytest.mark.parametrize(
    ("raw", "fmt", "expected"),
    [
        ("答案：C。", "mcq", "C"),
        ("BAAC", "multi", "ABC"),
        ("A, C；D", "multi", "ACD"),
        ("判断为B", "tf", "B"),
    ],
)
def test_normalize_answer_extracts_legal_letters(raw, fmt, expected):
    assert normalize_answer(raw, fmt) == expected


@pytest.mark.parametrize("raw,fmt", [("", "mcq"), ("无", "multi"), ("E", "tf")])
def test_normalize_answer_rejects_empty_or_illegal_answers(raw, fmt):
    with pytest.raises(ValueError):
        normalize_answer(raw, fmt)


class FakeIndex:
    def __init__(self):
        self.structure_calls = []
        self.page_calls = []

    def get_structure(self, doc_id):
        self.structure_calls.append(doc_id)
        return [{"title": "保险责任", "node_id": "0001", "start_index": 1, "end_index": 2}]

    def get_pages(self, doc_id, pages):
        self.page_calls.append((doc_id, pages))
        return [{"page": 1, "content": f"doc {doc_id} evidence content"}]


class FakeLLM:
    def __init__(self):
        self.calls = []

    def complete_json(self, stage, qid, payload):
        self.calls.append((stage, qid, payload))
        if stage == "answer":
            return (
                {
                    "answer": "B",
                    "option_judgements": {"A": "错误", "B": "正确"},
                    "evidence_refs": [{"doc_id": "1", "pages": "1"}],
                    "calculation": "mock calculation",
                    "confidence": "high",
                },
                {"prompt_tokens": 20, "completion_tokens": 3, "total_tokens": 23},
                {"raw": json.dumps({"answer": "B"})},
            )
        raise AssertionError(stage)


def test_answer_question_uses_only_allowed_docs_and_records_evidence_and_usage():
    question = Question(
        qid="ins_a_001",
        domain="insurance",
        split="A",
        question="mock question",
        options={"A": "wrong", "B": "right"},
        answer_format="mcq",
        type="mock",
        doc_ids=["1"],
    )
    index = FakeIndex()
    llm = FakeLLM()

    result = answer_question(question, index, llm)

    assert result.answer == "B"
    assert index.structure_calls == ["1"]
    assert index.page_calls == [("1", "1-2"), ("1", "1-2")]
    assert result.usage.total_tokens == 23
    assert result.evidence["page_selections"] == [PageSelection("1", "1-2", "混合检索未命中强特征，回退到首页附近页码")]
    assert result.evidence["retrieval_reasons"] == ["混合检索未命中强特征，回退到首页附近页码"]
    assert result.evidence["pages"][0]["content"] == "doc 1 evidence content"


def test_openai_compatible_llm_retries_without_json_mode_when_model_rejects_it():
    class FakeUsage:
        def model_dump(self):
            return {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5}

    class FakeMessage:
        def __init__(self, content):
            self.content = content

    class FakeChoice:
        def __init__(self, content):
            self.message = FakeMessage(content)
            self.finish_reason = "stop"

    class FakeResponse:
        def __init__(self, content):
            self.choices = [FakeChoice(content)]
            self.usage = FakeUsage()

    class FakeCompletions:
        def __init__(self):
            self.calls = []

        def create(self, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                raise RuntimeError("json_object is not supported by this model")
            return FakeResponse('{"answer":"B"}')

    llm = object.__new__(OpenAICompatibleLLM)
    llm.model_name = "fake-model"
    llm.client = type(
        "FakeClient",
        (),
        {"chat": type("FakeChat", (), {"completions": FakeCompletions()})()},
    )()

    parsed, usage, raw = llm.complete_json("answer", "ins_a_001", {"question": "x"})

    assert parsed == {"answer": "B"}
    assert usage["total_tokens"] == 5
    assert raw["content"] == '{"answer":"B"}'
    assert "response_format" in llm.client.chat.completions.calls[0]
    assert "response_format" not in llm.client.chat.completions.calls[1]


def test_finalize_answer_uses_model_answer_when_audit_has_no_recommendation():
    question = Question(
        qid="ins_a_012",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "one", "B": "two", "C": "three", "D": "four"},
        answer_format="multi",
        type="mock",
        doc_ids=["1"],
    )
    audit = RuleAuditResult(
        final_statuses={"A": "unknown", "B": "unknown", "C": "unknown", "D": "unknown"},
        issues=[],
        needs_self_check=False,
        recommended_answer="",
    )

    from task4_insurance.agent import _finalize_answer

    assert _finalize_answer(question, {"answer": "A"}, audit) == "A"


def test_finalize_answer_uses_rule_recommendation_when_hard_issue_exists():
    question = Question(
        qid="ins_a_014",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "one", "B": "two", "C": "three", "D": "four"},
        answer_format="multi",
        type="mock",
        doc_ids=["1"],
    )
    audit = RuleAuditResult(
        final_statuses={"A": "true", "B": "true", "C": "false", "D": "false"},
        issues=[],
        needs_self_check=False,
        recommended_answer="AB",
    )

    from task4_insurance.agent import _finalize_answer

    assert _finalize_answer(question, {"answer": "ABD"}, audit) == "AB"


def test_normalize_option_judgements_accepts_boolean_statuses():
    question = Question(
        qid="ins_a_014",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "one", "B": "two"},
        answer_format="multi",
        type="mock",
        doc_ids=["1"],
    )

    from task4_insurance.agent import _normalize_option_judgements

    normalized = _normalize_option_judgements({"A": True, "B": False}, question)

    assert normalized["A"]["status"] == "true"
    assert normalized["B"]["status"] == "false"


def test_normalize_option_judgements_uses_answer_letters_when_structured_judgements_missing():
    question = Question(
        qid="ins_a_003",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "one", "B": "two", "C": "three", "D": "four"},
        answer_format="mcq",
        type="mock",
        doc_ids=["1"],
    )

    from task4_insurance.agent import _normalize_option_judgements

    normalized = _normalize_option_judgements({}, question, fallback_answer="ABC")

    assert normalized["A"]["status"] == "true"
    assert normalized["B"]["status"] == "true"
    assert normalized["C"]["status"] == "true"
    assert normalized["D"]["status"] == "unknown"


def test_system_prompt_returns_insurance_prompt_for_insurance_domain():
    from task4_insurance.agent import _system_prompt
    answer_prompt = _system_prompt("answer", "insurance")
    self_check_prompt = _system_prompt("self_check", "insurance")
    assert "保险" in answer_prompt
    assert "保险" in self_check_prompt
    assert "费用补偿" in self_check_prompt or "营运交通" in self_check_prompt


def test_system_prompt_returns_financial_prompt_for_financial_reports_domain():
    from task4_insurance.agent import _system_prompt
    answer_prompt = _system_prompt("answer", "financial_reports")
    self_check_prompt = _system_prompt("self_check", "financial_reports")
    for keyword in ("年报", "公司", "年份"):
        assert keyword in answer_prompt
    for keyword in ("公司", "年份", "同比"):
        assert keyword in self_check_prompt


def test_system_prompt_repair_is_domain_independent():
    from task4_insurance.agent import _system_prompt
    insurance_repair = _system_prompt("repair_answer", "insurance")
    financial_repair = _system_prompt("repair_answer", "financial_reports")
    assert insurance_repair == financial_repair
    assert "答案格式修复器" in insurance_repair


def test_complete_json_uses_domain_from_payload(monkeypatch):
    from task4_insurance.agent import OpenAICompatibleLLM
    captured = {}

    class FakeUsage:
        def model_dump(self):
            return {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}

    class FakeMessage:
        def __init__(self, content):
            self.content = content

    class FakeChoice:
        def __init__(self, content):
            self.message = FakeMessage(content)
            self.finish_reason = "stop"

    class FakeResponse:
        def __init__(self, content):
            self.choices = [FakeChoice(content)]
            self.usage = FakeUsage()

    class FakeCompletions:
        def create(self, **kwargs):
            captured["messages"] = kwargs["messages"]
            return FakeResponse('{"answer":"A"}')

    llm = object.__new__(OpenAICompatibleLLM)
    llm.model_name = "fake-model"
    llm.client = type("FakeClient", (), {"chat": type("FakeChat", (), {"completions": FakeCompletions()})()})()

    payload = {"question": {"domain": "financial_reports"}}
    llm.complete_json("answer", "fin_a_001", payload)

    system_text = captured["messages"][0]["content"]
    assert "年报" in system_text


def test_system_prompt_returns_financial_contracts_prompt():
    from task4_insurance.agent import _system_prompt
    answer_prompt = _system_prompt("answer", "financial_contracts")
    self_check_prompt = _system_prompt("self_check", "financial_contracts")
    for keyword in ("发行人", "评级", "中介机构"):
        assert keyword in answer_prompt
    assert self_check_prompt
    assert len(self_check_prompt) > 0


def test_system_prompt_returns_regulatory_prompt():
    from task4_insurance.agent import _system_prompt
    answer_prompt = _system_prompt("answer", "regulatory")
    self_check_prompt = _system_prompt("self_check", "regulatory")
    for keyword in ("应当", "不得", "施行日期"):
        assert keyword in answer_prompt
    assert self_check_prompt
    assert len(self_check_prompt) > 0


def test_system_prompt_returns_research_prompt():
    from task4_insurance.agent import _system_prompt
    answer_prompt = _system_prompt("answer", "research")
    self_check_prompt = _system_prompt("self_check", "research")
    for keyword in ("年份", "单位", "复合增速"):
        assert keyword in answer_prompt
    assert self_check_prompt
    assert len(self_check_prompt) > 0


def test_system_prompt_repair_is_identical_across_five_domains():
    from task4_insurance.agent import _system_prompt
    domains = ["insurance", "financial_reports", "financial_contracts", "regulatory", "research"]
    repairs = [_system_prompt("repair_answer", d) for d in domains]
    assert len(set(repairs)) == 1
    assert "答案格式修复器" in repairs[0]


def test_system_prompt_rejects_unknown_domain():
    from task4_insurance.agent import _system_prompt
    with pytest.raises(ValueError):
        _system_prompt("answer", "unknown")


class _EvidenceFilterLLM:
    def __init__(self):
        self.calls = []

    def complete_json(self, stage, qid, payload):
        self.calls.append((stage, qid, payload))
        if stage == "answer":
            return (
                {
                    "answer": "B",
                    "option_judgements": {"A": {"status": "false"}, "B": {"status": "true"}},
                    "evidence_refs": [
                        {"doc_id": "1", "pages": "1"},
                        {"doc_id": "99", "pages": "2"},
                    ],
                    "calculation": "",
                    "confidence": "high",
                },
                {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
                {"raw": "{}"},
            )
        raise AssertionError(stage)


def test_answer_question_filters_out_of_scope_evidence_refs_in_final_evidence():
    question = Question(
        qid="ins_a_001",
        domain="insurance",
        split="A",
        question="mock question",
        options={"A": "wrong", "B": "right"},
        answer_format="mcq",
        type="mock",
        doc_ids=["1"],
    )
    index = FakeIndex()
    llm = _EvidenceFilterLLM()

    result = answer_question(question, index, llm)

    assert all(ref["doc_id"] == "1" for ref in result.evidence["evidence_refs"])

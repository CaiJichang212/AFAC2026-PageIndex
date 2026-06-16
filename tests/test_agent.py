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
        if stage == "select_pages":
            return (
                {
                    "selections": [
                        {"doc_id": "1", "pages": "1", "reason": "contains evidence"},
                    ]
                },
                {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
                {"raw": json.dumps({"selections": []})},
            )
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
    assert index.page_calls == [("1", "1")]
    assert result.usage.total_tokens == 38
    assert result.evidence["page_selections"] == [PageSelection("1", "1", "contains evidence")]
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

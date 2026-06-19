from pathlib import Path

import pytest

from task4_insurance import cli
from task4_insurance.agent import AnswerResult, TokenUsage
from task4_insurance.config import AppConfig
from task4_insurance.question_loader import Question


def test_prepare_index_can_limit_to_requested_doc_ids(tmp_path):
    config = AppConfig.default()

    class FakeClient:
        def __init__(self):
            self.documents = {}
            self.saved_doc_ids = []

        def _save_doc(self, doc_id):
            self.saved_doc_ids.append(doc_id)
            self.documents[doc_id] = {"id": doc_id}

    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config
    adapter.client = FakeClient()
    adapter.manifest = {"domain": "insurance", "documents": {}}
    adapter._save_manifest = lambda: None
    adapter._build_lightweight_pdf_doc = lambda source_path: {
        "type": "pdf",
        "path": str(source_path),
        "doc_name": source_path.name,
        "doc_description": "",
        "page_count": 1,
        "structure": [{"title": "保险责任", "node_id": "0001", "start_index": 1, "end_index": 1}],
    }

    manifest = cli.PageIndexAdapter.prepare_index(adapter, doc_ids=["1", "3"])

    assert sorted(manifest["documents"]) == ["1", "3"]
    assert len(adapter.client.saved_doc_ids) == 2


def test_build_lightweight_pdf_doc_includes_cached_pages_for_retrieval():
    config = AppConfig.default()
    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config

    doc = cli.PageIndexAdapter._build_lightweight_pdf_doc(adapter, config.raw_insurance_dir / "1.pdf")

    assert doc["page_count"] >= 1
    assert len(doc["pages"]) == doc["page_count"]
    assert doc["pages"][0]["page"] == 1
    assert doc["pages"][0]["content"]


def test_inspect_question_prepares_only_question_doc_ids(monkeypatch, tmp_path):
    config = AppConfig.default()
    question = Question(
        qid="ins_a_001",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "x", "B": "y"},
        answer_format="mcq",
        type="mock",
        doc_ids=["1", "2", "15", "16"],
    )
    recorded = {}

    class FakeAdapter:
        def __init__(self, _config):
            self.config = _config

        def prepare_index(self, *, force=False, doc_ids=None):
            recorded["doc_ids"] = doc_ids
            recorded["force"] = force
            return {"documents": {}}

        def scoped(self, allowed_doc_ids):
            recorded["scoped"] = list(allowed_doc_ids)
            return self

        def get_structure(self, doc_id):
            return []

        def get_pages(self, doc_id, pages):
            return []

    class FakeLLM:
        model_name = "fake-model"

    def fake_answer_question(_question, _adapter, _llm):
        return AnswerResult(
            qid=_question.qid,
            answer="A",
            usage=TokenUsage(1, 1, 2),
            evidence={},
            raw_response={},
            model_calls=[],
        )

    monkeypatch.setattr(cli, "PageIndexAdapter", FakeAdapter)
    monkeypatch.setattr(cli, "OpenAICompatibleLLM", lambda cfg: FakeLLM())
    monkeypatch.setattr(cli, "answer_question", fake_answer_question)
    monkeypatch.setattr(cli, "_run_dir", lambda _config, _run_id: tmp_path / "run")
    monkeypatch.setattr(cli, "load_insurance_questions", lambda _config: [question])

    cli._inspect_question(config, qid="ins_a_001", run_id="demo", force_index=False)

    assert recorded["doc_ids"] == ["1", "2", "15", "16"]
    assert recorded["scoped"] == ["1", "2", "15", "16"]


def test_run_questions_can_filter_small_batch(monkeypatch, tmp_path):
    config = AppConfig.default()
    questions = [
        Question("ins_a_001", "insurance", "A", "q1", {"A": "a"}, "mcq", "mock", ["1"]),
        Question("ins_a_002", "insurance", "A", "q2", {"A": "a"}, "mcq", "mock", ["2"]),
        Question("ins_a_003", "insurance", "A", "q3", {"A": "a"}, "mcq", "mock", ["3"]),
    ]
    recorded = {"answered": []}

    class FakeAdapter:
        def __init__(self, _config):
            self.config = _config

        def prepare_index(self, *, force=False, doc_ids=None):
            recorded["prepared_doc_ids"] = doc_ids
            return {"documents": {}}

        def scoped(self, allowed_doc_ids):
            return self

    class FakeLLM:
        model_name = "fake-model"

    def fake_answer_one(question, adapter, llm, audit):
        recorded["answered"].append(question.qid)
        return AnswerResult(
            qid=question.qid,
            answer="A",
            usage=TokenUsage(1, 1, 2),
            evidence={},
            raw_response={},
            model_calls=[],
        )

    monkeypatch.setattr(cli, "PageIndexAdapter", FakeAdapter)
    monkeypatch.setattr(cli, "OpenAICompatibleLLM", lambda cfg: FakeLLM())
    monkeypatch.setattr(cli, "_answer_one", fake_answer_one)
    monkeypatch.setattr(cli, "_run_dir", lambda _config, _run_id: tmp_path / "run")
    monkeypatch.setattr(cli, "load_insurance_questions", lambda _config: questions)

    cli._run_questions(config, run_id="demo", force_index=False, qids=["ins_a_002", "ins_a_003"], limit=1)

    assert recorded["answered"] == ["ins_a_002"]
    assert recorded["prepared_doc_ids"] == ["2"]


def test_prepare_index_for_financial_reports_writes_only_requested_doc_id(monkeypatch):
    config = AppConfig.default(domain="financial_reports")

    class FakeClient:
        def __init__(self):
            self.documents = {}
            self.saved_doc_ids = []

        def _save_doc(self, doc_id):
            self.saved_doc_ids.append(doc_id)
            self.documents[doc_id] = {"id": doc_id}

    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config
    adapter.client = FakeClient()
    adapter.manifest = {"domain": "financial_reports", "documents": {}}
    adapter._save_manifest = lambda: None
    adapter._build_lightweight_pdf_doc = lambda source_path: {
        "type": "pdf",
        "path": str(source_path),
        "doc_name": source_path.name,
        "doc_description": "",
        "page_count": 1,
        "structure": [],
    }

    manifest = cli.PageIndexAdapter.prepare_index(adapter, doc_ids=["annual_byd_2024_report"])

    assert sorted(manifest["documents"]) == ["annual_byd_2024_report"]
    entry = manifest["documents"]["annual_byd_2024_report"]
    assert entry["source_path"].endswith("annual_byd_2024_report.PDF")
    assert manifest["domain"] == "financial_reports"


def test_prepare_index_rejects_doc_ids_outside_domain():
    config = AppConfig.default(domain="financial_reports")
    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config
    adapter.manifest = {"domain": "financial_reports", "documents": {}}

    with pytest.raises(ValueError):
        cli.PageIndexAdapter.prepare_index(adapter, doc_ids=["1"])


def test_load_manifest_default_for_financial_reports(tmp_path):
    from task4_insurance.pageindex_adapter import PageIndexAdapter

    config = AppConfig.default(domain="financial_reports")
    adapter = object.__new__(PageIndexAdapter)
    adapter.config = config
    object.__setattr__(adapter.config, "pageindex_manifest_path", tmp_path / "non_existing.json")

    result = PageIndexAdapter._load_manifest(adapter)

    assert result == {"domain": "financial_reports", "documents": {}}


def test_load_manifest_rejects_cross_domain(tmp_path):
    import json as _json

    from task4_insurance.pageindex_adapter import PageIndexAdapter

    config = AppConfig.default(domain="financial_reports")
    adapter = object.__new__(PageIndexAdapter)
    adapter.config = config
    manifest_path = tmp_path / "manifest.json"
    manifest_path.write_text(_json.dumps({"domain": "insurance", "documents": {}}), encoding="utf-8")
    object.__setattr__(adapter.config, "pageindex_manifest_path", manifest_path)

    with pytest.raises(ValueError, match="domain"):
        PageIndexAdapter._load_manifest(adapter)


def test_load_manifest_legacy_insurance_without_domain_field(tmp_path):
    import json as _json

    from task4_insurance.pageindex_adapter import PageIndexAdapter

    config = AppConfig.default()
    adapter = object.__new__(PageIndexAdapter)
    adapter.config = config
    manifest_path = tmp_path / "legacy.json"
    manifest_path.write_text(_json.dumps({"documents": {"1": {}}}), encoding="utf-8")
    object.__setattr__(adapter.config, "pageindex_manifest_path", manifest_path)

    result = PageIndexAdapter._load_manifest(adapter)

    assert result["domain"] == "insurance"
    assert "1" in result["documents"]

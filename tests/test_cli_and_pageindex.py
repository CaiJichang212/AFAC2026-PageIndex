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
    for doc_id in ("1", "3"):
        entry = manifest["documents"][doc_id]
        assert entry["source_type"] == "pdf"
        assert entry["parser_version"] == "logical-pages-v1"


def test_build_lightweight_pdf_doc_includes_cached_pages_for_retrieval():
    config = AppConfig.default()
    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config

    doc = cli.PageIndexAdapter._build_lightweight_pdf_doc(adapter, config.raw_insurance_dir / "1.pdf")

    assert doc["page_count"] >= 1
    assert len(doc["pages"]) == doc["page_count"]
    assert doc["pages"][0]["page"] == 1
    assert doc["pages"][0]["content"]


def test_detect_repeated_header_skips_running_header_for_long_pdf():
    from task4_insurance.pageindex_adapter import _detect_repeated_header_lines, _page_title

    page_texts = []
    for idx in range(1, 21):
        if idx == 5:
            page_texts.append(
                "比亚迪股份有限公司2024 年年度报告全文\n第三节 主要会计数据和财务指标\n营业收入 777,102,455"
            )
        elif idx == 9:
            page_texts.append(
                "比亚迪股份有限公司2024 年年度报告全文\n利润分配预案\n每10股派发现金分红 39.74元（含税）"
            )
        else:
            page_texts.append(
                f"比亚迪股份有限公司2024 年年度报告全文\n第 {idx} 页\n常规正文 {idx}"
            )

    headers = _detect_repeated_header_lines(page_texts)
    assert "比亚迪股份有限公司2024 年年度报告全文" in headers

    # 跳过页眉后，第 5 页与第 9 页的 title 应反映真实小节，而不是页眉。
    title_page_5 = _page_title(page_texts[4], 5, skip_lines=headers)
    title_page_9 = _page_title(page_texts[8], 9, skip_lines=headers)
    assert "主要会计数据和财务指标" in title_page_5
    assert "利润分配预案" in title_page_9


def test_detect_repeated_header_returns_empty_for_short_pdf():
    from task4_insurance.pageindex_adapter import _detect_repeated_header_lines

    # 短 PDF（< min_pages）不应误判页眉。
    pages = ["保险条款总则\n第一条 ...", "保险责任\n本保险..."]
    assert _detect_repeated_header_lines(pages) == frozenset()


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

    def fake_answer_question(_question, _adapter, _llm, *, config=None, fact_cache=None):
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
    monkeypatch.setattr(cli, "load_questions", lambda _config: [question])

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

    def fake_answer_one(question, adapter, llm, audit, *, config=None, fact_cache=None):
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
    monkeypatch.setattr(cli, "load_questions", lambda _config: questions)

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
    assert entry["source_type"] == "pdf"
    assert entry["parser_version"] == "logical-pages-v1"
    assert manifest["domain"] == "financial_reports"


def test_prepare_index_reuses_legacy_insurance_entry_without_new_fields():
    """Legacy insurance manifests (no source_type/parser_version) must keep
    being reusable as long as the PDF source_path matches and the workspace
    still holds the indexed pageindex_doc_id; on reuse the new fields should
    be backfilled."""

    config = AppConfig.default()
    source_path = str((config.raw_insurance_dir / "1.pdf").resolve())

    class FakeClient:
        def __init__(self):
            self.documents = {"legacy-doc-1": {"id": "legacy-doc-1"}}
            self.saved_doc_ids = []

        def _save_doc(self, doc_id):
            self.saved_doc_ids.append(doc_id)
            self.documents[doc_id] = {"id": doc_id}

    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config
    adapter.client = FakeClient()
    adapter.manifest = {
        "domain": "insurance",
        "documents": {
            "1": {
                "source_path": source_path,
                "pageindex_doc_id": "legacy-doc-1",
                "indexed_at": 1700000000.0,
            }
        },
    }
    adapter._save_manifest = lambda: None
    adapter._build_lightweight_pdf_doc = lambda _path: (_ for _ in ()).throw(
        AssertionError("Should not re-index legacy insurance entry")
    )

    manifest = cli.PageIndexAdapter.prepare_index(adapter, doc_ids=["1"])

    entry = manifest["documents"]["1"]
    assert adapter.client.saved_doc_ids == []
    assert entry["pageindex_doc_id"] == "legacy-doc-1"
    assert entry["source_type"] == "pdf"
    assert entry["parser_version"] == "logical-pages-v1"


def test_prepare_index_reindexes_when_parser_version_mismatches():
    """For the new domains we must require a strict parser_version match;
    a stale entry should trigger re-indexing."""

    config = AppConfig.default(domain="financial_reports")
    source_path = str(
        (config.raw_doc_dir / "annual_byd_2024_report.PDF").resolve()
    )

    class FakeClient:
        def __init__(self):
            self.documents = {"old-doc": {"id": "old-doc"}}
            self.saved_doc_ids = []

        def _save_doc(self, doc_id):
            self.saved_doc_ids.append(doc_id)
            self.documents[doc_id] = {"id": doc_id}

    adapter = object.__new__(cli.PageIndexAdapter)
    adapter.config = config
    adapter.client = FakeClient()
    adapter.manifest = {
        "domain": "financial_reports",
        "documents": {
            "annual_byd_2024_report": {
                "source_path": source_path,
                "source_type": "pdf",
                "parser_version": "logical-pages-v0",
                "pageindex_doc_id": "old-doc",
                "indexed_at": 1700000000.0,
            }
        },
    }
    adapter._save_manifest = lambda: None
    adapter._build_lightweight_pdf_doc = lambda _path: {
        "type": "pdf",
        "path": str(_path),
        "doc_name": _path.name,
        "doc_description": "",
        "page_count": 1,
        "structure": [],
    }

    manifest = cli.PageIndexAdapter.prepare_index(
        adapter, doc_ids=["annual_byd_2024_report"]
    )

    entry = manifest["documents"]["annual_byd_2024_report"]
    assert len(adapter.client.saved_doc_ids) == 1
    assert entry["parser_version"] == "logical-pages-v1"
    # New pageindex doc id is generated; the legacy one is no longer used.
    assert entry["pageindex_doc_id"] != "old-doc"


def test_get_pages_returns_cached_html_pages_for_regulatory_doc():
    """``PageIndexAdapter.get_pages`` should work for HTML/TXT cached pages
    written by the new document_sources parser."""
    import json

    from task4_insurance.document_sources import DocumentSource, parse_document
    from task4_insurance.pageindex_adapter import PageIndexAdapter

    config = AppConfig.default(domain="regulatory")
    html_path = (
        config.raw_doc_dir / "html" / "csrc_0271.html"
    )
    parsed = parse_document(
        DocumentSource(
            doc_id="csrc_0271", path=html_path, source_type="html"
        ),
        config.domain_spec.summary_keywords,
    )

    class StubClient:
        def __init__(self, doc):
            self.documents = {"pageindex-uuid": doc}

        def get_page_content(self, doc_id, pages):
            doc = self.documents[doc_id]
            page_map = {p["page"]: p["content"] for p in doc["pages"]}
            wanted = [int(token) for token in pages.split(",") if token]
            return json.dumps(
                [
                    {"page": p, "content": page_map[p]}
                    for p in wanted
                    if p in page_map
                ],
                ensure_ascii=False,
            )

    adapter = object.__new__(PageIndexAdapter)
    adapter.config = config
    adapter.client = StubClient(parsed)
    adapter.manifest = {
        "domain": "regulatory",
        "documents": {
            "csrc_0271": {
                "source_path": str(html_path.resolve()),
                "source_type": "html",
                "parser_version": "logical-pages-v1",
                "pageindex_doc_id": "pageindex-uuid",
                "indexed_at": 1700000000.0,
            }
        },
    }

    pages = adapter.get_pages("csrc_0271", "1")

    assert isinstance(pages, list)
    assert pages and pages[0]["page"] == 1
    assert isinstance(pages[0]["content"], str)
    assert pages[0]["content"]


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
    # Legacy manifests should be upgraded on disk so subsequent reads see the
    # domain field directly.
    persisted = _json.loads(manifest_path.read_text(encoding="utf-8"))
    assert persisted.get("domain") == "insurance"


def test_main_default_constructs_insurance_config(monkeypatch):
    captured = {}

    def fake_run_questions(config, *, run_id, force_index, qids, limit):
        captured["domain"] = config.domain
        captured["split"] = config.split
        captured["questions_path"] = str(config.questions_path)
        return 0

    monkeypatch.setattr(cli, "_run_questions", fake_run_questions)
    cli.main(["run-a", "--limit", "1"])
    assert captured["domain"] == "insurance"
    assert captured["split"] == "A"
    assert captured["questions_path"].endswith("insurance_questions.json")


def test_main_with_domain_flag_constructs_financial_config(monkeypatch):
    captured = {}

    def fake_run_questions(config, *, run_id, force_index, qids, limit):
        captured["domain"] = config.domain
        captured["split"] = config.split
        captured["questions_path"] = str(config.questions_path)
        captured["raw_doc_dir"] = str(config.raw_doc_dir)
        return 0

    monkeypatch.setattr(cli, "_run_questions", fake_run_questions)
    cli.main(["--domain", "financial_reports", "run-a", "--limit", "1"])
    assert captured["domain"] == "financial_reports"
    assert captured["split"] == "A"
    assert captured["questions_path"].endswith("financial_reports_questions.json")
    assert captured["raw_doc_dir"].endswith("financial_reports")


def test_main_with_regulatory_flag_constructs_regulatory_config(monkeypatch):
    captured = {}

    def fake_run_questions(config, *, run_id, force_index, qids, limit):
        captured["domain"] = config.domain
        captured["split"] = config.split
        captured["questions_path"] = str(config.questions_path)
        captured["raw_doc_dir"] = str(config.raw_doc_dir)
        captured["pageindex_workspace"] = str(config.pageindex_workspace)
        captured["pageindex_manifest_path"] = str(config.pageindex_manifest_path)
        return 0

    monkeypatch.setattr(cli, "_run_questions", fake_run_questions)
    cli.main(["--domain", "regulatory", "run-a", "--limit", "1"])
    assert captured["domain"] == "regulatory"
    assert captured["split"] == "A"
    assert captured["questions_path"].endswith("regulatory_questions.json")
    assert captured["raw_doc_dir"].endswith("regulatory")
    assert captured["pageindex_workspace"].endswith("regulatory_workspace")
    assert captured["pageindex_manifest_path"].endswith("regulatory_manifest.json")


def test_run_meta_includes_required_compliance_fields(tmp_path):
    config = AppConfig.default(domain="regulatory")
    run_dir = config.task_runs_root / "compliance_demo"
    meta = cli._run_meta(config, run_dir, question_count=7)

    required_fields = {
        "model",
        "base_url",
        "api_key_env",
        "domain",
        "questions_path",
        "raw_doc_dir",
        "pageindex_manifest_path",
    }
    missing = required_fields - set(meta.keys())
    assert not missing, f"missing fields in _run_meta: {missing}"
    assert meta["domain"] == "regulatory"
    assert meta["questions_path"].endswith("regulatory_questions.json")
    assert meta["pageindex_manifest_path"].endswith("regulatory_manifest.json")


def test_run_questions_sorts_financial_doc_ids_without_int(monkeypatch, tmp_path):
    config = AppConfig.default(domain="financial_reports")
    questions = [
        Question("fin_a_001", "financial_reports", "A", "q1", {"A": "a"}, "mcq", "mock", ["annual_byd_2025_report"]),
        Question("fin_a_002", "financial_reports", "A", "q2", {"A": "a"}, "mcq", "mock", ["annual_byd_2024_report", "annual_byd_2025_report"]),
    ]
    recorded = {"answered": []}

    class FakeAdapter:
        def __init__(self, _config):
            self.config = _config

        def prepare_index(self, *, force=False, doc_ids=None):
            recorded["prepared_doc_ids"] = list(doc_ids) if doc_ids is not None else None
            return {"documents": {}}

        def scoped(self, allowed_doc_ids):
            return self

    class FakeLLM:
        model_name = "fake-model"

    def fake_answer_one(question, adapter, llm, audit, *, config=None, fact_cache=None):
        recorded["answered"].append(question.qid)
        return AnswerResult(qid=question.qid, answer="A", usage=TokenUsage(1, 1, 2), evidence={}, raw_response={}, model_calls=[])

    monkeypatch.setattr(cli, "PageIndexAdapter", FakeAdapter)
    monkeypatch.setattr(cli, "OpenAICompatibleLLM", lambda cfg: FakeLLM())
    monkeypatch.setattr(cli, "_answer_one", fake_answer_one)
    monkeypatch.setattr(cli, "_run_dir", lambda _config, _run_id: tmp_path / "run")
    monkeypatch.setattr(cli, "load_questions", lambda _config: questions)

    cli._run_questions(config, run_id="demo", force_index=False, qids=None, limit=None)

    # 排序应按 iter_domain_doc_ids 顺序（即 PDF stem 排序）
    assert recorded["prepared_doc_ids"] == sorted({"annual_byd_2024_report", "annual_byd_2025_report"})
    assert recorded["answered"] == ["fin_a_001", "fin_a_002"]


def test_run_meta_uses_generic_field_names_and_active_domain(tmp_path):
    config = AppConfig.default(domain="financial_reports")
    run_dir = config.task_runs_root / "demo"
    meta = cli._run_meta(config, run_dir, question_count=3)

    assert meta["domain"] == "financial_reports"
    assert meta["split"] == "A"
    assert meta["raw_doc_dir"].endswith("financial_reports")
    assert "raw_insurance_dir" not in meta
    assert meta["questions_path"].endswith("financial_reports_questions.json")
    assert meta["pageindex_workspace"].endswith("financial_reports_workspace")
    assert meta["pageindex_manifest_path"].endswith("financial_reports_manifest.json")
    assert "task4_financial_reports/runs" in meta["run_dir"]


def test_inspect_question_unknown_qid_raises_with_active_domain(monkeypatch, tmp_path):
    config = AppConfig.default(domain="financial_reports")
    monkeypatch.setattr(cli, "load_questions", lambda _cfg: [])
    monkeypatch.setattr(cli, "PageIndexAdapter", lambda _cfg: type("Stub", (), {"prepare_index": lambda *a, **k: {"documents": {}}, "scoped": lambda *a, **k: None})())
    monkeypatch.setattr(cli, "_run_dir", lambda _config, _run_id: tmp_path / "run")

    with pytest.raises(KeyError, match="financial_reports"):
        cli._inspect_question(config, qid="fin_a_999", run_id="demo", force_index=False)

from pathlib import Path

import pytest

from task4_insurance.config import AppConfig, insurance_pdf_path, iter_insurance_doc_ids
from task4_insurance.domains import domain_pdf_path
from task4_insurance.question_loader import load_insurance_questions, load_questions


def test_insurance_doc_ids_map_exactly_to_16_readonly_pdfs():
    cfg = AppConfig.default()

    doc_ids = list(iter_insurance_doc_ids())
    pdf_paths = [insurance_pdf_path(cfg, doc_id) for doc_id in doc_ids]

    assert doc_ids == [str(i) for i in range(1, 17)]
    assert len(pdf_paths) == 16
    assert all(path.exists() for path in pdf_paths)
    assert [path.name for path in pdf_paths] == [f"{i}.pdf" for i in range(1, 17)]
    assert all(cfg.raw_insurance_dir in path.parents for path in pdf_paths)


def test_question_loader_returns_only_insurance_a_questions_with_allowed_doc_ids():
    cfg = AppConfig.default()

    questions = load_insurance_questions(cfg)

    assert len(questions) == 20
    assert questions[0].qid == "ins_a_001"
    assert {q.domain for q in questions} == {"insurance"}
    assert {q.split for q in questions} == {"A"}
    assert all(q.doc_ids for q in questions)
    assert all(set(q.doc_ids) <= set(iter_insurance_doc_ids()) for q in questions)
    assert {q.answer_format for q in questions} <= {"mcq", "multi", "tf"}


def test_default_app_config_resolves_insurance_paths():
    cfg = AppConfig.default()

    assert cfg.domain == "insurance"
    assert cfg.split == "A"
    assert cfg.questions_path.name == "insurance_questions.json"
    assert cfg.raw_doc_dir.name == "insurance"
    assert cfg.pageindex_workspace.name == "insurance_workspace"
    assert cfg.pageindex_manifest_path.name == "insurance_manifest.json"
    assert "task4_insurance/runs" in str(cfg.task_runs_root)


def test_default_app_config_for_financial_reports_resolves_paths():
    cfg = AppConfig.default(domain="financial_reports")

    assert cfg.domain == "financial_reports"
    assert cfg.split == "A"
    assert cfg.questions_path.name == "financial_reports_questions.json"
    assert cfg.raw_doc_dir.name == "financial_reports"
    assert cfg.pageindex_workspace.name == "financial_reports_workspace"
    assert cfg.pageindex_manifest_path.name == "financial_reports_manifest.json"
    assert "task4_financial_reports/runs" in str(cfg.task_runs_root)


def test_load_questions_for_financial_reports_returns_20_questions():
    cfg = AppConfig.default(domain="financial_reports")

    questions = load_questions(cfg)

    assert len(questions) == 20
    assert questions[0].qid == "fin_a_001"
    assert {q.domain for q in questions} == {"financial_reports"}
    assert {q.split for q in questions} == {"A"}
    for q in questions:
        for doc_id in q.doc_ids:
            path = domain_pdf_path(cfg, doc_id)
            assert path.exists()


def test_load_insurance_questions_still_returns_20_insurance_a_questions():
    cfg = AppConfig.default()

    questions = load_insurance_questions(cfg)

    assert len(questions) == 20
    assert {q.domain for q in questions} == {"insurance"}
    assert questions[0].qid == "ins_a_001"


def test_load_insurance_questions_rejects_non_insurance_config():
    cfg = AppConfig.default(domain="financial_reports")

    with pytest.raises(ValueError, match="insurance"):
        load_insurance_questions(cfg)


@pytest.mark.parametrize("domain,first_qid", [
    ("financial_contracts", "fc_a_001"),
    ("regulatory", "reg_a_001"),
    ("research", "res_a_001"),
])
def test_load_questions_for_new_domains_returns_20_a_questions(domain, first_qid):
    cfg = AppConfig.default(domain=domain)
    questions = load_questions(cfg)
    assert len(questions) == 20
    assert questions[0].qid == first_qid
    assert {q.domain for q in questions} == {domain}
    assert {q.split for q in questions} == {"A"}
    assert all(q.doc_ids for q in questions)

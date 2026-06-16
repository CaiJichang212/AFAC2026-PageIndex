from pathlib import Path

from task4_insurance.config import AppConfig, insurance_pdf_path, iter_insurance_doc_ids
from task4_insurance.question_loader import load_insurance_questions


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

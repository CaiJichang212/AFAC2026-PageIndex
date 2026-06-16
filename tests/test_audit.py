import csv
import json

from task4_insurance.audit import AuditWriter
from task4_insurance.agent import AnswerResult, TokenUsage


def test_audit_writer_splits_outputs_and_writes_summary_answer_csv(tmp_path):
    writer = AuditWriter(tmp_path)
    writer.write_meta({"model": "ark-code-latest", "question_count": 1})
    writer.record_result(
        AnswerResult(
            qid="ins_a_001",
            answer="B",
            usage=TokenUsage(prompt_tokens=7, completion_tokens=2, total_tokens=9),
            evidence={"evidence_refs": [{"doc_id": "1", "pages": "1"}]},
            raw_response={"answer": "B"},
        )
    )
    writer.record_usage("ins_a_001", "answer", "ark-code-latest", {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9})
    writer.record_error("ins_a_001", "answer", "bad json")
    writer.record_timing("ins_a_001", "answer", 0.25)
    writer.write_answer_csv()

    with (tmp_path / "answer.csv").open(newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    assert rows == [
        {"qid": "summary", "answer": "", "prompt_tokens": "7", "completion_tokens": "2", "total_tokens": "9"},
        {"qid": "ins_a_001", "answer": "B", "prompt_tokens": "7", "completion_tokens": "2", "total_tokens": "9"},
    ]

    assert json.loads((tmp_path / "run_meta.json").read_text(encoding="utf-8"))["model"] == "ark-code-latest"
    assert (tmp_path / "evidence.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert (tmp_path / "usage.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert (tmp_path / "errors.jsonl").read_text(encoding="utf-8").count("\n") == 1
    assert (tmp_path / "timings.jsonl").read_text(encoding="utf-8").count("\n") == 1

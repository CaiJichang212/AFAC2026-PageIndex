"""End-to-end smoke test for the CLI _answer_one wiring with refine + fact_cache.

We bypass argparse and call ``_answer_one`` directly with a scripted LLM so we
can verify:
1) ``answer.csv`` is written with the right number of rows.
2) Every line of ``evidence.jsonl`` contains a non-empty ``audit_log``.
3) The 2nd question's audit_log records a fact_cache hit that came from Q1.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from task4_insurance.audit import AuditWriter
from task4_insurance.cli import _answer_one
from task4_insurance.config import AppConfig
from task4_insurance.fact_cache import FactCache
from task4_insurance.question_loader import Question


class _FakeAdapter:
    """Implements only the subset of PageIndexAdapter used by _answer_one + answer_question."""

    def __init__(self, doc_id: str):
        self._doc_id = doc_id
        self._pages = [
            {"page": 1, "content": "条款A：违约金 = 本金 × 票面利率 × 150% × 违约天数 / 365"},
            {"page": 2, "content": "条款B：转股价格向下修正条款。"},
        ]
        self._structure = [
            {"title": f"p{p['page']}", "summary": "", "start_index": p["page"], "end_index": p["page"]}
            for p in self._pages
        ]

    def get_structure(self, doc_id: str):
        return self._structure if doc_id == self._doc_id else []

    def get_pages(self, doc_id: str, pages: str):
        if doc_id != self._doc_id:
            return []
        wanted: set[int] = set()
        for piece in pages.split(","):
            piece = piece.strip()
            if not piece:
                continue
            if "-" in piece:
                lo, hi = piece.split("-", 1)
                wanted.update(range(int(lo), int(hi) + 1))
            else:
                wanted.add(int(piece))
        return [p for p in self._pages if p["page"] in wanted]

    def scoped(self, _doc_ids):
        return self


class _ScriptedLLM:
    model_name = "fake-qwen"

    def __init__(self, scripts: dict[str, list[dict]]):
        self._scripts = {k: list(v) for k, v in scripts.items()}

    def complete_json(self, stage: str, qid: str, payload: dict[str, Any]):
        bucket = self._scripts.get(stage, [])
        if not bucket:
            scripted = {"answer": "A", "option_judgements": {},
                        "evidence_refs": [], "calculation": "", "confidence": "low"}
        else:
            scripted = bucket.pop(0)
        usage = {"prompt_tokens": 12, "completion_tokens": 6, "total_tokens": 18}
        raw = {"content": "scripted", "finish_reason": "stop"}
        return scripted, usage, raw


def _q(qid: str, options_a_text: str) -> Question:
    return Question(
        qid=qid,
        domain="financial_contracts",
        split="A",
        question="测试问题",
        options={
            "A": options_a_text,
            "B": "B 项",
            "C": "C 项",
            "D": "D 项",
        },
        answer_format="multi",
        type="多选题",
        doc_ids=["text01"],
    )


def test_pipeline_smoke_with_fact_cache_hit(tmp_path: Path):
    audit = AuditWriter(tmp_path)
    adapter = _FakeAdapter("text01")
    # 5 道题：前 2 道共享 doc_id=text01 与同一术语 "违约金 150%"
    # 第 1 道回答 A=true high confidence → 写入 fact_cache
    # 第 2 道 prompt 中应注入"已核事实"片段 → audit_log.fact_cache_hits 至少 1 条
    shared_a_text = "违约金条款包含 150% 倍率"
    questions = [
        _q("fc_a_001", shared_a_text),
        _q("fc_a_002", shared_a_text),
        _q("fc_a_003", "其他选项 A"),
        _q("fc_a_004", "再一题"),
        _q("fc_a_005", "再一题"),
    ]

    def _high_true_payload() -> dict[str, Any]:
        return {
            "answer": "A",
            "option_judgements": {
                "A": {"status": "true",
                      "support_refs": [{"doc_id": "text01", "pages": "1"}],
                      "missing_premises": [], "calculation": "已锁定 150% 条款"},
                "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            },
            "evidence_refs": [{"doc_id": "text01", "pages": "1"}],
            "calculation": "ok",
            "confidence": "high",
        }

    llm = _ScriptedLLM(
        scripts={
            "answer": [_high_true_payload() for _ in range(5)],
        }
    )

    cfg = AppConfig.default(domain="financial_contracts")
    fact_cache = FactCache(cfg.domain)
    for q in questions:
        _answer_one(q, adapter, llm, audit, config=cfg, fact_cache=fact_cache)
    audit.write_answer_csv()

    # 1) answer.csv 有 6 行（1 summary + 5）
    csv_path = tmp_path / "answer.csv"
    lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
    # header + 1 summary + 5 questions = 7 lines
    assert len(lines) == 7

    # 2) evidence.jsonl 每条都含 audit_log 键
    ev_lines = (tmp_path / "evidence.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(ev_lines) == 5
    for line in ev_lines:
        obj = json.loads(line)
        assert "audit_log" in obj["evidence"]

    # 3) 第 2 题 audit_log 应有 fact_cache_hits (prompt_inject)
    second = json.loads(ev_lines[1])
    hits = second["evidence"]["audit_log"]["fact_cache_hits"]
    assert any(h.get("source") == "prompt_inject" for h in hits), (
        f"expected fact_cache prompt_inject in Q2, got: {hits}"
    )


def test_repair_failure_does_not_abort_batch(tmp_path: Path):
    """answer 阶段返回非法 unknown、repair 阶段返回空 → 必须走 cli_fallback，
    不应阻塞 batch；3 题全部进 answer.csv，失败题留迹 errors.jsonl。"""

    audit = AuditWriter(tmp_path)
    adapter = _FakeAdapter("text01")
    questions = [
        _q("fc_a_010", "选项 A"),
        _q("fc_a_011", "选项 A"),
        _q("fc_a_012", "选项 A"),
    ]

    def _illegal_answer_payload() -> dict[str, Any]:
        return {
            "answer": "unknown",  # 非法 answer
            "option_judgements": {
                letter: {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""}
                for letter in "ABCD"
            },
            "evidence_refs": [],
            "calculation": "",
            "confidence": "low",
        }

    def _empty_repair_payload() -> dict[str, Any]:
        return {"answer": "", "option_judgements": {}, "evidence_refs": [], "calculation": "", "confidence": ""}

    llm = _ScriptedLLM(
        scripts={
            "answer": [_illegal_answer_payload() for _ in range(3)],
            "self_check": [_illegal_answer_payload() for _ in range(3)],
            "repair_answer": [_empty_repair_payload() for _ in range(3)],
        }
    )

    cfg = AppConfig.default(domain="financial_contracts")
    fact_cache = FactCache(cfg.domain)
    for q in questions:
        # 关键断言：不抛 ValueError；返回 fallback AnswerResult
        result = _answer_one(q, adapter, llm, audit, config=cfg, fact_cache=fact_cache)
        assert result is not None
    audit.write_answer_csv()

    csv_path = tmp_path / "answer.csv"
    lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
    # header + summary + 3 questions = 5 lines
    assert len(lines) == 5, f"answer.csv 应有 5 行 (header+summary+3 题)，实际 {len(lines)} 行"

    # errors.jsonl 必须存在并记录 3 次失败
    errors_path = tmp_path / "errors.jsonl"
    assert errors_path.exists(), "errors.jsonl 必须存在"
    err_lines = errors_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(err_lines) == 3, f"errors.jsonl 应有 3 行，实际 {len(err_lines)} 行"

    # evidence.jsonl 每行 audit_log.triggers 应含 "cli_fallback"
    ev_lines = (tmp_path / "evidence.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(ev_lines) == 3
    for line in ev_lines:
        obj = json.loads(line)
        triggers = obj["evidence"]["audit_log"]["triggers"]
        assert "cli_fallback" in triggers, f"audit_log.triggers 应含 cli_fallback，实际 {triggers}"


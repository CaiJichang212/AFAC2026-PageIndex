"""Smoke tests for the new refine + gate + fact_cache wiring in agent.answer_question.

Uses an in-memory FakeLLM that returns scripted JSON payloads so we exercise
the orchestration logic without hitting any external API.
"""

from __future__ import annotations

from typing import Any

from task4_insurance.agent import TokenUsage, answer_question
from task4_insurance.config import AppConfig
from task4_insurance.fact_cache import FactCache
from task4_insurance.question_loader import Question


class _FakeIndex:
    def __init__(self, doc_id: str, pages: list[dict]):
        self._doc_id = doc_id
        self._pages = pages
        self._structure = [
            {"title": f"p{p['page']}", "summary": "", "start_index": p["page"], "end_index": p["page"]}
            for p in pages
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


class _ScriptedLLM:
    """Returns scripted JSON payloads per stage. Tracks calls."""

    model_name = "fake-qwen"

    def __init__(self, *, stages: dict[str, list[dict]]):
        self._stages = {k: list(v) for k, v in stages.items()}
        self.calls: list[str] = []

    def complete_json(self, stage: str, qid: str, payload: dict[str, Any]):
        self.calls.append(stage)
        scripted_list = self._stages.get(stage, [])
        if scripted_list:
            scripted = scripted_list.pop(0)
        else:
            scripted = {"answer": "A", "option_judgements": {}, "evidence_refs": [],
                        "calculation": "", "confidence": "low"}
        usage = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        raw = {"content": "scripted", "finish_reason": "stop"}
        return scripted, usage, raw


def _question_multi() -> Question:
    return Question(
        qid="fc_a_010",
        domain="financial_contracts",
        split="A",
        question="本题考察某条款是否存在。",
        options={
            "A": "条款一",
            "B": "条款二",
            "C": "条款三",
            "D": "条款四",
        },
        answer_format="multi",
        type="多选题",
        doc_ids=["text01"],
    )


def _question_mcq() -> Question:
    return Question(
        qid="fc_a_015",
        domain="financial_contracts",
        split="A",
        question="单选题示例。",
        options={"A": "选项 A", "B": "选项 B", "C": "选项 C", "D": "选项 D"},
        answer_format="mcq",
        type="单选题",
        doc_ids=["text01"],
    )


def _question_tf() -> Question:
    return Question(
        qid="reg_a_003",
        domain="regulatory",
        split="A",
        question="判断题示例。",
        options={"A": "正确", "B": "错误"},
        answer_format="tf",
        type="判断题",
        doc_ids=["strict_v3_015"],
    )


def _index_with_keyword(doc_id: str) -> _FakeIndex:
    pages = [
        {"page": 1, "content": "封面。"},
        {"page": 2, "content": "目录。"},
        {"page": 175, "content": "违约金 = 本金 × 票面利率 × 150% × 违约天数 / 365"},
    ]
    return _FakeIndex(doc_id, pages)


# ---------- case A · refine 触发 ----------


def test_refine_triggers_when_unknown_and_adds_pages():
    question = _question_multi()
    index = _index_with_keyword("text01")
    # 第 1 次 answer 留 A unknown；第 2 次 self_check 把 A 改成 true
    llm = _ScriptedLLM(stages={
        "answer": [
            {
                "answer": "",
                "option_judgements": {
                    "A": {"status": "unknown", "support_refs": [],
                           "missing_premises": ["违约金 150%"], "calculation": ""},
                    "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                    "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                    "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                },
                "evidence_refs": [],
                "calculation": "first pass",
                "confidence": "low",
            }
        ],
        "self_check": [
            {
                "answer": "A",
                "option_judgements": {
                    "A": {"status": "true",
                          "support_refs": [{"doc_id": "text01", "pages": "175"}],
                          "missing_premises": [], "calculation": "已找到 150% 条款"},
                    "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                    "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                    "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                },
                "evidence_refs": [{"doc_id": "text01", "pages": "175"}],
                "calculation": "second pass",
                "confidence": "high",
            }
        ],
    })
    cfg = AppConfig.default(domain="financial_contracts")
    result = answer_question(question, index, llm, config=cfg, fact_cache=None)
    audit_log = result.evidence["audit_log"]
    assert "refine" in audit_log["triggers"]
    assert "self_check" in audit_log["triggers"]
    assert "text01" in audit_log["refine_added_pages"]
    assert result.answer == "A"


# ---------- case B · mcq 双 true 闸门 ----------


def test_mcq_multi_true_triggers_self_check():
    question = _question_mcq()
    index = _index_with_keyword("text01")
    llm = _ScriptedLLM(stages={
        "answer": [
            {
                "answer": "A",
                "option_judgements": {
                    "A": {"status": "true", "support_refs": [{"doc_id": "text01", "pages": "1"}],
                          "missing_premises": [], "calculation": ""},
                    "B": {"status": "true", "support_refs": [{"doc_id": "text01", "pages": "2"}],
                          "missing_premises": [], "calculation": ""},
                    "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                    "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                },
                "evidence_refs": [{"doc_id": "text01", "pages": "1"}],
                "calculation": "",
                "confidence": "medium",
            }
        ],
        "self_check": [
            {
                "answer": "B",
                "option_judgements": {
                    "A": {"status": "false", "support_refs": [{"doc_id": "text01", "pages": "1"}],
                          "missing_premises": [], "calculation": ""},
                    "B": {"status": "true", "support_refs": [{"doc_id": "text01", "pages": "2"}],
                          "missing_premises": [], "calculation": ""},
                    "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                    "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
                },
                "evidence_refs": [],
                "calculation": "rerun",
                "confidence": "high",
            }
        ],
    })
    cfg = AppConfig.default(domain="financial_contracts")
    result = answer_question(question, index, llm, config=cfg)
    audit_log = result.evidence["audit_log"]
    assert "mcq_multi_true" in audit_log["triggers"]
    # 再裁决之后答案应为 B（spec 要求不能机械保留首字母）
    assert result.answer == "B"


# ---------- case C · tf 双 unknown 领域先验 ----------


def test_tf_both_unknown_falls_back_to_domain_prior():
    question = _question_tf()
    index = _FakeIndex("strict_v3_015", [{"page": 1, "content": ""}])
    # 即便经过 refine + self_check 仍维持 unknown
    payload_unknown = {
        "answer": "A",  # 模型偏 A
        "option_judgements": {
            "A": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
        "evidence_refs": [],
        "calculation": "",
        "confidence": "low",
    }
    llm = _ScriptedLLM(stages={
        "answer": [payload_unknown],
        "self_check": [payload_unknown],
    })
    cfg = AppConfig.default(domain="regulatory")
    result = answer_question(question, index, llm, config=cfg)
    # regulatory 先验偏 B
    assert result.answer == "B"
    audit_log = result.evidence["audit_log"]
    assert any("tf_both_unknown_fallback" in d for d in audit_log["gate_decisions"])


# ---------- case D · 关闭开关 ----------


def test_refine_disabled_when_enable_refine_false():
    question = _question_multi()
    index = _index_with_keyword("text01")
    payload = {
        "answer": "A",
        "option_judgements": {
            "A": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
        "evidence_refs": [],
        "calculation": "",
        "confidence": "medium",
    }
    llm = _ScriptedLLM(stages={
        "answer": [payload],
        # self_check 仍可能因 audit unknown 触发，准备好返回同样答案
        "self_check": [payload],
    })
    cfg = AppConfig.default(domain="financial_contracts")
    disabled_cfg = AppConfig(
        repo_root=cfg.repo_root,
        questions_path=cfg.questions_path,
        raw_insurance_dir=cfg.raw_insurance_dir,
        processed_root=cfg.processed_root,
        pageindex_source_dir=cfg.pageindex_source_dir,
        pageindex_workspace=cfg.pageindex_workspace,
        pageindex_manifest_path=cfg.pageindex_manifest_path,
        task_runs_root=cfg.task_runs_root,
        domain_spec=cfg.domain_spec,
        raw_doc_dir=cfg.raw_doc_dir,
        domain=cfg.domain,
        split=cfg.split,
        model_name=cfg.model_name,
        base_url=cfg.base_url,
        api_key_env=cfg.api_key_env,
        enable_refine=False,
        enable_fact_cache=False,
        refine_max_pages=cfg.refine_max_pages,
        refine_max_chars=cfg.refine_max_chars,
    )
    result = answer_question(question, index, llm, config=disabled_cfg)
    audit_log = result.evidence["audit_log"]
    assert "refine" not in audit_log["triggers"]
    assert audit_log["refine_added_pages"] == {}


# ---------- 接口零破坏：不传 config + fact_cache ----------


def test_backwards_compatible_call_without_config_or_cache():
    question = _question_multi()
    index = _index_with_keyword("text01")
    payload = {
        "answer": "A",
        "option_judgements": {
            "A": {"status": "true", "support_refs": [{"doc_id": "text01", "pages": "175"}],
                  "missing_premises": [], "calculation": ""},
            "B": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "C": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
            "D": {"status": "false", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
        "evidence_refs": [{"doc_id": "text01", "pages": "175"}],
        "calculation": "",
        "confidence": "high",
    }
    llm = _ScriptedLLM(stages={"answer": [payload]})
    # 不传 config / fact_cache，应保持向后兼容
    result = answer_question(question, index, llm)
    assert result.answer == "A"
    assert "audit_log" in result.evidence
    # 未开启 refine → 不应触发
    assert "refine" not in result.evidence["audit_log"]["triggers"]


# ---------- Task 7: 5 领域 prompt 含主规则约束句 ----------
# 注：Task 7 的 4 段约束句在 v2 final run 中触发 LLM 拒答（23/100 题），违反
# §1.2 不退化约束。Task 7 已回退；这些约束句常量仍保留在 agent.py 中，未来
# 再做精简版小迭代。当前测试 skip。


import pytest


@pytest.mark.skip(reason="Task 7 prompt clauses reverted due to v2 final run regression")
def test_all_domain_prompts_contain_main_rule_clause():
    """5 领域 × main/self_check 两阶段 = 10 个 prompt 必须含「主规则」约束句。"""

    from task4_insurance.agent import _system_prompt

    main_rule_keywords = ("主规则", "扣减")
    for domain in ("insurance", "financial_reports", "financial_contracts",
                   "regulatory", "research"):
        for stage in ("answer", "self_check"):
            text = _system_prompt(stage, domain)
            for kw in main_rule_keywords:
                assert kw in text, (
                    f"prompt domain={domain} stage={stage} 缺少关键约束词 '{kw}'"
                )


@pytest.mark.skip(reason="Task 7 prompt clauses reverted due to v2 final run regression")
def test_insurance_prompt_contains_symmetry_clause():
    from task4_insurance.agent import _system_prompt

    for stage in ("answer", "self_check"):
        text = _system_prompt(stage, "insurance")
        assert "对称" in text, f"insurance/{stage} 缺少结构相似条款对称要求"


@pytest.mark.skip(reason="Task 7 prompt clauses reverted due to v2 final run regression")
def test_regulatory_prompt_contains_subset_clause():
    from task4_insurance.agent import _system_prompt

    for stage in ("answer", "self_check"):
        text = _system_prompt(stage, "regulatory")
        assert "较高风险" in text or "全部" in text, (
            f"regulatory/{stage} 缺少集合等价提示"
        )


@pytest.mark.skip(reason="Task 7 prompt clauses reverted due to v2 final run regression")
def test_research_prompt_references_verified_facts():
    from task4_insurance.agent import _system_prompt

    for stage in ("answer", "self_check"):
        text = _system_prompt(stage, "research")
        assert "verified_facts" in text, (
            f"research/{stage} 缺少 verified_facts 同义映射引用"
        )

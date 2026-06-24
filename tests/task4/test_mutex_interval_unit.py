from __future__ import annotations

from task4_insurance.question_loader import Question
from task4_insurance.rules import (
    check_answer_judgement_consistency,
    check_interval_options,
    check_mutex_options,
    check_unit_consistency,
    enforce_interval_violation,
    enforce_mcq_multi_true,
)


def _question(
    *,
    qid: str = "x_a_001",
    domain: str = "financial_contracts",
    answer_format: str = "multi",
    options: dict[str, str] | None = None,
) -> Question:
    options = options or {"A": "选项 A", "B": "选项 B", "C": "选项 C", "D": "选项 D"}
    return Question(
        qid=qid,
        domain=domain,
        split="A",
        question="测试题",
        options=options,
        answer_format=answer_format,
        type="多选题",
        doc_ids=["text01"],
    )


# ---------- check_mutex_options ----------


def test_mutex_detects_same_unit_different_values():
    question = _question(
        options={
            "A": "无关",
            "B": "通知期限 10 日",
            "C": "无关",
            "D": "通知期限 5 日",
        }
    )
    judgements = {
        "A": {"status": "false"},
        "B": {"status": "true"},
        "C": {"status": "false"},
        "D": {"status": "true"},
    }
    issues = check_mutex_options(question, judgements)
    codes = {i.code for i in issues}
    assert "mutex_value_conflict" in codes
    impacted = {tuple(sorted(i.option_ids)) for i in issues if i.code == "mutex_value_conflict"}
    assert ("B", "D") in impacted


def test_mutex_ignores_when_only_one_true():
    question = _question(
        options={
            "A": "通知期限 10 日",
            "B": "通知期限 5 日",
            "C": "无关",
            "D": "无关",
        }
    )
    judgements = {
        "A": {"status": "true"},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    assert check_mutex_options(question, judgements) == []


def test_mutex_skips_when_subjects_differ():
    """reg_a_004 重现：不同主体（银行卡清算 vs 支付机构）但同单位日的不同时限不应判互斥。"""

    question = _question(
        options={
            "A": "银行卡清算机构撤并分支机构的，应当至少提前 30 日报告",
            "B": "无关 1",
            "C": "支付机构调整收费标准的，应当至少提前 7 日公示",
            "D": "无关 2",
        }
    )
    judgements = {
        "A": {"status": "true"},
        "B": {"status": "false"},
        "C": {"status": "true"},
        "D": {"status": "false"},
    }
    issues = check_mutex_options(question, judgements)
    assert issues == [], f"不同主体不应触发 mutex；实际 issues={issues}"


def test_mutex_keeps_same_subject_conflict():
    """fc_a_014 重现：同主体（同一合同方/通知期限）的数值冲突仍须保留。"""

    question = _question(
        options={
            "A": "无关 A",
            "B": "通知期限 10 日",
            "C": "无关 C",
            "D": "通知期限 5 日",
        }
    )
    judgements = {
        "A": {"status": "false"},
        "B": {"status": "true"},
        "C": {"status": "false"},
        "D": {"status": "true"},
    }
    issues = check_mutex_options(question, judgements)
    assert any(i.code == "mutex_value_conflict" for i in issues)


# ---------- check_interval_options ----------


def test_interval_detects_boundary_violation():
    question = _question(
        options={
            "A": "无关",
            "B": "无关",
            "C": "无关",
            "D": "资产负债率在 63% 至 66% 之间",
        }
    )
    judgements = {
        "A": {"status": "false"},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "true"},
    }
    evidence_pages = [
        {"page": 1, "content": "公司近三年资产负债率分别为 66.38%、65.54%、63.51%。"}
    ]
    issues = check_interval_options(question, judgements, evidence_pages)
    assert any(i.code == "interval_boundary_violation" for i in issues)


def test_interval_skips_when_no_boundary_text():
    question = _question(options={"A": "无", "B": "无", "C": "无", "D": "无"})
    judgements = {k: {"status": "true"} for k in "ABCD"}
    assert check_interval_options(question, judgements, [{"page": 1, "content": ""}]) == []


# ---------- enforce_interval_violation ----------


def test_enforce_interval_violation_kicks_out_violator():
    """fc_a_004 重现：选项 D 区间 [63%, 66%]，证据中含 66.38% 越界。"""
    question = _question(
        options={
            "A": "无关",
            "B": "无关",
            "C": "无关",
            "D": "资产负债率在 63% 至 66% 之间",
        }
    )
    judgements = {
        "A": {"status": "false"},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "true"},
    }
    evidence_pages = [
        {"page": 1, "content": "公司近三年资产负债率分别为 66.38%、65.54%、63.51%。"}
    ]
    issues = check_interval_options(question, judgements, evidence_pages)
    statuses = {letter: j["status"] for letter, j in judgements.items()}
    removed = enforce_interval_violation(question, statuses, issues)
    assert removed == ["D"]
    assert statuses["D"] == "false"
    # 不退化：其它选项 status 保持不变
    assert statuses["A"] == "false"
    assert statuses["B"] == "false"
    assert statuses["C"] == "false"


def test_enforce_interval_violation_keeps_in_range():
    """不退化场景：选项区间 [10%, 20%]，证据值 15% 在区间内，不应剔除。"""
    question = _question(
        options={
            "A": "无",
            "B": "无",
            "C": "无",
            "D": "毛利率在 10% 至 20% 之间",
        }
    )
    judgements = {"A": {"status": "false"}, "B": {"status": "false"},
                  "C": {"status": "false"}, "D": {"status": "true"}}
    evidence_pages = [{"page": 1, "content": "毛利率 15%。"}]
    issues = check_interval_options(question, judgements, evidence_pages)
    statuses = {letter: j["status"] for letter, j in judgements.items()}
    removed = enforce_interval_violation(question, statuses, issues)
    assert removed == []
    assert statuses["D"] == "true"  # 不被改


# ---------- enforce_mcq_multi_true ----------


def test_enforce_mcq_multi_true_prefers_numeric():
    """fc_a_015 场景：A=主体评级 AAA，B=数值条款；应裁决到 B（数值 > 评级）。"""

    question = _question(
        answer_format="mcq",
        options={
            "A": "发行人主体信用等级为 AAA 级",
            "B": "注册金额不超过 180 亿元",
            "C": "公司名称为某某",
            "D": "其它属性",
        },
    )
    statuses = {"A": "true", "B": "true", "C": "false", "D": "false"}
    judgements = {
        "A": {"status": "true", "support_refs": [{"doc_id": "text01", "pages": "3"}]},
        "B": {"status": "true", "support_refs": [{"doc_id": "text01", "pages": "1"}]},
        "C": {"status": "false"},
        "D": {"status": "false"},
    }
    issues = check_answer_judgement_consistency(question, judgements, "A")
    winner = enforce_mcq_multi_true(question, statuses, judgements, issues)
    assert winner == "B"
    # 不退化：enforce 不修改 statuses（约束 §1.2）
    assert statuses == {"A": "true", "B": "true", "C": "false", "D": "false"}


def test_enforce_mcq_multi_true_returns_none_when_single_true():
    question = _question(answer_format="mcq")
    statuses = {"A": "true", "B": "false", "C": "false", "D": "false"}
    judgements = {letter: {"status": statuses[letter]} for letter in "ABCD"}
    issues = check_answer_judgement_consistency(question, judgements, "A")
    assert enforce_mcq_multi_true(question, statuses, judgements, issues) is None


def test_enforce_mcq_multi_true_only_for_mcq():
    """multi/tf 模式下 enforce 必须返回 None（即使存在 mcq_multi_true）。"""

    question = _question(answer_format="multi")
    statuses = {"A": "true", "B": "true", "C": "false", "D": "false"}
    judgements = {letter: {"status": statuses[letter]} for letter in "ABCD"}
    issues = [type("I", (), {"code": "mcq_multi_true", "option_ids": ["A", "B"]})()]
    assert enforce_mcq_multi_true(question, statuses, judgements, issues) is None


# ---------- check_unit_consistency ----------


def test_unit_mix_without_conversion_flagged():
    question = _question()
    judgements = {
        "A": {"status": "true", "calculation": "直接对比金额。"},
        "B": {"status": "false", "calculation": ""},
        "C": {"status": "false", "calculation": ""},
        "D": {"status": "false", "calculation": ""},
    }
    evidence_pages = [
        {"page": 1, "content": "营业收入 1,234,567 千元"},
        {"page": 2, "content": "归属于上市公司股东的净利润 12.3 亿元"},
    ]
    issues = check_unit_consistency(question, judgements, evidence_pages)
    assert any(i.code == "unit_mix_without_conversion" for i in issues)


def test_unit_mix_with_conversion_passes():
    question = _question()
    judgements = {
        "A": {"status": "true", "calculation": "1234567 千元换算为 12.35 亿元后比较。"},
        "B": {"status": "false", "calculation": ""},
        "C": {"status": "false", "calculation": ""},
        "D": {"status": "false", "calculation": ""},
    }
    evidence_pages = [
        {"page": 1, "content": "营业收入 1,234,567 千元"},
        {"page": 2, "content": "净利润 12.3 亿元"},
    ]
    assert check_unit_consistency(question, judgements, evidence_pages) == []


# ---------- check_answer_judgement_consistency ----------


def test_consistency_detects_mcq_multi_true():
    question = _question(answer_format="mcq")
    judgements = {"A": {"status": "true"}, "B": {"status": "true"},
                  "C": {"status": "false"}, "D": {"status": "false"}}
    issues = check_answer_judgement_consistency(question, judgements, "A")
    assert any(i.code == "mcq_multi_true" for i in issues)


def test_consistency_detects_multi_all_unknown():
    question = _question(answer_format="multi")
    judgements = {k: {"status": "unknown"} for k in "ABCD"}
    issues = check_answer_judgement_consistency(question, judgements, "ABCD")
    assert any(i.code == "multi_all_unknown" for i in issues)


def test_consistency_detects_tf_both_unknown():
    question = _question(answer_format="tf", options={"A": "正确", "B": "错误"})
    judgements = {"A": {"status": "unknown"}, "B": {"status": "unknown"}}
    issues = check_answer_judgement_consistency(question, judgements, "B")
    assert any(i.code == "tf_both_unknown" for i in issues)


def test_consistency_detects_answer_all_false():
    question = _question(answer_format="mcq")
    judgements = {k: {"status": "false"} for k in "ABCD"}
    issues = check_answer_judgement_consistency(question, judgements, "C")
    assert any(i.code == "answer_all_false" for i in issues)


def test_consistency_detects_answer_no_true_status_with_unknown():
    """ins_a_020 重现：3 false + 1 unknown，模型仍输出 D；应触发 answer_no_true_status。"""

    question = _question(answer_format="mcq")
    judgements = {
        "A": {"status": "false"},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "unknown"},
    }
    issues = check_answer_judgement_consistency(question, judgements, "D")
    codes = {i.code for i in issues}
    assert "answer_no_true_status" in codes, f"应触发 answer_no_true_status；实际 codes={codes}"


def test_consistency_skips_answer_no_true_status_when_true_present():
    """不退化：只要有 ≥ 1 个 true 选项就不触发。"""

    question = _question(answer_format="mcq")
    judgements = {
        "A": {"status": "true"},
        "B": {"status": "false"},
        "C": {"status": "false"},
        "D": {"status": "unknown"},
    }
    issues = check_answer_judgement_consistency(question, judgements, "A")
    codes = {i.code for i in issues}
    assert "answer_no_true_status" not in codes


def test_consistency_clean_case_returns_empty():
    question = _question(answer_format="mcq")
    judgements = {"A": {"status": "true"}, "B": {"status": "false"},
                  "C": {"status": "false"}, "D": {"status": "false"}}
    assert check_answer_judgement_consistency(question, judgements, "A") == []

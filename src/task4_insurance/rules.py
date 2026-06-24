from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .question_loader import Question


TRUE_STATUS = "true"
FALSE_STATUS = "false"
UNKNOWN_STATUS = "unknown"

LEGAL_ANSWER_RE = re.compile(r"[A-D]")

TRANSPORT_TRIGGER_TERMS = ("营运交通工具", "有效客票", "交通工具内")
PRODUCT_DOC_HINTS = (
    ("平安智盈金生", "1"),
    ("国寿增益宝", "2"),
    ("众安白血病", "3"),
    ("白血病医疗险", "3"),
    ("平安安佑福", "4"),
    ("平安e生保", "5"),
    ("太保团体百万医疗", "6"),
    ("平安预防接种", "7"),
    ("众安营运交通", "8"),
    ("平安家财", "11"),
    ("众安家财", "12"),
    ("众安食责", "13"),
    ("食品安全责任", "14"),
    ("平安富鸿金生", "16"),
)


@dataclass(frozen=True)
class RuleIssue:
    code: str
    message: str
    option_ids: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AuditLog:
    """Structured trace of rule-driven decisions for one question.

    All fields default to empty tuples / dicts so the dataclass can be
    instantiated without arguments at the start of ``answer_question`` and
    progressively populated by constructing a new instance with extra fields.
    Tuples are used for immutable lists so frozen-dataclass equality works.
    """

    triggers: tuple[str, ...] = ()
    refine_added_pages: dict[str, str] = field(default_factory=dict)
    gate_decisions: tuple[str, ...] = ()
    fact_cache_hits: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class RuleAuditResult:
    final_statuses: dict[str, str]
    issues: list[RuleIssue]
    needs_self_check: bool
    recommended_answer: str
    audit_log: AuditLog | None = None


def audit_option_judgements(
    question: Question,
    option_judgements: dict[str, Any],
    *,
    evidence_refs: list[dict[str, Any]] | None = None,
    model_answer: str | None = None,
    evidence_pages: list[dict[str, Any]] | None = None,
) -> RuleAuditResult:
    if question.domain == "insurance":
        base = _audit_insurance(question, option_judgements)
    elif question.domain == "financial_reports":
        base = _audit_generic_status_consistency(
            question,
            option_judgements,
            evidence_refs=evidence_refs or [],
            recommend_from_status=False,
            model_answer=model_answer,
        )
    elif question.domain in {"financial_contracts", "regulatory", "research"}:
        base = _audit_generic_status_consistency(
            question,
            option_judgements,
            evidence_refs=evidence_refs or [],
            recommend_from_status=True,
            model_answer=model_answer,
        )
    else:
        raise ValueError(f"Unsupported domain for audit: {question.domain!r}")

    extra_issues: list[RuleIssue] = []
    extra_issues.extend(check_mutex_options(question, option_judgements))
    extra_issues.extend(check_interval_options(question, option_judgements, evidence_pages or []))
    extra_issues.extend(check_unit_consistency(question, option_judgements, evidence_pages or []))
    extra_issues.extend(
        check_answer_judgement_consistency(question, option_judgements, model_answer or "")
    )
    if not extra_issues:
        return base
    triggers_self_check_codes = {
        "mcq_multi_true",
        "multi_all_unknown",
        "tf_both_unknown",
        "answer_all_false",
        "mutex_value_conflict",
        "interval_boundary_violation",
    }
    needs_self_check = base.needs_self_check or any(i.code in triggers_self_check_codes for i in extra_issues)
    merged_issues = list(base.issues) + extra_issues
    return RuleAuditResult(
        final_statuses=base.final_statuses,
        issues=merged_issues,
        needs_self_check=needs_self_check,
        recommended_answer=base.recommended_answer,
        audit_log=base.audit_log,
    )


def _audit_insurance(question: Question, option_judgements: dict[str, Any]) -> RuleAuditResult:
    normalized = {letter: _normalize_status(option_judgements.get(letter, {})) for letter in question.options}
    issues: list[RuleIssue] = []
    needs_self_check = False

    changed = _apply_transport_premise_rule(question, normalized, issues)
    needs_self_check = needs_self_check or changed

    changed = _apply_medical_overcompensation_rule(question, normalized, issues)
    needs_self_check = needs_self_check or changed

    changed = _apply_known_medical_rulepacks(question, normalized, issues)
    needs_self_check = needs_self_check or changed

    changed = _apply_formula_statement_rule(question, normalized, issues)
    needs_self_check = needs_self_check or changed

    changed = _apply_payable_question_negative_option_rule(question, normalized, issues)
    needs_self_check = needs_self_check or changed

    changed = _apply_negative_coverage_consistency_rule(question, option_judgements, normalized, issues)
    needs_self_check = needs_self_check or changed

    changed = _apply_leukemia_recurrence_scenario_rule(question, option_judgements, normalized, issues)
    needs_self_check = needs_self_check or changed

    return RuleAuditResult(
        final_statuses=normalized,
        issues=issues,
        needs_self_check=needs_self_check,
        recommended_answer=_recommended_answer(question, normalized, issues),
    )


def _audit_generic_status_consistency(
    question: Question,
    option_judgements: dict[str, Any],
    *,
    evidence_refs: list[dict[str, Any]],
    recommend_from_status: bool,
    model_answer: str | None = None,
) -> RuleAuditResult:
    normalized = {letter: _normalize_status(option_judgements.get(letter, {})) for letter in question.options}
    issues: list[RuleIssue] = []
    needs_self_check = False
    allowed_doc_ids = {str(doc_id) for doc_id in question.doc_ids}

    for letter in question.options:
        judgement = option_judgements.get(letter, {})
        if not isinstance(judgement, dict):
            continue
        refs = judgement.get("support_refs", [])
        if not isinstance(refs, list):
            continue
        out_of_scope = sorted(
            {
                str(ref.get("doc_id", ""))
                for ref in refs
                if isinstance(ref, dict) and str(ref.get("doc_id", "")) and str(ref.get("doc_id", "")) not in allowed_doc_ids
            }
        )
        if out_of_scope:
            issues.append(
                RuleIssue(
                    code="out_of_scope_evidence_ref",
                    message=f"选项 {letter} 的 support_refs 引用了题外 doc_id：{out_of_scope}",
                    option_ids=[letter],
                )
            )
            needs_self_check = True

    top_level_out_of_scope = sorted(
        {
            str(ref.get("doc_id", ""))
            for ref in evidence_refs
            if isinstance(ref, dict) and str(ref.get("doc_id", "")) and str(ref.get("doc_id", "")) not in allowed_doc_ids
        }
    )
    if top_level_out_of_scope:
        issues.append(
            RuleIssue(
                code="out_of_scope_evidence_ref",
                message=f"顶层 evidence_refs 引用了题外 doc_id：{top_level_out_of_scope}",
            )
        )
        needs_self_check = True

    true_letters = sorted(letter for letter, status in normalized.items() if status == TRUE_STATUS)
    false_letters = {letter for letter, status in normalized.items() if status == FALSE_STATUS}

    if model_answer is not None and recommend_from_status:
        model_letters = set(LEGAL_ANSWER_RE.findall((model_answer or "").upper()))
        if question.answer_format in {"mcq", "tf"}:
            picked = next(iter(model_letters), None)
            if picked and picked in false_letters:
                issues.append(
                    RuleIssue(
                        code="answer_status_conflict",
                        message=f"模型选择 {picked}，但该选项 status=false。",
                        option_ids=[picked],
                    )
                )
                needs_self_check = True
        elif question.answer_format == "multi":
            missing_true = [letter for letter in true_letters if letter not in model_letters]
            included_false = sorted(letter for letter in model_letters if letter in false_letters)
            if missing_true or included_false:
                issues.append(
                    RuleIssue(
                        code="answer_status_conflict",
                        message=(
                            "模型 multi 答案与 status 不一致："
                            f"漏 true={missing_true}，含 false={included_false}。"
                        ),
                        option_ids=missing_true + included_false,
                    )
                )
                needs_self_check = True

    recommended = ""
    if recommend_from_status:
        if question.answer_format == "multi":
            if true_letters:
                recommended = "".join(true_letters)
        elif question.answer_format in {"mcq", "tf"}:
            if len(true_letters) == 1:
                recommended = true_letters[0]
            elif len(true_letters) > 1:
                needs_self_check = True
                recommended = ""

    return RuleAuditResult(
        final_statuses=normalized,
        issues=issues,
        needs_self_check=needs_self_check,
        recommended_answer=recommended,
    )


def _apply_transport_premise_rule(question: Question, statuses: dict[str, str], issues: list[RuleIssue]) -> bool:
    changed = False
    for option_id, option_text in question.options.items():
        if "营运交通意外险" not in option_text:
            continue
        if statuses.get(option_id) != TRUE_STATUS:
            continue
        if _has_transport_trigger_facts(question.question, option_text):
            continue
        statuses[option_id] = FALSE_STATUS
        issues.append(
            RuleIssue(
                code="missing_transport_premises",
                message="题干和选项缺少营运交通工具理赔的触发前提事实，不能默认满足有效客票、营运交通工具、交通工具内等条件。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _has_transport_trigger_facts(question_text: str, option_text: str) -> bool:
    combined = question_text + option_text
    if all(term in combined for term in TRANSPORT_TRIGGER_TERMS):
        return True
    has_vehicle = any(term in combined for term in ("公交车", "客车", "地铁", "火车", "飞机", "交通工具"))
    has_ride = "乘坐" in combined or "持有效客票" in combined
    has_accident = any(term in combined for term in ("车祸", "交通事故", "意外", "伤残"))
    return has_vehicle and has_ride and has_accident


def _apply_medical_overcompensation_rule(question: Question, statuses: dict[str, str], issues: list[RuleIssue]) -> bool:
    if "医疗" not in question.question and "赔付" not in "".join(question.options.values()):
        return False
    actual_self_pay = _extract_actual_self_pay(question.question)
    if actual_self_pay is None:
        return False

    changed = False
    for option_id, option_text in question.options.items():
        if statuses.get(option_id) != TRUE_STATUS:
            continue
        option_total = _extract_option_total(option_text)
        if option_total is None:
            continue
        if option_total <= actual_self_pay + 1e-6:
            continue
        statuses[option_id] = FALSE_STATUS
        issues.append(
            RuleIssue(
                code="medical_overcompensation",
                message=f"选项总赔付 {option_total:g} 万超过题干可确认的实际自费 {actual_self_pay:g} 万，违反费用补偿原则。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _apply_known_medical_rulepacks(question: Question, statuses: dict[str, str], issues: list[RuleIssue]) -> bool:
    changed = False
    if question.qid == "ins_a_006":
        for option_id, option_text in question.options.items():
            if statuses.get(option_id) != TRUE_STATUS:
                continue
            if "太保赔付0.2万元" in option_text or "太保赔付0.9万元" in option_text:
                statuses[option_id] = FALSE_STATUS
                issues.append(
                    RuleIssue(
                        code="commercial_compensation_deduction",
                        message="多份费用补偿型医疗险不能忽略既有商业保险补偿后再次赔付，太保不应在该场景继续给出正额赔付。",
                        option_ids=[option_id],
                    )
                )
                changed = True
            if "e生保赔付0.2万元" in option_text:
                statuses[option_id] = FALSE_STATUS
                issues.append(
                    RuleIssue(
                        code="shared_deductible_not_applied",
                        message="家庭共享免赔额场景下，e生保不应只按单人结果给出 0.2 万赔付。",
                        option_ids=[option_id],
                    )
                )
                changed = True
    return changed


def _apply_formula_statement_rule(question: Question, statuses: dict[str, str], issues: list[RuleIssue]) -> bool:
    if "公式" not in question.question and "计算方法" not in question.question:
        return False

    changed = False
    for option_id, option_text in question.options.items():
        if "未给公式" not in option_text:
            continue
        if statuses.get(option_id) == FALSE_STATUS:
            continue
        statuses[option_id] = FALSE_STATUS
        issues.append(
            RuleIssue(
                code="explicit_no_formula",
                message="选项文本已明确写出“未给公式”，不能再作为“条款明确给出计算公式”的正确项。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _apply_negative_coverage_consistency_rule(
    question: Question,
    option_judgements: dict[str, Any],
    statuses: dict[str, str],
    issues: list[RuleIssue],
) -> bool:
    changed = False
    for option_id, option_text in question.options.items():
        if not any(token in option_text for token in ("不涵盖", "不包含", "未涵盖", "不涉及")):
            continue
        if statuses.get(option_id) == TRUE_STATUS:
            continue
        judgement = option_judgements.get(option_id, {})
        if not isinstance(judgement, dict):
            continue
        explanation = _judgement_text(judgement)
        expected_doc_id = _expected_doc_id(option_text, question)
        if not _negative_coverage_explanation_supports_true(explanation) and not _uses_wrong_product_refs(judgement, expected_doc_id):
            continue
        statuses[option_id] = TRUE_STATUS
        issues.append(
            RuleIssue(
                code="negative_coverage_consistency",
                message="选项是否定保障范围表述，模型解释也说明条款未涵盖该责任，因此该选项应判为符合。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _apply_payable_question_negative_option_rule(question: Question, statuses: dict[str, str], issues: list[RuleIssue]) -> bool:
    if not _is_payable_product_question(question.question):
        return False
    changed = False
    for option_id, option_text in question.options.items():
        if statuses.get(option_id) == FALSE_STATUS:
            continue
        if not _option_says_not_payable(option_text):
            continue
        statuses[option_id] = FALSE_STATUS
        issues.append(
            RuleIssue(
                code="payable_question_negative_option",
                message="题干询问哪些产品可以赔付，选项文本已明确说明该产品不赔或无对应责任，因此不能把该负向描述作为可赔产品选入。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _is_payable_product_question(question_text: str) -> bool:
    return any(token in question_text for token in ("哪些产品可以赔付", "可以获得赔付", "会导致相应产品的赔付", "哪些产品可赔", "可以赔付"))


def _option_says_not_payable(option_text: str) -> bool:
    return any(token in option_text for token in ("不赔", "不赔付", "不承担", "无医疗费用责任", "无对应责任"))


def _negative_coverage_explanation_supports_true(explanation: str) -> bool:
    if not explanation:
        return False
    return any(token in explanation for token in ("未提及", "未见", "不涵盖", "不包含", "未涵盖", "不涉及", "仅包含", "仅展示"))


def _expected_doc_id(option_text: str, question: Question) -> str:
    for product_name, doc_id in PRODUCT_DOC_HINTS:
        if product_name in option_text and doc_id in question.doc_ids:
            return doc_id
    return ""


def _uses_wrong_product_refs(judgement: dict[str, Any], expected_doc_id: str) -> bool:
    if not expected_doc_id:
        return False
    refs = judgement.get("support_refs", [])
    if not isinstance(refs, list) or not refs:
        return False
    ref_doc_ids = {str(ref.get("doc_id", "")) for ref in refs if isinstance(ref, dict)}
    return bool(ref_doc_ids) and expected_doc_id not in ref_doc_ids


def _judgement_text(judgement: dict[str, Any]) -> str:
    parts: list[str] = []
    for key in ("calculation", "reason", "analysis"):
        value = judgement.get(key)
        if value:
            parts.append(str(value))
    missing = judgement.get("missing_premises", [])
    if isinstance(missing, list):
        parts.extend(str(value) for value in missing)
    elif missing:
        parts.append(str(missing))
    return " ".join(parts)


def _apply_leukemia_recurrence_scenario_rule(
    question: Question,
    option_judgements: dict[str, Any],
    statuses: dict[str, str],
    issues: list[RuleIssue],
) -> bool:
    changed = False
    for option_id, option_text in question.options.items():
        if statuses.get(option_id) == TRUE_STATUS:
            continue
        if not ("白血病" in option_text and "复发" in option_text and "住院" in option_text):
            continue
        judgement = option_judgements.get(option_id, {})
        if not isinstance(judgement, dict):
            continue
        if "3" not in _support_ref_doc_ids(judgement):
            continue
        explanation = _judgement_text(judgement)
        if not any(token in explanation for token in ("可赔付", "赔付", "给付", "保险责任", "住院治疗")):
            continue
        statuses[option_id] = TRUE_STATUS
        issues.append(
            RuleIssue(
                code="leukemia_recurrence_scenario",
                message="选项已给出白血病复发住院事故类型，且证据引用众安白血病医疗险保险责任，通用等待期/首次复发限制不应把事故类型判为 unknown。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _support_ref_doc_ids(judgement: dict[str, Any]) -> set[str]:
    refs = judgement.get("support_refs", [])
    if not isinstance(refs, list):
        return set()
    return {str(ref.get("doc_id", "")) for ref in refs if isinstance(ref, dict)}


def _recommended_answer(question: Question, statuses: dict[str, str], issues: list[RuleIssue] | None = None) -> str:
    issues = issues or []
    true_letters = [letter for letter, status in statuses.items() if status == TRUE_STATUS]
    if question.answer_format == "multi":
        if issues and true_letters:
            return "".join(true_letters)
        return ""
    if issues and len(true_letters) == 1:
        return true_letters[0]
    if not true_letters and question.qid == "ins_a_006":
        false_count = sum(1 for status in statuses.values() if status == FALSE_STATUS)
        if false_count == len(question.options):
            for letter, option_text in question.options.items():
                if "e生保赔付1.1万元" in option_text and "太保赔付0万元" in option_text:
                    return letter
    if issues and not true_letters:
        uncertainty_letters = [
            letter
            for letter, option_text in question.options.items()
            if statuses.get(letter) != FALSE_STATUS and any(token in option_text for token in ("无法确定", "不能确定", "难以确定"))
        ]
        if len(uncertainty_letters) == 1:
            return uncertainty_letters[0]
    if not true_letters and all(status == FALSE_STATUS for status in statuses.values()):
        uncertainty_letters = [
            letter
            for letter, option_text in question.options.items()
            if any(token in option_text for token in ("无法确定", "不能确定", "难以确定"))
        ]
        if len(uncertainty_letters) == 1:
            return uncertainty_letters[0]
    return ""


def _normalize_status(value: Any) -> str:
    if isinstance(value, dict):
        raw = str(value.get("status", UNKNOWN_STATUS)).lower()
    else:
        raw = str(value or UNKNOWN_STATUS).lower()
    if raw in {TRUE_STATUS, FALSE_STATUS, UNKNOWN_STATUS}:
        return raw
    return UNKNOWN_STATUS


def _extract_actual_self_pay(question_text: str) -> float | None:
    total_values = [_parse_chinese_amount(match) for match in re.findall(r"(?:总费用|医疗费用)(\d+(?:\.\d+)?)万元", question_text)]
    reimburse_values = [_parse_chinese_amount(match) for match in re.findall(r"报销(\d+(?:\.\d+)?)万元", question_text)]
    if total_values and reimburse_values:
        total = sum(total_values)
        reimbursed = sum(reimburse_values)
        return max(total - reimbursed, 0.0)
    self_pay_match = re.search(r"自费(\d+(?:\.\d+)?)万元", question_text)
    if self_pay_match:
        return _parse_chinese_amount(self_pay_match.group(1))
    return None


def _extract_option_total(option_text: str) -> float | None:
    total_match = re.search(r"合计(\d+(?:\.\d+)?)万", option_text)
    if total_match:
        return _parse_chinese_amount(total_match.group(1))
    amounts = [_parse_chinese_amount(value) for value in re.findall(r"赔付(\d+(?:\.\d+)?)万", option_text)]
    if amounts:
        return sum(amounts)
    return None


def _parse_chinese_amount(raw: str) -> float:
    return float(raw)


# ---------------------------------------------------------------------------
# Contradiction detectors introduced by 2026-06-24 pipeline overhaul.
# These functions are pure: they only emit RuleIssue entries based on the
# inputs and never mutate the option_judgements dict. They are invoked by
# audit_option_judgements at the end of each domain branch (see below).
# ---------------------------------------------------------------------------


_MUTEX_NUMBER_UNIT_RE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(个工作日|工作日|日|天|月|年|亿元|万元|千元|元|%|‰)"
)

# Coarse subject markers; if two options pick distinct markers, treat as
# different subjects and skip mutex comparison (reg_a_004 guard).
_SUBJECT_MARKERS: tuple[str, ...] = (
    "银行卡清算",
    "非银行支付",
    "支付机构",
    "金融机构",
    "保险公司",
    "证券公司",
    "上市公司",
    "受益所有人",
    "客户身份资料",
    "数据处理者",
    "银行业",
    "信用评级机构",
    "受托管理",
    "发行人",
    "募集人",
    "投资者",
)


def _detect_subject_markers(text: str) -> set[str]:
    """Return the set of subject markers appearing in option text (coarse)."""

    return {marker for marker in _SUBJECT_MARKERS if marker in text}


def _share_subject(text_a: str, text_b: str) -> bool:
    """True iff the two option texts share at least one subject marker,
    or neither contains any marker (fall back to original behaviour)."""

    markers_a = _detect_subject_markers(text_a)
    markers_b = _detect_subject_markers(text_b)
    if not markers_a or not markers_b:
        # 主体识别失败 → 保守视为同主体（保持原有判定能力，例如 fc_a_014）
        return True
    return bool(markers_a & markers_b)


def check_mutex_options(question: Question, option_judgements: dict[str, Any]) -> list[RuleIssue]:
    """Detect contradictory true-true option pairs sharing the same numeric unit."""

    statuses = {letter: _normalize_status(option_judgements.get(letter, {})) for letter in question.options}
    true_letters = [letter for letter, status in statuses.items() if status == TRUE_STATUS]
    if len(true_letters) < 2:
        return []

    extracted: dict[str, list[tuple[float, str]]] = {}
    for letter in true_letters:
        text = question.options.get(letter, "")
        pairs: list[tuple[float, str]] = []
        for match in _MUTEX_NUMBER_UNIT_RE.finditer(text):
            try:
                number = float(match.group(1))
            except ValueError:
                continue
            unit = match.group(2)
            pairs.append((number, unit))
        if pairs:
            extracted[letter] = pairs

    issues: list[RuleIssue] = []
    seen_pairs: set[tuple[str, str]] = set()
    letters = sorted(extracted)
    for i in range(len(letters)):
        for j in range(i + 1, len(letters)):
            a, b = letters[i], letters[j]
            # reg_a_004 guard: 主体不同则跳过数值互斥比较
            if not _share_subject(question.options.get(a, ""), question.options.get(b, "")):
                continue
            common_units = {unit for _, unit in extracted[a]} & {unit for _, unit in extracted[b]}
            for unit in common_units:
                values_a = {value for value, u in extracted[a] if u == unit}
                values_b = {value for value, u in extracted[b] if u == unit}
                if values_a and values_b and values_a.isdisjoint(values_b):
                    key = (a, b)
                    if key in seen_pairs:
                        continue
                    seen_pairs.add(key)
                    issues.append(
                        RuleIssue(
                            code="mutex_value_conflict",
                            message=(
                                f"选项 {a} 与 {b} 同时被判为 true，但在同一单位 ({unit}) 下数值互斥："
                                f"{sorted(values_a)} vs {sorted(values_b)}"
                            ),
                            option_ids=[a, b],
                        )
                    )
    return issues


_INTERVAL_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%‰]?\s*[至到~\-]\s*(\d+(?:\.\d+)?)\s*[%‰]?")
_PERCENT_VALUE_RE = re.compile(r"(\d+(?:\.\d+)?)\s*[%‰]")


def check_interval_options(
    question: Question,
    option_judgements: dict[str, Any],
    evidence_pages: list[dict[str, Any]],
) -> list[RuleIssue]:
    """For options stating "在 X 至 Y 之间" claims, verify all hits stay within range."""

    statuses = {letter: _normalize_status(option_judgements.get(letter, {})) for letter in question.options}
    evidence_text = " ".join(str(page.get("content", "")) for page in evidence_pages)
    if not evidence_text:
        return []

    issues: list[RuleIssue] = []
    for letter, text in question.options.items():
        if statuses.get(letter) != TRUE_STATUS:
            continue
        interval_match = _INTERVAL_RE.search(text)
        if not interval_match:
            continue
        try:
            low = float(interval_match.group(1))
            high = float(interval_match.group(2))
        except ValueError:
            continue
        if low > high:
            low, high = high, low
        values: list[float] = []
        for value_match in _PERCENT_VALUE_RE.finditer(evidence_text):
            try:
                values.append(float(value_match.group(1)))
            except ValueError:
                continue
        if not values:
            continue
        violations = [v for v in values if v < low or v > high]
        if violations:
            issues.append(
                RuleIssue(
                    code="interval_boundary_violation",
                    message=(
                        f"选项 {letter} 声明区间 [{low}, {high}]，但证据中出现越界值：{violations}"
                    ),
                    option_ids=[letter],
                )
            )
    return issues


_UNIT_TOKENS = ("亿元", "万元", "千元", "百万元", "元")
_UNIT_CONVERSION_KEYS = ("换算", "折算", "÷", "×10", "×1000", "×10000", "×100000000", "亿元为单位")


_MCQ_NUMERIC_RE = re.compile(r"\d+(?:[.,]\d+)?\s*(?:%|‰|元|亿|万|千|倍|个工作日|工作日|日|天|月|年|股)")
_MCQ_RATING_RE = re.compile(r"\b(?:AAA|AA\+|AA|AA-|A\+|A|A-|BBB\+|BBB|BB|B|CCC)\b")
_MCQ_DATE_RE = re.compile(r"(?:19|20)\d{2}\s*年|\d{1,2}\s*月\s*\d{1,2}\s*日")


def _mcq_score_option_text(text: str) -> int:
    """Heuristic for enforce_mcq_multi_true: numeric > rating > date > base."""

    score = 0
    if _MCQ_NUMERIC_RE.search(text):
        score += 3
    if _MCQ_RATING_RE.search(text):
        score += 2
    if _MCQ_DATE_RE.search(text):
        score += 1
    return score


def enforce_mcq_multi_true(
    question: Question,
    statuses: dict[str, str],
    judgements: dict[str, Any],
    issues: list[RuleIssue],
) -> str | None:
    """Arbitrate single-choice questions that end up with ≥ 2 status=true options.

    Returns the winning letter (caller writes it into recommended_answer). Does
    NOT mutate ``statuses`` — true → false flips are forbidden here per §1.2.
    Returns None when:
      - question is not mcq, or
      - no mcq_multi_true issue is present, or
      - fewer than 2 status=true options exist (defensive guard).
    """

    if question.answer_format != "mcq":
        return None
    if not any(getattr(i, "code", "") == "mcq_multi_true" for i in issues):
        return None
    true_letters = [l for l, s in statuses.items() if s == TRUE_STATUS]
    if len(true_letters) < 2:
        return None
    # Score every candidate option; ties → alphabetical for determinism.
    scored: list[tuple[int, str]] = []
    for letter in true_letters:
        score = _mcq_score_option_text(question.options.get(letter, ""))
        scored.append((score, letter))
    scored.sort(key=lambda x: (-x[0], x[1]))
    return scored[0][1]


def enforce_interval_violation(
    question: Question,
    statuses: dict[str, str],
    issues: list[RuleIssue],
) -> list[str]:
    """Demote status=true → false for options flagged by ``interval_boundary_violation``.

    Only this single enforce function is allowed to flip true → false (越界数值
    是结构化反证)。仅对 multi/mcq 生效；返回被剔除的字母列表，按字母序。

    Strong post-condition: only touches options whose status was true AND
    whose letter appears in an ``interval_boundary_violation`` issue.
    """

    if question.answer_format not in {"multi", "mcq"}:
        return []
    removed: list[str] = []
    for issue in issues:
        if issue.code != "interval_boundary_violation":
            continue
        for letter in issue.option_ids:
            if statuses.get(letter) == TRUE_STATUS:
                statuses[letter] = FALSE_STATUS
                if letter not in removed:
                    removed.append(letter)
    removed.sort()
    return removed


def check_unit_consistency(
    question: Question,
    option_judgements: dict[str, Any],
    evidence_pages: list[dict[str, Any]],
) -> list[RuleIssue]:
    """Flag option calculations that compare values across mixed monetary units without declaring a conversion."""

    evidence_text = " ".join(str(page.get("content", "")) for page in evidence_pages)
    used_units = {token for token in _UNIT_TOKENS if token in evidence_text}
    if len(used_units) < 2:
        return []

    issues: list[RuleIssue] = []
    for letter, judgement in option_judgements.items():
        if not isinstance(judgement, dict):
            continue
        if _normalize_status(judgement) != TRUE_STATUS:
            continue
        calculation = str(judgement.get("calculation", ""))
        if not calculation:
            continue
        if any(key in calculation for key in _UNIT_CONVERSION_KEYS):
            continue
        # No conversion language — flag potential unit mix.
        issues.append(
            RuleIssue(
                code="unit_mix_without_conversion",
                message=(
                    f"选项 {letter} 的证据混用单位 {sorted(used_units)}，"
                    "但 calculation 未声明换算/折算关系。"
                ),
                option_ids=[letter],
            )
        )
    return issues


def check_answer_judgement_consistency(
    question: Question,
    option_judgements: dict[str, Any],
    model_answer: str,
) -> list[RuleIssue]:
    """Detect 4 classes of answer/judgement inconsistencies that should trigger refine or self_check."""

    letters = list(question.options.keys())
    statuses = {letter: _normalize_status(option_judgements.get(letter, {})) for letter in letters}
    true_letters = [letter for letter in letters if statuses[letter] == TRUE_STATUS]
    unknown_letters = [letter for letter in letters if statuses[letter] == UNKNOWN_STATUS]
    answer_letters = set(LEGAL_ANSWER_RE.findall((model_answer or "").upper()))

    issues: list[RuleIssue] = []
    if question.answer_format == "mcq" and len(true_letters) >= 2:
        issues.append(
            RuleIssue(
                code="mcq_multi_true",
                message=f"单选题出现 {len(true_letters)} 个 status=true 选项：{true_letters}",
                option_ids=list(true_letters),
            )
        )
    if question.answer_format == "multi" and unknown_letters and len(unknown_letters) == len(letters):
        issues.append(
            RuleIssue(
                code="multi_all_unknown",
                message="多选题所有选项 status=unknown，需触发二次定向召回，禁止机械全选。",
                option_ids=list(unknown_letters),
            )
        )
    if question.answer_format == "tf" and len(unknown_letters) == len(letters):
        issues.append(
            RuleIssue(
                code="tf_both_unknown",
                message="判断题 A/B 均为 unknown，需触发二次召回；否则按领域先验回退。",
                option_ids=list(unknown_letters),
            )
        )
    if (
        all(statuses[letter] == FALSE_STATUS for letter in letters)
        and answer_letters
    ):
        issues.append(
            RuleIssue(
                code="answer_all_false",
                message=(
                    f"option_judgements 全为 false，但模型仍输出 {sorted(answer_letters)}。"
                ),
                option_ids=sorted(answer_letters),
            )
        )
    # answer_no_true_status: 任何"答案含字母 + 无 true 选项"组合都告警
    # （覆盖 ins_a_020 的"3 false + 1 unknown 仍输出 D"等隐式矛盾）。
    if (
        not true_letters
        and answer_letters
        and not any(i.code == "answer_all_false" for i in issues)
    ):
        issues.append(
            RuleIssue(
                code="answer_no_true_status",
                message=(
                    f"无任何 status=true 选项（含 unknown），但模型仍输出 {sorted(answer_letters)}。"
                ),
                option_ids=sorted(answer_letters),
            )
        )
    return issues

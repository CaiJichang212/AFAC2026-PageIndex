from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass, field, replace
from typing import Any, Protocol

from openai import OpenAI

from .config import AppConfig
from .domains import tf_domain_prior
from .fact_cache import FactCache
from .question_loader import Question
from .retrieval import RetrievalSelection, refine_evidence, retrieve_evidence
from .rules import (
    AuditLog,
    RuleAuditResult,
    audit_option_judgements,
    enforce_interval_violation,
    enforce_mcq_multi_true,
)


LEGAL_ANSWER_RE = re.compile(r"[A-D]")


@dataclass(frozen=True)
class PageSelection:
    doc_id: str
    pages: str
    reason: str


@dataclass(frozen=True)
class TokenUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0

    @classmethod
    def from_mapping(cls, value: dict[str, Any] | None) -> "TokenUsage":
        value = value or {}
        prompt = int(value.get("prompt_tokens") or 0)
        completion = int(value.get("completion_tokens") or 0)
        total = int(value.get("total_tokens") or prompt + completion)
        return cls(prompt, completion, total)

    def __add__(self, other: "TokenUsage") -> "TokenUsage":
        return TokenUsage(
            self.prompt_tokens + other.prompt_tokens,
            self.completion_tokens + other.completion_tokens,
            self.total_tokens + other.total_tokens,
        )

    def asdict(self) -> dict[str, int]:
        return {
            "prompt_tokens": self.prompt_tokens,
            "completion_tokens": self.completion_tokens,
            "total_tokens": self.total_tokens,
        }


@dataclass
class AnswerResult:
    qid: str
    answer: str
    usage: TokenUsage
    evidence: dict[str, Any]
    raw_response: dict[str, Any]
    model_calls: list[dict[str, Any]] = field(default_factory=list)


class IndexReader(Protocol):
    def get_structure(self, doc_id: str) -> Any:
        ...

    def get_pages(self, doc_id: str, pages: str) -> list[dict[str, Any]]:
        ...


class JsonLLM(Protocol):
    model_name: str

    def complete_json(self, stage: str, qid: str, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, int], dict[str, Any]]:
        ...


class RetrievalGuard:
    def __init__(self, allowed_doc_ids: set[str] | list[str] | tuple[str, ...]):
        self.allowed_doc_ids = {str(doc_id) for doc_id in allowed_doc_ids}

    def validate_doc_ids(self, doc_ids: list[str] | tuple[str, ...] | set[str]) -> list[str]:
        seen: set[str] = set()
        result: list[str] = []
        for doc_id in [str(value) for value in doc_ids]:
            if doc_id not in self.allowed_doc_ids:
                raise ValueError(f"doc_id {doc_id!r} outside allowed doc_ids: {sorted(self.allowed_doc_ids)}")
            if doc_id not in seen:
                seen.add(doc_id)
                result.append(doc_id)
        return result


def normalize_answer(raw_answer: str, answer_format: str) -> str:
    letters = LEGAL_ANSWER_RE.findall((raw_answer or "").upper())
    if not letters:
        raise ValueError(f"No legal answer letter found in {raw_answer!r}")
    if answer_format in {"mcq", "tf"}:
        if answer_format == "tf" and letters[0] not in {"A", "B"}:
            raise ValueError(f"TF answer must be A or B, got {letters[0]!r}")
        return letters[0]
    if answer_format == "multi":
        return "".join(sorted(set(letters)))
    raise ValueError(f"Unsupported answer_format: {answer_format!r}")


def answer_question(
    question: Question,
    index: IndexReader,
    llm: JsonLLM,
    *,
    config: AppConfig | None = None,
    fact_cache: FactCache | None = None,
) -> AnswerResult:
    guard = RetrievalGuard(set(question.doc_ids))
    allowed_doc_ids = guard.validate_doc_ids(question.doc_ids)
    selections = [
        PageSelection(doc_id=selection.doc_id, pages=selection.pages, reason=selection.reason)
        for selection in retrieve_evidence(question, index)
        if selection.doc_id in allowed_doc_ids and selection.pages
    ]
    usage = TokenUsage()
    model_calls: list[dict[str, Any]] = []
    if not selections:
        selections = [PageSelection(doc_id, "1-2", "fallback: model returned no valid page selections") for doc_id in allowed_doc_ids]

    pages: list[dict[str, Any]] = []
    for selection in selections:
        for page in index.get_pages(selection.doc_id, selection.pages):
            page_record = dict(page)
            page_record["doc_id"] = selection.doc_id
            pages.append(page_record)

    audit_triggers: list[str] = []
    audit_refine_pages: dict[str, str] = {}
    audit_gate_decisions: list[str] = []
    audit_fact_cache_hits: list[dict[str, Any]] = []

    _gate_codes = {"mcq_multi_true", "multi_all_unknown", "tf_both_unknown",
                   "answer_all_false", "answer_no_true_status", "answer_status_conflict",
                   "mutex_value_conflict", "interval_boundary_violation",
                   "out_of_scope_evidence_ref", "unit_mix_without_conversion"}

    def _record_audit_triggers(_audit: RuleAuditResult) -> None:
        for issue in _audit.issues:
            if issue.code in _gate_codes:
                audit_triggers.append(issue.code)

    def _apply_gate_enforcement(_audit: RuleAuditResult) -> RuleAuditResult:
        """Run enforce_* functions; reflect any mutations on final_statuses
        back into the (immutable) RuleAuditResult and the working option_judgements.
        Only enforce_interval_violation may flip true → false (spec §1.2)."""

        mutable_statuses = dict(_audit.final_statuses)
        removed_interval = enforce_interval_violation(question, mutable_statuses, list(_audit.issues))
        if removed_interval:
            for letter in removed_interval:
                if isinstance(option_judgements.get(letter), dict):
                    option_judgements[letter]["status"] = "false"
            audit_gate_decisions.append(f"interval_violation_remove→{removed_interval}")
        # ---- mcq_multi_true 仲裁（不修改 statuses，只覆盖 recommended_answer） ----
        winner = enforce_mcq_multi_true(question, mutable_statuses, option_judgements, list(_audit.issues))
        new_recommended = _audit.recommended_answer
        if winner:
            audit_gate_decisions.append(f"mcq_multi_true_pick→{winner}")
            new_recommended = winner
        if removed_interval or winner:
            if removed_interval and question.answer_format == "multi":
                true_letters = sorted(l for l, s in mutable_statuses.items() if s == "true")
                new_recommended = "".join(true_letters)
            elif removed_interval and question.answer_format == "mcq" and not winner:
                true_letters = [l for l, s in mutable_statuses.items() if s == "true"]
                if len(true_letters) == 1:
                    new_recommended = true_letters[0]
            return replace(_audit, final_statuses=mutable_statuses, recommended_answer=new_recommended)
        return _audit

    # ---- fact_cache 注入 ----
    verified_facts_text = ""
    if fact_cache is not None:
        cached_terms: list[str] = [question.question]
        cached_terms.extend(question.options.values())
        term_text = fact_cache.render_for_prompt(
            doc_ids=question.doc_ids,
            terms=cached_terms,
            max_entries=5,
            max_chars_per_entry=200,
        )
        doc_text = fact_cache.render_by_doc(
            doc_ids=question.doc_ids,
            max_entries=5,
            max_chars_per_entry=200,
        )
        verified_facts_text = term_text or ""
        if doc_text and doc_text not in verified_facts_text:
            verified_facts_text = (
                f"{verified_facts_text}\n{doc_text}".strip()
                if verified_facts_text
                else doc_text
            )
        if verified_facts_text:
            audit_triggers.append("fact_cache_inject")
            audit_fact_cache_hits.append(
                {"source": "prompt_inject", "text_len": len(verified_facts_text)}
            )

    answer_payload = {
        "question": _question_payload(question),
        "allowed_doc_ids": allowed_doc_ids,
        "page_selections": [selection.__dict__ for selection in selections],
        "evidence_pages": pages,
        "verified_facts": verified_facts_text,
        "answer_format_rules": {
            "mcq": "return exactly one uppercase letter from A-D",
            "multi": "return all correct uppercase letters sorted with no separators",
            "tf": "return A or B according to the options",
        },
    }
    answer_raw, answer_usage_raw, raw_answer = llm.complete_json("answer", question.qid, answer_payload)
    answer_usage = TokenUsage.from_mapping(answer_usage_raw)
    usage += answer_usage
    model_calls.append(_model_call("answer", getattr(llm, "model_name", ""), answer_usage, raw_answer))
    option_judgements = _normalize_option_judgements(answer_raw.get("option_judgements", {}), question, fallback_answer=str(answer_raw.get("answer", "")))
    audit = audit_option_judgements(
        question,
        option_judgements,
        evidence_refs=answer_raw.get("evidence_refs", []),
        model_answer=str(answer_raw.get("answer", "")),
        evidence_pages=pages,
    )
    _record_audit_triggers(audit)
    audit = _apply_gate_enforcement(audit)

    # ---- 二次定向召回 (refine retrieval) ----
    refine_triggered = False
    if config is not None and config.enable_refine and _should_refine(audit, option_judgements, answer_raw):
        prev_selections = [
            RetrievalSelection(doc_id=sel.doc_id, pages=sel.pages, reason=sel.reason)
            for sel in selections
        ]
        extra = refine_evidence(
            question,
            index,
            prev_selections,
            option_judgements,
            max_extra_pages=config.refine_max_pages,
            max_extra_chars=config.refine_max_chars,
        )
        if extra:
            refine_triggered = True
            audit_triggers.append("refine")
            for sel in extra:
                audit_refine_pages[sel.doc_id] = sel.pages
                selections.append(PageSelection(doc_id=sel.doc_id, pages=sel.pages, reason=sel.reason))
                for page in index.get_pages(sel.doc_id, sel.pages):
                    page_record = dict(page)
                    page_record["doc_id"] = sel.doc_id
                    pages.append(page_record)
            # Refine 后强制走 self_check (spec §S1.1)
            audit = RuleAuditResult(
                final_statuses=audit.final_statuses,
                issues=audit.issues,
                needs_self_check=True,
                recommended_answer=audit.recommended_answer,
                audit_log=audit.audit_log,
            )

    if audit.needs_self_check:
        self_check_payload = {
            **answer_payload,
            "page_selections": [selection.__dict__ for selection in selections],
            "evidence_pages": pages,
            "previous_answer": answer_raw,
            "rule_issues": [issue.__dict__ for issue in audit.issues],
        }
        checked_raw, checked_usage_raw, raw_checked = llm.complete_json("self_check", question.qid, self_check_payload)
        checked_usage = TokenUsage.from_mapping(checked_usage_raw)
        usage += checked_usage
        model_calls.append(_model_call("self_check", getattr(llm, "model_name", ""), checked_usage, raw_checked))
        audit_triggers.append("self_check")
        answer_raw = checked_raw
        raw_answer = raw_checked
        option_judgements = _normalize_option_judgements(answer_raw.get("option_judgements", {}), question, fallback_answer=str(answer_raw.get("answer", "")))
        audit = audit_option_judgements(
            question,
            option_judgements,
            evidence_refs=answer_raw.get("evidence_refs", []),
            model_answer=str(answer_raw.get("answer", "")),
            evidence_pages=pages,
        )
        _record_audit_triggers(audit)
        audit = _apply_gate_enforcement(audit)

    try:
        answer = _finalize_answer(question, answer_raw, audit)
    except ValueError:
        repair_payload = {**answer_payload, "invalid_response": answer_raw}
        repaired_raw, repair_usage_raw, raw_repair = llm.complete_json("repair_answer", question.qid, repair_payload)
        repair_usage = TokenUsage.from_mapping(repair_usage_raw)
        usage += repair_usage
        model_calls.append(_model_call("repair_answer", getattr(llm, "model_name", ""), repair_usage, raw_repair))
        audit_triggers.append("repair_answer")
        answer_raw = repaired_raw
        raw_answer = raw_repair
        option_judgements = _normalize_option_judgements(repaired_raw.get("option_judgements", {}), question, fallback_answer=str(repaired_raw.get("answer", "")))
        audit = audit_option_judgements(
            question,
            option_judgements,
            evidence_refs=answer_raw.get("evidence_refs", []),
            model_answer=str(answer_raw.get("answer", "")),
            evidence_pages=pages,
        )
        _record_audit_triggers(audit)
        audit = _apply_gate_enforcement(audit)
        answer = _finalize_answer(question, repaired_raw, audit)

    # ---- tf 双 unknown 领域先验回退 ----
    if question.answer_format == "tf":
        statuses = audit.final_statuses
        if all(statuses.get(letter, "unknown") == "unknown" for letter in question.options):
            fallback_letter = _tf_domain_prior(question.domain)
            if answer != fallback_letter:
                audit_gate_decisions.append(
                    f"tf_both_unknown_fallback→{fallback_letter} (domain prior for {question.domain})"
                )
                answer = fallback_letter

    # ---- fact_cache 写入 ----
    if fact_cache is not None:
        for letter, judgement in option_judgements.items():
            if not isinstance(judgement, dict):
                continue
            status = str(judgement.get("status", "")).lower()
            confidence = str(answer_raw.get("confidence", "")).lower()
            if status not in {"true", "false"}:
                continue
            if confidence not in {"high", "medium"}:
                continue
            refs = judgement.get("support_refs", []) or []
            allowed = set(question.doc_ids)
            for ref in refs:
                if not isinstance(ref, dict):
                    continue
                doc_id = str(ref.get("doc_id", ""))
                if doc_id not in allowed:
                    continue
                pages_str = str(ref.get("pages", ""))
                first_page = _first_page_int(pages_str)
                if first_page <= 0:
                    continue
                term = question.options.get(letter, "")[:80]
                if not term:
                    continue
                snippet = str(judgement.get("calculation", ""))[:200]
                wrote = fact_cache.write(
                    qid=question.qid,
                    doc_id=doc_id,
                    fact_kind=f"option_{letter}",
                    term=term,
                    page=first_page,
                    snippet=snippet,
                    status=status,
                    confidence=confidence,
                )
                if wrote:
                    audit_fact_cache_hits.append(
                        {"qid": question.qid, "doc_id": doc_id, "term": term, "page": first_page, "source": "write"}
                    )

    # ---- 一致性闸门 issue codes 已通过 _record_audit_triggers 在每个阶段累积进 audit_triggers ----

    audit_log = AuditLog(
        triggers=tuple(dict.fromkeys(audit_triggers)),
        refine_added_pages=dict(audit_refine_pages),
        gate_decisions=tuple(audit_gate_decisions),
        fact_cache_hits=tuple(audit_fact_cache_hits),
    )

    allowed_doc_ids = set(question.doc_ids)
    raw_evidence_refs = answer_raw.get("evidence_refs", [])
    filtered_evidence_refs = [
        ref
        for ref in raw_evidence_refs
        if isinstance(ref, dict) and str(ref.get("doc_id", "")) in allowed_doc_ids
    ]
    evidence = {
        "question": _question_payload(question),
        "page_selections": selections,
        "retrieval_reasons": [selection.reason for selection in selections],
        "pages": pages,
        "option_judgements": option_judgements,
        "evidence_refs": filtered_evidence_refs,
        "calculation": answer_raw.get("calculation", ""),
        "confidence": answer_raw.get("confidence", ""),
        "rule_issues": [issue.__dict__ for issue in audit.issues],
        "final_statuses": audit.final_statuses,
        "audit_log": asdict(audit_log),
    }
    return AnswerResult(
        qid=question.qid,
        answer=answer,
        usage=usage,
        evidence=evidence,
        raw_response={"retrieval": [selection.__dict__ for selection in selections], "answer": answer_raw, "raw": raw_answer},
        model_calls=model_calls,
    )


_REFINE_TRIGGER_CODES = {
    "answer_status_conflict",
    "out_of_scope_evidence_ref",
    "mcq_multi_true",
    "multi_all_unknown",
    "tf_both_unknown",
    "answer_all_false",
    "answer_no_true_status",
}


def _should_refine(audit: RuleAuditResult, option_judgements: dict[str, Any], answer_raw: dict[str, Any]) -> bool:
    if any(str(j.get("status", "")).lower() == "unknown" for j in option_judgements.values() if isinstance(j, dict)):
        return True
    if any(issue.code in _REFINE_TRIGGER_CODES for issue in audit.issues):
        return True
    confidence = str(answer_raw.get("confidence", "")).lower()
    if confidence in {"low", "unknown", ""}:
        return True
    return False


_TF_DOMAIN_PRIORS = {
    "insurance": "A",
    "financial_contracts": "A",
    "regulatory": "B",
    "financial_reports": "B",
    "research": "B",
}


def _tf_domain_prior(domain: str) -> str:
    """Backward-compat shim; new code should call domains.tf_domain_prior directly."""

    return tf_domain_prior(domain)


def _first_page_int(pages: str) -> int:
    if not pages:
        return 0
    first = pages.split(",", 1)[0].strip()
    if "-" in first:
        first = first.split("-", 1)[0].strip()
    try:
        return int(first)
    except ValueError:
        return 0


class OpenAICompatibleLLM:
    model_name: str

    def __init__(self, config: AppConfig, *, model_name: str | None = None, base_url: str | None = None):
        self.model_name = model_name or config.model_name
        self.client = OpenAI(api_key=config.api_key(), base_url=base_url or config.base_url)

    def complete_json(self, stage: str, qid: str, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        domain = "insurance"
        question_payload = payload.get("question") if isinstance(payload, dict) else None
        if isinstance(question_payload, dict):
            domain = str(question_payload.get("domain") or "insurance")
        messages = [
            {"role": "system", "content": _system_prompt(stage, domain)},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
        ]
        request = {
            "model": self.model_name,
            "messages": messages,
            "temperature": 0,
            "response_format": {"type": "json_object"},
        }
        try:
            response = self.client.chat.completions.create(**request)
        except Exception as exc:
            if not _should_retry_without_json_mode(exc):
                raise
            request.pop("response_format", None)
            response = self.client.chat.completions.create(**request)
        content = response.choices[0].message.content or "{}"
        try:
            parsed = json.loads(content)
        except json.JSONDecodeError:
            parsed = _extract_json_object(content)
        usage = response.usage.model_dump() if response.usage else {}
        raw = {"content": content, "finish_reason": response.choices[0].finish_reason}
        return parsed, usage, raw


def _question_payload(question: Question) -> dict[str, Any]:
    return {
        "qid": question.qid,
        "domain": question.domain,
        "split": question.split,
        "question": question.question,
        "options": question.options,
        "answer_format": question.answer_format,
        "type": question.type,
        "doc_ids": question.doc_ids,
    }


def _model_call(stage: str, model: str, usage: TokenUsage, raw: dict[str, Any]) -> dict[str, Any]:
    return {"stage": stage, "model": model, "usage": usage.asdict(), "raw": raw}


def _extract_json_object(content: str) -> dict[str, Any]:
    start = content.find("{")
    end = content.rfind("}")
    if start == -1 or end == -1 or end <= start:
        return {}
    try:
        return json.loads(content[start : end + 1])
    except json.JSONDecodeError:
        return {}


def _should_retry_without_json_mode(exc: Exception) -> bool:
    message = str(exc).lower()
    return "json_object" in message and "not supported" in message


def _system_prompt(stage: str, domain: str = "insurance") -> str:
    if stage == "repair_answer":
        return _REPAIR_PROMPT
    if domain == "insurance":
        return _insurance_prompt(stage)
    if domain == "financial_reports":
        return _financial_reports_prompt(stage)
    if domain == "financial_contracts":
        return _financial_contracts_prompt(stage)
    if domain == "regulatory":
        return _regulatory_prompt(stage)
    if domain == "research":
        return _research_prompt(stage)
    raise ValueError(f"Unsupported prompt domain: {domain!r}")


_REPAIR_PROMPT = (
    "你是答案格式修复器。不要改变证据判断，只把答案修复为合法格式：mcq/tf 一个大写字母，multi 多个大写字母升序无分隔。"
    "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{},\"evidence_refs\":[],\"calculation\":\"\",\"confidence\":\"\"}。"
)

# 2026-06-24 pipeline-v2 主规则约束：所有领域共用 (Task 7)
_MAIN_RULE_CLAUSE = (
    "【主规则优先】条款/原文主规则成立且题干未给出例外触发条件时，应判 true。"
    "不得仅以扣减条款/边角条件/罕见情形作为 unknown 理由。"
)
_INSURANCE_SYMMETRY_CLAUSE = (
    "【判断尺度对称】同题内多个产品有结构相似条款时，status 必须保持对称："
    "若 A 产品按主规则判 true，则同样结构的 B 产品也应判 true。"
)
_REGULATORY_SUBSET_CLAUSE = (
    "【集合等价校验】严格区分'全部'与'部分子集'："
    "若原文是'较高风险以上'（含较高/高/最高三档），题面'高风险'是更窄子集，二者不等价；"
    "若题面绝对化表述与原文范围不一致，应判 false。"
)
_RESEARCH_VERIFIED_FACTS_CLAUSE = (
    "【术语等价】请优先参照 payload.verified_facts 中的'已核事实'与术语同义映射，"
    "避免对同一指标在不同选项给出不一致 status。"
)


def _insurance_prompt(stage: str) -> str:
    if stage == "self_check":
        return (
            "你是保险问答自检器。必须重新检查题干事实、选项事实、证据页和 rule_issues。"
            "题干和选项都未出现的责任触发前提不得脑补；费用补偿型医疗险不得超额赔付。"
            "如果 rule_issues 指出某选项违反硬规则，除非证据页和题干事实明确反驳该规则，否则必须把该选项判为 false。"
            f"{_MAIN_RULE_CLAUSE}{_INSURANCE_SYMMETRY_CLAUSE}"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
            "\"support_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
            "\"evidence_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
        )
    return (
        "你是金融保险长文本问答 Agent。只能依据 payload.evidence_pages 的证据回答，不得使用题外文档或常识补全。"
        "必须逐项判断 A/B/C/D，并输出结构化 option_judgements。"
        "status 只能是 true、false、unknown；证据不足时用 unknown，但 unknown 不能因为多选题而自动视为正确。"
        "题干或选项已经明确给出的事实可以作为事实前提；题干和选项都没有出现的责任触发条件不得脑补。"
        f"{_MAIN_RULE_CLAUSE}{_INSURANCE_SYMMETRY_CLAUSE}"
        "其中每个选项都要给出 status、support_refs、missing_premises、calculation。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
        "\"support_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
        "\"evidence_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )


def _financial_reports_prompt(stage: str) -> str:
    if stage == "self_check":
        return (
            "你是金融年报问答自检器。必须重新核对题干涉及的公司、年份、单位、币种、同比方向。"
            "如果证据无法支持某选项，必须把该选项判为 unknown 或 false，绝不能脑补任何财务数据。"
            f"{_MAIN_RULE_CLAUSE}"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{...},\"evidence_refs\":[...],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
        )
    return (
        "你是金融年报长文本问答 Agent。仅依据 payload.evidence_pages 给出的年报正文片段回答，不得使用题外文档或常识。"
        "回答前必须比较公司、年份、单位（亿元/万元/元）、同比方向。"
        "证据缺失或不足以判断时，必须将选项判为 unknown，不要脑补。"
        "calculation 字段必须显式展示单位换算和比率公式来源；evidence_refs 中只能引用 payload 给出的 doc_id 与页码。"
        f"{_MAIN_RULE_CLAUSE}"
        "对每个选项 A/B/C/D 给出 status (true|false|unknown)、support_refs、missing_premises、calculation。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
        "\"support_refs\":[{\"doc_id\":\"annual_byd_2024_report\",\"pages\":\"5\"}],\"missing_premises\":[],"
        "\"calculation\":\"\"}},\"evidence_refs\":[...],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )


def _financial_contracts_prompt(stage: str) -> str:
    if stage == "self_check":
        return (
            "你是金融合同问答自检器。必须重新核对发行人、评级、中介机构、条款数据、发行规模等关键事实。"
            "评级、中介机构、条款名称必须逐字与证据页比对；高于/低于/均为/均明确 等比较词必须检查全部相关文档。"
            "证据缺失时保留 unknown，不得脑补任何合同细节。"
            f"{_MAIN_RULE_CLAUSE}"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
            "\"support_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
            "\"evidence_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
        )
    return (
        "你是金融合同长文本问答 Agent。只能依据 payload.evidence_pages 给出的证据回答，不得使用题外文档或常识补全。"
        "必须核对发行人、评级、中介机构、发行规模、条款名称等关键事实，且评级、发行规模、中介机构、条款名称必须逐字核对，不得近似。"
        "跨文档题（涉及多个 doc_id）必须按 doc_id 分别列出事实，再做综合判断。"
        "题目中出现 高于/低于/均为/均明确 等比较类表述时，必须检查所有相关文档，缺一不可。"
        "证据缺失或不足以判断时，必须将选项判为 unknown，绝不脑补。"
        f"{_MAIN_RULE_CLAUSE}"
        "对每个选项 A/B/C/D 给出 status (true|false|unknown)、support_refs、missing_premises、calculation。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
        "\"support_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
        "\"evidence_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )


def _regulatory_prompt(stage: str) -> str:
    if stage == "self_check":
        return (
            "你是监管法规问答自检器。必须重新核对法规名称、条文或段落、义务主体、期限、施行日期。"
            "应当/可以/不得/原则上 等表述不能互换；工作日 vs 自然日 vs 月 vs 年 必须精确区分。"
            "证据缺失时保留 unknown，不得脑补法规细节。"
            f"{_MAIN_RULE_CLAUSE}{_REGULATORY_SUBSET_CLAUSE}"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
            "\"support_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
            "\"evidence_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
        )
    return (
        "你是监管法规长文本问答 Agent。只能依据 payload.evidence_pages 给出的证据回答，不得使用题外文档或常识补全。"
        "必须核对法规名称、条文或段落、义务主体、期限、施行日期 等关键事实。"
        "应当/可以/不得/原则上 在监管语境下含义截然不同，绝不能互换；工作日、自然日、月、年 必须区分清楚，不得混淆。"
        "涉及多部法规的题目必须按法规分别抽取事实再综合判断。"
        "题目中出现 全部、原则上不得、至少 等绝对化表述时，必须找到原文支持，否则判为 unknown 或 false。"
        "证据缺失时必须将选项判为 unknown，绝不脑补条文。"
        f"{_MAIN_RULE_CLAUSE}{_REGULATORY_SUBSET_CLAUSE}"
        "对每个选项 A/B/C/D 给出 status (true|false|unknown)、support_refs、missing_premises、calculation。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
        "\"support_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
        "\"evidence_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )


def _research_prompt(stage: str) -> str:
    if stage == "self_check":
        return (
            "你是研究报告问答自检器。必须重新核对报告来源、年份、单位、币种、指标口径。"
            "复合增速（CAGR）、同比、市场规模 等必须在 calculation 中列出中间数值。"
            "不得把预测值当历史值；不得把行业数据套到公司数据；证据缺失时保留 unknown，不得脑补。"
            f"{_MAIN_RULE_CLAUSE}{_RESEARCH_VERIFIED_FACTS_CLAUSE}"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
            "\"support_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
            "\"evidence_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
        )
    return (
        "你是研究报告长文本问答 Agent。只能依据 payload.evidence_pages 给出的证据回答，不得使用题外文档或常识补全。"
        "必须核对报告来源、年份、单位、币种、指标口径 等关键事实，复合增速、同比方向、市场规模 必须在 calculation 中列出中间数值与公式。"
        "跨行业或跨公司比较的题目必须按 doc_id 分别列出事实，再做综合判断。"
        "不得把预测值当历史值，也不得把行业整体数据套用到公司数据上，反之亦然。"
        "证据缺失时必须将选项判为 unknown，绝不脑补数据。"
        f"{_MAIN_RULE_CLAUSE}{_RESEARCH_VERIFIED_FACTS_CLAUSE}"
        "对每个选项 A/B/C/D 给出 status (true|false|unknown)、support_refs、missing_premises、calculation。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
        "\"support_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
        "\"evidence_refs\":[{\"doc_id\":\"text01\",\"pages\":\"3\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )


def _normalize_option_judgements(raw: dict[str, Any], question: Question, *, fallback_answer: str = "") -> dict[str, dict[str, Any]]:
    normalized: dict[str, dict[str, Any]] = {}
    fallback_letters = set(LEGAL_ANSWER_RE.findall((fallback_answer or "").upper())) if not raw else set()
    for option_id in question.options:
        value = raw.get(option_id, {})
        if option_id in raw and isinstance(value, dict):
            normalized[option_id] = {
                "status": str(value.get("status", "unknown")).lower(),
                "support_refs": value.get("support_refs", []),
                "missing_premises": value.get("missing_premises", []),
                "calculation": str(value.get("calculation", "")),
            }
            continue
        if isinstance(value, bool):
            normalized[option_id] = {
                "status": "true" if value else "false",
                "support_refs": [],
                "missing_premises": [],
                "calculation": "",
            }
            continue
        if option_id in fallback_letters:
            normalized[option_id] = {
                "status": "true",
                "support_refs": [],
                "missing_premises": [],
                "calculation": "",
            }
            continue
        normalized[option_id] = {
            "status": "unknown",
            "support_refs": [],
            "missing_premises": [],
            "calculation": str(value or ""),
        }
    return normalized


def _finalize_answer(question: Question, answer_raw: dict[str, Any], audit: RuleAuditResult) -> str:
    if audit.recommended_answer:
        return normalize_answer(audit.recommended_answer, question.answer_format)
    return normalize_answer(str(answer_raw.get("answer", "")), question.answer_format)

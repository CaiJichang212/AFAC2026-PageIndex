from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any, Protocol

from openai import OpenAI

from .config import AppConfig
from .question_loader import Question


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


def answer_question(question: Question, index: IndexReader, llm: JsonLLM) -> AnswerResult:
    guard = RetrievalGuard(set(question.doc_ids))
    allowed_doc_ids = guard.validate_doc_ids(question.doc_ids)
    structures = {doc_id: index.get_structure(doc_id) for doc_id in allowed_doc_ids}

    select_payload = {
        "question": _question_payload(question),
        "allowed_doc_ids": allowed_doc_ids,
        "document_structures": structures,
    }
    page_selection_raw, usage_raw, raw_select = llm.complete_json("select_pages", question.qid, select_payload)
    usage = TokenUsage.from_mapping(usage_raw)
    model_calls = [_model_call("select_pages", getattr(llm, "model_name", ""), usage, raw_select)]

    selections = _parse_page_selections(page_selection_raw, guard)
    if not selections:
        selections = [PageSelection(doc_id, "1-2", "fallback: model returned no valid page selections") for doc_id in allowed_doc_ids]

    pages: list[dict[str, Any]] = []
    for selection in selections:
        for page in index.get_pages(selection.doc_id, selection.pages):
            page_record = dict(page)
            page_record["doc_id"] = selection.doc_id
            pages.append(page_record)

    answer_payload = {
        "question": _question_payload(question),
        "allowed_doc_ids": allowed_doc_ids,
        "page_selections": [selection.__dict__ for selection in selections],
        "evidence_pages": pages,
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

    try:
        answer = normalize_answer(str(answer_raw.get("answer", "")), question.answer_format)
    except ValueError:
        repair_payload = {**answer_payload, "invalid_response": answer_raw}
        repaired_raw, repair_usage_raw, raw_repair = llm.complete_json("repair_answer", question.qid, repair_payload)
        repair_usage = TokenUsage.from_mapping(repair_usage_raw)
        usage += repair_usage
        model_calls.append(_model_call("repair_answer", getattr(llm, "model_name", ""), repair_usage, raw_repair))
        answer_raw = repaired_raw
        raw_answer = raw_repair
        answer = normalize_answer(str(repaired_raw.get("answer", "")), question.answer_format)

    evidence = {
        "question": _question_payload(question),
        "page_selections": selections,
        "pages": pages,
        "option_judgements": answer_raw.get("option_judgements", {}),
        "evidence_refs": answer_raw.get("evidence_refs", []),
        "calculation": answer_raw.get("calculation", ""),
        "confidence": answer_raw.get("confidence", ""),
    }
    return AnswerResult(
        qid=question.qid,
        answer=answer,
        usage=usage,
        evidence=evidence,
        raw_response={"select_pages": page_selection_raw, "answer": answer_raw, "raw": raw_answer},
        model_calls=model_calls,
    )


class OpenAICompatibleLLM:
    model_name: str

    def __init__(self, config: AppConfig, *, model_name: str | None = None, base_url: str | None = None):
        self.model_name = model_name or config.model_name
        self.client = OpenAI(api_key=config.api_key(), base_url=base_url or config.base_url)

    def complete_json(self, stage: str, qid: str, payload: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
        messages = [
            {"role": "system", "content": _system_prompt(stage)},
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


def _parse_page_selections(raw: dict[str, Any], guard: RetrievalGuard) -> list[PageSelection]:
    selections: list[PageSelection] = []
    for item in raw.get("selections", []):
        doc_id = str(item.get("doc_id", ""))
        pages = str(item.get("pages", "")).strip()
        if not doc_id or not pages:
            continue
        guard.validate_doc_ids([doc_id])
        selections.append(PageSelection(doc_id=doc_id, pages=pages, reason=str(item.get("reason", ""))))
    return selections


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


def _system_prompt(stage: str) -> str:
    if stage == "select_pages":
        return (
            "你是金融保险长文档问答检索规划器。只能使用 payload.allowed_doc_ids 中列出的文档。"
            "根据题干、选项和 PageIndex structure，选择最少但足够的页码范围。"
            "返回 JSON：{\"selections\":[{\"doc_id\":\"1\",\"pages\":\"5-7\",\"reason\":\"...\"}]}。"
        )
    if stage == "repair_answer":
        return (
            "你是答案格式修复器。不要改变证据判断，只把答案修复为合法格式：mcq/tf 一个大写字母，multi 多个大写字母升序无分隔。"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{},\"evidence_refs\":[],\"calculation\":\"\",\"confidence\":\"\"}。"
        )
    return (
        "你是金融保险长文本问答 Agent。只能依据 payload.evidence_pages 的证据回答，不得使用题外文档或常识补全。"
        "逐项判断 A/B/C/D，必要时展示简短计算。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":\"...\"},\"evidence_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],"
        "\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )

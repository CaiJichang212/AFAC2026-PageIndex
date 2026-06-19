from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from .config import AppConfig
from .domains import iter_domain_doc_ids


@dataclass(frozen=True)
class Question:
    qid: str
    domain: str
    split: str
    question: str
    options: dict[str, str]
    answer_format: str
    type: str
    doc_ids: list[str]

    @classmethod
    def from_mapping(cls, item: dict[str, Any]) -> "Question":
        return cls(
            qid=str(item["qid"]),
            domain=str(item["domain"]),
            split=str(item["split"]),
            question=str(item["question"]),
            options={str(k): str(v) for k, v in item["options"].items()},
            answer_format=str(item["answer_format"]),
            type=str(item.get("type", "")),
            doc_ids=[str(doc_id) for doc_id in item.get("doc_ids", [])],
        )


def load_questions(config: AppConfig) -> list[Question]:
    raw = json.loads(config.questions_path.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError(f"Question file must contain a list: {config.questions_path}")

    allowed_doc_ids = set(iter_domain_doc_ids(config))
    questions: list[Question] = []
    for item in raw:
        question = Question.from_mapping(item)
        if question.domain != config.domain or question.split != config.split:
            continue
        if question.answer_format not in {"mcq", "multi", "tf"}:
            raise ValueError(
                f"{question.qid}: unsupported answer_format {question.answer_format!r}"
            )
        if not question.doc_ids:
            raise ValueError(
                f"{question.qid}: missing doc_ids for {config.domain} {config.split}-list question"
            )
        unknown = set(question.doc_ids) - allowed_doc_ids
        if unknown:
            raise ValueError(
                f"{question.qid}: doc_ids outside {config.domain} corpus: {sorted(unknown)}"
            )
        questions.append(question)

    return questions


def load_insurance_questions(config: AppConfig) -> list[Question]:
    if config.domain != "insurance":
        raise ValueError(
            f"load_insurance_questions requires insurance config, got domain={config.domain!r}"
        )
    return load_questions(config)

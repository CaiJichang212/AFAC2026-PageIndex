from __future__ import annotations

import csv
import json
import time
from dataclasses import asdict, is_dataclass
from pathlib import Path
from typing import Any

from .agent import AnswerResult, TokenUsage


class AuditWriter:
    def __init__(self, run_dir: Path):
        self.run_dir = Path(run_dir)
        self.run_dir.mkdir(parents=True, exist_ok=True)
        self.results: list[AnswerResult] = []

    def write_meta(self, meta: dict[str, Any]) -> None:
        (self.run_dir / "run_meta.json").write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def record_result(self, result: AnswerResult) -> None:
        self.results.append(result)
        self._append_jsonl(
            "evidence.jsonl",
            {
                "qid": result.qid,
                "answer": result.answer,
                "usage": result.usage.asdict(),
                "evidence": result.evidence,
                "raw_response": result.raw_response,
            },
        )

    def record_usage(self, qid: str, stage: str, model: str, usage: dict[str, Any] | TokenUsage) -> None:
        usage_payload = usage.asdict() if isinstance(usage, TokenUsage) else usage
        self._append_jsonl("usage.jsonl", {"qid": qid, "stage": stage, "model": model, "usage": usage_payload})

    def record_error(self, qid: str, stage: str, error: str) -> None:
        self._append_jsonl("errors.jsonl", {"qid": qid, "stage": stage, "error": error, "ts": time.time()})

    def record_timing(self, qid: str, stage: str, seconds: float) -> None:
        self._append_jsonl("timings.jsonl", {"qid": qid, "stage": stage, "seconds": seconds})

    def write_answer_csv(self) -> None:
        totals = TokenUsage()
        for result in self.results:
            totals += result.usage

        answer_path = self.run_dir / "answer.csv"
        with answer_path.open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["qid", "answer", "prompt_tokens", "completion_tokens", "total_tokens"])
            writer.writeheader()
            writer.writerow({"qid": "summary", "answer": "", **totals.asdict()})
            for result in self.results:
                writer.writerow({"qid": result.qid, "answer": result.answer, **result.usage.asdict()})

    def _append_jsonl(self, filename: str, payload: dict[str, Any]) -> None:
        with (self.run_dir / filename).open("a", encoding="utf-8") as f:
            f.write(json.dumps(_jsonable(payload), ensure_ascii=False) + "\n")


def _jsonable(value: Any) -> Any:
    if is_dataclass(value):
        return asdict(value)
    if isinstance(value, Path):
        return str(value)
    if isinstance(value, dict):
        return {str(k): _jsonable(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_jsonable(item) for item in value]
    if isinstance(value, tuple):
        return [_jsonable(item) for item in value]
    return value

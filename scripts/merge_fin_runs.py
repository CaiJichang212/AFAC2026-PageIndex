"""Merge two partial fin run answer.csv files into a single 20-题 answer.csv."""

from __future__ import annotations

import csv
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

PART1 = REPO / "data/processed_data/task4_financial_reports/runs/fin_a_pipeline_v2_final_20260624"
PART2 = REPO / "data/processed_data/task4_financial_reports/runs/fin_a_pipeline_v2_final_continue_20260624"
OUT = REPO / "data/processed_data/task4_financial_reports/runs/fin_a_pipeline_v2_final_merged_20260624"


def _read_rows(run_dir: Path) -> tuple[dict[str, dict], dict[str, int]]:
    csv_path = run_dir / "answer.csv"
    rows: dict[str, dict] = {}
    totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    if not csv_path.exists():
        # part1 might miss answer.csv; reconstruct from evidence.jsonl
        return rows, totals
    with csv_path.open(encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            qid = (row.get("qid") or "").strip()
            if not qid or qid == "summary":
                continue
            rows[qid] = row
    return rows, totals


def _from_evidence(run_dir: Path) -> dict[str, dict]:
    import json
    rows: dict[str, dict] = {}
    ev = run_dir / "evidence.jsonl"
    if not ev.exists():
        return rows
    with ev.open(encoding="utf-8") as f:
        for line in f:
            obj = json.loads(line)
            qid = obj["qid"]
            usage = obj.get("usage", {})
            rows[qid] = {
                "qid": qid,
                "answer": obj.get("answer", ""),
                "prompt_tokens": str(usage.get("prompt_tokens", 0)),
                "completion_tokens": str(usage.get("completion_tokens", 0)),
                "total_tokens": str(usage.get("total_tokens", 0)),
            }
    return rows


def main() -> None:
    rows1, _ = _read_rows(PART1)
    if not rows1:
        rows1 = _from_evidence(PART1)
    rows2, _ = _read_rows(PART2)
    if not rows2:
        rows2 = _from_evidence(PART2)

    merged = {**rows1, **rows2}
    OUT.mkdir(parents=True, exist_ok=True)

    totals = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    for row in merged.values():
        for k in totals:
            totals[k] += int(row.get(k) or 0)

    out_csv = OUT / "answer.csv"
    with out_csv.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f, fieldnames=["qid", "answer", "prompt_tokens", "completion_tokens", "total_tokens"]
        )
        writer.writeheader()
        writer.writerow({"qid": "summary", "answer": "", **{k: totals[k] for k in totals}})
        for qid in sorted(merged):
            writer.writerow(merged[qid])
    print(f"merged {len(merged)} qids → {out_csv}")


if __name__ == "__main__":
    main()

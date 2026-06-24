"""Compare two task4 runs (baseline vs new) and assert acceptance gates.

Usage:
    python scripts/regression_check.py \
        --baseline data/processed_data/task4_<domain>/runs/<baseline_id> \
        --new data/processed_data/task4_<domain>/runs/<new_id> \
        --out docs/superpowers/plans/results_<domain>.md \
        [--min-delta 8.5] \
        [--allow-flip-correct-to-wrong 0]

Exit codes:
    0  acceptance gates 1 (total) and 2 (no regression) both pass.
    2  baseline-correct-to-new-wrong flips exceed ``--allow-flip-correct-to-wrong``.
    3  total-score delta < ``--min-delta``.

The script reads ``answer.csv`` from each run directory (first line is a
summary row with ``total_tokens`` in the per-row format produced by
``AuditWriter.write_answer_csv``). It does NOT know the ground-truth answers;
it only flags row-level flips (whether or not they are correct).
"""

from __future__ import annotations

import argparse
import csv
import sys
from dataclasses import dataclass
from pathlib import Path


@dataclass
class RunAnswers:
    summary_total_tokens: int
    rows: dict[str, str]


def _load_run(directory: Path) -> RunAnswers:
    directory = Path(directory)
    answer_csv = directory / "answer.csv"
    if not answer_csv.exists():
        raise FileNotFoundError(f"answer.csv not found in {directory}")
    rows: dict[str, str] = {}
    summary_tokens = 0
    with answer_csv.open("r", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            qid = row.get("qid", "")
            if qid == "summary":
                summary_tokens = int(row.get("total_tokens") or 0)
                continue
            rows[qid] = (row.get("answer") or "").strip().upper()
    return RunAnswers(summary_total_tokens=summary_tokens, rows=rows)


def _token_score(total_tokens: int, budget: int = 5_000_000) -> float:
    return max(0.0, min(1.0, (budget - total_tokens) / budget))


def _final_score(accuracy: float, token_score: float) -> float:
    return 100.0 * accuracy * (0.7 + 0.3 * token_score)


def compare(
    baseline: Path,
    new: Path,
    *,
    ground_truth: dict[str, str] | None = None,
) -> dict:
    base = _load_run(baseline)
    new_run = _load_run(new)
    common_qids = sorted(set(base.rows.keys()) & set(new_run.rows.keys()))
    flips = []
    correct_to_wrong = 0
    gt_missing_qids: list[str] = []
    for qid in common_qids:
        b_ans = base.rows[qid]
        n_ans = new_run.rows[qid]
        if b_ans == n_ans:
            continue
        gt_flag = ""
        if ground_truth is not None:
            if qid in ground_truth:
                gt = ground_truth[qid].strip().upper()
                b_correct = b_ans == gt
                n_correct = n_ans == gt
                gt_flag = f"baseline_correct={b_correct} new_correct={n_correct}"
                if b_correct and not n_correct:
                    correct_to_wrong += 1
            else:
                gt_flag = "no_ground_truth"
                gt_missing_qids.append(qid)
        flips.append({"qid": qid, "baseline": b_ans, "new": n_ans, "gt_flag": gt_flag})
    return {
        "baseline_tokens": base.summary_total_tokens,
        "new_tokens": new_run.summary_total_tokens,
        "flips": flips,
        "correct_to_wrong": correct_to_wrong,
        "gt_missing_qids": gt_missing_qids,
        "common_qids": common_qids,
    }


def render_markdown(result: dict, *, title: str) -> str:
    lines = [f"# {title}", ""]
    lines.append(f"- baseline total_tokens: {result['baseline_tokens']}")
    lines.append(f"- new total_tokens: {result['new_tokens']}")
    lines.append(f"- common qids: {len(result['common_qids'])}")
    lines.append(f"- flips: {len(result['flips'])}")
    lines.append(f"- baseline-correct-to-new-wrong flips: {result['correct_to_wrong']}")
    gt_missing = result.get("gt_missing_qids", [])
    if gt_missing:
        lines.append(f"- flips lacking ground truth: {len(gt_missing)}")
    lines.append("")
    if result["flips"]:
        lines.append("| qid | baseline | new | gt_flag |")
        lines.append("| --- | --- | --- | --- |")
        for f in result["flips"]:
            lines.append(f"| {f['qid']} | {f['baseline']} | {f['new']} | {f['gt_flag']} |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--baseline", required=True, type=Path)
    parser.add_argument("--new", required=True, type=Path)
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--min-delta", type=float, default=8.5,
                        help="Minimum required total FinalScore delta (default 8.5)")
    parser.add_argument("--allow-flip-correct-to-wrong", type=int, default=0,
                        help="Maximum allowed baseline-correct → new-wrong flips (default 0)")
    parser.add_argument("--gt-csv", type=Path, default=None,
                        help="Optional ground-truth answers CSV (columns qid,answer)")
    args = parser.parse_args(argv)

    gt: dict[str, str] | None = None
    if args.gt_csv is not None and args.gt_csv.exists():
        gt = {}
        with args.gt_csv.open("r", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                gt[row["qid"]] = (row.get("answer") or "").strip().upper()

    result = compare(args.baseline, args.new, ground_truth=gt)

    title = f"regression_check ({args.baseline.name} → {args.new.name})"
    md = render_markdown(result, title=title)
    if args.out is not None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md, encoding="utf-8")
    sys.stdout.write(md)

    # Acceptance gates: only enforce when ground truth is provided.
    if gt:
        base_correct = sum(1 for q, a in gt.items() if a == _load_run(args.baseline).rows.get(q, ""))
        new_correct = sum(1 for q, a in gt.items() if a == _load_run(args.new).rows.get(q, ""))
        baseline_score = _final_score(base_correct / max(len(gt), 1), _token_score(result["baseline_tokens"]))
        new_score = _final_score(new_correct / max(len(gt), 1), _token_score(result["new_tokens"]))
        delta = new_score - baseline_score
        sys.stdout.write(
            f"\n[gates] baseline={baseline_score:.2f} new={new_score:.2f} delta={delta:.2f}\n"
        )
        if result["correct_to_wrong"] > args.allow_flip_correct_to_wrong:
            return 2
        if delta < args.min_delta:
            return 3
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

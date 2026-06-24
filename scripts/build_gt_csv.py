"""Build data/processed_data/错误判断/gt_a.csv from baseline answers + diagnosis overrides.

Strategy:
- Pull every qid + answer from the 5 baseline ``answer-500w-*.csv`` files (这 100 题视为
  "基线已答对"的 ground truth 起点).
- Overlay the high-risk qids whose 建议答案 differs (from the 2026-06-24 diagnosis
  reports). When a diagnosis answer disagrees with the baseline, the diagnosis wins.
- Skip diagnosis entries that the report itself marks 不确定 / 持平.

The output is consumed by ``scripts/regression_check.py --gt-csv``.
"""

from __future__ import annotations

import csv
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

BASELINE_CSVS = [
    REPO / "data/processed_data/task4_financial_contracts/runs/fc_a_full_ark_20260623/answer-500w-7.0.csv",
    REPO / "data/processed_data/task4_financial_reports/runs/fin_a_full_ark_20260623_parallel/answer-500w-11.9.csv",
    REPO / "data/processed_data/task4_insurance/runs/insurance_a_full_ark_20260623_parallel/answer-500w-11.2.csv",
    REPO / "data/processed_data/task4_regulatory/runs/reg_a_full_ark_20260623/answer-500w-7.7.csv",
    REPO / "data/processed_data/task4_research/runs/res_a_full_ark_20260623/answer-500w-7.7.csv",
]

# 来自 5 份诊断报告的"建议答案"列。仅录入 confidence 较高的覆盖项。
DIAGNOSIS_OVERRIDES: dict[str, str] = {
    # financial_contracts
    "fc_a_015": "B",     # mcq, 原 A → 数值条款 B
    "fc_a_016": "AC",    # multi, 原 C
    "fc_a_010": "A",     # tf, 原 B
    "fc_a_013": "A",     # tf, 原 B
    "fc_a_004": "AB",    # multi, 原 ABC (D 越界)
    "fc_a_008": "B",     # mcq, 原 D → 150% 公式
    # financial_reports
    "fin_a_007": "ABD",  # multi, 原 AD
    "fin_a_002": "ABD",  # multi, 原 A
    "fin_a_019": "AB",   # multi, 原 A
    # insurance
    "ins_a_019": "ABCD", # multi, 原 ACD
    # regulatory
    "reg_a_017": "AB",   # multi, 原 B
    "reg_a_012": "ABD",  # multi, 原 ABCD
    "reg_a_009": "ABD",  # multi, 原 AB
    "reg_a_002": "ABC",  # multi, 原 AB
    "reg_a_005": "ABC",  # multi, 原 AC
    "reg_a_007": "ACD",  # multi, 原 AC
    "reg_a_001": "ACD",  # multi, 原 CD
    # research
    "res_a_011": "ABC",  # multi, 原 BC
    "res_a_016": "ACD",  # multi, 原 CD
    "res_a_017": "ABD",  # multi, 原 AB
}


def main() -> None:
    out_path = REPO / "data/processed_data/错误判断/gt_a.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    answers: dict[str, str] = {}
    for csv_path in BASELINE_CSVS:
        with csv_path.open(encoding="utf-8") as f:
            reader = csv.DictReader(f)
            for row in reader:
                qid = (row.get("qid") or "").strip()
                if not qid or qid == "summary":
                    continue
                answers[qid] = (row.get("answer") or "").strip().upper()

    # Apply diagnosis overrides.
    for qid, expected in DIAGNOSIS_OVERRIDES.items():
        answers[qid] = expected.upper()

    with out_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["qid", "answer"])
        for qid in sorted(answers):
            writer.writerow([qid, answers[qid]])

    print(f"wrote {len(answers)} rows to {out_path}")


if __name__ == "__main__":
    main()

"""Tests for scripts/regression_check.py (three exit-code branches + markdown)."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path


def _load_module():
    repo_root = Path(__file__).resolve().parents[2]
    path = repo_root / "scripts" / "regression_check.py"
    spec = importlib.util.spec_from_file_location("regression_check", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules["regression_check"] = module
    spec.loader.exec_module(module)  # type: ignore[union-attr]
    return module


_rc = _load_module()


def _write_answer_csv(directory: Path, *, total_tokens: int, rows: list[tuple[str, str]]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "answer.csv"
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["qid", "answer", "prompt_tokens", "completion_tokens", "total_tokens"])
        writer.writeheader()
        writer.writerow({"qid": "summary", "answer": "", "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": total_tokens})
        for qid, ans in rows:
            writer.writerow({"qid": qid, "answer": ans, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0})


def _write_gt(path: Path, rows: list[tuple[str, str]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["qid", "answer"])
        writer.writeheader()
        for qid, ans in rows:
            writer.writerow({"qid": qid, "answer": ans})


def test_compare_detects_flips_without_gt(tmp_path: Path):
    baseline = tmp_path / "base"
    newrun = tmp_path / "new"
    _write_answer_csv(baseline, total_tokens=5_000_000,
                      rows=[("q1", "A"), ("q2", "B"), ("q3", "AB")])
    _write_answer_csv(newrun, total_tokens=5_000_000,
                      rows=[("q1", "A"), ("q2", "C"), ("q3", "AB")])
    result = _rc.compare(baseline, newrun)
    assert {f["qid"] for f in result["flips"]} == {"q2"}


def test_gates_pass_when_delta_meets_threshold(tmp_path: Path, monkeypatch):
    baseline = tmp_path / "base"
    newrun = tmp_path / "new"
    gt = tmp_path / "gt.csv"
    rows_base = [(f"q{i}", "A") for i in range(10)]  # baseline 全错
    rows_new = [(f"q{i}", "B") for i in range(10)]   # new 全对
    _write_answer_csv(baseline, total_tokens=5_000_000, rows=rows_base)
    _write_answer_csv(newrun, total_tokens=5_000_000, rows=rows_new)
    _write_gt(gt, [(f"q{i}", "B") for i in range(10)])
    argv = [
        "--baseline", str(baseline),
        "--new", str(newrun),
        "--gt-csv", str(gt),
        "--min-delta", "8.5",
    ]
    exit_code = _rc.main(argv)
    assert exit_code == 0


def test_gates_block_when_correct_flips_to_wrong(tmp_path: Path):
    baseline = tmp_path / "base"
    newrun = tmp_path / "new"
    gt = tmp_path / "gt.csv"
    # baseline 全对，new 把其中一个翻成错的
    rows_base = [(f"q{i}", "A") for i in range(5)]
    rows_new = [(f"q{i}", "A") for i in range(5)]
    rows_new[0] = ("q0", "B")
    _write_answer_csv(baseline, total_tokens=5_000_000, rows=rows_base)
    _write_answer_csv(newrun, total_tokens=5_000_000, rows=rows_new)
    _write_gt(gt, [(f"q{i}", "A") for i in range(5)])
    exit_code = _rc.main([
        "--baseline", str(baseline),
        "--new", str(newrun),
        "--gt-csv", str(gt),
        "--allow-flip-correct-to-wrong", "0",
        "--min-delta", "0",
    ])
    assert exit_code == 2


def test_gates_block_when_delta_below_threshold(tmp_path: Path):
    baseline = tmp_path / "base"
    newrun = tmp_path / "new"
    gt = tmp_path / "gt.csv"
    # baseline 与 new 同样准确（无翻转），但 delta=0 < 8.5
    rows = [(f"q{i}", "A") for i in range(10)]
    _write_answer_csv(baseline, total_tokens=5_000_000, rows=rows)
    _write_answer_csv(newrun, total_tokens=5_000_000, rows=rows)
    _write_gt(gt, [(f"q{i}", "A") for i in range(10)])
    exit_code = _rc.main([
        "--baseline", str(baseline),
        "--new", str(newrun),
        "--gt-csv", str(gt),
        "--min-delta", "8.5",
        "--allow-flip-correct-to-wrong", "0",
    ])
    assert exit_code == 3

"""评估重建后标题目录层级质量（客观指标）。

对比:
  - 源 md:  data/public_dataset_upload/md/financial_contracts/textNN.md
  - 重建:  data/public_dataset_upload/md/financial_contracts_rebuilt_outline/textNN_rebuilt_outline.md

指标:
  1) 覆盖率: 源 md 的 ATX 标题数 vs 重建大纲的标题数（应 1:1）
  2) 行号一致性: 重建大纲 <!-- Lxx --> 注释中的行号能否在源 md 对应位置找到
  3) 层级跳跃: 相邻标题级别差 > 1 视为跳级（如 L2→L4）
  4) 编号连续性: 一、二、 / 1、2、 / （一）（二） 序号是否连续
  5) 重复标题: 同名标题出现次数（声明类可合理重复）
  6) 层级分布: 1~6 级各多少条
"""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

SRC_DIR = Path("data/public_dataset_upload/md/financial_contracts")
BUILT_DIR = Path("data/public_dataset_upload/md/financial_contracts_rebuilt_outline")
OUT_DIR = Path("data/processed_data/pageindex-md/质量审核")

ATX_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*(?:<!--\s*L(\d+)\s*-->)?\s*$")
SRC_ATX_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")


def parse_src_headings(md_text: str) -> list[dict]:
    out: list[dict] = []
    for i, line in enumerate(md_text.split("\n"), 1):
        m = SRC_ATX_RE.match(line.strip())
        if m:
            out.append({"level": len(m.group(1)), "title": m.group(2).strip(), "line": i})
    return out


def parse_built_outline(outline_text: str) -> list[dict]:
    out: list[dict] = []
    for line in outline_text.split("\n"):
        m = ATX_RE.match(line.rstrip())
        if not m:
            continue
        ln = int(m.group(3)) if m.group(3) else None
        out.append({
            "level": len(m.group(1)),
            "title": m.group(2).strip(),
            "src_line": ln,
        })
    return out


# 中文数字转 int（支持一到九十九）
CN_NUM = {c: i for i, c in enumerate("零一二三四五六七八九", 0)}
CN_NUM.update({"十": 10, "百": 100})


def cn_to_int(s: str) -> int | None:
    """把 '一' '十二' '二十' '二十三' 转 int；失败返回 None。"""
    if not s:
        return None
    total = 0
    section = 0
    for ch in s:
        v = CN_NUM.get(ch)
        if v is None:
            return None
        if v >= 10:
            section = (section or 1) * v
            if v == 100:
                total += section
                section = 0
        else:
            section += v
    return total + section


NUM_PREFIX_PATTERNS = [
    ("cn_dash", re.compile(r"^([一二三四五六七八九十]+)、")),
    ("cn_paren", re.compile(r"^[（(]([一二三四五六七八九十]+)[)）]")),
    ("digit_dash", re.compile(r"^(\d+)[、.．]")),
    ("digit_paren", re.compile(r"^[（(](\d+)[)）]")),
    ("digit_rparen", re.compile(r"^(\d+)[)）]")),
]


def extract_seq(title: str) -> tuple[str, int | None]:
    """返回 (类型, 序号)。无编号返回 ('none', None)。"""
    for tag, pat in NUM_PREFIX_PATTERNS:
        m = pat.match(title)
        if m:
            raw = m.group(1)
            if tag.startswith("cn"):
                return tag, cn_to_int(raw)
            return tag, int(raw)
    return "none", None


def check_seq_continuity(outline: list[dict]) -> list[dict]:
    """按 (层级+类型) 分组，检查同组内序号是否从 1 连续递增。"""
    issues: list[dict] = []
    last: dict[tuple[str, int], int] = {}
    for idx, h in enumerate(outline):
        tag, num = extract_seq(h["title"])
        if num is None:
            continue
        key = (tag, h["level"])
        prev = last.get(key)
        if prev is None:
            if num != 1:
                issues.append({"i": idx, "title": h["title"], "level": h["level"],
                               "kind": "seq_not_start_at_1", "got": num})
        else:
            if num != prev + 1:
                issues.append({"i": idx, "title": h["title"], "level": h["level"],
                               "kind": "seq_gap", "expected": prev + 1, "got": num,
                               "prev_line": outline[idx - 1]["title"] if idx > 0 else None})
        last[key] = num
    return issues


def check_level_jump(outline: list[dict]) -> list[dict]:
    """相邻标题级别差 > 1 视为跳级。"""
    issues: list[dict] = []
    for i in range(1, len(outline)):
        diff = outline[i]["level"] - outline[i - 1]["level"]
        if diff > 1:
            issues.append({
                "i": i, "level": outline[i]["level"],
                "prev_level": outline[i - 1]["level"],
                "title": outline[i]["title"],
                "prev_title": outline[i - 1]["title"],
                "jump": diff,
            })
    return issues


def check_line_coverage(src_headings: list[dict], outline: list[dict]) -> dict:
    """重建大纲每个标题的 src_line 是否能在源 md 找到对应 ATX 标题。"""
    src_lines = {h["line"] for h in src_headings}
    src_line_title = {h["line"]: h["title"] for h in src_headings}
    matched = 0
    title_mismatch = 0
    missing = 0
    samples: list[dict] = []
    for h in outline:
        ln = h["src_line"]
        if ln is None:
            missing += 1
            continue
        if ln in src_lines:
            if src_line_title[ln].strip() == h["title"].strip():
                matched += 1
            else:
                title_mismatch += 1
                if len(samples) < 8:
                    samples.append({"src_line": ln, "outline_title": h["title"],
                                    "src_title": src_line_title[ln]})
        else:
            missing += 1
            if len(samples) < 8:
                samples.append({"src_line": ln, "outline_title": h["title"], "src_title": None})
    total = len(outline)
    return {
        "total_built": total,
        "matched": matched,
        "title_mismatch": title_mismatch,
        "missing_line": missing,
        "match_rate": round(matched / total, 4) if total else 0,
        "samples": samples,
    }


def check_duplicates(outline: list[dict]) -> list[dict]:
    """统计重复 >=3 次的标题（声明类合理重复）。"""
    cnt = Counter(h["title"] for h in outline)
    return [{"title": t, "count": c} for t, c in cnt.items() if c >= 3]


def evaluate_one(src_path: Path, built_path: Path) -> dict:
    src = parse_src_headings(src_path.read_text(encoding="utf-8"))
    outline = parse_built_outline(built_path.read_text(encoding="utf-8"))

    level_dist = dict(sorted(Counter(h["level"] for h in outline).items()))
    coverage = check_line_coverage(src, outline)
    jumps = check_level_jump(outline)
    seq_issues = check_seq_continuity(outline)
    dups = check_duplicates(outline)

    return {
        "file": src_path.name,
        "src_heading_count": len(src),
        "built_heading_count": len(outline),
        "count_match": len(src) == len(outline),
        "level_distribution": level_dist,
        "coverage": coverage,
        "level_jump_count": len(jumps),
        "level_jump_samples": jumps[:10],
        "seq_issue_count": len(seq_issues),
        "seq_issue_samples": seq_issues[:10],
        "duplicate_titles": dups,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="评估重建标题目录的客观指标")
    parser.add_argument("--src-dir", type=Path, default=SRC_DIR)
    parser.add_argument("--built-dir", type=Path, default=BUILT_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()

    md_files = sorted(args.src_dir.glob("*.md"))
    results = []
    for src in md_files:
        built = args.built_dir / f"{src.stem}_rebuilt_outline.md"
        if not built.exists():
            print(f"[跳过] 未找到重建文件: {built}")
            continue
        r = evaluate_one(src, built)
        results.append(r)
        print(f"{r['file']:>10}  源={r['src_heading_count']:>4}  建={r['built_heading_count']:>4}  "
              f"匹配={r['coverage']['match_rate']:.2%}  跳级={r['level_jump_count']:>3}  "
              f"序号问题={r['seq_issue_count']:>3}  分布={r['level_distribution']}")

    out_dir = args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / "rebuilt_outline_objective_metrics.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n客观指标已保存: {out_path}")


if __name__ == "__main__":
    main()

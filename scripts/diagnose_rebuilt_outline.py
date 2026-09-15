"""专项诊断重建大纲的连贯性 / 缺失 / 错乱 / 表格当标题 四类问题。

检测维度:
  1) 跳级(jump): 相邻标题级别差 > 1，且不是"第X节"这类合法顶层回归
  2) 缺失锚点(missing_anchor): L5「1、」直接挂在 L3 下（缺 L4「（一）」），
     或 L6「（1）」直接挂在 L3 下（缺 L4/L5）
  3) 序号错位(seq_clash): 同一父级下「（1）」与「1）」混用导致同级冲突
  4) 表格当标题(table_as_heading): 标题文本含「表」「情况表」「明细表」
     且在源文档下一行是 <table> 标签
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

SRC_DIR = Path("data/public_dataset_upload/md/financial_contracts")
BUILT_DIR = Path("data/public_dataset_upload/md/financial_contracts_rebuilt_outline")
OUT_DIR = Path("data/processed_data/pageindex-md/质量审核")

ATX_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*(?:<!--\s*L(\d+)\s*-->)?\s*$")

TABLE_TITLE_RE = re.compile(r"(情况表|明细表|汇总表|一览表|对比表|统计表)$")
SECTION_RE = re.compile(r"^第[一二三四五六七八九十百零]+[节]\s*.+$")


def parse_outline(text: str) -> list[dict]:
    out = []
    for line in text.split("\n"):
        m = ATX_RE.match(line.rstrip())
        if not m:
            continue
        out.append({
            "level": len(m.group(1)),
            "title": m.group(2).strip(),
            "src_line": int(m.group(3)) if m.group(3) else None,
        })
    return out


def read_src_lines(src_path: Path) -> list[str]:
    return src_path.read_text(encoding="utf-8").split("\n")


def detect_jumps(outline: list[dict]) -> list[dict]:
    """检测跳级。排除"第X节"回归 L2 这种合法情况。"""
    issues = []
    for i in range(1, len(outline)):
        cur, prev = outline[i], outline[i - 1]
        diff = cur["level"] - prev["level"]
        if diff > 1:
            # 合法：当前是"第X节"(L2) 且前面是深层标题（章节切换）
            if cur["level"] == 2 and SECTION_RE.match(cur["title"]):
                continue
            issues.append({
                "kind": "jump",
                "i": i,
                "prev_title": prev["title"],
                "prev_level": prev["level"],
                "cur_title": cur["title"],
                "cur_level": cur["level"],
                "diff": diff,
                "src_line": cur["src_line"],
            })
    return issues


def detect_missing_anchor(outline: list[dict]) -> list[dict]:
    """检测 L5「1、」直接挂 L3（缺L4），或 L6「（1）」直接挂 L3/L4。"""
    issues = []
    for i in range(1, len(outline)):
        cur, prev = outline[i], outline[i - 1]
        # L5「1、」紧跟 L3「一、」→ 缺 L4「（一）」
        if cur["level"] == 5 and prev["level"] == 3:
            if re.match(r"^\d+[、.．]", cur["title"]) and not SECTION_RE.match(prev["title"]):
                issues.append({
                    "kind": "missing_L4_anchor",
                    "i": i,
                    "parent": prev["title"],
                    "orphan": cur["title"],
                    "src_line": cur["src_line"],
                })
        # L6「（1）」紧跟 L4「（一）」→ 缺 L5「1、」（轻度，记录）
        if cur["level"] == 6 and prev["level"] == 4:
            if re.match(r"^[（(]\d+[)）]", cur["title"]):
                issues.append({
                    "kind": "missing_L5_anchor",
                    "i": i,
                    "parent": prev["title"],
                    "orphan": cur["title"],
                    "src_line": cur["src_line"],
                })
    return issues


def detect_seq_clash(outline: list[dict]) -> list[dict]:
    """检测「（1）」与「1）」在同一区域混用导致语义错位。"""
    issues = []
    for i in range(1, len(outline)):
        cur, prev = outline[i], outline[i - 1]
        # 都是 L6，但一个是「（1）」一个是「1）」→ 同级冲突
        if cur["level"] == 6 and prev["level"] == 6:
            prev_is_paren_digit = bool(re.match(r"^[（(]\d+[)）]", prev["title"]))
            cur_is_rparen_digit = bool(re.match(r"^\d+[)）]", cur["title"]))
            if prev_is_paren_digit and cur_is_rparen_digit:
                issues.append({
                    "kind": "seq_clash_paren_vs_rparen",
                    "i": i,
                    "prev": prev["title"],
                    "cur": cur["title"],
                    "src_line": cur["src_line"],
                })
    return issues


def detect_table_as_heading(outline: list[dict], src_lines: list[str]) -> list[dict]:
    """检测表格被当作标题：标题含'表'且源文档下一行是 <table>。"""
    issues = []
    for h in outline:
        title = h["title"]
        if not TABLE_TITLE_RE.search(title) and "表" not in title[-6:]:
            continue
        ln = h["src_line"]
        if ln is None:
            continue
        # 检查源文档该行之后 1~3 行内是否有 <table>
        nearby = "\n".join(src_lines[ln:ln + 3]) if ln < len(src_lines) else ""
        if "<table" in nearby.lower():
            issues.append({
                "kind": "table_as_heading",
                "title": title,
                "src_line": ln,
                "level": h["level"],
            })
    return issues


def diagnose_one(built_path: Path, src_path: Path) -> dict:
    outline = parse_outline(built_path.read_text(encoding="utf-8"))
    src_lines = read_src_lines(src_path)
    return {
        "file": src_path.name,
        "total_headings": len(outline),
        "jumps": detect_jumps(outline),
        "missing_anchors": detect_missing_anchor(outline),
        "seq_clashes": detect_seq_clash(outline),
        "table_as_headings": detect_table_as_heading(outline, src_lines),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="专项诊断重建大纲问题")
    parser.add_argument("--src-dir", type=Path, default=SRC_DIR)
    parser.add_argument("--built-dir", type=Path, default=BUILT_DIR)
    parser.add_argument("--out-dir", type=Path, default=OUT_DIR)
    args = parser.parse_args()

    md_files = sorted(args.src_dir.glob("*.md"))
    results = []
    for src in md_files:
        built = args.built_dir / f"{src.stem}_rebuilt_outline.md"
        if not built.exists():
            continue
        r = diagnose_one(built, src)
        results.append(r)
        print(f"{r['file']:>10}  跳级={len(r['jumps']):>3}  "
              f"缺锚点={len(r['missing_anchors']):>3}  "
              f"序号冲突={len(r['seq_clashes']):>3}  "
              f"表格当标题={len(r['table_as_headings']):>3}")

    # 汇总
    agg = {"jumps": 0, "missing_anchors": 0, "seq_clashes": 0, "table_as_headings": 0}
    for r in results:
        agg["jumps"] += len(r["jumps"])
        agg["missing_anchors"] += len(r["missing_anchors"])
        agg["seq_clashes"] += len(r["seq_clashes"])
        agg["table_as_headings"] += len(r["table_as_headings"])
    print("-" * 60)
    print(f"合计: {agg}")

    args.out_dir.mkdir(parents=True, exist_ok=True)
    out_path = args.out_dir / "rebuilt_outline_diagnosis.json"
    out_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"诊断详情: {out_path}")


if __name__ == "__main__":
    main()

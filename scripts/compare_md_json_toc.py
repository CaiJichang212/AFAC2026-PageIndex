"""对比 Markdown 标题目录与结构化树索引（structure.json）的标题层次差异。

用法:
    python scripts/compare_md_json_toc.py [--md MD] [--json JSON] [--out OUT]

默认对比 financial_contracts/text01 两个对应文件，输出差异报告到 stdout。
"""

from __future__ import annotations

import argparse
import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable

DEFAULT_MD = Path("data/public_dataset_upload/md/financial_contracts/text01.md")
DEFAULT_JSON = Path("data/processed_data/pageindex-md/financial_contracts/text01_structure.json")


@dataclass
class Heading:
    level: int
    title: str
    line_num: int
    path: list[str] = field(default_factory=list)

    def display(self) -> str:
        indent = "  " * (self.level - 1)
        return f"{indent}L{self.level} [{self.line_num:>4}] {self.title}"


def extract_md_headings(md_text: str) -> list[Heading]:
    """提取 Markdown 中所有 ATX 标题（# ~ ######），跳过代码块。"""
    headings: list[Heading] = []
    in_code = False
    atx_re = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
    for idx, line in enumerate(md_text.split("\n")):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = atx_re.match(stripped)
        if not m:
            continue
        hashes, title = m.group(1), m.group(2)
        headings.append(Heading(level=len(hashes), title=title.strip(), line_num=idx + 1))
    return headings


def attach_md_path(headings: Iterable[Heading]) -> list[Heading]:
    """根据 level 计算每个 Markdown 标题的层级路径（祖先标题）。"""
    result: list[Heading] = []
    stack: list[tuple[int, str]] = []
    for h in headings:
        while stack and stack[-1][0] >= h.level:
            stack.pop()
        h.path = [name for _, name in stack]
        stack.append((h.level, h.title))
        result.append(h)
    return result


@dataclass
class StructNode:
    title: str
    line_num: int | None
    depth: int
    node_id: str
    path: list[str]

    def display(self) -> str:
        indent = "  " * self.depth
        ln = self.line_num if self.line_num is not None else -1
        return f"{indent}d{self.depth} [{ln:>4}] {self.title}"


def walk_struct_tree(nodes: list[dict], depth: int = 0, path: list[str] | None = None) -> list[StructNode]:
    """递归遍历 structure.json 的 structure 树，输出带深度的节点列表。"""
    if path is None:
        path = []
    flat: list[StructNode] = []
    for node in nodes:
        title = (node.get("title") or "").strip()
        line_num = node.get("line_num")
        node_id = node.get("node_id", "")
        cur_path = path + [title]
        flat.append(StructNode(title=title, line_num=line_num, depth=depth, node_id=node_id, path=cur_path))
        children = node.get("nodes") or []
        if children:
            flat.extend(walk_struct_tree(children, depth + 1, cur_path))
    return flat


def normalize(s: str) -> str:
    """归一化标题文本以便比较：去空白，便于宽松匹配。"""
    return re.sub(r"[\s\u3000]+", "", s)


def build_line_map_md(headings: list[Heading]) -> dict[int, Heading]:
    return {h.line_num: h for h in headings}


def match_by_line(md_headings: list[Heading], json_nodes: list[StructNode]) -> list[dict]:
    """按 line_num 对齐 md 标题与 json 节点，输出对齐结果。"""
    md_by_line = build_line_map_md(md_headings)
    rows: list[dict] = []
    for jn in json_nodes:
        md = md_by_line.get(jn.line_num) if jn.line_num is not None else None
        if md and normalize(md.title) == normalize(jn.title):
            match_type = "exact"
        elif md:
            match_type = "line_only"
        else:
            match_type = "json_only"
        rows.append({
            "line_num": jn.line_num,
            "md_title": md.title if md else "",
            "json_title": jn.title,
            "md_level": md.level if md else None,
            "json_depth": jn.depth,
            "match": match_type,
            "path": jn.path,
        })
    return rows


def find_md_not_in_json(md_headings: list[Heading], json_nodes: list[StructNode]) -> list[Heading]:
    """Markdown 中存在、但 structure.json 中未出现在同一 line_num 或相同标题的标题。"""
    json_lines = {n.line_num for n in json_nodes if n.line_num is not None}
    json_titles = {normalize(n.title) for n in json_nodes}
    missing: list[Heading] = []
    for h in md_headings:
        if h.line_num not in json_lines and normalize(h.title) not in json_titles:
            missing.append(h)
    return missing


def find_json_not_in_md(md_headings: list[Heading], json_nodes: list[StructNode]) -> list[StructNode]:
    """structure.json 中存在、但 Markdown 中没有同位置/同标题的节点。"""
    md_lines = {h.line_num for h in md_headings}
    md_titles = {normalize(h.title) for h in md_headings}
    extra: list[StructNode] = []
    for n in json_nodes:
        if n.line_num not in md_lines and normalize(n.title) not in md_titles:
            extra.append(n)
    return extra


def render_toc(title: str, lines: list[str]) -> str:
    if not lines:
        return f"\n===== {title} (空) =====\n"
    body = "\n".join(lines)
    return f"\n===== {title} (共 {len(lines)} 条) =====\n{body}\n"


def main() -> None:
    parser = argparse.ArgumentParser(description="对比 Markdown 与 structure.json 标题目录差异")
    parser.add_argument("--md", type=Path, default=DEFAULT_MD)
    parser.add_argument("--json", type=Path, default=DEFAULT_JSON)
    parser.add_argument("--out", type=Path, default=None, help="可选：差异报告输出路径")
    args = parser.parse_args()

    md_text = args.md.read_text(encoding="utf-8")
    data = json.loads(args.json.read_text(encoding="utf-8"))

    md_headings = attach_md_path(extract_md_headings(md_text))
    json_nodes = walk_struct_tree(data.get("structure", []))

    md_only = find_md_not_in_json(md_headings, json_nodes)
    json_only = find_json_not_in_md(md_headings, json_nodes)
    aligned = match_by_line(md_headings, json_nodes)
    mismatched = [r for r in aligned if r["match"] == "line_only"]

    report_lines: list[str] = []
    report_lines.append("# 标题目录对比报告")
    report_lines.append(f"Markdown: {args.md}")
    report_lines.append(f"JSON    : {args.json}")
    report_lines.append(f"Markdown ATX 标题数 : {len(md_headings)}")
    report_lines.append(f"structure.json 节点数: {len(json_nodes)}")

    report_lines.append(render_toc("一、Markdown 标题目录", [h.display() for h in md_headings]))
    report_lines.append(render_toc("二、structure.json 结构化目录", [n.display() for n in json_nodes]))
    report_lines.append(render_toc("三、Markdown 有但 JSON 缺失的标题", [h.display() for h in md_only]))
    report_lines.append(render_toc("四、JSON 有但 Markdown 缺失的节点（含细分叶子节点）", [n.display() for n in json_only]))
    report_lines.append(render_toc(
        "五、同 line_num 但标题文本不一致",
        [f"[{r['line_num']:>4}] md={r['md_title']!r} | json={r['json_title']!r}" for r in mismatched],
    ))

    md_levels: dict[int, int] = {}
    for h in md_headings:
        md_levels[h.level] = md_levels.get(h.level, 0) + 1
    json_depths: dict[int, int] = {}
    for n in json_nodes:
        json_depths[n.depth] = json_depths.get(n.depth, 0) + 1
    report_lines.append(render_toc(
        "六、层级分布统计",
        [
            f"Markdown level 分布: {dict(sorted(md_levels.items()))}",
            f"JSON depth 分布   : {dict(sorted(json_depths.items()))}",
        ],
    ))

    report = "\n".join(report_lines)
    print(report)

    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(report, encoding="utf-8")
        print(f"\n报告已写入: {args.out}")


if __name__ == "__main__":
    main()

"""根据中文金融合同编号规则，重建 Markdown 标题的多级层次目录。

背景:
    PDF 转 Markdown 时通常会把所有节标题压成 ## (level 2)，
    导致原文中 "第一节 / 一、 / （一） / 1、 / （1） / 1)" 这种
    6 级嵌套结构全部塌缩成同级，目录层次信息丢失。

本脚本通过识别中文编号前缀模式，把扁平的 ## 列表重新映射到
合理的 1~6 级层次，并输出:
    1) 层次目录树 (带缩进)
    2) Markdown 大纲 (## / ### / ... 重建后的级别)
    3) 层级分布统计

用法:
    python scripts/rebuild_md_toc_hierarchy.py \
        [--md MD] [--out-dir OUT_DIR]
"""

from __future__ import annotations

import argparse
import argparse
import re
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_MD = Path("data/public_dataset_upload/md/financial_contracts/text01.md")
DEFAULT_OUT_DIR = Path("data/processed_data/pageindex-md/质量审核")

DEFAULT_MD_DIR = Path("data/public_dataset_upload/md/financial_contracts")
DEFAULT_BUILT_OUT_DIR = Path("data/public_dataset_upload/md/financial_contracts_rebuilt_outline")


@dataclass
class Heading:
    raw_level: int
    title: str
    line_num: int
    infer_level: int = 0
    children: list["Heading"] = field(default_factory=list)


# 各级标题的正则与默认级别。顺序敏感：先匹配更具体/更长的模式。
# 级别约定（金融合同常见嵌套）:
#   L1  封面/文档标题            例: 广东省广晟控股集团有限公司
#   L2  第X节 / 章               例: 第一节 风险提示及说明 / 第一章 总则
#   L3  一、二、三、             例: 一、发行人基本财务情况
#   L4  （一）（二）             例: （一）财务风险
#   L5  1、 2、                  例: 1、发行人盈利能力...
#   L6  （1）（2） 或 1) 2)       例: （1）深圳市中金岭南...
LEVEL_PATTERNS: list[tuple[int, re.Pattern[str]]] = [
    # L2: 第X节/章（主链路）
    (2, re.compile(r"^第[一二三四五六七八九十百零]+[节章节]\s*.+$")),
    # L3: 一、二、
    (3, re.compile(r"^[一二三四五六七八九十]+、\s*.+$")),
    # L4: （一）（二）
    (4, re.compile(r"^[（(][一二三四五六七八九十]+[)）]\s*.+$")),
    # L5: 1、 2、
    (5, re.compile(r"^\d+[、.．]\s*.+$")),
    # L6: （1）（2） 或 1) 2)
    (6, re.compile(r"^[（(]\d+[)）]\s*.+$")),
    # 「1）2）」纯右括号：比「（1）」更深一层（动态定级，用 None 占位避免与 L6 冲突）
    # 见 NONSTANDARD_SEQ_PATTERNS
]

# P0: 非标准次级序号 —— 需动态定级（父节点+1），用 None 占位
# 顺序：先匹配更具体的模式
NONSTANDARD_SEQ_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"^[①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮]\s*.+$"),          # 圆圈数字
    re.compile(r"^[ⅠⅡⅢⅣⅤⅥⅦⅧⅨⅩ][、.．]?\s*.+$"),         # 罗马数字大写
    re.compile(r"^\d+[)）]\s*.+$"),                              # 1）2）纯右括号（比（1）深）
    re.compile(r"^[A-Z][、.．]\s*.+$"),                        # A、 B、
    re.compile(r"^[a-z][、.．]\s*.+$"),                        # a、 b、
]

# P1: 顶层模块白名单（无数字编号但应作为 L2）
TOP_MODULE_WHITELIST = {
    "重大事项提示", "重大风险提示", "声明", "目录", "释义",
    "发行人声明", "主承销商声明", "中介机构声明",
    "交易对方声明", "证券服务机构声明", "上市公司声明",
    "投资者保护机制", "资信状况", "增信情况",
}

# P1: 嵌入式子文档锚点 —— 进入这些区域后，内部"第X章/条"降级
SUBDOC_ANCHORS = (
    "债券持有人会议规则", "债券受托管理协议", "公司章程",
    "募集说明书", "债券受托管理协议",
)
# 子文档内部：第X章 → 父级+2，第X条 → 父级+3

# P2: 正文噪声特征（不应作为标题）
BODY_TEXT_KEYWORDS = ("如下：", "是指：", "签字：", "签名：", "盖章：", "如下:", "是指:")
NOISE_PREFIXES = ("图表：", "图表:", "鉴于：", "鉴于:")

# 表格标题特征：标题以「表」结尾/含「情况表」等，且源文档下一行是 <table>
TABLE_TITLE_RE = re.compile(r"(情况表|明细表|汇总表|一览表|对比表|统计表|表)$")
TABLE_TITLE_CONTAINS = ("情况表", "明细表", "汇总表", "一览表", "对比表", "统计表")

# 特殊顶层标题（封面页/文档名等），保持 L1
TOP_TITLE_KEYWORDS = (
    "募集说明书", "声明", "重大事项提示", "目录", "释义",
)


def extract_md_headings(md_text: str) -> list[Heading]:
    """提取所有 ATX 标题（# ~ ######），跳过代码块。表格标题(后接<table>)标记为 raw_level=-1。"""
    lines = md_text.split("\n")
    headings: list[Heading] = []
    in_code = False
    atx_re = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
    for idx, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = atx_re.match(stripped)
        if not m:
            continue
        title = m.group(2).strip()
        raw_level = len(m.group(1))
        # 表格标题识别：标题含「表」且后 1~3 行内出现 <table>
        if _is_table_title(title, lines, idx):
            raw_level = -1  # 标记为表格标题，后续过滤
        headings.append(Heading(raw_level=raw_level, title=title, line_num=idx + 1))
    return headings


def _is_table_title(title: str, lines: list[str], idx: int) -> bool:
    """判断标题是否为表格标题（标题含'表'且后续 1~5 行是 <table>）。"""
    if not (TABLE_TITLE_RE.search(title) or any(k in title for k in TABLE_TITLE_CONTAINS)):
        return False
    nearby = "\n".join(lines[idx + 1:idx + 6])
    return "<table" in nearby.lower()


def is_body_text(title: str) -> bool:
    """P2: 判断是否为正文噪声（不应进入大纲）。"""
    t = title.strip()
    # 非结构化行（图表:/鉴于: 等）
    for p in NOISE_PREFIXES:
        if t.startswith(p):
            return True
    # 正文引导句（冒号/句号结尾 + 关键词）
    if any(kw in t for kw in BODY_TEXT_KEYWORDS):
        return True
    # 公式行（含 = 且无序号开头）
    if "=" in t and not re.match(r"^(第[一二三四五六七八九十]+|[一二三四五六七八九十]+、|\d+、|（[一二三四五六七八九十]+）)", t):
        return True
    return False


def base_level(h: Heading) -> int | None:
    """返回标题的基础级别；None 表示需动态定级（非标准序号）。"""
    title = h.title.strip()
    # 表格标题（raw_level=-1）→ 过滤
    if h.raw_level == -1:
        return -1
    # 原始 # 保持 L1
    if h.raw_level == 1:
        return 1
    # P2: 正文噪声 —— 跳过（不进入大纲），用 -1 标记
    if is_body_text(title):
        return -1
    # 按主链路编号模式匹配
    for lvl, pat in LEVEL_PATTERNS:
        if pat.match(title):
            return lvl
    # P0: 非标准序号 —— 动态定级
    for pat in NONSTANDARD_SEQ_PATTERNS:
        if pat.match(title):
            return None
    # P1: 顶层模块白名单
    if title in TOP_MODULE_WHITELIST or any(title.startswith(k) for k in TOP_MODULE_WHITELIST):
        return 2
    # 其余 ## 视作 L3（节内小标题）
    return 3


def infer_levels(headings: list[Heading]) -> list[Heading]:
    """两阶段定级：先打基础级别，再处理动态项（非标准序号/子文档边界）。"""
    # 阶段1：基础级别（排除动态项）
    for h in headings:
        h.infer_level = base_level(h)
    # P2: 过滤噪声（infer_level == -1 的标题从列表移除）
    kept = [h for h in headings if h.infer_level != -1]

    # 阶段2a：P1 子文档边界 —— 锚点后的"第X章/条"降级
    subdoc_depth: int | None = None          # None=不在子文档内
    subdoc_parent_level: int = 0             # 子文档锚点自身的级别
    for h in kept:
        title = h.title.strip()
        # 进入子文档（标题文本含锚点词且本身是 ## 级别标题）
        if subdoc_depth is None and any(a in title for a in SUBDOC_ANCHORS):
            # 只有当这是节级(L2/L3)标题时才认为是子文档入口
            if h.infer_level in (2, 3):
                subdoc_depth = 0
                subdoc_parent_level = h.infer_level
                continue
        # 在子文档内
        if subdoc_depth is not None:
            # 遇到下一个同级或更高级别的"第X节"（主文档章节）→ 退出子文档
            if re.match(r"^第[一二三四五六七八九十百零]+节\s*.+$", title) and h.infer_level == 2:
                subdoc_depth = None
                continue
            # 子文档内的"第X章" → 父级+2
            if re.match(r"^第[一二三四五六七八九十百零]+章\s*.+$", title):
                h.infer_level = min(subdoc_parent_level + 2, 6)
                continue
            # 子文档内的"第X条" → 父级+3
            if re.match(r"^第[一二三四五六七八九十百零]+条\s*.+$", title):
                h.infer_level = min(subdoc_parent_level + 3, 6)
                continue

    # 阶段2b：P0 非标准序号动态定级 —— 取前一个已定级标题的级别+1
    prev_level = 2
    for h in kept:
        if h.infer_level is None:
            h.infer_level = min(prev_level + 1, 6)
        else:
            prev_level = h.infer_level

    return kept


def assign_levels(headings: list[Heading]) -> list[Heading]:
    return infer_levels(headings)


def build_tree(headings: list[Heading]) -> list[Heading]:
    """按 infer_level 构建父子树。返回根列表（每棵树为一个 L1/顶层节点）。"""
    roots: list[Heading] = []
    stack: list[Heading] = []
    for h in headings:
        while stack and stack[-1].infer_level >= h.infer_level:
            stack.pop()
        if not stack:
            roots.append(h)
        else:
            stack[-1].children.append(h)
        stack.append(h)
    return roots


def render_tree(roots: list[Heading]) -> list[str]:
    lines: list[str] = []

    def walk(node: Heading, depth: int):
        indent = "  " * depth
        lines.append(f"{indent}L{node.infer_level} [{node.line_num:>4}] {node.title}")
        for c in node.children:
            walk(c, depth + 1)

    for r in roots:
        walk(r, 0)
    return lines


def render_markdown_outline(roots: list[Heading]) -> list[str]:
    """把推断后的级别重新写成 markdown ATX 大纲。"""
    lines: list[str] = []

    def walk(node: Heading):
        hashes = "#" * max(1, min(node.infer_level, 6))
        lines.append(f"{hashes} {node.title}  <!-- L{node.line_num} -->")
        for c in node.children:
            walk(c)

    for r in roots:
        walk(r)
    return lines


def level_distribution(headings: list[Heading]) -> dict[int, int]:
    dist: dict[int, int] = {}
    for h in headings:
        dist[h.infer_level] = dist.get(h.infer_level, 0) + 1
    return dict(sorted(dist.items()))


def raw_level_distribution(headings: list[Heading]) -> dict[int, int]:
    dist: dict[int, int] = {}
    for h in headings:
        dist[h.raw_level] = dist.get(h.raw_level, 0) + 1
    return dict(sorted(dist.items()))


def process_one(md_path: Path, toc_out_dir: Path, outline_out_dir: Path) -> dict:
    """处理单个 markdown 文件，返回统计信息。"""
    md_text = md_path.read_text(encoding="utf-8")
    headings = assign_levels(extract_md_headings(md_text))
    roots = build_tree(headings)
    stem = md_path.stem

    toc_out_dir.mkdir(parents=True, exist_ok=True)
    outline_out_dir.mkdir(parents=True, exist_ok=True)

    # 1) 层次目录树 -> 质量审核目录
    toc_path = toc_out_dir / f"{stem}_rebuilt_toc.txt"
    toc_lines = [
        f"# 重建后的标题层次目录 - {md_path.name}",
        f"原标题数: {len(headings)}",
        f"原始层级分布(raw #): {raw_level_distribution(headings)}",
        f"重建层级分布(inferred): {level_distribution(headings)}",
        "",
    ] + render_tree(roots)
    toc_path.write_text("\n".join(toc_lines), encoding="utf-8")

    # 2) 重建后的 Markdown 大纲 -> 重建目录
    md_outline_path = outline_out_dir / f"{stem}_rebuilt_outline.md"
    md_outline_path.write_text("\n".join(render_markdown_outline(roots)) + "\n", encoding="utf-8")

    return {
        "file": md_path.name,
        "headings": len(headings),
        "raw_dist": raw_level_distribution(headings),
        "inferred_dist": level_distribution(headings),
        "outline": str(md_outline_path),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="重建 Markdown 标题的多级层次目录（支持单文件/批量目录）")
    parser.add_argument("--md", type=Path, default=None, help="单个 markdown 文件")
    parser.add_argument("--md-dir", type=Path, default=None, help="markdown 文件所在目录（批量模式）")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="层次目录树 .txt 输出目录")
    parser.add_argument("--built-out-dir", type=Path, default=DEFAULT_BUILT_OUT_DIR, help="重建大纲 .md 输出目录")
    args = parser.parse_args()

    if args.md is None and args.md_dir is None:
        args.md_dir = DEFAULT_MD_DIR

    if args.md is not None:
        stat = process_one(args.md, args.out_dir, args.built_out_dir)
        print(f"[单文件] {stat['file']}")
        print(f"  原始标题数: {stat['headings']}")
        print(f"  原始层级分布: {stat['raw_dist']}")
        print(f"  重建层级分布: {stat['inferred_dist']}")
        print(f"  重建大纲 -> {stat['outline']}")
        return

    # 批量模式
    md_files = sorted((args.md_dir).glob("*.md"))
    if not md_files:
        print(f"目录下未找到 .md 文件: {args.md_dir}")
        return

    print(f"批量处理目录: {args.md_dir}（共 {len(md_files)} 个 md 文件）")
    print(f"  重建大纲输出到: {args.built_out_dir}")
    print(f"  层次目录树输出到: {args.out_dir}")
    print("-" * 70)
    stats = []
    for md_file in md_files:
        stat = process_one(md_file, args.out_dir, args.built_out_dir)
        stats.append(stat)
        print(f"{stat['file']:>12}  原始标题={stat['headings']:>4}  "
              f"原始分布={stat['raw_dist']}  重建分布={stat['inferred_dist']}")

    print("-" * 70)
    agg_raw: dict[int, int] = {}
    agg_inferred: dict[int, int] = {}
    total_headings = 0
    for s in stats:
        total_headings += s["headings"]
        for k, v in s["raw_dist"].items():
            agg_raw[k] = agg_raw.get(k, 0) + v
        for k, v in s["inferred_dist"].items():
            agg_inferred[k] = agg_inferred.get(k, 0) + v
    print(f"合计 {len(stats)} 个文件，标题总数 {total_headings}")
    print(f"原始层级分布(raw #): {dict(sorted(agg_raw.items()))}")
    print(f"重建层级分布(inferred): {dict(sorted(agg_inferred.items()))}")


if __name__ == "__main__":
    main()

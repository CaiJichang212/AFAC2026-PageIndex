"""把 research Markdown 数据集转换为 PageIndex 风格的结构化索引树。

纯规则实现，不调用 LLM。详见
docs/superpowers/plans/2026-06-25-pageidex-md-research.md。
"""

from __future__ import annotations

import argparse
import copy
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

RESEARCH_KEYWORD_WHITELIST: set[str] = {
    "银行 IT", "光模块", "光通信", "信创", "数字人民币", "银保渠道",
    "市场规模", "复合增速", "净利率", "ROE", "CAGR", "RFID", "ICT", "Token", "CPO",
}

STOP_PHRASES: set[str] = {"正确的是", "以下说法", "关于", "判断以下陈述", "符合文档内容"}


@dataclass
class Heading:
    """标题节点，供后续 extract_research_headings 使用。"""
    title: str
    line_num: int
    level: int
    source: str


def load_question_keywords(questions_path: Path) -> set[str]:
    """从赛题 JSON 中提取关键词。

    提取规则：
    - 年份：\\d{4} 年、\\d{4}-\\d{4} 年、\\d{4}Q\\d
    - 数值：\\d+[.,]?\\d*\\s*(亿?美元|亿?元|%|倍)
    - 英文技术术语：AI、CAGR、ICT、RFID、ROE、Token、CPO（大小写不敏感，保留原样）
    - 白名单中出现在文本中的词
    - 过滤 STOP_PHRASES
    """
    keywords: set[str] = set()
    try:
        data = json.loads(questions_path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"错误：找不到赛题文件 {questions_path}")
        return keywords
    except json.JSONDecodeError as e:
        print(f"错误：赛题文件 JSON 解析失败：{e}")
        return keywords
    if isinstance(data, dict):
        data = [data]

    # 收集所有文本
    all_text = ""
    for item in data:
        if not isinstance(item, dict):
            continue
        all_text += str(item.get("question", "")) + " "
        options = item.get("options") or {}
        if isinstance(options, dict):
            all_text += " ".join(str(v) for v in options.values()) + " "

    # 1. 年份
    for m in re.finditer(r"\d{4} 年", all_text):
        keywords.add(m.group())
    for m in re.finditer(r"\d{4}-\d{4} 年", all_text):
        keywords.add(m.group())
    for m in re.finditer(r"\d{4}Q\d", all_text):
        keywords.add(m.group())

    # 2. 数值
    for m in re.finditer(r"\d+[.,]?\d*\s*(亿?美元|亿?元|%|倍)", all_text):
        keywords.add(m.group().strip())

    # 3. 英文技术术语（大小写不敏感，保留原样）
    eng_terms = {"AI", "CAGR", "ICT", "RFID", "ROE", "Token", "CPO"}
    for term in eng_terms:
        if re.search(re.escape(term), all_text, re.IGNORECASE):
            # 保留原样：从原文中提取实际出现的形态
            for m in re.finditer(re.escape(term), all_text, re.IGNORECASE):
                keywords.add(m.group())

    # 4. 白名单中出现在文本中的词
    for kw in RESEARCH_KEYWORD_WHITELIST:
        if kw in all_text:
            keywords.add(kw)

    # 5. 过滤 STOP_PHRASES
    keywords -= STOP_PHRASES

    return keywords


def preprocess_markdown(text: str) -> list[str]:
    """行保留式预处理：去图片、去 sup/sub 标签、规整空白、处理 HTML 表格。

    返回与 text.split('\\n') 等长的行列表，只做行内替换不删行。
    """
    lines = text.split("\n")
    out: list[str] = []
    for line in lines:
        # 图片引用
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        # sup/sub 标签
        line = re.sub(r"</?sup[^>]*>", "", line)
        line = re.sub(r"</?sub[^>]*>", "", line)
        # HTML 实体
        line = html.unescape(line)
        # 全角空格
        line = line.replace("\u3000", " ")
        # 连续空白
        line = re.sub(r"[ \t]+", " ", line)
        line = line.strip()
        # HTML 表格处理
        if "<table>" in line:
            # 检查是否为封面区表格（含姓名/电话/邮箱/登记编号等字段）
            if re.search(r"(姓名|电话|邮箱|登记编号)", line):
                out.append("")
                continue
            # 正文表格：提取 td 文本
            cells = re.findall(r"<td[^>]*>(.*?)</td>", line)
            clean_cells = []
            for c in cells:
                c = re.sub(r"<[^>]+>", "", c)
                c = c.strip()
                if c:
                    clean_cells.append(c)
            out.append(" ".join(clean_cells))
            continue
        out.append(line)
    return out


# 跳过标题集合（归一化后匹配）
_SKIP_TITLES: set[str] = {
    "目录", "内容目录", "图表目录",
    "相关报告", "股票信息", "股价走势", "作者", "证券研究报告",
    "免责声明", "法律声明", "分析师声明", "分析师承诺", "重要声明", "证券投资咨询业务的说明",
}

# 正文高价值标题（保留为节点）
_KEEP_TITLES: set[str] = {"投资要点", "本报告导读", "风险提示"}


def _normalize_title(title: str) -> str:
    """去首尾空白、去末尾中文/英文冒号、去前导 bullet 字符。"""
    title = title.strip()
    title = re.sub(r"^[⚫•●▪➢➤→▸▹►▪‣⁃⋆★☆]\s*", "", title)
    title = re.sub(r"[:：]\s*$", "", title)
    return title


def _infer_level(title: str, atx_level: int, seen_root: bool) -> int:
    """根据标题文本编号推断层级。"""
    # 第一个有效一级标题
    if not seen_root and atx_level == 1:
        return 1

    # 无编号的保留标题
    norm = _normalize_title(title)
    if norm in _KEEP_TITLES:
        return 2

    # 编号标题
    # 1.1.1 ... → level 4
    if re.match(r"^\d+\.\d+\.\d+", title):
        return 4
    # 1.1 ... → level 3
    if re.match(r"^\d+\.\d+", title):
        return 3
    # 1. ... / 1、... → level 2
    if re.match(r"^\d+[.、]", title):
        return 2
    # 一、... / 二、... → level 2
    if re.match(r"^[一二三四五六七八九十]+[、]", title):
        return 2

    # 无编号普通标题
    if atx_level == 1:
        return 1
    return min(atx_level, 2)


def extract_research_headings(lines: list[str]) -> tuple[list[Heading], dict]:
    """识别 research 标题，过滤目录/声明/封面噪声，返回 heading 列表与 meta。"""
    headings: list[Heading] = []
    in_code = False
    in_directory = False
    legal_terminated = False
    seen_root = False

    skipped_sections = {"directory": 0, "figure_directory": 0, "legal": 0, "cover_meta": 0}
    skip_line_nums: set[int] = set()

    atx_re = re.compile(r"^(#{1,6})\s+(.+)$")

    for idx, raw in enumerate(lines):
        line_num = idx + 1
        stripped = raw.strip()
        if not stripped:
            continue

        # 代码块
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue

        # 合规声明终止
        if legal_terminated:
            skip_line_nums.add(line_num)
            continue

        # ATX 标题
        m = atx_re.match(stripped)
        if m:
            hashes = len(m.group(1))
            title = m.group(2).strip()
            norm = _normalize_title(title)

            # 跳过标题（子串匹配，以处理 PDF 转换产生的乱码标题）
            matched_skip = next((s for s in _SKIP_TITLES if s in norm), None)
            if matched_skip:
                skip_line_nums.add(line_num)
                if matched_skip in ("目录", "内容目录", "图表目录"):
                    in_directory = True
                    skipped_sections["directory"] += 1
                elif matched_skip in ("免责声明", "法律声明", "分析师声明", "分析师承诺", "重要声明", "证券投资咨询业务的说明"):
                    legal_terminated = True
                    skipped_sections["legal"] += 1
                elif matched_skip in ("相关报告", "股票信息", "股价走势", "作者", "证券研究报告"):
                    skipped_sections["cover_meta"] += 1
                continue

            # 目录块内
            if in_directory:
                # 遇到有效正文标题退出目录块
                if norm in _KEEP_TITLES or re.match(r"^(\d+[.、]|[一二三四五六七八九十]+[、])", title):
                    in_directory = False
                else:
                    skip_line_nums.add(line_num)
                    continue

            level = _infer_level(title, hashes, seen_root)
            if level == 1:
                seen_root = True
            headings.append(Heading(norm, line_num, level, "atx"))
            continue

        # 非标题行
        if in_directory:
            skip_line_nums.add(line_num)
            continue

    meta = {
        "skipped_sections": skipped_sections,
        "skip_line_nums": skip_line_nums,
    }
    return headings, meta


def extract_node_text(nodes: list[Heading], lines: list[str], skip_line_nums: set[int] | None = None) -> list[dict]:
    """按 heading line_num 切分文本，跳过 skip_line_nums 行。"""
    if not nodes:
        return []
    if skip_line_nums is None:
        skip_line_nums = set()

    result: list[dict] = []
    n = len(nodes)
    for i, h in enumerate(nodes):
        start = h.line_num - 1
        end = nodes[i + 1].line_num if i + 1 < n else len(lines)
        # 收集区间文本，跳过 skip_line_nums 行
        text_parts: list[str] = []
        for line_idx in range(start, end):
            if (line_idx + 1) not in skip_line_nums:
                text_parts.append(lines[line_idx])
        text = "\n".join(text_parts).strip()
        result.append({
            "title": h.title,
            "line_num": h.line_num,
            "level": h.level,
            "source": h.source,
            "text": text,
        })
    return result


def build_tree(nodes: list[dict], doc_id: str) -> list[dict]:
    """栈式建树。空输入回退单根。连续 level 1 根标题合并。"""
    if not nodes:
        return [{"title": doc_id, "line_num": 1, "level": 1, "source": "fallback", "text": ""}]

    roots: list[dict] = []
    stack: list[dict] = []

    for node in nodes:
        level = node["level"]
        while stack and stack[-1]["level"] >= level:
            stack.pop()

        tree_node = {
            "title": node["title"],
            "line_num": node["line_num"],
            "level": level,
            "source": node.get("source", "atx"),
            "text": node["text"],
            "nodes": [],
        }

        if not stack:
            # 根标题合并：连续 level 1 且第二个紧邻文档开头
            if level == 1 and roots and roots[-1]["level"] == 1:
                prev = roots[-1]
                # 把第二个根标题行和文本合并到第一个根的 text
                prev["text"] = (prev["text"] + "\n" + tree_node["text"]).strip()
                # 保持 stack 指向合并后的根，使后续子标题正确挂载
                stack = [prev]
                continue
            roots.append(tree_node)
            stack = [tree_node]
        else:
            stack[-1]["nodes"].append(tree_node)
            stack.append(tree_node)

    return roots


def write_node_ids(structure: list[dict]) -> None:
    """DFS 先序写入 node_id（从 0000 起），原地改写；移除空 nodes。"""
    counter = 0

    def _dfs(node: dict) -> None:
        nonlocal counter
        node["node_id"] = str(counter).zfill(4)
        counter += 1
        children = node.get("nodes", [])
        for child in children:
            _dfs(child)
        if "nodes" in node and not node["nodes"]:
            del node["nodes"]

    for root in structure:
        _dfs(root)


def _collect_text(node: dict) -> str:
    """递归收集节点标题和文本，用于描述与统计。"""
    parts = [node.get("title", ""), node.get("text", "")]
    for c in node.get("nodes", []):
        parts.append(_collect_text(c))
    return " ".join(parts)


def _strip_internal(node: dict) -> None:
    """移除内部字段 level、source、skip_reason。"""
    node.pop("level", None)
    node.pop("source", None)
    node.pop("skip_reason", None)
    for c in node.get("nodes", []):
        _strip_internal(c)


def _summarize_tree(structure: list[dict], keywords: set[str]) -> None:
    """递归为树中每个节点生成摘要。"""
    def _walk(node: dict) -> None:
        summarize_node(node, keywords)
        for c in node.get("nodes", []):
            _walk(c)
    for root in structure:
        _walk(root)


def summarize_node(node: dict, keywords: set[str]) -> None:
    """叶子写 summary（≤300 字符）；非叶子写 prefix_summary（≤400 字符）。"""
    children = node.get("nodes")
    text = node.get("text", "")
    title = node.get("title", "")

    if children:
        # 非叶子：前导文本 + 子节点标题概览 + 命中关键词
        prefix = text.strip()[:200]
        child_titles = "、".join(c.get("title", "") for c in children[:5])
        hits = [kw for kw in keywords if kw in text or any(kw in c.get("title", "") for c in children)]
        parts = []
        if prefix:
            parts.append(prefix)
        parts.append("子节点：" + child_titles)
        if hits:
            parts.append("关键词：" + "、".join(hits))
        node["prefix_summary"] = " | ".join(parts)[:400]
    else:
        # 叶子：标题 + 命中关键词 + 关键句
        sentences = [s.strip() for s in re.split(r"[。；！？\n]", text) if s.strip()]
        # 优先选择含关键词的句子
        key_sentences = [s for s in sentences if any(kw in s for kw in keywords)]
        if not key_sentences:
            key_sentences = sentences[:2]
        hits = [kw for kw in keywords if kw in text]
        parts = [title]
        if hits:
            parts.append("命中：" + "、".join(hits))
        parts.extend(key_sentences[:3])
        summary = " ".join(p for p in parts if p).strip()
        if len(summary) > 300:
            summary = summary[:297] + "…"
        node["summary"] = summary
        if "nodes" in node:
            del node["nodes"]


def build_doc_description(doc_name: str, structure: list[dict], keywords: set[str]) -> str:
    """生成文档描述：<产品名>，包含<责任>…等内容。≤120 字符。"""
    if not structure:
        return doc_name

    root_title = ""
    for n in structure:
        if n.get("level") == 1:
            root_title = n.get("title", "")
            break
    if not root_title and structure:
        root_title = structure[0].get("title", doc_name)

    all_text = " ".join(_collect_text(n) for n in structure)
    hits = [kw for kw in keywords if kw in all_text]
    if not hits:
        return root_title[:120] if len(root_title) <= 120 else root_title[:117] + "…"

    resp = "、".join(hits[:6])
    desc = f"{root_title}，包含{resp}等内容。"

    if len(desc) > 120:
        desc = desc[:117] + "…"
    return desc


def _count_nodes(structure: list[dict]) -> int:
    """递归计算树中节点总数。"""
    def _c(node: dict) -> int:
        return 1 + sum(_c(c) for c in node.get("nodes", []))
    return sum(_c(root) for root in structure)


def _tally_coverage(
    structure: list[dict],
    doc_id: str,
    keywords: set[str],
    coverage: dict[str, dict],
) -> None:
    """统计关键词在文档中的覆盖情况。"""
    def _walk(node: dict) -> None:
        blob = " ".join([
            node.get("title", ""),
            node.get("text", ""),
            node.get("summary", ""),
            node.get("prefix_summary", ""),
        ])
        for kw in keywords:
            if kw in blob:
                coverage[kw]["docs"].add(doc_id)
                coverage[kw]["node_count"] += 1
        for c in node.get("nodes", []):
            _walk(c)
    for root in structure:
        _walk(root)


def _quality_warnings(doc_id: str, structure: list[dict], skipped_sections: dict) -> list[str]:
    """检查质量警告。"""
    warnings: list[str] = []
    if not structure:
        warnings.append(f"{doc_id}: 无有效结构节点")
        return warnings
    node_count = _count_nodes(structure)
    if node_count < 2:
        warnings.append(f"{doc_id}: 节点数过少 ({node_count})")
    # 检查目录/声明标题是否残留（子串匹配）
    bad_titles = {"内容目录", "图表目录", "免责声明", "法律声明", "分析师声明"}
    def _walk(node: dict) -> None:
        if any(t in node.get("title", "") for t in bad_titles):
            warnings.append(f"{doc_id}: 残留跳过标题 '{node['title']}'")
        for c in node.get("nodes", []):
            _walk(c)
    for root in structure:
        _walk(root)
    return warnings


def convert_one(md_path: Path, keywords: set[str], output_dir: Path) -> dict:
    """转换单篇 Markdown 为 <doc_id>_structure.json，返回 manifest 条目。"""
    md_path = Path(md_path)
    doc_id = md_path.stem
    text = md_path.read_text(encoding="utf-8")
    lines = preprocess_markdown(text)
    headings, meta = extract_research_headings(lines)
    flat = extract_node_text(headings, lines, meta["skip_line_nums"])
    structure = build_tree(flat, doc_id)
    write_node_ids(structure)
    _summarize_tree(structure, keywords)

    has_appendix = any(n.get("title", "").startswith("附：") for n in structure)
    doc_description = build_doc_description(doc_id, structure, keywords)

    out_structure = copy.deepcopy(structure)
    for root in out_structure:
        _strip_internal(root)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{doc_id}_structure.json"
    out_path.write_text(
        json.dumps(
            {
                "doc_name": doc_id,
                "line_count": len(lines),
                "doc_description": doc_description,
                "structure": out_structure,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    return {
        "doc_id": doc_id,
        "input_path": str(md_path),
        "output_path": str(out_path),
        "line_count": len(lines),
        "node_count": _count_nodes(structure),
        "root_title": structure[0]["title"] if structure else "",
        "has_appendix": has_appendix,
        "skipped_sections": meta["skipped_sections"],
        "structure": structure,
    }


def convert_all(input_dir: Path, questions_path: Path, output_dir: Path) -> None:
    """批量转换 *.md，写 _manifest.json 与 _stats.json。"""
    keywords = load_question_keywords(questions_path)
    input_dir = Path(input_dir)
    md_files = sorted(
        input_dir.glob("*.md"),
        key=lambda p: int(m.group(1)) if (m := re.search(r"(\d+)$", p.stem)) else 0,
    )

    coverage = {kw: {"docs": set(), "node_count": 0} for kw in keywords}
    documents: list[dict] = []
    output_dir = Path(output_dir)
    for md in md_files:
        entry = convert_one(md, keywords, output_dir)
        _tally_coverage(entry["structure"], entry["doc_id"], keywords, coverage)
        documents.append(entry)

    (output_dir / "_manifest.json").write_text(
        json.dumps({"documents": documents}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    # 收集 quality_warnings
    all_warnings: list[str] = []
    doc_stats: dict[str, dict] = {}
    for entry in documents:
        structure = entry["structure"]
        warnings = _quality_warnings(entry["doc_id"], structure, entry["skipped_sections"])
        all_warnings.extend(warnings)
        doc_stats[entry["doc_id"]] = {
            "node_count": entry["node_count"],
            "root_title": entry["root_title"],
            "heading_count": _count_nodes(structure),
            "skipped_heading_count": sum(entry["skipped_sections"].values()),
        }

    stats = {
        "keyword_coverage": {
            kw: {"docs": sorted(v["docs"]), "node_count": v["node_count"]}
            for kw, v in coverage.items()
        },
        "uncovered": [kw for kw, v in coverage.items() if not v["docs"]],
        "documents": doc_stats,
        "quality_warnings": all_warnings,
    }
    (output_dir / "_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 PageIndex 风格研究报告索引")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--questions", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)
    convert_all(Path(args.input_dir), Path(args.questions), Path(args.output_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

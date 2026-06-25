"""把 insurance Markdown 数据集转换为 PageIndex 风格的结构化索引树。

纯规则实现，不调用 LLM。详见
docs/superpowers/plans/2026-06-25-pageidex-md-insurance.md。
"""

from __future__ import annotations

import argparse
import copy
import json
import re
from dataclasses import dataclass
from pathlib import Path

# 设计 §1 固定高价值关键词
FIXED_KEYWORDS: set[str] = {
    "身故保险金",
    "养老保险金",
    "养老年金",
    "保险责任",
    "责任免除",
    "等待期",
    "免赔额",
    "保险金计算方法",
    "赔付比例",
    "赔偿处理",
    "费用补偿",
    "补偿原则",
    "现金价值",
    "保单贷款",
    "退保",
    "犹豫期",
    "宽限期",
    "效力中止",
    "特定药品",
    "施救费用",
    "伤残",
    "营运交通工具",
    "个人账户价值",
}


def load_question_keywords(questions_path: Path) -> set[str]:
    """返回固定词表 ∪ 赛题文本中出现的固定词表项。

    固定词表为全集；额外从 questions 中确认哪些固定词确实被赛题引用，
    便于后续统计覆盖。结果始终包含完整固定词表。
    """
    keywords = set(FIXED_KEYWORDS)
    questions_path = Path(questions_path)
    if not questions_path.exists():
        return keywords
    data = json.loads(questions_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = [data]
    for item in data:
        if not isinstance(item, dict):
            continue
        text = str(item.get("question", ""))
        options = item.get("options") or {}
        if isinstance(options, dict):
            text += "".join(str(v) for v in options.values())
        for kw in FIXED_KEYWORDS:
            if kw in text:
                keywords.add(kw)
    return keywords


# 裸行可识别的条款/章节名（含固定词表与常见章节标题）
_CLAUSE_NAMES: set[str] = FIXED_KEYWORDS | {
    "释义",
    "我们保什么",
    "我们不保什么",
}

# 目录区标题（归一化去空白后匹配）
_DIRECTORY_TITLES: set[str] = {"条款目录", "阅读指引"}


@dataclass
class Heading:
    """识别出的标题节点。

    table 来源的标题自带 text（取自表格内容单元格）；
    其余来源 text 为 None，由 extract_node_text 按行切分填充。
    """

    title: str
    line_num: int
    level: int
    source: str  # "atx" | "clause_num" | "clause_cn" | "appendix" | "keyword" | "table"
    text: str | None = None


def _clause_level(num: str) -> int:
    """按条款编号段数推断 level：1段→3，2段→4，≥3段→5。"""
    segments = num.rstrip(".").split(".")
    return min(len(segments) + 2, 5)


def _normalize_ws(s: str) -> str:
    return re.sub(r"\s+", "", s)


def extract_insurance_headings(lines: list[str]) -> list[Heading]:
    """单遍扫描识别标题，level 一次性确定。

    - 代码块内不识别。
    - 目录区（"条款目录"/"阅读指引"）内不产出节点，遇到首个非目录 ATX 标题退出。
    - 表格行：编号单元格 + 中文标题单元格 → 产出 table 节点，text 取内容单元格。
    """
    headings: list[Heading] = []
    in_code = False
    in_directory = False
    last_level = 0

    atx_re = re.compile(r"^(#{1,6})\s+(.+)$")
    clause_num_re = re.compile(r"^(\d+(?:\.\d+)+)\s*(.*)$")
    clause_cn_re = re.compile(r"^第[一二三四五六七八九十百]+条\s*(.*)$")
    appendix_re = re.compile(r"^附表\s*\d*")
    tr_re = re.compile(r"<tr>(.*?)</tr>", re.DOTALL)
    td_re = re.compile(r"<td[^>]*>(.*?)</td>", re.DOTALL)

    for idx, raw in enumerate(lines):
        line_num = idx + 1
        stripped = raw.strip()
        if not stripped:
            continue

        # 代码块围栏
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue

        # ATX 标题
        m = atx_re.match(stripped)
        if m:
            hashes = len(m.group(1))
            title = m.group(2).strip()
            level = hashes
            norm = _normalize_ws(title)
            if norm in _DIRECTORY_TITLES:
                in_directory = True
                continue  # 目录标题自身不产出节点
            if in_directory:
                in_directory = False  # 首个非目录 ATX 退出目录区
            headings.append(Heading(title, line_num, level, "atx"))
            last_level = level
            continue

        if in_directory:
            continue

        # 数字条款 1.1 / 2.4.2
        m = clause_num_re.match(stripped)
        if m:
            num = m.group(1)
            headings.append(Heading(stripped, line_num, _clause_level(num), "clause_num"))
            last_level = headings[-1].level
            continue

        # 中文条款 第N条
        m = clause_cn_re.match(stripped)
        if m:
            headings.append(Heading(stripped, line_num, 3, "clause_cn"))
            last_level = 3
            continue

        # 附表
        if appendix_re.match(stripped):
            headings.append(Heading(stripped, line_num, 2, "appendix"))
            last_level = 2
            continue

        # 表格行：编号单元格 + 中文标题
        if "<table>" in stripped:
            for tr in tr_re.findall(stripped):
                cells = [c.strip() for c in td_re.findall(tr)]
                if len(cells) < 2:
                    continue
                num = cells[0]
                title = cells[1]
                if re.match(r"^\d+(?:\.\d+)*\.?$", num) and re.search(r"[\u4e00-\u9fff]", title):
                    body = cells[2] if len(cells) >= 3 else ""
                    headings.append(
                        Heading(f"{num} {title}", line_num, _clause_level(num), "table", text=body)
                    )
            # 表格行后 last_level 取最后一个 table 节点 level
            if headings and headings[-1].source == "table":
                last_level = headings[-1].level
            continue

        # 裸关键词/章节名
        norm = _normalize_ws(stripped)
        if norm in _CLAUSE_NAMES:
            level = (last_level + 1) if last_level else 3
            headings.append(Heading(stripped, line_num, level, "keyword"))
            last_level = level
            continue

    return headings


def extract_node_text(nodes: list[Heading], lines: list[str]) -> list[dict]:
    """按 line_num 区间切分 text；table 节点用自带 text；空列表回退单根。"""
    if not nodes:
        return [
            {
                "title": "正文",
                "line_num": 1,
                "level": 1,
                "source": "root",
                "text": "\n".join(lines),
            }
        ]
    result: list[dict] = []
    n = len(nodes)
    for i, h in enumerate(nodes):
        if h.text is not None:
            text = h.text
        else:
            start = h.line_num - 1
            end = nodes[i + 1].line_num if i + 1 < n else len(lines)
            text = "\n".join(lines[start:end])
        result.append(
            {
                "title": h.title,
                "line_num": h.line_num,
                "level": h.level,
                "source": h.source,
                "text": text,
            }
        )
    return result


def build_tree(nodes: list[dict]) -> list[dict]:
    """栈式建树。

    - 同名 # 一级重复根：合并入既有根，重复标题行从追加内容剔除。
    - 第二个不同 # 一级标题：作为 "附：<原标题>" 的新根。
    """
    roots: list[dict] = []
    stack: list[dict] = []
    for node in nodes:
        level = node["level"]
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        if not stack:
            if level == 1 and roots:
                match = next((r for r in roots if r["title"] == node["title"]), None)
                if match:
                    extra = node["text"]
                    first = extra.split("\n", 1)[0]
                    if first.strip().startswith("#"):
                        extra = extra.split("\n", 1)[1] if "\n" in extra else ""
                    match["text"] = (match["text"] + "\n" + extra).strip()
                    stack = [match]
                    continue
                node["title"] = "附：" + node["title"]
            roots.append(node)
            stack = [node]
        else:
            stack[-1].setdefault("nodes", []).append(node)
            stack.append(node)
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


def summarize_node(node: dict, keywords: set[str]) -> None:
    """叶子写 summary（≤300 字符）；非叶子写 prefix_summary（≤400 字符）。"""
    children = node.get("nodes")
    text = node.get("text", "")
    title = node.get("title", "")

    if children:
        # 非叶子：前导文本 + 子节点标题概览 + 命中关键词
        prefix = text.strip()[:200]
        child_titles = "、".join(c.get("title", "") for c in children[:5])
        hits = [
            kw
            for kw in keywords
            if kw in text or any(kw in c.get("title", "") for c in children)
        ]
        parts = []
        if prefix:
            parts.append(prefix)
        parts.append("子节点：" + child_titles)
        if hits:
            parts.append("关键词：" + "、".join(hits))
        node["prefix_summary"] = " | ".join(parts)[:400]
    else:
        # 叶子：标题 + 命中关键词 + 关键句；无命中则回退前若干句
        sentences = [s.strip() for s in re.split(r"[。；！？\n]", text) if s.strip()]
        key_sentences = [s for s in sentences if any(kw in s for kw in keywords)]
        if not key_sentences:
            key_sentences = sentences[:2]  # 无关键词回退前两句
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


def _collect_text(node: dict) -> str:
    parts = [node.get("title", ""), node.get("text", "")]
    for c in node.get("nodes", []):
        parts.append(_collect_text(c))
    return " ".join(parts)


def build_doc_description(
    doc_name: str,
    structure: list[dict],
    keywords: set[str],
    has_appendix: bool,
) -> str:
    """生成文档描述：<产品名>，包含<责任>…等内容。（含附录：<名>）。≤120 字符。"""
    root_title = ""
    for n in structure:
        if n.get("level") == 1:
            root_title = n.get("title", "")
            break
    if not root_title and structure:
        root_title = structure[0].get("title", doc_name)

    all_text = " ".join(_collect_text(n) for n in structure)
    hits = [kw for kw in keywords if kw in all_text]
    resp = "、".join(hits[:6])
    desc = f"{root_title}，包含{resp}等内容。"

    if has_appendix:
        appendix_title = ""
        for n in structure:
            if n.get("title", "").startswith("附："):
                appendix_title = n["title"][2:]
                break
        desc += f"（含附录：{appendix_title}）"

    if len(desc) > 120:
        desc = desc[:117] + "…"
    return desc


def preprocess_markdown(text: str) -> list[str]:
    """行保留式清洗：不删行，只做行内替换，返回与 text.split('\\n') 等长的行列表。

    - 图片 `![...](...)` 去除（保留同行其余文本）。
    - `<sup>`/`<sub>` 去标签、留内部文本。
    - 全角空格转半角；连续空白规整为单空格；去行首尾空白。
    """
    out: list[str] = []
    for line in text.split("\n"):
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"</?sup[^>]*>", "", line)
        line = re.sub(r"</?sub[^>]*>", "", line)
        line = line.replace("\u3000", " ")
        line = re.sub(r"[ \t]+", " ", line)
        out.append(line.strip())
    return out


def _count_nodes(structure: list[dict]) -> int:
    def _c(node: dict) -> int:
        return 1 + sum(_c(c) for c in node.get("nodes", []))

    return sum(_c(root) for root in structure)


def _strip_internal(node: dict) -> None:
    node.pop("level", None)
    node.pop("source", None)
    for c in node.get("nodes", []):
        _strip_internal(c)


def _summarize_tree(structure: list[dict], keywords: set[str]) -> None:
    def _walk(node: dict) -> None:
        summarize_node(node, keywords)
        for c in node.get("nodes", []):
            _walk(c)

    for root in structure:
        _walk(root)


def convert_one(md_path: Path, keywords: set[str], output_dir: Path) -> dict:
    """转换单篇 Markdown 为 <doc_id>_structure.json，返回 manifest 条目。"""
    md_path = Path(md_path)
    doc_id = md_path.stem
    text = md_path.read_text(encoding="utf-8")
    lines = preprocess_markdown(text)
    headings = extract_insurance_headings(lines)
    flat = extract_node_text(headings, lines)
    structure = build_tree(flat)
    write_node_ids(structure)
    _summarize_tree(structure, keywords)

    has_appendix = any(n.get("title", "").startswith("附：") for n in structure)
    doc_description = build_doc_description(doc_id, structure, keywords, has_appendix)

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
    }


def _tally_coverage(
    structure: list[dict],
    doc_id: str,
    keywords: set[str],
    coverage: dict[str, dict],
) -> None:
    def _walk(node: dict) -> None:
        blob = " ".join(
            [
                node.get("title", ""),
                node.get("text", ""),
                node.get("summary", ""),
                node.get("prefix_summary", ""),
            ]
        )
        for kw in keywords:
            if kw in blob:
                coverage[kw]["docs"].add(doc_id)
                coverage[kw]["node_count"] += 1
        for c in node.get("nodes", []):
            _walk(c)

    for root in structure:
        _walk(root)


def convert_all(input_dir: Path, questions_path: Path, output_dir: Path) -> None:
    """批量转换 *.md，写 _manifest.json 与 _stats.json。"""
    keywords = load_question_keywords(questions_path)
    input_dir = Path(input_dir)
    md_files = sorted(
        input_dir.glob("*.md"),
        key=lambda p: int(p.stem) if p.stem.isdigit() else 0,
    )

    coverage = {kw: {"docs": set(), "node_count": 0} for kw in keywords}
    documents: list[dict] = []
    output_dir = Path(output_dir)
    for md in md_files:
        entry = convert_one(md, keywords, output_dir)
        data = json.loads(
            (output_dir / f"{entry['doc_id']}_structure.json").read_text(encoding="utf-8")
        )
        _tally_coverage(data["structure"], entry["doc_id"], keywords, coverage)
        documents.append(entry)

    (output_dir / "_manifest.json").write_text(
        json.dumps({"documents": documents}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    stats = {
        "keyword_coverage": {
            kw: {"docs": sorted(v["docs"]), "node_count": v["node_count"]}
            for kw, v in coverage.items()
        },
        "uncovered": [kw for kw, v in coverage.items() if not v["docs"]],
    }
    (output_dir / "_stats.json").write_text(
        json.dumps(stats, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="构建 PageIndex 风格保险条款索引")
    parser.add_argument("--input-dir", required=True)
    parser.add_argument("--questions", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args(argv)
    convert_all(Path(args.input_dir), Path(args.questions), Path(args.output_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

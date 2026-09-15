"""把 financial_contracts Markdown 数据集转换为 PageIndex 风格结构化索引树。

纯规则实现，不调用 LLM。面向债券募集说明书、可转债说明书、资产交易/补偿协议等金融合同文档。
"""

from __future__ import annotations

import argparse
import copy
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

FINANCIAL_KEYWORD_WHITELIST: set[str] = {
    "发行人", "发行主体", "发行规模", "发行金额", "本期债券发行金额", "注册金额",
    "主体信用评级", "债项信用评级", "信用评级", "主体评级", "债项评级", "评级事项",
    "受托管理人", "承销商", "主承销商", "保荐机构", "证券上市地点", "上市地点",
    "信息披露", "投资者保护", "债券持有人会议", "持有人会议", "违约", "违约责任", "违约利息",
    "回售", "赎回", "有条件赎回", "回售选择权", "转股价格", "转股价格向下修正", "初始转股价",
    "资产负债率", "净利润", "利润总额", "财务指标", "最近三年", "最近三年及一期",
    "募集资金", "募集资金用途", "增信", "担保", "交易结构", "发行股份购买资产", "资产减值补偿", "补偿",
    "真实性", "准确性", "完整性", "董事", "高级管理人员",
}

COVER_TABLE_KEYS: set[str] = {
    "发行人", "本期债券发行金额", "发行金额", "注册金额", "增信情况", "受托管理人", "承销团成员",
    "主体信用评级/债项信用评级", "发行人主体/债项评级", "信用评级机构", "主承销商", "保荐人", "保荐机构",
    "证券上市地点", "股票代码", "股票简称", "初始转股价格", "发行日期",
}

DIRECTORY_TITLES: set[str] = {"目录", "目 录", "内容目录", "本募集说明书目录"}
LEGAL_TERMINATE_TITLES: set[str] = {"备查文件"}

STOP_PHRASES: set[str] = {"正确的是", "下列", "哪些", "关于", "判断", "是否", "两份文档", "文档"}


@dataclass
class Heading:
    title: str
    line_num: int
    level: int
    source: str
    text: str | None = None


def _normalize_ws(s: str) -> str:
    return re.sub(r"\s+", "", s.strip())


def _normalize_title(title: str) -> str:
    title = html.unescape(title).strip()
    title = re.sub(r"^[#\s]+", "", title)
    title = re.sub(r"[:：]\s*$", "", title)
    title = re.sub(r"\s+", " ", title)
    return title.strip()


def _strip_tags(s: str) -> str:
    s = re.sub(r"<[^>]+>", "", s)
    return html.unescape(s).strip()


def _extract_table_rows(line: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for tr in re.findall(r"<tr>(.*?)</tr>", line, flags=re.DOTALL | re.IGNORECASE):
        cells = []
        for cell in re.findall(r"<t[dh][^>]*>(.*?)</t[dh]>", tr, flags=re.DOTALL | re.IGNORECASE):
            cell = _strip_tags(cell)
            cell = re.sub(r"\s+", " ", cell).strip()
            if cell:
                cells.append(cell)
        if cells:
            rows.append(cells)
    return rows


def load_question_keywords(questions_path: Path) -> set[str]:
    keywords: set[str] = set(FINANCIAL_KEYWORD_WHITELIST)
    try:
        data = json.loads(Path(questions_path).read_text(encoding="utf-8"))
    except FileNotFoundError:
        print(f"错误：找不到赛题文件 {questions_path}")
        return keywords
    except json.JSONDecodeError as e:
        print(f"错误：赛题文件 JSON 解析失败：{e}")
        return keywords
    if isinstance(data, dict):
        data = [data]

    all_text = ""
    for item in data:
        if not isinstance(item, dict):
            continue
        all_text += str(item.get("question", "")) + " "
        options = item.get("options") or {}
        if isinstance(options, dict):
            all_text += " ".join(str(v) for v in options.values()) + " "

    for kw in FINANCIAL_KEYWORD_WHITELIST:
        if kw in all_text:
            keywords.add(kw)

    for pattern in [
        r"\d{4}\s*年(?:\s*\d{1,2}\s*月\s*\d{1,2}\s*日)?",
        r"\d{4}\s*年\s*\d{1,2}\s*月",
        r"\d+(?:,\d{3})*(?:\.\d+)?\s*(?:亿元|万元|元|%)",
        r"\d+(?:\.\d+)?%",
        r"AAA|AA\+|AA|A\+",
    ]:
        for m in re.finditer(pattern, all_text):
            keywords.add(re.sub(r"\s+", " ", m.group()).strip())

    keywords -= STOP_PHRASES
    return keywords


def preprocess_markdown(text: str) -> list[str]:
    out: list[str] = []
    for line in text.split("\n"):
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"</?sup[^>]*>", "", line)
        line = re.sub(r"</?sub[^>]*>", "", line)
        line = html.unescape(line)
        line = line.replace("\u3000", " ")
        if "<table" in line.lower():
            rows = _extract_table_rows(line)
            out.append(" | ".join(" ".join(row) for row in rows))
            continue
        line = re.sub(r"[ \t]+", " ", line)
        out.append(line.strip())
    return out


def _is_directory_entry(line: str) -> bool:
    stripped = line.strip()
    if not stripped:
        return False
    if re.search(r"(\.{2,}|…{2,}|……)\s*\d+\s*$", stripped):
        return True
    return bool(re.match(r"^(第[一二三四五六七八九十百]+[章节]|[一二三四五六七八九十]+[、.]|（[一二三四五六七八九十]+）|\d+[、.])", stripped) and re.search(r"\d+\s*$", stripped) and ("...." in stripped or "……" in stripped or "…" in stripped))


def _infer_level(title: str, atx_level: int, seen_root: bool) -> int:
    norm = _normalize_title(title)
    if not seen_root and atx_level == 1:
        return 1
    if atx_level == 1:
        return 1
    if re.match(r"^第[一二三四五六七八九十百]+[章节]", norm):
        return 2
    if re.match(r"^[一二三四五六七八九十]+[、.]", norm):
        return 3
    if re.match(r"^（[一二三四五六七八九十]+）", norm):
        return 4
    if re.match(r"^\d+[、.]", norm):
        return 5
    if re.match(r"^\d+\.\d+\.\d+", norm):
        return 5
    if re.match(r"^\d+\.\d+", norm):
        return 4
    return min(max(atx_level, 2), 5)


def _cover_table_headings(line: str, line_num: int, parent_level: int) -> list[Heading]:
    rows = _extract_table_rows(line)
    headings: list[Heading] = []
    for row in rows:
        if len(row) < 2:
            continue
        key = row[0].strip()
        value = " ".join(row[1:]).strip()
        if not key or not value:
            continue
        if key in COVER_TABLE_KEYS or any(kw in key for kw in COVER_TABLE_KEYS):
            headings.append(Heading(f"{key}：{value}", line_num, min(parent_level + 1, 3), "cover_table", text=f"{key}：{value}"))
    return headings


def _cover_text_table_headings(line: str, line_num: int, parent_level: int) -> list[Heading]:
    headings: list[Heading] = []
    for segment in line.split("|"):
        segment = segment.strip()
        for key in sorted(COVER_TABLE_KEYS, key=len, reverse=True):
            if segment.startswith(key + " "):
                value = segment[len(key):].strip()
                if value:
                    headings.append(Heading(f"{key}：{value}", line_num, min(parent_level + 1, 3), "cover_table", text=f"{key}：{value}"))
                break
    return headings


def extract_financial_headings(lines: list[str]) -> tuple[list[Heading], dict]:
    headings: list[Heading] = []
    in_code = False
    in_directory = False
    seen_root = False
    last_level = 1
    skip_line_nums: set[int] = set()
    skipped_sections = {"directory": 0, "legal": 0, "table_noise": 0}
    atx_re = re.compile(r"^(#{1,6})\s+(.+)$")
    directory_norms = {_normalize_ws(t) for t in DIRECTORY_TITLES}
    legal_norms = {_normalize_ws(t) for t in LEGAL_TERMINATE_TITLES}

    for idx, raw in enumerate(lines):
        line_num = idx + 1
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue

        m = atx_re.match(stripped)
        if m:
            hashes = len(m.group(1))
            title = _normalize_title(m.group(2))
            norm = _normalize_ws(title)
            if norm in directory_norms:
                in_directory = True
                skipped_sections["directory"] += 1
                skip_line_nums.add(line_num)
                continue
            if in_directory:
                in_directory = False
            if norm in legal_norms:
                skipped_sections["legal"] += 1
            level = _infer_level(title, hashes, seen_root)
            if level == 1:
                seen_root = True
            headings.append(Heading(title, line_num, level, "atx"))
            last_level = level
            continue

        if in_directory:
            skip_line_nums.add(line_num)
            if _is_directory_entry(stripped):
                continue
            if re.match(r"^(第[一二三四五六七八九十百]+[章节]|[一二三四五六七八九十]+[、.]|（[一二三四五六七八九十]+）|\d+[、.])", stripped):
                continue
            in_directory = False

        if _is_directory_entry(stripped):
            skip_line_nums.add(line_num)
            continue

        if "<table" in raw.lower():
            table_heads = _cover_table_headings(raw, line_num, last_level)
            headings.extend(table_heads)
            if table_heads:
                last_level = table_heads[-1].level
            continue

        text_table_heads = _cover_text_table_headings(stripped, line_num, last_level)
        if text_table_heads:
            headings.extend(text_table_heads)
            last_level = text_table_heads[-1].level
            continue

        title_candidate = _normalize_title(stripped)
        if re.match(r"^第[一二三四五六七八九十百]+[章节]", title_candidate):
            headings.append(Heading(title_candidate, line_num, 2, "numbered"))
            last_level = 2
        elif re.match(r"^[一二三四五六七八九十]+[、.]", title_candidate):
            headings.append(Heading(title_candidate, line_num, 3, "numbered"))
            last_level = 3
        elif re.match(r"^（[一二三四五六七八九十]+）", title_candidate):
            headings.append(Heading(title_candidate, line_num, 4, "numbered"))
            last_level = 4
        elif re.match(r"^\d+[、.]", title_candidate) and len(title_candidate) <= 80:
            headings.append(Heading(title_candidate, line_num, 5, "numbered"))
            last_level = 5

    meta = {"skipped_sections": skipped_sections, "skip_line_nums": skip_line_nums}
    return headings, meta


def extract_node_text(nodes: list[Heading], lines: list[str], skip_line_nums: set[int] | None = None) -> list[dict]:
    if skip_line_nums is None:
        skip_line_nums = set()
    if not nodes:
        return [{"title": "正文", "line_num": 1, "level": 1, "source": "fallback", "text": "\n".join(lines)}]
    result: list[dict] = []
    for i, h in enumerate(nodes):
        if h.text is not None:
            text = h.text
        else:
            start = h.line_num - 1
            end = nodes[i + 1].line_num if i + 1 < len(nodes) else len(lines)
            parts = [lines[j] for j in range(start, end) if (j + 1) not in skip_line_nums]
            text = "\n".join(parts).strip()
        result.append({"title": h.title, "line_num": h.line_num, "level": h.level, "source": h.source, "text": text})
    return result


def build_tree(nodes: list[dict], doc_id: str) -> list[dict]:
    if not nodes:
        return [{"title": doc_id, "line_num": 1, "level": 1, "source": "fallback", "text": ""}]
    roots: list[dict] = []
    stack: list[dict] = []
    for node in nodes:
        level = node["level"]
        while stack and stack[-1]["level"] >= level:
            stack.pop()
        tree_node = {"title": node["title"], "line_num": node["line_num"], "level": level, "source": node.get("source", "atx"), "text": node.get("text", ""), "nodes": []}
        if not stack:
            if level == 1 and roots and roots[-1]["level"] == 1 and len(roots) == 1:
                prev = roots[-1]
                prev["text"] = (prev.get("text", "") + "\n" + tree_node["title"] + "\n" + tree_node.get("text", "")).strip()
                stack = [prev]
                continue
            roots.append(tree_node)
            stack = [tree_node]
        else:
            stack[-1].setdefault("nodes", []).append(tree_node)
            stack.append(tree_node)
    return roots


def write_node_ids(structure: list[dict]) -> None:
    counter = 0

    def _dfs(node: dict) -> None:
        nonlocal counter
        node["node_id"] = str(counter).zfill(4)
        counter += 1
        for child in node.get("nodes", []):
            _dfs(child)
        if "nodes" in node and not node["nodes"]:
            del node["nodes"]

    for root in structure:
        _dfs(root)


def summarize_node(node: dict, keywords: set[str]) -> None:
    children = node.get("nodes")
    text = node.get("text", "")
    title = node.get("title", "")
    if children:
        prefix = text.strip()[:200]
        child_titles = "、".join(c.get("title", "") for c in children[:6])
        hits = [kw for kw in keywords if kw and (kw in text or kw in title or any(kw in c.get("title", "") for c in children))]
        parts = []
        if prefix:
            parts.append(prefix)
        if child_titles:
            parts.append("子节点：" + child_titles)
        if hits:
            parts.append("关键词：" + "、".join(hits[:10]))
        node["prefix_summary"] = " | ".join(parts)[:400]
    else:
        sentences = [s.strip() for s in re.split(r"[。；！？\n]", text) if s.strip()]
        key_sentences = [s for s in sentences if any(kw and kw in s for kw in keywords)]
        if not key_sentences:
            key_sentences = sentences[:3]
        hits = [kw for kw in keywords if kw and (kw in text or kw in title)]
        parts = [title]
        if hits:
            parts.append("命中：" + "、".join(hits[:10]))
        parts.extend(key_sentences[:3])
        summary = " ".join(p for p in parts if p).strip()
        node["summary"] = summary[:297] + "…" if len(summary) > 300 else summary
        node.pop("nodes", None)


def _summarize_tree(structure: list[dict], keywords: set[str]) -> None:
    def _walk(node: dict) -> None:
        summarize_node(node, keywords)
        for child in node.get("nodes", []):
            _walk(child)
    for root in structure:
        _walk(root)


def _collect_text(node: dict) -> str:
    parts = [node.get("title", ""), node.get("text", "")]
    for child in node.get("nodes", []):
        parts.append(_collect_text(child))
    return " ".join(parts)


def build_doc_description(doc_name: str, structure: list[dict], keywords: set[str]) -> str:
    if not structure:
        return doc_name
    root_title = structure[0].get("title", doc_name)
    all_text = " ".join(_collect_text(n) for n in structure)
    hits = [kw for kw in keywords if kw and kw in all_text]
    if hits:
        desc = f"{root_title}，包含{'、'.join(hits[:6])}等金融合同要素。"
    else:
        desc = root_title
    return desc[:117] + "…" if len(desc) > 120 else desc


def _strip_internal(node: dict) -> None:
    node.pop("level", None)
    node.pop("source", None)
    for child in node.get("nodes", []):
        _strip_internal(child)


def _count_nodes(structure: list[dict]) -> int:
    def _c(node: dict) -> int:
        return 1 + sum(_c(c) for c in node.get("nodes", []))
    return sum(_c(root) for root in structure)


def _tally_coverage(structure: list[dict], doc_id: str, keywords: set[str], coverage: dict[str, dict]) -> None:
    def _walk(node: dict) -> None:
        blob = " ".join([node.get("title", ""), node.get("text", ""), node.get("summary", ""), node.get("prefix_summary", "")])
        for kw in keywords:
            if kw and kw in blob:
                coverage[kw]["docs"].add(doc_id)
                coverage[kw]["node_count"] += 1
        for child in node.get("nodes", []):
            _walk(child)
    for root in structure:
        _walk(root)


def _quality_warnings(doc_id: str, structure: list[dict], meta: dict) -> list[str]:
    warnings: list[str] = []
    if not structure:
        warnings.append(f"{doc_id}: 无有效结构节点")
        return warnings
    node_count = _count_nodes(structure)
    if node_count < 2:
        warnings.append(f"{doc_id}: 节点数过少 ({node_count})")
    blob = json.dumps(structure, ensure_ascii=False)
    for bad in ["目录....", "目 录", "内容目录"]:
        if bad in blob:
            warnings.append(f"{doc_id}: 可能残留目录噪声 {bad}")
    for key in ["发行人", "发行金额", "注册金额", "信用评级"]:
        if key not in blob:
            warnings.append(f"{doc_id}: 未命中关键要素 {key}")
    return warnings


def convert_one(md_path: Path, keywords: set[str], output_dir: Path) -> dict:
    md_path = Path(md_path)
    doc_id = md_path.stem
    text = md_path.read_text(encoding="utf-8")
    lines = preprocess_markdown(text)
    headings, meta = extract_financial_headings(lines)
    flat = extract_node_text(headings, lines, meta["skip_line_nums"])
    structure = build_tree(flat, doc_id)
    write_node_ids(structure)
    _summarize_tree(structure, keywords)
    doc_description = build_doc_description(doc_id, structure, keywords)

    out_structure = copy.deepcopy(structure)
    for root in out_structure:
        _strip_internal(root)

    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    out_path = output_dir / f"{doc_id}_structure.json"
    out_path.write_text(json.dumps({"doc_name": doc_id, "line_count": len(lines), "doc_description": doc_description, "structure": out_structure}, ensure_ascii=False, indent=2), encoding="utf-8")

    return {
        "doc_id": doc_id,
        "input_path": str(md_path),
        "output_path": str(out_path),
        "line_count": len(lines),
        "node_count": _count_nodes(structure),
        "root_title": structure[0].get("title", "") if structure else "",
        "skipped_sections": meta["skipped_sections"],
        "structure": structure,
    }


def convert_all(input_dir: Path, questions_path: Path, output_dir: Path) -> None:
    keywords = load_question_keywords(questions_path)
    input_dir = Path(input_dir)
    output_dir = Path(output_dir)
    md_files = sorted(input_dir.glob("*.md"), key=lambda p: int(m.group(1)) if (m := re.search(r"(\d+)$", p.stem)) else 0)
    coverage = {kw: {"docs": set(), "node_count": 0} for kw in keywords}
    documents: list[dict] = []
    all_warnings: list[str] = []

    for md in md_files:
        entry = convert_one(md, keywords, output_dir)
        _tally_coverage(entry["structure"], entry["doc_id"], keywords, coverage)
        all_warnings.extend(_quality_warnings(entry["doc_id"], entry["structure"], entry))
        documents.append(entry)

    manifest_docs = []
    doc_stats = {}
    for entry in documents:
        manifest_entry = {k: v for k, v in entry.items() if k != "structure"}
        manifest_docs.append(manifest_entry)
        doc_stats[entry["doc_id"]] = {
            "node_count": entry["node_count"],
            "root_title": entry["root_title"],
            "line_count": entry["line_count"],
            "skipped_heading_count": sum(entry["skipped_sections"].values()),
        }

    serializable_coverage = {kw: {"docs": sorted(v["docs"]), "doc_count": len(v["docs"]), "node_count": v["node_count"]} for kw, v in sorted(coverage.items())}
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "_manifest.json").write_text(json.dumps({"documents": manifest_docs}, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "_stats.json").write_text(json.dumps({"document_count": len(documents), "documents": doc_stats, "keyword_coverage": serializable_coverage, "quality_warnings": all_warnings}, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description="Build PageIndex-style trees for financial_contracts Markdown dataset")
    parser.add_argument("--input-dir", type=Path, default=Path("data/public_dataset_upload/md/financial_contracts"))
    parser.add_argument("--questions-path", type=Path, default=Path("data/public_dataset_upload/questions/group_a/financial_contracts_questions.json"))
    parser.add_argument("--output-dir", type=Path, default=Path("data/processed_data/pageindex-md/financial_contracts"))
    args = parser.parse_args()
    convert_all(args.input_dir, args.questions_path, args.output_dir)


if __name__ == "__main__":
    main()

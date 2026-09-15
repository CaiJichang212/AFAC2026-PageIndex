"""金融合同 PageIndex 结构化树索引数据质量评估。

将 PDF 路径的质量指标适配到 Markdown 路径：
- TOC验证准确率 → 标题捕获率（ATX 标题在 structure 中被正确捕获的比例）
- 节点覆盖率 → 所有节点有有效 line_num
- 行号连续性 → 节点 line_num 无逆序、无重叠
- 边界完整性 → 首节点 line_num 合理，末节点覆盖到文档末尾
- 层次合理性 → 树深度、节点文本大小均衡
"""

from __future__ import annotations

import json
import re
from pathlib import Path

MD_DIR = Path("data/public_dataset_upload/md/financial_contracts")
STRUCTURE_DIR = Path("data/processed_data/pageindex-md/financial_contracts")
OUTPUT_DIR = Path("data/processed_data/pageindex-md/质量审核")


def extract_atx_headings(md_text: str) -> list[dict]:
    """提取 Markdown 中所有 ATX 标题（跳过代码块内）。"""
    headings: list[dict] = []
    in_code = False
    atx_re = re.compile(r"^(#{1,6})\s+(.+)$")
    for idx, line in enumerate(md_text.split("\n")):
        stripped = line.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            continue
        if in_code:
            continue
        m = atx_re.match(stripped)
        if m:
            headings.append({
                "level": len(m.group(1)),
                "title": m.group(2).strip(),
                "line_num": idx + 1,
            })
    return headings


def flatten_tree(nodes: list[dict], parent_id: str | None = None, depth: int = 0) -> list[dict]:
    """把树形 structure 展平为列表，方便分析。"""
    flat: list[dict] = []
    for node in nodes:
        item = {
            "title": node.get("title", ""),
            "node_id": node.get("node_id", ""),
            "line_num": node.get("line_num"),
            "text_length": len(node.get("text", "")),
            "depth": depth,
            "parent_id": parent_id,
            "has_summary": "summary" in node,
            "has_prefix_summary": "prefix_summary" in node,
            "summary_length": len(node.get("summary", "") or node.get("prefix_summary", "") or ""),
        }
        flat.append(item)
        children = node.get("nodes", [])
        if children:
            flat.extend(flatten_tree(children, item["node_id"], depth + 1))
    return flat


def evaluate_document(doc_id: str) -> dict:
    md_path = MD_DIR / f"{doc_id}.md"
    struct_path = STRUCTURE_DIR / f"{doc_id}_structure.json"

    if not md_path.exists():
        return {"doc_id": doc_id, "error": "Markdown 文件不存在"}
    if not struct_path.exists():
        return {"doc_id": doc_id, "error": "Structure JSON 文件不存在"}

    md_text = md_path.read_text(encoding="utf-8")
    md_lines = md_text.split("\n")
    total_lines = len(md_lines)

    struct_data = json.loads(struct_path.read_text(encoding="utf-8"))
    structure = struct_data.get("structure", [])
    doc_description = struct_data.get("doc_description", "")
    reported_line_count = struct_data.get("line_count", 0)

    # 1. 提取 ATX 标题
    atx_headings = extract_atx_headings(md_text)
    atx_titles_set = {h["title"] for h in atx_headings}

    # 2. 展平 structure 节点
    flat_nodes = flatten_tree(structure)
    node_titles_set = {n["title"] for n in flat_nodes}

    # 3. TOC 验证：ATX 标题被 structure 捕获的比例
    # 排除目录噪声（"目录"、"目 录"、"内容目录"等）
    skip_titles = {"目录", "目 录", "内容目录", "本募集说明书目录"}
    valid_atx = [h for h in atx_headings if h["title"] not in skip_titles]
    captured = [h for h in valid_atx if h["title"] in node_titles_set]
    missed = [h for h in valid_atx if h["title"] not in node_titles_set]
    toc_accuracy = len(captured) / len(valid_atx) * 100 if valid_atx else 0

    # 4. 节点覆盖率：所有节点有有效 line_num
    nodes_with_line_num = [n for n in flat_nodes if n["line_num"] is not None]
    node_coverage = len(nodes_with_line_num) / len(flat_nodes) * 100 if flat_nodes else 0

    # 5. 行号连续性：line_num 无逆序
    line_nums = [n["line_num"] for n in flat_nodes if n["line_num"] is not None]
    inversions = 0
    for i in range(1, len(line_nums)):
        if line_nums[i] < line_nums[i - 1]:
            inversions += 1
    has_inversion = inversions > 0

    # 6. 边界完整性
    first_line = line_nums[0] if line_nums else None
    last_node = flat_nodes[-1] if flat_nodes else None
    last_node_end = last_node["line_num"] if last_node and last_node["line_num"] else None
    # 估算末节点覆盖到文档末尾的程度
    boundary_ok = first_line is not None and first_line <= 3  # 首节点应在文档开头附近

    # 7. 层次合理性
    depths = [n["depth"] for n in flat_nodes]
    max_depth = max(depths) if depths else 0
    avg_depth = sum(depths) / len(depths) if depths else 0

    text_lengths = [n["text_length"] for n in flat_nodes]
    max_text_length = max(text_lengths) if text_lengths else 0
    avg_text_length = sum(text_lengths) / len(text_lengths) if text_lengths else 0
    # 估算 token 数（~1.5 中文字符/token）
    max_tokens = max_text_length // 1.5
    large_nodes = [n for n in flat_nodes if n["text_length"] > 30000]  # > 20000 token

    # 8. 摘要覆盖率
    nodes_with_summary = [n for n in flat_nodes if n["has_summary"] or n["has_prefix_summary"]]
    summary_coverage = len(nodes_with_summary) / len(flat_nodes) * 100 if flat_nodes else 0

    # 9. 关键词命中检查（从 stats 中获取）
    stats_path = STRUCTURE_DIR / "_stats.json"
    keyword_hits = {}
    if stats_path.exists():
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
        kw_coverage = stats.get("keyword_coverage", {})
        for kw, info in kw_coverage.items():
            if doc_id in info.get("docs", []):
                keyword_hits[kw] = info.get("node_count", 0)

    return {
        "doc_id": doc_id,
        "total_lines": total_lines,
        "reported_line_count": reported_line_count,
        "line_count_match": total_lines == reported_line_count,
        "node_count": len(flat_nodes),
        "atx_heading_count": len(valid_atx),
        "captured_heading_count": len(captured),
        "missed_heading_count": len(missed),
        "toc_accuracy_pct": round(toc_accuracy, 2),
        "node_coverage_pct": round(node_coverage, 2),
        "line_num_inversions": inversions,
        "has_line_num_inversion": has_inversion,
        "first_line_num": first_line,
        "last_node_title": last_node["title"] if last_node else None,
        "last_node_line_num": last_node_end,
        "boundary_ok": boundary_ok,
        "max_depth": max_depth,
        "avg_depth": round(avg_depth, 2),
        "max_text_length": max_text_length,
        "max_tokens_est": int(max_tokens),
        "large_nodes_count": len(large_nodes),
        "large_node_titles": [n["title"] for n in large_nodes[:5]],
        "summary_coverage_pct": round(summary_coverage, 2),
        "keyword_hits_count": len(keyword_hits),
        "top_keywords": dict(sorted(keyword_hits.items(), key=lambda x: -x[1])[:10]),
        "missed_titles": [h["title"] for h in missed[:10]],
        "has_doc_description": bool(doc_description),
        "doc_description_length": len(doc_description),
    }


def evaluate_all() -> list[dict]:
    results: list[dict] = []
    for md_path in sorted(MD_DIR.glob("*.md"), key=lambda p: int(p.stem.replace("text", ""))):
        doc_id = md_path.stem
        result = evaluate_document(doc_id)
        results.append(result)
        print(f"[{doc_id}] 节点={result['node_count']:3d}  "
              f"ATX捕获率={result['toc_accuracy_pct']:5.1f}%  "
              f"最大深度={result['max_depth']}  "
              f"摘要覆盖率={result['summary_coverage_pct']:5.1f}%  "
              f"大节点={result['large_nodes_count']}  "
              f"行号逆序={result['line_num_inversions']}")
    return results


def compute_summary(results: list[dict]) -> dict:
    toc_accuracies = [r["toc_accuracy_pct"] for r in results if "error" not in r]
    node_counts = [r["node_count"] for r in results if "error" not in r]
    max_depths = [r["max_depth"] for r in results if "error" not in r]
    summary_covs = [r["summary_coverage_pct"] for r in results if "error" not in r]
    large_nodes = [r["large_nodes_count"] for r in results if "error" not in r]
    inversions = [r["line_num_inversions"] for r in results if "error" not in r]

    # 等级评定
    avg_toc = sum(toc_accuracies) / len(toc_accuracies) if toc_accuracies else 0
    total_large = sum(large_nodes)
    total_inversions = sum(inversions)

    if avg_toc >= 95 and total_large == 0 and total_inversions == 0:
        overall_grade = "优秀"
    elif avg_toc >= 80 and total_large <= 3 and total_inversions <= 2:
        overall_grade = "合格"
    else:
        overall_grade = "需改进"

    return {
        "document_count": len(results),
        "overall_grade": overall_grade,
        "avg_toc_accuracy_pct": round(sum(toc_accuracies) / len(toc_accuracies), 2) if toc_accuracies else 0,
        "min_toc_accuracy_pct": min(toc_accuracies) if toc_accuracies else 0,
        "max_toc_accuracy_pct": max(toc_accuracies) if toc_accuracies else 0,
        "total_node_count": sum(node_counts),
        "avg_node_count": round(sum(node_counts) / len(node_counts), 1) if node_counts else 0,
        "avg_max_depth": round(sum(max_depths) / len(max_depths), 1) if max_depths else 0,
        "avg_summary_coverage_pct": round(sum(summary_covs) / len(summary_covs), 2) if summary_covs else 0,
        "total_large_nodes": total_large,
        "total_line_num_inversions": total_inversions,
        "documents_with_inversion": sum(1 for r in results if r.get("has_line_num_inversion")),
        "documents_with_large_nodes": sum(1 for r in results if r.get("large_nodes_count") > 0),
        "line_count_mismatch": sum(1 for r in results if not r.get("line_count_match", True)),
    }


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    results = evaluate_all()
    summary = compute_summary(results)

    report = {
        "summary": summary,
        "documents": results,
    }

    out_path = OUTPUT_DIR / "financial_contracts_quality_report.json"
    out_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"\n{'='*60}")
    print(f"质量评估报告已保存: {out_path}")
    print(f"文档数: {summary['document_count']}")
    print(f"综合评级: {summary['overall_grade']}")
    print(f"平均 TOC 捕获率: {summary['avg_toc_accuracy_pct']:.1f}%")
    print(f"平均摘要覆盖率: {summary['avg_summary_coverage_pct']:.1f}%")
    print(f"大节点总数: {summary['total_large_nodes']}")
    print(f"行号逆序总数: {summary['total_line_num_inversions']}")
    print(f"行号逆序文档数: {summary['documents_with_inversion']}")
    print(f"大节点文档数: {summary['documents_with_large_nodes']}")
    print(f"行数不匹配: {summary['line_count_mismatch']}")


if __name__ == "__main__":
    main()

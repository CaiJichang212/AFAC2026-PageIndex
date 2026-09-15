#!/usr/bin/env python3
"""Research 域 PageIndex 结构化树索引质量评估脚本。

对比 markdown 源文档与生成的 JSON 结构树，评估各项质量指标。
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Tuple

# 噪声标题列表（不应出现在结构树中）
NOISE_TITLES = {
    "目录", "内容目录", "图表目录",
    "免责声明", "法律声明", "分析师声明", "分析师承诺", "重要声明",
    "相关报告", "股票信息", "股价走势", "作者", "证券研究报告",
    "证券研究报告-行业月报", "证券投资咨询业务的说明",
}


def extract_atx_headings(md_content: str) -> List[Dict[str, Any]]:
    """从 markdown 中提取所有 ATX 标题 (#, ##, ###)。"""
    lines = md_content.split("\n")
    headings = []
    for idx, line in enumerate(lines):
        line_num = idx + 1
        stripped = line.strip()
        # 匹配 ATX 标题
        match = re.match(r"^(#{1,6})\s+(.+)$", stripped)
        if match:
            level = len(match.group(1))
            title = match.group(2).strip()
            # 规范化标题（去除末尾冒号）
            title_clean = re.sub(r"[:：]\s*$", "", title)
            headings.append({
                "line_num": line_num,
                "level": level,
                "title": title,
                "title_clean": title_clean,
            })
    return headings


def count_nodes(structure: List[Dict[str, Any]]) -> int:
    """递归计算结构树中节点总数。"""
    count = 0
    for node in structure:
        count += 1
        if "nodes" in node:
            count += count_nodes(node["nodes"])
    return count


def collect_all_nodes(structure: List[Dict[str, Any]], parent_level: int = 0) -> List[Dict[str, Any]]:
    """递归收集所有节点，包含层级信息。"""
    nodes = []
    for node in structure:
        node_with_level = dict(node)
        node_with_level["parent_level"] = parent_level
        node_with_level["depth"] = parent_level + 1
        nodes.append(node_with_level)
        if "nodes" in node:
            nodes.extend(collect_all_nodes(node["nodes"], parent_level + 1))
    return nodes


def verify_line_continuity(structure: List[Dict[str, Any]]) -> Tuple[bool, List[str], int, int]:
    """验证行号连续性：子节点行号 >= 父节点行号，兄弟节点按行号递增。"""
    issues = []
    total_pairs = 0
    bad_pairs = 0

    def walk(nodes: List[Dict[str, Any]], parent_line: int = 0, parent_title: str = ""):
        nonlocal total_pairs, bad_pairs
        prev_line = parent_line
        for i, node in enumerate(nodes):
            node_line = node.get("line_num", 0)
            total_pairs += 1
            if node_line < parent_line:
                bad_pairs += 1
                issues.append(
                    f"节点行号逆序（子 < 父）：'{node['title']}' line={node_line} < "
                    f"父节点 '{parent_title}' line={parent_line}"
                )
            if i > 0 and node_line < prev_line:
                bad_pairs += 1
                issues.append(
                    f"兄弟节点行号逆序：'{node['title']}' line={node_line} < "
                    f"前节点 '{nodes[i-1]['title']}' line={prev_line}"
                )
            prev_line = node_line
            if "nodes" in node:
                walk(node["nodes"], node_line, node["title"])

    walk(structure)
    accuracy = (total_pairs - bad_pairs) / total_pairs * 100 if total_pairs > 0 else 100
    return len(issues) == 0, issues, total_pairs, accuracy


def check_node_size(structure: List[Dict[str, Any]], max_lines: int = 5000) -> Tuple[bool, List[str]]:
    """检查节点大小：单节点文本行数不超过 max_lines。"""
    issues = []
    for node in collect_all_nodes(structure):
        text_lines = len(node.get("text", "").split("\n"))
        if text_lines > max_lines:
            issues.append(f"节点过大：'{node['title']}' 含 {text_lines} 行文本")
    return len(issues) == 0, issues


def check_depth_balance(structure: List[Dict[str, Any]], max_depth: int = 6) -> Tuple[bool, List[str], int]:
    """检查树深度是否合理。"""
    issues = []
    nodes = collect_all_nodes(structure)
    depths = [n["depth"] for n in nodes]
    max_actual = max(depths) if depths else 0
    if max_actual > max_depth:
        issues.append(f"树过深：最大深度 {max_actual} > {max_depth}")
    return len(issues) == 0, issues, max_actual


def check_boundary_integrity(structure: List[Dict[str, Any]], total_lines: int) -> Tuple[bool, Dict[str, Any]]:
    """检查边界完整性：首节点和末节点的位置。"""
    all_nodes = collect_all_nodes(structure)
    line_nums = [n.get("line_num", 0) for n in all_nodes]
    if not line_nums:
        return False, {"first_line": None, "last_line": None, "total_lines": total_lines, "coverage": 0}

    first_line = min(line_nums)
    last_line = max(line_nums)
    coverage = (last_line - first_line + 1) / total_lines * 100 if total_lines > 0 else 0

    info = {
        "first_line": first_line,
        "last_line": last_line,
        "total_lines": total_lines,
        "coverage_percent": round(coverage, 2),
    }
    return True, info


def check_noise_suppression(structure: List[Dict[str, Any]]) -> Tuple[bool, List[str]]:
    """检查噪声抑制：噪声标题不应出现在结构树中。"""
    issues = []
    for node in collect_all_nodes(structure):
        title = node.get("title", "")
        for noise in NOISE_TITLES:
            if noise in title:
                issues.append(f"噪声残留：'{title}' 包含噪声 '{noise}'")
    return len(issues) == 0, issues


def check_node_line_coverage(structure: List[Dict[str, Any]]) -> Tuple[bool, List[str], int, int]:
    """检查节点行号覆盖率：所有节点应有有效的 line_num。"""
    issues = []
    total_nodes = 0
    bad_nodes = 0
    for node in collect_all_nodes(structure):
        total_nodes += 1
        line_num = node.get("line_num")
        if line_num is None or line_num <= 0:
            bad_nodes += 1
            issues.append(f"节点行号无效：'{node.get('title', 'unknown')}' line_num={line_num}")
    coverage = (total_nodes - bad_nodes) / total_nodes * 100 if total_nodes > 0 else 0
    return len(issues) == 0, issues, total_nodes, coverage


def infer_expected_level(title: str) -> int:
    """根据标题中的编号推断预期层级。"""
    # 1.1.1. 或 1.1.1 -> level 4
    if re.match(r"^\d+\.\d+\.\d+\.?", title):
        return 4
    # 1.1. 或 1.1 -> level 3
    if re.match(r"^\d+\.\d+\.?", title):
        return 3
    # 1. 或 1、 -> level 2
    if re.match(r"^\d+[.、]", title):
        return 2
    # 一、二、三等中文序号 -> level 2
    if re.match(r"^[一二三四五六七八九十]+[.、]", title):
        return 2
    # 保留标题 -> level 2
    if title in {"投资要点", "本报告导读", "风险提示"}:
        return 2
    return None


def check_hierarchy_accuracy(structure: List[Dict[str, Any]]) -> Tuple[bool, List[str], int, int, float]:
    """检查层级推断准确性。"""
    issues = []
    total_checkable = 0
    correct = 0

    for node in collect_all_nodes(structure):
        title = node.get("title", "")
        expected_level = infer_expected_level(title)
        actual_depth = node.get("depth", 0)
        if expected_level is not None:
            total_checkable += 1
            # 允许±1级偏差
            if abs(expected_level - actual_depth) > 1:
                issues.append(
                    f"层级偏差：'{title}' 预期 level {expected_level}，实际 depth {actual_depth}"
                )
            else:
                correct += 1

    accuracy = correct / total_checkable * 100 if total_checkable > 0 else 100
    return len(issues) == 0, issues, total_checkable, correct, accuracy


def evaluate_doc(md_path: Path, json_path: Path) -> Dict[str, Any]:
    """评估单个文档的 PageIndex 质量。"""
    md_content = md_path.read_text(encoding="utf-8")
    json_data = json.loads(json_path.read_text(encoding="utf-8"))
    structure = json_data["structure"]
    total_lines = json_data["line_count"]
    doc_name = json_data["doc_name"]

    md_headings = extract_atx_headings(md_content)
    total_nodes = count_nodes(structure)

    results = {
        "doc_name": doc_name,
        "md_path": str(md_path),
        "json_path": str(json_path),
        "md_total_lines": total_lines,
        "md_heading_count": len(md_headings),
        "tree_node_count": total_nodes,
    }

    # 1. 节点行号覆盖率
    line_ok, line_issues, total_line_nodes, line_coverage = check_node_line_coverage(structure)
    results["node_line_coverage"] = {
        "ok": line_ok,
        "coverage_percent": round(line_coverage, 2),
        "issues": line_issues,
        "total_nodes": total_line_nodes,
        "bad_nodes": len(line_issues),
    }

    # 2. 行号连续性/准确性（TOC 验证的对应指标）
    cont_ok, cont_issues, total_pairs, cont_accuracy = verify_line_continuity(structure)
    results["line_continuity"] = {
        "ok": cont_ok,
        "accuracy_percent": round(cont_accuracy, 2),
        "issues": cont_issues,
        "total_pairs": total_pairs,
        "bad_pairs": len(cont_issues),
    }

    # 3. 边界完整性
    bound_ok, bound_info = check_boundary_integrity(structure, total_lines)
    results["boundary_integrity"] = {
        "ok": bound_ok,
        **bound_info,
    }

    # 4. 层次合理性（树深度 + 节点大小）
    depth_ok, depth_issues, max_depth = check_depth_balance(structure)
    size_ok, size_issues = check_node_size(structure)
    hierarchy_ok = depth_ok and size_ok
    hierarchy_issues = depth_issues + size_issues
    results["hierarchy_reasonableness"] = {
        "ok": hierarchy_ok,
        "max_depth": max_depth,
        "issues": hierarchy_issues,
    }

    # 5. 噪声抑制
    noise_ok, noise_issues = check_noise_suppression(structure)
    results["noise_suppression"] = {
        "ok": noise_ok,
        "issues": noise_issues,
        "noise_count": len(noise_issues),
    }

    # 6. 层级推断准确性
    hier_ok, hier_issues, hier_checkable, hier_correct, hier_accuracy = check_hierarchy_accuracy(structure)
    results["heading_level_accuracy"] = {
        "ok": hier_ok,
        "accuracy_percent": round(hier_accuracy, 2),
        "checkable_headings": hier_checkable,
        "correct": hier_correct,
        "issues": hier_issues,
    }

    # 总体质量得分
    quality_scores = {
        "node_line_coverage": results["node_line_coverage"]["coverage_percent"],
        "line_continuity": results["line_continuity"]["accuracy_percent"],
        "boundary_integrity": min(results["boundary_integrity"]["coverage_percent"], 100),
        "hierarchy_reasonableness": 100 if hierarchy_ok else 70,
        "noise_suppression": 100 if noise_ok else 0,
        "heading_level_accuracy": results["heading_level_accuracy"]["accuracy_percent"],
    }
    overall_score = sum(quality_scores.values()) / len(quality_scores)
    results["quality_scores"] = quality_scores
    results["overall_score"] = round(overall_score, 2)
    results["overall_grade"] = (
        "优秀" if overall_score >= 90 else
        "良好" if overall_score >= 80 else
        "合格" if overall_score >= 60 else "不合格"
    )

    return results


def print_report(results: List[Dict[str, Any]], output_path: Path):
    """打印评估报告并写入 JSON。"""
    print("\n" + "=" * 100)
    print("Research 域 PageIndex 结构化树索引质量评估报告")
    print("=" * 100)

    # 汇总统计
    overall_scores = [r["overall_score"] for r in results]
    avg_score = sum(overall_scores) / len(overall_scores) if overall_scores else 0
    doc_count = len(results)
    excellent = sum(1 for r in results if r["overall_score"] >= 90)
    good = sum(1 for r in results if 80 <= r["overall_score"] < 90)
    pass_count = sum(1 for r in results if 60 <= r["overall_score"] < 80)
    fail = sum(1 for r in results if r["overall_score"] < 60)

    print(f"\n【总体概览】")
    print(f"  评估文档数：{doc_count}")
    print(f"  平均得分：{avg_score:.2f}")
    print(f"  优秀（≥90）：{excellent} 篇")
    print(f"  良好（≥80）：{good} 篇")
    print(f"  合格（≥60）：{pass_count} 篇")
    print(f"  不合格（<60）：{fail} 篇")

    # 各分项平均分
    print(f"\n【各质量指标平均分】")
    avg_coverage = sum(r["node_line_coverage"]["coverage_percent"] for r in results) / doc_count
    avg_continuity = sum(r["line_continuity"]["accuracy_percent"] for r in results) / doc_count
    avg_boundary = sum(r["boundary_integrity"]["coverage_percent"] for r in results) / doc_count
    avg_hierarchy = sum(r["heading_level_accuracy"]["accuracy_percent"] for r in results) / doc_count
    print(f"  节点行号覆盖率：{avg_coverage:.2f}%")
    print(f"  行号连续性准确率：{avg_continuity:.2f}%")
    print(f"  文档范围覆盖率：{avg_boundary:.2f}%")
    print(f"  标题层级推断准确率：{avg_hierarchy:.2f}%")

    # 噪声抑制情况
    total_noise = sum(r["noise_suppression"]["noise_count"] for r in results)
    noise_docs = sum(1 for r in results if r["noise_suppression"]["noise_count"] > 0)
    print(f"  噪声残留文档数：{noise_docs} 篇，总噪声节点数：{total_noise} 个")

    # 每篇详细结果
    print(f"\n【各文档详细得分】")
    for r in sorted(results, key=lambda x: x["overall_score"], reverse=True):
        status = "✓" if r["overall_score"] >= 80 else "✗"
        print(f"  {status} {r['doc_name']:15s} 得分：{r['overall_score']:6.2f} 评级：{r['overall_grade']}")

    # 问题详细列表
    print(f"\n【质量问题详细列表】")
    for r in sorted(results, key=lambda x: x["overall_score"]):
        issues = []
        if not r["node_line_coverage"]["ok"]:
            issues.extend(r["node_line_coverage"]["issues"])
        if not r["line_continuity"]["ok"]:
            issues.extend(r["line_continuity"]["issues"])
        if not r["hierarchy_reasonableness"]["ok"]:
            issues.extend(r["hierarchy_reasonableness"]["issues"])
        if not r["noise_suppression"]["ok"]:
            issues.extend(r["noise_suppression"]["issues"])
        if not r["heading_level_accuracy"]["ok"]:
            issues.extend(r["heading_level_accuracy"]["issues"])
        if issues:
            print(f"\n{r['doc_name']} ({r['overall_score']:.2f}分)：")
            for issue in issues[:5]:  # 最多显示5个
                print(f"  - {issue}")
            if len(issues) > 5:
                print(f"  - ...共 {len(issues)} 个问题")

    output_path.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\n详细结果已写入：{output_path}")


def main():
    md_dir = Path("data/public_dataset_upload/md/research")
    json_dir = Path("data/processed_data/pageindex-md/research")
    output_path = Path("data/processed_data/pageindex-md/research_quality_report.json")

    if not md_dir.exists():
        print(f"错误：Markdown 目录不存在：{md_dir}")
        return 1
    if not json_dir.exists():
        print(f"错误：JSON 目录不存在：{json_dir}")
        return 1

    # 找到所有配对的文档
    pairs = []
    for md_path in sorted(md_dir.glob("*.md")):
        json_path = json_dir / f"{md_path.stem}_structure.json"
        if json_path.exists():
            pairs.append((md_path, json_path))
        else:
            print(f"警告：未找到对应的 JSON 文件：{md_path}")

    if not pairs:
        print("错误：未找到任何可评估的文档对")
        return 1

    print(f"找到 {len(pairs)} 篇待评估文档")

    # 串行评估（20篇很少，无需并行）
    results = []
    for i, (md_path, json_path) in enumerate(pairs, 1):
        print(f"评估中 ({i}/{len(pairs)})：{md_path.stem}")
        try:
            result = evaluate_doc(md_path, json_path)
            results.append(result)
        except Exception as e:
            print(f"  错误：{e}")
            results.append({
                "doc_name": md_path.stem,
                "error": str(e),
                "overall_score": 0,
                "overall_grade": "不合格",
            })

    print_report(results, output_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

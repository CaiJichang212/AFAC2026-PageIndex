#!/usr/bin/env python3
import json
import re
import os
from typing import Dict, List, Any, Tuple, Set

def count_markdown_headers(md_content: str) -> Dict[str, int]:
    """统计 Markdown 中的各级标题"""
    headers = {
        'h1': len(re.findall(r'^# ', md_content, re.MULTILINE)),
        'h2': len(re.findall(r'^## ', md_content, re.MULTILINE)),
        'h3': len(re.findall(r'^### ', md_content, re.MULTILINE)),
        'h4': len(re.findall(r'^#### ', md_content, re.MULTILINE)),
        'h5': len(re.findall(r'^##### ', md_content, re.MULTILINE)),
        'h6': len(re.findall(r'^###### ', md_content, re.MULTILINE)),
    }
    headers['total'] = sum(headers.values())
    return headers

def extract_markdown_headers_with_lines(md_content: str) -> List[Tuple[int, int, str]]:
    """提取 Markdown 中所有的标题（带行号）"""
    headers = []
    lines = md_content.split('\n')
    for i, line in enumerate(lines, 1):
        match = re.match(r'^(#{1,6}) (.+)$', line)
        if match:
            level = len(match.group(1))
            title = match.group(2).strip()
            headers.append((i, level, title))
    return headers

def extract_tree_titles_with_lines(structure: List[Dict[str, Any]]) -> List[Tuple[int, str]]:
    """递归提取树中所有节点的 title 和 line_num"""
    result = []
    
    def traverse(node: Dict[str, Any]):
        if 'title' in node and 'line_num' in node:
            result.append((node['line_num'], node['title'].strip()))
        for child in node.get('nodes', []):
            traverse(child)
    
    for root_node in structure:
        traverse(root_node)
    
    return result

def count_tree_nodes(node: Dict[str, Any], level: int = 0) -> Tuple[int, int, List[int], List[int], List[str]]:
    """递归统计树节点数、最大深度、行号列表、文本长度列表、节点文本列表"""
    if not node:
        return 0, 0, [], [], []
    
    total_nodes = 1
    max_depth = level
    
    line_nums = [node.get('line_num')] if node.get('line_num') is not None else []
    text_lengths = [len(node.get('text', ''))] if node.get('text') else [0]
    node_texts = [node.get('text', '')]
    
    children = node.get('nodes', [])
    for child in children:
        child_nodes, child_depth, child_lines, child_lengths, child_texts = count_tree_nodes(child, level + 1)
        total_nodes += child_nodes
        max_depth = max(max_depth, child_depth)
        line_nums.extend(child_lines)
        text_lengths.extend(child_lengths)
        node_texts.extend(child_texts)
    
    return total_nodes, max_depth, line_nums, text_lengths, node_texts

def find_nodes_with_none_line_num(node: Dict[str, Any], path: str = "root") -> List[str]:
    """查找 line_num 为 None 的节点"""
    if not node:
        return []
    
    result = []
    if node.get('line_num') is None:
        node_title = node.get('title', '')
        result.append(f"{path}: title='{node_title[:50]}...'")
    
    children = node.get('nodes', [])
    for i, child in enumerate(children):
        child_path = f"{path} -> nodes[{i}]"
        result.extend(find_nodes_with_none_line_num(child, child_path))
    
    return result

def collect_all_line_nums(node: Dict[str, Any]) -> List[int]:
    """收集所有节点的行号"""
    if not node:
        return []
    
    line_nums = [node.get('line_num')] if node.get('line_num') is not None else []
    
    children = node.get('nodes', [])
    for child in children:
        line_nums.extend(collect_all_line_nums(child))
    
    return line_nums

def is_line_num_monotonic(structure: List[Dict[str, Any]]) -> Tuple[bool, List[int]]:
    """检查行号是否单调递增（遍历整个 structure 数组）"""
    all_line_nums = []
    for node in structure:
        all_line_nums.extend(collect_all_line_nums(node))
    
    if len(all_line_nums) <= 1:
        return True, all_line_nums
    
    prev = all_line_nums[0]
    for curr in all_line_nums[1:]:
        if curr < prev:
            return False, all_line_nums
        prev = curr
    
    return True, all_line_nums

def analyze_document(doc_id: str, base_path: str) -> Dict[str, Any]:
    """分析单个文档"""
    md_path = os.path.join(base_path, f"data/public_dataset_upload/md/financial_contracts/{doc_id}.md")
    json_path = os.path.join(base_path, f"data/processed_data/pageindex-md/financial_contracts/{doc_id}_structure.json")
    
    # 读取 Markdown
    with open(md_path, 'r', encoding='utf-8') as f:
        md_content = f.read()
    
    # 读取 JSON
    with open(json_path, 'r', encoding='utf-8') as f:
        structure_data = json.load(f)
    
    # 统计 Markdown 标题
    md_headers = count_markdown_headers(md_content)
    
    # 提取 Markdown 标题（带行号）
    md_headers_with_lines = extract_markdown_headers_with_lines(md_content)
    
    # 分析树结构 - JSON 的根是一个数组在 'structure' 字段下
    structure = structure_data.get('structure', []) if isinstance(structure_data, dict) else []
    
    total_nodes = 0
    max_depth = 0
    all_line_nums = []
    all_text_lengths = []
    all_node_texts = []
    none_line_num_nodes = []
    
    for i, root_node in enumerate(structure):
        node_count, depth, line_nums, text_lengths, node_texts = count_tree_nodes(root_node, 0)
        total_nodes += node_count
        max_depth = max(max_depth, depth)
        all_line_nums.extend(line_nums)
        all_text_lengths.extend(text_lengths)
        all_node_texts.extend(node_texts)
        
        node_none = find_nodes_with_none_line_num(root_node, f"structure[{i}]")
        none_line_num_nodes.extend(node_none)
    
    # 检查行号是否单调递增
    line_num_monotonic, _ = is_line_num_monotonic(structure)
    
    # 最大文本长度
    max_text_length = max(all_text_lengths) if all_text_lengths else 0
    large_nodes_count = sum(1 for l in all_text_lengths if l > 30000)
    large_node_indices = [i for i, l in enumerate(all_text_lengths) if l > 30000]
    large_nodes_info = []
    for idx in large_node_indices:
        large_nodes_info.append({
            'index': idx,
            'length': all_text_lengths[idx],
            'text_preview': all_node_texts[idx][:100] + '...' if all_node_texts[idx] else ''
        })
    
    # 对比 Markdown 标题和树节点标题 - 找出未被捕获的标题
    tree_titles_with_lines = extract_tree_titles_with_lines(structure)
    tree_line_nums_set = set(line_num for line_num, _ in tree_titles_with_lines)
    
    # 找出在 Markdown 中存在但在树中没有对应行号的标题
    missing_headers = []
    for line_num, level, title in md_headers_with_lines:
        if line_num not in tree_line_nums_set:
            missing_headers.append({
                'line_num': line_num,
                'level': level,
                'title': title
            })
    
    return {
        'doc_id': doc_id,
        'markdown_headers': md_headers,
        'tree_stats': {
            'total_nodes': total_nodes,
            'max_depth': max_depth,
            'max_text_length': max_text_length,
            'large_nodes_gt_30000': large_nodes_count,
            'large_nodes_info': large_nodes_info,
            'none_line_num_count': len(none_line_num_nodes),
            'none_line_num_nodes': none_line_num_nodes,
            'line_num_monotonic': line_num_monotonic,
            'missing_headers_count': len(missing_headers),
            'missing_headers': missing_headers
        }
    }

def main():
    base_path = "/Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex"
    results = {}
    
    for i in range(1, 8):
        doc_id = f"text{i:02d}"
        print(f"正在分析 {doc_id}...")
        try:
            results[doc_id] = analyze_document(doc_id, base_path)
        except Exception as e:
            print(f"分析 {doc_id} 时出错: {e}")
            import traceback
            traceback.print_exc()
            results[doc_id] = {'error': str(e)}
    
    # 输出结果
    print("\n" + "=" * 80)
    print("PageIndex 质量分析报告")
    print("=" * 80)
    
    for doc_id, result in results.items():
        if 'error' in result:
            print(f"\n{doc_id}: 错误 - {result['error']}")
            continue
        
        r = result
        md = r['markdown_headers']
        ts = r['tree_stats']
        
        print(f"\n{'=' * 60}")
        print(f"文档: {doc_id}")
        print(f"{'=' * 60}")
        
        print("\n--- Markdown 标题统计 ---")
        print(f"  H1 (#):     {md['h1']}")
        print(f"  H2 (##):    {md['h2']}")
        print(f"  H3 (###):   {md['h3']}")
        print(f"  H4 (####):  {md['h4']}")
        print(f"  H5 (#####): {md['h5']}")
        print(f"  H6 (######):{md['h6']}")
        print(f"  总计:       {md['total']}")
        
        print("\n--- 树结构统计 ---")
        print(f"  总节点数:        {ts['total_nodes']}")
        print(f"  最大深度:        {ts['max_depth']}")
        print(f"  最大文本长度:    {ts['max_text_length']:,} 字符")
        print(f"  超大节点(>30000):{ts['large_nodes_gt_30000']} 个")
        
        if ts['large_nodes_info']:
            print("    超大节点详情:")
            for ni in ts['large_nodes_info']:
                print(f"      - 索引 {ni['index']}, 长度: {ni['length']:,}")
                print(f"        预览: {ni['text_preview']}")
        
        print(f"\n  line_num 为 None: {ts['none_line_num_count']} 个")
        if ts['none_line_num_nodes']:
            print("    详情:")
            for n in ts['none_line_num_nodes'][:5]:  # 只显示前5个
                print(f"      - {n}")
            if len(ts['none_line_num_nodes']) > 5:
                print(f"      ... 还有 {len(ts['none_line_num_nodes']) - 5} 个")
        
        print(f"\n  line_num 单调递增: {'是 ✓' if ts['line_num_monotonic'] else '否 ✗'}")
        
        print(f"\n  未被捕获的 Markdown 标题: {ts['missing_headers_count']} 个")
        if ts['missing_headers']:
            print("    详情:")
            for mh in ts['missing_headers'][:10]:  # 只显示前10个
                print(f"      - 行号 {mh['line_num']}, H{mh['level']}: {mh['title'][:60]}...")
            if len(ts['missing_headers']) > 10:
                print(f"      ... 还有 {len(ts['missing_headers']) - 10} 个")
    
    # 保存完整结果到 JSON 文件
    output_path = os.path.join(base_path, "pageindex_analysis_results.json")
    with open(output_path, 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n完整分析结果已保存到: {output_path}")

if __name__ == "__main__":
    main()

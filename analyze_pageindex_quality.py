#!/usr/bin/env python3
import json
import re
import os
from typing import Dict, List, Any

def count_markdown_headers(md_path: str) -> Dict[str, int]:
    """统计 Markdown 文件中的各级 ATX 标题"""
    headers = {
        'h1': 0, 'h2': 0, 'h3': 0, 'h4': 0, 'h5': 0, 'h6': 0,
        'total': 0,
        'headers': []
    }
    
    with open(md_path, 'r', encoding='utf-8') as f:
        for line_num, line in enumerate(f, 1):
            match = re.match(r'^(#{1,6})\s', line)
            if match:
                level = len(match.group(1))
                key = f'h{level}'
                headers[key] += 1
                headers['total'] += 1
                headers['headers'].append({
                    'level': level,
                    'line_num': line_num,
                    'text': line.strip()
                })
    
    return headers

def analyze_tree_nodes(node: Dict[str, Any], depth: int = 1, results: Dict[str, Any] = None) -> Dict[str, Any]:
    """递归分析树节点 - 适配 structure/nodes 结构"""
    if results is None:
        results = {
            'total_nodes': 0,
            'nodes_without_line_num': 0,
            'nodes_with_line_num': 0,
            'max_depth': depth,
            'max_text_length': 0,
            'line_nums': [],
            'header_nodes': [],
            'all_nodes': []
        }
    
    results['total_nodes'] += 1
    
    # 检查 line_num
    line_num = node.get('line_num')
    if line_num is None:
        results['nodes_without_line_num'] += 1
    else:
        results['nodes_with_line_num'] += 1
        results['line_nums'].append(line_num)
    
    # 文本长度
    text = node.get('text', '') or ''
    text_len = len(text)
    if text_len > results['max_text_length']:
        results['max_text_length'] = text_len
    
    # 最大深度
    if depth > results['max_depth']:
        results['max_depth'] = depth
    
    # 推断标题级别 (从 text 开头的 # 判断)
    heading_level = None
    if text:
        match = re.match(r'^(#{1,6})\s', text)
        if match:
            heading_level = len(match.group(1))
    
    # 记录所有节点信息
    node_info = {
        'title': node.get('title', ''),
        'heading_level': heading_level,
        'line_num': line_num,
        'text_length': text_len,
        'text': text[:100] if text else ''
    }
    results['all_nodes'].append(node_info)
    
    # 记录标题节点
    if heading_level is not None:
        results['header_nodes'].append({
            'level': heading_level,
            'line_num': line_num,
            'text': node.get('title', '')[:100]
        })
    
    # 递归处理子节点 (使用 'nodes' 字段而不是 'children')
    for child in node.get('nodes', []):
        analyze_tree_nodes(child, depth + 1, results)
    
    return results

def check_line_num_monotonic(line_nums: List[int]) -> Dict[str, Any]:
    """检查 line_num 是否单调递增"""
    if not line_nums:
        return {'is_monotonic': True, 'violations': []}
    
    violations = []
    for i in range(1, len(line_nums)):
        if line_nums[i] < line_nums[i-1]:
            violations.append({
                'index': i,
                'prev': line_nums[i-1],
                'curr': line_nums[i]
            })
    
    return {
        'is_monotonic': len(violations) == 0,
        'violation_count': len(violations),
        'violations': violations[:10]
    }

def find_missing_headers(md_headers: List[Dict], json_headers: List[Dict]) -> List[Dict]:
    """找出没有被正确捕获的标题"""
    md_set = set((h['level'], h['line_num']) for h in md_headers)
    json_set = set((h['level'], h['line_num']) for h in json_headers if h['line_num'] is not None)
    
    missing = []
    for h in md_headers:
        if (h['level'], h['line_num']) not in json_set:
            missing.append(h)
    
    return missing

def analyze_document(doc_id: str, base_path: str) -> Dict[str, Any]:
    """分析单个文档"""
    print(f"正在分析 {doc_id}...")
    
    md_path = os.path.join(base_path, f'data/public_dataset_upload/md/financial_contracts/{doc_id}.md')
    json_path = os.path.join(base_path, f'data/processed_data/pageindex-md/financial_contracts/{doc_id}_structure.json')
    
    # 分析 Markdown
    md_analysis = count_markdown_headers(md_path)
    
    # 分析 JSON - 注意结构是 root -> structure -> [nodes]
    with open(json_path, 'r', encoding='utf-8') as f:
        root = json.load(f)
    
    structure = root.get('structure', [])
    
    tree_analysis = None
    if structure:
        # 从 structure 数组的第一个节点开始分析
        tree_analysis = analyze_tree_nodes(structure[0])
    else:
        tree_analysis = {
            'total_nodes': 0,
            'nodes_without_line_num': 0,
            'nodes_with_line_num': 0,
            'max_depth': 0,
            'max_text_length': 0,
            'line_nums': [],
            'header_nodes': [],
            'all_nodes': []
        }
    
    # 检查 line_num 单调性
    line_num_check = check_line_num_monotonic(tree_analysis['line_nums'])
    
    # 查找缺失的标题
    missing_headers = find_missing_headers(md_analysis['headers'], tree_analysis['header_nodes'])
    
    # 查找超大节点
    oversized_nodes = [
        n for n in tree_analysis['all_nodes'] 
        if n['text_length'] > 30000
    ]
    
    return {
        'doc_id': doc_id,
        'doc_info': {
            'doc_name': root.get('doc_name', ''),
            'line_count': root.get('line_count', 0),
            'doc_description': root.get('doc_description', '')
        },
        'markdown_headers': {
            'h1': md_analysis['h1'],
            'h2': md_analysis['h2'],
            'h3': md_analysis['h3'],
            'h4': md_analysis['h4'],
            'h5': md_analysis['h5'],
            'h6': md_analysis['h6'],
            'total': md_analysis['total']
        },
        'tree_analysis': {
            'total_nodes': tree_analysis['total_nodes'],
            'header_nodes_count': len(tree_analysis['header_nodes']),
            'nodes_without_line_num': tree_analysis['nodes_without_line_num'],
            'nodes_with_line_num': tree_analysis['nodes_with_line_num'],
            'max_depth': tree_analysis['max_depth'],
            'max_text_length': tree_analysis['max_text_length'],
            'oversized_nodes_count': len(oversized_nodes),
            'oversized_nodes': oversized_nodes[:5]
        },
        'missing_headers': {
            'count': len(missing_headers),
            'examples': missing_headers[:10]
        },
        'line_num_monotonicity': line_num_check
    }

def main():
    base_path = '/Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex'
    doc_ids = [f'text{i:02d}' for i in range(8, 15)]
    
    results = {}
    for doc_id in doc_ids:
        results[doc_id] = analyze_document(doc_id, base_path)
    
    # 输出结果
    print("\n" + "="*80)
    print("PageIndex 质量分析报告")
    print("="*80)
    
    for doc_id, result in results.items():
        print(f"\n{'='*80}")
        print(f"文档: {doc_id}")
        print(f"文档描述: {result['doc_info']['doc_description'][:80]}...")
        print(f"{'='*80}")
        
        print(f"\n1. Markdown 标题统计:")
        for k, v in result['markdown_headers'].items():
            print(f"   {k}: {v}")
        
        print(f"\n2. 结构化树统计:")
        print(f"   总节点数: {result['tree_analysis']['total_nodes']}")
        print(f"   标题节点数: {result['tree_analysis']['header_nodes_count']}")
        print(f"   无 line_num 节点数: {result['tree_analysis']['nodes_without_line_num']}")
        print(f"   有 line_num 节点数: {result['tree_analysis']['nodes_with_line_num']}")
        print(f"   最大深度: {result['tree_analysis']['max_depth']}")
        print(f"   最大节点文本长度: {result['tree_analysis']['max_text_length']:,} 字符")
        print(f"   超大节点数(>30000): {result['tree_analysis']['oversized_nodes_count']}")
        if result['tree_analysis']['oversized_nodes']:
            print(f"   超大节点示例:")
            for n in result['tree_analysis']['oversized_nodes']:
                print(f"     - line_num:{n['line_num']}, 长度:{n['text_length']:,}, 标题:{n['title'][:40]}...")
        
        print(f"\n3. 标题捕获检查:")
        print(f"   未捕获的标题数: {result['missing_headers']['count']}")
        capture_rate = (result['tree_analysis']['header_nodes_count'] / result['markdown_headers']['total'] * 100) if result['markdown_headers']['total'] > 0 else 0
        print(f"   标题捕获率: {capture_rate:.1f}%")
        if result['missing_headers']['examples']:
            print(f"   前5个未捕获标题:")
            for ex in result['missing_headers']['examples'][:5]:
                print(f"     - H{ex['level']} 第{ex['line_num']}行: {ex['text'][:50]}...")
        
        print(f"\n4. line_num 单调性检查:")
        print(f"   是否单调递增: {result['line_num_monotonicity']['is_monotonic']}")
        if not result['line_num_monotonicity']['is_monotonic']:
            print(f"   逆序次数: {result['line_num_monotonicity']['violation_count']}")
            if result['line_num_monotonicity']['violations']:
                print(f"   前5个逆序:")
                for v in result['line_num_monotonicity']['violations'][:5]:
                    print(f"     - 索引{v['index']}: {v['prev']} -> {v['curr']}")
    
    # 汇总统计
    print(f"\n{'='*80}")
    print("汇总统计")
    print(f"{'='*80}")
    total_md_headers = sum(r['markdown_headers']['total'] for r in results.values())
    total_json_headers = sum(r['tree_analysis']['header_nodes_count'] for r in results.values())
    total_oversized = sum(r['tree_analysis']['oversized_nodes_count'] for r in results.values())
    total_no_line_num = sum(r['tree_analysis']['nodes_without_line_num'] for r in results.values())
    total_nodes = sum(r['tree_analysis']['total_nodes'] for r in results.values())
    
    print(f"  7个文档总标题数: {total_md_headers}")
    print(f"  7个文档捕获标题数: {total_json_headers}")
    print(f"  总体捕获率: {total_json_headers/total_md_headers*100:.1f}%")
    print(f"  总节点数: {total_nodes}")
    print(f"  无 line_num 节点总数: {total_no_line_num}")
    print(f"  超大节点总数: {total_oversized}")
    
    # 保存详细结果到文件
    with open(os.path.join(base_path, 'pageindex_quality_analysis.json'), 'w', encoding='utf-8') as f:
        json.dump(results, f, ensure_ascii=False, indent=2)
    print(f"\n详细结果已保存到: {os.path.join(base_path, 'pageindex_quality_analysis.json')}")

if __name__ == '__main__':
    main()

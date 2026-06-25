from pathlib import Path

from build_pageidex_md_insurance import (
    Heading,
    build_tree,
    extract_insurance_headings,
    extract_node_text,
    load_question_keywords,
    preprocess_markdown,
    write_node_ids,
)


def test_load_question_keywords_contains_fixed_terms(tmp_path):
    q = tmp_path / "q.json"
    q.write_text('[{"question":"身故保险金","options":{"A":"免赔额"}}]', encoding="utf-8")
    kws = load_question_keywords(q)
    assert "身故保险金" in kws
    assert "免赔额" in kws
    # 固定词表项
    assert "等待期" in kws and "保单贷款" in kws and "退保" in kws


def test_preprocess_preserves_line_count_and_cleans():
    src = "# 标题\n![img](x.png) 正文\n行 <sup>1</sup> 内容\n```\n# 伪标题\n```\n"
    out = preprocess_markdown(src)
    assert len(out) == len(src.split("\n"))  # 不变式
    assert all(not line.startswith("![") for line in out)  # 图片标记去除
    assert "<sup>" not in "".join(out)  # sup 去标签留文
    assert any("伪标题" in line for line in out)  # 代码块内容保留


def test_preprocess_keeps_line_numbers_aligned():
    src = "a\nb\nc\n"
    out = preprocess_markdown(src)
    assert out[2] == "c"  # 第 3 行仍是 c


def test_headings_atx_and_clause_num_and_cn():
    lines = [
        "# 平安智盈金生养老保险条款",  # 1 ATX level1
        "## 1.1 保险责任",  # 2 ATX level2
        "1.1.6 身故保险金",  # 3 clause_num level5 (深度3)
        "第二条 责任免除",  # 4 clause_cn level3
        "附表 1：计划表",  # 5 appendix level2
    ]
    hs = extract_insurance_headings(lines)
    levels = [(h.title, h.level, h.source) for h in hs]
    assert levels[0][1] == 1 and levels[0][2] == "atx"
    assert levels[1][1] == 2 and levels[1][2] == "atx"
    assert levels[2][1] == 5 and levels[2][2] == "clause_num"
    assert levels[3][1] == 3 and levels[3][2] == "clause_cn"
    assert levels[4][1] == 2 and levels[4][2] == "appendix"
    assert all(h.line_num == idx + 1 for idx, h in enumerate(hs))


def test_headings_bare_keyword_uses_prev_level_plus_one():
    lines = [
        "# 产品条款",  # level1
        "责任免除",  # bare keyword, level = 1+1 = 2
        "释义",  # bare keyword, level = 2+1 = 3
    ]
    hs = extract_insurance_headings(lines)
    assert hs[1].source == "keyword" and hs[1].level == 2
    assert hs[2].source == "keyword" and hs[2].level == 3


def test_headings_skip_code_block_and_directory_with_spaces():
    # 真实 5.md 目录标题带空格："阅 读 指 引"
    lines = [
        "## 阅 读 指 引",  # 目录区起点（标题自身不产出节点）
        "1.1 保险责任",  # 目录内，不产出
        "# 正文标题",  # 目录区结束（产出）
        "1.1 保险责任",  # 正文，产出
        "```",
        "## 伪标题",  # 代码块内，不产出
        "```",
    ]
    hs = extract_insurance_headings(lines)
    titles = [h.title for h in hs]
    assert titles == ["正文标题", "1.1 保险责任"]


def _nodes(lines):
    return extract_insurance_headings(lines)


def test_build_tree_and_node_ids_dfs_from_zero():
    lines = ["# 根", "## 1.1 保险责任", "正文A", "1.1.6 身故保险金", "正文B"]
    hs = _nodes(lines)
    flat = extract_node_text(hs, lines)
    tree = build_tree(flat)
    write_node_ids(tree)
    assert tree[0]["node_id"] == "0000"
    assert tree[0]["nodes"][0]["node_id"] == "0001"
    assert tree[0]["nodes"][0]["nodes"][0]["node_id"] == "0002"
    leaf = tree[0]["nodes"][0]["nodes"][0]
    assert "nodes" not in leaf
    assert "身故保险金" in leaf["text"]


def test_build_tree_duplicate_root_merged():
    # 模拟 6.md：同名 # 一级标题出现两次
    lines = ["# 太保团体百万医疗条款", "正文X", "# 太保团体百万医疗条款", "正文Y"]
    tree = build_tree(extract_node_text(_nodes(lines), lines))
    assert len(tree) == 1  # 合并为单根
    combined = tree[0]["text"] + "".join(n["text"] for n in tree[0].get("nodes", []))
    assert "正文X" in combined and "正文Y" in combined  # 后续内容并入根


def test_build_tree_appendix_as_level1():
    # 模拟 8.md：第二个不同 # 一级标题 → 附录 level1 节点
    lines = ["# 营运交通意外险条款", "正文主", "# 人身保险伤残评定代码", "附录正文"]
    tree = build_tree(extract_node_text(_nodes(lines), lines))
    roots = [n for n in tree]
    assert len(roots) == 2
    assert roots[1]["title"].startswith("附：")


def test_build_tree_empty_fallback():
    lines = ["无任何标题的纯文本行"]
    tree = build_tree(extract_node_text(_nodes(lines), lines))
    write_node_ids(tree)
    assert len(tree) == 1
    assert tree[0]["node_id"] == "0000"
    assert "纯文本" in tree[0]["text"]




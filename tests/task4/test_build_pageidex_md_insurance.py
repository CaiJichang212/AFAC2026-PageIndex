import json
from pathlib import Path

from build_pageidex_md_insurance import (
    Heading,
    build_doc_description,
    build_tree,
    convert_all,
    convert_one,
    extract_insurance_headings,
    extract_node_text,
    load_question_keywords,
    preprocess_markdown,
    summarize_node,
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


def test_summarize_leaf_under_300_chars_and_has_keywords():
    node = {
        "title": "1.1.6 身故保险金",
        "text": "若被保险人身故，我们按保单账户价值给付身故保险金。" * 20,
    }
    summarize_node(node, {"身故保险金", "保单账户价值"})
    assert "身故保险金" in node["summary"]
    assert len(node["summary"]) <= 300
    assert "summary" in node and "nodes" not in node


def test_summarize_nonleaf_writes_prefix_summary():
    node = {
        "title": "1.1 保险责任",
        "text": "本节规定保险责任范围。",
        "nodes": [{"title": "1.1.6 身故保险金"}, {"title": "1.1.7 失能护理"}],
    }
    summarize_node(node, {"保险责任"})
    assert "prefix_summary" in node
    assert "身故保险金" in node["prefix_summary"]


def test_summarize_leaf_falls_back_to_front_sentences():
    # 无关键词命中时，summary 应保留前若干句而非仅标题
    node = {"title": "5.5 宣告死亡处理", "text": "本条规定的处理流程如下。被保险人下落不明需经法院宣告死亡。其他补充说明。"}
    summarize_node(node, {"身故保险金"})  # 关键词不在 text 中
    assert node["summary"] != "5.5 宣告死亡处理"
    assert "宣告死亡" in node["summary"]
    assert len(node["summary"]) <= 300



def test_doc_description_format_and_appendix():
    structure = [{"title": "平安e生保条款", "text": "免赔额 等待期", "nodes": []}]
    desc = build_doc_description("5", structure, {"免赔额", "等待期"}, has_appendix=False)
    assert desc.startswith("平安e生保条款")
    assert "免赔额" in desc and "等待期" in desc
    assert len(desc) <= 120
    desc2 = build_doc_description("8", structure, {"免赔额"}, has_appendix=True)
    assert "含附录" in desc2


def test_convert_one_writes_structure_json(tmp_path):
    md = tmp_path / "1.md"
    md.write_text("# 平安智盈金生\n## 1.1 保险责任\n身故保险金内容\n", encoding="utf-8")
    out = tmp_path / "out"
    entry = convert_one(md, {"身故保险金", "保险责任"}, out)
    assert entry["doc_id"] == "1"
    assert entry["node_count"] >= 1
    data = json.loads((out / "1_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "1"
    assert data["line_count"] >= 3
    assert isinstance(data["structure"], list) and data["structure"]
    assert data["structure"][0]["node_id"] == "0000"


def test_convert_all_writes_manifest_and_stats(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "1.md").write_text("# A\n## 1.1 保险责任\n免赔额\n", encoding="utf-8")
    (src / "2.md").write_text("# B\n等待期\n", encoding="utf-8")
    q = tmp_path / "q.json"
    q.write_text('[{"question":"免赔额","options":{"A":"等待期"}}]', encoding="utf-8")
    out = tmp_path / "out"
    convert_all(src, q, out)
    assert (out / "1_structure.json").exists() and (out / "2_structure.json").exists()
    manifest = json.loads((out / "_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["documents"]) == 2
    stats = json.loads((out / "_stats.json").read_text(encoding="utf-8"))
    assert "免赔额" in stats["keyword_coverage"]






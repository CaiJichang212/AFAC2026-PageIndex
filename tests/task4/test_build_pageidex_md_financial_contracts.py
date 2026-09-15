import json

from build_pageidex_md_financial_contracts import (
    build_doc_description,
    build_tree,
    convert_all,
    convert_one,
    extract_financial_headings,
    extract_node_text,
    load_question_keywords,
    preprocess_markdown,
    summarize_node,
    write_node_ids,
)


def test_load_question_keywords_extracts_financial_contract_terms(tmp_path):
    q = tmp_path / "questions.json"
    q.write_text(json.dumps([
        {
            "question": "对比发行金额、主体信用评级和资产负债率，判断是否存在违约责任条款。",
            "options": {
                "A": "本期债券发行金额不超过 10 亿元",
                "B": "注册金额为 180 亿元",
                "C": "转股价格向下修正条款",
            },
        }
    ], ensure_ascii=False), encoding="utf-8")
    kws = load_question_keywords(q)
    assert "发行金额" in kws
    assert "主体信用评级" in kws
    assert "资产负债率" in kws
    assert "违约责任" in kws
    assert "10 亿元" in kws
    assert "180 亿元" in kws
    assert "转股价格向下修正" in kws


def test_preprocess_preserves_line_count_and_extracts_table_text():
    src = "# 标题\n![img](x.png) 正文\n行 <sup>1</sup> 内容\n<table><tr><td>发行人</td><td>A公司</td></tr></table>"
    out = preprocess_markdown(src)
    assert len(out) == len(src.split("\n"))
    assert "![" not in "".join(out)
    assert "<sup>" not in "".join(out)
    assert "发行人 A公司" in out[3]


def test_extract_headings_skips_directory_and_recovers_body_sections():
    lines = [
        "# 广东省广晟控股集团有限公司",
        "# 科技创新公司债券（第一期）",
        "## 募集说明书",
        "## 目录",
        "第一节 风险提示及说明....12",
        "一、发行人概况....36",
        "## 第一节 风险提示及说明",
        "## 一、与本期债券相关的投资风险",
        "## （一）利率风险",
        "## 1、偿付风险",
    ]
    hs, meta = extract_financial_headings(lines)
    titles = [h.title for h in hs]
    assert "目录" not in titles
    assert "第一节 风险提示及说明....12" not in titles
    assert "广东省广晟控股集团有限公司" in titles
    assert "科技创新公司债券（第一期）" in titles
    assert "募集说明书" in titles
    assert "第一节 风险提示及说明" in titles
    assert "一、与本期债券相关的投资风险" in titles
    assert "（一）利率风险" in titles
    assert "1、偿付风险" in titles
    assert meta["skipped_sections"]["directory"] == 1
    assert 5 in meta["skip_line_nums"] and 6 in meta["skip_line_nums"]


def test_extract_cover_table_key_value_headings():
    lines = [
        "# 募集说明书",
        "<table><tr><td>本期债券发行金额</td><td>不超过10亿元(含10亿元)</td></tr><tr><td>发行人</td><td>广东省广晟控股集团有限公司</td></tr><tr><td>主体信用评级/债项信用评级</td><td>AAA/-</td></tr></table>",
        "## 声明",
    ]
    hs, _ = extract_financial_headings(lines)
    titles = [h.title for h in hs]
    assert "本期债券发行金额：不超过10亿元(含10亿元)" in titles
    assert "发行人：广东省广晟控股集团有限公司" in titles
    assert "主体信用评级/债项信用评级：AAA/-" in titles
    table_nodes = [h for h in hs if h.source == "cover_table"]
    assert all(h.level == 2 for h in table_nodes)
    assert all(h.text for h in table_nodes)


def test_build_tree_merges_adjacent_root_titles_and_writes_ids():
    lines = [
        "# 广东省广晟控股集团有限公司",
        "# 科技创新公司债券（第一期）",
        "## 募集说明书",
        "## 第一节 风险提示及说明",
        "正文A",
        "## 一、与本期债券相关的投资风险",
        "正文B",
    ]
    hs, meta = extract_financial_headings(lines)
    flat = extract_node_text(hs, lines, meta["skip_line_nums"])
    tree = build_tree(flat, "text01")
    write_node_ids(tree)
    assert len(tree) == 1
    assert tree[0]["title"] == "广东省广晟控股集团有限公司"
    assert "科技创新公司债券（第一期）" in tree[0]["text"]
    assert tree[0]["node_id"] == "0000"
    assert tree[0]["nodes"][0]["node_id"] == "0001"


def test_summarize_leaf_prioritizes_contract_keywords_and_numbers():
    node = {
        "title": "违约责任",
        "text": "普通描述。违约利息计算公式包含 150% 的惩罚系数。发行人主体信用评级为 AAA。",
    }
    summarize_node(node, {"违约责任", "150%", "主体信用评级", "AAA"})
    assert "summary" in node
    assert "150%" in node["summary"]
    assert "AAA" in node["summary"]
    assert len(node["summary"]) <= 300
    assert "nodes" not in node


def test_summarize_nonleaf_writes_prefix_summary():
    node = {
        "title": "本次发行基本情况",
        "text": "本节披露发行规模和信用评级。",
        "nodes": [{"title": "发行规模"}, {"title": "评级事项"}],
    }
    summarize_node(node, {"发行规模", "信用评级"})
    assert "prefix_summary" in node
    assert "发行规模" in node["prefix_summary"]
    assert len(node["prefix_summary"]) <= 400


def test_build_doc_description_uses_root_and_key_terms():
    structure = [{"title": "2026年度中国铁路建设债券", "text": "发行人 中国国家铁路集团有限公司 注册金额 3,000亿元 主体评级 AAA", "nodes": []}]
    desc = build_doc_description("text13", structure, {"发行人", "注册金额", "主体评级", "3,000亿元"})
    assert desc.startswith("2026年度中国铁路建设债券")
    assert "注册金额" in desc
    assert len(desc) <= 120


def test_convert_one_writes_financial_structure_json(tmp_path):
    md = tmp_path / "text01.md"
    md.write_text(
        "# 广东省广晟控股集团有限公司\n"
        "# 科技创新公司债券（第一期）\n"
        "<table><tr><td>本期债券发行金额</td><td>不超过10亿元(含10亿元)</td></tr><tr><td>主体信用评级/债项信用评级</td><td>AAA/-</td></tr></table>\n"
        "## 目录\n第一节 风险提示及说明....12\n"
        "## 第一节 风险提示及说明\n发行人主体信用等级为AAA。\n",
        encoding="utf-8",
    )
    out = tmp_path / "out"
    entry = convert_one(md, {"发行金额", "主体信用评级", "AAA", "10亿元"}, out)
    assert entry["doc_id"] == "text01"
    assert entry["node_count"] >= 3
    data = json.loads((out / "text01_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "text01"
    assert data["structure"][0]["node_id"] == "0000"
    blob = json.dumps(data["structure"], ensure_ascii=False)
    assert "目录" not in blob
    assert "第一节 风险提示及说明....12" not in blob
    assert "不超过10亿元" in blob
    assert "AAA" in blob


def test_convert_all_writes_manifest_stats_and_quality(tmp_path):
    src = tmp_path / "md"
    src.mkdir()
    (src / "text01.md").write_text("# A公司\n<table><tr><td>发行人</td><td>A公司</td></tr></table>\n## 发行概况\n发行金额 10 亿元\n", encoding="utf-8")
    (src / "text02.md").write_text("# B公司\n## 违约责任\n违约利息 150%\n", encoding="utf-8")
    q = tmp_path / "questions.json"
    q.write_text('[{"question":"发行人 发行金额 10 亿元 违约责任 150%","options":{}}]', encoding="utf-8")
    out = tmp_path / "out"
    convert_all(src, q, out)
    assert (out / "text01_structure.json").exists()
    assert (out / "text02_structure.json").exists()
    manifest = json.loads((out / "_manifest.json").read_text(encoding="utf-8"))
    stats = json.loads((out / "_stats.json").read_text(encoding="utf-8"))
    assert len(manifest["documents"]) == 2
    assert "keyword_coverage" in stats
    assert "documents" in stats
    assert "quality_warnings" in stats


def test_main_cli_converts_tmp_dataset(tmp_path, monkeypatch):
    from build_pageidex_md_financial_contracts import main

    src = tmp_path / "md"
    src.mkdir()
    (src / "text01.md").write_text("# A公司\n## 发行概况\n发行金额 10 亿元\n", encoding="utf-8")
    q = tmp_path / "questions.json"
    q.write_text('[{"question":"发行金额 10 亿元","options":{}}]', encoding="utf-8")
    out = tmp_path / "out"
    monkeypatch.setattr("sys.argv", ["prog", "--input-dir", str(src), "--questions-path", str(q), "--output-dir", str(out)])
    main()
    assert (out / "text01_structure.json").exists()

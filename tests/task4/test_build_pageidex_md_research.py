import json
from pathlib import Path

from build_pageidex_md_research import load_question_keywords


def test_load_question_keywords_extracts_research_terms(tmp_path):
    q = tmp_path / "research_questions.json"
    q.write_text(json.dumps([
        {
            "question": "关于 2030 年全球光通信市场规模和银行 IT 市场规模，以下说法正确的是？",
            "options": {
                "A": "2030 年全球光通信市场规模预计达到 900 亿美元",
                "B": "2025 年金融信创市场规模预计接近 2500 亿元"
            }
        }
    ], ensure_ascii=False), encoding="utf-8")
    kws = load_question_keywords(q)
    assert "2030 年" in kws
    assert "900 亿美元" in kws
    assert "2500 亿元" in kws
    assert "光通信" in kws  # 白名单命中
    assert "银行 IT" in kws
    assert "正确的是" not in kws


def test_load_question_keywords_empty_list_returns_empty(tmp_path):
    q = tmp_path / "empty.json"
    q.write_text("[]", encoding="utf-8")
    kws = load_question_keywords(q)
    assert kws == set()


def test_load_question_keywords_missing_file_returns_empty(tmp_path):
    kws = load_question_keywords(tmp_path / "nonexistent.json")
    assert kws == set()


def test_load_question_keywords_invalid_json_returns_empty(tmp_path):
    q = tmp_path / "bad.json"
    q.write_text("not json", encoding="utf-8")
    kws = load_question_keywords(q)
    assert kws == set()


def test_load_question_keywords_case_insensitive_english_terms(tmp_path):
    q = tmp_path / "q.json"
    q.write_text('[{"question":"AI 和 ROE 指标","options":{"A":"CAGR 增长"}}]', encoding="utf-8")
    kws = load_question_keywords(q)
    assert "AI" in kws
    assert "ROE" in kws
    assert "CAGR" in kws


def test_load_question_keywords_single_dict_not_list(tmp_path):
    q = tmp_path / "q.json"
    q.write_text('{"question":"2025 年市场规模","options":{"A":"900 亿美元"}}', encoding="utf-8")
    kws = load_question_keywords(q)
    assert "2025 年" in kws
    assert "900 亿美元" in kws


from build_pageidex_md_research import preprocess_markdown


def test_preprocess_preserves_line_count_and_cleans_markdown():
    src = "# 标题\n![img](x.png) 图1：光模块出口\n行 <sup>1</sup> 内容\nA\u3000B\n"
    out = preprocess_markdown(src)
    assert len(out) == len(src.split("\n"))
    assert "![" not in "".join(out)
    assert "图1：光模块出口" in out[1]
    assert "<sup>" not in "".join(out)
    assert out[3] == "A B"


def test_preprocess_cover_table_drops_contact_noise_but_keeps_line():
    src = "<table><tr><td>姓名</td><td>电话</td><td>邮箱</td></tr><tr><td>张三</td><td>021</td><td>a@b.com</td></tr></table>\n# 标题"
    out = preprocess_markdown(src)
    assert len(out) == 2
    assert out[0] == ""
    assert out[1] == "# 标题"


def test_preprocess_body_table_keeps_numeric_cells():
    src = "# 标题\n正文\n<table><tr><td>年份</td><td>市场规模</td></tr><tr><td>2030 年</td><td>900 亿美元</td></tr></table>"
    out = preprocess_markdown(src)
    assert "2030 年" in out[2]
    assert "900 亿美元" in out[2]


def test_preprocess_empty_input_returns_single_line():
    out = preprocess_markdown("")
    assert out == [""]


def test_preprocess_image_only_line_becomes_empty():
    out = preprocess_markdown("![img](x.png)")
    assert out == [""]


def test_preprocess_empty_table_returns_empty_line():
    out = preprocess_markdown("<table></table>")
    assert out == [""]


def test_preprocess_cover_table_with_registration_number():
    src = '<table><tr><td>登记编号</td><td>S0880515050001</td></tr></table>\n# 标题'
    out = preprocess_markdown(src)
    assert out[0] == ""
    assert out[1] == "# 标题"


from build_pageidex_md_research import extract_research_headings


def test_extract_headings_skips_directory_and_recovers_numbered_levels():
    lines = [
        "# 光模块行业延续高景气度",
        "# ——通信行业月报",
        "## 内容目录",
        "1. 行情回顾....5",
        "1.1. 指数情况....5",
        "## 1. 行情回顾",
        "正文",
        "## 1.1. 指数情况",
        "## 2.4.1. 光模块",
        "## 风险提示",
        "## 免责声明",
        "声明正文",
    ]
    hs, meta = extract_research_headings(lines)
    titles = [h.title for h in hs]
    assert titles == ["光模块行业延续高景气度", "——通信行业月报", "1. 行情回顾", "1.1. 指数情况", "2.4.1. 光模块", "风险提示"]
    assert [h.level for h in hs] == [1, 1, 2, 3, 4, 2]
    assert meta["skipped_sections"]["directory"] == 1
    assert meta["skipped_sections"]["legal"] == 1
    assert 4 in meta["skip_line_nums"] and 5 in meta["skip_line_nums"]
    assert 11 in meta["skip_line_nums"] and 12 in meta["skip_line_nums"]


def test_extract_headings_keeps_investment_points_and_report_intro():
    lines = ["# 主标题", "## 本报告导读：", "导读正文", "## 投资要点：", "要点正文"]
    hs, _ = extract_research_headings(lines)
    assert [h.title for h in hs] == ["主标题", "本报告导读", "投资要点"]
    assert [h.level for h in hs] == [1, 2, 2]


from build_pageidex_md_research import build_tree, extract_node_text, write_node_ids


def test_build_tree_merges_adjacent_root_titles_and_writes_ids():
    lines = [
        "# 大族激光（002008.SZ）",
        "# 消费电子与PCB双引擎发力，激光设备龙头再启征程",
        "## 一、深耕激光装备赛道，进入新一轮成长周期",
        "正文A",
        "## 1.1平台型激光设备龙头，构建多元业务版图",
        "正文B",
    ]
    hs, meta = extract_research_headings(lines)
    flat = extract_node_text(hs, lines, meta["skip_line_nums"])
    tree = build_tree(flat, "pack2_text18")
    write_node_ids(tree)
    assert len(tree) == 1
    assert tree[0]["title"] == "大族激光（002008.SZ）"
    assert "消费电子与PCB双引擎发力" in tree[0]["text"]
    assert tree[0]["node_id"] == "0000"
    assert tree[0]["nodes"][0]["node_id"] == "0001"
    assert tree[0]["nodes"][0]["nodes"][0]["node_id"] == "0002"


def test_build_tree_empty_fallback_uses_doc_id():
    tree = build_tree([], "pack2_text99")
    write_node_ids(tree)
    assert tree[0]["title"] == "pack2_text99"
    assert tree[0]["node_id"] == "0000"


from build_pageidex_md_research import build_doc_description, summarize_node


def test_summarize_leaf_prioritizes_numeric_keyword_sentences():
    node = {
        "title": "2.4.1. 光模块",
        "text": "普通描述。TrendForce 预计 2026 年 AI 光模块市场规模将达到 260 亿美元，同比+57%。Lumentum 预计 2030 年光通信市场规模将达到 900 亿美元。"
    }
    summarize_node(node, {"AI", "光模块", "2030 年", "900 亿美元"})
    assert "summary" in node
    assert "900 亿美元" in node["summary"]
    assert len(node["summary"]) <= 300
    assert "nodes" not in node


def test_summarize_nonleaf_writes_prefix_summary():
    node = {
        "title": "2. 行业跟踪",
        "text": "本章跟踪 ICT 市场与光模块。",
        "nodes": [{"title": "2.4.1. 光模块"}, {"title": "2.4.2. 服务器"}],
    }
    summarize_node(node, {"ICT", "光模块"})
    assert "prefix_summary" in node
    assert "2.4.1. 光模块" in node["prefix_summary"]
    assert len(node["prefix_summary"]) <= 400


def test_build_doc_description_uses_root_and_keywords():
    structure = [{"title": "光模块行业延续高景气度", "text": "2030 年 900 亿美元 光模块", "nodes": []}]
    desc = build_doc_description("pack2_text11", structure, {"2030 年", "900 亿美元", "光模块"})
    assert desc.startswith("光模块行业延续高景气度")
    assert "光模块" in desc
    assert len(desc) <= 120


import json

from build_pageidex_md_research import convert_all, convert_one


def test_convert_one_writes_research_structure_json(tmp_path):
    md = tmp_path / "pack2_text11.md"
    md.write_text("# 光模块行业延续高景气度\n## 内容目录\n1. 行情回顾....5\n## 1. 行情回顾\n2030 年光通信市场规模将达到 900 亿美元。\n## 免责声明\n声明。\n", encoding="utf-8")
    out = tmp_path / "out"
    entry = convert_one(md, {"2030 年", "900 亿美元", "光模块"}, out)
    assert entry["doc_id"] == "pack2_text11"
    assert entry["node_count"] >= 2
    data = json.loads((out / "pack2_text11_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "pack2_text11"
    assert data["structure"][0]["node_id"] == "0000"
    titles = json.dumps(data["structure"], ensure_ascii=False)
    assert "内容目录" not in titles
    assert "免责声明" not in titles
    assert "声明。" not in titles
    assert "900 亿美元" in titles


def test_convert_all_writes_manifest_stats_and_quality(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "pack2_text01.md").write_text("# A\n## 投资要点\n银行 IT 2500 亿元\n", encoding="utf-8")
    (src / "pack2_text02.md").write_text("# B\n## 风险提示\nAI RFID 56%\n", encoding="utf-8")
    q = tmp_path / "q.json"
    q.write_text('[{"question":"银行 IT 2500 亿元 RFID 56%","options":{}}]', encoding="utf-8")
    out = tmp_path / "out"
    convert_all(src, q, out)
    manifest = json.loads((out / "_manifest.json").read_text(encoding="utf-8"))
    stats = json.loads((out / "_stats.json").read_text(encoding="utf-8"))
    assert len(manifest["documents"]) == 2
    assert "keyword_coverage" in stats
    assert "documents" in stats
    assert "quality_warnings" in stats


from build_pageidex_md_research import main


def test_main_cli_converts_tmp_dataset(tmp_path):
    src = tmp_path / "md"
    src.mkdir()
    (src / "pack2_text01.md").write_text("# 主标题\n## 投资要点\n2025 年金融信创市场规模预计接近 2500 亿元。\n", encoding="utf-8")
    q = tmp_path / "questions.json"
    q.write_text('[{"question":"2025 年金融信创市场规模预计接近 2500 亿元","options":{}}]', encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["--input-dir", str(src), "--questions", str(q), "--output-dir", str(out)])
    assert rc == 0
    data = json.loads((out / "pack2_text01_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "pack2_text01"
    assert "2500 亿元" in json.dumps(data, ensure_ascii=False)

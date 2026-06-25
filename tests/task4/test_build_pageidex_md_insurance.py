from pathlib import Path

from build_pageidex_md_insurance import load_question_keywords, preprocess_markdown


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


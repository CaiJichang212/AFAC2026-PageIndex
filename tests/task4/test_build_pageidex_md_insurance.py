from pathlib import Path

from build_pageidex_md_insurance import load_question_keywords


def test_load_question_keywords_contains_fixed_terms(tmp_path):
    q = tmp_path / "q.json"
    q.write_text('[{"question":"身故保险金","options":{"A":"免赔额"}}]', encoding="utf-8")
    kws = load_question_keywords(q)
    assert "身故保险金" in kws
    assert "免赔额" in kws
    # 固定词表项
    assert "等待期" in kws and "保单贷款" in kws and "退保" in kws

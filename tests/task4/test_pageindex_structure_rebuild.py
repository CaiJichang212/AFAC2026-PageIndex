"""Tests for the pageindex structure rebuild tool.

The fixture documents are tiny synthetic dictionaries (no real PDFs) crafted so
that the rule-based scanner finds at least 2 level-1 nodes per domain.
"""

from __future__ import annotations

import json
from pathlib import Path

from task4_insurance.pageindex_structure_rebuild import (
    rebuild_doc_structure,
    rebuild_workspace,
)


def _doc(pages: list[tuple[int, str]]) -> dict:
    return {
        "type": "fake",
        "doc_name": "fixture",
        "page_count": max(p[0] for p in pages),
        "pages": [{"page": p, "content": c} for p, c in pages],
        "structure": [
            {"title": f"p{p}", "summary": "", "start_index": p, "end_index": p}
            for p, _ in pages
        ],
    }


def test_rebuild_financial_reports_recognises_sections():
    doc = _doc([
        (1, "重要提示\n本年度报告概述"),
        (2, "公司简介\n公司主营业务"),
        (3, "经营情况讨论与分析\n本年度业绩"),
        (4, "利润分配预案\n每10股派5元"),
    ])
    out = rebuild_doc_structure(doc, "financial_reports")
    assert out["_rebuild"]["rebuilt"] is True
    structure = out["structure"]
    titles = [n["title"] for n in structure]
    assert any("重要提示" in t for t in titles)
    assert all(n["start_index"] <= n["end_index"] for n in structure)


def test_rebuild_regulatory_recognises_chapter_and_clause():
    doc = _doc([
        (1, "第一章 总则"),
        (2, "第一条 本办法适用于……"),
        (3, "第二条 ……"),
        (4, "第二章 分则"),
        (5, "第三条 ……"),
    ])
    out = rebuild_doc_structure(doc, "regulatory")
    assert out["_rebuild"]["rebuilt"] is True
    structure = out["structure"]
    chapters = [n for n in structure if "章" in n["title"]]
    assert len(chapters) >= 2


def test_rebuild_returns_unchanged_when_no_headings():
    doc = _doc([(1, "封面页\n纯目录"), (2, "释义页 没有可识别标题")])
    out = rebuild_doc_structure(doc, "financial_reports")
    assert out["_rebuild"]["rebuilt"] is False
    # 结构未被替换
    assert out["structure"] == doc["structure"]


def test_rebuild_workspace_dry_run_does_not_write(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    target = ws / "abc.json"
    target.write_text(json.dumps(_doc([
        (1, "第一章 总则"),
        (2, "第二章 分则"),
    ]), ensure_ascii=False), encoding="utf-8")
    summary = rebuild_workspace("regulatory", ws, dry_run=True)
    assert summary["abc.json"]["rebuilt"] is True
    # dry-run 时文件不应被改动
    on_disk = json.loads(target.read_text(encoding="utf-8"))
    assert on_disk["structure"][0]["title"].startswith("p1")


def test_rebuild_workspace_writes_with_backup(tmp_path: Path):
    ws = tmp_path / "ws"
    ws.mkdir()
    target = ws / "abc.json"
    target.write_text(json.dumps(_doc([
        (1, "第一章 总则"),
        (2, "第二章 分则"),
        (3, "第三章 附则"),
    ]), ensure_ascii=False), encoding="utf-8")
    rebuild_workspace("regulatory", ws, dry_run=False)
    on_disk = json.loads(target.read_text(encoding="utf-8"))
    titles = [n["title"] for n in on_disk["structure"]]
    assert any("第一章" in t for t in titles)
    # 备份应存在
    assert (ws / "abc.json.bak").exists()

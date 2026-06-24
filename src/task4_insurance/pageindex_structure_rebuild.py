"""Rebuild the multi-level `structure` field for non-insurance PageIndex docs.

When the original PageIndex adapter wrote ``parser_version=logical-pages-v1``,
the structure for financial_reports / financial_contracts / regulatory /
research collapsed to a flat per-page list, which neutralised the BM25
tree-score signal during retrieval. This module reads the existing workspace
JSON, scans page-level text for chapter / clause markers, and writes a 1-2
level hierarchical structure back. The ``pages`` array is left untouched.

Failure mode: if fewer than two nodes are recognised, the file is **not**
overwritten — the existing flat structure is preserved.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

from .config import AppConfig


_DOMAIN_PATTERNS: dict[str, list[re.Pattern[str]]] = {
    "financial_reports": [
        re.compile(r"^(?P<title>(?:重要提示|公司简介|经营情况讨论|财务报表|股东.{0,15}情况|利润分配|股份回购|审计报告|风险因素|主要会计数据|主要财务指标).*)$"),
        re.compile(r"^第[一二三四五六七八九十百]+节\s*[\u4e00-\u9fa5A-Za-z0-9].*$"),
    ],
    "financial_contracts": [
        re.compile(r"^(?P<title>(?:释义|风险因素|发行概况|本次发行的基本情况|受托管理|资信状况|本期债券|发行人|增信情况|主体信用评级|偿债保障|募集资金).*)$"),
        re.compile(r"^第[一二三四五六七八九十百]+节\s*[\u4e00-\u9fa5A-Za-z0-9].*$"),
    ],
    "regulatory": [
        re.compile(r"^第[一二三四五六七八九十百]+章\s*[\u4e00-\u9fa5A-Za-z0-9].*$"),
        re.compile(r"^第[一二三四五六七八九十百千]+条(?:\s+|\Z).*$"),
        re.compile(r"^第[一二三四五六七八九十百]+节\s*[\u4e00-\u9fa5A-Za-z0-9].*$"),
    ],
    "research": [
        re.compile(r"^(?P<title>(?:投资建议|核心观点|财务预测|风险提示|公司概况|盈利预测).*)$"),
        re.compile(r"^[一二三四五六七八九十]+、[\u4e00-\u9fa5A-Za-z0-9].*$"),
    ],
}


@dataclass
class _HeadingHit:
    page: int
    title: str
    level: int  # 1 = chapter / heading; 2 = section / clause


def _scan_headings(domain: str, pages: list[dict]) -> list[_HeadingHit]:
    patterns = _DOMAIN_PATTERNS.get(domain) or []
    if not patterns:
        return []
    hits: list[_HeadingHit] = []
    for page in pages:
        page_no = int(page.get("page") or 0)
        if page_no <= 0:
            continue
        content = str(page.get("content") or "")
        for line in (line.strip() for line in content.splitlines()):
            if not line or len(line) > 60:
                continue
            for level, pattern in enumerate(patterns, start=1):
                if pattern.match(line):
                    hits.append(_HeadingHit(page=page_no, title=line[:60], level=level))
                    break
    # de-duplicate adjacent identical (page, title)
    deduped: list[_HeadingHit] = []
    for hit in hits:
        if deduped and deduped[-1].page == hit.page and deduped[-1].title == hit.title:
            continue
        deduped.append(hit)
    return deduped


def _build_structure(hits: list[_HeadingHit], total_pages: int) -> list[dict]:
    """Turn a flat ordered list of heading hits into a 1-2 level structure list.

    Level-1 hits become parent nodes; subsequent level-2 hits attach to the
    nearest preceding level-1 node. ``end_index`` is filled by looking at the
    next node's ``start_index`` minus one (or ``total_pages`` for the last).
    """

    if len(hits) < 2:
        return []
    parents: list[dict] = []
    current: dict | None = None
    for hit in hits:
        node = {
            "title": hit.title,
            "summary": "",
            "start_index": hit.page,
            "end_index": hit.page,
        }
        if hit.level == 1 or current is None:
            node["nodes"] = []
            parents.append(node)
            current = node
        else:
            current.setdefault("nodes", []).append(node)
    # Backfill end_index for parents (sequential)
    for index, parent in enumerate(parents):
        next_start = parents[index + 1]["start_index"] if index + 1 < len(parents) else total_pages
        parent["end_index"] = max(parent["start_index"], next_start - 1)
        children = parent.get("nodes") or []
        for cindex, child in enumerate(children):
            child_next = children[cindex + 1]["start_index"] if cindex + 1 < len(children) else parent["end_index"]
            child["end_index"] = max(child["start_index"], child_next - 1)
    return parents


def rebuild_doc_structure(doc_payload: dict, domain: str) -> dict:
    """Pure function: returns a copy of ``doc_payload`` with a new structure when possible.

    The returned dict also carries ``_rebuild = {"rebuilt": bool, "reason": str, "node_count": int}``
    for the caller to decide whether to persist.
    """

    pages = doc_payload.get("pages") or []
    if not isinstance(pages, list) or not pages:
        return {**doc_payload, "_rebuild": {"rebuilt": False, "reason": "no pages", "node_count": 0}}
    total_pages = max(int(p.get("page") or 0) for p in pages)
    hits = _scan_headings(domain, pages)
    structure = _build_structure(hits, total_pages)
    if len(structure) < 2:
        return {**doc_payload, "_rebuild": {"rebuilt": False, "reason": "headings<2", "node_count": len(structure)}}
    new_payload = {**doc_payload, "structure": structure}
    new_payload["_rebuild"] = {"rebuilt": True, "reason": "ok", "node_count": len(structure)}
    return new_payload


def rebuild_workspace(domain: str, workspace_dir: Path, *, dry_run: bool = True) -> dict:
    """Rebuild every doc JSON in ``workspace_dir`` (excluding _meta.json).

    Returns a summary mapping ``filename -> {rebuilt, reason, node_count}``.
    """

    workspace_dir = Path(workspace_dir)
    summary: dict[str, dict] = {}
    for path in sorted(workspace_dir.glob("*.json")):
        if path.name == "_meta.json":
            continue
        original = json.loads(path.read_text(encoding="utf-8"))
        rebuilt = rebuild_doc_structure(original, domain)
        meta = rebuilt.pop("_rebuild")
        summary[path.name] = meta
        if not meta["rebuilt"]:
            continue
        if dry_run:
            continue
        backup = path.with_suffix(path.suffix + ".bak")
        if not backup.exists():
            shutil.copy2(path, backup)
        path.write_text(json.dumps(rebuilt, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Rebuild multi-level structure for a domain's PageIndex workspace.",
    )
    parser.add_argument("--domain", required=True, choices=sorted(_DOMAIN_PATTERNS.keys()))
    parser.add_argument("--dry-run", action="store_true", help="Preview without writing.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    config = AppConfig.default(domain=args.domain)
    summary = rebuild_workspace(args.domain, config.pageindex_workspace, dry_run=args.dry_run)
    rebuilt_count = sum(1 for s in summary.values() if s["rebuilt"])
    print(json.dumps({
        "domain": args.domain,
        "workspace": str(config.pageindex_workspace),
        "dry_run": args.dry_run,
        "rebuilt": rebuilt_count,
        "total": len(summary),
        "details": summary,
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

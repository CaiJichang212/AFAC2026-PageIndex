from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from .question_loader import Question


INSURANCE_SYNONYMS: dict[str, tuple[str, ...]] = {
    "保单贷款": ("保单贷款", "借款"),
    "借款": ("借款", "保单贷款"),
    "现金价值": ("现金价值",),
    "个人账户价值": ("个人账户价值",),
    "退保费用": ("退保费用",),
    "费用补偿原则": ("费用补偿原则", "费用补偿", "补偿原则"),
    "责任免除": ("责任免除",),
    "免赔额": ("免赔额",),
    "赔付": ("赔付", "赔偿", "补偿"),
    "住院": ("住院", "住院医疗"),
    "门急诊": ("门急诊", "门诊急诊"),
    "营运交通工具": ("营运交通工具",),
    "有效客票": ("有效客票",),
    "交通工具内": ("交通工具内",),
    "个人养老金": ("个人养老金", "个人养老金制度"),
}

IMPORTANT_TERMS = tuple(INSURANCE_SYNONYMS)


@dataclass(frozen=True)
class RetrievalSelection:
    doc_id: str
    pages: str
    reason: str


class StructureIndex(Protocol):
    def get_structure(self, doc_id: str):
        ...


def retrieve_evidence(question: Question, index: StructureIndex, *, per_doc_limit: int = 2) -> list[RetrievalSelection]:
    term_groups = build_term_groups(question)
    focus_terms = build_focus_terms(question)
    selections: list[RetrievalSelection] = []
    for doc_id in question.doc_ids:
        structure = index.get_structure(doc_id) or []
        if not isinstance(structure, list):
            continue

        page_count = max((int(node.get("end_index") or node.get("start_index") or 0) for node in structure), default=0)
        scored_nodes: list[tuple[int, int, list[str]]] = []
        priority_pages: dict[int, list[str]] = {}
        for node in structure:
            text = f"{node.get('title', '')}\n{node.get('summary', '')}"
            score, matched_terms = _score_node(text, term_groups)
            if score <= 0:
                score = 0
            start_page = int(node.get("start_index") or 0)
            for focus_term in focus_terms:
                if focus_term in text and start_page > 0:
                    priority_pages.setdefault(start_page, [])
                    if focus_term not in priority_pages[start_page]:
                        priority_pages[start_page].append(focus_term)
                    score += max(8, len(focus_term) * 2)
                    if focus_term not in matched_terms:
                        matched_terms.append(focus_term)
            if score > 0 and start_page > 0:
                scored_nodes.append((score, start_page, matched_terms))

        scored_nodes.sort(key=lambda item: (-item[0], item[1]))
        top_nodes = scored_nodes[:per_doc_limit]
        pages = sorted({page for _, start_page, _ in top_nodes for page in [start_page] if page > 0} | set(priority_pages))
        if not pages and page_count:
            pages = [1]

        if not pages:
            continue

        matched_terms = []
        for _, _, terms in top_nodes:
            for term in terms:
                if term not in matched_terms:
                    matched_terms.append(term)
        for terms in priority_pages.values():
            for term in terms:
                if term not in matched_terms:
                    matched_terms.append(term)
        expanded_pages = expand_page_window(pages, page_count=page_count, radius=1)
        reason = "命中术语：" + "、".join(matched_terms[:6]) if matched_terms else "未命中强特征，回退到首页附近页码"
        selections.append(RetrievalSelection(doc_id=doc_id, pages=expanded_pages, reason=reason))
    return selections


def expand_page_window(pages: list[int], *, page_count: int, radius: int = 1) -> str:
    expanded: set[int] = set()
    for page in pages:
        for candidate in range(page - radius, page + radius + 1):
            if 1 <= candidate <= page_count:
                expanded.add(candidate)
    return _compact_pages(sorted(expanded))


def build_term_groups(question: Question) -> list[tuple[str, ...]]:
    groups: list[tuple[str, ...]] = []
    seen: set[tuple[str, ...]] = set()

    for text in [question.question, *question.options.values()]:
        for phrase in _extract_product_names(text):
            group = (phrase,)
            if group not in seen:
                seen.add(group)
                groups.append(group)

        for phrase in _extract_parenthetical_phrases(text):
            group = (phrase,)
            if group not in seen:
                seen.add(group)
                groups.append(group)

        for term in IMPORTANT_TERMS:
            if term in text:
                group = INSURANCE_SYNONYMS[term]
                if group not in seen:
                    seen.add(group)
                    groups.append(group)

    if "个人账户价值" in question.question and "退保费用" in question.question:
        formula_group = ("现金价值", "个人账户价值", "退保费用")
        if formula_group not in seen:
            seen.add(formula_group)
            groups.append(formula_group)

    return groups


def build_focus_terms(question: Question) -> list[str]:
    terms: list[str] = []
    seen: set[str] = set()
    for text in [question.question, *question.options.values()]:
        for term in _extract_quoted_phrases(text) + _extract_parenthetical_phrases(text):
            if term in seen:
                continue
            seen.add(term)
            terms.append(term)
    return terms


def _score_node(text: str, term_groups: list[tuple[str, ...]]) -> tuple[int, list[str]]:
    score = 0
    matched_terms: list[str] = []
    normalized = _normalize(text)
    for group in term_groups:
        group_hits = [term for term in group if term and term in normalized]
        if not group_hits:
            continue
        if len(group) == 1:
            score += max(6, len(group_hits[0]))
        else:
            score += 4 * len(group_hits)
        for hit in group_hits:
            if hit not in matched_terms:
                matched_terms.append(hit)
    return score, matched_terms


def _extract_product_names(text: str) -> list[str]:
    candidates = []
    for match in re.findall(r"[一-龥A-Za-z0-9]+(?:险|保|金生|添盈|增益宝|e生保)", text):
        if len(match) >= 3 and match not in candidates:
            candidates.append(match)
    return candidates


def _extract_parenthetical_phrases(text: str) -> list[str]:
    candidates: list[str] = []
    for segment in re.findall(r"[（(]([^）)]+)[）)]", text):
        for chunk in re.split(r"[，,；;、。]|属于|可赔付|无关|按|以及|且", segment):
            chunk = chunk.strip()
            if not (2 <= len(chunk) <= 16):
                continue
            if not re.search(r"[一-龥]", chunk):
                continue
            if chunk not in candidates:
                candidates.append(chunk)
    return candidates


def _extract_quoted_phrases(text: str) -> list[str]:
    candidates: list[str] = []
    for phrase in re.findall(r"[“\"]([^”\"]+)[”\"]", text):
        phrase = phrase.strip()
        if 2 <= len(phrase) <= 16 and re.search(r"[一-龥]", phrase) and phrase not in candidates:
            candidates.append(phrase)
    return candidates


def _compact_pages(pages: list[int]) -> str:
    if not pages:
        return ""
    ranges: list[str] = []
    start = end = pages[0]
    for page in pages[1:]:
        if page == end + 1:
            end = page
            continue
        ranges.append(f"{start}-{end}" if start != end else str(start))
        start = end = page
    ranges.append(f"{start}-{end}" if start != end else str(start))
    return ",".join(ranges)


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()

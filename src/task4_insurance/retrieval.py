from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Protocol

from .domains import get_domain_spec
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
RISK_TERMS = (
    "责任免除",
    "保险责任",
    "宽限期",
    "效力中止",
    "不承担保险责任",
    "犹豫期",
    "退还保险费",
    "自杀",
    "酒后驾驶",
    "失能失智",
    "水管爆裂",
    "火灾",
    "门急诊",
    "门诊",
    "住院前后",
    "费用补偿",
    "补偿原则",
    "现金价值",
    "退保费用",
)


@dataclass(frozen=True)
class RetrievalProfile:
    name: str
    synonyms: dict[str, tuple[str, ...]]
    important_terms: tuple[str, ...]
    risk_terms: tuple[str, ...]
    priority_terms: tuple[str, ...]
    page_window_radius: int = 1


INSURANCE_PROFILE = RetrievalProfile(
    name="insurance",
    synonyms=INSURANCE_SYNONYMS,
    important_terms=tuple(INSURANCE_SYNONYMS),
    risk_terms=RISK_TERMS,
    priority_terms=tuple(),
)

FINANCIAL_REPORTS_PROFILE = RetrievalProfile(
    name="financial_reports",
    synonyms={
        "营业收入": ("营业收入", "营业总收入"),
        "归母净利润": ("归母净利润", "归属于上市公司股东的净利润"),
        "经营活动现金流": ("经营活动现金流", "经营活动产生的现金流量净额"),
        "研发投入": ("研发投入", "研发费用"),
        "研发占比": (
            "研发投入占营业收入比例",
            "研发费用占营业收入比例",
            "研发投入占营业收入的比例",
        ),
        "现金分红": ("现金分红", "每10股派发", "利润分配预案", "分红占净利润比例"),
        "股份回购": ("股份回购", "回购股份"),
        "比亚迪": ("比亚迪",),
        "宁德时代": ("宁德时代",),
        "中国建筑": ("中国建筑",),
        "美的集团": ("美的集团",),
        "中国移动": ("中国移动",),
        "招商银行": ("招商银行",),
    },
    important_terms=(
        "营业收入",
        "营业总收入",
        "归母净利润",
        "归属于上市公司股东的净利润",
        "经营活动产生的现金流量净额",
        "研发投入",
        "研发费用",
        "现金分红",
        "每10股派发",
        "利润分配预案",
        "分红占净利润比例",
        "股份回购",
        "主要会计数据和财务指标",
        "现金流量表",
        "合并现金流量表",
        "利润分配",
        "比亚迪",
        "宁德时代",
        "中国建筑",
        "美的集团",
        "中国移动",
        "招商银行",
    ),
    risk_terms=(
        "营业收入",
        "营业总收入",
        "归属于上市公司股东的净利润",
        "归母净利润",
        "经营活动产生的现金流量净额",
        "研发投入",
        "研发费用",
        "现金分红",
        "利润分配预案",
        "股份回购",
        "主要会计数据和财务指标",
        "同比",
        "同比增长",
        "增长",
        "下降",
    ),
    priority_terms=(
        "营业收入",
        "营业总收入",
        "归属于上市公司股东的净利润",
        "归母净利润",
        "经营活动产生的现金流量净额",
        "经营活动现金流",
        "筹资活动产生的现金流量净额",
        "投资活动产生的现金流量净额",
        "现金流量表",
        "合并现金流量表",
        "研发投入",
        "研发费用",
        "研发投入占营业收入比例",
        "研发费用占营业收入比例",
        "现金分红",
        "每10股派发",
        "利润分配预案",
        "分红占净利润比例",
        "股份回购",
        "回购股份",
        "主要会计数据和财务指标",
        "利润分配",
    ),
    page_window_radius=1,
)


_PROFILES: dict[str, RetrievalProfile] = {
    "insurance": INSURANCE_PROFILE,
    "financial_reports": FINANCIAL_REPORTS_PROFILE,
}


def _retrieval_profile(domain: str) -> RetrievalProfile:
    profile = _PROFILES.get(domain)
    if profile is None:
        raise ValueError(f"Unsupported retrieval domain: {domain!r}")
    return profile


@dataclass(frozen=True)
class PageRecord:
    doc_id: str
    page: int
    text: str
    structure_text: str


@dataclass(frozen=True)
class OptionQuery:
    option_id: str
    text: str
    terms: tuple[str, ...]


@dataclass(frozen=True)
class QueryPlan:
    global_terms: tuple[str, ...]
    option_queries: dict[str, OptionQuery]
    risk_terms: tuple[str, ...]


@dataclass(frozen=True)
class ScoredPage:
    doc_id: str
    page: int
    tree_score: float
    bm25_score: float
    rule_boost: float
    matched_terms: tuple[str, ...]

    @property
    def final_score(self) -> float:
        return self.tree_score + self.bm25_score + self.rule_boost


class BM25PageIndex:
    def __init__(self, pages: list[PageRecord]):
        self.pages = pages
        self.documents = [_tokenize_page(page.text + " " + page.structure_text) for page in pages]
        self.doc_freq: dict[str, int] = {}
        for tokens in self.documents:
            for token in set(tokens):
                self.doc_freq[token] = self.doc_freq.get(token, 0) + 1
        self.avg_len = sum(len(tokens) for tokens in self.documents) / max(len(self.documents), 1)

    def search(self, terms: list[str] | tuple[str, ...], *, top_k: int) -> list[ScoredPage]:
        query_tokens = _tokenize_query_terms(terms)
        scored: list[ScoredPage] = []
        for page, tokens in zip(self.pages, self.documents, strict=True):
            bm25_score = _bm25_score(query_tokens, tokens, self.doc_freq, len(self.pages), self.avg_len)
            matched = tuple(term for term in terms if term and term in page.text)
            if bm25_score <= 0 and not matched:
                continue
            scored.append(
                ScoredPage(
                    doc_id=page.doc_id,
                    page=page.page,
                    tree_score=0.0,
                    bm25_score=bm25_score,
                    rule_boost=_rule_boost(page.text, terms),
                    matched_terms=matched,
                )
            )
        scored.sort(key=lambda item: (-item.final_score, item.page))
        return scored[:top_k]


@dataclass(frozen=True)
class RetrievalSelection:
    doc_id: str
    pages: str
    reason: str


class StructureIndex(Protocol):
    def get_structure(self, doc_id: str):
        ...

    def get_pages(self, doc_id: str, pages: str) -> list[dict]:
        ...


def retrieve_evidence(question: Question, index: StructureIndex, *, per_doc_limit: int | None = None) -> list[RetrievalSelection]:
    profile = _retrieval_profile(question.domain)
    if per_doc_limit is None:
        per_doc_limit = get_domain_spec(question.domain).default_per_doc_limit
    term_groups = build_term_groups(question)
    focus_terms = build_focus_terms(question)
    query_plan = build_query_plan(question)
    selections: list[RetrievalSelection] = []
    for doc_id in question.doc_ids:
        structure = index.get_structure(doc_id) or []
        if not isinstance(structure, list):
            continue

        page_count = _page_count_from_structure(structure)
        tree_scores = _score_tree_pages(structure, term_groups, focus_terms, query_plan)
        page_records = _page_records(doc_id, structure, index)
        bm25_index = BM25PageIndex(page_records)
        query_terms = _combined_query_terms(query_plan)
        bm25_scores = bm25_index.search(query_terms, top_k=max(per_doc_limit * 3, 8))
        merged = _merge_scores(doc_id, tree_scores, bm25_scores)
        if not merged and page_count:
            merged = [ScoredPage(doc_id=doc_id, page=1, tree_score=0.0, bm25_score=0.0, rule_boost=0.0, matched_terms=())]
        if not merged:
            continue

        matched_terms = _matched_terms_for_reason(merged)
        if matched_terms:
            top_pages = [item.page for item in sorted(merged, key=lambda item: (-item.final_score, item.page))[:per_doc_limit]]
        else:
            top_pages = [1]
        expanded_pages = expand_page_window(top_pages, page_count=page_count, radius=profile.page_window_radius)
        reason = "混合检索命中：" + "、".join(matched_terms[:8]) if matched_terms else "混合检索未命中强特征，回退到首页附近页码"
        selections.append(RetrievalSelection(doc_id=doc_id, pages=expanded_pages, reason=reason))
    return selections


def _page_count_from_structure(structure: list[dict]) -> int:
    return max((int(node.get("end_index") or node.get("start_index") or 0) for node in structure), default=0)


def _all_pages_range(page_count: int) -> str:
    return f"1-{page_count}" if page_count > 1 else "1"


def _page_records(doc_id: str, structure: list[dict], index: StructureIndex) -> list[PageRecord]:
    page_count = _page_count_from_structure(structure)
    if page_count <= 0:
        return []
    structure_by_page: dict[int, list[str]] = {}
    for node in structure:
        page = int(node.get("start_index") or 0)
        if page <= 0:
            continue
        structure_by_page.setdefault(page, []).append(f"{node.get('title', '')} {node.get('summary', '')}")
    records: list[PageRecord] = []
    for page in index.get_pages(doc_id, _all_pages_range(page_count)):
        page_num = int(page.get("page") or 0)
        if page_num <= 0:
            continue
        records.append(
            PageRecord(
                doc_id=doc_id,
                page=page_num,
                text=str(page.get("content", "")),
                structure_text=" ".join(structure_by_page.get(page_num, [])),
            )
        )
    return records


def _score_tree_pages(
    structure: list[dict],
    term_groups: list[tuple[str, ...]],
    focus_terms: list[str],
    query_plan: QueryPlan,
) -> dict[int, ScoredPage]:
    scored: dict[int, ScoredPage] = {}
    for node in structure:
        text = f"{node.get('title', '')}\n{node.get('summary', '')}"
        start_page = int(node.get("start_index") or 0)
        if start_page <= 0:
            continue
        score, matched_terms = _score_node(text, term_groups)
        for focus_term in focus_terms:
            if focus_term in text:
                score += max(8, len(focus_term) * 2)
                if focus_term not in matched_terms:
                    matched_terms.append(focus_term)
        for risk_term in query_plan.risk_terms:
            if risk_term in text:
                score += 8
                if risk_term not in matched_terms:
                    matched_terms.append(risk_term)
        if score <= 0:
            continue
        scored[start_page] = ScoredPage(
            doc_id="",
            page=start_page,
            tree_score=float(score),
            bm25_score=0.0,
            rule_boost=_rule_boost(text, query_plan.risk_terms),
            matched_terms=tuple(matched_terms),
        )
    return scored


def _combined_query_terms(query_plan: QueryPlan) -> tuple[str, ...]:
    terms = [*query_plan.global_terms, *query_plan.risk_terms]
    for option_query in query_plan.option_queries.values():
        terms.extend(option_query.terms)
    return tuple(_dedupe_terms(list(terms)))


def _merge_scores(doc_id: str, tree_scores: dict[int, ScoredPage], bm25_scores: list[ScoredPage]) -> list[ScoredPage]:
    by_page: dict[int, ScoredPage] = {}
    for page, scored in tree_scores.items():
        by_page[page] = ScoredPage(
            doc_id=doc_id,
            page=page,
            tree_score=scored.tree_score,
            bm25_score=0.0,
            rule_boost=scored.rule_boost,
            matched_terms=scored.matched_terms,
        )
    for scored in bm25_scores:
        existing = by_page.get(scored.page)
        if existing is None:
            by_page[scored.page] = scored
            continue
        by_page[scored.page] = ScoredPage(
            doc_id=doc_id,
            page=scored.page,
            tree_score=existing.tree_score,
            bm25_score=scored.bm25_score,
            rule_boost=max(existing.rule_boost, scored.rule_boost),
            matched_terms=tuple(_dedupe_terms([*existing.matched_terms, *scored.matched_terms])),
        )
    return list(by_page.values())


def _matched_terms_for_reason(scored_pages: list[ScoredPage]) -> list[str]:
    terms: list[str] = []
    for scored in sorted(scored_pages, key=lambda item: (-item.final_score, item.page)):
        terms.extend(scored.matched_terms)
    return _dedupe_terms(terms)


def expand_page_window(pages: list[int], *, page_count: int, radius: int = 1) -> str:
    expanded: set[int] = set()
    for page in pages:
        for candidate in range(page - radius, page + radius + 1):
            if 1 <= candidate <= page_count:
                expanded.add(candidate)
    return _compact_pages(sorted(expanded))


def build_term_groups(question: Question) -> list[tuple[str, ...]]:
    profile = _retrieval_profile(question.domain)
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

        for term in profile.important_terms:
            if term in text:
                group = profile.synonyms.get(term, (term,))
                if group not in seen:
                    seen.add(group)
                    groups.append(group)

    if question.domain == "insurance" and "个人账户价值" in question.question and "退保费用" in question.question:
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


def build_query_plan(question: Question) -> QueryPlan:
    profile = _retrieval_profile(question.domain)
    question_text = question.question + "".join(question.options.values())
    global_terms = _dedupe_terms(
        [
            *build_focus_terms(question),
            *_extract_key_terms(question.question, profile),
            *[term for term in profile.risk_terms if term in question_text],
            *[term for term in profile.priority_terms if term in question_text],
        ]
    )
    option_queries = {
        option_id: OptionQuery(
            option_id=option_id,
            text=option_text,
            terms=tuple(_dedupe_terms([*_extract_product_names(option_text), *_extract_key_terms(option_text, profile), *global_terms])),
        )
        for option_id, option_text in question.options.items()
    }
    risk_terms = _dedupe_terms([term for term in profile.risk_terms if term in question_text])
    if question.domain == "insurance" and "免责" in question_text:
        risk_terms = _dedupe_terms([*risk_terms, "责任免除"])
    return QueryPlan(global_terms=tuple(global_terms), option_queries=option_queries, risk_terms=tuple(risk_terms))


def _extract_key_terms(text: str, profile: RetrievalProfile) -> list[str]:
    terms: list[str] = []
    for term in profile.risk_terms:
        if term in text:
            terms.append(term)
    for value in re.findall(r"\d+(?:\.\d+)?%?|\d+(?:\.\d+)?万(?:元)?|\d+亿(?:元)?|\d+年|\d+日", text):
        terms.append(value)
    if profile.name == "financial_reports":
        finance_markers = (
            "营收",
            "收入",
            "净利润",
            "现金流",
            "研发",
            "分红",
            "回购",
            "同比",
            "增长",
            "下降",
            "比例",
        )
        for chunk in re.split(r"[：:，,；;。、“”\"（）()]+", text):
            chunk = chunk.strip()
            if 2 <= len(chunk) <= 12 and re.search(r"[一-龥]", chunk):
                if any(marker in chunk for marker in finance_markers):
                    terms.append(chunk)
    else:
        insurance_markers = (
            "驾驶",
            "失能",
            "宽限",
            "中止",
            "自杀",
            "犹豫",
            "退还",
            "火灾",
            "水管",
            "门诊",
            "住院",
            "赔付",
            "补偿",
            "公式",
        )
        for chunk in re.split(r"[：:，,；;。、“”\"（）()]+", text):
            chunk = chunk.strip()
            if 2 <= len(chunk) <= 12 and re.search(r"[一-龥]", chunk):
                if any(marker in chunk for marker in insurance_markers):
                    terms.append(chunk)
    return _dedupe_terms(terms)


def _tokenize_query_terms(terms: list[str] | tuple[str, ...]) -> list[str]:
    tokens: list[str] = []
    for term in terms:
        tokens.extend(_tokenize_page(term))
    return tokens


def _tokenize_page(text: str) -> list[str]:
    normalized = _normalize(text)
    tokens = re.findall(r"[A-Za-z0-9]+|\d+(?:\.\d+)?%?|[一-龥]{2,}", normalized)
    grams: list[str] = []
    for token in tokens:
        grams.append(token)
        if re.fullmatch(r"[一-龥]{3,}", token):
            grams.extend(token[index : index + 2] for index in range(0, len(token) - 1))
            grams.extend(token[index : index + 3] for index in range(0, len(token) - 2))
    return grams


def _bm25_score(query_tokens: list[str], doc_tokens: list[str], doc_freq: dict[str, int], doc_count: int, avg_len: float) -> float:
    if not query_tokens or not doc_tokens:
        return 0.0
    k1 = 1.5
    b = 0.75
    counts: dict[str, int] = {}
    for token in doc_tokens:
        counts[token] = counts.get(token, 0) + 1
    score = 0.0
    doc_len = len(doc_tokens)
    for token in query_tokens:
        tf = counts.get(token, 0)
        if tf == 0:
            continue
        df = doc_freq.get(token, 0)
        idf = max(0.0, (doc_count - df + 0.5) / (df + 0.5))
        score += idf * ((tf * (k1 + 1)) / (tf + k1 * (1 - b + b * doc_len / max(avg_len, 1.0))))
    return score


def _rule_boost(text: str, terms: list[str] | tuple[str, ...]) -> float:
    boost = 0.0
    for term in terms:
        if term and term in text:
            boost += max(4.0, min(len(term), 8) * 8.0)
    return boost


def _dedupe_terms(terms: list[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for term in terms:
        term = _normalize(term)
        if not term or term in seen:
            continue
        seen.add(term)
        result.append(term)
    return result


def _normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()

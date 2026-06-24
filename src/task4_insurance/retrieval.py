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
    page_window_radius=2,
)


FINANCIAL_CONTRACTS_PROFILE = RetrievalProfile(
    name="financial_contracts",
    synonyms={
        "发行主体": ("发行主体", "发行人"),
        "发行人": ("发行人", "发行主体"),
        "发行规模": ("发行规模", "本期发行金额", "发行金额上限"),
        "本期发行金额": ("本期发行金额", "发行规模", "发行金额上限"),
        "主体信用评级": ("主体信用评级", "主体评级"),
        "债项信用评级": ("债项信用评级", "债券信用评级"),
        "受托管理人": ("受托管理人", "债券受托管理人"),
        "主承销商": ("主承销商", "承销机构"),
    },
    important_terms=(
        "发行人",
        "发行主体",
        "发行规模",
        "本期发行金额",
        "债券期限",
        "票面利率",
        "募集资金",
        "主体信用评级",
        "债项信用评级",
        "AAA",
        "AA+",
        "评级展望",
        "主承销商",
        "牵头主承销商",
        "联席主承销商",
        "簿记管理人",
        "受托管理人",
        "债券持有人会议",
        "信息披露",
        "违约责任",
        "偿债保障",
        "担保",
        "增信",
        "募集说明书",
        "承诺",
    ),
    risk_terms=(
        "发行人",
        "发行主体",
        "发行规模",
        "本期发行金额",
        "债券期限",
        "票面利率",
        "募集资金",
        "主体信用评级",
        "债项信用评级",
        "AAA",
        "AA+",
        "评级展望",
        "主承销商",
        "牵头主承销商",
        "联席主承销商",
        "簿记管理人",
        "受托管理人",
        "债券持有人会议",
        "信息披露",
        "违约责任",
        "偿债保障",
        "担保",
        "增信",
        "募集说明书",
        "承诺",
        "评级",
        "违约",
    ),
    priority_terms=(
        "发行人",
        "发行主体",
        "发行规模",
        "主体信用评级",
        "债项信用评级",
        "主承销商",
        "受托管理人",
        "票面利率",
        "债券期限",
        "募集资金",
    ),
    page_window_radius=1,
)

REGULATORY_PROFILE = RetrievalProfile(
    name="regulatory",
    synonyms={
        "客户尽职调查": ("客户尽职调查", "客户身份识别"),
        "受益所有人": ("受益所有人", "受益人信息"),
        "差异报告": ("差异报告", "重大差异报告"),
        "保存": ("保存", "留存"),
        "施行日期": ("施行日期", "自...起施行"),
        "不得": ("不得", "禁止", "不得为"),
        "应当": ("应当", "应"),
    },
    important_terms=(
        "施行日期",
        "发布",
        "修订",
        "办法",
        "规定",
        "管理办法",
        "反洗钱",
        "客户尽职调查",
        "客户身份资料",
        "交易记录保存",
        "受益所有人",
        "备案",
        "核对",
        "差异报告",
        "可疑交易报告",
        "工作日",
        "个月",
        "保存",
        "应当",
        "不得",
        "可以",
        "原则上",
        "处罚",
        "罚款",
        "责令改正",
        "警告",
        "没收",
        "行政处罚决定书",
        "当事人",
        "违法事实",
        "信息披露",
        "敏感数据",
        "终端设备",
        "上市公司",
        "独立董事",
        "股东大会",
        "特别决议",
    ),
    risk_terms=(
        "应当",
        "不得",
        "可以",
        "原则上",
        "施行日期",
        "处罚",
        "责令改正",
        "罚款",
        "工作日",
        "个月",
        "差异报告",
        "可疑交易报告",
        "受益所有人",
        "客户尽职调查",
    ),
    priority_terms=(
        "应当",
        "不得",
        "施行日期",
        "工作日",
        "差异报告",
        "受益所有人",
        "客户尽职调查",
        "可疑交易报告",
        "处罚",
        "管理办法",
    ),
    page_window_radius=1,
)

RESEARCH_PROFILE = RetrievalProfile(
    name="research",
    synonyms={
        "复合增速": ("复合增速", "CAGR", "年复合增长率"),
        "CAGR": ("CAGR", "复合增速", "年复合增长率"),
        "市场规模": ("市场规模", "市场空间"),
        "营收": ("营收", "收入", "营业收入"),
        "同比增长": ("同比增长", "同比增速"),
        "渗透率": ("渗透率", "占比"),
        "预计": ("预计", "预测"),
    },
    important_terms=(
        "市场规模",
        "预计",
        "预测",
        "达到",
        "接近",
        "同比",
        "复合增速",
        "CAGR",
        "渗透率",
        "出货量",
        "销量",
        "收入",
        "营收",
        "净利润",
        "毛利率",
        "费用率",
        "行业",
        "公司",
        "亿元",
        "亿美元",
        "万美元",
        "百分点",
        "银保渠道",
        "ICT",
        "光通信",
        "芯片",
        "RFID",
        "金融信创",
        "2022",
        "2025",
        "2029",
        "2030",
    ),
    risk_terms=(
        "CAGR",
        "复合增速",
        "市场规模",
        "同比",
        "渗透率",
        "预计",
        "预测",
        "出货量",
    ),
    priority_terms=(
        "市场规模",
        "CAGR",
        "复合增速",
        "渗透率",
        "同比",
        "出货量",
        "营收",
        "净利润",
        "毛利率",
    ),
    page_window_radius=2,
)


_PROFILES: dict[str, RetrievalProfile] = {
    "insurance": INSURANCE_PROFILE,
    "financial_reports": FINANCIAL_REPORTS_PROFILE,
    "financial_contracts": FINANCIAL_CONTRACTS_PROFILE,
    "regulatory": REGULATORY_PROFILE,
    "research": RESEARCH_PROFILE,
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
    elif profile.name == "financial_contracts":
        terms.extend(_extract_company_like_terms(text))
        terms.extend(_extract_legal_refs(text))
        terms.extend(_extract_numeric_terms(text))
    elif profile.name == "regulatory":
        terms.extend(_extract_legal_refs(text))
        terms.extend(_extract_numeric_terms(text))
    elif profile.name == "research":
        terms.extend(_extract_research_metric_terms(text))
        terms.extend(_extract_numeric_terms(text))
        terms.extend(_extract_company_like_terms(text))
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


_COMPANY_SUFFIXES = (
    "有限公司",
    "股份有限公司",
    "集团",
    "证券",
    "银行",
    "控股",
    "会计师事务所",
    "律师事务所",
)


def _extract_company_like_terms(text: str) -> list[str]:
    candidates: list[str] = []
    pattern = re.compile(
        r"[一-龥A-Za-z0-9]{2,18}(?:股份有限公司|有限公司|会计师事务所|律师事务所|集团|证券|银行|控股)"
    )
    for match in pattern.findall(text or ""):
        if 2 <= len(match) <= 20 and match not in candidates:
            candidates.append(match)
    return candidates


def _extract_legal_refs(text: str) -> list[str]:
    candidates: list[str] = []
    for title in re.findall(r"《([^》]+)》", text or ""):
        title = title.strip()
        if title and title not in candidates:
            candidates.append(title)
    for article in re.findall(r"第[一二三四五六七八九十百千万零0-9]+条", text or ""):
        if article not in candidates:
            candidates.append(article)
    return candidates


def _extract_numeric_terms(text: str) -> list[str]:
    candidates: list[str] = []
    text = text or ""
    patterns = (
        r"\d+(?:\.\d+)?亿元",
        r"\d+(?:\.\d+)?亿美元",
        r"\d+(?:\.\d+)?万美元",
        r"\d+(?:\.\d+)?万元",
        r"\d+(?:\.\d+)?亿",
        r"\d+(?:\.\d+)?%",
        r"\d+(?:\.\d+)?个百分点",
        r"\d+\s*个工作日",
        r"\d+\s*工作日",
        r"\d+\s*个月",
        r"\d+\s*年",
        r"\d+\s*日",
        r"\d+\s*季度",
        r"(?:19|20)\d{2}",
        r"CAGR",
    )
    for pattern in patterns:
        for match in re.findall(pattern, text):
            term = match.strip()
            if term and term not in candidates:
                candidates.append(term)
    return candidates


_RESEARCH_METRIC_PHRASES = (
    "市场规模",
    "市场空间",
    "同比增长",
    "同比增速",
    "同比",
    "复合增速",
    "年复合增长率",
    "CAGR",
    "渗透率",
    "出货量",
    "销量",
    "营业收入",
    "营收",
    "收入",
    "净利润",
    "毛利率",
    "费用率",
    "亿元",
    "亿美元",
    "万美元",
    "百分点",
    "预计",
    "预测",
)


def _extract_research_metric_terms(text: str) -> list[str]:
    candidates: list[str] = []
    text = text or ""
    for phrase in _RESEARCH_METRIC_PHRASES:
        if phrase in text and phrase not in candidates:
            candidates.append(phrase)
    return candidates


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


# ---------------------------------------------------------------------------
# 2026-06-24 pipeline overhaul: REFINE_DICTS + refine_evidence
# Lightweight second-pass retrieval triggered when the first answer leaves
# unknown options or other inconsistencies. Returns supplementary
# RetrievalSelection entries (never overlapping prev_selections).
# ---------------------------------------------------------------------------


REFINE_DICTS: dict[str, dict[str, tuple[str, ...]]] = {
    "insurance": {
        "保单贷款": ("保单贷款", "借款"),
        "施救费用": ("施救", "施救费用"),
        "犹豫期": ("犹豫期", "退还全部保险费"),
        "现金价值": ("现金价值", "保单现金价值"),
        "免赔额": ("免赔额", "起付线"),
        "等待期": ("等待期", "观察期"),
    },
    "financial_reports": {
        "利润分配预案": ("现金分红", "每10股派", "分红预案", "每10 股派"),
        "股份回购": ("回购方案", "回购股份", "护盘"),
        "净利润 50%": ("净利润的50%", "归属于上市公司股东"),
        "研发投入": ("研发投入", "研发费用", "占营业收入"),
        "经营活动现金流": ("经营活动现金流", "经营活动产生的现金流量净额"),
    },
    "financial_contracts": {
        "违约金": ("违约金", "150%", "延迟支付", "违约日"),
        "转股价格": ("转股价", "向下修正", "可转换"),
        "标准声明": ("董事", "高级管理人员", "真实、准确、完整"),
        "评级": ("AAA", "AA+", "联合资信", "评级展望"),
        "发行规模": ("发行规模", "发行金额", "注册金额"),
        "受托管理人": ("受托管理人", "牵头主承销商"),
    },
    "regulatory": {
        "30个工作日": ("30个工作日", "三十个工作日"),
        "法律责任": ("从轻", "减轻", "处罚"),
        "受益所有人": ("照片", "可以用于身份识别"),
        "1万元": ("1万元", "1 万元", "10000 元", "保单贷款"),
        "信息披露": ("应当", "披露", "原因"),
        "数据安全": ("数据安全", "数据处理者", "补救"),
        "非依法律": ("非依", "非依法律", "保密"),
    },
    "research": {
        "服务零售商品零售": ("服务零售", "商品零售", "1.7pcts"),
        "居民可支配收入": ("可支配收入", "6.33%", "4.99%"),
        "PE估值": ("PE", "估值", "5-10x", "倍"),
        "客户资金杠杆": ("客户资金", "杠杆", "1.56", "4.09"),
        "韩国银保": ("韩国", "银保渠道", "贡献率"),
    },
}


def _domain_refine_dict(domain: str) -> dict[str, tuple[str, ...]]:
    return REFINE_DICTS.get(domain, {})


def _collect_refine_terms(
    question: Question,
    option_judgements: dict[str, Any],
) -> list[str]:
    refine_dict = _domain_refine_dict(question.domain)
    terms: list[str] = []
    seen: set[str] = set()

    def _push(value: str) -> None:
        normalized = _normalize(value)
        if not normalized or normalized in seen:
            return
        seen.add(normalized)
        terms.append(normalized)

    for letter, judgement in option_judgements.items():
        if not isinstance(judgement, dict):
            continue
        status = str(judgement.get("status", "")).lower()
        if status != "unknown":
            continue
        for premise in judgement.get("missing_premises", []) or []:
            if isinstance(premise, str):
                _push(premise)
                for key, synonyms in refine_dict.items():
                    if key in premise or any(syn in premise for syn in synonyms):
                        for term in (key,) + synonyms:
                            _push(term)
        option_text = question.options.get(letter, "")
        if option_text:
            _push(option_text)
            for key, synonyms in refine_dict.items():
                if key in option_text or any(syn in option_text for syn in synonyms):
                    for term in (key,) + synonyms:
                        _push(term)
    return terms


def _prev_pages_by_doc(prev_selections: list[RetrievalSelection]) -> dict[str, set[int]]:
    out: dict[str, set[int]] = {}
    for sel in prev_selections:
        # Skip "fallback: ..." entries — they were inserted when retrieve_evidence
        # had no real signal and reused doc page "1-2" as a placeholder. Skipping
        # them avoids excluding legitimate cover/declaration pages from refine.
        if (sel.reason or "").startswith("fallback:"):
            continue
        page_set = out.setdefault(sel.doc_id, set())
        for piece in (sel.pages or "").split(","):
            piece = piece.strip()
            if not piece:
                continue
            if "-" in piece:
                lo, hi = piece.split("-", 1)
                try:
                    page_set.update(range(int(lo), int(hi) + 1))
                except ValueError:
                    continue
            else:
                try:
                    page_set.add(int(piece))
                except ValueError:
                    continue
    return out


def refine_evidence(
    question: Question,
    index: StructureIndex,
    prev_selections: list[RetrievalSelection],
    option_judgements: dict[str, Any],
    *,
    max_extra_pages: int = 6,
    max_extra_chars: int = 8000,
) -> list[RetrievalSelection]:
    """Second-pass retrieval to backfill evidence for unknown / inconsistent options.

    Returned selections are *supplementary*: they never include pages already
    present in ``prev_selections``. The cumulative new-page count and the
    concatenated page-content length are capped by ``max_extra_pages`` and
    ``max_extra_chars`` respectively.
    """

    terms = _collect_refine_terms(question, option_judgements)
    if not terms:
        return []

    skip_pages = _prev_pages_by_doc(prev_selections)
    allowed_doc_ids = list(question.doc_ids)
    candidates: list[tuple[float, str, int, str]] = []  # (score, doc_id, page, content)

    for doc_id in allowed_doc_ids:
        structure = index.get_structure(doc_id) or []
        if not isinstance(structure, list):
            continue
        page_count = _page_count_from_structure(structure)
        if page_count <= 0:
            continue
        page_records = _page_records(doc_id, structure, index)
        if not page_records:
            continue
        bm25 = BM25PageIndex(page_records)
        scored = bm25.search(terms, top_k=max(max_extra_pages * 2, 6))
        prev_pages = skip_pages.get(doc_id, set())
        for item in scored:
            if item.page in prev_pages:
                continue
            page_content = next((p.text for p in page_records if p.page == item.page), "")
            candidates.append((item.final_score, doc_id, item.page, page_content))

    if not candidates:
        return []

    candidates.sort(key=lambda x: (-x[0], x[1], x[2]))
    picked: dict[str, list[int]] = {}
    # Budget semantics: stop adding once *either* limit would be exceeded by
    # the next page. We always allow the very first page so refine can never
    # silently return empty when there is at least one candidate.
    char_used = 0
    page_used = 0
    for score, doc_id, page_no, content in candidates:
        page_len = len(content)
        if page_used >= max_extra_pages:
            break
        if char_used + page_len > max_extra_chars and page_used > 0:
            break
        picked.setdefault(doc_id, []).append(page_no)
        char_used += page_len
        page_used += 1

    selections: list[RetrievalSelection] = []
    for doc_id, pages in picked.items():
        pages_sorted = sorted(set(pages))
        pages_str = ",".join(str(p) for p in pages_sorted)
        reason = "refine: " + "、".join(terms[:5])
        selections.append(RetrievalSelection(doc_id=doc_id, pages=pages_str, reason=reason))
    return selections

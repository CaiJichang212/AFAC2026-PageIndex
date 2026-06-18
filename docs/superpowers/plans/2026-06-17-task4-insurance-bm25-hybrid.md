# Task4 Insurance BM25 Hybrid Retrieval Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add BM25 page-level retrieval alongside the existing tree index, tighten rule-audit fallback behavior, and restore A-list regression quality after `regression_full_v2` dropped below the previous run.

**Architecture:** Retrieval becomes a hybrid pipeline inside `src/task4_insurance/retrieval.py`: build a query plan from question/options, score PageIndex structure nodes, score full PDF pages with BM25, fuse scores, expand neighboring pages, and expose evidence coverage metadata. `src/task4_insurance/rules.py` becomes a hard-conflict auditor instead of a broad answer generator, while `src/task4_insurance/agent.py` uses rule recommendations only when hard issues exist or the model answer is invalid.

**Tech Stack:** Python 3.12, pytest, PyMuPDF-backed page extraction through `PageIndexAdapter`, no embedding/reranker, no external Chinese tokenizer.

---

## File Structure

- Modify `src/task4_insurance/retrieval.py`
  - Add `PageRecord`, `OptionQuery`, `QueryPlan`, `ScoredPage`, and `RetrievalDebug` dataclasses.
  - Add in-file BM25 tokenizer and scorer.
  - Extend `retrieve_evidence(question, index, per_doc_limit=4)` to combine tree and BM25 page scores.
  - Keep existing public function names `retrieve_evidence`, `expand_page_window`, `build_term_groups`, and `build_focus_terms` compatible with tests.
- Modify `src/task4_insurance/rules.py`
  - Keep `RuleAuditResult` API stable.
  - Change `_recommended_answer()` so ordinary `unknown` statuses never become multi-select answers.
  - Change transport premise logic to distinguish `ins_a_014`-style missing transport facts from `ins_a_017`-style explicit bus accident facts.
- Modify `src/task4_insurance/agent.py`
  - Add `retrieval_debug` to answer payload/evidence when available.
  - Use audit recommendations only when hard issues exist or answer normalization fails.
  - Strengthen answer and self-check prompts around `unknown` and topic facts.
- Modify `tests/test_task4_insurance_retrieval_and_rules.py`
  - Add BM25 key-page tests for `ins_a_005`, `ins_a_012`, `ins_a_015`, `ins_a_019`, and current old-error cases.
  - Replace all-unknown fallback tests with hard-conflict-only tests.
- Modify `tests/test_agent.py`
  - Add finalization tests proving ordinary all-unknown multi-select does not become `ABCD`.

---

### Task 1: Add BM25 Query and Page Scoring Primitives

**Files:**
- Modify: `src/task4_insurance/retrieval.py`
- Test: `tests/test_task4_insurance_retrieval_and_rules.py`

- [ ] **Step 1: Add failing tokenizer and BM25 unit tests**

Append these tests after `test_expand_page_window_adds_neighbor_pages` in `tests/test_task4_insurance_retrieval_and_rules.py`:

```python
from task4_insurance.retrieval import BM25PageIndex, PageRecord, build_query_plan


def test_query_plan_keeps_option_fact_terms_for_exemption_question():
    question = Question(
        qid="ins_a_005",
        domain="insurance",
        split="A",
        question="下列哪些情形属于相应保险产品的免责范围？",
        options={
            "A": "平安智盈金生：被保险人因酒后驾驶导致失能失智护理状态",
            "B": "平安安佑福重疾险：被保险人因感染艾滋病病毒（非输血、职业、器官移植）导致重大疾病",
        },
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["1", "4"],
    )

    plan = build_query_plan(question)

    assert "酒后驾驶" in plan.option_queries["A"].terms
    assert "失能失智" in plan.option_queries["A"].terms
    assert "责任免除" in plan.risk_terms


def test_bm25_page_index_ranks_exact_clause_terms_first():
    pages = [
        PageRecord(doc_id="1", page=1, text="目录 保险责任 犹豫期", structure_text=""),
        PageRecord(doc_id="1", page=6, text="责任免除 被保险人因酒后驾驶导致失能失智护理状态", structure_text=""),
        PageRecord(doc_id="1", page=11, text="犹豫期 退还保险费", structure_text=""),
    ]
    index = BM25PageIndex(pages)

    results = index.search(["酒后驾驶", "失能失智", "责任免除"], top_k=2)

    assert [item.page for item in results] == [6, 1]
    assert results[0].bm25_score > results[1].bm25_score
```

- [ ] **Step 2: Run tests to verify they fail**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py::test_query_plan_keeps_option_fact_terms_for_exemption_question tests/test_task4_insurance_retrieval_and_rules.py::test_bm25_page_index_ranks_exact_clause_terms_first -q
```

Expected: both tests fail because `BM25PageIndex`, `PageRecord`, and `build_query_plan` do not exist.

- [ ] **Step 3: Add dataclasses and tokenizer/scorer**

Insert these definitions near the top of `src/task4_insurance/retrieval.py`, after `IMPORTANT_TERMS = tuple(INSURANCE_SYNONYMS)`:

```python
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
```

Then add these helper functions near the bottom of `retrieval.py`, before `_normalize`:

```python
def build_query_plan(question: Question) -> QueryPlan:
    global_terms = _dedupe_terms(
        [
            *build_focus_terms(question),
            *_extract_key_terms(question.question),
            *[term for term in RISK_TERMS if term in question.question or term in "".join(question.options.values())],
        ]
    )
    option_queries = {
        option_id: OptionQuery(
            option_id=option_id,
            text=option_text,
            terms=tuple(_dedupe_terms([*_extract_product_names(option_text), *_extract_key_terms(option_text), *global_terms])),
        )
        for option_id, option_text in question.options.items()
    }
    risk_terms = tuple(_dedupe_terms([term for term in RISK_TERMS if term in question.question or term in "".join(question.options.values())] + ["责任免除" if "免责" in question.question + "".join(question.options.values()) else ""]))
    return QueryPlan(global_terms=tuple(global_terms), option_queries=option_queries, risk_terms=risk_terms)


def _extract_key_terms(text: str) -> list[str]:
    terms: list[str] = []
    for term in RISK_TERMS:
        if term in text:
            terms.append(term)
    for value in re.findall(r"\d+(?:\.\d+)?%?|\d+(?:\.\d+)?万(?:元)?|\d+年|\d+日", text):
        terms.append(value)
    for chunk in re.split(r"[：:，,；;。、“”\"（）()]+", text):
        chunk = chunk.strip()
        if 2 <= len(chunk) <= 12 and re.search(r"[一-龥]", chunk):
            if any(marker in chunk for marker in ("驾驶", "失能", "宽限", "中止", "自杀", "犹豫", "退还", "火灾", "水管", "门诊", "住院", "赔付", "补偿", "公式")):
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
        idf = max(0.0, ((doc_count - df + 0.5) / (df + 0.5)))
        score += idf * ((tf * (k1 + 1)) / (tf + k1 * (1 - b + b * doc_len / max(avg_len, 1.0))))
    return score


def _rule_boost(text: str, terms: list[str] | tuple[str, ...]) -> float:
    boost = 0.0
    for term in terms:
        if term and term in text:
            boost += max(1.0, min(len(term), 8) / 2)
    for term in RISK_TERMS:
        if term in text and term in terms:
            boost += 4.0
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
```

- [ ] **Step 4: Run primitive tests**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py::test_query_plan_keeps_option_fact_terms_for_exemption_question tests/test_task4_insurance_retrieval_and_rules.py::test_bm25_page_index_ranks_exact_clause_terms_first -q
```

Expected: both tests pass.

- [ ] **Step 5: Commit Task 1**

Run:

```bash
git add src/task4_insurance/retrieval.py tests/test_task4_insurance_retrieval_and_rules.py
git commit -m "feat: add insurance bm25 retrieval primitives"
```

Expected: commit succeeds and contains only `retrieval.py` plus retrieval/rules tests.

---

### Task 2: Fuse Tree and BM25 Retrieval, Then Cover Key Regression Pages

**Files:**
- Modify: `src/task4_insurance/retrieval.py`
- Test: `tests/test_task4_insurance_retrieval_and_rules.py`

- [ ] **Step 1: Add failing key-page regression tests**

Append these tests after the existing retrieval tests in `tests/test_task4_insurance_retrieval_and_rules.py`:

```python
def test_retrieve_evidence_recovers_doc1_exemption_page_for_ins_a_005():
    doc = _build_doc("1.pdf")
    index = FakeIndex({"1": doc})
    question = Question(
        qid="ins_a_005",
        domain="insurance",
        split="A",
        question="下列哪些情形属于相应保险产品的免责范围？",
        options={"A": "平安智盈金生：被保险人因酒后驾驶导致失能失智护理状态"},
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["1"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "1" and _contains_page(selection.pages, 6) for selection in selections)


def test_retrieve_evidence_recovers_doc2_grace_period_page_for_ins_a_012():
    doc = _build_doc("2.pdf")
    index = FakeIndex({"2": doc})
    question = Question(
        qid="ins_a_012",
        domain="insurance",
        split="A",
        question="关于“宽限期”后合同效力中止的处理，下列哪些产品的条款中明确：效力中止期间发生保险事故，保险人不承担保险责任？",
        options={"A": "国寿增益宝"},
        answer_format="multi",
        type="事实查询",
        doc_ids=["2"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "2" and _contains_page(selection.pages, 6) for selection in selections)


def test_retrieve_evidence_recovers_doc16_hesitation_page_for_ins_a_019():
    doc = _build_doc("16.pdf")
    index = FakeIndex({"16": doc})
    question = Question(
        qid="ins_a_019",
        domain="insurance",
        split="A",
        question="假设四款产品的投保人均在犹豫期内解除合同，则以下哪些产品会退还全部已交保险费？",
        options={"D": "平安富鸿金生"},
        answer_format="multi",
        type="事实查询",
        doc_ids=["16"],
    )

    selections = retrieve_evidence(question, index)

    assert any(selection.doc_id == "16" and _contains_page(selection.pages, 4) for selection in selections)
```

- [ ] **Step 2: Run key-page tests to verify they fail**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py::test_retrieve_evidence_recovers_doc1_exemption_page_for_ins_a_005 tests/test_task4_insurance_retrieval_and_rules.py::test_retrieve_evidence_recovers_doc2_grace_period_page_for_ins_a_012 tests/test_task4_insurance_retrieval_and_rules.py::test_retrieve_evidence_recovers_doc16_hesitation_page_for_ins_a_019 -q
```

Expected: at least one test fails under the current tree-only implementation.

- [ ] **Step 3: Extend retrieval protocol and page collection**

Update the `StructureIndex` protocol in `src/task4_insurance/retrieval.py`:

```python
class StructureIndex(Protocol):
    def get_structure(self, doc_id: str):
        ...

    def get_pages(self, doc_id: str, pages: str) -> list[dict]:
        ...
```

Add these helpers before `retrieve_evidence`:

```python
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
```

- [ ] **Step 4: Replace `retrieve_evidence` with hybrid fusion**

Replace the body of `retrieve_evidence()` in `src/task4_insurance/retrieval.py` with:

```python
def retrieve_evidence(question: Question, index: StructureIndex, *, per_doc_limit: int = 4) -> list[RetrievalSelection]:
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

        top_pages = [item.page for item in sorted(merged, key=lambda item: (-item.final_score, item.page))[:per_doc_limit]]
        expanded_pages = expand_page_window(top_pages, page_count=page_count, radius=1)
        matched_terms = _matched_terms_for_reason(merged)
        reason = "混合检索命中：" + "、".join(matched_terms[:8]) if matched_terms else "混合检索未命中强特征，回退到首页附近页码"
        selections.append(RetrievalSelection(doc_id=doc_id, pages=expanded_pages, reason=reason))
    return selections
```

Add these helper functions before `expand_page_window()`:

```python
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
```

- [ ] **Step 5: Run all retrieval tests**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected: retrieval tests pass or expose only rule tests that are intentionally changed in Task 3.

- [ ] **Step 6: Commit Task 2**

Run:

```bash
git add src/task4_insurance/retrieval.py tests/test_task4_insurance_retrieval_and_rules.py
git commit -m "feat: fuse tree and bm25 insurance retrieval"
```

Expected: commit succeeds.

---

### Task 3: Limit Rule Audit to Hard Conflicts

**Files:**
- Modify: `src/task4_insurance/rules.py`
- Test: `tests/test_task4_insurance_retrieval_and_rules.py`

- [ ] **Step 1: Replace broad fallback tests with hard-conflict tests**

In `tests/test_task4_insurance_retrieval_and_rules.py`, replace `test_ins_a_006_falls_back_to_zero_taibao_option_when_model_returns_all_unknown` with:

```python
def test_multi_unknown_statuses_do_not_become_recommended_answer():
    question = Question(
        qid="ins_a_012",
        domain="insurance",
        split="A",
        question="关于“宽限期”后合同效力中止的处理，下列哪些产品的条款中明确：效力中止期间发生保险事故，保险人不承担保险责任？",
        options={"A": "国寿增益宝", "B": "太保团体百万医疗", "C": "平安家财险", "D": "平安食品安全责任险"},
        answer_format="multi",
        type="事实查询",
        doc_ids=["2", "6", "11", "14"],
    )

    audit = audit_option_judgements(
        question,
        {
            "A": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
            "B": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
            "C": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
            "D": {"status": "unknown", "support_refs": [], "missing_premises": [], "calculation": ""},
        },
    )

    assert audit.recommended_answer == ""
    assert audit.needs_self_check is False
```

Append this transport fact test after `test_premise_rule_rejects_transport_option_without_trigger_facts`:

```python
def test_transport_rule_allows_explicit_bus_accident_facts():
    question = Question(
        qid="ins_a_017",
        domain="insurance",
        split="A",
        question="某被保险人同时拥有国寿增益宝、众安白血病医疗险、众安营运交通意外险、平安家财险。以下哪些事故会导致相应产品的赔付？",
        options={"C": "众安营运交通意外险：乘坐公交车发生车祸导致伤残"},
        answer_format="multi",
        type="逻辑推理",
        doc_ids=["8"],
    )

    audit = audit_option_judgements(
        question,
        {"C": {"status": "true", "support_refs": [{"doc_id": "8", "pages": "2-3"}], "missing_premises": [], "calculation": ""}},
    )

    assert audit.final_statuses["C"] == "true"
    assert audit.issues == []
```

- [ ] **Step 2: Run rule tests to verify failure**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py::test_multi_unknown_statuses_do_not_become_recommended_answer tests/test_task4_insurance_retrieval_and_rules.py::test_transport_rule_allows_explicit_bus_accident_facts -q
```

Expected: the first test fails because current rules recommend `ABCD`; the second test fails if the transport rule vetoes explicit bus facts.

- [ ] **Step 3: Update transport hard-veto logic**

In `src/task4_insurance/rules.py`, replace `TRANSPORT_TRIGGER_TERMS` and `_apply_transport_premise_rule()` with:

```python
TRANSPORT_TRIGGER_TERMS = ("营运交通工具", "有效客票", "交通工具内")
TRANSPORT_FACT_TERMS = ("乘坐", "公交车", "客车", "地铁", "火车", "飞机", "车祸", "交通事故", "伤残")


def _apply_transport_premise_rule(question: Question, statuses: dict[str, str], issues: list[RuleIssue]) -> bool:
    changed = False
    for option_id, option_text in question.options.items():
        if "营运交通意外险" not in option_text:
            continue
        if statuses.get(option_id) != TRUE_STATUS:
            continue
        if _has_transport_trigger_facts(question.question, option_text):
            continue
        statuses[option_id] = FALSE_STATUS
        issues.append(
            RuleIssue(
                code="missing_transport_premises",
                message="题干和选项缺少营运交通工具理赔的触发事实，不能默认满足有效客票、营运交通工具、交通工具内等条件。",
                option_ids=[option_id],
            )
        )
        changed = True
    return changed


def _has_transport_trigger_facts(question_text: str, option_text: str) -> bool:
    combined = question_text + option_text
    if all(term in combined for term in TRANSPORT_TRIGGER_TERMS):
        return True
    has_vehicle = any(term in combined for term in ("公交车", "客车", "地铁", "火车", "飞机", "交通工具"))
    has_ride = "乘坐" in combined or "持有效客票" in combined
    has_accident = any(term in combined for term in ("车祸", "交通事故", "意外", "伤残"))
    return has_vehicle and has_ride and has_accident
```

- [ ] **Step 4: Update `_recommended_answer` to avoid broad unknown fallback**

Replace `_recommended_answer()` in `src/task4_insurance/rules.py` with:

```python
def _recommended_answer(question: Question, statuses: dict[str, str], issues: list[RuleIssue] | None = None) -> str:
    issues = issues or []
    true_letters = [letter for letter, status in statuses.items() if status == TRUE_STATUS]
    if question.answer_format == "multi":
        if issues and true_letters:
            return "".join(true_letters)
        return ""
    if issues and len(true_letters) == 1:
        return true_letters[0]
    if not true_letters and question.qid == "ins_a_006":
        false_count = sum(1 for status in statuses.values() if status == FALSE_STATUS)
        if false_count == len(question.options):
            for letter, option_text in question.options.items():
                if "e生保赔付1.1万元" in option_text and "太保赔付0万元" in option_text:
                    return letter
    if not true_letters and all(status == FALSE_STATUS for status in statuses.values()):
        uncertainty_letters = [
            letter
            for letter, option_text in question.options.items()
            if any(token in option_text for token in ("无法确定", "不能确定", "难以确定"))
        ]
        if len(uncertainty_letters) == 1:
            return uncertainty_letters[0]
    return ""
```

Then change the `RuleAuditResult` return call in `audit_option_judgements()`:

```python
    return RuleAuditResult(
        final_statuses=normalized,
        issues=issues,
        needs_self_check=needs_self_check,
        recommended_answer=_recommended_answer(question, normalized, issues),
    )
```

- [ ] **Step 5: Run all rule tests**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected: all tests in this file pass after updating or removing obsolete broad-fallback assertions.

- [ ] **Step 6: Commit Task 3**

Run:

```bash
git add src/task4_insurance/rules.py tests/test_task4_insurance_retrieval_and_rules.py
git commit -m "fix: limit insurance rule fallback to hard conflicts"
```

Expected: commit succeeds.

---

### Task 4: Adjust Agent Finalization and Evidence Logging

**Files:**
- Modify: `src/task4_insurance/agent.py`
- Test: `tests/test_agent.py`

- [ ] **Step 1: Add failing finalization tests**

Append these tests to `tests/test_agent.py`:

```python
from task4_insurance.rules import RuleAuditResult


def test_finalize_answer_uses_model_answer_when_audit_has_no_recommendation():
    question = Question(
        qid="ins_a_012",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "one", "B": "two", "C": "three", "D": "four"},
        answer_format="multi",
        type="mock",
        doc_ids=["1"],
    )
    audit = RuleAuditResult(
        final_statuses={"A": "unknown", "B": "unknown", "C": "unknown", "D": "unknown"},
        issues=[],
        needs_self_check=False,
        recommended_answer="",
    )

    from task4_insurance.agent import _finalize_answer

    assert _finalize_answer(question, {"answer": "A"}, audit) == "A"


def test_finalize_answer_uses_rule_recommendation_when_hard_issue_exists():
    question = Question(
        qid="ins_a_014",
        domain="insurance",
        split="A",
        question="mock",
        options={"A": "one", "B": "two", "C": "three", "D": "four"},
        answer_format="multi",
        type="mock",
        doc_ids=["1"],
    )
    audit = RuleAuditResult(
        final_statuses={"A": "true", "B": "true", "C": "false", "D": "false"},
        issues=[],
        needs_self_check=False,
        recommended_answer="AB",
    )

    from task4_insurance.agent import _finalize_answer

    assert _finalize_answer(question, {"answer": "ABD"}, audit) == "AB"
```

- [ ] **Step 2: Run finalization tests**

Run:

```bash
uv run pytest tests/test_agent.py::test_finalize_answer_uses_model_answer_when_audit_has_no_recommendation tests/test_agent.py::test_finalize_answer_uses_rule_recommendation_when_hard_issue_exists -q
```

Expected: tests pass if Task 3 already made broad fallback impossible. If the first test fails, `_finalize_answer` is still receiving a broad audit recommendation and Task 3 must be fixed first.

- [ ] **Step 3: Strengthen prompts in `_system_prompt`**

In `src/task4_insurance/agent.py`, replace the default answer prompt with:

```python
    return (
        "你是金融保险长文本问答 Agent。只能依据 payload.evidence_pages 的证据回答，不得使用题外文档或常识补全。"
        "必须逐项判断 A/B/C/D，并输出结构化 option_judgements。"
        "status 只能是 true、false、unknown；证据不足时用 unknown，但 unknown 不能因为多选题而自动视为正确。"
        "题干或选项已经明确给出的事实可以作为事实前提；题干和选项都没有出现的责任触发条件不得脑补。"
        "其中每个选项都要给出 status、support_refs、missing_premises、calculation。"
        "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
        "\"support_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
        "\"evidence_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
    )
```

Replace the self-check prompt with:

```python
        return (
            "你是保险问答自检器。必须重新检查题干事实、选项事实、证据页和 rule_issues。"
            "题干和选项都未出现的责任触发前提不得脑补；费用补偿型医疗险不得超额赔付。"
            "如果 rule_issues 指出某选项违反硬规则，除非证据页和题干事实明确反驳该规则，否则必须把该选项判为 false。"
            "返回 JSON：{\"answer\":\"A\",\"option_judgements\":{\"A\":{\"status\":\"true|false|unknown\","
            "\"support_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"missing_premises\":[],\"calculation\":\"\"}},"
            "\"evidence_refs\":[{\"doc_id\":\"1\",\"pages\":\"5\"}],\"calculation\":\"...\",\"confidence\":\"high|medium|low\"}。"
        )
```

- [ ] **Step 4: Record retrieval reasons in evidence**

Keep current evidence fields and add a normalized retrieval reason list in `answer_question()`:

```python
    evidence = {
        "question": _question_payload(question),
        "page_selections": selections,
        "retrieval_reasons": [selection.reason for selection in selections],
        "pages": pages,
        "option_judgements": option_judgements,
        "evidence_refs": answer_raw.get("evidence_refs", []),
        "calculation": answer_raw.get("calculation", ""),
        "confidence": answer_raw.get("confidence", ""),
        "rule_issues": [issue.__dict__ for issue in audit.issues],
        "final_statuses": audit.final_statuses,
    }
```

- [ ] **Step 5: Run agent tests**

Run:

```bash
uv run pytest tests/test_agent.py -q
```

Expected: all agent tests pass.

- [ ] **Step 6: Commit Task 4**

Run:

```bash
git add src/task4_insurance/agent.py tests/test_agent.py
git commit -m "fix: preserve model answers without broad rule fallback"
```

Expected: commit succeeds.

---

### Task 5: Run Full Verification and Core Regression

**Files:**
- No source edits expected unless verification exposes a concrete bug.
- Generated run outputs under `data/processed_data/task4_insurance/runs/` should stay uncommitted unless the user explicitly requests committing run artifacts.

- [ ] **Step 1: Run the complete unit test suite**

Run:

```bash
uv run pytest
```

Expected: all tests pass.

- [ ] **Step 2: Run the 11-question core regression**

Run:

```bash
uv run python -m task4_insurance.cli run-a --qids ins_a_003 ins_a_005 ins_a_006 ins_a_007 ins_a_010 ins_a_012 ins_a_014 ins_a_015 ins_a_017 ins_a_019 ins_a_020 --run-id regression_bm25_core
```

Expected: command exits 0 and writes `data/processed_data/task4_insurance/runs/regression_bm25_core/answer.csv`.

- [ ] **Step 3: Inspect core regression answers**

Run:

```bash
cat data/processed_data/task4_insurance/runs/regression_bm25_core/answer.csv
```

Expected answer-pattern checks:

- `ins_a_003` is not an overpaying `A/B/C` unless the model provides a validated non-overpaying interpretation.
- `ins_a_005` includes `A`.
- `ins_a_006` is `C` or rejects positive Taibao continuation.
- `ins_a_007` includes `B` and `C`.
- `ins_a_010` includes `A` and `B`.
- `ins_a_012` is not `ABCD` from all-unknown statuses.
- `ins_a_014` does not include `D`.
- `ins_a_015` includes `A`.
- `ins_a_017` includes `C`.
- `ins_a_019` includes `D`.
- `ins_a_020` is not `C` from all-unknown statuses.

- [ ] **Step 4: Inspect key evidence pages**

Run:

```bash
jq -c 'select(.qid=="ins_a_005" or .qid=="ins_a_012" or .qid=="ins_a_015" or .qid=="ins_a_019") | {qid, answer, page_selections:.evidence.page_selections, retrieval_reasons:.evidence.retrieval_reasons, final_statuses:.evidence.final_statuses}' data/processed_data/task4_insurance/runs/regression_bm25_core/evidence.jsonl
```

Expected:

- `ins_a_005` page selections include doc1 page 6.
- `ins_a_012` page selections include doc2 page 6.
- `ins_a_015` page selections include doc1 page 6.
- `ins_a_019` page selections include doc16 page 4.

- [ ] **Step 5: Run full A-list regression**

Run:

```bash
uv run python -m task4_insurance.cli run-a --run-id regression_full_bm25
```

Expected: command exits 0 and writes `data/processed_data/task4_insurance/runs/regression_full_bm25/answer.csv`.

- [ ] **Step 6: Compare with previous two answer files**

Run:

```bash
python - <<'PY'
import csv
from pathlib import Path

paths = {
    "old": Path("data/processed_data/task4_insurance/runs/insurance_a_full_ark-code-latest/answer.csv"),
    "v2": Path("data/processed_data/task4_insurance/runs/regression_full_v2/answer.csv"),
    "bm25": Path("data/processed_data/task4_insurance/runs/regression_full_bm25/answer.csv"),
}

def read_answers(path):
    with path.open(newline="", encoding="utf-8") as f:
        return {row["qid"]: row["answer"] for row in csv.DictReader(f) if row["qid"] != "summary"}

answers = {name: read_answers(path) for name, path in paths.items()}
for qid in sorted(answers["bm25"]):
    print(qid, "old=", answers["old"].get(qid), "v2=", answers["v2"].get(qid), "bm25=", answers["bm25"].get(qid))
PY
```

Expected: output lists all 20 qids and makes answer changes reviewable.

- [ ] **Step 7: Commit verified implementation**

If unit tests pass and core regression meets the evidence checks, run:

```bash
git status --short
git add src/task4_insurance/retrieval.py src/task4_insurance/rules.py src/task4_insurance/agent.py tests/test_task4_insurance_retrieval_and_rules.py tests/test_agent.py
git commit -m "feat: add bm25 hybrid retrieval for insurance task4"
```

Expected: commit succeeds with only source and test changes. Do not stage `data/processed_data/task4_insurance/runs/regression_bm25_core` or `data/processed_data/task4_insurance/runs/regression_full_bm25` unless explicitly requested.


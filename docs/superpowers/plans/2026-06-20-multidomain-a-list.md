# Multidomain A-List Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将当前已跑通 A 榜 `insurance_questions` 和 `financial_reports_questions` 的 PageIndex 问答链路扩展到 `financial_contracts_questions`、`regulatory_questions`、`research_questions`，并保持五类 A 榜可用同一 CLI 稳定运行、审计和复盘。

**Architecture:** 保持现有 `src/task4_insurance` 包名和流水线，在领域注册层新增三类 domain，在索引层新增多格式 `DocumentSource` 解析，在检索和问答层按 domain 选择 profile 与 prompt，在审计层保留保险硬规则并为非保险领域提供通用状态审计。PageIndex 子模块不改动，TXT/HTML 通过本地逻辑页转成 PageIndex 兼容的 cached `pages`。

**Tech Stack:** Python 3.11+, `uv`, `pytest`, `pymupdf`, Python 标准库 `html.parser`/`re`/`json`, OpenAI-compatible chat API, bundled `open_projects/PageIndex`.

---

## Scope Check

本计划覆盖一个可独立验收的增量：五类 A 榜 domain 可索引、可检索、可调用问答、可输出运行产物。它不重命名 `src/task4_insurance` 包，不修改 `open_projects/PageIndex` 子模块，不引入 embedding、非 Qwen reranker、多模型投票、OCR、结构化数据库或 B 榜无 `doc_ids` 的全库定位。

强约束：

- 正式推理问答阶段必须能配置为 Qwen 系列模型；当前 `ark-code-latest` 只作为开发默认值和兼容路径。
- 正式链路不得使用非 Qwen embedding/reranker/投票/纠错。
- A 榜题目自带 `doc_ids`，本轮所有召回、证据和输出必须限定在题目 `doc_ids` 内。
- `regulatory` 默认 corpus 只包含 A 榜题目引用的 15 个 doc_id，不扫描完整 `raw/regulatory`。
- 完整 A 榜 100 题总 token 预算按 5,000,000 控制；新增三类不能明显扩大单题 evidence 上下文。
- 计划文档只放关键接口、小片段和小 diff；完整实现进入代码仓库和后续 PR。

## Current Facts

当前代码已经具备可扩展骨架：

- `src/task4_insurance/domains.py` 注册 `insurance` 与 `financial_reports`，并通过 `DomainSpec` 暴露题目、raw、workspace、manifest、runs、检索 profile、审计 profile 和 summary keywords。
- `src/task4_insurance/config.py` 的 `AppConfig.default(domain=...)` 已能按 domain 派生路径。
- `src/task4_insurance/pageindex_adapter.py` 构造轻量 PageIndex 文档，当前仍只解析 PDF。
- `src/task4_insurance/retrieval.py` 已有 `RetrievalProfile`、BM25、树节点打分、规则加权和邻域扩展。
- `src/task4_insurance/agent.py` 已按 domain 切换保险/财报 prompt，并记录 model call usage。
- `src/task4_insurance/rules.py` 仅对保险有硬规则；财报走无领域硬规则审计；未知 domain 仍会报错。
- `src/task4_insurance/question_loader.py` 已用 `iter_domain_doc_ids(config)` 校验题目 `doc_ids`。
- `src/task4_insurance/cli.py` 已支持 `--domain`、`prepare-index`、`inspect-question`、`run-a`、`--qids`、`--limit`，并写 `run_meta.json`。

当前数据集事实：

- `financial_contracts_questions.json` 有 20 题，A 榜引用 13 个 doc_id；`raw/financial_contracts` 有 `text01.pdf` 到 `text14.pdf` 共 14 份。
- `regulatory_questions.json` 有 20 题，A 榜引用 15 个混合 doc_id；raw 目录包含 `txt/*.txt`、`html/*.html`、`attachments/*.pdf`。
- `research_questions.json` 有 20 题，A 榜引用 15 个 doc_id；`raw/research` 有 `pack2_text01.pdf` 到 `pack2_text20.pdf` 共 20 份。

## Review Findings Addressed

- 原计划要求通用审计检查顶层 `evidence_refs`，但当前 `audit_option_judgements(question, option_judgements)` 签名拿不到该字段；已改为要求新增可选关键字参数 `evidence_refs`，并在 `agent.answer_question()` 三处审计调用中传入模型返回值。
- 原计划把 `financial_reports` 也纳入“按 status 推荐答案”的通用审计，可能改变已跑通财报链路；已改为保留财报当前不推荐答案的审计语义，仅可复用通用格式/引用边界检查。
- 原计划使用“非保险即 generic”的兜底路由会让未知 domain 不再报错；已改为显式白名单路由，未知 domain 继续 `ValueError`。
- 原计划在 `document_sources.py` 的公开签名中直接使用 `DomainConfig`，但该类型定义在 `domains.py`，容易诱导运行时循环导入；已改为要求在 `document_sources.py` 内定义本地 `DocumentSourceConfig` `Protocol`。
- 原计划对 PDF helper “移动或包装”的措辞不够明确；已改为固定方案：PDF 抽取与 summary helper 迁移到 `document_sources.py`，`pageindex_adapter.py` 只保留兼容 wrapper。
- 原计划对非保险实体抽取使用“建议”表述，执行时可能遗漏；已改为必须覆盖公司、法规、数值、研报指标四类 helper。
- 原计划没有明确三类新增 domain 的 `load_questions()` 回归测试；已补充到 Task 1 的测试步骤。

## File Structure

Create:

- `src/task4_insurance/document_sources.py`  
  文档源解析与多格式解析模块。负责 `DocumentSource`、`resolve_document_source()`、`parse_document()`、PDF/TXT/HTML parser、逻辑页切分和 PageIndex 兼容文档构造。

- `tests/test_document_sources.py`  
  覆盖 PDF/TXT/HTML 解析、监管 mixed source resolution、PageIndex 兼容 shape 和 parser version。

Modify:

- `src/task4_insurance/domains.py`  
  新增三个 `DomainSpec`、summary keywords、`question_referenced_mixed` doc_id 策略，并保留 `domain_pdf_path()` 兼容 wrapper。

- `src/task4_insurance/pageindex_adapter.py`  
  使用 `resolve_document_source()` 和 `parse_document()` 替换 PDF-only 路径；manifest 写入并校验 `source_type` 与 `parser_version`。

- `src/task4_insurance/retrieval.py`  
  新增 `financial_contracts`、`regulatory`、`research` 三个 `RetrievalProfile`；泛化实体词抽取，使非保险题能抽出公司名、法规名、年份、金额、期限、条号和单位。

- `src/task4_insurance/agent.py`  
  新增三类 prompt；保留 shared JSON contract；确保 `repair_answer` domain independent。

- `src/task4_insurance/rules.py`  
  新增通用审计入口，供 `financial_reports`、`financial_contracts`、`regulatory`、`research` 使用；保留保险硬规则。

- `src/task4_insurance/question_loader.py`  
  保持 `load_questions(config)` 主入口和 `load_insurance_questions(config)` 兼容 wrapper；只允许为更清晰的 mixed corpus 错误信息做小改动，不改变过滤和校验语义。

- `src/task4_insurance/cli.py`  
  更新 CLI 描述、帮助文本、`prepare-index` 输出字段、`run_meta.json` 中的合规留痕；保持命令参数兼容。

- `README.md`  
  增加五类 domain、Qwen 正式运行配置、三类新增领域 smoke/full run 命令、输出目录和 token 预算检查。

Test:

- `tests/test_domains.py`
- `tests/test_config_and_questions.py`
- `tests/test_cli_and_pageindex.py`
- `tests/test_agent.py`
- `tests/test_task4_insurance_retrieval_and_rules.py`
- `tests/test_audit.py`

## Interface Contracts

### DomainSpec

`src/task4_insurance/domains.py` 继续作为领域注册唯一入口。字段保持现有语义，新增 domain 不绕过该 registry。

```python
SUPPORTED_DOMAIN_NAMES = (
    "insurance",
    "financial_reports",
    "financial_contracts",
    "regulatory",
    "research",
)
```

新增 domain 契约：

- `financial_contracts`
  - questions: `financial_contracts_questions.json`
  - raw: `raw/financial_contracts`
  - runs: `task4_financial_contracts/runs`
  - workspace: `financial_contracts_workspace`
  - manifest: `financial_contracts_manifest.json`
  - doc_id_strategy: `pdf_stem`
  - retrieval_profile: `financial_contracts`
  - audit_profile: `generic`
  - default_per_doc_limit: `5`
- `regulatory`
  - questions: `regulatory_questions.json`
  - raw: `raw/regulatory`
  - runs: `task4_regulatory/runs`
  - workspace: `regulatory_workspace`
  - manifest: `regulatory_manifest.json`
  - doc_id_strategy: `question_referenced_mixed`
  - retrieval_profile: `regulatory`
  - audit_profile: `generic`
  - default_per_doc_limit: `5`
- `research`
  - questions: `research_questions.json`
  - raw: `raw/research`
  - runs: `task4_research/runs`
  - workspace: `research_workspace`
  - manifest: `research_manifest.json`
  - doc_id_strategy: `pdf_stem`
  - retrieval_profile: `research`
  - audit_profile: `generic`
  - default_per_doc_limit: `6`

`domains.py` 不得在运行时导入 `AppConfig`，避免与 `config.py` 循环导入。需要 config 形状时使用当前已有的 `DomainConfig` `Protocol`。
`document_sources.py` 也不得在运行时导入 `domains.py`；如需类型提示，只能放在 `if TYPE_CHECKING` 下，解析逻辑直接读取 `config.domain_spec.doc_id_strategy`、`config.raw_doc_dir` 和 `config.questions_path`。

### DocumentSource

`src/task4_insurance/document_sources.py` 新增文档源契约：

```python
class DocumentSourceConfig(Protocol):
    domain: str
    raw_doc_dir: Path
    questions_path: Path
    split: str
    domain_spec: Any

@dataclass(frozen=True)
class DocumentSource:
    doc_id: str
    path: Path
    source_type: Literal["pdf", "txt", "html"]
```

公开函数：

```python
PARSER_VERSION = "logical-pages-v1"

def resolve_document_source(config: DocumentSourceConfig, doc_id: str) -> DocumentSource: ...
def parse_document(source: DocumentSource, summary_keywords: tuple[str, ...]) -> dict[str, Any]: ...
```

`resolve_document_source()` 规则：

- `insurance_range`：`raw/insurance/{doc_id}.pdf`。
- `pdf_stem`：在 `raw_doc_dir` 中查找 stem 等于 `doc_id` 的 PDF，后缀大小写不敏感，重复 stem 抛 `ValueError`。
- `question_referenced_mixed`：只用于 `regulatory`，按 `txt/{doc_id}.txt`、`html/{doc_id}.html`、`attachments/{doc_id}.pdf` 的优先级解析。

`iter_domain_doc_ids(config)` 规则：

- `insurance_range` 返回 `"1"` 到 `"16"`。
- `pdf_stem` 返回 raw 目录所有 PDF stem 的排序结果；因此合同会发现 14 份，研报会发现 20 份。
- `question_referenced_mixed` 直接读取 `config.questions_path` JSON，提取当前 A 榜题目中的去重 `doc_ids` 并逐一验证能 resolve；不要导入 `question_loader`。

### Parsed Document Shape

`parse_document()` 返回给 PageIndex 缓存的 dict 必须满足：

```python
{
    "type": "pdf",
    "source_type": "txt",
    "parser_version": "logical-pages-v1",
    "path": "...",
    "doc_name": "...",
    "doc_description": "",
    "page_count": 3,
    "pages": [{"page": 1, "content": "..."}],
    "structure": [
        {"title": "...", "node_id": "0000", "start_index": 1, "end_index": 1, "summary": "..."}
    ],
}
```

关键约束：

- `type` 对 PDF/TXT/HTML 都固定为 `"pdf"`，因为当前 PageIndex 本地 `get_page_content()` 只有 PDF 分支读取 cached `pages`。
- 真实来源写入 `source_type`，取值为 `"pdf"`、`"txt"`、`"html"`。
- `pages` 至少一页，`structure` 与 `pages` 页码一致。
- TXT/HTML 逻辑页目标长度为 1200-1800 中文字符；超长条文或段落按自然段拆分。
- TXT/HTML 的第 1 页必须包含标题、发布/修订日期或正文开头，方便施行日期类题召回。

### PageIndex Manifest

manifest 文档条目新增并持久化：

```json
{
  "source_path": ".../raw/regulatory/html/csrc_0271.html",
  "source_type": "html",
  "parser_version": "logical-pages-v1",
  "pageindex_doc_id": "uuid",
  "indexed_at": 1780000000.0
}
```

复用条件：

- `force == False`
- `pageindex_doc_id` 存在于 workspace
- `source_path` 完全一致
- 新增三类 domain 必须要求 `source_type` 与 `parser_version` 完全一致
- 旧 `insurance` / `financial_reports` manifest 缺少 `source_type` 或 `parser_version` 时，若来源仍是 PDF，可继续复用；被重新索引后写入新字段

### Retrieval Profiles

`retrieval.py` 中 `_PROFILES` 必须包含五类 domain。非保险实体抽取不应依赖保险产品名正则。

关键小 diff：

```diff
 _PROFILES: dict[str, RetrievalProfile] = {
     "insurance": INSURANCE_PROFILE,
     "financial_reports": FINANCIAL_REPORTS_PROFILE,
+    "financial_contracts": FINANCIAL_CONTRACTS_PROFILE,
+    "regulatory": REGULATORY_PROFILE,
+    "research": RESEARCH_PROFILE,
 }
```

新增抽词 helper 必须覆盖：

- `_extract_company_like_terms(text)`：匹配 `有限公司`、`集团`、`证券`、`银行`、`控股`、`会计师事务所` 等。
- `_extract_legal_refs(text)`：匹配书名号法规名和 `第X条`。
- `_extract_numeric_terms(text)`：覆盖金额、比例、期限、年份、工作日、CAGR。
- `_extract_research_metric_terms(text)`：覆盖市场规模、同比、复合增速、渗透率、出货量、收入、净利润、单位。

### Prompt Contract

所有 domain 的模型输出 JSON contract 保持一致：

```json
{
  "answer": "A",
  "option_judgements": {
    "A": {
      "status": "true|false|unknown",
      "support_refs": [{"doc_id": "text01", "pages": "3"}],
      "missing_premises": [],
      "calculation": ""
    }
  },
  "evidence_refs": [{"doc_id": "text01", "pages": "3"}],
  "calculation": "",
  "confidence": "high|medium|low"
}
```

领域 prompt 必须强调：

- `financial_contracts`：发行人、发行规模、评级、中介机构、募集资金、条款承诺逐字核对；跨文档题按 doc_id 分列事实再比较。
- `regulatory`：法规名称、条文、义务主体、期限、施行日期、`应当/可以/不得/原则上` 不得混淆。
- `research`：报告来源、年份、单位、币种、指标口径、CAGR/同比/市场规模计算；预测值与历史值不得混用。

### Generic Audit

`rules.audit_option_judgements()` 保持唯一入口：

```python
def audit_option_judgements(
    question: Question,
    option_judgements: dict[str, Any],
    *,
    evidence_refs: list[dict[str, Any]] | None = None,
) -> RuleAuditResult: ...
```

- `insurance`：保留现有硬规则。
- `financial_reports`：保留当前“无领域硬规则且不主动推荐答案”的行为，可通过 `_audit_generic_status_consistency(..., recommend_from_status=False)` 复用状态归一化和引用边界检查。
- `financial_contracts`、`regulatory`、`research`：走 `_audit_generic_status_consistency(..., recommend_from_status=True)`。
- 其它 domain：继续抛 `ValueError`，不能静默进入 generic 审计。

通用审计只做格式、状态和证据边界检查，不做领域事实判断。

关键规则：

- 非法 `status` 归一化为 `unknown`。
- `multi` 至少一个 true 时推荐所有 true 选项升序拼接。
- `mcq` / `tf` 只有一个 true 时推荐该选项。
- `mcq` / `tf` 多个 true 时设置 `needs_self_check=True`，不直接覆盖。
- 当 `recommend_from_status=False` 时，上述推荐答案规则不生效，但非法状态、冲突 issue 和引用越界检查仍保留。
- 模型 answer 选中 false 或漏掉 true 时记录 `answer_status_conflict`。
- `support_refs` 或顶层 `evidence_refs` 出现题目外 doc_id 时记录 `out_of_scope_evidence_ref` 并触发 self-check；旧测试不传 `evidence_refs` 时默认按空列表处理。

### Model Compliance

代码不得硬编码 Qwen 服务地址，但 README 和 `run_meta.json` 必须让正式运行配置可审计。

正式运行示例：

```bash
TASK4_MODEL=qwen-plus \
TASK4_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1 \
TASK4_API_KEY_ENV=DASHSCOPE_API_KEY \
uv run python -m task4_insurance.cli --domain regulatory run-a --run-id regulatory_a_full_qwen
```

`run_meta.json` 至少记录：

- `model`
- `base_url`
- `api_key_env`
- `domain`
- `question_count`
- `questions_path`
- `raw_doc_dir`
- `pageindex_manifest_path`
- `pageindex_workspace`

## Task Plan

### Task 1: Extend Domain Registry And Source Discovery

**Files:**

- Modify: `src/task4_insurance/domains.py`
- Modify: `src/task4_insurance/config.py`
- Create: `src/task4_insurance/document_sources.py`
- Modify: `tests/test_domains.py`
- Modify: `tests/test_config_and_questions.py`

- [ ] **Step 1: Add failing domain registry tests**

Add tests that assert:

```python
assert supported_domains() == (
    "insurance",
    "financial_reports",
    "financial_contracts",
    "regulatory",
    "research",
)
```

Also assert the three new `AppConfig.default(domain=...)` instances point to:

- `financial_contracts_questions.json`, `raw/financial_contracts`, `financial_contracts_workspace`, `financial_contracts_manifest.json`, `task4_financial_contracts/runs`
- `regulatory_questions.json`, `raw/regulatory`, `regulatory_workspace`, `regulatory_manifest.json`, `task4_regulatory/runs`
- `research_questions.json`, `raw/research`, `research_workspace`, `research_manifest.json`, `task4_research/runs`

In `tests/test_config_and_questions.py`, add one parametrized test:

```python
@pytest.mark.parametrize("domain,first_qid", [
    ("financial_contracts", "fc_a_001"),
    ("regulatory", "reg_a_001"),
    ("research", "res_a_001"),
])
def test_load_questions_for_new_domains_returns_20_a_questions(domain, first_qid):
    cfg = AppConfig.default(domain=domain)
    questions = load_questions(cfg)
    assert len(questions) == 20
    assert questions[0].qid == first_qid
    assert {q.domain for q in questions} == {domain}
    assert {q.split for q in questions} == {"A"}
    assert all(q.doc_ids for q in questions)
```

- [ ] **Step 2: Add failing source discovery tests**

In `tests/test_domains.py`, assert:

- `iter_domain_doc_ids(AppConfig.default(domain="financial_contracts"))` contains `text01` and `text14`, length `14`.
- `iter_domain_doc_ids(AppConfig.default(domain="research"))` contains `pack2_text01` and `pack2_text20`, length `20`.
- `iter_domain_doc_ids(AppConfig.default(domain="regulatory"))` length is `15` and includes `strict_v3_017_中华人民共和国反洗钱法`, `csrc_0271`, `csrc_0009_att1`.

- [ ] **Step 3: Run tests to verify failure**

Run:

```bash
uv run pytest tests/test_domains.py tests/test_config_and_questions.py -q
```

Expected before implementation: failures mention unsupported domains or unknown `doc_id_strategy`.

- [ ] **Step 4: Extend `DomainSpec` registry**

Add three `DomainSpec` entries and fixed `SUPPORTED_DOMAIN_NAMES` order. Keep the existing two specs unchanged except for comments or summary keywords required by new shared helpers.

- [ ] **Step 5: Add `DocumentSource` skeleton and resolver**

Create `src/task4_insurance/document_sources.py` with `DocumentSourceConfig`, the public dataclass and `resolve_document_source()`. In `domains.py`, import this resolver lazily inside the `question_referenced_mixed` branch only, so module import order stays acyclic. Keep `domain_pdf_path()` as compatibility wrapper for existing callers.

- [ ] **Step 6: Implement `question_referenced_mixed` without importing question loader**

In `iter_domain_doc_ids(config)`, read `config.questions_path` directly with `json.loads(...)`, filter entries by `domain` and `split`, extract unique `doc_ids`, and verify each resolves through `resolve_document_source(config, doc_id)`.

- [ ] **Step 7: Run focused tests**

Run:

```bash
uv run pytest tests/test_domains.py tests/test_config_and_questions.py -q
```

Expected: domain and question loading tests pass for all five domains.

- [ ] **Step 8: Commit**

```bash
git add src/task4_insurance/domains.py src/task4_insurance/config.py src/task4_insurance/document_sources.py tests/test_domains.py tests/test_config_and_questions.py
git commit -m "feat: register multidomain A-list sources"
```

### Task 2: Implement Multi-Format Document Parsing

**Files:**

- Modify: `src/task4_insurance/document_sources.py`
- Modify: `src/task4_insurance/pageindex_adapter.py`
- Create: `tests/test_document_sources.py`
- Modify: `tests/test_cli_and_pageindex.py`

- [ ] **Step 1: Add parser contract tests**

Create tests that call `parse_document()` for:

- `raw/financial_contracts/text01.pdf`
- `raw/regulatory/txt/strict_v3_017_中华人民共和国反洗钱法.txt`
- `raw/regulatory/html/csrc_0271.html`
- `raw/regulatory/attachments/csrc_0009_att1.pdf`

Assert each result has:

```python
assert parsed["type"] == "pdf"
assert parsed["source_type"] in {"pdf", "txt", "html"}
assert parsed["parser_version"] == PARSER_VERSION
assert parsed["page_count"] == len(parsed["pages"]) >= 1
assert parsed["structure"]
```

- [ ] **Step 2: Add TXT/HTML content quality tests**

Assert TXT parse contains `第一条` and `第二十八条` for `strict_v3_017_中华人民共和国反洗钱法.txt`. Assert HTML parse for `csrc_0271.html` contains `中国证监会行政处罚决定书（苏亚金诚）` and does not include large script/navigation fragments such as `function check()` in page 1 content.

- [ ] **Step 3: Run tests to verify parser failures**

Run:

```bash
uv run pytest tests/test_document_sources.py -q
```

Expected before implementation: import or assertion failures for missing parser functions.

- [ ] **Step 4: Move reusable PDF parsing helpers**

Move PDF text extraction, repeated header detection, page title and page summary helpers from `pageindex_adapter.py` into `document_sources.py`. Keep `PageIndexAdapter._build_lightweight_pdf_doc()` as a compatibility wrapper around `parse_document(DocumentSource(...))` so existing tests and callers continue to work.

- [ ] **Step 5: Implement TXT logical pages**

Split TXT by chapter/section/article headings first, then by paragraph when a chunk exceeds the target length. Build one structure node per logical page. Include document title and date-like heading text on page 1.

- [ ] **Step 6: Implement HTML logical pages**

Remove comments, `script`, `style`; extract `ArticleTitle`, `PubDate`, `ColumnName` meta values; prefer common content containers such as `TRS_Editor`, `content`, `detail`; fall back to body text with short navigation line filtering.

- [ ] **Step 7: Run parser tests**

Run:

```bash
uv run pytest tests/test_document_sources.py tests/test_cli_and_pageindex.py::test_build_lightweight_pdf_doc_includes_cached_pages_for_retrieval -q
```

Expected: tests pass and existing PDF cached pages behavior remains intact.

- [ ] **Step 8: Commit**

```bash
git add src/task4_insurance/document_sources.py src/task4_insurance/pageindex_adapter.py tests/test_document_sources.py tests/test_cli_and_pageindex.py
git commit -m "feat: parse pdf txt and html sources"
```

### Task 3: Wire Document Sources Into PageIndex Adapter

**Files:**

- Modify: `src/task4_insurance/pageindex_adapter.py`
- Modify: `tests/test_cli_and_pageindex.py`
- Modify: `tests/test_document_sources.py`

- [ ] **Step 1: Add failing manifest reuse tests**

Add tests for:

- New domain entries include `source_type` and `parser_version`.
- Reuse fails when `parser_version` changes.
- Legacy insurance/financial PDF manifest without `source_type` and `parser_version` remains reusable when `source_path` matches and `pageindex_doc_id` exists.

- [ ] **Step 2: Run tests to verify failure**

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py tests/test_document_sources.py -q
```

Expected before implementation: manifest assertions fail because entries only record `source_path`, `pageindex_doc_id`, `indexed_at`.

- [ ] **Step 3: Replace PDF-only indexing with document indexing**

In `prepare_index()`, replace:

```python
source_path = domain_pdf_path(self.config, doc_id).resolve()
pageindex_doc_id = self._index_pdf(source_path)
```

with source resolution and parsing:

```python
source = resolve_document_source(self.config, doc_id)
pageindex_doc_id = self._index_document(source)
```

- [ ] **Step 4: Add manifest reuse predicate**

Implement a focused helper such as `_is_reusable_entry(entry, source)` so the version/source-type logic is tested without constructing a full client.

- [ ] **Step 5: Ensure `get_pages()` works for TXT/HTML cached pages**

Add a small fake PageIndex client or object-level adapter test where `client.documents[doc_id]` contains a parsed TXT/HTML doc, `client.get_page_content()` returns cached `pages`, and `PageIndexAdapter.get_pages(contest_doc_id, "1")` returns content.

- [ ] **Step 6: Run adapter tests**

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py tests/test_document_sources.py -q
```

Expected: PageIndex adapter tests pass for legacy PDF and mixed source entries.

- [ ] **Step 7: Commit**

```bash
git add src/task4_insurance/pageindex_adapter.py tests/test_cli_and_pageindex.py tests/test_document_sources.py
git commit -m "feat: index multidomain document sources"
```

### Task 4: Add Retrieval Profiles And Generic Term Extraction

**Files:**

- Modify: `src/task4_insurance/retrieval.py`
- Modify: `tests/test_task4_insurance_retrieval_and_rules.py`

- [ ] **Step 1: Add failing query plan tests**

Add tests that build `Question` objects for:

- `financial_contracts`: question/options containing `主体信用评级`、`主承销商`、`发行规模`
- `regulatory`: question/options containing `第三十二条`、`30 个工作日`、`不得`、`应当`
- `research`: question/options containing `CAGR`、`2025`、`市场规模`、`亿元`

Assert `build_query_plan(question)` includes the relevant terms in global or option terms.

- [ ] **Step 2: Add retrieval behavior tests with synthetic pages**

Use the existing `FakeIndex` style to create three small docs:

- Contract page with `主体信用评级 AAA` and `主承销商`
- Regulatory page with `30 个工作日` and `差异报告`
- Research page with `CAGR` and `市场规模`

Assert `retrieve_evidence()` selects the target page for each domain.

- [ ] **Step 3: Run tests to verify unsupported-domain failure**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected before implementation: `Unsupported retrieval domain` for the three new domains.

- [ ] **Step 4: Add three retrieval profiles**

Add `FINANCIAL_CONTRACTS_PROFILE`, `REGULATORY_PROFILE`, `RESEARCH_PROFILE` using the keywords and synonyms from `docs/superpowers/specs/2026-06-20-multidomain-a-list-design.md`.

- [ ] **Step 5: Generalize key-term extraction**

Refactor `_extract_key_terms()` so insurance-specific markers are only used for `profile.name == "insurance"`, financial report markers remain for `financial_reports`, and new domain markers call generic company/legal/numeric/research extractors.

- [ ] **Step 6: Run retrieval tests**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected: existing insurance/financial retrieval tests and new domain retrieval tests pass.

- [ ] **Step 7: Commit**

```bash
git add src/task4_insurance/retrieval.py tests/test_task4_insurance_retrieval_and_rules.py
git commit -m "feat: add retrieval profiles for new A-list domains"
```

### Task 5: Add Domain Prompts And Prompt Tests

**Files:**

- Modify: `src/task4_insurance/agent.py`
- Modify: `tests/test_agent.py`

- [ ] **Step 1: Add failing prompt tests**

In `tests/test_agent.py`, assert:

- `_system_prompt("answer", "financial_contracts")` contains `发行人`、`评级`、`中介机构`
- `_system_prompt("answer", "regulatory")` contains `应当`、`不得`、`施行日期`
- `_system_prompt("answer", "research")` contains `年份`、`单位`、`复合增速`
- `_system_prompt("self_check", domain)` works for all three
- `_system_prompt("repair_answer", domain)` is identical across all five domains

- [ ] **Step 2: Run prompt tests to verify failure**

Run:

```bash
uv run pytest tests/test_agent.py -q
```

Expected before implementation: `Unsupported prompt domain` for new domains.

- [ ] **Step 3: Implement three prompt builders**

Add small helpers:

```python
def _financial_contracts_prompt(stage: str) -> str: ...
def _regulatory_prompt(stage: str) -> str: ...
def _research_prompt(stage: str) -> str: ...
```

Keep JSON output contract text aligned with existing insurance/financial prompts.

- [ ] **Step 4: Update `_system_prompt()` dispatch**

Dispatch by domain and keep `repair_answer` first so format repair remains domain independent.

- [ ] **Step 5: Run agent tests**

Run:

```bash
uv run pytest tests/test_agent.py -q
```

Expected: prompt dispatch and existing LLM JSON retry tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/agent.py tests/test_agent.py
git commit -m "feat: add prompts for multidomain A-list QA"
```

### Task 6: Implement Generic Status Audit

**Files:**

- Modify: `src/task4_insurance/rules.py`
- Modify: `src/task4_insurance/agent.py`
- Modify: `tests/test_task4_insurance_retrieval_and_rules.py`
- Modify: `tests/test_agent.py`

- [ ] **Step 1: Add failing generic audit tests**

Add tests for:

- `financial_contracts` multi with A/C true recommends `AC`.
- `regulatory` tf with A and B true triggers `needs_self_check=True` and `recommended_answer == ""`.
- `research` mcq with one true recommends that option.
- Existing `financial_reports` mcq with one true still keeps `recommended_answer == ""`.
- Unknown domain still raises `ValueError`.
- Unknown/invalid statuses normalize to `unknown`.
- Out-of-scope `support_refs` triggers `needs_self_check=True` and an issue code `out_of_scope_evidence_ref`.
- Out-of-scope top-level `evidence_refs` passed through `audit_option_judgements(..., evidence_refs=[...])` triggers the same issue code.

- [ ] **Step 2: Run audit tests to verify failure**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py tests/test_agent.py -q
```

Expected before implementation: unknown domain audit raises `ValueError`.

- [ ] **Step 3: Implement `_audit_generic_status_consistency()`**

Keep this helper facts-agnostic. It should inspect `question.options`, normalized statuses, answer format, option-level `support_refs` and top-level `evidence_refs` only. Add a required keyword parameter:

```python
def _audit_generic_status_consistency(
    question: Question,
    option_judgements: dict[str, Any],
    *,
    evidence_refs: list[dict[str, Any]],
    recommend_from_status: bool,
) -> RuleAuditResult: ...
```

- [ ] **Step 4: Preserve insurance hard-rule path**

Keep current insurance branch as the first domain-specific path. Replace the current financial-only branch with explicit domain routing:

```python
if question.domain == "financial_reports":
    return _audit_generic_status_consistency(
        question,
        option_judgements,
        evidence_refs=evidence_refs or [],
        recommend_from_status=False,
    )
if question.domain in {"financial_contracts", "regulatory", "research"}:
    return _audit_generic_status_consistency(
        question,
        option_judgements,
        evidence_refs=evidence_refs or [],
        recommend_from_status=True,
    )
raise ValueError(f"Unsupported domain for audit: {question.domain!r}")
```

- [ ] **Step 5: Pass top-level evidence refs from agent calls**

Update the three calls in `agent.answer_question()`:

```python
audit = audit_option_judgements(
    question,
    option_judgements,
    evidence_refs=answer_raw.get("evidence_refs", []),
)
```

Repeat the same pattern after `self_check` and after `repair_answer`, using the current response object for that stage.

- [ ] **Step 6: Strip or quarantine out-of-scope evidence after self-check**

In `agent.answer_question()`, after final audit, ensure final `evidence_refs` written to evidence output only include `question.doc_ids`. Keep the raw model response in `raw_response` for debugging.

- [ ] **Step 7: Run audit and agent tests**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py tests/test_agent.py -q
```

Expected: insurance hard-rule tests still pass; generic audit tests pass for four non-insurance domains.

- [ ] **Step 8: Commit**

```bash
git add src/task4_insurance/rules.py src/task4_insurance/agent.py tests/test_task4_insurance_retrieval_and_rules.py tests/test_agent.py
git commit -m "feat: add generic audit for non-insurance domains"
```

### Task 7: Update CLI, Run Metadata, And Documentation

**Files:**

- Modify: `src/task4_insurance/cli.py`
- Modify: `README.md`
- Modify: `tests/test_cli_and_pageindex.py`
- Modify: `tests/test_audit.py`

- [ ] **Step 1: Add failing CLI/meta tests**

Add tests that:

- `cli.main(["--domain", "regulatory", "run-a", "--limit", "1"])` constructs config with `domain == "regulatory"`.
- `_run_meta()` includes `model`, `base_url`, `api_key_env`, `domain`, `questions_path`, `raw_doc_dir`, `pageindex_manifest_path`.
- CLI help description lists five supported domains in a generic way rather than saying only insurance/financial reports.

- [ ] **Step 2: Run tests to verify current help/meta gaps**

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py tests/test_audit.py -q
```

Expected before implementation: domain construction may pass after Task 1, but help/meta assertions fail if text and fields are incomplete.

- [ ] **Step 3: Update CLI help and prepare-index output**

Change descriptions from PDF-only wording to document-source wording. `prepare-index` JSON output should include `domain`, `manifest`, `documents`, `seconds`.

- [ ] **Step 4: Update README**

Document:

- Five domain names and data paths
- Qwen formal-run environment variables
- `prepare-index`, `inspect-question`, `run-a --limit 3`, full `run-a` commands for all new domains
- Output directories
- Token budget check using `answer.csv` summary row

- [ ] **Step 5: Run CLI/doc related tests**

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py tests/test_audit.py -q
```

Expected: tests pass.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/cli.py README.md tests/test_cli_and_pageindex.py tests/test_audit.py
git commit -m "docs: document multidomain A-list runs"
```

### Task 8: Run Unit Regression And Local Index Smoke Tests

**Files:**

- Read: `data/public_dataset_upload/questions/group_a/*.json`
- Read/Write generated artifacts under: `data/processed_data/pageindex/`
- Read/Write generated artifacts under: `data/processed_data/task4_*_*/runs/`

- [ ] **Step 1: Run the full unit test suite**

Run:

```bash
uv run pytest
```

Expected: all tests pass.

- [ ] **Step 2: Build or reuse one-document indexes through inspect-question**

Run these with a development model config available in the environment:

```bash
uv run python -m task4_insurance.cli --domain financial_contracts inspect-question fc_a_001 --run-id fc_smoke_001
uv run python -m task4_insurance.cli --domain regulatory inspect-question reg_a_001 --run-id reg_smoke_001
uv run python -m task4_insurance.cli --domain research inspect-question res_a_001 --run-id res_smoke_001
```

Expected: each command exits 0, writes `answer.csv`, `evidence.jsonl`, `usage.jsonl`, `timings.jsonl`, `run_meta.json`.

- [ ] **Step 3: Run small-batch smoke tests**

Run:

```bash
uv run python -m task4_insurance.cli --domain financial_contracts run-a --limit 3 --run-id fc_smoke_3
uv run python -m task4_insurance.cli --domain regulatory run-a --limit 3 --run-id reg_smoke_3
uv run python -m task4_insurance.cli --domain research run-a --limit 3 --run-id res_smoke_3
```

Expected: each command exits 0 and `answer.csv` has 4 rows including summary.

- [ ] **Step 4: Inspect smoke artifacts**

Check:

```bash
python - <<'PY'
import csv, json
from pathlib import Path
for path in [
    Path("data/processed_data/task4_financial_contracts/runs/fc_smoke_3"),
    Path("data/processed_data/task4_regulatory/runs/reg_smoke_3"),
    Path("data/processed_data/task4_research/runs/res_smoke_3"),
]:
    rows = list(csv.DictReader((path / "answer.csv").open(encoding="utf-8")))
    meta = json.loads((path / "run_meta.json").read_text(encoding="utf-8"))
    assert len(rows) == 4, path
    assert rows[0]["qid"] == "summary", path
    assert meta["domain"] in {"financial_contracts", "regulatory", "research"}
    assert int(rows[0]["total_tokens"]) < 180000, path
print("smoke artifacts ok")
PY
```

Expected: prints `smoke artifacts ok`.

- [ ] **Step 5: Commit smoke-ready fixes if needed**

If smoke reveals deterministic parser/retrieval bugs, fix them in the relevant source file, add/adjust a focused regression test, rerun the failing command and `uv run pytest`, then commit with a message describing the bug class.

### Task 9: Full A-List Verification With Qwen Configuration

**Files:**

- Read/Write generated artifacts under: `data/processed_data/task4_*_*/runs/`
- Read: `README.md`

- [ ] **Step 1: Export formal model configuration**

Use the Qwen-compatible service available to the team:

```bash
export TASK4_MODEL=qwen-plus
export TASK4_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
export TASK4_API_KEY_ENV=DASHSCOPE_API_KEY
```

Expected: `echo "$TASK4_MODEL"` prints a Qwen model name and `$DASHSCOPE_API_KEY` is set in the shell environment.

- [ ] **Step 2: Run three new full A-list domains**

Run:

```bash
uv run python -m task4_insurance.cli --domain financial_contracts run-a --run-id financial_contracts_a_full_qwen
uv run python -m task4_insurance.cli --domain regulatory run-a --run-id regulatory_a_full_qwen
uv run python -m task4_insurance.cli --domain research run-a --run-id research_a_full_qwen
```

Expected: each command exits 0 and writes a 21-row `answer.csv` including summary.

- [ ] **Step 3: Run existing two domains if final submission needs unified 100-question artifacts**

Run:

```bash
uv run python -m task4_insurance.cli --domain insurance run-a --run-id insurance_a_full_qwen
uv run python -m task4_insurance.cli --domain financial_reports run-a --run-id financial_reports_a_full_qwen
```

Expected: each command exits 0 and writes a 21-row `answer.csv` including summary.

- [ ] **Step 4: Check token budget across five runs**

Run:

```bash
python - <<'PY'
import csv
from pathlib import Path
runs = [
    Path("data/processed_data/task4_insurance/runs/insurance_a_full_qwen/answer.csv"),
    Path("data/processed_data/task4_financial_reports/runs/financial_reports_a_full_qwen/answer.csv"),
    Path("data/processed_data/task4_financial_contracts/runs/financial_contracts_a_full_qwen/answer.csv"),
    Path("data/processed_data/task4_regulatory/runs/regulatory_a_full_qwen/answer.csv"),
    Path("data/processed_data/task4_research/runs/research_a_full_qwen/answer.csv"),
]
total = 0
for path in runs:
    rows = list(csv.DictReader(path.open(encoding="utf-8")))
    assert rows[0]["qid"] == "summary", path
    total += int(rows[0]["total_tokens"])
print(total)
assert total <= 5_000_000
PY
```

Expected: prints the aggregate token count and exits 0.

- [ ] **Step 5: Inspect evidence boundary**

Run:

```bash
python - <<'PY'
import json
from pathlib import Path
for path in Path("data/processed_data").glob("task4_*/runs/*_a_full_qwen/evidence.jsonl"):
    for line in path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        allowed = set(row["evidence"]["question"]["doc_ids"])
        for page in row["evidence"].get("pages", []):
            assert str(page.get("doc_id")) in allowed, (path, row["qid"], page.get("doc_id"))
        for ref in row["evidence"].get("evidence_refs", []):
            assert str(ref.get("doc_id")) in allowed, (path, row["qid"], ref.get("doc_id"))
print("evidence refs scoped")
PY
```

Expected: prints `evidence refs scoped`.

- [ ] **Step 6: Commit verification docs or final small fixes**

If README or tests need changes based on formal run observations, commit them:

```bash
git add README.md tests src
git commit -m "chore: finalize multidomain A-list verification"
```

## Acceptance Criteria

Minimum acceptance:

- `uv run pytest` passes.
- `supported_domains()` returns exactly five domains in fixed order.
- `load_questions(AppConfig.default(domain=...))` returns 20 questions for each of the five A-list domains.
- `financial_contracts` and `research` discover all raw PDF stems; `regulatory` discovers exactly the 15 A-list referenced mixed doc_ids.
- `parse_document()` handles PDF, TXT, HTML and regulatory attachment PDF, with `type == "pdf"` and correct `source_type`.
- `PageIndexAdapter.prepare_index(doc_ids=...)` writes manifest entries with `source_type` and `parser_version`.
- Existing `insurance` and `financial_reports` tests and paths do not regress.
- Existing `financial_reports` audit behavior does not start overriding answers from single true status; `recommended_answer` remains empty unless a future explicit财报规则 is introduced.
- Unknown audit domain still raises `ValueError`.

Runtime acceptance:

- Three new domains each pass `inspect-question` on the first A-list qid.
- Three new domains each pass `run-a --limit 3`.
- `answer.csv` rows contain legal answer formats for `mcq`/`tf`/`multi`.
- `evidence.jsonl` final evidence pages and refs do not include question-out-of-scope doc_id.
- `run_meta.json` records model/base_url/api_key_env/domain paths for audit.

Formal acceptance:

- Five A-list domains can complete full 100-question Qwen-configured runs.
- Aggregate `summary.total_tokens` across five `answer.csv` files is at or below 5,000,000.
- For `regulatory`, full run manifest includes all three source types: `txt`, `html`, `pdf`.
- For each new domain, manually inspect 5 random questions and confirm at least 4 have evidence pages containing the core fact needed by the question.

## Review Checklist

- Spec coverage: multi-format parsing is covered by Tasks 1-3; three profiles by Task 4; three prompts by Task 5; generic audit by Task 6; Qwen compliance and token budget by Tasks 7-9.
- Project fit: no task renames `src/task4_insurance`; no task edits `open_projects/PageIndex`; existing wrappers remain where tests currently use them.
- Interface consistency: `DocumentSource.source_type`, parsed `source_type`, manifest `source_type`, and tests all use the same values: `pdf`, `txt`, `html`.
- Evidence boundary: `RetrievalGuard`, scoped PageIndex, generic audit, and final artifact inspection all check question-level `doc_ids`.
- No large implementation blocks are embedded here; snippets only describe contracts, dispatch points and verification scripts.

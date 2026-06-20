# Financial Reports Generalization Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 将当前只支持 A 榜 `insurance_questions` 的 Task4 PageIndex 问答链路小型通用化，使同一套索引、检索、问答和审计框架可以稳定运行 A 榜 `financial_reports_questions`，同时保持保险 A 榜现有真实运行路径不回归。

**Architecture:** 新增轻量领域配置层，负责声明 domain、题目文件、原始文档目录、索引缓存位置、运行产物目录、摘要关键词、检索 profile 和审计策略。`config`、`question_loader`、`pageindex_adapter`、`cli` 改为依赖领域配置；`retrieval` 按 `question.domain` 选择保险或财报术语；`rules` 对财报先使用无保险硬规则的审计，避免保险业务规则污染财报判断。

**Tech Stack:** Python 3.11+, `uv`, `pytest`, `pymupdf`, `PyPDF2`, OpenAI-compatible chat API, bundled `open_projects/PageIndex`.

---

## Scope Check

本计划只覆盖 A 榜 `financial_reports` 的可运行通用化，不重命名 Python 包、不改 PageIndex 源码、不引入新数据库、不做大规模财务指标结构化抽取。目标是先获得稳定的财报问答流水线，再用运行产物分析是否需要更强的表格抽取或财务硬规则。

强约束：

- `insurance` 默认行为必须保留；不传 `--domain` 时仍运行保险 A 榜。
- `financial_reports` 的索引缓存、manifest 和 runs 必须与 `insurance` 隔离。
- 财报题不得触发保险硬规则，例如营运交通、医疗补偿、白血病复发等规则。
- 计划文档只放关键接口和小 diff；完整实现应进入代码仓库与后续 PR。

## Review Findings Addressed

本轮计划评审后修正以下问题：

- `domains.py` 若在运行时导入 `AppConfig`，会和 `config.py` 导入领域注册表形成循环导入风险；改为在计划中要求使用 config-like `Protocol` 或 `TYPE_CHECKING` 类型提示。
- 财报 PDF 发现只描述了 stem 规则，没有要求锁定当前数据集的 10 个 doc_id，容易漏掉未出现在 A 榜题目里的 `annual_cmb_2025_report`；已补充明确测试。
- prompt 测试原计划依赖 fake LLM / monkeypatch OpenAI client，测试成本偏高；改为要求 `_system_prompt(stage, domain)` 可直接测试。
- `financial_reports` 的默认 `per_doc_limit` 原计划写在 retrieval 里，容易形成散落硬编码；改为由 `DomainSpec.default_per_doc_limit` 声明，retrieval 仅读取配置。
- legacy manifest 兼容策略不够明确；已要求只对旧 insurance manifest 缺失 `domain` 字段做兼容，其它 domain 必须严格校验。

## Current State

- [src/task4_insurance/config.py](../../../src/task4_insurance/config.py) 写死 `insurance_questions.json`、`raw/insurance`、`insurance_workspace`、`insurance_manifest.json` 和 `task4_insurance/runs`。
- [src/task4_insurance/question_loader.py](../../../src/task4_insurance/question_loader.py) 只加载 `domain == "insurance"` 且只允许 `doc_ids` 为 `1..16`。
- [src/task4_insurance/pageindex_adapter.py](../../../src/task4_insurance/pageindex_adapter.py) 只会把 doc_id 映射到 `raw/insurance/{doc_id}.pdf`。
- [src/task4_insurance/cli.py](../../../src/task4_insurance/cli.py) 所有帮助文本、错误信息、运行 meta 和 doc_id 排序都假设保险场景。
- [src/task4_insurance/retrieval.py](../../../src/task4_insurance/retrieval.py) 的同义词和重点词均为保险领域。
- [src/task4_insurance/rules.py](../../../src/task4_insurance/rules.py) 只包含保险业务审计规则。
- 财报数据已存在：
  - `data/public_dataset_upload/questions/group_a/financial_reports_questions.json`
  - `data/public_dataset_upload/raw/financial_reports/*.PDF|*.pdf`

## File Structure

Create:

- `src/task4_insurance/domains.py`  
  领域配置契约、内置领域注册表、PDF doc_id 发现与 doc_id 到 PDF 路径解析。

- `tests/test_domains.py`  
  覆盖领域注册、财报 PDF 发现、大小写后缀解析、保险兼容包装函数。

Modify:

- `src/task4_insurance/config.py`  
  `AppConfig` 增加 `domain`、`split`、`domain_spec`、`raw_doc_dir`，保留 `raw_insurance_dir` 兼容属性；新增通用文档路径包装。

- `src/task4_insurance/question_loader.py`  
  新增 `load_questions(config)`，保留 `load_insurance_questions(config)` 作为兼容 wrapper。

- `src/task4_insurance/pageindex_adapter.py`  
  使用通用 doc_id 解析；manifest 默认 domain 来自 config；摘要关键词按领域配置；`_normalize_doc_ids` 改为依赖 config。

- `src/task4_insurance/retrieval.py`  
  新增财报检索 profile；按 `question.domain` 选择同义词、重点词、实体词和默认 per-doc 页数。

- `src/task4_insurance/rules.py`  
  `audit_option_judgements` 对 `financial_reports` 返回无领域硬规则的审计结果。

- `src/task4_insurance/agent.py`  
  系统 prompt 按 domain 生成；财报 prompt 强调年份、公司、单位、同比/比例计算和只用证据页。

- `src/task4_insurance/cli.py`  
  增加全局 `--domain`；用 `load_questions`；doc_id 排序改为领域顺序；meta 字段通用化。

- `README.md`  
  增加 `financial_reports` 运行命令、输出位置和回归说明。

Test:

- `tests/test_config_and_questions.py`
- `tests/test_cli_and_pageindex.py`
- `tests/test_agent.py`
- `tests/test_task4_insurance_retrieval_and_rules.py`
- 新增 `tests/test_domains.py`

## Interface Contracts

### DomainSpec

`src/task4_insurance/domains.py` 提供只读领域配置。字段含义固定，后续新增领域也走同一入口。

```python
@dataclass(frozen=True)
class DomainSpec:
    name: str
    split: str
    questions_filename: str
    raw_subdir: str
    run_subdir: str
    pageindex_workspace_name: str
    pageindex_manifest_name: str
    doc_id_strategy: str
    retrieval_profile: str
    audit_profile: str
    default_per_doc_limit: int
    summary_keywords: tuple[str, ...]
```

内置领域：

- `insurance`
  - questions: `insurance_questions.json`
  - raw: `raw/insurance`
  - runs: `task4_insurance/runs`
  - doc_id_strategy: `insurance_range`
  - profile: `insurance`
  - default_per_doc_limit: `4`
- `financial_reports`
  - questions: `financial_reports_questions.json`
  - raw: `raw/financial_reports`
  - runs: `task4_financial_reports/runs`
  - doc_id_strategy: `pdf_stem`
  - profile: `financial_reports`
  - default_per_doc_limit: `6`

### AppConfig

`AppConfig.default()` 保持向后兼容，新增可选 `domain`：

```python
config = AppConfig.default(domain="financial_reports", model_name="ark-code-latest")
```

契约：

- `domain` 默认为 `"insurance"`。
- `questions_path` 指向 `data/public_dataset_upload/questions/group_a/{questions_filename}`。
- `raw_doc_dir` 指向领域原始文档目录。
- `pageindex_workspace` 和 `pageindex_manifest_path` 按领域隔离。
- `task_runs_root` 按领域隔离。
- `raw_insurance_dir` 作为保险旧测试和旧调用兼容属性，不作为新代码内部依赖。

### Document Discovery

`domains.py` 提供：

```python
class DomainConfig(Protocol):
    domain: str
    raw_doc_dir: Path
    domain_spec: DomainSpec
```

- `supported_domains() -> tuple[str, ...]`
- `get_domain_spec(domain: str) -> DomainSpec`
- `iter_domain_doc_ids(config: DomainConfig) -> Iterator[str]`
- `domain_pdf_path(config: DomainConfig, doc_id: str) -> Path`

约束：

- `domains.py` 不得在运行时导入 `AppConfig`；若需要类型提示，只能用 `Protocol` 或 `if TYPE_CHECKING`。
- `insurance` doc_id 顺序仍为 `"1"` 到 `"16"`，路径仍为 `{doc_id}.pdf`。
- `financial_reports` doc_id 来自 PDF 文件 stem，例如 `annual_byd_2024_report.PDF` 对应 `annual_byd_2024_report`。
- 当前数据集的 financial doc_id 集合必须包含并仅包含：
  `annual_byd_2024_report`、`annual_byd_2025_report`、`annual_catl_2024_report`、`annual_catl_2025_report`、`annual_chinamobile_2025_report`、`annual_cmb_2025_report`、`annual_cscec_2024_report`、`annual_cscec_2025_report`、`annual_midea_2024_report`、`annual_midea_2025_report`。
- PDF 后缀大小写不敏感。
- 同一 raw 目录若出现两个相同 stem 的 PDF，抛 `ValueError`，错误信息包含重复 doc_id 和目录路径。
- 不存在的 doc_id 抛 `ValueError`，错误信息包含 domain 和 doc_id。

### Question Loading

新增通用入口：

```python
questions = load_questions(config)
```

契约：

- 只返回 `question.domain == config.domain` 且 `question.split == config.split` 的题目。
- `answer_format` 只允许 `mcq`、`multi`、`tf`。
- 每题必须有 `doc_ids`。
- `doc_ids` 必须存在于当前领域 PDF 集合。
- `load_insurance_questions(config)` 保留，内部调用 `load_questions(config)`，并要求 `config.domain == "insurance"`。

### PageIndex Manifest

每个领域单独 manifest：

- `data/processed_data/pageindex/insurance_manifest.json`
- `data/processed_data/pageindex/financial_reports_manifest.json`

manifest 契约：

```json
{
  "domain": "financial_reports",
  "documents": {
    "annual_byd_2024_report": {
      "source_path": "/Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/financial_reports/annual_byd_2024_report.PDF",
      "pageindex_doc_id": "generated-pageindex-doc-id",
      "indexed_at": 1780000000.0
    }
  }
}
```

`PageIndexAdapter.prepare_index(doc_ids=None)`：

- `doc_ids=None` 时索引当前 domain 的全部 PDF。
- `doc_ids=["annual_byd_2024_report"]` 时只索引给定 doc_id。
- 复用条件仍为：`force == False`、`pageindex_doc_id` 存在于 workspace、`source_path` 完全一致。

### Retrieval Profiles

`retrieve_evidence(question, index, per_doc_limit=None)` 改为按领域默认；默认值来自 `DomainSpec.default_per_doc_limit`，不要在多个模块重复写死：

- `insurance`: `per_doc_limit=4`
- `financial_reports`: `per_doc_limit=6`

财报 profile 的核心检索词应覆盖：

- 财务指标：`营业收入`、`营业总收入`、`归属于上市公司股东的净利润`、`归母净利润`、`经营活动产生的现金流量净额`
- 研发：`研发投入`、`研发费用`、`研发投入占营业收入比例`、`研发费用占营业收入比例`
- 分红回购：`现金分红`、`每10股派发`、`利润分配预案`、`分红占净利润比例`、`股份回购`
- 报表表头：`主要会计数据和财务指标`、`现金流量表`、`合并现金流量表`、`利润分配`
- 公司实体：`比亚迪`、`宁德时代`、`中国建筑`、`美的集团`、`中国移动`、`招商银行`

### Audit Strategy

`rules.audit_option_judgements(question, option_judgements)` 保持唯一外部入口。

契约：

- `question.domain == "insurance"`：继续使用现有保险规则。
- `question.domain == "financial_reports"`：不应用保险硬规则；根据模型输出归一化 `final_statuses`，`issues=[]`，`needs_self_check=False`，`recommended_answer=""`。
- 未知 domain 抛 `ValueError`，错误信息包含 domain。

### Prompt Strategy

`agent.py` 的 prompt builder 契约改为：

```python
def _system_prompt(stage: str, domain: str = "insurance") -> str:
    return _domain_prompt_for_stage(stage, domain)
```

`OpenAICompatibleLLM.complete_json()` 从 payload 中读取 `payload["question"]["domain"]` 后传给 `_system_prompt`。测试应优先直接调用 `_system_prompt("answer", "financial_reports")`，避免为验证静态 prompt 而构造真实 OpenAI client。

### CLI

新增全局参数：

```bash
uv run python -m task4_insurance.cli --domain financial_reports prepare-index
uv run python -m task4_insurance.cli --domain financial_reports inspect-question fin_a_001 --run-id fin_smoke_001
uv run python -m task4_insurance.cli --domain financial_reports run-a --limit 3 --run-id fin_smoke_3
uv run python -m task4_insurance.cli --domain financial_reports run-a --run-id financial_reports_a_full_ark
```

兼容命令：

```bash
uv run python -m task4_insurance.cli run-a --limit 1
```

仍等价于：

```bash
uv run python -m task4_insurance.cli --domain insurance run-a --limit 1
```

## Task 1: Add Domain Registry and Config Contract

**Files:**

- Create: `src/task4_insurance/domains.py`
- Modify: `src/task4_insurance/config.py`
- Test: `tests/test_domains.py`
- Test: `tests/test_config_and_questions.py`

- [ ] **Step 1: Write domain registry tests**

Add tests that assert:

- `supported_domains()` returns `("insurance", "financial_reports")`.
- `AppConfig.default()` defaults to insurance paths.
- `AppConfig.default(domain="financial_reports")` points to:
  - `financial_reports_questions.json`
  - `raw/financial_reports`
  - `financial_reports_workspace`
  - `financial_reports_manifest.json`
  - `task4_financial_reports/runs`
- `domain_pdf_path(financial_config, "annual_byd_2024_report")` resolves to the existing `.PDF` file.
- `domain_pdf_path(financial_config, "missing_report")` raises `ValueError`.
- `list(iter_domain_doc_ids(financial_config))` equals the 10 current financial report stems listed in the Document Discovery contract, including `annual_cmb_2025_report`.
- `insurance_pdf_path(config, "1")` still resolves to `raw/insurance/1.pdf`.
- Importing `task4_insurance.domains` alone does not import `task4_insurance.config` at runtime.

Run:

```bash
uv run pytest tests/test_domains.py tests/test_config_and_questions.py -q
```

Expected before implementation: import or assertion failures for missing domain helpers and `domain` config.

- [ ] **Step 2: Implement `domains.py`**

Implement the registry and document discovery. Keep the implementation small: hardcode only domain metadata; derive financial doc_ids by scanning PDFs in `raw_doc_dir`.

Key declaration:

```python
SUPPORTED_DOMAIN_NAMES = ("insurance", "financial_reports")
```

Important behavior:

- PDF matching is by `path.stem == doc_id` and `path.suffix.lower() == ".pdf"`.
- Financial doc order is lexicographic by doc_id.
- Insurance doc order remains numeric `1..16`.
- Use `doc_id_strategy` to choose between insurance numeric ids and PDF stem discovery.

- [ ] **Step 3: Update `AppConfig`**

Add `domain` and `split` fields, replace internal `raw_insurance_dir` use with `raw_doc_dir`, and keep a compatibility property.

Small diff shape:

```diff
- def default(cls, *, model_name=None, base_url=None, api_key_env=None) -> "AppConfig":
+ def default(cls, *, domain: str = "insurance", model_name=None, base_url=None, api_key_env=None) -> "AppConfig":
+     spec = get_domain_spec(domain)
```

`AppConfig.default(domain="financial_reports")` must compose all paths from `spec`.

- [ ] **Step 4: Preserve insurance compatibility wrappers**

Keep these names importable from `config.py`:

- `iter_insurance_doc_ids()`
- `insurance_pdf_path(config, doc_id)`

They may delegate to `domains.py`, but their external behavior and error semantics for `1..16` remain the same.

- [ ] **Step 5: Run focused tests**

Run:

```bash
uv run pytest tests/test_domains.py tests/test_config_and_questions.py -q
```

Expected after implementation: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/domains.py src/task4_insurance/config.py tests/test_domains.py tests/test_config_and_questions.py
git commit -m "feat: add task4 domain configuration"
```

## Task 2: Generalize Question Loading

**Files:**

- Modify: `src/task4_insurance/question_loader.py`
- Modify: `tests/test_config_and_questions.py`

- [ ] **Step 1: Write financial question loader tests**

Add tests that assert:

- `load_questions(AppConfig.default(domain="financial_reports"))` returns 20 questions.
- All loaded questions have `domain == "financial_reports"` and `split == "A"`.
- First question is `fin_a_001`.
- Every financial `doc_id` resolves through `domain_pdf_path(config, doc_id)`.
- `load_insurance_questions(AppConfig.default())` still returns the existing 20 insurance questions.

Run:

```bash
uv run pytest tests/test_config_and_questions.py -q
```

Expected before implementation: `load_questions` is missing or financial doc_id validation fails.

- [ ] **Step 2: Implement `load_questions(config)`**

Replace hardcoded insurance validation with domain-based validation.

Key contract:

```python
allowed_doc_ids = set(iter_domain_doc_ids(config))
if question.domain != config.domain or question.split != config.split:
    continue
```

Error messages should include `question.qid`, `config.domain`, and the unknown doc_ids.

- [ ] **Step 3: Keep `load_insurance_questions(config)`**

Make it a wrapper around `load_questions(config)` and require an insurance config. This protects old tests and old user commands.

- [ ] **Step 4: Run focused tests**

Run:

```bash
uv run pytest tests/test_config_and_questions.py tests/test_domains.py -q
```

Expected after implementation: PASS.

- [ ] **Step 5: Commit**

```bash
git add src/task4_insurance/question_loader.py tests/test_config_and_questions.py
git commit -m "feat: generalize A-list question loading"
```

## Task 3: Generalize PageIndex Adapter and Manifest Isolation

**Files:**

- Modify: `src/task4_insurance/pageindex_adapter.py`
- Modify: `tests/test_cli_and_pageindex.py`
- Test: `tests/test_domains.py`

- [ ] **Step 1: Write adapter tests for financial reports**

Add tests with a fake client and fake `_build_lightweight_pdf_doc` that assert:

- `PageIndexAdapter.prepare_index(doc_ids=["annual_byd_2024_report"])` writes exactly that doc_id into manifest.
- `source_path` ends with `annual_byd_2024_report.PDF`.
- financial manifest default is `{"domain": "financial_reports", "documents": {}}`.
- `prepare_index(doc_ids=["1"])` under financial config raises `ValueError`.
- Existing insurance limited-index test still passes.

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py tests/test_domains.py -q
```

Expected before implementation: adapter imports insurance-only path helpers and rejects financial doc_ids.

- [ ] **Step 2: Replace insurance path calls**

In `PageIndexAdapter.prepare_index`, replace:

```python
source_path = insurance_pdf_path(self.config, doc_id).resolve()
```

with domain-aware resolution:

```python
source_path = domain_pdf_path(self.config, doc_id).resolve()
```

Also change `_normalize_doc_ids` to accept `config` and validate against `iter_domain_doc_ids(config)`.

- [ ] **Step 3: Isolate manifest by domain**

Update `_load_manifest()`:

- If manifest does not exist, return `{"domain": config.domain, "documents": {}}`.
- If manifest exists and `manifest["domain"] != config.domain`, raise `ValueError`.
- If an old manifest lacks `domain`, accept it only when `config.domain == "insurance"`; add `"domain": "insurance"` on the next save.

- [ ] **Step 4: Make page summaries domain-aware**

Pass `config.domain_spec.summary_keywords` into `_page_summary` and `_looks_important`.

Financial summary keywords must include the terms listed in the Retrieval Profiles section. This improves PageIndex structure summaries without invoking an LLM tree build.

- [ ] **Step 5: Run focused tests**

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py tests/test_domains.py -q
```

Expected after implementation: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/pageindex_adapter.py tests/test_cli_and_pageindex.py tests/test_domains.py
git commit -m "feat: support domain-specific pageindex caches"
```

## Task 4: Add Financial Reports Retrieval Profile

**Files:**

- Modify: `src/task4_insurance/retrieval.py`
- Modify: `tests/test_task4_insurance_retrieval_and_rules.py`

- [ ] **Step 1: Write retrieval profile tests**

Use synthetic structures and pages, not real 300-page PDFs, to assert:

- `build_query_plan(fin_a_001_like_question)` contains `营业收入`、`归属于上市公司股东的净利润`、`经营活动产生的现金流量净额`、`研发投入`。
- `retrieve_evidence` for a financial question returns a page range containing the synthetic page with `主要会计数据和财务指标` or `利润分配预案` rather than falling back to page 1.
- `retrieve_evidence(financial_question, index)` uses `DomainSpec.default_per_doc_limit == 6` when `per_doc_limit` is omitted.
- Existing insurance retrieval tests still pass.

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected before implementation: financial key terms are missing or retrieval falls back to page 1.

- [ ] **Step 2: Introduce retrieval profiles**

Create a small internal profile abstraction in `retrieval.py`. Keep public functions unchanged.

Key snippet:

```python
profile = _retrieval_profile(question.domain)
priority_terms = profile.priority_terms
synonyms = profile.synonyms
```

Do not rename every existing helper if the diff becomes noisy; prefer adapting helper internals to read from the selected profile.

- [ ] **Step 3: Add financial keyword extraction**

Update `_extract_key_terms` to accept a profile and include:

- domain priority terms found in text;
- numeric values already supported by the current regex;
- finance-specific chunks containing `营收`、`收入`、`净利润`、`现金流`、`研发`、`分红`、`回购`、`同比`、`增长`、`下降`、`比例`。

Keep the current tokenization and BM25 logic intact.

- [ ] **Step 4: Set financial default page budget**

Change `retrieve_evidence(question, index, per_doc_limit: int | None = None)` so `per_doc_limit=None` chooses from the active domain spec:

- 4 for insurance;
- 6 for financial reports.

This is important because财报题常同时需要财务指标页和利润分配页。Do not duplicate the `6` literal outside the domain registry and retrieval tests.

- [ ] **Step 5: Run focused tests**

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected after implementation: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/retrieval.py tests/test_task4_insurance_retrieval_and_rules.py
git commit -m "feat: add financial reports retrieval profile"
```

## Task 5: Make Rules and Prompts Domain-Aware

**Files:**

- Modify: `src/task4_insurance/rules.py`
- Modify: `src/task4_insurance/agent.py`
- Modify: `tests/test_agent.py`
- Modify: `tests/test_task4_insurance_retrieval_and_rules.py`

- [ ] **Step 1: Write no-op financial audit tests**

Add tests that assert:

- A financial question with model statuses does not trigger insurance rule issues.
- `needs_self_check` is `False`.
- `recommended_answer` is empty.
- `final_statuses` reflect normalized model statuses.
- Existing insurance rule tests still pass.

Run:

```bash
uv run pytest tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected before implementation: insurance rules may run for all domains or no domain dispatch exists.

- [ ] **Step 2: Dispatch audit by domain**

At the top of `audit_option_judgements`, branch by `question.domain`.

Small diff shape:

```diff
 def audit_option_judgements(question, option_judgements):
+    if question.domain == "financial_reports":
+        return _audit_without_domain_rules(question, option_judgements)
+    if question.domain != "insurance":
+        raise ValueError(f"Unsupported domain for audit: {question.domain}")
     normalized = {letter: _normalize_status(option_judgements.get(letter, {})) for letter in question.options}
```

`_audit_without_domain_rules` should normalize statuses using existing `_normalize_status` and return no issues.

- [ ] **Step 3: Write prompt tests**

Call `_system_prompt(stage, domain)` directly so the tests do not require an API key or OpenAI client. Assert:

- insurance prompt still contains insurance-oriented wording;
- financial prompt contains `年报`、`财务指标`、`同比`、`单位`、`现金分红` or equivalent financial terms;
- `complete_json` still extracts `domain` from payload and calls `_system_prompt(stage, domain)`.

- [ ] **Step 4: Make `_system_prompt` domain-aware**

Change `_system_prompt` signature to `def _system_prompt(stage: str, domain: str = "insurance") -> str` and derive domain in `OpenAICompatibleLLM.complete_json`:

```python
domain = payload.get("question", {}).get("domain", "insurance")
```

Then call the domain-aware prompt builder. Keep `repair_answer` generic.

Financial answer prompt must instruct the model to:

- compare company and year explicitly;
- preserve units from evidence and show conversion in `calculation`;
- treat unknown evidence as `unknown`;
- not use outside financial knowledge.

- [ ] **Step 5: Run focused tests**

Run:

```bash
uv run pytest tests/test_agent.py tests/test_task4_insurance_retrieval_and_rules.py -q
```

Expected after implementation: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/rules.py src/task4_insurance/agent.py tests/test_agent.py tests/test_task4_insurance_retrieval_and_rules.py
git commit -m "feat: make audit and prompts domain-aware"
```

## Task 6: Add CLI Domain Selection and Generic Run Metadata

**Files:**

- Modify: `src/task4_insurance/cli.py`
- Modify: `tests/test_cli_and_pageindex.py`

- [ ] **Step 1: Write CLI tests**

Add tests that assert:

- `main(["--domain", "financial_reports", "run-a", "--limit", "1"])` constructs financial config and loads financial questions.
- `main(["run-a", "--limit", "1"])` still constructs insurance config.
- `_run_questions` sorts financial doc_ids without `int()` and prepares the exact doc_ids used by filtered questions.
- `_run_meta` includes `domain`, `split`, `questions_path`, `raw_doc_dir`, `pageindex_workspace`, `pageindex_manifest_path`, and `run_dir`.
- Unknown qid error uses the active domain in its message.

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py -q
```

Expected before implementation: parser has no `--domain`, and financial doc_id sorting fails with `ValueError`.

- [ ] **Step 2: Add global `--domain`**

Use choices from `supported_domains()`. Keep default `"insurance"`.

Small diff shape:

```diff
+ parser.add_argument("--domain", choices=supported_domains(), default="insurance")
- config = AppConfig.default(model_name=args.model, base_url=args.base_url, api_key_env=args.api_key_env)
+ config = AppConfig.default(domain=args.domain, model_name=args.model, base_url=args.base_url, api_key_env=args.api_key_env)
```

- [ ] **Step 3: Use generic loader and domain order**

Replace `load_insurance_questions(config)` with `load_questions(config)`.

Replace `key=int` sorting with an order map:

```python
doc_order = {doc_id: index for index, doc_id in enumerate(iter_domain_doc_ids(config))}
```

Sort by `(doc_order.get(doc_id, len(doc_order)), doc_id)`.

- [ ] **Step 4: Generic metadata**

Rename metadata field `raw_insurance_dir` to `raw_doc_dir`. Include `domain` and `split` from config, not hardcoded strings.

Keep output CSV format unchanged.

- [ ] **Step 5: Run focused tests**

Run:

```bash
uv run pytest tests/test_cli_and_pageindex.py -q
```

Expected after implementation: PASS.

- [ ] **Step 6: Commit**

```bash
git add src/task4_insurance/cli.py tests/test_cli_and_pageindex.py
git commit -m "feat: add domain selection to task4 cli"
```

## Task 7: README and End-to-End Verification

**Files:**

- Modify: `README.md`

- [ ] **Step 1: Update README commands**

Document:

- default insurance commands still work;
- financial reports commands:

```bash
uv run python -m task4_insurance.cli --domain financial_reports prepare-index
uv run python -m task4_insurance.cli --domain financial_reports inspect-question fin_a_001 --run-id fin_smoke_001
uv run python -m task4_insurance.cli --domain financial_reports run-a --limit 3 --run-id fin_smoke_3
uv run python -m task4_insurance.cli --domain financial_reports run-a --run-id financial_reports_a_full_ark
```

- financial output directory:

```text
data/processed_data/task4_financial_reports/runs/<run_id>/
```

- financial PageIndex cache:

```text
data/processed_data/pageindex/financial_reports_workspace/
data/processed_data/pageindex/financial_reports_manifest.json
```

- [ ] **Step 2: Run full unit test suite**

Run:

```bash
uv run pytest
```

Expected: all tests PASS.

- [ ] **Step 3: Run insurance smoke test**

Requires `ARK_API_KEY` or configured `TASK4_API_KEY_ENV`.

Run:

```bash
uv run python -m task4_insurance.cli run-a --limit 1 --run-id insurance_regression_smoke
```

Expected:

- command exits 0;
- `data/processed_data/task4_insurance/runs/insurance_regression_smoke/answer.csv` exists;
- `run_meta.json` has `"domain": "insurance"`;
- no new financial cache is created by this command.

- [ ] **Step 4: Run financial index smoke test**

Run:

```bash
uv run python -m task4_insurance.cli --domain financial_reports prepare-index
```

Expected:

- command exits 0;
- output JSON reports manifest path ending in `financial_reports_manifest.json`;
- manifest contains `"domain": "financial_reports"`;
- manifest documents include `annual_byd_2024_report`.

- [ ] **Step 5: Run financial single-question smoke test**

Run:

```bash
uv run python -m task4_insurance.cli --domain financial_reports inspect-question fin_a_001 --run-id fin_smoke_001
```

Expected:

- command exits 0;
- `data/processed_data/task4_financial_reports/runs/fin_smoke_001/fin_a_001/answer.csv` exists;
- `evidence.jsonl` includes only `annual_byd_2024_report` and `annual_byd_2025_report`;
- `run_meta.json` has `"domain": "financial_reports"`.

- [ ] **Step 6: Run financial batch smoke test**

Run:

```bash
uv run python -m task4_insurance.cli --domain financial_reports run-a --limit 3 --run-id fin_smoke_3
```

Expected:

- command exits 0;
- `answer.csv` contains `fin_a_001`、`fin_a_002`、`fin_a_003`;
- `errors.jsonl` is absent or empty;
- `usage.jsonl` records answer model calls.

- [ ] **Step 7: Commit docs and verified changes**

```bash
git add README.md
git commit -m "docs: document financial reports task4 run flow"
```

## Acceptance Criteria

Unit-level:

- `uv run pytest` passes.
- Existing insurance tests remain meaningful and do not get loosened just to pass.
- New tests cover:
  - domain config;
  - no runtime circular import between `domains.py` and `config.py`;
  - exact 10-file financial PDF discovery, including `annual_cmb_2025_report`;
  - financial question loading;
  - financial PDF path resolution;
  - financial PageIndex manifest isolation;
  - financial retrieval terms;
  - domain-spec-driven financial `per_doc_limit`;
  - no-op financial audit;
  - direct domain-aware prompt tests;
  - CLI `--domain financial_reports`.

Runtime:

- Default insurance command still works:

```bash
uv run python -m task4_insurance.cli run-a --limit 1 --run-id insurance_regression_smoke
```

- Financial reports commands work:

```bash
uv run python -m task4_insurance.cli --domain financial_reports prepare-index
uv run python -m task4_insurance.cli --domain financial_reports inspect-question fin_a_001 --run-id fin_smoke_001
uv run python -m task4_insurance.cli --domain financial_reports run-a --limit 3 --run-id fin_smoke_3
```

- Full financial A run can be started with:

```bash
uv run python -m task4_insurance.cli --domain financial_reports run-a --run-id financial_reports_a_full_ark
```

Output:

- Financial answers are written under `data/processed_data/task4_financial_reports/runs/<run_id>/answer.csv`.
- Financial evidence never contains doc_ids outside the current question's `doc_ids`.
- Insurance and financial PageIndex cache files are separate.

Quality:

- No insurance hard-rule issue appears for `financial_reports` evidence.
- For `fin_a_001`, retrieved evidence includes pages from both BYD 2024 and BYD 2025 annual reports.
- For `fin_a_001`, retrieval reasons mention at least one financial term such as `营业收入`、`净利润`、`现金流`、`研发投入`.

## Implementation Notes

- Keep package name `task4_insurance` for this change. Renaming the package to `task4` would increase blast radius and is not required for running财报 A 榜.
- Avoid changing `AuditWriter` CSV schema unless a failing test proves it is necessary. The current answer/evidence/usage artifacts are sufficient for both domains.
- Do not copy or mutate raw data files. All generated files stay under `data/processed_data`.
- If financial smoke tests reveal weak recall, tune only the financial retrieval profile and page budget first. Do not add财务硬规则 until evidence shows a repeated model failure pattern.
- Keep domain registry constants as the single source of truth for per-domain cache names, run directories, doc_id strategy, and default retrieval page budget.

## Self-Review

- Spec coverage: goals, architecture, file paths, interface contracts, tests, smoke verification, and acceptance criteria are covered.
- Placeholder scan: the plan contains no placeholder markers or unspecified implementation slots.
- Type consistency: `DomainSpec`, `AppConfig.default(domain="financial_reports")`, `load_questions(config)`, `iter_domain_doc_ids(config)`, and `domain_pdf_path(config, doc_id)` are named consistently across tasks.
- Review update: circular-import risk, exact financial doc discovery, domain-aware prompt testing, manifest compatibility, and retrieval page-budget ownership are now explicit requirements.

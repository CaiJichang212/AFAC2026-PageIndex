# Task4 保险/多领域 PageIndex 索引数据集构建流程

基于 `src/task4_insurance/` 13 个模块的源码,梳理出构建结构化 PageIndex 索引数据集的完整流程如下。

## 一、总体架构

```
原始语料 (raw/)
    ↓ [document_sources.py] 多源解析
逻辑页 (pages[]) + 扁平 structure
    ↓ [pageindex_adapter.py] 入库
PageIndex 工作区 (workspace/*.json) + manifest
    ↓ [pageindex_structure_rebuild.py] 可选重建
多层级 structure (1-2 层目录)
    ↓ [retrieval.py] 树+BM25 混合召回
证据页码 + 选项判断
    ↓ [rules.py + fact_cache.py] 规则仲裁
最终答案 + answer.csv
```

## 二、阶段详解

### 阶段 0:配置与领域注册

- [config.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/config.py) — `AppConfig` 统一拼装路径
  - `repo_root`、`processed_root = data/processed_data/`
  - `pageindex_workspace`、`pageindex_manifest_path`
  - 通过 `domain_spec` 动态切换 5 个领域
- [domains.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/domains.py) — `DomainSpec` 注册表
  - 5 个 `DomainSpec` 注册项(均归属 split="A" 的 A 列表):insurance / financial_reports / financial_contracts / regulatory / research
  - 关键字段:`doc_id_strategy`、`summary_keywords`、`default_per_doc_limit`
  - 三种 `doc_id_strategy`:
    - `insurance_range` — 固定 16 份 PDF,doc_id 取值范围 1-16(含两端,`iter_insurance_doc_ids` 用 `range(1, 17)`)
    - `pdf_stem` — 按文件名 stem 取 doc_id
    - `question_referenced_mixed` — 从题面 `doc_ids` 反查 txt/html/pdf

### 阶段 1:文档源定位与解析

入口 [document_sources.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/document_sources.py) 的 `parse_document()`:

```python
source = resolve_document_source(config, doc_id)   # 按 strategy 找文件
pages  = _extract_*_pages(source.path)             # 按 source_type 分支
structure = 每页生成 {title, node_id, start_index, end_index, summary}
```

| source_type | 解析函数 | 关键步骤 |
|---|---|---|
| `pdf` | `_extract_pdf_pages` | pymupdf 逐页取 `get_text()` |
| `txt` | `_extract_txt_pages` | 按"第X章/节/条"切段 → 1200-1800 字 chunk |
| `html` | `_extract_html_pages` | 去 script/style/comment → 抽 TRS_Editor 容器 → 转文本 |

通用优化:
- `_detect_repeated_header_lines` — 出现率 ≥ 40% 的首页非空行视为页眉,从 title 选取中排除(年报类长 PDF 关键)
- `_page_title` — 优先返回首个含中文字符的非空行
- `_page_summary` — 前 3 行 + 关键 token 命中行,上限 480 字

> 输出 doc dict 形如:
> ```python
> {"type":"pdf","source_type":"...","parser_version":"logical-pages-v1",
>  "path":..., "doc_name":..., "page_count":N,
>  "pages":[{"page":1,"content":"..."},...],
>  "structure":[{"title":...,"node_id":"0001","start_index":1,"end_index":1,"summary":...}]}
> ```

### 阶段 2:PageIndex 索引构建(核心)

[pageindex_adapter.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/pageindex_adapter.py) 是核心:

```python
class PageIndexAdapter:
    def prepare_index(self, *, force=False, doc_ids=None) -> manifest
```

#### 2.1 复用判定 `_is_reusable_entry()`

| 字段 | 复用条件 |
|---|---|
| `entry["pageindex_doc_id"]` | 必须存在且在 `client.documents` 中 |
| `entry["source_path"]` | 与当前 `Path.resolve()` 完全一致 |
| `entry["source_type"]` | 与 `source.source_type` 一致 |
| `entry["parser_version"]` | 必须等于当前 `PARSER_VERSION="logical-pages-v1"` |
| 旧版无 metadata | 仅 insurance / financial_reports 旧 PDF 可走 legacy 兼容 |

任一不满足 → 重新入库。

#### 2.2 入库 `_index_document()`

- 生成 `uuid` 作 `pageindex_doc_id`
- PDF 走 `_build_lightweight_pdf_doc` (经 `parse_document`)
- 非 PDF 直接 `parse_document`
- 写入 `client.documents[doc_id] = doc` 并 `client._save_doc()` 落盘

#### 2.3 Manifest 维护

`{domain, documents: {doc_id: {source_path, source_type, parser_version, pageindex_doc_id, indexed_at}}}`

- 每次 prepare 重新保存 → `processed_data/pageindex/<domain>_manifest.json`
- 加载时校验 `domain` 字段,防止跨域串味

#### 2.4 检索接口

```python
adapter.get_structure(doc_id)        # → structure 列表
adapter.get_pages(doc_id, "1-3,7")   # → [{page, content}, ...]
adapter.scoped(allowed_doc_ids)      # → QuestionScopedPageIndex (RetrievalGuard)
```

### 阶段 3:多层级 structure 重建(可选,补救)

[pageindex_structure_rebuild.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/pageindex_structure_rebuild.py) 解决历史问题:
> 当初版写入 `parser_version=logical-pages-v1` 时,structure 被压成扁平 per-page 列表,BM25 树分信号失效。

做法:
- 按域 `regex` 扫 `pages[].content`,识别章节标题
  - financial_reports: `重要提示|公司简介|第N节`
  - regulatory: `第N章/节/条`
  - research: `投资建议|核心观点|一、二、`
- 转 1-2 层树:
  - 命中 hit 序列 → level-1 当父节点,level-2 挂最近父节点
  - 父节点 `end_index = next.start - 1`,最后取 `total_pages`
- 严格条件:节点数 < 2 时**不写盘**,保留原扁平结构
- 写盘前自动备份 `.bak`

CLI:
```bash
python -m task4_insurance.pageindex_structure_rebuild \
    --domain regulatory --dry-run      # 预览
python -m task4_insurance.pageindex_structure_rebuild \
    --domain regulatory                # 实际写入
```

### 阶段 4:题目加载与验证

[question_loader.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/question_loader.py)
- 读取 `data/public_dataset_upload/questions/group_a/<domain>_questions.json`
- 校验:域匹配、split 匹配、`answer_format ∈ {mcq, multi, tf}`、`doc_ids` 非空、`doc_ids` 必须在域语料中
- 返回 `list[Question]`

### 阶段 5:混合检索(为索引而设)

[retrieval.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/retrieval.py) — 树+BM25:
- `build_query_plan` 根据 domain profile 抽取关键术语、同义词、风险词、优先级词
- `_score_tree_pages` 在 structure 节点上按 term 命中打分
- `BM25PageIndex` 对全页文本(token 含 2-gram/3-gram 中文)二次打分
- `_merge_scores` 合并树分 + BM25 + rule_boost
- 选 top-k 命中页后 `expand_page_window` 上下扩展 `radius` 页(各域不同)
- 输出 `list[RetrievalSelection]`,含 `pages` 字符串如 `"3-5,8,12-14"`

二次定向召回 `refine_evidence()` 在 `option_judgements` 出现 unknown 时按 `REFINE_DICTS` 补充新页(去重 + 字数预算)。

### 阶段 6:规则审计

[rules.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/rules.py) — 多层规则:

| 类别 | 函数 | 作用 |
|---|---|---|
| 领域专属 | `_apply_transport_premise_rule` 等 6 个 | 营运交通前提、医疗超赔、公式否定等 |
| 通用一致性 | `check_mutex_options` | 同单位数值互斥 |
| | `check_interval_options` | 区间越界 |
| | `check_unit_consistency` | 跨单位未换算 |
| | `check_answer_judgement_consistency` | answer vs status 矛盾 |
| 强制仲裁 | `enforce_interval_violation` | 唯一允许 true→false 的入口 |
| | `enforce_mcq_multi_true` | 单选多 true 选最高分项 |

输出 `RuleAuditResult { final_statuses, issues, needs_self_check, recommended_answer }`。

[fact_cache.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/fact_cache.py) — 跨题事实缓存:
- 仅 `status ∈ {true,false}` 且 `confidence ∈ {high,medium}` 才写入
- key = `(doc_id, term)`,同 `(qid, page)` 去重
- 注入下一题 prompt 的 `verified_facts` 字段(按 term 命中 + 按 doc 兜底)

### 阶段 7:统一答题与产物

[agent.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/agent.py) — `answer_question()` 总编排:

```
select → pages → audit → enforce → refine? → self_check? → repair?
        → finalize → tf prior fallback → fact_cache write
```

[cli.py](file:///data/liyc/test/AFAC2026-PageIndex/src/task4_insurance/cli.py) — CLI 三入口:
- `prepare-index [--force]`
- `run-a [--run-id] [--qids] [--limit] [--force-index]`
- `inspect-question <qid>`

输出(`runs/<run_id>/`):
- `run_meta.json` — 模型/路径/题量
- `evidence.jsonl` — 完整证据链
- `usage.jsonl` — 各阶段 token 用量
- `errors.jsonl`、`timings.jsonl`
- `answer.csv` — `qid, answer, prompt_tokens, completion_tokens, total_tokens`

## 三、构建 PageIndex 索引数据集的最小实操路径

```bash
# 1) 解析并构建索引(5 个域可任选,默认 insurance)
python -m task4_insurance.cli --domain insurance prepare-index
python -m task4_insurance.cli --domain financial_reports prepare-index
python -m task4_insurance.cli --domain financial_contracts prepare-index
python -m task4_insurance.cli --domain regulatory prepare-index
python -m task4_insurance.cli --domain research prepare-index

# 2) (可选)对结构被压扁的领域重建层级
python -m task4_insurance.pageindex_structure_rebuild --domain financial_reports
python -m task4_insurance.pageindex_structure_rebuild --domain financial_contracts
python -m task4_insurance.pageindex_structure_rebuild --domain regulatory
python -m task4_insurance.pageindex_structure_rebuild --domain research

# 3) 跑题
python -m task4_insurance.cli --domain insurance run-a
# 4) 检查单题
python -m task4_insurance.cli --domain insurance inspect-question ins_a_001
```

**核心产物**:
- `data/processed_data/pageindex/{domain}_workspace/*.json` — PageIndex doc 库(具体为 `insurance_workspace/`、`financial_reports_workspace/`、`financial_contracts_workspace/`、`regulatory_workspace/`、`research_workspace/`)
- `data/processed_data/pageindex/{domain}_manifest.json` — doc_id ↔ pageindex_doc_id 映射(具体为 `insurance_manifest.json`、`financial_reports_manifest.json`、`financial_contracts_manifest.json`、`regulatory_manifest.json`、`research_manifest.json`)
- `data/processed_data/task4_{domain}/runs/{run_id}/answer.csv` — 最终答案(具体 run_subdir 为 `task4_insurance/runs/`、`task4_financial_reports/runs/`、`task4_financial_contracts/runs/`、`task4_regulatory/runs/`、`task4_research/runs/`,run_id 默认 `YYYYMMDD_HHMMSS` 时间戳)
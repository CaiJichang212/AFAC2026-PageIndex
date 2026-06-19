# Task4 Insurance A

基于 [PageIndex](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/open_projects/PageIndex) 的 Task4 保险 A 榜问答链路。

## 任务范围

- 题目：`data/public_dataset_upload/questions/group_a/insurance_questions.json`
- 文档：`data/public_dataset_upload/raw/insurance/{1..16}.pdf`
- 领域 / 榜单：`insurance` / `A`

## 项目设计思路

链路分为三层，均位于 [src/task4_insurance](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance)：

1. 索引层 — [pageindex_adapter.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/pageindex_adapter.py)
   - 用 `pymupdf` 抽取每页文本，构造轻量结构（每页一个节点：`title` / `summary`），写入 `PageIndexClient` 工作区，避免 PageIndex 默认的 LLM 全量建树开销。
   - manifest 记录 `contest doc_id (1-16) → pageindex_doc_id` 映射，复用已建索引；`scoped()` 只暴露题目 `doc_ids` 范围内的页面。
2. 检索层 — [retrieval.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/retrieval.py)
   - 从题干 / 选项抽取产品名、引号 / 括号短语、保险术语同义词组（`INSURANCE_SYNONYMS`）和风险词（`RISK_TERMS`）构造 `QueryPlan`。
   - 树打分（命中 `title` / `summary`）+ BM25 全文打分 + 规则加权融合，按页排序后做 ±1 邻域扩展，得到 `RetrievalSelection`。
3. 问答层 — [agent.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py) + [rules.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/rules.py)
   - `OpenAICompatibleLLM` 以 JSON 模式调用模型，强制每个选项输出 `status / support_refs / missing_premises / calculation`。
   - `audit_option_judgements` 应用硬规则（营运交通触发前提、医疗费用补偿不超额、负向保障一致性、白血病复发场景等），命中即触发 `self_check`；最终格式不合法时再走 `repair_answer`。
   - `RetrievalGuard` 全程拦截题外 `doc_id`，确保答题只用题目自带文档。

辅助：[config.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/config.py)（路径 / 模型配置）、[question_loader.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/question_loader.py)（加载并校验 A 榜题目）、[audit.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/audit.py)（运行产物落盘）、[cli.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/cli.py)（命令入口）。

## 运行流程

`run-a` 单题流水线：

```
load_insurance_questions
  └─ PageIndexAdapter.prepare_index(doc_ids)        # 复用 / 新建 PageIndex 缓存
       └─ adapter.scoped(question.doc_ids)          # 限定可访问文档
            └─ retrieve_evidence                    # 树+BM25+规则 → 页码区间
                 └─ llm.complete_json("answer")     # 逐选项判断
                      └─ audit_option_judgements    # 硬规则审计
                           ├─ 命中 → "self_check"   # 重判
                           └─ 格式异常 → "repair_answer"
                                └─ AuditWriter      # 写入 csv / jsonl
```

## 环境准备

- Python `>=3.11`，`uv`，环境变量 `ARK_API_KEY`
- 默认模型（详见 [模型配置.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/%E6%A8%A1%E5%9E%8B%E9%85%8D%E7%BD%AE.md)）：
  - `model=ark-code-latest`，`base_url=https://ark.cn-beijing.volces.com/api/coding/v3`
  - 可用 `TASK4_MODEL` / `TASK4_BASE_URL` / `TASK4_API_KEY_ENV` 覆盖

```bash
uv sync
```

## 使用方式

CLI 入口 `python -m task4_insurance.cli`，三个子命令：

```bash
# 1) 构建 / 复用 16 份 PDF 的 PageIndex 索引
uv run python -m task4_insurance.cli prepare-index

# 2) 运行全部 A 榜题目（指定模型与 run_id）
uv run python -m task4_insurance.cli --model glm-5.1 run-a --run-id insurance_a_full_glm5.1

# 3) 单题调试
uv run python -m task4_insurance.cli inspect-question ins_a_001
```

全局参数（位于子命令前）：`--model` / `--base-url` / `--api-key-env`。

子命令参数：

- `prepare-index`：`--force`（强制重建）
- `run-a`：`--run-id`（默认时间戳）/ `--force-index` / `--qids ins_a_001 ...` / `--limit N`
- `inspect-question`：位置参数 `qid` / `--run-id` / `--force-index`

示例：

```bash
uv run python -m task4_insurance.cli run-a --run-id demo_run --qids ins_a_001 ins_a_002
uv run python -m task4_insurance.cli run-a --limit 5
```

## 输出位置

索引缓存：

- `data/processed_data/pageindex/insurance_workspace/`
- `data/processed_data/pageindex/insurance_manifest.json`

答题结果（`run-a` → `runs/<run_id>/`，`inspect-question` → `runs/<run_id>/<qid>/`）：

- `answer.csv`（含 `summary` token 合计行）
- `evidence.jsonl` / `usage.jsonl` / `errors.jsonl` / `timings.jsonl` / `run_meta.json`

## 测试

```bash
uv run pytest
```

## 说明

- 答题链路只使用题目自带 `doc_ids`，`RetrievalGuard` 阻止题外召回。
- 原始数据目录只读，全部中间产物写入 `data/processed_data/...`。
- PageIndex 源码位于 `open_projects/PageIndex/`，作为 git submodule 集成。

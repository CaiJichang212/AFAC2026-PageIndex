# Task4 PageIndex Multi-Domain QA

基于 [PageIndex](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/open_projects/PageIndex) 的 Task4 金融长文本 A 榜问答链路。当前支持五个领域：保险条款 (`insurance`)、上市公司财务报表 (`financial_reports`)、金融合同 (`financial_contracts`)、监管规章 (`regulatory`) 与研究报告 (`research`)，共用同一套索引、检索、问答与审计框架。

## 任务范围

- 保险（默认）
  - 题目：`data/public_dataset_upload/questions/group_a/insurance_questions.json`
  - 文档：`data/public_dataset_upload/raw/insurance/{1..16}.pdf`
  - 领域 / 榜单：`insurance` / `A`
- 财报
  - 题目：`data/public_dataset_upload/questions/group_a/financial_reports_questions.json`
  - 文档：`data/public_dataset_upload/raw/financial_reports/*.PDF|*.pdf`（10 份年报）
  - 领域 / 榜单：`financial_reports` / `A`
- 金融合同
  - 题目：`data/public_dataset_upload/questions/group_a/financial_contracts_questions.json`
  - 文档：`data/public_dataset_upload/raw/financial_contracts/*.pdf`
  - 领域 / 榜单：`financial_contracts` / `A`
- 监管规章
  - 题目：`data/public_dataset_upload/questions/group_a/regulatory_questions.json`
  - 文档：`data/public_dataset_upload/raw/regulatory/`（含 `html/`、`txt/` 等多源混合文档，按题目 `doc_ids` 解析）
  - 领域 / 榜单：`regulatory` / `A`
- 研究报告
  - 题目：`data/public_dataset_upload/questions/group_a/research_questions.json`
  - 文档：`data/public_dataset_upload/raw/research/*.pdf`
  - 领域 / 榜单：`research` / `A`

## 项目设计思路

链路分为三层 + 领域配置层，均位于 [src/task4_insurance](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance)：

0. 领域配置层 — [domains.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/domains.py) + [config.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/config.py)
   - `DomainSpec` 注册每个领域的题目文件、原始文档目录、PageIndex 工作区/manifest、运行产物目录、doc_id 解析策略、检索/审计 profile、默认 per-doc 页数和 summary 关键词。
   - `AppConfig.default(domain=...)` 按领域派生所有路径；同一套代码可在 `insurance` 与 `financial_reports` 上运行，索引和运行目录互不干扰。
1. 索引层 — [pageindex_adapter.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/pageindex_adapter.py)
   - 用 `pymupdf` 抽取每页文本，构造轻量结构（每页一个节点：`title` / `summary`），写入 `PageIndexClient` 工作区，避免 PageIndex 默认的 LLM 全量建树开销。
   - manifest 按领域隔离并标记 `"domain"` 字段，记录 `contest doc_id → pageindex_doc_id` 映射，复用已建索引；`scoped()` 只暴露题目 `doc_ids` 范围内的页面。
   - 页面 summary 关键词来自 `DomainSpec.summary_keywords`（保险关注现金价值/责任免除等，财报关注营业收入/归母净利润/经营现金流等）。
2. 检索层 — [retrieval.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/retrieval.py)
   - 按 `question.domain` 选择 `RetrievalProfile`（同义词、重点词、风险词、优先词），构造 `QueryPlan`。
   - 树打分（命中 `title` / `summary`）+ BM25 全文打分 + 规则加权融合，按页排序后做 ±1 邻域扩展。`per_doc_limit` 默认值来自 `DomainSpec.default_per_doc_limit`（保险=4、财报=6），单一事实源。
3. 问答层 — [agent.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py) + [rules.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/rules.py)
   - `OpenAICompatibleLLM` 以 JSON 模式调用模型；system prompt 按 `payload.question.domain` 在保险版与财报版之间切换，repair 共用一个格式修复 prompt。
   - `audit_option_judgements` 对 `insurance` 仍走全部硬规则（营运交通触发前提、医疗费用补偿不超额、负向保障一致性、白血病复发场景等），命中即触发 `self_check`；对 `financial_reports` 仅做状态规范化，不应用保险硬规则。最终格式不合法时再走 `repair_answer`。
   - `RetrievalGuard` 全程拦截题外 `doc_id`，确保答题只用题目自带文档。

辅助：[question_loader.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/question_loader.py)（`load_questions(config)` 通用加载，`load_insurance_questions(config)` 兼容 wrapper）、[audit.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/audit.py)（运行产物落盘）、[cli.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/cli.py)（含 `--domain` 全局参数的命令入口）。

## 运行流程

`run-a` 单题流水线（与 domain 无关）：

```
load_questions(config)
  └─ PageIndexAdapter.prepare_index(doc_ids)        # 按 domain 复用 / 新建 PageIndex 缓存
       └─ adapter.scoped(question.doc_ids)          # 限定可访问文档
            └─ retrieve_evidence                    # 树+BM25+规则 → 页码区间（按 domain profile）
                 └─ llm.complete_json("answer")     # 逐选项判断（按 domain prompt）
                      └─ audit_option_judgements    # insurance 走硬规则，financial_reports 仅做规范化
                           ├─ 命中 → "self_check"   # 重判
                           └─ 格式异常 → "repair_answer"
                                └─ AuditWriter      # 写入 csv / jsonl
```

## 环境准备

- Python `>=3.11`，`uv`，环境变量 `ARK_API_KEY`,已经配置在`.zshrc`中或`.env`文件。
- 默认开发模型（详见 [模型配置.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/%E6%A8%A1%E5%9E%8B%E9%85%8D%E7%BD%AE.md)）：
  - `model=ark-code-latest`，`base_url=https://ark.cn-beijing.volces.com/api/coding/v3`
  - 可用 `TASK4_MODEL` / `TASK4_BASE_URL` / `TASK4_API_KEY_ENV` 覆盖
- 正式提交（A 榜跑分）需切换到 Qwen 系列模型，环境变量示例：

  ```bash
  export TASK4_MODEL=qwen-plus
  export TASK4_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
  export TASK4_API_KEY_ENV=DASHSCOPE_API_KEY
  ```

```bash
uv sync
```

## 使用方式

CLI 入口 `python -m task4_insurance.cli`，三个子命令；通过全局参数 `--domain` 选择领域，默认 `insurance` 保持兼容。

### 保险（默认领域）

```bash
# 1) 构建 / 复用 16 份 PDF 的 PageIndex 索引
uv run python -m task4_insurance.cli prepare-index

# 2) 运行全部 A 榜题目（指定模型与 run_id）
uv run python -m task4_insurance.cli --model glm-5.1 run-a --run-id insurance_a_full_glm5.1

# 3) 单题调试
uv run python -m task4_insurance.cli inspect-question ins_a_001
```

不带 `--domain` 等价于 `--domain insurance`，保险流程与原版一致。

### 财报

```bash
# 1) 构建 / 复用 10 份年报的 PageIndex 索引
uv run python -m task4_insurance.cli --domain financial_reports prepare-index

# 2) 单题调试
uv run python -m task4_insurance.cli --domain financial_reports inspect-question fin_a_001 --run-id fin_smoke_001

# 3) 小批量回归（前 3 题）
uv run python -m task4_insurance.cli --domain financial_reports run-a --limit 3 --run-id fin_smoke_3

# 4) 完整 A 榜
uv run python -m task4_insurance.cli --domain financial_reports run-a --run-id financial_reports_a_full_ark
```

### 金融合同

```bash
# 1) 构建 / 复用 PageIndex 索引
uv run python -m task4_insurance.cli --domain financial_contracts prepare-index

# 2) 单题调试
uv run python -m task4_insurance.cli --domain financial_contracts inspect-question fc_a_001 --run-id fc_smoke_001

# 3) 小批量回归（前 3 题）
uv run python -m task4_insurance.cli --domain financial_contracts run-a --limit 3 --run-id fc_smoke_3

# 4) 完整 A 榜
uv run python -m task4_insurance.cli --domain financial_contracts run-a --run-id financial_contracts_a_full
```

### 监管规章

```bash
# 1) 构建 / 复用 PageIndex 索引（混合 html/txt 等多源文档）
uv run python -m task4_insurance.cli --domain regulatory prepare-index

# 2) 单题调试
uv run python -m task4_insurance.cli --domain regulatory inspect-question reg_a_001 --run-id reg_smoke_001

# 3) 小批量回归（前 3 题）
uv run python -m task4_insurance.cli --domain regulatory run-a --limit 3 --run-id reg_smoke_3

# 4) 完整 A 榜
uv run python -m task4_insurance.cli --domain regulatory run-a --run-id regulatory_a_full
```

### 研究报告

```bash
# 1) 构建 / 复用 PageIndex 索引
uv run python -m task4_insurance.cli --domain research prepare-index

# 2) 单题调试
uv run python -m task4_insurance.cli --domain research inspect-question res_a_001 --run-id res_smoke_001

# 3) 小批量回归（前 3 题）
uv run python -m task4_insurance.cli --domain research run-a --limit 3 --run-id res_smoke_3

# 4) 完整 A 榜
uv run python -m task4_insurance.cli --domain research run-a --run-id research_a_full
```

### 公共参数

全局参数（位于子命令前）：`--domain` / `--model` / `--base-url` / `--api-key-env`。

子命令参数：

- `prepare-index`：`--force`（强制重建）
- `run-a`：`--run-id`（默认时间戳）/ `--force-index` / `--qids ...` / `--limit N`
- `inspect-question`：位置参数 `qid` / `--run-id` / `--force-index`

示例：

```bash
uv run python -m task4_insurance.cli run-a --run-id demo_run --qids ins_a_001 ins_a_002
uv run python -m task4_insurance.cli --domain financial_reports run-a --qids fin_a_001 fin_a_002
```

## 输出位置

索引缓存按领域隔离：

- 保险：
  - `data/processed_data/pageindex/insurance_workspace/`
  - `data/processed_data/pageindex/insurance_manifest.json`
- 财报：
  - `data/processed_data/pageindex/financial_reports_workspace/`
  - `data/processed_data/pageindex/financial_reports_manifest.json`
- 金融合同：
  - `data/processed_data/pageindex/financial_contracts_workspace/`
  - `data/processed_data/pageindex/financial_contracts_manifest.json`
- 监管规章：
  - `data/processed_data/pageindex/regulatory_workspace/`
  - `data/processed_data/pageindex/regulatory_manifest.json`
- 研究报告：
  - `data/processed_data/pageindex/research_workspace/`
  - `data/processed_data/pageindex/research_manifest.json`

答题结果按领域分目录：

- 保险：`data/processed_data/task4_insurance/runs/<run_id>/`
- 财报：`data/processed_data/task4_financial_reports/runs/<run_id>/`
- 金融合同：`data/processed_data/task4_financial_contracts/runs/<run_id>/`
- 监管规章：`data/processed_data/task4_regulatory/runs/<run_id>/`
- 研究报告：`data/processed_data/task4_research/runs/<run_id>/`

每个 run 目录下：

- `answer.csv`（含 `summary` token 合计行）
- `evidence.jsonl` / `usage.jsonl` / `errors.jsonl` / `timings.jsonl` / `run_meta.json`（含 `domain`、`split`、`raw_doc_dir` 等元数据）

## Token 预算

A 榜五个领域全部跑完的 token 总预算 `≤ 5,000,000`。每个 run 目录下 `answer.csv` 末尾的 `summary` 行会汇总该次 run 的 `total_tokens`，可逐个加和检查总预算：

```bash
python - <<'PY'
import csv, glob
total = 0
for path in glob.glob("data/processed_data/task4_*/runs/*/answer.csv"):
    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            if row.get("qid") == "summary":
                total += int(row.get("total_tokens") or 0)
print("total_tokens:", total)
PY
```

## 审计 Profile

`audit_profile` 决定 [agent.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py) 中 `audit_option_judgements` 的行为：

- `insurance` 走全部硬规则（营运交通触发前提、医疗费用补偿不超额、负向保障一致性、白血病复发场景等），命中即触发 `self_check`。
- `financial_reports` 仅做状态规范化，不主动推荐，也不应用保险硬规则。
- `financial_contracts` / `regulatory` / `research` 均使用 `audit_profile=generic`：仅对模型输出做通用状态规范化（清洗格式、保留模型给出的状态），不应用任何领域硬规则，也不主动推荐答案。

## 测试

```bash
uv run pytest
```

## 说明

- 答题链路只使用题目自带 `doc_ids`，`RetrievalGuard` 阻止题外召回。
- 原始数据目录只读，全部中间产物写入 `data/processed_data/...`。
- PageIndex 源码位于 `open_projects/PageIndex/`，作为 git submodule 集成。

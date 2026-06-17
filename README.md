# Task4 Insurance A

用于运行 `Task4` 保险领域 `A 榜` 的 PageIndex 问答链路。

## 任务范围

- 题目：`data/public_dataset_upload/questions/group_a/insurance_questions.json`
- 文档：`data/public_dataset_upload/raw/insurance/*.pdf`（共 16 份，doc_id 1-16）
- 领域：`insurance`
- 榜单：`A`

## 环境准备

需要：

- Python `>=3.11`
- `uv`
- 已配置环境变量 `ARK_API_KEY`

默认模型配置（详见 [模型配置.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/%E6%A8%A1%E5%9E%8B%E9%85%8D%E7%BD%AE.md)）：

- `model`: `ark-code-latest`
- `base_url`: `https://ark.cn-beijing.volces.com/api/coding/v3`
- `api_key_env`: `ARK_API_KEY`

可通过环境变量覆盖默认值：`TASK4_MODEL`、`TASK4_BASE_URL`、`TASK4_API_KEY_ENV`。

安装依赖：

```bash
uv sync
```

## 运行方式

CLI 入口为 `python -m task4_insurance.cli`，提供三个子命令：`prepare-index`、`run-a`、`inspect-question`。

1. 构建或复用 16 份保险 PDF 的 PageIndex 索引

```bash
uv run python -m task4_insurance.cli prepare-index > logs/prepare-index-a-insurance.log 2>&1 &
```

2. 运行全部保险 A 榜题目

```bash
uv run python -m task4_insurance.cli --model glm-5.1 run-a --run-id insurance_a_full_glm5.1 > logs/run-a-insurance-all-glm5.1.log 2>&1 &
uv run python -m task4_insurance.cli --model deepseek-v4-pro run-a --run-id insurance_a_full_deepseek-v4-pro > logs/run-a-insurance-all-deseek-v4-pro.log 2>&1 &
uv run python -m task4_insurance.cli --model kimi-k2.6 run-a --run-id insurance_a_full_kimi-k2.6 > logs/run-a-insurance-all-kimi-k2.6.log 2>&1 &
uv run python -m task4_insurance.cli --model minimax-m3 run-a --run-id insurance_a_full_minimax-m3 > logs/run-a-insurance-all-minimax-m3.log 2>&1 &

```

3. 单题调试

```bash
uv run python -m task4_insurance.cli inspect-question ins_a_001 > logs/run-ins_a_001.log 2>&1 &
```

## 命令行参数

全局参数（位于子命令前）：

- `--model`：覆盖默认模型名
- `--base-url`：覆盖默认 OpenAI 兼容 `base_url`
- `--api-key-env`：指定 API Key 所在的环境变量名

`prepare-index` 子命令参数：

- `--force`：强制重建全部索引

`run-a` 子命令参数：

- `--run-id`：指定输出目录名；省略时使用 `YYYYMMDD_HHMMSS` 时间戳
- `--force-index`：答题前先重建索引
- `--qids`：仅运行指定题目，例如 `--qids ins_a_001 ins_a_002`
- `--limit`：在过滤后再截取前 N 题（正整数）

`inspect-question` 子命令参数：

- 位置参数 `qid`：题目 id，例如 `ins_a_001`
- `--run-id`：指定输出目录名
- `--force-index`：答题前重建索引

示例：

```bash
uv run python -m task4_insurance.cli run-a --run-id demo_run --qids ins_a_001 ins_a_002
uv run python -m task4_insurance.cli run-a --limit 5
```

## 输出位置

索引缓存：

- `data/processed_data/pageindex/insurance_workspace/`
- `data/processed_data/pageindex/insurance_manifest.json`

答题结果（`run-a` 写入 `runs/<run_id>/`，`inspect-question` 写入 `runs/<run_id>/<qid>/`）：

- `data/processed_data/task4_insurance/runs/<run_id>/answer.csv`
- `data/processed_data/task4_insurance/runs/<run_id>/evidence.jsonl`
- `data/processed_data/task4_insurance/runs/<run_id>/usage.jsonl`
- `data/processed_data/task4_insurance/runs/<run_id>/errors.jsonl`
- `data/processed_data/task4_insurance/runs/<run_id>/timings.jsonl`
- `data/processed_data/task4_insurance/runs/<run_id>/run_meta.json`

## 测试

使用 `pytest` 运行单元测试：

```bash
uv run pytest
```

## 说明

- 答题链路只使用题目自带 `doc_ids`，不会召回题外文档。
- 原始数据目录只读，中间产物全部写入 `data/processed_data/...`。
- PageIndex 源码位于 `open_projects/PageIndex/`，作为 git submodule 集成。

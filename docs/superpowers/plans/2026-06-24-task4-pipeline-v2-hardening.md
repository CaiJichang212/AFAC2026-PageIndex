# Task4 Pipeline v2 Hardening Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复 2026-06-24 高风险题重跑诊断暴露的 9 个 P0/P1 缺陷（流程崩溃、一致性闸门空裁决、fact_cache 写读不对称、判断方法论缺失），把 FinalScore 从 45.5 推向 55+，**且保证基线已答对的 65 题翻错率 = 0**。

**Architecture:** 维持 [`agent.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py) 现有 `answer → audit → refine → self_check → repair` 主流程，**只增强四个边界**：(1) `cli._answer_one` 外层兜底防 batch abort；(2) `rules.py` 闸门探测器配套 `enforce_*` 裁决函数，写入 `audit_log.gate_decisions`；(3) `fact_cache.py` 增加术语等价映射 + `_answer_one` 前置主动注入；(4) `agent.py` prompt 加入"主规则优先"硬约束 + tf 单 unknown 触发 refine。所有 enforce 决策**只可剔除/添加确证的 true 选项，绝不允许把 status=true 翻为 false**，以保护基线已答对题目。

**Tech Stack:** Python 3.11 / pytest / OpenAI-compatible LLM client（Qwen via Ark）/ 现有 `task4_insurance` 包

**诊断输入:** [pipeline-overhaul-diagnosis 结果](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/pipeline-overhaul-diagnosis结果.md)

---

## 一、目标与不退化约束

### 1.1 量化目标
| 指标 | 当前基线 | 本计划目标 | 验收门槛 | 可观测来源 |
|---|---|---|---|---|
| 5 领域 A 榜合计 FinalScore | 45.5 | ≥ 54 | 必达（需 gt-csv 或榜单回填） | 评测榜单 / `regression_check._final_score` |
| 基线↔新 run 答案翻转中"由对变错"次数 | — | **0** | **硬约束** | `regression_check.py --gt-csv` 输出 `correct_to_wrong` |
| `fc_a_006` 类批崩 | 1 次 | 0 | 必达 | `errors.jsonl` 行数 + `answer.csv` 行数完整 |
| `gate_decisions` 非空率（触发闸门题中） | 0% | ≥ 80% | 必达 | `evidence.jsonl.audit_log.gate_decisions` 长度统计 |
| `fact_cache_inject` 命中题数 / cache 已写入题数 | 1 / N | ≥ 30% | 期望 | `audit_log.triggers` 含 `fact_cache_inject` 计数 |

> **ground truth (gt-csv) 来源**：当前没有官方答案，gt-csv 由 [错题判断/总结.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/总结.md) 各领域报告中"建议答案"汇总（共 ~39 道有强嫌疑判定的题），其余 ~61 道按"基线答案 = 视为正确"处理。详见 Task 9。

### 1.2 不退化的强约束（贯穿所有 Task）
1. **enforce 函数禁止把 status=true 翻为 false**——**仅有一个例外**：`enforce_interval_violation` 在"原文证据数值越出选项区间"成立时允许剔除（理由是越界是结构化反证，且通过 unit test 覆盖）。其它任何 enforce 函数禁止 true → false。
2. 所有 enforce 决策必须落入 `audit_log.gate_decisions`（带 issue.code + 决策描述），便于回归回溯
3. 任一 enforce 函数都必须有对应的 unit test 覆盖"基线已答对场景"，断言决策**不修改**正确答案
4. CLI 全流程必须对任意 qid 的内部 exception 兜底，单题失败不阻塞 batch
5. `TERM_EQUIVALENCE` 必须按 **domain** 隔离（避免 research 的"客户资金杠杆"误注入到合同领域）

---

## 二、架构与文件清单

### 2.1 修改的文件
| 路径 | 责任 | 改动类型 |
|---|---|---|
| [`src/task4_insurance/cli.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/cli.py) | `_answer_one` 外层兜底 | 修改 |
| [`src/task4_insurance/agent.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py) | 闸门 enforce 接入 + fact_cache 主动注入 + refine 触发条件扩展 + prompt 主规则约束 + repair 兜底 | 修改 |
| [`src/task4_insurance/rules.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/rules.py) | 新增 5 个 `enforce_*` 函数；扩展 `answer_all_false` → `answer_no_true_status`；`mutex_value_conflict` 限定同主体同事项 | 修改 |
| [`src/task4_insurance/fact_cache.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/fact_cache.py) | 增加术语等价映射 + `lookup_by_doc` 批量查询 + `render_by_doc` | 修改 |
| [`tests/task4/test_consistency_gate.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_consistency_gate.py) | 新增 enforce 场景测试 + 不退化测试 | 修改 |
| [`tests/task4/test_fact_cache.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_fact_cache.py) | 新增 term-equivalence + by-doc lookup 测试 | 修改 |
| [`tests/task4/test_mutex_interval_unit.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_mutex_interval_unit.py) | 增加 reg_a_004 多主体不互斥 + 越界剔除决策测试 | 修改 |
| [`tests/task4/test_pipeline_smoke.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_pipeline_smoke.py) | 增加"repair 仍非法时 cli 兜底"用例 | 修改 |
| `scripts/regression_check.py` | 已存在；本计划只追加"基于 gt-csv 的翻错统计"用例 + 提供 gt-csv 数据；脚本本身改动很小 | 修改 |
| `data/processed_data/错误判断/gt_a.csv` | 新建：5 领域诊断报告中"建议答案"汇总，作为 regression_check 的 ground truth 来源 | 新建 |

### 2.2 不修改的文件
- `src/task4_insurance/retrieval.py`（refine 召回机制本轮不动）
- `src/task4_insurance/pageindex_adapter.py` / `pageindex_structure_rebuild.py`（PageIndex 结构是 Stage 2 范围）
- 任何 prompt 之外的 LLM 调用结构

### 2.3 接口契约（关键，模块间约定）

**`rules.py` 新增：**
```python
def enforce_interval_violation(
    question: Question,
    statuses: dict[str, str],
    issues: list[RuleIssue],
) -> list[str]:
    """对触发了 interval_boundary_violation 的 multi 选项，把 status 从 true 改为 false。
    返回被剔除的字母列表。仅对 multi/mcq 生效；不修改 true→false 之外的其它转移。"""

def enforce_mcq_multi_true(
    question: Question,
    statuses: dict[str, str],
    judgements: dict[str, Any],
    issues: list[RuleIssue],
) -> str | None:
    """单选题出现 >=2 个 true 时仲裁：
    1) 先看 support_refs 是否含原文数值条款（含 % / 元 / 倍 / 评级符号 AAA）
    2) 数值条款 > 评级符号 > 公司属性（按选项文本启发式打分）
    3) 返回胜出字母（写入 recommended_answer），不修改任何 status
    """

def enforce_answer_no_true_status(
    question: Question,
    statuses: dict[str, str],
    model_answer: str,
    issues: list[RuleIssue],
) -> str | None:
    """如果模型 answer 含字母但所有 status ∈ {false, unknown}，
    则把 answer 重置为「优先选 unknown 中 confidence 最高的字母 / 否则空字符串」，
    交回 LLM repair 或 batch 兜底。"""
```

**约束**：以上 enforce 函数**禁止**把任何 status=true 改为 false。`interval_boundary_violation` 是唯一例外，理由是"越界数值是结构化反证"——仍需测试覆盖。

**`fact_cache.py` 新增：**

```python
# 按 domain 隔离，避免跨域污染（例：客户资金杠杆 只在 research 注入）
TERM_EQUIVALENCE: dict[str, dict[str, tuple[str, ...]]] = {
    "research": {
        "客户资金杠杆": ("除客户资金杠杆", "客户资金外杠杆"),
        "占比":         ("贡献率", "份额"),
    },
    "financial_reports": {
        "现金分红":     ("利润分配", "派发现金分红", "每10股派"),
        "净利润 50%":   ("按净利润 50%", "净利润的 50%", "净利润 50% 即"),
    },
    # 其它 domain 暂留空字典；按错题报告中"术语漂移"实例陆续补
}

def lookup_by_doc(self, doc_id: str) -> list[FactEntry]:
    """返回某 doc_id 下所有 entry（用于"已核事实"主动注入）。"""

def render_by_doc(
    self,
    doc_ids: Iterable[str],
    *,
    max_entries: int = 5,
    max_chars_per_entry: int = 200,
) -> str:
    """按 doc_id 批量召回（不依赖 term 字符串匹配）。"""
```

**FactCache 构造现在需要 `domain` 参数**（已有 [`fact_cache.py#L38`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/fact_cache.py#L38)）：`render_for_prompt` 在做 term 匹配时只查 `TERM_EQUIVALENCE.get(self.domain, {})`，不跨 domain。

**`agent.py` 改动点：**
1. `verified_facts_text` 拼接同时调用 `render_for_prompt`（term 匹配）+ `render_by_doc`（doc-level），去重后注入
2. `_should_refine`：tf 模式下任一选项 unknown 即触发（原仅"双 unknown"触发）
3. 在 `audit_option_judgements` 返回后立即调用 enforce 函数链，把决策写入 `audit_log.gate_decisions`
4. system prompt 增加："**当条款主规则成立且题干未给出例外触发条件时，应判 true。不得仅以扣减条款/边角条件作为 unknown 理由。**"

**`cli.py` 改动点：**

```python
def _answer_one(...):
    started = time.perf_counter()
    try:
        result = answer_question(...)
    except Exception as exc:
        audit.record_error(question.qid, "answer_question", repr(exc))
        # 构造一个完整的 AnswerResult（非 stub），保持 evidence.jsonl schema 不变
        fallback = _fallback_answer_result(question, exc, llm_model_name=getattr(llm, "model_name", ""))
        audit.record_result(fallback)
        return fallback
    finally:
        audit.record_timing(question.qid, "answer_question", time.perf_counter() - started)
    ...
```

`_fallback_answer_result(question, exc, llm_model_name)` 必须返回 **完整的 `AnswerResult`**（带空 `TokenUsage()`、`evidence={"audit_log": {"triggers": ("cli_fallback",), ...}, "fallback_reason": repr(exc)}`、`raw_response={}`、`model_calls=[]`）——避免破坏 [`audit.py#L22-33`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/audit.py#L22-L33) 的字段访问与 `write_answer_csv` 的 token 汇总。

`answer` 字段规则：tf → 领域先验（`_TF_DOMAIN_PRIORS`）；mcq → `"A"`；multi → `""`。

---

## 三、Tasks（按依赖顺序）

> 每个 Task 都要在结束时 commit；commit message 前缀 `feat:` / `fix:` / `test:` / `chore:`。

### Task 1：CLI 全流程兜底（防 batch abort）

**Files:**
- Modify: [`src/task4_insurance/cli.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/cli.py#L170-L197)
- Modify: [`src/task4_insurance/audit.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/audit.py)
- Test: [`tests/task4/test_pipeline_smoke.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_pipeline_smoke.py)

- [ ] **Step 1.1 写失败测试**：在 `test_pipeline_smoke.py` 新增 `test_repair_failure_does_not_abort_batch`，构造一个 `_ScriptedLLM`：answer 阶段返回 `{"answer":"unknown"}`，repair 阶段返回 `{"answer":""}`；连续跑 3 个 qid，断言所有 3 题都进 `answer.csv`，并且失败题在 `errors.jsonl` 留迹。

- [ ] **Step 1.2 跑测试确认失败**：`pytest tests/task4/test_pipeline_smoke.py::test_repair_failure_does_not_abort_batch -v`，预期 `ValueError`。

- [ ] **Step 1.3 把 `_TF_DOMAIN_PRIORS` 从 [`agent.py#L387-393`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L387) 提取到 [`domains.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/domains.py)**：cli/agent 都从 domains 导入，避免 cli ↔ agent 循环依赖。

- [ ] **Step 1.4 实现 `_fallback_answer_result`**：在 `cli.py` 顶层加入函数。**严格遵守接口契约**（§2.3）：返回完整 `AnswerResult` 而非 stub，`evidence["audit_log"]["triggers"]` 含 `"cli_fallback"`，`usage=TokenUsage()`，`model_calls=[]`。

- [ ] **Step 1.5 改造 `_answer_one`**：把 [`cli.py#L180-L197`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/cli.py#L180) 的 `try / except: raise` 改成捕获 → 写 errors.jsonl → 记 record_result(fallback) → 返回 fallback。绝不再抛。

- [ ] **Step 1.6 跑测试确认通过**：`pytest tests/task4/test_pipeline_smoke.py -v`，预期全 PASS。**额外断言** `write_answer_csv` 输出的 csv 行数 = 输入 qid 数（含 fallback 题）。

- [ ] **Step 1.7 跑回归**：`pytest tests/task4/` 全套，确认未引入回退。

- [ ] **Step 1.8 commit**：

```bash
git add src/task4_insurance/cli.py src/task4_insurance/audit.py tests/task4/test_pipeline_smoke.py
git commit -m "fix: prevent batch abort when repair returns invalid answer"
```

---

### Task 2：`enforce_interval_violation` 越界自动剔除

**Files:**
- Modify: [`src/task4_insurance/rules.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/rules.py#L647-L692)
- Modify: [`src/task4_insurance/agent.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L184-L191)（接入 enforce）
- Test: [`tests/task4/test_mutex_interval_unit.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_mutex_interval_unit.py)

- [ ] **Step 2.1 写失败测试 1（剔除场景，重现 fc_a_004 D）**：题干 4 选项，D 文本"资产负债率在 63% 至 66% 之间"，证据中含 66.38%；输入 `option_judgements` 让 D=true；调用 `enforce_interval_violation` 后断言 `statuses["D"]=="false"`，返回值 `==["D"]`。

- [ ] **Step 2.2 写失败测试 2（不退化场景）**：题干区间为 [10%, 20%]，证据值 15%；输入 D=true；断言 `enforce_interval_violation` 不修改 statuses。

- [ ] **Step 2.3 跑测试确认失败**：`pytest tests/task4/test_mutex_interval_unit.py::test_enforce_interval_violation_kicks_out_violator -v`

- [ ] **Step 2.4 实现 `enforce_interval_violation`**：在 `rules.py` 现有 `check_interval_options` 下方新增；按 issue.option_ids 把 statuses 改 false，返回剔除字母列表。

- [ ] **Step 2.5 在 `agent.py` 接入**：在 `audit_option_judgements` 调用后，把 enforce 决策追加到 `audit_gate_decisions`：

```python
removed = enforce_interval_violation(question, audit.final_statuses, audit.issues)
if removed:
    audit_gate_decisions.append(f"interval_violation_remove→{removed}")
```

- [ ] **Step 2.6 跑测试确认通过 + 回归**：`pytest tests/task4/test_mutex_interval_unit.py tests/task4/test_consistency_gate.py -v`

- [ ] **Step 2.7 commit**：

```bash
git commit -m "feat: enforce interval_boundary_violation by removing offending true options"
```

---

### Task 3：`enforce_mcq_multi_true` 单选仲裁

**Files:**
- Modify: `src/task4_insurance/rules.py`
- Modify: `src/task4_insurance/agent.py`（接入 enforce，覆盖 `_finalize_answer` 前的 recommended_answer）
- Test: `tests/task4/test_consistency_gate.py`

- [ ] **Step 3.1 写失败测试（fc_a_015 场景）**：mcq 4 选项，A 文本 "主体信用等级 AAA"，B 文本 "注册金额不超过 180 亿元"；A/B status=true，C/D=false；调用 `enforce_mcq_multi_true` 后断言返回 "B"（数值条款优先于评级符号）。

- [ ] **Step 3.2 写不退化测试**：mcq 中只有一个 true，断言 enforce 返回 None（不干预）。

- [ ] **Step 3.3 跑测试确认失败**：`pytest tests/task4/test_consistency_gate.py::test_enforce_mcq_multi_true_prefers_numeric -v`

- [ ] **Step 3.4 实现 `enforce_mcq_multi_true`**：在 `rules.py` 中新增。打分启发式：
  - 选项文本含数字+单位（%, 元, 倍, 亿, 万） +3
  - 含评级符号（AAA, AA+, A）+2
  - 含日期/年份 +1
  - 平票时按字母序较小者胜出（保证决定性）

  ⚠️ **不修改 statuses**，只返回胜出字母作为 `recommended_answer` 的覆盖项。

- [ ] **Step 3.5 接入 `agent.py`**：在 `_finalize_answer` 调用之前：

```python
if any(i.code == "mcq_multi_true" for i in audit.issues):
    winner = enforce_mcq_multi_true(question, audit.final_statuses, option_judgements, audit.issues)
    if winner:
        audit_gate_decisions.append(f"mcq_multi_true_pick→{winner}")
        audit = replace(audit, recommended_answer=winner)
```
（`replace` 需要 import dataclasses；注意 `RuleAuditResult` 是 frozen dataclass）

- [ ] **Step 3.6 测试通过 + 回归全套**：`pytest tests/task4/ -v`，关注 `test_pipeline_smoke` 是否回归。

- [ ] **Step 3.7 commit**：`feat: arbitrate mcq_multi_true via numeric > rating > attribute heuristic`

---

### Task 4：`check_mutex_options` 限定为同主体（避免 reg_a_004 误杀）

**Files:**
- Modify: [`src/task4_insurance/rules.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/rules.py#L588-L640)
- Test: `tests/task4/test_mutex_interval_unit.py`

- [ ] **Step 4.1 写失败测试 1（reg_a_004 多主体应放行）**：选项 A "银行卡清算机构…30日内报告"、C "支付机构…6 个月内报告"；都为 true；调用 `check_mutex_options` 应返回**空 list**（不同主体）。

- [ ] **Step 4.2 写失败测试 2（fc_a_014 同主体应保留冲突）**：选项 B "通知期限 10 日"、D "通知期限 5 日"，主体相同；都为 true；断言返回非空 issue。

- [ ] **Step 4.3 跑测试确认失败**：当前 `check_mutex_options` 在 4.1 场景会误报。

- [ ] **Step 4.4 修改 `check_mutex_options`**：加入"主体识别"步骤——抽取选项文本前 8 字（粗粒度主体），只有主体高度相似时（编辑距离/包含关系）才比较数值。

  ⚠️ 实现保守策略：只要识别到两个选项主体名相异（如"银行卡"vs"支付机构"），就放行；其它情况维持原比较逻辑（不影响 fc_a_014 类同主体场景）。

- [ ] **Step 4.5 跑测试确认通过 + 全回归**：`pytest tests/task4/ -v`

- [ ] **Step 4.6 commit**：`fix: scope mutex_value_conflict to same-subject options to avoid reg_a_004-style misfires`

---

### Task 5：`answer_all_false` → `answer_no_true_status` 扩展

**Files:**
- Modify: [`src/task4_insurance/rules.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/rules.py#L736-L787)
- Modify: `src/task4_insurance/agent.py`（`_gate_codes` 集合 + enforce 调用）
- Test: `tests/task4/test_consistency_gate.py`

- [ ] **Step 5.1 写失败测试（ins_a_020 场景）**：statuses = `{A:false, B:false, C:false, D:unknown}`，model_answer="D"；当前 `check_answer_judgement_consistency` **不报 issue**；新逻辑应报 `answer_no_true_status`。

- [ ] **Step 5.2 写不退化测试**：statuses 含至少一个 true，model_answer 在 true 字母中；断言不报 `answer_no_true_status`。

- [ ] **Step 5.3 修改 `check_answer_judgement_consistency`**：把原 `answer_all_false` 触发条件从"所有 status=false"放宽为"所有 status ∈ {false, unknown}且 model_answer 含字母"，code 改名 `answer_no_true_status`。保留原 `answer_all_false` 作为它的子集（不破坏现有 trigger 集合）。

- [ ] **Step 5.4 `agent.py` 更新**：把 `_gate_codes`（[`agent.py#L142-145`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L142)）添加 `answer_no_true_status` 和 `_REFINE_TRIGGER_CODES`（[`agent.py#L366-373`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L366)）同步更新；这样新闸门会触发 refine。

- [ ] **Step 5.5 跑测试 + 回归**

- [ ] **Step 5.6 commit**：`feat: widen answer_all_false to answer_no_true_status to catch 3-false-1-unknown`

---

### Task 6：fact_cache 增强（doc-level lookup + 术语等价 + 主动注入）

**Files:**
- Modify: [`src/task4_insurance/fact_cache.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/fact_cache.py)
- Modify: [`src/task4_insurance/agent.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L152-L165)（注入路径）
- Test: [`tests/task4/test_fact_cache.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/tests/task4/test_fact_cache.py)

- [ ] **Step 6.1 写失败测试 1（lookup_by_doc）**：写入 2 条不同 term 的 entry 到 doc_id="10"，断言 `cache.lookup_by_doc("10")` 返回 2 条。

- [ ] **Step 6.2 写失败测试 2（术语等价）**：写入 term="客户资金杠杆"，用 term="除客户资金杠杆" 调用 `render_for_prompt`；断言返回非空（同义命中）。

- [ ] **Step 6.3 写失败测试 3（render_by_doc 注入控量）**：写入 10 条 entry；调用 `render_by_doc(["10"], max_entries=5)` 应只返回 5 条。

- [ ] **Step 6.4 跑测试确认失败**：`pytest tests/task4/test_fact_cache.py -v`

- [ ] **Step 6.5 实现**：
  - 在 `fact_cache.py` 顶层加 `TERM_EQUIVALENCE` 字典（按 §2.3 接口契约）
  - 新增 `lookup_by_doc(doc_id)`、`render_by_doc(doc_ids, ...)`
  - 修改 `render_for_prompt`：term 匹配时同时尝试 `TERM_EQUIVALENCE` 中的同义词
  - 保持现有 `_ALLOWED_STATUSES` / `_ALLOWED_CONFIDENCES` 写入门槛不变（防污染）

- [ ] **Step 6.6 改 `agent.py` 注入路径**（[`agent.py#L152-165`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L152)）：

```python
if fact_cache is not None:
    term_text = fact_cache.render_for_prompt(question.doc_ids, [question.question, *question.options.values()], max_entries=5, max_chars_per_entry=200)
    doc_text  = fact_cache.render_by_doc(question.doc_ids, max_entries=5, max_chars_per_entry=200)
    # 去重拼接（term_text 优先）
    verified_facts_text = term_text or ""
    if doc_text and doc_text not in (verified_facts_text or ""):
        verified_facts_text = (verified_facts_text + "\n" + doc_text).strip() if verified_facts_text else doc_text
    if verified_facts_text:
        audit_triggers.append("fact_cache_inject")
        audit_fact_cache_hits.append({"source": "prompt_inject", "text_len": len(verified_facts_text)})
```

- [ ] **Step 6.7 跑测试通过 + 回归全套**

- [ ] **Step 6.8 commit**：`feat: fact_cache doc-level lookup + term equivalence + proactive prompt inject`

---

### Task 7：5 领域 prompt 加入"主规则优先"硬约束

> **修订说明**：原计划"tf 单 unknown 触发 refine"已在 [`agent.py#L377`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L377) 现有逻辑中"任一 unknown 即触发"满足；本 Task 收窄为 **prompt 约束改造**，不动 `_should_refine`。

**Files:**
- Modify: [`src/task4_insurance/agent.py`](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/agent.py#L484-L615) （5 个领域 prompt 函数 × main/self_check 两个阶段）
- Test: `tests/task4/test_consistency_gate.py`（加入"prompt 含主规则约束句"的字符串断言）

- [ ] **Step 7.1 写断言测试**：分别对 `_insurance_prompt("answer")` / `_financial_reports_prompt("self_check")` 等 10 种组合断言 prompt 文本包含关键约束句（如"主规则成立"、"扣减条款"等关键词）。

- [ ] **Step 7.2 跑测试确认失败**

- [ ] **Step 7.3 在 5 个领域 prompt 的 main + self_check 增加约束句**：
  - **共用句**（所有 5 领域）：「**条款/原文主规则成立且题干未给出例外触发条件时，应判 true。不得仅以扣减条款/边角条件/罕见情形作为 unknown 理由。**」
  - **保险额外**：「同题内多个产品有结构相似条款时，status 必须保持对称。」
  - **监管额外**：「严格区分"全部"与"部分子集"——若原文是"较高风险以上"，题面"高风险"不等价。」
  - **研报额外**：「术语等价请参照 verified_facts 中的同义映射，避免对同一指标在不同选项给出不一致 status。」

- [ ] **Step 7.4 跑测试通过 + 全回归**：`pytest tests/task4/ -v`

- [ ] **Step 7.5 commit**：`feat: enforce main-rule precedence in domain prompts`

---

### Task 8：（已并入 Task 5）— 删除

> Task 5 已将 `answer_no_true_status` 加入 `_REFINE_TRIGGER_CODES`，refine 自动触发；不再需要独立的 `enforce_answer_no_true_status` 函数。本 Task 编号保留以维持后续编号连续，无实际工作。

---

### Task 9：补建 gt-csv 并复用 regression_check.py

> **修订说明**：`scripts/regression_check.py` 已存在且功能完备（[源码](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/scripts/regression_check.py)；含 `correct_to_wrong`、`--gt-csv`、退出码）。本 Task 真正缺的是 **gt-csv 数据文件** 而非脚本本身。

**Files:**
- Create: `data/processed_data/错误判断/gt_a.csv`（约 100 行：qid,answer）
- Modify: `scripts/regression_check.py`（仅做小调整：当 gt 不含 qid 时回落到"基线答案=真值"模式，避免 gt 缺失导致 false-positive 翻错）

- [ ] **Step 9.1 生成 gt_a.csv**：从 5 个错题判断报告（[financial_contracts.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/financial_contracts.md) 等）抽取每个高风险 qid 的"建议答案"，写入 csv：

```csv
qid,answer
fc_a_015,B
fc_a_016,AC
fc_a_010,A
...
```
诊断报告里**未点名的 qid**（约 61 道）填入 **基线 answer.csv 中的答案**（视为正确）。这样 regression_check 的 `correct_to_wrong` 才能反映"对变错"。

- [ ] **Step 9.2 调整 regression_check fallback 模式**：在 `compare()` 中，如果 `ground_truth is None`，仍按现有逻辑只统计 flips；如果 gt **存在但不含某个 qid**（不太可能但需防御），不计入 `correct_to_wrong`。无破坏性改动。

- [ ] **Step 9.3 跑测试**：以本计划已有的 5 个 `*_a_pipeline_v2_diag_20260624` run 作为输入，验证脚本输出合理（`correct_to_wrong` 应该捕捉到 fc_a_004 ACD vs 旧 ABC 的回退）。

- [ ] **Step 9.4 commit**：`chore: add ground-truth csv for regression_check correct_to_wrong gate`

---

### Task 10：合并跑全榜回归（验收）

**Files:** 无新增；执行命令验收

- [ ] **Step 10.1 prepare-index**（如需 force）：
```bash
for d in insurance financial_reports financial_contracts regulatory research; do
  python -m task4_insurance.cli --domain $d prepare-index
done
```

- [ ] **Step 10.2 5 领域并行跑 A 榜**（用 5 个终端 / 5 个 subagent）：
```bash
python -m task4_insurance.cli --domain insurance         run-a --run-id ins_a_pipeline_v2_final_20260624
python -m task4_insurance.cli --domain financial_reports run-a --run-id fin_a_pipeline_v2_final_20260624
python -m task4_insurance.cli --domain financial_contracts run-a --run-id fc_a_pipeline_v2_final_20260624
python -m task4_insurance.cli --domain regulatory        run-a --run-id reg_a_pipeline_v2_final_20260624
python -m task4_insurance.cli --domain research          run-a --run-id res_a_pipeline_v2_final_20260624
```

- [ ] **Step 10.3 跑 regression_check（带 gt-csv）**：

```bash
for d in financial_contracts financial_reports insurance regulatory research; do
  python scripts/regression_check.py \
    --baseline data/processed_data/task4_$d/runs/<baseline_run> \
    --new      data/processed_data/task4_$d/runs/${d_prefix}_a_pipeline_v2_final_20260624 \
    --gt-csv   data/processed_data/错误判断/gt_a.csv \
    --allow-flip-correct-to-wrong 0 \
    --min-delta 1.5
done
```
**门槛**：5 个 domain 的 `correct_to_wrong` 全部 = 0（任一非 0 即阻断发布，须回退）。

- [ ] **Step 10.4 计算 FinalScore**：
  - **本地路径**：用 Step 10.3 中 `regression_check._final_score(accuracy, token_score)` 的输出 `[gates]` 行直接读取 5 个 new 分数；汇总。
  - **榜单路径**：把 5 个 answer.csv 提交评测；以榜单返回的 FinalScore 为准。**门槛：合计 FinalScore ≥ 54**。
  - 两路径若冲突以榜单为准；本地分数仅作早期信号。

- [ ] **Step 10.5 失败处理**：
  - 如果出现 regression：定位到具体 qid → 在 `evidence.jsonl` 看哪个 enforce 决策导致翻错 → 在该 enforce 函数加 guard 或 unit test 复现 → 修复后重跑
  - 如果 FinalScore < 54：列出未修复的题型分布，决定是否进 Stage 2（PageIndex 结构修补）

- [ ] **Step 10.6 commit verdict**：把 final run 的 answer.csv 复制为 `answer-500w-{score}.csv` 提交：

```bash
git add data/processed_data/task4_*/runs/*_a_pipeline_v2_final_20260624/answer-500w-*.csv
git commit -m "chore: pipeline v2 hardening final run results"
```

---

## 四、测试与验收

### 4.1 单元测试覆盖矩阵
| 模块 | 测试文件 | 覆盖点 |
|---|---|---|
| enforce_interval_violation | test_mutex_interval_unit.py | fc_a_004 剔除 + 不退化场景（区间内不剔除） |
| enforce_mcq_multi_true | test_consistency_gate.py | fc_a_015 数值优先 + 单 true 不干预 |
| check_mutex_options (scoped) | test_mutex_interval_unit.py | reg_a_004 多主体放行 + fc_a_014 同主体保留 |
| answer_no_true_status | test_consistency_gate.py | ins_a_020 触发 + 有 true 不触发 + 加入 `_REFINE_TRIGGER_CODES` 后触发 refine |
| FactCache.lookup_by_doc | test_fact_cache.py | 多 term 同 doc 召回 |
| FactCache.TERM_EQUIVALENCE (domain-isolated) | test_fact_cache.py | research "客户资金杠杆" ↔ "除客户资金杠杆" 命中；同 term 在 financial_contracts 不命中 |
| CLI _fallback_answer_result | test_pipeline_smoke.py | repair 失败 → batch 继续；csv 行数完整；evidence schema 不破坏 |
| Domain prompts contain main-rule clause | test_consistency_gate.py | 5 领域 × 2 stage = 10 个 prompt 字符串断言 |

### 4.2 集成验收门槛（来自 §1.1）
1. **regression_check `correct_to_wrong` = 0**（5 个 domain 全部，依赖 gt_a.csv）
2. **5 领域合计 FinalScore ≥ 54**（榜单为准；本地 regression_check 输出做早期信号）
3. **gate_decisions 非空率** ≥ 80% 在触发了任一闸门的题中（脚本统计；人工抽样 10 题确认）
4. **batch 完整率 = 100%**（无任何 cli 层面 abort；answer.csv 行数 = 输入 qid 数）

### 4.3 回归保护断言（每个 enforce 函数必须）
```python
# rules.py 中所有 enforce_* 函数必须在末尾断言：
# 1. 它没有把任何 status=true 改成 false（除 enforce_interval_violation 这一例外）
# 2. 它写入了 gate_decisions（如果做了实质决策）
```
在 PR review 阶段人工检查每个 enforce 函数符合上述不变量。

---

## 五、Self-Review 检查清单

1. ✅ **Spec 覆盖**：诊断报告 §五 列出的 9 项修复对应到 Task 1-7 + Task 9（Task 8 已并入 Task 5；原"tf 单 unknown 触发 refine"已是现网行为，移出本计划）
2. ✅ **接口一致性**：`enforce_interval_violation` / `enforce_mcq_multi_true` 命名统一；`audit_log.gate_decisions` 是所有 enforce 决策的唯一出口
3. ✅ **不退化保护**：每个 enforce 函数都有"不退化"unit test；总集成有 regression_check + gt_a.csv 把 `correct_to_wrong` 设为硬门槛
4. ✅ **频繁 commit**：每个 Task 末尾都 commit
5. ✅ **代码示例**：只在易误解处放小段代码（`_fallback_answer_result` 调用形态、`TERM_EQUIVALENCE` domain 隔离结构、`enforce_mcq_multi_true` 接入点、verified_facts 拼接、regression_check 调用命令）；其余实现细节交给 PR
6. ✅ **代码现状对照**：
   - `_TF_DOMAIN_PRIORS` 已存在 → Task 1 只搬迁不重定义
   - `scripts/regression_check.py` 已存在 → Task 9 只补 gt 数据
   - `_should_refine` 已 cover "任一 unknown 触发" → 不修改
   - `FactCache` 已含 domain 字段 → Task 6 仅扩展 lookup_by_doc/render_by_doc + TERM_EQUIVALENCE
   - `AuditLog` 已有 `gate_decisions` 字段 → 直接 append 即可

### 已知风险
| 风险 | 缓解 |
|---|---|
| enforce 函数误剔除正确选项 | 每个函数都有不退化 unit test + regression_check 全榜回归 |
| Task 6 fact_cache 主动注入导致 prompt token 膨胀 | `max_entries=5, max_chars_per_entry=200`；监控 token 消耗，若 TotalTokens 触顶则在 Task 10 后做 prompt 精简 |
| Task 7 prompt 改动让其他领域模型反应漂移 | 5 领域分别跑 A 榜验收；regression_check 捕捉退化 |
| Task 4 主体识别启发式漏判 | 默认保守放行（识别不到则按原逻辑），不会引入新错；fc_a_014 类同主体仍走原路径 |

---

## 六、执行交接

**Plan complete and saved to `docs/superpowers/plans/2026-06-24-task4-pipeline-v2-hardening.md`. Two execution options:**

1. **Subagent-Driven（推荐）** - 每个 Task 派发独立 subagent，两阶段 review（写测试 → 看测试 PASS → 看 regression_check 不退化），最大化并行性
2. **Inline Execution** - 在当前会话按 Task 顺序执行（受会话 context 限制，建议只跑 Task 1-3 验证模式后再切到 Subagent-Driven）

**Which approach?**

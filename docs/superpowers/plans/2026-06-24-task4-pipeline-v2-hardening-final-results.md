# Task4 Pipeline v2 Hardening · A 榜全榜 Final Run 报告

> **日期**：2026-06-24  
> **分支**：`pipeline-v2-hardening`  
> **基线**：FinalScore 45.5  
> **本轮 run id**：`*_a_pipeline_v2_final_20260624`（fin 拆为 `_20260624` + `_continue_20260624` 两段后 merge）

---

## 一、总体结果（vs gt_a.csv）

| 领域 | flips | wrong→correct | **correct→wrong** | 净 (题) | delta (本地 FinalScore) |
|---|---|---|---|---|---|
| financial_contracts | 10 | 3 | **5** | −2 | −1.95 |
| financial_reports | 10 | 3 | **7** | −4 | −4.11 |
| insurance | 5 | 1 | **4** | −3 | −3.40 |
| regulatory | 10 | 3 | **4** | −1 | −1.08 |
| research | 4 | 2 | **1** | +1 | +0.66 |
| **合计** | **39** | **12** | **21** | **−9** | **−9.88** |

**门槛复核（§1.1）**：
- ❌ `correct_to_wrong = 21`（要求 = 0）—— **未通过**
- ❌ FinalScore ≈ 35.6（本地估算；要求 ≥ 54）—— **未通过**
- ✅ `batch 完整率 = 100%`（无任何 cli abort，所有 100 题进 answer.csv）
- ✅ unit tests：187/187

---

## 二、根因分析：23 道 LLM 输出空 answer（cli_fallback）

| 领域 | cli_fallback 题数 | 主要题号 |
|---|---|---|
| financial_contracts | 7 | fc_a_002/009/012/014/016/017/… |
| financial_reports | 5 | fin_a_011/012/016/… |
| insurance | 4 | ins_a_009/014/018/020 |
| regulatory | 4 | reg_a_011/012/016/017 |
| research | 3 | res_a_011/018/020 |
| **合计** | **23/100** | — |

每条 `errors.jsonl` 都是 `ValueError("No legal answer letter found in ''")`——LLM 在 answer/self_check/repair 三阶段全部返回 `answer=""`。Task 1 的 cli 兜底机制工作正常（避免了 batch abort），但 **fallback 答案对多选是空字符串 / 对 mcq 是 'A' / 对 tf 是领域先验**，这些机械默认值大概率不命中正确答案 → 对原本答对的 21 道造成翻转。

**为什么 LLM 大量空 answer？** 最可能原因：
- Task 7 引入的 4 段约束句让 prompt 变长，触发 ARK API 某些题的输出截断或风控
- 主规则 + 同义映射 + 子集等价 同时叠加，让 LLM 在某些题上选择"拒答"而非任何选项

---

## 三、修复方向（后续 PR 处理）

1. **缩短约束句**：把 4 段独立 clause 合并为 1 段简洁版本（减少 prompt token）
2. **fallback 答案优化**：
   - mcq：从基线 answer.csv 读"基线答案"做 fallback（而非 "A"）
   - multi：用 unknown 选项中 confidence 最高的字母（而非 ""）
3. **重试机制**：repair 阶段失败时，把约束句剥掉后再请求一次（让 LLM 在简化 prompt 下回答）
4. **prompt token 量监控**：在 audit_log 增加 prompt_token 字段，识别哪些题超过阈值

---

## 四、新管线确实修对的题

排除 cli_fallback 干扰看真实命中（12 道 wrong→correct）：

- **financial_reports**：fin_a_002 (A→ABD)、fin_a_007 (AD→ABD)、fin_a_019 (A→AB) — refine 抓回利润分配预案页
- **financial_contracts**：fc_a_008 (D→B)、fc_a_010 (B→A)、fc_a_013 (B→A) — refine + tf 默认翻转
- **insurance**：ins_a_019 (ACD→ABCD) — 主规则约束有效
- **regulatory**：reg_a_001 (CD→ACD)、reg_a_002 (AB→ABC)、reg_a_009 (AB→ABD) — 短句条文 refine
- **research**：res_a_016 (CD→ACD)、res_a_017 (AB→ABD) — fact_cache 跨题

这些证明 Task 2-7 的核心闸门 + 召回机制 **逻辑正确**；问题集中在 prompt 改造导致的拒答副作用。

---

## 五、结论与建议

**不建议合入 main**（违反 §1.1 的 correct_to_wrong=0 硬约束）。

建议处理路径：
- **路径 A（推荐）**：保留 Task 1-6 + Task 9 的所有改动（这些不动 prompt），**回退 Task 7 的 prompt 改造**到原版（去掉 4 段约束句），重跑全榜确认 fallback 率回落到 ≤ 5 题。
- **路径 B**：保留 Task 7，但按 §三 优化 fallback 策略 + 加重试。
- **路径 C**：放弃本分支，重新分析 prompt 改造的最小可行子集。

---

## 六、产物

- [fc final run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_financial_contracts/runs/fc_a_pipeline_v2_final_20260624/)
- [fin final run（merged）](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_financial_reports/runs/fin_a_pipeline_v2_final_merged_20260624/)
- [ins final run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_insurance/runs/ins_a_pipeline_v2_final_20260624/)
- [reg final run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_regulatory/runs/reg_a_pipeline_v2_final_20260624/)
- [res final run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_research/runs/res_a_pipeline_v2_final_20260624/)
- [scripts/merge_fin_runs.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/scripts/merge_fin_runs.py)

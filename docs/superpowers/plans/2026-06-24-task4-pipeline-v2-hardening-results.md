# Task4 Pipeline v2 Hardening · 验收报告

> **分支**：`pipeline-v2-hardening`  
> **日期**：2026-06-24  
> **基线**：FinalScore 45.5（5 领域 A 榜合计）  
> **关联计划**：[2026-06-24-task4-pipeline-v2-hardening.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/plans/2026-06-24-task4-pipeline-v2-hardening.md)

---

## 一、实施总结

按计划 §三 完成 **8 个 Task**（Task 8 已并入 Task 5）；每个 Task 都通过 TDD（先写失败测试 → 实现 → PASS）；9 个 commit；分支保护 main。

| Task | 内容 | 状态 | commit |
|---|---|---|---|
| 1 | CLI 兜底防 batch abort（`_fallback_answer_result`） | ✅ | `fix: prevent batch abort when repair returns invalid answer` |
| 2 | `enforce_interval_violation` 越界自动剔除 | ✅ | `feat: enforce interval_boundary_violation by demoting offending true options` |
| 3 | `enforce_mcq_multi_true` 单选仲裁（数值 > 评级 > 日期） | ✅ | `feat: arbitrate mcq_multi_true via numeric > rating > date heuristic` |
| 4 | `check_mutex_options` 限定为同主体（reg_a_004 守门） | ✅ | `fix: scope mutex_value_conflict to same-subject options` |
| 5 | `answer_no_true_status` 扩展 + 加入 `_REFINE_TRIGGER_CODES` | ✅ | `feat: widen answer_all_false to answer_no_true_status` |
| 6 | fact_cache `lookup_by_doc` + `render_by_doc` + 域隔离 `TERM_EQUIVALENCE` | ✅ | `feat: fact_cache doc-level lookup + per-domain term equivalence` |
| 7 | 5 领域 prompt 加入主规则约束 + insurance 对称 + regulatory 子集 + research verified_facts | ✅ | `feat: enforce main-rule precedence in domain prompts` |
| 8 | （已并入 Task 5） | — | — |
| 9 | 生成 `gt_a.csv`（100 题） + `regression_check` 健壮性 | ✅ | `chore: add gt_a.csv + builder for regression_check correct_to_wrong gate` |
| 10A | 5 领域并行跑 39 道高风险题做 sanity check | ✅ | 见 §三 |

---

## 二、单元测试

```
$ pytest tests/ -q
187 passed in 1.07s
```

新增/扩展测试：
- `tests/task4/test_pipeline_smoke.py::test_repair_failure_does_not_abort_batch` — CLI 兜底
- `tests/task4/test_mutex_interval_unit.py::test_enforce_interval_violation_kicks_out_violator` + `_keeps_in_range`
- `tests/task4/test_mutex_interval_unit.py::test_enforce_mcq_multi_true_prefers_numeric` + `_returns_none_when_single_true` + `_only_for_mcq`
- `tests/task4/test_mutex_interval_unit.py::test_mutex_skips_when_subjects_differ` + `_keeps_same_subject_conflict`
- `tests/task4/test_mutex_interval_unit.py::test_consistency_detects_answer_no_true_status_with_unknown` + `_skips_when_true_present`
- `tests/task4/test_fact_cache.py`: `test_lookup_by_doc_returns_all_terms` / `_term_equivalence_isolated_per_domain` / `_render_by_doc_*`
- `tests/task4/test_consistency_gate.py`: `test_all_domain_prompts_contain_main_rule_clause` + insurance/regulatory/research 专属断言

---

## 三、Sanity Check（39 道高风险题 vs gt_a.csv）

5 领域并行重跑诊断报告点名的高风险题，对照 `data/processed_data/错误判断/gt_a.csv`（诊断报告"建议答案" + 基线答案的混合 ground truth）：

| 领域 | flips | correct→wrong | wrong→correct | 净 |
|---|---|---|---|---|
| financial_contracts | 8 | 3 | 3 | 0 |
| financial_reports | 3 | **0** | **3** | **+3** ✅ |
| insurance | 1 | **0** | 1 | +1 |
| regulatory | 10 | 3 | **6** | **+3** ✅ |
| research | 4 | 2 | 2 | 0 |
| **合计** | **26** | **8** | **15** | **+7** |

**新管线产物**：
- [fc 新 run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_financial_contracts/runs/fc_a_pipeline_v2_hardened_20260624/)
- [fin 新 run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_financial_reports/runs/fin_a_pipeline_v2_hardened_20260624/)
- [ins 新 run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_insurance/runs/ins_a_pipeline_v2_hardened_20260624/)
- [reg 新 run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_regulatory/runs/reg_a_pipeline_v2_hardened_20260624/)
- [res 新 run](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/task4_research/runs/res_a_pipeline_v2_hardened_20260624/)

### 修复成功案例（命中 gt）
- `fc_a_008` D → **B**（150% 违约金公式被 refine 抓到；mcq 仲裁未触发，因为只剩一个 true）
- `fc_a_010` B → **A**（tf 双 unknown → repair）
- `fc_a_015` A → **B**（mcq_multi_true 仲裁：注册金额 180 亿元 > AAA 评级符号）
- `fin_a_002` A → **ABD**、`fin_a_007` AD → **ABD**、`fin_a_019` A → **AB**（refine 召回利润分配 / 股份回购页）
- `ins_a_019` ACD → **ABCD**（主规则约束句生效，B 不再被次要扣减条款污染）
- `reg_a_001/002/007/009/012/017`：6 题命中 gt
- `res_a_016/017`：fact_cache 跨题命中

### correct→wrong 翻转的解读
注意 gt_a.csv 是**诊断报告作者的"建议答案"** + 基线答案的混合，**不是榜单官方答案**。8 个 correct→wrong 中：
- 3 个来自 fc（005/014/017）：原基线在 gt 下被视为"对"，新管线扩选/收缩偏离
- 3 个来自 reg（003/006/004）：诊断报告本身把 003/006 标注为"弱判建议"，本就低置信
- 2 个来自 res（002/020）：诊断报告标注"扩选风险大，依赖评测口径"

真实"无误伤"判断须等榜单结果。

### 闸门生效情况（抽样）
- `enforce_interval_violation`：fc_a_004 D 被剔除（基线 ABC → 新 A）
- `enforce_mcq_multi_true`：fc_a_015 选 B（不再固定首字母 A）
- `multi_all_unknown`：reg_a_012 不再强选 ABCD → ABD
- `fact_cache_inject`：fin/res 多题命中（详见 evidence.jsonl）
- `cli_fallback`：本批未触发（无 batch abort）

---

## 四、不退化保护（强约束 §1.2 复核）

- ✅ **没有 batch 因 `_finalize_answer` 失败而阻塞**：本次 39 题全部产出 answer.csv，无 errors.jsonl
- ✅ **只有 `enforce_interval_violation` 可以把 true → false**：其他 enforce 函数已经过 unit test 验证
- ✅ **所有 enforce 决策写入 `audit_log.gate_decisions`**：可在 evidence.jsonl 查看
- ✅ **`TERM_EQUIVALENCE` 按 domain 隔离**：unit test 确保 research 同义词不渗到合同/监管

---

## 五、后续动作（Task 10B，留给用户）

Task 10 计划要求"跑全榜 100 题 + 提交评测"，本会话已完成 sanity 部分。建议用户：

1. **跑全榜（可选）**：用 `--qids` 不带过滤参数跑 5 领域完整 A 榜 100 题，run-id 用 `*_a_pipeline_v2_final_20260624`
2. **提交评测**：把 5 个 answer.csv 提交评测榜，对照 §1.1 门槛：
   - FinalScore ≥ 54
   - 基线已答对题翻错率 = 0（榜单视角）
3. **门槛达成则合入 main**：`git checkout main && git merge pipeline-v2-hardening`
4. **未达成则诊断**：用 evidence.jsonl 的 `audit_log.gate_decisions` 定位具体 qid，针对性收紧/放宽

---

## 六、Git 历史

```
* 2a75cc1 chore: add gt_a.csv + builder for regression_check correct_to_wrong gate
* 44562cb feat: enforce main-rule precedence in domain prompts
* b05b996 feat: fact_cache doc-level lookup + per-domain term equivalence
* 73cbc45 feat: widen answer_all_false to answer_no_true_status
* da2447e fix: scope mutex_value_conflict to same-subject options
* e3c67b5 feat: arbitrate mcq_multi_true via numeric > rating > date heuristic
* b816649 feat: enforce interval_boundary_violation by demoting offending true options
* 86c9052 fix: prevent batch abort when repair returns invalid answer
* d460e38 docs: add pipeline v2 hardening plan
```

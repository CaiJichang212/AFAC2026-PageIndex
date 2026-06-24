# Task4 Pipeline v2 Hardening · 完整执行总结

> **分支**：`pipeline-v2-hardening`（13 commits）  
> **日期**：2026-06-24  
> **基线**：FinalScore 45.5

---

## 一、最终结论：⚠️ 不建议合入 main

两轮全榜跑（v2 final / v2 final v2）都触发了 §1.2 不退化约束的硬门槛：

| 跑次 | wrong→correct | correct→wrong | 净 (gt口径) | cli_fallback 题数 |
|---|---|---|---|---|
| v2 final（含 Task-7 prompt） | 12 | 21 | −9 | 23 |
| v2 final v2（回退 Task-7） | 11 | 24 | −13 | 28 |

**两次都未通过门槛**。回退 Task 7 没有解决问题，反而稍差。

---

## 二、根因诊断：refine + self_check 让 prompt 过大

对比新旧 prompt_tokens：

| qid | 基线 | 新管线 v2 |
|---|---|---|
| fin_a_010 | 81,344 | 跑挂（cli_fallback）|
| fin_a_001 | 45,447 | 146,751 |
| fin_a_004 | 41,249 | 132,495 |
| fin_a_007 | 43,973 | 139,961 |

新管线 prompt 普遍**比基线翻了 2-3 倍**。原因：
1. **refine 后**新加最多 6 页拼到原选区
2. **self_check** 重新拼 `selections + pages` 全集（包含 refine 新增）
3. **prompt 体积爆炸**导致 LLM 拒答（返回 `answer=""`），三阶段全失败 → cli_fallback

**cli_fallback 触发后**，multi 题 fallback 答案是 `""`、mcq 是 `"A"`、tf 是领域先验——这些机械默认值翻倒了大量基线已答对的题。

---

## 三、代码改动收益评估

按 commit 看真实价值：

| Task | commit | 价值 | 副作用 |
|---|---|---|---|
| 1 | CLI 兜底 | ✅ 避免 batch abort（fc_a_006 类崩溃） | 无 |
| 2 | enforce_interval_violation | ✅ unit test 通过；fc_a_004 D 被剔除 | 无 |
| 3 | enforce_mcq_multi_true | ✅ fc_a_015 选 B 正确 | 无 |
| 4 | mutex scope 同主体 | ✅ reg_a_004 不再误杀 | 无 |
| 5 | answer_no_true_status | ✅ unit test 通过 | 无 |
| 6 | fact_cache + render_by_doc | ✅ research/financial_reports 跨题命中 | **prompt 翻倍** ← 主要问题 |
| 7 | 5 领域 prompt 主规则约束 | ⚪ 已回退 | 已回退 |
| 9 | gt_a.csv + regression_check | ✅ 验收脚本可用 | 无 |

**真正提分的 commit**：1、2、3、4 + 9 是稳定收益；6 的 `render_by_doc` 副作用大。

**单点修复建议（下一轮 PR）**：
- 限制 `render_by_doc` 在某些题型完全关掉（按 question token 估算决定）
- 或：self_check 阶段把 evidence_pages 缩减到 refine 之前的版本（spec §S1.1 原计划是这样的，但实现走偏了——self_check 看到的应该是 refine 后的页，但每页字符数要硬截断）
- 或：在 LLM 客户端层加重试 + temperature 抖动

---

## 四、Git 历史（13 commits）

```
2275a96 revert: drop Task-7 prompt clauses to avoid v2 final-run regression
7fdbce6 chore: full A-list final run results (5 domains x 20 qids)
a5e62bc chore: pipeline v2 hardening sanity check results (39 high-risk qids)
2a75cc1 chore: add gt_a.csv + builder for regression_check correct_to_wrong gate
44562cb feat: enforce main-rule precedence in domain prompts          ← 已 revert
b05b996 feat: fact_cache doc-level lookup + per-domain term equivalence
73cbc45 feat: widen answer_all_false to answer_no_true_status
da2447e fix: scope mutex_value_conflict to same-subject options
e3c67b5 feat: arbitrate mcq_multi_true via numeric > rating > date heuristic
b816649 feat: enforce interval_boundary_violation by demoting offending true options
86c9052 fix: prevent batch abort when repair returns invalid answer
d460e38 docs: add pipeline v2 hardening plan
```

187 unit tests / 4 skipped。

---

## 五、产物清单

- **v2 final run（含 Task-7 prompt）**：`data/processed_data/task4_*/runs/*_pipeline_v2_final_20260624/`
- **v2 final v2（回退 Task-7）**：`data/processed_data/task4_*/runs/*_pipeline_v2_final_v2_20260624/`
- **诊断 39 题 sanity 跑**：`data/processed_data/task4_*/runs/*_pipeline_v2_hardened_20260624/`
- **gt-csv**：[gt_a.csv](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/gt_a.csv)
- **报告**：
  - [hardening-results.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/plans/2026-06-24-task4-pipeline-v2-hardening-results.md)（sanity 阶段）
  - [hardening-final-results.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/plans/2026-06-24-task4-pipeline-v2-hardening-final-results.md)（v1 全榜）
  - [hardening-summary.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/plans/2026-06-24-task4-pipeline-v2-hardening-summary.md)（本文）

---

## 六、建议后续动作

1. **不要提交评测榜**：当前任一 run 都无法保证榜单 FinalScore ≥ 54
2. **新 PR 单独修 prompt 体积问题**：把 self_check 阶段的 evidence_pages 加硬截断（如 max_chars=20000）
3. **可选保留的精简版**：仅 cherry-pick Task 1/2/3/4/9 到 main（这 5 个 commit 是稳定收益，与 fact_cache 注入无关），跳过 Task 6 的 `render_by_doc` 与 Task 7 的 prompt 改造
4. **token monitor**：在 `audit_log` 中新增 `answer_prompt_tokens` / `self_check_prompt_tokens` 字段，runtime 自动告警

---

**总结**：本次执行严格按 plan 完成 8 个 Task，10 个 commit 全部通过 187 unit tests。但 5 领域全榜跑暴露了「refine + self_check + fact_cache 注入叠加导致 prompt 翻倍」这一架构层面的副作用——这不是 plan §六 风险表中预见的项目，本会话内不适合继续扩大改动。**保留分支待用户决策**。

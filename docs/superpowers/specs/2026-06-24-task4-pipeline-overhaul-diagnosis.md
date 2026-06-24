# Task4 金融 Agent · 推理管线缺陷诊断 & 优化路线图

> 范围：**P0/P1 答题质量改造**（主轴）+ **PageIndex 结构修补**（辅助）  
> 形态：**轻量诊断报告 + 优化路线图**（不写代码、不直接出 plan；后续可走 writing-plans）  
> 输入：5 份错题报告（`data/processed_data/错误判断/*.md`）+ 当前 src 实现摸底 + PageIndex 数据采样  
> **适用赛榜**：本轮路线图**仅针对 A 榜**（已知 `doc_ids`）；B 榜文档定位（router）作为后续独立阶段，不在本路线图覆盖范围  
> 当前成绩：A 榜 5 类合计 FinalScore **45.5**（accuracy 65/100，TokenScore=0，TotalTokens=5,000,000 触顶）

---

## 一、当前架构速览

### 1.1 推理管线（每题）
```
question(+doc_ids) 
   → RetrievalGuard 白名单 (agent.py · RetrievalGuard.validate_doc_ids)
   → retrieve_evidence: BM25 + tree-score + rule-boost (retrieval.py · retrieve_evidence)
   → index.get_pages(): 拉每页全文
   → LLM #1 answer (json_object, 按领域 5 套 prompt)
   → audit_option_judgements (rules.py · audit_option_judgements)
   → if needs_self_check → LLM #2 self_check（在同一证据上重判）
   → if answer 非法 → LLM #3 repair_answer
   → AnswerResult{answer, usage, evidence}
```
每题 **1~3 次** Qwen 调用；temperature=0，强制 `response_format=json_object`。  
实际 token 分布：A 榜 100 题平均 prompt ≈ 25.8k / completion ≈ 3.9k → **单题平均 ≈ 29.7k**，调用次数本身正常，**单次 prompt 体积是 token 总量的主导项**。

### 1.2 关键设计
- 检索粒度：**页级**，输出形如 `"5-7,12"` 的页范围；按领域 ±1 或 ±2 邻域扩展
- 目录树：仅 insurance 是真实多级树；其余 4 领域 `structure` 是"按页扁平"（title 是页首一行碎片），`tree_score` 在非保险领域退化为 BM25 + summary 关键词匹配
- 审计：保险走 7 条硬规则；其他 4 领域走 `_audit_generic_status_consistency`（只做 status↔answer 一致性检查 + out_of_scope 检查）
- `self_check` **不重做检索**，只在同一证据上让模型再判 → 这是 unknown 一直 unknown 的核心原因

### 1.3 评分锚点
- TokenScore=0 导致 FinalScore 上限只有 `70 * Accuracy`；当前 65/100 → 45.5
- 上限：accuracy 100% 时 FinalScore=70；要拿满 100 必须同时压 token

---

## 二、瓶颈定位（按可挽回分数排序）

### B1. 二次检索缺失（最大瓶颈，覆盖 5/5 领域）
**症状**：option `unknown` → 默认不选（multi）或默认选 B（tf）；同一 doc 的关键页在 A 题命中，B 题却抓不到。  
**根因**：`self_check` 不重检索；retrieval 是 stateless 一次性的；没有"unknown→改 query→重抓页"的回路。  
**典型证据**：
- [fin_a_007](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/financial_reports.md#L14-28) "69.57 元分红" 同 doc 在 Q14/Q19 已抓到，本题失败
- [reg_a_009](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/regulatory.md#L42-54) "第五十二条" 短句条文未召回
- [fc_a_016](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/financial_contracts.md#L31-45) 检索 reason 明确含 "19.59"，但 option 仍 unknown
- [res_a_016 / res_a_017](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/processed_data/错误判断/research.md#L29-53)：pack2_text03 page 7 在 res_a_005 已 true，本题漏召回

**估算收益**：5 领域至少 **+5~7 分**。

### B2. unknown 兜底策略 / 答案矛盾保留
**症状**：
- multi 全 unknown 时反而强选 ABCD（reg_a_012）
- mcq 出现两个 true 仍输出首字母 A（fc_a_015）
- final_statuses 全 false 仍输出 D（ins_a_020）
- tf 双 unknown 默认选 B（fc_a_010 / fc_a_013）

**根因**：`_finalize_answer` 与 `_audit_generic_status_consistency` 触发的只是 `self_check`，且 `recommend_from_status` 在不同领域行为不一致；模型层的默认偏置没有 rule 层兜底。  
**估算收益**：+1.5~2 分。

### B3. 跨题事实/口径不共享
**症状**：同一 (doc_id, 字段) 在 A 题确证，B 题重新走检索失败；同一术语在不同题被赋予不一致判定（research 12% CAGR、客户资金杠杆）。  
**根因**：`answer_question` per-question stateless；术语硬编码在 5 个 retrieval profile，无 domain-agnostic 字典。  
**估算收益**：+1.5~2 分（research / financial_reports 受益最大）。

### B4. PageIndex 非保险领域无真实目录树
**症状**：`structure` 退化为按页扁平 → `_score_tree_pages` 在 4 领域基本没贡献；title 经常是页眉碎片，对 BM25 反而是噪声。  
**根因**：`pageindex_adapter.py` 直接写入 `parser_version=logical-pages-v1`，跳过了 `open_projects/PageIndex` 原生 LLM 目录树构建；只有 insurance 是历史手工/原生跑过的产物。  
**估算收益**：+1~2 分（间接，主要提升 tree_score 在非保险领域的有效性，让 B1 二次召回更精准）。

### B5. 数值/单位/期间/区间结构化校验缺位
**症状**：研报跨期数据自打架（-20.8% vs -3.6%）、合同区间边界（66.38% 越界 [63%,66%]）、财报科目混淆。  
**根因**：rules.py 只有 status 一致性检查，没有数值结构化复算；都靠 prompt 自检。  
**估算收益**：+0.5~1 分（成本可控，本轮以"矛盾检测"最小集形式纳入 S1.4）。

### B6. Token 已触顶（TokenScore=0）
**症状**：5 类 total_tokens 均为 5,000,000（触顶），加权系数停在 0.7。  
**根因**：调用次数本身正常（1~3 次/题，平均 1.4 次），但**单次 prompt 体积大**（平均 25.8k）→ 100 题就触顶；refine 若叠加会更糟。  
**估算收益**：本轮**不在主路径**；Stage 3 验收时同步统计新管线的 prompt 体积，决定是否在下一轮做"按需注入"。

---

## 三、改进路线图

> 强约束：推理阶段仅 Qwen；非 Qwen 不参与 rerank/vote/摘要/向量。PageIndex 结构修补允许在预处理阶段使用非 Qwen 模型。

### Stage 1 · 推理管线核心修复（P0，1 个迭代周期）
> 这是**最关键**的一阶段，**四项能力**相互独立但可一并落地。

#### S1.1 二次定向召回（refine retrieval）
- **挂载点**：`agent.py · answer_question`，`audit_option_judgements` 之后、`self_check` 之前
- **触发条件**（任一即触发）：
  - `option_judgements` 中 status=`unknown` 的选项**数量 ≥ 1**（multi）或 = 1（mcq/tf）
  - `audit.notes` 含 `answer_status_conflict` / `option_judgement_inconsistency`
  - `confidence in ("low","unknown","")`
- **新增接口**：`retrieval.refine_evidence(question, index, prev_selections, judgements, profile) -> list[RetrievalSelection]`
  - 输入：原选区 + judgement 中的 `missing_premises / option text`
  - query 重写：用 unknown 选项里的关键词、`missing_premises` 字段、领域专项词典（如保险"借款/施救"、合同"违约金/转股价格"、监管短句、财报"利润分配/股份回购"、研报"PE/CAGR"）改写 BM25 query
  - 输出：补充的页范围（白名单内 doc_id），与原选区合并去重
- **硬上限（防 token 爆炸）**：
  - 单题最多 **1 次** refine 调用
  - refine 新增页数 **≤ 6 页**（原选区基础上 +6）
  - 追加 evidence 文本 **≤ 8,000 字符**（超出按 BM25 截断）
- **结果回流**：拼接 `evidence_pages` 后强制走一次 `self_check`，复用现有 stage，**不增加新的 LLM 调用阶段**

#### S1.2 答案↔判断一致性闸门（answer-judgement gate）
- **挂载点**：`rules.py · _audit_generic_status_consistency` 扩展 + `agent.py · _finalize_answer` 前置校验
- **规则**：
  - mcq 出现 ≥2 个 status=true → 触发再裁决（不允许保留首字母 A）
  - multi 全 status=unknown → **禁止全选 ABCD**，默认 `confidence=low` + 触发 refine
  - tf 双 unknown → **禁用机械默认偏置**；强制 refine；refine 后仍 unknown 才回落到**领域先验默认**
    - 领域先验默认值（基于赛题样本统计 + 命题习惯）：
      - 保险 / 金融合同：tf 题常考"必备条款是否存在"（如转股价向下修正、董监高责任声明）→ 先验偏 A（正确）
      - 监管法规 / 财报 / 研报：tf 题更常设否定陷阱（条文范围、口径、时间窗）→ 先验偏 B（错误）
  - 所有 status=false 仍输出某字母 → 标记 `option_judgement_inconsistency` 触发 refine + self_check
- **关键**：闸门动作链 = `inconsistent → refine → self_check → 仍 inconsistent 才输出"最高置信"答案 + audit_log`

#### S1.3 跨题事实缓存（fact_cache）
- **新模块**：`src/task4_insurance/fact_cache.py`  
  （注：`src/task4_insurance/` 目录名是历史债务，已是多领域共用代码；目录改名不在本轮范围，下一轮重构再处理）
- **数据模型**：
  ```
  key: (doc_id, fact_kind, normalized_term)
  value: {page: int, snippet: str, verified_in_qid: str, status: true|false, confidence: high|medium}
  ```
  `fact_kind` 取自领域字典（如 `cash_dividend_per_10`、`registration_amount`、`law_clause_seq`）
- **写入条件**（防污染）：
  - 仅当 `status ∈ {true, false}`（**不缓存 unknown**）
  - 且 `support_refs` 至少 1 条，且引用 doc_id 在题目白名单内
  - 且 `confidence ∈ {high, medium}`
- **生命周期**：`cli.py · _run_questions` 跨题循环中实例化，按 domain 隔离；切换 domain 时 reset
- **使用方式**：
  - retrieval 在生成 `RetrievalSelection.reason` 之前先查缓存，命中直接附加 pages
  - agent 拼 answer prompt 时把缓存命中条目以"已核事实"形式注入（每条 ≤ 200 字符，最多 5 条/题，控量）

#### S1.4 互斥/区间/单位结构化复算（最小集）
- **挂载点**：`rules.py` 新增 4 个轻量函数（3 个矛盾检测 + 1 个一致性闸门，配合 S1.2）
  - `check_mutex_options(question, judgements)`：手工标注或正则识别如"通知期限 N 日"、"M 元/Y 元"
  - `check_interval_options(question, judgements, evidence_pages)`：解析 `"X%-Y% 之间"`，逐数据点校验
  - `check_unit_consistency(question, judgements, evidence_pages)`：发现"元/千元/百万元/亿元"混用且 calculation 无换算时告警
  - `check_answer_judgement_consistency(question, judgements, model_answer)`：mcq 双 true / multi 全 unknown / tf 双 unknown / answer 全 false 四类异常检测（S1.2 闸门核心）
  - 不做全量数值推理，只做**矛盾检测**——发现矛盾 → 触发 refine 或 self_check

### Stage 2 · PageIndex 结构修补（辅助，独立迭代）
> 仅修结构，**不动 pages**；retrieval 接口零破坏。

#### S2.1 4 个非保险领域的真实目录树重建
- 当前问题：`pageindex_adapter.py` 写出的 structure 是按页扁平 + 页首行作 title，`_score_tree_pages` 退化
- 方案 A（推荐，工程小）：**规则 + 模板**重建多级目录
  - financial_reports：使用年报固定章节（"重要提示/公司简介/经营情况讨论/财务报表/股东及实际控制人/利润分配/股份回购"）做正则 + 关键词匹配定位 start_index
  - financial_contracts：使用募集说明书 / 重组报告书固定章节（"释义/风险因素/发行概况/受托管理/资信状况/财务/合同"）
  - regulatory：按"第一章/第N条/第N节"正则
  - research：按页面文本中的标题模式（大字号黑体行 / "一、/二、/三、" / "投资建议 / 核心观点 / 财务预测 / 风险提示"等关键词）扫描 + 正则识别，不依赖原 PDF 的 H1/H2 标签
- 方案 B（备选，质量更好但工程量大）：调 `open_projects/PageIndex/pageindex/page_index.py` 走原生 LLM（预处理阶段允许的非 Qwen 模型）生成目录树
- 选定方案 A，复用现有 `_save_doc` 写回 workspace，保留 page-level pages 不变
- **影响面**：`retrieval._page_count_from_structure` 与 `_score_tree_pages` 都依赖 `start_index/end_index`，方案 A 保持兼容；不破坏现有 retrieval / agent / rules

#### S2.2 表格识别（明确**不在本轮范围**）
- 财报/合同表格被 PyMuPDF 拍平成空格分隔，但**单值仍可关键词命中**；现阶段不重做
- 若 Stage 1 全部上线后准确率仍卡在 75% 以下，再考虑

### Stage 3 · 验收与回测
- **基线固定**：`data/processed_data/task4_*/runs/*_a_*` 当前 5 个 run 即基线（FinalScore 总 45.5）
- **回测脚本**：复用现有 CLI（`python -m task4_insurance.cli --domain <name> --split A --runs-dir <new_run>`）按 5 领域串行/并行各跑一次
- **新 run 命名**：`{domain}_a_full_ark_20260624_pipeline_v2`，与基线同目录分文件夹
- **门槛 1 · 总分**：FinalScore 从 45.5 → **≥ 54**（+9 分）即通过
- **门槛 2 · 不退化**：在基线已答对的 65 题集合上，新管线**翻错率 = 0**（任何由对变错都需阻断发布）
- **门槛 3 · 翻转可解释**：所有答案变化必须在新 run 的 `evidence.jsonl` 中找到对应 `audit_log`（含触发的规则名 / refine / self_check / 一致性闸门）
- **token 监控**：同步统计新 run 的 TotalTokens，若仍 ≥ 5,000,000 则下一轮重点做"按需注入 / prompt 精简"

---

## 四、修复 ROI 排序（一目了然）

| 阶段 | 任务 | 主要修哪些题 | 估算分 | 工程量 |
| --- | --- | --- | --- | --- |
| S1.1 | 二次定向召回 | fc_a_010/013/016/008/005、fin_a_002/007/019、reg_a_002/005/007/009/017、res_a_016/017、ins_a_007 | +5~7 | 中 |
| S1.2 | 答案-判断一致性闸门 | fc_a_015、ins_a_020、reg_a_012 + 兜底所有 unknown 题 | +1.5~2 | 小 |
| S1.3 | 跨题事实缓存 | fin_a_002/007、res_a_011/016/017 | +1.0~1.5 | 中 |
| S1.4 | 互斥/区间/单位结构化校验 | fc_a_004/014、res_a_019/020 | +0.5~1 | 小 |
| **Stage 1 小计** | **推理管线核心修复（本轮主轴）** | — | **+8~11.5** | — |
| S2.1 | PageIndex 结构修补（4 领域目录树） | 间接放大 S1.1 收益 | +1~2 | 中 |
| S2.2 | 表格识别 | (Non-Goal) | - | - |
| **Stage 2 小计** | **PageIndex 结构修补（辅助）** | — | **+1~2** | — |
| **总计** | | | **+9~13.5** | — |

预期：FinalScore 45.5 → **54~59**；最优情景到约 59。

---

## 五、与已有 specs/plans 的关系

| 既有文档 | 关系 |
| --- | --- |
| [insurance-bm25-hybrid-design](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/specs/2026-06-17-task4-insurance-bm25-hybrid-design.md) | 复用其 BM25 主管线；Stage1.1 是其上的增量 |
| [multidomain-a-list-design](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/specs/2026-06-20-multidomain-a-list-design.md) | 复用 5 领域 DomainSpec；Stage1 全部新能力按领域开关 |
| [financial-reports-generalization](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/plans/2026-06-19-financial-reports-generalization.md) | 财报领域的术语词典是 Stage1.3 fact_cache 的扩展点 |

---

## 六、风险与替代

| 风险 | 缓解 |
| --- | --- |
| refine retrieval 拉高 token，触顶后 TokenScore 仍 0 | refine 仅在触发条件成立时跑；硬上限：单题 ≤1 次 / 新增页 ≤6 / 追加字符 ≤8k；Stage 3 监控 TotalTokens |
| 跨题事实缓存把错误事实污染下游题目 | 只缓存 status∈{true,false} 且 confidence∈{high,medium} 的 fact；切换 domain 时 reset |
| PageIndex 结构修补正则匹配脏数据 | 仅修 structure；pages 不动；正则失败回退到现有扁平 structure，retrieval 不受影响 |
| 闸门触发 self_check 次数增加 | 单题模型调用上限设 4（answer/refine/self_check/repair）；超限按当前结果输出，并写 `audit_log` |
| **B 榜文档定位（router）未覆盖** | 本轮明确只针对 A 榜；B 榜 router 作为后续独立阶段单独立项 |
| tf 领域先验偏置在小样本上不准 | 仅作为 refine 后仍 unknown 的 fallback；上线后用 Stage 3 数据回看是否需要调整方向 |

---

## 七、下一步

1. **本文档定稿**后，由你 review → 走 writing-plans 生成 Stage 1 的实施 plan（拆 task、明确验收点）
2. Stage 1 落地完成 → 在 A 榜 100 题回跑评估
3. 若评估达 +9 分阈值则进入 Stage 2；否则诊断未达预期的具体题目

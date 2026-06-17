# Task4 Insurance A榜优化改进计划

## Summary
目标是把保险 A 榜从当前 15/20 提升到 18-20/20，并让核心能力可迁移到 B 榜。优先修复三类根因：关键条款漏召回、医疗险费用补偿原则未强制应用、保险责任前提被脑补。准确率优先，Token 控制作为第二目标；推理问答阶段只使用 ark-code-latest（开发测试阶段使用） 系列模型，不引入语义检索/重排。

## Key Changes
- 检索从“整题一次选页”改为“确定性选项级召回 + ark-code-latest（开发测试阶段使用） 证据判断”：
  - 新增 `src/task4_insurance/retrieval.py`，按题干、选项、产品名、关键概念生成检索词。
  - 建立保险术语同义词：`保单贷款/借款`、`现金价值/个人账户价值/退保费用`、`赔付/补偿`、`住院/门急诊/营运交通工具`。
  - 命中页自动扩展相邻页 `±1` 并合并页码区间，避免 `ins_a_007` 漏 doc2 page 7、`ins_a_010` 漏 doc2 page 9。
- 改造索引摘要：
  - 在 `src/task4_insurance/pageindex_adapter.py` 中保留页首摘要之外的条款标题、含数字/比例/公式的片段、关键保险词命中片段。
  - 对 `借款`、`现金价值`、`退保费用`、`费用补偿原则`、`责任免除`、`免赔额`、`80%` 等词加权。
- 增加规则审计层：
  - 新增 `src/task4_insurance/rules.py`。
  - 医疗险多保单计算必须校验：是否费用补偿型、是否已有医保/其他商业保险补偿、合计赔付是否超过实际自费。
  - 责任判断必须校验：题干事实是否满足条款触发前提；题干未写的前提不得默认成立。
  - 重复选项或所有数值选项违反证据时，触发“不应硬选相同错误金额”的异常检查。
- 调整 `src/task4_insurance/agent.py` 数据流：
  - `retrieve_evidence(question)` 先产出候选证据页和召回理由。
  - LLM 回答必须输出结构化 `option_judgements`：`status=true|false|unknown`、`support_refs`、`missing_premises`、`calculation`。
  - 最终答案由结构化判断和规则审计共同决定；规则审计发现硬冲突时触发一次 ark-code-latest（开发测试阶段使用） 自检，不直接静默覆盖。
- 模型合规：
  - 默认配置切换为 ark-code-latest（开发测试阶段使用） 系列。


## Test Plan
- 单元测试：
  - 检索层必须能用 `保单贷款` 命中包含“借款”的页。
  - 检索层必须能用 `现金价值=个人账户价值-退保费用` 命中 doc2 page 9。
  - 医疗补偿规则覆盖 `ins_a_003`、`ins_a_006`：不得把多份费用补偿型医疗险简单相加。
  - 前提校验覆盖 `ins_a_014`：未出现“营运交通工具/有效客票/交通工具内”时，D 不得判为确定可赔。
- 回归测试：
  - `ins_a_007` 期望答案 `BC`，证据含 doc2 page 7。
  - `ins_a_010` 期望答案 `AB`，证据含 doc2 page 9。
  - `ins_a_006` 期望答案 `C`，计算中出现商业保险补偿扣减。
  - `ins_a_014` 期望答案按主方案 `AB`，D 因缺少触发前提剔除。
  - `ins_a_003` 期望不接受 `13.5万` 合计赔付，优先回归为 `D` 或标记选项瑕疵后选择唯一可提交兜底项。
- 验证命令：
  - `uv run pytest`
  - `uv run python -m task4_insurance.cli inspect-question ins_a_007 --run-id regression_ins_a_007`
  - 对 `ins_a_003 ins_a_006 ins_a_007 ins_a_010 ins_a_014` 跑小批量回归，再跑完整 `run-a`。
- 验收标准：
  - 核心 5 题至少修复 3 题，目标修复 5 题。
  - 完整 A 榜不出现已正确题明显回退。
  - 总 Token 不高于当前 639355 的 1.15 倍；二轮优化目标低于当前消耗。

## Assumptions
- 优化范围采用“A榜提分 + B榜迁移”方案。
- 原始 PDF 和公开题目文件只读；所有新增索引、日志、回归产物仍写入 `data/processed_data/...`。
- 不做多模型投票，不使用非Qwen embedding/reranker；规则检索和字符串/BM25 类确定性检索允许使用。
- 短期不重构 PageIndex 子模块，只在 `src/task4_insurance` 侧增强索引结构、检索策略和回答审计。

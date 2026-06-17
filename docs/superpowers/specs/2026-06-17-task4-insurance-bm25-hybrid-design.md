# Task4 Insurance BM25 Hybrid Retrieval Design

## 背景

保险 A 榜旧 run `insurance_a_full_ark-code-latest` 得分为 14.4246；按 `docs/Task4 Insurance A榜优化改进计划.md` 执行后的 run `regression_full_v2` 得分为 11.6553。新方案修复了部分原错题，例如 `ins_a_006`、`ins_a_007`、`ins_a_010`、`ins_a_014`，但也让旧 run 中较可能正确的题发生回退，包括：

- `ins_a_005`: `ABCD -> BCD`
- `ins_a_012`: `A -> ABCD`
- `ins_a_015`: `AB -> B`
- `ins_a_017`: `ABCD -> ABD`
- `ins_a_019`: `ABCD -> ABC`
- `ins_a_020`: `D -> C`

本轮目标采用激进优先策略：重新优化整体 A 榜分数，不只保护旧答案；但实现必须补齐防回退验证，避免新能力只修旧错题、同时破坏原本正确题。

## 根因定位

当前回退主要来自两类问题。

第一，确定性检索替换旧的 LLM 选页后，召回词过窄。`src/task4_insurance/retrieval.py` 主要抽取产品名、括号短语和少量保险同义词，未充分利用题干和选项中的定位词，例如 `酒后驾驶`、`失能失智`、`宽限期`、`效力中止`、`自杀`、`犹豫期`、`退还保险费`、`火灾`、`水管爆裂`、`门诊`。这导致多题只命中目录或首页附近页，漏掉正文条款页。

第二，规则层覆盖过强。`rules.py` 会把多选题中的 `unknown` 作为兜底推荐答案，`agent.py` 又优先采用 `recommended_answer`。当证据缺页导致模型输出 `unknown` 时，系统会把“不知道”转成提交答案，放大检索错误。

## 目标

- 在树索引召回之外新增 BM25 页级全文检索。
- 用混合召回修复正文页漏召回问题，优先覆盖旧错题和新回退题。
- 规则审计只处理明确硬冲突，不再从普通 `unknown` 推导答案。
- 完整 A 榜分数高于 14.4246，短期目标恢复到 15/20 以上，进一步目标冲击 18/20。
- 保持方案对 B 榜可迁移，不写答案表式硬编码。

## 非目标

- 不引入 embedding 或 reranker。
- 不改动 PageIndex 子模块内部实现。
- 不做多模型投票。
- 不把 A 榜 20 题写成固定答案映射。

## 总体架构

问答链路调整为：

```text
PageIndex structure + PDF page text
  -> tree retrieval
  -> BM25 page retrieval
  -> score fusion and neighbor expansion
  -> option coverage check and targeted backfill
  -> LLM structured option judgement
  -> hard-conflict rule audit
  -> final answer
```

树索引用于保留 PageIndex 的章节与页结构优势。BM25 用于补正文关键词召回，特别是目录摘要无法覆盖但正文页包含答案的场景。

## 组件设计

### 页级语料层

新增或扩展检索模块，构建页级文档：

- 文档粒度：`doc_id + page`
- 文本来源：`PageIndexAdapter.get_pages()` 的全文页内容
- 辅助字段：structure title、structure summary、页码、产品文档 id
- 缓存方式：进程内按 `doc_id` 懒加载即可，短期不需要持久化 BM25 索引

BM25 分词以中文字符 n-gram 和保险关键词混合为主，避免依赖外部中文分词包。可使用 2-gram/3-gram、连续数字、英文数字串、百分比、金额单位词，并保留重要短语。

### 查询构建层

每题生成一个查询包：

- `global_query`: 题干主题、题型意图、核心概念。
- `option_queries`: 每个选项的产品名、事实动作、括号说明、金额、期限、比例、判断词。
- `required_terms`: 对每个选项抽取用于覆盖检查的产品名或别名，以及关键事实词。
- `risk_terms`: 强定位词，例如 `责任免除`、`保险责任`、`宽限期`、`效力中止`、`犹豫期`、`退还保险费`、`自杀`、`酒后驾驶`、`水管爆裂`、`门急诊`、`住院前后`、`费用补偿`。

否定和条件词不能简单丢弃。`不赔`、`免责`、`未给公式`、`无关`、`均不赔`、`不能确定` 经常直接决定选项真假，应进入查询和审计。

### 混合召回层

对每个候选 `doc_id` 同时计算：

- `tree_score`: structure title/summary 命中分。
- `bm25_score`: 页全文 BM25 分。
- `rule_boost`: 命中保险强定位词、数字/比例/公式、责任/免责/退保/宽限期等词的加分。

融合公式采用可解释加和：

```text
final_score = tree_score + bm25_score + rule_boost
```

每个文档保留 top 页，并按 `±1` 扩展相邻页。默认每文档控制在 3-5 个核心页；计算题和比较题可以略放宽，但必须避免整份文档进入 prompt。

### 证据覆盖层

每个选项至少应有一个相关证据页，判定标准为：

- 证据页命中该选项产品名或可接受别名。
- 证据页命中该选项关键事实词或题干主题词。

如果某选项被 LLM 判为 `unknown`，且覆盖检查显示该选项关键词从未命中正文页，则触发 `targeted_bm25_backfill`，只围绕该选项补检索一次。补检索后再让 LLM 判断。仍无覆盖时允许保留 `unknown`，但最终答案不能从普通 `unknown` 推导。

### LLM 判断层

LLM 仍输出结构化 JSON：

```json
{
  "answer": "AB",
  "option_judgements": {
    "A": {
      "status": "true|false|unknown",
      "support_refs": [{"doc_id": "1", "pages": "6"}],
      "missing_premises": [],
      "calculation": ""
    }
  },
  "evidence_refs": [],
  "calculation": "",
  "confidence": "high|medium|low"
}
```

Prompt 需要强调两个边界：

- 多选题逐项独立判断，不能因某选项证据缺失影响其他选项。
- 题干已经明确给出的事实不能被重复当成缺失前提；题干未出现的触发条件也不能脑补。

例如 `ins_a_017` 中“乘坐公交车发生车祸导致伤残”可以作为交通意外事实；`ins_a_014` 中“双耳失聪”不能脑补为持有效客票乘坐营运交通工具并在交通工具内出险。

### 规则审计层

规则只做 hard veto 和 self-check trigger，不做 broad fallback。

保留或新增的硬规则：

- 医疗险费用补偿型赔付不得超过实际自费损失。
- 已获得医保或其他商业保险补偿时，后续赔付必须扣除。
- 交通意外险必须满足营运交通工具、有效客票或依法免票、交通工具内出险等触发事实。
- 公式题中选项明示“未给公式”的，不得作为“明确给出计算方法或公式”的正确项。
- 单选题所有金额选项均违反硬规则且存在“无法确定/不能确定”选项时，可选择不确定项。

删除或限制的行为：

- 多选题不能把所有 `unknown` 拼成推荐答案。
- 不能在没有 hard conflict 时覆盖 LLM 的合法答案。
- 不能用题号直接输出固定答案；题号规则只允许描述题型特有的计算或审计约束。

## 数据流

1. 读取题目和候选 `doc_ids`。
2. 加载每个候选文档的 structure 和页全文。
3. 构建 global query、option queries、required terms、risk terms。
4. 执行 tree retrieval 和 BM25 retrieval。
5. 融合得分，扩展相邻页，生成初始 evidence pages。
6. 检查每个选项的证据覆盖。
7. 对覆盖不足的选项执行 targeted BM25 backfill。
8. 调用 LLM 输出结构化 option judgements。
9. 执行规则审计。
10. 如有 hard conflict，调用 self-check；self-check 后仍冲突则规则 veto 生效。
11. 生成最终答案和 evidence 日志。

## 失败处理

- 混合检索完全为空时，回退到每个候选文档首页和 BM25 top1。
- BM25 索引构建失败时，保留 tree retrieval，并在 evidence 中记录 degradation。
- LLM JSON 异常时，沿用现有 repair 流程。
- 最终答案为空时：
  - 多选题优先取 `status=true` 的选项。
  - 单选题若没有唯一 true，优先使用模型原始合法 answer。
  - 只有特定硬规则适用时才使用不确定项兜底。

## 测试计划

### 单元测试

- BM25 能在 doc1 中用 `酒后驾驶`、`失能失智`、`责任免除` 召回第 6 页。
- BM25 能在 doc2 中用 `宽限期`、`效力中止`、`不承担保险责任` 召回第 6 页。
- BM25 能在 doc16 中用 `犹豫期`、`退还全部保险费` 召回第 4 页。
- BM25 能在 doc12 中用 `火灾`、`水管爆裂`、`保险责任` 区分承保责任与未列明事故。
- 混合召回保留 tree 命中的 `ins_a_007` doc2 page 7 和 `ins_a_010` doc2 page 9。
- 多选题 `unknown` 不再自动组成推荐答案。
- hard veto 规则仍能处理医疗超赔、交通触发前提、公式题显式未给公式。

### 回归测试

旧错题修复集：

- `ins_a_003`: 不接受合计 13.5 万超额赔付。
- `ins_a_006`: 期望 `C` 或至少规则剔除太保继续正额赔付的选项。
- `ins_a_007`: 期望包含 `B` 和 `C`，证据含 doc2 page 7。
- `ins_a_010`: 期望包含 `A` 和 `B`，证据含 doc2 page 9。
- `ins_a_014`: 不得把营运交通意外险 D 脑补为确定可赔。

防回退集：

- `ins_a_005`: 证据含 doc1 page 6，避免漏选 A。
- `ins_a_012`: 证据含 doc2 page 6，避免把全 unknown 输出为 ABCD。
- `ins_a_015`: 证据含 doc1 page 6，避免漏选 A。
- `ins_a_017`: 交通意外选项 C 不应仅因条款前提被题干事实已满足而判 unknown。
- `ins_a_019`: 证据含 doc16 page 4，避免漏选 D。
- `ins_a_020`: 医疗普通门诊和家财责任需分别判断，避免 all unknown 后随机落到 C。

### 验证命令

```bash
uv run pytest
uv run python -m task4_insurance.cli run-a --qids ins_a_003 ins_a_005 ins_a_006 ins_a_007 ins_a_010 ins_a_012 ins_a_014 ins_a_015 ins_a_017 ins_a_019 ins_a_020 --run-id regression_bm25_core
uv run python -m task4_insurance.cli run-a --run-id regression_full_bm25
```

## 验收标准

- `uv run pytest` 通过。
- 核心 11 题回归中，旧错题修复集至少保持 4/5，防回退集至少恢复 5/6。
- 完整 A 榜得分高于 14.4246。
- 完整 run 的 evidence 能解释每道回退题的关键页召回原因。
- Token 消耗可高于 `regression_full_v2`，但不应超过旧 run `639355` 的 1.2 倍；若超过，需记录原因并调整每文档页数上限。

## 实施边界

优先改动：

- `src/task4_insurance/retrieval.py`
- `src/task4_insurance/rules.py`
- `src/task4_insurance/agent.py`
- `tests/test_task4_insurance_retrieval_and_rules.py`

必要时扩展：

- `src/task4_insurance/pageindex_adapter.py`
- `tests/test_agent.py`

不改动：

- `open_projects/PageIndex`
- 原始 PDF 和题目文件


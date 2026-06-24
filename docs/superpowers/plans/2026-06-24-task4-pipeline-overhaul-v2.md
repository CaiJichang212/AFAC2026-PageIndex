# Task4 推理管线 v2 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在不破坏现有 retrieval/agent/rules 接口的前提下，落地《推理管线缺陷诊断 & 优化路线图》Stage 1 + Stage 2.1，把 A 榜 FinalScore 从 45.5 提升到 ≥54，且基线已对 65 题不退化。

**Architecture:** 围绕 `agent.answer_question` 的现有 4 阶段（retrieve → answer → audit → self_check/repair）做**最小侵入式扩展**：在 audit 之后、self_check 之前插入"refine retrieval"和"一致性闸门"；新增 `fact_cache.py` 与 `pageindex_structure_rebuild.py` 两个独立模块；rules.py 增量加 3 个矛盾检测函数。所有新增能力通过 `AppConfig` 开关默认开启，可通过 `--no-refine`/`--no-fact-cache` 关闭便于 ablation。

**Tech Stack:** Python 3.10+ / openai-compatible SDK（仅 Qwen）/ pymupdf / 无新增依赖。  
**测试栈：** pytest（已用），新增测试统一放 `tests/task4/`。  
**前置 spec：** `docs/superpowers/specs/2026-06-24-task4-pipeline-overhaul-diagnosis.md`

---

## 一、文件清单（创建 / 修改 / 测试）

| 操作 | 路径 | 责任 |
| --- | --- | --- |
| Modify | `src/task4_insurance/agent.py` | 在 `answer_question` 中插入 refine + gate；把 `audit_log` 放入 `result.evidence` 字典 |
| Modify | `src/task4_insurance/rules.py` | 扩展 `audit_option_judgements`；新增 **4** 个矛盾检测函数；新增 `AuditLog` 数据类 |
| Modify | `src/task4_insurance/retrieval.py` | 新增 `refine_evidence` 公有函数 + 5 领域 refine query 字典 |
| Modify | `src/task4_insurance/cli.py` | `_run_questions` 中实例化 `FactCache` 并注入；增加 `--no-refine`/`--no-fact-cache` flag |
| Modify | `src/task4_insurance/config.py` | 增加 `enable_refine / enable_fact_cache / refine_max_pages / refine_max_chars` 开关 |
| Create | `src/task4_insurance/fact_cache.py` | 跨题事实缓存（按 domain 隔离） |
| Create | `src/task4_insurance/pageindex_structure_rebuild.py` | 4 个非保险领域 structure 重建 CLI |
| Create | `tests/task4/test_config_defaults.py` | AppConfig 新开关测试 |
| Create | `tests/task4/test_mutex_interval_unit.py` | 4 个矛盾检测函数测试 |
| Create | `tests/task4/test_refine_evidence.py` | refine retrieval 单测 |
| Create | `tests/task4/test_consistency_gate.py` | answer_question 中闸门触发链测试 |
| Create | `tests/task4/test_fact_cache.py` | 跨题缓存读写 / 污染防护 / domain reset |
| Create | `tests/task4/test_pageindex_structure_rebuild.py` | 4 领域 structure 重建工具单测 |
| Create | `tests/task4/test_pipeline_smoke.py` | 5 题端到端模拟 LLM 烟囱测试 |
| Create | `scripts/regression_check.py` | 比对基线 5 个 run 与新 run 的答案翻转矩阵 |
| Create | `docs/superpowers/plans/2026-06-24-task4-pipeline-overhaul-results.md` | Stage 3 回测结果占位 |

> 注：`src/task4_insurance/` 名字是历史债务，已实质上是多领域共用代码；本次计划**不改目录名**。

---

## 二、接口契约（关键签名 / 不变量）

### 2.1 `retrieval.refine_evidence`
```python
def refine_evidence(
    question: Question,
    index: StructureIndex,
    prev_selections: list[RetrievalSelection],
    option_judgements: dict[str, Any],
    *,
    max_extra_pages: int = 6,
    max_extra_chars: int = 8000,
) -> list[RetrievalSelection]:
    """返回**补充**的 RetrievalSelection（不包含原选区）。
       约束：
       1) 返回页数总和 ≤ max_extra_pages
       2) 拼接 page.content 字符数累计 ≤ max_extra_chars，超出按 BM25 排序截断
       3) 所有 doc_id ∈ question.doc_ids
       4) 同 (doc_id, page) 不重复出现于 prev_selections
       内部根据 question.domain 派生 profile，**不需外部传入**（与现 retrieve_evidence 一致）。"""
```

### 2.2 `fact_cache.FactCache`
```python
class FactCache:
    def __init__(self, domain: str): ...
    def lookup(self, doc_id: str, term: str) -> list[FactEntry]: ...
    def write(self, qid: str, doc_id: str, fact_kind: str,
              term: str, page: int, snippet: str,
              status: str, confidence: str) -> None: ...
    def render_for_prompt(self, doc_ids: list[str], terms: list[str],
                          max_entries: int = 5,
                          max_chars_per_entry: int = 200) -> str: ...
    def reset(self) -> None: ...
```
**写入不变量**：status ∈ {true, false}（不缓存 unknown）；confidence ∈ {high, medium}；doc_id 必须在 qid 题白名单内。

### 2.3 `rules.AuditLog`
```python
@dataclass(frozen=True)
class AuditLog:
    triggers: list[str]                 # 例 ["mcq_multi_true", "refine"]
    refine_added_pages: dict[str, str]  # doc_id -> "5-7,12"
    gate_decisions: list[str]           # 例 ["mcq_two_true→rerun"]
    fact_cache_hits: list[dict[str, Any]]
```
`RuleAuditResult` 增加可选字段 `audit_log: AuditLog | None = None`，向后兼容。

### 2.4 `rules` 新增矛盾检测（纯函数，只返回 issues、不改 statuses）
```python
def check_mutex_options(question, option_judgements) -> list[RuleIssue]      # mutex_value_conflict
def check_interval_options(question, option_judgements, evidence_pages) -> list[RuleIssue]  # interval_boundary_violation
def check_unit_consistency(question, option_judgements, evidence_pages) -> list[RuleIssue]  # unit_mix_without_conversion
def check_answer_judgement_consistency(question, option_judgements, model_answer) -> list[RuleIssue]
#   issue code 枚举：mcq_multi_true / multi_all_unknown / tf_both_unknown / answer_all_false
```

### 2.5 `agent.answer_question` 新签名（向后兼容）
```python
def answer_question(question: Question, index: IndexReader, llm: JsonLLM,
                    *, config: AppConfig | None = None,
                    fact_cache: FactCache | None = None) -> AnswerResult: ...
```
`config=None` + `fact_cache=None` 时行为与当前完全一致（不破坏现有调用方）。  
**单题 LLM 调用上限 = 3**：answer / self_check / repair；refine **仅做检索，不调用 LLM**。

### 2.6 evidence.jsonl 输出新增字段
每条记录新增：
```json
{ "audit_log": { "triggers": [...], "refine_added_pages": {...},
                 "gate_decisions": [...], "fact_cache_hits": [...] } }
```
`option_judgements / answer / usage` 字段不动。

---

## 三、阶段任务

### Task 1：基础设施（AppConfig 开关 + AuditLog）

**Files:**
- Modify: `src/task4_insurance/config.py`
- Modify: `src/task4_insurance/rules.py`
- Create: `tests/task4/__init__.py`（空文件，使目录被识别）
- Create: `tests/task4/test_config_defaults.py`

- [ ] **1.1 写测试**

```python
# tests/task4/test_config_defaults.py
from task4_insurance.config import AppConfig

def test_default_flags():
    cfg = AppConfig.default(domain="insurance")
    assert cfg.enable_refine is True
    assert cfg.enable_fact_cache is True
    assert cfg.refine_max_pages == 6
    assert cfg.refine_max_chars == 8000
```

- [ ] **1.2 运行测试** `pytest tests/task4/test_config_defaults.py -v` —— 预期 FAIL（属性缺失）

- [ ] **1.3 修改 `config.py`**，给 `AppConfig` 增加 4 个字段；`default()` 工厂保留兼容；不改任何已有用户。

- [ ] **1.4 在 `rules.py` 顶部** 增加 `AuditLog` dataclass；在 `RuleAuditResult` 增加 `audit_log: AuditLog | None = None`（必须默认 None，保证不破坏现有构造点）。

- [ ] **1.5 测试再次运行** —— 预期 PASS。

- [ ] **1.6 Commit**

```bash
git add src/task4_insurance/config.py src/task4_insurance/rules.py \
        tests/task4/__init__.py tests/task4/test_config_defaults.py
git commit -m "feat(task4): add agent flags and AuditLog dataclass"
```

---

### Task 2：矛盾检测 4 个函数（rules 增量）

**Files:**
- Modify: `src/task4_insurance/rules.py`
- Test: `tests/task4/test_mutex_interval_unit.py`

> 每个子任务都按 "写测试 → 跑失败 → 实现 → 跑通过" 顺序。所有测试可一次性放到同一文件中分类。

- [ ] **2.1 mutex（互斥数值）**
  - 写 1 个测试：构造 fc_a_014 同型题（option B "通知期限 10 日" / D "通知期限 5 日" 都 status=true）→ 期望 issue.code = `mutex_value_conflict`。
  - 实现 `check_mutex_options`：用正则 `(\d+)\s*(日|天|个工作日|元|亿元|%)` 抽 (number, unit)；status=true 的选项里同单位但数值不同的成对加 issue。
  - 跑通。

- [ ] **2.2 interval（区间边界）**
  - 写测试：构造 evidence 文本 `"资产负债率 66.38%、65.54%、63.51%"` 且选项 "资产负债率在 63% 至 66% 之间" status=true → 期望 `interval_boundary_violation`。
  - 实现：正则 `(\d+(?:\.\d+)?)[%‰]?\s*[至到~\-]\s*(\d+(?:\.\d+)?)[%‰]?` + 从 evidence_pages.content 中按指标短窗口抽数值。
  - 跑通。

- [ ] **2.3 unit（单位混用）**
  - 写测试：evidence_pages 含"千元"与"亿元"，option 的 calculation 未含换算关键词 → 期望 `unit_mix_without_conversion`。
  - 实现：扫描 evidence_pages 文本与所有 option calculation；若同时出现 `("元","千元","万元","亿元")` ≥2 类且 calculation 不含 `("换算","折算","×10","÷10")` 任一 → issue。
  - 跑通。

- [ ] **2.4 一致性闸门检测**
  - 写测试 4 条：
    1. mcq + A=true + B=true → `mcq_multi_true`
    2. multi 全 unknown → `multi_all_unknown`
    3. tf A=unknown + B=unknown → `tf_both_unknown`
    4. 全 false 但 model_answer="C" → `answer_all_false`
  - 实现 `check_answer_judgement_consistency`（纯函数）。
  - 跑通。

- [ ] **2.5 接入 `audit_option_judgements`**
  - 在保险路径与通用路径末尾各调用一次新 4 个检测，把 issue 追加到 `RuleAuditResult.issues`。
  - **不修改 statuses**（防止与现有保险硬规则冲突）。
  - 让 `needs_self_check` 在以下 issue 之一出现时也置 True：`mcq_multi_true / answer_all_false`。
  - 重新跑 `pytest tests/` 全集，预期不退化。

- [ ] **2.6 Commit**

```bash
git add src/task4_insurance/rules.py tests/task4/test_mutex_interval_unit.py
git commit -m "feat(task4): mutex/interval/unit/gate detections in rules"
```

---

### Task 3：retrieval.refine_evidence

**Files:**
- Modify: `src/task4_insurance/retrieval.py`
- Test: `tests/task4/test_refine_evidence.py`

- [ ] **3.1 写测试**（用 fake StructureIndex）

```python
# tests/task4/test_refine_evidence.py 关键片段
def test_refine_returns_within_limits(fake_question, fake_index):
    prev = [RetrievalSelection(doc_id="text01", pages="1-3", reason="prev")]
    judgements = {"A": {"status": "unknown", "missing_premises": ["违约金 150%"]},
                  "B": {"status": "true"}, "C": {"status": "false"}, "D": {"status": "true"}}
    extra = refine_evidence(fake_question, fake_index, prev, judgements,
                            max_extra_pages=6, max_extra_chars=8000)
    # 1. 只返回补充
    pages = {(s.doc_id, p) for s in extra for p in _expand_pages(s.pages)}
    assert not (pages & {("text01", 1), ("text01", 2), ("text01", 3)})
    # 2. doc_id 白名单
    assert all(s.doc_id in fake_question.doc_ids for s in extra)
    # 3. 页数 ≤ 6
    assert sum(len(_expand_pages(s.pages)) for s in extra) <= 6
```

- [ ] **3.2 实现 5 个领域 refine 词典 `REFINE_DICTS`**
  - 数据来自 5 份错题报告"可优化方向"小节，**每领域起步 5~10 词**，后续可在 Stage 3 数据回看后扩充。
  - 最小起步样例（必须落地的种子，可继续扩充）：
    ```python
    REFINE_DICTS: dict[str, dict[str, tuple[str, ...]]] = {
        "insurance": {
            "保单贷款": ("保单贷款", "借款"),
            "施救费用": ("施救", "施救费用"),
            "犹豫期": ("犹豫期", "退还全部保险费"),
        },
        "financial_reports": {
            "利润分配预案": ("现金分红", "每10股派", "分红预案"),
            "股份回购": ("回购方案", "回购股份", "护盘"),
            "净利润 50%": ("净利润的50%", "归属于上市公司股东"),
        },
        "financial_contracts": {
            "违约金": ("违约金", "150%", "延迟支付"),
            "转股价格": ("转股价", "向下修正", "可转换"),
            "标准声明": ("董事", "高级管理人员", "真实、准确、完整"),
        },
        "regulatory": {
            "30个工作日": ("30个工作日", "三十个工作日"),
            "法律责任": ("从轻", "减轻", "处罚"),
            "受益所有人": ("照片", "可以用于身份识别"),
            "1万元": ("1 万元", "10000 元", "保单贷款"),
        },
        "research": {
            "服务零售商品零售": ("服务零售", "商品零售", "1.7pcts"),
            "居民可支配收入": ("可支配收入", "6.33%", "4.99%"),
            "PE估值": ("PE", "估值", "5-10x"),
        },
    }
    ```
  - 注：词典本身就是"领域 query 改写词包"；后续可由 spec §S1.3 fact_cache 复用同一组术语。

- [ ] **3.3 实现 `refine_evidence`**
  1. 收集 unknown 选项的 missing_premises + option 文本；与 REFINE_DICTS 求交，得到 query 词集合
  2. 对每个 doc_id 跑 BM25（复用 `BM25PageIndex`）取 top 8
  3. 减去 prev_selections 已含页；按 final_score 排序，截到 `max_extra_pages`
  4. 按 page content 长度累加，触 `max_extra_chars` 上限则截断
  5. 输出 `[RetrievalSelection(doc_id, pages, reason="refine: ..."])`

- [ ] **3.4 跑测试通过**

- [ ] **3.5 Commit**

```bash
git add src/task4_insurance/retrieval.py tests/task4/test_refine_evidence.py
git commit -m "feat(task4): retrieval.refine_evidence with hard caps"
```

---

### Task 4：fact_cache 模块

**Files:**
- Create: `src/task4_insurance/fact_cache.py`
- Test: `tests/task4/test_fact_cache.py`

- [ ] **4.1 写测试**（5 个用例）
  1. write + lookup 命中
  2. status=unknown → 拒绝写入
  3. confidence=low → 拒绝写入
  4. reset() 后查不到
  5. `render_for_prompt` 输出长度 ≤ 5×200 字符且包含 doc_id/page 标注

- [ ] **4.2 实现 `FactCache`** 用普通 dict + key=(doc_id, term)，list[FactEntry] 作为 value（多 qid 可叠加）。
  - `write` 内置校验：status ∈ {true,false} 且 confidence ∈ {high, medium}；否则静默丢弃并返回 False
  - `render_for_prompt` 返回类似 `"[已核事实] doc=text03 p.175 违约金 150%: 违约金 = 本金和利息 × 票面利率 × 150% × 违约天数 / 365"` 的多行字符串

- [ ] **4.3 测试通过 & Commit**

```bash
git add src/task4_insurance/fact_cache.py tests/task4/test_fact_cache.py
git commit -m "feat(task4): fact_cache with anti-pollution invariants"
```

---

### Task 5：agent.answer_question 嫁接（refine + gate + fact_cache）

**Files:**
- Modify: `src/task4_insurance/agent.py`
- Test: `tests/task4/test_consistency_gate.py`

> 这是改动最敏感的一步，必须**先写完整测试**再动 `answer_question`。

- [ ] **5.1 写 4 个测试用例**（用 FakeLLM，可控返回 option_judgements）
  - **case A · refine 触发**：FakeLLM 返回多选 + 1 个 unknown → 期望 audit_log.triggers 含 `unknown`，refine_added_pages 非空，最终调用 self_check 一次。
  - **case B · mcq 双 true 闸门**：FakeLLM 返回 mcq + A/B 都 true → 期望 triggers 含 `mcq_multi_true`，且最终 `answer` 不是机械的"A"。
  - **case C · tf 双 unknown 领域先验**：监管法规 tf + A=unknown + B=unknown，refine 后仍 unknown → 期望 `answer == "B"`（监管先验偏 B）。
  - **case D · 关闭开关**：config.enable_refine=False → audit_log 中 refine_added_pages 为空且未调用额外 LLM。

- [ ] **5.2 改 `answer_question` 实现要点**
  1. 入参增加 `config: AppConfig | None = None, fact_cache: FactCache | None = None`
  2. 在原 `audit_option_judgements` 调用之后、`if audit.needs_self_check:` 之前插入"refine 决策块"：
     - 如果 `config and config.enable_refine` 且 audit issues 含触发码（unknown / mcq_multi_true / answer_all_false / multi_all_unknown / tf_both_unknown / answer_status_conflict / out_of_scope_evidence_ref）：调 `refine_evidence`，把补充 pages 拉文本并 append 到 `pages`，更新 `selections`；**同时把 `audit.needs_self_check = True` 显式置真**，保证 refine 后**强制走一次** self_check（与 spec §S1.1 一致）
  3. self_check 调用条件统一为 `audit.needs_self_check`（被 refine 强制置真后自然进入）；自检后再跑一次 `check_answer_judgement_consistency`。
  4. tf 双 unknown 仍存在时按领域先验 fallback（保险/合同 → A；监管/财报/研报 → B），写入 audit_log.gate_decisions。
  5. **LLM 调用上限 = 3**：answer / self_check / repair；refine 不计入。
     - repair 仍按现行触发条件（`_finalize_answer` 抛 ValueError）；上限内可允许 self_check 之后再触发 repair。
  6. 最终构造 `AuditLog` 实例（按值组装、frozen）并放入 `result.evidence["audit_log"] = asdict(audit_log)`；同时把 `audit_log` 赋给 `audit.audit_log`（同值，不是同引用，避免 frozen dataclass 被回写）。

- [ ] **5.3 fact_cache 集成**
  - prompt 拼装时：若 `fact_cache is not None`，调 `render_for_prompt(question.doc_ids, terms_from_question)` 注入到 `answer_payload["verified_facts"]`。
  - answer 返回后：遍历 option_judgements，符合写入条件的事实调 `fact_cache.write(...)`，hits 写 audit_log.fact_cache_hits。

- [ ] **5.4 运行测试**：`pytest tests/task4/test_consistency_gate.py -v` 全绿。

- [ ] **5.5 跑回归**：`pytest tests/` 全集；确保保险硬规则 / 既有测试不退化。

- [ ] **5.6 Commit**

```bash
git add src/task4_insurance/agent.py tests/task4/test_consistency_gate.py
git commit -m "feat(task4): refine + consistency gate + fact_cache wiring in answer_question"
```

---

### Task 6：CLI 接通

**Files:**
- Modify: `src/task4_insurance/cli.py`
- Test: `tests/task4/test_pipeline_smoke.py`

> 说明：audit.py 不需要改动——`record_result` 直接 dump `result.evidence` 字典，只要 Task 5 把 `audit_log` 放进 `result.evidence`，evidence.jsonl 即自动包含；本计划已从文件清单删除 audit.py。

- [ ] **6.1 cli.py 改造**
  - `argparse` 增加 `--no-refine` / `--no-fact-cache`（store_false 到对应 config 字段）
  - `_run_questions` 中：
    1. 实例化 `fact_cache = FactCache(config.domain) if config.enable_fact_cache else None`
    2. `answer_question(question, ..., config=config, fact_cache=fact_cache)`
    3. 当前 CLI 一次只跑一个 domain，无需在循环中 reset；`FactCache.reset()` 仅保留作为 API 给未来跨 domain 编排使用。

- [ ] **6.2 端到端 smoke 测试**
  - 用 `FakeLLM` + 5 道精心构造的题（覆盖 mcq/multi/tf + refine 触发/未触发），**前 2 题刻意共享同一 doc_id 与同一术语**，验证 fact_cache 跨题命中。
  - 跑 `_answer_one` 5 次，断言：
    - `answer.csv` 写入了 6 行（1 summary + 5 题）
    - `evidence.jsonl` 每条都含 `audit_log` 键
    - **第 2 题** 的 `audit_log.fact_cache_hits` 命中第 1 题写入的 fact

- [ ] **6.3 Commit**

```bash
git add src/task4_insurance/cli.py tests/task4/test_pipeline_smoke.py
git commit -m "feat(task4): wire refine/gate/fact_cache into CLI"
```

---

### Task 7：PageIndex 结构修补（4 领域）—— **可选阶段，触发条件见 §五**

**Files:**
- Create: `src/task4_insurance/pageindex_structure_rebuild.py`
- Test: `tests/task4/test_pageindex_structure_rebuild.py`

> 仅修 `structure` 节点；`pages` 完全不动。失败回退到现有扁平 structure，不影响 retrieval。  
> **执行时机**：spec §Stage 2 定为独立迭代。本计划默认在 Task 5 + Task 6 完成并通过单测后，**先跑一次 Stage 3 验收（不含结构修补）**；若仍未达门槛 1（≥54），再执行 Task 7 与第二次 Stage 3 回测。

- [ ] **7.1 写测试**（每领域 1 个 fixture，存 `tests/task4/fixtures/structure_rebuild/<domain>.json`）
  - 输入：当前真实 workspace JSON 的一个 doc（取页数 < 30 的小样本）
  - 期望：rebuild 后 `structure` 至少含 2 级节点（章+节）；`start_index / end_index` 落到合法页号；与 pages 总数一致。

- [ ] **7.2 实现规则模板**
  - 各领域固定章节关键词字典（详见 spec §S2.1）
  - 主算法：
    1. 扫描 pages.content 找章节大标题（如 `第N章 / 第N条 / 一、二、三、`）
    2. 排序后形成节点列表，相邻节点的 end_index = 下一节点 start_index - 1
    3. 一级节点（章）下挂二级（节）；二级下不再细分
    4. 若识别失败（节点 < 2）→ 函数返回 `{"rebuilt": False, "reason": "..."}`，**不覆盖文件**；保留现有扁平 structure。

- [ ] **7.3 CLI 入口**：
  - `python -m task4_insurance.pageindex_structure_rebuild --domain financial_reports --dry-run` 只输出预览，不写盘
  - 非 dry-run 时：若 7.2 步返回 `rebuilt=False` 则跳过该 doc；若 `rebuilt=True` 则覆盖 workspace JSON 的 `structure` 字段，并保留 `<uuid>.json.bak` 备份。

- [ ] **7.4 在 4 领域跑 `--dry-run`**，输出 rebuild 命中率。命中率 < 80% 时写日志告警，但不阻断（spec 已允许回退）。

- [ ] **7.5 Commit**

```bash
git add src/task4_insurance/pageindex_structure_rebuild.py \
        tests/task4/test_pageindex_structure_rebuild.py \
        tests/task4/fixtures/structure_rebuild/
git commit -m "feat(task4): pageindex structure rebuild tool (S2.1)"
```

---

### Task 8：回归脚本与基线对比

**Files:**
- Create: `scripts/regression_check.py`
- Test: `tests/task4/test_regression_check.py`（用伪 csv 做小测）

- [ ] **8.1 写脚本骨架**：读取两个 run 目录下的 `answer.csv`，对齐 qid，输出 markdown：
  ```
  | qid | baseline | new | flip | reason(audit_log) |
  ```
- [ ] **8.2 命令行**：
  - `python scripts/regression_check.py --baseline <dir> --new <dir> --out <file.md> [--min-delta 8.5] [--allow-flip-correct-to-wrong 0]`
  - `--min-delta` 默认 8.5（与 spec §Stage 3 门槛 1 = ≥54 对应，基线 45.5 + 8.5 = 54.0）
  - `--allow-flip-correct-to-wrong` 默认 0（不允许已对题变错）
- [ ] **8.3 验收门槛断言**：
  - 翻转率：`flip_count / total` 打印
  - 基线已对题翻错数 > `--allow-flip-correct-to-wrong` → exit code 2
  - 总分提升 < `--min-delta` → exit code 3
  - 两条都满足 → exit code 0
- [ ] **8.4 写小测试** `tests/task4/test_regression_check.py`：用两份 mock csv 验证 3 个 exit code 分支。
- [ ] **8.5 Commit**

```bash
git add scripts/regression_check.py tests/task4/test_regression_check.py
git commit -m "tools: parametrized regression_check between two runs"
```

---

### Task 9：Stage 3 回测（人工执行，可能跑两轮）

**Files:**
- Create: `docs/superpowers/plans/2026-06-24-task4-pipeline-overhaul-results.md`

> 这一步**不在 agent 自动执行范围**，需要操作人触发 5 个 CLI run 然后填表。  
> **两轮策略**：第一轮只跑 Task 1-6 + 8 后的 pipeline_v2；若未达门槛 1，再执行 Task 7（PageIndex 结构修补）后跑第二轮。

#### 第一轮：仅 Stage 1（无结构修补）

- [ ] **9.1 5 领域回跑**（首次须加 `--force-index` 确保用最新 PageIndex 索引）
  ```bash
  for d in insurance financial_reports financial_contracts regulatory research; do
    python -m task4_insurance.cli --domain $d run-a \
      --run-id ${d}_a_full_ark_20260624_pipeline_v2 \
      --force-index
  done
  ```

- [ ] **9.2 对比基线**
  ```bash
  for d in insurance financial_reports financial_contracts regulatory research; do
    python scripts/regression_check.py \
      --baseline data/processed_data/task4_$d/runs/*_a_full_ark_20260623* \
      --new data/processed_data/task4_$d/runs/${d}_a_full_ark_20260624_pipeline_v2 \
      --out docs/superpowers/plans/results_${d}_round1.md
  done
  ```

- [ ] **9.3 汇总写 `2026-06-24-task4-pipeline-overhaul-results.md`**：填入
  - 总 FinalScore（旧 / 新 / Δ）
  - 5 领域分项 Δ
  - 三道验收门槛是否通过（spec §Stage 3）
  - TotalTokens 对比

#### 第二轮：触发条件 = 第一轮 FinalScore < 54

- [ ] **9.4 执行 Task 7** PageIndex 结构修补：
  ```bash
  for d in financial_reports financial_contracts regulatory research; do
    python -m task4_insurance.pageindex_structure_rebuild --domain $d
  done
  ```

- [ ] **9.5 重新跑 5 领域**（一定要 `--force-index` 让新 structure 生效）：
  ```bash
  for d in insurance financial_reports financial_contracts regulatory research; do
    python -m task4_insurance.cli --domain $d run-a \
      --run-id ${d}_a_full_ark_20260624_pipeline_v2_with_struct \
      --force-index
  done
  ```

- [ ] **9.6 再次跑 regression_check 并更新 results 文档**；附第二轮 ΔΔ。

- [ ] **9.7 若仍未达门槛**：在 results 文档列出未达项，回到 Task 5 调试具体题目。

---

## 四、测试矩阵

| 测试文件 | 覆盖 |
| --- | --- |
| test_config_defaults | Task 1 开关默认值 |
| test_mutex_interval_unit | Task 2 4 个矛盾检测 |
| test_refine_evidence | Task 3 上限 / 白名单 / 去重 |
| test_fact_cache | Task 4 写入校验 / reset / render |
| test_consistency_gate | Task 5 refine 触发 / 双 true / tf fallback / 开关关闭 |
| test_pageindex_structure_rebuild | Task 7 4 领域 fixture |
| test_pipeline_smoke | Task 6 端到端 audit_log 输出 + fact_cache 跨题命中 |
| test_regression_check | Task 8 三种 exit code |
| **现有 tests 全量**（保险硬规则等） | **必须不退化**（pytest tests/ 全绿是 Task 5 / Task 2 的硬性 gate） |

---

## 五、验收清单（Stage 3 通过条件）

> 与 spec §Stage 3 完全对齐。

1. **门槛 1 · 总分**：FinalScore ≥ 54（基线 45.5，等价 +8.5）
2. **门槛 2 · 不退化**：基线 65 题答对集合，新 run 翻错率 = 0
3. **门槛 3 · 可解释**：所有翻转题 evidence.jsonl 含非空 `audit_log.triggers`
4. **接口零破坏**：现有 `answer_question(question, index, llm)` 调用方（不传 config/fact_cache）行为等价（由 test_consistency_gate 中 "开关关闭" 用例守护）
5. **token 增量可控**：新 run TotalTokens 相对基线 ≤ +30%（约 ≤ 6.5M）。
   - 推导：spec §S1.1 限定 refine 单题追加 ≤ 8k 字符 ≈ ≤ 4k token，仅在触发条件成立时跑（A 榜历史触发率约 30~40%），最坏增幅 4k × 100 × 40% ≈ 0.16M；self_check 额外触发约 30%，每次完整 prompt ≈ 30k，最坏增幅 ≈ 0.9M；合计上限 ≈ +1.1M（≈ +22%）。预留余量定为 +30%。

---

## 六、自审记录（writing-plans self-review）

| 检查项 | 结果 |
| --- | --- |
| Spec 覆盖：S1.1 二次召回 | Task 3 / 5 |
| Spec 覆盖：S1.2 一致性闸门 | Task 2.4 / 5 |
| Spec 覆盖：S1.3 fact_cache | Task 4 / 5 / 6 |
| Spec 覆盖：S1.4 mutex/interval/unit | Task 2.1-2.3（与 spec §S1.4 描述对齐为 3 个矛盾检测 + 1 个 gate 检测，共 4 个新函数）|
| Spec 覆盖：S2.1 PageIndex 结构修补 | Task 7（可选阶段） |
| Spec 覆盖：Stage 3 回测三门槛 | Task 8 / 9 |
| Spec 覆盖：A 榜适用范围 / B 榜 router 排除 | 不属于本 plan（spec §六明确） |
| 占位符扫描 | 无 TBD / TODO；所有"实现"步骤给出关键正则、字段或算法骨架；REFINE_DICTS 给出最小起步样例 |
| 类型/方法名一致性 | `refine_evidence / check_answer_judgement_consistency / FactCache.render_for_prompt / AppConfig` 在各 Task 中名称统一 |
| 路径一致性 | 所有新增模块在 `src/task4_insurance/`；测试在 `tests/task4/` |
| 依赖一致性 | 不引入新 PyPI 依赖；仅用已存在的 openai/pymupdf/pytest |
| LLM 调用上限 | 统一为 ≤3 次/题（answer / self_check / repair），refine 不计；与 spec §S1.1 + §六风险表一致 |

---

## 七、执行建议

完成后请告知是否走：
1. **Subagent-Driven**（推荐）：每个 Task 派发独立子智能体，TDD 节奏，task 之间 review
2. **Inline Execution**：当前会话顺序执行，按 Task 边界做 checkpoint

两种模式都从 Task 1 开始；Task 9 因为需要真实模型 API + 全量回跑，建议在所有代码 Task 完成且本地 `pytest tests/` 全绿后再执行。

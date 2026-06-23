# Task4 Multidomain A-List Design

## Summary

本设计目标是把当前已在 A 榜 `insurance_questions` 和 `financial_reports_questions` 跑通的 PageIndex 问答链路，系统化扩展到 A 榜另外三类问题：

- `financial_contracts_questions`
- `regulatory_questions`
- `research_questions`

采用推荐版路线：新增多格式文档解析、三类领域检索 profile、三类领域 prompt，以及非保险领域共用的通用状态审计。第一阶段目标不是直接冲最终准确率，而是让三类 A 榜稳定完整运行，并产出可分析的 `answer.csv`、`evidence.jsonl`、`usage.jsonl` 和 `errors.jsonl`。之后再按错题追加领域规则和关键词。

## Current State

当前实现集中在 `src/task4_insurance`，虽然包名仍为 insurance，但已有领域化雏形：

- `domains.py` 注册 `insurance` 与 `financial_reports` 两个领域。
- `config.py` 通过 `AppConfig.default(domain=...)` 派生题目、原始文档、PageIndex workspace、manifest 和 runs 路径。
- `pageindex_adapter.py` 使用 PyMuPDF 抽取 PDF，每页构造一个轻量 PageIndex 节点。
- `retrieval.py` 按 `question.domain` 选择检索 profile，结合树节点打分、BM25 和规则加权选证据页。
- `agent.py` 按领域选择 system prompt，并要求模型输出结构化 `option_judgements`。
- `rules.py` 对保险走硬规则，对财报走无领域硬规则的状态归一化。

三类未覆盖问题的主要阻塞点：

- `domains.py` 只支持两个 domain，CLI 的 `--domain` 也因此只接受两类。
- `pageindex_adapter.py` 仍是 PDF-only；监管材料同时存在 `txt`、`html`、`attachments/pdf`。
- `retrieval.py` 只有保险和财报 profile，合同、监管、研报会报 unsupported domain。
- `agent.py` 只有保险和财报 prompt，`rules.py` 对未知 domain 直接抛错。
- 测试中部分断言写死了只支持 `insurance` 和 `financial_reports`，需要同步升级。
- PageIndex 本地 `get_page_content()` 只有 `type == "pdf"` 时会读取缓存的 `pages`。因此 TXT/HTML 不能简单以 `type="txt"` 或 `type="html"` 存入 PageIndex，否则现有读取路径会走 Markdown `line_num/text` 逻辑并取不到内容。
- `raw/regulatory` 当前包含大量非 A 榜引用文件：`html` 数百个、`attachments` 一百多个、`txt` 6 个。A 榜监管题实际只引用 15 个 doc_id，不能让 `prepare-index` 默认扫完整监管 raw 目录。

## Goals

1. 三类新增 A 榜 domain 均可通过同一 CLI 跑通 `prepare-index`、`inspect-question` 和 `run-a`。
2. 支持 PDF、TXT、HTML 三类文档源，并在 manifest 中记录来源类型。
3. 每个新增领域都有独立的检索 profile、summary keywords、prompt 和运行产物目录。
4. 非保险领域使用通用状态审计，避免保险硬规则污染合同、监管、研报判断。
5. 保持现有 `insurance`、`financial_reports` 行为兼容，不降低已跑通链路的可复现性。
6. 产出的 evidence 可用于后续错题分析：每题记录召回页、召回原因、模型判断、最终状态和 token 用量。
7. 正式评测运行必须支持切换到赛题要求的 Qwen 系列模型；当前 `ark-code-latest` 只能作为开发调试默认值或兼容配置。
8. 完整 A 榜 100 题总 token 应以 5,000,000 预算为硬约束，三类新增领域设计不应明显放大当前财报/保险单题上下文规模。

## Non-Goals

- 不重命名 `src/task4_insurance` 包。
- 不修改 `open_projects/PageIndex` 子模块源码。
- 不引入 embedding、非 Qwen reranker 或多模型投票。
- 不在本轮做复杂表格结构化数据库。
- 不处理 B 榜无 `doc_ids` 的文档定位问题。
- 不使用真实答案标签做规则反推。
- 不把非 Qwen 模型生成的语义摘要、FAQ、结论型知识库、排序结果用于正式答题。

## Architecture

总体架构保持现有流水线，新增文档源解析层和更完整的领域配置层：

```text
Question JSON
  -> AppConfig / DomainSpec
  -> DocumentResolver
  -> DocumentParser(pdf/txt/html)
  -> Lightweight PageIndex document
  -> Domain RetrievalProfile
  -> Evidence pages
  -> Domain Prompt
  -> option_judgements
  -> Domain/Generic Audit
  -> answer.csv / evidence.jsonl / usage.jsonl
```

建议新增一个边界清晰的模块：

- `src/task4_insurance/document_sources.py`

该模块负责：

- 根据 domain 和 doc_id 解析原始文件路径。
- 返回 `DocumentSource`，包含 `doc_id`、`path`、`source_type`。
- 将 PDF/TXT/HTML 统一解析为 PageIndex 可接受的 `pages` 和 `structure`。
- 对 TXT/HTML 生成“逻辑页”并以 PageIndex 兼容的 cached pages 形式存储，避免修改 `open_projects/PageIndex`。

`pageindex_adapter.py` 继续负责 PageIndex workspace、manifest、scoped 访问和索引复用，但不再自己判断每种文件格式的细节。

## Domain Registry

扩展 `DomainSpec`，保留现有字段，并允许 doc source strategy 表示混合格式：

```python
@dataclass(frozen=True)
class DomainSpec:
    name: str
    split: str
    questions_filename: str
    raw_subdir: str
    run_subdir: str
    pageindex_workspace_name: str
    pageindex_manifest_name: str
    doc_id_strategy: str
    retrieval_profile: str
    audit_profile: str
    default_per_doc_limit: int
    summary_keywords: tuple[str, ...]
```

新增领域：

```text
financial_contracts
  questions: financial_contracts_questions.json
  raw: raw/financial_contracts
  runs: task4_financial_contracts/runs
  workspace: financial_contracts_workspace
  manifest: financial_contracts_manifest.json
  doc_id_strategy: pdf_stem
  retrieval_profile: financial_contracts
  audit_profile: generic
  default_per_doc_limit: 5

regulatory
  questions: regulatory_questions.json
  raw: raw/regulatory
  runs: task4_regulatory/runs
  workspace: regulatory_workspace
  manifest: regulatory_manifest.json
  doc_id_strategy: question_referenced_mixed
  retrieval_profile: regulatory
  audit_profile: generic
  default_per_doc_limit: 5

research
  questions: research_questions.json
  raw: raw/research
  runs: task4_research/runs
  workspace: research_workspace
  manifest: research_manifest.json
  doc_id_strategy: pdf_stem
  retrieval_profile: research
  audit_profile: generic
  default_per_doc_limit: 6
```

`supported_domains()` 返回顺序建议固定为：

```python
("insurance", "financial_reports", "financial_contracts", "regulatory", "research")
```

## Document Source Resolution

### PDF Stem Domains

`financial_contracts` 和 `research` 与 `financial_reports` 类似，doc_id 来源于 PDF 文件 stem：

- `raw/financial_contracts/text01.pdf` -> `text01`
- `raw/research/pack2_text01.pdf` -> `pack2_text01`

解析规则：

- 后缀大小写不敏感。
- 同目录相同 stem 的 PDF 视为重复 doc_id，抛 `ValueError`。
- 题目 doc_id 找不到文件时，错误信息包含 domain、doc_id、raw path。

### Regulatory Mixed Domain

`regulatory` 使用 `question_referenced_mixed` 策略：当前 A 榜默认 corpus 只包含 `regulatory_questions.json` 中出现过的 doc_id，而不是扫描完整 `raw/regulatory` 目录。这样 `prepare-index` 不会误索引数百个未被 A 榜引用的 CSRC HTML 和附件文件。

`regulatory` 的单个 doc_id 解析按优先级查找：

1. `raw/regulatory/txt/{doc_id}.txt`
2. `raw/regulatory/html/{doc_id}.html`
3. `raw/regulatory/attachments/{doc_id}.pdf`

当前 A 榜监管题中包含：

- `strict_v3_*`：主要位于 `txt`。
- `csrc_0262`、`csrc_0271`、`csrc_0377`：位于 `html`。
- `csrc_0009_att1`、`csrc_0023_att1` 等：位于 `attachments` PDF。

同一 doc_id 若同时存在多个来源，使用上述优先级，并在 manifest 中记录实际 `source_type`。如果未来需要调试优先级，可在错误分析阶段单题 force re-index。

实现约束：

- `iter_domain_doc_ids(config)` 对 `question_referenced_mixed` 读取当前 split 的问题文件，提取去重后的 doc_ids，并逐一验证能解析到原始文件。
- `load_questions(config)` 继续校验每题 doc_ids 是否落在 `iter_domain_doc_ids(config)` 中。
- 如果未来要处理 B 榜无 doc_ids 场景，再新增 `raw_scan_mixed` 或全库候选检索；本设计不提前引入该范围。

## Document Parsing

### Shared Parsed Shape

所有格式最终转成同一结构：

```python
{
    "type": "pdf",
    "source_type": source_type,
    "path": str(source_path),
    "doc_name": source_path.name,
    "doc_description": "",
    "page_count": len(pages),
    "pages": [
        {"page": 1, "content": "..."}
    ],
    "structure": [
        {
            "title": "...",
            "node_id": "0000",
            "start_index": 1,
            "end_index": 1,
            "summary": "..."
        }
    ],
}
```

这里 `type` 固定为 `"pdf"` 是为了兼容现有 PageIndex 本地读取逻辑：`get_page_content()` 只有 PDF 分支会读取缓存的 `pages`。`source_type` 才表示真实来源格式，取值为 `"pdf"`、`"txt"` 或 `"html"`。如果后续选择绕过 `PageIndexClient.get_page_content()`，才可以考虑使用真实 `type`。

### PDF Parser

沿用当前 PyMuPDF 抽取逻辑：

- 每个 PDF page 对应一个 `page`。
- 保留重复页眉检测，避免长年报、研报页眉污染 title。
- summary 由前几行、领域关键词命中行、含数字/单位/比例/公式的行组成。

### TXT Parser

监管 TXT 不应按物理页处理，而应构造伪页：

- 优先按 `第X章`、`第X节`、`第X条` 切分。
- 每个伪页控制在约 1200-1800 中文字符。
- 若单条法规过长，按自然段继续切分。
- title 优先使用最近的章/条标题，例如 `第三十二条 金融机构依托第三方开展客户尽职调查`。
- summary 保留条号、义务主体、期限、禁止/强制措辞、数字金额。
- page 1 应包含文档标题、发布/修订日期和目录附近文本，防止施行日期、修订日期类问题缺证据。

### HTML Parser

HTML 解析目标是提取正文，不保留导航栏、脚本、样式和页脚。

建议实现：

- 用标准库 `html.parser` 或轻量正则先移除 `<script>`、`<style>`、注释。
- 从 meta 中提取 `ArticleTitle`、`PubDate`、`ColumnName`。
- 对正文容器优先匹配常见 class/id，如 `content`、`detail`、`TRS_Editor`。
- 如果无法定位正文容器，降级为提取 body 文本并过滤短导航行。
- 按自然段合并为 1200-1800 字伪页。
- page 1 合并 meta 标题、发布日期、栏目名称和正文开头。

HTML 生成的 page 1 应包含标题和发布日期，方便监管题判断施行/发布时间。

## Retrieval Profiles

三类新增 profile 都复用现有混合检索：树节点命中 + BM25 全文 + 规则加权 + 邻域扩展。

### Financial Contracts Profile

关键词：

```text
发行人、发行主体、发行规模、本期发行金额、债券期限、票面利率、募集资金、
主体信用评级、债项信用评级、AAA、AA+、评级展望、主承销商、牵头主承销商、
联席主承销商、簿记管理人、受托管理人、债券持有人会议、信息披露、违约责任、
偿债保障、担保、增信、募集说明书、承诺
```

同义词：

```text
发行主体 <-> 发行人
发行规模 <-> 本期发行金额 <-> 发行金额上限
主体信用评级 <-> 主体评级
债项信用评级 <-> 债券信用评级
受托管理人 <-> 债券受托管理人
主承销商 <-> 承销机构
```

实体抽取：

- 公司名：包含 `有限公司`、`集团`、`证券`、`银行`、`控股`。
- 机构名：证券公司、评级机构、会计师事务所、律师事务所。
- 金额：`亿元`、`万元`、`不超过`、`上限`。
- 期限：`年期`、`个月`。

### Regulatory Profile

关键词：

```text
施行日期、发布、修订、办法、规定、管理办法、反洗钱、客户尽职调查、
客户身份资料、交易记录保存、受益所有人、备案、核对、差异报告、
可疑交易报告、工作日、个月、年、保存、应当、不得、可以、原则上、
处罚、罚款、责令改正、警告、没收、行政处罚决定书、当事人、违法事实、
信息披露、敏感数据、终端设备、上市公司、独立董事、股东大会、特别决议
```

同义词：

```text
客户尽职调查 <-> 客户身份识别
受益所有人 <-> 受益人信息
差异报告 <-> 重大差异报告
保存 <-> 留存
施行日期 <-> 自...起施行
不得 <-> 禁止 <-> 不得为
应当 <-> 应
```

实体抽取：

- 法规标题：书名号中的内容。
- 条号：`第X条`。
- 期限：`30 个工作日`、`6 个月`、`10 年`。
- 义务主体：金融机构、法人、登记机关、反洗钱行政主管部门。

监管检索要提高否定词和期限词权重，因为错一字往往决定选项真假。

### Research Profile

关键词：

```text
市场规模、预计、预测、达到、接近、同比、复合增速、CAGR、渗透率、
出货量、销量、收入、营收、净利润、毛利率、费用率、行业、公司、
亿元、亿美元、万美元、百分点、银保渠道、ICT、光通信、芯片、RFID、
金融信创、2022、2025、2029、2030
```

同义词：

```text
复合增速 <-> CAGR <-> 年复合增长率
市场规模 <-> 市场空间
营收 <-> 收入 <-> 营业收入
同比增长 <-> 同比增速
渗透率 <-> 占比
预计 <-> 预测
```

实体抽取：

- 年份：四位年份。
- 指标：百分比、金额、市场规模、出货量、营收。
- 公司/行业：题干和选项中的专名短语。
- 单位：亿元、亿美元、万美元、万台、亿只、%。

研报题常见跨文档比较，`page_window_radius` 建议为 2。

## Model Compliance

赛题要求正式推理问答阶段只能调用 Qwen 系列模型 API，包括文档定位、段落检索、记忆压缩、证据判断、答案生成和纠错。当前项目默认模型为 `ark-code-latest`，这与正式评测要求不一致，因此设计上需要区分开发默认值和正式运行配置。

本轮实现要求：

- 文档解析阶段继续使用确定性本地解析，不引入非 Qwen 语义能力。
- 检索阶段使用字符串、正则、BM25、领域关键词和结构字段等确定性方法，不使用非 Qwen embedding 或 reranker。
- `OpenAICompatibleLLM` 保持 OpenAI-compatible 接口，但 README 和 run meta 必须明确：正式提交时通过 `--model`、`--base-url`、`--api-key-env` 或 `TASK4_MODEL`、`TASK4_BASE_URL`、`TASK4_API_KEY_ENV` 切换到 Qwen 系列服务。
- `run_meta.json` 继续记录模型、base_url 和 api_key_env，便于代码审核时证明正式运行配置。

## Prompt Strategy

### Shared JSON Contract

所有领域统一要求返回：

```json
{
  "answer": "A",
  "option_judgements": {
    "A": {
      "status": "true|false|unknown",
      "support_refs": [{"doc_id": "text01", "pages": "3"}],
      "missing_premises": [],
      "calculation": ""
    }
  },
  "evidence_refs": [{"doc_id": "text01", "pages": "3"}],
  "calculation": "",
  "confidence": "high|medium|low"
}
```

### Financial Contracts Prompt

重点约束：

- 只能依据 `payload.evidence_pages`。
- 跨文档题必须按 doc_id 分别列事实，再比较。
- 评级、发行规模、中介机构、条款名称必须逐字核对。
- 对 `高于/低于/均为/均明确` 这类比较词必须检查两份文档。
- 证据缺失时标记 `unknown`，不要用常识补全。

### Regulatory Prompt

重点约束：

- 必须核对法规名称、条文或段落、义务主体、期限、施行日期。
- `应当`、`可以`、`不得`、`原则上` 不能互换。
- 工作日、自然日、月、年不能混淆。
- 多法规题先分别抽取每部法规的事实，再判断选项。
- 对题目中的绝对化表述，如 `全部`、`原则上不得`、`至少`，必须找原文支持。

### Research Prompt

重点约束：

- 必须核对报告来源、年份、单位、币种和指标口径。
- 涉及增长率、CAGR、同比、市场规模时，`calculation` 必须列出中间数值。
- 跨行业或跨公司比较时，分别列出两个 doc_id 的事实。
- 不得把预测值当成历史值，不得把报告中的行业数据套到公司数据。

## Audit Strategy

`rules.audit_option_judgements()` 保持唯一入口。

领域行为：

- `insurance`：保留现有保险硬规则。
- `financial_reports`：继续无领域硬规则审计。
- `financial_contracts`、`regulatory`、`research`：走通用状态审计。

通用状态审计规则：

1. 对每个选项归一化 `status`，非法值视为 `unknown`。
2. 若模型缺少 `option_judgements`，沿用当前 fallback：根据模型 answer 将对应字母标为 true，其它选项为 unknown。
3. `answer_format == "multi"` 且至少一个选项为 true 时，可推荐所有 true 选项升序拼接；unknown 不自动入选。
4. `answer_format in {"mcq", "tf"}` 时，若且仅若一个选项为 true，推荐该选项。
5. `mcq/tf` 出现多个 true，设置 `needs_self_check=True`，不直接覆盖。
6. `multi` 全部 unknown 时，不推荐答案，保留模型 answer，但记录低置信风险。
7. 模型 answer 选中了 status=false 的选项，或漏掉 status=true 的选项，记录 `answer_status_conflict`；如果冲突无法由推荐答案唯一消解，则触发 self-check。
8. `support_refs` 或 `evidence_refs` 出现题目外 doc_id，记录 issue，并触发 self-check；self-check 后仍越界的引用应从最终 evidence 输出中剔除。

通用审计不做领域事实判断，只处理格式、状态一致性和证据引用边界。

## Data Flow

### Prepare Index

```text
AppConfig.default(domain)
  -> get_domain_spec(domain)
  -> iter_domain_doc_ids(config)
  -> resolve_document_source(config, doc_id)
  -> parse_document(source, summary_keywords, parser_version)
  -> PageIndex workspace
  -> manifest
```

Manifest 增加字段：

```json
{
  "domain": "regulatory",
  "documents": {
    "csrc_0271": {
      "source_path": ".../raw/regulatory/html/csrc_0271.html",
      "source_type": "html",
      "parser_version": "logical-pages-v1",
      "pageindex_doc_id": "uuid",
      "indexed_at": 1780000000.0
    }
  }
}
```

复用条件：

- `force == False`
- `pageindex_doc_id` 存在于 workspace
- `source_path` 完全一致
- `source_type` 完全一致
- `parser_version` 完全一致

`parser_version` 必须在 TXT/HTML 切分、正文抽取、summary 规则发生变化时递增，避免复用旧的伪页结构导致错题分析失真。

### Answer Question

```text
load_questions(config)
  -> PageIndexAdapter.prepare_index(doc_ids=question docs)
  -> adapter.scoped(question.doc_ids)
  -> retrieve_evidence(question, scoped_index)
  -> llm.complete_json("answer")
  -> audit_option_judgements()
  -> optional self_check / repair_answer
  -> AuditWriter
```

## Error Handling

- 领域未知：`ValueError`，列出支持的 domain。
- doc_id 不存在：`ValueError`，包含 domain、doc_id、raw path。
- TXT/HTML/PDF 解析为空：抛 `ValueError` 并中止该文档索引，避免生成空证据；`run-a` 中由现有 `AuditWriter.record_error()` 记录到 `errors.jsonl`。
- manifest domain 不一致：继续沿用当前严格拒绝策略。
- manifest 中缺少 `source_type` 或 `parser_version` 的旧条目可以继续服务 insurance/financial_reports；新增三类 domain 必须重建索引。
- 题目 doc_ids 超出当前 domain corpus：`load_questions()` 抛错。
- LLM 返回非法 JSON：沿用当前 `_extract_json_object()` 和 `repair_answer`。

## Testing Strategy

### Unit Tests

更新 `tests/test_domains.py`：

- `supported_domains()` 返回五类。
- `financial_contracts` 可发现 `text01` 等 PDF stem。
- `research` 可发现 `pack2_text01` 等 PDF stem。
- `regulatory` 默认 corpus 来自 A 榜题目引用，可发现并仅发现 A 榜用到的 15 个 doc_id。
- `resolve_document_source()` 正确返回 txt/html/pdf 三类 source。

新增 `tests/test_document_sources.py`：

- PDF parser 输出非空 pages 和 structure。
- TXT parser 能从 `strict_v3_017_中华人民共和国反洗钱法.txt` 抽出包含 `第一条`、`第二十八条` 的伪页。
- HTML parser 能从 `csrc_0271.html` 抽出标题和正文，不包含大量导航脚本。
- Regulatory attachment PDF 能解析出 pages。
- TXT/HTML 解析结果以 PageIndex 兼容形态存储：`type == "pdf"`、`source_type in {"txt", "html"}`、`pages` 非空。
- 通过 `PageIndexAdapter.get_pages(doc_id, "1")` 能取回 TXT/HTML 逻辑页内容。

更新 `tests/test_config_and_questions.py`：

- 三类新增 question loader 各返回 20 题。
- 每题 doc_ids 都能 resolve 到 DocumentSource。

更新 `tests/test_agent.py`：

- `_system_prompt("answer", "financial_contracts")` 包含 `发行人`、`评级`。
- `_system_prompt("answer", "regulatory")` 包含 `应当`、`不得`、`施行日期`。
- `_system_prompt("answer", "research")` 包含 `年份`、`单位`、`复合增速`。

更新 `tests/test_task4_insurance_retrieval_and_rules.py`：

- 合同检索能用 `主体信用评级` 命中评级页。
- 监管检索能用 `30 个工作日` 命中差异报告相关页。
- 研报检索能用 `CAGR/复合增速` 命中对应页。
- 通用审计能从 option statuses 推导 multi answer。
- 通用审计发现题外 doc_id 引用时触发 self-check。
- 通用审计发现 `mcq/tf` 多个 true 时触发 self-check，不直接覆盖答案。

### Smoke Tests

```bash
uv run python -m task4_insurance.cli --domain financial_contracts inspect-question fc_a_001 --run-id fc_smoke_001
uv run python -m task4_insurance.cli --domain regulatory inspect-question reg_a_001 --run-id reg_smoke_001
uv run python -m task4_insurance.cli --domain research inspect-question res_a_001 --run-id res_smoke_001
```

### Batch Tests

```bash
uv run python -m task4_insurance.cli --domain financial_contracts run-a --limit 3 --run-id fc_smoke_3
uv run python -m task4_insurance.cli --domain regulatory run-a --limit 3 --run-id reg_smoke_3
uv run python -m task4_insurance.cli --domain research run-a --limit 3 --run-id res_smoke_3
```

### Full A-List Runs

```bash
uv run python -m task4_insurance.cli --domain financial_contracts run-a --run-id financial_contracts_a_full
uv run python -m task4_insurance.cli --domain regulatory run-a --run-id regulatory_a_full
uv run python -m task4_insurance.cli --domain research run-a --run-id research_a_full
```

## Acceptance Criteria

最低验收：

- `uv run pytest` 通过。
- 三类新增 domain 各自 `inspect-question` 至少 1 题成功。
- 三类新增 domain 各自 `run-a --limit 3` 成功。
- `answer.csv` 只包含合法答案格式。
- `evidence.jsonl` 中没有题外 doc_id。
- smoke run 的 `run_meta.json` 正确记录 domain、model、base_url、raw_doc_dir、pageindex_manifest_path。

完整验收：

- 三类新增 domain 共 60 道 A 榜题完整跑完。
- 每类抽样 5 题人工检查证据页，关键事实命中率不低于 4/5。
- `regulatory` 至少覆盖 txt、html、attachments/pdf 三类来源。
- 现有 `insurance` 与 `financial_reports` 单元测试和 smoke 路径不回归。
- 每题平均 prompt token 有记录，可用于下一轮压缩优化。
- 正式提交前能用 Qwen 系列配置完整跑 A 榜 100 题，`answer.csv` 的 `summary.total_tokens` 不超过 5,000,000。
- 若三类新增领域任一完整 run 平均单题 token 超过 60,000，应先缩小 evidence pages 或优化伪页切分，再进入提分迭代。

## Rollout Plan

### Phase 1: Infrastructure

- 新增 `document_sources.py`。
- 扩展 `DomainSpec` 注册三类 domain。
- 将 `domain_pdf_path()` 调用替换为通用 `resolve_document_source()`。
- 将 `_index_pdf()` 改为 `_index_document()`。
- 为解析结果写入 `source_type` 和 `parser_version`，并保证 TXT/HTML 以 PageIndex cached pages 可读取的形式存储。
- 完成路径解析和 parser 单元测试。

### Phase 2: Retrieval and Prompt

- 新增三类 `RetrievalProfile`。
- 泛化实体抽取逻辑，减少保险专属命名。
- 新增三类 prompt builder。
- 将 `rules.py` 改为通用审计兜底。
- 完成 prompt、retrieval、audit 单元测试。

### Phase 3: Runs and Analysis

- 三类各跑 `inspect-question`。
- 三类各跑 `run-a --limit 3`。
- 三类完整 `run-a`。
- 汇总 evidence 和错误，生成下一轮按领域提分清单。
- 使用正式 Qwen 配置跑完整 A 榜前，先检查三类新增领域 token 分布，避免超过 5,000,000 总预算。

## Risks and Mitigations

- 风险：HTML 正文抽取失败，带入大量导航噪声。
  - 缓解：为 CSRC 页面写最小正文提取规则，并增加 HTML parser fixture 测试。

- 风险：监管 TXT 伪页切分过碎，证据跨页丢失。
  - 缓解：伪页按条文连续合并，检索时默认邻域扩展。

- 风险：研报 PDF 图表文字抽取质量不稳定。
  - 缓解：先使用 PyMuPDF 文本；错题阶段再考虑专门表格/图表 OCR，不作为本轮依赖。

- 风险：通用审计过度覆盖模型答案。
  - 缓解：只在 status 与 answer 明显一致时推荐答案；多 true 的 mcq/tf 只触发 self-check。

- 风险：新增三类影响保险/财报。
  - 缓解：保持旧 domain spec 不变；新增测试覆盖默认 `insurance` 行为和 `financial_reports` 现有路径。

## Implementation Decisions

- 保留 `domain_pdf_path()` 作为兼容 wrapper，仅服务现有测试和 PDF-only 领域；新增代码必须使用 `resolve_document_source()`。
- 第一轮不引入 BeautifulSoup 等新依赖，HTML parser 使用标准库和本数据集中 CSRC 页面结构规则。
- 监管混合来源优先级固定为 `txt > html > pdf`。
- TXT/HTML 解析结果在 PageIndex 文档中使用 `type == "pdf"` 和 cached `pages`，真实来源写入 `source_type`；这是当前不改 PageIndex 子模块的兼容决策。
- `regulatory` 默认索引范围为当前 A 榜问题文件中引用的 doc_ids，不扫描完整 raw 目录。
- 正式评测模型配置不写死在代码里，通过 CLI 参数或环境变量注入 Qwen 系列模型与服务地址。

## Review Checklist

- 没有改变正式推理阶段的模型限制。
- 正式运行可通过配置切换到 Qwen 系列模型，且 run meta 留痕。
- 新增能力按 domain 隔离，不共享错误 manifest。
- 所有新增 domain 都有 questions、raw、runs、workspace、manifest。
- 三类不同文档格式都能转成统一 PageIndex 结构，并能通过现有 `get_pages()` 取回内容。
- manifest 记录 `source_type` 和 `parser_version`，解析规则变化时不会误复用旧索引。
- 通用审计只做格式和一致性，不冒充领域知识判断。
- 验收命令覆盖单元测试、smoke、小批量和完整 A 榜运行。

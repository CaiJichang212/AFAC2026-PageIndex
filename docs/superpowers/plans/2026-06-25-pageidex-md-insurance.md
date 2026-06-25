# Pageidex-MD Insurance 结构化索引数据集 实施计划

> **For agentic workers:** REQUIRED SUB-SKILL:superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新建独立脚本，把 `data/public_dataset_upload/md/insurance` 下 16 篇保险条款 Markdown 转换为 PageIndex 风格的结构化索引树 JSON，输出到 `data/processed_data/pageidex-md`。

**Architecture:** 单文件脚本 `scripts/build_pageidex_md_insurance.py`，纯规则、无 LLM。流程：加载赛题关键词 → 行保留式预处理 → 识别原生 `#` 标题与保险条款标题（数字编号/中文条款/附表/表格行）→ 栈式建树 + DFS 稳定 node_id → 规则摘要与文档描述 → 写 structure.json + manifest + stats。针对保险数据做四项适配：目录区降权、不跨附加险去重、多文档合订（8.md 附录/6.md 重复主标题）、空结构回退。

**Tech Stack:** Python 3.11+、标准库 `re`/`json`/`argparse`/`pathlib`；测试 `pytest`（已在 dev 依赖中）。

**关联文档:** 设计规格 [docs/superpowers/specs/2026-06-25-pageidex-md-insurance-design.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/superpowers/specs/2026-06-25-pageidex-md-insurance-design.md)

---

## 文件结构

| 文件 | 职责 | 新增/修改 |
|------|------|-----------|
| `scripts/build_pageidex_md_insurance.py` | 全部转换逻辑 + CLI 入口 | 新增 |
| `tests/task4/conftest.py` | 把 `scripts/` 注入 `sys.path` 供测试导入 | 新增 |
| `tests/task4/test_build_pageidex_md_insurance.py` | 单元测试 + 端到端验收测试 | 新增 |
| `data/processed_data/pageidex-md/` | 产物目录（运行时生成） | 运行时生成 |

> 不修改 `src/task4_insurance/`、`pyproject.toml`、`open_projects/PageIndex/`。

## 接口契约

下列签名是强约束，实现须精确匹配；具体实现体进入代码仓库，不在本计划中展开。

```python
# scripts/build_pageidex_md_insurance.py

# 1. 关键词
def load_question_keywords(questions_path: Path) -> set[str]: ...
# 返回固定词表 ∪ 赛题文本中提取的保险术语；固定词表见设计 §1。

# 2. 预处理（行保留式）
def preprocess_markdown(text: str) -> list[str]: ...
# 输入全文，返回与 text.split('\n') 等长的行列表；只做行内替换不删行。
# 不变式：len(result) == text.count('\n') + 1。

# 3. 标题识别
class Heading:  # dataclass
    title: str
    line_num: int   # 1-based，对齐源文件
    level: int      # 1..5
    source: str     # "atx" | "clause_num" | "clause_cn" | "appendix" | "table"

def extract_insurance_headings(lines: list[str]) -> list[Heading]: ...
# 识别顺序：代码块跳过 → ATX `#` → 数字条款 → 中文条款 → 附表 → 表格行。
# 目录区（"条款目录"/"阅读指引"段内）行不产出节点。
# 表格行仅当单元格数 ≤3 且标题命中关键条款名时产出节点。

# 4. 文本切分与建树
def extract_node_text(nodes: list[Heading], lines: list[str]) -> list[dict]: ...
# 每节点 text = lines[start:next_start] 的 join；末节点到尾。

def build_tree(nodes: list[dict]) -> list[dict]: ...
# 栈式建树；level 推断见设计 §4。
# 多文档合订：第二个不同 `#` 一级标题 → 新增 level1 节点"附：<标题>"；
# 同名重复 `#` 一级标题 → 不新建根，并入既有根。
# 空结构回退：0 节点 → 单根 {title=文件名, level=1, text=全文}。

def write_node_ids(structure: list[dict]) -> None: ...
# DFS 先序，node_id = str(i).zfill(4)，从 "0000" 起，原地改写。

# 5. 摘要与描述
def summarize_node(node: dict, keywords: set[str]) -> None: ...
# 叶子写 summary（≤300 字符）；非叶子写 prefix_summary（≤400 字符）。

def build_doc_description(doc_name: str, structure: list[dict], keywords: set[str], has_appendix: bool) -> str: ...
# 格式见设计 §6；含附录时追加"（含附录：<附录名>）"；总长 ≤120 字符。

# 6. 转换
def convert_one(md_path: Path, keywords: set[str], output_dir: Path) -> dict: ...
# 返回 manifest 条目：{doc_id, input_path, output_path, line_count,
#                       node_count, root_title, has_appendix}

def convert_all(input_dir: Path, questions_path: Path, output_dir: Path) -> None: ...
# 写 16 个 *_structure.json + _manifest.json + _stats.json。

def main(argv: list[str] | None = None) -> int: ...
# argparse: --input-dir / --questions / --output-dir
```

## 输出 JSON Schema（强约束）

单篇 `<doc_id>_structure.json`：

```json
{
  "doc_name": "1",
  "line_count": 520,
  "doc_description": "...",
  "structure": [
    {"title": "...", "node_id": "0000", "line_num": 61,
     "prefix_summary": "...", "text": "...",
     "nodes": [
       {"title": "1.1.6 身故保险金", "node_id": "0005", "line_num": 97,
        "summary": "...", "text": "..."}
     ]}
  ]
}
```

- 叶子节点有 `summary`、无 `nodes`；非叶子有 `prefix_summary`、有 `nodes`。
- `node_id` 全局 DFS 先序连续，从 `0000` 起。
- `line_num` 对齐源 Markdown 原始行号。

`_manifest.json`：`{"documents": [convert_one 返回的条目列表]}`。  
`_stats.json`：`{"keyword_coverage": {kw: {"docs": [...], "node_count": N}}, "uncovered": [...]}`。

## 层级推断规则（强约束，建树时必须遵循）

层级在 `extract_insurance_headings` 单遍扫描时一次性确定，`build_tree` 不再修改 level：

- 首个 `#` 一级 / 产品名行 → level 1。
- `##` 大章节、附加险名、附表名 → level 2。
- `1.` / `2.` / `第N条` → level 3。
- `1.1` / `2.4`（编号深度 2）→ level 4。
- `2.4.2` / `2.4.1.3`（编号深度 ≥3）→ level 5。
- 无 `#` 的关键条款名行（“责任免除”“释义”等，`source="keyword"`）→ level = 上一个已识别标题的 level + 1；若无前导标题则 level 3。
- 表格行标题：若 `<td>` 内含条款编号，按上述编号深度规则定 level；否则 level = 上一个已识别标题的 level + 1。
- `#` 与编号同时存在：以 `#` 数量为 level；编号仅用于在同 `#` 层级内排序。
- `build_tree` 只按 level 做栈式挂载，不重算 level。

---

## Task 1: 测试脚手架与关键词加载

**Files:**
- Create: `tests/task4/conftest.py`
- Create: `scripts/build_pageidex_md_insurance.py`
- Create: `tests/task4/test_build_pageidex_md_insurance.py`

- [ ] **Step 1: 创建 conftest 注入 scripts 路径**

`tests/task4/conftest.py`：

```python
import sys
from pathlib import Path

_SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
if str(_SCRIPTS) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS))
```

- [ ] **Step 2: 写失败测试**

`tests/task4/test_build_pageidex_md_insurance.py` 新增：

```python
from pathlib import Path
from build_pageidex_md_insurance import load_question_keywords

def test_load_question_keywords_contains_fixed_terms(tmp_path):
    q = tmp_path / "q.json"
    q.write_text('[{"question":"身故保险金","options":{"A":"免赔额"}}]', encoding="utf-8")
    kws = load_question_keywords(q)
    assert "身故保险金" in kws
    assert "免赔额" in kws
    # 固定词表项
    assert "等待期" in kws and "保单贷款" in kws and "退保" in kws
```

- [ ] **Step 3: 运行测试确认失败**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -v`  
Expected: FAIL（`ModuleNotFoundError: build_pageidex_md_insurance`）

- [ ] **Step 4: 实现 `load_question_keywords` + 模块骨架**

在 `scripts/build_pageidex_md_insurance.py` 创建模块，定义固定关键词集合（设计 §1 全部 21 项），实现 `load_question_keywords`：读 JSON，把每条 question + options 文本按固定词表过滤命中项，返回 `固定词表 ∪ 命中项`。同时写入模块 docstring 与后续函数占位（`pass` 即可，本任务只实现 keywords）。

- [ ] **Step 5: 运行测试确认通过**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -v`  
Expected: PASS

- [ ] **Step 6: 提交**

```bash
git add tests/task4/conftest.py tests/task4/test_build_pageidex_md_insurance.py scripts/build_pageidex_md_insurance.py
git commit -m "feat(pageidex-md): add module skeleton and question keyword loader"
```

---

## Task 2: 行保留式预处理

**Files:**
- Modify: `scripts/build_pageidex_md_insurance.py`
- Modify: `tests/task4/test_build_pageidex_md_insurance.py`

- [ ] **Step 1: 写失败测试**

追加测试，重点校验**行数不变**不变式与具体清洗：

```python
from build_pageidex_md_insurance import preprocess_markdown

def test_preprocess_preserves_line_count_and_cleans():
    src = "# 标题\n![img](x.png) 正文\n行 <sup>1</sup> 内容\n```\n# 伪标题\n```\n"
    out = preprocess_markdown(src)
    assert len(out) == len(src.split("\n"))          # 不变式
    assert all(not line.startswith("![") for line in out)  # 图片行置空
    assert "<sup>" not in "".join(out)               # sup 去标签留文
    # 代码块内的 # 伪标题保留原样（不清洗成标题），仅作文本
    assert any("伪标题" in l for l in out)

def test_preprocess_keeps_line_numbers_aligned():
    src = "a\nb\nc\n"
    out = preprocess_markdown(src)
    assert out[2] == "c"   # 第 3 行仍是 c
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py::test_preprocess_preserves_line_count_and_cleans -v`  
Expected: FAIL

- [ ] **Step 3: 实现 `preprocess_markdown`**

逐行处理：`re.sub(r'!\[[^\]]*\]\([^)]*\)', '', line)` 去图片；`<sup>`/`<sub>` 去标签留文本；规整空白；**不调用 split/join 改变行数**，返回 `list[str]`，长度与 `text.split('\n')` 相同。代码块状态仅用于说明，不在此处改行。

- [ ] **Step 4: 运行确认通过**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -v`  
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add scripts/build_pageidex_md_insurance.py tests/task4/test_build_pageidex_md_insurance.py
git commit -m "feat(pageidex-md): line-preserving markdown preprocessing"
```

---

## Task 3: 标题识别与层级推断

**Files:**
- Modify: `scripts/build_pageidex_md_insurance.py`
- Modify: `tests/task4/test_build_pageidex_md_insurance.py`

- [ ] **Step 1: 写失败测试**

```python
from build_pageidex_md_insurance import extract_insurance_headings, Heading

def test_headings_atx_and_clause_num_and_cn():
    lines = [
        "# 平安智盈金生养老保险条款",   # 1 ATX level1
        "## 1.1 保险责任",               # 2 ATX level2
        "1.1.6 身故保险金",              # 3 clause_num level5 (深度3)
        "第二条 责任免除",               # 4 clause_cn level3
        "附表 1：计划表",                # 5 appendix level2
    ]
    hs = extract_insurance_headings(lines)
    levels = [(h.title, h.level, h.source) for h in hs]
    assert levels[0][1] == 1 and levels[0][2] == "atx"
    assert levels[1][1] == 2 and levels[1][2] == "atx"
    assert levels[2][1] == 5 and levels[2][2] == "clause_num"
    assert levels[3][1] == 3 and levels[3][2] == "clause_cn"
    assert levels[4][1] == 2 and levels[4][2] == "appendix"
    assert all(h.line_num == idx + 1 for idx, h in enumerate(hs))

def test_headings_bare_keyword_uses_prev_level_plus_one():
    lines = [
        "# 产品条款",        # level1
        "责任免除",          # bare keyword, level = 1+1 = 2
        "释义",              # bare keyword, level = 2+1 = 3
    ]
    hs = extract_insurance_headings(lines)
    assert hs[1].source == "keyword" and hs[1].level == 2
    assert hs[2].source == "keyword" and hs[2].level == 3

def test_headings_skip_code_block_and_directory_with_spaces():
    # 真实 5.md 目录标题带空格："阅 读 指 引"
    lines = [
        "## 阅 读 指 引",     # 目录区起点（标题自身不产出节点）
        "1.1 保险责任",       # 目录内，不产出
        "# 正文标题",        # 目录区结束（产出）
        "1.1 保险责任",       # 正文，产出
        "```",
        "## 伪标题",          # 代码块内，不产出
        "```",
    ]
    hs = extract_insurance_headings(lines)
    titles = [h.title for h in hs]
    assert titles == ["正文标题", "1.1 保险责任"]
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k headings -v`  
Expected: FAIL

- [ ] **Step 3: 实现 `Heading` 与 `extract_insurance_headings`**

- 定义 `@dataclass Heading`（字段见契约）。
- 单遍扫描：维护 `in_code_block`；维护 `in_directory`。目录检测正则须先做空白归一化（去掉所有空白后再匹配 `条款目录`/`阅读指引`）；进入目录区后，**目录标题行自身不产出节点**，遇到首个正文 `#` 一级标题退出目录区。
- 识别顺序：ATX `^#{1,6}\s+(.+)$`；数字条款 `^(\d+(?:\.\d+)+)\s*(.*)$`（level = 深度+2，封顶 5）；中文条款 `^第[一二三四五六七八九十百]+条\s*(.*)$`（level 3）；附表 `^附表\s*\d*`（level 2）；裸关键词行（行去掉空白后整体等于关键条款名，如 `责任免除`/`释义`）→ `source="keyword"`，level = 上一个已识别标题 level + 1（无前导则 3）。
- 表格行 `<td>编号</td><td>标题</td>`：仅当单元格数 ≤3 且标题命中关键条款名时产出；含编号则按编号深度定 level，否则 level = 上一标题 level + 1。
- 目录区内不产出任何节点，但仍跟踪 `#` 一级标题以退出目录区。

- [ ] **Step 4: 运行确认通过**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k headings -v`  
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add scripts/build_pageidex_md_insurance.py tests/task4/test_build_pageidex_md_insurance.py
git commit -m "feat(pageidex-md): insurance heading extraction with level inference"
```

---

## Task 4: 文本切分、栈式建树、node_id 与多文档/空回退

**Files:**
- Modify: `scripts/build_pageidex_md_insurance.py`
- Modify: `tests/task4/test_build_pageidex_md_insurance.py`

- [ ] **Step 1: 写失败测试**

```python
from build_pageidex_md_insurance import Heading, extract_node_text, build_tree, write_node_ids

def _nodes(lines):
    return extract_insurance_headings(lines)

def test_build_tree_and_node_ids_dfs_from_zero():
    lines = ["# 根", "## 1.1 保险责任", "正文A", "1.1.6 身故保险金", "正文B"]
    hs = _nodes(lines)
    flat = extract_node_text(hs, lines)
    tree = build_tree(flat)
    write_node_ids(tree)
    assert tree[0]["node_id"] == "0000"
    assert tree[0]["nodes"][0]["node_id"] == "0001"
    assert tree[0]["nodes"][0]["nodes"][0]["node_id"] == "0002"
    # 叶子无 nodes 键
    leaf = tree[0]["nodes"][0]["nodes"][0]
    assert "nodes" not in leaf
    assert "身故保险金" in leaf["text"]

def test_build_tree_duplicate_root_merged():
    # 模拟 6.md：同名 # 一级标题出现两次
    lines = ["# 太保团体百万医疗条款", "正文X", "# 太保团体百万医疗条款", "正文Y"]
    tree = build_tree(extract_node_text(_nodes(lines), lines))
    assert len(tree) == 1                       # 合并为单根
    combined = tree[0]["text"] + "".join(n["text"] for n in tree[0].get("nodes", []))
    assert "正文X" in combined and "正文Y" in combined  # 后续内容并入根

def test_build_tree_appendix_as_level1():
    # 模拟 8.md：第二个不同 # 一级标题 → 附录 level1 节点
    lines = ["# 营运交通意外险条款", "正文主", "# 人身保险伤残评定代码", "附录正文"]
    tree = build_tree(extract_node_text(_nodes(lines), lines))
    roots = [n for n in tree]
    assert len(roots) == 2
    assert roots[1]["title"].startswith("附：")

def test_build_tree_empty_fallback():
    lines = ["无任何标题的纯文本行"]
    tree = build_tree(extract_node_text(_nodes(lines), lines))
    assert len(tree) == 1
    assert tree[0]["node_id"] == "0000"
    assert "纯文本" in tree[0]["text"]
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k build_tree -v`  
Expected: FAIL

- [ ] **Step 3: 实现 `extract_node_text` / `build_tree` / `write_node_ids`**

- `extract_node_text`：按 `line_num` 区间切 `lines`，每节点附 `text`（区间为 `[本节点 line_num-1, 下一节点 line_num-1)`，末节点到尾）。
- `build_tree`：栈式，弹出 `level >= current`。重复根合并语义：遇到与现有根**同名**的 `#` 一级标题时，不新建根，**该重复标题行从 text 中剔除**（不计入任何节点 text），其后续至下一标题的内容并入既有根的 `text`（而非 nodes）。第二个**不同** `#` 一级标题创建 `level=1` 且 `title="附：<原标题>"` 的根节点。空列表回退单根 `{title=文件名, level=1, text=全文}`。
- `write_node_ids`：DFS 先序计数器从 0 起，`str(i).zfill(4)`，原地写入；递归后移除空 `nodes`。

- [ ] **Step 4: 运行确认通过**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k build_tree -v`  
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add scripts/build_pageidex_md_insurance.py tests/task4/test_build_pageidex_md_insurance.py
git commit -m "feat(pageidex-md): tree building, node ids, multi-doc and empty fallback"
```

---

## Task 5: 规则摘要与文档描述

**Files:**
- Modify: `scripts/build_pageidex_md_insurance.py`
- Modify: `tests/task4/test_build_pageidex_md_insurance.py`

- [ ] **Step 1: 写失败测试**

```python
from build_pageidex_md_insurance import summarize_node, build_doc_description

def test_summarize_leaf_under_300_chars_and_has_keywords():
    node = {"title": "1.1.6 身故保险金",
            "text": "若被保险人身故，我们按保单账户价值给付身故保险金。" * 20}
    summarize_node(node, {"身故保险金", "保单账户价值"})
    assert "身故保险金" in node["summary"]
    assert len(node["summary"]) <= 300
    assert "summary" in node and "nodes" not in node

def test_summarize_nonleaf_writes_prefix_summary():
    node = {"title": "1.1 保险责任", "text": "本节规定保险责任范围。",
            "nodes": [{"title": "1.1.6 身故保险金"}, {"title": "1.1.7 失能护理"}]}
    summarize_node(node, {"保险责任"})
    assert "prefix_summary" in node
    assert "身故保险金" in node["prefix_summary"]   # 子标题概览

def test_doc_description_format_and_appendix():
    structure = [{"title": "平安e生保条款", "text": "免赔额 等待期", "nodes": []}]
    desc = build_doc_description("5", structure, {"免赔额", "等待期"}, has_appendix=False)
    assert desc.startswith("平安e生保条款")
    assert "免赔额" in desc and "等待期" in desc
    assert len(desc) <= 120
    desc2 = build_doc_description("8", structure, {"免赔额"}, has_appendix=True)
    assert "含附录" in desc2
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k summarize -v`  
Expected: FAIL

- [ ] **Step 3: 实现 `summarize_node` / `build_doc_description`**

- 叶子：取命中关键词的句子（按句号/换行分句，保留含关键词、公式、比例、免责词的句），拼接截断 ≤300 字符追加 `…`；写入 `summary`，删除 `nodes`（若空）。
- 非叶子：`prefix_summary` = 前导文本(≤200) + 前 5 个子节点标题 + 命中关键词集合，≤400 字符。
- `build_doc_description`：首个一级标题作产品名；收集命中责任名去重取前 6；`<产品名>，包含<责任>…等内容。`；附录追加 `（含附录：<名>）`；总长 ≤120。

- [ ] **Step 4: 运行确认通过**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k summarize -v`  
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add scripts/build_pageidex_md_insurance.py tests/task4/test_build_pageidex_md_insurance.py
git commit -m "feat(pageidex-md): rule-based summaries and doc description"
```

---

## Task 6: 单篇/批量转换、manifest/stats、CLI

**Files:**
- Modify: `scripts/build_pageidex_md_insurance.py`
- Modify: `tests/task4/test_build_pageidex_md_insurance.py`

- [ ] **Step 1: 写失败测试**

```python
import json
from build_pageidex_md_insurance import convert_one, convert_all

def test_convert_one_writes_structure_json(tmp_path):
    md = tmp_path / "1.md"
    md.write_text("# 平安智盈金生\n## 1.1 保险责任\n身故保险金内容\n", encoding="utf-8")
    out = tmp_path / "out"
    entry = convert_one(md, {"身故保险金", "保险责任"}, out)
    assert entry["doc_id"] == "1"
    assert entry["node_count"] >= 1
    data = json.loads((out / "1_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "1"
    assert data["line_count"] >= 3
    assert isinstance(data["structure"], list) and data["structure"]
    assert data["structure"][0]["node_id"] == "0000"

def test_convert_all_writes_manifest_and_stats(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "1.md").write_text("# A\n## 1.1 保险责任\n免赔额\n", encoding="utf-8")
    (src / "2.md").write_text("# B\n等待期\n", encoding="utf-8")
    q = tmp_path / "q.json"
    q.write_text('[{"question":"免赔额","options":{"A":"等待期"}}]', encoding="utf-8")
    out = tmp_path / "out"
    convert_all(src, q, out)
    assert (out / "1_structure.json").exists() and (out / "2_structure.json").exists()
    manifest = json.loads((out / "_manifest.json").read_text(encoding="utf-8"))
    assert len(manifest["documents"]) == 2
    stats = json.loads((out / "_stats.json").read_text(encoding="utf-8"))
    assert "免赔额" in stats["keyword_coverage"]
```

- [ ] **Step 2: 运行确认失败**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k convert -v`  
Expected: FAIL

- [ ] **Step 3: 实现 `convert_one` / `convert_all` / `main`**

- `convert_one`：读 md → preprocess → headings → node_text → build_tree → write_node_ids → 对每个节点 summarize_node → build_doc_description → 写 `<doc_id>_structure.json`，返回 manifest 条目。
- `convert_all`：加载关键词；遍历 `*.md`（按文件名 stem 的整数升序）；调用 convert_one；聚合 manifest 与 stats；写 `_manifest.json`、`_stats.json`。stats 命中定义：对每个关键词，遍历所有 structure 的 `title`/`summary`/`prefix_summary`/`text` 做子串匹配，`docs` 为命中文档 id 去重列表，`node_count` 为命中节点总数；`uncovered` = 关键词集合中无任何命中的词。
- `main`：argparse 解析三参数，调用 convert_all，返回 0。

- [ ] **Step 4: 运行确认通过**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -k convert -v`  
Expected: PASS

- [ ] **Step 5: 提交**

```bash
git add scripts/build_pageidex_md_insurance.py tests/task4/test_build_pageidex_md_insurance.py
git commit -m "feat(pageidex-md): convert one/all, manifest, stats, CLI"
```

---

## Task 7: 端到端运行与验收

**Files:**
- 无新增；运行真实数据并校验验收标准。

- [ ] **Step 1: 运行全量测试**

Run: `pytest tests/task4/test_build_pageidex_md_insurance.py -v`  
Expected: PASS（全部单元测试）

- [ ] **Step 2: 运行脚本生成产物**

```bash
python scripts/build_pageidex_md_insurance.py \
  --input-dir data/public_dataset_upload/md/insurance \
  --questions data/public_dataset_upload/questions/group_a/insurance_questions.json \
  --output-dir data/processed_data/pageidex-md
```

- [ ] **Step 3: 验收检查（对应设计 §验证标准）**

编写并运行一个临时校验脚本或用命令逐项核对：

1. `data/processed_data/pageidex-md/` 下有 16 个 `*_structure.json` + `_manifest.json` + `_stats.json`。
2. 每个 JSON `structure` 非空，每个节点有 `node_id`，根节点 `node_id == "0000"`。
3. 聚合覆盖：在 16 篇中至少有一篇的结构树（title 或 summary 或 text）命中：身故保险金、退保、现金价值、保单贷款、等待期、免赔额、保险金计算方法、责任免除、赔偿处理、施救费用。
4. 抽查：
   - `1_structure.json`：存在含"身故保险金"的节点。
   - `5_structure.json`：存在"免赔额""一般医疗保险金"相关节点。
   - `6_structure.json`：根节点为单根（重复主标题已合并）；存在"保险金计算方法""免赔额""责任免除"节点。
   - `8_structure.json`：存在"附：人身保险伤残评定代码及代码" level1 节点；`doc_description` 含"含附录"。
   - `9_structure.json`：多个附加险下各自保留"第一条/第二条/第三条/第四条"（计数 ≥ 2 组）。
5. `_stats.json` 的 `uncovered` 列表为空或可解释。

Expected: 全部通过。

- [ ] **Step 4: 提交产物（可选，按需）**

```bash
git add data/processed_data/pageidex-md/
git commit -m "data(pageidex-md): generate structured index for 16 insurance docs"
```

---

## 验收标准（汇总）

对应设计文档 §验证标准，全部满足即为完成：

1. 16 个 `*_structure.json` 全部生成，每个 `structure` 非空。
2. `node_id` DFS 先序从 `0000` 起，稳定连续。
3. `line_num` 与源 Markdown 行号一一对齐（行保留式预处理不变式）。
4. 关键词聚合覆盖齐全（10 个关键词均至少有一篇命中）。
5. 多文档合订（8.md 附录 / 6.md 重复根）正确处理。
6. 9.md 附加险重复条款未被跨附加险去重。
7. `_manifest.json` / `_stats.json` 字段符合契约。

## 非目标

- 不修改 `src/task4_insurance`。
- 不调用 LLM。
- 不改写原始 Markdown。
- 不生成最终问答答案。

## 已知限制

- **表格密集文档的节点 text 残留 HTML**：5.md/6.md 的部分条款正文整体在 `<table>` 内。标题会被抽出为节点，但节点 `text` 仍含 `<table>`/`<tr>`/`<td>` 标记。这些标记不影响中文子串检索（条款文本在 `<td>` 内仍可被关键词命中），但会降低摘要可读性。本任务不额外剥离 table HTML，作为已知限制；如后续检索质量受影响，可在 `preprocess_markdown` 中追加轻量 table→文本转换。

## 自检清单

- [x] 设计 §1-§6 每节均有对应 Task（§1→T1, §2→T2, §3→T3, §4→T4, §5/§6→T5, 转换/输出→T6, 验证→T7）。
- [x] 接口签名前后一致（`Heading` 字段、`convert_one` 返回字段、`build_doc_description` 参数、`source` 枚举值）。
- [x] 层级仅在 `extract_insurance_headings` 确定，`build_tree` 不改 level——契约与 Task 4 实现描述一致。
- [x] 重复根合并语义已固定（dup 行剔除、后续内容并入根 text）；Task 4 测试覆盖 `正文X`/`正文Y`。
- [x] 目录检测处理带空格标题（`阅 读 指 引`）；裸关键词标题（`source="keyword"`）有测试。
- [x] stats 命中定义明确（子串匹配、docs 去重、uncovered 清单）。
- [x] 表格密集文档 HTML 残留作为已知限制记录，不阻塞验收。
- [x] 无 TBD/TODO/占位符；关键约束处以小段代码或规则列出，完整实现留给代码仓库。
- [x] 测试均给出可运行的失败测试骨架与运行命令。

# PageIndex Markdown Research Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 新建 research 专用 Markdown 转 PageIndex 风格结构化索引树脚本，生成 `data/processed_data/pageindex-md/research` 下的结构 JSON、manifest 与质量统计。

**Architecture:** 采用单文件纯规则转换器 `scripts/build_pageidex_md_research.py`，流程为：赛题关键词抽取 → 行保留式 Markdown 预处理 → research 研报标题识别与噪声过滤 → 层级恢复与栈式建树 → DFS 编号 → 规则摘要/文档描述 → 批量写出结构文件与统计文件。测试采用 `tests/task4/test_build_pageidex_md_research.py`，先用小样例覆盖关键规则，再用临时目录做端到端转换验证。

**Tech Stack:** Python 3.11+、标准库 `argparse` / `copy` / `dataclasses` / `html` / `json` / `re` / `pathlib`；测试使用 `pytest`。

**Spec:** `docs/superpowers/specs/2026-06-25-pageidex-md-research-design.md`

---

## 0. 审核评估与修改建议

本计划整体可执行，目标、架构、文件路径、接口契约、测试与验收覆盖了设计文档主要求。审核中发现以下需要优化的点，并已在后续计划中修正：

1. **相邻一级标题处理前后不一致**：原计划 Task 3 的标题识别测试把第二个连续 `#` 副标题直接丢弃，但 Task 4 又要求建树阶段合并相邻根标题。修正为：标题识别阶段保留连续一级标题，建树阶段负责合并到首个根节点 `text`。
2. **目录/声明过滤缺少文本切分契约**：仅跳过标题不够，目录行和声明正文仍可能被父节点 `text` 吃进去。修正为：`extract_research_headings()` 在 meta 中返回 `skip_line_nums`，`extract_node_text()` 根据该集合过滤目录块、图表目录、封面元信息和尾部声明正文。
3. **验收测试负例不够强**：原测试只断言标题中无 `免责声明`，未断言声明正文不进入输出。修正为：转换测试增加 `声明。` 不出现在结构 JSON 中的断言。
4. **提交步骤易被误执行**：计划中的 commit checkpoint 只作为执行阶段检查点，必须在用户明确允许提交时执行；实现阶段默认不自动提交。
5. **计划示例中的省略号说明不足**：JSON 契约中的 `...` 仅表示运行时生成内容，不是待补实现；完整实现应进入代码文件，不展开在计划文档中。

---

## 1. 文件结构

| 路径 | 动作 | 职责 |
|---|---|---|
| `scripts/build_pageidex_md_research.py` | 新建 | research Markdown 结构化索引树构建、CLI、批量输出。 |
| `tests/task4/test_build_pageidex_md_research.py` | 新建 | 单元测试与端到端测试。 |
| `tests/task4/conftest.py` | 保持不变 | 已把 `scripts/` 注入 `sys.path`，新测试可直接 `import build_pageidex_md_research`。 |
| `data/processed_data/pageindex-md/research/` | 运行时生成 | 输出 20 个 `*_structure.json`、`_manifest.json`、`_stats.json`。 |

不修改：

- `src/task4_insurance/`
- `open_projects/PageIndex/`
- `data/public_dataset_upload/md/research/`
- `data/public_dataset_upload/questions/group_a/research_questions.json`

---

## 2. 接口契约

`scripts/build_pageidex_md_research.py` 必须提供下列可测试接口。实现体进入源码文件，计划文档只固定签名、输入输出与关键约束。

```python
@dataclass
class Heading:
    title: str
    line_num: int
    level: int
    source: str


def load_question_keywords(questions_path: Path) -> set[str]: ...
def preprocess_markdown(text: str) -> list[str]: ...
def extract_research_headings(lines: list[str]) -> tuple[list[Heading], dict]: ...
def extract_node_text(nodes: list[Heading], lines: list[str], skip_line_nums: set[int] | None = None) -> list[dict]: ...
def build_tree(nodes: list[dict], doc_id: str) -> list[dict]: ...
def write_node_ids(structure: list[dict]) -> None: ...
def summarize_node(node: dict, keywords: set[str]) -> None: ...
def build_doc_description(doc_name: str, structure: list[dict], keywords: set[str]) -> str: ...
def convert_one(md_path: Path, keywords: set[str], output_dir: Path) -> dict: ...
def convert_all(input_dir: Path, questions_path: Path, output_dir: Path) -> None: ...
def main(argv: list[str] | None = None) -> int: ...
```

### 2.1 输出 JSON 契约

单篇 `<doc_id>_structure.json`：

```json
{
  "doc_name": "pack2_text01",
  "line_count": 430,
  "doc_description": "以海外银保为鉴，观我国寿险发展新格局，包含银保渠道、市场规模、复合增速等内容。",
  "structure": [
    {
      "title": "以海外银保为鉴，观我国寿险发展新格局",
      "node_id": "0000",
      "line_num": 3,
      "prefix_summary": "...",
      "text": "...",
      "nodes": [
        {
          "title": "投资要点",
          "node_id": "0001",
          "line_num": 11,
          "summary": "...",
          "text": "..."
        }
      ]
    }
  ]
}
```

强约束：

- 所有节点都有 `title`、`node_id`、`line_num`、`text`。
- 叶子节点有 `summary`，没有空 `nodes`。
- 非叶子节点有 `prefix_summary`，有非空 `nodes`。
- `node_id` 为 DFS 先序连续编号，从 `0000` 开始。
- 最终结构不输出内部字段 `level`、`source`、`skip_reason`。

`_manifest.json`：

```json
{
  "documents": [
    {
      "doc_id": "pack2_text01",
      "input_path": ".../pack2_text01.md",
      "output_path": ".../pack2_text01_structure.json",
      "line_count": 430,
      "node_count": 25,
      "root_title": "以海外银保为鉴，观我国寿险发展新格局",
      "skipped_sections": {"directory": 1, "figure_directory": 1, "legal": 2, "cover_meta": 3}
    }
  ]
}
```

`_stats.json`：

```json
{
  "keyword_coverage": {
    "900 亿美元": {"docs": ["pack2_text11"], "node_count": 1}
  },
  "uncovered": [],
  "documents": {
    "pack2_text01": {"node_count": 25, "root_title": "...", "heading_count": 25, "skipped_heading_count": 6}
  },
  "quality_warnings": []
}
```

### 2.2 中间数据契约

`extract_research_headings(lines)` 返回 `(headings, meta)`：

```python
{
    "skipped_sections": {"directory": 0, "figure_directory": 0, "legal": 0, "cover_meta": 0},
    "skip_line_nums": set[int](),
}
```

强约束：

- `skip_line_nums` 使用 1-based 行号。
- 目录块行、图表目录行、封面元信息行、尾部声明标题与声明正文行都必须进入 `skip_line_nums`。
- `extract_node_text(..., skip_line_nums=meta["skip_line_nums"])` 切分文本时必须过滤这些行，避免目录和声明正文进入节点 `text`。
- `skipped_sections` 用于 `_manifest.json` 的 `skipped_sections` 字段。

---

## 3. 关键规则

### 3.1 标题过滤规则

有效标题：

- 文档主标题。
- `投资要点`、`本报告导读`、`风险提示`。
- 编号标题：`1. ...`、`1、...`、`1.1 ...`、`1.1.1 ...`。
- 中文章节标题：`一、...`、`二、...`。

跳过标题：

- `目录`、`内容目录`、`图表目录`。
- `相关报告`、`股票信息`、`股价走势`、`作者`、`证券研究报告`。
- `免责声明`、`法律声明`、`分析师声明`、`分析师承诺`、`重要声明`、`证券投资咨询业务的说明`。

目录块退出条件：遇到有效正文标题。目录块内普通目录行不产出节点，也不进入节点 `text`。

### 3.2 层级推断规则

| 标题样式 | level |
|---|---:|
| 第一个有效一级标题 | 1 |
| `一、...` / `1. ...` / `1、...` | 2 |
| `1.1 ...` / `1.1、...` / `1.1. ...` | 3 |
| `1.1.1 ...` / `1.1.1、...` | 4 |
| 更深编号 | 5 |
| `投资要点` / `本报告导读` / `风险提示` | 2 |

根标题合并：文档开头连续多个 `#` 标题，若中间只有空行、作者/评级/副标题类短文本，则只保留第一个根标题，后续一级标题并入根节点 `text`。

### 3.3 关键词抽取规则

从赛题 question/options 抽取：

- 年份和区间：`2025 年`、`2030 年`、`2025-2030 年`、`2026Q1`。
- 数值：`900 亿美元`、`2500 亿元`、`56%`、`4.09 倍`。
- 英文技术词：`AI`、`CAGR`、`ICT`、`RFID`、`ROE`、`Token`、`CPO`。
- 白名单行业概念：`银行 IT`、`光模块`、`信创`、`数字人民币`、`银保渠道`、`市场规模`、`复合增速`、`净利率` 等。

过滤题干套话：`正确的是`、`以下说法`、`关于`、`判断以下陈述`、`符合文档内容`。

---

## 4. Task 1：脚本骨架与关键词加载

**Files:**

- Create: `scripts/build_pageidex_md_research.py`
- Create: `tests/task4/test_build_pageidex_md_research.py`

- [ ] **Step 1: 写关键词加载失败测试**

在 `tests/task4/test_build_pageidex_md_research.py` 创建测试文件，先覆盖赛题关键词提取与停用词过滤：

```python
import json
from pathlib import Path

from build_pageidex_md_research import load_question_keywords


def test_load_question_keywords_extracts_research_terms(tmp_path):
    q = tmp_path / "research_questions.json"
    q.write_text(json.dumps([
        {
            "question": "关于 2030 年全球光通信市场规模和银行 IT 市场规模，以下说法正确的是？",
            "options": {
                "A": "2030 年全球光通信市场规模预计达到 900 亿美元",
                "B": "2025 年金融信创市场规模预计接近 2500 亿元"
            }
        }
    ], ensure_ascii=False), encoding="utf-8")
    kws = load_question_keywords(q)
    assert "2030 年" in kws
    assert "900 亿美元" in kws
    assert "2500 亿元" in kws
    assert "光通信" in kws or "光模块" in kws
    assert "银行 IT" in kws
    assert "正确的是" not in kws
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_load_question_keywords_extracts_research_terms -v
```

Expected: FAIL，原因是 `ModuleNotFoundError: build_pageidex_md_research`。

- [ ] **Step 3: 创建脚本骨架与关键词接口**

在 `scripts/build_pageidex_md_research.py` 中创建：

```python
from __future__ import annotations

import argparse
import copy
import html
import json
import re
from dataclasses import dataclass
from pathlib import Path

RESEARCH_KEYWORD_WHITELIST: set[str] = {
    "银行 IT", "光模块", "光通信", "信创", "数字人民币", "银保渠道",
    "市场规模", "复合增速", "净利率", "ROE", "CAGR", "RFID", "ICT", "Token", "CPO",
}

STOP_PHRASES: set[str] = {"正确的是", "以下说法", "关于", "判断以下陈述", "符合文档内容"}

@dataclass
class Heading:
    title: str
    line_num: int
    level: int
    source: str
```

实现 `load_question_keywords()`，用正则抽取年份、金额/百分比/倍数、英文技术词，并叠加白名单命中词。

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_load_question_keywords_extracts_research_terms -v
```

Expected: PASS。

- [ ] **Step 5: 执行检查点**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py
git commit -m "feat(pageindex-md): add research keyword loader"
```

---

## 5. Task 2：Markdown 预处理与 HTML 表格处理

**Files:**

- Modify: `scripts/build_pageidex_md_research.py`
- Modify: `tests/task4/test_build_pageidex_md_research.py`

- [ ] **Step 1: 写预处理测试**

追加测试：

```python
from build_pageidex_md_research import preprocess_markdown


def test_preprocess_preserves_line_count_and_cleans_markdown():
    src = "# 标题\n![img](x.png) 图1：光模块出口\n行 <sup>1</sup> 内容\nA\u3000B\n"
    out = preprocess_markdown(src)
    assert len(out) == len(src.split("\n"))
    assert "![" not in "".join(out)
    assert "图1：光模块出口" in out[1]
    assert "<sup>" not in "".join(out)
    assert out[3] == "A B"


def test_preprocess_cover_table_drops_contact_noise_but_keeps_line():
    src = "<table><tr><td>姓名</td><td>电话</td><td>邮箱</td></tr><tr><td>张三</td><td>021</td><td>a@b.com</td></tr></table>\n# 标题"
    out = preprocess_markdown(src)
    assert len(out) == 2
    assert out[0] == ""
    assert out[1] == "# 标题"


def test_preprocess_body_table_keeps_numeric_cells():
    src = "# 标题\n正文\n<table><tr><td>年份</td><td>市场规模</td></tr><tr><td>2030 年</td><td>900 亿美元</td></tr></table>"
    out = preprocess_markdown(src)
    assert "2030 年" in out[2]
    assert "900 亿美元" in out[2]
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_preprocess_preserves_line_count_and_cleans_markdown tests/task4/test_build_pageidex_md_research.py::test_preprocess_cover_table_drops_contact_noise_but_keeps_line tests/task4/test_build_pageidex_md_research.py::test_preprocess_body_table_keeps_numeric_cells -v
```

Expected: FAIL，原因是 `preprocess_markdown` 未实现或行为不满足。

- [ ] **Step 3: 实现预处理**

实现 `preprocess_markdown(text: str) -> list[str]`：

- 使用 `text.split("\n")`，逐行输出，长度不变。
- 图片替换：`re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)`。
- `<sup>/<sub>` 去标签留文本。
- `html.unescape()` 解实体。
- HTML 表格：若行包含 `<table>` 且单元格含 `姓名/电话/邮箱/登记编号` 等封面字段，则输出空字符串；否则提取 `<td>` 文本用空格拼接。
- 全角空格转半角，连续空白规整。

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 5: 执行检查点**

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py
git commit -m "feat(pageindex-md): add research markdown preprocessing"
```

---

## 6. Task 3：标题识别、目录过滤与层级推断

**Files:**

- Modify: `scripts/build_pageidex_md_research.py`
- Modify: `tests/task4/test_build_pageidex_md_research.py`

- [ ] **Step 1: 写标题识别测试**

追加测试：

```python
from build_pageidex_md_research import extract_research_headings


def test_extract_headings_skips_directory_and_recovers_numbered_levels():
    lines = [
        "# 光模块行业延续高景气度",
        "# ——通信行业月报",
        "## 内容目录",
        "1. 行情回顾....5",
        "1.1. 指数情况....5",
        "## 1. 行情回顾",
        "正文",
        "## 1.1. 指数情况",
        "## 2.4.1. 光模块",
        "## 风险提示",
        "## 免责声明",
        "声明正文",
    ]
    hs, meta = extract_research_headings(lines)
    titles = [h.title for h in hs]
    assert titles == ["光模块行业延续高景气度", "——通信行业月报", "1. 行情回顾", "1.1. 指数情况", "2.4.1. 光模块", "风险提示"]
    assert [h.level for h in hs] == [1, 1, 2, 3, 4, 2]
    assert meta["skipped_sections"]["directory"] == 1
    assert meta["skipped_sections"]["legal"] == 1
    assert 4 in meta["skip_line_nums"] and 5 in meta["skip_line_nums"]
    assert 11 in meta["skip_line_nums"] and 12 in meta["skip_line_nums"]


def test_extract_headings_keeps_investment_points_and_report_intro():
    lines = ["# 主标题", "## 本报告导读：", "导读正文", "## 投资要点：", "要点正文"]
    hs, _ = extract_research_headings(lines)
    assert [h.title for h in hs] == ["主标题", "本报告导读", "投资要点"]
    assert [h.level for h in hs] == [1, 2, 2]
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_extract_headings_skips_directory_and_recovers_numbered_levels tests/task4/test_build_pageidex_md_research.py::test_extract_headings_keeps_investment_points_and_report_intro -v
```

Expected: FAIL。

- [ ] **Step 3: 实现标题识别与层级推断**

实现：

- `extract_research_headings(lines)`。
- `_normalize_title(title)`：去首尾空白、去末尾中文/英文冒号、压缩空白。
- `_infer_level(title, atx_level, seen_root)`：按设计中的编号规则返回 level。
- `skipped_sections` 统计 `directory`、`figure_directory`、`legal`、`cover_meta`。
- `skip_line_nums` 收集目录块行、图表目录行、封面元信息行、尾部声明标题和声明正文行。
- 代码块内标题跳过识别。
- 合规声明标题触发尾部终止，声明标题及后续行都进入 `skip_line_nums`。

关键易误解点：目录块内 `1.1. 指数情况....5` 是目录行，不是正文标题；只有出现 ATX 标题 `## 1.1. 指数情况` 才产出节点。文档开头连续一级标题要先保留为 heading，后续由 `build_tree()` 合并。

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 5: 执行检查点**

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py
git commit -m "feat(pageindex-md): parse research headings"
```

---

## 7. Task 4：文本切分、根标题合并、建树与 node_id

**Files:**

- Modify: `scripts/build_pageidex_md_research.py`
- Modify: `tests/task4/test_build_pageidex_md_research.py`

- [ ] **Step 1: 写建树测试**

追加测试：

```python
from build_pageidex_md_research import build_tree, extract_node_text, extract_research_headings, write_node_ids


def test_build_tree_merges_adjacent_root_titles_and_writes_ids():
    lines = [
        "# 大族激光（002008.SZ）",
        "# 消费电子与PCB双引擎发力，激光设备龙头再启征程",
        "## 一、深耕激光装备赛道，进入新一轮成长周期",
        "正文A",
        "## 1.1平台型激光设备龙头，构建多元业务版图",
        "正文B",
    ]
    hs, meta = extract_research_headings(lines)
    flat = extract_node_text(hs, lines, meta["skip_line_nums"])
    tree = build_tree(flat, "pack2_text18")
    write_node_ids(tree)
    assert len(tree) == 1
    assert tree[0]["title"] == "大族激光（002008.SZ）"
    assert "消费电子与PCB双引擎发力" in tree[0]["text"]
    assert tree[0]["node_id"] == "0000"
    assert tree[0]["nodes"][0]["node_id"] == "0001"
    assert tree[0]["nodes"][0]["nodes"][0]["node_id"] == "0002"


def test_build_tree_empty_fallback_uses_doc_id():
    tree = build_tree([], "pack2_text99")
    write_node_ids(tree)
    assert tree[0]["title"] == "pack2_text99"
    assert tree[0]["node_id"] == "0000"
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_build_tree_merges_adjacent_root_titles_and_writes_ids tests/task4/test_build_pageidex_md_research.py::test_build_tree_empty_fallback_uses_doc_id -v
```

Expected: FAIL。

- [ ] **Step 3: 实现文本切分与建树**

实现：

- `extract_node_text(nodes, lines, skip_line_nums=None)`：按有效 heading 的 `line_num` 切分；切分片段中跳过 `skip_line_nums` 行；若 heading 为空，返回空列表，回退由 `build_tree` 处理。
- `build_tree(nodes, doc_id)`：栈式建树；若空输入则生成单根 `{"title": doc_id, "line_num": 1, "level": 1, "source": "fallback", "text": ""}`。
- 根标题合并：连续 level 1 根节点且第二个节点紧邻文档开头时，不新增根，把第二个根标题行与文本合并进第一个根的 `text`。
- `write_node_ids(structure)`：DFS 先序编号；删除空 `nodes`。

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 5: 执行检查点**

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py
git commit -m "feat(pageindex-md): build research structure tree"
```

---

## 8. Task 5：摘要、文档描述、字段清理

**Files:**

- Modify: `scripts/build_pageidex_md_research.py`
- Modify: `tests/task4/test_build_pageidex_md_research.py`

- [ ] **Step 1: 写摘要与描述测试**

追加测试：

```python
from build_pageidex_md_research import build_doc_description, summarize_node


def test_summarize_leaf_prioritizes_numeric_keyword_sentences():
    node = {
        "title": "2.4.1. 光模块",
        "text": "普通描述。TrendForce 预计 2026 年 AI 光模块市场规模将达到 260 亿美元，同比+57%。Lumentum 预计 2030 年光通信市场规模将达到 900 亿美元。"
    }
    summarize_node(node, {"AI", "光模块", "2030 年", "900 亿美元"})
    assert "summary" in node
    assert "900 亿美元" in node["summary"]
    assert len(node["summary"]) <= 300
    assert "nodes" not in node


def test_summarize_nonleaf_writes_prefix_summary():
    node = {
        "title": "2. 行业跟踪",
        "text": "本章跟踪 ICT 市场与光模块。",
        "nodes": [{"title": "2.4.1. 光模块"}, {"title": "2.4.2. 服务器"}],
    }
    summarize_node(node, {"ICT", "光模块"})
    assert "prefix_summary" in node
    assert "2.4.1. 光模块" in node["prefix_summary"]
    assert len(node["prefix_summary"]) <= 400


def test_build_doc_description_uses_root_and_keywords():
    structure = [{"title": "光模块行业延续高景气度", "text": "2030 年 900 亿美元 光模块", "nodes": []}]
    desc = build_doc_description("pack2_text11", structure, {"2030 年", "900 亿美元", "光模块"})
    assert desc.startswith("光模块行业延续高景气度")
    assert "光模块" in desc
    assert len(desc) <= 120
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_summarize_leaf_prioritizes_numeric_keyword_sentences tests/task4/test_build_pageidex_md_research.py::test_summarize_nonleaf_writes_prefix_summary tests/task4/test_build_pageidex_md_research.py::test_build_doc_description_uses_root_and_keywords -v
```

Expected: FAIL。

- [ ] **Step 3: 实现摘要与字段清理辅助函数**

实现：

- `summarize_node(node, keywords)`：叶子写 `summary`，非叶子写 `prefix_summary`。
- `_collect_text(node)`：为描述与统计递归收集标题和文本。
- `build_doc_description(doc_name, structure, keywords)`。
- `_strip_internal(node)`：移除 `level`、`source`、`skip_reason`。
- `_summarize_tree(structure, keywords)`：递归调用 `summarize_node`。

摘要句子分割可用 `re.split(r"[。；！？\n]", text)`，优先包含关键词、年份、金额、百分比、倍数的句子。

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 5: 执行检查点**

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py
git commit -m "feat(pageindex-md): summarize research structure nodes"
```

---

## 9. Task 6：单文档转换与批量输出

**Files:**

- Modify: `scripts/build_pageidex_md_research.py`
- Modify: `tests/task4/test_build_pageidex_md_research.py`

- [ ] **Step 1: 写转换测试**

追加测试：

```python
import json

from build_pageidex_md_research import convert_all, convert_one


def test_convert_one_writes_research_structure_json(tmp_path):
    md = tmp_path / "pack2_text11.md"
    md.write_text("# 光模块行业延续高景气度\n## 内容目录\n1. 行情回顾....5\n## 1. 行情回顾\n2030 年光通信市场规模将达到 900 亿美元。\n## 免责声明\n声明。\n", encoding="utf-8")
    out = tmp_path / "out"
    entry = convert_one(md, {"2030 年", "900 亿美元", "光模块"}, out)
    assert entry["doc_id"] == "pack2_text11"
    assert entry["node_count"] >= 2
    data = json.loads((out / "pack2_text11_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "pack2_text11"
    assert data["structure"][0]["node_id"] == "0000"
    titles = json.dumps(data["structure"], ensure_ascii=False)
    assert "内容目录" not in titles
    assert "免责声明" not in titles
    assert "声明。" not in titles
    assert "900 亿美元" in titles


def test_convert_all_writes_manifest_stats_and_quality(tmp_path):
    src = tmp_path / "src"
    src.mkdir()
    (src / "pack2_text01.md").write_text("# A\n## 投资要点\n银行 IT 2500 亿元\n", encoding="utf-8")
    (src / "pack2_text02.md").write_text("# B\n## 风险提示\nAI RFID 56%\n", encoding="utf-8")
    q = tmp_path / "q.json"
    q.write_text('[{"question":"银行 IT 2500 亿元 RFID 56%","options":{}}]', encoding="utf-8")
    out = tmp_path / "out"
    convert_all(src, q, out)
    manifest = json.loads((out / "_manifest.json").read_text(encoding="utf-8"))
    stats = json.loads((out / "_stats.json").read_text(encoding="utf-8"))
    assert len(manifest["documents"]) == 2
    assert "keyword_coverage" in stats
    assert "documents" in stats
    assert "quality_warnings" in stats
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_convert_one_writes_research_structure_json tests/task4/test_build_pageidex_md_research.py::test_convert_all_writes_manifest_stats_and_quality -v
```

Expected: FAIL。

- [ ] **Step 3: 实现转换与统计**

实现：

- `_count_nodes(structure)`。
- `_tally_coverage(structure, doc_id, keywords, coverage)`。
- `_quality_warnings(doc_id, structure, skipped_sections)`：检查节点过少、目录残留、声明残留。
- `convert_one(md_path, keywords, output_dir)`：写 `<doc_id>_structure.json`，返回 manifest entry；必须把 `extract_research_headings()` 返回的 `meta["skip_line_nums"]` 传给 `extract_node_text()`。
- `convert_all(input_dir, questions_path, output_dir)`：自然排序 `*.md`，写 `_manifest.json` 与 `_stats.json`。

输出目录只创建/覆盖 research 本次生成文件，不删除其他数据域。

- [ ] **Step 4: 运行测试确认通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 5: 执行检查点**

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py
git commit -m "feat(pageindex-md): write research structures and stats"
```

---

## 10. Task 7：CLI 与真实数据验收

**Files:**

- Modify: `scripts/build_pageidex_md_research.py`
- Modify: `tests/task4/test_build_pageidex_md_research.py`
- Runtime output: `data/processed_data/pageindex-md/research/`

- [ ] **Step 1: 写 CLI 测试**

追加测试：

```python
import json

from build_pageidex_md_research import main


def test_main_cli_converts_tmp_dataset(tmp_path):
    src = tmp_path / "md"
    src.mkdir()
    (src / "pack2_text01.md").write_text("# 主标题\n## 投资要点\n2025 年金融信创市场规模预计接近 2500 亿元。\n", encoding="utf-8")
    q = tmp_path / "questions.json"
    q.write_text('[{"question":"2025 年金融信创市场规模预计接近 2500 亿元","options":{}}]', encoding="utf-8")
    out = tmp_path / "out"
    rc = main(["--input-dir", str(src), "--questions", str(q), "--output-dir", str(out)])
    assert rc == 0
    data = json.loads((out / "pack2_text01_structure.json").read_text(encoding="utf-8"))
    assert data["doc_name"] == "pack2_text01"
    assert "2500 亿元" in json.dumps(data, ensure_ascii=False)
```

- [ ] **Step 2: 运行测试确认失败**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py::test_main_cli_converts_tmp_dataset -v
```

Expected: FAIL，原因是 `main` 未实现或参数未接通。

- [ ] **Step 3: 实现 CLI**

实现 `main(argv=None)`：

- 必填参数：`--input-dir`、`--questions`、`--output-dir`。
- 调用 `convert_all(Path(args.input_dir), Path(args.questions), Path(args.output_dir))`。
- 返回 `0`。
- 模块末尾加入：

```python
if __name__ == "__main__":
    raise SystemExit(main())
```

- [ ] **Step 4: 运行单元测试全量通过**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 5: 运行真实数据转换**

Run:

```bash
python scripts/build_pageidex_md_research.py \
  --input-dir data/public_dataset_upload/md/research \
  --questions data/public_dataset_upload/questions/group_a/research_questions.json \
  --output-dir data/processed_data/pageindex-md/research
```

Expected:

- 命令退出码为 `0`。
- `data/processed_data/pageindex-md/research` 存在。
- 生成 20 个 `pack2_textXX_structure.json`。
- 生成 `_manifest.json` 和 `_stats.json`。

- [ ] **Step 6: 验收真实输出结构**

Run:

```bash
python - <<'PY'
import json
from pathlib import Path
out = Path('data/processed_data/pageindex-md/research')
files = sorted(out.glob('pack2_text*_structure.json'))
assert len(files) == 20, len(files)
manifest = json.loads((out / '_manifest.json').read_text(encoding='utf-8'))
stats = json.loads((out / '_stats.json').read_text(encoding='utf-8'))
assert len(manifest['documents']) == 20
assert 'keyword_coverage' in stats and 'quality_warnings' in stats
bad_titles = ('内容目录', '图表目录', '免责声明', '法律声明', '分析师声明')

def walk(node):
    for key in ('title', 'node_id', 'line_num', 'text'):
        assert key in node, (key, node.get('title'))
    assert not (not node.get('nodes') and 'nodes' in node), node['title']
    if node.get('nodes'):
        assert 'prefix_summary' in node, node['title']
        for c in node['nodes']:
            yield from walk(c)
    else:
        assert 'summary' in node, node['title']
    assert all(t not in node['title'] for t in bad_titles), node['title']
    yield node

for f in files:
    data = json.loads(f.read_text(encoding='utf-8'))
    for root in data['structure']:
        list(walk(root))
print('ok', len(files), 'files')
PY
```

Expected: 输出 `ok 20 files`。

- [ ] **Step 7: 抽查重点文档**

Run:

```bash
python - <<'PY'
import json
from pathlib import Path
out = Path('data/processed_data/pageindex-md/research')
for doc in ['pack2_text01', 'pack2_text11', 'pack2_text17']:
    data = json.loads((out / f'{doc}_structure.json').read_text(encoding='utf-8'))
    print('\n', doc, data['structure'][0]['title'])
    print(data['doc_description'])
    print('root children:', [n['title'] for n in data['structure'][0].get('nodes', [])[:8]])
PY
```

Expected:

- `pack2_text01` 根标题为寿险/银保相关主标题。
- `pack2_text11` 根标题为光模块/通信行业月报相关主标题。
- `pack2_text17` 根标题为银行 IT / 非银金融行业深度报告相关主标题。
- 子节点不以 `内容目录`、`图表目录`、`免责声明` 开头。

- [ ] **Step 8: 执行检查点**

Commit checkpoint（仅在执行阶段且用户明确允许提交时执行；默认不自动提交）：

```bash
git add scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py data/processed_data/pageindex-md/research
git commit -m "feat(pageindex-md): generate research markdown structures"
```

---

## 11. Task 8：回归测试与收尾检查

**Files:**

- No code changes expected unless tests reveal a defect.

- [ ] **Step 1: 运行 research 脚本测试**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py -v
```

Expected: PASS。

- [ ] **Step 2: 运行相邻 insurance 脚本测试，确认未影响既有行为**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_insurance.py -v
```

Expected: PASS。

- [ ] **Step 3: 运行相关 task4 测试子集**

Run:

```bash
pytest tests/task4/test_build_pageidex_md_research.py tests/task4/test_build_pageidex_md_insurance.py tests/task4/test_pageindex_structure_rebuild.py -v
```

Expected: PASS。

- [ ] **Step 4: 检查 git diff 只包含计划内文件**

Run:

```bash
git status --short
git diff -- scripts/build_pageidex_md_research.py tests/task4/test_build_pageidex_md_research.py docs/superpowers/plans/2026-06-25-pageidex-md-research.md
```

Expected:

- 代码改动只涉及 `scripts/build_pageidex_md_research.py` 和 `tests/task4/test_build_pageidex_md_research.py`。
- 文档改动包含本计划文件。
- 运行产物位于 `data/processed_data/pageindex-md/research/`。

- [ ] **Step 5: 最终验收清单**

确认：

- 20 个 `pack2_textXX_structure.json` 已生成。
- `_manifest.json` 中 `documents` 数量为 20。
- `_stats.json` 中存在 `keyword_coverage`、`documents`、`quality_warnings`。
- 节点字段满足输出契约。
- `内容目录`、`图表目录`、`免责声明`、`法律声明`、`分析师声明` 不作为主要节点残留。
- 真实数据转换命令可重复运行。

---

## 12. 自审记录

### 12.1 规格覆盖

| Spec 要求 | 对应任务 |
|---|---|
| 新建 research 专用脚本 | Task 1 |
| 不复用 insurance 条款规则 | Task 1-7，脚本独立命名与独立测试 |
| 赛题关键词抽取与过滤 | Task 1 |
| 行保留式预处理 | Task 2 |
| HTML 表格处理 | Task 2 |
| 目录/图表/封面/声明过滤 | Task 3、Task 6、Task 7 |
| 跳过行不进入节点 `text` | Task 3、Task 4、Task 6 |
| 层级推断与根标题合并 | Task 3、Task 4 |
| 文本切分与栈式建树 | Task 4 |
| DFS node_id | Task 4 |
| 规则摘要与文档描述 | Task 5 |
| manifest/stats/quality_warnings | Task 6 |
| CLI | Task 7 |
| 真实数据验收 | Task 7、Task 8 |

### 12.2 占位符检查

本文档没有 `TBD`、`TODO`、`implement later` 等未决占位。接口契约和 JSON 示例中的 `...` 仅表示“该字段由实现按规则生成”，不是待补任务；完整实现按用户要求进入代码仓库，不在计划文档展开。所有任务步骤都有明确文件、命令、期望结果或接口契约。

### 12.3 类型与字段一致性

- `Heading.title/line_num/level/source` 在标题识别、文本切分、建树中一致。
- `extract_research_headings()` 返回的 `meta.skipped_sections` 与 `_manifest.json.skipped_sections` 一致。
- `meta.skip_line_nums` 使用 1-based 行号，并通过 `extract_node_text(..., skip_line_nums=...)` 过滤目录/声明正文。
- 输出节点字段统一为 `title/node_id/line_num/text/summary|prefix_summary/nodes`。
- `convert_one()` 返回字段与 `_manifest.json` 契约一致。
- `_stats.json` 字段与验收脚本一致。

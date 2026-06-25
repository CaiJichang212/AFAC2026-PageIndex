# PDF 转 Markdown 方案（基于 raw 数据集实测特征）

> 本方案基于 [data_analysis/dataset_stats.json](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/dataset_stats.json)、[data_analysis/report.csv](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/report.csv) 与 [data_analysis/markdown_groups/](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/markdown_groups) 的实测统计制定。
>
> 数据来源扫描脚本：[scan_dataset.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/scan_dataset.py)（基于 PyMuPDF / pdfplumber 提取 outline 与每页字符）。

---

## 一、数据集实测画像

> 路径：[data/public_dataset_upload/raw/](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw)

总览（PDF 共 190 份，总页数 11,667，总字符 9,989,318）：

| 分组 | 文件数 | 总页数 | 均页/文件 | 均字符/页 | outline 命中 | text-toc 兜底 | outline 失败 | 备注 |
|---|---:|---:|---:|---:|---:|---:|---:|---|
| financial_contracts | 14 | 4,323 | **308.8** | 935 | 10 | 2 | 2 | 超长合同，多数有书签 |
| financial_reports | 10 | 2,916 | **291.6** | 1,030 | 2 | 4 | 4 | 超长财报，**书签缺失严重** |
| insurance | 16 | 299 | 18.7 | 1,101 | 3 | 1 | 12 | 短篇，绝大多数无书签但文本完整 |
| regulatory | 130 | 3,354 | 25.8 | **555** | 35 | 0 | 95 | 数量多，**单页字符显著偏低，疑似扫描/盖章页** |
| research | 20 | 775 | 38.8 | 974 | 5 | 13 | 2 | 中等长度，目录页可文本解析 |

关键洞察（结论先行）：

1. **超长 PDF 主要集中在 contracts 与 reports**（均页数 280-310，最长 516 页）。
2. **financial_reports 内嵌书签命中率最低（2/10）**，但 avg_chars/页≈1030 表明文本可复制 —— 必须**自建结构目录**，不能依赖 PDF outline。
3. **regulatory 的 avg_chars/页 仅 555**，远低于其他类（900-1100），说明监管附件里存在不少扫描件、签章页、表单页 —— 是**唯一需要规模化 OCR 兜底**的分组。
4. **insurance 95% 没有书签，但单页字符 ~1100**，是典型"可复制文本+无书签"，靠正则识别条款编号即可结构化。
5. **research 的 text-toc 兜底命中 13/20**，说明大多数研报封面后第 2-4 页是可解析的目录页 —— 目录恢复策略稳定。
6. 个别异常文件需单独处理：
   - [regulatory/attachments/csrc_0036_att2.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/attachments/csrc_0036_att2.pdf) — **871 页**超长附件，必须分段处理。
   - [regulatory/attachments/csrc_0008_att1.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/attachments/csrc_0008_att1.pdf) — 394 页，outline 失败。
   - [regulatory/attachments/csrc_0038_att2.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/attachments/csrc_0038_att2.pdf) — 5 页字符数为 0，**纯扫描件**，必须 OCR。
   - insurance 的 [4.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/insurance/4.pdf) 使用 PyPDF2 时报 AES 依赖错误，需用 PyMuPDF 读取（已验证可读）。

---

## 二、整体架构

```text
PDF
 ├─ 0. 分流器 (PyMuPDF)
 │    读取：page_count、is_encrypted、avg_chars_per_page、outline
 │    输出标签：text | scan | hybrid
 │
 ├─ 1. 主解析
 │    text 文档    → PyMuPDF 直接抽 + 自建结构
 │    hybrid 文档  → MinerU 主解析（版面+表格+阅读顺序）
 │    scan 文档    → MinerU OCR（PaddleOCR 后端）
 │
 ├─ 2. 结构重建（关键，最具增量价值）
 │    a. outline 优先
 │    b. 文本目录页解析（参考 scan_dataset.py 已实现的 TOC_LINE_RE）
 │    c. 正则结构化：第X章 / 第X条 / 1.1 / （一）/ ①
 │    d. 表格、图片单独提取并赋 table_id / figure_id
 │
 ├─ 3. 表格保真增强（仅 reports / 含表 contracts）
 │    Camelot lattice / pdfplumber / MinerU 表格
 │    Markdown 表 + CSV 双写
 │
 └─ 4. 落盘 processed_data/
      document.md / pages.jsonl / tables.jsonl / chunks.jsonl / manifest.json
```

分流器伪代码（覆盖率优先，简单可靠）：

```python
def classify(pdf_path: Path) -> str:
    doc = pymupdf.open(pdf_path)
    n = doc.page_count
    chars = sum(len((doc[i].get_text() or "").strip()) for i in range(n))
    avg = chars / max(n, 1)
    if avg < 100:                # 几乎无可复制文本
        return "scan"
    if avg < 500:                # 文本零散，疑似混排扫描页
        return "hybrid"
    return "text"
```

阈值依据：regulatory 的 avg_chars/页≈555 已是分组级最低，**单页低于 100 字符的页**几乎可以判定为扫描页（如 `csrc_0038_att2.pdf`）。

---

## 三、工具选型与定位

| 工具 | 角色 | 适用类别 | 优势 | 局限 |
|---|---|---|---|---|
| **PyMuPDF (fitz)** | 文本/坐标抽取、分流器、TOC、页级缓存 | 全部 | 快、稳定、当前项目已用 | 表格弱、双栏阅读顺序差 |
| **pdfplumber** | 文本/表格抽取、目录页 fallback | reports/insurance/contracts | 表格列识别灵活 | 慢、大文件吃内存 |
| **MinerU** | 主解析器（版面/阅读顺序/表格/OCR） | reports/research/scan-regulatory | 中文金融场景最佳综合，赛题明确允许 | 速度慢、需 GPU 更佳 |
| **Camelot (lattice)** | 财务表格保真 | reports | 线框表格质量高 | 仅适合规整线框表 |
| **PaddleOCR** | OCR 后端 / 备用 | scan-regulatory/insurance 扫描页 | 中文 OCR 强 | 部署稍重 |
| **Marker / Docling** | 备选主解析器 | research（双栏复杂版面） | 输出 Markdown 直接 | 中文金融效果不及 MinerU |

**最终单一工具推荐：MinerU**。理由：

- 覆盖 OCR、版面、阅读顺序、表格、Markdown 输出五项核心能力。
- 中文金融文档（财报/合同/监管）综合质量最佳。
- 赛题规则明确允许（[Task4](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/docs/Task4金融长文本Agent%20%E7%9A%84%E5%8A%A8%E6%80%81%E8%AE%B0%E5%BF%86%E5%8E%8B%E7%BC%A9%E4%B8%8E%E9%AB%98%E6%95%88%E9%97%AE%E7%AD%94%E6%8C%91%E6%88%98.md#L163-L176)）。

**工程稳健组合**：`PyMuPDF (主) + MinerU (复杂/扫描页) + pdfplumber/Camelot (表格保真) + PaddleOCR (扫描兜底)`。

---

## 四、五类 PDF 的分类方案

### 4.1 financial_contracts（金融合同，14 份，均 309 页）

- 实测特征：[financial_contracts.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/markdown_groups/financial_contracts.md)
- outline 命中 10/14（最高的一类），text-toc 兜底 2，失败 2（[text02.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/financial_contracts/text02.pdf)、[text11.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/financial_contracts/text11.pdf)）。
- 超长 + 文本可复制 + 多数有书签 → 结构化最容易。

**推荐方法**：

```text
PyMuPDF 抽文本 + PyMuPDF outline → 一级骨架
 → 正则细化：第X章 / 第X节 / 第X条 / 第X.X条 / （一）（二）/ 1. 1.1 1.1.1
 → 表格密集页（如还款计划表）调用 pdfplumber 抽 CSV
 → text02 / text11 等无 outline 的，使用 text-toc 兜底（scan_dataset.py 已有正则）
```

**不推荐**：对长合同强行用 MinerU 做全量 OCR/版面（多余且慢）。

**chunk 策略**：按"条"切块（保留第几章/第几节路径），跨页拼接同一条款的续段。

---

### 4.2 financial_reports（公司年报，10 份，均 292 页）⭐ 难点最高

- 实测特征：[financial_reports.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/markdown_groups/financial_reports.md)
- **outline 命中仅 2/10**：[byd_2024](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/financial_reports/annual_byd_2024_report.PDF)、[midea_2024](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/financial_reports/annual_midea_2024_report.PDF)。
- 4 份 text-toc 兜底成功，4 份**完全失败**：chinamobile_2025 / cmb_2025 / cscec_2024 / cscec_2025。
- avg_chars/页 ≈ 1030 → 文本型 PDF，但**结构不可直接复用**。
- 含合并资产负债表、利润表、现金流量表、附注（最关键）。

**推荐方法（多阶段）**：

```text
Stage 1 主解析：MinerU → document.md（含版面、阅读顺序、表格识别）
Stage 2 表格保真：
    - 表格密集页（"合并资产负债表"/"合并利润表"/"现金流量表"/"附注"）
    - 用 Camelot lattice → 失败回退 pdfplumber
    - 双写：Markdown 表（给模型读）+ CSV/JSON（精确检索）
Stage 3 结构重建（关键）：
    - 财报有标准节锚点：第一节-第十二节
    - 用正则在 MinerU 输出上重建二级标题
    - 自动给每个章节绑定 page_start / page_end
Stage 4 单位/科目规范化：
    - "单位：元 / 万元 / 百万元 / 港币百万元"提取并写入表格元数据
    - 负数 "(123)" 统一处理为 -123，并保留 raw_text
```

**4 份 outline 失败文件的应对**：

- chinamobile_2025（港股财报）/ cmb_2025 → 借助"第N节"中文标记正则恢复。
- cscec 两份 → 同上 + 表格页特化。

**不推荐**：仅用 PyMuPDF 文本流（合并表跨列严重错位）；仅用 MinerU 而不做 Camelot 表格校验（数值会错位）。

---

### 4.3 insurance（保险条款，16 份，均 19 页）

- 实测特征：[insurance.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/markdown_groups/insurance.md)
- 大多数文档 outline 失败（12/16），但 avg_chars/页 ≈ 1100 → 文本完整、只是无书签。
- [4.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/insurance/4.pdf) PyPDF2 报 AES 错；改用 PyMuPDF 可正常读取。

**推荐方法**：

```text
PyMuPDF 抽文本（避免 PyPDF2 的 AES 依赖问题）
 → 正则识别条款锚点（精确到条/款/项）：
     保险责任 / 责任免除 / 保险金额 / 现金价值 / 等待期 /
     犹豫期 / 宽限期 / 合同解除 / 理赔申请 / 释义
 → 现金价值表、费率表、赔付比例表：pdfplumber 抽 CSV
 → 全部页面输出 page.md + section.md 双层
```

**特殊处理**：insurance 是 Task4 现有 pipeline 已覆盖的领域，沿用 [document_sources.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/src/task4_insurance/document_sources.py#L182-L193) 的 PyMuPDF 抽取，但**新增条款结构化**与**表格 CSV 旁路**。

---

### 4.4 regulatory（监管公文，130 PDF + 6 TXT）

- 实测特征：[regulatory.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/markdown_groups/regulatory.md)
- avg_chars/页 仅 555（远低于其他类）+ 95/130 outline 失败 + 同目录另有 [regulatory/html/](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/html) HTML 原文与 [regulatory/txt/](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/txt) 清洗文本。
- 极端文件：[csrc_0036_att2.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/attachments/csrc_0036_att2.pdf) 871 页（已含 outline 308 项）、[csrc_0038_att2.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/attachments/csrc_0038_att2.pdf) 5 页 0 字符（纯扫描）。

**推荐方法（HTML/TXT 优先 + PDF 分流）**：

```text
A. 优先使用 regulatory/html/*.html
   - 用 html.parser 解析为 Markdown
   - 保留标题/发布时间/正文/附件链接
   - 这是 regulatory 最高质量的入口

B. 使用 regulatory/txt/strict_v3_*.txt
   - 已是结构化清洗文本，直接转 Markdown headings 即可

C. attachments/*.pdf 分流：
   - avg_chars/页 ≥ 500 且短文档（≤ 30 页）：PyMuPDF + 正则结构化
   - avg_chars/页 < 100 或 0：判定 scan，走 MinerU OCR（PaddleOCR 后端）
   - 超长文件（> 200 页，如 csrc_0036_att2 / csrc_0008_att1 / csrc_0032_att1 /
     csrc_0043_att3 / csrc_0055_att2 / csrc_0055_att3）：按章节分段 MinerU，
     每 ≤100 页一段，再合并 manifest
```

**绑定关系**：每个 csrc_XXXX.html 与 csrc_XXXX_attN.pdf 在 manifest 中显式关联（按文件名前缀），便于检索阶段引用。

---

### 4.5 research（研报，20 份，均 39 页）

- 实测特征：[research.md](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/markdown_groups/research.md)
- outline 5 + **text-toc 13** = 18/20 都能恢复目录，仅 [pack2_text02.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/research/pack2_text02.pdf)、[pack2_text07.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/research/pack2_text07.pdf) 失败。
- 典型双栏 + 图表 + 免责声明 + 投资建议 + 风险提示。

**推荐方法**：

```text
MinerU 主解析（关键：阅读顺序还原 + 图表保留 + 双栏处理）
 → outline 优先；否则使用 scan_dataset.py 已实现的 TOC_LINE_RE 兜底
 → 删除/降权页眉页脚、免责声明
 → 保留章节：核心观点 / 投资建议 / 风险提示 / 行业分析 / 公司分析
 → 图表标题与来源（"图X：..." / "表X：..." / "资料来源：..."）作为图表节点
```

特殊情况：

- [pack2_text06.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/research/pack2_text06.pdf) avg_chars/页 仅 238 → 极可能图表为主，必须走 MinerU 而非 PyMuPDF。
- pack2_text14 与 pack2_text20 字符数完全相同 → 可能重复文件，需在 manifest 中去重处理（或仅生成一份并共享）。

---

## 五、输出规范

```text
processed_data/
  {group}/
    {doc_id}/
      document.md        # 主结构化 Markdown（给 Qwen 阅读）
      pages.jsonl        # 每页：{page, text, section, has_table, has_figure}
      tables.jsonl       # 每表：{table_id, page, csv_path, markdown, unit}
      figures.jsonl      # 每图：{figure_id, page, caption, source}
      chunks.jsonl       # 检索切块（带 doc_id/page_range/section_path）
      manifest.json      # 解析器版本、parser、分类、来源 HTML/TXT 绑定、失败页
```

`document.md` 模板：

```markdown
# {文档标题}

<!-- doc_id: {doc_id}; source: {raw_path}; pages: {page_count}; parser: {tool}; ts: {iso} -->

## 第一节 ...
<!-- page_start: 5; page_end: 13 -->

### 一、...
<!-- page: 5 -->

正文……

#### 合并资产负债表
<!-- page: 123; table_id: table_p123_01; unit: 元 -->

| 项目 | 期末 | 期初 |
|---|---:|---:|
| ... | ... | ... |

<!-- table_source: tables/table_p123_01.csv -->
```

---

## 六、按分组的工具组合矩阵

| 分组 | 文档分流 | 主解析 | 表格 | 结构重建 | OCR 兜底 |
|---|---|---|---|---|---|
| financial_contracts | text | **PyMuPDF** | pdfplumber（少量） | outline + text-toc + 条款正则 | 否 |
| financial_reports | text/hybrid | **MinerU** | **Camelot + pdfplumber** | 节正则 + page 锚定 | 否 |
| insurance | text | **PyMuPDF** | pdfplumber（现金价值表） | 条款正则 | 极少 |
| regulatory | text+scan 混合 | HTML/TXT 优先 → PyMuPDF → **MinerU** | pdfplumber | 章节正则 + HTML 元信息 | **是（PaddleOCR）** |
| research | hybrid | **MinerU** | pdfplumber | outline + text-toc | 否 |

---

## 七、按"难点诉求"的最佳路线

> 用户特别提出的三个难点 →

### 7.1 超长 PDF（数百页）

- 实测最长 871 页（regulatory）、516 页（contracts）、392 页（reports）。
- 推荐路线：
  1. **不要一次性 OCR/版面整本**，按 outline / 章节 / 固定步长（80-100 页）分段。
  2. PyMuPDF 抽页文本作为"骨架索引"，MinerU 只处理结构密集或扫描段。
  3. 输出 manifest 记录每段 `page_start/page_end/parser`，供 Qwen 阶段做证据回溯。
- 标杆样本：[csrc_0036_att2.pdf](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/public_dataset_upload/raw/regulatory/attachments/csrc_0036_att2.pdf)（871 页，已有 outline 308 项 → 直接按 outline 切段）。

### 7.2 大量表格的公司财报

- 实测：reports 总 2,916 页，单页字符 ~1030，**outline 命中仅 2/10**。
- 推荐路线（双轨表格保真）：
  1. MinerU 输出版面化 Markdown，含基础表格。
  2. **再以 Camelot lattice 重抽**关键页（合并资产负债表/利润表/现金流量表）；失败回退 pdfplumber。
  3. 表格双写：Markdown（给模型）+ CSV/JSON（精确字段检索）。
  4. 单位/币种从表头或上文片段抽取，写入 table metadata。
- 检索期：表格 chunk 必须保留**原表 Markdown** 而非"自然语言化"，避免数值错位。

### 7.3 复杂排版的研究报告

- 实测：research 双栏 + 图表为主，pack2_text06 单页字符仅 238。
- 推荐路线：
  1. **必须用版面模型**（MinerU 首选，Docling/Marker 备选），不能仅靠 PyMuPDF。
  2. 目录恢复优先用 scan_dataset 的 text-toc 解析（在 research 上命中率 65%）。
  3. 图表保留 caption + 来源，方便后续视觉问答或回溯。
  4. 删除/降权页眉、页脚、免责声明，避免污染检索召回。

---

## 八、实施步骤（建议路线图）

1. **沿用现有分流**：复用 [scan_dataset.py](file:///Users/lzc/TNTprojectZ/AprojectZ/AFAC2026-PageIndex/data/data_analysis/scan_dataset.py) 已生成的 `dataset_stats.json`，按 `outline_method / avg_chars_per_page` 自动给每份 PDF 打标签。
2. **先做 text 类（占绝大多数）**：用 PyMuPDF + 正则跑通 contracts / insurance / 大部分 research；产出 v1 Markdown。
3. **接入 MinerU**：处理 financial_reports + 难解 research + 长 regulatory；产出 v2 Markdown。
4. **表格强化**：对 reports 关键表格页加 Camelot/pdfplumber；产出 tables.jsonl。
5. **OCR 兜底**：对 regulatory 中 avg_chars/页 < 100 的页跑 PaddleOCR（含 csrc_0038_att2 等）。
6. **统一落盘** `processed_data/`，写 manifest，供 Task4 PageIndex 索引层消费。
7. **抽样回归**：对每组随机抽 2 份做人工校验（重点：财报表格数值、合同条款编号、研报阅读顺序）。

---

## 九、最终结论

- **一句话推荐**：**PyMuPDF 做分流与文本骨架，MinerU 做复杂版面/扫描/财报主解析，Camelot+pdfplumber 做财报表格保真，PaddleOCR 做扫描兜底**。
- **如果只能选一个工具**：选 **MinerU**（覆盖度最广，符合赛题规则）。
- **数据集最大的工程风险**：financial_reports 书签缺失 + 表格数值保真；regulatory 扫描页与超长附件。这两点是本方案的优化重点。

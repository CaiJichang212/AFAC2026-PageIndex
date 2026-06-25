# PageIndex 从 Markdown 构建结构化索引数据集流程梳理

PageIndex 中处理 Markdown 文档的入口是 [page_index_md.py](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py) 中的 `md_to_tree()` 函数，CLI 入口是 [run_pageindex.py](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/run_pageindex.py#L82-L132)。整体流程与 PDF 路径不同——Markdown 不依赖 LLM 解析 TOC，而是直接基于 Markdown 标题语法（`#`~`######`）做确定性切分，再按需调用 LLM 生成摘要/描述。

## 一、整体调用链

```
run_pageindex.py (--md_path)
   └─> ConfigLoader.load()           # 合并 config.yaml 默认值与 CLI 参数
   └─> asyncio.run(md_to_tree(...)) # 主入口 [page_index_md.py:243]
          └─> 返回 {doc_name, line_count, structure}
   └─> json.dump → results/<md_name>_structure.json
```

## 二、md_to_tree 的核心处理步骤

[md_to_tree](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L243-L300) 按顺序完成以下 6 步：

### 1. 读取 Markdown 并切分节点（基于标题正则）
[extract_nodes_from_markdown](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L32-L59)
- 用正则 `^(#{1,6})\s+(.+)$` 匹配 ATX 风格标题；
- 通过 `in_code_block` 状态机跳过 ``` 代码块内的伪标题，避免误判；
- 输出 `node_list`（含 `node_title`、`line_num`）与 `markdown_lines`。

### 2. 为每个节点抽取正文文本
[extract_node_text_content](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L62-L87)
- 复读每行重新解析出 `level`（`#` 的数量）；
- 以"下一个标题行 - 1"为终点，切出当前节点 `[start_line, end_line]` 范围的 `text`。
- 此时节点是扁平列表，每个节点带有 `title / line_num / level / text`。

### 3. （可选）树稀疏化 tree thinning
仅当 `if_thinning=True` 时触发，由两步组成：

a) [update_node_list_with_text_token_count](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L89-L132)：从叶子向根累加，给每个节点填入 `text_token_count`（自身 + 所有后代文本的总 token 数）。

b) [tree_thinning_for_index](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L135-L187)：若某节点总 token 数 < `min_node_token`，则把它的所有后代文本合并进该节点的 `text`，并把这些后代从列表中删除。效果是「过小的子节点合并到父节点」，使最终的索引节点粒度不低于阈值（CLI 默认 5000，见 [run_pageindex.py:36](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/run_pageindex.py#L36)）。

### 4. 由扁平节点构建树
[build_tree_from_nodes](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L190-L221)
- 维护一个 `stack`，元素为 `(tree_node, level)`；
- 遇到新节点时，把栈顶 `level >= current_level` 的全部弹出，相当于找到最近的更高级祖先；
- 栈空则挂为根节点，否则 `append` 到栈顶节点的 `nodes` 子列表；
- 同时分配自增的 `node_id`（`0001`、`0002`…，4 位补零）。

随后 [clean_tree_for_output](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L224-L240) 去掉 `level` 字段、递归去除空 `nodes`。

### 5. 补充 node_id（默认开启）
若 `if_add_node_id == 'yes'`，调用 [write_node_id](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L132-L142)（DFS 先序遍历重新编号，覆盖 build 阶段的临时 id，保证稳定）。

### 6. 格式化字段 + 可选摘要 / 文档描述
[format_structure](file:///data/liyc/test/AFAC2026-PageIndex/open_projects
        
          
# PageIndex 从 Markdown 构建结构化索引数据集流程梳理

PageIndex 中处理 Markdown 的入口是 [page_index_md.py](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py) 中的 `md_to_tree` 异步函数，由 [run_pageindex.py](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/run_pageindex.py#L111-L121) 在 `--md_path` 分支调用。它通过解析 Markdown 的标题语法（`#`），把扁平文本转换为层级化、可检索的树形结构 JSON。

## 一、整体调用链

```
md_to_tree()
   ├─ 读取 .md 文件内容
   ├─ extract_nodes_from_markdown()     # 1. 扫描标题，得到节点列表 + 行号
   ├─ extract_node_text_content()       # 2. 按行区间切分各节点正文
   ├─ [可选] update_node_list_with_text_token_count() + tree_thinning_for_index()  # 3. 稀疏化
   ├─ build_tree_from_nodes()           # 4. 栈式构建树
   ├─ [可选] write_node_id()            # 5. 写入 node_id
   ├─ [可选] generate_summaries_for_structure_md() / generate_doc_description()  # 6. 生成摘要/文档描述
   ├─ format_structure()                # 7. 字段排序与清理
   └─ 返回 {doc_name, line_count, structure[, doc_description]}
```

## 二、各阶段详解

### 1. 扫描标题，提取节点 — [extract_nodes_from_markdown](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L32-L59)
- 用正则 `r'^(#{1,6})\s+(.+)$'` 匹配 1~6 级 ATX 标题。
- 维护 `in_code_block` 状态，遇到 ```` ``` ```` 翻转，**确保代码块内的 `#` 不被误判为标题**。
- 输出 `node_list`（含 `node_title`、`line_num`）和 `markdown_lines`。

### 2. 切分节点正文 — [extract_node_text_content](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L62-L87)
- 根据标题的 `#` 数量确定 `level`。
- 每个节点的 `text` = 从当前标题行到下一个标题行之间的所有内容（`\n`.join）。
- 至此得到扁平的"节点 + 层级 + 文本"列表。

### 3. （可选）稀疏化 Thinning — [update_node_list_with_text_token_count](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L89-L132) + [tree_thinning_for_index](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L135-L187)
- 仅当 `if_thinning=True` 时触发（`--if-thinning yes`）。
- `update_node_list_with_text_token_count`：**自底向上**累加每个节点的自身文本 + 所有子孙文本，计算 `text_token_count`（用 litellm 计 token）。
- `tree_thinning_for_index`：对 `text_token_count < min_node_token`（默认 5000）的过小节点，将其子孙文本合并进父节点 `text`，并从列表中移除这些子孙——避免生成过多碎片化的小节点。

### 4. 栈式构建树 — [build_tree_from_nodes](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L190-L221)
- 维护一个 `(tree_node, level)` 的栈。
- 对每个节点：弹出栈顶所有 `level >= current_level` 的元素（回到合适的父级），然后挂到栈顶的 `nodes` 下（或作为根节点）。
- 顺带分配 `node_id`（`str(counter).zfill(4)`，如 `0001`）——注意此处分配会被后续 `write_node_id` 覆盖，最终以 DFS 序为准。

### 5. （可选）写入 node_id — [write_node_id](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L132-L142)
- 当 `if_add_node_id == 'yes'`（默认 yes）时调用。
- 以深度优先遍历，递增分配 `0000`、`0001`、`0002` …，保证子节点 id 紧随父节点。

### 6. （可选）生成摘要与文档描述 — [generate_summaries_for_structure_md](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L19-L29)
- 当 `if_add_node_summary == 'yes'` 时触发。
- [get_node_summary](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/page_index_md.py#L10-L16)：若节点文本 token 数 < `summary_token_threshold`（默认 200），直接用原文做摘要；否则调用 LLM（[generate_node_summary](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L578-L586)）生成摘要。
- **区分叶子节点与非叶子节点**：叶子写 `summary` 字段，非叶子写 `prefix_summary` 字段（仅用其前导文本做摘要）。
- 所有节点用 `asyncio.gather` 并发生成。
- 若 `if_add_doc_description == 'yes'`，再用 [create_clean_structure_for_description](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L599-L619) 剥离 `text` 等冗余字段，交给 [generate_doc_description](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L622-L631) 生成一句话文档描述。

### 7. 字段格式化与裁剪 — [format_structure](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L640-L651) + [reorder_dict](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/pageindex/utils.py#L634-L637)
- 按 `order` 列表重排每个节点的 key 顺序。
- 递归处理时，若 `nodes` 为空则 pop 掉，保持输出干净。
- 根据 `if_add_node_text` 决定是否在最终输出中保留 `text` 字段（生成摘要时临时需要，但最终可去除）。

## 三、最终输出结构

返回字典，关键字段：

| 字段 | 说明 |
|------|------|
| `doc_name` | `.md` 文件名（去扩展名） |
| `line_count` | Markdown 总行数 |
| `doc_description` | （可选）LLM 生成的一句话文档描述 |
| `structure` | 树形结构数组，每个节点含 `title` / `node_id` / `line_num` / `summary` / `prefix_summary` / `text` / `nodes` |

注意：MD 路径产出的节点**没有** `start_index`/`end_index`（那是 PDF 路径独有的页码索引），取而代之的是 `line_num`，用于回溯 Markdown 行位置。

## 四、与 PDF 路径的关键差异

| 维度 | Markdown (`page_index_md.py`) | PDF (`page_index.py`) |
|------|-------------------------------|------------------------|
| 分割依据 | `#` 标题语法（正则） | LLM 推断 TOC + 页码对齐 |
| 位置标识 | `line_num`（行号） | `start_index`/`end_index`（物理页码） |
| 是否需 LLM | 仅摘要/描述阶段需要 | TOC 检测、抽取、校验、修复全程需要 |
| 是否稀疏化 | 可选 `--if-thinning` | 通过 `process_large_node_recursively` 递归细分大节点 |
| 校验机制 | 无 | `verify_toc` + `fix_incorrect_toc_with_retries` 反复修正 |

## 五、CLI 调用示例

参考 [run_pageindex.py](file:///data/liyc/test/AFAC2026-PageIndex/open_projects/PageIndex/run_pageindex.py#L82-L132)：

```bash
python run_pageindex.py \
  --md_path examples/documents/cognitive-load.md \
  --model gpt-4.1 \
  --if-thinning yes \
  --thinning-threshold 5000 \
  --if-add-node-summary yes \
  --summary-token-threshold 200
```

结果会保存到 `./results/<md_name>_structure.json`。

## 总结

PageIndex 的 Markdown 索引构建走的是**"纯结构解析 + 可选 LLM 增强"**的轻量路线：先用正则可靠地切出标题层级和文本区间，用栈构建树，再按需做稀疏化、编号、摘要、文档描述。相比 PDF 路径依赖大量 LLM 调用做 TOC 推断与页码对齐，MD 路径确定性高、速度快，LLM 仅在摘要/描述阶段介入以丰富检索语义。
        检测到你的网络发生了变化，请网络稳定后重试 (975)
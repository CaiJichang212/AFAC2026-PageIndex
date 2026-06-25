"""把 insurance Markdown 数据集转换为 PageIndex 风格的结构化索引树。

纯规则实现，不调用 LLM。详见
docs/superpowers/plans/2026-06-25-pageidex-md-insurance.md。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

# 设计 §1 固定高价值关键词
FIXED_KEYWORDS: set[str] = {
    "身故保险金",
    "养老保险金",
    "养老年金",
    "保险责任",
    "责任免除",
    "等待期",
    "免赔额",
    "保险金计算方法",
    "赔付比例",
    "费用补偿",
    "补偿原则",
    "现金价值",
    "保单贷款",
    "退保",
    "犹豫期",
    "宽限期",
    "效力中止",
    "特定药品",
    "施救费用",
    "伤残",
    "营运交通工具",
    "个人账户价值",
}


def load_question_keywords(questions_path: Path) -> set[str]:
    """返回固定词表 ∪ 赛题文本中出现的固定词表项。

    固定词表为全集；额外从 questions 中确认哪些固定词确实被赛题引用，
    便于后续统计覆盖。结果始终包含完整固定词表。
    """
    keywords = set(FIXED_KEYWORDS)
    questions_path = Path(questions_path)
    if not questions_path.exists():
        return keywords
    data = json.loads(questions_path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        data = [data]
    for item in data:
        if not isinstance(item, dict):
            continue
        text = str(item.get("question", ""))
        options = item.get("options") or {}
        if isinstance(options, dict):
            text += "".join(str(v) for v in options.values())
        for kw in FIXED_KEYWORDS:
            if kw in text:
                keywords.add(kw)
    return keywords


def preprocess_markdown(text: str) -> list[str]:
    """行保留式清洗：不删行，只做行内替换，返回与 text.split('\\n') 等长的行列表。

    - 图片 `![...](...)` 去除（保留同行其余文本）。
    - `<sup>`/`<sub>` 去标签、留内部文本。
    - 全角空格转半角；连续空白规整为单空格；去行首尾空白。
    """
    out: list[str] = []
    for line in text.split("\n"):
        line = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", line)
        line = re.sub(r"</?sup[^>]*>", "", line)
        line = re.sub(r"</?sub[^>]*>", "", line)
        line = line.replace("\u3000", " ")
        line = re.sub(r"[ \t]+", " ", line)
        out.append(line.strip())
    return out


def main(argv: list[str] | None = None) -> int:
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

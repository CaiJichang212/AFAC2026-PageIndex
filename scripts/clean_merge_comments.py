"""清理所有 md 文件中的合并注释，例如：
<!-- 第 1/2 部分 -->
<!-- 警告：第 1 部分缺失 -->
"""
import re
from pathlib import Path

MD_DIR = Path("data/public_dataset_upload/md")

# 匹配 <!-- 第 X/Y 部分 --> 或 <!-- 警告：第 X 部分缺失 --> 这类注释
pattern = re.compile(r"<!--\s*(第|警告：)\s*\d+(/\d+)?\s*部分.*?-->\s*\n?", re.DOTALL)


def clean_file(md_path: Path) -> bool:
    """清理单个文件中的合并注释。"""
    content = md_path.read_text(encoding="utf-8")
    cleaned = pattern.sub("", content)

    if content != cleaned:
        md_path.write_text(cleaned, encoding="utf-8")
        return True
    return False


def main() -> None:
    md_files = list(MD_DIR.rglob("*.md"))
    print(f"找到 {len(md_files)} 个 md 文件")

    cleaned_count = 0
    for md_path in md_files:
        if clean_file(md_path):
            print(f"  [cleaned] {md_path}")
            cleaned_count += 1

    print(f"\n完成！共清理 {cleaned_count} 个文件")


if __name__ == "__main__":
    main()

"""使用 MinerU 精准解析 API（vlm 模型）批量将 research PDF 转换为 Markdown。

使用方法：
    # token 已配置在项目根目录 .env，变量名 MinerU_TOKEN
    python scripts/pdf2md.py

可选参数：
    --src   原始 PDF 目录（默认 data/public_dataset_upload/raw/research）
    --dst   输出 Markdown 目录（默认 data/public_dataset_upload/md/research）
    --batch 单批次上传文件数量上限（API 限制 ≤ 50，默认 20）
    --token MinerU API token（默认从 .env / 环境变量 MinerU_TOKEN 读取，
            兼容 MINERU_TOKEN）
    --overwrite 已存在的输出 markdown 也重新解析
"""
from __future__ import annotations

import argparse
import io
import os
import sys
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

import requests
from dotenv import load_dotenv

# 加载项目根目录 .env（脚本位于 scripts/ 下，故向上一级）
load_dotenv(Path(__file__).resolve().parent.parent / ".env")
# 兼容当前工作目录下的 .env
load_dotenv()


def _read_token_from_env() -> str:
    """按优先级读取 MinerU token 环境变量。"""
    for key in ("MinerU_TOKEN", "MINERU_TOKEN", "mineru_token"):
        val = os.environ.get(key)
        if val:
            return val.strip()
    return ""

# ---------- 常量 ----------
MINERU_BASE = "https://mineru.net/api/v4"
BATCH_UPLOAD_URL = f"{MINERU_BASE}/file-urls/batch"
BATCH_RESULT_URL = f"{MINERU_BASE}/extract-results/batch"

DEFAULT_SRC = Path("data/public_dataset_upload/raw/research")
DEFAULT_DST = Path("data/public_dataset_upload/md/research")
MAX_BATCH_SIZE = 50  # MinerU 单次上传申请上限
POLL_INTERVAL = 10   # 轮询间隔（秒）
POLL_TIMEOUT = 60 * 60  # 单批轮询最长时间（秒）


@dataclass
class UploadItem:
    pdf_path: Path
    file_name: str          # 上传时使用的文件名（带 .pdf 后缀）
    data_id: str            # 业务 ID，用于回查映射
    md_target: Path         # 输出 Markdown 路径


def _make_session(token: str) -> requests.Session:
    sess = requests.Session()
    sess.headers.update(
        {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {token}",
            "Accept": "*/*",
        }
    )
    return sess


def _iter_pdfs(src_dir: Path) -> list[Path]:
    pdfs = sorted(
        [p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf"]
    )
    if not pdfs:
        raise FileNotFoundError(f"未在 {src_dir} 找到 PDF 文件")
    return pdfs


def _plan_items(pdfs: Iterable[Path], dst_dir: Path, overwrite: bool) -> list[UploadItem]:
    items: list[UploadItem] = []
    for pdf in pdfs:
        target = dst_dir / f"{pdf.stem}.md"
        if target.exists() and not overwrite:
            print(f"[skip] {pdf.name} -> 已存在 {target.relative_to(Path.cwd())}")
            continue
        items.append(
            UploadItem(
                pdf_path=pdf,
                file_name=pdf.name,
                data_id=pdf.stem,
                md_target=target,
            )
        )
    return items


def _request_upload_urls(sess: requests.Session, items: list[UploadItem]) -> tuple[str, list[str]]:
    """申请批量上传链接，返回 (batch_id, urls)"""
    payload = {
        "model_version": "vlm",
        "files": [{"name": it.file_name, "data_id": it.data_id} for it in items],
    }
    resp = sess.post(BATCH_UPLOAD_URL, json=payload, timeout=60)
    resp.raise_for_status()
    body = resp.json()
    if body.get("code") != 0:
        raise RuntimeError(f"申请上传链接失败: {body}")
    return body["data"]["batch_id"], body["data"]["file_urls"]


def _upload_files(items: list[UploadItem], urls: list[str]) -> None:
    if len(items) != len(urls):
        raise RuntimeError(f"上传链接数量({len(urls)})与文件数量({len(items)})不一致")
    for it, url in zip(items, urls):
        with open(it.pdf_path, "rb") as f:
            # 注意：上传 OSS 不需要带 Authorization / Content-Type
            put = requests.put(url, data=f, timeout=600)
        if put.status_code not in (200, 201):
            raise RuntimeError(
                f"文件上传失败 {it.file_name} -> HTTP {put.status_code}: {put.text[:200]}"
            )
        print(f"[upload] {it.file_name} OK")


def _poll_batch(sess: requests.Session, batch_id: str) -> dict[str, dict]:
    """轮询直到全部任务结束，返回 {data_id: extract_result_dict}"""
    url = f"{BATCH_RESULT_URL}/{batch_id}"
    start = time.time()
    done_states = {"done", "failed"}
    last_status_line = ""
    while True:
        resp = sess.get(url, timeout=60)
        resp.raise_for_status()
        body = resp.json()
        if body.get("code") != 0:
            raise RuntimeError(f"查询批任务失败: {body}")
        results = body["data"].get("extract_result", []) or []
        # 优先用 data_id 做 key（提交时已设置 = pdf.stem）
        by_id: dict[str, dict] = {}
        for item in results:
            key = item.get("data_id") or Path(item.get("file_name", "")).stem
            by_id[key] = item

        states = [r.get("state", "?") for r in results]
        line = (
            f"[poll] batch={batch_id} elapsed={int(time.time()-start)}s "
            f"states={dict((s, states.count(s)) for s in sorted(set(states)))}"
        )
        if line != last_status_line:
            print(line)
            last_status_line = line

        if results and all(r.get("state") in done_states for r in results):
            return by_id

        if time.time() - start > POLL_TIMEOUT:
            raise TimeoutError(
                f"轮询超时（{POLL_TIMEOUT}s），batch_id={batch_id}，请稍后手动查询"
            )
        time.sleep(POLL_INTERVAL)


def _download_md_from_zip(zip_url: str) -> str:
    """下载解析结果 zip，提取 full.md 文本"""
    r = requests.get(zip_url, timeout=600)
    r.raise_for_status()
    with zipfile.ZipFile(io.BytesIO(r.content)) as zf:
        # 优先 full.md，否则取任意 .md
        names = zf.namelist()
        target = None
        for n in names:
            if n.endswith("full.md"):
                target = n
                break
        if target is None:
            for n in names:
                if n.lower().endswith(".md"):
                    target = n
                    break
        if target is None:
            raise RuntimeError(f"zip 中未找到 markdown 文件: {names}")
        return zf.read(target).decode("utf-8", errors="replace")


def _save_markdown(md_text: str, target: Path) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(md_text, encoding="utf-8")


def process_batch(sess: requests.Session, items: list[UploadItem]) -> None:
    print(f"\n== 提交批次：{len(items)} 个文件 ==")
    batch_id, urls = _request_upload_urls(sess, items)
    print(f"[batch] id={batch_id}")
    _upload_files(items, urls)
    results_by_id = _poll_batch(sess, batch_id)

    succeeded = 0
    failed: list[str] = []
    for it in items:
        info = results_by_id.get(it.data_id)
        if info is None:
            failed.append(f"{it.file_name}（未返回结果）")
            continue
        state = info.get("state")
        if state != "done":
            failed.append(f"{it.file_name}（state={state}, err={info.get('err_msg')}）")
            continue
        zip_url = info.get("full_zip_url")
        if not zip_url:
            failed.append(f"{it.file_name}（缺少 full_zip_url）")
            continue
        try:
            md_text = _download_md_from_zip(zip_url)
            _save_markdown(md_text, it.md_target)
            print(f"[done] {it.file_name} -> {it.md_target}")
            succeeded += 1
        except Exception as exc:  # noqa: BLE001
            failed.append(f"{it.file_name}（下载/保存失败: {exc}）")

    print(f"\n批次完成：成功 {succeeded}/{len(items)}")
    if failed:
        print("失败列表：")
        for line in failed:
            print(f"  - {line}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--src", type=Path, default=DEFAULT_SRC)
    parser.add_argument("--dst", type=Path, default=DEFAULT_DST)
    parser.add_argument("--batch", type=int, default=20)
    parser.add_argument("--token", type=str, default=_read_token_from_env())
    parser.add_argument("--overwrite", action="store_true")
    args = parser.parse_args()

    if not args.token:
        print(
            "[error] 未提供 MinerU token：请在项目根目录 .env 中配置 MinerU_TOKEN，"
            "或通过 --token 显式传入",
            file=sys.stderr,
        )
        return 2
    if args.batch <= 0 or args.batch > MAX_BATCH_SIZE:
        print(f"[error] --batch 必须在 1..{MAX_BATCH_SIZE} 之间", file=sys.stderr)
        return 2
    if not args.src.exists():
        print(f"[error] 源目录不存在：{args.src}", file=sys.stderr)
        return 2

    pdfs = _iter_pdfs(args.src)
    items = _plan_items(pdfs, args.dst, args.overwrite)
    if not items:
        print("没有需要处理的文件（全部已存在，使用 --overwrite 可强制重跑）")
        return 0

    sess = _make_session(args.token)

    # 切分为多个批次（每批 ≤ args.batch）
    for i in range(0, len(items), args.batch):
        chunk = items[i : i + args.batch]
        try:
            process_batch(sess, chunk)
        except Exception as exc:  # noqa: BLE001
            print(f"[batch-error] {exc}", file=sys.stderr)
            # 继续下一个批次

    return 0


if __name__ == "__main__":
    sys.exit(main())

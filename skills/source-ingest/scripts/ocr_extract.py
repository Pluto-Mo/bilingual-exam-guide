#!/usr/bin/env python3
"""云端 PaddleOCR 版面解析提取脚本（零第三方依赖，仅用 Python 标准库）。

用途：
  将 raw/ 下的 PDF 或图片通过用户配置的云端 PaddleOCR Layout Parsing API
  高保真还原为带页码锚点的 Markdown，输出至 output/parsed/。

配置（读取环境变量或项目根目录 .env）：
  PADDLE_OCR_API_URL  云端版面解析接口地址
  PADDLE_OCR_TOKEN    用户自己的 API Token（脚本绝不打印该值）
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Tuple

SUPPORTED_EXTS = {".pdf", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff"}


def load_dotenv(env_path: Path) -> Dict[str, str]:
    """轻量读取 .env 文件，不覆盖已有环境变量。"""
    loaded: Dict[str, str] = {}
    if not env_path.is_file():
        return loaded
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            loaded[key] = val
    return loaded


def get_config(repo_root: Path) -> Tuple[str, str]:
    dotenv = load_dotenv(repo_root / ".env")
    url = os.environ.get("PADDLE_OCR_API_URL") or dotenv.get("PADDLE_OCR_API_URL", "")
    token = os.environ.get("PADDLE_OCR_TOKEN") or dotenv.get("PADDLE_OCR_TOKEN", "")
    return url.strip(), token.strip()


def collect_files(target: Path) -> List[Path]:
    if target.is_file():
        return [target] if target.suffix.lower() in SUPPORTED_EXTS else []
    if not target.is_dir():
        return []
    files = [
        p for p in sorted(target.rglob("*"))
        if p.is_file() and p.suffix.lower() in SUPPORTED_EXTS
    ]
    return files


def extract_pages_from_response(data: Dict[str, Any]) -> List[Tuple[int, str]]:
    """兼容飞桨 AI Studio Layout Parsing (PP-StructureV3) 及通用响应格式。"""
    pages: List[Tuple[int, str]] = []
    result = data.get("result") if isinstance(data.get("result"), dict) else data

    # 1. PaddleOCR Layout Parsing 标准格式：layoutParsingResults 列表
    layout_results = result.get("layoutParsingResults")
    if isinstance(layout_results, list):
        for idx, item in enumerate(layout_results, start=1):
            md_obj = item.get("markdown", {}) if isinstance(item, dict) else {}
            text = md_obj.get("text", "") if isinstance(md_obj, dict) else str(md_obj)
            pages.append((idx, text.strip()))
        return pages

    # 2. 通用 pages 列表格式
    raw_pages = result.get("pages")
    if isinstance(raw_pages, list):
        for idx, item in enumerate(raw_pages, start=1):
            if isinstance(item, dict):
                text = item.get("markdown") or item.get("text") or ""
                page_no = int(item.get("page", idx))
                pages.append((page_no, str(text).strip()))
            else:
                pages.append((idx, str(item).strip()))
        return pages

    # 3. 单段 markdown / text 响应
    single = result.get("markdown") or result.get("text") or ""
    if isinstance(single, dict):
        single = single.get("text", "")
    if single:
        pages.append((1, str(single).strip()))
    return pages


def call_paddle_ocr(file_path: Path, api_url: str, token: str, timeout: int = 180) -> List[Tuple[int, str]]:
    file_bytes = file_path.read_bytes()
    file_b64 = base64.b64encode(file_bytes).decode("ascii")
    file_type = 0 if file_path.suffix.lower() == ".pdf" else 1

    payload = json.dumps({
        "file": file_b64,
        "fileType": file_type,
        "useDocOrientationClassify": False,
        "useDocUnwarping": False,
        "useChartRecognition": True,
    }).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Authorization": f"token {token}",
    }
    req = urllib.request.Request(api_url, data=payload, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    data = json.loads(body)
    return extract_pages_from_response(data)


def render_markdown(source_name: str, pages: List[Tuple[int, str]]) -> str:
    blocks = [
        f"---",
        f"source: {source_name}",
        f"extracted_by: paddleocr-cloud",
        f"pages: {len(pages)}",
        f"---",
        "",
    ]
    for page_no, text in pages:
        blocks.append(f"<!-- source: {source_name} | p.{page_no} -->")
        blocks.append(f"## Page {page_no}")
        blocks.append("")
        blocks.append(text if text else "⚠️ 本页未识别到文本内容，请核对原文件。")
        blocks.append("")
    return "\n".join(blocks).rstrip() + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="云端 PaddleOCR 高保真 PDF/图片提取工具")
    parser.add_argument("target", help="待处理的文件或目录（如 raw/past-exams）")
    parser.add_argument("--out", default="output/parsed", help="Markdown 输出目录（默认 output/parsed）")
    parser.add_argument("--dry-run", action="store_true", help="只检查配置与待处理文件，不发起请求")
    parser.add_argument("--force", action="store_true", help="覆盖已存在的同名输出文件")
    args = parser.parse_args()

    repo_root = Path.cwd()
    api_url, token = get_config(repo_root)
    files = collect_files(Path(args.target))

    url_ok = bool(api_url and "your-paddleocr-endpoint" not in api_url)
    token_ok = bool(token and token != "your_api_token_here")

    if args.dry_run:
        summary = {
            "paddle_ocr_url_configured": url_ok,
            "paddle_ocr_token_configured": token_ok,
            "files_found": [str(f) for f in files],
            "output_dir": args.out,
        }
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0 if (url_ok and token_ok) else 1

    if not (url_ok and token_ok):
        print(
            "错误：尚未配置云端 PaddleOCR。请复制 .env.example 为 .env 并填入 PADDLE_OCR_API_URL 和 PADDLE_OCR_TOKEN。",
            file=sys.stderr,
        )
        return 2

    if not files:
        print(f"未在 {args.target} 中找到支持的 PDF 或图片文件。", file=sys.stderr)
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    failed = 0
    for fpath in files:
        out_file = out_dir / f"{fpath.stem}.md"
        if out_file.exists() and not args.force:
            print(f"[skip] 已存在：{out_file}（加 --force 可重新提取）")
            continue
        try:
            pages = call_paddle_ocr(fpath, api_url, token)
            if not pages:
                print(f"[warn] {fpath} 未解析出页面内容", file=sys.stderr)
                failed += 1
                continue
            out_file.write_text(render_markdown(fpath.name, pages), encoding="utf-8")
            print(f"[ok] {fpath} -> {out_file} ({len(pages)} pages)")
        except urllib.error.HTTPError as exc:
            print(f"[err] {fpath} HTTP {exc.code}: {exc.reason}", file=sys.stderr)
            failed += 1
        except Exception as exc:  # noqa: BLE001
            print(f"[err] {fpath}: {exc}", file=sys.stderr)
            failed += 1

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

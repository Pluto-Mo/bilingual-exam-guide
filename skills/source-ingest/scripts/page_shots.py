#!/usr/bin/env python3
"""从 PDF 裁出一道题的原卷截图（PNG），供考点地图和题卡引用。

    page_shots.py <pdf> --page 2 --from "Question 4" --to "Question 5" --out output/html/shots/q4.png
    page_shots.py <pdf> --page 2 --crop 0.25:0.60 --out ...     # 按页面高度比例手动裁
    page_shots.py <pdf> --page 2 --out ...                       # 整页

依赖 poppler 的 pdftoppm / pdftotext（macOS：brew install poppler）。只读取 PDF，输出必须在 raw/ 之外。
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from html import unescape
from pathlib import Path
from typing import List, Optional, Tuple

WORD_RE = re.compile(r'<word xMin="([\d.]+)" yMin="([\d.]+)" xMax="([\d.]+)" yMax="([\d.]+)">(.*?)</word>')
PAGE_RE = re.compile(r'<page width="([\d.]+)" height="([\d.]+)">')
MARGIN = 0.012  # 上下各留一点页面高度，避免贴着字裁

Word = Tuple[float, float, str]  # yMin, yMax, text


def parse_bbox(xhtml: str) -> Tuple[float, List[Word]]:
    """解析 pdftotext -bbox 的输出，返回（页高，按阅读顺序的词）。"""
    page = PAGE_RE.search(xhtml)
    height = float(page.group(2)) if page else 0.0
    words = [(float(m.group(2)), float(m.group(4)), unescape(m.group(5))) for m in WORD_RE.finditer(xhtml)]
    return height, words


def _norm(text: str) -> str:
    return re.sub(r"\s+", "", text).lower()


def find_anchor(words: List[Word], phrase: str, start: int = 0) -> Optional[int]:
    """在词序列里找到 phrase 开头所在的词下标（忽略空白与大小写）。"""
    target = _norm(phrase)
    if not target:
        return None
    for i in range(start, len(words)):
        joined = ""
        for j in range(i, min(i + 40, len(words))):
            joined += _norm(words[j][2])
            if joined.startswith(target):
                return i
            if not target.startswith(joined):
                break
    return None


def crop_range(height: float, words: List[Word], start: str, end: str) -> Optional[Tuple[float, float]]:
    """返回 (top, bottom)，都是页面高度的比例；定位不到 start 时返回 None。"""
    if not height or not words:
        return None
    first = find_anchor(words, start) if start else 0
    if first is None:
        return None
    top = words[first][0]
    last = find_anchor(words, end, first + 1) if end else None
    if last is not None:
        bottom = words[last][0]
    else:
        bottom = max(w[1] for w in words[first:])
    top_ratio = max(0.0, top / height - MARGIN)
    bottom_ratio = min(1.0, bottom / height + (0 if last is not None else MARGIN))
    if bottom_ratio <= top_ratio:
        return None
    return top_ratio, bottom_ratio


def parse_crop(value: str) -> Tuple[float, float]:
    top, _, bottom = value.partition(":")
    a, b = float(top), float(bottom)
    if not (0 <= a < b <= 1):
        raise argparse.ArgumentTypeError("--crop 需写成 上:下，取 0 到 1 之间的比例，如 0.25:0.60")
    return a, b


RAW_DIR = (Path(__file__).resolve().parents[3] / "raw").resolve()


def in_raw(path: Path) -> bool:
    target = path.resolve()
    return target == RAW_DIR or RAW_DIR in target.parents


def render(pdf: Path, page: int, out: Path, crop: Optional[Tuple[float, float]], dpi: int) -> None:
    with tempfile.TemporaryDirectory() as tmp:
        cmd = ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page), "-singlefile"]
        if crop:
            probe = subprocess.run(["pdftotext", "-bbox", "-f", str(page), "-l", str(page), str(pdf), "-"],
                                   capture_output=True, text=True, check=True).stdout
            height_pt, _ = parse_bbox(probe)
            px = height_pt / 72 * dpi
            cmd += ["-y", str(int(crop[0] * px)), "-H", str(max(1, int((crop[1] - crop[0]) * px))), "-x", "0",
                    "-W", str(int(float(PAGE_RE.search(probe).group(1)) / 72 * dpi))]
        target = Path(tmp) / "shot"
        subprocess.run(cmd + [str(pdf), str(target)], check=True)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(target) + ".png", out)


def png_size(path: Path) -> Tuple[int, int]:
    """PNG 的宽高在文件头第 16–24 字节，写 <img> 的 width / height 时要用。"""
    header = path.read_bytes()[:24]
    return int.from_bytes(header[16:20], "big"), int.from_bytes(header[20:24], "big")


def main() -> int:
    ap = argparse.ArgumentParser(description="从 PDF 裁出题目截图")
    ap.add_argument("pdf", type=Path)
    ap.add_argument("--page", type=int, required=True)
    ap.add_argument("--from", dest="start", default="", help="题目开头的几个词")
    ap.add_argument("--to", dest="end", default="", help="下一题开头的几个词；省略则裁到页尾")
    ap.add_argument("--crop", type=parse_crop, help="手动裁切，上:下，页面高度的比例")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--dpi", type=int, default=144)
    args = ap.parse_args()

    if not args.pdf.is_file():
        print(f"找不到 PDF：{args.pdf}", file=sys.stderr)
        return 1
    if in_raw(args.out):
        print("截图不能写进 raw/，请输出到 output/ 下。", file=sys.stderr)
        return 1
    if not shutil.which("pdftoppm") or not shutil.which("pdftotext"):
        print("需要 poppler（macOS：brew install poppler）。", file=sys.stderr)
        return 1

    crop = args.crop
    if crop is None and (args.start or args.end):
        probe = subprocess.run(["pdftotext", "-bbox", "-f", str(args.page), "-l", str(args.page), str(args.pdf), "-"],
                               capture_output=True, text=True, check=True).stdout
        height, words = parse_bbox(probe)
        crop = crop_range(height, words, args.start, args.end)
        if crop is None:
            reason = "这一页没有文字层（扫描件）" if not words else f"没在第 {args.page} 页找到「{args.start}」"
            print(f"{reason}，已输出整页。请查看图片后用 --crop 上:下 手动裁。", file=sys.stderr)

    render(args.pdf, args.page, args.out, crop, args.dpi)
    note = f"{crop[0]:.3f}:{crop[1]:.3f}" if crop else "整页"
    width, height = png_size(args.out)
    print(f'{args.out}  （第 {args.page} 页，{note}）  width="{width}" height="{height}"')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""资料入库：把 raw/待分类/ 里的文件归到四类目录。判断由 Agent 做，落盘只走这个脚本。

    intake.py scan [路径…]                 # 列出待分类文件和每个文件的开头文字，供判断类别；
                                           # 路径可以是工作区里别处的文件夹，也可以是工作区外的（如 ~/Downloads/期末）
    intake.py apply output/parsed/_intake_plan.json
    intake.py reclassify --src raw/notes/x.docx --to past-exams [--note "…"]

方案文件是一个列表：[{"file": "raw/待分类/x.docx", "to": "past-exams", "reason": "卷头写着 Final Exam", "note": ""}]

资料不必先放进 raw/待分类/：散落在工作区别处的文件会被搬进 raw/，工作区外的文件会被复制进来（原件不动）。
脚本保证：只往四类目录里放；不改文件名、不改内容、不覆盖、不删除；每次入库都记进 output/parsed/intake_manifest.json。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import zipfile
from datetime import datetime
from html import unescape
from pathlib import Path
from typing import Dict, List, Optional

REPO_ROOT = Path(__file__).resolve().parents[3]
INBOX_NAME = "待分类"
CATEGORIES = {
    "past-exams": "往年真题、官方练习卷、模板答案",
    "slides": "老师的课件、Syllabus、划重点",
    "notes": "学长学姐或同学整理的总结、题库（二手资料）",
    "textbook": "教材原书、官方 Reading",
}
PARSEABLE = {".pdf", ".docx", ".doc", ".pptx", ".ppt", ".png", ".jpg", ".jpeg", ".webp", ".bmp", ".tif", ".tiff", ".md", ".txt"}
ARCHIVES = {".zip", ".rar", ".7z"}
SAMPLE_CHARS = 600
# 工作区里属于模板本身的部分，不当作课程资料
TEMPLATE_DIRS = {"skills", "hooks", "tests", "docs", "output", "snapshots", "node_modules", "__pycache__"}
TEMPLATE_FILES = {"README.md", "AGENTS.md", "CLAUDE.md", "LICENSE", "skills-lock.json", "填入OCR密钥.txt"}
SCATTER_EXTS = {".pdf", ".docx", ".doc", ".pptx", ".ppt"}  # 自动发现散落资料时只认这几种，免得把说明文档当资料
SCATTER_DEPTH = 3


def raw_dir(root: Path) -> Path:
    return root / "raw"


def is_user_file(p: Path) -> bool:
    return p.is_file() and p.name != ".gitkeep" and not p.name.startswith(("~$", "."))


def pending_files(root: Path) -> List[Path]:
    """待分类区里的文件，加上没放进任何子目录、直接落在 raw/ 根下的文件。"""
    raw = raw_dir(root)
    inbox = raw / INBOX_NAME
    files = [p for p in sorted(inbox.rglob("*")) if is_user_file(p)] if inbox.is_dir() else []
    if raw.is_dir():
        files += [p for p in sorted(raw.iterdir()) if is_user_file(p)]
    return files


def is_template_path(root: Path, path: Path) -> bool:
    """工作区里的模板文件、隐藏目录、产出目录：不能当资料搬走。"""
    try:
        rel = path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    parts = rel.parts
    if not parts:
        return True
    if any(part.startswith(".") for part in parts) or parts[0] in TEMPLATE_DIRS:
        return True
    return len(parts) == 1 and parts[0] in TEMPLATE_FILES


def scattered_files(root: Path) -> List[Path]:
    """散落在工作区里、raw/ 之外的 PDF 和 Office 文件（只看浅层，跳过模板自己的目录）。"""
    found: List[Path] = []

    def walk(folder: Path, depth: int) -> None:
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            return
        for p in entries:
            if p.name.startswith(".") or (folder == root and (p.name in TEMPLATE_DIRS or p.name == "raw")):
                continue
            if p.is_dir():
                if depth < SCATTER_DEPTH and p.name not in TEMPLATE_DIRS:
                    walk(p, depth + 1)
            elif is_user_file(p) and p.suffix.lower() in SCATTER_EXTS:
                found.append(p)

    walk(root, 1)
    return found


def expand(paths: List[Path]) -> List[Path]:
    files: List[Path] = []
    for raw_path in paths:
        path = raw_path.expanduser()
        if path.is_dir():
            files += [p for p in sorted(path.rglob("*")) if is_user_file(p) and not any(part.startswith(".") for part in p.parts[len(path.parts):])]
        elif is_user_file(path):
            files.append(path)
    return files


def _xml_text(data: bytes) -> str:
    text = re.sub(r"</(?:w:p|a:p)>", "\n", data.decode("utf-8", "ignore"))
    return unescape(re.sub(r"<[^>]+>", "", text))


def sample_text(path: Path) -> str:
    """不走 OCR，尽量读出开头的一段文字；读不出来返回空串（扫描件、图片）。"""
    ext = path.suffix.lower()
    try:
        if ext in {".md", ".txt"}:
            text = path.read_text(encoding="utf-8", errors="ignore")
        elif ext == ".docx":
            with zipfile.ZipFile(path) as z:
                text = _xml_text(z.read("word/document.xml"))
        elif ext == ".pptx":
            with zipfile.ZipFile(path) as z:
                slides = sorted(
                    (n for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n)),
                    key=lambda n: int(re.search(r"\d+", n.rsplit("/", 1)[1]).group()),
                )
                text = "\n".join(_xml_text(z.read(n)) for n in slides[:4])
        elif ext == ".pdf" and shutil.which("pdftotext"):
            text = subprocess.run(["pdftotext", "-l", "2", str(path), "-"], capture_output=True, text=True, timeout=30).stdout
        else:
            return ""
    except Exception:  # 损坏的文件不该让整次扫描失败
        return ""
    return re.sub(r"\s+", " ", text).strip()[:SAMPLE_CHARS]


def page_count(path: Path) -> Optional[int]:
    if path.suffix.lower() == ".pdf" and shutil.which("pdfinfo"):
        out = subprocess.run(["pdfinfo", str(path)], capture_output=True, text=True, timeout=30).stdout
        m = re.search(r"^Pages:\s+(\d+)", out, re.MULTILINE)
        return int(m.group(1)) if m else None
    if path.suffix.lower() == ".pptx":
        try:
            with zipfile.ZipFile(path) as z:
                return sum(1 for n in z.namelist() if re.fullmatch(r"ppt/slides/slide\d+\.xml", n))
        except Exception:
            return None
    return None


def _show(root: Path, p: Path) -> str:
    resolved = p.resolve()
    return resolved.relative_to(root.resolve()).as_posix() if _inside(resolved, root.resolve()) else str(resolved)


def scan(root: Path, extra: Optional[List[Path]] = None) -> dict:
    raw = raw_dir(root)
    candidates: List[Path] = []
    seen = set()
    for p in pending_files(root) + scattered_files(root) + expand(extra or []):
        key = p.resolve()
        if key in seen or any(_inside(key, (raw / c).resolve()) for c in CATEGORIES) or is_template_path(root, p):
            continue
        seen.add(key)
        candidates.append(p)
    pending, skipped = [], []
    for p in candidates:
        rel = _show(root, p)
        ext = p.suffix.lower()
        if ext in ARCHIVES:
            skipped.append({"file": rel, "why": "压缩包，请先解压"})
            continue
        if ext not in PARSEABLE:
            skipped.append({"file": rel, "why": f"暂不支持的格式 {ext or '（无扩展名）'}"})
            continue
        text = sample_text(p)
        resolved = p.resolve()
        where = "raw" if _inside(resolved, raw.resolve()) else ("workspace" if _inside(resolved, root.resolve()) else "outside")
        pending.append({
            "file": rel,
            "where": where,  # raw：在待分类区；workspace：散落在工作区别处，入库时搬走；outside：在工作区外，入库时复制
            "size_kb": round(p.stat().st_size / 1024),
            "pages": page_count(p),
            "sample": text,
            "no_text": not text,
        })
    filed = {c: sum(1 for p in (raw / c).rglob("*") if is_user_file(p)) if (raw / c).is_dir() else 0 for c in CATEGORIES}
    return {"categories": CATEGORIES, "pending": pending, "skipped": skipped, "already_filed": filed}


def _inside(path: Path, parent: Path) -> bool:
    return parent == path or parent in path.parents


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _manifest_path(root: Path) -> Path:
    return root / "output" / "parsed" / "intake_manifest.json"


def _record(root: Path, entry: dict) -> None:
    path = _manifest_path(root)
    items = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    items.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(items, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def move_one(root: Path, src: Path, category: str, reason: str = "", note: str = "", reclassify: bool = False) -> Dict[str, str]:
    """让一个文件入库。返回 {"status": moved|copied|duplicate|error, "file", "to"/"why"}。"""
    raw = raw_dir(root).resolve()
    src = src.expanduser()
    src = (src if src.is_absolute() else root / src).resolve()
    rel_src = src.relative_to(root.resolve()).as_posix() if _inside(src, root.resolve()) else str(src)
    if category not in CATEGORIES:
        return {"status": "error", "file": rel_src, "why": f"类别只能是 {' / '.join(CATEGORIES)}"}
    if not is_user_file(src):
        return {"status": "error", "file": rel_src, "why": "文件不存在"}
    inbox = raw / INBOX_NAME
    in_inbox = _inside(src, inbox) and src != inbox
    stray = src.parent == raw
    in_category = any(_inside(src, raw / c) for c in CATEGORIES)
    if reclassify and not in_category:
        return {"status": "error", "file": rel_src, "why": "reclassify 只用于已经归好类的文件"}
    if not reclassify and in_category:
        return {"status": "error", "file": rel_src, "why": "这个文件已经归过类；要改类别请用 reclassify"}
    if not reclassify and is_template_path(root, src):
        return {"status": "error", "file": rel_src, "why": "这是模板自己的文件或产出，不是课程资料"}
    if src.suffix.lower() not in PARSEABLE:
        return {"status": "error", "file": rel_src, "why": f"暂不支持的格式 {src.suffix or '（无扩展名）'}"}
    outside = not _inside(src, root.resolve())  # 工作区外的资料只复制，不动用户原来的文件

    if in_inbox:
        sub = src.parent.relative_to(inbox)
    elif in_category:
        sub = Path(*src.parent.relative_to(raw).parts[1:])
    else:
        sub = Path()
    dest = raw / category / sub / src.name
    if dest == src:
        return {"status": "error", "file": rel_src, "why": "已经在这个类别里"}
    digest = sha256(src)
    if dest.exists():
        if sha256(dest) == digest:
            return {"status": "duplicate", "file": rel_src, "why": f"和 {dest.relative_to(root.resolve()).as_posix()} 内容完全相同，未搬动"}
        dest = raw / category / sub / f"重名-{digest[:8]}" / src.name
        if dest.exists():
            return {"status": "error", "file": rel_src, "why": "目标位置已有同名不同内容的文件"}
    dest.parent.mkdir(parents=True, exist_ok=True)
    if outside:
        shutil.copy2(str(src), str(dest))
    else:
        shutil.move(str(src), str(dest))
    rel_dest = dest.relative_to(root.resolve()).as_posix()
    _record(root, {
        "file": rel_dest, "from": rel_src, "category": category, "reason": reason, "note": note,
        "sha256": digest, "at": datetime.now().isoformat(timespec="seconds"),
    })
    # 搬空的子文件夹顺手清掉，待分类区本身和占位文件保留
    parent = src.parent
    while in_inbox and parent != inbox and parent.is_dir() and not any(parent.iterdir()):
        parent.rmdir()
        parent = parent.parent
    return {"status": "copied" if outside else "moved", "file": rel_src, "to": rel_dest}


def apply_plan(root: Path, plan: List[dict]) -> List[Dict[str, str]]:
    results = []
    for item in plan:
        if not isinstance(item, dict) or not item.get("file") or not item.get("to"):
            results.append({"status": "error", "file": str(item), "why": "每一项需要 file 和 to"})
            continue
        results.append(move_one(root, Path(item["file"]), item["to"], item.get("reason", ""), item.get("note", "")))
    return results


def main() -> int:
    ap = argparse.ArgumentParser(description="资料入库分类")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_scan = sub.add_parser("scan")
    p_scan.add_argument("paths", nargs="*", type=Path, help="另外要看的文件或文件夹（工作区内外都行）")
    p_apply = sub.add_parser("apply")
    p_apply.add_argument("plan", type=Path)
    p_re = sub.add_parser("reclassify")
    p_re.add_argument("--src", type=Path, required=True)
    p_re.add_argument("--to", required=True)
    p_re.add_argument("--note", default="")
    args = ap.parse_args()

    if args.cmd == "scan":
        print(json.dumps(scan(REPO_ROOT, args.paths), ensure_ascii=False, indent=2))
        return 0
    if args.cmd == "apply":
        try:
            plan = json.loads(args.plan.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            print(f"读不了方案文件：{exc}", file=sys.stderr)
            return 1
        results = apply_plan(REPO_ROOT, plan if isinstance(plan, list) else [])
    else:
        results = [move_one(REPO_ROOT, args.src, args.to, note=args.note, reclassify=True)]
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return 1 if any(r["status"] == "error" for r in results) else 0


if __name__ == "__main__":
    raise SystemExit(main())

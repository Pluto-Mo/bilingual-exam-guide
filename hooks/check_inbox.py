#!/usr/bin/env python3
"""提醒 Hook：raw/待分类/ 里有还没归类的资料时，在模型开始思考前告诉它。

- 没有待分类文件：静默。
- 有：同一批文件在同一个会话里只提醒一次；中途又放进新文件会再提醒。
- Claude Code 挂在 UserPromptSubmit 上；Antigravity 由 flush_findings.py 在 PreInvocation 里一并注入。
"""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import List

REPO_ROOT = Path(__file__).resolve().parent.parent
INBOX_NAME = "待分类"
CATEGORY_DIRS = {"past-exams", "slides", "notes", "textbook", INBOX_NAME}


def pending(root: Path = REPO_ROOT) -> List[str]:
    raw = root / "raw"
    inbox = raw / INBOX_NAME

    def ok(p: Path) -> bool:
        return p.is_file() and p.name != ".gitkeep" and not p.name.startswith(("~$", "."))

    files = [p for p in sorted(inbox.rglob("*")) if ok(p)] if inbox.is_dir() else []
    if raw.is_dir():
        files += [p for p in sorted(raw.iterdir()) if ok(p)]
    return [p.relative_to(root).as_posix() for p in files]


SKIP_DIRS = {"raw", "skills", "hooks", "tests", "docs", "output", "snapshots", "node_modules", "__pycache__"}
SCATTER_EXTS = {".pdf", ".docx", ".doc", ".pptx", ".ppt"}


def scattered(root: Path = REPO_ROOT, depth_limit: int = 3) -> List[str]:
    """散落在工作区里、raw/ 之外的 PDF 和 Office 文件（只看浅层）。"""
    found: List[str] = []

    def walk(folder: Path, depth: int) -> None:
        try:
            entries = sorted(folder.iterdir())
        except OSError:
            return
        for p in entries:
            if p.name.startswith((".", "~$")) or p.name in SKIP_DIRS:
                continue
            if p.is_dir():
                if depth < depth_limit:
                    walk(p, depth + 1)
            elif p.suffix.lower() in SCATTER_EXTS:
                found.append(p.relative_to(root).as_posix())

    walk(root, 1)
    return found


def token_configured(root: Path = REPO_ROOT) -> bool:
    env = root / ".env"
    if not env.is_file():
        return False
    for line in env.read_text(encoding="utf-8", errors="ignore").splitlines():
        if line.strip().startswith("PADDLE_OCR_TOKEN="):
            value = line.split("=", 1)[1].strip().strip("\"'")
            return bool(value) and value != "your_api_token_here"
    return False


def notice(conversation: str, root: Path = REPO_ROOT) -> str:
    """需要提醒时返回提醒文字并记下「这批已经提醒过」，否则返回空串。"""
    files = pending(root)
    loose = scattered(root)
    if not files and not loose:
        return ""
    digest = hashlib.sha1("\0".join([conversation] + files + ["|"] + loose).encode("utf-8")).hexdigest()[:20]
    seen = Path(tempfile.gettempdir()) / "bilingual-exam-guide-hooks" / f"inbox.{digest}"
    if conversation and seen.exists():
        return ""
    try:
        seen.parent.mkdir(parents=True, exist_ok=True)
        seen.touch()
    except OSError:
        pass

    def names(items: List[str]) -> str:
        return "、".join(Path(f).name for f in items[:6]) + (f" 等 {len(items)} 个" if len(items) > 6 else "")

    lines = []
    if files:
        lines.append(f"[check_inbox] raw/{INBOX_NAME}/ 里有 {len(files)} 个还没归类的资料：{names(files)}。")
    if loose:
        lines.append(f"[check_inbox] 工作区里 raw/ 之外还散落着 {len(loose)} 个像课程资料的文件：{names(loose)}。用户不必自己挪，intake.py 可以直接从原处入库。")
    lines.append("在做用户这次的请求之前，先按 skills/source-ingest/SKILL.md 的「资料入库」把它们分好类。")
    if not token_configured(root):
        lines.append("另外 OCR 令牌还没配置，解析资料前要先按同一份文件里的「配置 OCR」带用户配好。")
    return "\n".join(lines)


def main() -> int:
    try:
        payload = json.loads(sys.stdin.read() or "{}")
    except json.JSONDecodeError:
        payload = {}
    conversation = str(payload.get("session_id") or payload.get("conversationId") or "") if isinstance(payload, dict) else ""
    text = notice(conversation)
    if text:
        print(json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

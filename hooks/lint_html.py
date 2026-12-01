#!/usr/bin/env python3
"""PostToolUse Hook：HTML 教辅出版物边界门禁。

设计原则：
1. Silent on Pass：通过时 0 字节静默输出。
2. 不干涉前端设计发挥，只卡死 3 条出版物红线：
   - 严禁越界添加「学习教练式」交互（背诵遮罩、测验提交、闪卡弹窗等）；
   - 严禁退化成 AI Slop 花哨渐变背景（linear-gradient / radial-gradient）；
   - 必须具备基础出版物属性（@media print 打印样式 + 锚点导航）。
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import List, Tuple

COACH_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"背诵模式|遮罩模式|一键遮罩"), "禁止添加教练式「背诵/遮罩模式」交互"),
    (re.compile(r"开始测验|提交答案|自测打分|答题打卡"), "禁止添加教练式测验/打卡交互"),
    (re.compile(r"class=[\"'][^\"']*(?:flashcard|quiz-container|quiz-box)", re.IGNORECASE), "禁止嵌入闪卡/测验组件"),
    (re.compile(r"<form\b", re.IGNORECASE), "纯静态教辅出版物不应包含 <form> 答题提交表单"),
]

GRADIENT_RE = re.compile(r"(?:linear|radial|conic)-gradient\s*\(", re.IGNORECASE)
PRINT_MEDIA_RE = re.compile(r"@media\s+print\b", re.IGNORECASE)
ANCHOR_NAV_RE = re.compile(r'href\s*=\s*["\']#[^"\']+["\']', re.IGNORECASE)


def extract_target_path(payload: dict) -> str:
    tool_input = payload.get("tool_input") or {}
    for key in ("file_path", "path", "Path", "target_file"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def lint_html(content: str) -> Tuple[List[str], List[str]]:
    blocks: List[str] = []
    warns: List[str] = []

    for pat, msg in COACH_PATTERNS:
        if pat.search(content):
            blocks.append(f"[HTML-BOUNDARY] {msg}")

    if GRADIENT_RE.search(content):
        blocks.append("[HTML-STYLE] 检测到 CSS 渐变（gradient），请改为 Tufte/FT 风格克制纯色纸底")

    if not PRINT_MEDIA_RE.search(content):
        warns.append("[HTML-PRINT] 缺少 @media print 样式，建议补充以支持直接打印/导出 PDF")

    if len(content) > 1500 and not ANCHOR_NAV_RE.search(content):
        warns.append("[HTML-NAV] 长文档缺少目录锚点导航（href=\"#...\"），建议补充原生目录跳转")

    return blocks, warns


def main() -> int:
    if len(sys.argv) > 1:
        target = sys.argv[1]
    else:
        raw_stdin = sys.stdin.read().strip()
        if not raw_stdin:
            return 0
        try:
            payload = json.loads(raw_stdin)
        except json.JSONDecodeError:
            return 0
        target = extract_target_path(payload)

    if not target:
        return 0
    path = Path(target)
    if path.suffix.lower() not in {".html", ".htm"} or not path.is_file():
        return 0

    blocks, warns = lint_html(path.read_text(encoding="utf-8"))
    if not blocks and not warns:
        return 0

    lines = [f"[lint_html] {target} 检出 {len(blocks)} 项红线、{len(warns)} 项建议："]
    for b in blocks:
        lines.append(f"  [必须修改] {b}")
    for w in warns:
        lines.append(f"  [建议补充] {w}")

    code = 2 if blocks else 0
    print("\n".join(lines), file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

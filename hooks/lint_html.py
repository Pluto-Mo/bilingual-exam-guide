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

import re
from pathlib import Path
from typing import List, Tuple

from hook_io import read_event, report

COACH_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"背诵模式|遮罩模式|一键遮罩"), "禁止添加教练式「背诵/遮罩模式」交互"),
    (re.compile(r"开始测验|提交答案|自测打分|答题打卡"), "禁止添加教练式测验/打卡交互"),
    (re.compile(r"class=[\"'][^\"']*(?:flashcard|quiz-container|quiz-box)", re.IGNORECASE), "禁止嵌入闪卡/测验组件"),
    (re.compile(r"<form\b(?![^>]*method\s*=\s*[\"']dialog)", re.IGNORECASE), "纯静态教辅出版物不应包含 <form> 答题提交表单"),
    (re.compile(r"<input\b[^>]*type\s*=\s*[\"'](?:radio|checkbox|text|number)", re.IGNORECASE), "禁止嵌入作答输入框/选项（在线作答与判分属于教练式交互）"),
    (re.compile(r"番茄钟|打卡进度|复习倒计时|class=[\"'][^\"']*(?:countdown|pomodoro|study-plan)", re.IGNORECASE), "禁止添加打卡/倒计时/复习日程交互"),
]

# modern-web-guidance 的硬性做法（html.md）
MWG_PATTERNS: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(r"<(?:abbr|span|mark)\b[^>]*\s(?:title|data-gloss)\s*=", re.IGNORECASE),
     "[HTML-MWG-TOOLTIP] 不用 title / data-gloss 做术语提示（键盘和触屏用不了）：首次出现时行内括号写出释义，或用 popover"),
    (re.compile(r"<[a-z][^>]*\son(?:click|change|input|mouseover|mouseenter|keydown|submit|load)\s*=", re.IGNORECASE),
     "[HTML-MWG-HANDLER] 不写 onclick 这类内联事件，改用 addEventListener 或 popovertarget"),
    (re.compile(r"<summary\b[^>]*>(?:(?!</summary>).)*?<(?:h[1-6]|button|a)\b", re.IGNORECASE | re.DOTALL),
     "[HTML-MWG-SUMMARY] <summary> 里不嵌标题、按钮或链接"),
]
STEM_RE = re.compile(r"class=[\"'][^\"']*\bexam-stem\b", re.IGNORECASE)
INVISIBLE_RE = re.compile(r"<(script|style|annotation|code|pre)\b.*?</\1>", re.IGNORECASE | re.DOTALL)
RAW_LATEX_RE = re.compile(r"\\(?:frac|text|binom|times|sqrt|sigma|sum|prod|left|right|mathbf)\b")
IMG_RE = re.compile(r"<img\b[^>]*>", re.IGNORECASE)

GRADIENT_RE = re.compile(r"(?:linear|radial|conic)-gradient\s*\(", re.IGNORECASE)
PRINT_MEDIA_RE = re.compile(r"@media\s+print\b", re.IGNORECASE)
ANCHOR_NAV_RE = re.compile(r'href\s*=\s*["\']#[^"\']+["\']', re.IGNORECASE)



def _has_background_gradient(content: str) -> bool:
    """mask / mask-image 里的渐变是滚动边缘遮罩，不算花哨背景。"""
    for m in GRADIENT_RE.finditer(content):
        decl_start = max(content.rfind(";", 0, m.start()), content.rfind("{", 0, m.start()))
        if "mask" not in content[decl_start + 1 : m.start()].lower():
            return True
    return False


def lint_html(content: str, name: str = "") -> Tuple[List[str], List[str]]:
    blocks: List[str] = []
    warns: List[str] = []

    visible_all = re.sub(r"<[^>]+>", " ", INVISIBLE_RE.sub(" ", content))
    if "应试教辅" in visible_all or re.search(r"<title>[^<]*应试教辅", content):
        blocks.append("[HTML-BRAND] 面向读者的标题写「<课程代码 学科名> · 期末备考」，不写「应试教辅」")
    is_book = "stem-translation" in content
    if is_book and not (re.search(r"popovertarget\s*=", content) and re.search(r"打印|PDF", visible_all)):
        warns.append("[HTML-TOP-PRINT] 顶栏需要「打印 / 导出 PDF」按钮（popover 里可选整册或某几章）")
    if is_book and re.search(r'href="#', content) and "<details" in content and not re.search(r"<nav\b[^>]*>(?:(?!</nav>).)*<details", content, re.DOTALL | re.IGNORECASE):
        warns.append("[HTML-TOC] 目录请按章用 <details> 折叠，默认只显示章标题")
    if "lecture" in name and STEM_RE.search(content):
        if "question-card-stage" not in content or not re.search(r"position\s*:\s*sticky", content):
            blocks.append("[HTML-STICKY-STEM] 讲义题卡要让原题一直在眼前：题卡用 .question-card-stage 两栏容器，原题一栏 position: sticky")
    if "map" in name and re.search(r'class="[^"]*\bcue-(?:trigger|data|shell)\b', content):
        blocks.append("[HTML-MAP-BOUNDARY] 考点地图不做题眼批注")

    for pat, msg in COACH_PATTERNS:
        if pat.search(content):
            blocks.append(f"[HTML-BOUNDARY] {msg}")

    for pat, msg in MWG_PATTERNS:
        if pat.search(content):
            blocks.append(msg)

    if STEM_RE.search(content):
        if "stem-translation" not in content:
            blocks.append("[HTML-BILINGUAL-TOGGLE] 页面有英文原题（.exam-stem）但没有按需查看的译文（<details class=\"stem-translation\">）")
        if not re.search(r"lang\s*=\s*[\"']en", content):
            warns.append("[HTML-MWG-LANG] 英文原题和英文示范答案请加 lang=\"en\"")

    for tag in IMG_RE.findall(content):
        if not re.search(r"\salt\s*=", tag) or not (re.search(r"\swidth\s*=", tag) and re.search(r"\sheight\s*=", tag)):
            warns.append("[HTML-MWG-IMG] <img> 需要 alt 和 width / height（防止截图加载时版面跳动）")
            break

    visible = re.sub(r"<[^>]+>", " ", INVISIBLE_RE.sub(" ", content))
    raw = RAW_LATEX_RE.search(visible)
    if raw:
        near = " ".join(visible[max(0, raw.start() - 30) : raw.start() + 40].split())
        blocks.append(f"[HTML-MATH] 页面上有没渲染出来的公式源码（…{near}…）：常见原因是金额的 $ 和公式定界符冲突，公式里的金额写成 USD 或 \\$")

    if _has_background_gradient(content):
        blocks.append("[HTML-STYLE] 检测到 CSS 渐变（gradient），请改为 Tufte/FT 风格克制纯色纸底")

    if not PRINT_MEDIA_RE.search(content):
        warns.append("[HTML-PRINT] 缺少 @media print 样式，建议补充以支持直接打印/导出 PDF")

    if len(content) > 1500 and not ANCHOR_NAV_RE.search(content):
        warns.append("[HTML-NAV] 长文档缺少目录锚点导航（href=\"#...\"），建议补充原生目录跳转")

    return blocks, warns


def main() -> int:
    event = read_event()
    if event is None:
        return 0
    path = Path(event.path) if event.path else None
    if path is not None and not path.is_absolute() and event.cwd:
        path = Path(event.cwd) / path
    if path is None or path.suffix.lower() not in {".html", ".htm"} or not path.is_file():
        return report(event, "", False, "lint_html")

    blocks, warns = lint_html(path.read_text(encoding="utf-8"), path.name)
    if not blocks and not warns:
        return report(event, "", False, "lint_html")

    lines = [f"[lint_html] {event.path} 检出 {len(blocks)} 项红线、{len(warns)} 项建议："]
    for b in blocks:
        lines.append(f"  [必须修改] {b}")
    for w in warns:
        lines.append(f"  [建议补充] {w}")

    return report(event, "\n".join(lines), bool(blocks), "lint_html")


if __name__ == "__main__":
    raise SystemExit(main())

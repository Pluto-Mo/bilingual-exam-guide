#!/usr/bin/env python3
"""PostToolUse Hook：拆解自简明技术中文（STC）的双语商科教辅 Linter。

设计原则：
1. Silent on Pass：通过时输出 0 字节，绝不污染上下文。
2. 零跨阶段污染：仅检查 output/guides/ 下的 .md（严格跳过 output/parsed/ OCR 原文）。
3. 高精确率红线（>= 80% 才进脚本）：
   - 自动豁免 YAML frontmatter、代码块/Mermaid、LaTeX 公式、表格行、> 英文原题引用块。
   - 仅抓高确定性问题：STC 名词化废话、空泛黑话/AI腔、开放列举「等」、双重否定、
     双语适配句长（扣除括号内英文术语后 > 45 字）、以及缺失英文术语/缺失溯源。
"""

from __future__ import annotations

import json
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

# 1. STC 名词化动词（高精确率）
NOMINALIZATION_RE = re.compile(
    r"(进行|加以|作出|予以)(分析|比较|对比|计算|推导|说明|解释|判断|评估|调整|控制|管理|处理|总结|归纳|区分|修改)"
)

# 2. 高确定性空泛黑话 & AI 腔禁用词（不收依赖语境的模糊词）
BANNED_PHRASES = [
    ("赋能", "写出具体动作或经济机制"),
    ("抓手", "写出具体工具或政策变量"),
    ("闭环", "写出具体因果反馈链"),
    ("拉通", "写出具体关联关系"),
    ("总而言之", "删除过渡废话，直接给结论"),
    ("综上所述", "删除过渡废话，直接给结论"),
    ("值得注意的是", "删除废话，直接说重点"),
    ("不可否认", "删除废话，直接陈述事实"),
    ("显而易见", "删除空话，给出依据"),
    ("某种程度上", "写出具体成立条件或边界"),
]

# 3. 偷懒开放列举与双重否定
OPEN_LIST_RE = re.compile(r"等[。；！]|等等")
DOUBLE_NEG_RE = re.compile(r"并非不|不是没有|不能不|不得不说")

# 4. 括号内英文术语（计句长时扣除，防止双语教辅误报）
PAREN_EN_RE = re.compile(r"[（(][A-Za-z0-9\s,./&'\-]+[)）]")
INLINE_CODE_RE = re.compile(r"`[^`]+`")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")

# 5. 英文专业术语锚定 & 溯源标记
EN_TERM_RE = re.compile(r"\b[A-Za-z]{3,}(?:[\s\-][A-Za-z]{2,})*\b")
CITATION_RE = re.compile(r"(?:p\.\s*\d+|第\s*\d+\s*页|L\d+|ch\d+|q\d+|🟡|⚠️)", re.IGNORECASE)


@dataclass
class Finding:
    line: int
    level: str  # "BLOCK" | "WARN"
    rule: str
    message: str


def extract_target_path(payload: dict) -> str:
    tool_input = payload.get("tool_input") or {}
    for key in ("file_path", "path", "Path", "target_file"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def should_lint(file_path: str) -> bool:
    p = Path(file_path)
    if p.suffix.lower() != ".md":
        return False
    parts = p.parts
    if "parsed" in parts:
        return False
    return "guides" in parts or ("output" in parts and "parsed" not in parts)


def effective_zh_length(sentence: str) -> int:
    """计算中文语义有效句长：扣除括号内英文术语、行内代码、Markdown 标记。"""
    s = INLINE_CODE_RE.sub("", sentence)
    s = MD_LINK_RE.sub(r"\1", s)
    s = PAREN_EN_RE.sub("", s)
    s = re.sub(r"[*_~#`>]", "", s)
    # 英文单词按 1 个词计 1.5 字，避免英文术语撑爆中文句长阈值
    en_words = re.findall(r"[A-Za-z0-9]+", s)
    zh_chars = re.findall(r"[\u4e00-\u9fff]", s)
    return len(zh_chars) + int(len(en_words) * 1.5)


def lint_markdown(text: str) -> List[Finding]:
    findings: List[Finding] = []
    lines = text.splitlines()

    in_frontmatter = False
    in_code_block = False
    in_math_block = False
    prose_chunks: List[str] = []

    for idx, raw_line in enumerate(lines, start=1):
        stripped = raw_line.strip()

        # YAML frontmatter 豁免
        if idx == 1 and stripped == "---":
            in_frontmatter = True
            continue
        if in_frontmatter:
            if stripped == "---":
                in_frontmatter = False
            continue

        # 代码块 / Mermaid 豁免
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue

        # 独立数学公式块豁免
        if stripped.startswith("$$"):
            if stripped.count("$$") == 1:
                in_math_block = not in_math_block
            continue
        if in_math_block:
            continue

        # 豁免空行、标题、引用块（英文真题原题与原书引文）、表格行、HTML 注释
        if (
            not stripped
            or stripped.startswith("#")
            or stripped.startswith(">")
            or stripped.startswith("|")
            or stripped.startswith("<!--")
        ):
            continue

        prose_chunks.append(stripped)
        clean_for_check = INLINE_CODE_RE.sub("", stripped)

        # 规则 1：STC 名词化废话
        for m in NOMINALIZATION_RE.finditer(clean_for_check):
            findings.append(
                Finding(
                    line=idx,
                    level="BLOCK",
                    rule="STC-1.4",
                    message=f"避免名词化废话「{m.group(0)}」，直接用动词「{m.group(2)}」",
                )
            )

        # 规则 2：STC 空泛黑话 & AI 腔
        for phrase, tip in BANNED_PHRASES:
            if phrase in clean_for_check:
                findings.append(
                    Finding(
                        line=idx,
                        level="BLOCK",
                        rule="STC-1.7",
                        message=f"禁用空泛词/AI腔「{phrase}」：{tip}",
                    )
                )

        # 规则 3：偷懒开放列举 & 双重否定
        if OPEN_LIST_RE.search(clean_for_check):
            findings.append(
                Finding(
                    line=idx,
                    level="WARN",
                    rule="STC-2.6",
                    message="避免开放列举「等/等等」，明确列出必考项",
                )
            )
        m_dn = DOUBLE_NEG_RE.search(clean_for_check)
        if m_dn:
            findings.append(
                Finding(
                    line=idx,
                    level="WARN",
                    rule="STC-2.5",
                    message=f"避免双重否定「{m_dn.group(0)}」，改用直接肯定表述",
                )
            )

        # 规则 4：双语适配句长（> 45 字提醒）
        for sent in re.split(r"[。！？；]", clean_for_check):
            sent = sent.strip()
            if not sent:
                continue
            eff_len = effective_zh_length(sent)
            if eff_len > 45:
                findings.append(
                    Finding(
                        line=idx,
                        level="WARN",
                        rule="STC-2.1",
                        message=f"句子过长（有效长度约 {eff_len} 字，建议 <= 45 字拆分为短句）",
                    )
                )

    # 规则 5：全文级双语教辅硬底线（仅对 >= 300 中文字的成篇教辅检查）
    full_prose = "\n".join(prose_chunks)
    zh_total = len(re.findall(r"[\u4e00-\u9fff]", full_prose))
    if zh_total >= 300:
        if not EN_TERM_RE.search(text):
            findings.append(
                Finding(
                    line=1,
                    level="BLOCK",
                    rule="BILINGUAL-01",
                    message="成篇教辅缺少英文专业术语锚定（中外全英考前提：中文讲透同时须保留英文采分术语）",
                )
            )
        if not CITATION_RE.search(text):
            findings.append(
                Finding(
                    line=1,
                    level="BLOCK",
                    rule="GROUNDING-01",
                    message="缺少资料出处标记（请标明如 `lec3 p.12` / `exam2025 q2`，外部补充标 `🟡`）",
                )
            )

    return findings


def format_report(file_path: str, findings: List[Finding]) -> Tuple[int, str]:
    if not findings:
        return 0, ""

    blocks = [f for f in findings if f.level == "BLOCK"]
    warns = [f for f in findings if f.level == "WARN"]

    lines = [f"[lint_guide] {file_path} 检出 {len(blocks)} 项阻塞、{len(warns)} 项提醒："]
    for item in (blocks + warns)[:12]:
        tag = "必须修改" if item.level == "BLOCK" else "建议精简"
        lines.append(f"  L{item.line} [{item.rule}][{tag}] {item.message}")

    # 仅在存在阻塞项时返回 exit 2 打回自修；纯提醒返回 exit 0 避免死循环
    exit_code = 2 if blocks else 0
    return exit_code, "\n".join(lines)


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

    if not target or not should_lint(target):
        return 0

    path = Path(target)
    if not path.is_file():
        return 0

    findings = lint_markdown(path.read_text(encoding="utf-8"))
    if not findings:
        return 0

    code, report = format_report(target, findings)
    if report:
        print(report, file=sys.stderr if code else sys.stdout)
    return code


if __name__ == "__main__":
    raise SystemExit(main())

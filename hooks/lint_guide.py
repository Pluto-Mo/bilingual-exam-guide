#!/usr/bin/env python3
"""PostToolUse Hook：拆解自简明技术中文（STC）的双语商科教辅 Linter。

设计原则：
1. Silent on Pass：通过时输出 0 字节，绝不污染上下文。
2. 零跨阶段污染：仅检查 output/guides/ 下的 .md（严格跳过 output/parsed/ OCR 原文）。
3. 高精确率红线（>= 80% 才进脚本）：
   - 自动豁免 YAML frontmatter、代码块/Mermaid、LaTeX 公式、表格行、> 英文原题引用块。
   - 仅抓高确定性问题：STC 名词化废话、空泛黑话/AI腔、开放列举「等」、双重否定、
     双语适配句长（扣除括号内英文术语后 > 45 字）、以及英文术语/溯源密度不足。
4. 阻塞项 exit 2 打回；纯提醒经 additionalContext 回传给模型但不阻塞（见 hook_io.report）。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import List, Tuple

from hook_io import read_event, report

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
# 「相等。」「不等，」「中等。」里的「等」不是列举，用前一个字排除
OPEN_LIST_RE = re.compile(r"(?<![相平不均对同何中高低一二三])等(?:等|[，,、。；;！）)]|$)")
DOUBLE_NEG_RE = re.compile(r"并非不|不是没有|不能不|不得不说")

# 4. 括号内英文术语（计句长时扣除，防止双语教辅误报）
PAREN_EN_RE = re.compile(r"[（(][A-Za-z0-9\s,./&'\-]+[)）]")
INLINE_CODE_RE = re.compile(r"`[^`]+`")
MD_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")

# 5. 英文专业术语锚定 & 溯源标记
# 只数正文里的英文词：frontmatter、代码块、HTML 标签、URL 和出处标记里的英文不算术语
EN_WORD_RE = re.compile(r"(?<![A-Za-z0-9])[A-Za-z]{3,}(?![A-Za-z0-9])")
NON_TERM_WORDS = {"lec", "lecture", "exam", "slide", "slides", "chapter", "week", "page", "tut", "http", "https", "www"}
HTML_TAG_RE = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"https?://\S+")
SOURCE_RE = re.compile(
    r"(?<![A-Za-z])pp?\.\s*\d+|第\s*\d+\s*页|(?<![A-Za-z0-9])q\d+(?![A-Za-z0-9])|slide\s*\d+",
    re.IGNORECASE,
)
SOFT_MARK_RE = re.compile(r"🟡|⚠")

# 6. 三本书的结构规则（按 output/guides/ 下的子目录判断是哪一本）
KINDS = ("map", "lecture", "practice")
COACH_RE = re.compile(
    r"每日打卡|打卡计划|番茄钟|复习(?:时间|计划|日程)表|(?<![A-Za-z])Day\s*[1-9]\b"
    r"|第\s*[一二三四五六七\d]\s*天[：:（(]?(?:复习|上午|下午|晚上)|继续加油|相信自己"
)
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)")
ANSWER_HEADING_RE = re.compile(r"示范答案|答案模板|作答骨架|采分骨架|收尾句|英文模板")
STEM_MIN_WORDS = 20      # 引用块里连续英文达到这个词数，才当作一道英文原题
TRANSLATION_WINDOW = 25  # 原题之后这么多行内要出现按需译文
SLOT_TABLE_RE = re.compile(r"^\|.*符号.*\|")


def guide_kind(file_path: str) -> str:
    parts = Path(file_path).parts
    if "guides" not in parts:
        return ""
    for part in parts[parts.index("guides") + 1 : -1]:
        if part in KINDS:
            return part
    return ""
ZH_PER_TERM = 300      # 每 300 个中文字至少 1 个不同的英文术语词（下限 3）
ZH_PER_CITATION = 800  # 每 800 个中文字至少 1 处出处或 🟡/⚠️ 标记（下限 1）


@dataclass
class Finding:
    line: int
    level: str  # "BLOCK" | "WARN"
    rule: str
    message: str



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


TRIGGER_HEADING_RE = re.compile(r"语言桥|触发词|Exam Triggers", re.IGNORECASE)
ERRATA_HEADING_RE = re.compile(r"勘误|口径冲突")


def lint_structure(lines: List[str], kind: str, is_last_file: bool = True) -> List[Finding]:
    """三本书的结构规则：只看显式标记（class 名、表头、图片语法），不评判内容好坏。"""
    findings: List[Finding] = []
    in_code = False
    heading = ""
    stems: List[Tuple[int, int]] = []        # (起始行, 结束行) 英文原题引用块
    sections: List[Tuple[int, List[str]]] = []  # 以 ### 及以上标题切开的小节
    quote_start, quote_words, quote_exempt = 0, 0, False
    details_depth = 0
    in_stem_translation = False

    def close_quote(end: int) -> None:
        nonlocal quote_start, quote_words, quote_exempt
        if quote_start and quote_words >= STEM_MIN_WORDS and not quote_exempt:
            stems.append((quote_start, end))
        quote_start, quote_words, quote_exempt = 0, 0, False

    for idx, raw in enumerate(lines, start=1):
        stripped = raw.strip()
        if stripped.startswith("```"):
            in_code = not in_code
            if sections:
                sections[-1][1].append(stripped)  # 留下围栏行，供「有没有 mermaid 图」这类检查使用
        if in_code:
            continue
        m = HEADING_RE.match(stripped)
        if m:
            heading = m.group(2)
            if len(m.group(1)) <= 3:
                sections.append((idx, []))
        if sections:
            sections[-1][1].append(stripped)
        if stripped.startswith(">"):
            if not quote_start:
                quote_start = idx
                quote_exempt = bool(ANSWER_HEADING_RE.search(heading) or ANSWER_HEADING_RE.search(stripped))
            body = HTML_TAG_RE.sub(" ", stripped)
            if not re.search(r"[\u4e00-\u9fff]{6,}", body):
                quote_words += len(re.findall(r"[A-Za-z]{2,}", body))
        else:
            close_quote(idx - 1)
        details_depth += len(re.findall(r"<details\b", stripped)) - len(re.findall(r"</details>", stripped))
        if kind == "practice" and details_depth <= 0 and "<mark" in stripped and "</details>" not in stripped:
            findings.append(Finding(idx, "BLOCK", "PRACTICE-02", "练习册的题面不带题眼批注（<mark>）：圈题眼是读者要练的动作，批注放进解答里"))
        if kind == "map":
            if re.search(r'class="cue-(?:trigger|data|shell)"', stripped) or SLOT_TABLE_RE.match(stripped) or stripped.startswith("$$"):
                findings.append(Finding(idx, "BLOCK", "MAP-02", "考点地图不做题眼批注、对号入座表和公式推导：这里只让读者认题型、知道轻重，解法放讲义"))
            if m and TRIGGER_HEADING_RE.search(m.group(2)):
                findings.append(Finding(idx, "BLOCK", "MAP-03", "题干触发词表不放进考点地图（读者此时还不认识这些术语）：留在 00-exam-strategy.md，讲义里随题出现"))
            if m and ERRATA_HEADING_RE.search(m.group(2)) and not is_last_file:
                findings.append(Finding(idx, "BLOCK", "MAP-04", "口径冲突与勘误表放在考点地图最后一个文件的附录里，读者学深了才用得上"))
        if in_stem_translation and len(re.findall(r"[A-Za-z]{2,}", HTML_TAG_RE.sub(" ", stripped))) >= 10:
            findings.append(Finding(idx, "BLOCK", "BILINGUAL-03", "译文里只写编号和中文，不把英文原句再抄一遍（会让译文高出一倍，点开后和原题放不进同一屏）"))
        if 'class="stem-translation"' in stripped:
            in_stem_translation = True
        if "</details>" in stripped:
            in_stem_translation = False
        m_coach = COACH_RE.search(INLINE_CODE_RE.sub("", stripped))
        if m_coach:
            findings.append(Finding(idx, "BLOCK", "COACH-01", f"不替读者排复习日程、不写陪伴鼓励语（「{m_coach.group(0)}」）：只给考点权重和优先级判断"))
    close_quote(len(lines))

    for start, end in stems:
        window = "\n".join(lines[end : end + TRANSLATION_WINDOW])
        if 'class="stem-translation"' not in window:
            findings.append(Finding(start, "BLOCK", "BILINGUAL-02", '英文原题后要紧跟 <details class="stem-translation"> 按需查看的逐句对照译文（英文示范答案请放在标题含「示范答案」的小节里）'))

    for start, body in sections:
        joined = "\n".join(body)
        has_stem = 'class="stem-translation"' in joined
        if kind == "lecture" and has_stem and re.search(r"\$[^$]+\$", joined):
            missing = []
            if "<mark" not in joined:
                missing.append("题干批注（<mark>）")
            if not any(SLOT_TABLE_RE.match(line) for line in body):
                missing.append("公式对号入座表（表头含「符号」）")
            if missing:
                findings.append(Finding(start, "BLOCK", "ZEROBASE-01", "计算真题的精解缺少：" + "、".join(missing) + "。读者第一次学这门课，不能只写「识别 + 计算」"))
        if kind == "lecture" and has_stem and "```mermaid" not in joined and "<svg" not in joined:
            findings.append(Finding(start, "BLOCK", "LECTURE-01", "每张真题题卡都要有解题路线图（Mermaid 或 SVG），一步能算完的题也要画"))
        if kind == "practice" and any(line.startswith(">") for line in body) and 'class="drill-solution"' not in joined:
            findings.append(Finding(start, "BLOCK", "PRACTICE-01", '练习题要带 <details class="drill-solution"> 默认收起的解答'))

    if kind == "map":
        text = "\n".join(lines)
        if "![" not in text and "<img" not in text and "⚠" not in text:
            findings.append(Finding(1, "WARN", "MAP-01", "考点地图建议放真题原卷截图（skills/source-ingest/scripts/page_shots.py）；确实没有可截的原卷时标 ⚠️ 说明"))
    return findings


def lint_markdown(text: str, kind: str = "", is_last_file: bool = True) -> List[Finding]:
    findings: List[Finding] = []
    lines = text.splitlines()
    if kind in KINDS:
        findings.extend(lint_structure(lines, kind, is_last_file))
    in_translation = False

    in_frontmatter = False
    in_code_block = False
    in_math_block = False
    prose_chunks: List[str] = []
    body_chunks: List[str] = []  # 正文 + 标题 + 表格 + 引用块，用于全文级密度检查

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

        if not stripped or stripped.startswith("<!--"):
            continue
        body_chunks.append(stripped)

        # 逐句对照译文里是英中对照行，不套中文文风规则；纯 HTML 标签行也跳过
        if 'class="stem-translation"' in stripped:
            in_translation = True
        if in_translation:
            if "</details>" in stripped:
                in_translation = False
            continue
        if not HTML_TAG_RE.sub("", stripped).strip():
            continue

        # 逐行文风规则豁免标题、引用块（英文真题原题与原书引文）、表格行
        if stripped.startswith(("#", ">", "|")):
            continue

        prose_chunks.append(stripped)
        clean_for_check = HTML_TAG_RE.sub("", INLINE_CODE_RE.sub("", stripped))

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
        # 英文原题引用块不算「术语锚定」，但其中的出处标记算溯源
        term_text = "\n".join(c for c in body_chunks if not c.startswith(">"))
        term_text = SOURCE_RE.sub(" ", URL_RE.sub(" ", HTML_TAG_RE.sub(" ", INLINE_CODE_RE.sub(" ", term_text))))
        terms = {w.lower() for w in EN_WORD_RE.findall(term_text)} - NON_TERM_WORDS
        need_terms = max(3, zh_total // ZH_PER_TERM)
        if len(terms) < need_terms:
            findings.append(
                Finding(
                    line=1,
                    level="BLOCK",
                    rule="BILINGUAL-01",
                    message=(
                        f"英文术语锚定不足：约 {zh_total} 个中文字只有 {len(terms)} 个英文术语词，至少需要 {need_terms} 个"
                        "（中文讲透的同时须保留英文采分术语，如「边际成本（Marginal Cost, MC）」）"
                    ),
                )
            )

        cite_text = "\n".join(body_chunks)
        sources = len(SOURCE_RE.findall(cite_text))
        soft_marks = len(SOFT_MARK_RE.findall(cite_text))
        need_marks = max(1, zh_total // ZH_PER_CITATION)
        if sources + soft_marks < need_marks:
            findings.append(
                Finding(
                    line=1,
                    level="BLOCK",
                    rule="GROUNDING-01",
                    message=(
                        f"出处标记不足：约 {zh_total} 个中文字只有 {sources + soft_marks} 处，至少需要 {need_marks} 处"
                        "（如 `lec3 p.12` / `exam2025 q2`，外部补充标 `🟡`，资料缺失标 `⚠️`）"
                    ),
                )
            )
        elif sources == 0:
            findings.append(
                Finding(
                    line=1,
                    level="WARN",
                    rule="GROUNDING-02",
                    message="全文没有一处课程资料出处（只有 🟡/⚠️）：确认 raw/ 里是否真的没有对应资料",
                )
            )

    return findings


def format_report(file_path: str, findings: List[Finding]) -> Tuple[bool, str]:
    """返回（是否阻塞，报告文本）；无问题时文本为空。"""
    if not findings:
        return False, ""

    blocks = [f for f in findings if f.level == "BLOCK"]
    warns = [f for f in findings if f.level == "WARN"]

    lines = [f"[lint_guide] {file_path} 检出 {len(blocks)} 项阻塞、{len(warns)} 项提醒："]
    shown = (blocks + warns)[:12]
    for item in shown:
        tag = "必须修改" if item.level == "BLOCK" else "建议精简"
        lines.append(f"  L{item.line} [{item.rule}][{tag}] {item.message}")
    if len(findings) > len(shown):
        lines.append(f"  … 另有 {len(findings) - len(shown)} 项未列出，修完后会再次检查")
    if not blocks:
        lines.append("  以上均为提醒，不阻塞：顺手能改就改，不必为此单独返工。")

    return bool(blocks), "\n".join(lines)


def main() -> int:
    event = read_event()
    if event is None or not event.path or not should_lint(event.path):
        return report(event, "", False, "lint_guide") if event else 0

    path = Path(event.path)
    if not path.is_absolute() and event.cwd:
        path = Path(event.cwd) / path
    if not path.is_file():
        return report(event, "", False, "lint_guide")

    blocking, text = format_report(event.path, lint_markdown(
        path.read_text(encoding="utf-8"), guide_kind(str(path)), path.name == max(f.name for f in path.parent.glob("*.md"))
    ))
    return report(event, text, blocking, "lint_guide")


if __name__ == "__main__":
    raise SystemExit(main())

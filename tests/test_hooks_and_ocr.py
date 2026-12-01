#!/usr/bin/env python3
"""验证 3 个确定性 Hooks（含零误报与静默通过）与云端 PaddleOCR 解析器。"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "skills" / "source-ingest" / "scripts"))

import ocr_extract  # noqa: E402


def run_hook(script: str, payload: dict) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(REPO_ROOT / "hooks" / script)],
        input=json.dumps(payload),
        text=True,
        capture_output=True,
        check=False,
    )


class TestProtectRaw(unittest.TestCase):
    def test_blocks_raw_write(self) -> None:
        res = run_hook("protect_raw.py", {"tool_input": {"file_path": "raw/past-exams/2025.pdf"}})
        self.assertEqual(res.returncode, 2)
        self.assertIn("只读", res.stderr)

    def test_silent_pass_on_output(self) -> None:
        res = run_hook("protect_raw.py", {"tool_input": {"file_path": "output/guides/ch1.md"}})
        self.assertEqual(res.returncode, 0)
        self.assertEqual(res.stdout, "")
        self.assertEqual(res.stderr, "")


class TestLintGuide(unittest.TestCase):
    def test_silent_pass_on_clean_bilingual_guide(self) -> None:
        clean_md = """---
title: Chapter 3 Monetary Policy
---

## 降息通过实际利率与汇率双通道拉动总需求

中央银行降低名义利率（Nominal Interest Rate）后，短期实际利率（Real Interest Rate）随之下降（lec3 p.12）。
企业借贷成本降低，固定资产投资（Investment）上升。
同时本币吸引力下降，汇率（Exchange Rate）贬值，净出口（Net Exports）增加（lec3 p.14）。

> Explain how an expansionary monetary policy affects aggregate demand in the short run. (exam2025 q2)

```mermaid
flowchart LR
  A[利率↓] --> B[投资↑]
```

| 政策工具 | 传导变量 | 短期结果 |
| :--- | :--- | :--- |
| 公开市场买入（Open Market Purchase） | 货币供给↑ | 利率↓、产出↑ |
"""
        with tempfile.TemporaryDirectory() as tmp:
            guide_path = Path(tmp) / "output" / "guides" / "ch3.md"
            guide_path.parent.mkdir(parents=True)
            guide_path.write_text(clean_md, encoding="utf-8")

            res = run_hook("lint_guide.py", {"tool_input": {"file_path": str(guide_path)}})
            self.assertEqual(res.returncode, 0, msg=res.stdout + res.stderr)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_skips_ocr_parsed_directory(self) -> None:
        noisy_ocr = "总而言之，本文对公司财务数据进行分析，值得注意的是赋能业务。"
        with tempfile.TemporaryDirectory() as tmp:
            parsed_path = Path(tmp) / "output" / "parsed" / "exam2025.md"
            parsed_path.parent.mkdir(parents=True)
            parsed_path.write_text(noisy_ocr, encoding="utf-8")

            res = run_hook("lint_guide.py", {"tool_input": {"file_path": str(parsed_path)}})
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_catches_stc_violations_and_missing_grounding(self) -> None:
        bad_md = (
            "总而言之，我们需要对边际成本进行分析，从而赋能企业利润增长。\n"
            + "这是一段没有任何英文术语也没有任何页码出处的纯中文凑字数内容。" * 15
        )
        with tempfile.TemporaryDirectory() as tmp:
            guide_path = Path(tmp) / "output" / "guides" / "bad.md"
            guide_path.parent.mkdir(parents=True)
            guide_path.write_text(bad_md, encoding="utf-8")

            res = run_hook("lint_guide.py", {"tool_input": {"file_path": str(guide_path)}})
            self.assertEqual(res.returncode, 2)
            self.assertIn("STC-1.4", res.stderr)
            self.assertIn("STC-1.7", res.stderr)
            self.assertIn("BILINGUAL-01", res.stderr)
            self.assertIn("GROUNDING-01", res.stderr)

    def test_paren_english_term_does_not_trigger_long_sentence(self) -> None:
        # 中文仅 22 字，括号内英文术语很长，不应误判为超长句
        md = (
            "边际收益递减规律（Law of Diminishing Marginal Returns）说明短期内新增投入的边际产出下降（lec2 p.5）。\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            guide_path = Path(tmp) / "output" / "guides" / "term.md"
            guide_path.parent.mkdir(parents=True)
            guide_path.write_text(md, encoding="utf-8")

            res = run_hook("lint_guide.py", {"tool_input": {"file_path": str(guide_path)}})
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")


class TestLintHtml(unittest.TestCase):
    def test_silent_pass_on_clean_editorial_html(self) -> None:
        html = """<!doctype html>
<html lang="zh-CN">
<head>
<style>
body { background: #FAF9F5; color: #222; }
@media print { nav { display: none; } }
</style>
</head>
<body>
<nav><a href="#ch1">第一章</a></nav>
<main><section id="ch1"><h1>货币政策</h1></section></main>
</body>
</html>
"""
        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "output" / "html" / "index.html"
            html_path.parent.mkdir(parents=True)
            html_path.write_text(html, encoding="utf-8")

            res = run_hook("lint_html.py", {"tool_input": {"file_path": str(html_path)}})
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stdout, "")
            self.assertEqual(res.stderr, "")

    def test_blocks_coach_interaction_and_gradient(self) -> None:
        html = """<!doctype html>
<html>
<head><style>body { background: linear-gradient(90deg, #00f, #f0f); }</style></head>
<body><button>开启背诵模式</button><form><input type="text"></form></body>
</html>
"""
        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "output" / "html" / "bad.html"
            html_path.parent.mkdir(parents=True)
            html_path.write_text(html, encoding="utf-8")

            res = run_hook("lint_html.py", {"tool_input": {"file_path": str(html_path)}})
            self.assertEqual(res.returncode, 2)
            self.assertIn("HTML-BOUNDARY", res.stderr)
            self.assertIn("HTML-STYLE", res.stderr)


class TestOcrExtract(unittest.TestCase):
    def test_layout_parsing_response_and_page_anchors(self) -> None:
        sample_resp = {
            "result": {
                "layoutParsingResults": [
                    {"markdown": {"text": "# Question 1\nDefine marginal cost."}},
                    {"markdown": {"text": "| Item | Value |\n|---|---|\n| WACC | 8% |"}},
                ]
            }
        }
        pages = ocr_extract.extract_pages_from_response(sample_resp)
        self.assertEqual(len(pages), 2)
        rendered = ocr_extract.render_markdown("exam2025.pdf", pages)
        self.assertIn("<!-- source: exam2025.pdf | p.1 -->", rendered)
        self.assertIn("<!-- source: exam2025.pdf | p.2 -->", rendered)
        self.assertIn("WACC", rendered)


if __name__ == "__main__":
    unittest.main()

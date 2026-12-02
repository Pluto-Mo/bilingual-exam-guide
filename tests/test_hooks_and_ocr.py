#!/usr/bin/env python3
"""验证 3 个确定性 Hooks（含零误报与静默通过）与云端 PaddleOCR 解析器。"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "skills" / "source-ingest" / "scripts"))
sys.path.insert(0, str(REPO_ROOT / "hooks"))

import lint_guide  # noqa: E402
import ocr_extract  # noqa: E402
import protect_raw  # noqa: E402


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


def write_guide(tmp: str, text: str) -> Path:
    guide_path = Path(tmp) / "output" / "guides" / "g.md"
    guide_path.parent.mkdir(parents=True)
    guide_path.write_text(text, encoding="utf-8")
    return guide_path


class TestHookWiring(unittest.TestCase):
    """配置文件里的命令必须在 Agent 切换目录后依然能找到脚本。"""

    def test_claude_commands_survive_cwd_change(self) -> None:
        settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        commands = [
            h["command"]
            for groups in settings["hooks"].values()
            for group in groups
            for h in group["hooks"]
        ]
        self.assertEqual(len(commands), 4)
        payload = json.dumps({"tool_input": {"file_path": "output/guides/ch1.md"}, "cwd": str(REPO_ROOT)})
        with tempfile.TemporaryDirectory() as elsewhere:
            for command in commands:
                res = subprocess.run(
                    command, shell=True, cwd=elsewhere, input=payload, text=True, capture_output=True,
                    env={**os.environ, "CLAUDE_PROJECT_DIR": str(REPO_ROOT)}, check=False,
                )
                self.assertEqual((res.returncode, res.stdout, res.stderr), (0, "", ""), msg=command)

    def test_claude_pretooluse_covers_bash(self) -> None:
        settings = json.loads((REPO_ROOT / ".claude" / "settings.json").read_text(encoding="utf-8"))
        matchers = "|".join(g["matcher"] for g in settings["hooks"]["PreToolUse"])
        for tool in ("Write", "Edit", "NotebookEdit", "Bash"):
            self.assertIn(tool, matchers.split("|"))

    def test_antigravity_command_resolves_from_agents_dir(self) -> None:
        # 实测 Antigravity 在 hooks.json 所在的 .agents/ 目录下执行命令
        hooks = json.loads((REPO_ROOT / ".agents" / "hooks.json").read_text(encoding="utf-8"))
        group = hooks["protect-raw"]["PreToolUse"][0]
        self.assertEqual(group["matcher"], "write_file|edit_file|run_command")
        payload = {
            "hookEventName": "PreToolUse",
            "cwd": str(REPO_ROOT),
            "workspacePaths": [str(REPO_ROOT)],
            "toolCall": {"name": "write_file", "args": {"Path": str(REPO_ROOT / "raw" / "slides" / "lec1.pdf")}},
        }
        res = subprocess.run(
            group["hooks"][0]["command"], shell=True, cwd=REPO_ROOT / ".agents",
            input=json.dumps(payload), text=True, capture_output=True, check=False,
        )
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        out = json.loads(res.stdout)
        self.assertEqual(out["decision"], "deny")
        self.assertIn("只读", out["reason"])


class TestProtectRawAntigravity(unittest.TestCase):
    def _run(self, name: str, args: dict) -> dict:
        res = run_hook("protect_raw.py", {
            "hookEventName": "PreToolUse", "cwd": str(REPO_ROOT), "workspacePaths": [str(REPO_ROOT)],
            "toolCall": {"name": name, "args": args},
        })
        self.assertEqual(res.returncode, 0, msg=res.stderr)
        return json.loads(res.stdout)

    def test_allows_output_write_with_explicit_decision(self) -> None:
        out = self._run("write_file", {"Path": str(REPO_ROOT / "output" / "guides" / "ch1.md"), "Content": "x"})
        self.assertEqual(out, {"decision": "allow"})

    def test_denies_shell_delete(self) -> None:
        out = self._run("run_command", {"CommandLine": "rm -rf raw/textbook"})
        self.assertEqual(out["decision"], "deny")


class TestProtectRawPaths(unittest.TestCase):
    def test_raw_named_directory_outside_workspace_is_not_protected(self) -> None:
        self.assertFalse(protect_raw.is_in_raw("/Users/someone/raw/notes/output.md", str(REPO_ROOT)))

    def test_relative_path_resolved_against_cwd(self) -> None:
        self.assertTrue(protect_raw.is_in_raw("../raw/slides/lec1.pdf", str(REPO_ROOT / "output")))
        self.assertTrue(protect_raw.is_in_raw("lec1.pdf", str(REPO_ROOT / "raw" / "slides")))
        self.assertFalse(protect_raw.is_in_raw("raw.md", str(REPO_ROOT / "output")))

    def test_gitkeep_is_exempt(self) -> None:
        self.assertFalse(protect_raw.is_in_raw("raw/slides/.gitkeep", str(REPO_ROOT)))


class TestProtectRawShell(unittest.TestCase):
    BLOCKED = [
        "rm raw/past-exams/2025.pdf",
        "rm -rf raw",
        "rm -f ./raw/slides/*.pdf",
        "mv raw/slides/lec1.pdf output/parsed/",
        "cp output/parsed/a.md raw/textbook/a.md",
        "echo hi > raw/slides/note.txt",
        "cat output/x.md >> raw/slides/note.txt",
        "sed -i '' 's/a/b/' raw/slides/outline.md",
        "perl -pi -e 's/a/b/' raw/slides/outline.md",
        "ls output | tee raw/list.txt",
        "cd raw/slides && rm lec1.pdf",
        "ls && touch raw/slides/new.pdf",
        "find raw -name '*.tmp' -delete",
        "find raw -name '*.tmp' -exec rm {} +",
        "find raw -name '*.tmp' | xargs rm",
        "git clean -fdx",
        "git rm raw/slides/lec1.pdf",
        "sudo rm raw/slides/lec1.pdf",
        "dd if=/dev/zero of=raw/slides/lec1.pdf",
        f"rm {REPO_ROOT}/raw/slides/lec1.pdf",
    ]
    ALLOWED = [
        "ls -la raw/past-exams",
        "cat raw/slides/outline.md",
        "python3 skills/source-ingest/scripts/ocr_extract.py raw/ --out output/parsed",
        "python3 skills/source-ingest/scripts/ocr_extract.py raw/ --dry-run",
        "cp raw/slides/lec1.pdf output/parsed/",
        "pdftotext raw/textbook/book.pdf output/parsed/book.txt",
        "cat raw/slides/outline.md > output/parsed/outline.md",
        "grep -rn 'marginal' raw/ | head -20",
        "sed -n '1,20p' raw/slides/outline.md",
        "find raw -name '*.pdf'",
        "rm output/parsed/old.md",
        "git clean -fd output",
        "rm raw/slides/.gitkeep",
        "wc -l raw/slides/outline.md 2>/dev/null",
    ]

    def test_blocks_commands_that_modify_raw(self) -> None:
        for command in self.BLOCKED:
            with self.subTest(command=command):
                self.assertIsNotNone(protect_raw.command_writes_raw(command, str(REPO_ROOT)))

    def test_allows_read_only_and_output_commands(self) -> None:
        for command in self.ALLOWED:
            with self.subTest(command=command):
                self.assertIsNone(protect_raw.command_writes_raw(command, str(REPO_ROOT)))

    def test_claude_bash_payload_is_blocked_with_exit_2(self) -> None:
        res = run_hook("protect_raw.py", {
            "tool_name": "Bash", "cwd": str(REPO_ROOT),
            "tool_input": {"command": "rm -rf raw/past-exams"},
        })
        self.assertEqual(res.returncode, 2)
        self.assertIn("拦截命令", res.stderr)


class TestLintGuideChannels(unittest.TestCase):
    WARN_ONLY = "包括财政政策（Fiscal Policy）、货币政策（Monetary Policy）等，都会移动总需求（Aggregate Demand）曲线（lec4 p.2）。\n"

    def test_warning_reaches_claude_as_additional_context(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_guide(tmp, self.WARN_ONLY)
            res = run_hook("lint_guide.py", {"tool_input": {"file_path": str(path)}})
            self.assertEqual(res.returncode, 0)
            self.assertEqual(res.stderr, "")
            out = json.loads(res.stdout)["hookSpecificOutput"]
            self.assertEqual(out["hookEventName"], "PostToolUse")
            self.assertIn("STC-2.6", out["additionalContext"])

    def test_command_line_mode_prints_plain_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_guide(tmp, self.WARN_ONLY)
            res = subprocess.run(
                [sys.executable, str(REPO_ROOT / "hooks" / "lint_guide.py"), str(path)],
                text=True, capture_output=True, check=False,
            )
            self.assertEqual(res.returncode, 0)
            self.assertTrue(res.stdout.startswith("[lint_guide]"))

    def test_relative_path_resolved_against_payload_cwd(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            write_guide(tmp, "总而言之，利率（Interest Rate）下降（lec1 p.1）。\n")
            res = run_hook("lint_guide.py", {"cwd": tmp, "tool_input": {"file_path": "output/guides/g.md"}})
            self.assertEqual(res.returncode, 2)
            self.assertIn("STC-1.7", res.stderr)


class TestLintGuideRules(unittest.TestCase):
    def rules(self, text: str) -> list:
        return [f.rule for f in lint_guide.lint_markdown(text)]

    def test_equality_sentence_is_not_an_open_list(self) -> None:
        for line in (
            "利润最大化时边际收益（Marginal Revenue）与边际成本（Marginal Cost）相等。",
            "两国的收入水平不等，贸易结构也不同。",
            "该国属于中等收入国家，收入水平中等。",
        ):
            with self.subTest(line=line):
                self.assertNotIn("STC-2.6", self.rules(line + "\n"))

    def test_open_list_variants_are_flagged(self) -> None:
        for line in (
            "工具包括利率、准备金率等。",
            "工具包括利率、准备金率等，都由央行控制。",
            "影响因素很多（如利率、汇率等）。",
            "工具包括利率、准备金率等等",
        ):
            with self.subTest(line=line):
                self.assertIn("STC-2.6", self.rules(line + "\n"))

    def test_english_in_frontmatter_code_and_citations_is_not_a_term(self) -> None:
        body = "需求上升会推高均衡价格并且增加均衡数量（lec 3 p.4）。\n" * 20
        text = "---\ntitle: Chapter Three Demand\n---\n" + body + "```mermaid\nflowchart LR\n```\n<span>x</span>\n"
        self.assertIn("BILINGUAL-01", self.rules(text))

    def test_term_requirement_scales_with_length(self) -> None:
        line = "需求（Demand）上升会推高均衡价格（Equilibrium Price）并增加数量（lec3 p.4）。\n"
        # 每行 16 个中文字、3 个英文术语词：400 字要求 3 个，1600 字要求 5 个
        self.assertNotIn("BILINGUAL-01", self.rules(line * 25))
        self.assertIn("BILINGUAL-01", self.rules(line * 100))

    def test_single_marker_does_not_ground_a_long_guide(self) -> None:
        line = "需求（Demand）上升会推高均衡价格（Equilibrium Price）并增加数量（Quantity）。\n"
        self.assertIn("GROUNDING-01", self.rules(line * 120 + "⚠️ 资料缺失\n"))

    def test_soft_marks_only_is_a_warning_not_a_block(self) -> None:
        line = "需求（Demand）上升会推高均衡价格（Equilibrium Price）并增加数量（Quantity）🟡。\n"
        found = {f.rule: f.level for f in lint_guide.lint_markdown(line * 25)}
        self.assertNotIn("GROUNDING-01", found)
        self.assertEqual(found.get("GROUNDING-02"), "WARN")

    def test_citation_inside_exam_quote_counts(self) -> None:
        line = "需求（Demand）上升会推高均衡价格（Equilibrium Price）并增加数量（Quantity）。\n"
        text = line * 25 + "\n> Explain the shift in demand. (exam2025 q2)\n"
        self.assertNotIn("GROUNDING-01", self.rules(text))


class TestLintHtmlChannels(unittest.TestCase):
    def test_warning_reaches_claude_as_additional_context(self) -> None:
        html = "<!doctype html><html><body><main><h1>货币政策</h1></main></body></html>"
        with tempfile.TemporaryDirectory() as tmp:
            html_path = Path(tmp) / "index.html"
            html_path.write_text(html, encoding="utf-8")
            res = run_hook("lint_html.py", {"tool_input": {"file_path": str(html_path)}})
            self.assertEqual(res.returncode, 0)
            self.assertIn("HTML-PRINT", json.loads(res.stdout)["hookSpecificOutput"]["additionalContext"])


class TestAntigravityLintInjection(unittest.TestCase):
    """Antigravity：PostToolUse 暂存质检结果，PreInvocation 注入给模型。"""

    BAD = "总而言之，央行降息会对投资（Investment）进行分析（lec1 p.1）。\n"
    GOOD = "央行降息降低借贷成本，刺激投资（Investment）（lec1 p.1）。\n"

    def setUp(self) -> None:
        self.conversation = f"test-{os.getpid()}-{self.id()}"
        self.addCleanup(self.flush)

    def post_write(self, path: Path, conversation: str = "") -> None:
        res = run_hook(f"{'lint_html' if path.suffix == '.html' else 'lint_guide'}.py", {
            "hookEventName": "PostToolUse", "conversationId": conversation or self.conversation,
            "cwd": str(path.parent), "workspacePaths": [str(path.parent)], "error": "",
            "toolCall": {"id": "c1", "name": "write_file", "args": {"Path": str(path), "Content": "…"}},
        })
        self.assertEqual((res.returncode, res.stdout.strip(), res.stderr), (0, "{}", ""))

    def flush(self, conversation: str = "") -> dict:
        res = run_hook("flush_findings.py", {
            "hookEventName": "PreInvocation", "conversationId": conversation or self.conversation,
            "invocationNum": 1, "initialNumSteps": 3,
        })
        self.assertEqual((res.returncode, res.stderr), (0, ""))
        return json.loads(res.stdout)

    def test_findings_are_injected_once_before_next_model_call(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_guide(tmp, self.BAD)
            self.post_write(path)
            steps = self.flush()["injectSteps"]
            self.assertEqual(len(steps), 1)
            message = steps[0]["systemMessage"]["systemMessage"]
            self.assertIn("STC-1.7", message)
            self.assertIn("必须修改", message)
            self.assertEqual(self.flush(), {})

    def test_clean_file_injects_nothing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.post_write(write_guide(tmp, self.GOOD))
            self.assertEqual(self.flush(), {})

    def test_fix_before_flush_clears_stale_finding(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = write_guide(tmp, self.BAD)
            self.post_write(path)
            path.write_text(self.GOOD, encoding="utf-8")
            self.post_write(path)
            self.assertEqual(self.flush(), {})

    def test_findings_stay_within_their_conversation(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            self.post_write(write_guide(tmp, self.BAD))
            self.assertEqual(self.flush(self.conversation + "-other"), {})
            self.assertIn("injectSteps", self.flush())

    def test_guide_and_html_findings_are_both_delivered(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            guide = write_guide(tmp, self.BAD)
            page = Path(tmp) / "index.html"
            page.write_text("<html><body><form></form></body></html>", encoding="utf-8")
            self.post_write(guide)
            self.post_write(page)
            message = self.flush()["injectSteps"][0]["systemMessage"]["systemMessage"]
            self.assertIn("[lint_guide]", message)
            self.assertIn("[lint_html]", message)

    def test_hooks_json_wires_lint_and_flush_from_agents_dir(self) -> None:
        hooks = json.loads((REPO_ROOT / ".agents" / "hooks.json").read_text(encoding="utf-8"))["lint"]
        post = hooks["PostToolUse"][0]
        self.assertEqual(post["matcher"], "write_file|edit_file")
        commands = [h["command"] for h in post["hooks"]] + [h["command"] for h in hooks["PreInvocation"]]
        self.assertEqual(len(commands), 3)
        payload = json.dumps({"hookEventName": "PreInvocation", "conversationId": self.conversation})
        for command in commands:
            res = subprocess.run(
                command, shell=True, cwd=REPO_ROOT / ".agents", input=payload,
                text=True, capture_output=True, check=False,
            )
            self.assertEqual((res.returncode, res.stdout.strip(), res.stderr), (0, "{}", ""), msg=command)


class TestOcrIngestPipeline(unittest.TestCase):
    def test_token_alone_selects_official_async_endpoint(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / ".env").write_text("PADDLE_OCR_TOKEN=abc\n", encoding="utf-8")
            env = {k: os.environ.pop(k) for k in list(os.environ) if k.startswith("PADDLE_OCR_")}
            try:
                url, token, model = ocr_extract.get_config(Path(tmp))
            finally:
                os.environ.update(env)
        self.assertEqual((url, token, model), (ocr_extract.OFFICIAL_JOB_URL, "abc", ocr_extract.DEFAULT_MODEL))
        self.assertTrue(ocr_extract.is_job_api(url))
        self.assertFalse(ocr_extract.is_job_api("https://x.aistudio-app.com/layout-parsing"))

    def test_collects_office_files_and_skips_lock_files(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            for name in ("a.docx", "b.pptx", "c.pdf", "~$a.docx", "notes.txt", ".gitkeep"):
                (Path(tmp) / name).write_bytes(b"x")
            found = [p.name for p in ocr_extract.collect_files(Path(tmp))]
        self.assertEqual(found, ["a.docx", "b.pptx", "c.pdf"])

    def test_same_stem_in_different_folders_gets_distinct_outputs(self) -> None:
        files = [Path("raw/past-exams/2025.pdf"), Path("raw/slides/2025.pptx"), Path("raw/slides/lec1.pptx")]
        names = ocr_extract.assign_output_names(files)
        self.assertEqual(names[files[2]], "lec1")
        self.assertEqual(len(set(names.values())), 3)
        self.assertEqual(names[files[0]], "past-exams__2025")

    def test_job_jsonl_pages_are_numbered_across_lines(self) -> None:
        line = lambda *texts: json.dumps({"result": {"layoutParsingResults": [
            {"markdown": {"text": t, "images": {f"imgs/{t}.jpg": f"https://example.invalid/{t}"}}} for t in texts
        ]}})
        pages, images = ocr_extract.parse_job_jsonl(line("a", "b") + "\n\n" + line("c") + "\n")
        self.assertEqual(pages, [(1, "a"), (2, "b"), (3, "c")])
        self.assertEqual(sorted(images), ["imgs/a.jpg", "imgs/b.jpg", "imgs/c.jpg"])

    def test_blank_page_is_told_apart_from_failed_recognition(self) -> None:
        page = lambda boxes: {"markdown": {"text": ""}, "prunedResult": {"layout_det_res": {"boxes": boxes}, "parsing_res_list": []}}
        text = json.dumps({"result": {"layoutParsingResults": [page([]), page([{"label": "image"}]), {"markdown": {"text": ""}}]}})
        pages, _ = ocr_extract.parse_job_jsonl(text)
        self.assertEqual([t for _, t in pages], [ocr_extract.BLANK_PAGE, "", ""])
        rendered = ocr_extract.render_markdown("a.pdf", pages)
        self.assertEqual(rendered.count("⚠️"), 2)

    def test_converted_documents_record_which_pdf_page_numbers_refer_to(self) -> None:
        rendered = ocr_extract.render_markdown("lec1.pptx", [(1, "x")], "_pdf/lec1.pdf")
        self.assertIn("page_numbers_refer_to: _pdf/lec1.pdf", rendered)
        self.assertIn("<!-- source: lec1.pptx | p.1 -->", rendered)

    def test_image_links_point_into_assets_folder(self) -> None:
        text = '<img src="imgs/a.jpg"> ![](imgs/a.jpg)'
        out = ocr_extract.relink_images(text, {"imgs/a.jpg": "u"}, "lec1.assets")
        self.assertEqual(out, '<img src="lec1.assets/imgs/a.jpg"> ![](lec1.assets/imgs/a.jpg)')

    def test_repack_recovers_archive_with_bad_member_crc(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            broken, fixed = Path(tmp) / "broken.docx", Path(tmp) / "fixed.docx"
            with zipfile.ZipFile(broken, "w", zipfile.ZIP_STORED) as z:
                z.writestr("word/document.xml", "<doc/>")
                z.writestr("word/media/image1.png", b"PNGDATA-PNGDATA")
            data = bytearray(broken.read_bytes())
            data[data.index(b"PNGDATA")] ^= 0xFF  # 改坏图片内容，使其与记录的 CRC 不符
            broken.write_bytes(bytes(data))
            with self.assertRaises(zipfile.BadZipFile):
                zipfile.ZipFile(broken).read("word/media/image1.png")
            self.assertTrue(ocr_extract.repack_office_zip(broken, fixed))
            with zipfile.ZipFile(fixed) as z:
                self.assertIsNone(z.testzip())
                self.assertEqual(z.read("word/document.xml"), b"<doc/>")

    def test_multipart_body_carries_fields_and_file(self) -> None:
        body, content_type = ocr_extract.build_multipart({"model": "M"}, "upload.pdf", b"%PDF")
        boundary = content_type.split("boundary=")[1]
        self.assertTrue(body.endswith(f"--{boundary}--\r\n".encode()))
        self.assertIn(b'name="model"\r\n\r\nM\r\n', body)
        self.assertIn(b'filename="upload.pdf"', body)
        self.assertIn(b"\r\n\r\n%PDF\r\n", body)


def make_workspace(tmp: str) -> Path:
    root = Path(tmp)
    for sub in ("待分类", "past-exams", "slides", "notes", "textbook"):
        (root / "raw" / sub).mkdir(parents=True)
        (root / "raw" / sub / ".gitkeep").touch()
    return root


def make_docx(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("word/document.xml", f"<w:document><w:body><w:p><w:r><w:t>{text}</w:t></w:r></w:p></w:body></w:document>")


class TestIntake(unittest.TestCase):
    def setUp(self) -> None:
        import intake
        self.intake = intake
        self._tmp = tempfile.TemporaryDirectory()
        self.root = make_workspace(self._tmp.name)
        self.inbox = self.root / "raw" / "待分类"

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_scan_reads_opening_text_and_flags_what_it_cannot_take(self) -> None:
        make_docx(self.inbox / "final.docx", "Final Examination Question 1")
        (self.inbox / "scan.png").write_bytes(b"\x89PNG")
        (self.inbox / "all.zip").write_bytes(b"PK")
        (self.root / "raw" / "stray.txt").write_text("lecture notes", encoding="utf-8")
        found = self.intake.scan(self.root)
        by_file = {item["file"]: item for item in found["pending"]}
        self.assertIn("Final Examination", by_file["raw/待分类/final.docx"]["sample"])
        self.assertTrue(by_file["raw/待分类/scan.png"]["no_text"])
        self.assertIn("raw/stray.txt", by_file)
        self.assertEqual([s["file"] for s in found["skipped"]], ["raw/待分类/all.zip"])

    def test_apply_moves_keeps_name_and_records(self) -> None:
        make_docx(self.inbox / "2024" / "exam.docx", "A")
        res = self.intake.apply_plan(self.root, [{"file": "raw/待分类/2024/exam.docx", "to": "past-exams", "reason": "卷头"}])
        self.assertEqual(res[0]["status"], "moved")
        self.assertTrue((self.root / "raw" / "past-exams" / "2024" / "exam.docx").is_file())
        self.assertFalse((self.inbox / "2024").exists())
        self.assertTrue((self.inbox / ".gitkeep").exists())
        manifest = json.loads((self.root / "output" / "parsed" / "intake_manifest.json").read_text(encoding="utf-8"))
        self.assertEqual((manifest[0]["category"], manifest[0]["reason"]), ("past-exams", "卷头"))

    def test_never_overwrites(self) -> None:
        make_docx(self.root / "raw" / "notes" / "sum.docx", "old")
        make_docx(self.inbox / "sum.docx", "old")
        self.assertEqual(self.intake.move_one(self.root, self.inbox / "sum.docx", "notes")["status"], "duplicate")
        self.assertTrue((self.inbox / "sum.docx").exists())
        make_docx(self.inbox / "sum.docx", "different content")
        res = self.intake.move_one(self.root, self.inbox / "sum.docx", "notes")
        self.assertEqual(res["status"], "moved")
        self.assertIn("重名-", res["to"])
        with zipfile.ZipFile(self.root / "raw" / "notes" / "sum.docx") as z:
            self.assertIn(b"old", z.read("word/document.xml"))

    def test_rejects_bad_category_outside_files_and_filed_files(self) -> None:
        make_docx(self.inbox / "a.docx", "A")
        make_docx(self.root / "raw" / "slides" / "b.docx", "B")
        make_docx(self.root / "output" / "c.docx", "C")
        self.assertEqual(self.intake.move_one(self.root, self.inbox / "a.docx", "exams")["status"], "error")
        self.assertEqual(self.intake.move_one(self.root, self.root / "raw" / "slides" / "b.docx", "notes")["status"], "error")
        self.assertEqual(self.intake.move_one(self.root, self.root / "output" / "c.docx", "notes")["status"], "error")
        res = self.intake.move_one(self.root, self.root / "raw" / "slides" / "b.docx", "notes", reclassify=True)
        self.assertEqual(res["to"], "raw/notes/b.docx")


    def test_material_scattered_in_workspace_is_found_and_moved(self) -> None:
        make_docx(self.root / "期末资料" / "lec1.docx", "Week 1 Lecture")
        make_docx(self.root / "exam.docx", "Final Exam")
        (self.root / "README.md").write_text("# template", encoding="utf-8")
        make_docx(self.root / "skills" / "x" / "tpl.docx", "template asset")
        found = {item["file"]: item["where"] for item in self.intake.scan(self.root)["pending"]}
        self.assertEqual(found, {"exam.docx": "workspace", "期末资料/lec1.docx": "workspace"})
        res = self.intake.apply_plan(self.root, [{"file": "期末资料/lec1.docx", "to": "slides"}, {"file": "exam.docx", "to": "past-exams"}])
        self.assertEqual([r["status"] for r in res], ["moved", "moved"])
        self.assertTrue((self.root / "raw" / "slides" / "lec1.docx").is_file())
        self.assertFalse((self.root / "exam.docx").exists())

    def test_material_outside_workspace_is_copied_and_original_kept(self) -> None:
        with tempfile.TemporaryDirectory() as downloads:
            src = Path(downloads) / "期末" / "notes.docx"
            make_docx(src, "学长总结")
            found = self.intake.scan(self.root, [Path(downloads)])["pending"]
            self.assertEqual([(Path(i["file"]).name, i["where"]) for i in found], [("notes.docx", "outside")])
            res = self.intake.move_one(self.root, src, "notes")
            self.assertEqual((res["status"], res["to"]), ("copied", "raw/notes/notes.docx"))
            self.assertTrue(src.is_file())

    def test_template_files_are_never_taken_as_material(self) -> None:
        (self.root / "README.md").write_text("# template", encoding="utf-8")
        (self.root / "hooks").mkdir()
        (self.root / "hooks" / "notes.txt").write_text("x", encoding="utf-8")
        for path in (self.root / "README.md", self.root / "hooks" / "notes.txt"):
            self.assertEqual(self.intake.move_one(self.root, path, "notes")["status"], "error", msg=str(path))
            self.assertTrue(path.exists())


class TestSetupOcr(unittest.TestCase):
    def setUp(self) -> None:
        import setup_ocr
        self.s = setup_ocr

    def test_cleans_what_students_paste(self) -> None:
        token = "a1b2c3d4e5f6a7b8c9d0e1f2"
        for pasted in (token, f"  \"{token}\"  ", f"PADDLE_OCR_TOKEN={token}", f"PADDLE_OCR_TOKEN=PADDLE_OCR_TOKEN={token}",
                       self.s.PASTE_TEMPLATE + token + "\n"):
            self.assertEqual(self.s.clean_token(pasted), (token, ""), msg=pasted[:30])

    def test_rejects_url_empty_and_sentences(self) -> None:
        for pasted in (self.s.PASTE_TEMPLATE, "https://aistudio.baidu.com/account/accessToken", "我填好了", "abc"):
            token, problem = self.s.clean_token(pasted)
            self.assertEqual(token, "")
            self.assertTrue(problem)

    def test_store_writes_env_removes_paste_file_and_hides_token(self) -> None:
        token = "a1b2c3d4e5f6a7b8c9d0e1f2"
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text("# note\nPADDLE_OCR_TOKEN=your_api_token_here\nPADDLE_OCR_MODEL=PP-StructureV3\n", encoding="utf-8")
            (root / self.s.PASTE_FILE).write_text(self.s.PASTE_TEMPLATE + token, encoding="utf-8")
            result = self.s.store(root, (root / self.s.PASTE_FILE).read_text(encoding="utf-8"), check=False)
            self.assertTrue(result["ok"])
            self.assertNotIn(token, json.dumps(result))
            self.assertFalse((root / self.s.PASTE_FILE).exists())
            env = (root / ".env").read_text(encoding="utf-8")
            self.assertIn(f"PADDLE_OCR_TOKEN={token}", env)
            self.assertIn("PADDLE_OCR_MODEL=PP-StructureV3", env)
            self.assertEqual(env.count("PADDLE_OCR_TOKEN="), 1)


class TestCheckInbox(unittest.TestCase):
    def setUp(self) -> None:
        import check_inbox
        self.c = check_inbox

    def test_silent_when_empty_and_reminds_once_per_batch(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_workspace(tmp)
            session = f"test-{os.getpid()}-{tmp}"
            self.assertEqual(self.c.notice(session, root), "")
            (root / "raw" / "待分类" / "a.pdf").write_bytes(b"%PDF")
            first = self.c.notice(session, root)
            self.assertIn("1 个还没归类", first)
            self.assertIn("OCR 令牌还没配置", first)
            self.assertEqual(self.c.notice(session, root), "")
            (root / "raw" / "待分类" / "b.pdf").write_bytes(b"%PDF")
            self.assertIn("2 个还没归类", self.c.notice(session, root))

    def test_notices_material_scattered_outside_raw(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_workspace(tmp)
            (root / "skills").mkdir()
            (root / "skills" / "asset.pdf").write_bytes(b"%PDF")
            self.assertEqual(self.c.notice(f"s-{tmp}", root), "")
            (root / "期末").mkdir()
            (root / "期末" / "exam.pdf").write_bytes(b"%PDF")
            text = self.c.notice(f"s-{tmp}", root)
            self.assertIn("散落着 1 个", text)
            self.assertIn("intake.py", text)

    def test_repo_hook_is_silent_for_claude_when_nothing_pending(self) -> None:
        if self.c.pending() or self.c.scattered():
            self.skipTest("本机工作区里有待分类文件")
        res = run_hook("check_inbox.py", {"session_id": "s", "prompt": "开始吧"})
        self.assertEqual((res.returncode, res.stdout, res.stderr), (0, "", ""))


class TestInboxGuards(unittest.TestCase):
    def test_shell_cannot_touch_inbox_but_script_can_run(self) -> None:
        for command in ("mv raw/待分类/a.pdf raw/past-exams/", "rm raw/待分类/a.pdf",
                        "python3 -c \"import shutil; shutil.move('raw/待分类/a.pdf', 'raw/notes/a.pdf')\""):
            self.assertIsNotNone(protect_raw.command_writes_raw(command, str(REPO_ROOT)), msg=command)
        for command in ("python3 skills/source-ingest/scripts/intake.py apply output/parsed/_intake_plan.json",
                        "python3 skills/source-ingest/scripts/intake.py scan", "python3 -c \"print(1)\""):
            self.assertIsNone(protect_raw.command_writes_raw(command, str(REPO_ROOT)), msg=command)

    def test_ocr_skips_inbox_unless_pointed_at_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = make_workspace(tmp)
            (root / "raw" / "待分类" / "new.pdf").write_bytes(b"%PDF")
            (root / "raw" / "slides" / "lec.pdf").write_bytes(b"%PDF")
            self.assertEqual([p.name for p in ocr_extract.collect_files(root / "raw")], ["lec.pdf"])
            self.assertEqual([p.name for p in ocr_extract.collect_files(root / "raw" / "待分类")], ["new.pdf"])


FIXTURES = REPO_ROOT / "tests" / "fixtures"
STEM = "> " + "There are ten bonds in a basket and each bond defaults with the same probability every year. " * 2


class TestThreeBookStructure(unittest.TestCase):
    def rules(self, text: str, kind: str) -> dict:
        return {f.rule: f.level for f in lint_guide.lint_markdown(text, kind)}

    def test_kind_comes_from_directory(self) -> None:
        self.assertEqual(lint_guide.guide_kind("output/guides/lecture/02-credit.md"), "lecture")
        self.assertEqual(lint_guide.guide_kind("output/guides/practice/02.md"), "practice")
        self.assertEqual(lint_guide.guide_kind("output/guides/02-credit.md"), "")

    def test_sample_cards_pass_cleanly(self) -> None:
        lecture = (FIXTURES / "lecture_card.md").read_text(encoding="utf-8")
        practice = (FIXTURES / "practice_card.md").read_text(encoding="utf-8")
        self.assertEqual([f for f in lint_guide.lint_markdown(lecture, "lecture") if f.level == "BLOCK"], [])
        self.assertEqual([f for f in lint_guide.lint_markdown(practice, "practice") if f.level == "BLOCK"], [])

    def test_stem_without_on_demand_translation_blocks(self) -> None:
        self.assertEqual(self.rules(f"### 真题 1\n\n{STEM}\n\n译文：篮子里有十只债券。\n", "lecture").get("BILINGUAL-02"), "BLOCK")
        ok = f'### 真题 1\n\n{STEM}\n\n<details class="stem-translation">\n<summary>看译文</summary>\n\n1. 译文\n\n</details>\n'
        self.assertNotIn("BILINGUAL-02", self.rules(ok, "lecture"))

    def test_english_sample_answer_is_not_a_stem(self) -> None:
        self.assertNotIn("BILINGUAL-02", self.rules(f"### 示范答案\n\n{STEM}\n", "lecture"))
        self.assertNotIn("BILINGUAL-02", self.rules(f"### 真题\n\n{STEM}\n", ""))

    def test_identify_and_compute_shorthand_blocks(self) -> None:
        text = (f'### 真题 1\n\n{STEM}\n\n<details class="stem-translation">\n<summary>看译文</summary>\n1. 译文\n</details>\n\n'
                "- **识别**：同质独立 → 二项分布。\n- **计算**：$P = 0.3151$。\n")
        self.assertEqual(self.rules(text, "lecture").get("ZEROBASE-01"), "BLOCK")

    def test_practice_needs_hidden_solution_and_clean_stem(self) -> None:
        self.assertEqual(self.rules(f"### 题 1\n\n{STEM}\n", "practice").get("PRACTICE-01"), "BLOCK")
        marked = f'### 题 1\n\n> There are <mark class="cue-data">10 bonds</mark>.\n\n<details class="drill-solution">\n<summary>答案</summary>\n0.3151\n</details>\n'
        self.assertEqual(self.rules(marked, "practice").get("PRACTICE-02"), "BLOCK")

    def test_study_schedule_blocks_but_weights_pass(self) -> None:
        self.assertEqual(self.rules("## 安排\n\n第 1 天：复习流动性风险。\n", "map").get("COACH-01"), "BLOCK")
        self.assertNotIn("COACH-01", self.rules("## 权重\n\n必拿：二项分布，四套卷里出现三次。⚠️ 无原卷截图。\n", "map"))

    def test_map_must_not_annotate_stems(self) -> None:
        text = '## 考点\n\n> There are <mark class="cue-data">10 bonds</mark>.\n\n⚠️ 无截图\n'
        self.assertEqual(self.rules(text, "map").get("MAP-02"), "BLOCK")
        self.assertNotIn("MAP-02", self.rules(text, "lecture"))

    def test_map_keeps_trigger_table_and_solving_out_and_errata_last(self) -> None:
        self.assertEqual(self.rules("## 四、二语应试语言桥：触发词表\n\n⚠️\n", "map").get("MAP-03"), "BLOCK")
        self.assertEqual(self.rules("## 表\n\n| 符号 | 含义 |\n| :-- | :-- |\n\n⚠️\n", "map").get("MAP-02"), "BLOCK")
        errata = "## 附录 B：口径冲突与原卷勘误\n\n⚠️ 见下。\n"
        found = {f.rule for f in lint_guide.lint_markdown(errata, "map", is_last_file=False)}
        self.assertIn("MAP-04", found)
        self.assertNotIn("MAP-04", self.rules(errata, "map"))

    def test_lecture_card_needs_route_diagram(self) -> None:
        card = (FIXTURES / "lecture_card.md").read_text(encoding="utf-8")
        self.assertNotIn("LECTURE-01", self.rules(card, "lecture"))
        self.assertEqual(self.rules(re.sub(r"```mermaid.*?```", "", card, flags=re.S), "lecture").get("LECTURE-01"), "BLOCK")

    def test_translation_must_not_repeat_english(self) -> None:
        text = ('<details class="stem-translation">\n<summary>看译文</summary>\n\n'
                "1. *The probability of any one bond defaulting is completely independent of the others.* → 互相独立。\n\n</details>\n")
        self.assertEqual(self.rules(text, "practice").get("BILINGUAL-03"), "BLOCK")

    def test_translation_lines_skip_style_rules(self) -> None:
        long_line = "1. " + "这是一句很长的逐句对照译文" * 6
        text = f'<details class="stem-translation">\n<summary>看译文</summary>\n\n{long_line}\n\n</details>\n'
        self.assertNotIn("STC-2.1", self.rules(text, "lecture"))


class TestLintHtmlWebGuidance(unittest.TestCase):
    def setUp(self) -> None:
        sys.path.insert(0, str(REPO_ROOT / "hooks"))
        import lint_html
        self.lint = lint_html.lint_html

    BASE = '<style>@media print{}</style><nav><a href="#a">a</a></nav>'

    def test_title_tooltip_and_inline_handler_block(self) -> None:
        blocks, _ = self.lint(self.BASE + '<abbr title="Loss Given Default">LGD</abbr><button onclick="window.print()">打印</button>')
        self.assertTrue(any("HTML-MWG-TOOLTIP" in b for b in blocks))
        self.assertTrue(any("HTML-MWG-HANDLER" in b for b in blocks))

    def test_details_popover_and_dialog_form_pass(self) -> None:
        html = (self.BASE + '<button popovertarget="print-menu">打印 / 导出 PDF</button><nav><details><summary>第 1 章</summary><a href="#s1">1.1</a></details></nav>'
                '<figure class="exam-stem"><blockquote lang="en">Q</blockquote></figure>'
                '<details class="stem-translation"><summary>看译文</summary><p>译</p></details>'
                '<button type="button" popovertarget="g1">?</button><div id="g1" popover>注</div>'
                '<dialog><form method="dialog"><button>关闭</button></form></dialog>'
                '<img src="shots/q4.png" alt="Q4 原卷" width="1190" height="377">'
                '<style>.wrap{mask-image:linear-gradient(to right, black, transparent)}</style>')
        self.assertEqual(self.lint(html), ([], []))

    def test_stem_without_translation_toggle_blocks(self) -> None:
        blocks, _ = self.lint(self.BASE + '<figure class="exam-stem"><blockquote lang="en">Q</blockquote></figure>')
        self.assertTrue(any("HTML-BILINGUAL-TOGGLE" in b for b in blocks))

    def test_answer_inputs_and_heading_in_summary_block(self) -> None:
        blocks, _ = self.lint(self.BASE + '<input type="radio" name="q1"><details><summary><h3>题</h3></summary></details>')
        self.assertTrue(any("作答输入框" in b for b in blocks))
        self.assertTrue(any("HTML-MWG-SUMMARY" in b for b in blocks))

    def test_unrendered_formula_source_blocks(self) -> None:
        blocks, _ = self.lint(self.BASE + r"<p>权重：$\frac{$720,000}{$3,000,000,000}$</p>")
        self.assertTrue(any("HTML-MATH" in b for b in blocks))
        ok = self.BASE + r"<p><math><mfrac><mn>1</mn><mn>2</mn></mfrac><annotation>\frac{1}{2}</annotation></math></p><code>\frac</code>"
        self.assertEqual(self.lint(ok)[0], [])

    def test_brand_sticky_stem_and_map_boundary(self) -> None:
        import lint_html
        stem = '<figure class="exam-stem"><blockquote lang="en">Q</blockquote></figure><details class="stem-translation"><summary>译</summary></details>'
        blocks, warns = lint_html.lint_html(self.BASE + "<h1>ECON101 应试教辅</h1>" + stem, "ECON101-lecture.html")
        self.assertTrue(any("HTML-BRAND" in b for b in blocks))
        self.assertTrue(any("HTML-STICKY-STEM" in b for b in blocks))
        self.assertTrue(any("HTML-TOP-PRINT" in w for w in warns))
        good = (self.BASE + '<style>.stem-pin-panel{position: sticky}</style><button popovertarget="print-menu">打印 / 导出 PDF</button>'
                '<nav><details><summary>第 1 章</summary><a href="#s1">1.1</a></details></nav>'
                '<div class="question-card-stage">' + stem + "</div>")
        self.assertEqual(lint_html.lint_html(good, "ECON101-lecture.html"), ([], []))
        blocks, _ = lint_html.lint_html(self.BASE + '<mark class="cue-trigger">x</mark>', "ECON101-map.html")
        self.assertTrue(any("HTML-MAP-BOUNDARY" in b for b in blocks))

    def test_image_without_dimensions_warns(self) -> None:
        _, warns = self.lint(self.BASE + '<img src="a.png" alt="x">')
        self.assertTrue(any("HTML-MWG-IMG" in w for w in warns))


class TestPageShots(unittest.TestCase):
    def setUp(self) -> None:
        import page_shots
        self.ps = page_shots
        self.xhtml = ('<page width="600" height="800">'
                      '<word xMin="72" yMin="80" xMax="118" yMax="92">Question</word><word xMin="121" yMin="80" xMax="131" yMax="92">4:</word>'
                      '<word xMin="72" yMin="100" xMax="100" yMax="112">There</word>'
                      '<word xMin="72" yMin="400" xMax="118" yMax="412">Question</word><word xMin="121" yMin="400" xMax="131" yMax="412">5:</word>'
                      '<word xMin="72" yMin="700" xMax="100" yMax="712">End</word></page>')

    def test_crops_between_two_questions(self) -> None:
        height, words = self.ps.parse_bbox(self.xhtml)
        top, bottom = self.ps.crop_range(height, words, "Question 4", "Question 5")
        self.assertAlmostEqual(top, 80 / 800 - self.ps.MARGIN)
        self.assertAlmostEqual(bottom, 400 / 800)

    def test_last_question_runs_to_end_of_text(self) -> None:
        height, words = self.ps.parse_bbox(self.xhtml)
        top, bottom = self.ps.crop_range(height, words, "question 5:", "")
        self.assertAlmostEqual(top, 0.5 - self.ps.MARGIN)
        self.assertAlmostEqual(bottom, 712 / 800 + self.ps.MARGIN)

    def test_missing_anchor_or_scanned_page_returns_none(self) -> None:
        height, words = self.ps.parse_bbox(self.xhtml)
        self.assertIsNone(self.ps.crop_range(height, words, "Question 9", ""))
        self.assertIsNone(self.ps.crop_range(800, [], "Question 4", ""))

    def test_refuses_to_write_into_raw(self) -> None:
        self.assertTrue(self.ps.in_raw(REPO_ROOT / "raw" / "past-exams" / "q4.png"))
        self.assertFalse(self.ps.in_raw(REPO_ROOT / "output" / "html" / "shots" / "q4.png"))


if __name__ == "__main__":
    unittest.main()

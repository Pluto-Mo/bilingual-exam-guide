#!/usr/bin/env python3
"""PreToolUse Hook：保护 raw/ 目录严格只读。

- 文件写入类工具（Write / Edit / write_file / edit_file …）：目标落在 raw/ 下即拦截。
- Shell 工具（Bash / run_command）：识别会改动 raw/ 的常见命令（rm、mv、重定向、sed -i、
  cp 到 raw/、git clean -x …）并拦截；只读命令（ls、cat、OCR 脚本、从 raw/ 复制出去）放行。
- 其余情况静默放行。

Shell 检查是尽力而为的静态识别：变量展开、`python -c` 之类解释器内部的写入识别不到，
它防的是误操作，不是蓄意绕过。
"""

from __future__ import annotations

import os
import re
import shlex
from pathlib import Path
from typing import List, Optional

from hook_io import REPO_ROOT, allow, deny, read_event, resolve

RAW_DIR = Path(os.path.realpath(REPO_ROOT / "raw"))

SEPARATORS = {";", "&&", "||", "|", "|&", "&", "(", ")", ";;"}
WRAPPERS = {"sudo", "env", "command", "time", "nohup", "exec", "builtin"}
# 任一参数落在 raw/ 就算改动
MUTATE_ANY = {"rm", "rmdir", "unlink", "mv", "truncate", "shred", "touch", "chmod", "chown", "tee", "mkdir", "mkfifo"}
# 只有「目的地」（最后一个参数）落在 raw/ 才算改动
MUTATE_DEST = {"cp", "rsync", "install", "ln", "scp", "ditto"}
IN_PLACE_EDITORS = {"sed", "gsed", "perl", "ruby"}
INLINE_INTERPRETERS = {"python", "python3", "perl", "ruby", "node"}
IN_PLACE_FLAG_RE = re.compile(r"^-[A-Za-z]*i|^--in-place")
GIT_CLEAN_IGNORED_RE = re.compile(r"^-[A-Za-z]*[xX]")
ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def is_in_raw(file_path: str, cwd: str = "") -> bool:
    if not file_path:
        return False
    # 允许仓库初始化维护占位文件
    if Path(file_path).name == ".gitkeep":
        return False
    target = resolve(file_path, cwd)
    if target == RAW_DIR or RAW_DIR in target.parents:
        return True
    # 调用方没给 cwd 时，相对路径无法可靠定位；显式以 raw/ 开头的仍按工作区根解释
    if not cwd and not Path(file_path).is_absolute():
        return Path(os.path.normpath(file_path)).parts[:1] == ("raw",)
    return False


def _tokenize(command: str) -> List[str]:
    try:
        lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
        lexer.whitespace_split = True
        return list(lexer)
    except ValueError:
        # 引号不配对（heredoc 等）：退回粗切分，尽量保留检查能力
        return [tok.strip("'\"") for tok in re.split(r"\s+|(?<=[;&|])|(?=[;&|])", command) if tok]


def _segment_offence(seg: List[str], cwd: str, whole: List[str]) -> Optional[str]:
    # 1. 重定向写入 raw/
    words: List[str] = []
    skip_next = False
    for i, tok in enumerate(seg):
        if skip_next:
            skip_next = False
            continue
        if tok and set(tok) <= set("<>&|") and ">" in tok:
            target = seg[i + 1] if i + 1 < len(seg) else ""
            if is_in_raw(target, cwd):
                return f"重定向写入 {target}"
            skip_next = True
            continue
        words.append(tok)

    while words and (ENV_ASSIGN_RE.match(words[0]) or Path(words[0]).name in WRAPPERS):
        words.pop(0)
    if not words:
        return None

    cmd = Path(words[0]).name
    options = [w for w in words[1:] if w.startswith("-")]
    args = [w for w in words[1:] if not w.startswith("-")]
    raw_args = [a for a in args if is_in_raw(a, cwd)]

    if cmd in MUTATE_ANY and raw_args:
        return f"{cmd} {raw_args[0]}"
    if cmd in MUTATE_DEST and args and is_in_raw(args[-1], cwd):
        return f"{cmd} … {args[-1]}"
    if cmd in IN_PLACE_EDITORS and raw_args and any(IN_PLACE_FLAG_RE.match(o) for o in options):
        return f"{cmd} 原地改写 {raw_args[0]}"
    if cmd in INLINE_INTERPRETERS and any(o in {"-c", "-e"} for o in options):
        if any("raw/" in w or w.rstrip("'\")") .endswith("raw") for w in words[1:]):
            return f"{cmd} 内联脚本涉及 raw/"
    if cmd == "dd":
        for a in args:
            if a.startswith("of=") and is_in_raw(a[3:], cwd):
                return f"dd {a}"
    if cmd == "git" and args:
        sub, paths = args[0], args[1:]
        if sub in {"rm", "mv"} and any(is_in_raw(p, cwd) for p in paths):
            return f"git {sub} 涉及 raw/"
        if sub == "clean" and any(GIT_CLEAN_IGNORED_RE.match(o) for o in options):
            if not paths or any(is_in_raw(p, cwd) for p in paths):
                return "git clean -x/-X 会删除被 .gitignore 忽略的 raw/ 课程资料"
    if cmd == "find" and raw_args:
        if "-delete" in words:
            return f"find {raw_args[0]} -delete"
        for flag in ("-exec", "-execdir", "-ok"):
            if flag in words:
                nxt = words[words.index(flag) + 1 :][:1]
                if nxt and Path(nxt[0]).name in MUTATE_ANY:
                    return f"find {raw_args[0]} {flag} {nxt[0]}"
    if cmd == "xargs":
        sub = next((Path(a).name for a in args), "")
        if sub in MUTATE_ANY and any(is_in_raw(t, cwd) for t in whole if not t.startswith("-")):
            return f"xargs {sub} 作用于 raw/ 下的文件"
    return None


def command_writes_raw(command: str, cwd: str = "") -> Optional[str]:
    """命令会改动 raw/ 时返回简短说明，否则返回 None。"""
    tokens = _tokenize(command)
    cwd = cwd or str(REPO_ROOT)
    seg: List[str] = []
    for tok in tokens + [";"]:
        if tok not in SEPARATORS:
            seg.append(tok)
            continue
        if seg:
            offence = _segment_offence(seg, cwd, tokens)
            if offence:
                return offence
            # 跟踪 `cd raw && rm x.pdf` 这类先切目录再操作的写法
            if seg[0] == "cd" and len(seg) > 1:
                cwd = str(resolve(seg[1], cwd))
        seg = []
    return None


def main() -> int:
    event = read_event()
    if event is None:
        return 0

    hint = (
        "raw/ 为只读原始课程资料区，严禁修改。请将所有解析结果、教辅正文与 HTML 写入 output/。\n"
        "要把资料放进 raw/（不管它现在在待分类区、工作区别处还是工作区外），不要用 mv / cp，改用入库脚本：\n"
        "  python3 skills/source-ingest/scripts/intake.py scan [资料所在的路径]\n"
        "  python3 skills/source-ingest/scripts/intake.py apply <方案.json>"
    )
    if event.path and is_in_raw(event.path, event.cwd):
        return deny(event, f"[protect_raw] 拦截写入：{event.path}\n{hint}")
    if event.command:
        offence = command_writes_raw(event.command, event.cwd)
        if offence:
            return deny(event, f"[protect_raw] 拦截命令：{offence}\n{hint}")
    return allow(event)


if __name__ == "__main__":
    raise SystemExit(main())

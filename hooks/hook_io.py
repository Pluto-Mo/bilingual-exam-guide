#!/usr/bin/env python3
"""三个 Hook 共用的输入解析与结果回传。

同一份脚本服务三种调用方，协议各不相同：
- Claude Code：stdin 为 snake_case JSON（tool_input.file_path / tool_input.command）。
  阻塞 = exit 2 + stderr；非阻塞提醒 = exit 0 + stdout 上的 additionalContext JSON
  （PostToolUse 的纯文本 stdout 不会进入模型上下文）。
- Antigravity：stdin 为 camelCase JSON（toolCall.args.Path / toolCall.args.CommandLine）。
  PreToolUse 必须在 stdout 返回 {"decision": ...}；PostToolUse 只接受 {}。
- 命令行：`python3 hooks/lint_guide.py <文件>`，纯文本输出，供人或 Agent 手动自检。
"""

from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Event:
    host: str  # "cli" | "claude" | "antigravity"
    path: str = ""
    command: str = ""
    cwd: str = ""


def _first_str(mapping: object, *keys: str) -> str:
    if not isinstance(mapping, dict):
        return ""
    for key in keys:
        val = mapping.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def read_event() -> Optional[Event]:
    if len(sys.argv) > 1:
        return Event("cli", path=sys.argv[1], cwd=os.getcwd())

    raw_stdin = sys.stdin.read().strip()
    if not raw_stdin:
        return None
    try:
        payload = json.loads(raw_stdin)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None

    tool_call = payload.get("toolCall")
    if isinstance(tool_call, dict):
        args = tool_call.get("args")
        roots = payload.get("workspacePaths")
        cwd = _first_str(payload, "cwd")
        if not cwd and isinstance(roots, list) and roots and isinstance(roots[0], str):
            cwd = roots[0]
        return Event(
            "antigravity",
            path=_first_str(args, "Path", "TargetFile", "AbsolutePath"),
            command=_first_str(args, "CommandLine"),
            cwd=cwd,
        )

    tool_input = payload.get("tool_input")
    return Event(
        "claude",
        path=_first_str(tool_input, "file_path", "notebook_path", "path", "target_file"),
        command=_first_str(tool_input, "command"),
        cwd=_first_str(payload, "cwd"),
    )


def resolve(path: str, cwd: str = "") -> Path:
    """把工具参数里的路径还原成绝对真实路径（展开 ~、相对路径与软链）。"""
    p = Path(os.path.expanduser(path))
    if not p.is_absolute():
        p = Path(cwd or os.getcwd()) / p
    return Path(os.path.realpath(p))


def allow(event: Event) -> int:
    """PreToolUse 放行：Claude Code 保持 0 字节静默，Antigravity 必须显式返回 decision。"""
    if event.host == "antigravity":
        print(json.dumps({"decision": "allow"}))
    return 0


def deny(event: Event, message: str) -> int:
    """PreToolUse 拦截。"""
    if event.host == "antigravity":
        print(json.dumps({"decision": "deny", "reason": message}, ensure_ascii=False))
        return 0
    print(message, file=sys.stderr)
    return 2


def report(event: Event, text: str, blocking: bool, hook_event: str = "PostToolUse") -> int:
    """PostToolUse 质检结果回传；text 为空表示通过。"""
    if event.host == "antigravity":
        # Antigravity 的 PostToolUse 没有回传通道，只接受空对象；质检改由 AGENTS.md 约定的命令行自检完成。
        if text:
            print(text, file=sys.stderr)
        print("{}")
        return 0
    if not text:
        return 0
    if blocking:
        print(text, file=sys.stderr)
        return 2
    if event.host == "claude":
        print(
            json.dumps(
                {"hookSpecificOutput": {"hookEventName": hook_event, "additionalContext": text}},
                ensure_ascii=False,
            )
        )
        return 0
    print(text)
    return 0

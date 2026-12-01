#!/usr/bin/env python3
"""三个 Hook 共用的输入解析与结果回传。

同一份脚本服务三种调用方，协议各不相同：
- Claude Code：stdin 为 snake_case JSON（tool_input.file_path / tool_input.command）。
  阻塞 = exit 2 + stderr；非阻塞提醒 = exit 0 + stdout 上的 additionalContext JSON
  （PostToolUse 的纯文本 stdout 不会进入模型上下文）。
- Antigravity：stdin 为 camelCase JSON（toolCall.args.Path / toolCall.args.CommandLine）。
  PreToolUse 必须在 stdout 返回 {"decision": ...}。PostToolUse 只接受 {}，输出到不了模型，
  所以质检结果先暂存（stash），由 PreInvocation 上的 flush_findings.py 在下一次模型调用前
  作为系统消息注入。
- 命令行：`python3 hooks/lint_guide.py <文件>`，纯文本输出，供人手动检查。
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent


@dataclass
class Event:
    host: str  # "cli" | "claude" | "antigravity"
    path: str = ""
    command: str = ""
    cwd: str = ""
    conversation: str = ""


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
    if isinstance(tool_call, dict) or "conversationId" in payload:
        args = tool_call.get("args") if isinstance(tool_call, dict) else None
        roots = payload.get("workspacePaths")
        cwd = _first_str(payload, "cwd")
        if not cwd and isinstance(roots, list) and roots and isinstance(roots[0], str):
            cwd = roots[0]
        return Event(
            "antigravity",
            path=_first_str(args, "Path", "TargetFile", "AbsolutePath"),
            command=_first_str(args, "CommandLine"),
            cwd=cwd,
            conversation=_first_str(payload, "conversationId"),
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


def _stash_dir() -> Path:
    return Path(tempfile.gettempdir()) / "bilingual-exam-guide-hooks"


def _stash_prefix(conversation: str) -> str:
    return hashlib.sha1(conversation.encode("utf-8")).hexdigest()[:16]


def stash(event: Event, source: str, text: str) -> None:
    """暂存一个文件的质检结果；text 为空表示该文件已通过，清掉旧结果。

    每个（会话、质检器、文件）一个独立小文件，两个质检器并发运行也不会互相覆盖。
    """
    if not event.conversation:
        return
    key = hashlib.sha1(f"{source}\0{event.path}".encode("utf-8")).hexdigest()[:16]
    target = _stash_dir() / f"{_stash_prefix(event.conversation)}.{key}.txt"
    try:
        if text:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8")
        elif target.exists():
            target.unlink()
    except OSError:
        pass


def take_stashed(conversation: str) -> List[str]:
    """取走并清空某个会话暂存的全部质检结果（每条只投递一次）。"""
    if not conversation:
        return []
    texts: List[str] = []
    for item in sorted(_stash_dir().glob(f"{_stash_prefix(conversation)}.*.txt")):
        try:
            texts.append(item.read_text(encoding="utf-8"))
            item.unlink()
        except OSError:
            continue
    return texts


def report(event: Event, text: str, blocking: bool, source: str = "", hook_event: str = "PostToolUse") -> int:
    """PostToolUse 质检结果回传；text 为空表示通过。"""
    if event.host == "antigravity":
        stash(event, source, text)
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

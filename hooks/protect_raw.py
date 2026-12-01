#!/usr/bin/env python3
"""PreToolUse Hook：保护 raw/ 目录严格只读。

- 目标路径不在 raw/ 下：0 字节静默退出（exit 0）。
- 目标路径落在 raw/ 下：返回拦截提示（exit 2），禁止修改原始课程资料。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def extract_target_path(payload: dict) -> str:
    tool_input = payload.get("tool_input") or {}
    for key in ("file_path", "path", "Path", "target_file"):
        val = tool_input.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def is_in_raw(file_path: str) -> bool:
    if not file_path:
        return False
    parts = Path(file_path).parts
    if "raw" not in parts:
        return False
    # 仅拦截 raw/ 目录下的实际资料文件（允许仓库初始化维护 .gitkeep）
    if Path(file_path).name == ".gitkeep":
        return False
    return True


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

    if is_in_raw(target):
        print(
            f"[protect_raw] 拦截写入：{target}\n"
            "raw/ 为只读原始课程资料区，严禁修改。请将所有解析结果、教辅正文与 HTML 写入 output/。",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

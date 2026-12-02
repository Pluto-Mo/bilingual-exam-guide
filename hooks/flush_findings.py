#!/usr/bin/env python3
"""Antigravity PreInvocation Hook：把暂存的质检结果注入给模型。

Antigravity 的 PostToolUse 输出到不了模型，所以 lint_guide.py / lint_html.py 在那一侧只把
结果暂存；本脚本在下一次模型调用之前把它们作为系统消息注入，效果等同 Claude Code 的写后回传。

- 没有暂存结果：返回 {}，不向上下文注入任何内容。
- 每条结果只注入一次；文件改好后再次质检通过，就不会再有新的注入。
"""

from __future__ import annotations

import json

from check_inbox import notice
from hook_io import read_event, take_stashed


def main() -> int:
    event = read_event()
    texts = take_stashed(event.conversation) if event and event.host == "antigravity" else []
    if event and event.host == "antigravity":
        inbox = notice(event.conversation)
        if inbox:
            texts.insert(0, inbox)
    if not texts:
        print("{}")
        return 0
    message = "\n\n".join(texts)
    print(json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": message}}]}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

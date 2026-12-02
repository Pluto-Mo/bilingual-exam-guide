#!/usr/bin/env python3
"""OCR 配置引导：让不碰隐藏文件的用户也能配好 PaddleOCR 令牌。

    setup_ocr.py --status      # 报告现状（只说有没有，不输出令牌）
    setup_ocr.py --init        # 还没配时，在工作区根目录生成「填入OCR密钥.txt」
    setup_ocr.py --apply       # 读取这个文本里粘贴的令牌 → 写进 .env → 删掉文本 → 在线验证
    setup_ocr.py --from-stdin  # 令牌从标准输入给（用户把令牌直接发在对话里时用）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ocr_extract import OFFICE_EXTS, OFFICIAL_JOB_URL, PLACEHOLDER_TOKEN, find_soffice, get_config  # noqa: E402

REPO_ROOT = Path(__file__).resolve().parents[3]
PASTE_FILE = "填入OCR密钥.txt"
MARKER = "在此粘贴令牌："
TOKEN_PAGE = "https://aistudio.baidu.com/account/accessToken"
PASTE_TEMPLATE = f"""【怎么填】
1. 用浏览器打开 {TOKEN_PAGE} （用百度账号或手机号登录，免费）
2. 在页面上点「复制」，拿到一串访问令牌
3. 把它粘贴在最下面那一行的冒号后面，保存（Mac 按 Cmd+S，Windows 按 Ctrl+S）
4. 回到对话里说一声「填好了」

填好后这个文件会被自动删除，令牌只保存在本机的 .env 里，不会进聊天记录。

{MARKER}
"""


def has_token(root: Path) -> bool:
    token = get_config(root)[1]
    return bool(token) and token != PLACEHOLDER_TOKEN


def clean_token(text: str) -> Tuple[str, str]:
    """从用户粘贴的内容里取出令牌。返回（令牌, 错误说明），成功时错误说明为空。"""
    if MARKER in text:
        text = text.split(MARKER, 1)[1]
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    if not lines:
        return "", "还没有粘贴令牌"
    token = lines[0].strip().strip("\"'“”‘’").replace("：", ":")
    token = re.sub(r"^(?:PADDLE_OCR_TOKEN\s*=\s*)+", "", token).strip().strip("\"'")
    token = re.sub(r"^(?:bearer|token)\s*[: ]\s*", "", token, flags=re.IGNORECASE).strip()
    if token.lower().startswith("http"):
        return "", "粘贴的是网址，不是令牌：请在那个页面上点「复制」"
    if re.search(r"[一-鿿\s]", token) or len(token) < 16:
        return "", "这不像一串令牌（应是一长串字母数字，中间没有空格）"
    return token, ""


def write_env(root: Path, token: str) -> None:
    env = root / ".env"
    lines = env.read_text(encoding="utf-8").splitlines() if env.is_file() else []
    out, done = [], False
    for line in lines:
        if re.match(r"\s*PADDLE_OCR_TOKEN\s*=", line):
            if not done:
                out.append(f"PADDLE_OCR_TOKEN={token}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"PADDLE_OCR_TOKEN={token}")
    env.write_text("\n".join(out) + "\n", encoding="utf-8")
    try:
        os.chmod(env, 0o600)
    except OSError:
        pass


def verify(token: str, url: str = OFFICIAL_JOB_URL) -> str:
    """查询一个不存在的任务：不消耗解析额度。返回 valid / invalid_token / network_blocked。"""
    req = urllib.request.Request(f"{url.rstrip('/')}/0", headers={"Authorization": f"bearer {token}"})
    try:
        with urllib.request.urlopen(req, timeout=20):
            return "valid"
    except urllib.error.HTTPError as exc:
        return "invalid_token" if exc.code in (401, 403) else "valid"
    except (urllib.error.URLError, OSError):
        return "network_blocked"


def status(root: Path) -> dict:
    raw = root / "raw"
    office = sum(1 for p in raw.rglob("*") if p.is_file() and p.suffix.lower() in OFFICE_EXTS and not p.name.startswith("~$")) if raw.is_dir() else 0
    return {
        "token_configured": has_token(root),
        "paste_file_waiting": (root / PASTE_FILE).is_file(),
        "office_files": office,
        "libreoffice_available": bool(find_soffice()),
        "needs_libreoffice": office > 0 and not find_soffice(),
        "poppler_available": bool(shutil.which("pdftoppm")),
    }


def store(root: Path, text: str, check: bool = True) -> dict:
    token, problem = clean_token(text)
    if problem:
        return {"ok": False, "problem": problem}
    write_env(root, token)
    paste = root / PASTE_FILE
    if paste.is_file():
        paste.unlink()
    result = verify(token) if check else "not_checked"
    messages = {
        "valid": "令牌有效，已保存到 .env。",
        "invalid_token": "令牌已保存，但服务器不认它：可能没复制完整或已失效，请回到令牌页重新复制。",
        "network_blocked": "令牌已保存，但当前环境连不上网，没法在线验证。这不是令牌的问题：解析资料时需要允许联网。",
        "not_checked": "令牌已保存。",
    }
    return {"ok": result != "invalid_token", "check": result, "message": messages[result], "token": f"{token[:4]}…{token[-4:]}"}


def main() -> int:
    ap = argparse.ArgumentParser(description="OCR 配置引导")
    group = ap.add_mutually_exclusive_group(required=True)
    group.add_argument("--status", action="store_true")
    group.add_argument("--init", action="store_true")
    group.add_argument("--apply", action="store_true")
    group.add_argument("--from-stdin", action="store_true")
    args = ap.parse_args()

    if args.status:
        result: dict = status(REPO_ROOT)
    elif args.init:
        paste = REPO_ROOT / PASTE_FILE
        if has_token(REPO_ROOT):
            result = {"ok": True, "message": "已经配置过令牌，不需要再填。"}
        else:
            if not paste.is_file():
                paste.write_text(PASTE_TEMPLATE, encoding="utf-8")
            result = {"ok": True, "paste_file": PASTE_FILE, "token_page": TOKEN_PAGE,
                      "message": f"请打开工作区里的「{PASTE_FILE}」，按里面的三步粘贴令牌并保存。"}
    elif args.apply:
        paste = REPO_ROOT / PASTE_FILE
        if not paste.is_file():
            result = {"ok": False, "problem": f"没找到「{PASTE_FILE}」，先运行 --init"}
        else:
            result = store(REPO_ROOT, paste.read_text(encoding="utf-8", errors="ignore"))
    else:
        result = store(REPO_ROOT, sys.stdin.read())
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0 if result.get("ok", True) else 1


if __name__ == "__main__":
    raise SystemExit(main())

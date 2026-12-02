#!/usr/bin/env python3
"""检查「原题 + 点开的译文」能否在笔记本屏幕上同屏显示。

    check_fit.py output/html/<课程>-lecture.html [--width 1440] [--height 900]

用无头 Chrome 打开页面，逐个点开 <details class="stem-translation">，量出它和前面那道原题（.exam-stem）
合起来的高度，与「视口高度 − 顶部固定栏高度」比较。全部放得下退出 0；有放不下的列出来并退出 1；
找不到 Chrome 时说明无法检查并退出 0。
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import List, Optional

CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    "google-chrome", "chromium", "chromium-browser", "microsoft-edge",
]

PROBE = r"""
<script>
addEventListener('load', () => {
  const top = [...document.querySelectorAll('header, nav, [class*="topbar"]')]
    .filter(el => ['sticky', 'fixed'].includes(getComputedStyle(el).position) && el.getBoundingClientRect().top < 4 && el.offsetWidth > innerWidth * 0.6)
    .reduce((h, el) => Math.max(h, el.getBoundingClientRect().bottom), 0);
  const room = innerHeight - top;
  const items = [];
  let stem = null, heading = '', n = 0;
  for (const el of document.querySelectorAll('h2, h3, h4, .exam-stem, details.stem-translation')) {
    if (/^H[2-4]$/.test(el.tagName)) { heading = el.textContent.trim().replace(/\s+/g, ' ').slice(0, 40); continue; }
    if (!el.matches('details')) { stem = el; continue; }
    n += 1;
    for (let p = el.parentElement; p; p = p.parentElement) if (p.matches('details')) p.open = true;
    el.open = true;
    const box = el.getBoundingClientRect();
    const start = stem ? Math.min(stem.getBoundingClientRect().top, box.top) : box.top;
    const title = heading || ('第 ' + n + ' 处');
    items.push({where: title, need: Math.round(box.bottom - start), wide: el.scrollWidth > el.clientWidth + 2});
    el.open = false;
  }
  const out = document.createElement('script');
  out.type = 'application/json'; out.id = 'fit-probe';
  out.textContent = JSON.stringify({room: Math.round(room), items});
  document.body.appendChild(out);
});
</script>
"""


def find_chrome() -> Optional[str]:
    for cand in CHROME_CANDIDATES:
        if Path(cand).is_file():
            return cand
        found = shutil.which(cand)
        if found:
            return found
    return None


def too_tall(room: int, items: List[dict]) -> List[dict]:
    return [it for it in items if it["need"] > room or it.get("wide")]


VIEWPORTS = [(1440, 900), (1366, 768)]


def measure(chrome: str, html: Path, width: int, height: int) -> Optional[dict]:
    source = html.read_text(encoding="utf-8")
    probed = re.sub(r"</body>", lambda _: PROBE + "</body>", source, count=1, flags=re.IGNORECASE)
    with tempfile.NamedTemporaryFile("w", suffix=".html", dir=html.parent, delete=False, encoding="utf-8") as tmp:
        tmp.write(probed)
        tmp_path = Path(tmp.name)
    try:
        dom = subprocess.run(
            [chrome, "--headless", "--disable-gpu", f"--window-size={width},{height}",
             "--virtual-time-budget=4000", "--dump-dom", tmp_path.as_uri()],
            capture_output=True, text=True, timeout=120,
        ).stdout
    finally:
        tmp_path.unlink(missing_ok=True)
    m = re.search(r'<script type="application/json" id="fit-probe">(.*?)</script>', dom, re.DOTALL)
    return json.loads(m.group(1)) if m else None


def main() -> int:
    ap = argparse.ArgumentParser(description="检查原题与译文能否同屏")
    ap.add_argument("html", type=Path)
    args = ap.parse_args()

    if not args.html.is_file():
        print(f"找不到文件：{args.html}", file=sys.stderr)
        return 1
    chrome = find_chrome()
    if not chrome:
        print("没找到 Chrome / Chromium / Edge，无法检查同屏对照；请装一个或人工在笔记本屏幕上核对。")
        return 0

    failed = False
    for width, height in VIEWPORTS:
        data = measure(chrome, args.html, width, height)
        if data is None:
            print("页面没有返回测量结果（脚本可能被页面错误打断），请人工核对。", file=sys.stderr)
            return 1
        if not data["items"]:
            print("页面里没有 <details class=\"stem-translation\">，无需检查。")
            return 0
        bad = too_tall(data["room"], data["items"])
        if not bad:
            continue
        failed = True
        print(f"{args.html.name}：{width}×{height} 屏幕上可用高度 {data['room']}px，"
              f"{len(data['items'])} 处译文里有 {len(bad)} 处点开后和原题放不进一屏：")
        for it in bad[:20]:
            note = "（译文被横向挤出）" if it.get("wide") else ""
            print(f"  {it['where']}：原题 + 译文共需 {it['need']}px{note}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

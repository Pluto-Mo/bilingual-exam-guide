#!/usr/bin/env python3
"""Bundle 3-book static HTML study guides (map, lecture, practice) + CSS + JS + PNG shots
into a single self-contained offline HTML file with zero external dependencies.

Usage:
  python3 skills/html-publisher/scripts/pack_standalone.py \
    --html-dir output/html \
    --prefix bao2000 \
    --title "BAO2000 会计信息系统 · 期末备考" \
    --output "output/html/BAO2000-期末备考全套.html"
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import re
from pathlib import Path
from typing import Dict, List, Tuple

try:
    from PIL import Image
except ImportError:
    Image = None  # type: ignore


def encode_shot(shot_path: Path, thumb: bool = False) -> str:
    """Optimize PNG (crisp 64-color palette when Pillow is installed) and return data URI."""
    if Image is None:
        b64 = base64.b64encode(shot_path.read_bytes()).decode("ascii")
        return f"data:image/png;base64,{b64}"

    img = Image.open(shot_path)
    if thumb:
        img = img.copy()
        img.thumbnail((140, 140), Image.Resampling.LANCZOS)
    elif img.width > 1040:
        ratio = 1040 / img.width
        img = img.resize((1040, int(img.height * ratio)), Image.Resampling.LANCZOS)

    if img.mode != "RGB":
        img = img.convert("RGB")
    pal = img.quantize(colors=64, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    buf = io.BytesIO()
    pal.save(buf, format="PNG", optimize=True)
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"


def extract_between(text: str, start_pat: str, end_pat: str) -> str:
    m1 = re.search(start_pat, text, re.DOTALL)
    if not m1:
        raise ValueError(f"Start pattern not found: {start_pat}")
    rest = text[m1.end() :]
    m2 = re.search(end_pat, rest, re.DOTALL)
    if not m2:
        raise ValueError(f"End pattern not found: {end_pat}")
    return rest[: m2.start()]


def prefix_book_fragment(
    frag_html: str,
    bkey: str,
    file_to_book: Dict[str, str],
    shots_dir: Path,
    shot_cache: Dict[Tuple[str, bool], str],
) -> str:
    """Namespace IDs, aria-labelledby, SVG markers, internal/cross-book links, and inline PNG shots."""
    s = frag_html
    s = re.sub(r'(?<![a-z-])id="([^"]+)"', lambda m: f'id="{bkey}-{m.group(1)}"', s)
    s = re.sub(r'aria-labelledby="([^"]+)"', lambda m: f'aria-labelledby="{bkey}-{m.group(1)}"', s)
    s = re.sub(r'url\(#([^)]+)\)', lambda m: f'url(#{bkey}-{m.group(1)})', s)

    # Shift headings down 1 level (h1->h2 .. h4->h5) so the merged document keeps a single <h1>
    for lvl in (4, 3, 2, 1):
        new_lvl = lvl + 1
        s = re.sub(rf"<h{lvl}(\b[^>]*)>", rf"<h{new_lvl}\1>", s)
        s = s.replace(f"</h{lvl}>", f"</h{new_lvl}>")

    def _link_repl(m: re.Match) -> str:
        href = m.group(1)
        if href.startswith(("http://", "https://", "mailto:", "data:")):
            return m.group(0)
        if href.startswith("#"):
            return f'href="#{bkey}-{href[1:]}"'
        file_part, _, frag = href.partition("#")
        if file_part in file_to_book:
            tb = file_to_book[file_part]
            return f'href="#{tb}-{frag}"' if frag else f'href="#book-{tb}"'
        return m.group(0)

    s = re.sub(r'href="([^"]+)"', _link_repl, s)

    def _img_repl(m: re.Match) -> str:
        full_tag = m.group(0)
        src_m = re.search(r'src="shots/([^"]+)"', full_tag)
        if not src_m:
            return full_tag
        shot_name = src_m.group(1)
        shot_path = shots_dir / shot_name
        if not shot_path.is_file():
            return full_tag
        is_thumb = 'class="shot-mini-thumb"' in full_tag
        key = (shot_name, is_thumb)
        if key not in shot_cache:
            shot_cache[key] = encode_shot(shot_path, thumb=is_thumb)
        return full_tag.replace(f'src="shots/{shot_name}"', f'src="{shot_cache[key]}"')

    s = re.sub(r'<img\b[^>]*src="shots/[^"]+"[^>]*>', _img_repl, s)
    return s


def prefix_toc_html(toc_ul_inner: str, bkey: str) -> str:
    return re.sub(r'href="#([^"]+)"', lambda m: f'href="#{bkey}-{m.group(1)}"', toc_ul_inner)


STANDALONE_EXTRA_CSS = """
/* ---------- Standalone Single-File All-in-One Enhancements ---------- */
.sr-only {
  position: absolute;
  inline-size: 1px;
  block-size: 1px;
  padding: 0;
  margin: -1px;
  overflow: hidden;
  clip: rect(0, 0, 0, 0);
  white-space: nowrap;
  border: 0;
}

[hidden],
.ui-btn[hidden],
.book-view[hidden],
.toc-book-group[hidden],
.print-book-group[hidden] {
  display: none !important;
}

.book-view .doc-header h2 {
  margin: 0 0 0.45rem;
  padding: 0;
  border: 0;
  font-family: var(--font-serif);
  font-size: clamp(1.75rem, 2.6vw, 2.35rem);
  line-height: 1.2;
  letter-spacing: -0.02em;
  color: var(--ink);
}

.book-view .chapter-block > h3 {
  margin: 0 0 1rem;
  font-family: var(--font-serif);
  font-size: var(--text-h2);
  line-height: 1.3;
  letter-spacing: -0.015em;
  color: var(--ink);
  padding-block-end: 0.35rem;
  border-block-end: 1px solid var(--rule-strong);
}

.book-view h4 {
  margin: 1.75rem 0 0.65rem;
  font-family: var(--font-serif);
  font-size: var(--text-body);
  font-weight: 700;
  line-height: 1.4;
  color: var(--accent);
}

.book-view h5 {
  margin: 1.25rem 0 0.45rem;
  font-family: var(--font-sans);
  font-size: var(--text-body);
  font-weight: 700;
  line-height: 1.45;
  color: var(--ink);
}

.walkthrough-flow > h5:first-child {
  margin-block-start: 0;
}

.book-view[data-book="lecture"] .stem-pin-panel .stem-pair:has(> details.stem-translation[open]) figure.exam-stem {
  max-block-size: calc(46vh - 1.5rem);
  overflow-y: auto;
}

.book-view[data-book="lecture"] .stem-pin-panel .stem-pair:has(> details.stem-translation[open]) details.stem-translation[open] {
  max-block-size: calc(36vh - 1.5rem);
  overflow-y: auto;
}

@media print {
  .book-view[hidden] {
    display: none !important;
  }
}
"""


STANDALONE_JS = r"""
(() => {
  const body = document.body;
  const views = [...document.querySelectorAll(".book-view")];
  const navLinks = [...document.querySelectorAll(".book-nav a[data-switch-book]")];
  const tocGroups = [...document.querySelectorAll("[data-book-toc]")];
  const printGroups = [...document.querySelectorAll("[data-book-print]")];
  const toggleTransBtn = document.getElementById("toggle-all-translations");

  let activeBook = "map";

  const activeView = () => document.querySelector(`.book-view[data-book="${activeBook}"]`);

  const getActiveTranslations = () => {
    const v = activeView();
    return v ? [...v.querySelectorAll("details.stem-translation")] : [];
  };

  const syncToggleTransBtn = () => {
    if (!toggleTransBtn) return;
    if (activeBook === "map") {
      toggleTransBtn.hidden = true;
      return;
    }
    const list = getActiveTranslations();
    if (list.length === 0) {
      toggleTransBtn.hidden = true;
      return;
    }
    toggleTransBtn.hidden = false;
    const allOpen = list.every((el) => el.open);
    toggleTransBtn.setAttribute("aria-expanded", String(allOpen));
    toggleTransBtn.textContent = allOpen ? "收起全部译文" : "展开全部译文";
  };

  const switchBook = (bookKey, targetId = null, pushHistory = true) => {
    if (!["map", "lecture", "practice"].includes(bookKey)) bookKey = "map";
    activeBook = bookKey;
    body.className = `book-${bookKey}`;

    views.forEach((v) => {
      v.hidden = v.getAttribute("data-book") !== bookKey;
    });
    tocGroups.forEach((g) => {
      g.hidden = g.getAttribute("data-book-toc") !== bookKey;
    });
    printGroups.forEach((g) => {
      g.hidden = g.getAttribute("data-book-print") !== bookKey;
    });
    navLinks.forEach((a) => {
      if (a.getAttribute("data-switch-book") === bookKey) {
        a.setAttribute("aria-current", "page");
      } else {
        a.removeAttribute("aria-current");
      }
    });

    syncToggleTransBtn();

    if (targetId) {
      const el = document.getElementById(targetId);
      if (el) {
        el.scrollIntoView({ behavior: "auto", block: "start" });
      }
      if (pushHistory) history.replaceState(null, "", `#${targetId}`);
    } else {
      window.scrollTo({ top: 0, behavior: "auto" });
      if (pushHistory) history.replaceState(null, "", `#book-${bookKey}`);
    }
  };

  const resolveHash = (hashStr) => {
    const raw = (hashStr || "").replace(/^#/, "");
    if (!raw) return { book: "map", target: null };
    if (raw.startsWith("book-")) {
      return { book: raw.slice(5), target: null };
    }
    for (const bk of ["map", "lecture", "practice"]) {
      if (raw.startsWith(`${bk}-`)) {
        return { book: bk, target: raw };
      }
    }
    return { book: activeBook, target: raw };
  };

  document.addEventListener("click", (ev) => {
    const a = ev.target instanceof Element ? ev.target.closest("a[href^='#']") : null;
    if (!a) return;
    const href = a.getAttribute("href") || "";
    if (href === "#main-content") return;

    const explicitBook = a.getAttribute("data-switch-book");
    if (explicitBook) {
      ev.preventDefault();
      switchBook(explicitBook, null, true);
      return;
    }

    const res = resolveHash(href);
    ev.preventDefault();
    switchBook(res.book, res.target, true);

    const mobileToc = document.getElementById("mobile-toc");
    if (mobileToc && typeof mobileToc.hidePopover === "function" && mobileToc.matches(":popover-open")) {
      mobileToc.hidePopover();
    }
  });

  window.addEventListener("hashchange", () => {
    const res = resolveHash(location.hash);
    switchBook(res.book, res.target, false);
  });

  if (toggleTransBtn) {
    toggleTransBtn.addEventListener("click", () => {
      const list = getActiveTranslations();
      const expand = !list.every((el) => el.open);
      list.forEach((el) => {
        el.open = expand;
      });
      syncToggleTransBtn();
    });
    document.addEventListener(
      "toggle",
      (ev) => {
        if (ev.target instanceof HTMLDetailsElement && ev.target.classList.contains("stem-translation")) {
          syncToggleTransBtn();
        }
      },
      { capture: true }
    );
  }

  /* Screenshot Lightbox */
  const lightbox = document.getElementById("shot-lightbox");
  const lightboxImg = document.getElementById("lightbox-img");
  const lightboxTitle = document.getElementById("lightbox-title");

  if (lightbox instanceof HTMLDialogElement && lightboxImg && lightboxTitle) {
    document.querySelectorAll(".shot-zoom-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const img = btn.querySelector("img");
        if (!img) return;
        lightboxImg.setAttribute("src", img.getAttribute("src") || "");
        lightboxImg.setAttribute("alt", img.getAttribute("alt") || "");
        lightboxTitle.textContent = img.getAttribute("alt") || "原卷截图";
        lightbox.showModal();
      });
    });

    if (!("closedBy" in HTMLDialogElement.prototype)) {
      let pressedOutside = false;
      const isOutside = (ev) => {
        const r = lightbox.getBoundingClientRect();
        return ev.clientX < r.left || ev.clientX > r.right || ev.clientY < r.top || ev.clientY > r.bottom;
      };
      lightbox.addEventListener("pointerdown", (ev) => {
        pressedOutside = isOutside(ev);
      });
      lightbox.addEventListener("pointerup", (ev) => {
        if (pressedOutside && isOutside(ev)) lightbox.close();
      });
    }
  }

  /* Print / Export PDF Popover Menu (Scoped to Active Book) */
  const printTrigger = document.getElementById("print-trigger");
  const printMenu = document.getElementById("print-menu");
  const printRunBtn = document.getElementById("print-run-btn");

  if (printMenu) {
    printMenu.addEventListener("toggle", () => {
      if (printTrigger) {
        printTrigger.setAttribute("aria-expanded", String(printMenu.matches(":popover-open")));
      }
    });

    const setChecked = (btn, val) => btn && btn.setAttribute("aria-checked", String(val));
    const isChecked = (btn) => btn && btn.getAttribute("aria-checked") === "true";

    printMenu.addEventListener("click", (ev) => {
      const btn = ev.target instanceof Element ? ev.target.closest("button.menu-check") : null;
      if (!btn) return;
      const group = btn.closest("[data-book-print]");
      if (!group) return;

      const scope = btn.getAttribute("data-print-scope");
      const chapterBtns = [...group.querySelectorAll('[data-print-scope="chapter"]')];
      const allBtn = group.querySelector('[data-print-scope="all"]');

      if (scope === "all") {
        const next = !isChecked(btn);
        setChecked(btn, next);
        chapterBtns.forEach((b) => setChecked(b, next));
      } else if (scope === "chapter") {
        setChecked(btn, !isChecked(btn));
        if (allBtn) setChecked(allBtn, chapterBtns.every((b) => isChecked(b)));
      } else if (btn.hasAttribute("data-print-opt")) {
        setChecked(btn, !isChecked(btn));
      }
    });

    let prevStates = [];

    const preparePrint = () => {
      const v = activeView();
      const group = printMenu.querySelector(`[data-book-print="${activeBook}"]`);
      if (!v || !group) return;

      const chapterBtns = [...group.querySelectorAll('[data-print-scope="chapter"]')];
      const selected = new Set(chapterBtns.filter(isChecked).map((b) => b.getAttribute("data-chapter-id")));
      v.querySelectorAll("section.chapter-block").forEach((sec) => {
        const keep = selected.size === 0 || selected.has(sec.id);
        sec.setAttribute("data-print-hide", String(!keep));
      });

      const optTrans = group.querySelector('[data-print-opt="translations"]');
      const optSol = group.querySelector('[data-print-opt="solutions"]');
      const includeTrans = optTrans ? isChecked(optTrans) : false;
      const includeSol = optSol ? isChecked(optSol) : true;
      body.setAttribute("data-print-translations", String(includeTrans));
      body.setAttribute("data-print-solutions", String(includeSol));

      prevStates = [];
      if (includeTrans) {
        v.querySelectorAll("details.stem-translation").forEach((d) => {
          prevStates.push([d, d.open]);
          d.open = true;
        });
      }
      if (optSol && includeSol) {
        v.querySelectorAll("details.drill-hint, details.drill-solution").forEach((d) => {
          prevStates.push([d, d.open]);
          d.open = true;
        });
      }
    };

    const restoreAfterPrint = () => {
      document.querySelectorAll("section.chapter-block").forEach((sec) => sec.removeAttribute("data-print-hide"));
      body.removeAttribute("data-print-translations");
      body.removeAttribute("data-print-solutions");
      prevStates.forEach(([d, wasOpen]) => {
        d.open = wasOpen;
      });
      prevStates = [];
    };

    window.addEventListener("afterprint", restoreAfterPrint);

    if (printRunBtn) {
      printRunBtn.addEventListener("click", () => {
        if (typeof printMenu.hidePopover === "function" && printMenu.matches(":popover-open")) {
          printMenu.hidePopover();
        }
        preparePrint();
        window.print();
      });
    }
  }

  /* Interactive PPT-Style Exam Walkthrough Decks (.sop-deck) */
  const escHtml = (s) =>
    String(s ?? "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;");

  document.querySelectorAll("[data-sop-deck]").forEach((deck) => {
    const dataEl = deck.querySelector("script.sop-data");
    if (!dataEl) return;
    let data;
    try {
      data = JSON.parse(dataEl.textContent || "{}");
    } catch {
      return;
    }
    const steps = data.steps || [];
    const sheets = data.sheets || [];
    if (!steps.length) return;

    let currentStep = 0;
    let activeSheetId = steps[0].sheet || (sheets[0] && sheets[0].id) || "";
    let playTimer = null;

    const btnPrev = deck.querySelector("[data-sop-prev]");
    const btnNext = deck.querySelector("[data-sop-next]");
    const btnPlay = deck.querySelector("[data-sop-play]");
    const btnEnd = deck.querySelector("[data-sop-end]");
    const pillsEl = deck.querySelector("[data-sop-pills]");
    const paperEl = deck.querySelector("[data-sop-paper]");
    const counterEl = deck.querySelector("[data-sop-counter]");
    const nameEl = deck.querySelector("[data-sop-stepname]");
    const seeEl = deck.querySelector("[data-sop-see]");
    const transEl = deck.querySelector("[data-sop-trans]");
    const calcEl = deck.querySelector("[data-sop-calc]");
    const fillEl = deck.querySelector("[data-sop-fill]");
    const tabsEl = deck.querySelector("[data-sop-tabs]");
    const sheetEl = deck.querySelector("[data-sop-sheet]");
    const verifyEl = deck.querySelector("[data-sop-verify]");

    if (paperEl) {
      paperEl.innerHTML = (data.paper_sections || [])
        .map((sec) => {
          if (sec.type === "table") {
            const ths = (sec.headers || []).map((h) => `<th>${escHtml(h)}</th>`).join("");
            const trs = (sec.rows || [])
              .map(
                (r) =>
                  `<tr data-sop-item="${escHtml(r.id)}">${(r.cells || [])
                    .map((c) => `<td>${escHtml(c)}</td>`)
                    .join("")}</tr>`
              )
              .join("");
            return `<div class="sop-psec"><p class="sop-psec-title">${escHtml(sec.title)}</p><table class="sop-paper-tbl"><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table></div>`;
          }
          const lis = (sec.items || [])
            .map((it) => `<li class="sop-paper-item" data-sop-item="${escHtml(it.id)}">${escHtml(it.text)}</li>`)
            .join("");
          return `<div class="sop-psec"><p class="sop-psec-title">${escHtml(sec.title)}</p><ul class="sop-paper-list">${lis}</ul></div>`;
        })
        .join("");
    }

    const stopPlay = () => {
      if (playTimer) {
        clearInterval(playTimer);
        playTimer = null;
      }
      if (btnPlay) {
        btnPlay.setAttribute("aria-pressed", "false");
        btnPlay.textContent = "▶ 自动演示";
      }
    };

    const renderSheet = (stepNum) => {
      if (!tabsEl || !sheetEl) return;
      tabsEl.innerHTML = sheets
        .map((sh) => {
          const allRows = sh.rows || [];
          const filledRows = allRows.filter((r) => r.step <= stepNum).length;
          const totalRows = allRows.length;
          let badge = "";
          if (totalRows > 0 && filledRows === totalRows) badge = " ✓";
          else if (filledRows > 0) badge = ` (${filledRows}/${totalRows})`;
          return `<button type="button" class="sop-tab${sh.id === activeSheetId ? " is-active" : ""}" data-sheet-id="${escHtml(
            sh.id
          )}">${escHtml(sh.label)}${badge}</button>`;
        })
        .join("");

      const sheet = sheets.find((s) => s.id === activeSheetId) || sheets[0];
      if (!sheet) return;
      const allRows = sheet.rows || [];
      const visibleRows = allRows.filter((r) => r.step <= stepNum);
      if (!visibleRows.length) {
        const firstStep = allRows.length ? Math.min(...allRows.map((r) => r.step)) : stepNum + 1;
        sheetEl.innerHTML = `<div class="sop-sheet-empty">👆 空白答题表已就绪 — 本张表从 <strong>Step ${firstStep}</strong> 开始逐步填入（可继续点「下一步 →」或 <button type="button" class="sop-btn" data-jump-step="${
          firstStep - 1
        }">直接跳到 Step ${firstStep}</button>）</div>`;
        return;
      }
      const ths = (sheet.headers || []).map((h) => `<th>${escHtml(h)}</th>`).join("");
      const trs = visibleRows
        .map((r) => {
          const cls = [];
          if (r.step === stepNum) cls.push("is-new");
          if (r.accent) cls.push(`accent-${r.accent}`);
          return `<tr class="${cls.join(" ")}">${(r.cells || []).map((c) => `<td>${escHtml(c)}</td>`).join("")}</tr>`;
        })
        .join("");
      sheetEl.innerHTML = `<table class="sop-sheet-tbl"><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table>`;
    };

    const render = (autoScrollPaper = true) => {
      const st = steps[currentStep];
      const stepNum = currentStep + 1;
      if (st.sheet) activeSheetId = st.sheet;

      if (btnPrev) btnPrev.disabled = currentStep === 0;
      if (btnNext) btnNext.disabled = currentStep === steps.length - 1;

      if (pillsEl) {
        pillsEl.innerHTML = steps
          .map((s, idx) => {
            const cls = idx === currentStep ? "is-active" : idx < currentStep ? "is-done" : "";
            return `<button type="button" class="sop-pill ${cls}" data-step-idx="${idx}">${idx + 1}. ${escHtml(
              s.title
            )}</button>`;
          })
          .join("");
        const activePill = pillsEl.querySelector(".sop-pill.is-active");
        if (autoScrollPaper && activePill && typeof activePill.scrollIntoView === "function") {
          activePill.scrollIntoView({ behavior: "smooth", block: "nearest", inline: "center" });
        }
      }

      if (counterEl) counterEl.textContent = `Step ${stepNum} / ${steps.length}`;
      if (nameEl) nameEl.textContent = st.title || "";
      if (seeEl) seeEl.textContent = st.see || "";
      if (transEl) transEl.textContent = st.translate || "";
      if (calcEl) calcEl.textContent = st.calc || "";
      if (fillEl) fillEl.textContent = st.fill || "";

      const focusSet = new Set(st.focus || []);
      const strikeSet = new Set(st.strike || []);
      const doneSet = new Set(st.done || []);
      let firstFocusEl = null;

      if (paperEl) {
        paperEl.querySelectorAll("[data-sop-item]").forEach((el) => {
          const id = el.getAttribute("data-sop-item");
          el.classList.toggle("is-focus", focusSet.has(id));
          el.classList.toggle("is-strike", strikeSet.has(id));
          el.classList.toggle("is-done", !focusSet.has(id) && !strikeSet.has(id) && doneSet.has(id));
          if (focusSet.has(id) && !firstFocusEl) firstFocusEl = el;
        });
        if (autoScrollPaper && firstFocusEl) {
          const box = paperEl.getBoundingClientRect();
          const r = firstFocusEl.getBoundingClientRect();
          if (r.top < box.top + 10 || r.bottom > box.bottom - 10) {
            paperEl.scrollTo({
              top: paperEl.scrollTop + (r.top - box.top) - box.height * 0.3,
              behavior: "smooth",
            });
          }
        }
      }

      renderSheet(stepNum);

      if (verifyEl) {
        if (st.verify) {
          verifyEl.textContent = st.verify;
          verifyEl.hidden = false;
        } else {
          verifyEl.hidden = true;
        }
      }
    };

    if (btnPrev) {
      btnPrev.addEventListener("click", () => {
        stopPlay();
        if (currentStep > 0) {
          currentStep--;
          render(true);
        }
      });
    }
    if (btnNext) {
      btnNext.addEventListener("click", () => {
        stopPlay();
        if (currentStep < steps.length - 1) {
          currentStep++;
          render(true);
        }
      });
    }
    if (btnEnd) {
      btnEnd.addEventListener("click", () => {
        stopPlay();
        currentStep = steps.length - 1;
        render(true);
      });
    }
    if (btnPlay) {
      btnPlay.addEventListener("click", () => {
        if (playTimer) {
          stopPlay();
          return;
        }
        if (currentStep >= steps.length - 1) {
          currentStep = 0;
          render(true);
        }
        btnPlay.setAttribute("aria-pressed", "true");
        btnPlay.textContent = "⏸ 暂停演示";
        playTimer = setInterval(() => {
          if (currentStep < steps.length - 1) {
            currentStep++;
            render(true);
          } else {
            stopPlay();
          }
        }, 3600);
      });
    }
    if (pillsEl) {
      pillsEl.addEventListener("click", (ev) => {
        const btn = ev.target instanceof Element ? ev.target.closest("[data-step-idx]") : null;
        if (!btn) return;
        stopPlay();
        currentStep = Number(btn.getAttribute("data-step-idx")) || 0;
        render(true);
      });
    }
    if (tabsEl) {
      tabsEl.addEventListener("click", (ev) => {
        const btn = ev.target instanceof Element ? ev.target.closest("[data-sheet-id]") : null;
        if (!btn) return;
        activeSheetId = btn.getAttribute("data-sheet-id") || activeSheetId;
        renderSheet(currentStep + 1);
      });
    }
    if (sheetEl) {
      sheetEl.addEventListener("click", (ev) => {
        const btn = ev.target instanceof Element ? ev.target.closest("[data-jump-step]") : null;
        if (!btn) return;
        stopPlay();
        currentStep = Number(btn.getAttribute("data-jump-step")) || 0;
        render(true);
      });
    }

    window.addEventListener("beforeprint", () => {
      stopPlay();
      currentStep = steps.length - 1;
      render(false);
    });

    render(false);
  });

  /* Initialize from URL hash if present */
  const init = resolveHash(location.hash);
  switchBook(init.book, init.target, false);
})();
"""


def pack_standalone(html_dir: Path, prefix: str, title: str, out_file: Path) -> None:
    shots_dir = html_dir / "shots"
    assets_dir = html_dir / "assets"
    css = (assets_dir / "editorial.css").read_text(encoding="utf-8")

    books = [
        ("map", f"{prefix}-map.html", "考点地图"),
        ("lecture", f"{prefix}-lecture.html", "讲义"),
        ("practice", f"{prefix}-practice.html", "练习册"),
    ]
    file_to_book = {fname: bkey for bkey, fname, _ in books}

    shot_cache: Dict[Tuple[str, bool], str] = {}
    views_html: List[str] = []
    toc_groups_html: List[str] = []
    print_groups_html: List[str] = []

    for bkey, fname, _ in books:
        raw = (html_dir / fname).read_text(encoding="utf-8")
        main_inner = extract_between(raw, r'<main id="main-content" class="doc-container">', r'<footer class="doc-footer">')
        main_prefixed = prefix_book_fragment(main_inner, bkey, file_to_book, shots_dir, shot_cache)

        toc_inner = extract_between(raw, r'<nav class="toc-rail"[^>]*>.*?<ul class="toc-list">', r"</ul>\s*</nav>")
        toc_prefixed = prefix_toc_html(toc_inner, bkey)

        print_list = extract_between(
            raw,
            r'<div class="print-menu-list" role="menu">',
            r'</div>\s*<button type="button" id="print-run-btn"',
        )
        print_list = re.sub(
            r'data-chapter-id="([^"]+)"',
            lambda m: f'data-chapter-id="{bkey}-{m.group(1)}"',
            print_list,
        )

        hidden_attr = "" if bkey == "map" else " hidden"
        views_html.append(f'<div class="book-view" id="book-{bkey}" data-book="{bkey}"{hidden_attr}>{main_prefixed}</div>')
        toc_groups_html.append(f'<ul class="toc-list toc-book-group" data-book-toc="{bkey}"{hidden_attr}>{toc_prefixed}</ul>')
        print_groups_html.append(
            f'<div class="print-menu-list print-book-group" role="menu" data-book-print="{bkey}"{hidden_attr}>'
            f"{print_list}</div>"
        )

    esc_title = html.escape(title)
    full_doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <title>{esc_title}全套（考点地图 · 讲义 · 练习册）</title>
  <style>
{css}
{STANDALONE_EXTRA_CSS}
  </style>
</head>
<body class="book-map">
  <a class="skip-link" href="#main-content">跳至正文</a>

  <header class="topbar">
    <div class="topbar-brand">
      <button type="button" class="ui-btn mobile-toc-trigger" popovertarget="mobile-toc">目录</button>
      <span class="masthead">{esc_title}</span>
      <nav class="book-nav" aria-label="三册切换">
        <a href="#book-map" data-switch-book="map" aria-current="page">考点地图</a>
        <a href="#book-lecture" data-switch-book="lecture">讲义</a>
        <a href="#book-practice" data-switch-book="practice">练习册</a>
      </nav>
    </div>
    <div class="topbar-actions">
      <button type="button" id="toggle-all-translations" class="ui-btn" aria-expanded="false" hidden>展开全部译文</button>
      <button type="button" id="print-trigger" class="ui-btn ui-btn-accent" popovertarget="print-menu" aria-haspopup="menu" aria-expanded="false">打印 / 导出 PDF</button>
      <div id="print-menu" class="print-menu-panel" popover="auto" aria-label="打印范围设置">
        <p class="print-menu-title">选择当前册打印范围</p>
        {"".join(print_groups_html)}
        <button type="button" id="print-run-btn" class="ui-btn ui-btn-accent print-run-btn">执行打印 / 存为 PDF</button>
      </div>
    </div>
  </header>

  <nav class="toc-rail" aria-label="章节目录">
    <div class="toc-rail-header"><span class="toc-rail-icon">§</span><span class="toc-rail-label">章节目录</span></div>
    {"".join(toc_groups_html)}
  </nav>

  <nav id="mobile-toc" class="mobile-toc-panel" popover="auto" aria-label="移动端章节目录">
    <p class="print-menu-title">章节目录</p>
    {"".join(toc_groups_html)}
  </nav>

  <div class="page-shell">
    <main id="main-content" class="doc-container">
      <h1 class="sr-only">{esc_title}全套</h1>
      {"".join(views_html)}
      <footer class="doc-footer">
        <span>{esc_title} · 离线独立全套版（双击即用，无需联网）</span>
        <span>三册切换：<a href="#book-map" data-switch-book="map">考点地图</a> · <a href="#book-lecture" data-switch-book="lecture">讲义</a> · <a href="#book-practice" data-switch-book="practice">练习册</a></span>
      </footer>
    </main>
  </div>

  <dialog id="shot-lightbox" class="shot-lightbox" closedby="any" aria-labelledby="lightbox-title">
    <div class="lightbox-bar">
      <h2 id="lightbox-title">原卷截图</h2>
      <form method="dialog"><button type="submit" class="ui-btn" autofocus>关闭</button></form>
    </div>
    <img id="lightbox-img" class="lightbox-img" src="" alt="">
  </dialog>

  <script>
{STANDALONE_JS}
  </script>
</body>
</html>
"""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(full_doc, encoding="utf-8")
    size_mb = out_file.stat().st_size / (1024 * 1024)
    print(f"[ok] {out_file} ({out_file.stat().st_size:,} bytes = {size_mb:.2f} MB; embedded {len(shot_cache)} unique optimized PNGs)")


def main() -> None:
    parser = argparse.ArgumentParser(description="Bundle 3-book HTML study guides into one offline standalone HTML file.")
    parser.add_argument("--html-dir", default="output/html", help="Directory containing <prefix>-{map,lecture,practice}.html, assets/, shots/")
    parser.add_argument("--prefix", required=True, help="Filename prefix (e.g. bao2000)")
    parser.add_argument("--title", required=True, help="Document masthead title (e.g. 'BAO2000 会计信息系统 · 期末备考')")
    parser.add_argument("--output", required=True, help="Output standalone HTML path")
    args = parser.parse_args()
    pack_standalone(Path(args.html_dir), args.prefix, args.title, Path(args.output))


if __name__ == "__main__":
    main()

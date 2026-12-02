---
name: html-publisher
description: >
  将整理好的商科教辅内容编译为纯静态、出版级 HTML 教辅文档，协同调用 gemini-frontend-design 与
  GoogleChrome/modern-web-guidance 技能。锚定 Tufte CSS + Financial Times 印刷排版与 CFA SchweserNotes 编排。
  触发词：出HTML、做成网页、生成讲义页面、导出网页版、排版成可打印讲义、发布教辅HTML。
  不负责：OCR 解析（走 source-ingest）、考点拆解（走 exam-strategy）、撰写教辅内容（走 study-guide-writer）。
---

# HTML Publisher（纯静态出版级教辅网页）

## 1. 协同外部技能（生成前先激活）
生成最终 HTML 时，**协同调用以下两个外部专业技能**（需先安装）以保证现代 Web 工程质量与排版水准：
1. **`gemini-frontend-design`**（通过 `npx skills add google-gemini/demolab --skill gemini-frontend-design` 安装，来源：`google-gemini/demolab`，负责克制、高审美的出版物级视觉与排版细节）
2. **`modern-web-guidance`**（通过 `npx skills add GoogleChrome/modern-web-guidance --skill modern-web-guidance` 安装，负责现代语义化 HTML/CSS 最佳实践）

两者分工：视觉基调听 `gemini-frontend-design`；HTML/CSS 的工程做法**以 `modern-web-guidance` 为准**，
它的做法与本文件的排版偏好不一致时按它的来（例如长表格放进可滚动、表头吸顶的容器）。

教辅要能双击本地打开、转发给同学、直接打印，所以不依赖构建工具和外网资源：核心交互只用已广泛可用的原生能力
（`<details>`、`<figure>`、`popover`、Grid、`position: sticky`、容器查询）；较新的特性（`:has()`、`details::details-content`、锚点定位）只做渐进增强。

`modern-web-guidance` 里与教辅最相关的几条硬性做法（Hook 会查）：
- 不用 `title` 属性或 `data-*` + 伪元素做术语提示。短释义在首次出现时行内括号写出；需要补背景时用 `popover` 做可点开的小注。
- 不写 `onclick` 这类内联事件和内联 `style`；打印按钮等用页面底部一段 `<script>` 里的 `addEventListener`。
- 英文原题、英文示范答案加 `lang="en"`；原题用 `<figure class="exam-stem"><blockquote lang="en">…</blockquote><figcaption>出处</figcaption></figure>`。
- `<summary>` 里不嵌标题、按钮、链接；去掉默认三角时要补上自己的展开方向指示。
- `<img>` 带 `alt`、`width`、`height`；首屏以外的图加 `loading="lazy"`。
- 标题层级不跳级；三本书之间的切换用普通 `<nav>` 链接，不用 tab 组件。

## 2. 三本书，三份 HTML

`output/guides/` 下的 `map/`、`lecture/`、`practice/` 各编成一份 HTML（`<课程>-map.html`、`-lecture.html`、`-practice.html`），
共用同一套样式，页首有三本书之间的互链；页首标题写「<课程代码 学科名> · 期末备考」（如 `ECON101 微观经济学 · 期末备考`），面向读者的地方不出现「应试教辅」；书内的跨书引用（考点 → 讲义小节 → 练习题组）做成可点的链接。
用户只要其中一本时只出那一本。原卷截图放在 `output/html/shots/`，用相对路径引用并写 `alt` 与 `loading="lazy"`。

## 3. 审美与编排锚点：`Tufte CSS` + `Financial Times` + `CFA SchweserNotes`
- **视觉基调**：简洁、重点清晰、略带书卷/商业出版物美感，适合长时间安静阅读。
  - 暖白纸底（如 `#FAF9F5` / `#FFFDF9`）、深炭灰正文（避免刺眼纯黑）、仅使用 **1 种低饱和强调色** 标注采分关键词与细线锚点；
  - **严禁 AI Slop 风格**：禁止 `linear-gradient` / `radial-gradient` 花哨渐变、重阴影卡片堆砌、霓虹高饱和色和无关动效。
- **题卡要像老师批过的卷子**：原题区与正文明显区分；三类批注用不同的下划线样式区分（题眼：强调色波浪线；给数：实线；背景壳：灰色虚线），
  再加编号上标，不只靠颜色；宽屏时批注解读排在原题旁边的边注栏，窄屏时排在原题下方；
  公式对号入座表里「去题目里找哪句话」一列沿用同一套标记，让读者的眼睛能在题和表之间对上。
- **译文与原文能对上**：原题按句包 `<span class="stem-clause" data-clause="n">`，译文列表项带同样的 `data-clause`；
  用 `:has()` 做到指针或焦点停在第 n 句译文上时原题第 n 句高亮（不支持的浏览器照常阅读）。
- **考点内容摊开呈现**：核心定义、批注、解题路线、对号入座表、采分点直接以静态排版完整摊开。

## 3.1 四个版面要求（都是读者实际用下来提的）

1. **读题卡时原题一直在眼前**。讲义的真题精解从批注到代入计算很长，读者往下看时要能随时对回原题。
   - 宽屏（≥ 1024px）：每张题卡是一个左右两栏的容器 `.question-card-stage`。左栏 `.stem-pin-panel` 放带批注的原题，`position: sticky`，
     高度可用满整屏；右栏 `.walkthrough-flow` 依次是批注解读、解题路线图、公式对号入座、代入计算、示范答案。
     sticky 只在这张题卡的容器内生效，滚到下一张题卡自然换成下一题，不需要脚本。
   - 窄屏：原题改成固定在顶部的紧凑条，高度不超过视口的四分之一，可点开看全。
   - 原卷截图在讲义题卡里缩成左栏顶部的一条（出处 + 缩略图），用 `<details>` 做：点开后大图就地在左栏里往下展开，排在批注原题的上方，
     宽度撑满左栏，再点一次收起。不用弹窗——读者要一边看原卷一边看右栏的拆解。展开后左栏如果高过一屏，左栏自己滚动（`max-block-size` + `overflow: auto`），仍然固定在原位。
2. **译文点开后和原文同屏对照**，读者不用来回滚动。
   - 考点地图和练习册：点开译文时，题面容器用 `:has(details.stem-translation[open])` 就地变成「英文 | 中文」左右两栏，按句号对齐。
   - 讲义：左栏已经固定，译文点开后逐句排在对应英文句的下方或紧邻位置，整块仍在左栏一屏之内。
   - 原题按句包 `<span class="stem-clause" data-clause="n">`，译文列表项带同样的 `data-clause`，两边互相高亮。
   - 编完后运行 `python3 skills/html-publisher/scripts/check_fit.py output/html/<文件>.html`，它会在 1440×900 和 1366×768 两种笔记本屏幕上逐题点开译文量高度；有放不下的就调整版式直到通过。
3. **目录不抢正文的地方**。宽屏时目录是贴在最左边的一条窄轨（只有章号），正文因此左移变宽；
   指针移上去或键盘聚焦时（`:hover` / `:focus-within`）浮出完整目录，浮在正文上面，不推挤正文。
   目录里每章是一个 `<details>`，默认只显示章标题，点开才有小节。窄屏时目录由顶栏按钮用 `popover` 打开。
4. **打印入口放在顶栏**。顶栏右侧一个「打印 / 导出 PDF」按钮，点开（`popover`）后是一组按钮：整册、第 1 章、第 2 章……可以选一章或几章；
   讲义和地图可选是否连译文一起印，练习册可选「只印题面 / 带解答」。正文每章包在 `<section class="chapter-block">` 里，
   选中的范围靠给未选章节加标记、在 `@media print` 里隐藏来实现，打印完恢复。选项用按钮（`role="menuitemcheckbox"`），不用表单和复选框。

## 4. 交互边界：读者自己决定看什么，页面不替他安排
- **允许**（都用原生 HTML/CSS，不需要脚本）：
  - 常驻章节目录（`<nav>` + `#anchor`）；
  - **原题译文按需展开**：Markdown 里的 `<details class="stem-translation">` 原样保留，默认收起，`<summary>` 紧贴原题下方，一眼能找到；
    不给 `<details>` 加 `name`（允许同时展开多题），不用 `display: none` 藏内容（页内搜索要能搜到译文）；
  - **练习册三级展开**：`stem-translation` / `drill-hint` / `drill-solution`，默认收起；
  - 一个「展开全部译文 / 收起全部译文」按钮；考点地图里的原卷截图可点开放大（`<dialog>`），讲义题卡里的原卷图在左栏内就地展开；
  - 长对比表表头吸顶、打印样式（`@media print`）。打印时已展开的内容照常打印；练习册另给「打印时带解答 / 只印题面」的选择。
- **禁止**：背诵遮罩、作答输入框与提交打分、计时、对错统计、打卡弹窗、复习日程；讲义和考点地图里除译文外不把考点内容放进折叠。
- **检验标准**：页面只提供材料，不安排读者的学习过程；读者不点开任何东西，考点、批注和解法也都已经在眼前，收起来的只有译文和练习册的提示与解答。

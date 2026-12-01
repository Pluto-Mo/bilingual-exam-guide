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

## 2. 审美与编排锚点：`Tufte CSS` + `Financial Times` + `CFA SchweserNotes`
- **视觉基调**：简洁、重点清晰、略带书卷/商业出版物美感，适合长时间安静阅读。
  - 暖白纸底（如 `#FAF9F5` / `#FFFDF9`）、深炭灰正文（避免刺眼纯黑）、仅使用 **1 种低饱和强调色** 标注采分关键词与细线锚点；
  - **严禁 AI Slop 风格**：禁止 `linear-gradient` / `radial-gradient` 花哨渐变、重阴影卡片堆砌、霓虹高饱和色和无关动效。
- **信息摊开呈现**：靠字号层级、留白和 1px 细分割线建立清晰秩序；核心定义、简答采分点、选择题易错提示直接以静态排版（极简边框块或右侧 Sidenotes 边注）完整摊开，一眼扫清。
- **同一页支持双速阅读**：扫一眼 Action Title + 金字塔一级要点 + 加粗英文采分词 = 1 分钟速览；细看正文 + 侧注 + 嵌入式表格/SVG = 10 分钟精读。

## 3. 严格的交互边界（教辅原生减负 vs 教练式干预）
- **允许且推荐的 HTML 原生阅读减负能力**：
  - 左侧/顶部常驻章节目录（原生 `<nav>` + `#anchor` 跳转）；
  - 英文专业术语原生 hover 轻量释义（`<abbr>` 或纯 CSS tooltip，不打断阅读流）；
  - 长对比表表头吸顶（`position: sticky`）；
  - 完整印刷样式（`@media print`，支持一键打印或导出干净 PDF）。
- **严禁越界添加「学习教练式」交互**：
  - 不加背诵遮罩开关、不加测验表单/提交打分、不加弹窗打卡、不加折叠隐藏核心考点。
  - **检验标准**：用户全程不点任何按钮，页面依然是一本 100% 完整的出版级教辅。

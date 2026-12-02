# Bilingual Exam Guide Workspace

面向**中外合作办学 / 全英文商科本科课程**的**单学科期末应试教辅工作区模板**。读者按「第一次学这门课」设定，产出三本配套的教辅：**考点地图**（拿真题原卷说明考什么、什么重要）→ **讲义**（每个考点从零讲明白，带着做真题）→ **练习册**（自己做，译文 / 提示 / 解答按需展开）。

> **核心理念**：中文降维讲透，英文精准拿分；真题定标尺，编译出出版级静态应试教辅（Markdown + HTML），不做高干预学习教练。

---

## 为什么做这个工作区？

- **提前讲透背景**：不用每次开新对话重复交代“我是中外项目、英文考试、偏选择和简答论述、别给我出背诵打卡”。
- **渐进式披露（Progressive Disclosure）**：根 `AGENTS.md` 严控在 100 行以内，5 个专属 Skills 按任务按需激活，三本书共用的写法定义在 `skills/_shared/modules.md`，文风、策略、OCR、前端锚点互不污染。
- **高信噪比确定性 Hooks**：默认静默（Silent on Pass），仅在误改 `raw/`、教辅混入 AI 废话/丢失英文术语、或 HTML 越界加入教练交互/花哨渐变时精准报行号打回。
- **不用本地跑模型**：真题、PPT、Word 讲义统一通过**云端 PaddleOCR API**（填 Token 即用）高保真还原，无需折腾本地 CUDA 环境。

---

## 3 分钟快速初始化

### 1. 克隆模板并放资料
```bash
git clone https://github.com/Pluto-Mo/bilingual-exam-guide.git my-course-exam
cd my-course-exam
```
把这门课手里所有的资料——真题、老师的 PPT、学长学姐的笔记、教材——**全部丢进 `raw/待分类/`**，不用自己分。压缩包先解压。

资料已经放在别处也不用自己挪：直接告诉 Agent 在哪（比如「资料在下载文件夹的『期末』里」），或者它们本来就散在这个工作区里，Agent 会自己收进来。

### 2. 安装 HTML 出版外部 Skills（推荐）
```bash
npx skills add google-gemini/demolab --skill gemini-frontend-design
npx skills add GoogleChrome/modern-web-guidance --skill modern-web-guidance
```
这两个外部 Skill 分别负责出版物级前端审美与现代语义化 Web 最佳实践，`html-publisher` 会在生成最终 HTML 教辅时协同调用它们。

### 3. 打开 Agent，说一句「开始吧」
打开 Claude Code 或 Antigravity（本模板只针对这两个 Agent 适配与验证）。它会：
- **给资料分类**：看每份文件的开头内容，判断是真题、课件、二手笔记还是教材，列一张表给你确认；拿不准的会问你「这份是老师发的还是同学整理的」。确认后归入 `raw/` 下对应的文件夹。
- **带你配好 OCR**：工作区里会出现一个「填入OCR密钥.txt」，按里面的三步去[飞桨 AI Studio](https://aistudio.baidu.com/account/accessToken) 复制一串免费的访问令牌、粘贴、保存，回来说一声「填好了」。令牌只保存在本机，不进聊天记录。
- 资料里有 Word / PowerPoint 时，本机需要装 LibreOffice（macOS：`brew install --cask libreoffice`），或者把那几份另存为 PDF 再丢进来。

之后再收到新资料，照样丢进 `raw/待分类/`，下次对话时它会自己发现。

<details>
<summary>想自己动手配置</summary>

资料可以直接放进 `raw/past-exams/`（真题与答案）、`raw/slides/`（课件）、`raw/notes/`（二手笔记）、`raw/textbook/`（教材）；
OCR 令牌可以 `cp .env.example .env` 后自己填 `PADDLE_OCR_TOKEN`。

</details>

### 4. 直接说大白话开始干活
打开 Claude Code 或 Antigravity（本模板只针对这两个 Agent 适配与验证），按你当下的需求直接聊即可：
- 「开始吧」（分类资料、配置 OCR、把资料解析成文字）
- 「先扫一下往年卷和 PPT，定一下这门课的标尺，把高频英文触发词拎出来」
- 「按教辅标准把第 3 章讲明白，重点对比一下那几个容易考混淆的概念，配一张传导图」
- 「按讲义再出一套练习册，每章一组题」
- 「把三本书编成简洁、可打印的 HTML」

---

## Hooks 在两个 Agent 里的生效方式

三项检查在两个 Agent 里都由 Hook 自动执行，不依赖 Agent 自觉，`AGENTS.md` 里也没有「记得跑质检」这类指令。

| 能力 | Claude Code | Antigravity |
| :--- | :--- | :--- |
| `raw/` 只读保护（写文件 + Shell 命令） | 写入前拦截 | 写入前拦截 |
| 教辅 / HTML 质检 | 写入后立即回传给模型 | 写入后暂存，下一次模型调用前作为系统消息注入 |

两边模型看到的质检内容相同：阻塞项标「必须修改」，提醒项不阻塞；通过时不向上下文写入任何内容。配置分别在 `.claude/settings.json` 和 `.agents/hooks.json`。

Shell 命令的 `raw/` 保护是静态识别（`rm`、`mv`、重定向、`sed -i`、`git clean -x` 等常见写法），防误操作，不防蓄意绕过。

你也可以手动检查某个文件：`python3 hooks/lint_guide.py output/guides/ch3.md`。

---

## 单独安装本仓库的 4 个专属 Skills

如果你已有自己的工作区，也可以单独安装本仓库内置的 4 个 Skills：

```bash
npx skills add Pluto-Mo/bilingual-exam-guide
```

单独安装只带走 Skills，不包含 Hooks 和 `AGENTS.md`；要完整的只读保护与质检，请克隆整个模板。

---

## 仓库结构

```text
bilingual-exam-guide/
├── AGENTS.md                        # 根入口（< 100 行）：背景、铁律、Skill 路由
├── .claude/settings.json            # Claude Code：挂载 3 个确定性 Hooks
├── .agents/hooks.json               # Antigravity：挂载同样的 3 个确定性 Hooks
├── .agents/skills -> ../skills      # 兼容 Antigravity 自动发现
├── .claude/skills -> ../skills      # 兼容 Claude Code 自动发现
├── skills/
│   ├── source-ingest/               # 源文件处理 + scripts/ocr_extract.py（云端 PaddleOCR）
│   ├── exam-strategy/               # 真题标尺 + SchweserNotes + 二语应试语言桥
│   ├── study-guide-writer/          # SEC Plain English + 金字塔 + Zelazny/Tufte 图表
│   └── html-publisher/              # 协同前端 Skills 输出 Tufte CSS + FT 静态教辅
├── hooks/
│   ├── hook_io.py                   # 三个 Hook 共用：兼容 Claude Code / Antigravity / 命令行三种调用
│   ├── protect_raw.py               # PreToolUse：保护 raw/ 只读（含 Shell 命令）
│   ├── check_inbox.py               # 每次提问前：raw/待分类/ 有新资料就提醒 Agent 先分类
│   ├── lint_guide.py                # PostToolUse：STC 拆解版双语教辅 Linter
│   ├── lint_html.py                 # PostToolUse：HTML 出版物边界门禁
│   └── flush_findings.py            # Antigravity PreInvocation：把暂存的质检结果注入给模型
├── raw/                             # 原始资料只读区
├── output/                          # 解析结果、Markdown 教辅、最终 HTML
└── tests/                           # Hook 与脚本单元测试
```

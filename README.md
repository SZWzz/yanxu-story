<p align="center">
  <img src="./frontend/public/logo.svg" alt="砚叙故事台 · Yanxu Story" width="96" />
</p>

<h1 align="center">砚叙故事台 · Yanxu Story</h1>
<p align="center"><strong>本地优先的长篇故事创作工作台</strong></p>
<p align="center">把正文、人物设定、伏笔大纲、成品导出和 AI 助手收进同一个本地工作区——故事方向由你定，每次改稿由你点头，每份文稿都在你手里。</p>
<p align="center"><sub>A local-first narrative writing workspace for long-form authors.</sub></p>

<p align="center">简体中文 | <a href="README.en.md">English</a></p>

<p align="center">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--or--later-17556b?style=flat-square" alt="AGPL-3.0-or-later" /></a>
  <img src="https://img.shields.io/badge/Python-3.11%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.11+" />
  <img src="https://img.shields.io/badge/React-19-61DAFB?style=flat-square&logo=react&logoColor=black" alt="React 19" />
  <img src="https://img.shields.io/badge/FastAPI-0.115%2B-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI" />
  <a href="https://github.com/SZWzz/yanxu-harness"><img src="https://img.shields.io/badge/Agent%20Harness-yanxu--harness-7C3AED?style=flat-square" alt="Yanxu Harness" /></a>
  <a href="docs/guide/plugins.md"><img src="https://img.shields.io/badge/Plugins-.yxplugin-0EA5E9?style=flat-square" alt="Plugins" /></a>
  <img src="https://img.shields.io/badge/SQLite-local-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite" />
  <img src="https://img.shields.io/badge/Local--first-no%20telemetry-17556b?style=flat-square" alt="Local-first" />
</p>

<p align="center">
  <a href="#快速开始"><strong>🚀 快速开始</strong></a> ·
  <a href="#功能预览">界面预览</a> ·
  <a href="#能做什么">核心功能</a> ·
  <a href="#插件与扩展能力">插件与技能</a> ·
  <a href="#文档导航">使用文档</a> ·
  <a href="CHANGELOG.md">更新记录</a> ·
  <a href="#参与项目">参与项目</a>
</p>

---

写长篇最累的，往往不是文笔，而是写到几十万字以后：人物设定记混、前文埋的伏笔忘了收、换了大纲却忘了同步旧稿，或者让 AI 帮忙却被它擅自改得面目全非。

**砚叙故事台**就是为长篇作者准备的本地写作工作台。你的章节始终是打开就能读的普通 Markdown 文件，人物、地点、世界规则、关系、时间线与伏笔则整理成随时可查、可核对的故事档案。AI 助手可以帮你翻设定、推演剧情、起草章节、检查前后矛盾，但所有生成内容都先停在对话或「待审提案」里——**不经你确认，绝不写入正文和设定。**

- **免注册、零上报、全本地**：装好就能写，不需要登录账号，也没有使用统计或云端同步强制绑定；不接 AI 模型也能完整写作、整理资料和排版导出。
- **开箱即用**：可直接从 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) 下载 macOS / Windows / Linux 桌面客户端（最新稳定版 **`0.6.3`**），也支持源码或 Docker 运行。当前仓库开发版本为 **`0.6.4a3`**，最新进展见 [更新记录](CHANGELOG.md)。

## 功能预览

> 以下截图使用示例作品数据，实际界面会随版本迭代微调。

| 首页与创作入口 | 专注的文稿写作 |
| --- | --- |
| ![首页：创作入口与章节活动](docs/images/readme/home-light.png) | ![文稿：Markdown 编辑与章节标签](docs/images/readme/manuscript-light.png) |
| 一眼看到当前进度，快速进入写作、设定、大纲或交付。 | 流畅的 Markdown 编辑、分屏预览、自动保存与章节切换。 |

| 故事资料库 | 关系图谱 |
| --- | --- |
| ![故事资料：人物、地点、组织与物件](docs/images/readme/materials-dark.png) | ![图谱：资料与章节关系](docs/images/readme/graph-dark.png) |
| 集中管理人物、地点、组织、物件等设定，随时回溯正文出处。 | 把人物、章节与复杂关系画在一张可交互图谱里。 |

| 全书与章节蓝图 | 一键预检与交付 |
| --- | --- |
| ![蓝图：全书与章节规划](docs/images/readme/blueprint-light.png) | ![交付：预检与交付历史](docs/images/readme/delivery-light.png) |
| 先理顺大纲、节拍与分支推演，再对照蓝图稳步写稿。 | 导出前自动体检，定位缺章或设定冲突，保留每次成稿记录。 |

## 能做什么

| 写作场景 | 砚叙故事台怎么帮你 | 详细指南 |
| --- | --- | --- |
| **写正文、改章节** | Markdown 编辑、分屏预览、准确中文字数统计、多标签与自动保存；支持直接导入现有 `.txt` / `.md` / `.docx` 存稿自动拆章 | [文稿与章节](docs/guide/manuscripts.md) |
| **记人物、管设定** | 统一整理人物（含生死状态）、地点、组织、物件、世界规则、关系、时间线与资源账本；追踪伏笔回收窗口，设定与原文相互跳转 | [故事资料](docs/guide/story-materials.md) |
| **做大纲、防前后打架** | 全书与章节蓝图、节拍拆解、跨章承接与正文结算、接缝审稿；支持在「分支沙盒」里先推演几种走向，满意再采纳 | [蓝图与规划](docs/guide/blueprints.md) |
| **导出与分享成稿** | 一键导出 Markdown、HTML、TXT、带封面与目录的出版级 EPUB / DOCX；支持导出前体检、打印排版与本机/局域网分享 | [成稿交付](docs/guide/delivery.md) |
| **和 AI 搭档协作** | 陪你查前文、聊构思、写草稿、做审稿、批量生成章节摘要；所有修改建议先成提案，在侧栏对照确认，不打断写作思路 | [Agent 与授权](docs/guide/agent.md) |
| **把住 AI 的手** | 三档授权模式随你选，敏感操作单独二次确认，每次设定变更都有版本记录可回滚 | [作者始终掌控](#作者始终掌控) |
| **秒翻几十万字前文** | 内置本地检索与语义重排，无需外传稿件即可搜设定、找旧章节；也支持按需启用更强的本地高级模型或远程检索 | [检索与本地模型](docs/guide/retrieval.md) |
| **按题材自定义工作台** | 通过 **设置 → Agent 技能** 安装 ZIP 写作技能包或编写自己的 `SKILL.md`（可随时编辑或卸载），并支持安装签名 `.yxplugin` 插件扩展工具与界面 | [插件与技能](docs/guide/plugins.md) |
| **在电脑上沉浸写作** | 提供 macOS、Windows 与 Linux 桌面端，自带工作区选择、应用内更新检查与本地引擎管理，装好就能用 | [桌面端指南](docs/guide/desktop.md) |
| **安心备份与无损升级** | 支持单项目 ZIP 导出与跨项目恢复；版本升级时自动保留原文件夹副本，绝不原地覆盖你的老稿子 | [备份、升级与恢复](docs/guide/backup-upgrade.md) |
| **自研 Agent 底座** | 底层由独立开源的 MIT 项目 Yanxu Harness 驱动，提供断线可恢复、审批可追溯、长任务可控的稳定执行能力 | [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) |

## 作者始终掌控

> AI 可以当你的资料员、策划和初稿助手，但拍板和执笔权永远归你。

- **三档权限，松紧随你**：`请求批准`（每次写入都先问你）、`帮我批准`（常规整理放行，关键改动再确认）、`完全访问权限`（高效批处理，但删除等高风险动作依然要你点头）。
- **先看提案，再入正文**：AI 写的草稿、大纲建议、改稿意见和设定更新都会先放进对话或「待审提案」，只有你点下确认后才会真正写入正文或设定库。
- **每次修改都有账可查**：正典设定的改动都会记成一条清晰的版本记录，随时能看改了哪里、谁改的、怎么改回去。
- **绝不静默改稿，也不报假平安**：不会在后台偷偷动你的文稿；遇到保存冲突、模型断线或结果不明，都会直接如实告诉你，绝不假装成功。
- **审稿证据不糊弄**：每条审稿提醒和资料引用都会标清原文出处；一旦正文已经改过，旧推演和旧线索会自动标出「已过期」，不会拿老信息误导你。

## 快速开始

### 方式一：下载桌面客户端（推荐）

最省心的方式是直接下载安装包，不需要配置任何开发环境：

1. 前往 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) 下载对应系统的 **`0.6.3`** 正式版（或最新预发布版）：
   - **macOS**：`.dmg` 安装包（区分 Apple Silicon `arm64` 与 Intel `x64`）
   - **Windows**：`Setup.exe` 安装向导（或便携 `.zip`）
   - **Linux**：便携 `.zip`
2. 首次打开时，选择一个用来存放作品的文件夹（默认在 `文档/Yanxu Story`），确认后即可开始创作。选择已有工作区文件夹会直接原样打开，随时可以切换而不搬动你的旧文件。

> **系统安全提示**：目前桌面安装包尚未购买商业代码签名与公证，首次打开时 macOS / Windows 可能会弹出「未验证开发者」提示，属于正常现象；请仅从本仓库 Releases 下载并核对 SHA-256。详细放行方法见 [桌面端指南](docs/guide/desktop.md)。

### 方式二：连接 AI 模型（可选）

不配置任何模型，你依然可以完整使用编辑器、设定库、蓝图与导出功能。需要 AI 协助时，在 **设置 → 模型与连接** 中选择以下任意一种：

- **云端模型**：填入你自己的 OpenAI 兼容、Anthropic 等服务商 API Key。
- **本机免费模型**：直接选用内置的 **本地模型（OpenAI 兼容）** 预设，即可连接本机运行的 Ollama（默认 `http://127.0.0.1:11434/v1`）、LM Studio 或 `llama.cpp`，无需 API Key。

### 方式三：从源码或 Docker 运行

适合熟悉命令行、想体验最新开发版（`0.6.4a3`）或在局域网自托管的用户。

**从源码运行**（需要 Python 3.11+ 与 Node.js 22+，无需单独装数据库）：

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

启动后浏览器打开 <http://127.0.0.1:8000/> 即可使用（也可直接运行 `run.py`；如需离线打印预览与分享页资源，可先运行 `python scripts/vendor_assets.py`）。

**使用 Docker Compose**：

```bash
docker compose up --build
```

默认打开 `127.0.0.1:8765`（可通过 `STORYIDE_PORT` 调整端口），作品数据持久化在 `/data`。如需局域网或公网访问，请先参照 [安装与启动指南](docs/guide/installation.md) 开启登录认证与 HTTPS 反向代理。

## 数据与隐私

- **你的稿子永远属于你**：所有正文都以纯文本 Markdown 保存在你选定的本地文件夹里，哪怕哪天不用这个软件，也能用任意编辑器直接打开阅读和备份。
- **没有账号绑架，没有后台埋点**：默认只在本机运行，不要求注册，也没有任何遥测、统计或错误自动上报。只有在你主动调用外部 AI、远程检索或联网插件时，相关内容才会按你的指令发出。
- **API 密钥与作品彻底隔离**：模型密钥存放在系统用户配置目录，绝不会混进作品数据库、项目备份包或导出的成稿里，放心把项目备份分享给合作者。
- **升级留后路**：提供项目级 ZIP 备份与还原；版本升级工具会生成全新副本与升级前快照，绝不破坏你的原始工作区。

## 插件与扩展能力

如果你想把自己的写作套路、题材设定库或外部工具带进工作台，砚叙故事台提供两层扩展方式：

### Agent 技能（零门槛定制 AI 写作风格）

软件内置了中文写作去套话技能。在 **设置 → Agent 技能** 中，你可以用卡片式界面浏览内置与当前项目的技能，直接查看或编辑 `SKILL.md` 说明，也可以上传包含 `SKILL.md` 的 ZIP 技能包，在预览适用场景与提示后一键安装；不再需要时可以直接在卡片内确认卸载（会安全移入回收站，便于找回）。项目里的同名技能会自动覆盖内置技能，且技能文案无法越权授予 AI 额外写入权限。

### 签名插件（`.yxplugin`）

面向进阶用户与开发者，可以通过签名 `.yxplugin` 插件为工作台增加新工具、独立面板或自动化流程。所有插件都运行在独立子进程沙箱中，并在安装时明确列出所需权限：

| 可以扩展的能力 | 能做什么 | 对应权限与边界 |
| --- | --- | --- |
| **给 AI 增加新工具** | 注册只读检索或分析工具，统一受审批与超时保护 | `agent:tools`（仅限只读低风险） |
| **新增专属页面与设置** | 渲染自定义界面、数据看板或插件设置项，支持接入输入框下方读数和设置区块 | `ui:pages`（隔离渲染，无法窃取主界面数据） |
| **读取设定与提交提案** | 读取人物、章节、关系等档案，并向作者提交待审提案，不能跳过确认直接改设定 | `story:read` / `story:propose` |
| **读写文稿与响应事件** | 挂载文稿保存等生命周期钩子，或使用独立私有存储与联网能力 | `notes:read` / `notes:write` / `network` / `storage` / `log` |
| **受控调用模型凭据** | 仅允许在安装时明确告知的前提下读取白名单模型的 API Key | `provider:read`（仅内部安全通道传递，不落日志） |

- **安全底线**：只接受带数字签名的 `.yxplugin` 包，首次安装会展示发布者与公钥指纹，未知权限直接拒绝；插件无法直接篡改数据库或绕过作者确认。可在 **设置 → 插件** 手动安装（示例见 `plugins/contrib/`，详细开发说明见 [docs/PLUGINS.md](docs/PLUGINS.md)）。
- **当前平台限制**：macOS 与 Linux 已启用系统级子进程沙箱；Windows 的系统沙箱适配尚未完成，因此目前 Windows 端暂不允许运行 Python 代码插件（零权限、无进程的纯声明式插件可全平台即装即用）。

## 文档导航

想系统了解每个功能怎么用，请先看 **[使用指南](docs/guide/README.md)**（完整文档索引见 [docs/README.md](docs/README.md)）。

### 写作者指南

| 你想了解什么 | 直达入口 |
| --- | --- |
| 全功能上手导览 | [使用指南](docs/guide/README.md) |
| 下载、安装与模型配置 | [安装与启动](docs/guide/installation.md) |
| 常见疑问解答 | [常见问题](docs/guide/faq.md) |
| 遇到报错怎么办 | [故障排查](docs/guide/troubleshooting.md) |
| 近期每个版本改了什么 | [更新记录](CHANGELOG.md) |
| 开源许可与第三方组件 | [LICENSE](LICENSE) · [第三方许可索引](docs/licenses/README.md) · [Harness 许可声明](vendor/harness/THIRD_PARTY_NOTICES.md) |

### 开发者参考

| 你想了解什么 | 直达入口 |
| --- | --- |
| 产品理念与路线图 | [PRODUCT.md](PRODUCT.md) · [项目规划](docs/PROJECT_PLAN.md) · [后续待办](docs/FUTURE_WORK.md) |
| 开发档案与协作约定 | [开发档案](docs/DEVELOPMENT.md) · [AGENTS.md](AGENTS.md) · [计划索引](docs/superpowers/plans/README.md) |
| 架构与核心合同 | [Agent Core 合同](docs/architecture/agent-core-contract.md) · [插件 ADR](docs/architecture/adr-plugin-packages-and-sandbox.md) · [Electron ADR](docs/architecture/adr-0.6.0-electron-desktop-shell.md) |
| 插件、技能与桌面打包 | [插件开发文档](docs/PLUGINS.md) · [Agent 技能说明](docs/agent-skills.md) · [桌面端打包进度](docs/implementation/electron-desktop-progress.md) |
| 实现记录与检索研究 | [重建进度](docs/implementation/rebuild-progress.md) · [本地高级检索模型](docs/implementation/local-rag-models.md) |

## 面向开发者

### 架构一览

浏览器版、Docker 版与桌面版共用同一套 React 前端与 FastAPI + SQLite 本地引擎；Electron 仅作为桌面壳管理窗口、工作区与本地进程，不维护第二套前后端代码。

```mermaid
flowchart LR
    subgraph Client[浏览器 / 桌面客户端]
        UI[React + Vite 写作界面]
    end

    subgraph Engine[本机引擎]
        API[FastAPI 应用入口]
        AGENT[Agent 运行时]
        RAG[本地检索与索引]
        PLUGIN[插件沙箱子进程]
    end

    subgraph Vault[本地作品目录]
        MD[Markdown 章节文稿]
        DB[(故事 / 会话 / 检索 SQLite)]
        OUT[导出成稿与备份包]
    end

    UI -->|同源 HTTP / SSE| API
    API --> AGENT
    API --> RAG
    API --> PLUGIN
    API --> MD
    API --> DB
    API --> OUT
```

### 自研 Agent Harness

本项目的 Agent 执行层并非封闭黑盒，而是由独立的 MIT 开源项目 **[Yanxu Harness](https://github.com/SZWzz/yanxu-harness)** 承担（本仓库通过 `vendor/harness/` 固定发行版并在 `packages/agent-harness/` 保留参考源码与 MIT 许可）。砚叙故事台负责写作业务、权限与版本边界，Harness 负责持久执行状态机、工具审批绑定、上下文预算、技能与 MCP 编排以及断线恢复。

> 希望把这套 Agent 运行时直接嵌入你自己的 Python 项目，可前往：<https://github.com/SZWzz/yanxu-harness>

### 常用开发、打包与测试命令

<details>
<summary>展开查看可选检索加速、桌面打包与本地测试命令</summary>

**可选原生向量检索加速**（不装也能用内置 Python 检索）：
```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

**常用回归测试**：
```bash
# Python 聚焦与全量测试
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py
.venv/bin/python -m pytest -q

# 前端类型检查、构建与测试
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
npm --prefix frontend run test:browser   # 需先 build

# 文档锚点与桌面壳测试
.venv/bin/python scripts/docs_anchor_check.py
npm --prefix desktop test
```

**本地打包桌面安装包**：
```bash
npm --prefix desktop install
python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py
npm --prefix desktop run make
```

更多测试门禁与环境说明见 [AGENTS.md](AGENTS.md) 与 [开发档案](docs/DEVELOPMENT.md)。
</details>

## 相关项目

- [Yanxu Harness](https://github.com/SZWzz/yanxu-harness)：本项目使用的独立 MIT 开源 Agent 运行时，零第三方基础依赖，支持持久执行、审批追溯、受管上下文、技能与 MCP 扩展。
- [Yanxu Story 插件索引](https://github.com/SZWzz/yanxu-story-plugins)：官方第一方插件目录；每个插件（含男频系统流 / 悬疑反转与商业短篇题材包）维护在独立仓库，拥有独立测试、CI 与 GitHub Release。

## 参与项目

欢迎在 [Issues](https://github.com/SZWzz/yanxu-story/issues) 提建议、报 Bug，或直接提交 Pull Request。反馈问题时请附上版本号、使用方式（桌面端 / 源码 / Docker）及复现步骤，注意**不要粘贴你的 API 密钥或未公开稿件原文**。

- 贡献流程与本地检查：[CONTRIBUTING.md](CONTRIBUTING.md)
- 安全问题私密反馈：[SECURITY.md](SECURITY.md)
- 社区行为准则：[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)

## 许可证

砚叙故事台采用 **AGPL-3.0-or-later** 开源许可，详见 [LICENSE](LICENSE)。第三方组件保留各自许可（见 [docs/licenses/](docs/licenses/)）；底层 Agent 运行时 [Yanxu Harness](https://github.com/SZWzz/yanxu-harness)（`packages/agent-harness/` 与 `vendor/harness/`）保持独立 **MIT** 许可不变。

## 使用注意与已知限制

- **仍在持续迭代**：当前仓库处于 pre-1.0 阶段（`0.6.4a3`），界面与数据结构仍可能演进，升级前请先备份工作区。
- **桌面包尚未商业签名**：macOS 与 Windows 首次启动会有未验证开发者提示，属正常现象。
- **平台差异**：Windows 端暂不支持运行插件；Linux 端目前仅提供便携 `.zip` 包。
- **AI 效果取决于所选模型**：未配置模型时可正常写作、管设定与导出；AI 生成质量受你配置的模型能力影响。
- **面向个人本地创作设计**：默认只在本机单用户运行；如需多端远程访问或团队部署，请显式开启认证与安全配置。

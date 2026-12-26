<p align="center">
  <img src="./frontend/public/logo.svg" alt="砚叙故事台 · Yanxu Story" width="96" />
</p>

<h1 align="center">砚叙故事台 · Yanxu Story</h1>
<p align="center"><strong>本地优先的长篇故事创作工作台</strong></p>
<p align="center">把文稿、故事资料、蓝图、交付与 Agent 放进同一个工作区；方向由作者定，写入由作者授权，历史可回看。</p>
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
  <a href="#功能预览">功能预览</a> ·
  <a href="#自研-agent-harness">自研 Harness</a> ·
  <a href="#插件与扩展能力">插件扩展</a> ·
  <a href="#文档导航">文档导航</a> ·
  <a href="#参与项目">参与项目</a> ·
  <a href="https://github.com/SZWzz/yanxu-story">GitHub</a>
</p>

---

砚叙故事台面向写长篇的作者：Markdown 文稿是可直接阅读和编辑的源文件，人物、地点、世界规则、关系、事实、故事线与事件则保存在可检查、可恢复的结构化故事状态里。Agent 可以帮你查资料、列计划、起草、审阅和修订，但生成内容先留在对话或候选中，只有作者明确授权后才会写入正文或正典。

**源码运行与 Docker Compose 是最直接的开箱即用入口；桌面端提供 macOS、Windows 与 Linux 的跨平台 Electron 壳与安装包。`0.6.3` 起正式发布版可从 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) 下载；当前桌面构建为未签名 / ad-hoc 签名（尚未启用正式代码签名与公证）。** 默认配置本地优先、免登录，不依赖账号服务或插件市场；模型使用你自己的配置，检索与本地模型均可按需启用。

[当前状态](#当前状态) · [能做什么](#能做什么) · [作者始终掌控](#作者始终掌控) · [工作方式](#工作方式) · [快速开始](#快速开始) · [功能预览](#功能预览) · [文档导航](#文档导航) · [参与项目](#参与项目)

## 当前状态

当前仓库版本为 **`0.6.4a1`**（开源公开开发版本，仍处于 pre-1.0 迭代期，升级前请备份 vault）。最新公开正式版为 **`0.6.3`**，可从 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) 下载并核对 SHA-256。桌面端提供 macOS（`arm64` / `x64`）、Windows（`x64`）与 Linux（`x64` 便携 ZIP）的安装包：macOS `.dmg` / `.zip`、Windows NSIS 安装包 + `.zip`、Linux 便携 `.zip`；当前产物为未签名 / ad-hoc 签名构建，源码运行与 Docker Compose 也是可复现的入口。

近期进展：

- **桌面壳体验打磨与跨平台打包规范化**（2026-12-25）：新增 macOS 中文原生应用菜单（含切换工作区、在访达中显示、重启本地引擎；打包态隐藏 DevTools 与 Electron 默认外链），Windows/Linux 隐藏默认菜单条；补充编辑区原生右键菜单与拼写建议；修复 macOS 启动页拖拽区与通知抽屉红绿灯避让；补齐 `win32metadata`、`Info.plist`（`LSMinimumSystemVersion: 12.0`、`CFBundleLocalizations: ['zh_CN', 'en']`）、Windows `AppUserModelId` 与插件子进程 `CREATE_NO_WINDOW` 防黑框；完成 DMG 拖拽安装背景与布局、Windows NSIS 带版本号命名（`Yanxu-Story-<version>-win32-<arch>-Setup.exe`），以及环境变量门控的 macOS Developer ID 由内向外签名与公证脚手架（默认无证书仍走 ad-hoc 签名）。
- **长篇创作进阶能力**（2026-12-25）：新增故事线伏笔/回收窗口（payoff windows）、实体资源账本（resource ledger）、文风编译器（style compiler）、分析防泄漏校验（leak guard）、章节节拍（beats）与蓝图分支沙箱（branch sandbox）。
- **界面打磨与开源合规完善**（2026-12-25）：完成设置页现代化改造（波次 1–3）与前端细节打磨；补齐前后端运行时第三方许可清单（`docs/licenses/`），并在桌面 sidecar、`app.asar` 与 Docker 镜像中排除本地 `plugins/`、`direct_url.json`、开发文档与构建摘要。
- **Agent 运行时升级**：本仓库钉定的 [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) 发行物已更新至 **`0.8.0a1`**（`vendor/harness/` 与 `pyproject.toml`）。
- **本地优先默认配置**（2026-12-16）：`identity.url`、`marketplace.url` 为空，`authentication.enabled: false`，开箱即用，无需账号服务；插件市场未配置时可手动安装 `.yxplugin`。
- **本地生成模型预设**（2026-12-16）：新增「本地模型（OpenAI 兼容）」（`local-openai`），默认 `http://127.0.0.1:11434/v1` / `qwen2.5:14b`，无需 API Key；需先启动本机 OpenAI 兼容服务。
- **许可切换为 AGPL-3.0-or-later**（2026-12-16）：根 `LICENSE`、包元数据、Docker 镜像、桌面 sidecar 与设置 → 关于页同步更新；第三方 notices 继续随包分发。
- **插件平台**（2026-12-14）：签名 `.yxplugin` 包、独立子进程沙箱、权限清单与设置页安装/升级/卸载；默认插件市场未配置。

## 能做什么

| 你想完成的事 | 工作台怎样帮助你 | 了解更多 |
| --- | --- | --- |
| 写正文、改章节 | Markdown 编辑、预览、保存、自动保存、章节与修订；章节任务与审阅报告把目标、人物、引用和草稿状态放在同一处 | [使用指南：文稿与章节](docs/guide/manuscripts.md) |
| 维护故事资料 | 人物、地点、组织、世界规则、物件、术语、关系、事实、故事线与伏笔回收窗口、实体资源账本、事件、资料档案、时间线、图谱与资料库；资料与正文证据可互相定位 | [使用指南：故事资料](docs/guide/story-materials.md) |
| 规划全书与章节 | 全书/章节蓝图、章节节拍、文风编译、分支沙箱、分析防泄漏校验、版本、AI 提案与作者采用；采用与正文写入分开，提案不会自动变成正典 | [使用指南：蓝图](docs/guide/blueprints.md) |
| 交付成稿 | Markdown、HTML、EPUB、DOCX；交付前预检、交付历史与问题定位 | [使用指南：交付](docs/guide/delivery.md) |
| 和 Agent 一起创作 | 会话、流式事件、取消/重试/恢复、上下文预览、工具调用、计划、子任务、长任务、记忆、目标、技能、MCP 与本地检索 | [使用指南：Agent 与授权](docs/guide/agent.md) |
| 自研 Agent 运行时 | 独立 MIT 项目 Yanxu Harness：持久执行、工具审批、操作证据恢复、上下文预算、技能、MCP、目标与扩展包；本仓库固定发行物接入 | [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) |
| 控制 Agent 写入边界 | 请求批准 / 帮我批准 / 完全访问权限；高风险操作单独确认；正典变更生成 Story Commit，生成文本先留在对话或候选中 | [作者始终掌控](#作者始终掌控) |
| 检索故事资料 | 词法/混合检索、内置本地向量与重排、可选 Qwen3 本地高级模型、可选 `sqlite-vec` 加速、远程 API | [使用指南：检索与本地模型](docs/guide/retrieval.md) |
| 扩展工作台 | 签名 `.yxplugin` 插件、独立子进程沙箱、权限清单；可扩展 Agent 工具、页面、设置、输入框读数、结构化故事读取 / 提案与 Provider 凭据读取；**设置 → Agent 技能** 可安装 ZIP、查看 / 新建 / 编辑 / 卸载项目级技能；点击卡片进入详情；内置写作技能与项目级技能目录 | [使用指南：插件与技能](docs/guide/plugins.md) |
| 在桌面端写作 | Electron 壳、工作区选择、Python sidecar 生命周期、macOS 中文应用菜单 / 原生编辑右键菜单、DMG 拖拽布局与 NSIS 带版本号安装包；默认未签名 / ad-hoc 签名 | [使用指南：桌面端](docs/guide/desktop.md) |
| 备份、升级与恢复 | 项目 ZIP 备份与恢复；`diagnose` / `preflight` / `upgrade` 生成新 vault 与预升级 SQLite 快照，源 vault 保持不变 | [使用指南：备份、升级与恢复](docs/guide/backup-upgrade.md) |

## 作者始终掌控

> AI 可以起草、整理、检查和提出修改，但不能替作者做决定。

- **三种授权模式**：`请求批准` 对每个写操作单独确认；`帮我批准` 在会话内授权常规项目工作；`完全访问权限` 放行已注册工具，但仍受服务端安全规则与高风险操作确认约束。
- **生成文本先审阅**：章节草稿、方向、审阅报告与候选修改先留在对话或候选中；作者明确授权写入后，才进入正文或正典。
- **正典变更有记录**：结构化故事数据的写入生成 Story Commit，可回看差异、来源与历史；删除、字段定义等高风险操作保留独立确认。
- **不静默改稿**：Agent 不会在后台悄悄修改 Markdown 正文、正典、项目设置或历史；保存冲突、连接中断与未知结果都会显式呈现，不伪装成成功。
- **证据可追溯**：章节审阅、故事线证据与资料引用标明来源与新鲜度；来源已变化时不会拿旧证据跳转到已改动的正文。

## 工作方式

一个前端、一个后端、一个 vault：

```mermaid
flowchart LR
    subgraph Client[浏览器 / 桌面壳]
        UI[React + Vite 工作区]
    end

    subgraph Engine[本机引擎]
        API[FastAPI / backend.main:app]
        AGENT[Agent 运行时]
        RAG[检索与索引]
        PLUGIN[插件子进程]
    end

    subgraph Vault[项目 vault]
        MD[Markdown 文稿]
        STORY[(story.sqlite3)]
        AG[agent.sqlite3]
        KNOW[(knowledge.sqlite3)]
        AUTH[(auth.sqlite3)]
        DEL[deliveries/]
        BAK[backups/]
    end

    UI -->|同源 HTTP / SSE| API
    API --> AGENT
    API --> RAG
    API --> PLUGIN
    API --> MD
    API --> STORY
    API --> AG
    API --> KNOW
    API --> AUTH
    API --> DEL
    API --> BAK
```

- **前端**：React 19 + Vite + TypeScript，构建产物由 FastAPI 同源提供；浏览器版、Docker 版与桌面版共用同一份 API 契约。
- **后端**：FastAPI + SQLite，单一 `backend.main:app` 入口；Agent 循环、消息、流、队列与取消由独立的 MIT 项目 [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) 承担，本仓库通过 `vendor/harness/` 固定发行物接入。
- **数据**：项目数据按 `project_id` 隔离；Provider 密钥保存在用户配置目录，不进入项目数据库、项目备份或导出。
- **桌面**：Electron 只负责工作区选择、sidecar 生命周期与窗口；不复制第二套前端或后端。

## 自研 Agent Harness

Agent 运行时不是藏在 `backend/` 里的黑盒，而是独立的 MIT 项目 [Yanxu Harness](https://github.com/SZWzz/yanxu-harness)（`yanxu-harness`）。它面向“把 Agent 嵌进已有 Python 应用”的场景，核心能力包括：

- **持久执行与恢复**：显式执行状态机、单一 Runner、版本化快照与提交边界；工具调用逐个结算，结果未知时等待证据而不是假装成功。
- **工具审批与操作证据**：审批绑定参数、目标版本、策略与时限；跨进程暂停/恢复；模型输出与技能文本不能授予权限。
- **受管上下文**：完整对话与模型请求视图分离，按依赖选择历史、预算与输出引用，支持有界摘要。
- **技能、计划与任务**：按需加载技能；已批准的计划/DAG；持久任务编排、父子任务、共享预算与步骤上下文。
- **可选 MCP 与扩展包**：stdio / Streamable HTTP MCP 客户端；显式绑定的工具/技能/MCP 扩展包；只读诊断与离线任务评测。
- **基础包零第三方运行时依赖**：Python 3.10+，本仓库钉定 `0.8.0a1` alpha；可选适配器按需安装。

本仓库通过 `vendor/harness/` 固定发行物接入（`pyproject.toml` 钉 `yanxu-harness==0.8.0a1`），`packages/agent-harness/` 保留对应参考源码与 MIT 许可。宿主（砚叙故事台）负责身份、权限、业务数据、审批与 Story Commit 边界；Harness 负责循环、消息、流、队列、取消与恢复。使用说明见 [Agent 与授权](docs/guide/README.md#agent-与授权)；开发边界见 [Agent Core 行为合同](docs/architecture/agent-core-contract.md)。

> 想单独使用或嵌入自己的 Python 应用：<https://github.com/SZWzz/yanxu-harness>

## 插件与扩展能力

插件不是“改几个设置”，而是把工作台的能力开放给外部扩展：签名 `.yxplugin` 包在独立子进程沙箱中运行，按清单授权，可以扩展 Agent 工具、页面、设置、输入框读数、结构化故事读取 / 提案与 Provider 凭据读取。

### 可以扩展什么

| 扩展点 | 能做什么 | 权限 / 边界 |
| --- | --- | --- |
| Agent 工具 | 向 Agent 注册只读工具；走现有工具网关、审批、审计、结果上限与超时 | `agent:tools`；第一版只接受 `access: read` / `risk: low` |
| 页面 | 声明式页面（`markdown` / `list` / `dashboard`）或 sandbox iframe 页面 | `ui:pages`；iframe 无 `allow-same-origin`，不能读主应用 DOM / cookie / storage |
| 设置 | JSON Schema 设置表单，保存在插件私有目录；设置变更会重启插件进程 | `ui:pages`；宿主按 schema 校验 |
| 宿主插槽 | `composer.dock` 输入框下方只读读数；`settings.section` 设置页区块 | `ui:pages`；封闭白名单，只接受相对路由 |
| 结构化故事 | 只读读取人物、章节、关系等；提交待审阅提案，不能 commit | `story:read` / `story:propose`；提案走 Story ChangeSet，作者采用后才写入 |
| Provider 凭据 | 读取白名单内模型供应商（目前 `command-code`）的 API Key | `provider:read`；安装时明确标注，密钥只经 stdio RPC 返回，不进 HTTP / 日志 |
| 笔记 Hook / 路由 | 笔记生命周期 Hook、插件路由 `/api/plugins/<id>/…`、私有存储、网络、日志 | `notes:read` / `notes:write` / `network` / `storage` / `log` |

### 安全与边界

- 只接受签名 `.yxplugin` 包；首次安装显示发布者与公钥指纹，指纹变化拒绝安装。
- 未知权限拒绝安装；没有 `notes:read` 收不到正文，没有 `notes:write` 改不动正文。
- 插件不能直接改 SQLite / 正典或绕过 Story Commit；写入只能走 staged / commit 边界。
- 插件在独立子进程沙箱中运行；macOS 使用 `sandbox-exec`，Linux 使用 `bwrap`；Windows AppContainer 适配尚未完成，当前 Windows 上插件拒绝运行。
- 插件市场默认未配置；**设置 → 插件** 可手动安装 `.yxplugin`。市场安装与手动安装共用验签、信任与权限流程。
- 参考实现与签名包在 `plugins/contrib/`；插件文档见 [docs/PLUGINS.md](docs/PLUGINS.md)，使用指南见 [插件与技能](docs/guide/plugins.md)。

> 只安装你信任的发布者。插件运行在子进程里，但仍是一个真实的程序。

### Agent 技能

**设置 → Agent 技能** 可安装 ZIP 技能包、查看项目 / 内置技能、阅读 `SKILL.md`，并通过预览 → 确认创建、修改或卸载项目级技能。列表是全宽两列卡片网格，点击卡片进入详情；详情展示 `SKILL.md`、技能信息与路由提示。项目技能卡片可卸载，卸载前在卡片内确认，卸载后移入 `.storyide/trash/skills/` 回收站。安装时先上传 `SKILL.md` 位于根目录或单层目录的 `.zip`，确认分类与 use/avoid 提示后才会复制到 `.storyide/skills/<name>/`；同名技能已存在时拒绝。内置技能只读；项目级同名技能可以覆盖内置技能。技能文本不能授予工具权限，也不能绕过当前授权模式。

## 快速开始

### 环境要求

| 项目 | 要求 |
| --- | --- |
| Python | 3.11+（开发环境使用 3.12） |
| Node.js | 22+（前端与桌面构建） |
| 数据库 | 本地 SQLite，无需单独安装 |
| 模型 | 可选；不配置模型也可以编辑、整理资料和交付，Agent 生成需要可用模型 |

### 源码运行

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>（与 `config.yaml` 的 `server.port` 一致）。默认配置本地优先、免登录：`identity.url` 与 `marketplace.url` 为空，`authentication.enabled` 为 `false`，新 checkout 直接进入本地写作。

> 也可以运行 `run.py` 启动应用并准备离线 vendor 资源；分享页与打印预览的离线库可用 `python scripts/vendor_assets.py` 生成。

### Docker Compose

```bash
docker compose up --build
```

Docker Compose 把宿主机 `${STORYIDE_PORT:-8765}` 映射到容器内 `8000`；这是 Compose 的发布端口，不同于 `python -m backend.cli`/`uvicorn` 直接启动时 `config.yaml` 的默认 `8000`。默认访问地址与容器映射如下：`127.0.0.1:${STORYIDE_PORT:-8765}`，vault 挂载到 `/data`。对外暴露前请显式配置认证、CORS 与反向代理；默认绑定回环地址。

### 本地生成模型（OpenAI 兼容）

在 **设置 → 模型与连接** 选择 **本地模型（OpenAI 兼容）**（`local-openai`），把 Agent 指向本机生成服务。预设默认：

- 地址：`http://127.0.0.1:11434/v1`（Ollama 的 OpenAI 兼容端点；LM Studio、`llama.cpp` 等可改地址）
- 模型：`qwen2.5:14b`
- API Key：不需要

先启动本机服务，再在设置里测试连接；服务未启动时连接测试会给出明确失败。该预设与内置检索模型（embedding / reranker）分开，后者使用自己的本地运行时。

### 可选检索加速

基础安装即可检索：索引使用普通 SQLite 表与内置 Python 回退。要让检索使用可选的 `sqlite-vec` 距离函数，在同一解释器安装 extra：

```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

没有该 extra，或设置 `STORYIDE_RAG_BACKEND=python` 时，同一批普通表由 Python 回退打分；设置页会显示基础模式与原因，不会声称已启用原生加速。`sqlite-vec` 固定为 `0.1.9`。

### 桌面构建与打包

桌面壳运行同一工作区与同一 `backend.main:app`，增加工作区选择、Python sidecar 生命周期与安装器。Electron 依赖在 `desktop/`，不进入 `frontend/package.json`。

- `0.6.3` 正式版的桌面安装包发布在 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3)，当前为未签名 / ad-hoc 签名构建。
- 首次启动会先要求确认一个全局工作区根目录（默认 `~/Documents/Yanxu Story`），确认前不创建目录、不启动后端；取消则停留在启动页，不回退到 `./data`。选择已有 `.storyide` 的文件夹会按原样打开；之后换位置只切换工作区，不搬迁、不复制、不删除旧数据。
- 跨平台构建矩阵在 [.github/workflows/desktop-installers.yml](.github/workflows/desktop-installers.yml)（`workflow_dispatch` 手动触发，支持 `artifact` 与草稿预发布 `draft_release` 两种上传模式）：macOS `arm64` / `x64`（`.dmg` + `.zip`）、Windows `x64`（NSIS 向导式安装包 + `.zip`）、Linux `x64`（便携 `.zip`）。

```bash
npm --prefix desktop install
npm --prefix desktop test          # shell 单测 + sidecar 生命周期 + 打包契约
npm --prefix desktop start         # 开发模式（使用 .venv/bin/python）

python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py
npm --prefix desktop run make      # macOS .dmg/.zip；Windows NSIS Yanxu-Story-<version>-win32-<arch>-Setup.exe
```

默认产物未带正式签名（macOS 使用 `ad-hoc` 签名保证 bundle 自洽，Gatekeeper 与 Windows SmartScreen 会提示）。macOS 如需正式签名与公证，可注入 `MAC_CODESIGN_IDENTITY` 及完整公证凭据（`APPLE_API_KEY` + `APPLE_API_KEY_ID`、Apple ID 或 `APPLE_KEYCHAIN_PROFILE`），打包脚本会自动切换为 `@electron/osx-sign` 由内向外签名（无 `--deep`）与 `@electron/notarize`。使用说明见 [桌面端](docs/guide/desktop.md)；历史记录与未验证项见 [桌面进度](docs/implementation/electron-desktop-progress.md)。

## 功能预览

以下截图来自仓库内的界面验证记录，使用合成示例数据；界面与当前发布版可能略有差异。

| 首页与创作入口 | 文稿编辑 |
| --- | --- |
| ![首页：创作入口与章节活动](docs/images/readme/home-light.png) | ![文稿：Markdown 编辑与章节标签](docs/images/readme/manuscript-light.png) |
| 从创作目标开始，或直接打开文稿、资料、图谱、蓝图与交付。 | Markdown 文稿编辑、预览、保存与章节切换。 |

| 故事资料 | 图谱 |
| --- | --- |
| ![故事资料：人物、地点、组织与物件](docs/images/readme/materials-dark.png) | ![图谱：资料与章节关系](docs/images/readme/graph-dark.png) |
| 人物、地点、组织、物件等资料与原文证据。 | 资料、章节与关系在同一张图中查看。 |

| 蓝图 | 交付 |
| --- | --- |
| ![蓝图：全书与章节规划](docs/images/readme/blueprint-light.png) | ![交付：预检与交付历史](docs/images/readme/delivery-light.png) |
| 全书/章节蓝图、版本、提案与采用。 | 交付前预检、问题定位与历史记录。 |

## 数据与隐私

- **本地优先**：默认只绑定 `127.0.0.1`，不需要账号服务；`identity.url`、`marketplace.url` 为空，`authentication.enabled: false`。账号登录、本地密码、可信代理与插件市场都是显式开启的部署选项。
- **vault 结构**：项目数据位于 `<vault>/.storyide/`，包括 `story.sqlite3`、`agent.sqlite3`、`knowledge.sqlite3`、`auth.sqlite3`、`deliveries/` 与 `backups/`；Markdown 文稿保留在 vault 中，可直接阅读与备份。
- **密钥不落项目库**：Provider 密钥保存在用户配置目录，不写入项目数据库、项目备份、Story Commit 或导出；身份模式的 refresh token 也保存在 vault 之外的用户配置目录。
- **无遥测**：仓库当前没有接入 telemetry、analytics、Sentry、PostHog 或 Mixpanel 等上报；只有在你配置并调用外部 Provider、远程检索 API、账号服务、带网络权限的插件或 MCP 服务时，数据才会离开本机。
- **备份与升级**：`yanxu-story diagnose` / `preflight` / `upgrade` 可检查并生成新 vault 与预升级 SQLite 快照；`restore` 从项目 ZIP 恢复到新目录。升级不会替换源 vault，操作前请保留原 vault 作为整体回退副本。
- **对外暴露**：LAN 或托管部署需显式设置 `STORYIDE_HOST`、启用认证、提供 `AUTHENTICATION_SECRET_KEY` 与密码/API Key，并替换默认 `server.allowed_origins`；认证开启时还会强制 Cookie `Secure`、登录限流、CSRF 与关闭详细健康/OpenAPI 暴露。

## 文档导航

完整文档索引见 [docs/README.md](docs/README.md)。

### 使用指南

| 你想了解什么 | 从这里开始 |
| --- | --- |
| 功能怎么用、界面在哪里 | [使用指南](docs/guide/README.md) |
| 安装与启动 | [安装与启动](docs/guide/installation.md) |
| 常见问题 | [常见问题](docs/guide/faq.md) |
| 故障排查 | [故障排查](docs/guide/troubleshooting.md) |
| 许可与第三方组件 | [LICENSE](LICENSE) · [第三方许可索引](docs/licenses/README.md) · [Harness 第三方 notices](vendor/harness/THIRD_PARTY_NOTICES.md) |

### 开发与实现

| 你想了解什么 | 从这里开始 |
| --- | --- |
| 产品定位、用户与设计原则 | [PRODUCT.md](PRODUCT.md) · [项目规划](docs/PROJECT_PLAN.md) · [后续待办](docs/FUTURE_WORK.md) |
| 开发事实、决策与未闭合问题 | [开发档案](docs/DEVELOPMENT.md) · [AGENTS.md](AGENTS.md) · [计划索引](docs/superpowers/plans/README.md) |
| 当前实现进度与验证记录 | [重建进度](docs/implementation/rebuild-progress.md) · [项目评分](docs/implementation/reviews/2026-12-02-project-scorecard.md) |
| Agent 行为合同与架构决策 | [Agent Core 合同](docs/architecture/agent-core-contract.md) · [插件 ADR](docs/architecture/adr-plugin-packages-and-sandbox.md) · [Electron ADR](docs/architecture/adr-0.6.0-electron-desktop-shell.md) |
| Agent 运行时（Harness） | [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) · [Agent Core 合同](docs/architecture/agent-core-contract.md) · [Harness 第三方 notices](vendor/harness/THIRD_PARTY_NOTICES.md) |
| 插件与技能实现 | [插件文档](docs/PLUGINS.md) · [插件系统交接](docs/implementation/plugin-system-handoff-2026-12-14.md) · [Agent 技能](docs/agent-skills.md) |
| 桌面实现与打包 | [桌面进度](docs/implementation/electron-desktop-progress.md) · [三端打包记录](docs/implementation/desktop-alpha-2026-11-04.md) |
| 检索实现与研究 | [本地高级检索模型](docs/implementation/local-rag-models.md) · [向量检索研究](docs/implementation/2026-10-04-vector-retrieval-research.md) · [sqlite-vec 评估](docs/implementation/2026-10-04-sqlite-vec-benefit-evaluation.md) |
| 资料、蓝图与作者工作流验收 | [资料库验收](docs/implementation/author-materials-acceptance.md) · [蓝图验收](docs/implementation/blueprint-acceptance.md) · [作者工作流验收](docs/implementation/agent-author-workflow-acceptance.md) |
| 品牌与界面资产 | [品牌指南](docs/brand-guidelines.md) · [关于页记录](docs/implementation/about-settings-2026-10-20.md) |

## 开发与测试

```bash
# Python 聚焦套件
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py

# Python 全量
.venv/bin/python -m pytest -q

# 真实 vault 守卫（可选；运行中的服务可能触发，按需使用）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard

# 前端
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
npm --prefix frontend run test:browser   # 需先 build

# 文档锚点
.venv/bin/python scripts/docs_anchor_check.py

# 桌面
npm --prefix desktop test
```

更多命令、环境变量与已知限制见 [AGENTS.md](AGENTS.md) 与 [开发档案](docs/DEVELOPMENT.md)。测试与验证记录以仓库内实际命令结果为准；真实 Provider 调用需要作者授权，不在默认测试范围内。

## 相关项目

- [Yanxu Harness](https://github.com/SZWzz/yanxu-harness)：本项目使用的独立 MIT Agent 运行时；可单独嵌入其他 Python 应用，提供持久执行、工具审批、操作证据恢复、上下文预算、技能、MCP、目标与扩展包。

## 参与项目

欢迎通过 [Issues](https://github.com/SZWzz/yanxu-story/issues) 反馈问题，或提交 Pull Request。反馈时请附上版本、运行方式（源码 / Docker / 桌面）、操作步骤、预期与实际结果，以及可公开的日志；不要粘贴 Provider 密钥、真实 vault 内容或未公开作品正文。

- 贡献流程与本地检查：[CONTRIBUTING.md](CONTRIBUTING.md)
- 安全漏洞与私密报告：[SECURITY.md](SECURITY.md)
- 社区行为准则：[CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)
- 提交前请确认没有把密钥、真实 vault、生成产物或未授权素材带入仓库。

## 许可证

砚叙故事台以 **GNU Affero General Public License, version 3 or (at your option) any later version**（`AGPL-3.0-or-later`）发布。完整许可文本见 [LICENSE](LICENSE)。如果你修改了软件并通过网络让用户与其交互，AGPL 第 13 条要求你向他们提供对应源码；项目源码发布在 <https://github.com/SZWzz/yanxu-story>。

第三方组件保留各自许可，见 [docs/licenses/](docs/licenses/) 与 [vendor/harness/THIRD_PARTY_NOTICES.md](vendor/harness/THIRD_PARTY_NOTICES.md)。Agent 运行时由独立的 MIT 项目 [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) 提供；`packages/agent-harness/` 与 `vendor/harness/` 保留 MIT 许可与 notices，不因本仓库的 AGPL 许可而改变。

## 已知限制

- 当前是 pre-1.0 版本（`0.6.4a1`），接口、数据形状与界面仍可能变化；升级前请备份 vault。
- 桌面安装包未做正式代码签名与公证（macOS 为 ad-hoc 签名，尚未接入正式证书）；macOS / Windows 会提示未验证开发者。请从 GitHub Releases 下载并核对 SHA-256。
- Windows 下插件子进程 AppContainer 沙箱尚未完成，目前 Windows 上插件拒绝运行。
- Linux 当前仅提供便携 `.zip` 发行格式（尚未提供 `.deb` / AppImage）。
- Agent 生成质量取决于所配置的模型与服务；未配置模型时仍可编辑、整理资料与交付，但不会产生模型生成内容。
- 本地运行时按单 Uvicorn worker 设计；队列上限为全局 200、每项目 50、每 Agent 会话 32，执行 payload 上限 512 KiB；满队列返回 `429 capacity_exceeded`，过大 payload 返回 `413 payload_too_large`。
- 账号服务、插件市场、认证与远程检索均为可选部署项；默认配置不启用它们。

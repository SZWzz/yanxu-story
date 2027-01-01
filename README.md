<p align="center">
  <img src="./frontend/public/logo.svg" alt="砚叙故事台 · Yanxu Story" width="96" />
</p>

<h1 align="center">砚叙故事台 · Yanxu Story</h1>
<p align="center"><strong>写长篇、理设定、查前文，稿子保存在自己的电脑上。</strong></p>
<p align="center"><sub>A writing workspace for long-form fiction.</sub></p>

<p align="center">简体中文 | <a href="README.en.md">English</a></p>

<p align="center">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-AGPL--3.0--or--later-17556b?style=flat-square" alt="AGPL-3.0-or-later" /></a>
  <a href="docs/guide/plugins.md"><img src="https://img.shields.io/badge/Plugins-.yxplugin-0EA5E9?style=flat-square" alt="Plugins" /></a>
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

第十七章写到追兵封城，你忽然想起一件事。小禾在第三章退掉的那张船票，到底有没有留下她的真名？

在**砚叙故事台**，你可以搜到那段原文，沿着人物关系和故事线查出谁看过退票簿，再回到这一章接着写。想试试另一种走向，就把场景排成两条路线，比较之后再动笔。

**写作、整理设定和导出成稿都可以离线完成。** 不需要注册账号。章节以普通 Markdown 文件保存在本机。想听听第二种意见时，再连接 AI 助手，请它找前文、试写或审稿。

[下载正式版 0.6.4](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.4) · [升级前备份](docs/guide/backup-upgrade.md) · [第一次写作](docs/guide/README.md) · [导入已有稿件](docs/guide/manuscripts.md)

**0.6.4 亮点**　[跟着示例写完一章 →](docs/guide/chapter-workflow.md)

- **从想法到初稿**　在对话里选一句话[带到蓝图](docs/guide/blueprints.md)，到[剧情图](docs/guide/chapter-plot.md)试几种走向。选定路线后请助手起草，在右栏逐段对照，由你决定哪些文字写入正文。
- **从读者视角检查悬念**　选最近 1–5 章做盲读，看看哪里让人困惑。审稿只依据正文。你也可以在对话里请[读者体验专家](docs/guide/agent.md)评价读到本章时的感受。
- **保留原稿试改**　把[项目备份恢复为新副本](docs/guide/backup-upgrade.md)，换个结局试试。原项目和交付文件都会保留。

## 功能预览

> 下图使用示例作品。不同版本的按钮和位置可能略有变化。

| 首页与创作入口 | 专注的文稿写作 |
| --- | --- |
| ![首页的创作入口与章节活动](docs/images/readme/home-light.png) | ![文稿编辑与章节标签](docs/images/readme/manuscript-light.png) |
| 看看上次写到哪一章，打开文稿继续写。 | 切换章节、分屏预览，查看保存状态。 |

| 故事资料库 | 关系图谱 |
| --- | --- |
| ![人物、地点、组织与物件](docs/images/readme/materials-dark.png) | ![资料与章节关系](docs/images/readme/graph-dark.png) |
| 把设定和原文放在一起，随时核对出处。 | 沿人物关系找到相关章节。 |

| 全书与章节蓝图 | 导出与交付 |
| --- | --- |
| ![全书与章节规划](docs/images/readme/blueprint-light.png) | ![导出前检查与交付历史](docs/images/readme/delivery-light.png) |
| 比较几种章纲，选好走向再写。 | 核对章序和完成情况，下载这一次或之前的成稿。 |

| 剧情图里的不同走向 | 右栏的正文对照 |
| --- | --- |
| ![从同一场戏出发，对比主线和两种备选走向](docs/images/creative-planning/plot-alternatives-1440.png) | ![对照原句和助手建议的改写](docs/images/creative-planning/draft-review.png) |
| 把信压在碗底，还是只替她添饭？看看两种写法如何接回下一场。 | 看清哪一句被删掉、换成了什么，再决定是否采用。 |

## 能做什么

| 写作场景 | 砚叙故事台怎么帮你 | 详细指南 |
| --- | --- | --- |
| **把已有稿件接着写** | 导入 `.txt`、`.md` 或 `.docx`，按标题拆章。打开多个章节对照，查看字数和修订记录。 | [文稿与章节](docs/guide/manuscripts.md) |
| **核对谁知道了秘密** | 分开记录发生过的事、人物的认知和读者看到的原文。按人物关系、事件和伏笔找回出处。 | [故事资料](docs/guide/story-materials.md) |
| **理顺全书和章纲** | 比较大纲版本，用分支推演尝试不同发展。写完再做章末回顾，看看下一章能否接得上。 | [蓝图与规划](docs/guide/blueprints.md) |
| **先看剧情再动笔** | 在画布增删场景、调整路线、锁定细节或请助手重想其中几场。确认路线后起草，读完再决定是否应用。 | [剧情图](docs/guide/chapter-plot.md) |
| **请 AI 读稿** | 请主执笔按需邀请专家，或自己点名。让一位核对前文，另一位检查人物口吻。在对话里点开各自的任务，查看答复和来源，再分别追问。 | [本轮协作](docs/guide/agent.md#本轮协作) · [授权](docs/guide/agent.md) |
| **想不起原句时找前文** | 按人名、原词、相近意思和故事关系查找。默认在本机搜索。 | [检索与本地模型](docs/guide/retrieval.md) |
| **把审稿习惯留给下一章** | 把常用要求存成写作技能，按题材安装资料包或工具。 | [插件与技能](docs/guide/plugins.md) |
| **寄给编辑或试读者** | 导出几章或整本书。可选 Markdown、HTML、TXT、EPUB 和 DOCX，并保留历次导出记录。 | [导出与交付](docs/guide/delivery.md) |
| **换一台电脑写作** | 下载适合 macOS、Windows 或 Linux 的版本，选择存放作品的文件夹。 | [桌面端指南](docs/guide/desktop.md) |
| **找回旧稿** | 下载单本书的 ZIP 备份，以后可以恢复成新项目，保留当前稿件。 | [备份、升级与恢复](docs/guide/backup-upgrade.md) |

## 作者始终掌控

在输入框旁点 **授权**，决定这次对话能改什么。每本书可以单独设置默认智能体和授权方式。

- **请求批准**适合逐项审阅。助手可以先查资料，保存修改前会问你。
- **帮我批准**是新任务的默认选项。你要求的普通资料修改可以直接保存。改正文、删除资料或执行命令等操作仍会先请你确认。
- **完全访问权限**允许助手直接使用可用工具，可能无需逐次确认就改稿或删除内容。建议先备份，并只在信任这项任务时使用。

只想听意见时，把这条消息设为 **只读**。想留一份改写供比较时，选 **只给候选**。助手按剧情图起草时，确认路线和应用正文分两步。遇到断线或结果不明，请先检查最新稿件和修改记录，再决定是否重试。

## 快速开始

**从旧版升级前**，请退出应用并[备份整个工作区](docs/guide/backup-upgrade.md)。本版会升级故事数据库，回退时需要升级前的副本。[查看更新记录](CHANGELOG.md)

1. 打开 [0.6.4 下载页](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.4)。Windows x64 用 `Yanxu-Story-0.6.4-win32-x64-Setup.exe`，Mac 选择适合 Apple 芯片（arm64）或 Intel（x64）的 `.dmg`，Linux x64 用便携 ZIP。
2. 用发布页对应平台的 `artifact-manifest-*.json` 核对文件名和 SHA-256。Windows 和 Linux 包未签名，macOS 包仅作临时签名，未经 Apple 公证。若系统提示风险，请先核实下载来源并查看[桌面端指南](docs/guide/desktop.md)。
3. 打开应用，选择存放作品的文件夹。已有工作区时，选择原来的文件夹即可。新建项目后，在 **文稿** 目录上方点 **＋**，新建或导入文稿。
4. 写好第一段，等保存完成。到 **设置 → 项目与工作区** 点 **立即备份当前项目**，再下载一份 ZIP 到其他位置。
5. 需要 AI 时，在 **设置 → 模型服务** 连接自己的云端服务，或先启动 Ollama、LM Studio 等本机模型服务，再选 **本地模型（OpenAI 兼容）** 并测试连接。

想用浏览器写作，可按[安装与启动](docs/guide/installation.md)从源码或 Docker 运行。源码版默认地址为 <http://127.0.0.1:8000/>，Docker Compose 默认使用 `http://127.0.0.1:8765/`。

## 数据与隐私

- 正文以 Markdown 纯文本保存在工作区，其他编辑器也能直接阅读。项目 ZIP 恢复到新项目时会带回文稿、故事资料和交付文件，不含旧对话和授权记录。要保留对话和群聊，请退出应用后复制整个工作区，包括隐藏的 `.storyide` 文件夹。
- 默认在本机使用，无需账号，不收集使用统计。桌面版可在启动时联网查询新版本。使用云端模型、远程检索、网页搜索、外部工具或联网插件时，相关内容可能发给相应服务。请先核对发送的材料和权限。
- 模型密钥和登录凭据单独保存在电脑上，不随项目备份或成稿导出。备份仍可能包含未公开的稿件和笔记，请妥善保管。
- 在其他设备上访问之前，请先设置登录验证、允许访问的地址和 HTTPS。详见[跨设备访问](docs/guide/troubleshooting.md#其他设备无法登录)。

## 插件与扩展能力

**保存常用写法**　打开 **设置 → 技能库**，新建自己的写作或审稿要求，或安装包含 `SKILL.md` 的 ZIP 技能包。确认前可以先读预览。内置技能只读，你可以编辑和卸载自己安装的技能。技能说明不能替你放宽对助手的授权。

**增加工具和页面**　在 **设置 → 插件** 安装签名的 `.yxplugin` 文件。每次安装或更新前，请核对发布者、公钥指纹和申请的权限。Windows 在 AppContainer 中运行 Python 插件，无法直接安装单独的 `.py` 脚本。系统无法提供隔离时仍可使用纯内容包。详见[插件与技能](docs/guide/plugins.md)和[插件索引](https://github.com/SZWzz/yanxu-story-plugins)。

<details>
<summary>安装时的权限分别允许插件做什么？</summary>

| 权限 | 实际影响 |
| --- | --- |
| `notes:read` / `notes:write` | 读取或修改文稿。修改还需同时拥有读取权限。 |
| `story:read` / `story:propose` | 查看故事资料，或提交等你采用的修改建议。 |
| `provider:read` | 读取指定模型服务的完整 API 密钥，请谨慎授权。 |
| `network` / `storage` / `log` | 联网、在本机单独保存数据或记录运行情况。 |
| `agent:tools` / `ui:pages` | 为助手添加只读工具，或在工作区添加页面和设置项。 |

</details>

## 文档导航

[写作指南](docs/guide/README.md) · [常见问题](docs/guide/faq.md) · [故障排查](docs/guide/troubleshooting.md) · [全部文档](docs/README.md)

<details>
<summary>源码、贡献指南和开发资料</summary>

| 你想了解什么 | 直达入口 |
| --- | --- |
| 产品理念与路线图 | [PRODUCT.md](PRODUCT.md) · [项目规划](docs/PROJECT_PLAN.md) · [后续待办](docs/FUTURE_WORK.md) |
| 开发档案与协作约定 | [开发档案](docs/DEVELOPMENT.md) · [AGENTS.md](AGENTS.md) · [计划索引](docs/superpowers/plans/README.md) |
| 架构与核心合同 | [Agent Core 合同](docs/architecture/agent-core-contract.md) · [插件 ADR](docs/architecture/adr-plugin-packages-and-sandbox.md) · [Electron ADR](docs/architecture/adr-0.6.0-electron-desktop-shell.md) |
| 插件、技能与桌面打包 | [插件开发文档](docs/PLUGINS.md) · [Agent 技能说明](docs/agent-skills.md) · [桌面端打包进度](docs/implementation/electron-desktop-progress.md) |
| 实现记录与检索研究 | [重建进度](docs/implementation/rebuild-progress.md) · [本地高级检索模型](docs/implementation/local-rag-models.md) |

- [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) 是驱动 AI 助手的独立开源项目。
- 需要自行运行、测试或打包时，请看[安装说明](docs/guide/installation.md)、[贡献指南](CONTRIBUTING.md)和[项目命令](AGENTS.md)。

</details>

## 参与项目

欢迎[反馈问题或提建议](https://github.com/SZWzz/yanxu-story/issues)。请附上版本号、使用方式和遇到问题前的操作步骤。**请勿在截图或报告中公开密钥和未发表的稿件。**

[参与开发](CONTRIBUTING.md) · [私下反馈安全问题](SECURITY.md) · [社区行为准则](CODE_OF_CONDUCT.md)

## 许可证

砚叙故事台采用 **AGPL-3.0-or-later** 开源许可，详见 [LICENSE](LICENSE)。[第三方组件](docs/licenses/README.md)保留各自许可。[Yanxu Harness](https://github.com/SZWzz/yanxu-harness)（`packages/agent-harness/` 与 `vendor/harness/`）采用独立的 **MIT** 许可，另见[第三方许可声明](vendor/harness/THIRD_PARTY_NOTICES.md)。

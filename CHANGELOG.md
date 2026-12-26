# 更新记录

本文件记录用户可见的变化。版本号来自根目录 `VERSION`；标题中的状态与日期为发布记录，尚未发布的功能条目可能继续调整。

## 0.6.4a1（开发中，未发布）

### 新增

- 版本号单一事实源脚本 `scripts/bump_version.py`（`--check` / `--set`）与 `tests/test_version_ssot.py`；桌面构建工作流改为动态读取 `VERSION`；常规 CI `.github/workflows/quality.yml` 补跑 `desktop` 单测。
- 前端模块体积守卫 `frontend/src/design/module-size-guard.test.ts` 补齐 11 个千行级生产模块上限（实测 +20 行）。
- 桌面三平台内置 `llama-server`（锁定 `ggml-org/llama.cpp` `b12977` 与 SHA-256，MIT 许可随包分发）：新增 `desktop/scripts/llama_server_lock.json`、`desktop/scripts/prepare-llama-server.py`、`docs/licenses/llama-cpp-MIT.txt`；接入 `desktop/forge.config.js`、`desktop/src/paths.js`、`desktop/src/sidecar.js`、`desktop/src/macos-signing.js`、`.github/workflows/desktop-installers.yml` 与 `desktop/scripts/smoke-sidecar.py --require-llama`。
- 本地检索模型运行时加固（`backend/local_rag_models.py`）：动态空闲 loopback 端口（消除 8080/8000 硬编码冲突）、Windows `CREATE_NO_WINDOW`、空闲自动卸载（`STORYIDE_LLAMA_IDLE_TIMEOUT_SECONDS`）、HTTPS 镜像源配置（`STORYIDE_HF_ENDPOINT`）与本地 `.gguf` 文件严格 SHA-256 校验导入接口（`POST /api/story/local-rag-models/{kind}/import`）及设置页入口。
- 真实章节摘要闭环：`contract.summary` 规范化与 500 字上限校验、只读 AI 摘要草案提案接口 `POST /api/story/chapters/{chapter_id}/summary/propose`（共享标准库调用器 `backend/story_model_call.py`）、长篇上下文摘要窗口从 8 提升至 12 并标明 `summary_source`（`author_confirmed` / `auto_excerpt`）、独立组件 `ChapterSummaryCard`（接入蓝图与文稿写作面）。
- 分支沙箱（What-If）接入真实模型推演：`POST /api/story/blueprints/chapters/{chapter_id}/branch-sandbox` 支持 `mode: "auto" | "model" | "template"`，复用确定性一致性校验 `_evaluate_scenario_consistency`，并在前端显式展示来源徽标与回退原因。
- 出版级 EPUB 3 / DOCX 导出：支持 `author`、`description`、`language` 与安全校验封面图 `cover_path`（限定项目相对路径、禁符号链接、≤5 MiB、魔数校验 PNG/JPEG/WebP）；EPUB 补齐 `dcterms:modified`、`OEBPS/style.css` 与封面页；DOCX 补齐 `docProps/core.xml`、扉页分页与可选内嵌封面图；交付面板新增可折叠「出版信息与封面（EPUB / DOCX）」区域。
- 零证书桌面更新闭环（`desktop/src/updater.js` + `frontend/src/features/settings/AboutPanel.tsx` + `DesktopUpdateBanner.tsx`）：支持 `auto` / `stable` / `prerelease` 双通道检查（兼容 PEP 440 与 npm SemVer 等价比较）、启动静默检查开关、GitHub 白名单域名 HTTPS 下载与强制 SHA-256 校验、Windows 先停引擎再拉起 NSIS 安装包、macOS 打开 DMG 与 Linux 定位压缩包。

### 变更

- `README.md`、`README.en.md`、`docs/guide/desktop.md` 与 `docs/guide/retrieval.md` 同步更新至 `0.6.4a1` 与内置 `llama-server` / 本地 GGUF 导入说明。

### 修复

- 修复写作面中无初始契约章节首次保存摘要时，因容器条件切换导致抽屉重建关闭并丢失「已保存章节摘要。」提示的问题（改为单一持久 `<details>` 容器）。

### 已知限制

- 本轮仅在 macOS arm64 完成真实 `llama-server b12977` 下载、冻结 sidecar 构建与 `--require-llama` 冒烟；Windows/Linux 原生安装包冒烟需在对应平台 CI runner 验证。
- 内置 `llama-server` 托管本地对话大模型（Phase 1B）与 Windows 插件 AppContainer helper 不在本轮范围。
- 本轮未调用任何外部付费 API；所有模型链路均通过本机 loopback stub（`tests/stub_openai_server.py`）与单测验证。

## 0.6.3（正式版，2026-12-26）

本版本汇总 0.6.3a2 预发布（2026-12-26）的全部内容，是首个公开正式版本。桌面安装包请从 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3) 下载；预发布 a2 仅用于发布前验证。

### 新增

- 新增本地生成模型预设「本地模型（OpenAI 兼容）」（`local-openai`），默认 `http://127.0.0.1:11434/v1` / `qwen2.5:14b`，允许空 API Key；设置页提示需先启动本机 OpenAI 兼容服务。
- 新增本地优先默认配置：`identity.url`、`marketplace.url` 与 `marketplace.catalog_public_key` 为空，保留 `authentication.enabled: false`、`licensing.enforce: false`；新 checkout 无需账号服务即可进入本地写作。
- 新增签名 `.yxplugin` 插件平台：独立子进程沙箱、权限清单、发布者指纹信任、设置页安装/升级/卸载与插件私有存储；默认插件市场未配置，可手动安装。
- 新增项目级技能目录与内置写作技能 `humanized-chinese-prose`；技能可被项目级同名技能覆盖。
- 新增 **设置 → Agent 技能** 管理页：查看项目 / 内置技能、阅读 `SKILL.md`，并通过预览 → 确认创建、修改或删除项目级技能；内置技能只读，项目级同名技能可覆盖。
- 新增 **设置 → Agent 技能 → 安装技能**：上传 ZIP 技能包（根目录或单层目录内含 `SKILL.md`），先显示安装预览与分类 / use / avoid 提示，确认后复制到 `.storyide/skills/<name>/`；同名技能已存在时拒绝。
- 设置 → Agent 技能改为全宽两列卡片网格：点击卡片进入详情（`SKILL.md`、技能信息、路由提示）；项目技能卡片支持内联确认卸载，移入 `.storyide/trash/skills/` 回收站；内置技能只读。
- 精简设置 → Agent 技能页面文案：移除顶部说明、安装 / 卸载 / 空态 / 脚注中的冗余解释；安装分类或提示变更后必须重新预览才能确认安装。
- 新增开源仓库文档：中文主 README、英文 `README.en.md`、贡献指南、安全政策、行为准则、NOTICE、更新记录、文档导航与 GitHub Issue/PR 模板。
- 新增 README 截图资源 `docs/images/readme/`，来自仓库内界面验证记录。

### 变更

- 许可切换为 `AGPL-3.0-or-later`：根 `LICENSE` 使用 FSF AGPL v3 全文；`pyproject.toml` 使用 PEP 639 元数据；前端/桌面 `package.json` 与 lock 同步；Docker 镜像与桌面 sidecar 携带根许可与第三方 notices；设置 → 关于页增加本软件许可与源码链接。
- 默认配置改为本地优先：移除私有部署域名与旧 NAS 入口注释；账号服务、插件市场、认证与远程检索均为显式部署选项。
- 插件市场未配置时，设置页改为提示手动安装 `.yxplugin`，不再显示“登录账号后可见”。
- README 重写为中文主文档，并补充英文版；旧版本号、旧品牌与旧许可描述已清理。
- README 增加「自研 Agent Harness」亮点、相关项目与文档入口，链接到独立的 MIT 项目 [Yanxu Harness](https://github.com/SZWzz/yanxu-harness)。
- README 增加「插件与扩展能力」章节：Agent 工具、页面、设置、宿主插槽、结构化故事读取 / 提案、Provider 凭据、笔记 Hook / 路由，以及权限与安全边界；英文版同步。
- README 的「了解更多」改为详细用户文档页面，开发文档集中到「开发与实现」；新增 `docs/guide/` 用户文档层（安装、工作区、文稿、资料、蓝图、交付、Agent、检索、插件、桌面、备份升级、FAQ、故障排查）与英文概览。

### 修复

- 插件市场未配置时返回 `not_configured`，而不是 `unauthorized`；请求先解析市场入口，再取账号 token。
- 本地模型预设允许空 API Key，Agent endpoint 解析与 `/chat/completions` 请求不再要求 Authorization。
- 认证部署的 Cookie `Secure`、登录限流/冷却、CSRF、会话撤销与 vault 实例锁已加固；详细 `/health` 与 OpenAPI 在认证开启时收敛。
- 启动时自动补备份与备份年龄可见；升级/恢复 CLI 生成新 vault 与预升级 SQLite 快照，不替换源 vault。

### 安全

- 默认只绑定 `127.0.0.1`；对外暴露需显式启用认证、设置 `AUTHENTICATION_SECRET_KEY` 与密码/API Key，并替换默认 CORS 允许列表。
- Provider 密钥与身份 refresh token 保存在 vault 之外的用户配置目录；项目数据库、项目备份、Story Commit 与导出不包含这些密钥。
- 插件只接受签名包，首次安装显示发布者与公钥指纹；未知权限拒绝安装。
- 仓库当前没有接入 telemetry、analytics、Sentry、PostHog 或 Mixpanel 等上报。

### 已知限制

- 桌面安装包是未签名 / ad-hoc 签名构建；macOS/Windows 会提示未验证开发者，正式代码签名与公证尚未接入。
- 本地运行时按单 Uvicorn worker 设计；队列上限为全局 200、每项目 50、每 Agent 会话 32，执行 payload 上限 512 KiB。
- Agent 生成质量取决于所配置的模型与服务；真实 Provider 调用需要作者授权，不在默认测试范围内。
- 当前为 pre-1.0 正式版，接口、数据形状与界面仍可能变化；升级前请备份 vault。

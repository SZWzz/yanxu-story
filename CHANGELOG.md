# 更新记录

本文件记录用户可见的变化。版本号来自根目录 `VERSION`；标题中的状态与日期为发布记录，尚未发布的功能条目可能继续调整。

## 0.6.4a2（预发布，2026-12-30）

### 新增

- **章节连贯性三阶段闭环（蓝图交接 + 正文结算 + 接缝审稿）**：章节蓝图新增 `continuity`（`entry_state` / `exit_state` / `inherits_from` / `transition_mode` / `transition_note`，向后兼容且不改变旧蓝图 hash），`read_blueprint` 自动附带只读 `predecessor_handoff` 与动态 `continuity_status`，`_draft_freshness` 检测上游改版/结算过期，写作时通过 `chapter_continuity_prompt` 冻结注入；新增 append-only 正文结算表 `story_chapter_settlements`（接入 Story Commit 快照恢复与项目备份对账），按「作者修正结算 > 自动结算 > 上一章蓝图出口」解析承接状态并支持单章/批量补结算与作者修正；新增章界接缝审稿（确定性结构规则 + LLM 章末/章首 800 字四维跳变审稿，显式区分悬念留白与状态丢失），带双端原文证据落入 `story_audits` / `story_findings` 并复用 `story_waivers` 抑制有意跳跃重复告警。
- **提案对话双保险链接与右侧展开栏定位**：蓝图提案与全部正典/资料提案工具（`stage_*_change`、`stage_story_changeset` 等）统一返回受控 `yanxu://version/proposals?proposal=<id>` 短链并强化模型嵌入指引；前端在对话回答下方确定性渲染提案直达链接条，对话内联链接、底部提案条及工具卡片按钮统一在右侧展开栏打开「版本管理 → 待审提案」并精准高亮蓝图或正典提案（支持正典提案详情预览与直达确认对话），中栏对话不被打断。

- **交付封面与出版信息**：封面选择器按项目 `notes_root` 隔离，新增上传封面（PNG/JPEG/WebP 魔数校验、≤5 MiB、禁符号链接）与项目图片下拉/刷新/清除/缩略图预览；书名、作者、简介、语言、封面持久化到 `story.sqlite3` 并随项目备份恢复，旧 `localStorage` 出版信息自动回填一次。
- **本地 RAG 运行设置**：持久化 `runtime-settings.json`（HTTPS 镜像源与空闲卸载时间），新增 `PATCH /api/story/local-rag-models/runtime` 与 `POST /api/story/local-rag-models/stop-all`；设置页提供 `huggingface.co` / `hf-mirror.com` 预设、自定义 HTTPS 镜像、空闲卸载时间与「释放全部内存」；空闲态停止 1200ms 轮询，切到高级模型前先内联确认下载与内存需求。
- **章节摘要批量草案**：只读 `POST /api/story/chapters/summary/propose-batch`（默认仅缺失摘要章节、单批 1–12 章、透传 `contract`、`body_truncated` 提示）；`ChapterSummaryBatchDialog` 支持 500 字计数/超限拦截、取消、全部保存、包含已有摘要开关、保存后刷新章节状态。
- **存稿导入与项目导出**：新增 `.txt` / `.md` / `.docx` 存稿导入（UTF-8/GB18030 自动解码、标准库 DOCX 解析、自动拆章预览 → 确认导入并可选注册为故事章节）；`/api/archive` 改为按 `project_id` 打包下载；交付支持 `.txt` 与草稿试读导出（`allow_drafts`）。
- **打印预览与本地分享**：文稿「更多」菜单新增打印/导出离线 HTML 与「分享此文稿…」入口，对接既有 `/api/share/*`，明确本机/局域网访问边界。
- **编辑器专业能力**：Markdown 快捷键与轻量格式工具栏、浏览器拼写检查开关（默认关闭）、编辑/分屏预览/预览三态与滚动同步、准确中文字数（剥离 frontmatter/同步注释/链接/格式符号）与实时全书字数。
- **版本管理与推演**：正文/蓝图 Diff、章节分页、正典提案直达会话；推演剧场支持绑定章节、流式运行、人物筛选、暂停态回显与收敛结果保存为蓝图提案；分支沙盒采纳进入待审提案、保留原节拍、提示词注入章节上下文并支持 latest 回显。
- **时间模型与资料**：手动维护故事位置与结构化键值表单；故事线/超期筛选全库分页；事实页独立实体名录与服务端搜索；内嵌图谱支持节点跳转、缩放与键盘访问。
- **备份恢复闭环**：跨项目/已删项目恢复为新注册项目、备份下载与外部 `.zip` 导入、恢复后立即切换；项目新建自动 ASCII slug、删除前备份入口与拒绝原因透传。
- **桌面与插件**：更新器校验后清理旧安装包与 `.part`、Windows 拉起安装包失败自动重启引擎并提示手动安装、下载完成横幅可收起、Windows 插件沙箱前置提示、桌面态重启引擎入口。
- **AI 协作**：首页开放授权模式与参考范围并修复 `/goal`；AI 回复「插入到文稿」；修稿候选全部接受/放弃与双视图；上下文超长/限流/超时分类与用量环直达压缩；`ChapterTaskPanel` 复用已有会话与 SSE 立即重连；自定义智能体 `approval_mode` 上限收窄、`allowed_tools`/`history_window` 生效与主执笔 Agent 记忆说明。
- **受控内联跳转链接**：Agent 回复正文可原样引用工具返回的 `yanxu://` 短链，点击后在右侧坞打开版本管理提案、蓝图全书/章节（含工作流与审稿页签）、交付预检问题或指定对话，中栏对话保留；文档预览仍默认拦截非 `http(s)` 协议，非法/伪造/带 `project_id` 的短链降级为纯文本；同时修复蓝图「按采用蓝图起草」在无会话时假成功、正典提案归属会话解析与 `prefillComposer` 跨会话幽灵重放。
- **去工程化与信息架构**：审批卡实时倒计时、中文工具名与可读参数；全站英文枚举/开发者术语中文化；MCP/Goal 二次确认与同步；知识范围补回「跟随任务默认」；故事线/事件默认 Commit 说明；蓝图「保存并采用」一步操作；文件树交互打磨与跨全书替换正则/大小写/按文件勾选；`StoryPanel` 冗余筛选清理与 `EntityDetailPanel` 懒加载；AI 模式/记忆入口分层。

### 修复

- 中文/CJK IME 上屏同步；409 冲突状态机死锁、`conflict_revision` 分类与 `reconciled` 指纹；>2MB 截断文稿只读保护；跨全书替换虚假撤销承诺、未预览覆盖与已打开标签刷新；章节摘要 `savedRevisionId` 订阅同步。
- 桌面端首选稳定端口池与 `switchWorkspace` 失败不破坏运行中 IPC；备份恢复死胡同；分支沙盒草案不可见/清空原节拍；资料类型筛选 101+ 分页与双数据源同步；版本管理三类回退二次确认与 store 刷新；章节蓝图 POV/出场人物/线索计划编辑；自定义智能体 `approval_mode` 绕过；`ChildRuns`/`PlanPanel` 收起按钮与鉴权 fetch。
- 今日字数/连续天数、聚焦段落、打字机文末居中、排版设置跨标签同步、中文章节自然排序、普通文稿一键设为故事章节、树变更同步打开标签/脏标签放弃弹窗/`beforeunload`、多文档冲突隔离/行级 Diff/崩溃恢复草稿发现、全文搜索 `<mark>` 泄漏/跳命中行/`Cmd+K` 搜普通文稿。
- 失败回合历史清理与 `full ↔ ask/auto` 审批切换兼容；本地 RAG 设置去重/停轮询/切高级确认；封面选择器 `notes_root` 隔离；章节批量摘要闭环加固。

### 安全

- 新增/调整接口保持 `project_id` 隔离与作者确认边界；备份导入校验 zip 魔数/大小/清单/路径；存稿导入限制 20MB 与 DOCX 解压上限；插件沙箱状态显式返回；新增认证开启下分享/导入入口的同源 CSRF 回归测试。

### 已知限制

- 桌面安装包仍是未签名 / macOS ad-hoc 签名构建；Windows AppContainer 插件沙箱尚未完成；`0.6.4a2` 为预发布版本，接口、数据形状与界面在正式版前仍可能调整；真实 Provider 调用需要作者授权，默认测试使用本机 stub。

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

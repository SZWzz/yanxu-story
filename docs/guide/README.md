# 使用指南

本指南面向使用砚叙故事台写作的作者，按功能说明“能做什么、在哪里、边界是什么”。开发与实现细节见 [文档导航](../README.md) 与 [开发档案](../DEVELOPMENT.md)。

## 工作区与项目

- 首次打开先选择工作区根目录（桌面版）或使用默认 `./data`（源码 / Docker）。
- 一个工作区可包含多个项目；项目数据按 `project_id` 隔离。
- 左侧项目选择器切换项目；文稿、故事资料、图谱、蓝图、交付与 Agent 会话都跟随当前项目。
- 默认配置本地优先、免登录；账号服务、插件市场、认证与远程检索是可选部署项。

## 文稿与章节

- 文稿工作区支持 Markdown 编辑、预览、保存、自动保存、章节标签、章节树、修订与字数目标。
- 章节任务把当前章节目标、人物、引用和草稿状态放在同一处；没有模型时仍可手动编辑和保存。
- 审阅报告显示证据与新鲜度；选择要修订的问题、确认请求，再审阅候选。候选在作者明确应用前不会进入正文。
- 故事线证据区分“正文所在章节”和“故事时间”；来源已变化时不会用旧证据跳转到已改动的正文。
- 保存或 AI 请求断线时，界面保留恢复状态；可能成功的写入不会被报告为确定失败。

## 故事资料

- 支持人物、地点、组织、世界规则、物件、术语、关系、事实、故事线、事件、资料档案、时间线、图谱与资料库。
- 资料与正文证据可互相定位；长列表分页，每页最多 50 张结果卡。
- 关系、事实、人物认知、历史与故事线证据在各自区块查看；资料删除后，相关引用会显示缺失，而不是按名称替换。
- 图谱展示资料、章节与关系；当前视图最多显示 100 个节点、200 条边。

## 蓝图

- 全书 / 章节蓝图、版本、AI 提案与作者采用。
- 采用与正文写入分开；提案不会自动变成正典。
- 蓝图编辑、提案比较、采用历史与恢复入口都在蓝图工作区；来源变化时提案会标记 stale。

## 交付

- 支持 Markdown、HTML、EPUB、DOCX。
- 交付前预检；问题会列出并定位到对应文稿 / 蓝图；交付历史保留已生成文件。
- 交付文件保存在 vault 的 `deliveries/` 下；下载与历史记录按项目隔离。

## Agent 与授权

- Agent 会话支持流式事件、取消 / 重试 / 恢复、上下文预览、工具调用、计划、子任务、长任务、记忆、目标、技能、MCP 与本地检索。
- 三种授权模式：`请求批准`（每个写操作单独确认）、`帮我批准`（会话内授权常规项目工作）、`完全访问权限`（放行已注册工具，但仍受服务端安全规则与高风险操作确认约束）。
- 生成文本先留在对话或候选中；作者明确授权写入后才进入正文或正典。
- 结构化故事数据写入生成 Story Commit；删除、字段定义等高风险操作保留独立确认。
- 不静默改稿：保存冲突、连接中断与未知结果都会显式呈现。

## 检索与本地模型

- 检索支持词法 / 混合检索、内置本地向量与重排、可选 Qwen3 本地高级模型、可选 `sqlite-vec` 加速、远程 API。
- 设置 → 知识检索：向量与重排各自选择“默认 / 本地 / API”；本地高级模型需手动下载，权重不随安装包发送，下载后校验 SHA-256。
- 本地高级模型需要 `llama-server`（源码模式）或 Docker 镜像提供的运行时；没有运行时仍可下载权重，但设置页会说明本地服务不可用。
- 基础安装即可检索；`sqlite-vec` 是可选 extra，固定 `0.1.9`；`STORYIDE_RAG_BACKEND=python` 可强制 Python 回退。
- 本地生成模型（`local-openai`）与检索模型分开：设置 → 模型与连接，默认 `http://127.0.0.1:11434/v1` / `qwen2.5:14b`，无需 API Key；需先启动本机 OpenAI 兼容服务。

## 插件与技能

- 插件是签名 `.yxplugin` 包，在独立子进程沙箱中运行；设置 → 插件可安装 / 升级 / 卸载。
- 首次安装显示发布者与公钥指纹；未知权限拒绝安装；插件市场默认未配置，可手动安装。
- 插件权限包括 `notes:read`、`notes:write`、`network`、`storage`、`log`、`agent:tools`、`ui:pages`、`story:read`、`story:propose`、`provider:read` 等；没有 `notes:read` 收不到正文，没有 `notes:write` 改不动正文。
- 技能使用 Agent Skills 目录格式；项目级目录 `.storyide/skills/`、`.agents/skills/`、`.claude/skills/`、`skills/` 按顺序扫描，同名先找到的覆盖后面的。
- 内置写作技能 `humanized-chinese-prose`；项目级同名技能可覆盖。

## 桌面端

- Electron 壳运行同一工作区与同一 `backend.main:app`，增加工作区选择、Python sidecar 生命周期与安装器。
- 首次启动先确认一个全局工作区根目录（默认 `~/Documents/Yanxu Story`）；确认前不创建目录、不启动后端。
- 选择已有 `.storyide` 的文件夹会按原样打开；换位置只切换工作区，不搬迁、不复制、不删除旧数据。
- 当前安装包是未签名内测构建，无公开下载；macOS Gatekeeper 与 Windows SmartScreen 会提示。

## 备份、升级与恢复

- 项目 ZIP 备份与恢复；`yanxu-story diagnose` / `preflight` / `upgrade` 可检查并生成新 vault 与预升级 SQLite 快照；`restore` 从项目 ZIP 恢复到新目录。
- 升级不会替换源 vault；操作前请保留原 vault 作为整体回退副本。
- 升级前停止服务，确保 Markdown 与数据库来自同一时间点。
- 命令示例：

```bash
yanxu-story diagnose --vault /path/to/vault
yanxu-story preflight --vault /path/to/vault
yanxu-story upgrade --vault /path/to/vault \
  --target /path/to/vault-upgraded \
  --backup /path/to/recovery/pre-upgrade.sqlite3
yanxu-story restore /path/to/project-backup.zip --target /path/to/restored-vault
```

## 数据与隐私

- 项目数据位于 `<vault>/.storyide/`：`story.sqlite3`、`agent.sqlite3`、`knowledge.sqlite3`、`auth.sqlite3`、`deliveries/`、`backups/`；Markdown 文稿保留在 vault 中。
- Provider 密钥保存在用户配置目录，不写入项目数据库、项目备份、Story Commit 或导出；身份模式 refresh token 也在 vault 之外。
- 仓库当前没有接入 telemetry、analytics、Sentry、PostHog 或 Mixpanel 等上报；只有配置并调用外部 Provider、远程检索 API、账号服务、带网络权限的插件或 MCP 服务时，数据才会离开本机。
- 默认只绑定 `127.0.0.1`；LAN 或托管部署需显式设置 `STORYIDE_HOST`、启用认证、提供 `AUTHENTICATION_SECRET_KEY` 与密码 / API Key，并替换默认 `server.allowed_origins`。

## 已知限制

- 当前是开发中版本（`0.6.3a2`），接口、数据形状与界面仍可能变化；升级前请备份 vault。
- 桌面安装包是未签名内测构建，尚无公开下载。
- Agent 生成质量取决于所配置的模型与服务；未配置模型时仍可编辑、整理资料与交付，但不会产生模型生成内容。
- 本地运行时按单 Uvicorn worker 设计；队列上限为全局 200、每项目 50、每 Agent 会话 32，执行 payload 上限 512 KiB；满队列返回 `429 capacity_exceeded`，过大 payload 返回 `413 payload_too_large`。
- 账号服务、插件市场、认证与远程检索均为可选部署项；默认配置不启用它们。

## 相关文档

- 插件细节：[插件文档](../PLUGINS.md)
- 技能格式：[Agent 技能](../agent-skills.md)
- 检索模型：[本地高级检索模型](../implementation/local-rag-models.md)
- 桌面状态：[桌面进度](../implementation/electron-desktop-progress.md)
- 升级证明：[升级证明](../implementation/n-upgrade-proof.md)
- Agent 开发边界：[Agent Core 行为合同](../architecture/agent-core-contract.md)
- 实现与验收记录：[文档导航](../README.md) · [重建进度](../implementation/rebuild-progress.md)

# 插件与技能

插件用于扩展工作台：签名 `.yxplugin` 包在独立子进程沙箱中运行，按清单授权，可提供页面、设置、Agent 工具与结构化故事读取 / 提案。技能用于给 Agent 提供可复用的写作方法与流程。

## 可以扩展什么

| 扩展点 | 能做什么 | 权限 / 边界 |
| --- | --- | --- |
| Agent 工具 | 向 Agent 注册只读工具；走现有工具网关、审批、审计、结果上限与超时 | `agent:tools`；第一版只接受 `access: read` / `risk: low` |
| 页面 | 声明式页面（`markdown` / `list` / `dashboard`）或 sandbox iframe 页面 | `ui:pages`；iframe 无 `allow-same-origin`，不能读主应用 DOM / cookie / storage |
| 设置 | JSON Schema 设置表单，保存在插件私有目录；设置变更会重启插件进程 | `ui:pages`；宿主按 schema 校验 |
| 宿主插槽 | `composer.dock` 输入框下方只读读数；`settings.section` 设置页区块 | `ui:pages`；封闭白名单，只接受相对路由 |
| 结构化故事 | 只读读取人物、章节、关系等；提交待审阅提案，不能 commit | `story:read` / `story:propose`；提案走 Story ChangeSet，作者采用后才写入 |
| Provider 凭据 | 读取白名单内模型供应商（目前 `command-code`）的 API Key | `provider:read`；安装时明确标注，密钥只经 stdio RPC 返回，不进 HTTP / 日志 |
| 笔记 Hook / 路由 | 笔记生命周期 Hook、插件路由 `/api/plugins/<id>/…`、私有存储、网络、日志 | `notes:read` / `notes:write` / `network` / `storage` / `log` |

## 适合什么时候打开

- 需要安装、升级、停用或卸载插件。
- 需要确认插件的发布者、公钥指纹与申请权限。
- 需要让插件向 Agent 注册只读工具，或提供设置页 / 页面。
- 需要配置项目级技能，或覆盖内置写作技能。
- 插件市场未配置，想手动安装 `.yxplugin`。

## 入口在哪里

- **设置 → 插件**：安装插件、查看已安装插件、启用 / 停用、卸载、插件设置。
- **设置 → Agent 技能**：安装 ZIP 技能包、查看项目 / 内置技能、阅读 SKILL.md，并通过预览 → 确认创建、修改或卸载项目级技能；点击卡片进入详情。
- 插件页面：部分插件会在设置侧栏或工作区注册页面。
- 技能目录：项目级 `.storyide/skills/`、`.agents/skills/`、`.claude/skills/`、`skills/`。
- 内置技能（按阶段）：`story`、`story-brainstorm`、`story-plan`、`story-write`、`story-review`、`story-analyze`、`story-research`、`story-import`、`story-cover`、`webnovel-corpus`；默认正文技能：`humanized-chinese-prose`。

## 插件安装

官方第一方插件（含两套题材扩展包）维护在各自的独立仓库，索引见 [Yanxu Story 插件索引](https://github.com/SZWzz/yanxu-story-plugins)：从对应仓库的 Releases 下载 `.yxplugin` 与 `SHA256SUMS`。

1. 准备一个签名 `.yxplugin` 包。
2. 打开 **设置 → 插件**，点击 **安装插件**。
3. 选择 `.yxplugin` 包；应用先验签并显示插件名、版本、发布者、公钥指纹、申请权限。
4. 新发布者需要点击 **信任并安装**；指纹会被记住。
5. 之后同一发布者的升级直接安装；指纹变了会拒绝安装，要求先撤销旧 key。
6. 停用、启用、卸载立即生效，不需要重启应用。
7. 卸载会删除插件包与它的私有存储。

> 只安装你信任的发布者。插件运行在子进程里，但仍是一个真实的程序。

## 插件权限

| 权限 | 含义 |
| --- | --- |
| `notes:read` | 宿主把正文 / 搜索结果交给插件（Hook 才能看到内容） |
| `notes:write` | 宿主接受插件返回的新正文（必须同时有 `notes:read`） |
| `network` | 系统沙箱允许出站网络 |
| `storage` | 一个插件私有目录，可读写 |
| `log` | 插件的 stderr 进入服务端日志 |
| `agent:tools` | 可以向 Agent 注册只读工具 |
| `ui:pages` | 可以声明页面与设置 |
| `story:read` | 通过宿主 API 读取结构化故事数据（只读） |
| `story:propose` | 通过宿主 API 提交待审阅的故事变更提案（不能 commit） |
| `provider:read` | 通过宿主 API `provider.credential` 读取白名单内模型供应商（目前仅 `command-code`）的 API Key |

- 未知权限会被拒绝安装。
- 没有 `notes:read` 的插件收不到正文；没有 `notes:write` 的插件改不动正文。
- `provider:read` 返回的是作者保存的明文密钥，安装审阅界面会把它标成「读取模型供应商密钥」；宿主只回答白名单内的 provider，密钥只经插件子进程的 stdio RPC 返回，不进入 HTTP 响应或日志。

## 插件市场与手动安装

- 默认配置下插件市场未配置；设置页会提示手动安装 `.yxplugin`。
- 需要市场时，由部署方配置账号服务 / 市场入口；市场未配置时不会显示“登录账号后可见”。
- 手动安装与市场安装使用同一套验签、信任与权限流程。
- 插件包与私有存储位于本机插件目录；不进入项目 vault、项目备份或导出。

## 技能

- 技能使用 Agent Skills 目录格式：一个目录包含 `SKILL.md`，带 YAML frontmatter 与 Markdown 指令。
- 项目级目录按顺序扫描：`.storyide/skills/`、`.agents/skills/`、`.claude/skills/`、`skills/`；同名先找到的覆盖后面的。
- 内置技能按阶段分工；`story-brainstorm` 只负责把想法聊清，不写真稿也不保存蓝图。默认正文技能 `humanized-chinese-prose`，项目级同名技能可以覆盖。
- 技能可以按需加载；技能文本不能授予权限，也不能绕过当前授权模式。
- 技能读取始终限制在服务端解析的项目工作区。

## 推荐使用路径

1. 打开 **设置 → 插件**，确认当前已安装插件与状态。
2. 需要新插件时，点击 **安装插件**，选择 `.yxplugin`。
3. 核对发布者、公钥指纹与申请权限；只信任你了解的发布者。
4. 安装后按需启用 / 停用；需要配置时打开插件设置。
5. 需要安装项目级技能时，在 **设置 → Agent 技能** 点击 **安装技能**，选择 `.zip`（根目录或单层目录内含 `SKILL.md`），核对安装预览中的分类、use/avoid 提示与工具声明后 **确认安装**；无内置工具名可用时点 **AI 建议适配** 让模型填写建议（仍是元数据、需确认后预览才安装）。
6. 需要从 SkillHub 安装时，在同一面板的 **从 SkillHub 查找技能** 输入关键词 → 搜索 → 对候选点 **下载并预览**（宿主下载校验进暂存区，不直接安装）→ 确认安装。对话里也可以说“用 SkillHub 找一个拆小说的技能装上”：模型用 `skill_store_search` / `skill_store_inspect` 查、下载并检查，再用 `install_attached_skill_archive` 带适配后的分类/工具声明/依赖声明走同一预览确认。**不**运行商店的 curl/安装脚本，不装 CLI。
6. 需要手写项目级技能时，点击 **新建技能** 或在项目目录创建 `.storyide/skills/<name>/SKILL.md`。
7. 需要查看或卸载项目技能时，点击卡片进入详情；在卡片或详情页点击 **卸载**，在卡片内确认后移入回收站。
8. 需要覆盖内置写作技能时，创建同名项目级技能。
9. 不再需要插件时，卸载并确认删除插件包与私有存储。

## 边界与注意事项

- 只接受签名 `.yxplugin` 包；旧式 `plugins/*.py` 不再加载。
- 插件在独立子进程沙箱中运行，但仍是一个真实程序；只安装你信任的发布者。
- 插件在独立子进程沙箱中运行；macOS 使用 `sandbox-exec`，Linux 使用 `bwrap`；Windows AppContainer 适配尚未完成，当前 Windows 上插件拒绝运行。
- 未知权限拒绝安装；没有 `notes:read` 收不到正文，没有 `notes:write` 改不动正文。
- 插件市场默认未配置；手动安装不需要市场。
- 插件不能直接改 SQLite / 正典或绕过 Story Commit；写入只能走 staged / commit 边界。
- 当前正式版本为 `0.6.3`（pre-1.0）；接口、数据形状与界面仍可能变化，升级前请备份 vault。

## 常见问题

### 为什么安装插件被拒绝

可能是签名无效、发布者指纹变化、权限未知，或包格式不对。先确认 `.yxplugin` 来源与发布者，再查看安装审阅界面的原因。

### 为什么插件看不到正文

插件没有 `notes:read` 权限。安装时确认权限清单；没有该权限的插件收不到正文。

### 插件市场为什么是空的

默认配置未配置插件市场；设置页会提示手动安装 `.yxplugin`。需要市场时由部署方配置入口。

### 技能放在哪里

项目级目录 `.storyide/skills/`、`.agents/skills/`、`.claude/skills/`、`skills/`；同名先找到的覆盖后面的。

### 为什么技能安装被拒绝

常见原因：ZIP 内缺少 `SKILL.md`、不是根目录或单层目录、超过 10 MB / 80 个文件 / 解压后 2 MB、包含隐藏文件或符号链接、`SKILL.md` frontmatter 不合规，或同名技能已存在。安装预览会显示原因；修正后重新选择压缩包。

## 相关文档

- [插件文档](../PLUGINS.md)
- [Agent 技能](../agent-skills.md)
- [插件分发 ADR](../architecture/adr-plugin-packages-and-sandbox.md)
- [Agent 与授权](agent.md)
- [故障排查](troubleshooting.md)

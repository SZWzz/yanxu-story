# 使用指南

本指南面向使用砚叙故事台写作的作者。每个功能有独立页面，按“适合什么时候打开 / 入口在哪里 / 推荐使用路径 / 关键操作 / 边界与注意事项 / 常见问题 / 相关文档”组织。

开发与实现细节不放在这里：见 [文档导航](../README.md) 与 [开发档案](../DEVELOPMENT.md)。

## 从哪里开始

- 第一次使用：先看 [安装与启动](installation.md)，再看 [工作区与项目](workspace.md) 和 [文稿与章节](manuscripts.md)。
- 写长篇：按 [文稿与章节](manuscripts.md) → [故事资料](story-materials.md) → [蓝图](blueprints.md) → [交付](delivery.md) 的顺序读。
- 用 Agent：看 [Agent 与授权](agent.md)，再按需看 [检索与本地模型](retrieval.md) 与 [插件与技能](plugins.md)。
- 桌面版：看 [桌面端](desktop.md)。
- 备份与升级：看 [备份、升级与恢复](backup-upgrade.md)。
- 遇到问题：先看 [常见问题](faq.md)，再看 [故障排查](troubleshooting.md)。

## 功能文档

| 文档 | 内容 |
| --- | --- |
| [安装与启动](installation.md) | 环境要求、源码运行、Docker、本地模型、检索加速与桌面安装包 |
| [工作区与项目](workspace.md) | 工作区、项目切换、项目隔离、项目设置与删除 |
| [文稿与章节](manuscripts.md) | Markdown 编辑、预览、保存、自动保存、章节、修订、章节任务与审阅 |
| [故事资料](story-materials.md) | 人物、地点、组织、世界规则、物件、术语、关系、事实、故事线、事件、资料档案、时间线、图谱与资料库 |
| [蓝图](blueprints.md) | 全书 / 章节蓝图、版本、AI 提案、作者采用、章节创建与恢复 |
| [交付](delivery.md) | Markdown / HTML / EPUB / DOCX、预检、问题定位与交付历史 |
| [Agent 与授权](agent.md) | 会话、流式事件、工具调用、计划、子任务、长任务、记忆、目标、技能、MCP 与三种授权模式 |
| [检索与本地模型](retrieval.md) | 词法 / 混合检索、向量、重排、Qwen3 本地高级模型、`sqlite-vec` 与本地生成模型 |
| [插件与技能](plugins.md) | 签名 `.yxplugin`、子进程沙箱、权限、安装 / 升级 / 卸载与 Agent Skills |
| [桌面端](desktop.md) | Electron 壳、工作区选择、Python sidecar、安装器与未签名 / ad-hoc 签名构建 |
| [备份、升级与恢复](backup-upgrade.md) | 项目 ZIP、`diagnose` / `preflight` / `upgrade` / `restore` 与回退副本 |
| [常见问题](faq.md) | 第一次使用、模型、数据、Agent、检索、插件与桌面版的常见疑问 |
| [故障排查](troubleshooting.md) | 模型连接、本地模型、检索、插件、保存冲突、升级与桌面启动问题 |

## 文档约定

- 本目录是**用户文档**：解释界面在哪里、怎么操作、边界是什么。
- 开发、架构、验收与历史记录在 `docs/implementation/`、`docs/architecture/`、`docs/superpowers/`；它们不是用户入口。
- 截图来自仓库内的界面验证记录，使用合成示例数据；界面与当前发布版可能略有差异。
- 当前正式版本为 `0.6.3`（pre-1.0）；接口、数据形状与界面仍可能变化，升级前请备份 vault。

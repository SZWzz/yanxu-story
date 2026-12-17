# 文档导航

本目录是砚叙故事台的文档入口。中文是默认文档语言；对外主 README 为 [README.md](../README.md)，英文版为 [README.en.md](../README.en.md)。

## 使用指南

| 文档 | 内容 |
| --- | --- |
| [使用指南](guide/README.md) | 功能文档索引：文稿、资料、蓝图、交付、Agent、检索、插件、桌面与备份升级 |
| [安装与启动](guide/installation.md) | 环境要求、源码运行、Docker、本地模型、检索加速与桌面内测构建 |
| [常见问题](guide/faq.md) | 第一次使用、模型、数据、Agent、检索、插件与桌面版的常见疑问 |
| [故障排查](guide/troubleshooting.md) | 模型连接、本地模型、检索、插件、保存冲突、升级与桌面启动问题 |
| [English user guide](guide/README.en.md) | English overview of the user guide |

## 产品与方向

| 文档 | 内容 |
| --- | --- |
| [PRODUCT.md](../PRODUCT.md) | 产品定位、目标用户、设计原则与作者授权边界 |
| [项目规划](PROJECT_PLAN.md) | 重建阶段、历史排期与当前主线 |
| [后续待办](FUTURE_WORK.md) | 作者提出的一般后续改进与排期状态 |
| [品牌指南](brand-guidelines.md) | 品牌资产、标识、配色与界面语言 |

## 开发与协作

| 文档 | 内容 |
| --- | --- |
| [AGENTS.md](../AGENTS.md) | 仓库范围、工作约定、验证命令与已知陷阱 |
| [开发档案](DEVELOPMENT.md) | 开发事实、决策记录、未闭合问题与验证结果 |
| [计划索引](superpowers/plans/README.md) | 活动计划、已完成计划与历史计划入口 |
| [贡献指南](../CONTRIBUTING.md) | 开发环境、修改流程、PR 要求与许可 |
| [安全政策](../SECURITY.md) | 漏洞报告、范围与安全边界 |
| [行为准则](../CODE_OF_CONDUCT.md) | 社区行为标准与举报渠道 |

## 架构与契约

| 文档 | 内容 |
| --- | --- |
| [Agent Core 行为合同](architecture/agent-core-contract.md) | 唯一循环、工具批次、授权、恢复与宿主边界 |
| [Yanxu Harness](https://github.com/SZWzz/yanxu-harness) | 独立的 MIT Agent 运行时：持久执行、工具审批、操作证据恢复、上下文预算、技能、MCP、目标与扩展包 |
| [插件分发 ADR](architecture/adr-plugin-packages-and-sandbox.md) | 签名 `.yxplugin` 包、子进程沙箱、权限与信任模型 |
| [Electron 桌面 ADR](architecture/adr-0.6.0-electron-desktop-shell.md) | 桌面壳、工作区根目录与打包边界 |
| [Host Control Store ADR](architecture/adr-h50-host-control-store.md) | 宿主控制存储的设计决策 |
| [桌面壳旧 ADR](architecture/adr-0.3.3-desktop-shell.md) | 历史决策，已被 Electron ADR 取代 |

## 实现记录与验证

| 文档 | 内容 |
| --- | --- |
| [重建进度](implementation/rebuild-progress.md) | 当前实现阶段、改动、验证命令与结果 |
| [桌面进度](implementation/electron-desktop-progress.md) | Electron 壳、sidecar、安装包与未验证项 |
| [三端打包记录](implementation/desktop-alpha-2026-11-04.md) | macOS/Windows/Linux 内测产物与校验边界 |
| [升级证明](implementation/n-upgrade-proof.md) | `diagnose` / `preflight` / `upgrade` / `restore` 的状态与限制 |
| [本地高级检索模型](implementation/local-rag-models.md) | Qwen3 embedding/reranker、下载校验与运行时 |
| [插件系统交接](implementation/plugin-system-handoff-2026-12-14.md) | 插件平台收尾、恢复步骤与平台阻塞 |
| [资料库验收](implementation/author-materials-acceptance.md) | 故事资料、字段、图谱与作者范围 |
| [蓝图验收](implementation/blueprint-acceptance.md) | 全书/章节蓝图、提案、采用与交付 |
| [作者工作流验收](implementation/agent-author-workflow-acceptance.md) | Agent 可靠性、审阅与作者授权流程 |
| [项目评分](implementation/reviews/2026-12-02-project-scorecard.md) | 阶段评估、门禁结果与发布工程短板 |

## 插件、技能与检索

| 文档 | 内容 |
| --- | --- |
| [插件](PLUGINS.md) | `.yxplugin` 安装、权限、宿主 API 与安全提示 |
| [Agent 技能](agent-skills.md) | 技能目录格式、扫描位置与内置写作技能 |
| [向量检索研究](implementation/2026-10-04-vector-retrieval-research.md) | 检索方案与取舍 |
| [sqlite-vec 评估](implementation/2026-10-04-sqlite-vec-benefit-evaluation.md) | 原生加速的收益与限制 |

## 许可与第三方组件

| 文档 | 内容 |
| --- | --- |
| [LICENSE](../LICENSE) | AGPL-3.0-or-later 全文 |
| [NOTICE](../NOTICE) | 项目版权、许可与第三方 notices 指针 |
| [第三方许可索引](licenses/README.md) | 随包分发的第三方 notices 与历史条目 |
| [Harness 第三方 notices](../vendor/harness/THIRD_PARTY_NOTICES.md) | 随仓库提供的 Agent Harness 发行物 notices |

## 历史与参考

| 目录 | 内容 |
| --- | --- |
| [archive/](archive/) | 旧前端、旧开发记录与历史归档 |
| [audits/](audits/) | 能力保留、MCP、工具与检索审计 |
| [design/](design/) | 界面设计、适配与提案 |
| [reference/](reference/) | 上游参考字节样本与固定版本 |
| [superpowers/specs/](superpowers/specs/) | 历史产品与技术规格 |

> 历史文档中的“当前/待实施/下一阶段”只代表其写作日期；活动入口以 [计划索引](superpowers/plans/README.md) 与 [重建进度](implementation/rebuild-progress.md) 为准。

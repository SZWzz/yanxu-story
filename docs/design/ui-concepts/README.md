# StoryIDE UI 概念图

这组概念图用于验证 **Obsidian 工作区 + IDE 工程化反馈闭环** 的视觉方向，不是最终实现稿。

| 页面 | 概念图 | 重点 |
|---|---|---|
| 01 | [故事空间 / 资源管理器](./01-story-space-explorer.svg) | 项目入口、资源树、健康度、最近活动 |
| 02 | [章节写作编辑器](./02-chapter-editor.svg) | 正文、故事化 gutter、大纲、诊断、AI staged diff |
| 03 | [故事图谱与关系](./03-story-graph.svg) | 节点、关系、证据、筛选、定义和引用 |
| 04 | [Story Test / 问题诊断](./04-story-test-diagnostics.svg) | 测试树、Finding、证据、可恢复操作 |
| 05 | [Story Run / 叙事导演](./05-story-run-director.svg) | 运行配置、任务阶段、trace、reviewable artifact |
| 06 | [Story Control / 版本与变更](./06-story-control.svg) | diff、ChangeSet、影响范围、正典提交、恢复 |

## 统一视觉原则

- 参考 Obsidian 的浅色、低噪声、持续工作区和标签页结构。
- 使用 IDE 的资源管理器、运行控制、问题面板、任务中心、输出区和版本变更区。
- 正文是主视觉层；底部工程面板默认可折叠，不持续压缩写作空间。
- 所有 AI 结果都是 reviewable/staged 状态；概念图中的“运行”“应用”“提交正典”是不同动作。
- 图谱、诊断、任务和版本都能回到具体章节、对象、证据和 revision。

这些 SVG 是静态概念图，后续实现应以 `docs/superpowers/specs/2026-09-07-obsidian-inspired-workspace-ui-design.md` 的状态边界和验收标准为准。

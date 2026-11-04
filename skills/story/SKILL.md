---
name: story
description: 小说工作流导航：在作者询问有哪些创作能力、如何接着做或任务跨多个写作环节时选择合适技能；明确的单项任务直接使用对应技能。
license: MIT
metadata:
  author: StoryIDE
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 小说工作流导航

先识别作者本轮交付目标，再通过 `view_skill` 加载一个最相关入口。只要求导航时给出少量适合当前项目的下一步，不自动启动全流程。已有任务中的“继续”继承原目标和未完成范围。

| 目标 | 技能 |
|---|---|
| 检查写作准备、初次使用 | `story-setup` |
| 长篇规划、卷纲、章纲、章节续写 | `story-long-write` |
| 完整短篇或短篇结构 | `story-short-write` |
| 分析参考长篇／短篇的叙事机制 | `story-long-analyze` / `story-short-analyze` |
| 从自己的旧稿恢复人物、时间线、伏笔 | `story-import` |
| 长篇／短篇平台市场调研 | `story-long-scan` / `story-short-scan` |
| 审稿找问题／明确去 AI 味 | `story-review` / `story-deslop` |
| 封面设计方案与提示词 | `story-cover` |
| 查公开网页资料、核实来源 | `story-web-research` |

不要因发现一个技能就加载所有技能。跨环节任务按作者要求衔接，报告每个环节的真实结果；拆文发现不能直接变成本书正典，市场建议不能自动改提纲。具体技能未发现时报告缺失，不伪装已执行。

共享项目边界和工具交接见 [执行约定](references/execution.md)。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

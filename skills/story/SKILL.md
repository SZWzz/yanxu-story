---
name: story
description: 作者问有哪些创作能力、不知下一步做什么，或任务跨多个创作环节需要选入口时使用；新手写作准备也在这里，明确的单项任务直接使用对应技能。
license: MIT
allowed-tools:
  - get_current_context
  - get_story_project
  - get_story_rules
  - list_skills
  - view_skill
  - list_story_chapters
  - read_chapter
  - read_blueprint
  - search_story
  - search_story_context
  - read_document
  - read_file
  - write_file
metadata:
  author: Yanxu Story
  version: "2.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 小说工作流导航

先识别作者本轮交付目标，再通过 `view_skill` 加载一个最相关入口。只要求导航时给出少量适合当前项目的下一步，不自动启动全流程。已有任务中的“继续”继承原目标和未完成范围。

| 目标 | 技能 |
|---|---|
| 想法还没成形、要一起聊、卡文且方向不清、想换方向或加支线、拿设想问意见 | `story-brainstorm` |
| 把方向做成蓝图、卷纲、章纲或短篇结构 | `story-plan` |
| 新写、续写、整章重写 | 先由 `story-plan` 核对章节蓝图，再由 `story-plot` 编排剧情，作者确认后交 `story-write` 起草 |
| 审图、修改节点、推演局部或比较分支 | `story-plot` |
| 局部改稿、写完整短篇 | `story-write`（日常正文同样走 `humanized-chinese-prose`，不必等作者点名） |
| 审稿找问题／明确去 AI 味 | `story-review` / `humanized-chinese-prose` |
| 拆解参考长篇或短篇的叙事机制 | `story-analyze` |
| 长篇或短篇市场调研、核实公开资料 | `story-research` |
| 从自己的旧稿恢复人物、时间线、伏笔并导入 | `story-import` |
| 封面设计方案与提示词 | `story-cover` |
| 对本地语料分章、去噪、统计 | `webnovel-corpus` |

不要因发现一个技能就加载所有技能。跨环节任务按作者要求衔接，报告每个环节的真实结果；拆文发现不能直接变成本书正典，市场建议不能自动改提纲，头脑风暴聊出的方向不自动保存。具体技能未发现时报告缺失，不伪装已执行。

## 写作准备（首次使用或“准备好了吗”）

作者问有哪些能力、项目是否准备好，或第一次打开时，用 `get_current_context`、`get_story_project`、`list_skills` 检查当前项目与技能目录。按任务需要读取 `get_story_rules`、`read_blueprint` 或 `list_story_chapters`，不要为了“初始化”扫描全书。

区分三种情况：没有开书方向、已有提纲没有正文、已有正文要接写。分别提出最小下一步：一个方向草案（交 `story-brainstorm`）、目标章节（交 `story-plan`）、或读取末章与当前线索。缺少上游固定文件、专用 Agent、Node 环境不构成写作前置条件；已有信息足够就直接进入作者要求的工作。

只有故事想法的新作品：先由 `story-brainstorm` 围绕作者已说的内容聊清方向，再交 `story-plan` 提蓝图草案；保存提案与采用是两件事，采用必须由作者在蓝图界面确认。采用后再依据该版本核对已有资料，提出开篇必需的人物、场景与设定清单及待定项；列清单不代表获准保存。作者选定范围并明确要求创建或更新后，才遵循当前授权模式写入并报告真实回执。随后选定目标章、规划本章蓝图（`story-plan`），交 `story-plot` 生成剧情图，由作者确认走向后再交接正文草稿（`story-write`）。不为填满分类虚构资料，也不强制作者完成全部步骤。作者要求先试写、暂停或手工规划时尊重该选择。

只报告观察到的状态：已发现的技能、已读取的材料、实际缺失项及影响。目录里有技能不能证明模型或外部服务可用；不为检查配置而发送付费生成请求或读取密钥。服务失败时依据工具错误说明，给出设置界面的操作方向，不自行修改全局配置。

作者只问“准备好了吗”时不创建小说、默认人物、文件夹或长期记忆。若已明确要求开书，方向未定先交 `story-brainstorm`，明确后交 `story-plan`。共享项目工具、写入与授权约定见 [执行约定](references/execution.md)；改编来源见 [来源说明](references/provenance.md)。许可：[MIT LICENSE](LICENSE)。

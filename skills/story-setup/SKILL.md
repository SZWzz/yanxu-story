---
name: story-setup
description: 检查 StoryIDE 小说项目的写作准备、可用技能和缺失资料，帮助首次使用；不安装外部 CLI、浏览器、Hooks 或更改模型配置。
license: MIT
metadata:
  author: StoryIDE
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 写作准备

用 `get_current_context`、`get_story_project`、`list_skills` 检查当前项目与技能目录。按任务需要读取 `get_story_rules`、`read_blueprint` 或 `list_story_chapters`，不要为了“初始化”扫描全书。

区分三种情况：没有开书方向、已有提纲没有正文、已有正文要接写。分别提出最小下一步：一个方向草案、目标章节、或读取末章与当前线索。缺少上游固定文件、专用 Agent、Node 环境不构成写作前置条件；已有信息足够就直接进入作者要求的工作。

只有故事想法的新作品，先围绕作者已说的内容讨论全书蓝图，每轮只问最影响方向的少量问题，不重复盘问。方向足够时提出简短蓝图草案；保存提案与采用是两件事，采用必须由作者在蓝图界面确认。采用后再依据该版本核对已有资料，提出开篇必需的人物、场景与设定清单及待定项；列清单不代表获准保存。作者选定范围并明确要求创建或更新后，才遵循当前授权模式写入并报告真实回执。随后选定目标章、规划本章蓝图，再交接正文草稿；不为填满分类虚构资料，也不强制作者完成全部步骤。作者要求先试写、暂停或手工规划时尊重该选择。

只报告观察到的状态：已发现的技能、已读取的材料、实际缺失项及影响。目录里有技能不能证明模型或外部服务可用；不为检查配置而发送付费生成请求或读取密钥。服务失败时依据工具错误说明，给出设置界面的操作方向，不自行修改全局配置。

作者只问“准备好了吗”时不创建小说、默认人物、文件夹或长期记忆。若已明确要求开书，衔接 `story-long-write` 或 `story-short-write`。项目写入遵循 [执行约定](references/execution.md)。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

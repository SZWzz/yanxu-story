---
name: story-deslop
description: 小说正文自然化与去模板腔诊断。作者提到 AI 味、节奏过均、闲笔缺失、描写太工整或对话只递信息时使用；按需修订局部正文，不提供 AI 检测分数。
license: MIT
metadata:
  author: StoryIDE
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 小说表达修订

此入口复用 `humanized-chinese-prose`，不维护第二套禁词规则。先通过 `view_skill` 读取该技能，再读取它的 `references/anti-ai-patterns-zh.md`。依作者的要求选择诊断或修订；“看看哪里有 AI 味”不能解释为直接改稿。

先看当前片段、视角和作者声音，再判断空泛情绪、可互换的比喻、过度解释及人物同声等是否确实损害表达。针对作者指出的问题，也检查场景是否被章纲节点等量铺平、每个细节是否都承担剧情功能、对话是否总在完整递交信息，以及动作之后是否重复解释。保留有意的排比、破折号、重复和题材用语。修改不新增事实、动机或感官信息来掩饰模板感；无法从场景推出的细节应让作者选择。

不声称经过人类作者鉴定，也不承诺通过检测器。默认交付所需修订文本；需要说明时列最有价值的改动，不按命中禁词数量评分。缺少被复用技能时报告缺失并只依据当前作者要求完成可做的局部工作。

项目阅读与保存见 [执行约定](references/execution.md)。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

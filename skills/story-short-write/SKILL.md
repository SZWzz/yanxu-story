---
name: story-short-write
description: 在 StoryIDE 创作或改写完整短篇小说，设计核心冲突、情绪变化、转折和结尾回收；只要梗概时不扩写正文。
license: MIT
metadata:
  author: StoryIDE
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 短篇创作

先使用作者给定的题材、读者、篇幅、视角和结局要求。已有足够信息就工作；缺少会改变故事方向的信息才简短询问，不强制问卷或规定第一人称、字数区间。

请求梗概或大纲时交付可判断的因果链并停在该层级；请求完整短篇时完成明确范围。续写或改稿先读当前正文和相关设定，不把参考小说的角色、事件照搬到当前项目。

正文默认使用 `humanized-chinese-prose` 的场景化表达：事实与因果准确，场景节奏可以松紧不一；允许留下符合视角的普通观察和有摩擦的对话，不要求每个细节都回收为线索，也不设固定闲笔或停顿配额。作者指出文字过于工整、节奏均匀或对话像交代信息时，加载该技能的加强参考。

规划与成稿时按需读取 [短篇结构](references/craft.md)。使用 `humanized-chinese-prose` 保留声音和具体场景；明确要求独立审稿才调用 `story-review`。无需逐篇附评分表。

作者只要草稿就直接交付正文；明确要求保存才走现有章节工具。多部分故事要保留部分间状态，输出受限时说明实际完成范围，不把提纲当全文。阅读、写入和授权见 [执行约定](references/execution.md)。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

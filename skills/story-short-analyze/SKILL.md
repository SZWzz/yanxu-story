---
name: story-short-analyze
description: 拆解短篇小说的核心冲突、功能段、情绪转折、铺垫回收与开头结尾，提供可核对原文的技法分析。
license: MIT
metadata:
  author: StoryIDE
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 短篇拆文

先读取指定全文或明确的片段。使用当前项目的 `read_chapter`、`read_file` 或 `read_document`；尊重返回的截断标志。只有开头时只分析开头，不推断后文反转与结局。

先用一条因果链概括人物想要什么、受到什么阻碍、选择造成什么结果，再按功能划分段落。功能段以冲突和人物状态变化为边界，不机械按字数切分。需要细化时读取 [短篇判读](references/analysis.md)。

区分文本有证据的情绪设计与真实读者反应；没有读者数据就不能断言“必爆”“所有读者会哭”。分析报告默认只读；需要保存或衔接新作时保持来源作品与本书正典分离，见 [执行约定](references/execution.md)。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

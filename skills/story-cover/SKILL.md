---
name: story-cover
description: 为小说制作封面美术方向、构图、标题排版与可交给绘图工具的提示词；当前 StoryIDE 无出图工具，不声称生成图片。
license: MIT
allowed-tools:
  - get_current_context
  - get_story_project
  - search_story
  - search_story_context
  - read_blueprint
  - read_chapter
  - read_file
  - read_document
  - write_file
metadata:
  author: Yanxu Story
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 封面方案

从作者提供的书名、署名、题材、核心意象、目标读者和平台要求形成方案。已有梗概只读必要部分，未确认的故事事实不能为了封面美化而写回设定。封面尺寸等平台规则没有可靠当前来源时标为待确认，不写成通用硬标准。

按 [封面交付](references/design.md) 输出可执行的美术简报和提示词。若作者要求图片，先明确当前 StoryIDE 工具目录没有图片生成能力，本次可交付方案与提示词；不要调用虚构工具、要求粘贴 API 密钥、运行上游出图脚本或给出虚假图片链接。

如果未来宿主实际声明了图像工具，依据其真实 schema、作者授权及失败状态使用，返回真实产物后才称已出图。没有图像检查工具时不能声称检查过成图。保存简报按 [执行约定](references/execution.md)；不把封面意见变成长久偏好。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

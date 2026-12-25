---
name: story-import
description: 从作者已有小说正文重建可核对的人物、关系、时间线、世界规则和伏笔资料，并按授权合入 StoryIDE；保留原稿与来源证据。
license: MIT
allowed-tools:
  - get_current_context
  - list_story_chapters
  - read_chapter
  - read_blueprint
  - search_story
  - search_story_context
  - get_story_entity
  - get_story_fact
  - get_story_relationship
  - get_story_thread
  - read_file
  - read_document
  - write_file
  - manage_chapter
  - write_chapter
  - write_entity_change
  - write_relationship_change
  - write_fact_change
  - write_thread_change
metadata:
  author: Yanxu Story
  version: "1.0"
  adapted_from: oh-story-claudecode 0.8.5
  source: https://github.com/zenstory-ai/oh-story-claudecode
---

# 旧稿重建

明确是“分析旧稿给报告”还是“导入并整理项目”。前者只读；后者可以准备对应写入，但不能把未确认推论、冲突或整部参考作品自动当成本书正典。

先列出作者指定的项目内文件，检查格式、编码、章节顺序及覆盖范围。项目章节走 `list_story_chapters` / `read_chapter`；文件走 `read_document` 或有界 `read_file`。大文件逐段读取，扫描 PDF 无文本时报告需要可读文本，不编造 OCR 结果。云盘绝对路径不是应用内可读路径，需要作者通过正常导入提供文件。

按 [重建与合并](references/reconstruction.md) 生成带证据的资料和冲突表，再与本书现有资料比对。正文内容保持原样，不因清洗自动删除疑似作者话、PS 或重复；确需语料提取、清洗时可查看 `webnovel-corpus`，其脚本不会因加载技能自动执行。

导入正文经现有章节生命周期；明确要求创建普通资料时遵循会话授权，不额外强制每条确认；不确定项保持候选。分批结果、版本冲突及未知结果单独记录，不能盲目重跑导致重复实体。详见 [执行约定](references/execution.md)。

改编来源与边界见 [来源说明](references/provenance.md)。

许可：[MIT LICENSE](LICENSE)。

# 来源与适配范围

改编自 [oh-story-claudecode](https://github.com/zenstory-ai/oh-story-claudecode) 0.8.5。原项目版权为 Copyright (c) 2025-2026 oh-story-claudecode，许可为 MIT；完整许可随本技能根目录 LICENSE 保留。本项目的适配版本以本入口 metadata.version 为准，不声称与上游同步。

借鉴长篇写作、读者期待与推进、文风按维度裁决、审稿取证与 findings 方法。重新编写适合 StoryIDE 的任务范围和工具衔接：项目与章节由服务器确定，正文和结构化资料使用现有工具、授权与 Story Commit。

未迁入上游 Dashboard、安装器、Hooks、CLI 专用 Agent、追踪状态库、作者记忆提交器、强制句式检测或脚本执行。上游示例小说与封面不随本技能分发。文学方法是按需参考，不能覆盖作者的具体要求。

五通道盲读审稿（`backend/story_blind_reader.py`）在思路上借鉴 `haowjy/creative-writing-skills` 的 reader-sim 五通道阅读模拟（Apache-2.0）；实现为本仓重写，仅读取读者作用域清洗后的正文，并保留其 NOTICE 归属（见 `docs/licenses/reader-sim-NOTICE.md`）。

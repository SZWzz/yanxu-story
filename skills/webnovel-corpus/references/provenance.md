# 来源与迁移

由 webnovel-extractor、webnovel-corpus-cleaner 与 webnovel-writing-agent 整合改编而来。保留提取、清洗和统计脚本及回归测试；TXT 清洗改为加载同目录解析脚本。

题材机制和任务模板移到 `story-write` 的 references/webnovel-mechanisms.md、references/webnovel-prompts.md，通过该技能按需加载。重复通用写作与评估流程撤下。源目录没有提供独立许可声明，因此没有将这些资源重新标注为上游 oh-story 的 MIT 作品。

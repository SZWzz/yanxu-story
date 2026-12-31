# 第二章交接第三章 · 剧情图与对话

本轮使用前端模拟响应、临时数据库和脚本化的智能体输出。未读取作者的真实项目，未请求模型服务。

## 从图到草稿

- 同章多图时，原入口把选择器藏在“更多”里，且曾优先显示已取消的图。现在选择器位于章节旁，优先打开当前会话未结束的图。指定图和正在查看的图优先，后台刷新保留选择。图详情对账后，选择器同步显示当前图的版本和进度。
- 同图同版存在多个候选时，原提示误跳旧稿。已让会话列表仅为本会话的待审稿提供起草回合和成果标识。章节列表不附带定位标识。旧记录存在歧义时保留剧情图入口，不替作者选择。其他会话的图仍只读，可以查看原稿。
- 原来回合取消、过期、结果未知、成果修订或事件缺帧后图可能停留在旧状态。终态与快照恢复后重新读取图，保留当前章。后台稍晚登记稿件时，对话提示每三秒重查，起草结束即停止。刷新不派发任务。

## 从待审稿到第三章

- 本地正文写入后，原图显示已应用但对话提示仍显示草稿待应用。两处现按同一项目的章节变化重读。已应用的图可以打开本章回顾，顺读中已有下章图可直接打开。
- 已丢弃的候选原来会持续锁定图。图详情、章列表、会话列表与连写统一核对智能体库的实际记录。仅在项目、会话、章节、回合、稿件、图、图版和确认均一致，没有待审或已应用的后续修稿时，恢复本版审阅。保留原操作回执，重新起草需要作者再次确认。此判断只读，避免跨库双写。
- 复现上章承接已过期、下章有相似句、两端对话均已核对时只显示一处核对完成的问题。顺读、全章和关系图现分别展示来源过期、对话核对和自动提醒。正式检查结果不再被过期状态遮挡，入口各自打开对应详情。

## 验证

各分支均先复现失败再修复。类型检查首次遇到并行开发中的盲读字段未补齐，待对应类型补齐后重跑通过。

- `npm --prefix frontend test -- src/features/plot/ src/features/plotNavigation.test.ts src/features/agent/PlotReviewCard.test.tsx src/features/agent/useAgentStream.test.tsx src/features/agent/Composer.test.tsx src/features/chapters/ChapterNext.test.tsx` 通过 17 个文件、300 项。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot.py tests/test_plot_dispatch.py tests/test_story_plot_continuity.py tests/test_story_plot_batch.py tests/test_plot_draft_candidate.py tests/test_plot_applied_settlement.py tests/test_plot_successor_review.py tests/test_agent_plot_dispatch_recovery.py` 通过 138 项。真实库保护检查通过。
- `npm --prefix frontend run typecheck`、相关文件 ESLint 与 `git diff --check` 通过。

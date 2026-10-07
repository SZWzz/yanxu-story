# Agent 可靠性与作者工作流交接

日期：2026-10-08。代码位于 `<HOME>/.codex/worktrees/agent-author-workflow/StoryIDE`。源 checkout `<REPO>` 未修改。当前工作树含用户已有 WIP；不要 reset/clean，也不要批量暂存。

## 已交付实现

AW00–AW10 按[计划](../superpowers/plans/2026-10-06-agent-reliability-author-workflow-plan.md)实施并保留各阶段证据。AW11 新增真实 Agent/core/registry 资料候选采用剧本，并修复排队写作子任务的可重放上下文被父 Agent 自动更新的 working memory 立刻污染的问题。

持久叙事/设定快照现在通过 `context_options.include_agent_working_memory_candidates=false` 排除动态短期记忆，同时保留已确认长期记忆；普通 context builder 默认继续包含工作记忆。`backend/context_builder.py#build_context`、`backend/context_prep.py#prepare_task_context` 和唯一发现通道都复用同一个显式选择，worker 在起跑前按已冻结的选项重建 context。针对浏览器里观察到的真实陈旧错误，先红后绿的复现位于 `tests/test_agent_author_workflow_integration.py#test_queued_narrative_run_ignores_later_parent_agent_memory_updates`。

## 验证

最终验证命令和完整失败逐项分类集中在 [AW11 验收](agent-author-workflow-acceptance.md) 与 `docs/DEVELOPMENT.md#dev-20261008-001`。源码摘要在全量 Python 复跑前后比对；Docker 配置、编译、定向集、前端 build/typecheck 均有本地结果。全量门存在已记录的 WIP/平台/浏览器测试脚本限制，不能据此宣称全项目全绿。

浏览器专项 trace/error context 位于忽略路径 `frontend/test-results/`。跨会话来源工作流现已通过 V1/O1 起草、Provider 请求正文、候选审阅与修订等前置断言；旧测试最后用父标题过滤 `listitem`，导致无法触发最后的交付回到蓝图点击并在 360 秒超时。该测试文件属于既有 WIP，本批没有改它。

## 下一步

1. 若继续收尾全量门，先处理 DEV-20261008-001 记录的独立失败，再按失败用例定向复跑；不要修改断言使既有 WIP 看似通过。
2. 单独修复 `frontend/browser-tests/blueprint-workflow.spec.ts:1276` 的 group/listitem 定位关系，再运行该跨会话脚本；无需重做已通过的 Agent working-memory RED/GREEN。
3. 真正 Provider 验收必须由作者显式授权；只可使用本地 stub 替代确定性集成验证，不把 stub 描述为真实模型质量验证。
4. Git 提交/推送尚未授权；继续保留 worktree 中的既有差异和未跟踪文件，精确评审后再按后续指示交付。

恢复入口：先运行 `git status --short` 和 `git diff --stat` 审视隔离 worktree；不要在原 checkout 重放本方案。

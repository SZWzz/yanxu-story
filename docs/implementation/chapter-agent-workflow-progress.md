# 以章为中心的智能体工作流

2026-12-31 · 对应[创作工作流评审](reviews/2026-12-31-author-workflow-review.md)。

## 第一阶段 · 保存与定位

- 智能体和修稿候选的确认回执统一调用 `frontend/src/state/chapterWrite.ts#chapterWritten`。同步已打开的干净文稿，有本地输入时保留版本比较，忽略切库、旧回执和保存中的编辑器。三项回归先失败，修复后 `npm --prefix frontend test -- src/state/artifacts.test.ts src/features/agent/DraftCandidateReview.test.tsx` 通过 48 项。
- 打开本章成果保留候选及生成记录、原对话及回合、指定运行结果。进入回顾与审稿时导航携带阶段，重复打开当前章也有效。两项先红后绿，目标不符时拒绝显示候选。
- 待办保留章节标题、对应提案和有效提醒来源。章节成果提供与剧情承接相同的下一章顺序。初次测试缺少 chapter_titles、next_chapter 和可点的回顾入口。修复后 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_drafting_cadence_and_digest.py tests/test_story_chapter_workflow.py tests/test_story_chapter_workflow_api.py` 通过 24 项，无真实书库访问。前端第一次传入未展开的 glob，zsh 提示 no matches found，改用 `npm --prefix frontend test -- src/features/blueprint/BlueprintWorkspace.test.tsx src/features/blueprint/ChapterWorkflow` 通过 54 项。首轮 typecheck 通过。

## 第二阶段 · 从结果继续

- 对话任务详情、写入回执和起草与审稿页共用章节操作。打开正文时按文档编号重读当前路径，避免改名后的旧路径被其他文档复用。回执明确标记非章节时不使用旧目标推断。回顾与修稿均保留作者决定。
- 队列优先取当前步骤，已暂停时给出查看入口。没有相关队列时按剧情承接的可见目录顺序取下一章，末章保留章末回顾和只读的规划请求。读不到队列或顺序时显示重读按钮。
- 从图上按项目、章、对话、回合、成果与版本定位草稿。未挂载的卡片可读原件并回到原对话。打开历史成果时保留旧版本提示，运行失败或尚未完成时不放置无效的打开按钮。提纲生成提案后直接进入该条审阅，设定提案处理后可返回本章。
- 首批 5 项交接测试和 2 项原件跳转测试均先失败。修复后通过。补测非章节回执、旧路径、只含目标评估的报告与两种草稿结构，先失败 7 项，随后相关 54 项通过。同图同版本多次起草也先复现了误定位，按成果、章和回合限制后通过。
- 单独打开文稿剧情图时，没有当前对话也可请助手编排，绑定目标章和已有章节创作流程。原任务已有其他章的输入与明确引用时停止合并。先复现 3 项失败，调整预填与原任务重置顺序后，创作输入区与剧情图模块共 115 项通过。
- [任务与灵感入口](chapter-workflow-target-progress.md)、[回顾与正典](chapter-workflow-canon-progress.md)、[连写与交付、卷纲核对](chapter-workflow-batch-progress.md)分别记录各路径的验证。卷纲按唯一同名临时对照，仍逐章确认创建，改名或重名保留给作者核对。资料先按名字和别名匹配，勾选后送给助手，作者另行发送和审阅。

## 第三阶段 · 联调与验收

- 首次扩大后端回归共 650 项通过、2 项失败。一个是并发写入后回滚不能覆盖别人新稿时，回顾回调让已知的章节版本冲突变成笼统的结果未知。现在对已知的修订冲突返回过期，底层日志仍保留恢复结果，其他未知状态照常处理。另一个是运行期间源码更新导致就绪检查返回 503。新进程复测两项均通过，随后扩大到 657 项通过，vaultguard 未发现真实书库访问。
- 前端聚焦 1551 项通过。修正测试对象类型后，typecheck、生产构建和相关文件 ESLint、Ruff、差异检查均通过。浏览器使用临时库和本地模型替身。38 项首轮通过 36 项。整章替换断言改为逐行核对 CodeMirror 标题、空行与正文。手动新建对话需要传递尚未绑定会话的选段，切换既有任务仍隔离。两项选段回归先红后绿。另一次局部修订的读取早于保存返回，改为等待同一成果的 PATCH 确认再核实服务端版本。两条未通过的路径分别重跑通过。
- 本机服务报告旧源码。确认活动回合、子任务、待提交、排队作业和剧情审查为零后，空闲时正常停止并按原命令重启。就绪接口返回 200、代码未过期，入口的 8 个 JS 与样式资源和构建产物逐字节一致。未调用真实模型，未向真实项目提交写作或正典变更。

### 最终结果

全量前端 289 个文件共 3178 项通过。后端聚焦 657 项通过，真实库防护正常。最后一次生产构建自带的类型检查通过。最终重新运行的 10 条浏览器路径全部通过，涵盖第二章讨论与原输入保护、回顾采用后返回本章、图稿定位、追加与替换、跨章核对、窄屏任务、开篇和局部重写。此前 38 项中的其他路径未在最后一次构建后全数重跑。

### 主要验证命令

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_author_workflow*.py tests/test_agent_creation_guidance.py tests/test_agent_creative_team.py tests/test_agent_workflows.py tests/test_chapter_summary*.py tests/test_delivery*.py tests/test_http_story_workflows_router.py tests/test_story_blueprint_{adoption,continuity,source_proposal}.py tests/test_story_chapter_{settlements,workflow,workflow_api}.py tests/test_story_creation_guidance.py tests/test_story_plot_{alternatives,batch,continuity}.py tests/test_story_seam_review.py tests/test_story_workflow_sources.py tests/test_plot_successor_review.py tests/test_agent_artifacts_apply.py tests/test_agent_expert_dispatch.py tests/test_agent_plot_range.py tests/test_context_prep_service.py tests/test_drafting_cadence_and_digest.py tests/test_plot_applied_settlement.py tests/test_review_backup.py tests/test_settlement_resync_proposals.py tests/test_story_state.py tests/test_story_api.py tests/test_backend_bootstrap.py tests/test_narrative_director.py tests/test_chapter_workflow_applied_settlement.py tests/test_draft_apply_race.py --tb=short
npm --prefix frontend test -- --maxWorkers=3
npm --prefix frontend run build
npm --prefix frontend run test:browser -- chapter-agent-handoff.spec.ts blueprint-chapter-actions.spec.ts blueprint-workflow.spec.ts creation-guidance.spec.ts home-starters.spec.ts chapter-plot.spec.ts chapter-review-revision.spec.ts chapter-task-panel.spec.ts chapter-summary.spec.ts creative-team.spec.ts plot-alternatives.spec.ts story-engine-workflow.spec.ts delivery-face.spec.ts blueprint-delivery-polish.spec.ts novel-workflow.spec.ts
npm --prefix frontend run test:browser -- chapter-task-panel.spec.ts creation-guidance.spec.ts novel-workflow.spec.ts chapter-agent-handoff.spec.ts chapter-plot.spec.ts
```

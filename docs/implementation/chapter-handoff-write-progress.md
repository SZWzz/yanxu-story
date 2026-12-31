# 章节交接中的正文回执与修稿

验证使用前端内存状态与模拟服务响应，未访问真实项目或调用模型。

## 写入回执

切到第三章会话后，第二章的写入结果在会话代数检查处被丢弃。另一个页面应用草稿时，事件流只刷新剧情图。丢失回执后，服务端返回已应用，草稿卡仍显示待审阅。

先对会话切换、已应用重查、跨页面事件和事件先于请求返回编写测试，5 项均复现。现在先核对成果归属和状态，仅更新对应卡片，按写入回执刷新同项目的实际章节。重查不会再次写入，重复事件不会重放。

验证通过 `npm --prefix frontend test -- src/state/artifacts.test.ts src/features/agent/useAgentStream.test.tsx src/features/agent/Artifacts.test.tsx`，3 文件 86 项。

## 分段修稿

生产对话未传入跳转回调。存为候选后原先只能看提示，作者需要另寻入口。现可就地审阅并确认修稿，审阅时收起原稿写入按钮，采用候选后标明修稿已写入。候选和原草稿保留各自的服务端状态。同章其他写入会重新核对打开的候选与原稿预览，保留本地未保存文字。候选保存回执丢失时，重查确认内容和版本后结算原工作副本。确认丢失的正文回执后才刷新章节。转存、修改和放弃也刷新本章记录与剧情图。

8 项针对性测试先复现再修复。通过 `npm --prefix frontend test -- src/state/artifacts.test.ts src/features/agent/{Artifacts,DraftCandidateReview,ChapterReviewReport,useAgentStream}.test.tsx`，5 文件 129 项。`npm --prefix frontend run typecheck` 通过。

## 第二章执行时提交第三章

服务端的队列回合和正在执行的回合都占用输入框。界面原先把提交到开始的等待时间也显示为已运行，并在排队期间展示思考。新增两项时间线回归测试，首次均失败。修复后按排队回执、启动事件和恢复的回合快照区分两种状态。排队时保留原有取消与防重复提交逻辑，开始后按启动时间计时。

验证通过 `npm --prefix frontend test -- src/features/agent/Timeline.test.tsx src/domain/agentStream.test.ts src/state/agent.test.ts`，3 文件 217 项。类型检查和所改文件 ESLint 通过。

## 断线补拉、后台会话与执行时长

补拉回执、已写入状态被迟到列表覆盖、列表混淆排队与运行、当前和后台标记滞后、恢复写作入口缺排队提示、恢复时误判未确认状态，以及本机提交后执行总时长计入等待，均先复现再修复。补拉只核对当前仍待审阅的成果，跳过历史正文。当前对话跟随持久事件和回合快照。只在页面可见且已加载的后台会话仍排队或执行时，每 5 秒按当前筛选核对列表，最多读取已经展示的页数。只合并对应项目的状态，保留分页和选择。已处理时间与执行过程统一按实际执行分段计算。

验证记录

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_session_metadata.py` 通过 28 项，未访问真实项目。
- `npm --prefix frontend test -- src/App.test.tsx src/state/{agent,artifacts}.test.ts src/features/agent/{Timeline,Artifacts,ChapterReviewReport,DraftCandidateReview,useAgentStream,ResumeWriting}.test.tsx src/domain/agentStream.test.ts src/components/ui/{SidebarNav,ConversationPanel}.test.tsx src/services/agent.test.ts src/design/scale-guard.test.ts` 最终 14 文件 475 项通过。间距检查首次指出章节状态标签使用半格间距，改成 4px 后通过。
- `npm --prefix frontend run typecheck` 初次新增排队状态时指出恢复写作入口缺映射，补齐后通过。所改前端文件 ESLint 与 `git diff --check` 通过。本分支未构建、未直接运行浏览器或真实模型。

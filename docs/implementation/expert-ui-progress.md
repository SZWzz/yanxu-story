# 对话中的专家进度

2026-12-31 · [协作与权限记录](creative-team-p4-progress.md)

## 调用直接打开右栏

主对话只显示「调用 人物心理专家 · 已完成」这样的一行。点击或按 Enter 可在右栏查看详情、追问和取消。原来的汇总行和内嵌详情已移除。操作见[追问协作助手](../guide/agent.md#追问协作助手)，测试见[改造记录](rebuild-progress.md#2026-12-31-子智能体调用直接打开右栏)。

## 早期折叠方案

- 主执笔自行处理时，输入框和对话都不增加控件。只读专家任务登记后，对话中出现一行「正在听取 1 位专家的意见」。在任务上按 Enter 或点开这一行，能查看任务说明、进度、用量、取消入口和回复。
- 只有实际收到有效回复后才显示「已收到 1 位专家的意见」。结果事件先到、意见正文稍后才到时显示「专家意见待核对」。未完成、待澄清和结果未知都不计入完整回复。点「追问」打开对应子任务。
- 服务端通过 `expert_kind` 标明项目专家或内置专家。进度中不公开项目助手编号，也不会把同名会话角色当作内置专家。普通任务、草案协作、剧情图审查和混合任务沿用原有协作入口。已收到独立推演的结果后，该轮成员只在协作结果里出现一次，保留原有的对比走向和追问入口。其余任务仍可单独查看。
- 只有只读专家委派时，执行明细跟随专家行展开。出现其他工具、思考步骤或不匹配的调用编号时，原有执行过程独立保留。历史记录缺少关联编号时，只在全是只读专家且委派数与任务数相同的回合里合并展示，不猜测单个任务和某次调用的对应关系。

## 测试

1. 首轮 4 项失败。进度事件丢失项目助手身份，运行和部分失败状态没有对应摘要，推演结果与普通任务重复显示。修复后 196 项通过。
2. 补充 3 项失败，覆盖旧快照未携带身份、完成事件早于完整结果，以及独立推演尚未核对。修复后 198 项通过。迟到的进度不会改写已经结算的任务。
3. 实测已结算推演中继续追问时，先排除已展示成员会丢失最初的任务说明。改成先找回每条追问对应的任务，再排除已展示成员。在浏览器中还发现执行过程和专家进度各占一行。补充测试复现并修复两种情况。
4. 根据后端公开字段限制，再补一轮失败用例。改用 `expert_kind` 后，进度与历史投影、同名角色区分及协作展示等 202 项通过。补测不带调用编号的旧快照，复现一次重复展示后修复，四种执行明细匹配全部通过。
5. 并行改动期间全量回归读到改名前的调用和改名后的导出，导致时间线和外层工作区失败。另一项网格检查报出剧情图的半格间距。主树稳定后复验，时间线、工作区、进度、协作面板、检查器和设计检查合计 13 个文件、400 项通过。类型检查及所改文件 ESLint 检查通过。浏览器和完整构建结果由主任务汇总。

~~~sh
npm --prefix frontend test -- src/domain/agentStream.test.ts src/features/agent/ChildRuns.test.tsx src/features/agent/ChildRunInspector.test.tsx src/features/agent/CreativeTeamResult.test.tsx src/features/agent/Timeline.test.tsx src/features/agent/TeamCollaborationPanel.test.tsx src/features/agent/ChildConversation.test.tsx src/features/agent/timeline src/design/module-size-guard.test.ts src/design/scale-guard.test.ts src/shell/ProjectShell.test.tsx
npm --prefix frontend run typecheck
(cd frontend && node_modules/.bin/eslint src/domain/agentStream{,.test}.ts src/features/agent/{ChildRuns,CreativeTeamResult,Timeline}{,.test}.tsx)
~~~

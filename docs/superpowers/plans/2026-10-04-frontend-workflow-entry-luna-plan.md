# StoryIDE 前端创作工作流与入口实施方案

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 保护作者正在编辑的文字，修复章节身份、同步恢复与导航入口，并在现有工作区形成章节准备、成果发现、指定来源和审阅采用的完整路径。

**Architecture:** 保留 Agent 为主区、按需展开的现有文稿编辑器。将候选本地草稿、章节读取版本和工作位置交给职责明确的状态 owner；所有写入继续走现有保存/CAS/回执链路。章节成果及来源协议消费配套融合方案，不在前端编排第二模型循环。

**Tech Stack:** 现有 React/TypeScript/Zustand/CodeMirror、Vitest/Testing Library/Playwright；复用现有 FastAPI 章节和文稿 API。

**状态：暂时搁置。** 作者正在考虑把“蓝图”作为新入口放在“交付”上方；该入口可能改变章节准备、导航和交付前的工作路径。暂停 F01–F09 的排程与实施，待作者明确蓝图入口职责及与交付的关系后，先修订本计划和跨计划依赖，再恢复执行。所有实现与验收仍待执行。源码/浏览器发现见[工作流审查](../../implementation/2026-10-04-frontend-workflow-audit.md)和[入口审查](../../implementation/2026-10-04-frontend-entry-audit.md)；这些证据不代表缺陷已修复。

## Global Constraints

- 唯一 `/` 工作区、现有编辑器、现有模型循环；不新增路由工作台或编辑器。
- 人工写作不依赖模型。采用、覆盖、丢弃、送审、生成均由作者触发；展开面板、恢复位置、读取成果不能自动生成。
- 每个异步读取绑定 project/session/chapter/generation；迟到响应不能污染当前视图。
- 编辑草稿和服务端来源分别保存；刷新、关闭、切换任务、折叠不能清空未保存文本。
- 不把 unknown 当失败重试，不把 failed/canceled/stale 当完成。暂停写入只能在回执证明/作者处理冲突后解除。
- 浏览器只发送自然语言、request_id、有界上下文和作者来源引用；不发工具名/provider 权威字段。
- 不调用真实 Provider、不使用 live vault；浏览器测试自建临时库，模型链路用既有测试注入。
- 不手写 `frontend/dist`，不重做主题/资料类型档案/旧兼容管理入口，不接管无关全局失败。
- 每任务 RED → 最小实现 → GREEN → 相关回归；实际事实记入 `docs/DEVELOPMENT.md`。保留共享 WIP，不整树暂存，不 reset/clean。

## 0. 基线、依赖与执行顺序

开工先读 `AGENTS.md`、`RTK.md`、`PRODUCT.md`、开发档案最新条目、计划索引。编制时 HEAD=`1f7223e`，共享树有未提交资料模块改动；重新核实，不把这里当干净 checkout。

**暂停说明：** F01–F09 目前全部暂缓，不按下表启动。原因是作者正在评估在“交付”上方新增“蓝图”入口；继续实施导航、章节准备及创作入口前，应先把新入口放入产品流程并重排相关任务。此前已完成的其他方案/功能不受此状态声明影响。

- DEV-20261004-035/036 的资料档案和兼容管理入口已有专项验收，本计划不重复开发。
- DEV-20261003-025 的身份同步 Plan B Task 4/5 已实现；F02 **承接原 Task 6/7** 的 receipt-first reconcile、暂停恢复及浏览器 promotion，不另建保存 executor。
- DEV-035 全局浏览器门为 99 passed / 19 failed。执行时重采失败集合；与本范围有关的失败须修正，其他失败按原名称/原因记录，不宣称全局通过。

| 顺序 | 本方案 | [配套融合方案](2026-10-04-ai-novel-writer-integration-luna-plan.md) |
| --- | --- | --- |
| 1 | F01 候选编辑保护；F02 同步恢复；F03 身份/保存状态；F04 导航重试；F05 工作位置恢复 | 暂不接线新能力 |
| 2 | F06 章节准备可独立执行；F07 成果读取/定位等待 I01 | I01 有界投影 |
| 3 | F08 指定来源及一致审阅，等待 I02–I05 | I02 引用冻结、I03 候选审稿、I04 修稿来源、I05 指定提纲 |
| 4 | F09 浏览器/回归交接 | I06 协议/生命周期验收 |

F01–F06 是独立可验收的改进；F07/F08 不能用 mock API 或假按钮宣布生产接线完成。Luna 顺序执行即可，不要求创建其他聊天或消息转发。

## 1. 文件职责与新合同

新增模块及其同名测试：

- `frontend/src/state/candidateReviewDrafts.ts`：按项目/章/候选保存本次人工合并稿、基础 hash 和修改状态；本会话内存状态，不重复保存服务端候选。
- `frontend/src/state/chapterReadVersions.ts`：章节只读投影的失效版本，供文稿保存/目标修改通知面板；不是章体/修订的第二权威库。
- `frontend/src/state/workspaceLocation.ts`：恢复用的有限 ID 提示，验证后才激活。
- `frontend/src/services/chapterPreparation.ts`：创建章节与目标合同写入；复用现有传输/unknown/CAS语义。
- `frontend/src/features/agent/ChapterPreparation.tsx`：手工创建与目标编辑表单。
- `frontend/src/services/chapterWorkflow.ts`、`frontend/src/features/agent/ChapterWorkflowPanel.tsx`：融合 I01 DTO 的严格读取和成果面板。
- `frontend/src/features/agent/WorkflowSourceSelection.tsx`：作者选中的有界来源引用与可编辑请求；消费融合 I02 类型。
- `frontend/browser-tests/frontend-workflow-entry.spec.ts`：本方案的专项浏览器验收。

现有 owner：`App.tsx`、`shell/ProjectShell.tsx`、`shell/AgentWorkspace.tsx`、`shell/useAutosave.ts`、`state/documents.ts`、`state/agent.ts`、`services/documents.ts`、`services/agent.ts`、`features/story/StorySyncNotice.tsx`、`features/settings/SettingsPage.tsx`、`features/agent/Composer.tsx`、`ChapterTaskPanel.tsx`、`DraftCandidateReview.tsx`、`ChapterReviewReport.tsx`、`Artifacts.tsx`。大组件只接线，避免把所有新状态堆进 Composer/App。

### 1.1 候选草稿身份和刷新决策（F01）

```ts
type CandidateDraftIdentity = {
  projectId: string; chapterId: string; candidateId: string;
};
type CandidateReviewDraft = CandidateDraftIdentity & {
  baseCandidateHash: string; text: string; baseText: string;
  dirty: boolean; generation: number;
};
type CandidateRefreshDecision = 'replace-clean' | 'retain-local' | 'compare-remote';
function candidateRefreshDecision(
  local: CandidateReviewDraft,
  remote: { content: string; content_hash: string },
): CandidateRefreshDecision {
  if (!local.dirty) return 'replace-clean';
  return remote.content_hash === local.baseCandidateHash ? 'retain-local' : 'compare-remote';
}
```

实现这些导出于 candidateReviewDrafts；Zustand owner 提供 `read(identity)`、`edit(identity, text)`、`receive(identity, remote)`、`discard(identity)`。`receive` 使用上述决策，不能改 dirty 文本；save ack 另以发送 generation/hash 结算，不能清掉请求后继续输入的文字。段落选择/撤销快照沿用现有合并域，以相同 identity 保存，不能刷新时重建空栈。

不将正文/密钥写入新的 localStorage。整页刷新恢复仍由既有 draft/recovery 能力承担；若现有恢复不覆盖候选人工稿，F01 扩展现有 recovery schema/type 和项目隔离，不新建一套存储。

### 1.2 章节读取失效与工作位置（F03/F05）

```ts
type ChapterReadKey = { projectId: string; chapterId: string };
// chapterReadVersions：单调读取 epoch，不是 current_revision_id。
type ChapterReadVersionOwner = {
  version(key: ChapterReadKey): number;
  invalidate(key: ChapterReadKey): void;
};
type WorkspaceLocationHint = {
  schemaVersion: 1; projectId: string; sessionId: string | null;
};
```

工作位置只保存 project/session 两个 ID（各不超过 200 字符）；不保存正文、provider、上下文或自动生成指令。使用固定键 `storyide.workspace-location.v1`，拒绝未知字段/损坏版本。状态 owner 提供 `readHint(): WorkspaceLocationHint | null`、`writeHint(hint): void`、`clearHint(): void`。layout/docs 继续使用已有 owner，不能顺手引入第二份文稿恢复。

## Task F01：人工合并稿与采用保护（最高优先）

**Files:** 新增 `state/candidateReviewDrafts.ts`/`.test.ts`；修改 `features/agent/DraftCandidateReview.tsx`/`.test.tsx`、`ChapterReviewReport.tsx`/`.test.tsx`；恢复覆盖需要时修改 `domain/recovery.ts`/`.test.ts` 与既有 `shell/useDraftRecovery.ts`/`.test.tsx`。

**Interfaces:** §1.1；已有 save/apply 的 expected_candidate_hash、expected_revision_id 保持不变。引用来源只从成功保存后的 candidate hash 取得。

- [ ] RED：从审查归档的实际组件 probe 移植正式回归，场景为输入“作者人工合并稿” → 点击刷新 → GET 原候选 → 文本仍是“作者人工合并稿”。再测关闭/重开、切任务/重返、异步 save 后继续输入、远端候选换 hash。

```ts
const localDirty: CandidateReviewDraft = {
  projectId: 'alpha', chapterId: 'chapter-a', candidateId: 'candidate-a',
  baseCandidateHash: 'a'.repeat(64), text: '作者人工合并稿', baseText: '原候选',
  dirty: true, generation: 2,
};
const localClean = { ...localDirty, text: '原候选', dirty: false };
const sameRemote = { content: '原候选', content_hash: 'a'.repeat(64) };
const changedRemote = { content: '远端新版', content_hash: 'b'.repeat(64) };
expect(candidateRefreshDecision(localDirty, sameRemote)).toBe('retain-local');
expect(candidateRefreshDecision(localDirty, changedRemote)).toBe('compare-remote');
expect(candidateRefreshDecision(localClean, changedRemote)).toBe('replace-clean');
```

- [ ] 运行 `npm --prefix frontend test -- src/state/candidateReviewDrafts.test.ts src/features/agent/DraftCandidateReview.test.tsx src/features/agent/ChapterReviewReport.test.tsx`，记录因刷新清空人工稿而失败；模块/fixture 错误不算 RED。
- [ ] 按 §1.1 将本地稿移入 owner；reload 只更新服务端信息。远端改变显示“保留本地并比较”，不偷偷换 base hash。关闭只收起且提示草稿保留；丢弃必须独立确认后调用 discard。
- [ ] 采用前检查目标 Markdown 的 dirty、in-flight、unknown、syncHold；存在任一项则阻止覆盖，提供“打开文稿处理”。候选自己的人工稿未保存时先提供“保存工作副本”，不自动保存后采用。将 store 尚未打开的目标文稿通过现有 owner 读取/version校验，不因 openDocuments 未命中就跳过保护。
- [ ] GREEN 同命令；服务 mock 断言阻断时 apply HTTP 零次。浏览器最终验收必须检查实际文字、撤销栈、项目隔离和迟到 ack，不只检查 banner。

## Task F02：同步暂停可恢复，接续身份同步 Plan B

**Files:** 修改 `shell/useAutosave.ts`/`.test.tsx`、`state/documents.ts`/`.test.ts`、`services/documents.ts`/`.test.ts`、`features/story/StorySyncNotice.tsx`/`.test.tsx`；复用 `domain/storySyncReceipt.ts` 与现有差异/冲突入口。

**Interfaces:** 现有 `fetchStoryReceipt(projectId, documentId, operationId)`、`clearSyncHold(documentId)`、既有 promotion/settle 机。新增 executor 方法 `resolveSyncHold(documentId): Promise<'resolved' | 'held' | 'conflict'>` 与通知面调用的导出 `resolveDocumentSyncHold(documentId)`，后者只委托当前 useAutosave executor，不在通知面直接 PATCH。

扩展现有 SyncHold，保留 promotionId/codes，另存 `operationId: string | null`、`projectId: string`、`documentId: string`、`sentGeneration: number`。新 hold 从原 sentSnapshot/operation取得这些字段；迁移旧 hold 无 operationId 时仍 held并走比较入口，不从 promotionId/title推导 operationId。恢复时用原 project/document/operation查询，结果落地前再核对当前 owner generation。

- [ ] RED：operation 查询 applied，但尚无可证明回执时，本地文本/base/dirty不动、零新写请求、hold仍在；合法回执及重复回执各测试一次，promotion只能应用一次。
- [ ] RED：回执 pending/unknown/legacy/unavailable、operation absent、错 project/document/generation 时仍 held；格式错误显示可读原因。“重新查询”必须真的调用读 API，不能只换文案。
- [ ] 运行 `npm --prefix frontend test -- src/shell/useAutosave.test.tsx src/state/documents.test.ts src/services/documents.test.ts src/features/story/StorySyncNotice.test.tsx`。
- [ ] reconcile 遵循 receipt-first：applied → fetchStoryReceipt → 既有 receipt normalize/identity/promotion → 同一次 owner 更新 base/buffer/dedup/hold → 允许排队。只拿 fetchDocumentVersion fingerprint 不足以提升 base；合法“本次无需同步”回执也要匹配原 operation。
- [ ] 无法证明时保留 hold，提供“查看服务器版本/比较差异”；作者选择保留本地或服务器版本后，经既有 conflict settlement 建立新可证明 base，才解除 hold。不得无条件 clearSyncHold 再自动保存，也不得点击查询重发原写入。
- [ ] GREEN 同命令。将 IME 输入、CodeMirror selection/scroll/undo、minimalChangeSettled 去重与重启后的 marker promotion 纳入 F09；在原 Plan B Task 6/7 中只标实际通过步骤，未跑判据保持未完成。

## Task F03：章节身份一致与保存后读取刷新

**Files:** 新增 `state/chapterReadVersions.ts`/`.test.ts`；修改 `features/agent/ChapterTaskPanel.tsx`/`.test.tsx`、`Composer.tsx`/`.test.tsx`、`shell/useAutosave.ts`/`.test.tsx`、`ChapterReviewReport.tsx`/`.test.tsx`；已有 Agent preview DTO 不重命名。

**Interfaces:** §1.2 invalidate；preview 的 project/session/chapter/版本与当前面板选择逐项比较。缺少来源证明视为 unverifiable，不能显示当前有效。

- [ ] RED：任务绑定 A，面板选 B，保留 A preview；B 目标显示但资料状态不能“当前有效”，并显示“当前任务绑定 A，正在查看 B”。刷新不能把 A preview标签改成B。
- [ ] RED：打开无正文 B，编辑并保存“已保存的 B 正文”，不关闭面板即可显示正文存在；未保存文字只能标“本地未保存”，不能当审稿来源。迟到 A GET 不覆盖 B；failed/unknown 保存不能更新已保存章体。
- [ ] 运行 `npm --prefix frontend test -- src/features/agent/ChapterTaskPanel.test.tsx src/features/agent/Composer.test.tsx src/shell/useAutosave.test.tsx src/features/agent/ChapterReviewReport.test.tsx src/state/chapterReadVersions.test.ts`。
- [ ] 保存成功且回执已证明时按服务端文稿路径/章节 ID 映射 invalidate；ChapterTaskPanel 订阅该 key epoch 重读详情。不要依靠开关面板刷新、定时轮询或 title 猜章。目标更新/候选采用/关联 Markdown 变化沿同一 invalidation seam。
- [ ] 引用状态只对匹配的绑定章有效。面板查看 B 时可手工编辑 B 或明确新建 B 任务；发送上下文仍属于当前 A 会话，不能静默重新绑定。若选择继续 B，需要作者完成明确任务切换。
- [ ] GREEN 同命令；F09 重现两个实际浏览器缺陷并对比文字/ID/保存后的章节 revision。

## Task F04：入口重试、设置导航与空状态

**Files:** 修改 `App.tsx`/`.test.tsx`、`shell/ProjectShell.tsx`/`.test.tsx`、`shell/AgentWorkspace.tsx`；新增 `shell/AgentWorkspace.test.tsx`；修改 `features/settings/SettingsPage.tsx`/`.test.tsx`。

**Interfaces:** App 提供 bootstrap/catalog/task-list 的 loading/ready/failed 状态及真实 retry callback；AgentWorkspace 接收 `taskListState: 'loading' | 'ready' | 'failed'`、`taskCount`、`onRetryTaskList`、`onOpenDocuments`。不把 sessionId=null 等同没有任务。

- [ ] RED：config 初次失败→点击重试→成功；task-list失败→retry→显示列表；catalog失败保留错误提示及手工文稿入口。重复点击/卸载/切项目不得重复订阅或让旧结果生效。
- [ ] RED：设置打开时点击资料/任务/新任务，center实际切换，选中项和可见内容一致；设置输入尚未保存时再次打开文字仍在，导航不隐式保存/丢弃。
- [ ] 运行 `npm --prefix frontend test -- src/App.test.tsx src/shell/ProjectShell.test.tsx src/shell/AgentWorkspace.test.tsx src/features/settings/SettingsPage.test.tsx`。
- [ ] bootstrap 抽成可重复触发的 owner callback，每次更新 generation/abort，retry按钮在请求中 disabled。区分 unavailable vs真正空项目/任务；无选中且已有任务提示“选择任务继续”，真空列表提示“新建任务/先写文稿”，failure不呈现空列表结论。
- [ ] activateWorkspace/selectTask/createTask 完成导航时关闭设置展示。为保留设置本地表单，首次打开后当前项目的 SettingsPage 在 shell 中保持同一实例，用 hidden/inert 容器切换可见性，增加 `visible` prop 限制焦点/Esc/快捷键；隐藏元素不得进入 Tab/读屏。不要 key=settingsOpen 造成 remount，也不因从未打开设置就提前启动全部设置读取。
- [ ] 切项目时所有设置/任务 owner 换 project，不把旧项目表单套到新项目；有未保存的手工设置字段时先给“留在当前项目/丢弃后切换”选择。由设置表单注册 dirty 状态，敏感值仅存在原组件内存，不进入 localStorage/工作位置。立即保存型设置不误报 dirty。
- [ ] GREEN 同命令；键盘验证导航和 retry，错误 message 用 aria-live，focus 回到触发入口。候选/Markdown 草稿依然由 F01/既有 documents owner 保留。

## Task F05：刷新后恢复有效工作位置

**Files:** 新增 `state/workspaceLocation.ts`/`.test.ts`；修改 `App.tsx`/`.test.tsx`、`state/agent.ts`，复用现有 session读取/单 stream。

**Interfaces:** §1.2；hint不是会话权限证明。先确认 project目录包含项目，再从该项目校验 session，之后才调用现有 openSession；不信任 localStorage 的 chapter_id。

- [ ] RED：有效 project/session hint 在 reload 后恢复，SSE 恰好一个；hint项目已删除/任务已归档或跨项目/值损坏则显示说明并回到有效项目，不能打开其他项目同名任务。

```ts
localStorage.clear();
writeHint({ schemaVersion: 1, projectId: 'alpha', sessionId: 'task-a' });
expect(readHint()).toEqual({ schemaVersion: 1, projectId: 'alpha', sessionId: 'task-a' });
localStorage.setItem('storyide.workspace-location.v1', '{invalid');
expect(readHint()).toBeNull();
// 同时覆盖 unknown 字段、超过 200 字符的 ID，以及 JSON 的数组/null。
```

- [ ] 运行 `npm --prefix frontend test -- src/state/workspaceLocation.test.ts src/App.test.tsx`。
- [ ] 仅在实际成功激活项目/会话后 writeHint；bootstrap/验证失败不能覆盖有效 hint。恢复期间显示“正在恢复任务”，作者另点任务则 generation 失效，不被迟到恢复抢回。
- [ ] 恢复不打开生成、不自动发送、不自动采用、不改变归档状态；手工文稿仍通过现有 recovery/layout 恢复。没有有效 task时停留可操作的无选中页。
- [ ] GREEN 同命令，使用 session stream mock 计数，跨项目提示不暴露不可访问会话标题/正文。

## Task F06：就近新建章节与维护本章目标

**Files:** 新增 `services/chapterPreparation.ts`/`.test.ts`、`features/agent/ChapterPreparation.tsx`/`.test.tsx`；修改 `services/story.ts`（两条现有API的传输exports）、`ChapterTaskPanel.tsx`/`.test.tsx`；复用后端 `http/routers/chapters.py` 及 `ChapterDocumentAdapter`，仅实际合同缺口才补后端聚焦用例 `tests/test_http_chapters_router.py`。

**Interfaces:** chapterPreparation 定义 `createChapter(projectId, input)` 和 `saveChapterGoals(projectId, chapter, goals)`；input 为 `{title,note_path,operation_id}`，创建发送 `content:''`、`status:'planned'`、`contract:{goals:[]}`。保存目标发送 PATCH `{contract:{...chapter.contract,goals}, expected_revision_id:chapter.current_revision_id,operation_id}`，**不发送 content**。story.ts 新导出 `createStoryChapter(projectId,input)`、`patchStoryChapterContract(projectId,chapterId,input)` 包装现有私有 send/unknownWriteOutcome；chapterPreparation委托它们，不复制另一套fetch认证逻辑。结果为 ok(row)/not-found/unauthorized/refused(code)/failed/unknown-outcome。

- [ ] RED：零章节时就近创建，不调用 provider；输入合法的项目相对 Markdown 路径，冲突/越界/非法路径可读且不写其他文稿。目标更改保存保留其他 contract 字段、正文 bytes、POV及参与人物；旧目标 ID 保持，新增用稳定 UUID，删后不重编号。
- [ ] RED：先读 r1，远端进 r2，保存目标收到409时保留表单；创建或目标保存 timeout/畸形成功响应标 unknown且不盲重试。原 operation_id 保留，用已存在 operation查询/章读取核实。
- [ ] 运行 `npm --prefix frontend test -- src/services/chapterPreparation.test.ts src/features/agent/ChapterPreparation.test.tsx src/features/agent/ChapterTaskPanel.test.tsx`。
- [ ] 复用现有章适配器，不用 Agent替作者创建。手工目标上限32、单条 text上限20,000、ID上限160，与 `story_review.py` 一致；既有不规范目标在表单显示诊断，不静默丢失或生成新ID绕过报告指纹。
- [ ] 明确三个动作：“创建章节”“编辑目标”“打开正文”；创建完成选中该章但不默认发送生成/绑定当前会话，提供“新建本章任务”。保存成功 invalidate；失败/冲突保留作者表单；取消需保留或明确丢弃，不能改原数据。
- [ ] GREEN 同命令；如果修改后端合同，额外运行 `.venv\Scripts\python.exe -m pytest -q tests/test_http_chapters_router.py --basetemp .scratch\luna-f06-green`，包含 TestClient 时用 vaultguard。无模型配置也能完成创建→目标→手写保存。

## Task F07：本章成果摘要与类型安全定位

**Files:** 新增 `services/chapterWorkflow.ts`/`.test.ts`、`features/agent/ChapterWorkflowPanel.tsx`/`.test.tsx`；修改 `ChapterTaskPanel.tsx`、`Composer.tsx`、`Artifacts.tsx`、`ChapterReviewReport.tsx` 的现有打开回调。

**Interfaces:** 严格使用融合方案 §1.1 `ChapterWorkflowPage/Item/WorkflowLocator`；`fetchChapterWorkflow(projectId,chapterId,{cursor?,limit?,signal?})` 返回 ok(page)/not-found/unauthorized/stale/failed。locator 按 kind 分支调用现有 narrative、候选或 Artifact owner，不能将 candidate_id cast 成 artifact_id。

- [ ] 前置：融合 I01 专项 GREEN 与实际接口存在。RED：同章不同任务成果都可见，旧成功与最新失败同时可见，candidate与Agent artifact走不同打开回调，recovery有明确入口，分页不重复，身份改变迟到页被拒绝。
- [ ] 运行 `npm --prefix frontend test -- src/services/chapterWorkflow.test.ts src/features/agent/ChapterWorkflowPanel.test.tsx src/features/agent/ChapterTaskPanel.test.tsx src/features/agent/Artifacts.test.tsx`。
- [ ] 面板就近显示“本章成果”，轻量行列呈现类型、可读标题、状态、来源版本、操作；不用 raw ID作为主要标签。不新增强制阶段推进或进度百分比。latest_attempt是状态摘要，不能盖掉旧可审成果。
- [ ] 默认20条、“加载更多”，写“已加载 N项”；不显示无根据的全历史总数。cursor stale提示刷新，不自动把两版本拼页。失败提供真实 retry，empty/loading/failed/stale分别显示。
- [ ] 点击跨任务成果先验证来源project/chapter，打开对应原审阅面；若需切会话，通过 F01草稿保护和F04正常导航。任何读取/定位都不能运行任务或改正文。
- [ ] GREEN 同命令，F09加入真实API分页与跨会话定位。保持现有 token/row/响应预算，不通过抓取全部历史正文做前端汇总。

## Task F08：作者来源选择与一致的审阅操作

**Files:** 新增 `features/agent/WorkflowSourceSelection.tsx`/`.test.tsx`；修改 `Composer.tsx`/`.test.tsx`、`services/agent.ts`、`services/story.ts` 的来源字段类型、`ChapterWorkflowPanel.tsx`、`DraftCandidateReview.tsx`、`ChapterReviewReport.tsx`、`Artifacts.tsx`及对应测试。

**Interfaces:** 融合方案 §1.2 `AuthorWorkflowSource`，只置于现有 context.author_workflow_source；普通消息无此字段兼容。选择引用直接来自 workflow item.selection_source，null时不提供来源操作；禁止前端对提纲显示文本重算result_hash。候选审阅使用报告的 source_kind/source_id/source_hash/base_revision_id，不能从当前UI文字自行造引用。

- [ ] 前置：I02–I05及F01通过。RED：选O1后界面及发出的引用均为O1，O2后来成功不改作者选择；手改自然语言请求不改变所选引用。dirty候选不能送审，先保存工作副本，再针对服务端新hash选择。
- [ ] RED：报告针对候选C，点击引文打开C并定位正确offset，而非当前章Markdown；来源过期/删掉/切章时清空可执行选择并说明原因，不能回退“最新提纲”。失败/取消/unknown保留成果与本地稿。
- [ ] 运行 `npm --prefix frontend test -- src/features/agent/WorkflowSourceSelection.test.tsx src/features/agent/Composer.test.tsx src/features/agent/DraftCandidateReview.test.tsx src/features/agent/ChapterReviewReport.test.tsx src/features/agent/Artifacts.test.tsx`。
- [ ] 选择只填入可编辑自然语言和有界引用：“基于所选提纲起草”“审阅所选候选”；由作者点击发送进入现有模型循环。显式显示源标题/版本/是否过期，收到409保留请求文字并要求重新选择，不自动换源重发。
- [ ] narrative候选继续使用现有段落合并域；通用Artifact只有当服务端明确暴露候选关系才能跳同一审阅面。无关系时保留原类型的审阅路径和能力说明，不能构造伪候选或把lineDiff称逐段合并。共享状态文案/操作组件，不重写diff算法。
- [ ] 两类面板均显式展示“未采用/已保存工作副本/来源过期/等待核实”，unknown隐藏普通重试；采用继续由已有授权/CAS路径完成，并受F01正文dirty门约束。审阅结果可选问题生成新候选，不自动覆盖旧候选或正文。
- [ ] GREEN 同命令。F09与融合 I06验证真实冻结prompt中的O1/C，不把服务mock中的漂亮UI当后端已接入。

## Task F09：专项浏览器门与 Luna 交付

**Files:** 新增 `frontend/browser-tests/frontend-workflow-entry.spec.ts`；扩展既有 `chapter-task-panel.spec.ts`、`chapter-review-revision.spec.ts`、`novel-workflow.spec.ts` 的受影响场景；更新 `docs/DEVELOPMENT.md`，只对通过判据勾选本计划和原身份同步任务。

- [ ] 浏览器 RED/GREEN 均通过项目 Playwright 自建临时 vault；先build保证src摘要门有效。Windows解释器显式传入：

```powershell
$env:STORYIDE_PYTHON = (Resolve-Path .venv\Scripts\python.exe).Path
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser -- frontend-workflow-entry.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts
```

- [ ] 验证三项已有复现：人工合并刷新/重开不丢；A任务+B面板不冒称B引用有效；空B手写保存立即更新本章状态。断言真实文字、章ID、revision，不只按钮存在。
- [ ] 验证入口：bootstrap失败retry、task-list失败retry、已有任务无选中、新项目零章节、设置导航保留未保存输入、reload恢复、无provider手写。重复恢复/切项目SSE仍每会话一个。
- [ ] 验证同步：暂停→只读查回执→合法promotion一次→继续输入保存；unknown/legacy无证明仍暂停并可比较。中文IME composition期间回执不丢字，selection/scroll/undo保留，marker promotion不进入dirty自动重存循环。
- [ ] 验证完整融合链：选O1→真实测试worker起草→保存候选人工稿→审该hash→引用定位候选→确认问题→新修稿候选→逐段合并→手工采用。失败/取消/timeout/来源变化/跨项目都要留下可恢复入口；使用桩不称真实模型质量验收。
- [ ] 在1280×720、768px及窄屏检查入口可见/不遮编辑区；键盘完成菜单、表单、retry、关闭/重开、引用定位与审阅。截图来自真实浏览器，记录路径与测试条件，不画示意图冒充验收。
- [ ] 运行全局 `npm --prefix frontend run test:browser`，比较执行前后的失败名集合；不能删除/跳过既有失败来让门变绿。无关失败单独列明，受影响路径未通过则本计划不关闭。
- [ ] 文档交接注明每个任务结果、RED/GREEN命令和退出码、全局失败集合、后端接口版本、截图、未闭合项、未授权真实Provider。提交/推送仅按执行时授权，审阅当前diff再分范围暂存，不把别人WIP带入。

## 完成判据

- [ ] 编辑内容经刷新/切换/关闭/保存迟到/同步promotion仍可证明保留；覆盖采用受到本地dirty门保护。
- [ ] 当前所选章、任务绑定章、资料预览、成果来源和引文定位一致可辨。
- [ ] 保存后章节面板及时重读；unknown不会形成假已保存状态。
- [ ] 暂停保存有真正查询与冲突处理入口，并且不能无证据解除。
- [ ] 启动失败可重试，导航实际切换且不丢设置草稿，reload恢复经过项目/任务验证。
- [ ] 手工章节准备不依赖模型；成果分页/定位及作者来源引用实际接到融合接口。
- [ ] 专项浏览器判据通过，整体门的失败如实记录；没有自动生成/采用，也没有真实Provider质量结论。

## 给 Luna 的执行提示词

> 当前本计划按 DEV-20261004-038 暂时搁置，请勿执行 F01–F09。作者明确“蓝图”入口与“交付”的关系后，先修订本计划和依赖表再恢复实施。恢复后逐任务 RED/GREEN；F02 接续现有身份同步 Plan B Task6/7，不另建保存链路。保留其他 WIP，不重做已完成资料类型/兼容入口；实际结果只写开发档案。未授权不调用真实 Provider、不写 live vault、不推送。

# 故事资料旧兼容条目入口实施计划

> **For agentic workers:** 使用 executing-plans 技能逐项实施。每项先写失败测试并确认 RED；每次改动只落在对应模块，不并行改写详情组合器与各专用记录模块。

**Goal:** 让旧 event/thread/fact 兼容详情可直达正确的专用管理区，同时保留旧资料原身份且不创建错误关联。

**Architecture:** 纯展示策略把三种旧 kind 映射到管理区标识；EntityDetailPanel 只呈现入口并发出回调，StoryPanel 负责导航。专用领域面板继续拥有自己的数据和写入流程，本次不加后端字段、迁移表或通用编辑器。

**Tech Stack:** React、TypeScript、Vitest、现有 StoryPanel 状态与专用面板。

## 全局约束

- `2026-10-04-story-material-type-profiles.md` 的专项验证见 DEV-20261004-035；作者在知悉项目级 browser gate 仍有 19 项失败后，明确要求启动本计划。此指令只授权本计划的窄范围导航实现，不代表那些失败已解决，也不把项目级 gate 记为通过。
- 保留所有现有工作树改动，不 reset、checkout、clean、暂存、提交或推送。
- `world`、`character`、`organization`、`faction`、`place`、`location`、`term`、`world_rule`、`object`、`item` 不在本计划改动范围内。
- 旧兼容 kind 与专用记录不能按名称推断为同一条；不自动转换、合并、复制或删除。
- 模块职责：presentation policy 只映射；EntityDetailPanel 只显示并委托；StoryPanel 只负责跨面导航；事件/故事线/事实模块维持自己的读写职责。
- 不改 Python、数据库、API、Markdown 同步、profile 字段或专用记录的数据合同。

---

### Task 1: 为兼容类型定义显式管理区目标

**Files:**

- Modify: `frontend/src/features/story/entity-presentation-policy.ts`
- Test: `frontend/src/features/story/entity-presentation-policy.test.ts`

**Interface:**

```ts
export type LegacyEntityManager = 'events' | 'threads' | 'facts';
```

在 `EntityPresentationPolicy` 增加 `legacyManager: LegacyEntityManager | null`。`event`、`thread`、`fact` 分别映射到 `events`、`threads`、`facts`；其余十种 kind 和 unknown policy 均为 `null`。策略仍为纯数据，不引入组件、状态或资料字段。

- [x] 增加断言：三种 legacy kind 的目标分别正确；其余十种及 unknown 不提供目标。
- [x] 运行 `npm --prefix frontend test -- --run src/features/story/entity-presentation-policy.test.ts`，确认新增断言先因缺少字段失败。
- [x] 实现 union 和策略映射；确认别名 `location`/`item` 仍映射原规范 policy 且目标为 `null`。
- [x] 重跑同一策略测试，预期全部通过。

### Task 2: 在只读详情中显示明确的管理区入口

**Files:**

- Modify: `frontend/src/features/story/EntityDetailPanel.tsx`
- Modify/Test: `frontend/src/features/story/StoryPanel.test.tsx`

**Interface:**

```ts
onOpenLegacyManager: (manager: LegacyEntityManager) => void;
```

当且仅当 `presentation.readOnlyCompatibility` 且 `presentation.legacyManager !== null` 时，详情显示相应中文 CTA：`打开事件面板`、`打开故事线`、`打开事实面板`。CTA 只能调用 `onOpenLegacyManager(manager)`，不能复用 `beginEdit`、`patchEntity`、`deleteStoryEntity` 或任何专用记录 create 函数。

- [x] 写三个 StoryPanel 用例：各自打开对应 legacy entity，点击入口后到达正确面板，并返回原详情。
- [x] 在每个用例中断言旧 entity 的 ID、kind、name、summary 未变，且没有调用实体 PATCH、专用记录创建或删除。
- [x] 运行单个 StoryPanel 回归用例，确认 CTA 不存在或导航未接线而失败。
- [x] 在 EntityDetailPanel 按 policy 渲染中文 CTA；按钮触发单一管理区回调，不引入 kind 字符串分支来决定具体数据行为。
- [x] 重跑三个 StoryPanel 用例，预期全部通过；继续验证 event/thread/fact 只读说明和删除入口保持原行为。

### Task 3: 由 StoryPanel 复用现有导航

**Files:**

- Modify: `frontend/src/features/story/StoryPanel.tsx`
- Test: `frontend/src/features/story/StoryPanel.test.tsx`

**Interface:**

```ts
const openLegacyManager = (manager: LegacyEntityManager) => {
  if (manager === 'events') {
    changeFace('threads');
    openProjectEvents(null);
    return;
  }
  if (manager === 'threads') {
    void openRelatedStoryline();
    return;
  }
  changeFace('facts');
};
```

- [x] 把 handler 作为 `onOpenLegacyManager` 传给 EntityDetailPanel。三个分支只导航到现有页面；不得传入旧 entity 名称去查找同名专用记录。

- [x] 测试事件 CTA 打开 `StoryEventsPanel`，故事线 CTA 进入既有 threads 面，事实 CTA 进入既有 facts 面。
- [x] 确认返回资料详情后旧条目仍能读取且未产生新的关系、事实、事件或故事线记录。
- [x] 运行 `npm --prefix frontend test -- --run src/features/story/entity-presentation-policy.test.ts src/features/story/StoryPanel.test.tsx`；策略与 StoryPanel 用例通过。
- [x] 运行 `npm --prefix frontend run typecheck` 与 `npm --prefix frontend run build`，记录实际结果。

## 完成标准

- 三个旧兼容类型各自有中文、可键盘访问的管理区 CTA；导航复用 StoryPanel 当前已有面板，不创建平行路由或工作台。
- 旧 entity 与专用记录仍明确区分，操作不会改写旧实体或生成推断映射。
- `entity-presentation-policy.test.ts`、StoryPanel 聚焦用例、frontend typecheck 和 production build 都通过。
- 实施后在 `docs/DEVELOPMENT.md` 记录实测；更新计划索引，分清原资料档案计划验收与本计划验收。

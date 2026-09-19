# StoryIDE Agent 核心收口 Spec

日期：2026-09-10

状态：实施中

> 当前实施说明：默认 `ask_story_direction` 已收口为 Agent 生成的本章故事走向问题，并通过 durable deferred interaction 等待作者回答；本文早期的“选卡后才能进入方向”流程仅保留为历史卡组兼容语义。详见 [`2026-09-16 Agent 故事走向问题卡重构计划`](../plans/2026-09-16-agent-story-direction-cards-plan.md)。

## 1. 目标

本次只收口已经存在的 StoryIDE 能力，不增加新的产品面。最终产品模型必须是：

```text
编辑器是工作中心
Agent 是全局任务编排入口
故事走向问题、上下文、生成、候选应用、交付是 Agent 可调用的工具
所有正文和正典写入仍需作者确认
```

本次实施必须解决上一轮审计确认的六个阻断：

1. Agent 不能只做关键词路由，必须能够保存并展示一个可继续执行的工作流计划。
2. 方向、大纲、草稿和连续性审阅结果必须在 Agent 内可读、可定位、可继续操作。
3. narrative run 必须支持查询、取消、重试和未知结果的真实表达。
4. 上下文来源必须能从 Agent 结果定位回编辑器或对应故事对象。
5. 旧 Director 表面、状态和完整表单不能继续与 Agent 并存。
6. Agent 对话框必须隔离焦点，移动端屏幕外的侧栏不能继续参与 Tab 顺序。

## 2. 非目标

- 不接入新的模型供应商。
- 不实现多人协作、云端同步、Tauri 发布或多 Agent 并行。
- 不让模型自动写入正文、正典、章节状态或 Story Commit。
- 不重写现有 Markdown 编辑器。
- 不新增第二套 Story 工作台。

## 3. 核心交互契约

### 3.1 Agent 消息

每条 Agent 消息仍然是一个用户消息和一个 assistant tool result，但 result 必须包含统一字段：

```json
{
  "tool_name": "generate_outline",
  "status": "succeeded",
  "result": {},
  "workflow": {
    "id": "workflow_xxx",
    "stage": "outline",
    "status": "awaiting_author",
    "next_actions": ["generate_draft", "review_continuity"]
  },
  "author_confirmation_required": false,
  "context": {
    "fingerprint": "...",
    "revision_id": "...",
    "sources": []
  }
}
```

### 3.2 工作流

工作流是轻量、项目隔离、会话内可恢复的状态描述，不引入第二个任务存储。最小阶段为：

```text
plan → read_chapter → ask_story_direction(question + options) → await_author_answer → direction → outline → draft → check → await_author_confirmation → applied/delivered
```

Agent 可以自动推进无歧义的读取和生成准备动作，但以下动作必须保留作者确认：

- 应用作者回答后的方向到后续生成。
- 应用草稿。
- 草稿转章节。
- 应用人物、世界、关系候选。
- 创建交付物。

为了保证结果可审阅，生成任务可以自动入队和轮询，但不能自动应用到正文或正典。

### 3.3 工具结果展示

Agent 结果必须按工具类型显示：

- `ask_story_direction`：Agent 基于本章生成一个故事走向问题和 2–4 个选项，等待作者选择或自由回答后继续方向生成。
- `generate_direction`：方向正文、输入卡片、上下文来源、继续生成大纲。
- `generate_outline`：大纲节点、上下文来源、生成草稿。
- `generate_draft`：候选正文、风险、基础 revision、审阅和应用入口。
- `review_continuity`：finding、严重度、来源、定位和重试入口。
- `check_delivery`：阻断项、警告、章节列表和交付入口。
- `search_project` / `get_current_context`：结果来源必须可打开。

### 3.4 任务状态

前端必须原样表达 `queued`、`running`、`succeeded`、`failed`、`canceled`、`outcome_unknown`、`stale`。

每个运行任务提供：

- 查看结果。
- 取消运行中的任务。
- 使用原 `run_id` 重试失败、过期或未知结果。
- 重新生成时显示新的运行 ID和输入 fingerprint。

## 4. 数据和 API

### 4.1 Agent 工具

保留现有工具，新增一个轻量 `plan_workflow` 工具；它只生成工作流计划，不修改故事数据。生成工具返回统一 workflow 元数据。

新增 Agent façade：

```text
POST /api/agent/sessions/{session_id}/messages
POST /api/agent/runs/{run_id}/cancel
POST /api/agent/runs/{run_id}/retry
```

Agent façade 必须复用 `NarrativeStore.cancel_run()` 和 `NarrativeStore.retry_run()`，不能复制任务状态机。

### 4.2 上下文来源

统一使用 `path` 表示 Markdown 文件路径，使用 `source_id` 表示故事对象身份。前端打开行为按类型分派：

- `path` 存在：打开文档。
- `source_id` 为 `entity:*`：打开人物/世界对象。
- `source_id` 为 `chapter:*`：打开章节。
- 无可定位路径：显示“仅作上下文来源”，不伪装成可点击按钮。

### 4.3 作者控制

`apply_draft` 和 `promote_draft_to_chapter` 继续使用 preview → confirm 两阶段。确认卡片必须显示标题、目标章节、基础 revision 和风险。确认后只更新目标对象，不隐式提交额外候选。

## 5. UI 结构

### 5.1 唯一 Agent 表面

- 全局右侧 Agent 入口保留。
- 编辑器内 Agent 入口只打开同一 Agent 会话。
- 编辑器内“本章上下文”保留，作为编辑器专属 inline region。
- Task Dock 只保留候选、任务摘要和交付状态，不再包含 Director 入口或 Director 表单。
- 删除旧 Director 的完整 DOM、状态和方法。

### 5.2 对话框可访问性

- `role=dialog`、`aria-modal=true` 和可读标题保留。
- 打开时记录真实触发元素并聚焦输入框。
- Tab 和 Shift+Tab 在 Agent 内循环。
- Escape 关闭并恢复触发元素焦点。
- 移动端打开 Agent 时背景应用设置 `inert` 或等价的不可聚焦状态。
- Agent 消息历史不是整块 live region，只让最新状态进入 `role=status` 或 `role=alert`。
- 重复列表不得产生重复 DOM id。

### 5.3 主题和触控

- 关键按钮、任务操作、确认操作至少 44×44px。
- 图标栏可使用紧凑尺寸，但必须有明确 tooltip、aria-label 和 focus ring。
- 所有语义色必须通过主题 token 提供，不能让全局 `.text-white` 覆盖语义背景。
- 13 个已提供主题均须通过文本 4.5:1、交互组件 3:1 的对比度门槛。

## 6. 验收标准

### Agent 工作流

1. “开始本章创作”返回可继续的计划，而不是只返回一个关键词工具结果。
2. 抽卡后选择卡片，Agent 结果能继续进入方向、 大纲和草稿。
3. 方向、大纲和连续性审阅的实际结果在 Agent 中可见。
4. 任务失败、取消、未知和 stale 状态都能正确展示，并可使用原 run 重试。
5. 应用草稿和转章节均必须出现作者确认界面。

### 上下文和编辑器

6. Agent 上下文来源可以打开对应 Markdown、章节或故事对象。
7. 编辑器内本章上下文不丢失正文焦点、脏状态和当前 revision。
8. Task Dock 不再出现 Director 文案、入口或完整表单。

### 质量门槛

9. Agent 打开时焦点不能离开对话框，关闭时焦点恢复。
10. 390px 宽度无横向溢出，关键操作可触控。
11. 所有主题完成对比度检查。
12. 统一 Agent 的行为、结果展示和失败路径均有浏览器回归测试。
13. Python、前端单测、类型检查、构建、浏览器回归和 Compose 校验通过。

# StoryIDE Agent-first 全面收口 Spec

状态：实施基线

日期：2026-09-10

> 2026-09-16 语义修订：默认 Agent 卡片流程已改为“读取本章 → 生成故事走向问题 → 作者回答 → 恢复继续”。本文早期的静态卡组、选卡/锁卡/替换卡描述仅适用于兼容历史 API 和旧项目数据，不再是模型默认工作流；以 [`Agent 故事走向问题卡重构计划`](../plans/2026-09-16-agent-story-direction-cards-plan.md) 为当前实施基线。

## 1. 目标

把 Agent 从“统一入口”提升为真正的故事创作编排层，并消除 Agent、AI 导演、任务坞和上下文抽屉之间的重复能力。编辑器仍然是写作中心，Agent 负责理解当前上下文、调用工具、呈现结果和推动作者确认。

本轮范围覆盖：

- Agent 连续上下文和会话切换；
- 卡片、检索、交付、生成、连续性检查和草稿应用的闭环；
- 旧 Director 收敛为 Agent 的工具结果，Task Dock 只保留任务状态；
- 草稿转章节和草稿应用的作者确认边界；
- Agent 抽屉的键盘、屏幕阅读器、移动端和焦点行为；
- 默认主题对比度、触控尺寸、空状态和错误状态；
- 初始化请求和重型前端依赖的延迟加载；
- 自动化测试、浏览器回归和审计基线。

## 2. 不变原则

1. Markdown 是正文和资料的可读源；结构化 Story 状态继续由现有 Story 服务拥有。
2. Agent 不得静默修改正文、正典、项目设置、revision 或交付物。
3. 生成、应用、提交和草稿转章节都必须有明确的作者确认。
4. 所有 Agent 数据和工具查询都必须带 `project_id`，禁止跨项目泄漏。
5. Task Dock 不再承载第二套 AI 对话，只显示运行状态、阻塞项和跳转。
6. Provider 不可用、超时、取消、stale、无效输出和未知结果都必须保留为显式状态。

## 3. 目标信息架构

```text
左侧资源栏：文件、搜索、故事对象
中央编辑器：正文、章节状态、紧凑 Agent 快捷入口
右侧 Agent：会话、当前上下文、工具结果、下一步动作
底部 Task Dock：任务状态、审阅数量、阻塞提醒、打开 Agent
```

### 3.1 Agent 入口

- 全局右侧中部入口继续存在；编辑器中的 Agent 按钮只打开同一 Agent 并预填意图。
- 移动端 Agent 使用 `role="dialog"`、`aria-modal="true"`，打开后聚焦输入框，关闭后恢复触发按钮焦点。
- Agent 面板顶部显示当前项目、页面、文档、章节、revision 和会话选择器。
- 会话列表支持切换、新建和归档；切换项目时清空旧项目会话状态。

### 3.2 Task Dock

- 保留任务坞的摘要、运行中、失败、stale、候选和交付阻塞状态。
- 移除或隐藏完整 Director 表单和重复卡片操作。
- “AI 导演”“抽卡”“继续生成”统一改为打开 Agent，并传递明确的 intent 和参数；故事走向工具统一命名为 `ask_story_direction`。
- 已存在的历史任务仍可跳转到 Agent 消息或任务详情。

## 4. Agent 数据和工具契约

### 4.1 会话上下文

每次 `ask_agent` 必须携带：

- 最近最多 12 条同会话消息；
- 当前页面、文档、章节、选中文本、revision；
    - 当前 `story_direction` 问题、作者回答和未完成任务；历史卡组只在作者明确查询时加入；
- ContextBuilder 来源 manifest 与 fingerprint；
- 前一工具的结构化结果摘要。

历史消息只作为当前项目会话的模型输入，不作为跨项目记忆，也不覆盖最新 revision。

### 4.2 工具

```text
get_current_context
search_project
ask_story_direction
generate_direction
generate_outline
generate_draft
review_continuity
get_task_status
check_delivery
promote_draft_to_chapter
apply_draft
```

读工具无需确认；生成工具只能产生 staged 结果；变更工具必须返回 `author_confirmation_required: true`，由 UI 明确展示确认动作。

### 4.3 工具结果展示

- 检索：展示结果标题、来源、匹配片段和打开文档动作。
- 上下文：展示来源、revision、fingerprint 和重新检索动作。
- 故事走向问题：展示 Agent 基于本章生成的问题和 2–4 个选项，支持作者选择或自由回答并恢复任务；旧卡组动作只保留兼容 API。
- 生成任务：展示 queued/running/succeeded/failed/stale/canceled，并可查看任务结果、重试或取消。
- 连续性检查：展示 findings、严重度、来源和定位动作。
- 交付预检：展示阻塞项、警告、可下载交付物和跳转动作。
- 草稿：展示候选正文、应用草稿、拒绝和转章节动作。

## 5. 后端契约

- `AgentService.reply` 构建有界历史上下文，避免无限增长。
- 工具调用记录使用统一状态转换，状态变化可查询。
- 新增 Agent 工具路由或在现有 Story 路由上提供安全的 Agent façade，不复制 NarrativeStore 状态。
- `promote_draft_to_chapter` 复用 `/api/story/drafts/promote`，但由 Agent 返回确认卡片。
- `apply_draft` 复用现有候选应用能力，执行前验证 chapter revision、candidate status 和 project_id。
- 任务结果查询复用现有 durable job/narrative run 状态，未知结果不得映射为成功。

## 6. UI 质量要求

- 增加 `<main>` 地标，编辑器、故事工作区和 Agent 均有稳定语义区域。
- 所有可见输入有 label 或 aria-label；文档标题输入必须有可读名称。
- 默认主题下正文、按钮和链接达到 WCAG AA：普通文本至少 4.5:1。
- 关键触控目标不小于 44×44px；紧凑图标按钮至少 24×24px，并提供可见 focus ring。
- 删除空 `src` 图片，二维码只在 URL 已生成后挂载。
- 不新增装饰性渐变、侧边粗色条或无意义动效；减少自定义滚动条。

## 7. 性能要求

- 首屏只加载编辑器必需依赖；MathJax、vis-network、非核心 Highlight.js 语言按需加载。
- 故事数据请求必须避免同一资源的重复请求，优先批量或缓存。
- Agent 打开不应触发全量工作区重新加载。
- 建立首屏资源和 API 请求基线，浏览器回归记录桌面和移动端加载时间。

## 8. 验收标准

1. 同一 Agent 会话能够理解上一轮消息、选卡结果和当前任务状态。
2. Agent 可完成“读取本章 → 生成故事走向问题 → 作者回答 → 恢复生成方向/任务结果”的闭环；作者已有明确方向时不必先回答问题。
3. Agent 可完成“生成草稿 → 审阅 → 应用草稿/转章节”的作者确认闭环。
4. Task Dock 不再显示第二套完整 AI Director 表单。
5. 搜索、交付和连续性结果在 Agent 内可读、可定位、可继续操作。
6. 4174 浏览器页面在桌面、390px 移动端、键盘和深色主题下通过回归。
7. Agent 打开/关闭焦点、ARIA、标签、对比度和触控尺寸通过自动检查。
8. Python、前端单测、类型检查、构建、浏览器回归和 Compose 校验全部通过。

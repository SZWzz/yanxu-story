# StoryIDE Agent-first 实施计划

对应 Spec：[`2026-09-10-storyide-agent-first-spec.md`](../specs/2026-09-10-storyide-agent-first-spec.md)

## Phase 0：权威模型和回归基线

- 增加 Agent 数据/工具契约测试；
- 写入项目 Spec，并将现有 AI 导演解释为 Agent 工具编排能力；
- 保留已有故事 API，禁止建立第二套叙事状态。

## Phase 1：Agent 后端基础

- 新增项目隔离的会话、消息、工具调用存储；
- 新增会话列表、会话详情和发送消息 API；
- 建立统一上下文快照；
- 接入读取工具、抽卡工具和交付预检工具；
- 复用 `ContextBuilder`、`NarrativeStore` 和 `DurableJobService`。

## Phase 2：全局 Agent UI

- 在应用壳右侧中部增加固定 Agent 入口；
- 增加响应式 Agent drawer；
- 增加会话、消息、上下文 chips、工具结果和错误状态；
- 编辑器快捷按钮打开同一 Agent 并预填意图；
- 旧故事浮层作为兼容 fallback 保留至浏览器回归完成，再关闭重复入口。

## Phase 3：抽卡工具化和任务闭环

- Agent 消息流显示结构化卡片组；
- 卡片选择、锁定、替换回写现有 NarrativeStore；
- 选卡后提供方向、大纲和草稿的下一步动作；
- provider 任务沿用现有 durable job 状态，不伪造同步成功。

## Phase 4：上下文和工作区收口

- Agent 展示当前章节、来源、人物、关系、revision 和诊断；
- 让现有本章上下文成为 Agent 的可展开区域；
- 底部 Task Dock 只保留任务摘要和跳转；
- 去掉独立 AI 导演的重复入口。

## Phase 5：文档工作流和交付

- 章节/草稿类型标识和创建入口；
- 草稿转章节的作者确认流程；
- Agent 调用交付预检并深链到阻断项；
- 完善无项目、无章节、无模型、切换项目和 stale 状态。

## Phase 6：完全收口

- Python 全量测试；
- 前端 typecheck、unit、build；
- 浏览器桌面/移动回归；
- 文档、locale、缓存版本和 diff 检查；
- 记录未验证环境，不把 Docker daemon 或真实 Provider 缺失伪装成通过。

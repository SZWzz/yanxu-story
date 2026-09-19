# StoryIDE Agent-first 产品与技术 Spec

状态：实施基线

日期：2026-09-10

## 1. 结论

StoryIDE 的唯一 AI 产品入口是全局 Agent。故事走向提问、检索、故事设定分析、方向、大纲、草稿、连续性检查和交付预检都是 Agent 可调用的工具；它们不再作为并列的 AI 工作区存在。

Agent 是项目工作流的编排层，不是一个可以直接修改正文或正典的自由聊天框。所有生成结果都必须以候选、走向问题、任务结果或待确认动作返回。

## 2. 现有能力复用边界

本轮不重写已有故事领域能力，直接复用：

- `ProjectContext` 和 `project_id` 隔离；
- `ContextBuilder`、词法/CJK RAG 和来源清单；
- `NarrativeStore` 的卡片集、叙事运行、草稿候选和 stale 检查；
- `DurableJobService` 的排队、取消、重试和未知结果；
- 章节 revision、Story Commit、审阅、备份和交付接口。

Agent 层只新增统一的会话、消息、工具调用和上下文快照，不复制上述领域状态。

## 3. Agent 范围

### 3.1 全局入口

- 所有主要页面都可以从右侧中部打开 Agent；
- 编辑器的“询问本章走向”“分析本章”等按钮只是预填意图的快捷入口；
- 当前页面、当前项目、当前文档、当前章节和选中文本自动形成默认上下文；
- 同一项目内可以有多个会话；切换项目后不展示原项目会话和故事来源；
- 无项目时只提供产品使用帮助，不读取故事数据。

### 3.2 工具权限

| 层级 | 行为 | 是否需要确认 |
| --- | --- | --- |
| read | 查询项目、章节、实体、关系、来源、诊断 | 否 |
| generate | 生成章节走向问题、方向/大纲/草稿、分析和审阅 | 不写正典，但结果必须 staged 或等待作者回答 |
| mutate | 应用草稿、提交设定、转为章节、创建 revision、生成交付物 | 是 |

### 3.3 首批工具

```text
get_current_context
search_project
ask_story_direction
generate_direction
generate_outline
generate_draft
review_continuity
check_delivery
promote_draft_to_chapter
apply_draft
```

本轮首先落地 `get_current_context`、`search_project`、`ask_story_direction` 和 `check_delivery`，其余工具沿用既有叙事接口逐步挂接。

## 4. 数据契约

Agent 数据属于项目辅助状态，不属于 Story Commit 正典，但必须随项目删除清理，并且所有查询都带 `project_id`。

### 4.1 会话

```text
agent_sessions
  id
  project_id
  title
  status: active | archived
  created_at
  updated_at
```

### 4.2 消息

```text
agent_messages
  id
  project_id
  session_id
  role: user | assistant | system
  content_json
  context_snapshot_json
  created_at
```

### 4.3 工具调用

```text
agent_tool_calls
  id
  project_id
  session_id
  message_id
  tool_name
  arguments_json
  status: queued | running | succeeded | failed | stale | canceled
  result_json
  error_json
  created_at
  updated_at
```

上下文快照至少包含 `page`、`note_path`、`chapter_id`、`revision_id`、`selection`、`scope`、`fingerprint` 和来源 manifest。快照用于解释和审计，不能作为跨项目记忆。

## 5. 本章故事走向问题契约

`ask_story_direction` 是 Agent 面向作者的 durable deferred interaction，不是本地固定卡组生成器。Agent 必须先读取当前章节和相关故事上下文，再根据本章实际内容生成一个问题和 2–4 个不同走向。工具接收：

```json
{
  "chapter_id": "...",
  "question": "这一章接下来要让谁先做出不可逆的选择？",
  "options": [
    "让林默追查灯塔",
    "让顾遥先说出真相"
  ]
}
```

服务端只校验章节归属、问题长度和选项边界，然后暂停运行并返回 `story_direction` 交互元数据：

- `chapter_id`；
- Agent 生成的 `question`；
- Agent 生成的 `options`；
- durable `tool_call_id`，用于刷新、断线后恢复和把作者回答传回同一轮 Agent。

作者可以点击一个选项，也可以输入自己的方向。恢复后的 Agent 把答案作为当前任务约束继续，不重复询问同一个问题。方向、大纲和草稿可以直接使用作者明确给出的 `author_instruction`，不再强制依赖静态卡片。旧 `card_set/cards` API 仅为历史项目和兼容调用保留，不是默认 Agent 流程。

## 6. UI 结构

最终工作区为：

```text
左侧：项目资源、章节、资料、故事对象
中央：编辑器或当前工作页面
右侧：全局 Agent
  ├─ 当前上下文
  ├─ 会话消息
  ├─ 工具结果/故事走向问题/候选
  └─ 输入与快捷动作
底部：只保留轻量任务状态，不承载第二套 AI 工作区
```

旧的独立 AI 导演、独立上下文浮层和编辑器内完整上下文抽屉逐步收口到 Agent。编辑器保留紧凑的章节状态条和快捷按钮。

## 7. 作者控制与失败状态

- Agent 不得静默修改 Markdown、正典、项目设置或 revision；
- Provider 未配置、超时、无效输出、取消、未知结果和 stale 必须分别显示；
- 工具调用失败时保留用户消息和上下文快照，可重试；
- 当前章节 revision 变化后，旧卡片和旧生成结果不可应用；
- 所有工具结果可查看来源和下一步，不把内部 JSON 直接当作作者界面。

## 8. 文档类型收口

- 章节：有章节 metadata、revision、顺序和交付资格；
- 草稿：普通写作文档，不进入章节顺序和交付；
- 草稿转章节：保存原文、创建章节 metadata 和首个 revision，不复制正文；
- Agent 可以建议转换，但转换必须由作者确认。

## 9. 验收标准

1. 在编辑器、人物页和项目概览都能打开同一个 Agent 入口。
2. Agent 会话和消息按项目隔离，切换项目不会残留上一项目上下文。
3. 在编辑器输入“继续本章，先问我故事走向”会让 Agent 读取章节后调用 `ask_story_direction`，结果以本章故事走向问题卡显示。
4. 作者选择或输入方向后，Agent 能从 durable history 恢复并继续；作者明确给出方向时不需要先选卡。
5. Agent 可以返回当前上下文来源和交付预检结果。
6. 无模型时抽卡、检索和确定性检查仍可用；需要模型的工具显示明确的 provider 状态。
7. 旧故事上下文和底部任务状态不再形成第二套 AI 对话入口。
8. Python、前端类型、单元、浏览器、构建和 diff 检查全部通过。

# Agent 叙事卡片 Schema Spec

日期：2026-09-10
状态：兼容历史静态卡组；Agent 故事走向问题已实施

> 当前默认 Agent 流程中的“卡片”是一个由 Agent 生成的本章故事走向问题，不再创建固定类型和 seed 驱动的卡组。本文的 `card_schema` 仅保留给历史 `card_set/cards` API、旧项目数据和兼容渲染；新的 `ask_story_direction` 使用 durable question interaction，见 [`StoryIDE Agent-first spec`](2026-09-10-storyide-agent-first-spec.md) 第 5 节。

## 1. 响应契约

历史 `card_set` 查询结果与旧版 `plan_workflow` 结果包含：

```json
{
  "card_schema": {
    "version": 1,
    "kind": "narrative_card",
    "layout": {"mode": "responsive-actions", "min_action_width": "5rem"},
    "fields": [
      {"id": "title", "role": "title", "source": "title"},
      {"id": "type", "role": "meta", "source": "type", "translation_prefix": "story.card_type_"},
      {"id": "premise", "role": "body", "source": "premise"}
    ],
    "actions": [
      {"id": "select_card", "label_key": "story.select_card", "selected_label_key": "story.card_selected", "variant": "outline"},
      {"id": "lock_card", "label_key": "story.lock_card", "locked_label_key": "story.unlock_card", "variant": "outline"},
      {"id": "replace_card", "label_key": "story.replace_card", "variant": "secondary", "disabled_when": ["locked"]}
    ]
  }
}
```

`source` 只允许读取当前卡片 payload；`translation_prefix` 用于把枚举值映射到本地化文案。动作 `id` 是稳定 API id，不代表客户端一定支持执行。

## 2. 客户端行为

- 字段由 schema 顺序渲染，未提供的值不生成空节点。
- 动作由 schema 顺序渲染，但必须通过客户端 handler registry；未注册动作不展示。
- `disabled_when` 支持 `locked`、`selected`、`not_selected`，并叠加 Agent/工作流 busy 状态。
- 卡片选中态使用状态属性和主题 token 表达，不再在模板中内联拼接卡片三按钮布局。
- 旧消息没有 `card_schema` 时使用兼容 fallback；新消息不依赖 fallback。
- `story_direction` 问题卡直接显示 Agent 的问题和 2–4 个选项；选项和自由回答共用 durable interaction，不显示原始参数 JSON。问题工具名为 `ask_story_direction`。

## 3. 验收标准

- 后端历史卡片集响应含版本为 1 的 `card_schema`，且字段/动作顺序稳定。
- `ask_story_direction` 产生 `story_direction` deferred interaction；问题和选项来自 Agent 的工具参数，不来自固定 seed 模板。
- 前端模板不存在卡片动作的逐个硬编码 click 处理或固定三列布局。
- 卡片类型显示本地化文案；锁定后替换按钮不可用。
- Agent 仍可在没有当前章节时全局打开，且本次变更不调整该行为。

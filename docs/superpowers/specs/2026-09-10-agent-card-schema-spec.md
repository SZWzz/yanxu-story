# Agent 叙事卡片 Schema Spec

日期：2026-09-10
状态：已实施

## 1. 响应契约

`draw_cards` 与 `plan_workflow` 的结果包含：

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

## 3. 验收标准

- 后端卡片集响应含版本为 1 的 `card_schema`，且字段/动作顺序稳定。
- 前端模板不存在卡片动作的逐个硬编码 click 处理或固定三列布局。
- 卡片类型显示本地化文案；锁定后替换按钮不可用。
- Agent 仍可在没有当前章节时全局打开，且本次变更不调整该行为。

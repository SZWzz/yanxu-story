# StoryIDE Agent-first 设计清理计划

日期：2026-09-16  
状态：已实施（focused GREEN；全量门禁待本轮结束执行）

## 决策

StoryIDE 的产品中心仍是编辑器，Agent 是围绕当前编辑上下文运行的任务层。固定卡组和独立 Director 不再是当前创作流程；卡片语义收口为 Agent 根据本章内容生成的故事走向问题。

作者动作拆成三类：

1. Agent 问题：作者回答故事走向问题，恢复同一个 durable interaction。
2. 工具授权：`ask`、`auto`、`full` 在 Agent 对话内完成，不复制到“待审阅队列”。
3. 候选/正典控制：草稿、设定候选和 proposal 在 Story Control 中应用或放弃；正典变化记录 Story Commit。

## 本轮清理

### Agent 工具面

- 新增模型可见的 `ask_story_direction`。
- 保留 `draw_cards`、`list_story_card_sets` 和 `get_story_card_set` 作为历史兼容定义，但全部从模型工具列表隐藏。
- 旧卡组写工具继续保留 HTTP/内部 handler，避免破坏历史数据和备份恢复。
- Loop guard 对新旧故事走向工具都执行“先检查上下文”的硬约束。

### 前端运行态与文案

- 删除 `storyWorkflow.cardSet`、`cards`、`run` 等没有渲染入口的死状态。
- 问题卡继续显示 Agent 的真实问题和选项，原始参数只保留在调试折叠区。
- 将“待审阅”产品文案改为“候选/暂存/作者控制”；授权提示保留在 Agent 对话，候选应用保留在 Story Control。
- 删除固定卡组和旧 Director 的未使用本地化键。

### 文档基线

- `PROJECT_PLAN.md`、0.3.2→0.4.0 计划和 Agent-first spec 改为当前依据。
- 早期最终产品 Spec、最终稳定化计划和旧卡组故障修复计划标记为历史，不再指导新增实现。
- 兼容 API、历史表和旧数据不删除，避免把“产品路径清理”误做成数据迁移或破坏性删除。

## 验收

- 模型工具列表包含 `ask_story_direction`，不包含旧卡组读写工具。
- Agent 先读取章节，再提出故事走向问题；作者回答后可从 durable history 恢复。
- 前端不再初始化或清理已废弃的固定卡组状态。
- UI 不再把授权和候选应用混称为“待审阅队列”。
- 历史 card-set HTTP/API、数据库表和备份格式保持可读。

## 明确保留

`NarrativeStore` 的 card-set 表、card-set HTTP 路由、narrative run 的旧 card 引用字段和兼容测试暂不删除。它们是迁移和历史项目可读性的边界，不代表 Agent 仍会使用固定卡组。

# Agent 故事走向卡重构计划

日期：2026-09-16  
状态：GREEN，已实施

## 背景

当前卡组由 `NarrativeStore._card_content()` 根据固定类型和 seed 生成。`seed` 只会轮换少量预设短句，`query` 和本章上下文不会真正改变卡片内容；同时方向、大纲、草稿被强制要求先选择卡片。结果是卡片既不像作者可用的创作选择，也让 Agent 在不需要选择时被迫走一套静态工作流。

## 产品决定

卡片的本质是 Agent 基于本章正文、故事设定和作者当前任务生成的“故事走向问题”：

```text
读取本章上下文
  → Agent 生成一个明确问题和 2–4 个不同走向
  → 以可恢复的问题卡呈现给作者
  → 作者选择一个走向或自由回答
  → Agent 将答案作为当前任务约束继续工作
```

卡片选择是可选的创作辅助，不是 Agent 运行的通行证。旧的卡组 API 和历史数据继续保留兼容，但不再作为 Agent 的默认生成路径。

## 实施范围

### 1. Agent 工具合同

- 新增只负责作者提问的 `ask_story_direction` 工具。
- 工具参数由 Agent 生成：当前章节、问题、2–4 个本章相关选项；服务端只做边界校验并以 durable deferred interaction 暂停。
- 元数据标记为 `story_direction`，前端显示为“本章故事走向”，而不是暴露原始工具参数。
- 静态 `create_story_card_set`、选卡、锁卡、替换卡等旧工具保留注册/API 兼容，但从模型可见工具集中移除。

### 2. Harness 与叙事运行

- 删除“方向/大纲/草稿必须先选卡”的系统提示。
- 增加规则：需要作者选择时先读上下文，再调用 `ask_story_direction`；作者已经给出明确方向时直接继续；恢复后不得重复提问。
- `NarrativeStore.create_run()` 允许没有 card set，保留显式卡片引用时的 revision 校验。

### 3. 前端交互

- 复用 durable question UI，但对 `story_direction` 使用专属标题和说明。
- 默认隐藏该问题的原始参数折叠区，避免把 Agent 内部结构误展示给作者。
- 快速选项继续写入同一个 deferred interaction，支持刷新、断线和恢复。

### 4. 文档与回归

- 更新 Agent-first 和卡片 schema 说明，明确卡片是 Agent 生成的走向问题。
- 添加工具合同、可选卡片运行、问题元数据和恢复链路回归。

## 验收标准

- Agent registry 暴露 `ask_story_direction`，不暴露旧静态卡片读写工具；`draw_cards` 仅作为隐藏兼容别名。
- `ask_story_direction` 产生 `story_direction` deferred interaction，问题和选项来自模型工具参数。
- 没有选卡时，direction/outline/draft 仍可创建并保留作者指令。
- 选择问题选项后，恢复 attempt 将答案传回 Agent，不产生第二个重复问题。
- 前端只显示问题和选项，不显示该类问题的原始参数。
- Python、前端类型检查、前端测试、浏览器回归和 `git diff --check` 全部通过。

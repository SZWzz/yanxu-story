# Agent 失败链路修复计划

日期：2026-09-15  
状态：已被 Agent-first 设计清理取代（历史故障证据保留）

> 这份计划记录的是旧静态卡组链路的故障修复过程，不再作为当前实现要求。当前故事走向协议是 `ask_story_direction`：Agent 先读取章节，再生成问题和选项；`draw_cards`、卡组读取和选卡工具只保留兼容入口，不进入模型工具列表。当前依据见 [`Agent-first 设计清理计划`](2026-09-16-agent-first-design-cleanup-plan.md)。

## 问题证据

本地 Agent 会话 `开始第一章的创作` 的 provider 凭据快照显示 `has_api_key=true`、来源为 `provider-file`，因此本次首因不是缺少 API key。

首个确定性失败发生在 `create_story_narrative_run`：章节草稿运行没有 `selected_card_id`，故事运行层按设计拒绝了未选卡的 draft。之后模型没有使用 `list_story_card_sets` 返回的真实卡片，而是生成了不存在的卡片名称，并提供了一个与工具前置条件冲突的“先不用卡”选项。恢复阶段最终以通用 `agent_failed` 呈现，原始运行时异常没有进入服务日志。

## 目标

1. 让 Agent 不再依赖静态卡组；需要作者决策时，根据真实章节上下文生成可恢复的故事走向问题。
2. 让“需要选卡”“恢复历史无效”“provider 失败”成为不同的可诊断状态。
3. 不绕过作者授权、不自动替作者选择卡片、不把失败伪装成候选或成功。

## 实施项

- 为 `NarrativeError` 增加 `narrative_card_required` / `narrative_card_invalid` 稳定错误码。
- 让工具失败向模型保留安全的领域错误码，禁止把 provider 原始 payload 或凭据带入工具结果。
- 将旧卡组读取和选卡工具降级为隐藏兼容接口，不再进入 Agent 工具目录。
- 在 harness instructions 中固定新叙事流程：读取章节上下文、调用 `ask_story_direction`（如确有歧义）、再创建 direction/outline/draft run。
- 将 PydanticAI 恢复历史契约错误映射为 `agent_resume_invalid`，并在服务日志记录异常类型与 traceback；公开事件仍只返回安全文案。

## 验收

- 聚焦叙事、Agent harness、durability、上下文预算测试全部通过。
- Python 全量、前端 typecheck/build/browser、静态检查通过。
- 真实 provider 复测只验证请求链路和上下文行为，不替代确定性测试；凭据不写入日志、项目数据库或事件。

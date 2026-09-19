# AI API 设置自动获取模型上下文窗口计划

日期：2026-09-16  
状态：已实施

## 目标

在全局 AI API 设置页显示当前 Provider/模型的上下文窗口，并在作者切换 Provider 或模型后自动从 Provider 的模型目录、provider-aware `models.dev` 注册表和非敏感缓存读取 `context_length`、`context_window` 等标准元数据。上下文窗口只作为非敏感模型能力元数据保存和展示，不进入项目数据或凭据。

## 当前问题

- 后端已经解析 Provider `/models` 返回的上下文元数据，但前端只有手动刷新模型列表才会请求，Provider/模型切换不会自动更新。
- 前端只从内存模型目录读取上下文窗口，重新打开设置页时没有回退到已保存的全局 `context_window`。
- 上下文提示位于模型字段下方，状态摘要没有明确的上下文窗口项，作者不容易确认当前请求预算依据。
- OpenCode Go 的 `/models` 可能只返回模型 ID；如果没有第二数据源，`deepseek-v4.1-flash` 等模型会错误地显示为未知。

## 实施方案

1. 在设置页的 AI API 区增加独立的上下文窗口状态项，并保留未知状态，不猜测 Provider 未提供的数值。
2. Provider 变更后重置模型草稿并自动加载该 Provider 的模型目录；模型变更后在缺少对应元数据时按需刷新目录。
3. 为模型目录请求增加请求序列保护，快速切换 Provider 时丢弃过期响应，不让旧 Provider 的元数据覆盖当前选择。
4. `storyModelContextWindow()` 优先使用当前选择的目录元数据，当前选择与已保存设置一致时回退到全局设置中已持久化的窗口。
5. 保持 Provider key 只通过现有凭据解析路径发送，模型目录响应只写入非敏感的模型/窗口元数据。
6. 按 Hermes 的 provider-aware 解析思路把 canonical provider 映射到 `models.dev`，使用用户级四小时缓存和 ETag；Provider 目录失败时仍可使用注册表的模型能力。
7. 在设置页提供显式上下文窗口覆盖，切换 Provider/模型清除旧覆盖，清空后恢复自动来源；手动值优先于自动刷新。

## 验收

- 设置页可见当前模型上下文窗口；可获取时显示值，Provider 未返回时显示明确的未知提示。
- Provider/模型切换会自动触发受控的模型目录读取；过期响应不会污染当前选择。
- 保存后的上下文窗口刷新设置页仍可见，Agent 使用的上下文预算语义不变。
- OpenCode Go 只返回模型 ID 时能显示 `models.dev` 来源的上下文窗口；Provider 目录不可用时能从注册表降级。
- 手动覆盖不会被后续 Provider/注册表刷新静默覆盖，且进程重启后仍被 Provider 工厂和 Agent 使用。
- Python UI、前端类型/单测/构建和浏览器回归全部通过。

## 实施结果

- 全局 AI API 设置增加状态摘要，显示状态、Provider、模型和上下文窗口；模型字段下方显示能力来源并提供手动覆盖。
- Provider 变更自动刷新模型目录，模型变更在需要时按需刷新；请求序列保护会忽略过期响应。
- 读取上下文窗口时优先使用手动覆盖，再使用当前目录元数据、`models.dev` 注册表元数据，并在相同 Provider/模型下回退到已保存的全局设置。
- `backend/ai.py` 增加 `models.dev` 内存/磁盘缓存和 `limit.context/limit.output` 解析；Agent 默认模型工厂同时使用持久化的上下文窗口和输出上限。
- `ui=83` 已同步到页面、Service Worker 和回归断言，避免旧脚本缓存遮蔽新交互。

### 验证结果

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Focused UI | `.venv/bin/python -m pytest -q tests/test_story_ui.py -k 'context_window_for_selected_model or story_map_has_one_ai_entry'` | **2 passed** |
| Python full | `.venv/bin/python -m pytest -q` | **268 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser context interaction | `npm --prefix frontend run test:browser -- --grep '设置页按工作区'` | **1 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check`; locale JSON parse | 全部通过 |

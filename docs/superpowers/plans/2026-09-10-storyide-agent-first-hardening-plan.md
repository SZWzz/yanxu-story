# StoryIDE Agent-first 全面收口实施计划

对应 Spec：[`2026-09-10-storyide-agent-first-hardening-spec.md`](../specs/2026-09-10-storyide-agent-first-hardening-spec.md)

## Phase 0：基线与失败测试

- 为会话历史、Agent 工具闭环、结果展示、草稿应用和 UI 可访问性增加失败测试。
- 记录当前 109 Python、19 浏览器回归基线和初始化请求基线。
- 不修改既有用户数据，不使用破坏性 Git 操作。

## Phase 1：Agent 会话和工具状态

- 为 `ask_agent` 增加有界历史上下文和结构化前一工具结果。
- 增加 Agent 工具清单、状态转换、任务状态查询和显式失败状态。
- 接入选卡、锁卡、替换卡、草稿应用和草稿转章节。
- 为变更工具统一返回作者确认协议。

## Phase 2：Agent 结果工作流

- 完善搜索、上下文、交付、连续性、生成任务和草稿结果组件。
- 增加来源打开、finding 定位、任务重试/取消和草稿确认动作。
- 增加会话列表、切换和归档入口。

## Phase 3：旧工作区收敛

- 将编辑器“抽卡”、AI Director 和任务坞入口改成 Agent intent。
- Task Dock 只保留摘要和任务状态，移除重复 Director 表单。
- 保留兼容深链，但不再维护第二套 AI 状态。

## Phase 4：可访问性和视觉系统

- 增加 main landmark、输入标签、dialog 语义、焦点恢复和 focus ring。
- 调整默认主题 accent 对比度，清理高风险硬编码 fallback。
- 统一按钮触控尺寸、状态色和错误呈现。
- 移除空二维码 src，修复空状态和错误状态。

## Phase 5：性能和响应式

- 延迟加载 MathJax、vis-network 和非核心高亮语言。
- 去重初始化 API 请求，记录请求数量和加载时间。
- 验证 390px、768px、1024px、1440px，覆盖 Agent、任务坞、编辑器和故事工作区。

## Phase 6：完全收口

- 运行 Python 全量、前端单测、类型检查、构建、浏览器桌面/移动回归。
- 运行 Compose config、JSON 校验、diff check。
- 更新 `docs/implementation/rebuild-progress.md`，记录结果和环境边界。
- 仅在所有验收条件通过后标记目标完成。

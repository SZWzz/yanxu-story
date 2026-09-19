# StoryIDE Agent Runtime：Beautiful UI 适配记录

日期：2026-09-14  
参考仓库：[`slev12397/beautiful-ui`](https://github.com/slev12397/beautiful-ui)  
本地固定参考版本：`/Volumes/etx/coding/beautiful-ui`，`ff0f74d`  
许可证：参考仓库声明 MIT；本项目只采用交互和视觉启发，不复制商业图标、远程媒体或第二套运行时。

## 采用的模式

| 参考模式 | StoryIDE 适配 | 安全边界 |
| --- | --- | --- |
| `ThinkingState` 的折叠阶段流 | `.agent-codex-trace`：排队、上下文、模型阶段、工具、审批、结果 | 只展示 allowlist 事件和有界摘要，不展示隐藏思考链 |
| `ToolChips` 的紧凑工具行 | 工具名、阶段 marker、短结果摘要 | 不透传原始 PydanticAI event、请求体或 headers |
| `ApprovalCard` 的内联决策区 | preview、source revision、affected、risks、批准/拒绝 | 作者显式决定；取消本次执行与永久拒绝提案保持分离 |
| `ContextCards` 的来源摘要 | 当前上下文入口、来源数、fingerprint/技术信息 | 默认不展开整段正文，项目隔离由服务端保证 |
| `PromptBar` / `ChatComposer` 的底部 composer | 固定输入区、附件/上下文动作、模型/推理控制和发送状态 | 202 创建后显示 queued/running，不能伪装为立即成功 |

## StoryIDE token 映射

- 页面与面板继续使用现有 `--bg-*`、`--text-*`、`--border-*`、`--accent-*` 和语义状态色。
- runtime card 采用单一 surface、hairline 边界和有限阴影；状态同时由文本、marker 和 tint 表达，不依赖颜色单独传达。
- provider、model、requested/effective reasoning 和 fallback 放在 metadata row，不抢占结果标题。
- trace 展开、状态切换和 composer feedback 尊重 `prefers-reduced-motion: reduce`。
- 桌面 Agent 作为右侧 pane/drawer，移动端保持可用的全屏层级，并保留键盘焦点、`inert` 和 `aria-busy` 语义。

## 明确排除

- 不引入 Next.js 服务端、Tailwind v4、`motion` 或参考仓库的 component registry；React + Vite 静态构建已按 2026-09-19 迁移计划作为唯一工作区的渐进底座引入。
- 不引入 `@central-icons-react` 或其他未经 StoryIDE 依赖/授权评估的图标包；继续使用现有本地图标资产。
- 不复制参考仓库的 `repeating-linear-gradient` 条纹背景、渐变文字、装饰性玻璃卡或远程占位图。
- 不把 harness 的 fake streaming/fake provider 作为生产数据来源；fake provider 仅用于独立浏览器回归夹具。
- 不把“thinking”作为逐字模型内部推理的暗示；产品文案统一使用“当前进度”“工具执行”“等待作者审批”和“安全摘要”。

## 本轮验证

- 实际页面确认静态脚本为 `/static/app.js?v=0.3.2&ui=58`，Service Worker precache 与 HTML 一致。
- PydanticAI runtime 浏览器夹具验证 completed trace、queued/running/ready/completed 阶段、刷新恢复、中文文案、无原始 payload/CoT 和 390px 无横向溢出。
- 失败、取消、审批、lease、unknown 和 reconcile 边界由 Python runtime/store/API 回归覆盖；legacy 默认模式保持不变。

## 2026-09-19 组件复用决策

`beautiful-ui` 声明 MIT 许可证，因此其组件源码、样式和交互模式可以复制、修改并集成到 StoryIDE；集成时保留原项目的版权与许可证声明。

本轮先在现有 Alpine 页面中直接落地参考库的 Agent 壳层语义：图标化 header action、assistant message shell、spark 标记、可折叠 run card，以及原有 prompt bar 的紧凑层级。Agent 的真实会话、审批、取消、重试、项目隔离和安全摘要仍由 StoryIDE 状态与后端提供。

React 全量迁移已按 [`2026-09-19 React 前端迁移 Spec`](../superpowers/specs/2026-09-19-react-frontend-migration-spec.md) 和实施计划启动：当前先落地 Agent chrome 垂直切片，后续再迁移消息投影、composer、审批/提问、编辑器和设置。不会把 `beautiful-ui` 的 Next.js 应用作为第二套运行时嵌入当前工作区。

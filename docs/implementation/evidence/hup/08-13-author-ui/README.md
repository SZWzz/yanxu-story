# HUP-08–13 证据（2026-11-01）

## HUP-08 作者入口 / 安全 API / DTO / 事件

- 路由（`backend/http/routers/agent_plans.py`）：能力读、显式启用、按会话分页列表、创建候选、
  受限编辑发布 revision、批准/拒绝/撤销、暂停/恢复/取消/重规划、显式执行、步骤投影、预算、验收。
- 服务端权威：`_definition` 只接受受限字段；`plan_id`/step id/验收预设由服务端补；执行 envelope
  默认由 `AgentService.build_plan_execution_envelope` 盖章（真实部署指纹），浏览器提交的值不采信；
  `session_id` 必须是本项目真实会话（否则 404）。
- 「显式启用」`POST …/plans/enable` 是唯一会初始化控制 schema 的读前置动作；`GET capability` 只读。
- 合同测试：`tests/test_hup_plan_contracts.py` **5 passed**（关闭/缺库/999 版本拒绝；关闭态不建
  `plan_*` 表且普通会话照常；会话分页 + DTO 白名单；未批准执行 409）。命令见
  `docs/implementation/harness-ui-production-completion-progress.md`。

## HUP-09/10/11 计划 UI（真实浏览器）

新增：

- `frontend/src/services/plans.ts`（受限 API 客户端，PlanApiError 带机器码）；
- `frontend/src/features/agent/plan/PlanPanel.tsx`（拟定/编辑/审阅/批准/拒绝/暂停/恢复/取消/
  撤销/重规划/合规重试/预算/产物/证据）；
- `AgentWorkspace` 在会话时间线内挂载 PlanPanel；`Composer` slash「拟定执行计划」发出显式意图事件。

证据 `frontend/browser-tests/plan-authoring.spec.ts`：**2 passed**（隔离后端 + 本机 OpenAI 形状桩，
`AGENT_PLANS_ENABLED=1`）。

1. slash 拟定 → 两步候选（作者手动依赖）→ 批准前 API 断言无 claimed、无 artifact →
   编辑 → 新候选（旧候选被拒绝保留为历史）→ 批准+执行 → 两步 accepted、计划 completed、
   产物可读（含桩文本）、预算 model_requests 可读、刷新后卡片仍在。
2. 控制事实：拒绝后卡片显示"拒绝"；别的会话的列表为空。

模型拟候选（AC17）：`POST /plans/draft` 复用 CoreHarness + 根预算；`agent_plan_draft` 严格解析
（1–8 步、依赖只能向前），坏输出/无 Provider 显式失败，候选不落计划库。浏览器“让模型拟定”把候选
填进对话框，仍需作者提交（`plan-authoring.spec.ts` 第 3 条 + 390px 第 4 条）。Python：
`tests/test_hup_plan_draft.py` 5 passed、`test_hup_plan_contracts.py` 7 passed。

限制（如实）：轮询 4s 刷新代替 Plan 事件 SSE（事件端点已存在，前端未订阅）；暂停/恢复/重规划
按钮已接真实端点但浏览器只覆盖了拒绝与执行后的刷新；`retry` 只对 rejected binding 显示。

## HUP-12 响应式（UI-02/03/04/05/07）

| 问题 | 改动 | 断言 |
| --- | --- | --- |
| UI-02 首页 390 横溢 | 首页 grid `grid-cols-1` + `min-w-0`；热力图外层 `min-w-0 overflow-hidden`；PromptBar 控制行 `min-w-0 max-w-full` 可换行 | textarea/发送/模型入口矩形在 390 内；整页 scrollWidth 不超 1px |
| UI-03 文稿挡设置 | `openSettings` 在最大化时取消最大化（保留文稿面板），单栏文稿时切回任务面 | 设置区宽 >320；返回后 `.cm-content` 仍有未保存草稿 |
| UI-04 事实表单溢出 | 事实 footer 改 `grid`（窄屏单列，宽屏 `minmax(0,…)` 列） | 1440/390 下主体/谓语/对象/按钮矩形在面板内；390 真实提交一笔 |
| UI-05 手机正文 78px | 文稿区 ResizeObserver：<640px 默认收起树，树改为覆盖层，选中文档后自动收起 | 树默认不存在；展开后选中文档自动收起；`.cm-content` 宽 >200 |
| UI-07 外观裁切 | 主题/文稿位置两行 `flex-col sm:flex-row`，控件容器可横滚 | 三个主题 tab 全部可见可点；深色主题生效；文稿位置项在行内 |

证据：`frontend/browser-tests/ui-review-regressions.spec.ts`（7 passed，含 HUP-13 两项）。

## HUP-13 样式 / 模型恢复 / 触控 / 文案（UI-06/08/09/10）

- **UI-06**：HeroUI `button.css` 与 `utilities/variants` 改由 `design/globals.css` 公共入口加载，
  不再依赖先访问资料模块。浏览器在冷启动文稿中断言保存按钮高度 ≥26（原 24）。
- **UI-08**：`Timeline` 失败卡对 `provider_*` 码提供「配置模型」（打开设置），保留原请求与失败事实；
  不把失败显示成回答（断言 `data-outcome` 不是 succeeded）。
- **UI-09**：粗指针媒体查询给侧栏/文稿工具栏/资料面切换约 44px 命中区；`hasTouch` 浏览器断言
  侧栏入口矩形 ≥43px。文案说明：44px 是体验目标，不是 AA 强制阈值。
- **UI-10**：移除外显实现词：外观说明改为"只保存在这台设备"；MCP 说明改为"这台设备保存地址与凭据，
  项目单独授权，不自动连接"；图谱限制改为"当前视图最多显示 N 个节点、M 条边"。
  浏览器断言语境外观行不含 `state/layout.ts`。

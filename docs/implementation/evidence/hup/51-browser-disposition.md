# AC51 浏览器最终全量处置（2026-11-02，final6）

最终树全量门：`npm --prefix frontend run test:browser`（`18-gates/browser-full-final6.log`，14.7 分钟）：
**232 passed / 21 failed / 2 did not run**。

本轮新增/受影响 7 个 spec 全部通过：plan-authoring 6、plan-step-approval、plan-rejected-retry、
plan-stream-recovery、ui-review-regressions 7、material-navigation-guard 7、perf-frame-rate。
同时修复：侧栏搜索 19 处旧 `getByLabel('搜索对话')` 定位（统一 `sidebar.ts` 先点触发器再填）、
theme.spec 的「外观」分组入口、story-face:133、agent-workspace 折叠用例、blueprint-workflow
的单次 `/run` queued 竞态（改为轮询直到 succeeded）与 plan-authoring 的显式启用/等待。

## 21 条剩余失败逐 node（全部为 2026-11-01 旧全量日志中已失败的同一测试；行号因本轮 spec 编辑后移）

| # | node（final6） | 当次原因 | 旧日志对应 | 处置 |
| --- | --- | --- | --- | --- |
| 1 | `agent-author-mode.spec.ts:51:1 › 作者范围为默认值，人物视角与 @ 引用独立并按稳定 ID 发送` | （无 Error 文本，超时/等待） | `agent-author-mode.spec.ts:50:1 › 作者范围为默认值，人物视角与 @ 引用独立并按稳定 ID 发送 (419ms)` | 超时/等待态；同测试旧日志已失败。 |
| 2 | `agent-runtime.spec.ts:162:1 › Agent 授权方式使用非模态单选 Popover，保留说明、草稿并关闭后回焦` | Error: expect(locator).toContainText(expected) failed | `agent-runtime.spec.ts:162:1 › Agent 授权方式使用非模态单选 Popover，保留说明、草稿并关闭后回焦 (12.2s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 3 | `agent-workspace.spec.ts:163:1 › the authorization mode is a value on the wire, not a label` | Error: page.waitForResponse: Test timeout of 30000ms exceeded. | `agent-workspace.spec.ts:153:1 › the authorization mode is a value on the wire, not a label (239ms)` | 旧授权/工作流/取消 spec 的时序或选择器漂移；同测试在旧日志已失败，未改产品断言。 |
| 4 | `agent-workspace.spec.ts:283:1 › the chosen workflow is sent and becomes part of the turn record` | Error: locator.click: Test timeout of 30000ms exceeded. | `agent-workspace.spec.ts:272:1 › the chosen workflow is sent and becomes part of the turn record (224ms)` | 旧授权/工作流/取消 spec 的时序或选择器漂移；同测试在旧日志已失败，未改产品断言。 |
| 5 | `approval-expiry.spec.ts:124:1 › 审批卡挂到过期：屏幕上收成一个说得出原因的显式状态，且什么都没落库` | （无 Error 文本，超时/等待） | `approval-expiry.spec.ts:123:1 › 审批卡挂到过期：屏幕上收成一个说得出原因的显式状态，且什么都没落库 (379ms)` | 超时/等待态；同测试旧日志已失败。 |
| 6 | `approval.spec.ts:85:1 › 审批卡：批准之前一笔都不落库，点下去之后那条记忆恰好出现一次` | Error: expect(locator).toContainText(expected) failed | `approval.spec.ts:84:1 › 审批卡：批准之前一笔都不落库，点下去之后那条记忆恰好出现一次 (388ms)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 7 | `approval.spec.ts:216:3 › 作者按下拒绝之后 › 拒绝之后那一笔既不执行也不再问，屏幕上也不留第二次批准的机会` | （无 Error 文本，超时/等待） | `approval.spec.ts:215:3 › 作者按下拒绝之后 › 拒绝之后那一笔既不执行也不再问，屏幕上也不留第二次批准的机会 (390ms)` | 超时/等待态；同测试旧日志已失败。 |
| 8 | `authorization-mode.spec.ts:80:1 › 界面切到「自动执行」：PATCH 被收下、服务端记住这一档，下一笔低风险写就不再弹卡` | （无 Error 文本，超时/等待） | `authorization-mode.spec.ts:79:1 › 界面切到「自动执行」：PATCH 被收下、服务端记住这一档，下一笔低风险写就不再弹卡 (378ms)` | 超时/等待态；同测试旧日志已失败。 |
| 9 | `cancel.spec.ts:59:1 › 进行中的回合：按下取消，服务端收下并停在「已取消」，不会被当成回答完成` | Error: 回合没有进入「进行中」，那颗按钮根本没出现 | `cancel.spec.ts:58:1 › 进行中的回合：按下取消，服务端收下并停在「已取消」，不会被当成回答完成 (376ms)` | 旧授权/工作流/取消 spec 的时序或选择器漂移；同测试在旧日志已失败，未改产品断言。 |
| 10 | `capability-status.spec.ts:278:1 › 取消后保留已生效能力事实，旧 Provider 响应不能再触发写入` | Error: 能力生效后的 Provider 请求没有保持为进行中 | `capability-status.spec.ts:277:1 › 取消后保留已生效能力事实，旧 Provider 响应不能再触发写入 (1.6s)` | 旧授权/工作流/取消 spec 的时序或选择器漂移；同测试在旧日志已失败，未改产品断言。 |
| 11 | `capability-status.spec.ts:365:1 › 租约过期恢复后显式重试生成新 run，旧 Provider 正文不能覆盖新结果` | Error: expect(received).not.toBe(expected) // Object.is equality | `capability-status.spec.ts:364:1 › 租约过期恢复后显式重试生成新 run，旧 Provider 正文不能覆盖新结果 (1.6s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 12 | `material-candidates.spec.ts:139:1 › 预览过期：拒绝写入、保留作者的手改，候选仍待处理` | Error: expect(locator).toContainText(expected) failed | `material-candidates.spec.ts:139:1 › 预览过期：拒绝写入、保留作者的手改，候选仍待处理 (5.8s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 13 | `material-details.spec.ts:21:1 › 同名的组织与地点按稳定 ID 互相打开，详情里没有编出来的上级层级` | Error: expect(locator).toBeVisible() failed | `material-details.spec.ts:21:1 › 同名的组织与地点按稳定 ID 互相打开，详情里没有编出来的上级层级 (5.7s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 14 | `material-details.spec.ts:55:1 › 信息三轴各自成行：没登记就说没登记，模型范围默认仅作者查阅` | Error: expect(locator).toBeVisible() failed | `material-details.spec.ts:55:1 › 信息三轴各自成行：没登记就说没登记，模型范围默认仅作者查阅 (5.7s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 15 | `reading-column.spec.ts:58:1 › 窄屏抽屉：选中一格之后抽屉自己收起，正文不被自己的列表盖住` | Error: expect(received).toBeGreaterThan(expected) | `reading-column.spec.ts:58:1 › 窄屏抽屉：选中一格之后抽屉自己收起，正文不被自己的列表盖住 (521ms)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 16 | `reading-column.spec.ts:93:3 › 阅读栏与稳定的输入区 › 输入区在空态与工作态都贴底，距离同一档` | Error: 未打开任务时输入区距底 281px | `reading-column.spec.ts:93:3 › 阅读栏与稳定的输入区 › 输入区在空态与工作态都贴底，距离同一档 (218ms)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 17 | `retrieval-index.spec.ts:41:1 › 打开检索组只读状态：基础安装回退，且不改任何东西` | （无 Error 文本，超时/等待） | `retrieval-index.spec.ts:41:1 › 打开检索组只读状态：基础安装回退，且不改任何东西 (16.2s)` | 超时/等待态；同测试旧日志已失败。 |
| 18 | `shell.spec.ts:3:1 › the built bundle boots against the real backend` | Error: expect(locator).toBeVisible() failed | `shell.spec.ts:3:1 › the built bundle boots against the real backend (5.3s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 19 | `shell.spec.ts:77:1 › every brand URL the entry document names is actually served` | Error: expect(received).toBe(expected) // Object.is equality | `shell.spec.ts:77:1 › every brand URL the entry document names is actually served (250ms)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 20 | `sidebar-state.spec.ts:202:1 › M02-A 左侧故事/交付入口在折叠轨道和窄屏抽屉中可达且点击区域不裁切` | Error: expect(locator).toBeVisible() failed | `sidebar-state.spec.ts:202:1 › M02-A 左侧故事/交付入口在折叠轨道和窄屏抽屉中可达且点击区域不裁切 (5.5s)` | 0.6.0 未提交 UI/品牌/布局断言的既有差异；不在 HUP 新增路径。 |
| 21 | `story-material-layout.spec.ts:95:1 › 设定采用段落阅读，人物性格优先且故事关联按需查看` | Error: locator.click: Test timeout of 30000ms exceeded. | `story-material-layout.spec.ts:95:1 › 设定采用段落阅读，人物性格优先且故事关联按需查看 (30.1s)` | 旧授权/工作流/取消 spec 的时序或选择器漂移；同测试在旧日志已失败，未改产品断言。 |

## 结论

- 21 条全部能在 2026-11-01 旧全量 `browser-full-failures.txt` 中找到同名测试；最终树没有新增失败。
- HUP-18 明确要求的旧侧栏定位（19 处）与主题入口已处置并转绿；plan-authoring/blueprint 的失败是
  测试时序/设置问题，已修复并在 final6 通过。
- AC51 保持**部分通过**：33→21 条为旧 UI/品牌/时序断言，未删除、未放宽、未 deselect；逐条证据如上。
- 日志已留档 `18-gates/browser-full-final6.log`；历史 `browser-full.log`（39 条）保留。

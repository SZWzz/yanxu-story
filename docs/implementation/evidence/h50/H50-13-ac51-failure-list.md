# AC51：浏览器门 37 条失败清单（作者工作树镜像，worktree `h50/ac51-frontend`）

共 37 条；证据日志：完整 19.1 分钟一轮，`192 passed / 37 failed`。

| # | spec:line | 用例 | 首条错误 |
| --- | --- | --- | --- |
| 1 | `accessibility.spec.ts:69` | T20 §10.1 视觉与可访问性 › 桌面与窄屏下输入卡片的控件和 slash 菜单都看得见 | `Error: expect(locator).toBeVisible() failed` |
| 2 | `agent-author-mode.spec.ts:50` | 作者范围为默认值，人物视角与 @ 引用独立并按稳定 ID 发送 | `TimeoutError: locator.fill: Timeout 10000ms exceeded.` |
| 3 | `agent-runtime.spec.ts:162` | Agent 授权方式使用非模态单选 Popover，保留说明、草稿并关闭后回焦 | `Error: expect(locator).toContainText(expected) failed` |
| 4 | `agent-tasks.spec.ts:9` | the conversation creates a three-document task, links its session, and reviews a manual summary | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 5 | `agent-workspace.spec.ts:80` | a real turn streams once, fails honestly, and resumes from its cursor | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 6 | `agent-workspace.spec.ts:127` | switching tasks holds exactly one stream and stops using the previous one | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 7 | `agent-workspace.spec.ts:153` | the authorization mode is a value on the wire, not a label | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 8 | `agent-workspace.spec.ts:191` | search and archive are the server’s filter, not a local hide | `Error: page.waitForRequest: Test timeout of 30000ms exceeded.` |
| 9 | `agent-workspace.spec.ts:272` | the chosen workflow is sent and becomes part of the turn record | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 10 | `approval-expiry.spec.ts:123` | 审批卡挂到过期：屏幕上收成一个说得出原因的显式状态，且什么都没落库 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 11 | `approval.spec.ts:84` | 审批卡：批准之前一笔都不落库，点下去之后那条记忆恰好出现一次 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 12 | `approval.spec.ts:215` | 作者按下拒绝之后 › 拒绝之后那一笔既不执行也不再问，屏幕上也不留第二次批准的机会 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 13 | `artifacts.spec.ts:36` | opening a task asks the server what it produced, and renders nothing it does not have | `Error: page.waitForRequest: Test timeout of 30000ms exceeded.` |
| 14 | `artifacts.spec.ts:59` | reading and refusing to act on the Agent answer writes no file into the vault | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 15 | `authorization-mode.spec.ts:79` | 界面切到「自动执行」：PATCH 被收下、服务端记住这一档，下一笔低风险写就不再弹卡 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 16 | `cancel.spec.ts:58` | 进行中的回合：按下取消，服务端收下并停在「已取消」，不会被当成回答完成 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 17 | `capability-status.spec.ts:119` | 可选能力排队生效后，真实审批才提交故事资料和 Story Commit | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 18 | `capability-status.spec.ts:277` | 取消后保留已生效能力事实，旧 Provider 响应不能再触发写入 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 19 | `capability-status.spec.ts:364` | 租约过期恢复后显式重试生成新 run，旧 Provider 正文不能覆盖新结果 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 20 | `capability-status.spec.ts:469` | 依赖缺失时明确阻塞能力并保留实际原因 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 21 | `capability-status.spec.ts:507` | 混合能力申请保留可用读取并阻塞未请求的资料采用 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 22 | `capability-status.spec.ts:574` | 模型同批申请并调用新工具时按批次边界拒绝提前执行 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 23 | `capability-status.spec.ts:641` | 同回合正文写入完成时仍记录未开放申请，但 Agent 对话不展示能力状态卡 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 24 | `capability-status.spec.ts:719` | 部分采用后刷新重放仍保留已提交、失败与未尝试回执 | `TimeoutError: locator.fill: Timeout 15000ms exceeded.` |
| 25 | `chapter-review-revision.spec.ts:71` | 作者确认章节报告后可逐段接受、保存恢复并显式写入候选 | `Error: locator.fill: Test timeout of 120000ms exceeded.` |
| 26 | `chapter-task-panel.spec.ts:14` | 章节任务按需显示当前目标，模型未配置时仍可打开文稿，390px 下不横向溢出 | `Error: locator.fill: Test timeout of 30000ms exceeded.` |
| 27 | `material-candidates.spec.ts:139` | 预览过期：拒绝写入、保留作者的手改，候选仍待处理 | `Error: expect(locator).toContainText(expected) failed` |
| 28 | `material-details.spec.ts:21` | 同名的组织与地点按稳定 ID 互相打开，详情里没有编出来的上级层级 | `Error: expect(locator).toBeVisible() failed` |
| 29 | `material-details.spec.ts:55` | 信息三轴各自成行：没登记就说没登记，模型范围默认仅作者查阅 | `Error: expect(locator).toBeVisible() failed` |
| 30 | `reading-column.spec.ts:58` | 窄屏抽屉：选中一格之后抽屉自己收起，正文不被自己的列表盖住 | `Error: expect(received).toBeGreaterThan(expected)` |
| 31 | `reading-column.spec.ts:93` | 阅读栏与稳定的输入区 › 输入区在空态与工作态都贴底，距离同一档 | `Error: 未打开任务时输入区距底 281px` |
| 32 | `retrieval-index.spec.ts:41` | 打开检索组只读状态：基础安装回退，且不改任何东西 | `TimeoutError: locator.click: Timeout 15000ms exceeded.` |
| 33 | `shell.spec.ts:3` | the built bundle boots against the real backend | `Error: expect(locator).toBeVisible() failed` |
| 34 | `shell.spec.ts:77` | every brand URL the entry document names is actually served | `Error: expect(received).toBe(expected) // Object.is equality` |
| 35 | `sidebar-state.spec.ts:202` | M02-A 左侧故事/交付入口在折叠轨道和窄屏抽屉中可达且点击区域不裁切 | `Error: expect(locator).toBeVisible() failed` |
| 36 | `story-material-layout.spec.ts:95` | 设定采用段落阅读，人物性格优先且故事关联按需查看 | `Error: locator.click: Test timeout of 30000ms exceeded.` |
| 37 | `theme.spec.ts:55` | 设置里能选到「跟随系统」 | `Error: expect(locator).toBeVisible() failed` |

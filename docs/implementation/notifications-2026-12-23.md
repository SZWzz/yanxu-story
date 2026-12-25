# 项目通知收件箱（2026-12-23）

## 原问题

导航栏的「通知」只是把当前会话的 `attention` 数量和待审提案数量相加，点击后跳到版本管理或对话页。它没有通知实体、没有已读/移除状态、没有持久化，也不能区分“任务等待确认”“任务失败”“任务完成”“提案待审阅”。刷新页面或换一个浏览器标签后，未读状态无法保持；任务完成后也不会留下可回看的通知。

## 实现

### 持久化与来源

- `story.sqlite3` 新增 `notifications` 表（schema version 12 → 13）：`id`、`project_id`、`kind`、`title`、`body`、`tone`、`target_json`、`dedupe_key`、`created_at`、`read_at`、`dismissed_at`。唯一索引 `(project_id, dedupe_key)` 保证重复同步幂等；所有查询都带 `project_id`。
- `backend/notifications.py::NotificationService` 从已有权威事实物化通知，不新建任务队列，也不触发模型或写入正文：
  - 每个非归档 Agent 会话的最新回合：`waiting_user` →「任务等待你的确认」；`outcome_unknown` →「任务结果待核对」；`failed` →「任务失败，需要重试」；`succeeded` →「任务已完成」。旧状态通知在状态推进后自动标为已读，历史仍保留。首次同步只保留最近 24 小时内最多 20 条已完成通知，避免把全部历史成功回放成未读；之后的新成功按 `notifications_synced_at` 游标产生。
  - 待处理的蓝图草案（`story_blueprint_drafts.status = proposed`）和正典提案（`proposals.status = pending`）→「蓝图提案等待审阅」/「正典提案等待审阅」。提案被采用、驳回或不再 pending 后，对应通知自动标为已读。
- 通知目标只保存导航所需 ID：任务通知指向 `{section:'task', taskId, turnId}`；提案通知指向 `{section:'version', tab:'proposals', proposalId, proposalKind}`。

### HTTP 合同

`backend/http/routers/notifications.py`，前缀 `/api/projects/{project_id}/notifications`：

| 方法 | 路径 | 作用 |
| --- | --- | --- |
| GET | `` | 同步来源并返回 `{project_id, notifications, unread_count, next_cursor, has_more}`；支持 `limit`、`cursor`、`unread_only` |
| POST | `/read-all` | 全部标为已读，返回 `{marked, unread_count}` |
| POST | `/{notification_id}/read` | 单条标为已读，幂等；不存在返回 404 `notification_not_found` |
| DELETE | `/{notification_id}` | 移除通知（同时标为已读）；不存在返回 404 |

未知项目返回 404；跨项目 ID 不可见。通知读取失败不会回滚任何任务或提案状态。

### 前端

- `frontend/src/services/notifications.ts`：类型、列表解析、单条已读、全部已读、移除。
- `frontend/src/features/notifications/NotificationCenter.tsx`：左侧通知抽屉，与左侧导航/对话侧栏同侧（`side="left"`，`justify-start` + 右边框），含未读计数、全部/未读筛选、刷新、全部标为已读、单条已读、移除、空态和错误重试。每条通知显示标题、正文、相对时间和未读点。
- `ProjectShell` 在挂载、窗口重新聚焦、页面重新可见和每 15 秒静默刷新通知；切换项目清空缓存并重新读取。点击通知先标为已读，再按目标进入现有对话页或版本管理的「提案与盘点」标签，不新增独立通知工作区。
- `AppNavRail` 的通知铃铛现在始终可打开真实收件箱；有未读时显示数量，无未读时仍保留入口。版本管理徽标继续只显示待审提案数。

## 验证

| 命令 | 结果 |
| --- | --- |
| `.venv/bin/python -m pytest -q tests/test_notifications.py tests/test_base_contract.py` | **14 passed**，1 个既有 Starlette/anyio deprecation warning |
| `.venv/bin/python -m pytest -q tests/test_notifications.py tests/test_base_contract.py tests/test_chapter_revision_content.py tests/test_upgrade_workflow.py tests/test_story_state.py` | **53 passed** |
| `.venv/bin/python -m pytest -q tests/test_agent_p08_checkpoint.py tests/test_story_blueprint_api.py tests/test_agent_tasks.py` | **58 passed** |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend test -- --run src/features/notifications/NotificationCenter.test.tsx src/shell/ProjectShell.test.tsx src/components/ui/AppNavRail.test.tsx` | **67 passed** |
| `npm --prefix frontend test -- --run` | **2309 passed / 1 failed**；唯一失败是既有 `src/design/scale-guard.test.ts` 对用户已修改的 `DocumentDock.tsx` / `ChapterPrewriteChecklistDrawer.tsx` 中 `mt-1.5`、`gap-0.5` 的告警，与通知改动无关；通知新文件无半格间距 |
| `npm --prefix frontend run build` | 通过；postbuild map 检查通过，`dist/.src-digest.json` 已更新 |
| `cd frontend && node node_modules/@playwright/test/cli.js test browser-tests/notifications.spec.ts --reporter=line` | **1 passed (5.5s)**：真实 API 创建两条待审提案 → 铃铛显示 2 条未读 → 打开左侧抽屉（断言 `data-side=left`、`x=0`、宽度 ≤440）→ 点击通知进入版本管理提案标签 → 刷新后仍为 1 条未读 → 全部已读 → 逐条移除 → 空态；无外网请求 |
| `cd frontend && node node_modules/@playwright/test/cli.js test browser-tests/group-chat.spec.ts --reporter=line` | **1 passed (5.9s)**，确认共享导航改动未回归群聊 |
| 重启后真实服务 | PID **35744**；`/health` 为 `healthy`、`ui.built=true`、`code.stale=false`、摘要与磁盘一致；首页 200；`GET /api/projects/default/notifications?limit=5` 返回 200，真实 vault 当前物化出 15 条未读（任务完成/待审提案），新进程启动后日志无 ERROR |

## 未做/边界

- 未调用真实模型；任务通知由真实 Agent 回合状态和持久化数据库驱动，测试使用真实 `AgentStore` 写入状态，不伪造模型成功。
- 未新增桌面系统级推送、邮件或跨设备同步；通知只在本机项目数据库和当前 Web 工作区可见。
- 未修改用户已有的文稿页改动；全量前端单测中唯一的 scale-guard 失败来自这些既有改动，已保留原样。

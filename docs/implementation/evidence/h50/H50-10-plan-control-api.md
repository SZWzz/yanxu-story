# H50-10 计划控制：服务层 + HTTP

实现：`backend/agent_plan_service.py`、`backend/http/routers/agent_plans.py`（挂在 `api_router` 下，
路径 `/api/projects/{project_id}/agent/plans`）。用例：`tests/test_h50_plan_service.py`（8 passed）、
`tests/test_h50_plan_http.py`（3 passed，真实 `TestClient`）。

## 服务层（不碰 HTTP）

| 合同 | node |
| --- | --- |
| 候选只到 `draft`，送审显式 | `test_a_candidate_stays_a_draft_until_the_author_submits_it`、`test_submitting_for_review_is_explicit_and_idempotent_by_request` |
| 批准要当前 `control_version` + 同 revision | `test_approval_requires_the_current_control_version_and_the_same_revision`（过期 → `PlanControlConflict`） |
| 跨项目在进 store 前拒绝 | `test_a_cross_project_namespace_is_refused_before_the_store`、`test_a_candidate_from_another_namespace_is_refused` |
| 能力关闭是独立状态 | `test_the_capability_being_off_is_its_own_state` |
| DTO 只含控制事实 | `test_the_dto_carries_only_control_facts`（无 principal/绝对路径/secret） |
| pause/resume/cancel 推进控制版本 | `test_pause_resume_and_cancel_keep_the_control_version_moving` |

## HTTP（真实 FastAPI）

| 合同 | 观测 |
| --- | --- |
| 能力默认关闭 | `POST` → 409 `plan_capability_disabled`（`test_plans_are_refused_when_the_capability_is_off`） |
| 完整闭环 | create(`draft`) → review(`reviewing`) → approve(`approved`, `active_approval_id`) → read → events（含 `approval_decided`）→ pause → resume → cancel（`cancelling/cancelled`）（`test_the_full_control_round_trip_over_http`） |
| 控制冲突 | 过期 `expected_control_version` → 409，code 为 `version_conflict`（包的实际码） |
| 外项目 | 404 `project_not_found`（不是 500 栈） |

实现细节（都是这次实测撞出来的）：

- `api_router` 自带 `/api` 前缀，路由前缀只写 `/projects/{project_id}/agent/plans`；写成 `/api/...`
  会得到 `/api/api/...`（405 的根因）。
- 控制库就在项目 `agent.sqlite3`：首次使用前先 `ensure_agent_database(story)`，否则
  `database_missing`。
- 认证沿用 `api_router` 上的 `require_auth`；principal 由服务端按项目派生（`author:<project>`），
  请求体里的 principal/授权字段一律不读。
- 不存在的项目映射成 404，不让 `StoryStateError` 变成 500。

## 尚未做

- 候选由**会话/模型**产出（现在只接收已结构化定义；模型候选生成要接 H50-08 的预算与归档）；
- 显式 retry rejected step、撤销/过期时间的端到端用例；
- 前端（对话内候选审阅与步骤状态）属 H50-13；
- 「Plan 批准不替代工具具体审批」的端到端（AC40）。

## 过期批准（AC39 剩余的一半）

`test_an_approval_that_is_already_expired_cannot_be_executed`：授予时就带
`expires_at_ms = now - 60s` 的批准，无论存储层是拒（409）还是收下（200），断言的核心不变量是
**计划不会变成 `approved`**（也就没有可执行绑定）。用例只钉这条不变量，不钉具体分支——
具体分支属于包实现细节，写死会在小版本升级时误报。

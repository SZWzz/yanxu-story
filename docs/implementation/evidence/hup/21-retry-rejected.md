# AC21：rejected → retry 的生产路径（2026-11-02）

此前的状态是「服务端能拒绝 _retry_，但生产里没有任何合法 rejected，所以按钮永远不出现」。
本轮补齐的是一条真实可走通、可重复的链路，不是给测试造状态。

## 1. 生产判据：作者声明的 `plan.candidate_min_chars`

`backend/agent_runtime/plan_execution.py#install_plan_step_verifiers` 新增内置只读 verifier：

| id | version | 结论 |
| --- | --- | --- |
| `plan.candidate_min_chars` | 1 | run 未 completed → `rejected/run_not_completed`；正文 `< config.min_chars` → `rejected/candidate_too_short`；否则 accepted |

- `backend/http/routers/agent_plans.py#_definition` 允许该 verifier，校验 `config.min_chars ∈ 1..10000`。
- **修掉一个真实丢字段缺陷**：`_definition` 原先校验了 `min_chars` 却**没有把 `config` 写进
  `AcceptanceCriterion`**，verifier 因此退回默认阈值 1，界面显示“已验收”但作者声明的条件根本没执行。
  现在 config 原样保留，`AgentPlanService.to_dto` 也把 `config` 暴露给界面（可见的验收条件）。
- 没有把失败/取消自动记成 rejected：包的验收门要求绑定 Task 已 completed；取消是作者的意图，
  系统替作者判 rejected 会让 retry 绕过取消。

## 2. retry 链路（四个真实缺口）

| 缺口 | 现象 | 修复 |
| --- | --- | --- |
| 拒绝后计划 paused | `retry_step` 以 `plan_control_closed: Plan is paused` 拒绝，界面死按钮 | `AgentPlanService.retry_rejected_step` 在 paused 时先以 CAS 恢复计划（request id `:resume`），作者点重试即继续 |
| retry claim 占住 60s | 新 Task 被不执行的 holder 持有，驱动领不到 | claim TTL 默认 1ms（只做原子准入），HTTP 路由随后显式 `start_plan_execution` |
| recover 重放旧 rejected | 每轮先给旧 binding 再评一次验收 → `acceptance_final` 拒绝并停在原地，新 binding 轮不到 | `recover()` 跳过 `accepted` **与** `rejected` |
| finalize 数所有 binding | 同一步的旧 rejected 让计划永远 finalize 不了（状态停在 executing） | `finalize_if_complete` 按**每步最新 binding** 判定 |
| retried Task 无 execution binding | 包的 bound claim 报 `execution_binding_missing` | `claim_ready_step` 只在这个唯一窗口用普通 claim 领同一 Task；guard 仍用本次解析结果比对部署 |

## 3. RED / GREEN

RED（服务层）：`tests/test_hup_plan_retry.py` 首版在
`retry_step` 处失败 `only a rejected step binding may be retried`（生产没有 rejected binding）。

GREEN：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_hup_plan_retry.py tests/test_h50_plan_http.py
# 9 passed（含新 HTTP 节点：min_chars 建计划保留 config、reject 端点 CAS/unknown_reference）
```

浏览器（真实隔离后端 + 本机 OpenAI 形状 stub provider，固定短文本）：

```sh
STORYIDE_PYTHON=$PWD/.venv/bin/python npm --prefix frontend run test:browser -- plan-rejected-retry.spec.ts
# 1 passed (892ms)
```

`frontend/browser-tests/plan-rejected-retry.spec.ts`：

1. API 建会话与 `min_chars=500` 的单步计划 → 送审 → 批准 → execute；
2. 界面卡片显示「被拒绝」，出现「按允许重试这一步」；
3. 点击重试 → `plan-panel` 收到「已为这一步新建一次执行…」；
4. 轮询服务端步骤：binding_id 变化；新一次执行仍 rejected（stub 仍输出短文本），重试入口再次出现。

聚焦回归：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_hup_plan_execution.py tests/test_hup_plan_contracts.py tests/test_hup_plan_recovery.py \
  tests/test_hup_plan_events.py tests/test_hup_plan_draft.py tests/test_hup_plan_mcp.py \
  tests/test_hup_plan_retry.py tests/test_hup_tool_metering.py \
  tests/test_h50_plan_http.py tests/test_h50_plan_service.py tests/test_h50_plan_dispatch.py \
  tests/test_h50_plan_executor.py tests/test_h50_replan_budget.py tests/test_h50_retry_budget.py
# 60 passed
```

截图：`docs/implementation/evidence/hup/visual/plan-rejected-retry-1600.png`。

## 4. 边界

- 拒绝来自**声明判据**（本轮浏览器/服务证据的主路径）或作者显式
  `POST …/steps/{id}/reject`（另一条入口：只对尚未定论、如 inconclusive 的 binding 有效，
  CAS + 稳定机器码；已 accepted 的验收按包的合同不可覆盖）。没有“系统把失败/取消当拒绝”。
- `min_chars` 不是文学质量认证，只回答“候选是否达到作者声明的长度”；质量审校仍需单独的受预算步骤。
- 真实 Provider 质量不在本项内；全部证据使用本机 stub/scripted Provider。
- 未跑：Windows/macOS 安装器与 Docker 实机（平台项单独报告）。

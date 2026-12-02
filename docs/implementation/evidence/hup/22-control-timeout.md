# AC22：控制请求超时 → 未知并重读（2026-11-02）

此前 AC22 的 SSE 重复/迟到/断线、刷新重连、双击重投/版本冲突都已有节点；缺的是
**控制请求超时**分支：`fetch` 没有上限，界面可能永远转圈，或把超时误报成普通失败。

## 实现

- `frontend/src/services/plans.ts#request`：所有 Plan 请求带 `AbortController`，
  默认上限 `PLAN_CONTROL_TIMEOUT_MS = 15_000`；abort 后抛
  `PlanApiError(code='plan_control_timeout', status=0)`，消息明确写“结果未知，以服务端事实为准”。
  迟到的响应不会回写界面（请求已 abort），状态只来自随后的权威重读。
- `frontend/src/features/agent/plan/planRefresh.ts#planControlFailure`：把失败翻成
  `{notice, error, refresh}`；超时 = `notice + refresh=true`，普通失败 = `error`。
- `PlanPanel#act` CATCH：超时显示“控制请求超时，结果未知；已按服务端事实刷新。”并立即
  `refresh()`；不猜测成功/失败，也不重复提交。

## 证据

```sh
npx --prefix frontend vitest run --root frontend \
  src/features/agent/plan/planRefresh.test.ts src/services/plans.timeout.test.ts
# 2 files / 8 tests passed

npm --prefix frontend run typecheck
# exit 0
```

- `plans.timeout.test.ts`：假 fetch 永不返回 → 推进 15s → `plan_control_timeout`，仅一次调用；
  响应在期限内 → 正常返回。
- `planRefresh.test.ts`：超时 → `{notice, refresh:true, error:null}`；普通冲突 →
  `{error:'冲突', refresh:false}`。
- 既有 AC22 证据仍成立：`planRefreshCursor` 过滤重复/迟到/别的会话事件；`plan-stream-recovery.spec.ts`
  真实进程重启后重连；CAS/双击重投由控制版本与 request_id 去重。

## 边界

- 超时是**界面等待上限**（15s），不是服务端控制事务的超时；服务端仍以 CAS/账本为准。
- 浏览器没有挂起端点的夹具（会需要人为冻结服务），所以这一分支用服务层 + 纯函数节点覆盖；
  SSE 断线/进程重启仍是真实浏览器证据。

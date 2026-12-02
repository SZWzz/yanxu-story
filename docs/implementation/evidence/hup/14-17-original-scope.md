# HUP-14–17 证据（2026-11-01）

本批是**原范围回归重跑**与缺口登记。生产代码改动集中在 Plan 链（HUP-04–13）；MCP/Skills/预算/崩溃/
生命周期的实现沿用 H50 已完成部分，本轮以现有节点 + 新增最小门核对，不把"未改"写成"新实现"。

## HUP-14 MCP / Skills / 扩展装配（AC29–30）

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/mcp_host tests/test_skill_readiness_routing.py tests/test_agent_tool_skills.py \
  tests/test_tool_access_acceptance.py tests/test_h50_deployment.py tests/test_h50_closed_deployment.py
# 184 passed, 47.39s
```

覆盖：真实 stdio/loopback MCP 夹具、工具发现→绑定→审批→网关→receipt、skills 路由、
部署冻结/关闭/撤权后零新派发。

### AC30 补口（2026-11-02）：Plan 步骤借用项目 MCP manager

此前缺的是**组合**用例：Plan 步骤内是否能调用项目已授权的 MCP 工具，且不另起连接、不被 Plan 关闭。

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_h50_deployment.py tests/mcp_host tests/test_hup_plan_execution.py \
  tests/test_hup_plan_contracts.py tests/test_hup_plan_mcp.py
# 171 passed, 47.56s
```

`tests/test_hup_plan_mcp.py::test_a_plan_step_borrows_the_project_mcp_manager`：真实 stdio demo server +
项目 grant（echo 只读）→ 已批准 1 步计划 → 脚本化 Provider 在步骤里调用 MCP 别名 → 远端回显进入
该步骤第二轮模型输入 → 验收 accepted、计划 completed；步骤结束后 `runtime.status("demo") == "live"`、
连接仍在（借用不拥有，Plan 不关闭项目运行时）。实现是
`backend/agent_runtime/plan_service_runtime.py#make_plan_step_runner_factory` 在 `harness.run` 前调用
`AgentService._attach_external_tools`（与普通回合同一附件/网关；失败只记录、不阻断本地步骤）。
owned/borrowed 误关、关闭/漂移/跨 scope/撤权零派发仍由既有 MCP 节点覆盖（同一次 171 passed 内含）。

## HUP-15 预算单一权威（AC31–32）

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_h50_shared_budget.py tests/test_h50_legacy_budget_migration.py \
  tests/test_h50_retry_budget.py tests/test_h50_unknown_not_refunded.py \
  tests/test_h50_replan_budget.py tests/test_h50_step_budget.py tests/test_h50_dispatch_metering.py
# 18 passed, 1.90s
```

新增 Plan 路径的账本证据：`test_hup_plan_execution.py` 断言 3 次真实派发后
`plan` owner `model_requests` actual=3、reserved=0；额度 1 时第二次在 Provider 前拒绝。
**缺口（如实）**：摘要/ModelDecision/Provider transport retry/工具入口仍走宿主根预算
（`agent_v2_root_budgets`），尚未与本轮 typed 账合并且共用一份 reservation。

## AC32 续做（2026-11-01）

- 拟稿：`AgentService.draft_plan` 改为 typed 根账（`task_root/plan-draft:{session}`，admit Task + policy + `TypedDispatchMeter`），
  `tests/test_hup_plan_draft.py` 6 passed（含“actual=1/reserved=0”）。
- 工具入口：`HarnessToolPath.invoke` 接 `AgentToolContext.dispatch_meter`（unit=`dispatches`）：
  无派发权零调用；EXECUTED/REPLAYED/FAILED 结算；DEFERRED/DENIED/INVALID_ARGS 释放；CANCELLED/UNKNOWN 占额。
  `tests/test_hup_tool_metering.py` 4 passed；Plan e2e：模型 2 次、工具 1 次（`dispatches.actual==1`）。
- 仍缺：普通主请求、摘要、ModelDecision、child、Provider transport retry 与 typed 账的合并；AC31 因此保持“部分”。

## HUP-16 跨进程故障（AC33–34）

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_h50_entered_crash.py tests/test_h50_run_commit_crash.py tests/test_h50_outbox_crash.py \
  tests/test_h50_dispatch_phases.py tests/test_h50_dispatch_replay.py tests/test_h50_step_recovery.py \
  tests/test_agent_durability.py tests/test_h50_acceptance_guards.py tests/test_h50_step_run.py
# 61 passed, 8.23s
```

新增（HUP-07）：`tests/test_hup_plan_recovery.py` 子进程在 Run 提交后、Task 结算前 `os._exit(9)`，
新进程恢复后 accepted/completed、Provider 零重复调用、二次恢复零执行。
**未新增**：Plan 路径的"远端写后 receipt 前"、"manifest 提交前/后"两窗口与 A settled/B unknown/C
unstarted 组合。

## HUP-17 数据生命周期 / 安装（AC35–36）

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_h50_restore_no_autoexec.py tests/test_h50_control_delete.py \
  tests/test_h50_control_store.py tests/test_backup_restore_gates.py \
  tests/test_project_backup_service.py tests/test_installation_settings_lifecycle.py \
  tests/test_plugin_lifecycle.py
# 62 passed, 8.76s

.venv/bin/python scripts/build_harness_wheel.py --verify          # verified 0.5.0a1 / 7628bdf6…
PYTHONPATH=. .venv/bin/python scripts/ha00_harness_contract_probe.py  # 通过（不带 PYTHONPATH 会 ModuleNotFoundError: backend）
.venv/bin/python scripts/ha01_harness_install_proof.py            # failed=0
PYTHONPATH=. .venv/bin/python scripts/ymc_packaging_proof.py      # base/extra 离线安装通过
docker compose config --quiet                                     # exit 0
npm --prefix desktop test                                         # 69 passed
```

补充（当次）：

```sh
.venv/bin/python desktop/scripts/build-sidecar.py --output /tmp/hup-sidecar --clean  # exit 0
.venv/bin/python desktop/scripts/smoke-sidecar.py --command /tmp/hup-sidecar/sidecar/yanxu-sidecar
# exit 0：/health、/、vendor manifest、/api/config、vault .storyide、SIGTERM 全通
```

**frozen Plan 短闭环（本轮新增并通过）**：

```sh
.venv/bin/python desktop/scripts/smoke-sidecar.py --command /tmp/hup-sidecar/sidecar/yanxu-sidecar --plan-loop
# smoke: frozen Plan loop completed (2 steps accepted, artifact recorded)
```

这一步发现并修掉一个**真实发行缺陷**：PyInstaller 默认不带 `yanxu-harness` 的 dist-info，
冻结后 `verify_harness_runtime()` 报“没有安装”，所有 CoreHarness（包括普通回合）都会失败；
`desktop/sidecar/yanxu-sidecar.spec` 现在 `copy_metadata("yanxu-harness")`，版本门在打包产物里仍然有效
（不是关掉校验）。

**仍未跑 / 阻塞（如实）**：macOS arm64/x64 与 Windows 安装器；Docker 实际构建/启动。
以上不阻止本机 M2/生命周期结论，单独列为发布条件。

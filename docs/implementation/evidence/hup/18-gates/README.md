# HUP-18 门禁与失败分类（2026-11-01）

## 1. Python 全量

命令：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`（不再 deselect）

最新一轮（2026-11-02，含 AC20/21/22/30/31/32/37/38 全部改动）：**5277 passed / 40 failed / 19 skipped / 0 deselected，550.28s（9:10）**；
40 个失败 = AC37 已知 41 条减去 1 条已修复的字段契约 node，0 条新增；§3.1 的旧数字保留为历史记录。历史一轮：**5250 passed / 41 failed / 19 skipped / 1 deselected，537.06s（8:57）**，
vaultguard clean。其中 1 条是新增 `AgentToolContext.dispatch_meter` 触发的字段契约断言，
已同步字段表（`tests/test_agent_tool_contracts.py` 8 passed），其余 **40** 条即下方同一集合。
日志：`python-full-final-nodeselect.log`；失败清单：`python-full-final-nodeselect-failures.txt`（均已入库）。

**唯一挂起（归因未完成）**：`tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility`
在隔离运行下 60s 超时；`faulthandler`/SIGABRT 栈显示阻塞在测试自身的
`asyncio.run(service.submit_message(...))`（事件循环在 `selectors.select` 等待），而该测试把
`service._schedule_turn` 替换成 no-op。归因：**测试夹具与异步准入假设不一致**（调度被 stub 后
某个等待不被唤醒），不是本轮 HUP 改动路径；该文件在脏工作树中被改过。未证明是产品在正常调度
下的挂起，也未标绿。2026-11-02 已把首条回合在测试夹具内显式结算，该 node 通过，全量不再 deselect。

40 个失败的分类（按文件/首条错误核对，均不在本轮 Plan/UI 改动路径）：

| 组 | 文件 | 代表错误 | 结论 |
| --- | --- | --- | --- |
| 品牌/版本 | `test_032_branding.py` (4) | 0.3.0/0.6.0 品牌断言与当前脏树不一致 | 既有 |
| 文档/夹具/引用 | `test_docs_anchor_check.py`、`test_commit_fixture_integrity.py` (2)、`test_reference_integrity.py` (2)、`test_release_paths.py` | 旧 v0.6.0 文档指向已删除的 `backend/agent_core/cancellation.py`；Dockerfile copy 清单；fixture digest | 既有 |
| 旧路由/基线 | `test_http_story_{records,settings,workflows}_router.py`、`test_base_contract.py`、`test_delivery.py` | main-independent router / 0.4 基线契约 | 既有 |
| Agent 事件/上下文 | `test_agent_planning.py`、`test_run_turn_phases.py`、`test_agent_rebuild.py` (2)、`test_agent_workflows.py` | `context_dispatched` 事件插入导致旧序列断言失败；`turn.context` 为 None | 既有（已单独复现，与 Plan 改动无关） |
| Provider 头 | `test_ai_providers.py` (2)、`test_agent_contracts.py` (4) | opencode-go 头/reasoning effort 旧断言 | 既有 |
| 任务/产物/元数据 | `test_agent_tasks.py` (2)、`test_agent_task_policy.py` (2)、`test_agent_artifacts.py`、`test_agent_session_metadata.py`、`test_agent_release_hardening.py` | `turn.context` None / 批次绑定 | 既有 |
| 资料/墓碑/网关 | `test_story_tombstone_lifecycle.py`、`test_story_material_association_projection.py`、`test_story_commit_protocol_split.py`、`test_ta01_write_gateway_audit.py`、`test_context_prep_fixture.py` | 快照矩阵/审计清单 | 既有 |
| 工具范围 | `test_tool_scope_inventory.py` (2) | 读工具分桶 | 既有 |

**基线说明（更正为“归因未完成”）**：HUP-00 只保存了 **hash 清单**，没有可恢复的实施前字节
（`git stash`/已有 worktree 都不含这份脏树；`sha256-manifest.txt` 只能核对现有文件，不能还原旧字节）。
因此以上“既有”只能记为 **已观察失败、归因未完成**；按 diff 影响面与首条错误核对**不能证明**没有
间接回归。H50 专项与本轮新增的 Plan/step/UI 文件全部通过，但这不是完整干净基线。

## 2. 前端

- `npm --prefix frontend run typecheck`：通过。
- `npm --prefix frontend run build`：通过（含 dist 摘要）。
- `npm --prefix frontend test`：**1730 passed / 20 failed / 1750**（最终日志 `frontend-vitest-final.log` / `.json`；与 HUP-00 的 21 条基线同集，1 条 flake 差异）（新增 planRefresh 4 + useAgentStream 1 个 node 全绿）；失败为 HUP-00 基线 21 条中的 20 条（1 条本轮未复现，属 flake）；
  App 3、numeric 1、scale 3、token 1、ProjectShell 1、services/agent 1、Composer 5、Timeline 6 的集合不变；无新增失败。
- 定向浏览器：`material-navigation-guard` 7、`plan-authoring` 3、`ui-review-regressions` 7，
  全部通过（日志见 01-02、08-13 目录）。
- 完整浏览器门（`npm --prefix frontend run test:browser`，耗时 9.5 分钟）：
  **207 passed / 39 failed / 2 did not run**。失败集合与 AC51 已知清单一致
  （capability-status 8、agent-workspace 6、approval/artifacts/shell/reading-column/material-details 各 2…），
  属于既有脏树；**本轮新增/受影响的 4 个 spec（material-navigation-guard 7、plan-authoring 3、
  ui-review-regressions 7、以及既有 material-acceptance）全部通过**。失败清单：
  `browser-full-failures.txt`，日志 `browser-full.log`。
  本轮修复的两处由自己引入的失败：文稿树窄容器阈值（把桌面 520px 面板误判为窄屏，已改为 <480）
  与 spec 端口冲突（改到 4713/4714）、共享 vault 第二项目清理（`confirm: true`）。

### 最终树留档（2026-11-02）

- Python 全量：**5277 passed / 40 failed / 19 skipped / 0 deselected，550.28s**。
  日志 `python-full-final-nodeselect.log`，失败 node 清单 `python-full-final-nodeselect-failures.txt`（与既有 40 条逐 node 相同）。
- 浏览器全量：**232 passed / 21 failed / 2 did not run，14.7m**。日志 `browser-full-final6.log`，
  21 条逐 node 原因与分类见 [51-browser-disposition](../51-browser-disposition.md)。
  本轮新增/受影响 7 spec 全绿；`accessibility.spec` 在该次全量中通过。
- 前端：`npm --prefix frontend test` **1730 passed / 20 failed**（`frontend-vitest-final.log`；与基线同集，1 条 flake）。
- desktop：69 passed（`desktop-tests-final.log`）；docs anchor 27 项既有问题未新增；`git diff --check` 干净。
- 历史数字（207/39/2、5250/41）保留在上文，不再作为最终状态。

## 3. 其它门

- `npm --prefix desktop test`：69 passed。
- `.venv/bin/python scripts/build_harness_wheel.py --verify`：digest `7628bdf6…ad5ee`。
- `PYTHONPATH=. .venv/bin/python scripts/ha00_harness_contract_probe.py`：通过（不带 `PYTHONPATH`
  会 `ModuleNotFoundError: backend`，是调用方式问题，已记录）。
- `.venv/bin/python scripts/ha01_harness_install_proof.py`：failed=0。
- `PYTHONPATH=. .venv/bin/python scripts/ymc_packaging_proof.py`：base/extra 离线安装通过。
- `docker compose config --quiet`：exit 0。

## 3.1 AC31/AC32 当前状态（2026-11-02 更新）

此前本节记录的“typed 根账只接了 Plan、普通回合仍写 `agent_v2_root_budgets`、迁移已回退”已被 2026-11-02
的实现取代，不再成立。当前事实：

- **schema 能力分离**：`AgentControlStore(enable_orchestration=False, enable_typed_budgets=True)` 可在同一
  `agent.sqlite3` 增量建立 18 张 typed 表、无 `plan_*`；只读 inspect 不建表。Plan 能力仍由项目 flag +
  orchestration 决定（`tests/test_hup_budget_schema.py` 3 passed）。
- **租约生命周期**：heartbeat 在 claim 后立即启动、覆盖准备/执行/结算；1M CJK 重启节点与
  `tests/test_hup_lease_lifecycle.py` 通过。上一轮迁移回退的根因（准备期无续租）已修复。
- **typed 根账是唯一权威**：普通模型请求/摘要/transport retry 共用 `_RootRequestBudgetGuard`；
  普通工具 `dispatches`、语义路由 ModelDecision、child grant 都记同一 typed 账；
  `agent_v2_root_budgets` 在 backend 生产路径已无调用者，旧 API 只作兼容回读。
- **CAS 与 token 上界**：`TypedBudgetLedger.ensure_policy` 以 `expected_policy_digest` 调
  `update_budget_policy`（`tests/test_hup_budget_policy_cas.py` 2 passed）；可信
  `context_window/max_output_tokens` → `input_tokens/output_tokens` hard limit（
  `tests/test_hup_token_budget.py` 4 passed），无 `price_version` 不造 cost 上限。
- 完整证据与非目标见 [15-unified-budget](../15-unified-budget.md)；AC31/32 状态为通过。

## 4. 性能与真实质量

P06 两个窗口（都只作“当次样本”，样本很薄，不据此裁预算）：

```sh
P06_OUT=/tmp/hup-p06-zero.json P06_STUB_DELAY=0 P06_SHAPES=short P06_TURNS=3 \
  .venv/bin/python scripts/p06_perf_stream_baseline.py
# short：首事件 p50 39.0ms / 整回合 p50 88.8ms / 帧间隔 p50 0.049ms（n=6，thin_sample）

P06_OUT=/tmp/hup-p06-delivery3.json P06_STUB_DELAY=0.2 P06_CHUNK=480 P06_TIMEOUT=180 \
  P06_SHAPES=short P06_TURNS=2 .venv/bin/python scripts/p06_perf_stream_baseline.py
# short：首个 delta ~304ms、整回合 ~304ms（n=3，thin_sample；条件已记录）
```

两次都带 `conditions.stub_delay_*`；第一次 `P06_STUB_DELAY=300ms/CHUNK=24` 的尝试在直连 stub
对照组 20s 超时（帧太多），按 AGENTS 用 `P06_CHUNK` 调整并记录，不改预算阈值。

加厚尝试（2 进程 × 8/4 回合）：

```sh
P06_OUT=/tmp/hup-p06-zero2.json P06_STUB_DELAY=0 P06_SHAPES=short P06_TURNS=8 P06_PROCESSES=2 ...
# n=14：首事件 p50 38.96ms / 整回合 p50 89.24ms —— 但窗口 load1 峰值 2.522 ≥ 2.0，脚本判定环境阻塞
P06_OUT=/tmp/hup-p06-delivery4.json P06_STUB_DELAY=0.2 P06_CHUNK=480 P06_TURNS=4 P06_PROCESSES=2 ...
# 首个 delta ~304ms 量级 —— 同样因 load1 峰值 2.492 被判定环境阻塞
```

因此那两次**没有**有效的预算判定。安静窗口重跑（1 进程，仍走同一量具/阈值）：

```sh
P06_OUT=/tmp/hup-p06-quiet2.json P06_STUB_DELAY=0 P06_SHAPES=short P06_TURNS=10 P06_PROCESSES=1
# exit 0（安静门通过，n=9）：首事件 p50 38.68ms、整回合 p50 88.02ms、帧间隔 p50 0.052ms
P06_OUT=/tmp/hup-p06-delivery-quiet2.json P06_STUB_DELAY=0.25 P06_CHUNK=960 P06_TURNS=4 P06_PROCESSES=1
# exit 0（安静门通过，n=3）：首个 delta p50 352.1ms、整回合 p50 352.1ms（≥200ms 交付窗）
```

结论：零延迟预算窗与 ≥200ms 交付窗各有一份**有效**样本；样本仍薄（n<100），不据此改预算，
但“无判定”已解除。长流式/设备帧率与真实模型质量仍未测（无授权 Provider）。



## 4.1 固定形状（进程内）对照

```sh
PYTHONPATH=tests:. .venv/bin/python scripts/hup_shape_perf_probe.py --out /tmp/hup-shape2.json --turns 5
# {"ordinary_turn": n=5 p50 111.0ms, "plan_1_step": 56.2ms, "plan_3_steps": 133.6ms}
# AC38 补：child_batch_2 p50 235.2ms（n=3，38-shape-child.json）；设备帧率 p95 16.8ms（38-frame-rate.json）
```

条件是**进程内 scripted Provider、无网络、不作预算判定**：它只说明 Plan 路径的额外编排开销
（3 步 ≈ 普通回合 + 约 2×39ms），不是 Provider/设备性能。child 形状与设备帧率已由 AC38 证据补测（见上）。

## 4.2 可恢复基线

`docs/implementation/evidence/hup/snapshots/`：`git stash create` 的悬空提交
`e41bbedc…`（tracked 差异）+ `untracked-sources-20261101.tar.gz`（549 文件，sha256 `af33cd0f…`）。
它让失败可逐 node 归因；2026-11-02 又用 HEAD `d36fc83` 做 pre-implementation 对照（32 既有/5 发布资产差异/1 fixture/2 新 node），见 `37-head-attribution.md`。

## 5. 视觉证据

`docs/implementation/evidence/hup/visual/`：`home-390-light.png`、`settings-390-dark.png`、
`plan-dialog-390.png`、`plan-reviewing-1600.png`、`plan-completed-1600.png`、`provider-error-1600.png`。
来自生产构建 + 真后端；长中文、窄屏、浅深色与错误/未知状态在对应 browser spec 里有几何/文案断言。
- 真实 Provider canary **未授权、未跑**；受控 scripted Provider 只证明执行合同，不认证文学质量。
- 截图矩阵（宽窄/浅深/冷启动/长计划/错误 unknown）未系统采集；已有定向浏览器截图能力，
  本轮以几何与可访问性断言代替，如实列为未完成项。

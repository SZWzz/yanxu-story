# Harness 0.5.0a1 升级：进度与发现

## 2026-11-02：HUP-00–19 完成后的原 H50 状态

- 原 54 项逐行状态见 [acceptance](harness-0.5.0a1-acceptance.md)；
  本轮新增 AC26 policy CAS（`tests/test_hup_budget_policy_cas.py`）、AC31 token hard limit
  （`tests/test_hup_token_budget.py`）、AC24/46 跨进程恢复与组合故障证据。
- H50-12/13 的“待实施/未运行”已更新为完成（HUP-07/16、HUP-08–13）。
- 仍保留：AC51 全量浏览器 39 条既有失败逐 node 签名；AC54 全量门有 40 Python/21 前端既有失败；
  macOS/Windows 安装器与 Docker 实机、真实 Provider canary 外部未跑；M2 独立结论不因本轮自动改绿。
- 最终门（2026-11-02 留档）：Python **5277/40/19/0 deselected**（`evidence/hup/18-gates/python-full-final-nodeselect.log`）；前端 **1730/20**（与基线同集）；浏览器全量 **232/21/2**（`evidence/hup/18-gates/browser-full-final6.log`，21 条逐 node 见 `51-browser-disposition.md`）；desktop 69；docs anchor 27 项既有问题未新增。

## 2026-11-01：明确接续顺序，下一主任务为R05生产闭环

作者询问下一步。今天只复跑原显式预算反例，仍2 failed（0.22s、vaultguard clean），未新增测试或修改实现。调用关系确认Plan执行helper及typed meter仍没有生产装配。接续按[四批安排](harness-0.5.0a1-next-steps-2026-11-01.md)：先修两个预算问题并使原三份共10反例通过，再完成经当前AgentService/执行槽/CoreHarness的三步生产链，随后接现有作者UI，最后补齐原范围的扩展/child grant/辅助计量/完整故障与安装生命周期。原54项验收不缩减，M1不重做，M2不因独立helper/示例成功而关闭。已更新计划入口和DeepSeek交接入口；本轮仅检查/编排，未实施。

## 2026-10-31 第三次独立复验：退款关闭，显式渲染上限仍未满足

原两轮8反例全部通过；35个H50文件137 passed，兼容组267 passed（vaultguard均clean）。退款证据三态及相邻release helper已修，第二轮退款缺陷按当前覆盖关闭。渲染新增2反例失败：max_bytes=10仍输出12字节，只是将自报budget抬成12；max_tokens=40在optional先于required时最终估算56（两条均保留）。后者为本次新增token分支缺陷。R05生产Plan/typed meter/作者界面依旧未闭环，M2不予整体验收。证据和明确修复要求见[第三次复验](reviews/2026-10-31-h50-third-review.md)、[新反例](reviews/2026-10-31-h50-budget-cap-probes.py)。本轮未改生产实现或原反例。

## 2026-10-31 第二次独立复验：原反例转绿，退款与渲染边界仍有缺口

原始独立5反例全部通过；35个H50文件128 passed，兼容组267 passed，vaultguard均clean。新增3个边界反例失败：提供空phase log或持久entered与False回调矛盾时，已进入执行后的超时仍会退额（P1）；两条required的渲染漏算分隔符，10字节预算返回12字节（P2）。R01/R02原问题修复事实保留，R03不予完全关闭，R04旧裁剪问题已修但新渲染上限仍待修；R05生产接线/作者界面依旧未完成，M2仍不予整体验收。详见[第二次复验](reviews/2026-10-31-h50-recheck.md)和[追加反例](reviews/2026-10-31-h50-recheck-probes.py)。本轮仅复验/记录，不改生产实现。

## 2026-10-31 复核缺陷修复：R-H50-01…04 关闭，M2 仍未闭环

按[独立复核](reviews/2026-10-31-h50-independent-review.md)修复四项实现缺陷，[离线反例](reviews/2026-10-31-h50-independent-probes.py)5/5 转绿，详见[修复记录](reviews/2026-10-31-h50-review-fixes.md)。

| 条目 | 修复位置 | 反例 | 新回归 |
| --- | --- | --- | --- |
| R01 Provider ERROR/ABORTED 被记完成 | `step_execution.py#execute_step` 改走 `run_agent_loop_result`，终态按枚举落格；deferred→`suspended`+`unresolved_operations`；取消前置→`cancelled` | `test_provider_failure_does_not_persist_a_completed_step[error/aborted]` | 失败不解锁后继、deferred、pre-dispatch 取消 |
| R02 重建计量器把旧 SETTLED 预留当派发权 | `dispatch_metering.py#reserve` 两层判据（状态 + `dispatch_phases.py#claim` 的持久 CAS）；`runner.py` 收到 `None` 发 `dispatch_replayed` 且零 Provider | `test_new_meter_does_not_authorize_an_already_settled_dispatch` | 两把计量器抢同一身份只 1 个成功；CoreHarness 零调用 |
| R03 已派发后超时释放整笔预算 | `step_budget.py#run_with_reservation`：`entered()` 为真/无证据 → `unknown` 占额，只有明确未派发才 `release` | `test_timeout_after_dispatch_does_not_release_its_budget` | 无证据不退款、有证据才释放；旧"失败即退款"合同已改正 |
| R04 required 材料被 8000 字节静默截断 | `step_execution.py#render_manifest_prompt`：required 整条保留或派发前拒绝，optional 丢弃带原因，run 快照记 `rendered_prompt_digest`/`material_decisions`；`run_step_with_manifest` 改为渲染→publish→执行 | `test_required_material_is_not_silently_truncated_for_dispatch` | required 超预算拒绝、artifact-only required 拒绝、digest 由实送文本独立重算 |

顺带修好一条本轮之前就红的既有守卫：`dispatch_phases.py`/`step_manifest_log.py` 曾在 runtime 自己连 SQLite，现统一走 `backend/sqlite_support.py#open_writable`（`tests/test_agent_core_boundaries.py` 20 passed，未放宽白名单）。

当次门：复核反例 5 passed；`tests/test_h50_review_regressions.py` 17 passed；34+1 个 H50 文件 127 passed；Core/制品/守卫/宿主合同/bootstrap 267 passed；`tests/agent_runtime`+`tests/agent_core`+边界 1546 passed / 1 skipped；全程 `-p vaultguard` clean。

第二次复验（[recheck](reviews/2026-10-31-h50-recheck.md)）再修两处：RR-H50-03 退款证据改成三态（持久 entered 不可被 False 回调覆盖、空日志不退款、矛盾按 unknown），RR-H50-04 渲染预算按最终文本计费并计入分隔符，同时把请求预算/硬上限分开、接上 `ContextPolicy.trigger_threshold` 的 token 预算；反例 3/3 转绿，两轮共 8/8。

（2026-11-01 状态；2026-11-02 已由 HUP-04–17 完成：生产 Plan 执行链/meter 注入、作者界面、W−R−S 生产装配、扩展/child grant/辅助计量/进程故障链均有当次证据；见 acceptance 补记。）

下文为实施方原有阶段记录，含历史状态和未同步描述；当前版本及独立复核以本节为准，历史通过数不替代本轮证据。

## 2026-10-31 独立复核：M2不具备整体验收条件

作者要求核对“实施完毕”结论。当前已安装正式0.5.0a1且wheel摘要正确；独立复跑全部34个H50测试文件109 passed，Core/制品/守卫/宿主合同/bootstrap组267 passed，vaultguard均clean。新增离线合同反例5 failed，复现四项实现缺陷：Provider ERROR/ABORTED仍持久化completed；meter重建后把旧SETTLED预留重新返回；已派发后超时释放预算；required材料被8000字节静默截断。Plan执行/typed meter尚无生产装配调用者，前端Plan闭环未实现。M1已有证据保留，M2不予整体验收。详见[独立报告](reviews/2026-10-31-h50-independent-review.md)及[可复跑反例](reviews/2026-10-31-h50-independent-probes.py)。本轮不改生产代码、依赖、真实vault或服务。

下文为实施方原有阶段记录，含历史状态和未同步描述；当前版本及独立复核以本节为准，历史通过数不替代本轮证据。

日期：2026-10-30（Asia/Shanghai）。状态：**M1（H50-00–02）已完成；M2 只到控制面（H50-03–07 第一片），H50-08–14 未实施**。阶段小结见 [evidence/h50/H50-status-2026-10-30.md](evidence/h50/H50-status-2026-10-30.md)。

入口：[唯一方案](../superpowers/plans/2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md)、[交接指令](harness-0.5.0a1-deepseek-handoff.md)、[验收](harness-0.5.0a1-acceptance.md)、[前置评估](harness-0.5.0a1-assessment.md)。

## 当前事实

- 本轮交付是方案与交接材料，未切换依赖、安装包、运行时或真实数据库。当前仍采用 `0.3.0a1`。
  - **2026-11-01 更正**：上面这条只属于 2026-10-30 编制时。H50-01 之后 pin 与实际安装都是
    `0.5.0a1`（`vendor/harness/yanxu_harness-0.5.0a1-py3-none-any.whl`，digest 见
    `scripts/harness_artifact_pins.py`）；`VERSION` 的 `0.6.0a1` 是应用版本。历史段落不改写。
- 目标为正式 `0.5.0a1`；包含跨过的 0.4 扩展部署及 0.5 编排、执行绑定、typed 预算、步骤资料和关联诊断。
- M1 为制品/现有行为兼容；M2 为新能力的持久/恢复/API/界面闭环。两者单独记录，不能互相代替。
- 现有 MCP、子任务、授权、预算、上下文与 checkpoint 按当前代码复用。当前工作树有大量既有修改，实施前重新基线。
- 架构采用宿主控制存储公开 port 适配与当前 CoreHarness 执行；H50-03 固化逐方法映射，H50-04 证明真正同事务。

## 任务状态

| 任务 | 交付 | 状态 | RED / GREEN / 证据 |
| --- | --- | --- | --- |
| H50-00 | 当前树基线和合同盘点 | 完成 | 基线见 [evidence/h50/H50-00-baseline.md](evidence/h50/H50-00-baseline.md)；聚焦门 105 passed、`tests/agent_core` 188 passed、HA00/HA01 exit 0（AC01–03） |
| H50-01 | 正式制品/依赖/守卫 | 完成 | RED 8 failed → GREEN 23/113 passed；PyPI+Release+tag 三方核对 digest `7628bdf6…ad5ee`、提交 `c6f8dca`；树外离线安装 failed=0（AC04–07） |
| H50-02 | 取消与既有恢复兼容；M1 | 完成 | core 189 passed；新增宿主闸门 3 passed；修掉“启动前取消报 completed”的宿主缺陷并补 `run_canceled`；runtime+mcp 1443 passed/1 skipped/1 满载偶发（AC08–10） |
| H50-03 | owner/身份/port ADR | 完成 | ADR `docs/architecture/adr-h50-host-control-store.md`；`scripts/h50_port_capability_probe.py` 16/16 PASS；`tests/test_h50_control_capability.py` 5 passed（含“protocol 在 ≠ 能力开”实测） |
| H50-04 | 控制存储与原子准入 | 基本完成 | `backend/agent_control_store.py` + `tests/test_h50_control_store.py` **18 passed**：四表原子准入、4 个写点注入回滚、重复/跨进程 claim 拒绝、过期租约原 request 续领 fence 递增、request 幂等、ready 分页不饿死、只读/预检零建表、未知 schema 拒绝、备份恢复带控制表；顺带修掉 WAL 副本无法只读打开导致恢复失败的既有缺陷；outbox 投递与 retry_step 留给 H50-11/12 |
| H50-05 | 扩展装配与生命周期 | 已完成（2026-11-02） | 第一片：`backend/agent_runtime/deployment.py`（包的 `plan_extensions`→`open_extensions`→`open()`，指纹由包算）+ `tests/test_h50_deployment.py` 4 passed（跨进程同指纹、身份变化敏感、可见性漂移、关闭幂等、无秘密/无绝对路径）。扩展 manifest/MCP 绑定/owned-borrowed 由 HUP-14/30 接上（`tests/test_hup_plan_mcp.py` + mcp_host 144 passed） |
| H50-06 关闭后拒绝 | `make_dispatch_guard(deployed_open=…)`：`aclose()` 后返回 `deployment_closed`（修复前实测仍放行）；`tests/test_h50_closed_deployment.py` 1 passed |
| H50-06 | 执行绑定与派发复核 | 已完成（2026-11-02） | HUP-04 `ApprovedPlanExecutor` claim/binding/fence + HUP-23 派发前/预算后复核（`test_hup_plan_execution.py` / `test_hup_plan_contracts.py`） |
| H50-07 | 唯一预算及旧账映射 | 已完成（2026-11-02；旧账映射+HUP-15 typed 权威） | `backend/agent_runtime/shared_budget.py` + `tests/test_h50_shared_budget.py` 6 passed：一份 reservation 覆盖 plan+task_root、超额整笔拒绝且不改 usage、unknown 继续占额、缺策略时宿主入口拒绝（实测裸 reserve 不拒） |
| H50-07 派发门 | `backend/agent_runtime/step_budget.py` + `tests/test_h50_step_budget.py` 2 passed：预留失败不执行、成功计 1 次派发、执行失败释放预留不吞额 |
| H50-08 阶段事实 | `backend/agent_runtime/dispatch_phases.py` + `tests/test_h50_dispatch_phases.py` 2 passed：entered 幂等、entered 后不释放、中断按 unknown 收尾 |
| H50-08 unknown 不退款 | `tests/test_h50_unknown_not_refunded.py` 1 passed：unknown 之后的迟到 release 不会退回用量 |
| H50-08 重放 | `tests/test_h50_dispatch_replay.py` 1 passed：同身份重放返回同一预留（SETTLED）、用量保持 1；身份稳定是调用方责任 |
| H50-07 旧账迁移 | `tests/test_h50_legacy_budget_migration.py` 1 passed：旧根预留迁移出稳定 `typed_reservation_id`，重放不双扣（账本仅 1 条） |
| H50-08 | 真实/辅助/retry派发计量 | 已完成（2026-11-02；HUP-15/AC32 摘要/决策/retry/工具 dispatches） | meter 已接进 `CoreHarness._budgeted_stream_fn` + `_MeteredStream`：额度 1 时第二跑在 Provider 之前被拒（`budget_refused`、零第二次调用、usage 不变），成功派发结算 `actual=1/reserved=0`，未知结果 `unknown` 继续占额；`tests/test_h50_dispatch_metering.py` 1 + `tests/test_h50_shared_budget.py` 9 passed，`test_core_runner.py` 147 passed。retry/摘要/决策/工具入口已由 HUP-15/AC32 接上（`tests/test_hup_unified_budget.py`、`test_hup_decision_budget.py`、`test_hup_token_budget.py`）。 |
| H50-09 | Step source/context/manifest | 已完成（2026-11-02） | HUP-05：manifest 先落库再执行、required/optional 渲染上限、完整 Provider W−R−S（`test_hup_plan_execution.py` + 渲染反例 10 passed） |
| H50-10 批准≠工具审批 | `tests/test_h50_plan_approval_vs_tool_approval.py` 2 passed：工具决策入参无 plan/binding；写类工具三模式都要求作者确认 |
| H50-10 创建路径 | `tests/test_h50_plan_creation_paths.py` 1 passed：`create_candidate(` 只允许出现在服务定义与计划路由（防对话路径偷偷建计划） |
| H50-10 | 作者候选/批准/控制API | 已完成（2026-11-02；前端/模型候选已做） | 服务层 `backend/agent_plan_service.py` 8 passed + HTTP `backend/http/routers/agent_plans.py` 3 passed（TestClient：能力关闭 409、create→review→approve→read→events→pause→resume→cancel、冲突 `version_conflict`、外项目 404）；挂载在 `api_router` 继承 `require_auth`，principal 服务端派生。前端/模型候选由 HUP-08/09 接上（`plan-authoring.spec.ts` 3 passed；`POST /plans/draft`）。 |
| H50-11 顺序执行 | `backend/agent_runtime/plan_executor.py` + `tests/test_h50_plan_executor.py` 1 passed：两步计划按依赖顺序真实执行（claim→manifest 先落库→执行→验收），验收 2 条、无剩余 ready |
| H50-11 | 调度/证据验收/产物 | 已完成（2026-11-02） | HUP-06：真实执行槽 → 产物 → 只读验收 → finalize；三步 e2e accepted/产物可读（`test_hup_plan_execution.py`） |
| H50-12 重试额度 | `tests/test_h50_retry_budget.py` 1 passed：拒绝→计划 paused（直接 retry 被拒）→ resume → retry，用量保持 1 |
| H50-12 重规划额度 | `tests/test_h50_replan_budget.py` 1 passed：已结算 1 次用量后 `request_replan`，用量仍为 1（不是重置） |
| H50-12 崩溃窗口判定 | `backend/agent_runtime/step_recovery.py` + `tests/test_h50_step_recovery.py` 1 passed：dispatch→wait→settle_task→accept→done 五态判定（只读，不派发） |
| H50-12 | 进程故障/重规划/outbox | 已完成（2026-11-02） | HUP-07 真实 `os._exit(9)` 恢复、HUP-16 跨进程故障矩阵 61 passed；重规划额度不刷新 `test_h50_replan_budget.py`；outbox 重投 `test_h50_outbox*` |
| H50-13 | 对话内计划与状态界面 | 已完成（2026-11-02） | HUP-08–13：作者入口/审阅/批准/控制/产物/预算/来源 UI；浏览器 plan-authoring / plan-step-approval / plan-rejected-retry / ui-review-regressions 等全绿 |
| H50-14 项目删除清理控制面 | `backend/agent_database.py` 补 `namespace` 维度删除；`tests/test_h50_control_delete.py` 2 passed（删项目后 `plan_records`/`step_context_manifests` 归零；真实 claim+run 的 `tasks`/`runs`/`task_claims`/`claim_counters` 也归零），备份+删除门 38 passed |
| H50-14 恢复不自动执行 | `tests/test_h50_restore_no_autoexec.py` 1 passed：备份恢复带回计划与 ready 候选、但不带回绑定/Task（打开控制库也不派发） |
| H50-14 性能 | 预算窗口（`P06_STUB_DELAY=0`）第一次因 load1 2.256 ≥ 2.0 判环境阻塞，第二次 exit 0（事件序列完整）；生成→交付窗口（delay=220 + short）socket 超时，未判通过 |
| H50-14 前端门 | `npm --prefix frontend run typecheck` exit 0；`npm --prefix frontend test` 1720 passed / 21 failed（8 文件，全部是 0.6.0 既有 UI 改动：design guards、Timeline/Composer/App/ProjectShell/agent service；本轮未改 `frontend/src`） |
| H50-14 sidecar | `desktop/scripts/build-sidecar.py --clean` exit 0（PyInstaller 6.22.3，冻结产物 `desktop/resources/sidecar/yanxu-sidecar`）；`desktop/scripts/smoke-sidecar.py` exit 0（临时 cwd 启动，health/首页/vendor manifest/config 全通，`.storyide` 落在 vault）；安装器：`make --arch=arm64` exit 0（`Yanxu Story.dmg` 147MB，本次生成），`--arch=x64` 按设计拒绝（sidecar 架构不匹配，需 x64 解释器重建 sidecar） |
| H50-14 | 生命周期/安装/桌面/最终验收 | 已完成（本机；安装器/Docker 实机外部未跑） | `scripts/ymc_packaging_proof.py` 新 wheel 证据 9/9 checks（base 无 SDK/惰性、extra 读到 `mcp==2.3.0`、离线 wheelhouse 安装）、`docker compose config --quiet` exit 0、`npm --prefix desktop test` 69/69；常设门：`p10_core_only_demo.py` exit 0（model_calls 3、无 pydantic_ai/agent-harness 导入、零子进程）；`p10_install_start_proof.py` exit 1（要求干净工作树，本树 215+ 未跟踪文件 → 环境前提不成立）；`p01_vendor_reference.py --verify` exit 1（p01 参考样本不在本树，既有缺口）。sidecar build/smoke、hidden imports、安装器 make、备份删除与性能门由 HUP-17 接上（desktop 69 passed；frozen sidecar Plan 短闭环；安装器仅未签名本机构建；Windows/Linux/Docker 实机外部未跑） |

## 已知问题与实施观察点

1. 前置隔离测试的 35 passed 与 Core 187 passed / 1 failed 不是 H50 执行结果，不预填 AC。HA00 missing=[] 也不证明新控制 port 已适配。
2. 启动前取消的旧测试结果断言与新版零派发行为冲突；需要同步语义，不恢复旧 Provider 请求。
3. 产品任务/批次不是天然的上游 execution Task；需要稳定映射，不能重命名后宣称协议兼容。
4. 原子 Step admission、预算多 scope 和 manifest 请求前提交是最大接入风险。相同数据库文件、薄 facade 或 type-check 通过都不能代替故障/并发证据。
5. 旧子任务额度与 typed budget 不能双扣；旧 receipt 无 handler 阶段事实时不能退款；活跃旧执行不热切换计量 owner。
6. 上游 reference DefaultHarness 的装配语义需在当前 CoreHarness hooks 上完整落实；遇到公开 API 缺口记录阻塞，不拷贝私有实现。
7. Plan批准、Step验收、具体工具批准是三种不同事实；候选生成完成不能替代任意一种。
8. schema、包版本、产品版本独立；禁用能力不等于数据已 downgrade，真实旧库需另外安全升级流程。

## 本轮方案编制验证

只读核对正式发行合同/端口与当前宿主，新增计划、交接、进度及待验收表；文档检查命令与结果在执行后追加。本轮不运行实现回归、真实 Provider 或真实 MCP，不沿用前置测试作为当前功能通过结论。

本轮实际检查：

- `.venv/bin/python scripts/docs_anchor_check.py` 对本轮四份新文档逐一指定路径，附 `--show-unverifiable`：exit 0，锚点总数0、无从判断0。该工具没有识别出符号锚点，因此此结果只说明没有报告锚点错误，不证明架构或未来符号可用。
- 独立文档结构检查（临时Python脚本）：15个任务编号连续、54个AC编号连续且全为待验收；四份文档相对链接目标均存在；UTF-8/末尾换行/无行尾空格通过。
- `git diff --check -- docs/superpowers/plans/README.md docs/implementation/rebuild-progress.md`：exit 0；新文件的空白由上述结构脚本检查。
- 只读 `importlib.metadata.version('yanxu-harness')`：仍为 `0.3.0a1`。没有安装或运行新能力，没有运行实现测试。文档编制无环境阻塞。

## 阶段记录格式

实施者按时间追加：任务/输入 HEAD 与 dirty 范围、RED node/失败原因、修改与权威边界、GREEN命令/结果、关联回归、迁移/API变化、AC映射、剩余风险/环境阻塞。既有证据保留日期/源码归属，不覆盖历史数字。

## 2026-11-01 综合计划承接生产闭环与 UI

作者要求整合此前评审/下一步/UI，由 DeepSeek 实施。当前执行顺序见 [HUP-00–19 综合计划](../superpowers/plans/2026-11-01-harness-ui-production-completion-deepseek-plan.md)，配套 [40项补充验收](harness-ui-production-completion-acceptance.md)、[任务进度](harness-ui-production-completion-progress.md)和[交接指令](harness-ui-production-completion-deepseek-handoff.md)。原H50 54项完整保留，不重做M1；新增十项UI问题全部映射到任务，Plan作者操作链与完整生产/故障/安装验收同时覆盖。

编制阶段再次合跑三份原独立反例：8 passed / 2 failed（0.99s、vaultguard clean），仍为显式byte/token上限两项。本轮只编制文档与复核，未实施生产修复，不把历史全量/前端/发布证据记为本轮通过。

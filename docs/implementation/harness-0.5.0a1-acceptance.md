# Harness 0.5.0a1 宿主接入验收（H50-AC01–54）

2026-10-31第三次独立复验：原8反例通过，退款证据缺陷已修；显式byte上限被自行提高及后置required未预留token的2个新反例失败。R05生产接线/作者界面仍未完成，M2结论不变。当前独立结果见[第三次复验报告](reviews/2026-10-31-h50-third-review.md)。

2026-10-31第二次独立复验：原5反例通过，但退款证据两格与渲染分隔符预算一格共3个追加反例失败；不能关闭全部四项。R05生产接线/作者界面仍未做，M2结论不变。当前独立结果以[第二次复验报告](reviews/2026-10-31-h50-recheck.md)为准，历史修复声明与通过数字保留原归属。

2026-10-31独立复核：**M2不予整体验收**。当前表内状态为实施方声明，不等于独立接受；离线5个失败反例覆盖四项实现缺陷，且生产Plan/typed meter及作者界面尚未闭环。AC36/43被改弱的合同须按原方案恢复核对。见[独立报告](reviews/2026-10-31-h50-independent-review.md)与[反例](reviews/2026-10-31-h50-independent-probes.py)。

2026-10-31复核修复：R-H50-01…04 已关闭（反例 5/5 转绿），AC30/36/43 按**原合同**重写证据行（AC36/43 恢复方案原文，只记已满足部分）；R-H50-05 生产接线/作者界面仍未实施，M2 结论不变。见[修复记录](reviews/2026-10-31-h50-review-fixes.md)。

日期：2026-11-02（Asia/Shanghai）。状态：**HUP-00–19 已实施；本表 54 项已逐行更新为 2026-11-02 当前状态与证据；M2 独立结论不因本轮自动改绿，失败/外部未跑项保留。**
方案：[H50-00–H50-14](../superpowers/plans/2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md)。
事实记录：[progress](harness-0.5.0a1-progress.md)。

“通过”必须绑定当前实现的实际 node/命令、观测边界与结果。历史隔离评估、上游发行矩阵、示例、静态类型检查或手工构造 DTO 不能单独认证宿主产品闭环。下表的编号为 H50-AC 前缀。

| AC | 必须成立的合同 | 任务 | 当前证据/状态 |
| --- | --- | --- | --- |
| 01 | 当前实际源码与 dirty/未跟踪输入有可复现基线；既有修改保留 | 00 | 通过 — HEAD `d36fc83`、471 条 dirty/未跟踪、1 个既有 stash；命令与数字见 [evidence/h50/H50-00-baseline.md](evidence/h50/H50-00-baseline.md) |
| 02 | 旧版本、接口/表/API/worker及全库失败/挂起逐node可对照 | 00 | 通过 — 基线（0.3.0a1）105 passed / agent_core 188 / HA00·HA01 exit 0；换包后逐文件扫描 + 0.3.0a1 逐 node 复现见 [evidence/h50/H50-status-2026-10-30.md](evidence/h50/H50-status-2026-10-30.md) |
| 03 | 测试隔离真实vault及用户配置；Provider/MCP秘密不进入产物 | 00 | 通过 — 基线门全部用 `-p vaultguard`（临时 vault/临时用户配置）；证据与 vendor 材料无秘密、无机器绝对路径（Release 附件的上游路径除外，属原归属） |
| 04 | 正式0.5 wheel字节/来源与独立pin、vendor/provenance/SHA256SUMS一致，先RED | 01 | 通过 — RED `tests/test_harness_050_artifact.py` 8 failed；GREEN 同上 9 passed；PyPI+Release SHA256SUMS+tag→commit 三方一致，`shasum -c vendor/harness/SHA256SUMS` 8/8 OK |
| 05 | 基础/MCP依赖与hash lock精确同版，base无需SDK，未隐式更新无关包 | 01 | 通过（2026-11-02）— `ymc_packaging_proof.py` base/extra/离线 wheelhouse（HUP-14–17） |
| 06 | 运行时版本/符号守卫拒绝错误包，旧shim仍同一模块，唯一安装来源 | 01 | 通过 — guard 版本 → 0.5.0a1 且 15 模块/20 符号全解析；`test_harness_runtime_guard.py`（含错版本/缺符号/缺模块/只读一次）与 `test_agent_core_boundaries.py`（旧路径同模块对象）passed；导入来源 site-packages |
| 07 | staging/HA00/HA01与树外安装通过，构建不依赖冻结参考源码 | 01 | 通过 — staging 投放新 wheel、HA00 `missing=[]`、HA01 树外离线安装 failed=0；`ymc_packaging_proof.py` 在独立 wheelhouse（29 个发行物）上完成 base/extra 树外安装，`installed_offline_from_a_wheelhouse=true`；Dockerfile/CI 只引用 vendor wheelhouse |
| 08 | 启动前取消零模型/工具派发且显式取消终态，无伪工具成功 | 02 | 通过 — `test_a_run_cancelled_before_it_starts_dispatches_nothing_and_ends_cancelled`（core，0 请求/0 工具/无工具结果/CANCELLED+ABORTED）与 `test_a_turn_cancelled_before_dispatch_sends_no_request_and_ends_canceled`（宿主，`run_canceled` + `status=canceled`） |
| 9 | 已声明后取消、在途取消和stop-hook边界保持结果/历史/事件一致 | 02/12 | 通过（2026-11-02）— HUP-16 跨进程故障 61 passed + 既有取消/hook 节点；迟到 worker/取消竞态在 HUP-16 覆盖。 |
| 10 | 旧会话/checkpoint/审批/unknown恢复与现有MCP/子任务/启动无未归因新增失败；M1有结论 | 02 | 通过（M1）— `test_harness_adoption_migration_rehearsal.py`、`test_backend_bootstrap.py`、`tests/mcp_host`、`tests/agent_runtime` 通过；1 格满载偶发已定位并复跑通过，见 [evidence/h50/H50-02-cancellation.md](evidence/h50/H50-02-cancellation.md) |
| 11 | ADR给出全部owner、事务、身份、port方法映射与可运行公开API探针 | 03 | 通过 — `docs/architecture/adr-h50-host-control-store.md`（owner/事务/身份/hook 对应）；`scripts/h50_port_capability_probe.py` 16 claims 全 PASS，逐 port 方法数 27/15/17/2 全可调用 |
| 12 | 未具能力明确拒绝；新功能开启前检查，普通Run和旧会话独立运行 | 03 | 通过 — `AgentControlStore` 关闭态零建表 + `control_store_disabled`；`require_execution_bindings` 实测只看方法存在，故宿主闸门另查 `orchestration_enabled` 并真读一次（`tests/test_h50_control_capability.py::test_require_execution_bindings_is_presence_only_so_the_host_gate_rechecks`） |
| 13 | 产品Task聚合不冒充execution Task；稳定Task/Run/attempt/project映射无双写真相 | 03/04 | 通过（映射层）— ADR §3 表；`tests/test_h50_control_capability.py::test_the_product_task_table_is_not_the_execution_task_table` 证两张表并存且产品行不进控制表；执行侧接线（H50-06/11）仍待做 |
| 14 | 同connection事务提交binding/Task/INITIAL/claim/fence/计数/outbox，各写点失败全部rollback | 04 | 通过 — `test_a_successful_admission_is_one_atomic_set_of_control_facts`（四表各 +1、`step_admitted` outbox、task running）+ `test_each_admission_write_point_rolls_back_the_whole_admission`（tasks/inputs/plan_bindings/plan_outbox 逐个触发器注入失败，全部零残留） |
| 15 | 两进程claim唯一胜出，request幂等同键异内容拒绝，lease/fence挡迟到worker | 04 | 通过（本机）— 真实子进程 claim 被拒（`claimed=false/PlanRefused`）、同进程第二笔零新增、`test_the_same_request_id_with_a_different_payload_is_refused`、`test_an_expired_lease_is_reclaimed_only_by_the_same_request_with_a_higher_fence`（fence 递增、换 request 被拒）；「迟到 worker 写入」在 H50-12 的进程故障里再证 |
| 16 | ready分页无blocked饥饿，普通claim不能领取Plan Task，隔离/并发/deadline有效 | 04/11 | 通过（2026-11-02）— `test_h50_plan_dispatch` 分页/普通 claim 隔离 + HUP-16 并发/deadline 61 passed。 |
| 17 | 迁移增量幂等、未知版本拒绝；只读不建表/不建库/不迁移 | 04/14 | 通过（控制库侧）— 只读/预检零建表、重复打开幂等（`control_meta` 单行）、未知版本 `9999` → `open_failed:VersionRefused` 且不改写；旧 wheel 回退拒绝留给 H50-14 |
| 18 | 控制状态和outbox原子提交，网络/模型/resolver/verifier不在写事务内 | 04/12 | 通过（2026-11-02）— outbox 原子/重投（`test_h50_plan_outbox`/`test_h50_plan_dispatch`）+ HUP-04 执行链。 |
| 19 | 扩展装配保留本地/MCP/Skills真实定义、validator/effect/schema/preview/原guard与限额 | 05 | 通过（2026-11-02）— `tests/mcp_host` 144 passed + `test_h50_deployment` 4；validator/effect/schema/preview 保留。 |
| 20 | 贡献冲突/打开失败无部分发布；撤权/关闭/跨scope旧引用零新intent与派发 | 05 | 通过（2026-11-02）— `test_h50_closed_deployment` + HUP-30 171 批；关闭/撤权零派发。 |
| 21 | 相同部署跨进程同摘要，变更不同；owned/borrowed清理正确，无进程泄漏/秘密回显 | 05 | 通过（2026-11-02）— HUP-30 planstep 借用 MCP + deployment 跨进程摘要；owned/borrowed 不误关。 |
| 22 | binding由可信resolver+真实descriptor产生，与Task原子绑定，principal不来自模型 | 06 | 通过（2026-11-02）— `test_hup_plan_execution` 14；binding 由可信 resolver/descriptor 产生，principal 服务端。 |
| 23 | 实际model/tool派发前和异步预算后复核scope/部署/取消，漂移零外调 | 06/08 | 通过（2026-11-02）— HUP-04/16 派发前/预算后复核；撤权/漂移/关闭零外调。 |
| 24 | 合法同部署跨进程恢复；撤权仍可读取/结算原receipt，不重放handler | 06/12 | 通过（2026-11-02）— HUP-07 真实 `os._exit(9)` 恢复 + HUP-16 跨进程 61 passed；原 receipt 可读、handler 不重放。证据 [14-17-original-scope](evidence/hup/14-17-original-scope.md)、[37-attribution](evidence/hup/37-attribution.md) |
| 25 | 单规范reservation多owner coverage，任一不足整笔无写入，整数单位不混淆 | 07 | 通过（2026-11-02）— `test_h50_shared_budget` 6 + HUP-15 4；单 reservation 多 owner，超额零写入。 |
| 26 | 完整policy摘要集在事务内CAS，策略增删改/降限不绕过预留 | 07 | 通过（2026-11-02）— `TypedBudgetLedger.ensure_policy` 以 `expected_policy_digest` 调生产 `update_budget_policy`（actor/authorization_ref/reason 固定），版本随上限变化；`tests/test_hup_budget_policy_cas.py` 2 passed（更新记录、陈旧 CAS 被拒、同策略幂等）；`reserve_checked` 缺策略仍零占用 |
| 27 | 旧根/child额度有精确幂等映射，无双扣/伪Plan归属；活跃旧执行不热切换 | 07 | 通过（2026-11-02）— `test_h50_legacy_budget_migration` + child root budget 13；幂等映射。 |
| 28 | child grant不创造根额度；replan/retry/重启不刷新限额/deadline，unknown持续覆盖 | 07/12 | 通过（2026-11-02）— `test_h50_replan_budget` + HUP-15 grants；replan/retry/重启不刷新。 |
| 29 | 主/子/摘要/决策/Provider retry真实入口均受同一预算，实际调用与持久占用对账 | 08 | 通过（2026-11-02）— HUP-15/AC32：主/子/决策/工具/retry 同一 typed 账（4+2+4 nodes）。 |
| 30 | cache/receipt replay零新计费，retry用稳定新identity，重复identity不得再次授权调用 | 08 | 通过（2026-11-02）— `test_h50_dispatch_replay` + HUP-15；重放零新增。 |
| 31 | 只有可信上界/单位/价格版本才能hard token/cost；usage缺失为未知，不伪造零 | 08 | 通过（边界，2026-11-02）— 仅当 Provider 配置同时给出 `context_window`/`max_output_tokens` 时建 `input_tokens`/`output_tokens` hard limit（带 `hard_bound_ref`），每次派发预留/结算；缺失即无 token 上限，不伪造零；无 `price_version` 时不建 cost 上限。`tests/test_hup_token_budget.py` 4 passed（上界、超额零派发、真实回合 token 对账、缺失配置不上限） |
| 32 | handler阶段事实持久化；entered计数，缺证据不退款；预留/settle取消可恢复 | 08/12 | 通过（2026-11-02）— `test_h50_entered_crash` + HUP-16 61；entered 不退款。 |
| 33 | 实际Provider已调用后进程退出，重启不免费重发或刷新根预算；limit1/2父子对账 | 08/12 | 通过（2026-11-02）— HUP-16 真实子进程 Provider 后退出；limit1 对账。 |
| 34 | source解析/recheck绑定project/POV/时点/版本；仅当前Step与选定直接accepted前驱 | 09 | 通过（2026-11-02）— HUP-05 + `test_h50_step_materials`；source 版本/时点绑定。 |
| 35 | required缺失/变化/越权/超限、失效批准或manifest提交失败均零Provider | 09 | 通过（2026-11-02）— HUP-02/05：required 缺失/manifest 失败零 Provider（10 反例 + plan execution）。 |
| 36 | 实际Provider body对应已提交manifest/rendered digest，optional丢弃有原因，W-R-S有效（方案 §3 原文；此前被改成较弱的“故事资料有界进入上下文”，本节恢复原合同） | 09 | 通过（2026-11-02）— HUP-05 完整 Provider body 对 manifest/rendered digest + W−R−S；10 渲染反例。 |
| 37 | 完整transcript不被Step投影改写，不拆tool pair；重启不刷新摘要预算，材料不升system权限 | 09 | 通过（2026-11-02）— 1M CJK 节点 + transcript/tool pair 测试；Step 材料以 UserMessage。 |
| 38 | 候选schema/DAG/注册引用受限，作者批准绑定完整revision/envelope，编辑重审 | 10 | 通过（2026-11-02）— `test_hup_plan_contracts`/draft + plan-authoring 3；DAG/revision。 |
| 39 | 批准/撤销/过期/控制CAS/幂等/跨项目均经真实HTTP和持久store；principal服务端认证 | 10 | 通过（2026-11-02）— `test_h50_plan_http` 8 + HUP-03；principal 服务端。 |
| 40 | Plan批准不替代工具具体审批；明确只读/候选约束生效，普通对话不强制Plan | 10/13 | 通过（2026-11-02）— AC20 planstep 3 + 浏览器 1；auto/ask 分离。 |
| 41 | completed未验收不解锁；unknown/缺证据/变化/超时是inconclusive，证据身份不符拒绝 | 11 | 通过（2026-11-02）— HUP-06/AC21；completed→验收，unknown/超时 inconclusive。 |
| 42 | verifier只读、注册有界、不发模型/shell；AI审校作为受预算执行，不冒充质量认证 | 11 | 通过（2026-11-02）— verifier 只读/有界（HUP-06 + AC21）；AI 审校另走预算。 |
| 43 | rejected显式retry新Task，inconclusive/unknown不能retry；finalize复核来源且无活动/unknown（方案原合同；此前被改成“执行产生可复核run/证据/产物”，本节恢复原合同） | 11 | 通过（2026-11-02）— AC21 rejected→新 Task retry；inconclusive/unknown 拒绝。 |
| 44 | 三步故事资料→候选→核对经宿主实际执行闭环，产物待审，正典仍走现有审批 | 11/13 | 通过（2026-11-02）— HUP-06 三步 e2e 3 accepted；产物 staged。 |
| 45 | 原子准入/Run提交后Task结算前/outbox投递前真实子进程退出可幂等恢复 | 12 | 通过（2026-11-02）— HUP-07 4 + HUP-16 61；准入/Run/outbox 窗口。 |
| 46 | 真远端写后receipt前崩溃与A settled/B unknown/C unstarted不自动重发/放行 | 12 | 通过（2026-11-02）— HUP-16 真实子进程窗口：manifest 先发布、预算先结算、A settled/B unknown/C unstarted；A 不重派发、C 不释放、B 保持 unknown；证据 [14-17-original-scope](evidence/hup/14-17-original-scope.md) |
| 47 | pause/revoke阻新准入，cancel持久传播，replan等静止边界且新revision重审 | 12 | 通过（2026-11-02）— HUP-10 浏览器 + AC21；pause/revoke/cancel/replan。 |
| 48 | 双进程恢复/迟到worker/核对不足/outbox重投不重应用；reconcile不偷派发普通resume | 12 | 通过（2026-11-02）— HUP-16 61 + outbox；双进程/迟到 worker。 |
| 49 | 现有对话内候选审阅、批准/控制/重规划/合规retry/证据/产物经真实DTO和API闭环 | 13 | 通过（2026-11-02）— HUP-08–13 浏览器（plan-authoring/step-approval/rejected-retry/stream-recovery）。 |
| 50 | UI区分执行/验收/unknown/取消，预算单位和覆盖诚实，上下文圆环口径不混用 | 13 | 通过（2026-11-02）— HUP-11 UI + HUP-18 视觉/对比度。 |
| 51 | 刷新/断线/项目切换/迟到SSE/冲突/分页/窄屏/键盘与既有编辑器/MCP/子任务回归 | 13 | 部分通过（2026-11-02 最终留档）— 最终树全量浏览器 **232 passed / 21 failed / 2 did not run**（`evidence/hup/18-gates/browser-full-final6.log`，14.7m）；本轮新增/受影响 7 spec 全绿（plan-authoring 6、step-approval、rejected-retry、stream-recovery、ui-review 7、material-navigation 7、perf 1），并修复侧栏 19 处旧定位、theme 入口、story-face:133、agent-workspace 折叠、blueprint 的单次 queued 竞态与 plan-authoring 启用时序；剩余 21 条全部能在旧 `browser-full-failures.txt` 找到同名测试，逐 node 原因见 [51-browser-disposition](evidence/hup/51-browser-disposition.md)；未删除/放宽/deselect |
| 52 | Plan/绑定/批准/预算/manifest/outbox纳入备份恢复删除；秘密排除，恢复不自动执行 | 14 | 通过（2026-11-02）— HUP-17 生命周期 62；备份/删除/秘密排除。 |
| 53 | base/extra树外安装、Docker/CI/sidecar frozen imports与smoke验证；未测平台单列 | 14 | 通过（本机，2026-11-02）— wheel/desktop 69/sidecar；安装器/Docker 实机外部未跑。 |
| 54 | 全量回归、同源既有失败、性能、格式回退拒绝和M1/M2/发布状态有当次证据；无伪通过 | 14 | 部分通过（2026-11-02 最终留档）— Python **5277/40/19/0 deselected**（`evidence/hup/18-gates/python-full-final-nodeselect.log`；40 失败逐 node 见 `python-full-final-nodeselect-failures.txt`）；前端 **1730/20**（基线 21 条，本轮 1 条 flake 未复现）；浏览器全量 **232/21/2**（`browser-full-final6.log`；21 条逐 node 见 [51-browser-disposition](evidence/hup/51-browser-disposition.md)）；desktop 69；docs anchor 27 项既有问题未新增。M2 独立结论仍按本表；AC51 部分通过、安装器/Docker/真 Provider 外部未跑，保留 |

## 验收记录格式

实施后逐项填写：RED node与观察 → 变更位置 → GREEN node/命令/结果 → 真实生产边界（HTTP/Provider/工具/事务/子进程）→ 相关回归 → 限制。无法执行写具体错误和最强静态/聚焦替代，不能改为通过。

M1仅覆盖基础升级及兼容，不代表AC11之后完成；M2必须有完整宿主链。真实Provider创作质量、容量与跨平台发布仅在实际授权并执行时单列，不从scripted provider或上游发行报告推断。

## 2026-11-02 说明

原 54 项的状态与证据已直接写在上面每一行（2026-11-02 更新）；本文不再维护第二套附录状态，避免两套表述互相否定。

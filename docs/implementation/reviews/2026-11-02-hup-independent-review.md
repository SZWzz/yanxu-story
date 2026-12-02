# 2026-11-02 HUP 实施独立复核

结论：**暂不能整体验收。当前实现有实质进展，但新增边界探针复现了 5 个独立缺陷（4 个 P1、1 个 P2），不是仅剩历史测试冲突或外部环境。** AC05 的测试合同更正继续有效，不需要重新选择方案；本轮未操作目标状态。

复核对象是 HEAD `d36fc833accc59bcdcd7f234e6f7118b4e862c7e` 上的当前 dirty 工作树，不等同于该提交本身。源码摘要、验证结果与截图见 [verification.json](../evidence/hup-independent-2026-11-02/verification.json)。本轮仅增加审查探针、证据和文档，未手改生产实现；前端通过正式 build 重建。既有视觉证据被浏览器测试重新写出后，已逐字节恢复审查前副本，新截图单独保留。

## 一、必须修复的发现

### R-HUP-01 / P1：拿不到宿主执行槽时，Plan 仍然执行

- 位置：`backend/agent_service.py::AgentService.begin_planstep_turn`（3955–3963）；`backend/agent_runtime/plan_execution.py::ApprovedPlanExecutor._run_step`（317–341）。
- 触发：一个普通 Agent attempt 已通过真实 `AgentStore.claim_attempt` 占住共享执行槽，租约仍有效；另一会话运行已批准 Plan。
- 实测：Plan 的产品回合 claim 失败后返回 None，但 `_run_step` 仍创建 runner 并调用 Provider；探针观察到 **1 次实际 scripted transport 调用**。不是单纯的 UI 状态偏差。
- 原因：产品回合/槽位失败被当成可忽略投影失败，退回无 turn/attempt 的执行路径；计划调度去重并不等于全局执行准入。
- 影响：破坏普通 Agent / Story Job / Plan 共用执行容量的不变量，也失去具体审批/checkpoint 的可靠承载者。
- 修复边界：生产 Plan 必须先取得可持久核验的共享准入权，未取得应等待或显式拒绝，并收敛已 claim 的 Step/Task 状态；不得继续无产品回合执行。补占槽时零 Provider/工具、释放后原身份推进、重启/取消/两 Plan 竞争的验证。
- 对应：HUP-04、HUP-AC09，关联 AC10/20。现有普通准入合同见 `tests/test_agent_admission.py::test_agent_and_story_job_claims_share_one_global_running_slot`。

### R-HUP-02 / P1：同一步恢复后再次请求审批，卡片可见但批准失败

- 位置：`backend/agent_runtime/plan_service_runtime.py::make_plan_step_runner_factory` 内 `_PlanStepRunner.resume`（282–289）；对照首次执行的 241–250。
- 触发：ask 会话中的同一 Step 先写文件一次，作者批准后恢复，模型随后提出第二次具体写入。
- 实测：第一次批准写入 `write 0`；投影出现新的第二张审批卡；按其 interaction_id 调用真实 `resolve_plan_step_interaction` 时抛 **KeyError("plan step interaction not found")**。第二次写入尚未落盘。
- 原因：首次 `__call__` 会调用 `persist_planstep_suspension`，`resume` 对新 pending 直接返回；Run 投影中的 pending 不能代替产品交互表/checkpoint。只测到第二张卡出现，会误报闭环通过。
- 修复边界：每次重新挂起都要绑定当前 attempt/租约，耐久写入具体预览、args/version 与 checkpoint，再发布可操作卡片；同步恢复后的内存映射，不能机械复用首次已释放的 lease。第二次批准/拒绝、重启后批准均须沿原 Step/Run 恢复，不重做第一笔写入。
- 对应：HUP-09、HUP-AC20/22。

### R-HUP-03 / P1：token 策略保护吞掉根请求额度降限

- 位置：`backend/agent_runtime/typed_budget.py::TypedBudgetLedger.ensure_policy`（135–142）。
- 触发：同一根先 `limit=4, token_bounds=(100,10)`，随后改为 `limit=1`，token 单请求上界不变。
- 实测：第二次 ensure 正常返回，持久 `model_requests.limit` 仍为 **4**，而非 1；`dispatches` 同样没有更新。
- 原因：总 token 上限由单请求上界乘根额度构成，降根额度也会降低 token 总量；“token 单调不降”分支直接 return，连请求/工具策略的 CAS 更新一起跳过。普通生产 `_root_budget_guard` 会调用此路径。
- 修复边界：按单位明确策略合并与降限语义，再对完整 policy 集合 CAS。即便决定保留旧 token 上限，也不能静默丢弃其他单位的降限；拒绝变更时应显式报告冲突。保留 1M 重启节点，新增带 token、移除 token bound、并发占额时的降限验证。
- 对应：HUP-15、HUP-AC31；原 H50-AC26。

### R-HUP-04 / P1：普通工具重放拿到已结算 reservation，重复执行只计一次

- 位置：`backend/agent_runtime/typed_budget.py::TypedBudgetLedger.reserve`（175–188）、`ToolDispatchMeter.reserve`（271–278）；调用方 `backend/agent_runtime/harness_gateway.py::HarnessToolPath.invoke`（265–281）。
- 触发：dispatches 上限 1，同 operation/call/attempt 已执行并结算；重新构造计量器或沿相同网关上下文再次调用。
- 实测两层证据：重建计量器返回状态为 **SETTLED** 的旧 reservation；真实 `HarnessToolPath` + 默认工具 registry + AgentStore journal 连续调用 calculate，**handler 执行 2 次，typed actual=1**。
- 原因：预算存储的幂等读回被当作新派发授权，宿主普通工具计量缺少持久的执行权判定。Plan 的既有 replay 测试通过不能证明这个新宿主计量器安全。
- 修复边界：receipt/cache 重放只读原结果、不调用外部 handler；确需再次执行的 safe read/retry 必须取得新的、受限的派发权并计量。用持久状态/CAS 拒绝旧 settled/unknown/released reservation 重新授权，单纯检查状态或进程内 set 不能替代多 worker 互斥。保留已批准写入的 receipt 读取/恢复能力。
- 对应：HUP-15、HUP-AC32，关联原 H50 replay/unknown 合同。

### R-HUP-05 / P2：unknown 占额被根余额报告为可用

- 位置：`backend/agent_runtime/typed_budget.py::TypedBudgetLedger.balance`（244–256）。
- 触发：上限 1 的根请求进入 unknown，实际结算量为 0、reserved 为 0、unknown 为 1。
- 实测：报告 **unknown=1、available=1**，应为 available=0；探针同时确认下一笔 reserve 仍会被存储拒绝。
- 原因：余额只减 used/reserved，遗漏 unknown。该余额会用于根预算拒绝反馈等宿主路径。
- 修复边界：按权威单位扣除 unknown，并保留缺账/未知上限的诚实语义。**本条证明余额错误，不证明存储已经退款或能额外调用 Provider。** 不将其扩大成 PlanPanel 投影本身的缺陷。
- 对应：HUP-15、HUP-AC32，关联 AC23 的展示合同。

## 二、UI 与门禁判定

本轮正式 build 后，在独立端口/临时 vault 跑 7 个相关浏览器 spec：**28 passed / 2 failed，91.27s**。计划候选/编辑/批准执行、暂停取消、重规划、单次具体审批、rejected retry、进程重启 SSE 恢复，以及资料离开保护和现有 UI 回归均有通过证据。Harness 新功能确实进入作者界面。

两个失败都在 `frontend/browser-tests/reading-column.spec.ts`，不能沿用“126px 永久挤压”的表述：

| 项 | 独立观察 | 本轮判定与后续 |
| --- | --- | --- |
| 390px 收起侧栏 | 收起按钮刚出现时正文 126px；约 100ms 后 319.67px；约 400ms 与 1100ms 时均 330px，轨道 36px，无页面横溢 | 测试在动画完成前一次性取矩形。补最终几何的 retry/poll 或明确动画完成信号，保留正文>300、轨道不遮挡、无横溢的行为断言；不把固定等待或删除断言作为修复。 |
| 1440×900 首页输入区 | 首页稳定距底 281.36px；进入会话后稳定距底 24px | 当前 `AgentWorkspace` 明确采用 logo/提示/输入/起步卡/热力图的首页布局，并有首页到会话的位移动画；与旧“所有状态贴底”合同冲突。应明确首页/会话各自的现行布局合同并记录决定；不能直接以旧断言失败认定首页设计错误，也不能无记录放宽测试。 |

数值见 [geometry.json](../evidence/hup-independent-2026-11-02/geometry.json)，截图见 [窄屏稳定状态](../evidence/hup-independent-2026-11-02/narrow-stable.png)、[首页稳定状态](../evidence/hup-independent-2026-11-02/home-stable.png)。这两条尚未修改/转绿，AC28/37、原 AC51/54 继续保留待收口状态。新发现 R-HUP-02 还是实际审批交互缺口，不能因既有 UI 用例通过而接受。

文档另有口径漂移：rebuild-progress 同引 `browser-full-final6.log` 却写 220/33/2，而原日志尾与 disposition 为 232/21/2；前端数字也与 HUP progress 不一致。保留历史记录，下一轮以明确日志路径/源码摘要/日期统一当前摘要，不能按同名旧测试就认定失败原因相同。

## 三、本轮实际验证

| 验证 | 结果 | 边界 |
| --- | --- | --- |
| 当前全部 H50/HUP Python + 三份历史独立反例 | 207 passed，30.01s | 全部临时库，vaultguard clean；包含 AC05 更正后的合同 |
| 准备阶段 lease + 原 1M CJK 重启节点 | 2 passed，21.32s | 与上组有节点重叠，不能相加冒充独立覆盖量 |
| 新独立反例 | 6 failed / 1 passed，1.70s | 6 个失败对应上述 5 个缺陷（R04 有计量器/网关两层）；候选限定情形未落盘 |
| 既有 Agent/Story Job 共享准入节点 | 1 passed，0.87s | 原共享容量合同仍生效，vaultguard clean；Plan旁路另由R01复现 |
| 前端 typecheck / build | 通过 | 未手改 dist |
| 7 spec 浏览器门 | 28 passed / 2 failed | 独立端口、临时 Provider/MCP/auth/插件配置；无真实 Provider |

可复跑命令：

~~~sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' -g 'test*hup*.py' | sort) \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py

PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  tests/test_hup_lease_lifecycle.py \
  tests/agent_runtime/test_core_service_flow.py::test_one_million_cjk_context_crosses_archive_approval_restart_and_real_payload_builder

PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-11-02-hup-independent-probes.py

npm --prefix frontend run typecheck
npm --prefix frontend run build
# 需使用临时 vault/Provider/MCP/auth 配置及空闲端口，不连接作者已运行服务：
npm --prefix frontend run test:browser -- \
  material-navigation-guard.spec.ts plan-authoring.spec.ts \
  plan-step-approval.spec.ts plan-rejected-retry.spec.ts \
  plan-stream-recovery.spec.ts ui-review-regressions.spec.ts reading-column.spec.ts
~~~

本轮浏览器实际使用外置临时配置，将标准 4173 改为独立 54687，webServer 不复用现有服务；手工几何复核使用另一个临时后端 54688，两者均已退出。测试生成的旧视觉文件已从本轮备份恢复。原始运行日志留在本机临时目录；可提交的摘要与源码 hash 在本报告关联证据目录，不包含凭据或 lease token。

本轮未重新执行全量 Python/frontend/全浏览器/desktop/性能/安装器，未独立接受实施方相应历史总数或全部归因；未运行真实 Provider canary、作者 MCP、签名/公证，也未迁移真实 vault、提交推送或发布。

## 四、交给 DeepSeek 的修复顺序与退出门

1. 先修 R01 共享执行准入，明确无槽位是等待/拒绝，绝不回退成无 turn 执行；保留原 Step/Run/binding。
2. 修 R02 连续审批的耐久写入及当前 attempt/lease，覆盖第二次批准/拒绝/重启恢复。不能只断言卡片存在。
3. 分别修 R03 policy 全单位 CAS、R04 持久派发权、R05 unknown 余额；不能整体回退已接入的 typed 根账或放松 1M lease 门。
4. 固定窄屏动画的最终状态观测，并记录首页居中/会话贴底的合同决定；再收原 AC51/54 的其余逐 node 失败。保留现有设计和未提交修改。
5. 新审查反例先在未修实现上保持 RED，修后全部 GREEN，再跑既有 207 项、lease/1M、共享 admission、普通工具/replay/审批恢复、前端和浏览器受影响门；之后按原方案完成广域门与逐 node 同源归因。

不允许用捕获 KeyError、忽略 claim 失败、删除/弱化反例、增加第二个模型循环/事件流、未知结果退款或整表标绿完成收口。以上属于现行范围中的实现缺口，继续修复不需要再申请 AC32/SSE 的路线选择；平台和真实质量授权继续单列。

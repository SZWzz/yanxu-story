# 2026-11-03 DeepSeek 修复独立复验

**结论：修复确已实施，上轮 7 个独立探针全部通过，原 5 项的直接反例不再复现；暂不能整体验收，补查仍有 2 处恢复缺口（P1/P2）。** 本轮没有修改生产实现，也没有修改或弱化上一轮反例。

对象为 HEAD `e048c9ea23ffa625a6d0272f69359bbc62190e14` 上的 dirty 工作树。上轮反例 SHA256 与 2026-11-02 证据一致；审查前后所核对生产源文件 hash 一致。详见[本轮证据](../evidence/hup-recheck-2026-11-03/verification.json)。

## 1. 修复确认

| 上轮发现 | 当前观察 | 本轮判断 |
| --- | --- | --- |
| R-HUP-01：无槽位仍执行 | 首次 Plan 准入提前至 Step claim 前；未拿到槽位返回 deferred，无 Provider/工具/binding；普通 Agent/Story Job/两 Plan 准入测试通过 | 原旁路已修；恢复异常清理另见下文 R-HUP-R1 |
| R-HUP-02：第二张审批无法提交 | resume 再次挂起时落当前 attempt 的交互/checkpoint；连续第二次批准/拒绝通过 | 原断链已修；新占槽后的异常退出清理未完成 |
| R-HUP-03：token 规则吞降限 | 按单位合并后对完整 policy CAS；请求/工具降限生效，旧 token 上限保留有说明；额度1→4→1与1M节点通过 | 此处修复通过 |
| R-HUP-04：旧 reservation 再授权 | 普通工具要求 reserved + 持久派发 CAS；已结算/unknown/released 不再授权，重复调用handler只执行一次 | 防重复执行已修；receipt读取被误拦，见 R-HUP-R2 |
| R-HUP-05：unknown 报成可用 | available 扣除 unknown，新预留仍被存储拒绝 | 此处修复通过 |

## 2. 仍需修复

### R-HUP-R1 / P1：恢复报错后产品 attempt 仍 running，泄漏共享执行槽

位置：`backend/agent_runtime/plan_execution.py::ApprovedPlanExecutor.resume_suspended`，约 684–733；`backend/agent_service.py::AgentService.admit_planstep_resume`，4017–4019。

恢复现在会正确重新 claim 产品 attempt；但后续 `run_step_with_manifest` 抛异常时，except 仅调用 `_close_task` 关闭 Harness Task，没有像首次 `_run_step` 那样收掉 planstep 产品 turn/attempt。取得槽位以后、try 之前的装配，以及后续校验/提交异常，也需要同一生命周期覆盖。

**独立复现有三层，均不是环境超时：**

1. 正常创建计划、挂起具体写入、批准后，在真实重新准入后的 CoreHarness.resume 边界注入 AgentConflict。
2. 不替换 CoreHarness：把临时库 checkpoint 的 schema 写成未来版本999，经真实 `load_checkpoint/from_record` 拒绝恢复。

3. 正常批准具体工具后，作者暂停计划；再推进已排队的恢复，assembler以 `plan_not_executing` 拒绝，未调用Provider/工具，仍泄漏槽位。此路径不需要篡改checkpoint或注入异常。

三者都观察到：调用已因 AgentConflict 退出，但产品 **turn=running、attempt=running**；另一个普通会话的新 attempt 调用 `claim_attempt` 返回 **None**。新租约使用1800秒，因此不能靠让作者等待租约自然过期来完成收口。原“校验不懂就拒绝”的行为是正确的，拒绝后的占槽状态才是缺陷。

修复要求：以成功准入为起点，统一覆盖装配、checkpoint校验、上下文/manifest、harness、后续提交和取消的退出路径，耐久收敛当前产品 attempt/turn，释放执行容量；Task/Run/控制面给出明确失败/未知事实。不要捕获异常伪成功，不要把可能已产生副作用的 unknown 当成退款或安全重发。保留首次执行与恢复路径的同一准入权威。

退出门：真实未来schema/指纹不匹配与故障注入均零新Provider、零新写入；退出后其他普通任务可立即准入，原计划不能被普通retry偷偷重发未知效果。新增反例的三个参数节点均需转绿。

对应：HUP-04/09、AC09/20/22，关联AC37。

### R-HUP-R2 / P2：预算门挡住已经 applied 的 receipt 读取

位置：`backend/agent_runtime/harness_gateway.py::HarnessToolPath.invoke`，约265–281；`backend/agent_runtime/typed_budget.py::ToolDispatchMeter.reserve`，371–385。

防重放修复使旧 settled reservation 返回 None，这是防止再次派发所需的边界；但 HarnessToolPath 在调用 ToolGateway 之前就一律拒绝。因此 ToolGateway 没有机会核验参数/身份并读取已有 receipt，把已确认的成功重放为正常结果。

**独立复现：**真实默认 registry + HarnessToolPath + AgentStore/DocumentService，auto会话、dispatches上限1：

- 首次 write_file 成功落盘，operation journal为applied，actual=1。
- 相同 run/call/attempt/参数再次读取结果，报 `budget_refused: this tool dispatch has no budget right`。
- 对照仅在探针中关闭meter，沿同一个真实网关读回receipt，宿主调用总数仍为1、actual仍为1。这证明已有receipt可读，拦截来自预算门的位置，并不是需要再执行工具。

对照关闭meter仅用于定位，**不是生产修复方案**。应明确区分已有可信receipt读取与真正的新派发：receipt必须经过原身份/参数/作用域校验，读回不调用handler、不消耗新额度；无可用receipt时仍须取得新派发权。unknown、缺证据、不同参数或不同身份不得被当成已成功。

退出门：原R04两个防重复反例继续绿；真实applied receipt在额度耗尽时可读，handler仍只执行一次，actual不增加；补unknown/缺receipt/参数变更/并发的拒绝验证。

对应：HUP-15、AC32的cache/replay零新增合同。

## 3. 本轮实际执行

| 门 | 结果 |
| --- | --- |
| 全部H50/HUP、三份历史反例、上轮独立7探针、完整共享准入、原1M CJK重启节点 | **249 passed**，60.74s，vaultguard clean |
| 新增相邻恢复探针 | **4 failed / 1 passed**，1.54s，vaultguard clean；三个失败是R1的三种触发，一个为R2；暂停后不派发通过 |
| frontend typecheck/build | 通过，使用正式build，无手工修改dist |
| 同一7个browser spec | **30 passed / 0 failed**，93.82s，无skip/retry；独立端口58159与临时vault/配置 |

Python使用全新的临时 `PYTHONPYCACHEPREFIX`，避免实施方记录的旧pyc干扰。相关命令：

~~~sh
PYTHONPYCACHEPREFIX=<本轮临时目录>/pycache PYTHONPATH=tests:. \
  .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' -g 'test*hup*.py' | sort) \
  docs/implementation/reviews/2026-11-02-hup-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py \
  tests/test_agent_admission.py \
  tests/agent_runtime/test_core_service_flow.py::test_one_million_cjk_context_crosses_archive_approval_restart_and_real_payload_builder

PYTHONPYCACHEPREFIX=<本轮临时目录>/pycache PYTHONPATH=tests:. \
  .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-11-03-hup-recheck-probes.py

npm --prefix frontend run typecheck
npm --prefix frontend run build
~~~

浏览器实际通过外置临时Playwright配置运行：material-navigation-guard、plan-authoring、plan-step-approval、plan-rejected-retry、plan-stream-recovery、ui-review-regressions、reading-column。临时后端不复用作者服务，Provider/MCP/auth/插件配置均隔离；测试重写的既有visual截图已从审查前备份逐字节恢复，新截图另存。

## 4. UI及证据边界

- 窄屏改为等待几何稳定后断言，保留正文>300px/轨道不遮挡；首页居中与会话贴底的决定有记录，未为旧测试改首页。本轮相关7条reading-column与其他UI/Plan场景通过，可关闭上轮两条失败在本轮范围内的复验。
- `tests/test_hup_review_2026_11_02.py::test_a_second_approval_after_a_process_restart_resumes_from_the_saved_checkpoint` 实际是同进程新建AgentService，证明重建服务后能读库恢复，**不等于OS进程退出重启**。真实进程SSE恢复用例已通过，但它不是“第二张具体审批跨进程批准”这条合同的同一证据。后续应据实命名，并补独立子进程夹具。
- HUP progress/acceptance顶部仍停在11月2日5项未修，实施记录则声明修复完成；本轮已追加独立当前结论，不删除历史。
- 本轮未重跑全量Python/frontend/全浏览器、desktop、性能、安装器或真实Provider。实施方记录的5291/40/19及40条归因保留其来源，不由本轮249通过独立背书；抽样12条HEAD对照也不能改写成全40条都已在HEAD重证。
- 未调用作者Provider/MCP、未迁移真实vault、未操作目标系统或index、未提交推送发布。

## 5. DeepSeek下一步

先修R1的准入至退出生命周期，再修R2的receipt读取与新派发分流。保留上轮原反例7项、已有249项与浏览器30项；新增探针先RED再GREEN，不修改断言绕过。第二次审批的跨进程夹具与当前文档状态同步随后补齐，再按原AC51/54和发行边界收口。此结论确认本轮修复进展，不把尚未覆盖的全量、平台或真实写作质量标绿。

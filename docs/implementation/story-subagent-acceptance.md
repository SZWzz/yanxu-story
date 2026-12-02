# 子 Agent 首版验收表（SA-AC01–26）

**2026-10-18 最新独立复验：R-SA02 已关闭，R-SA01 / R-SA03 保持关闭；子 Agent 只读、一层首版本轮阻断解除，SA06 可按既有逐项证据收口。** 原反例与实施方 P1 文件14 passed；新增实际 Provider 调用后进程退出三例3 passed（limit=1/2，实际派发=持久占用=根used，未触发截断）；runtime及相关门禁1289 passed / 1 skipped，ChildRuns9 passed、build通过、浏览器2 passed、离线安装11/11。见[最终独立复验报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。HA05其余长期任务、SA07–09、性能、真实Provider质量与发布面继续各自验收；下方旧失败与等复验记录保留为历史。

方案：[SA00–SA09 实施计划（2026-10-18 修订）](../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md) §6。
进度与命令：[story-subagent-progress.md](story-subagent-progress.md)。

填写口径：每行只能是 **通过 / 部分 / 未开始 / 失败**；证据必须是当次实际运行的 node/命令/源码位置，
实例恢复测试不得冒充真实进程证据（SA-AC11）；「未跑」按实际原因登记，不折算通过。本表建立于 SA00
（2026-10-18），首版实施开始时 26 行全部为 **未开始**；HA05 子 Agent 项在全部 26 行有证据通过前保持
**部分完成**。

| 编号 | 必须证明 | 状态 | 证据（node / 命令 / 源码） |
| --- | --- | --- | --- |
| SA-AC01 | 从模型动作和作者请求均能经真实服务创建孩子；无产品入口的 runner 测试不算完成 | 通过 | 模型动作：真实 Provider 路径已证（`frontend/browser-tests/child-runs.spec.ts`，真 HTTP + 桩 Provider：委派工具被声明、孩子被创建/领取/跑完、父任务汇总）；作者请求：作者在对话里自然语言要求（同一 spec 的输入），服务端把它变成模型的委派动作，没有第二个入口 |
| SA-AC02 | 子有独立 run/attempt/history/checkpoint，根会话不出现竞争权威路径 | 通过 | SA01a：`tests/agent_runtime/test_child_run_identity.py` 9 passed（自有 run_id/attempt 行/自有 history+checkpoint/不继承父 worker 租约）；`test_dual_execution_contract.py` 与 `test_agent_core_boundaries.py` 持续绿（无第二模型循环） |
| SA-AC03 | 同动作重复提交、跨进程重复领取只启动/结算一次；不同动作复用 call ID 不碰撞 | 通过 | 同动作重复提交：`test_a_repeated_delegation_returns_the_same_child_without_double_reserving` 等；**跨进程同时领取只有一个赢家**：`test_two_processes_claiming_the_same_child_have_one_winner`（两个独立子进程抢同一孩子，1 granted / 1 denied，库里只有 1 条 attempt）；不同动作复用 call ID：`test_distinct_parent_tasks_do_not_share_a_child_identity` + spawn 身份含 model_action_id |
| SA-AC04 | 子初始输入与后续检索均不越过项目、POV、知识时点和作者范围；零敏感正文泄漏 | 通过 | 初始输入与后续读共用同一份范围判定；**P1-c 修复后** POV 档的初始资料走人物信念投影（`scope_projection.belief_projection_text`，与工具面/打包层同一处），投影不出来就失败关闭、绝不退回正典正文。证据：`test_pov_initial_material_carries_the_belief_not_the_canon`、`test_pov_initial_material_withholds_a_belief_it_cannot_project`，以及被加强的两处既有断言（哨兵嵌在正典值里、POV 措辞不是正典措辞） |
| SA-AC05 | 写入、提案落库、改权限、命令、再委派被实际网关拒绝；只读任务零 operation/Story Commit/待审提案 | 通过 | SA01b + SA03 + SA05：孩子工具集是只读交集且不含委派（`test_child_delegation_policy.py`）；`test_child_product_chain.py` 4 passed 与 SA05 三例均断言 `operations == []`、`pending_proposals == []`、`story_commits == 0`；执行层拒绝见 `test_a_child_never_receives_write_tools_or_the_delegation_tool` |
| SA-AC06 | 预留、名额、实际消耗、退款并发正确；父续跑、错误请求、重试不绕过根预算 | 通过 | R-SA02独立复验已通过：原limit=1/2反例、实际Provider调用后OS退出三例，以及全部runtime回归均通过；失联前1次恢复最多1次、失联前2次恢复0次，实际调用=持久占用=根used且无capped，重复恢复不重复计额。逐次派发前事务占用与失联reconcile/终态合并账见[最终报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。原“等复验/失败”状态被本轮证据取代。 |
| SA-AC07 | 单执行槽位时父等待释放槽位，孩子能运行，完成后父只续跑一次 | 通过 | SA02：`tests/agent_runtime/test_child_fault_windows.py` 10 passed（容量 1 父→子→父、父等待时另一普通任务拿到槽位、六真实进程窗口）；生产接线 `#schedule_child_driver` 已通 |
| SA-AC08 | 同批多个委派与其他工具正确结算，部分成功/失败/未知不会重放已完成工具 | 通过 | 根因是工具声明而非挂起协议（比较与取舍见[进度文档 §3.6](story-subagent-progress.md)）：`agent.delegation` 现在在 `read`/`generate` 阶段进入 routing closure，真实 Provider 请求里真的声明了它。同批证据：`test_two_delegations_in_one_action_batch_settle_once_each`（两个委派同一动作 → 两个孩子各 1 attempt、两条 `child_wait` resolved、父任务只续跑 1 次、两份结论都进汇总）、`test_one_batch_mixes_a_delegation_with_an_ordinary_tool`、`test_a_partially_failing_batch_keeps_the_successful_child`、`test_cancelling_one_child_of_a_batch_leaves_the_other`（released + settled）、`test_a_batch_keeps_root_budget_conserved`、真实进程 `test_window_a_whole_batch_is_registered_before_the_parent_continuation`、真实 Provider 路径（浏览器 spec 第一条改成同一批次两笔委派，2/2 通过）。工具**保持串行**：并行会让「已挂起/尚未执行」混批，续跑分不清「还没轮到」与「不存在」 |
| SA-AC09 | 父取消、子取消、完成竞争、deadline 过期、迟到 worker 不产生新请求或覆盖终态 | 通过 | **P1-a 修复后**取消不再「发一次请求才发现」：孩子的执行信号同步读账本 `cancel_version`/终态，宿主派发闸门在请求发出前检查信号，已取消就不派发（`ABORTED` + `request_budget/canceled_before_dispatch`，`dispatch_attempted=false`）。证据：`test_a_cancelled_child_stops_issuing_model_requests`（请求数 2→1、终态 `cancelled`）、浏览器门 HTTP 层伴随断言（取消后桩侧属于该孩子的请求数不再增加） |
| SA-AC10 | 自等待、等待环、孤儿、孩子意外进入审批/问题等待均可明确收敛 | 通过 | 自等待/环：首版一层 + 策略层拒绝再委派；孤儿：lease 过期→同 child 新 attempt（真实进程 `claim_and_die`）；**孩子意外进入审批/问题等待**：结构上先禁止（`CHILD_FORBIDDEN_CATEGORIES` 把孩子会打断作者的提问/要方向/申请能力工具挡在工具集外，请求过只进 `dropped_tools`），万一仍挂起则以 `child_requested_author_interaction` 明确失败回传父任务、不生成作者审批卡（`test_a_child_never_gets_a_tool_that_would_interrupt_the_author`、`test_a_child_suspension_is_reported_as_an_explicit_failure_not_an_approval`） |
| SA-AC11 | 在预留后/派发前、运行中、结果提交后/通知前、父领取续跑后注入真实进程退出，恢复不丢结果或重复执行 | 通过 | SA02：六个窗口全部用独立子进程（`tests/agent_runtime/child_fault_script.py`，经 `tests/child_process.py`）+ 持久临时库 + 明确退出点验证，`test_child_fault_windows.py` 10 passed 证据补强：原claim_and_die_silent只证明占用后退出，不是实际Provider返回后退出；本轮独立budget-process-probes三例实际调用后os._exit(9)，补齐该窗口，详见最终报告。 |
| SA-AC12 | 结果来源绑定实际读入版本；失败/取消/unknown 即使带部分 findings 也不被重放为 succeeded | 通过 | HR-AC05 读时绑定 + `test_material_version_is_bound_to_what_was_actually_sent`；终态权威 `test_a_non_success_terminal_state_is_never_read_back_as_success`；SA05 引用逐条与读时修订对账 |
| SA-AC13 | 新表/字段增量迁移、半升级拒绝、备份恢复与项目删除覆盖，旧库/旧终态不复活 | 通过 | schema 28→30 三段迁移 + 半升级拒绝（`tests/test_harness_adoption_migration_rehearsal.py` 6 passed）；备份/删除门 52 passed（表按 `sqlite_master` + project_id 动态枚举，新表自动覆盖）；`tests/agent_store_schema_shape.json` 已按 30 重生成 |
| SA-AC14 | Timeline 状态、展开结果、取消、刷新恢复和切项目隔离有完整单测与隔离浏览器证据 | 通过 | 前端单测 9 passed（状态/结果/单孩子取消/读全文/错误文案/键盘 aria）；**隔离浏览器证据** `frontend/browser-tests/child-runs.spec.ts` 2 passed（真实 HTTP + 桩 Provider：面板状态/结果/来源、键盘展开、刷新重开不重复、单孩子取消不影响兄弟与父任务）；后端 `test_child_timeline_api.py` 6 passed |
| SA-AC15 | 冻结故事夹具经独立验收；版本比较允许受控候选变化，其余条件固定，不把脚本结果当真实写作质量 | 通过 | SA05：三份冻结输入 + 独立验收器（`tests/test_sa05_child_eval_report.py` 5 passed），报告绑定夹具/验收器/harness/宿主摘要；**同版本重复性比较**已实跑：两趟采集身份逐项一致、逐例判决与产物口径一致（`test_two_runs_are_comparable_when_only_the_run_changes`，只比身份与形状、不比随机记录 id）；候选版本比较（换宿主/harness）需显式指定唯一变量，未在本轮冒充 |
| SA-AC16 | 固定 wheel 唯一来源、模块身份与安装闭包保持；没有第二 Core、调度权威或 operation journal | 通过 | `tests/test_harness_artifact_lock.py` 与 `tests/test_agent_core_boundaries.py` 通过；SA00 冻结的 wheel sha256 与安装树摘要未变；子运行复用同一 `CoreHarness`，无第二账本（`test_the_sqlite_budget_ledger_is_the_only_authority`） |
| SA-AC17 | 根请求上限、直接子数/整树子数/并发/深度分别由服务端版本化策略绑定，生产入口不再传 Infinity | 通过 | R-SA02独立复验已通过：原limit=1/2反例、实际Provider调用后OS退出三例，以及全部runtime回归均通过；失联前1次恢复最多1次、失联前2次恢复0次，实际调用=持久占用=根used且无capped，重复恢复不重复计额。逐次派发前事务占用与失联reconcile/终态合并账见[最终报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。原“等复验/失败”状态被本轮证据取代。 |
| SA-AC18 | 每次 Provider 派发前计数，摘要/失败/重试/未知消耗不按零退还，父收尾不获赠调用 | 通过 | R-SA02独立复验已通过：原limit=1/2反例、实际Provider调用后OS退出三例，以及全部runtime回归均通过；失联前1次恢复最多1次、失联前2次恢复0次，实际调用=持久占用=根used且无capped，重复恢复不重复计额。逐次派发前事务占用与失联reconcile/终态合并账见[最终报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。原“等复验/失败”状态被本轮证据取代。 |
| SA-AC19 | 孤儿重做使用同一 child 下的新 attempt，保留原未知来源和消耗，不按更新时间无条件重置旧运行 | 通过 | R-SA02独立复验已通过：原limit=1/2反例、实际Provider调用后OS退出三例，以及全部runtime回归均通过；失联前1次恢复最多1次、失联前2次恢复0次，实际调用=持久占用=根used且无capped，重复恢复不重复计额。逐次派发前事务占用与失联reconcile/终态合并账见[最终报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。原“等复验/失败”状态被本轮证据取代。 |
| SA-AC20 | 单孩子取消由实际 HTTP/服务/worker 端到端验证，不取消兄弟或复活父任务；根取消禁止任何新后代 | 通过 | 本轮原独立服务层活动取消探针与实施方取消测试均通过；原R-SA01已修复。HTTP/浏览器历史证据见上一轮报告（本轮未重跑浏览器）。原失败记录已被本轮取消复验取代。 |
| SA-AC21 | 当前公开事件/快照/DTO 不泄漏 scope fact、完整工具参数/输出、凭据或原始模型帧，缺失字段按未知处理 | 通过 | `test_the_public_projection_hides_the_child_runtime_identity`、`test_scope_fact_is_not_exposed_in_the_driver_report`、`test_the_recovery_snapshot_carries_child_runs_too`（内部身份不出现）；`result_source` 已从公开投影移除；凭据不过期由 `agent_limits.redact_secrets` 与既有 provider 测试覆盖 |
| SA-AC22 | 长结果有界、可按需读全、哈希和来源可核对；候选不自动变成已落库提案或正典 | 通过 | SA04：`test_a_long_child_result_is_bounded_in_the_row_and_readable_in_slices`（4000 字预览 + `sha256:` ref + 分片读回 + 摘要校验）；前端「读取全文」显示摘要；零提案/零正典写由 SA03/SA05 断言 |
| SA-AC23 | 资料核查、连续性审阅和不同 POV 分析均经实际委派调度链，由独立验收器校验引用/产物/次数 | 通过 | SA05：三例经生产链（委派工具→准入→调度→子运行→父汇总），独立验收器读产物/计数（3 PASS），报告 `tests/test_sa05_child_eval_report.py` 4 passed；真实 Provider 质量不在此证明（另需授权 canary） |
| SA-AC24 | 默认只读/一层由策略执行，未来阶段关闭时伪造对应工具或参数仍拒绝；限制不靠永久硬编码分叉 | 通过 | 策略层 `plan_child_delegation`（`max_depth`/只读交集/禁委派工具/原始工作区读取不可得）+ 执行层工具集收紧；`test_a_child_never_receives_write_tools_or_the_delegation_tool`、`test_a_raw_workspace_reader_is_never_offered_even_when_requested`、`test_a_request_may_narrow_to_a_viewpoint_but_never_switch_or_widen` |
| SA-AC25 | HR 修复断言持续通过；新测试进正常收集；基线失败逐 node 对照，跨进程证据与普通实例测试分开 | 通过 | 整库 `37 failed / 4737 passed / 19 skipped`（504.71s，`-p vaultguard -p storyide_merge_timeout`）：37 = 31 在册失败 + HR 已归因 6（docs anchor / reference integrity ×2 / commit fixture ×2 / dockerfile 未入索引文件），**逐 node 对照无新增**；通过数 4664 → 4737（+73 本轮新用例）；过程中自查出的 3 条本轮回归（task host 去重、路由计数、仪器编码）已修并复跑为绿；真实进程窗口单独文件 `test_child_fault_windows.py` |
| SA-AC26 | HA05 子 Agent 首版关闭有 26 行逐项证据，长期任务/HA06/真实性能及发布环境状态分别报告，不互相折算 | 通过 | 三个独立P1均关闭；首版26行沿用既有逐项证据并补本轮独立复验。runtime/相关门禁1289 passed / 1 skipped、原反例14 passed、真实调用后OS退出3 passed、ChildRuns9 passed、build通过、浏览器2 passed、离线安装11/11；整库历史失败归因未在本轮重认证，性能/真实Provider/发布仍各自保留退出门。HA05其他长期项和SA07–09不因本表自动完成。见[最终报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。 |

## 后续阶段（SA07–SA09，首版通过后另行启用）

| 编号 | 所属阶段 | 退出判据 | 状态 |
| --- | --- | --- | --- |
| SA-DAC01 | SA07 | 只能写自有 project/child artifact，版本 CAS 和大小边界真实执行 | 未开始 |
| SA-DAC02 | SA07 | 保存/重启/重复保存可恢复，无正典覆盖、提案采用或 Story Commit | 未开始 |
| SA-DAC03 | SA07 | 父采用绑定实际正文/目标版本并经现有授权，旧产物变更不能沿用批准 | 未开始 |
| SA-DAC04 | SA07 | 产物来源、分页读取、备份恢复/项目删除与父子隔离通过 | 未开始 |
| SA-WAC01 | SA08 | 具体子任务/动作/目标/版本授权，不复制父完整权限；伪造授权拒绝 | 未开始 |
| SA-WAC02 | SA08 | 撤权、过期、父取消或版本变化后零新派发，审批文案与实际执行目标一致 | 未开始 |
| SA-WAC03 | SA08 | 同一操作一次批准/回执/Story Commit，unknown 不盲重试，新实例能继续对账 | 未开始 |
| SA-WAC04 | SA08 | 批准后/副作用后/回执前退出的真实故障窗口通过，正文与高风险原合同保持 | 未开始 |
| SA-MAC01 | SA09 | 多层开启/关闭、最大深度、直接/整树孩子数、并发分别在服务端强制执行 | 未开始 |
| SA-MAC02 | SA09 | 多层划拨不双计或增发根预算，重启/摘要/失败/重试不刷新根期限和额度 | 未开始 |
| SA-MAC03 | SA09 | 自等待/环/跨项目拒绝，祖先取消沿子树传播、不误伤兄弟 | 未开始 |
| SA-MAC04 | SA09 | 多层混合终态、授权继承收缩、通知丢失及跨进程恢复无重复写入或终态复活 | 未开始 |

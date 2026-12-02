# HUP 预算迁移、租约与 Plan 步骤审批：路线决定

日期：2026-11-01。依据：实施方迁移/回退说明、当前 §3.1、现有代码与已安装0.5.0a1公开接口的临时库探针。**本轮只决定续做路线，不实施迁移、不恢复其他会话目标、不重跑1455项或1M完整案例。**

## 1. 两个决定

1. **采用同库方案A的收紧版本：typed预算是宿主基础能力，Plan产品开关独立。** 复用当前项目的 `agent.sqlite3`，按正常增量升级建立必要control Task/typed budget基础表；不另设预算数据库、不先要求新包/new port、不让所有项目自动启用Plan。
2. **允许Plan Step创建真实持久的 `planstep` 产品回合，并复用具体工具审批/ checkpoint / resume。** 该回合是原Step执行的产品投影与审批载体，不是新作者请求、第二模型循环或新的执行权威。

AC31/32和AC20均按这两个决定继续；新增等待点暴露的lease回归先单独修复。保留已完成SSE、工具计量、故障窗口和frozen metadata修复，避免回退不相关工作。

## 2. A/B二选一有一个可以缩小的前提

实施记录认为“typed根预算必须开启所有项目Plan控制schema”。当前宿主封装确实在 `enable_orchestration=False` 时提前拒绝，但**发行物公开构造器的两个能力开关独立**：

```python
SqliteControlStore(
    temporary_agent_db,
    enable_orchestration=False,
    enable_typed_budgets=True,
)
```

本轮在独立临时目录实测：

- distribution版本 `0.5.0a1`；构造成功；`orchestration_enabled=False`。
- 18张表，包含tasks、runs和typed budget基础设施，**无 `plan_*` 表**。
- 未读写作者库、未调用Provider/MCP，临时库结束即删除。

结果：[typed-without-plan-schema.json](../evidence/hup/route-decision/typed-without-plan-schema.json)。这只证明公开schema/开关组合可用，**没有认证根/child完整计量、租约或审批已通过**。

因此先调整宿主 `backend/agent_control_store.py#AgentControlStore` 的能力封装：

- typed预算可在Plan关闭时独立初始化/使用，普通Agent回合不必开启Plan。
- Plan能力判断继续检查独立项目flag及orchestration可用性；基础表存在不表示作者已启用Plan。
- 只读inspect不创建/迁移；只读缺schema或版本未知仍明确拒绝。
- 写入迁移遵守宿主增量版本，副本演练、幂等和未知版本拒绝；不批量打开未使用项目、不在本轮触碰作者真实vault。
- 保留“关闭Plan时无plan表/零Plan记录/零调度”的回归；原测试若误将全部control基础表都等同Plan，应准确调整合同，而不删除关闭态保护。

采用独立预算库B会增加多owner计量、Plan控制与恢复的跨库边界；在公开同库接口尚未被证伪前不引入。若后续确有公开API不足，给出具体方法/输入/最小失败，再评估包级支持，不能仅用“需要async”作为缺port证据。

## 3. 先解决lease回归，再接回预算迁移

当前 `backend/agent_service.py#AgentService._run_turn` 的可观察顺序：

```text
_admit_claimed_attempt（已领取lease）
→ 持久run_started/model_started
→ _hand_over
→ _prepare_claimed_run
→ attach external tools / update_turn
→ 创建state.heartbeat_task
→ _drive_harness
```

`_heartbeat_attempt`现在只在准备阶段结束后启动。将准备改成async并新增等待，会使这段已领取lease但尚无续租的区间可被调度/恢复竞争观察到。**这是明确需要验证的候选机制**，不是本轮对已回退实现根因的最终证明；跨连接锁、事件循环阻塞和连接scope也须量测。

### 3.1 第一步：保留可恢复的前后字节与确定性RED

- 保存当前可恢复源码、失败版本patch/完整文件、测试命令和日志摘要；不是只保留hash，也不以“删除失败实现”作为修复证据。
- 新增小型可控准备延迟/预算等待测试：claim后在真正准备阶段等待超过一个原lease窗口，同时观察heartbeat、竞争恢复和旧worker提交；不要只依赖1M大用例的墙钟时序。
- 记录claim时刻、lease截止、heartbeat首次/最后续租、fence/token、冲突点、SQLite锁等待、store开关次数和事件循环延迟。若无迁移版本原字节，明确不能重现其精确实现，从保存的新快照开始验证。

### 3.2 第二步：把lease维护覆盖整个已领取的执行生命周期

- 从claim成功后、进入可能长期await的准备之前开始维护lease，覆盖异步预算准备、上下文准备、运行和必要结算；不能只覆盖模型流式阶段。
- 一个清楚的生命周期owner负责取消/等待heartbeat；准备失败、提前返回、取消、暂停与正常终态均清理，无孤儿task。
- heartbeat失败或fence被取代要阻止后续写入/派发；不能给已经失效的worker重新续命，也不能catch后忽略AgentConflict继续执行。
- 不把无限延长lease、取消lease检查、缩小1M夹具、跳过重启/审批、提高timeout或deselect当修复。
- 若同步CPU工作阻塞loop导致heartbeat无法运行，按测量结果拆阶段/合理让出执行或安全移出loop；涉及SQLite线程归属的代码不能随意to_thread。

### 3.3 第三步：持久句柄与短事务

- schema/migration在正常初始化阶段完成，不在每次真实派发时反复executescript/open/close。
- control句柄由项目服务或一次执行scope持有/借用，持续到使用它的异步调用结算/清理完成；不能预算reserve的to_thread还没结束就关闭连接。
- 使用公开port的并发/锁语义；同一文件不等于所有逻辑共用一个裸sqlite连接。heartbeat和预算写均保持短事务，不在模型/网络/await期间持有写事务。
- 审查现有 `story_store.connection_scope()` 是否假定同步/线程局部：不能仅把原def改async并在原scope里await，造成其他协程误共享scope/连接。
- 连接复用减少额外开销，但不能单独证明lease问题解决。

**此阶段退出：** 小型确定性RED转绿；原 `tests/agent_runtime/test_core_service_flow.py` 的1M上下文→具体审批→重启→真实payload构造节点原样通过；准备期取消、fence竞争、持久恢复与资源清理通过。再分批接root/摘要/决策/child/transport retry/工具的唯一typed计量，不能再次整包迁移后才发现首个租约回归。

## 4. AC31/32的迁移边界不变

- 一个真实派发一份规范reservation，按Plan/root/child等owner覆盖；旧root表仅兼容读取/派生投影，不另独立扣费。
- 每个真实child请求都计量；登记时只检查余额不是实际入口预算。control Task父子身份与原child_run稳定对应，恢复不造新根。
- legacy只在可证明精确与静止边界迁移；活跃旧执行不热切owner；无证据的entered/unknown持续占额。
- cache/receipt replay不新计费；真实retry有稳定新identity；迟到usage、幂等结算、policy CAS、重规划/恢复不刷新限额/deadline。
- 测试入口和持久账本对账，保留旧legacy测试面并增加新typed生产链；不能把旧测试批量改成新名字后就认为覆盖完整。

## 5. AC20允许的产品回合设计

当前 `backend/agent_store.py#AgentStore.stage_plan_step_output` 已按binding生成稳定 `planstep_*` turn，用于完成后的产物归属；它在缺行时直接插入`succeeded`，没有真实执行前attempt/checkpoint。`backend/agent_runtime/plan_service_runtime.py#make_plan_step_runner_factory` 使用的工具context turn_id则是binding.task_id，事件回调是noop。仅补一个显示卡或事后产物行，不能承载完整具体审批恢复。

### 5.1 允许做什么

- 在Step真实准入后、首次可能产生具体工具审批之前，幂等建立该binding的产品turn与实际attempt关联；product turn显式kind/context标明是Plan步骤，关联project/session/plan/revision/step/binding/task/run。
- 统一工具context、interaction、checkpoint、artifact和Timeline使用的turn映射。恢复沿同一逻辑turn/Task/Run，attempt按既有resume合同递增；retry新Task/binding则有新的投影及谱系。
- 产品turn只作UI/审批载体，execution Task/Run/binding仍为原执行权威；不能创建第二普通submit_message、抢一次新的执行槽或重放原Step。
- 将真实deferred结果经现有 `persist_deferred_interaction`、checkpoint与安全事件持久化。Timeline把步骤审批嵌回对应Plan/步骤，避免伪装一条作者新请求或重复展示两份成果。
- approve/reject沿现有具体预览、args hash、目标版本、operation、request幂等合同；Plan批准不能代替具体批准。
- resolve/resume明确识别该turn是Plan步骤，交回原Plan执行宿主/受限恢复入口；不误走普通回合调度创建第二次执行。恢复前重验Plan当前revision/批准、部署、scope、取消和预算。
- 控制事实与产品投影跨连接不能假称同事务：使用稳定关联、现有outbox/reconcile可恢复补齐，并证明相关崩溃窗口。
- waiting_user与terminal/accepted分开；等待时后继不解锁，不持有无限lease。取消/拒绝/超时/unknown按真实状态收敛；approval后工具最多执行一次。
- 事后产物函数必须读回/更新同一投影，不再另插一个不关联attempt的“已成功”行。

### 5.2 必须通过的具体审批链

1. Ask/Auto及现行Full策略下：批准计划→步骤请求受保护文稿写入/临时MCP写→出现具体预览，批准前零效果。
2. 只读/只候选约束不能借Plan或具体审批入口绕过；changed args/target version/Plan revision使旧批准失效。
3. waiting后实际进程重启→Timeline恢复原审批→批准→原operation最多执行一次→产物/验收→后继。
4. 重复批准、请求超时重投、跨项目伪造、取消/撤权/重规划后迟到决定均无第二次效果。
5. refusal/expired/unknown不会显示Step accepted或Plan completed；核对证据不足不普通retry。

这是既定“计划批准与具体操作批准分离”的实现决定，不授权扩大写权限，不将模型自述当批准，不新增第二审批账本。

## 6. 给DeepSeek的执行顺序

1. 阅读本决定并保存可恢复源码/失败patch。schema能力先做独立合同测试：typed开启、Plan关闭，无plan表/无调度；只读不迁移。
2. 在回退后的当前稳定树上先修claim→准备→执行→结算的lease/heartbeat生命周期，确定性小例与原1M重启节点通过。
3. 再引入有明确owner的持久control句柄和async预算门面，逐类接回唯一typed计量，每一类立即回归与计数对账；AC31/32完整关闭。
4. 建立真实planstep turn/attempt投影、deferred/checkpoint及原Step resume，补AC20真实浏览器和进程恢复链。
5. 按最新AC表继续其余未完成项；SSE/工具计量/已完成故障保留。原54项与补充40项逐项收口；完整失败/平台/真实质量保持各自实情。

**目标状态：** 按实施方这次说明，目标已设blocked；本轮未读取或修改其目标系统。用户在DeepSeek会话恢复后，以本文件作为两项结构选择的明确续做依据。仍禁止付费Provider、作者现有MCP、真实vault迁移、重启作者服务和提交推送发布；允许临时库/临时服务/Provider传输替身验证。


---

## 实施状态（2026-11-02）

本文件的路线决定已全部落地，原 AC 未缩减：

- **§3 lease 生命周期**：heartbeat 在 claim 后立即启动并覆盖准备/执行/结算；1M CJK 重启节点与
  `tests/test_hup_lease_lifecycle.py` 通过。证据 [15-unified-budget](../evidence/hup/15-unified-budget.md)。
- **§3.3 持久句柄/短事务与 AC31/32**：typed 根账成为普通回合/摘要/决策/工具/child 划拨的唯一权威；
  schema 能力分离、Plan 开关独立；旧 `agent_v2_root_budgets` 只作兼容回读。
- **§5 planstep 产品回合（AC20）**：真实持久 `planstep` turn/attempt + pending/checkpoint；复用现有
  Timeline 具体审批卡；批准后计划驱动用同一 checkpoint `harness.resume`，写入一次、产物/验收/finalize；
  计划批准仍不替代具体批准。证据 [20-planstep-approval](../evidence/hup/20-planstep-approval.md)。
- **执行顺序 §6**：1–5 步完成；AC21/22/30/37/38 也已在同一轮收口（见 acceptance 表）。
- 未做/不可做：真实 Provider 质量、平台安装器/Docker 实机仍单独列为外部条件；实施前基线字节不可恢复，
  失败归因只到 2026-11-01 检查点（[37-attribution](../evidence/hup/37-attribution.md)）。

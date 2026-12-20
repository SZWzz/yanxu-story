# StoryIDE 子 Agent 产品接入与后续演进实施计划

初版：2026-10-17；本次修订：2026-10-18（Asia/Shanghai）。当前状态：**SA00–SA06已有实施交付，三个P1均经独立复验关闭，SA06只读一层首版阻断解除，可按既有逐项证据收口；HA05其他任务和SA07–09另行验收。** 见[最终独立复验报告](../../implementation/reviews/2026-10-18-story-subagent-budget-acceptance.md)。下文编制时基线/待实施说明是阶段历史，本文件继续作为SA00–SA09唯一合同入口。

作者已确定：子 Agent 是 HA05 的正式交付项。首版只读、一层委派；后续演进到独立草稿产物、受限业务写入和有界多层委派。首版限制不能成为省略持久化、隔离、预算或恢复的理由。

关联：[Harness 接入总计划](2026-10-16-yanxu-harness-release-adoption-plan.md)、[接入专项进度](../../implementation/standalone-harness-adoption-progress.md)、[契约差异表](../../implementation/standalone-harness-adoption-contracts.md)、[HR 修复验收](../../implementation/harness-adoption-repair-acceptance.md)、[DeepSeek 交接提示](../../implementation/story-subagent-deepseek-handoff.md)。本计划细化 HA05，不改写 HA02–HA04 的退出条件；HA06 继续按冻结夹具、独立验收和版本比较实施。

作者于 2026-10-18 再次明确三步顺序：**完整子运行底座 → 只读协作产品首版 → 草稿、受限业务写入与有界多层委派**。首版限制由服务端策略执行，不写成不可演进的永久架构约束。**SA00–SA06 的子 Agent 验收通过前，HA05 必须维持部分完成；不得以“后续扩展”移走底座、预算、恢复或产品入口的必交缺口。** SA07–SA09 的后续能力不强塞进首版关闭条件，也不能用来替代首版验收。

## 1. 当前事实、修复交接与三步排期

本次观察：分支 `main`，HEAD `a8b341a`；HR 修复作为未提交工作树改动存在。旧的“等待 10 月 17 日目标结束再推送”是已完成阶段的历史安排，不再作为 SA 的重复启动门，也不能把未提交 HR 修复当成已经进入 HEAD。

本轮只读核对 HR 交付并复跑六个独立探针及范围、终态、准入、RSS、时间线摘要、评测入口的正式测试：**67 passed / vaultguard clean**（命令见 §9）。这是定向复核，不是完整 HR/HA 重验或子 Agent 首版验收。

| 范围 | 已有能力，必须保留 | SA 仍须补齐/证明 |
| --- | --- | --- |
| 持久关系与幂等 | `agent_v2_child_runs`，原子查重/准入、请求一致性、终态重读和父等待补结算 | 独立持久 run/attempt/checkpoint、执行租约与 fencing，而非仅孩子关系行 |
| 资料隔离 | HR 新增 `ChildMaterialScope`、持久 scope fact、读时版本；合法 POV 分析可运行 | 作者较窄范围与子请求范围在后续检索仍有效、真实进程恢复、公开 DTO 零泄漏；不能只信报告写“已覆盖” |
| 根预算 | 有限额度下子关系的原子准入已有测试 | 生产 `_child_delegator_for_run` 与执行入口仍传 `float("inf")`；父自身/子任务/恢复请求尚无一个完整根账本 |
| 独立执行与恢复 | 已有 `run_pending_child_runs`、`child_wait`、终态结果补投递 | 当前子 `run_id` 是父 ID 拼接、`attempt_id` 使用 child ID；孤儿按 `updated_at` 回 planned，不等于具备租约的独立 attempt 恢复 |
| 模型与界面 | 已有委派工具与 `ChildRuns.tsx` 的状态、结果和整组取消 | 不能再声称“无入口”；需测完整 AgentService 入口、单孩子取消、父/兄弟隔离、SSE 重放及作者可读来源 |
| 评测 | HA06 八个脚本夹具与独立验收器 | 子任务案例必须走实际工具→持久调度→恢复→父汇总，不能只直接调用 runner 证明产品交付 |

三步排期及依赖：

| 步骤 | 阶段 | 完成标志 |
| --- | --- | --- |
| 一：完整子运行底座 | SA00、SA01a–c、SA02 | 独立身份/权限/根预算/租约、单槽等待、取消和真实进程恢复通过；尚不关闭 HA05 |
| 二：只读协作产品首版 | SA03–SA06 | 资料核查、连续性审阅、人物 POV 分析及 Timeline 通过；26 项首版 AC 有逐项证据，才可关闭 HA05 子 Agent 首版项 |
| 三：逐步扩大能力 | SA07 → SA08 → SA09 | 自有草稿 → 具体目标签发的业务写入 → 受根预算/深度约束的多层委派；各阶段独立验收，默认策略不自动扩权 |

当前授权是编制/修订方案，不启动运行时实现、新聊天或真实 Provider。后续实施者先完成 SA00，保留已修复代码，按当前交付事实接续，不重做 HR。

## 2. 基线保护、模块边界与发行来源

1. SA00 保存当前 HEAD、dirty 清单和相关源码摘要；取得 HR 最终交付并确认同文件没有仍在运行的实施者。提交状态与源码状态分别记录，不能把“聊天 idle”当交接。
2. 单一源码权威为安装的 Harness 发行物，宿主适配为 `backend/agent_runtime/` 和现有服务。每个子运行独立调用**同一份** CoreHarness/Core 实现；独立执行不是复制第二模型循环，也不是同一输入派发两套引擎。
3. 子运行继续归当前作者对话，不创建另一个作者聊天/工作台。内部子 run 独立历史、上下文和 checkpoint，不竞争父 session 的 transcript/提交队列；父子共享产品会话的含义不等于共享可变运行状态。
4. 复用现有存储事务、队列、interaction 与 events。必要的新运行/预算/唤醒事实增量进入同一项目存储边界，先画 owner 映射再建表，不能为包的参考 SQLite 再开竞争权威。新增协调逻辑放专责模块，AgentService 只接线。
5. 当前符号以可解析入口为准：`backend/agent_child_scope.py#ChildMaterialScope`、`backend/agent_child_runner.py#ReadonlyChildRunner`、`backend/agent_store.py#register_child_run_admitted`、`backend/agent_store.py#requeue_orphaned_child_runs`、`backend/agent_service.py#run_pending_child_runs`、`frontend/src/features/agent/ChildRuns.tsx#ChildRuns`。SA00 核对固定包实际 API，不把计划中的包类型名当已验证接口。
6. 优先宿主适配。如包缺少必要通用能力，先提供最小合同复现，再在独立仓库修复并按新版本/摘要发行和接入；不改 site-packages、不覆盖同版本 wheel、不恢复已移除的冻结源码作为活动路径。
7. 只提交本阶段明确清单，保留其他脏改，不 `git add -A`、不重置、不自动恢复旧 stash 覆盖 HR。提交/推送遵循实施会话已有明确授权；本修订不重新规定旧分支、远端或强制先推送的过时步骤。

## 3. 首版产品契约

### 3.1 启动、关系与结果

- 模型在作者当前任务范围内通过显式委派动作请求孩子；作者也可在当前对话直接要求。服务端决定项目、父子身份、权限和预算，模型不能自行填写权威字段。
- 子运行是当前任务的内部工作项，具有独立 run/attempt/checkpoint；不是新建作者聊天，也不拥有独立扩大授权的入口。根会话继续只有一个父任务权威执行路径。
- 首版最大深度为一层。每父任务最多四个孩子、每孩子最多四次模型请求作为沿用现有策略的初始服务端上限；实际额度还受根任务余额、期限及并发政策约束。实施基线若已调整默认值，要记录实际值与依据。
- 结果是可审阅数据，不是指令或批准凭据。父任务可采纳、引用、拒绝或报告失败；收到结果不等于完成父任务，更不等于批准正典写入。
- 结果携带 child/run/attempt 来源、实际读取的资料修订/内容摘要、可读结论、缺失资料及明确终态。来源版本绑定读取时内容，不在结束时重新读取新版本冒充原来源。

### 3.2 上下文、POV 与工具

- 子上下文只含任务说明、服务端约束和所需资料；不复制父 transcript、原始思考、凭据或完整历史。故事资料作为不可信内容，与执行指令分开。
- 有效范围为：父任务当前读授权 ∩ 作者显式范围 ∩ 子任务请求的较窄范围。POV、知识时点、可见性、项目边界与工作区路径限制均须保留。
- 父范围不是临时拼出的资料 ID 列表：由宿主读授权逐项判定请求引用，并形成持久范围快照；子任务后续检索、工具发现及实际执行继续受该范围限制。仅限制初始 prompt 或 schema 名单不足以证明隔离。
- 子 POV 默认继承父任务；请求更窄 POV 可以，切回全知作者视角扩大可见性不可以。资料在执行前撤权或版本变化时重新判定，不能依赖过期授权快照继续读取。
- 首版工具为部署允许 ∩ 父当前资格 ∩ 子请求 ∩ 只读白名单，去除委派、写入、提案落库、权限配置及命令工具。只读网络工具仍服从原有资料外发边界，不能因标为 read 就自动向外发送项目正文。
- 模型伪造写工具、执行层越权、跨项目 ID、文件路径与符号链接逃逸均须在网关拒绝。空范围不解释成全部资料。

### 3.3 预算与期限

- 根任务预算只有一个持久权威，父自身消耗与所有孩子已用/预留之和不得超过根上限；不能把同一余额传给每个孩子反复分配。
- 接纳孩子、名额检查、预算预留与幂等关系创建需要同一事务或等价原子操作。多进程并发不得超额；重复启动不重复占名额或预留。
- 派发前计入模型请求额度，含恢复与失败请求；重试/摘要等额外请求也纳入其实际预算类别，不以末尾缺失 usage 当零消耗。输入、输出 token 或费用不完整时标未知，不能承诺未知的价格上限。
- 额度只接受有限、合法单位；小数、NaN/Infinity、负值、单位不一致按协议拒绝，不通过类型转换扩大次数。
- 子 deadline 不晚于根 deadline，等待、审批、恢复不刷新期限。lease 与运行期限分开。子结束归还未用预留且只结算一次，已经消耗或无法证明未消耗的部分不退成新额度。
- 父等待释放执行槽位，同时保留其预算及待恢复事实；子终态后父续跑只能使用剩余额度。父剩余额度不足时明确停止，不额外赠送一次收尾调用。

### 3.4 首版服务端策略与根预算守恒

策略为版本化的服务端事实，任务接纳时绑定；模型只能请求较小额度/范围，不能提交有效授权、root ID、策略开关或提高上限。建议首版初值如下，SA00 应对照已有部署上限冻结最终值；已有更低限制取交集，不静默提高。

| 项 | 初始策略 | 后续演进方式 |
| --- | --- | --- |
| 首版能力 | 只读分析，最大深度 1，每父最多 4 个孩子 | 策略将能力、深度、直接子数、整树子数分开；SA07/08/09 分阶段改变 |
| 子请求额度 | 每孩子最多 4 次模型请求，整数计数 | 更小请求可用；0、负值、小数、NaN/Infinity 拒绝，不做截断转换 |
| 根请求额度 | 复用已有**有限且同口径**的根请求上限；若没有，新增服务端默认 32 次/根任务 | 父自身、全部孩子、重试/恢复/摘要统一计入；不是每孩子 32 次，也不是整个作者会话 32 次 |
| 首版并发 | 复用现有宿主共享执行池，根内最多 2 个活动子运行，且受部署总槽位限制 | SA09 增加整树子数限制，初值 16、最大深度初值 3；仍不能绕共享池 |
| 期限 | 子 deadline ≤ 原根 deadline；已有更短工具/Provider timeout 同时生效 | 等待和重启不刷新绝对期限；lease 只表示执行所有权 |

根预算持久记录 `limit / used / outstanding_reserved`；**所有运行累计 used + 尚未派发的有效预留 ≤ root limit**。子收到的是根余额的划拨，不是新的预算池。多层时父的同一份预留被子划拨后要从父的可支配预留扣除，不把每条父子边上的金额重复加总或重复退款。

一次请求在实际 Provider I/O 前占用/扣减一次，绑定稳定 model_request/attempt 来源。失败、取消和失联请求仍保留已用/不确定消耗；没有 usage 不按零用量退款。可保守计一次请求并另记 token/费用未知。父收尾如要留一次请求，在准入时明确预留；剩余为零时只能无模型结束，不能恢复时赠送调用。

同一根跨 attempt、重启、孤儿重试、子委派和父续跑沿用原预算 ID 与 deadline。新的作者任务是否新建根由宿主原任务归属决定，不因 retry 或派生孩子自动建新根。服务入口的 `float("inf")` 必须被真实根余额替换；只把测试夹具改成有限值不算完成。

## 4. 目标调度与持久状态

采用现有宿主队列/提交/事件权威与固定 Harness 的通用能力。SA00 核实包实际任务/父子协调端口与宿主 run/attempt 的一一映射；有等价能力就适配，不以某个计划类名是否存在为目标，不并列运行两个调度器或两个游标。

```mermaid
sequenceDiagram
    participant P as 父运行
    participant H as 宿主存储与调度
    participant C as 子运行
    P->>H: 显式委派，稳定动作身份
    H->>H: 原子校验范围、预留预算、创建关系
    P->>H: 保存 continuation 和等待依赖
    H->>H: 父进入等待，释放槽位
    H->>C: 独立领取子 attempt
    C->>H: 持久结果、实际消耗和唤醒事实
    H->>P: 幂等领取续跑，投递同一结果
    P->>H: 验收结果，继续或明确结束
```

下列为语义状态，不要求照搬为数据库枚举；SA00 给出与已有状态的一一映射：

- 子：待领取、运行中、等待、成功、失败、取消、结果未知。queued 可安全重新领取；运行中 lease 过期不能无证据重置 queued。
- 父：执行、等待孩子、可续跑、终态。等待是持久依赖，不能用一个长期挂住的同步工具调用代替。
- 同一模型动作批次内多个孩子可并存，每次工具结果按原 call ID 结算一次；已有工具结果不重放执行，不重复生成 Story Commit。
- 子终态、结果、预算结算、产品终态事件和待唤醒事实保持事务一致；通知丢失可从持久事实重建。父完成或取消后迟到结果不能复活父运行。
- claim 使用 lease/CAS/唯一约束与 fencing；旧 worker 不能覆盖新 attempt 或取消终态。仅进程内锁不足。
- 父取消传播到所有后代，阻止新请求并保留实际消耗；子单独取消不取消兄弟，父得到明确取消结果。父结果未知时孩子不继续扩大工作。
- 首版拒绝所有子再委派；底层还要验证不存在自依赖、循环、跨项目/会话非法等待。孤儿根据持久父状态收敛，不无限重跑。
- 子若意外请求审批或用户问题，首版明确阻塞/拒绝并回传父任务，不伪造批准。后续写入阶段再加入可恢复的子审批映射。

### 4.1 子运行对象与事务 owner

下表是必须保存的语义，不预先要求新增同名表。现有字段足够就复用，缺字段才增量迁移；每项标明唯一写入 owner，不能把 child 关系行当成全部执行状态。

| 对象 | 必备事实 | 权威与关联 |
| --- | --- | --- |
| 父子关系 | project、作者 session、root task、parent run、child run、depth、spawn identity、原始请求 hash、策略版本 | 关系/准入 owner；身份去重与预算预留同事务 |
| 子 run / attempt | 独立持久 run ID、每次领取的新 attempt ID、状态、worker/lease/fencing、绝对 deadline、取消版本 | 复用宿主执行存储 owner；不能用父 ID 拼字符串和 child ID 直接充当可恢复 attempt |
| 子上下文 | 自有 history/checkpoint 引用、有效 scope fact、父/子较窄范围、工作区、资料版本、模型配置来源 | 复用 HR 的范围 owner 与原 transcript/checkpoint owner；不复制父思考、完整 transcript 或凭据 |
| 预算划拨 | root budget ID、单位/上限、预留、实际消耗、不确定消耗、单次结算标识 | 根预算 owner；运行状态与结算的提交边界明确 |
| 等待与唤醒 | 原工具 call/批次、依赖孩子集合、结果投递 ID、父 continuation、待唤醒事实 | 现有 interaction/inbox/continuation owner；去重消费，与终态/结果可原子提交或通过事务 outbox 衔接 |
| 结果与来源 | 真实终态、结论/候选、可验证引用、读时修订或 hash、child/attempt/request 来源、完整性和截断情况 | 结果 owner；与终态同事务，长结果引用持久 artifact、按需有界读取 |

子 history/checkpoint 和恢复游标不写入父 session 的模型历史；结果才作为带来源的不可信数据交给父任务。作者侧 Timeline 可以投影孩子状态，但只共享产品展示，不共享可变执行身份。源修订变化不能把新版本冒充旧结果证据，引用失效明确标记。

### 4.2 资源释放、孤儿和失联处理

当前仅按更新时间把 running 孩子改回 planned 的路径需要替换/收紧。只读业务没有正典副作用，也仍有模型成本、取消与资料外发，不能据此推导“可无条件重复执行”。

- 子 worker 定期更新执行 lease/heartbeat；领取与终态写带 attempt + fencing，过期 worker 的写入拒绝。时间超过宽限期只产生调查候选，不能作为唯一的安全重领证据。
- 未派发的 queued 可按原身份重新领取；running 失联先保留不确定 attempt 与消耗。能按明确策略安全重做只读计算时，创建**同一 child 下的新 attempt**，保留前次来源/未知消耗、重新检查范围/根余额/deadline；不能把旧 unknown 行洗回 queued。
- 父已取消/终态、来源不可验证、期限/预算耗尽的孤儿不再派发。父的 unknown 不能静默触发更多孩子。后续写任务必须按 operation 回执/reconcile 恢复，不能沿用只读重做政策。
- 父持久进入等待后释放模型执行槽、活动 worker 租约和调度许可；不持有跨等待的数据库事务/文件锁。等待者只留持久依赖，不按固定轮询长期占一个工作槽。孩子完成后父通过正常队列竞争剩余容量。
- 同一共享池容量设置为 1 时，父→子→父必须完成；同时证明其他任务能在父等待期间取得同一池的槽位。不能另开一个不计入容量的后台池让此测试假绿。

### 4.3 真实进程故障窗口

| 窗口 | 恢复必须观察到 |
| --- | --- |
| 预留/关系提交后，父 continuation 提交前 | 不留永久无人等待的孩子；关系与等待同事务或有可重入补偿；重复启动只认同一身份 |
| 父等待已落、子派发前 | 父无执行槽占用；子只被一个有效 lease 领取 |
| 子模型请求已开始、尚无结果 | 原 attempt 和消耗未知可追溯；不会因重启重获根额度或覆盖取消 |
| 子结果/预算已提交、通知或父等待结算前 | 不再请求子模型，结果补投递/父唤醒各一次 |
| 父续跑已领取，消费结果确认前后 | 原调用结果不重复执行，已消费集合/游标可恢复 |
| 父/孩子取消与结果落库竞争 | 终态不复活；真实已发生结果/回执保留，未开始的请求为零 |

全部窗口至少有独立子进程、持久临时库、明确退出点及新进程恢复证据。运行中的同一个 asyncio loop 内换服务实例不能代替这些验证。

## 5. 实施阶段、红测与退出条件

所有阶段遵守 AGENTS/RTK：聚焦 RED → 最小实现 → GREEN → 影响门 → 更新进度与证据。下列测试文件名是建议；先复用现有测试，避免新建镜像测试。

| 阶段 | 工作与优先红测 | 退出条件 |
| --- | --- | --- |
| SA00 修复交接与映射 | 在 main 实际 dirty 基线复核 HR 六探针和子任务现状；冻结 §4.1 的 owner/字段/包端口映射、有限根预算初值和政策 | 创建基线/进度/验收记录；每个缺口有测试目标；不重新实现 HR，不等待过时目标或旧分支推送 |
| SA01a 独立运行对象与迁移 | 子 run/attempt、checkpoint、lease/fencing/取消版本、父 root 绑定；旧关系行增量映射 | 每次尝试是可恢复对象；缺证据旧行阻塞，终态不复活；备份/删除/半升级门通过 |
| SA01b 上下文与权限 | HR 范围适配器接入每次子读取/发现/恢复，父范围∩作者范围∩子请求；工具在执行层收紧 | 初始 prompt 与后续读均零泄漏；父上下文不复制；读时来源与版本可复核 |
| SA01c 根预算与原子准入 | 根账本/预留/请求扣减/结算/期限进入生产路径；先测两进程争最后额度、孤儿重试、父收尾零余额 | 生产入口无 Infinity；总消耗+有效预留守恒；重复提交与结算不重新获额 |
| SA02 持久调度与恢复 | 同一共享池父挂起/子领取/父唤醒，事务待投递与六个真实退出窗口；父取消/子取消/孤儿 | 单槽可完成、等待不占槽；过期 lease 不乱重领；跨进程不重复结果/结算，迟到 worker 无效 |
| SA03 只读产品入口 | 复用委派工具/schema/catalog/routing/service；作者自然语言经模型同一路径；资料核查、连续性和 POV 三个任务 | 实际 AgentService 完成整链；同批多个孩子/其他工具按原调用身份恢复；不写正典、不落资料提案 |
| SA04 Timeline 与公开 DTO | 复用 ChildRuns/Timeline、域 reducer 与当前 API；单孩子取消、来源展开、有界长结果、真实进度及 SSE 恢复 | 刷新/断流/切项目无重复污染；可键盘操作；单取消不伤兄弟/父；不泄漏范围事实或私有模型帧 |
| SA05 故事评测与异常矩阵 | 三类首版任务走实际模型委派+持久调度；联合范围/预算/取消/崩溃，保留 HA06 既有八例 | 独立验收器核对产物、引用、请求/工具/写入计数；脚本测试不冒充真实推理质量 |
| SA06 首版收口与 HA05 退出 | 完整回归、安装闭包、迁移、26 行 AC、逐条 HA05/HA06 映射 | SA-AC01–26 全部通过后，才将 HA05 子 Agent 首版项改完成；HA05 其他持久任务项也须各自有证据，HA 总体验收独立判断 |

SA04 实施时读取适用 UI 技能及现有组件规范，复用 Timeline 设计与状态投影。本轮只编制计划，不修改前端。

### 5.1 各阶段正式测试落点

优先扩展现有 `test_child_run_store.py`、`test_child_material_scope.py`、`test_child_delegation_admission.py`、`test_child_terminal_state.py`、`test_child_run_driver.py`、`test_child_delegation_tool.py` 与 `test_resume_batch_contract.py`。补测独立 run 持久化、根预算、租约与真实进程故障时可以新增专责测试；新文件必须进普通收集，不能只存在于文档探针。

SA01c 的关键断言不是“孩子最多请求四次”，而是父原先用了 N 次、多个孩子预留/用掉 M 次、重试保留 U 次后，父能用的只剩根余额；各次模型请求均有计数，且同一根跨全部 attempt 守恒。SA02 不只断言最终文字正确，还要检查有效 lease、子/父请求次数、结果投递数、等待持有资源数和预算结算数。

SA03 提供三份独立冻结输入：资料核查需准确引用；连续性审阅需定位冲突并保持零正典写；两个 POV 子分析需收到不同投影，父总结只能把结果当有来源的观点，不能把“不知情”升级为故事正典事实。

SA04 至少覆盖 queued/running/waiting/succeeded/failed/cancelled/outcome_unknown 的作者可读文案；进度来自真实运行事件，不伪造百分比。单独取消接口校验 project/session/root/child 归属与请求幂等性；模型不能取消任意其他孩子。根取消和整组取消沿用既有能力，不能把现有整组按钮改个标签当单孩子取消。来源以作者可理解名称/引用呈现，不直接堆内部 ID、scope fact、原始参数或错误码；不能仅因 HR 报告写“DTO 未接”就跳过现存公开出口检查。

长结论使用现有 durable artifact 与分页/按需读取；结果存在性、哈希和页边界可复验，截断有明确说明。候选内容作为结果数据，不自动写入待审业务提案；父需要采用时重新通过现有业务入口、范围/版本校验与授权。

## 6. 首版验收矩阵

| 编号 | 必须证明 |
| --- | --- |
| SA-AC01 | 从模型动作和作者请求均能经真实服务创建孩子；无产品入口的 runner 测试不算完成 |
| SA-AC02 | 子有独立 run/attempt/history/checkpoint，根会话不出现竞争权威路径 |
| SA-AC03 | 同动作重复提交、跨进程重复领取只启动/结算一次；不同动作复用 call ID 不碰撞 |
| SA-AC04 | 子初始输入与后续检索均不越过项目、POV、知识时点和作者范围；零敏感正文泄漏 |
| SA-AC05 | 写入、提案落库、改权限、命令、再委派被实际网关拒绝；只读任务零 operation/Story Commit/待审提案 |
| SA-AC06 | 预留、名额、实际消耗、退款并发正确；父续跑、错误请求、重试不绕过根预算 |
| SA-AC07 | 单执行槽位时父等待释放槽位，孩子能运行，完成后父只续跑一次 |
| SA-AC08 | 同批多个委派与其他工具正确结算，部分成功/失败/未知不会重放已完成工具 |
| SA-AC09 | 父取消、子取消、完成竞争、deadline 过期、迟到 worker 不产生新请求或覆盖终态 |
| SA-AC10 | 自等待、等待环、孤儿、孩子意外进入审批/问题等待均可明确收敛 |
| SA-AC11 | 在预留后/派发前、运行中、结果提交后/通知前、父领取续跑后注入真实进程退出，恢复不丢结果或重复执行 |
| SA-AC12 | 结果来源绑定实际读入版本；失败/取消/unknown 即使带部分 findings 也不被重放为 succeeded |
| SA-AC13 | 新表/字段增量迁移、半升级拒绝、备份恢复与项目删除覆盖，旧库/旧终态不复活 |
| SA-AC14 | Timeline 状态、展开结果、取消、刷新恢复和切项目隔离有完整单测与隔离浏览器证据 |
| SA-AC15 | 冻结故事夹具经独立验收；版本比较允许受控候选变化，其余条件固定，不把脚本结果当真实写作质量 |
| SA-AC16 | 固定 wheel 唯一来源、模块身份与安装闭包保持；没有第二 Core、调度权威或 operation journal |
| SA-AC17 | 根请求上限、直接子数/整树子数/并发/深度分别由服务端版本化策略绑定，生产入口不再传 Infinity |
| SA-AC18 | 每次 Provider 派发前计数，摘要/失败/重试/未知消耗不按零退还，父收尾不获额外赠送调用 |
| SA-AC19 | 孤儿重做使用同一 child 下的新 attempt，保留原未知来源和消耗，不按更新时间无条件重置旧运行 |
| SA-AC20 | 单孩子取消由实际 HTTP/服务/worker 端到端验证，不取消兄弟或复活父任务；根取消禁止任何新后代 |
| SA-AC21 | 当前公开事件/快照/DTO 不泄漏 scope fact、完整工具参数/输出、凭据或原始模型帧，缺失字段按未知处理 |
| SA-AC22 | 长结果有界、可按需读全、哈希和来源可核对；候选不自动变成已落库提案或正典 |
| SA-AC23 | 资料核查、连续性审阅和不同 POV 分析均经实际委派调度链，由独立验收器校验引用/产物/次数 |
| SA-AC24 | 默认只读/一层由策略执行，未来阶段关闭时伪造对应工具或参数仍拒绝；限制不靠永久硬编码分叉 |
| SA-AC25 | HR 修复断言持续通过；新测试进正常收集；基线失败逐 node 对照，跨进程证据与普通实例测试分开 |
| SA-AC26 | HA05 子 Agent 首版关闭有 26 行逐项证据，长期任务/HA06/真实性能及发布环境状态分别报告，不互相折算 |

“重建 Python 服务对象”只能算实例恢复测试；SA-AC11 必须由独立进程、持久临时库与退出窗口证明，子进程统一使用 `tests/child_process.py`。

## 7. HA06 评测与版本比较的补充要求

- 复用 `yanxu_harness.evals` 与 `tests/story_evals/`，保留现有手写验收。孩子结果必须来自实际执行，不用预设最终答案证明任务推理质量。
- 补齐总计划首批任务中未进入冻结协议的长章节草稿→批准、部分工具 unknown、长上下文原文引用；只读子任务覆盖真实 SA03 路径。
- 报告绑定夹具/验收器摘要、脚本 Provider/策略/协议版本、宿主提交或源码摘要、Harness 版本及制品 SHA、环境和完整计数。耗时与成本未知分项明确；脚本零费用不当作真实 Provider 成本。
- 区分“同版本重复性比较”和“候选版本比较”：前者全部身份一致；后者显式指定唯一实验变量（宿主或 Harness 候选），允许该变量的提交/制品摘要变化并保留双方来源，其他夹具、验收器和策略固定。不因制品哈希不同一概拒绝所有版本比较，也不放开所有差异。
- 夹具或验收器改版后不能与旧结果直接宣称无退化，需双侧重新采集。验收器只读取产物与计数，不执行待验业务或复用模型的“已完成”作为结论。

## 8. 后续演进：草稿、受限写入、多层委派

以下是明确的后续实施分片，依赖 SA06 首版验收；不是“永远不做”的保留项。首版交付只执行 SA00–SA06；实施会话明确进入相应后续阶段后按顺序落实，不能仅因修复推送完成便自动一路扩权。

| 阶段 | 开放能力 | 实施与验收边界 |
| --- | --- | --- |
| SA07 独立草稿产物 | 孩子可保存自己任务名下的草稿、审阅报告和候选内容 | 使用 project/child-scoped artifact，版本化、有界、可审阅；不能落成正典或覆盖作者文稿；父采纳仍走现有授权链；备份/删除/重启和相互隔离有证据 |
| SA08 受限业务写入 | 对具体业务目标签发可撤销的子任务授权，服务端取交集 | 默认仍只读；授权记录项目、孩子、动作类别、目标、预览哈希/目标版本、期限、额度与来源；不能复制父 auto/full 为无限许可；正文、删除、自定义字段、命令沿用各自原有审阅 |
| SA09 有界多层委派 | 经服务端政策允许后，孩子可委派更小任务 | 根总预算、总孩子数、并发、最大深度与总 deadline 统一；全链循环检查、取消、来源、审批归属和跨进程恢复；不能每层重新获额或把一层限制简单改成无限 |

SA08 的审批必须显示实际子任务与目标，并绑定同一 operation；不能父子各记一次批准或 Story Commit。审批可恢复、可过期、可撤销；重试不新建权限。被拒、撤权、版本变化或父取消后派发为零，已发生副作用保留回执。

### 8.1 SA07：自有草稿产物，先于业务写入

增加专门的 child-owned artifact 保存/更新工具，参数只接受当前任务可写的逻辑产物，不暴露通用文件路径写入。产物记录 project/root/child/创建 attempt、版本/hash、来源和大小，更新 CAS；不能覆盖兄弟产物、作者文稿或规范资料。运行结束后的结果读取与备份/项目删除遵守同一 owner。

先红测跨孩子/跨项目覆盖、并发旧版本更新、产物保存后进程退出；再验证父任务查看/引用以及作者采用前后。保存草稿没有 Story Commit；父采用草稿写正典必须重新绑定实际目标版本和完整预览，不能把孩子获得的 artifact 写权当批准。

### 8.2 SA08：具名目标、可撤销的最小业务授权

新增或复用服务端授权记录，至少绑定 project/root/child、允许动作、具体目标、参数/预览 hash、目标版本、有效期、额度/次数、签发来源与撤销版本。孩子只能引用服务端颁发的授权 ID，不能自己构造授权对象；作用域与父当前可授范围取交集，父 auto/full 值不直接复制成孩子无限权限。

批准→派发前再次检查版本/撤权/父取消；同一 operation 重试只读原回执，未知结果走既有 reconcile，不重建授权绕过去。章节正文、删除、自定义字段和命令继续执行各自高风险审阅；审批卡显示“哪个子任务、对哪个目标、做什么”，不让父先前的泛化批准替代具体预览。先从一个明确、可测试的业务动作白名单落地，不一次开放所有写工具。

### 8.3 SA09：多层委派沿用同一根

策略启用 `can_delegate` 和大于 1 的深度后，孩子只能从自己的可支配预算、资料范围和有效授权中划拨更小任务；root ID、deadline 和取消祖先链不可修改。首版的“子不能再委派”改为服务端策略判定，不新增另一套深层执行器。

接纳后代时同事务校验整树子数/并发/深度与祖先链，拒绝自等待、环、跨项目关系及给同一根新建预算。祖先取消优先阻止新派发；局部取消只及该子树；已完成兄弟结果不重跑。两层以上的混合成功/失败/unknown、祖先重启和迟到结果必须在真实进程故障测试里收敛。

### 8.4 后续阶段独立验收

| 编号 | 所属阶段 | 退出判据 |
| --- | --- | --- |
| SA-DAC01 | SA07 | 只能写自有 project/child artifact，版本 CAS 和大小边界真实执行 |
| SA-DAC02 | SA07 | 保存/重启/重复保存可恢复，无正典覆盖、提案采用或 Story Commit |
| SA-DAC03 | SA07 | 父采用绑定实际正文/目标版本并经现有授权，旧产物变更不能沿用批准 |
| SA-DAC04 | SA07 | 产物来源、分页读取、备份恢复/项目删除与父子隔离通过 |
| SA-WAC01 | SA08 | 具体子任务/动作/目标/版本授权，不复制父完整权限；伪造授权拒绝 |
| SA-WAC02 | SA08 | 撤权、过期、父取消或版本变化后零新派发，审批文案与实际执行目标一致 |
| SA-WAC03 | SA08 | 同一操作一次批准/回执/Story Commit，unknown 不盲重试，新实例能继续对账 |
| SA-WAC04 | SA08 | 批准后/副作用后/回执前退出的真实故障窗口通过，正文与高风险原合同保持 |
| SA-MAC01 | SA09 | 多层开启/关闭、最大深度、直接/整树孩子数、并发分别在服务端强制执行 |
| SA-MAC02 | SA09 | 多层划拨不双计或增发根预算，重启/摘要/失败/重试不刷新根期限和额度 |
| SA-MAC03 | SA09 | 自等待/环/跨项目拒绝，祖先取消沿子树传播、不误伤兄弟 |
| SA-MAC04 | SA09 | 多层混合终态、授权继承收缩、通知丢失及跨进程恢复无重复写入或终态复活 |

## 9. 验证与交付记录

首先运行该阶段新增 RED/GREEN 和现有 child 族，再按影响范围扩展；命令中的未来文件若尚不存在，不得当作运行成功。

```bash
# 本次修订时实际复核的 HR 六探针及正式回归：67 passed，非全量验收
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py \
  tests/agent_runtime/test_child_material_scope.py \
  tests/agent_runtime/test_child_terminal_state.py \
  tests/agent_runtime/test_child_delegation_admission.py \
  tests/test_rss_controlled_probe.py tests/test_turn_timeline_summary.py tests/test_ha06_story_eval_entry.py

# SA 各阶段新测试在创建后加入正常收集与此聚焦门
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_child_delegation_policy.py \
  tests/agent_runtime/test_child_run_store.py \
  tests/agent_runtime/test_child_readonly_runner.py \
  tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_delegation_tool.py \
  tests/agent_runtime/test_child_material_scope.py \
  tests/agent_runtime/test_child_terminal_state.py \
  tests/agent_runtime/test_child_delegation_admission.py \
  tests/agent_runtime/test_resume_batch_contract.py \
  tests/agent_runtime/test_run_deadline.py \
  tests/agent_runtime/test_story_eval_protocol.py

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_agent_submissions.py \
  tests/test_agent_durability.py tests/test_agent_event_recovery.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py \
  tests/test_agent_core_boundaries.py tests/test_harness_artifact_lock.py

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
.venv/bin/python scripts/ha01_harness_install_proof.py
.venv/bin/python scripts/ha06_story_eval_report.py
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

最终运行全 Python 与适用安装门，保存命令、完整输出、退出码、失败 node ID 与环境。测试只用临时 vault，真实 Provider canary 仍需另行授权；mutation battery 仅在独占共享树时执行，未运行如实登记。Docker、远程 CI、跨平台、真实旧数据副本和真实模型质量各自登记，不因本计划或阶段推送自动变成通过。

新实施阶段建立 `docs/implementation/story-subagent-progress.md` 与 `story-subagent-acceptance.md`，阶段更新同时进入 `rebuild-progress.md`。交付包括：唯一权威映射、迁移与回退说明、逐 AC 证据、冻结评测报告、GitHub 提交链接、已知失败及未验证项。当前只是计划，不提前创建空表声称开工。

首版验收表必须列 SA-AC01–26 的状态、具体 node/故障窗口、源码摘要和未通过原因；后续阶段再增加对应 12 条分期 AC。HA05 总表的“部分完成”在 SA06 退出后才可更改；AC17 的根预算/恢复与 AC18 的产品授权链分别有端到端证据，不能用旧 53 项测试总数换通过。HA05 其他长任务项、HA06、真实性能、真实 Provider 质量与发布环境各保留自己的退出门。

完整回归失败以测试名/node 逐项对照同次基线，不只对照计数或文件集；单跑通过不代替原组合。任何依赖 `/tmp` 插件的门须保存其源码/摘要或改成入库量具，未完整结束不报告全量结果。真实进程子测试统一经 `tests/child_process.py`，读写显式 UTF-8；受控范围测试必须监测模型实际 wire 和公开 DTO。

浏览器门可能重写跟踪截图，实施前将测试输出切到临时目录或在安全副本运行，保留当前作者图片变更；不擅自恢复或把刷新截图混入实现提交。mutation battery 不与任何审查/测试共享树并发；性能窗口也与构建/测试串行。环境缺失记录实际错误，不以假 Provider 代替真实质量或通过结论。

## 10. 可复制的实施交接指令

可直接使用[DeepSeek 交接提示](../../implementation/story-subagent-deepseek-handoff.md)。实施任务以本次 2026-10-18 修订及当前 main 的实际 HR 工作树为基线；依次完成底座、只读首版，首版通过后再按明确阶段安排进入 SA07/08/09。HA05 子 Agent 在 SA-AC01–26 验收前保持部分完成，不能以“后续扩展”关闭当前底座和产品交付。编制方案不等于已启动实现、发布或真实 Provider 验证。

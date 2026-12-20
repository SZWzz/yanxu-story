# 砚叙故事台接入独立 Yanxu Harness：后置实施规划

日期：2026-10-16。状态：**规划已编制，尚未实施；等待独立 Harness 的方向 1–4 全部完成并验收后启动。**

作者要求：本规划放在 StoryIDE 仓库内，接入安排在之前的四项升级完成之后。本轮只编写规划，不安装候选包、不修改依赖/运行时、不迁移数据库，也不启动后台监控或自动任务。

编制时观察：StoryIDE HEAD 为 `543d599`，存在大量未提交工作；独立仓库 HEAD 为 `2c8a324`，后续修复/诊断计划已经编制。上述提交仅用于解释规划来源，不是未来实施时应直接锁定的发行版本，也不是本次产品回归结果。

## 1. 启动条件：四项必须全部完成

独立仓库位置：`<VOLUME>/coding/yanxu_harness`。四项以该仓库的路线图、专项验收和实际发行证据为准，不能仅依据“代码写完”或历史文档状态判定。

| 前置方向 | 启动本计划前应取得的证据 |
| --- | --- |
| 1：上下文工程 | 完整请求计量、依赖投影、原文引用、笔记/摘要、取消传播和运行级预算隔离均验收通过 |
| 2：逐工具结算与恢复 | 单调用真实提交、稳定身份、权威账本核对、原子准入、部分批次恢复、证据收敛和旧格式策略通过 |
| 3：运行诊断与任务评测 | 只读诊断、原始 attempt 来源、计量完整性、离线任务验收与版本比较通过 |
| 4：持久输入与任务编排 | Inbox 幂等/消费、任务领取与唤醒、父子运行、预算分配、取消和跨进程恢复通过 |

另有三个明确阻断项，必须关闭并提供回归证据：

- PTR-R1：orphan 恢复的原配置指纹不可由当前配置重建，漂移时不得派发剩余工具。
- PTR-R2：恢复工具、账本/reconciler 等等待处于统一期限/取消边界，不得超限后仍请求模型并 completed。
- PTR-R3：ledger 已确认失败、Run 未更新时，恢复接受失败结果，不再次卡在 uncertain。

来源计划与复核：

- [Harness 四方向路线图](<VOLUME>/coding/yanxu_harness/docs/harness-evolution-roadmap.zh-CN.md)
- [逐工具独立验收复核](<VOLUME>/coding/yanxu_harness/docs/per-tool-settlement-recovery-acceptance-review.zh-CN.md)
- [恢复修复、诊断与评测统一计划](<VOLUME>/coding/yanxu_harness/docs/runtime-diagnostics-evaluation-implementation-plan.zh-CN.md)

方向四后续的正式计划、接口版本和验收记录在开工时补入接入基线，不预先假设 API 名称。前置条件未满足时，本计划保持待启动；不能以“单任务已可先接入”为由提前执行迁移。

## 2. 本轮接入要交付什么

让 StoryIDE 消费独立仓库的固定发行包，复用一套通用执行内核，同时保留故事台的作者授权、故事业务、项目数据和产品交互语义。

| 独立 Harness 提供 | StoryIDE 继续拥有 |
| --- | --- |
| 状态机、Runner、模型/工具通用执行 | 故事工具目录、业务校验、写作工作流 |
| 上下文投影、预算和摘要机制 | POV、项目资料范围、故事记忆及原文可见性 |
| 调用级进度、恢复协议和证据引用 | 现有 operation journal、批准/问题记录与 Story Commit |
| 诊断与通用任务评测 | 面向作者的 Timeline、上下文圆环、产品状态文案 |
| 持久输入、调度及父子任务机制 | 写作任务与会话关系、任务权限、工作区及预算配置 |

本轮不重建前端、不更换故事数据库、不增加第二个模型循环、第二份操作账本或独立写作工作台。独立包保持通用，不能反向 import StoryIDE。

## 3. 接入现状与需要切换的来源

编制时 StoryIDE 虚拟环境实际解析到：

```text
<REPO>/packages/agent-harness/src/yanxu_harness/__init__.py
```

`requirements.txt` 与 `pyproject.toml` 当前声明 `yanxu-harness>=0.1.0a1`；Docker 从项目内 `packages/agent-harness` 构建 wheel。旧 `backend/agent_core` 采用模块别名保持类型/异常身份。宿主工具路径已有 `backend/agent_runtime/harness_gateway.py#HarnessToolPath` 与 delegated backend 组合。

这些说明已有接入基础，但不能证明新的状态 codec、恢复、诊断和任务编排在宿主上兼容。不能只替换 wheel 后依靠旧测试数量宣告全部适配完成。

未来唯一通用源码权威切换为独立 Harness 仓库及其发行物。项目内旧包可以在迁移期作为冻结历史/对照来源保留，但不得继续被生产 imports、Docker 或构建脚本自动选中，也不能与新包分别维护功能。

## 4. 目标接线

```mermaid
flowchart TB
    UI["现有 Agent 工作区与 Timeline"] --> Service["StoryIDE 服务：project/session 与作者约束"]
    Service --> Adapter["宿主适配层：身份、历史、任务与事件映射"]
    Adapter --> Package["固定版本 yanxu_harness 发行包"]
    Package --> Core["同一 reducer / Runner 实现"]
    Core --> Context["通用上下文机制 + 故事范围来源"]
    Core --> Provider["宿主当前 Provider 配置快照"]
    Core --> Gateway["Harness 工具执行协议"]
    Gateway --> HostGateway["StoryIDE 唯一授权与 operation journal"]
    HostGateway --> Story["故事服务、版本校验与 Story Commit"]
    Adapter --> Store["现有项目存储适配：Run、Inbox、关系与事件"]
    Package --> Diagnostic["只读诊断与受控评测"]
    Diagnostic --> Projection["服务端产品投影"]
    Projection --> UI
```

图中逻辑存储职责不要求共用一个 Python 类，但同一事实只能有一个权威写入者。用户看到的业务终态、产品投影与最终事件继续遵守 StoryIDE 现有事务约束；不因包内另有 SQLite 参考实现便再开一套竞争运行库。

## 5. HA00：冻结宿主基线与契约差异

前置全部满足后，先记录两个仓库的提交、dirty 状态、候选包版本/哈希及安装来源，核对当时仍适用的 AGENTS、RTK、PRODUCT 和活动计划。

建立差异表：公开 imports、旧模块别名、配置/hooks、消息与 continuation codec、Core/Run/Call 状态、工具身份、审批/问题、持久 schema、上下文事实、事件/游标、任务输入与父子关系。

重点盘点：`backend/agent_runtime/`、`backend/agent_core/__init__.py`、`backend/agent_context_policy.py`、`backend/agent_context_compaction.py`、AgentStore、AgentService、工具 Registry/Gateway、备份删除路径与前端事件恢复。

对相关测试记录具体失败 node ID 和原因；历史 32 项或其他旧全量数字不能充当本次基线。行为变化先写聚焦红测，保留当前未提交改动，不整体重置任何一方工作树。

产物建议：`docs/implementation/standalone-harness-adoption-baseline.md` 与 `standalone-harness-adoption-contracts.md`。本轮编制不提前创建空验收表伪装开工。

## 6. HA01：发行包与构建来源切换

1. 独立仓库从已验收提交构建 wheel/sdist，提供唯一版本、来源 commit、完整性摘要、公开 API/持久格式版本、变更说明和依赖清单。
2. 先采用私有 wheelhouse 或受控制品来源，不要求公开仓库或 PyPI 发布。不得用相同版本覆盖不同代码；部署锁定确切版本与制品哈希，不能只靠 `>=0.1.0a1`。
3. 同步 Python 安装、开发依赖、Docker 构建、CI 和离线安装入口；发行验证不依赖旁边存在独立源码目录或 `PYTHONPATH`。
4. 用干净一次性环境验证 `yanxu_harness` 来自选定安装位置；旧 `backend.agent_core` 若仍作为兼容入口，必须映射到同一模块对象、类型和异常，不能导入项目内旧副本。
5. 更新 `scripts/build_harness_wheel.py` 或其替代入口，使其明确消费所选制品/已冻结来源，不再默认重新打包旧的 `packages/agent-harness`。
6. 最终切换时同步 RTK、构建守卫和说明文档中的源码权威位置；不能只修改文档而留下实际构建回退。

验收：源码树外启动、Docker/离线安装、模块身份检查均指向同一发行物；去掉旧源码搜索路径仍可导入、运行与恢复。前端构建和 Python 后端只有现有入口。

## 7. HA02：宿主运行、授权与账本适配

### 7.1 身份与持久化

- 服务端 project_id 映射到租户/项目边界，session/run/attempt/task/input/parent-child 引用有明确映射表。浏览器和模型不能决定权威身份、provider 或权限。
- 把新 Run 快照、输入消费、等待与调度所需事实接入既有项目存储边界；必要新表要增量、幂等迁移，并纳入项目删除、备份与恢复。
- 同一工作不让旧宿主 worker 与包内调度器同时领取。迁移冻结已绑定引擎、队列归属和执行权；每个会话只有一个权威执行路径。

### 7.2 工具与操作证据

- 复用 `HarnessToolPath`、`HostToolGatewayBackend`、`AgentStoreApprovalStore` 等已有适配落点，按新包的实际协议调整。
- delegated 模式仍由宿主拥有参数校验、审批、operation journal 与 Story Commit；包层不额外创建 intent、approval 或第二次写入。
- 新恢复所需的权威只读核对、原子准入和证据提升必须由宿主账本实现等价能力，区分 absent/open/receipt/unavailable。缺能力时拒绝相应自动恢复，不能在产品报告里宣称已支持。
- 稳定调用身份含模型动作/批次引用，跨 attempt 沿用原 operation；不同模型动作复用 tool_call_id 不碰撞。现有历史 ID 不静默改写，审批绑定与迁移一起验证。
- 继承 ask/auto/full、作者当前约束、正典章节具体预览、目标版本和高风险独立审阅。子任务和摘要同样不能扩权。

### 7.3 截止时间、取消与 Provider

start、审批恢复、orphan、父子任务均使用包的统一执行机制，避免在适配器中手工跑完 handler 再交回 Runner。Provider 配置来自同一服务端快照；明确运行期限、适配器 timeout、lease 和父子预算的关系。

验收包括三项前置缺陷在 StoryIDE 真实宿主路径的回归，不能只引用独立包门禁。取消后保存已发生副作用/未知证据，不把断开的请求当成从未执行。

## 8. HA03：故事上下文、事件与诊断适配

### 上下文

通用投影/计量/摘要机制由包负责；故事资料选择、POV、知识时点、隐私范围和源版本仍由宿主决定。原始历史完整保存，模型视图可重建；不能叠加两套会裁剪历史的压缩流程。

沿用实际 provider/model 的窗口、输出预留和安全余量；未知保持未知。Composer 圆环绑定当前 model_request_id/context_state，不把多次 attempt 的账单 usage、摘要或 output 混作当前输入占用。

### 事件与诊断

- 新通用事件经现有 event projection 转为产品 DTO，保持 SSE 持久 sequence、重连去重和快照水位规则。
- 保留原始 attempt 与恢复观察来源；只读诊断不触发工具、listener 重放执行、reconciler 或状态迁移。
- 私有 continuation、headers、原始 provider payload、完整工具参数/输出和凭据不进浏览器；作者可见思考文本继续按现有有界投影规则处理。
- 审批/问题卡可以从持久事实恢复并作答，不依赖运行前的临时组件状态。状态文案使用自然中文，不用内部类型名替代作者说明。

先维持现有界面行为，只有新增任务关系或明确诊断入口所需时扩展现有工作区；不另建 Agent 控制台。

## 9. HA04：旧会话、旧运行与数据迁移

先在合成旧库和项目副本演练，真实作者 vault 不作为自动测试夹具。不删库、不重建项目、不丢弃未决审批来完成升级。

| 旧状态 | 迁移策略 |
| --- | --- |
| 已结束运行 | 保留只读历史和来源，不为格式统一重新执行 |
| 可解码历史、未运行的新输入 | 明确迁移身份/输入游标，幂等接纳一次 |
| 等待审批或用户问题 | 保留绑定、参数/预览/目标版本与决定历史；无足够信息则明确阻塞 |
| 可能已执行的 running/open/unknown | 按宿主账本和证据恢复，不能统一重置 queued |
| 无法验证的新旧 codec 或签名材料 | 提供可读阻塞原因和恢复路径，不交给错误引擎猜读 |
| 已有父子/工作流任务 | 核对关系、预算、等待者和取消，不重复启动子任务 |

迁移前生成可核对备份与 dry-run 报告；每步可重入，失败后不留下“引擎已切换、记录未转换”的半状态。保留旧格式来源及迁移版本，不能把当前配置补成历史配置。

回退分为代码制品回退和数据格式回退。新包已写入旧版不认识的记录后，禁止只降级 wheel 再继续读写；必须有已测试的向后兼容或完整恢复方案，并停止不兼容 worker。回退不能清空外部已发生的操作回执来制造“干净起点”。

## 10. HA05：持久任务与 subagent 的产品接入

四方向虽然在独立包中全部完成，故事台的产品接入仍按单任务、长任务、父子任务逐层验收。

1. 新普通写作会话首先通过：只读检索、候选生成、草稿、具体预览批准、写入与 Story Commit、连续多轮。
2. 持久 Inbox 接入作者输入、steering/follow-up 和唤醒；input_id 幂等，前端重连/重复提交不产生第二个任务。
3. 长任务对接已有章节草稿、资料盘点/同步等业务进度；业务 checkpoint 与通用 Run/task 的权威映射明确，不能用两个游标各自推进同一工作。
4. 子任务通过显式父子动作启动，分别配置上下文、POV、工具与预算。父任务等待时释放执行资源，结果以带来源的数据回传。
5. 首批子任务选择只读分析/审阅/候选整理；子任务输出要经过父任务或作者验收，正典写入继续经过现有授权链，不因父任务启动过孩子就视为批准。
6. 覆盖重复启动、等待环、孤儿任务、父取消、子审批等待、预算不足与跨进程恢复；父子都不能绕过 project_id 或工作区范围。

不允许通过前端参数为同一会话选择不同底层引擎。测试环境可对同一冻结输入执行旧/新对照，生产同一输入不能向两条会产生副作用的路径同时派发。

## 11. HA06：故事台专项评测与产品验收

复用包内评测协议，增加故事台夹具与独立验收；固定资料、模型/策略配置与版本，分别记录协议可靠性、任务验收、耗时和已知成本。

第一批任务至少包含：跨资料检索与引用、人物/世界资料更新、长章节草稿到正文批准、资料整理、审批重启、部分工具 unknown 证据、跨项目拒绝、长上下文原文引用、父子只读分析。

模型自称“已写好”不算成功。验收读取实际稿件、结构化状态、章节状态、Story Commit、operation/approval 与持久事件；副作用次数和消息条数均有独立断言。

默认使用显式注入的脚本化 Provider 与临时项目，不访问生产凭据。真实 Provider canary 继续遵守现有作者授权流程，不因批准本规划就自动运行；未运行的真实写作质量与平台/性能门明确登记。

## 12. 阶段和验收矩阵

| 阶段 | 主要产物 | 退出条件 |
| --- | --- | --- |
| G0 | 四方向验收、三项缺陷关闭、发行候选清单 | 前置证据逐项齐全，开始 HA00 |
| HA00 | 宿主基线与新旧契约差异 | 现状、失败 node、迁移对象和权威归属明确 |
| HA01 | 固定制品、安装/Docker/CI 切换 | 源码外运行，唯一包来源和模块身份一致 |
| HA02 | 运行/存储/授权/账本适配 | 新会话、审批、unknown、期限、取消和隔离通过 |
| HA03 | 上下文、产品事件与诊断 | 完整历史、当前请求占用、SSE/问题卡和公开边界通过 |
| HA04 | 旧记录迁移与回退演练 | 合成旧库、新实例恢复、重复迁移、备份删除通过 |
| HA05 | 持久输入、长任务与父子任务 | 不重复接纳/启动、不扩权、预算及恢复通过 |
| HA06 | 故事任务评测与最终交付 | 真实产物验收、无新增未解释退化、安装/浏览器门与文档齐全 |

关键验收项：

| 编号 | 必须证明 |
| --- | --- |
| AC01 | G0 四项全部完成与三缺陷关闭；不能提前切换 |
| AC02 | 固定版本/提交/制品哈希能对应到实际运行来源 |
| AC03 | 旧源码移出搜索路径后可安装启动；无第二模型循环 |
| AC04 | shim 的模块、消息类型和异常对象身份一致 |
| AC05 | project/session/run/attempt/task/input 与父子关系不串数据 |
| AC06 | delegated 模式不重复记 intent/approval/Story Commit |
| AC07 | 宿主原子准入与 ledger 查询/证据收敛端到端通过 |
| AC08 | 批次身份稳定；跨 turn 复用 tool_call_id 不碰撞 |
| AC09 | 配置漂移拒绝、恢复期限/取消、失败回执三个宿主回归通过 |
| AC10 | ask/auto/full、作者约束、章节审批和高风险审阅保持原契约 |
| AC11 | 上下文无双重裁剪、原文完整，圆环对应当前请求 |
| AC12 | 原始 attempt、SSE cursor、迟到事件和公开数据边界正确 |
| AC13 | 审批/问题卡可在重连及新进程后继续答复 |
| AC14 | 旧终态不复活、旧 unknown 不改 queued，坏格式明确阻塞 |
| AC15 | 迁移可重入、数据版本与执行切换一致，回退不误读新格式 |
| AC16 | 新表纳入项目删除、备份/恢复，凭据不进入项目包 |
| AC17 | Inbox 重复输入只消费一次；父子重复启动/取消/预算正确 |
| AC18 | 子任务输出不扩权，正典写入仍有具体授权与回执 |
| AC19 | 脚本化故事任务由独立验收器检查真实产物及执行次数 |
| AC20 | 源码外安装、Docker、前后端及真实旧数据副本演练有当次证据；未执行门如实列出 |

每项使用通过/部分/未开始并附证据，不能以测试总数或包内已通过替代宿主验收。

## 13. 开工后的验证与记录

按 AGENTS/RTK 的红测→最小实现→聚焦回归→影响门推进。已有测试入口可作为起点，未来若文件迁移，以 HA00 确认后的路径为准：

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_dual_execution_contract.py tests/agent_runtime/test_host_harness_ports.py tests/test_agent_core_boundaries.py tests/test_agent_durability.py tests/test_agent_event_recovery.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
```

补齐本轮新增测试、全量 Python 与实际安装/Docker 启动验收。真实 vault guard 的执行条件沿用仓库要求；不为跑门关闭作者服务或触碰作者数据。变异 battery 不与共享树阅读/测试并发运行，未执行不算通过。

每阶段更新 `docs/implementation/rebuild-progress.md` 和本专项进度，记录当次命令、环境、失败 node 与未验证项。建议新增专项 baseline/contracts/progress/acceptance/handoff 文档，必要时更新 `docs/DEVELOPMENT.md`。

最终交付提供：制品与锁定信息、宿主映射/迁移表、AC01–AC20 证据、回退演练、故事任务对照、实际性能/浏览器结果、真实 Provider 与平台覆盖边界。保留来源许可证，独立仓库与宿主各自文档不再同时声称不同源码权威。

## 14. 未来交给 DeepSeek 的提示

> 本任务为后置计划。先核对 `docs/superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md` 的 G0：独立 Harness 方向 1–4 已全部验收，PTR-R1/R2/R3 已关闭并具备可安装发行物。条件不足只记录缺口，不提前修改故事台依赖或执行迁移。条件齐备后，读取 StoryIDE 适用规范与活动计划，按 HA00–HA06 实施固定版本接入、宿主权威适配、旧会话迁移、上下文/事件诊断和持久父子任务。保护现有未提交改动、真实 vault、作者授权、project_id 隔离和唯一操作账本；不复制第二 Core，不自动调用真实 Provider，不把包内测试替代产品验收。以 AC01–AC20、源码外安装、真实进程恢复与故事产物验收收口，并记录实际结果与未验证边界。

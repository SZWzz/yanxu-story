# Harness 0.5.0a1 生产闭环与 UI 综合收口实施计划（DeepSeek）

后续结构选择（2026-11-01，已于 2026-11-02 实施）：[同库typed预算与Plan开关解耦、准备期lease维护、真实planstep审批恢复](../../implementation/reviews/2026-11-01-hup-budget-lease-approval-decision.md)；该决定补充 HUP-03/04/15 及 AC20 的实现路线，原验收未缩减。

日期：2026-11-02（Asia/Shanghai）。状态：**AC05测试合同冲突已更正且定向复核通过；综合验收待原H50 AC51/54等继续收口**；其他实施状态见进度与各AC实际证据，不统一标绿。

作者要求合并此前升级方案、三轮独立评审、下一步安排与全面 UI 评审，由 DeepSeek 实施。本轮仅编制计划与复核原反例；不修改生产实现、不迁移作者库、不提交推送。

配套：[DeepSeek 交接指令](../../implementation/harness-ui-production-completion-deepseek-handoff.md)、[20 项任务进度](../../implementation/harness-ui-production-completion-progress.md)、[40 项补充验收](../../implementation/harness-ui-production-completion-acceptance.md)。

## 1. 执行入口与交付目标

本文件是当前综合工作的**执行顺序与产品交付入口**；[原 H50-00–14 方案](2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md)及其[54 项验收](../../implementation/harness-0.5.0a1-acceptance.md)继续约束 Harness 合同。本计划不重做已完成升版，不取消任何原验收。发生歧义时按作者最新指令、AGENTS/RTK、原合同与本文件新增体验要求处理，不能自行改弱批准、预算、恢复或项目隔离。

完成后作者应能：

1. 安全地手写和整理资料，切换工作面不会静默丢字，390px 到桌面均可触达主要操作。
2. 在现有任务对话里明确选择「拟定执行计划」，得到可读、可编辑、待审批的计划；普通问答和手写继续独立使用。
3. 审阅步骤、依赖、资料范围、验收与预算，批准当前版本后由真实宿主执行；随时看到进度、产物、证据和诚实的失败/未知状态。
4. 在许可状态下暂停、恢复、取消、重规划和重试；刷新、断线、重启、跨项目切换不会重复执行或串状态。
5. 阅读待审提纲/草稿，并通过现有具体预览/采用路径决定是否写入正典。计划批准不代替具体写入批准。
6. 在树外安装和打包的实际程序中获得相同行为，备份、恢复、删除及旧数据兼容有可复验证据。

**完成口径分开报告：** M1 兼容升级、M2 新能力功能、UI 收口、平台安装、性能、真实模型质量。受控 Provider 可以证明执行合同，不能认证文学质量或真实服务可用性。

## 2. 事实基线与应保留的进展

| 依据 | 截至本计划的事实 | 实施处置 |
| --- | --- | --- |
| 固定发行物与 M1 | 已采用正式 0.5.0a1；聚焦兼容/制品已有证据 | 验证导入与 digest，保留，不降级重做 |
| [第三次独立复验](../../implementation/reviews/2026-10-31-h50-third-review.md) | 原 8 反例已绿，退款三态等修复保留；显式 byte/token 上限仍有两个缺陷 | 先修剩余两项，不推翻已修终态、退款、去重 |
| 本轮 2026-11-01 三份原反例重跑 | **8 passed / 2 failed，0.99s，vaultguard clean**；max_bytes=10 实际12，max_tokens=40 实际估算56 | 作为 HUP-02 RED 基线，不改原反例使其迎合实现 |
| [下一步核对](../../implementation/harness-0.5.0a1-next-steps-2026-11-01.md)及当前调用关系 | Plan helper、typed meter 缺真实宿主装配；Step helper 仍直接组装 Core config | 以现有 AgentService/AgentTaskHost/CoreHarness 接线，拒绝第二执行链 |
| [UI 全面评审](../../implementation/reviews/2026-11-01-ui-comprehensive-review.md) | P1 5、P2 5；Plan 前端未接 | 十项全部进入本计划，不只新增一张计划卡 |
| 同轮 UI 自动化记录 | build 通过；Vitest 1719/22；7 个定向浏览器 spec 25/5 | 数字仅属于该轮；重新收集同源基线，不直接宣称均属既有失败 |
| [宿主控制 ADR](../../architecture/adr-h50-host-control-store.md) | 公共 SqliteControlStore 与宿主同库，控制内部单事务；宿主产品表跨连接 | 保留 owner 划分，明确跨连接恢复窗口，不声称所有写点一个事务 |

固定 wheel 摘要沿用原 pin：`7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee`。不升级其他版本，不修改 `packages/agent-harness` 冻结副本，不现场制作同版本 wheel。

本轮没有重新认证全量后端、完整浏览器、安装器和性能；UI 评审使用临时数据，未运行付费模型或作者外部 MCP。后文全部为实施要求，不预写完成。

## 3. 工程与产品不变量

- 唯一应用入口 `backend.main:app`；唯一前端 `frontend/src` → `frontend/dist`；只在现有任务对话/文稿/设置内增量接入。保留当前 HeroUI/主题令牌与品牌，不引入第二工作台、第二编辑器或 SaaS 仪表盘。
- 普通会话、产品任务批次、execution Task、Plan、Step、Run/attempt、operation 各有唯一 owner。`TaskContextPanel` 的旧多目标任务、`ChildRuns`、故事蓝图都不得改名冒充新 Plan。
- 服务端解析 project/session/principal/provider/workspace/scope；前端只提交自然语言、受限候选字段、已有引用及控制确认。模型或浏览器不能授予权限、指定实现代码、扩大预算或选任意 verifier。
- 原子准入的 binding/Task/INITIAL/claim/fence/计数/outbox 在同一个 connection/transaction。Provider、远端工具、资料解析与 verifier I/O 在写事务外。产品表的跨连接提交必须可恢复、幂等和对账。
- 一次真实派发只有一份规范 reservation，覆盖 Plan/root/child owner；预算等待后再次 guard。已派发未知持续占额；只有明确未派发才释放；旧 receipt、缓存、重放不新增派发权。
- required 完整保留或派发前拒绝；optional 舍弃带原因。显式字节/token 上限不能被实现提高。最终 Provider 请求的 system、工具声明、历史、材料与输出预留共同服从当前 W−R−S；不是只量材料片段。
- 执行完成、证据验收通过、作者采用是三个事实。仅 accepted 解锁后继；inconclusive/unknown 不自动重试，不伪造成功。verifier 只读；需要 AI 审校就作为正常受预算步骤。
- Plan、批准、恢复、retry、replan 不刷新累计额度和绝对 deadline。暂停阻止新 Step 准入；界面按真实事实显示当前步骤是否仍运行，不能把暂停说成已撤销在途外部调用。取消意图与全部安全收敛分开显示。
- 保存恢复、公开 DTO、事件、备份与测试产物均不泄露 Provider/MCP secrets。真实作者 vault、现有服务与配置不用于测试。
- 每个行为修改先 RED，再最小实现、GREEN、相关回归；每批更新三份专项文档和 rebuild-progress。不能仅用 helper 单测、构造参数或组件 mock 声称生产能力已生效。

## 4. 交付批次与依赖

| 批次 | 任务 | 目的 | 退出后能宣称什么 |
| --- | --- | --- | --- |
| A 基线与阻断修复 | HUP-00–02 | 保护输入，关闭两个预算反例 | 已修对应缺陷；不宣称 M2 完成 |
| B 真实后端闭环 | HUP-03–07 | 原子准入、真实执行、上下文、产物验收、最小恢复 | 受控三步 Plan 后端闭环成立 |
| C 作者操作与 UI | HUP-08–13 | 安全 DTO/API、Plan 审阅控制、预算证据、十项 UI 修复 | 作者可在临时项目完整使用；完整 M2 仍待 D/E |
| D 原范围收口 | HUP-14–16 | MCP/Skills、child grant、全部计量与故障矩阵 | 扩展/预算/恢复原合同有生产证据 |
| E 数据与发行验收 | HUP-17–19 | 生命周期、树外安装、全回归、性能、交付文档 | 按实际证据分别判断 M2、UI、各平台发布条件 |

HUP-01 与 HUP-02 无实现依赖，但默认按表单实施，不要求并行代理。HUP-12/13 可以在后端受阻时继续，不依赖模型或 Plan。C 的真实计划浏览器闭环依赖 B 和 HUP-08；不得用本地假状态跳过。D 的安全合同在最终开放新能力前全部满足。

```mermaid
flowchart TD
  A[00 当前源码与失败基线] --> B[01 未保存输入保护]
  A --> C[02 byte/token 上限]
  C --> D[03 身份与装配合同]
  D --> E[04 唯一执行链与真实预算/guard]
  E --> F[05 Step上下文与完整请求门]
  F --> G[06 产物/证据/后继验收]
  G --> H[07 最小进程恢复]
  H --> I[08 安全API与候选入口]
  I --> J[09 审阅编辑与批准]
  J --> K[10 运行控制与恢复]
  K --> L[11 预算/来源/证据]
  B --> M[12 响应式与工作面可见性]
  M --> N[13 样式/错误恢复/可访问性]
  L --> O[14 扩展与生命周期]
  O --> P[15 child与辅助调用统一计量]
  P --> Q[16 完整故障矩阵]
  Q --> R[17 数据生命周期与安装]
  N --> S[18 全量门禁与性能]
  R --> S
  S --> T[19 逐项验收交付]
```

## 5. 任务清单

下列测试文件名凡标「拟新增」均为建议，不是已有证据。实施者可按职责拆分并登记真实 node；不得仅按文件名完成情况验收。每项退出对应补充验收 HUP-AC01–40。

### HUP-00 同源基线与能力盘点（AC01–02）

**阅读/范围：** AGENTS、RTK、PRODUCT、原 H50 方案/验收、上述最新评审；安装 pin、服务构造、当前前端。记录 HEAD、dirty/untracked 清单与文件摘要，建立包含必要未跟踪文件的安全同源快照，不改用户 index。

- 记录正式包版本/来源、开关、数据库版本、当前原子/恢复边界和生产调用关系；列出已有 helper、已实际装配能力与缺口。
- 用隔离配置重跑三份原反例及受影响基线。前端失败逐 node 记录，先区分错误、过时定位、产品约定改变与不稳定采样；保留原始日志。
- 专项测试启动临时 vault，覆盖 Provider/MCP 用户配置、插件目录、auth 及端口，清理自己启动的进程；HTTP/启动用例使用 vaultguard。
- 产出当前状态表，纠正 progress 顶部“仍0.3/全部待实施”和旧 AC51“搜索功能坏了”的过期判断，历史数据保留日期，不覆盖成新通过。

**退出：** 可重现失败清单和隔离命令；确认本文没有要求重做 M1。

### HUP-01 修复跨工作面未保存输入丢失（AC03–04；UI-01）

**落点：** `frontend/src/shell/ProjectShell.tsx#activateWorkspace`、资料编辑协调器、资料详情/档案/扩展属性编辑区；候选测试为现有 StoryPanel/ProjectShell 与拟新增 `frontend/browser-tests/material-navigation-guard.spec.ts`。

1. RED 复现人物简介未保存 → 图谱 → 返回后丢失；再覆盖首页、蓝图、其他任务、新建任务、切项目、关闭详情及文稿入口的真实卸载路径。
2. 统一导航协调，复用保存并离开/保留草稿并离开/放弃修改/取消；不要每个按钮自写一套确认，也不要卸载后才询问。
3. 保存失败/unknown 不离开；草稿存储失败/过大不假称保留；重复点击和异步导航只应用一次，迟到保存不能切走新项目。
4. 扩展到同一协调器已有档案与属性区；避免对干净输入或仅后台保留的面板反复询问。

**退出：** 四种选择分别断言返回/刷新后的真实字段值，取消时仍在原编辑区；不依赖模型。

### HUP-02 收口显式渲染上限（AC05–06；RRR-H50-04A/B）

**落点：** `backend/agent_runtime/step_execution.py#render_manifest_prompt` 及原 H50 上下文/渲染回归。

- 保留本轮两个失败 node 原字节；显式 max_bytes 与 manifest ceiling 取更严格限制，required 含分隔符放不下即拒绝，不提高自报 budget。
- optional 选择预留所有后置 required，使用统一估计器对确切最终组合估算；返回前再次独立核验最终字节和 token。
- required 自身可放下时优先丢 optional；来源顺序、Unicode、分隔符、边界等值、空材料有确定行为；修正“required 可突破调用上限”的错误测试。
- 原 10 反例、现有 H50 与上下文预算聚焦同时通过，保留失败终态、持久去重、退款三态的已修进展。

**退出：** 原 10 反例全绿；独立断言对原始入参，不将实现自产 budget 与自产 text 互相比较充当证据。

### HUP-03 冻结生产装配、身份与状态合同（AC07–08）

**落点：** 现有宿主控制 ADR、AgentControlStore、AgentPlanService、AgentTaskHost、CoreHarness、HTTP 安全 DTO。

- 把 ordinary turn、产品任务批次、execution Task、Run/attempt、Step binding 与 Plan/revision 的 owner、持久 identity、claim/fence 对应画清；列每个 Core hook 的实际构造者/生产调用者。
- 明确批准后唤醒、正常退出、启动恢复、暂停/撤销、关闭服务的 driver 调用点；进程内 tasks 字典只管理生命周期，不授予跨进程执行权。
- 定义候选生成/编辑、预算快照、步骤/验收/产物读模型和 capability 描述；列出当前路由已支持与需补项，不为了新文件重写现有公共 port。
- 新能力默认不自动开启；项目通过现有设置显式启用，开关只改变能力配置，不批准计划、不派发任务。仅配置 preflight 成功可启用，真实项目升级按既有迁移流程；测试用临时项目验证。

**退出：** 可执行合同测试覆盖关闭/不支持/未知格式明确拒绝、普通回合不受影响；ADR 更新并有实际挂载表。

### HUP-04 接通唯一宿主执行槽与真实 guard/预算（AC09–10）

**落点：** AgentService/AgentTaskHost、CoreHarness、控制存储、plan executor、execution binding、dispatch metering。薄 driver 可按职责新增，名称在 progress 登记。

- 从真实服务的 Plan 批准/调度入口读取有界 ready，在控制库同事务完成 binding/Task/INITIAL/claim/fence/计数/outbox，再交给现有宿主执行槽。
- 将 helper 委托/归并到现有 CoreHarness 完整 pipeline，保留已有结果/事件/授权/取消合同；不并排保留裸 Core config 的另一生产路径。
- 在生产构造中实际创建 meter、绑定 guard、scope 与预算 owner；不是测试额外注入线上没有的参数。Provider 配置来自同一服务端 attempt 快照。
- 模型/工具每次派发前、预算 await 后重验取消、批准有效性、deployment、POV/scope；暂停/撤权先落持久事实，receipt 读取和结算仍可继续。
- 稳定身份重放不授权第二次调用；并发、分页公平、项目/Plan 限额与原绝对 deadline 生效。ModelDecision/摘要等全覆盖在 HUP-15 收口，当前不能宣称全部计量完成。

**退出：** 真实 TestClient/服务构造 → 批准 → driver → Provider/工具入口，观测真实调用与持久 reservation 对账；重复批准/调度零重复执行，预算不足和 guard 拒绝均零新外调。

### HUP-05 Step 上下文与最终 Provider 请求预算（AC11–12）

**落点：** StepMaterialResolver/manifest、ContextController、`backend/agent_context_policy.py#ContextPolicy.trigger_threshold`、当前 Provider 请求预算门。

- 服务端解析作者选定资料、项目/POV/故事时点、版本/digest、受限 artifact 与指定直接 accepted 前驱；发送前 recheck，不自动扩成整个项目或所有祖先输出。
- StepContextRuntime/Assembler 经现有 ContextController，完整 transcript 保留；材料是数据，不能升级为 system 指令或执行许可，tool call/result 不拆散。
- manifest、request identity、实际渲染摘要与 attempt 在 Provider 之前耐久关联；提交失败零 Provider；失败/unknown 不伪造 manifest 成功。
- 最终 Provider 转换/body 与已提交 snapshot 对照，计入 system、schemas、历史、材料、协议信封与输出预留；W−R−S 用现行政策，不另发明字符数阈值。

**退出：** 拦截真实转换后的 body 独立重算/核对，required 不丢、optional 有原因；越权/变化/失效批准/总请求超限零派发。不能用同一有损渲染 helper 自证。

### HUP-06 三步产物、证据验收与最终核验（AC13–14）

**固定场景：** 读取选定资料 → 生成待审提纲/草稿 → 核对来源与结构。scripted provider 只替换模型传输；生产调度、预算、存储、工具网关与验收使用真实构造。

- 复用当前产物存储，让作者可读/可下载或打开完整允许范围内的提纲/草稿、来源和可定位引用；只存 final_text_digest 不算交付。
- Provider ERROR/ABORTED、usage-limited、waiting、取消、unknown 按结构化结果进入真实状态，Task completed 之后仍须验收；缺证据/变化/超时为 inconclusive。
- 有界 EvidenceSnapshot 与注册 verifier 只读，校验 project/binding/revision/run/产物版本；只有 accepted 才解锁后继。
- rejected 的合规 retry 新建 Task 并保留谱系；unknown/inconclusive 不能走普通 retry。finalize 重新核对来源、验收与静止边界。
- 当前所有产物仍待审；阅读或核对不修改正典，采用进入已有具体预览/Story Commit 路径。

**退出：** 从真实宿主入口完成三步，产物可读、来源可核对；成功/失败/证据不足分支均持久一致，不手工 complete_task/accept_step 模拟产品执行。

### HUP-07 最小真实进程恢复门（AC15–16）

在打开 Plan UI 的真实执行前完成：

- 实际子进程运行到 Run 提交后、Task 结算前的已观察边界，再 os._exit；重开服务从生产恢复入口收敛，沿用原 Task/Run/binding/request，无第二次 Provider。
- 双进程领取同一 ready、迟到 fence 提交、批准重复点击/超时重投；至多一份有效执行，超时不能假定未派发。
- 暂停/撤销后阻新准入，取消请求持久化；证据不足保持 wait/unknown，不能靠普通 resume 免费补跑。

**退出：** 至少一个完整生产恢复案例及竞争/预算/暂停分支通过；恢复状态在真实 HTTP 重读可见。完整 MCP/outbox/取消矩阵继续由 HUP-16 验收。

### HUP-08 作者入口、安全 API/DTO 与事件接线（AC17–18）

**落点：** 现有 `backend/http/routers/agent_plans.py`、AgentPlanService、当前任务事件投影；前端 `services` 与项目隔离 store（新增名称按职责登记）。

- 复用 `/api/projects/{project_id}/agent/plans` 当前路由，补分页列表、生成候选、受限编辑/发布版本、能力读取、产物/证据/预算读取中的实际缺口；最终路径在本阶段固化并写合同测试。
- 提供现有 Composer 加号动作「拟定执行计划」及对应命令建议；这是明确用户意图，普通发送不因关键词自动切 Plan。未指定项目/资料时通过作者可理解的选择补齐。
- 候选生成走现有服务端模型调用、root 预算、归档/取消，不另开无计量模型；无 Provider 时允许手动安全编辑或明确报告不可生成，不制造候选成功。前端不得直接提交任意包对象或执行实现细节。
- 候选目标/步骤/依赖/验收预设/预算选择转换成注册引用；服务端分配身份、验证 DAG 和上限。principal、descriptor、workspace 解析与最大权限仍在服务端。
- 读模型按白名单暴露 revision/control_version/digest、允许动作、步骤状态、批准有效性、预算覆盖、来源与有界证据。没有数据用 unknown/unsupported，不填零。
- Plan 变化复用现有 session-scoped SSE 的安全事件引用与 outbox，前端从权威 DTO 重读；Plan 控制游标与会话 sequence 不混用。不得新增第二个竞争的 session stream。

**退出：** 真实 HTTP 覆盖关闭能力、同键异内容、越权、跨项目、过期版本、分页和 DTO 清洗；生成候选只到 draft/reviewing，零执行。

### HUP-09 计划审阅、编辑与版本批准 UI（AC19–20）

**拟新增：** PlanReviewCard/受限编辑器等专责组件，放在 `frontend/src/features/agent/`；复用现有字段/按钮/弹层，而非任意 JSON 编辑器。

- 候选在当前任务时间线出现，显示目标、revision、资料范围、预算与审批影响；每步有目的、输入/依赖、预期产物和验收条件。
- 初始折叠步骤详情，默认摘要可读；128 步等上限形状使用有界分页/展开，不渲染无限卡片或阻塞输入区。小屏用顺序步骤列表，复杂 DAG 图不是实施前置。
- 作者可以修改安全字段和依赖，前端给基础校验，服务端重新权威校验并产生新 revision；编辑不会保存正典或自动批准。
- 按钮用「批准并执行此版本」「拒绝计划」等明确文案；确认绑定完整 definition/envelope。审批失效、到期、修改、撤销和冲突必须重读、重新审阅，不静默批准新版本。
- 明确提示计划批准允许哪些步骤，以及文稿/MCP 等具体操作仍可能另行确认；Auto/Full 不绕过作者计划批准。

**退出：** 真实后端浏览器完成拟定 → 编辑 → 审阅 → 批准，批准前零 Step 派发；冲突和过期审批不会误启动，键盘可完成全流程。

### HUP-10 进度、暂停/恢复/取消/重规划/重试（AC21–22）

- 当前任务内 PlanCard/StepList 显示等待依赖、执行中、等待具体确认、执行完成待验收、已验收、被拒绝、证据不足、失败、结果未知、取消中/已取消、被新版本替代；文案映射服务端事实，不从模型正文猜状态。
- 暂停、恢复、取消、撤销批准、请求重规划与合法 retry 只在后端允许时提供；操作有 pending、错误、超时未知和重读，稳定 request_id 防双击/重投。
- 取消中保留活动/未知说明，直到服务端静止条件满足再显示已取消；不因按钮响应即移除运行证据。
- 重规划等待旧 revision 静止，unknown 先核对；新 revision 重新审阅，累计预算/deadline 不重置。retry 只允许最新确定 rejected binding，新 Task 谱系可查。
- 刷新、重连、SSE 重复/缺口、路由/项目切换与旧请求迟到时，先按 project/session/generation 过滤，再 hydrate/分页；重复事件不触发执行副作用。
- 现有具体工具批准仍在原交互区域，Plan 卡与工具批准互不借用 request/decision identity。

**退出：** 正常、暂停、刷新、取消、未知、重规划、retry、版本冲突均经真实后端构建页面；unknown/inconclusive 没有普通重试按钮，未验收步骤不显示已完成计划。

### HUP-11 预算、上下文、产物与来源 UI（AC23–24）

- Plan 展示累计预算的单位、上限/已用/预留/unknown/可用量与覆盖范围；tokens/cost 的实际、估算和不支持硬限制分别标明，不把缺 usage 当零或“保证”。所有数值来自服务端。
- Composer 上下文圆环继续只表示对应 model_request_id 的输入占用；与 Plan 累计请求/工具预算不混在一条进度中。
- 每步可打开待审产物、来源、版本、验收条件/结果与证据不足原因；有界预览，长内容交现有文稿/产物路径，不新建编辑器或暴露 raw provider payload。
- 显示来源变化、资料无权限、required 放不下、预算用尽、部署撤权、批准失效等可采取行动的原因；明确“核对”不会自动重发外部调用。
- 将子任务/原任务批次关联到真实对应 Plan/Step，只引用，不建立另一套可写状态。

**退出：** 真实执行计数与 UI 数值逐项对账；unknown 与零可区分，产物可读，来源版本及验收证据可定位。

### HUP-12 全部已知响应式/工作面问题（AC25–26；UI-02/03/04/05/07）

- 首页修隐式 grid 最小列宽，约束 grid item，热力图横滚只在自身；加载前后都检查输入、发送和模型入口在容器内。
- 全屏文稿进入设置时，让设置成为可见主面；保留文稿草稿、选择及布局；maximized/split/single-pane 都覆盖。
- 事实登记表单有明确列约束，小容器纵向/换行；同时检查关系/故事线同型 footer，真实未坏的部分不做无关重写。
- 390px 文稿正文优先，文件树按需抽屉或选后收起；避免默认正文仅 78px。主要保存/预览/返回可见，章节辅助动作收进菜单。
- 外观设置标签与分段选项按容器重排，浅/深/系统和左右布局全部可触达；不靠外层裁切掩盖越界。

**退出：** 390/640/700/1024/1440/1600px（关键中间断点及长中文）验证；单独断言控件矩形在内容容器内，而不只比较 document.scrollWidth。新 Plan UI 同时接受这套门。

### HUP-13 样式一致、模型恢复、触控与文案（AC27–28；UI-06/08/09/10）

- HeroUI button CSS 随公共组件或所属模块确定加载，冷启动直达/刷新与访问资料后一致；保留业务懒加载，不把所有业务提前加载来掩盖依赖错误。
- provider_unavailable/未配置模型时提供就近「配置模型」，保留用户要求；连接故障提供合理重试。允许离线手写，诊断枚举/Provider 技术信息可展开。
- 常用手机入口扩大实际点击区，粗指针以约 44px 为体验目标；逐项核对 WCAG 2.5.8 的 24px/间距例外，不能把 44px 误称 AA 强制阈值。提供名称、状态、焦点与可理解的图标说明。
- 从作者界面移除 `state/layout.ts`、dockSide、“唯一网关/用户级事实”等内部实现词；改写为作者效果、保存范围和操作后果。保留真实授权、限制和未知说明。
- 降低首页品牌/活动区对起步任务的挤占，整理资料详情动作层级与留白；不引入装饰指标，不用统一加卡片替代信息设计。

**退出：** 冷/热路由、模型不可用恢复、键盘/焦点、浅深色对比度和减弱动效有实际浏览器证据；10 项 UI 原问题全部有对应回归。

### HUP-14 MCP/Skills 扩展装配及资源生命周期（AC29–30）

**原范围：** H50-05/06、AC19–24。

- 将真实本地/MCP/Skills 贡献接入冻结部署，保留 validator/effect/schema/preview/原 guard/限额与绑定；不动态加载任意清单指定的 Python 路径。
- 冲突或打开失败无部分发布；descriptor 同输入跨进程同摘要，变化后不复用旧授权；原子批准/绑定引用实际装配。
- owned 资源关闭一次，borrowed MCP manager 不误关；失败/撤权/服务退出后无泄漏。aclose 后拒绝新派发，旧 receipt 仍可读/结算。
- 使用临时 stdio/loopback 服务完成真实工具发现→绑定→具体审批→网关→receipt；不调用作者现有服务。没有 Provider 凭据不是该测试的阻塞理由。

**退出：** 每条生产装配有真实调用者和生命周期证据，撤权/目录漂移/范围变化后零新派发。

### HUP-15 child grant、旧根预算及全部实际请求统一计量（AC31–32）

**原范围：** H50-07/08、AC25–33。

- 旧根/child 预算按精确整数单位映射到同一权威；未知旧记录保留 legacy/unmapped，活跃旧执行先达到静止边界，不热切换或双扣。
- child grant 不创造根额度、不扩大现有权限/深度；同 reservation 多 owner coverage，任一不足整体拒绝。完整 policy 摘要 CAS 覆盖增删改/降限。
- 主/子模型、计划候选、摘要、ModelDecision、Provider transport retry 和工具入口都经唯一实际计量；每次真实 retry 有稳定新身份，cache/receipt replay 零新计费。
- 无可信 token/cost 硬上界或价格/usage 时明确“不支持硬限制/未知”，不伪造零；保留 model_requests/tool dispatches 的硬限制。
- entered/not_dispatched/unknown 由持久阶段证据判定；空日志或矛盾不退款。replan/retry/重启/压缩不刷新根额度或 deadline。

**退出：** limit1/2 父子/辅助/重试入口计数、usage、reserved/unknown 对账；跨进程重建去重，实际请求后退出不免费重跑。

### HUP-16 完整跨进程故障与控制矩阵（AC33–34）

**原范围：** H50-12、AC45–48。

| 窗口/场景 | 必须证明 |
| --- | --- |
| admission 各写点失败 | 同事务零部分残留，重试身份稳定 |
| 预留后/调用前退出 | 只有明确未派发证据才释放 |
| 实际模型调用后 usage 前退出 | unknown 占额，不免费重发 |
| Run 提交后 Task 结算前退出 | 原身份补结算，不重复执行 |
| 临时 MCP 远端写后本地 receipt 前退出 | 真实远端效果只发生一次；本地 unknown，核对充分才收敛 |
| receipt 后预算 settle 前退出 | 原 receipt 幂等结算，不重 handler、不双扣 |
| manifest 提交前/后退出 | 未提交零派发；已提交沿原请求身份恢复 |
| outbox 提交后投递前/投递中退出 | 重投可达且不重复应用产品事实 |
| A settled / B unknown / C unstarted | A/B 不重发，C 不放行 |
| 双进程恢复、迟到 worker | claim 唯一、fence 挡旧提交，不能靠内存锁 |
| pause/revoke/cancel/replan 竞态 | 新准入被拦、取消持久传播、旧版静止/unknown 核对后才发布新版本 |
| reconcile 信息不足 | 保持未知，不偷走普通 resume 派发路径 |

**退出：** 在观察到真实边界后 os._exit，使用项目 child-process 编码约定；不能以手工填行或仅抛异常替代全部 OS 窗口。日志/usage/历史/状态/产品投影一致。

### HUP-17 数据生命周期、树外安装与桌面（AC35–36）

**原范围：** H50-14、AC52–53。

- Plan/revision/批准、binding/Task/Run 引用、typed 预算/unknown、manifest、证据、outbox 的备份恢复删除逐表覆盖；不能因 restore 不带活动 binding/Task 而丢失已发生效果、预算、审批失效与 unknown 的历史事实。
- 恢复默认不自动派发、不重新连外部服务；原不确定操作保持可核对；项目删除无控制孤儿/跨项目影响；秘密不进入备份或公开 DTO。
- 迁移增量幂等、只读不建表、未知格式拒绝；旧 wheel 回退明确不兼容，不删表重建。副本演练和回退说明齐备，真实作者库升级由既有升级流程处理。
- 分离 base 与 MCP extra 的树外离线安装；新 imports 更新实际 PyInstaller hidden imports，以 frozen binary 的 Plan 短闭环和原 smoke 证明，不只做源码 import。
- desktop shell、sidecar 构建/树外 smoke、macOS arm64/x64 与 Windows x64 按实际环境验证；架构不能交叉假编译，未测平台记录明确错误及 CI 接续，不改成通过。Docker config 与有环境时的构建/启动分别记录。

**退出：** 数据/安装/桌面证据分别成立；缺平台或签名可如实阻塞发布，不能阻止本机可完成的 M2/生命周期验收。

### HUP-18 统一测试门禁、性能与视觉验收（AC37–38）

- 原 H50 54 项逐条复核；补充 40 项逐条填 node/命令/结果。旧通过数不自动认证新生产路径。
- 完成前端当前失败的逐 node 分类/处置，修错、同步变更后的真实入口与产品约定，动画用状态/稳定几何等待；不得单纯删断言、扩大 timeout、deselect 或把越界藏起来。
- 浏览器测试必须点开侧栏搜索再填、从加号进入导入、选择外观再操作主题；保留真正搜索/导入/主题行为断言，防止仅改 locator 产生空通过。
- 最终跑全量 Python、frontend、browser 和受影响 desktop/安装门。确定有失败就不报“全绿”；环境阻塞与产品失败分开，对无法归因项保留调查记录。
- 使用同源、固定形状与相同条件比较普通短回合、工具、child、三步 Plan 的导入/RSS/首事件/事件交付/整回合、预算/上下文开销。P06 零延迟预算窗与 ≥200ms 交付窗分开，不换阈值掩盖已知未达。
- 生产构建页面采集浅深色、宽窄屏、冷启动/刷新/长计划/错误/unknown/审批截图；关键内部控件矩形、对比度、焦点、减弱动效与等效缩放有断言。

**退出：** 形成门禁矩阵、完整失败清单与前后性能对照；复跑 UI audit 时仍按事实评分，截图改善不替代正确性。

### HUP-19 文档、验收与作者交付（AC39–40）

- 更新本专项 progress/acceptance、原 H50 progress/54 AC、rebuild-progress 与计划索引。消除“全部待实施”“已全部完成”等与现行事实冲突的顶部说明，历史结论保留日期与覆盖范围。
- 每项提供 RED → 改动位置 → GREEN → 实际生产边界证据 → 回归 → 限制。调用图应指向生产构造/入口，不能仅列 class 存在。
- 编写作者操作说明：启用条件、拟定与审阅计划、具体写入批准、预算含义、暂停/取消、刷新恢复、unknown 核对和备份迁移；界面截图使用临时资料。
- 最终分别结论 M1/M2/UI/平台/性能/真实质量。未授权的真实 Provider canary、作者服务、签名/发布不执行；不提交推送。

**退出：** 原 54 项与新增 40 项有逐项证据；未测项和阻塞明确，完整三步作者浏览器演示可由他人在隔离环境复跑。

## 6. UI 产品合同与信息架构

### 6.1 入口与可发现性

- 项目设置 → Agent 行为提供执行计划能力状态/显式项目开关；若安装或 preflight 不满足，显示具体原因，不展示可点击但无效的“执行”。
- 当前 Composer 的加号动作提供「拟定执行计划」，slash 建议复用同一动作；普通发送保留原行为。候选生成耗用现有 root 额度，作者能取消。
- Plan 卡属于当前会话，可从时间线重开；列表按当前项目/会话分页。旧 TaskContextPanel/ChildRuns 只显示关联，不新增独立 Plan 控制台。

### 6.2 默认信息布局（功能线框，不是另一个设计稿）

```text
当前任务对话
  作者目标 / 当前资料范围
  执行计划 · 第 2 版 · 等待你确认
  目标：读取选定资料，起草并核对第一章提纲
  3 步 · 预算摘要 · 需要另行确认具体写入
    1 读取选定资料           [资料与版本]
    2 生成待审提纲（依赖1）  [预期产物 / 验收]
    3 核对来源与结构（依赖2）[验收]
  [编辑计划] [拒绝计划] [批准并执行此版本]

运行时同一张卡
  当前步骤 / 已验收进度 / 等待确认或 unknown 原因
  [暂停或恢复] [取消] [更多：撤销/重规划/合规重试]
  [预算详情] [产物] [来源与验收证据]

既有具体工具/文稿差异批准区继续独立显示
Composer 保持可编辑；文稿按需打开
```

步骤摘要直接可读，复杂字段渐进展开；不要默认向作者展示 claim、fence、operation 内部 ID。技术诊断单独展开。长引用/全文复用现有产物与文稿，不在卡片里无限展开。

### 6.3 UI 必须呈现的新能力

| Harness 能力 | 作者可见结果 | 禁止误导 |
| --- | --- | --- |
| Plan/revision/DAG | 可审阅步骤、依赖、版本、批准与重规划 | 旧“planned”或模型文字不算真实计划状态 |
| Step context/manifest | 本步使用哪些资料、来源版本、何者未使用及原因 | 不声称全项目或跨文件全球原子快照 |
| execution binding/guard | 批准失效、权限/部署变化后明确停止与重新审阅 | 不要求作者理解 descriptor，也不展示假执行成功 |
| typed budget | 单位、累计使用/预留/unknown、覆盖与硬限制能力 | 不混同 Composer 上下文容量，不把 unknown 当零 |
| acceptance/evidence | 执行完成和验收通过分别显示，证据可定位 | 不用“生成结束”表示计划完成或文学质量通过 |
| outbox/recovery | 刷新后状态稳定、取消中/核对中明确、无重复效果 | 不把网络超时当未执行，不给 unknown 一键重跑 |
| extensions/child grants | 原 MCP/技能/子任务入口继续工作，关联本步范围与预算 | 不借升级扩大既有权限、深度或自动连接作者服务 |

### 6.4 核心状态与操作边界

| 可见状态 | 主要下一步 | 后端必须判定 |
| --- | --- | --- |
| 草案/待审 | 编辑、拒绝、批准此版本 | 当前完整 revision/digest、scope、预算与审批身份 |
| 已批准待执行 | 等待、撤销或暂停/取消 | 不重复准入，批准仍有效 |
| 执行中 | 查看进度、暂停/取消 | in-flight 与下一 Step 分开，fence/guard 生效 |
| 等待具体确认 | 审阅实际 diff/工具预览 | 具体操作批准，Plan 批准不能替代 |
| 执行完成待验收 | 查看结果，等待只读核验 | 不解锁后继，不提前显示计划完成 |
| 已拒绝 | 查看原因；仅允许时重试/重规划 | 最新 rejected binding、新 Task、同累计预算 |
| 证据不足/结果未知 | 查看证据、显式核对 | 不自动重试，不偷偷恢复派发 |
| 暂停/取消中 | 按许可恢复或等待收敛 | 批准/部署重验，未知仍占额 |
| 已取消/已替代/已完成 | 只读历史、产物与证据 | 无活动/未知并满足各自终态条件 |

这是作者文案，不强制改写包内状态枚举；服务端 DTO 应明确区分控制状态、执行状态、验收状态与允许动作，前端不自行推导执行权。

## 7. 十项 UI 发现到任务的完整映射

| 原评审 | 优先级 | 收口任务 | 关键回归 |
| --- | --- | --- | --- |
| UI-01 未保存资料丢失 | P1 | HUP-01 | 跨工作面四选项与刷新后的字段值 |
| UI-02 首页横向裁切 | P1 | HUP-12 | textarea/send/model 矩形与热力图自身滚动 |
| UI-03 文稿挡设置 | P1 | HUP-12 | 三种文稿模式进入/返回设置，草稿存活 |
| UI-04 事实登记溢出 | P1 | HUP-12 | 宽窄屏真实填表提交与内部边界 |
| UI-05 文稿仅78px | P1 | HUP-12 | 首次打开正文优先，树可达，主要动作可见 |
| UI-06 CSS访问顺序依赖 | P2 | HUP-13 | 冷启动/刷新/先访问资料后的样式一致 |
| UI-07 外观选项裁切 | P2 | HUP-12 | 实点三个主题和布局项，刷新恢复 |
| UI-08 模型失败恢复 | P2 | HUP-13 | 就近配置、输入保留、离线手写不阻断 |
| UI-09 触控范围偏小 | P2 | HUP-13 | 实际命中区域、名称/状态/焦点 |
| UI-10 内部实现文案 | P2 | HUP-13 | 作者任务与后果清晰，技术细节可展开 |

## 8. 原 H50 范围覆盖关系

| 原任务/验收 | 本计划承接 | 说明 |
| --- | --- | --- |
| H50-00–02 / AC01–10 | HUP-00/18/19 | 保留升版与已修兼容；最终重新跑受影响门 |
| H50-03–04 / AC11–18 | HUP-03/04/07/16/17 | port/身份、原子准入、claim、恢复与格式边界 |
| H50-05–06 / AC19–24 | HUP-04/14/16 | 实际扩展、部署、guard、owned/borrowed |
| H50-07–08 / AC25–33 | HUP-02/04/15/16 | typed 唯一预算、child/旧根、辅助/retry与unknown |
| H50-09 / AC34–37 | HUP-02/05/11 | 资料范围、manifest、最终payload与上下文圆环 |
| H50-10 / AC38–40 | HUP-03/08/09/10 | 候选/版本/审批/API及具体批准边界 |
| H50-11 / AC41–44 | HUP-04/06/07/11 | 实际调度、三步产物、证据验收/finalize |
| H50-12 / AC45–48 | HUP-07/16 | 最小恢复先行，完整故障矩阵随后 |
| H50-13 / AC49–51 | HUP-08–13/18 | 作者计划闭环、预算/证据、全部现有UI缺陷 |
| H50-14 / AC52–54 | HUP-17–19 | 生命周期、安装/桌面、性能/回归与交付 |

没有新增版本升级、任意插件市场、第二执行器或更高子任务权限。原 54 项与补充 40 项须同时核对，不能用新增清单替换旧合同。

## 9. 验证命令与证据要求

从仓库根执行，使用 Python 3.12 项目 venv；新增测试纳入默认收集与 CI。以下为门禁入口，实施者需登记实际完整命令、退出码、耗时与日志位置。命令缺失/平台不支持记录原错误，继续可用的其他门。

```sh
# 三份审查反例：separator测试按2026-11-02明确决定纠正，原始字节归档；其余不改弱
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py

# H50专项：执行前显式核对收集清单，包含新增生产/浏览器合同用例
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  $(rg --files tests -g 'test*h50*.py' | sort)

# 兼容、宿主、MCP、唯一循环与启动
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_core tests/agent_runtime tests/mcp_host \
  tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py \
  tests/test_backend_bootstrap.py tests/test_agent_transcript_archive.py

# 完整后端、前端与桌面
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
npm --prefix desktop test

# 固定字节、能力、安装与配置
.venv/bin/python scripts/build_harness_wheel.py --verify
.venv/bin/python scripts/ha00_harness_contract_probe.py
.venv/bin/python scripts/ha01_harness_install_proof.py
.venv/bin/python scripts/ymc_packaging_proof.py
docker compose config --quiet
git diff --check
```

sidecar/安装器按 AGENTS 的当前流程，用相应平台/架构解释器与隔离输出目录：`.venv/bin/python desktop/scripts/build-sidecar.py --clean`、`.venv/bin/python desktop/scripts/smoke-sidecar.py`、`npm --prefix desktop run make -- --arch=arm64|x64`。先满足所需依赖与前端 build，不能覆盖别的实施者正在使用的包。未签名构建仍是内测包。

证据目录建议 `docs/implementation/evidence/hup/`（实施时创建）：阶段日志、当前源码摘要/调用者表、HTTP/派发计数、数据库快照对账、进程窗口、性能形状、浏览器截图。原始含绝对路径/lease 的输出只留本机，提交用夹具遵守 fixtures-for-commit 规则。不要把本计划中的拟新增测试名写成已运行 node。

每项状态只能为：待实施、实施中、已验证、失败、环境阻塞；“部分通过”必须说明尚缺哪个生产边界。全库既有失败使用同源快照逐 node 对照，不单凭旧版本历史报告豁免。

## 10. 交付边界与受阻处理

- 单批完成即报告实际结果，然后继续下一批，不以原反例转绿、单张计划卡或三步演示结束整个综合任务。
- 无需为已授权范围内的可逆实现选择反复询问；若公开接口确实无法满足单一权威/原子准入/审批合同，给出最小复现、受阻 AC 与所需正式包级支持，保持相关能力关闭；其余独立 UI/测试/生命周期工作继续。
- 本计划可授权实施者使用临时 scripted Provider 与临时 stdio/loopback 服务，仍不能调用付费 Provider、作者现有 MCP、作者真实 vault 或重启作者服务。
- 不修改用户 index、不自动提交推送、不签名发布。真实模型 canary、作者库升级和正式发布按既有明确授权另行执行，不从离线验收推断通过。

## 2026-11-02 AC05局部测试合同纠正

审查方明确选择纠正原separator反例：10字节上限必须精确拒绝required总字节超限；12字节上限必须完整返回。此前“全部原文件原字节不变且全绿”的要求在该node上不成立，本次仅对这一个测试明确修订，原始字节归档，其余测试不得改弱，产品预算/required合同不变。已实际执行三份反例+H50 review regression共38 passed，生产文件与H50回归字节未改。依据与续做边界见[2026-11-02决定](../../implementation/reviews/2026-11-02-hup-ac05-test-contract-correction.md)。不采用吞任意异常、不放宽上限，不以本条通过宣布综合功能完成。

# 子 Agent 读回依赖、预算收尾与完整历史修复计划

日期：2026-10-19。状态：**方案已编制，尚未实施**。适用当前 main 的实际未提交工作树，属于 HA05 子 Agent 的缺陷修复；不替代原 SA00–SA09 分期，也不关闭 HA05 其他交付项。

实施者可以按本文件自主完成生产代码、迁移、测试、前端、打包与文档修复。真实 Provider 验证仍需单独的明确授权；此前批准的两次命名对照已经全部用完。本次编制计划不启动子 Agent、不调用模型、不改写故事资料。

## 1. 交付目标与事实基线

目标：资料较大时孩子能读回获准的原文；在给定请求额度内能完成任务或返回有证据的未完成结果；失败与进程中断后可以复盘每一轮，不因展示限额丢掉原始记录。

取证来源：[本次只读复核](../../implementation/reviews/2026-10-19-child-budget-and-age-audit.md)。

- 实际失败孩子申请 3 次、消耗 3 次，终态 `usage_limit_exceeded`。取证时根任务总额 48、已用 6、预留 0、余量 42。这是单孩子请求上限，不是限频或冷却。
- 孩子只得到六个业务读工具。`get_story_rules` 返回 88060 字符的有界视图及 `artifact_ref`，但工具集中没有 `artifact.read`。
- attempt 历史被 48000 字符裁剪，实际只留 7 条消息且末条结构也不完整，后两轮无法复盘。
- 上述事实不能证明“缺少 artifact.read 是耗尽三轮的唯一原因”，也不能据截断历史编造后两轮行为。
- [已完成的 Provider 工具名修复](../../implementation/reviews/2026-10-19-child-provider-tool-name-fix.md)必须保留：内部 `artifact.read`，外发合法别名，返回还原；本地 HTTP 回归覆盖三协议。不得恢复原样外发或删除工具来消除 HTTP 400。

### 1.1 范围与禁止事项

本轮包括：只读工具依赖闭包及其引用授权、请求预算的准备/收尾/终止、独立子运行的完整消息归档、父任务与 Timeline 的完成度/缺项呈现、迁移与交付验证。

本轮不包括：修改顾宁年龄、按多数票自动选正典、业务写权限、多层委派、重试作者已失败的任务、重新开放原始工作区读取、为“预算不够”自动开启额外模型循环。

原有父取消/单孩子取消、POV/时点收窄、同批多孩子、根预算逐次占用、租约 fencing、孤儿同 child 新 attempt 的语义必须保留。旧三项 P1 已关闭不等于本轮新缺陷已解决。

## 2. 先固定六项合同

### 2.1 工具依赖与引用权限

`artifact.read` 是有界工具结果协议的读回依赖，不能要求模型每次委派都记得手工填写；由服务端装配最小闭包。业务工具原有的 registered / deployable / declared / authorized 分层继续有效。

- 当孩子工具可能产出引用时，读回工具必须随闭包进入该孩子的注册表、持久授权计划和实际声明。请求清单之外增加的依赖要有机器可读的来源理由，不能隐藏在结果正文里。
- 自动增加的只有已部署、只读的协议依赖，不因此增加业务读范围、工具批准、文件读取或委派权限。依赖不满足时在新模型派发前明确拒绝/报告缺少能力，不能发出一个承诺可读却永远读不回的引用。
- **内容哈希不是授权凭据。** 当前 `AgentToolOutputStore` 只按 project/session 隔离，孩子复用父 session，因此仅把工具加进清单不够。
- 增加持久的引用签发/授权关系，至少能核验 project、child run、来源 attempt/call、内容 hash、来源版本与范围 fingerprint。绑定孩子实际获准读取的结果，不绑定“这个会话里所有 artifact”。相同字节可复用存储，但不同授权不能合并。
- 父任务或兄弟任务的引用默认不授予；确需作为输入传入时，由服务端验证原始资料范围、版本和子作用域后显式签发。模型给出一个 hash、提到一个路径或声称父已授权均无效。
- 恢复可继续读取同 child 的已授权不可变结果，仍按原范围核验；不因换 attempt 或重启取得父会话的其他资料。取消/终态后的新执行保持既有拒绝语义。
- 分页与 offset 由已有 artifact 读取实现承担；不恢复原始全文直灌上下文，也不让 `artifact.read` 的结果再次递归 offload 成它自己的新引用。

### 2.2 请求额度与最后一次收尾

预算单位始终是**模型请求次数**。同批多个工具调用不等于多次模型请求；读工具后的结论通常仍需要一次模型请求。父任务/模型说明必须使用这个口径。

实际额度按“请求值 → 服务端策略上限 → 根预算原子准入 → 获批值”形成持久事实，公开展示请求/获批/已用的区别。当前每孩子上限 4 是待记录的现行策略，不能申请 8 却暗中仍给 4 而不说明。本轮不以调大默认值作为修复；如果测量后建议调整策略，列明配置、成本与前后固定场景数据，单独记录实际变更。

对于获批 N 次：

1. N=0 在准入拒绝，不能 `max(1, ...)` 获赠一次。
2. N≥1，保留**原额度内的最后一次**作为收尾机会，之前的请求用于取证。按已持久占用而不是进程局部计数决定剩余量；孤儿恢复不会重获收尾次数。
3. 最后一次请求的上下文给出真实剩余次数、已读来源和缺项，要求交付结果/缺项，不继续探索。服务端同步收紧实际可声明与可执行工具，防止最后一次仍开一批新读取却没有机会整理。声明、manifest、网关与实际 wire 必须一致，不能只在提示词写“不要调工具”。
4. 收尾不享有免费调用。取消、期限、Provider 故障、context overflow 重发等都服从同一逐次占用；任何实际重发必须先经过既有预算闸门。
5. 模型若在收尾时仍请求新工具，明确拒绝该探索、保留证据并返回未完成；不私自多发一次来解释拒绝，也不执行已撤下声明的工具。
6. 临近耗尽仍未覆盖任务时，允许交付有引用的部分结论和缺项；无法形成可信结论时返回缺项与停止原因。不能把最后一段随口正文或“子任务没有产出结论”当成完整交付。
7. 不保证任意任务都能在 N 次完成。任务范围必须可拆解，调用说明明确批量读取、结构化查询、优先定位相关条目，避免首轮整库扫描。拆分仍计入现有子数、并发和根总预算，不绕过限制。

复用同一套 Harness 的合法宿主钩子，不另造循环。若现有已安装版本无法提供必要的逐请求准备/收尾与工具收紧钩子，在阶段 RB00 列出确切接口缺口；允许按仓库正常发行流程新增 Harness 版本、wheel 与新 pin，并补包级和安装门。不得改 site-packages、改冻结参考树或用同版本新 wheel 覆盖旧发行物，也不能以“需要发新版”为由把必要行为静默删去。

### 2.3 结果完成度与运行终态分开

建议结果合同，字段名可按现有 DTO 规范统一，但含义必须固定：

| 字段 | 含义 |
| --- | --- |
| `completion` | complete / partial / none / unknown，旧记录缺失时为 unknown |
| `findings` | 有证据的结论预览，全文仍走有界引用 |
| `sources` | 实际读入的来源、版本及定位；不能只抄请求中的 material_refs |
| `checked` / `unverified` | 已核内容与缺项，范围覆盖不能只靠“我检查完了” |
| `stop_reason` | 本孩子预算耗尽、父取消、期限、Provider 错误等安全分类 |
| `budget` | requested / granted / charged / remaining，语义分别明确 |

保持现有执行终态枚举优先，避免无必要地新增 SQL 状态。完整成功才 `succeeded + complete`；因预算停止但有部分结论用 `failed + partial`，父任务仍可引用该部分并指出不足；无结论用 `failed + none`。取消/未知不能改成成功；部分结果不能掩盖原错误。若确需新增终态，必须同时迁移调度、恢复、结算、DTO、UI 和测试，不能只改前端标签。

收尾采用现有结构化输出能力及宿主校验，不额外消耗一次模型“格式修复”调用。校验结构和来源身份/版本/已读证据；无法机器判定的文学推论仍留给独立验收，不把模型自报 complete 当作全文语义正确的证明。

父任务与作者侧应看到“查到什么、哪些没查、为什么停、用了几次”。不得把本孩子触限解释成服务商冷却，不得把 partial 汇总成“独立复核已通过”。

### 2.4 完整历史与有界展示分离

复用现有不可变 transcript 的序号、分块、hash、幂等和分页机制；存储 owner 需要支持独立 child run/attempt。**不能直接把孩子消息 append 进父 session 的普通对话流。** 现有 `append_transcript_entries` 是 session-head CAS，实施前先完成 owner 隔离设计。

- 子运行拥有独立的 archive 归属、顺序、head 与 attempt 分段。可复用底层分块设施；不新造第二套通用消息 codec 或原始历史格式。
- 原始记录保留 system/tool declaration、user、assistant（包含模型提供的思考文本）、完整 tool-call batch、每项工具结果及错误、Provider usage、终态。凭据、headers、私有签名/帧继续排除；旧有脱敏边界不放宽。
- 大消息分块存储，消息原文不得用 `bounded_value` 代替。每条消息完成后持久写入；工具批结果在向下一次请求放行前可恢复。不要只在整个 child 成功/失败后一次性存最终 messages。
- 原始完整消息指实际送入/产生的中立 transcript。已在工具协议中变成有界视图的原文保存在 artifact，历史保留完整视图、引用、hash 与授权关系；不要求在两个地方复制同一份巨大原文。
- attempt 行保留有界摘要/索引和 archive ref/head/count/完整性状态即可；48K 可以约束预览，不能约束权威历史。checkpoint 绑定 head、策略 fingerprint 与用量版本；读到缺块、坏 hash 或不匹配 head 必须显式报完整性错误。
- owner、attempt、消息身份、fence 均由服务端绑定。旧 worker 的迟到 append/完成不能污染新 attempt 或改写已封存记录。
- 原消息 archive 写入与相应可恢复进度/终态引用必须原子一致；若实现分步协议，列出每个崩溃窗口及 reconciliation，不能出现终态宣称完整而消息未落盘。
- Provider 调用已发出但响应未持久化时保留“结果未知”的事实与已占用，不伪造丢失响应，更不能退款后重放。
- 父上下文、父摘要、会话历史搜索/分页、备份/删除和子运行审计都必须明确 owner 过滤。孩子的原始模型帧不得进入浏览器 DTO；作者界面最多呈现安全的阶段摘要、已读来源与结果。

### 2.5 旧数据与交付物

增量、幂等迁移；旧运行、已取消任务和失败终态不复活。已有被截断的历史保留剩余字节，标记 legacy_incomplete/unknown；没有可靠证据时不能标 complete，不能自动补跑或重新读当前资料冒充旧版本。

新增归档、引用授权、结果元数据及 schema version 都要进入项目备份、恢复、删除、安装布局与升级门。首次启动遇到旧数据允许继续查看已存结果，但不能把无法核验的旧引用当作新孩子的读授权。

### 2.6 文学核查案例的边界

用脱敏的“十三岁入铺 / 第五年 / 五年过去 / 十七岁”作为固定验收输入，核查结论应识别时长口径差异、人物来源未读时的缺口，以及多数条目不构成作者授权。不得写死“最终必须十七岁”或“只改蓝图”。该案例只测核查完整性和有证据表达，不自动改世界/人物/章节/蓝图。

## 3. 当前代码 owner 与协作边界

| 领域 | 优先接入位置 | 要点 |
| --- | --- | --- |
| 子工具闭包 | `backend/agent_child_policy.py#readonly_tool_subset` / `plan_child_delegation`，`backend/agent_child_runner.py#ReadonlyChildRunner.start` | 业务范围不扩张，依赖持久化并可解释 |
| artifact 授权/读写 | `backend/agent_runtime/tool_output_store.py#AgentToolOutputStore` / `bounded_view_for_result`，`backend/agent_runtime/artifact_read_tool.py#_store_for`，AgentStore | session 隔离之外补 child/来源范围校验，复用包读取实现 |
| 预算/终止 | `backend/agent_child_runner.py#ReadonlyChildRunner._run_child`，`backend/agent_runtime/runner.py#CoreHarness`，`backend/agent_store.py#AgentStore.charge_child_request` | 最后请求仍记账，恢复不重复获额 |
| 消息持久化 | `backend/agent_store.py#AgentStore.append_transcript_entries` / `record_child_attempt_checkpoint` / `complete_child_attempt`，agent_store_schema | 扩展 owner 归属，事务/分块能力复用，父流隔离 |
| 父任务/展示 | AgentService 子运行结算，agent_contracts，ChildRuns / agentStream / services/agent | 完成度、缺项和安全错误一致；保留恢复快照和单孩子取消 |

与 SR 技能/读取效率计划并行存在的文件变更不得覆盖。新增“只读结果依赖”需要与同一工具依赖 owner 接合，不能各自维护一份全注册表白名单。以当前 worktree 的合并结果为基线，不回退已恢复的 UI、Provider 别名修复或 SA 三项 P1。

## 4. 实施阶段（每阶段先 RED，再最小实现，再 GREEN）

### RB00：冻结基线与合同

1. 记录 branch/HEAD、dirty 文件摘要、Harness wheel/pin/digest、当前默认/最大额度与错误分类、前端产物摘要。
2. 将本次现场转成脱敏固定夹具：88K 资料，中部关键年龄句，不在 head/tail；六个业务工具；3 次预算。测试默认不依赖作者 data/ 或未提交 fixtures/。
3. 盘点包的可用宿主钩子、现有工具依赖声明、archive owner 结构与所有读取入口；记录是否确需新包版本，不预设必须改包。
4. 冻结 requested/granted/charged、finalization、completion、引用授权及归档不完整语义，建立逐项 AC 台账。

退出：提供三个原缺陷的聚焦失败证据；代码/发行物 owner、迁移设计与验证矩阵落文档。仅复现旧断言失败不能算完成本阶段。

### RB01：先保住完整子历史

1. 实现独立 child archive owner 与服务端引用，不产生新的作者可见会话。
2. 将现有 Harness 事件/消息完成钩子接到增量归档；assistant/tool batch 分别幂等写入，保留批次完整关系。
3. checkpoint/终态引用完整 head，去掉两处权威历史的 48K 裁剪；有界预览不承担恢复。
4. 旧历史标不完整，缺块/坏 hash 明确失败；父恢复/搜索/摘要排除子原始消息。

退出：≥100K 的单消息、多批 tool calls、3/4 次模型请求均可逐条重建；真实 OS 退出后仍能判断已保存到哪一步。实际 Provider-call/请求占用进程探针继续通过。

### RB02：补结果读回闭包与精确授权

1. 服务端把读回依赖装入子计划；真实请求声明经已有合法 wire 别名发出。
2. 在原文落库/引用发出前原子保存授权签发记录；同 session 的父/兄弟 hash 无法直接读取。
3. 分页原文、已读区间、来源版本和授权范围在重启后可核验；错误不变成空成功。
4. 结果工具链无 artifact 读取依赖时，要么根本不签发读回承诺，要么准入明确拒绝；不静默截断后继续声称已读全。

退出：首批六工具固定场景无须父模型手动申请即可完成合法读回；跨项目/会话/兄弟/父的未授权引用均拒绝，POV 收窄、来源版本与重启通过。

### RB03：预算内收尾与部分结果

1. 存储和声明实际请求/获批/消耗事实，策略截断如实反馈。
2. 为 N=1/2/3/4 和显式测试策略 N=8 建立阶段机：取证、最后请求收尾、终态；默认生产上限保持原策略，测试 N=8 必须显式配置，不能伪装已获批。
3. 动态收紧最后请求的读取能力并保持 manifest/网关/wire 一致。禁止隐藏的“免费总结”、格式重试或额外模型循环。
4. 完整结论、部分结论、无证据、Provider 故障、取消/未知分别保留；引用校验不能重新读新版本来替旧结论背书。
5. 父任务在同一根账本下汇总结果与缺项，触限后不自动创建新 child 绕过单次额度。

退出：每例实际请求数=持久占用；≤获批值；根账本不多算也不少算。3 次足够的固定核查得到完整结果；3 次不足的更大场景返回可核验 partial/缺项。测试不把“结果字段非空”当成功。

### RB04：父子结果与作者界面

1. 同步模型工具 schema/说明、父任务结果、DTO、时间线与恢复快照的完成度/预算语义。
2. 显示部分完成、缺项、本孩子次数耗尽；不要显示服务商冷却/等一会儿。继续支持展开长结果、单孩子取消、刷新不重跑。
3. 旧记录完成度未知按未知展示；原文历史与私有头/签名不外发。作者侧只读能力不因这次改动增加审批。
4. 将上述年龄案例纳入父任务汇总固定评测，禁止多数票决定正典或“未读人物却承诺只改一处”。

退出：前端单测与真实浏览器覆盖 complete / partial / none / legacy_unknown / cancelled / Provider failure，并证明场景刷新后的预算、缺项与结果一致。

### RB05：迁移、故障窗口与独立交付

1. 运行增量迁移重复/备份恢复/项目删除/安装布局门；若有新 wheel，核对新版本与 pin、clean install、旧库升级，禁止替换同版本字节。
2. 进程故障至少覆盖：引用已落未回模型、工具批归档中断、响应已归档未 checkpoint、终态提交前/后、父通知丢失、旧 worker 迟到写。每个窗口用单独进程退出证明，不只在同进程抛异常。
3. 保留既有预算失联三例、取消、POV、同批多孩子、Provider 名称三协议回归，不能因收尾模式失效。
4. 生成逐 AC 证据与复跑入口；真实 Provider 如未另授权，明确列为未运行。不得将本地脚本模型的语义表现当作真实模型质量。

退出：下表全部有当次证据，回归无新增失败，资料零写入；独立复核可以复跑。真实 Provider 尚未验证时单列状态，不把“准备好验证”记为“真实链路交付通过”。

## 5. 验收表 RB-AC01–28

| AC | 必须证明的行为 | 核心证据 |
| --- | --- | --- |
| 01 | 六业务工具委派自动形成最小读回闭包，来源理由可查 | 准入/持久计划/实际 wire 对照 |
| 02 | 部署不具备依赖时明确失败，无不可读引用承诺 | 零派发/错误分类 |
| 03 | 88K 资料中部内容通过 offset 读回，版本/hash 一致 | 真本地 HTTP + Harness + 实际 reader |
| 04 | 相同项目/session 的未授权父/兄弟引用仍拒绝 | 同 session 反例，不能只测跨项目 |
| 05 | 跨项目/会话、POV 收窄和来源范围均不能被 hash 绕过 | 网关与 Store 反例 |
| 06 | 引用签发及授权可跨进程恢复，无撞名/重复发放 | 故障窗口/重启 |
| 07 | 请求/获批/已用区分；策略 cap 如实显示 | 申请 8、获批 4 的固定例 |
| 08 | 0 次不派发；1 次可解释缺证据，无免费调用 | HTTP 实际次数 + 根账本 |
| 09 | 2/3/4/测试配置 8 次都在获批内收尾 | 表驱动固定场景 |
| 10 | 最后请求不继续执行探索工具；声明/网关一致 | 违规调用反例，无额外请求 |
| 11 | 3 次可完成场景给带来源完整结论 | 本地全链路正例 |
| 12 | 3 次不足场景交付 partial/缺项，非 succeeded | 超工作量反例 |
| 13 | partial/none/Provider失败/取消/未知准确区分 | DTO/父工具结果/刷新后状态 |
| 14 | 格式错误、context overflow、重试均不能超额 | 真实派发计数及逐次占用 |
| 15 | 孤儿恢复不重新获赠取证/总结次数 | 既有失联三例 + 最后请求窗口 |
| 16 | >48K/100K 历史逐条可重建，尾部不丢 | 原文指纹/消息 count/批完整关系 |
| 17 | 消息级增量持久化，进程中断后的 head 与实际一致 | OS 退出/新进程复原 |
| 18 | 缺块/坏 hash/head 冲突显式失败 | 损坏与 CAS 反例 |
| 19 | 旧 worker/attempt 迟到写不能污染新归档或终态 | fencing 反例 |
| 20 | 子归档不进入父 prompt/摘要/历史检索默认流 | 调用边界快照及搜索反例 |
| 21 | 旧截断历史如实标不完整，不复活、不补造 | 旧库重复迁移 |
| 22 | 归档、引用授权、结果元数据备份恢复与项目删除齐全 | 多项目备份/删除证明 |
| 23 | Timeline 可展开 partial 与缺项，刷新无重跑 | 浏览器与服务端对照 |
| 24 | 私有头/签名/原始模型帧/越界原文不进入 DTO | 脱敏哨兵与字段白名单 |
| 25 | 固定年龄案例识别“第五年/五年过去”区别，无自动写入 | 来源覆盖/缺项评测与零 Story Commit |
| 26 | Provider 别名、取消、POV、同批孩子与预算旧门保持通过 | 既有命名及 SA P1/进程回归 |
| 27 | 安装/发行物/升级无同版替包，无平行循环 | pin/hash/clean install/静态门 |
| 28 | 全部证据可独立复跑，基线失败逐 node 比对，真实验证单列 | 验收台账与交付报告 |

## 6. 验证命令与证据口径

实施者先核对实际存在的文件，再新增专门测试（建议 child artifact scope、budget finalization、child transcript archive 三组）；测试名建议不是已完成声明。每组先记录 RED 的真实业务断言，再最小实现。

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_transcript_archive.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_harness_artifact_lock.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py
.venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser -- child-runs.spec.ts
.venv/bin/python scripts/docs_anchor_check.py
.venv/bin/python scripts/p10_install_start_proof.py
docker compose config --quiet
git diff --check
```

运行完整 Python 时另行维护当次 vaultguard 门，不把浏览器临时服务或真实作者服务与全局检测冲突混为产品缺陷。测试/进程量具的 Python child 一律复用 tests/child_process.py，文件 I/O 显式 UTF-8，固定证据使用可提交 fixtures-for-commit，原始机器路径与 lease token 不入提交。

参考而非永久阈值：上次修复的 runtime 为 1216 passed / 1 skipped，相关前端 47 passed，子浏览器 2 passed；宿主补充套件有 4 项已对照确认的旧失败。当前工作树可能已有其他实施者修改，必须在 RB00 重新采集，不能拿旧总数代替当次 node 对照，也不能为凑全绿修改无关断言。

## 7. 交付与状态纪律

实施时建立 `docs/implementation/subagent-readback-repair-progress.md` 与 `subagent-readback-repair-acceptance.md`，逐阶段记录 changed files、RED/GREEN、命令与结果、AC 对应、未验证项。更新原 SA/HA05 当前状态时引用本计划的新缺口，保留旧通过证据的历史意义；本轮 AC 未通过，不能用旧 SA06 通过覆盖新缺陷。

交付报告必须回答：88K 结果在哪里完整保存、孩子凭什么能读哪段；每次请求如何计额、最后一次如何收尾；每条消息在哪里归档、崩溃后如何判断完整性；父任务和作者如何看到部分结论与缺项。

如果实现钩子、性能或安装环境阻塞，写明具体阻塞与最强已完成证据。不得删 AC、用多跑一次绕过预算、把完整归档改成更大固定截断、用“下一版再做”关闭本轮必要项。保持文档为待实施，直到实际证据达到条件。

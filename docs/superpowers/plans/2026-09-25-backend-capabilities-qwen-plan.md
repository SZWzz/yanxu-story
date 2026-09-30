# N01–N10 能力补齐详细实施方案（Luna 交接）

编制：2026-09-29；状态更新：2026-10-01，**N01–N10 已交付并验收关闭**。N07 见 DEV-20260930-094，N08 见 DEV-20260930-095，N09 见 DEV-20260930-096，N10 复验见 DEV-20261001-098。N09 的升级、安装版 CLI 与负载证据见 [升级证明](../../implementation/n-upgrade-proof.md)，N10 验收结果见 [N10 验收](../../implementation/n-acceptance.md)，交接见 [N10 交接](../../implementation/n-handoff.md)，基线、合同和评测报告见 [N 合同](../../implementation/n-contracts.md)、[N 基线](../../implementation/n-baseline.md)与 [N08 评测](../../implementation/n-evaluation.md)。最终代码的两次安静 P06 A 长答整回合 P95 为 79.719 ms 和 78.385 ms，低于未调整的 80 ms 门；P06 B 正文 delta P95 为 44.669 ms，低于 50 ms 门。真实 Provider 与 RET 退役仍未启动。
沿用旧索引已经引用的文件名以修复入口，标题与执行人以本文为准；不声称恢复了旧稿。

## 1. 目标、输入与边界

目标是让作者可靠地执行多目标长任务，能暂停、理解成果来源、恢复事件和安全升级。
沿用既有 N01–N10 编号，输入为 [R→N 交接](../../implementation/backend-organization-handoff.md)、
[B05 去重台账](../../implementation/b05-reassessment-2026-09-25.md)、
[开发档案](../../DEVELOPMENT.md)、[产品边界](../../../PRODUCT.md)。R 的 DEV-080 记录为
1734 项 Python 通过与正式 P06 A/B 通过，这是历史基线，Luna 不得写成本轮实测。

当前已有 session/history/checkpoint、attempt lease、operation journal、artifact 版本、usage、
分页和项目备份；新增能力必须复用它们。禁止第二套模型循环、第二个调度引擎、独立任务工作台、
自动写入正典、跨项目共享摘要或自动接受生成结果。默认单 worker，不在 N 承诺分布式运行。

旧 API、插件体系及示例、主题、语言包、验收证据在 N 全期保留；不以“前端没调用”认定无效。
专项退役按 [RET 实施期](2026-09-29-legacy-retirement-plan.md)，不是 N 的顺手清理。
K 的时点/POV/披露规则保持唯一来源；OPEN-018 不在本计划代裁。版本号不自动提升。

## 2. 执行节奏与交付物

实施人：Luna。每次只推进一个阶段、一个可验证切片。每片按 RED → 最小实现 → GREEN → 相关回归 →
记录退出条件；新数据同时覆盖迁移、项目隔离、备份、恢复、删除、脱敏。不得最后才补这些门。

工作量按单人有效工作日估算，不是完成承诺。D1 是 Luna 实际启动 N01 的第一天；假期、授权等待、
环境修复和复核返工另计。建议预留 20% 缓冲，约 7–9 个实施周；N01 实测后更新估算，不降低验收标准。

| 阶段 | 建议实施期 | 工期 | 前置 | 交付 |
| --- | --- | --- | --- | --- |
| N01 | D1–D2 | 2 日 | R09 收口 | 当前树缺口、契约、基线与数据模型决议 |
| N02 | D3–D7 | 5 日 | N01 | 多目标、跨会话关联、持久摘要闭环 |
| N03 | D8–D11 | 4 日 | N02 | 分批进度、暂停与继续 |
| N04 | D12–D14 | 3 日 | N03 | 成果谱系、重试与用量 |
| N05 | D15–D18 | 4 日 | N04 | 容量、背压、公平性与取消 |
| N06 | D19–D21 | 3 日 | N05 | 脱敏诊断与运行观测 |
| N07 | D22–D25 | 4 日 | N06 | 事件保留、快照和游标恢复 |
| N08 | D26–D28 | 3 日 | N07 | 可重复评测报告与漏项补齐 |
| N09 | D29–D32 | 4 日 | N08 | 安装版预检、升级恢复、大负载 |
| N10 | D33–D35 | 3 日 | N09 | 全链路验收、发布说明、M 交接 |

N01 创建 `docs/implementation/n-contracts.md` 与 `n-baseline.md`；后续追加相应合同而非另造状态台账。
N08 创建 `n-evaluation.md`；N09 创建 `n-upgrade-proof.md`；N10 创建 `n-acceptance.md` 与
`n-handoff.md`。以上均为待实施交付物，不是已有证据。阶段事实统一记入开发档案，历史 N 进度不追加流水。

## 3. 通用数据与协议合同

以下是拟实施合同，N01 必须与现有 schema/DTO 对齐后定稿；同义字段存在则复用，不机械加表。

| 对象 | 必须表达的内容 | 不变量 |
| --- | --- | --- |
| 任务目标 | project、任务身份、稳定 item ID、目标 kind/ID、基准版本、顺序、状态 | 用稳定身份绑定，禁止同名回落；一个目标一个可追踪执行结果 |
| 会话关联 | 任务到 session 的显式关联、来源、创建版本 | 仅同项目；复用会话不复制模型历史或提升授权 |
| 摘要/决定 | 版本、内容、来源回合/成果/原文版本、作者确认状态、失效原因 | 生成摘要默认待审；作者接受后才可作为持久决定，不能替代正典 |
| 批次 | item 到 turn/attempt 的关联、完成/失败/取消/未知计数、控制版本 | 状态由耐久账本计算，不用模型口述百分比 |
| 谱系 | artifact/version、parent、来源任务/回合/attempt、base fingerprint、应用 operation/commit | 图无环、跨项目拒绝；旧数据未知来源显式标记，不编造 |
| 用量 | attempt 原始计量、完整性、聚合范围、估价版本 | 未返回为 null/unknown，失败与取消保留实际已知用量，不重复累计 |
| 事件快照 | session、schema、epoch、watermark、最早可回放 sequence、恢复所需投影 | sequence 不重用；快照与删除边界原子，不能删除唯一恢复凭据 |

新写接口必须有 request_id/幂等键和服务端 CAS；冲突返回明确错误并保留客户端输入。
HTTP owner 为 `backend/http/routers/agent.py`，服务编排留在 `backend/agent_service.py` 及职责明确的新 service，
耐久事务复用 `backend/agent_store.py`。不得继续把所有逻辑堆入 Store；新 owner 在 N01 登记。
前端通过 `frontend/src/services/agent.ts`、现有任务/成果组件和 stream reducer 接入，不新建平行状态源。

## 4. 分阶段实施包

### N01：重新盘点与冻结验收合同

1. 记录 HEAD、完整工作树差异与运行环境，保留作者已有修改；读取 R/K 最终交接和复核修复。
2. 对 B05 台账逐行标记：已有且本次验证、已有但失败、剩余缺口、归前置阶段、环境阻塞。
   用当前符号/测试定位，不继承旧“未找到”的判断；重点读 AgentStore 的 session、attempt、
   artifact、event 和 AgentService 的 scheduling，复核 story_jobs 是否共享资源。
3. 绘制任务→item→session→turn→attempt→operation→artifact/commit 身份图；确定复用字段、
   状态迁移、DTO、错误码、持久事务 owner、迁移版本和容量配置单位。逐接口冻结兼容差分。
4. 在隔离 vault 重采聚焦基线；建合成多项目、长历史、多目标夹具和性能条件清单。
   对 N 新增指标先定数据规模、样本数、阈值及来源；没有阈值只能报告，不能验收为达标。
5. 建 RET 保留清单：路由/钩子/资源/打包/测试/证据引用，N 不改变其行为。

RED/证据：盘点本身不造产品测试；任何实际缺陷先写复现。基线优先现有 Agent、backup、bootstrap、
release 与 K/R 聚焦门。退出：所有 N 条目都有 owner/测试计划/数据影响；无未解释的基础正确性红项。
若发现 R/K 回归，记名阻塞相关依赖并先修复复核，不把它掩盖为 N 的新功能。

### N02：多目标任务与持久摘要

切片 A：显式目标绑定/排序/版本；B：同项目跨会话关联；C：摘要与决定的编辑、接受、失效；
D：现有对话内展示目标和摘要，切换任务保留未提交输入。
跨会话关联只扩展任务关系，不合并历史，不把新 session 的授权继承为已批准写操作。
摘要消费复用 K 的 scope/provenance 判定，源版本改变即标 stale，不能静默重写摘要。

先失败用例：两个同名章节只命中绑定 ID；跨项目关联拒绝；旧版本目标在执行前冲突；
摘要源变更失效；并发修改 CAS 冲突；重启/备份恢复保留目标顺序、决定版本和待审状态。
旧 session 无目标/摘要时仍能继续，迁移不得重写已有历史。
退出：作者可建至少三项目标、另开同项目会话接续、审阅摘要；无模型也可人工维护。

### N03：分批进度、安全暂停与继续

切片 A：批次/items 与既有 turn/attempt 绑定；B：持久 pause_requested；C：安全边界暂停/继续；
D：对话进度与刷新恢复。首版串行执行 items，明确每批上限；不靠前端排队保持状态。
暂停只在当前已授权操作达到可确认边界后停止派发下一项；无法证实副作用则 outcome_unknown，
不能宣称已暂停安全。waiting_user、paused、canceled、unknown 分开；暂停不自动拒绝审批。
继续前重验来源版本、会话授权、未开始 attempt 的上下文/输出预算和无活跃运行租约；unknown operation 不可继续。N03 不引入累计费用 cap：逐 attempt usage 由 N04 补齐，队列/容量预算由 N05 建模，二者完成前不能声称批次累计剩余用量已核验。取消不自动转为可继续。

先失败用例：暂停与 claim 竞争；暂停后重启不派发；重复继续不重复写；审批中暂停；
取消中慢 Provider 迟到；未知 operation 阻止重试；完成一项后崩溃不会重复提交。
进度用 completed/total 及各状态计数，不承诺时间百分比；部分失败不能整批 succeeded。
退出：三项合成任务在第 1 项后暂停、重启、继续后各执行一次，变更仍经唯一授权 gateway。

实施状态（DEV-20260930-090）：N03-D 已在现有对话上下文面接入批次创建、进度/status counts、当前会话逐项消息绑定、暂停/继续与刷新恢复。创建批次只登记耐久工作，不自动调用模型；当前 Composer 发送字段绑定到同一 task/batch/item。前端 **682 passed**、构建与类型检查通过，真实临时 vault 的生产 bundle 浏览器门 **99 passed**。累计用量/cap 仍留给 N04/N05；无时间百分比承诺。

### N04：成果谱系与重试用量

复用 `AgentStore.revise_artifact`、`create_retry_attempt` 和既有 artifact version，
新增缺失关联而非重做成果系统。分片补耐久谱系、聚合查询、现有成果区来源/比较导航。
重试创建新 attempt 并保留失败来源；应用必须经过当前 fingerprint/CAS 与授权，
谱系的“已生成”不能变成“已写入”。估算费用仅在有明确价格版本时显示，缺价格为未知。

先失败用例：跨任务同项目来源可追；跨项目父节点拒绝；环拒绝；失败→重试的 usage 不覆盖；
重复事件不重复累计；旧 artifact 来源缺失可查看；应用冲突保留待审成果。
退出：作者可从最终成果追到失败尝试、修订和实际应用 operation/目标修订，失败用量与未知用量如实展示。Story Commit 仍走独立作者动作，N04 不在成果应用时替作者创建正典提交。

实施状态（DEV-20260930-091）：Agent schema v7/v8 增加 artifact 同项目无环 parent、attempt retry source/usage 与 applied result；迁移旧 attempt usage/apply 证据时使用公开字段白名单，无法验证的费用保持未知。项目成果 API/UI 可读来源、任务/item 归属、修订摘要、失败 attempt 和实际写入 operation/路径/fingerprint/章节修订。跨 task lineage、跨项目拒绝、环拒绝、duplicate usage、legacy usage、stale apply 等后端聚焦与备份/删除门通过；后端 **121 + 42 passed**、vaultguard clean，前端 **691 passed**、typecheck/build 和浏览器门 **99 passed**。F07 用例定位器已限定可见段落，避免误选新折叠 usage 文本。实际 Story Commit 由作者另行执行；真实 Provider 与真实 vault 未运行。

### N05：容量、背压、超时取消

先核现有 Agent 和 story_jobs 的资源入口，用共享 admission policy 接到既有 owner，
不新增并行执行引擎。明确全局/项目/会话运行上限、队列长度、payload 单位和拒绝语义；
满载请求在接受前拒绝且无半条任务，已接受任务必须耐久可查。默认单 worker。
持久 claim 防止重复启动；项目轮转防止一个大项目饿死小项目。SSE 慢读者不阻塞生产者。
暂停/审批等待释放何种执行槽、保留何种恢复信息，N01 合同必须给出统一答案。

先失败用例：并发抢最后一个槽；队列满；取消排队/运行任务；lease 过期与迟到写；
两项目公平派发；慢 SSE 客户端；Provider 永不返回；重启后容量不永久占满。
退出：有界增长、无重复执行、取消可观察、未知结果不伪终态；公开文档明确单 worker 限制。
不同进程的 lease 竞争可以做故障测试，不等于宣称多 worker 全链路支持。

实施状态（DEV-20260930-092）：N05 已完成。共享 admission policy 默认全局/项目/Agent session 同时运行槽 **1/1/1**，混合 Agent/Story Job 队列上限 **200/50/32**，执行 JSON envelope/input 上限 **512 KiB UTF-8**；满载返回 429，过大 payload 返回 413，拒绝不会留下半条 turn/job。SQLite `BEGIN IMMEDIATE` 串行 admission 与 claim；Agent 可运行队列按已知 project 轮转，paused batch 与 waiting_user 前序不挡其他 runnable project。Agent 内嵌 narrative job 用有效父 attempt lease 复用 reservation，StoryJobWorker 仍由现有入口单次执行。过期/缺失 lease 不计活跃槽、不能续期或迟到结算；SSE 慢读者、provider timeout、取消与恢复复用既有机制。支持单 StoryIDE 进程/单 Uvicorn worker；未宣称多 worker 全链路支持。完整聚焦回归 **186 passed, 1 deselected**；被排除的本机 loopback Provider-timeout 判据按获准命令单独 **1 passed**；vaultguard clean。详情见 [DEV-20260930-092](../../DEVELOPMENT.md) 与 [N 合同](../../implementation/n-contracts.md)。

实施状态（DEV-20260930-093）：N06 已完成。新 `AgentDiagnosticsService` 和 `GET /api/agent/sessions/{session_id}/diagnostics` 只读同项目现有 attempt/event/operation 元数据，最多返回 100 attempts、每个 attempt/type 保留首条、总计不超过 1200 条生命周期 milestone，operations 最多 200 条。报告覆盖排队、运行、首正文、取消收敛、service-restarted unknown 计数、usage 完整度和共享容量；时钟回退单独标记。读取不取 prompt、正文、provider 帧、异常文本或 operation 的输入/结果/错误；权限从服务端绑定 project，跨项目 session 统一 404。没有新增表、迁移、遥测或 `/api/stats` 依赖；运行取消时新增无理由的幂等 owner event，report read failure 不进入写作路径。N06 聚焦 **10 passed**，Agent/事件/队列/任务/取消组 **127 passed**，vaultguard clean。启动/发布路径/Agent 重建组 **78 passed, 1 failed, 1 deselected**；唯一失败是 release-path 扫描把混合工作树中 6 个未入索引文件视为 clean-checkout 风险，索引未改。详见 [DEV-20260930-093](../../DEVELOPMENT.md) 与 [N 合同](../../implementation/n-contracts.md)。

### N06：统一诊断与观测

复用 run/turn/attempt/operation 身份，采集排队时间、运行时间、首正文、取消收敛、
恢复次数、usage 完整性和容量占用。数据先在 owner 生成，再由只读诊断入口投影。
默认报告不含正文、完整 prompt、密钥、原始 provider 帧、用户绝对路径；关联 ID 也校验项目权限。
统计不向外发遥测；不要给旧 `/api/stats` 增加新的产品依赖。

先失败用例：在异常文本/嵌套字段种入假密钥与路径仍不可见；诊断跨项目查询拒绝；
无 provider usage 不显示零费用；时钟异常有标记；诊断失败不使写作链失败。
退出：一份脱敏报告能定位 queued→running→terminal/unknown，且不需要读取真实稿件。

### N07：事件保留与游标恢复

先实现快照及客户端恢复握手，后开放清理。当前 `AgentStore.list_events/get_timeline` 只有分页，
不可直接在其下方按日期 DELETE。定义过期游标响应和恢复 DTO；前端以 generation/epoch 丢弃迟到帧，
取一致快照后从 watermark 续流，不能重复消息、审批或成果。
清理只针对已由可靠投影覆盖的可压缩事件。活动回合、未决审批、unknown、operation 审计、
history/checkpoint 和必要谱系不在默认清理集合。先 dry-run，默认自动清理关闭。

先失败用例：删除与快照提交间崩溃；读快照时新事件；过期 cursor；重复恢复；旧客户端；
断线重连后审批仍可决定；跨 session cursor；保留操作不碰另一项目；备份恢复后可续流。
旧客户端不识别握手时，禁止对它所需的流启用清理，或通过明确兼容版本门阻断。
退出：两端协议、崩溃恢复和实际空间读数均有证据；不能以分页变小证明磁盘有界。
SQLite 页复用与文件收缩分开量，VACUUM 仅离线维护，不塞进热路径。

### N08：评测补漏与报告

建立 K 既有用例到 N 合同的覆盖映射，补同名/别名、否定/回忆、时点/认知、计划与正典、
长章、目标漂移、摘要 stale、批次暂停、谱系、负载、事件恢复的缺口。
报告固定 fixture 版本、代码指纹、环境、输入规模、硬判据、失败明细与 skip 原因；
确定性正确性、性能和真实写作质量分栏，不混成一个平均分。

先失败用例：故意错项目、移除 stale 判定、重复 usage 或漏事件，至少各有对应断言会红；
不为获得绿灯改预期。使用合成原创文本，默认不读用户连载稿。
真实模型评测须单独授权、凭据/额度和明确样本；无授权标未运行，不挡确定性工程部分验收。
退出：同输入可重复得出同一硬判定，已有 K 规则不重复实现，质量未知不冒充通过。

### N09：升级预检、安装版 CLI、大负载

先接只读诊断，再做升级预检：不得为读取版本而构建会写盘/迁移的 Store。
需要模拟迁移时只在临时副本执行，报告可升级/需人工处理/不支持新 schema；默认无自动升级。
真正升级前验证备份可恢复；迁移失败保持原数据可恢复。降级使用旧版本可读的升级前备份，
不得把新版数据库直接交给旧引擎试开。未知新 schema 必须在第一次写入前拒绝。

先失败用例：预检前后源文件哈希一致；磁盘不足/备份坏/迁移中断；目标目录非空；
schema 超前；包外安装找不到资源；新增表遗漏备份或删除；中文路径/Windows 文件占用。
负载覆盖 1000 文件、多项目竞争、长历史事件与重复暂停恢复；复用 K/P 仪器，记录条件与峰值。
CLI 参数在 N01 登记后实现，不在文档中声称未实现命令已经可用。
退出：当前 wheel 的仓库外启动/诊断/预检/恢复可复现；未具备的平台记名未验证。

### N10：验收与交接 M

按下节完整门执行，并对 N01 基线做合同差分，分类每个新增 API/字段/状态及兼容影响。
从空项目走多目标→暂停→重启→继续→成果审阅→授权应用→版本恢复；再从旧库迁移复演。
发布说明包含默认配置、容量限制、恢复路径、数据变化、单 worker 边界和真实质量状态。
`n-handoff.md` 列交付能力、证据、未验证环境、RET 保留清单与 M 输入；基础正确性问题在 N 关闭。
退出：没有未解释的必需门失败；环境受限项写清影响，不以全绿措辞覆盖。
M 原详细计划曾缺失，已由 2026-09-30 的 [M01–M07 TODO 实施计划](2026-09-30-todo-implementation-plan.md)补齐；必须在 N10 退出后启动，与本计划 N 的交付分开记录。

## 5. 验证矩阵与证据规则

| 改动 | 必需验证 |
| --- | --- |
| 每个行为切片 | 聚焦 RED/GREEN、受影响回归、项目 A/B、失败状态与幂等/CAS |
| 新持久数据 | 旧 schema→新 schema、重复开启、备份恢复、项目删除、秘密检查 |
| startup/config/TestClient | 加 `PYTHONPATH=tests` 与 `-p vaultguard`；只用临时 vault |
| UI/DTO/流 | frontend typecheck、相关 vitest、build 后浏览器 gate；保留输入与跨会话迟到帧 |
| 调度/流/保留 | 故障注入、进程重启、真实 loopback SSE、P06 A/B 原预算与 K 基线 |
| N09/N10 | 全量 Python、前端全套、旧库迁移、wheel 安装、Docker 配置、文档锚点与 diff |

核心命令（具体聚焦测试由每片登记，禁止把尚未创建的节点当实测）：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
docker compose config --quiet
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

安装、跨树迁移/合同、P06/K 性能仪器使用 R/K 交接中的参数，先读脚本帮助和输入要求。
P06 A 用 delay=0，B 用 delay≥200ms；不混样本，不降低既定阈值，不删除安静条件失败样本。
mutation battery 必须独占树，先确认无读者/测试进程且不中断；不能与上述门并跑。
原始报告留在 ignored fixtures，净化副本按既有 manifest/外部哈希规范；本计划不修改证据选择政策。
遇沙箱端口/网络阻塞记录原错误并按权限机制申请重跑，不能把权限失败统计为产品缺陷。

## 6. Luna 开工提示词

> 按本 N01–N10 方案接手。先读 AGENTS.md、RTK.md、开发档案当前状态、R→N 交接与 B05 台账，
> 记录实际 HEAD/工作树，保护全部既有修改。此次从 N01 开始，先输出当前符号支撑的去重台账、
> 数据/DTO/事务/迁移合同及隔离基线，再按阶段顺序小片 RED/GREEN 实施。每片在开发档案记录
> 命令、结果、环境阻塞和退出结论；不得把 1734 passed 当作本次验证。旧 API、插件和示例、
> 主题、locales、验收证据全部保留，退役只按 RET 独立计划进行。不自动启动真实 Provider、
> 不读取真实 data、不恢复旧运行时、不自动提交/发布。遇到已授权的常规实现自行推进，
> 缺少产品决定或破坏性退役所需依据时只停相关步骤，继续独立可完成项。

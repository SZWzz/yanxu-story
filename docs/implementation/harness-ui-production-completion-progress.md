# Harness 生产闭环与 UI 综合实施进度

日期：2026-11-03。状态：**R-HUP-R1/R2已通过独立专项验收并关闭：原反例未改，264项+额外2边界通过，浏览器30项/typecheck/build通过。本轮未发现新增阻断；整体发布门仍待原AC51/54、全量/平台/真实质量收口**。执行入口：[HUP-00–19](../superpowers/plans/2026-11-01-harness-ui-production-completion-deepseek-plan.md)，[交接](harness-ui-production-completion-deepseek-handoff.md)，[补充40项](harness-ui-production-completion-acceptance.md)，原[H50 54项](harness-0.5.0a1-acceptance.md)同时适用。

## 2026-11-03 最新独立专项验收：R1/R2关闭

- 原11月2日/3日独立反例字节均未改；H50/HUP、历史/独立反例、共享准入与原1M节点 **264 passed，63.42s**，全新pycache、vaultguard clean。包含真实子进程第二张审批夹具。
- **R-HUP-R1已关闭**：恢复失败/未来schema/批准后暂停不再泄漏running槽；额外恢复入口取消探针确认turn/attempt/Run为cancelled、普通任务立即可准入、零写入。
- **R-HUP-R2已关闭**：已applied回执按原身份只读重放，handler/actual仍1；额外预检后receipt消失探针确认守卫拒绝执行。两项新独立边界 **2 passed，0.82s**。
- typecheck/正式build通过；同7spec浏览器 **30 passed/0 failed，94.62s**，无retry/skip；本轮范围内未发现新增阻断缺陷。
- AC09/20/32的本轮缺陷复核完成；原AC51/54、未重跑全量/desktop/性能/安装器/真实Provider继续按各自证据收口，不扩大为整体验收。
- 未修改生产实现/原独立反例、真实vault或作者服务、index/提交发布；旧截图已字节恢复。完整[独立专项验收](reviews/2026-11-03-hup-r1r2-acceptance-review.md)、[补充探针](reviews/2026-11-03-hup-r1r2-final-probes.py)、[证据摘要](evidence/hup-r1r2-independent-2026-11-03/verification.json)。

## 2026-11-03 R1/R2 修复（实施方记录，已完成上方独立复核）

**当前源码摘要**：HEAD `e048c9ea23ffa625a6d0272f69359bbc62190e14` + 本工作树；本轮 6 个代码/
夹具文件（`agent_service.py`、`plan_execution.py`、`harness_gateway.py`、两个新回归/子进程夹具、
改名后的上轮回归）逐文件 sha256 汇总 `sha256:2cc5063d916a8831d93c7cc0ff7e5ed450e55f16234923550b49de938a6b8e18`。

- 复验探针 `2026-11-03-hup-recheck-probes.py` 由 **4 failed/1 passed → 5 passed**；新增
  `tests/test_hup_recheck_2026_11_03.py` **10 passed**。
- **R-HUP-R1**：`ApprovedPlanExecutor._converge_admitted_failure` 从成功准入起统一覆盖
  `_run_step`/`resume_suspended` 的 claim、装配、checkpoint、manifest、harness、run 提交与取消
  路径：产品 turn/attempt 落失败/取消终态并释放共享槽，Run 写显式 failed（已 completed 不改写），
  Task 落失败；原异常继续上抛。三个复验触发（注入冲突、未来 schema、批准后暂停）零新 Provider/
  零写入，产品 attempt 不再是 running，新普通 attempt 立即可 claim，再次 `run_plan` 不重发。
- **R-HUP-R2**：`HarnessToolPath.invoke` 先按原身份只读核对宿主账本，同一 operation 的已 applied
  回执直接只读重放（不建 reservation、不耗额度、handler 零调用），并加“回执消失时拒绝执行”的
  守卫；unknown/缺回执/参数或身份不符仍按新派发拒绝。真实 applied 写入在额度用尽后可读，
  handler/actual 仍 1；unknown、缺回执、参数变更、三路并发均拒绝重复执行。
- **跨进程**：上轮“进程重启”用例据实改名为“重建服务”；新增真实子进程夹具
  `tests/hup_planstep_child_approval_script.py`，新进程重开同一 vault 批准第二张卡并恢复，
  第一笔写入不重做、第二笔落盘一次、Provider 1 次。
- 聚焦：H50/HUP + 四份反例 + 复验探针 + 共享准入 + 1M 节点 **264 passed**（64.21s，vaultguard
  clean）；全量 Python **5301 passed / 40 failed / 19 skipped**（fresh pycache，566.44s；40 条与
  上轮逐条相同）；前端 typecheck/build 通过；7 spec 浏览器 **30 passed/0 failed**（另有一次整套运行 `frontend/browser-tests/plan-authoring.spec.ts:87` 单条失败；定位为固定端口 stub teardown 未等进程退出，只改 teardown 后整套复跑 30/30；未加 retry/skip、未改断言）。
- 边界：未重跑全量 frontend/全浏览器、desktop、性能、安装器、真实 Provider；40 条既有失败
  不由本轮背书；见[本轮修复记录](reviews/2026-11-03-hup-recheck-fixes.md)。

## 2026-11-03 独立复验（历史记录，R1/R2 修复前）

- 上轮独立反例文件字节未变，7项均通过；全部H50/HUP+历史/独立反例+完整共享准入+原1M CJK节点共 **249 passed，60.74s，vaultguard clean**，使用全新pycache目录。
- R01首次无槽位派发、R02连续审批、R03带token降限、R04旧预留再授权、R05 unknown余额的直接反例均不再复现；修复确已实施。
- **R-HUP-R1/P1**：恢复取得新共享槽后遇到checkpoint拒绝/异常，只关闭Harness Task，产品turn/attempt仍running；后续普通任务claim返回None。真实未来schema999与受控异常两层反例均失败。
- **R-HUP-R2/P2**：防重复派发修复把已applied的receipt读取也挡在预算门外；同operation/call/attempt再次读成功结果报budget_refused。对照已有网关可读receipt且host调用/账单仍1。
- 新增独立恢复探针 **4 failed/1 passed，1.54s**（三个R1触发/一个R2；暂停后不派发通过）。AC09/20/32仍需收口；R03/R05本轮修复通过，AC05保持通过。
- typecheck/build通过；7spec浏览器 **30 passed/0 failed，93.82s**。上轮窄屏/首页两条测试已按记录合同通过，不代表全浏览器或原AC51/54整体完成。
- 实施方所谓二次审批“进程重启”用例实际是同进程新AgentService，需更正证据称谓并补子进程；本轮未复跑全量、安装/desktop/性能/真实Provider，未修改生产实现或index/提交发布。

完整[独立复验与下一步](reviews/2026-11-03-hup-fix-recheck.md)、[新增反例](reviews/2026-11-03-hup-recheck-probes.py)、[证据摘要](evidence/hup-recheck-2026-11-03/verification.json)。既有visual截图已从本轮备份字节恢复，新截图另存。

## 2026-11-02 独立实施复核（历史记录）

- 既有 H50/HUP 与三份历史反例 **207 passed**；lease/原 1M CJK 重启节点 **2 passed**；typecheck/build 通过。独立边界探针 **6 failed/1 passed**，对应 **5个独立缺陷**，vaultguard clean。
- **R-HUP-01/P1**：普通 attempt 已占共享执行槽，Plan 取得产品回合失败仍调用 Provider。HUP-04/AC09未满足。
- **R-HUP-02/P1**：同一步第一次批准恢复后又需审批，第二张卡出现但决定时报 `plan step interaction not found`；resume未耐久化新交互。AC20需修复。
- **R-HUP-03/P1**：带token上限的根额度4→1被ensure_policy提前return吞掉；**R-HUP-04/P1**：普通工具重放handler两次/账单一次；**R-HUP-05/P2**：unknown=1仍报告available=1（存储继续阻止新reserve）。AC31/32重新打开，不能以旧专项全绿验收。
- 7个相关浏览器spec **28 passed/2 failed**；人工稳定几何确认窄屏126px是动画瞬时值、稳定330px；首页距底281.36px/会话24px是现行首页布局与旧贴底合同的差异，不能继续当作同一种永久布局缺陷。两测试尚未改绿。
- 本轮未跑全量/平台/真实模型，未改生产源码；浏览器测试重写的旧截图已字节恢复，新证据另存。未操作目标状态、index、提交或发布。

完整根因、复现、修复顺序和退出门见[独立实施复核](reviews/2026-11-02-hup-independent-review.md)，[新增反例](reviews/2026-11-02-hup-independent-probes.py)，[证据摘要](evidence/hup-independent-2026-11-02/verification.json)。

## 编制阶段实际完成

- 合并原 H50 方案、三轮独立评审、最新下一步与 UI 评审，给出5批/20任务、全部原范围及10项UI映射、Plan作者路径和40项补充验收。
- 核对当前生产调用关系、既有宿主控制 ADR、前端组件与原验收状态；没有修改生产代码、依赖、真实库或服务。
- 2026-11-01 原三个独立反例合跑：**8 passed / 2 failed，0.99s，vaultguard clean**。两个原预算问题仍复现。其他历史数字仅保留原日期，本轮未重跑全库、前端、浏览器、安装或性能。
- 编制阶段不算HUP-00退出：完整同源快照、全门基线与后续RED/GREEN仍由实施者完成。

复跑命令：

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q --tb=short -p vaultguard \
  docs/implementation/reviews/2026-10-31-h50-independent-probes.py \
  docs/implementation/reviews/2026-10-31-h50-recheck-probes.py \
  docs/implementation/reviews/2026-10-31-h50-budget-cap-probes.py
```

## 执行台账（历史实施声明，当前结论以上方独立复核为准）

| 任务 | 内容 | 补充AC | 状态 | RED/GREEN与证据 |
| --- | --- | --- | --- | --- |
| HUP-00 | 同源基线与能力盘点 | 01–02 | 已验证 | HEAD `e048c9e`；297 tracked 变更/261 untracked 的内容寻址快照（2078 文件，清单 sha256 `da0ab87a…62ce`），未改 index。原反例 **8 passed/2 failed**、H50 35 文件 **137 passed**（vaultguard clean）、前端 **1720 passed/21 failed**。证据：[evidence/hup/00-baseline](evidence/hup/00-baseline/README.md) |
| HUP-01 | 跨工作面未保存输入保护 | 03–04 | 已验证 | RED：新增 5 条浏览器 node 在旧实现 5/5 失败（无确认直接卸载）。GREEN：`npm --prefix frontend run test:browser -- material-navigation-guard.spec.ts material-acceptance.spec.ts` 11 passed；相关 Vitest 10 files/190 passed。实现：`materialEditCoordinator#hasDirtyActiveSection` + `ProjectShell#withMaterialGuard` 统一 5 条导航路径。证据：[01-02-summary](evidence/hup/01-02-summary.md) |
| HUP-02 | 显式渲染上限 | 05–06 | AC05已验证（2026-11-02定向复核） | 原separator测试由审查方纠正：10字节精确拒绝、12字节完整返回；原始归档不变。RED 1 failed/10 passed → GREEN 三份反例+完整review regression **38 passed**，vaultguard clean；未改生产或H50测试。见[更正记录](reviews/2026-11-02-hup-ac05-test-contract-correction.md) |
| HUP-03 | 生产身份/装配合同 | 07–08 | 已验证 | ADR 增 §9 生产装配挂载表 + §10 能力状态机；新增 `backend/agent_plan_capability.py` 与 `GET …/plans/capability`（只读、不迁移）。合同测试 `tests/test_hup_plan_contracts.py` 3 passed：关闭态 200 能力事实 + 409 控制面 + 普通会话照常 + 无 `plan_*` 表；schema 999 → `schema_unsupported`。H50 计划 HTTP/control 12 passed。**项目级开启入口仍在 HUP-08**（AC08 部分） |
| HUP-04 | 唯一宿主执行槽与guard/预算 | 09–10 | 已验证 | `AgentService.run_plan` 由 `AgentTaskHost.schedule_plan` 唯一驱动；`ApprovedPlanExecutor` 走 claim→manifest→CoreHarness（生产注入 typed meter + dispatch guard）→验收。e2e：3 步执行 3 次 Provider、accepted、completed、reserved=0/actual=3；重复调度零外调；额度 1 时第 2 步在 Provider 前拒绝（调用数=1）；registry 漂移在 claim 前拒绝（0 调用）。`tests/test_hup_plan_execution.py` 6 passed |
| HUP-05 | Step上下文与完整Provider请求门 | 11–12 | 已验证（受控 Provider） | manifest 在 Provider 前落库（浏览器/服务测试在首调用时 `step_context_manifests`=1）；章节正文与步骤说明以 user 材料进入；context_window=1200 时总请求超限在 Provider 前失败（0 调用、计划不完成）。整包 W−R−S 由现有 `CoreHarness` request_budget 执行 |
| HUP-06 | 三步产物与证据验收 | 13–14 | 已验证（受控 Provider） | 产物写入既有 artifact 存储（`planstep_*` 回合 + `artifact_staged`），作者可读；`plan.candidate_present` v1 只读 verifier；finalize 只在全部 accepted 后 completed；失败/取消落 Task 终态且不验收。浏览器可打开完整产物文本 |
| HUP-07 | 最小真实进程恢复 | 15–16 | 已验证（最小门） | 子进程在 Run 提交后、Task 结算前 `os._exit(9)`；新进程从 `run_plan→recover` 沿用原 Task/Run/binding 收敛，Provider 不再调用、产物补齐、计划 completed；再次恢复零执行。`tests/test_hup_plan_recovery.py` 1 passed。完整故障矩阵仍在 HUP-16 |
| HUP-08 | 作者入口/API/DTO/事件 | 17–18 | 已验证 | 能力读/启用/分页列表/创建/受限编辑 revision/控制/执行/步骤投影；模型拟候选；**Plan 控制变化投影进现有 session 流**（`plan_changed`，合成通知回合被时间线过滤），前端据通知重读 DTO，无 4s 主轮询（断线 15s 兜底）。合同 7 + draft 6 + 事件 1 passed |
| HUP-09 | 计划审阅编辑与批准UI | 19–20 | 已验证（受控 Provider） | slash「拟定执行计划」→ 候选 → 编辑（未批准=拒绝旧候选+新候选；已批准=replanning+新 revision）→ 批准并执行；批准前 API 断言零 claimed/零产物。`plan-authoring.spec.ts` 2 passed。AC20：planstep 产品回合 + 具体工具审批/checkpoint 恢复；批准前零落盘、批准后写入一次并完成；拒绝不重问；auto 直接执行。证据：[20-planstep-approval](evidence/hup/20-planstep-approval.md) |
| HUP-10 | 进度与执行控制UI | 21–22 | 已验证 | 状态/进度/暂停/恢复/取消/撤销/重规划按钮均接真实端点；浏览器“执行中→暂停（事件驱动）→取消→已取消”、暂停→重规划→新版本重审；真实进程重启后重连仍收事件。AC21：新增 `plan.candidate_min_chars` 生产判据、修复拒绝后 paused retry（自动恢复/claim TTL/recover/finalize/retried binding）；浏览器 rejected→重试→新 binding 通过。AC22：控制请求 15s 上限 → 未知状态 + 权威重读；纯函数/服务层 8 node + typecheck。证据：[21-retry-rejected](evidence/hup/21-retry-rejected.md)、[22-control-timeout](evidence/hup/22-control-timeout.md) |
| HUP-11 | 预算/产物/来源/证据UI | 23–24 | 已验证（受控 Provider） | 预算按单位显示 limit/mode（硬限制）/used/reserved/unknown/available，缺上限显示未知；产物完整文本可读；每步可展开“用了哪些来源”（source_id、必需/未使用原因、source_digest 前缀）；验收/批准绑定可展开 |
| HUP-12 | 响应式与工作面可见性 | 25–26 | 已验证 | UI-02/03/04/05/07 修复并有浏览器断言（390/1440）；内部控件矩形在容器内（不止根页面无横溢）。`ui-review-regressions.spec.ts` 7 passed（含 13） |
| HUP-13 | 样式/模型恢复/触控/文案 | 27–28 | 已验证 | UI-06 公共入口加载 HeroUI button CSS（冷启动按钮高度断言）；UI-08 失败卡「配置模型」；UI-09 粗指针 44px 命中区断言；UI-10 作者界面实现词清理（断言外观行） |
| HUP-14 | MCP/Skills扩展与生命周期 | 29–30 | 已验证 | 既有 184 passed（真实 stdio/loopback；close 无孤儿、双 scope 互不误关、撤权/漂移零派发、receipt 复用）；Plan 自有部署每次运行关闭且幂等、可重建。AC30 补口：Plan 步骤在 `harness.run` 前接入项目借用 MCP manager，真实 stdio 回显进入步骤下一轮模型输入，步骤后 runtime 仍 live；同批 171 passed。证据：[14-17-original-scope](evidence/hup/14-17-original-scope.md) |
| HUP-15 | child/旧根/辅助retry统一计量 | 31–32 | 已验证 | 路线 A 收紧版：typed 预算为宿主基础能力、Plan 开关独立；普通主请求/摘要/transport retry 共用 async `_RootRequestBudgetGuard`，普通工具按 `dispatches` 计量，语义路由决策绑同一根账（额度用尽零请求），child 划拨为 typed reservation 并按实际结算。10 项新 node + 1M 重启节点 + 16 个 H50 预算节点通过；广域 1499 passed/4 已知失败。租约回归先修复（提前 heartbeat + 30s 窗口），并修复“父挂起前取消的孩子永不唤醒”与“终态补结算把释放记成 settled”两处真实缺口。证据：[15-unified-budget](evidence/hup/15-unified-budget.md) |
| HUP-16 | 完整跨进程故障矩阵 | 33–34 | 已验证 | 既有 61 passed + 本轮真实进程窗口：Run 提交/Task 结算前、manifest 提交前、预算 settle 前、**A settled/B unknown/C unstarted**（`test_hup_plan_recovery.py` 4 passed）；远端写-receipt/outbox 投递由 H50 既有 outbox/entered 节点覆盖 |
| HUP-17 | 数据生命周期/安装/桌面 | 35–36 | 已验证（本机；安装器外部未跑） | 生命周期 **62 passed**；wheel verify + ha00/ha01/ymc + docker config + desktop **69 passed**；frozen sidecar **Plan 短闭环通过**（并修复 dist-info 缺失缺陷）。macOS/Windows 安装器与 Docker 实机未跑，单列外部条件 |
| HUP-18 | 完整回归/性能/视觉验收 | 37–38 | 已验证（AC37 归因到 2026-11-01 检查点） | Python **5277/40/19/0 deselected**（`18-gates/python-full-final-nodeselect.log`；40 = 已知 41 条减去 1 条已修的字段契约 node，0 条新增；skills 挂起 node 已通过，全量不再 deselect）；前端 **1730/20**（基线同集 + 新增 node 全绿）；浏览器全量 **232/21/2**（`18-gates/browser-full-final6.log`；本轮 7 spec 全绿，21 条逐 node 见 [51-browser-disposition](evidence/hup/51-browser-disposition.md)）；desktop 69；P06 **两窗口安静门有效**；6 张视觉截图 + 窄屏帧率截图；`accessibility` 6 + `contrast-tiers` 1。AC38 补 child 批次形状与两视口帧率（p95 16.8ms），JSON 留证；AC37 用 HEAD `e048c9e` 逐 node 对照：32 条实施前既有、5 条 HEAD 通过（未提交发布/品牌资产差异）、1 条 fixture skip/缺陷、2 条后来新增；无无法归因的运行时回归。证据：[38-child-shape-frame-rate](evidence/hup/38-child-shape-frame-rate.md)、[37-attribution](evidence/hup/37-attribution.md) |
| HUP-19 | 文档与作者交付 | 39–40 | 已验证 | 新增 [作者操作说明](hup-author-guide.md) 与 [HUP-18 门禁/失败分类](evidence/hup/18-gates/README.md)；计划/交接/索引/progress/AC/rebuild-progress 已同步；最终分项结论见交付报告 |

## 最终收口（2026-11-02实施记录，相关项已由上方复核重新打开）

| 项 | 结果 | 证据 |
| --- | --- | --- |
| AC31/32 统一预算 | 已完成 | [15-unified-budget](evidence/hup/15-unified-budget.md) |
| AC20 计划步骤具体工具审批 | 已完成 | [20-planstep-approval](evidence/hup/20-planstep-approval.md) |
| AC21 rejected→retry | 已完成 | [21-retry-rejected](evidence/hup/21-retry-rejected.md) |
| AC22 控制请求超时 | 已完成 | [22-control-timeout](evidence/hup/22-control-timeout.md) |
| AC30 Plan 内借用 MCP | 已完成 | [14-17-original-scope](evidence/hup/14-17-original-scope.md) |
| AC37 失败归因 | 已完成（到 2026-11-01 检查点） | [37-attribution](evidence/hup/37-attribution.md) |
| AC38 child/帧率 | 已完成 | [38-child-shape-frame-rate](evidence/hup/38-child-shape-frame-rate.md) |

**外部/未跑（不标绿）**

- 真实 Provider canary：作者授权门；本轮未跑，环境不足不替代。
- macOS/Windows 安装器与 Docker 实机：未在本机跑；安装器为未签名测试构建。
- 原 H50 54 项：按 [原验收表](harness-0.5.0a1-acceptance.md) 的 2026-11-02 逐项状态与
  `R-H50-05` 历史记录；仍有部分通过/外部未跑项（AC51/54 等），不统一改绿。
- 已提交 fixture 的绝对路径缺陷（2 个 Python node）如实保留，未擅自重生成证据。
- 实施前（HUP-01 之前）字节不可恢复；失败归因只到 2026-11-01 检查点。

## 每阶段必须追加## 每阶段必须追加

日期/当前源码摘要 → 本阶段目标和真实生产入口 → RED node与观察 → 实际改动 → GREEN与关联回归完整命令 → 原54/新40对应AC → 本机/平台/真实服务边界 → 阻塞和下一项。

已验证必须注明持久事务/HTTP/Provider/工具/浏览器/OS进程中的实际边界；“新增了class/参数/测试mock”不等于生产接入。只有原54和新增40逐项有证据后，才可对综合功能下完成结论；发布、性能与真实模型质量分别判断。

## 编制产物自检

- `scripts/docs_anchor_check.py` 对四份新文档：3 个源码符号锚点，3/3 OK。
- 结构检查：HUP-00–19 连续20项、HUP-AC01–40连续40项；四份文档相对链接目标存在，行尾空白检查通过。
- 本轮涉及文档路径 `git diff --check` 通过。新文档的内容结构/链接检查独立执行，未用 Git 对未跟踪文件的忽略行为冒充检查。
- 这些是文档自检，不代表计划中的生产功能已实施或原54/补充40验收已通过。

## 2026-11-01 检查点暂停说明复核（范围/证据口径，未复验全部实现）

实施方说明目标在可交付检查点手动设为paused；本轮不修改目标系统。当前验收表26行声称已验证、14行部分通过，不等于独立接受26项或M2/UI已完成。续做范围已在原计划：AC32统一计量继续；SSE按HUP-08复用现有session流，不新增Plan流；HUP-16组合故障全部补齐。其余部分项亦需继续，环境/平台/未授权真实质量分开记录。AC31单一预算权威应结合AC32缺口重查；Python40失败无同源逐node证据，归因未完成；HUP-00的hash清单不能代替可恢复源码快照。

具体核对、剩余14项、环境边界与可复制DeepSeek续做指令见[检查点复核](reviews/2026-11-01-hup-checkpoint-continuation.md)。本轮仅阅读文档/部分当前源码并补充交接，未跑运行时套件、未修改生产实现，不覆盖实施方各条历史证据。

## 2026-11-01 AC31/32回退后的结构路线决定（未实施）

据实施方说明，async TypedRootBudget迁移触发原1M重启节点lease冲突后整体回退，目标现为blocked；本轮不修改该目标系统，也未复跑其1455项结果。选择同库A的解耦版本：现有发行物公开构造支持typed budgets开启、orchestration关闭，本轮临时库实测无plan表（18张基础/预算表，tasks/runs存在）。不需先建第二数据库或新port；宿主封装需解除对两个开关的错误耦合，Plan仍默认关闭。

代码核对发现heartbeat当前在准备阶段完成后才启动；新增await可能暴露准备期续租空窗，属于待确定性验证的候选原因。先修claim到结算的lease生命周期及句柄/短事务，再逐类接回计量。允许真实planstep产品turn/attempt承载现有具体审批/checkpoint并恢复原Step，不创建第二执行权威。完整决定、边界和退出门见[结构路线决定](reviews/2026-11-01-hup-budget-lease-approval-decision.md)，探针见[evidence](evidence/hup/route-decision/typed-without-plan-schema.json)。本轮未改生产源码、依赖或真实vault。

## 2026-11-02 AC05测试合同更正（审查方实际执行）

原反例漏掉required超限的合法拒绝路径，“原字节不变且全绿”与产品硬上限无法同时成立。选择局部修正原反例；现精确断言拒绝码并验证12字节等值成功，不采用泛捕获异常。原始归档SHA256仍为fda6253b…3841；生产step_execution和H50 review regression字节不变。RED 1 failed/10 passed（9.13s）→ GREEN 38 passed（2.05s），vaultguard clean。新补丁/核对JSON已保存，明确计划和AC05允许本次局部测试纠正，其余测试不得改弱。

见[更正决定与续做说明](reviews/2026-11-02-hup-ac05-test-contract-correction.md)。只解除本条冲突，不独立认可其余39项或M2/UI整体通过；AC51/54继续按真实布局、失败签名与门禁收口。未操作目标系统、未跑全量或真实服务、未提交推送。

## 2026-11-03 独立复核 5 项缺陷收口（R-HUP-01…05 + 布局合同，未提交）

**当前源码摘要**：HEAD `e048c9ea23ffa625a6d0272f69359bbc62190e14` + 本工作树；本次改动的
8 个文件（6 生产 + 1 回归 + 1 浏览器判据）逐文件 sha256 汇总
`sha256:62bd1ca20c24c53477bf381bd0e400784cd391a94e3eba7e4bd4d22ae3867b8f`。完整记录见
[复核修复记录](reviews/2026-11-02-hup-review-fixes.md)。

**目标与真实入口**：修复 [2026-11-02 独立复核](reviews/2026-11-02-hup-independent-review.md)
判定必须修的 4 个 P1 + 1 个 P2，并记录首页/会话布局合同。入口仍是 `AgentService.run_plan`、
`TypedBudgetLedger`/`ToolDispatchMeter`、`AgentStore.claim_attempt` 与正式 `frontend/dist` 浏览器门。

**RED**：复核反例 `docs/implementation/reviews/2026-11-02-hup-independent-probes.py`
**6 failed / 1 passed**：占槽仍派发（1 次 scripted transport）、第二次审批 `KeyError`、
`ensure_policy` 吞掉 request 降限、settled reservation 重授权（handler 2 次 / actual 1）、
unknown 余额多报；窄屏 126px 为动画中间帧，首页 281.36px vs 会话 24px 为未记录的合同冲突。

**实际改动**：
- R01 准入前置：`begin_planstep_turn` 先建 planstep 回合并 `claim_attempt`，失败抛
  `PlanStepExecutionUnavailable`；`_run_step` 返回 `deferred`（零 Provider/工具、不建 binding/run），
  槽位释放后同一 revision/step 推进；取消与两 Plan 竞争均显式等待/拒绝。
- R02 二次挂起：`_PlanStepRunner.resume` 走 `persist_planstep_suspension` 耐久写本次 attempt 的
  pending/checkpoint；`admit_planstep_resume` 在恢复前重新占槽；计划 holder 改为命名空间稳定身份，
  重启后批准可沿原 Step/Run 恢复。
- R03 按单位合并 policy：request/dispatches 升降都生效，token 只升不降；合并后全量 CAS；版本由合并限额 + 变更序号派生（回到旧额度不撞不可复用版本），
  保留旧 token 上限时在变更 reason 里显式记账。
- R04 `ToolDispatchMeter` 采用与模型派发同一判据：只有 `reserved` + 持久 `dispatch_authorized`
  CAS 才授权，settled/unknown/released 重放零 handler 调用。
- R05 `balance.available` 扣除 `unknown`；不改变存储仍拒绝下一笔。
- UI：`reading-column.spec.ts` 用“几何连续 3 帧一致”等最终状态（不删断言/不固定等待）；
  首页 hero 构图 vs 会话贴底的合同写进修复记录并改判据（首页距底 >100 且起步卡在其下，
  会话 16–24px 保留）。

**GREEN 与回归**：
- 复核反例 **7 passed**；新增 `tests/test_hup_review_2026_11_02.py` **14 passed**；
- 全部 H50/HUP + 三份历史反例 + 本轮反例 **228 passed**（32.84s，vaultguard clean）；
- lease/1M 重启节点 **2 passed**（22.97s）；共享准入 `tests/test_agent_admission.py` **20 passed**；
- 前端 typecheck/build 通过；7 spec 浏览器门 **30 passed / 0 failed**（复核时 28/2）。
- 全量 Python **5291 passed / 40 failed / 19 skipped**（fresh `PYTHONPYCACHEPREFIX`，561.77s）：
  40 与历史基线逐条重合，增量 14 = 本轮新增回归；抽样 12 条在 HEAD 干净 worktree 同样失败，
  属既有基线（品牌/版本、fixture 绝对路径、上游样本缺失、事件序列 drift 等），不是本轮引入。
  首次沿用树内 `__pycache__` 时为 41 failed，差值来自指向旧 checkout 的 stale pyc 子进程，
  说明测量前必须先换全新 pycache 前缀。

**AC 对应**：R01→HUP-04/AC09（关联 AC10/20）；R02→HUP-09/AC20/22；R03→HUP-15/AC31（原 H50-AC26）；
R04/R05→HUP-15/AC32（关联 H50 replay/unknown）；UI→AC28/37、原 AC51/54 的布局合同部分。
不把 AC05 或 38/40 整体改绿；AC51/54 其余逐 node 失败仍按原归因保留。

**边界**：真实 Provider canary、作者 MCP、签名/公证、安装器/desktop/性能门未跑；未迁移真实 vault、
未提交/推送、未改首页设计。下一项：按原方案完成广域门与逐 node 同源归因（清理 stale pyc 后重测全量）。

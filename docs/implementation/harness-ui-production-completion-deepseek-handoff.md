# 给 DeepSeek：Harness 生产闭环与 UI 综合实施

2026-11-02当前续做：[AC05原反例更正已由审查方执行并定向验证](reviews/2026-11-02-hup-ac05-test-contract-correction.md)。只修一条测试，精确拒绝码+12字节等值成功，原始归档/生产/H50回归字节保留；原文件不变要求对该node明确修订。不必再次询问1或3，继续AC51/54与真实布局等未完项，整体不提前标绿。

最新结构路线（2026-11-01）：[预算/租约/Plan步骤审批决定](reviews/2026-11-01-hup-budget-lease-approval-decision.md)。选同库A的解耦版本（typed预算开启、Plan仍可关闭），先修准备期lease维护再迁移计量；允许真实planstep回合/attempt承载既有具体审批与原Step恢复。本注只给续做依据，不操作目标状态。

检查点续做依据（2026-11-01）：[暂停说明复核与可复制续做指令](reviews/2026-11-01-hup-checkpoint-continuation.md)。AC32继续、SSE复用现有session流、组合故障补齐；外部环境/未授权真实服务单列。目标paused不等于AC全部完成，本注不修改目标状态。

日期：2026-11-02。状态：**38 项补充验收已验证 / 2 项部分通过（AC28 响应式回归、AC37 归因未闭）；AC05 已按作者批准方案 1 更正原反例；原 H50 54 项按各自验收表记录**。唯一当前执行入口：[完整计划 HUP-00–19](../superpowers/plans/2026-11-01-harness-ui-production-completion-deepseek-plan.md)。原 H50 54 项合同继续约束，新 [40 项补充验收](harness-ui-production-completion-acceptance.md)不能替换它。

可直接复制下面的内容：

---

请接续当前 Yanxu Story 工作树，实施 `docs/superpowers/plans/2026-11-01-harness-ui-production-completion-deepseek-plan.md` 的 HUP-00–19。先读 AGENTS.md、RTK.md、PRODUCT.md、计划及配套 acceptance/progress，再读原 H50 方案、第三次独立复验、2026-11-01 下一步和全面 UI 评审。当前已有大量未提交/未跟踪修改，必须保留，不 reset、不恢复旧 UI、不改变用户 index。

当前正式 yanxu_harness 0.5.0a1 升版已有聚焦证据，不降级重做、不改冻结副本。本计划编制时三份原独立反例重跑 **8 passed / 2 failed**：显式 max_bytes=10 仍输出12字节；max_tokens=40、optional 在前时最终估算56。先关闭这两项，原反例不能改弱或靠抬高返回 budget 转绿；已修退款三态、终态与持久去重全部保留。

同时优先处理 UI-01：人物简介未保存后切图谱会静默丢字。先写真实跨工作面失败浏览器测试，再统一接现有保存/保留草稿/放弃/取消，保存失败或 unknown 不离开。

按依赖继续真实 Plan 后端：批准当前 revision → 同事务 binding/Task/INITIAL/claim/fence/outbox → 现有 AgentService/AgentTaskHost/CoreHarness → 实际执行 guard/typed 预算/Step 上下文 → 原工具网关 → 持久可读产物 → 只读证据验收 → 后继 → finalize。不要另开裸 Core loop、第二 worker 或在测试中手工 complete_task/accept_step 冒充产品。生产构造实际注入 meter/guard；完整 Provider body 经现有 ContextController 与 W−R−S 最终预算门，manifest/digest 请求前耐久关联。

用临时 scripted Provider 从真实服务入口完成“读选定资料→待审提纲/草稿→核对来源与结构”的三步链，并通过 Run 提交后 Task 结算前的真实进程退出恢复门。测试只替换传输，调度/预算/网关/存储/验收走真实代码。

随后在现有任务对话实现完整作者路径：加号/slash「拟定执行计划」→ 候选审阅与安全编辑 → 批准此版本/拒绝 → 步骤进度 → 暂停/恢复/取消/撤销/重规划/合法 retry → 产物、预算、来源与验收证据。计划批准与文稿/MCP 等具体批准分开；普通发送和离线手写不强制 Plan。所有状态来自持久事实，unknown/inconclusive 不提供普通重试，不凭模型文字显示完成。复用单 session SSE、现有组件/文稿，不另建控制台。

完整修复 UI 评审十项：未保存资料保护、首页输入/发送越界、全屏文稿挡设置、事实表单溢出、手机正文仅78px、按钮 CSS 依赖访问顺序、外观选项裁切、未配置模型的有效恢复入口、触控范围、内部实现文案。390–1600px、浅深色、冷启动/刷新、键盘/减弱动效都要实测；断言内部控件矩形，不能只看根页面无横溢。

不要在三步演示或 UI 卡片完成后结束。继续原范围：真实 MCP/Skills 冻结装配与 owned/borrowed、child grant 与旧根唯一预算、摘要/决策/Provider retry/工具实际计量、临时远端写后 receipt 前崩溃、A settled/B unknown/C unstarted、双进程/fence/outbox/reconcile、备份恢复删除与格式拒绝、base/extra 树外安装、frozen sidecar/平台及性能/全量回归。

每个行为修改先 RED→最小实现→GREEN→相关回归，按批更新专项 progress、补充40 AC、原54 AC、rebuild-progress。失败逐 node 分类，修过时定位时保留功能断言，不删测试/宽放上限/deselect 凑绿。每项完成给真实生产调用者与当次证据，而不只给测试数量。按计划持续完成，不在每批结束反复询问是否继续。

允许临时 Provider 传输替身和临时 stdio/loopback 服务；它们不能替代真实模型质量或作者服务验收。不得调用付费 Provider、作者现有 MCP、读取秘密/真实故事、迁移真实 vault、重启作者服务、提交推送或发布。若公开 API 真有硬缺口，给最小复现和受阻 AC，保持相关能力关闭，继续不依赖它的 UI/测试工作。最终分别报告 M1、M2、UI、安装平台、性能与真实模型质量；失败/阻塞/未跑如实列出。

---

验收文件：

- [补充40项](harness-ui-production-completion-acceptance.md)
- [原54项](harness-0.5.0a1-acceptance.md)
- [本轮任务进度](harness-ui-production-completion-progress.md)
- [UI原始发现及截图](reviews/2026-11-01-ui-comprehensive-review.md)

---

## 最终分项结论（2026-11-02）

- **新增 40 项补充验收：38/40 已验证，AC28/AC37 部分通过**（HEAD 浏览器基线证明 reading-column 等为 HUP 期间真实回归），每项在 [acceptance](harness-ui-production-completion-acceptance.md)
  有 node/命令/结果/边界与 evidence 链接；本轮收口 AC20/21/22/30/31/32/37/38。
- **HUP-00–19：除 AC05 的原反例合同冲突外均落地**；最终 Python 全量 **5277 passed / 40 failed / 19 skipped / 0 deselected**（`18-gates/python-full-final-nodeselect.log`）
  （40 = 已知 41 条减去 1 条已修 node，0 新增；skills 自身挂起 node 按既有口径 deselected）。
  前端 **1730/20**（与基线 21 个失败 node 完全相同）；浏览器全量 **232/21/2**（`18-gates/browser-full-final6.log`，21 条逐 node 见 `51-browser-disposition.md`）；
  desktop **69 passed**；`docker compose config` 通过；docs anchor 的 27 项既有问题未新增。
- **M1（0.5.0a1 制品兼容）**：沿用已证明结论，未重做、未改冻结 vendor 副本。
- **M2（预算/租约/Plan 执行）**：typed 根账成为普通回合/摘要/决策/工具/child 划拨唯一权威；
  1M CJK 重启节点、租约生命周期、planstep 恢复均通过。**独立 M2 整体结论仍以
  [原 H50 验收表](harness-0.5.0a1-acceptance.md) 为准**：该表已补 2026-11-02 逐项状态；AC26/31 已实现并留证，
  仍有 AC51/54 等部分通过/外部未跑项，未统一改绿。
- **UI**：新 40 项中的 UI 条目全部验证；全量浏览器 **232/21/2**（21 条逐 node 处置见 `51-browser-disposition.md`），本轮新增/修改 spec 全绿。
- **平台安装**：macOS/Windows 安装器、Docker 实机构建**未跑**；安装器是未签名测试构建，
  不据本机结果外推。
- **性能**：P06 两窗口安静门有效（零延迟首事件 p50 38.68ms/整回合 88.02ms；≥250ms 交付 p50 352.1ms）；
  child 批次形状 p50 235.2ms（n=3）；1600×960 计划执行 rAF p95 16.8ms、390×844 空闲 p95 16.8ms。
- **真实模型质量**：`scripts/p10_provider_canary.py` 为作者授权门，**本轮未跑**；credential/网络不足
  如实记为环境阻塞，未用替身冒充。
- **已知失败/缺陷**：Python 40 条为检查点已存在的失败集（其中 2 条是已提交 fixture 残留绝对路径的真实缺陷，
  本表登记未擅自重生成证据）；前端 21 条为既有设计/UI 签名集；实施前字节不可恢复，归因只到
  2026-11-01 检查点（[37-attribution](evidence/hup/37-attribution.md)）。


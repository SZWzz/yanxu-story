# Harness 0.5.0a1：交给 DeepSeek 的实施指令

2026-11-01 当前交接入口：[综合实施指令](harness-ui-production-completion-deepseek-handoff.md)与[完整计划](../superpowers/plans/2026-11-01-harness-ui-production-completion-deepseek-plan.md)。本页保留原H50交接历史，不作为最新任务顺序；原54项合同继续有效。

2026-11-01接续请先读[当前下一步与可复制指令](harness-0.5.0a1-next-steps-2026-11-01.md)：已采用0.5.0a1，不重复执行历史升版；两个预算反例仍失败，收口后优先完成R05生产闭环。以下为原任务范围，不以历史“待实施”覆盖当前证据。

日期：2026-10-30（Asia/Shanghai）。状态：**待实施**。
唯一专项方案：[H50-00–H50-14](../superpowers/plans/2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md)。
配套：[评估](harness-0.5.0a1-assessment.md)、[进度与发现](harness-0.5.0a1-progress.md)、[54 项验收](harness-0.5.0a1-acceptance.md)。

以下内容可以直接复制给 DeepSeek：

> 请实施 `docs/superpowers/plans/2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md` 的 H50-00–H50-14，完成 Yanxu 唯一 Harness 从 0.3.0a1 升到正式 0.5.0a1，并接通扩展部署、执行绑定、typed 共享预算、Step context、作者可审阅 Plan/DAG 与现有 Timeline。先读根 AGENTS.md/RTK.md、完整方案和配套 progress/AC；有 .codegraph 时先 CodeGraph。保留全部既有未提交/未跟踪内容，不 reset、不覆盖原树、不操作用户 index。
>
> 先做当前工作树基线，再做 M1 兼容升级，最后做 M2 产品接入。只换 wheel、跑上游示例或展示计划卡都不是全部完成。正式 wheel SHA256 应为 `7628bdf6d6133855289d616f1b07ed4e2257a0b80d24248b5536fe5a2efad5ee`，来源提交 `c6f8dca24b435c3ee7bab5802c3b1a02b7b0f712`；从正式 PyPI/Release 重新核对。同步 vendor/provenance/pin、基础及 MCP extra/hash lock、版本守卫和安装/桌面路径；不修改 site-packages 或 packages/agent-harness 冻结源码实现新功能，不现场重建另一份同版本 wheel。
>
> 前置评估的 35 项宿主端口/双路径通过和 187/188 Core 通过只是历史隔离证据。唯一已知 Core 失败是启动前取消后还索引工具结果；新版应零模型/工具派发，改成真实入口计数及显式取消终态验证，保留已经声明后的逐调用结果。不可恢复取消后的模型调用凑绿，不可删取消或恢复保护。
>
> 按方案选定“宿主控制存储公开 port 适配 + 当前 CoreHarness 执行”。Plan admission 的 binding/Task/INITIAL/claim/fence/outbox/计数必须在项目 agent.sqlite3 的同一 connection/transaction 提交；不能开第二 control.db 镜像任务，也不并排启动 LocalWorker/DefaultHarness 争同一执行。复用包公开类型、规范化、预算/context/验收构件；Core hooks 必须补足原装配的耐久语义。先在 H50-03 写清各 port 方法、身份映射和 ADR；公开能力不足时记录最小复现与受阻项，不用私有 mixin 或自造成功绕过。
>
> 当前 MCP 和只读子任务已经有宿主实现，按当前代码/验收复用，别照旧计划里的待实施文字重做。扩展装配必须保留动态 schema、validator、effects、preview、MCP grant/原 dispatch_guard 和资源所有权。部署绑定来自真实宿主配置与可信 principal；真实模型/工具派发前以及异步预算返回后重查撤权/取消。receipt 重放只读回原证据，不再跑 handler。
>
> 共享预算必须只有一个权威 reservation，同时覆盖 Plan/Task-root/child grant；先迁移或映射旧根子额度，再关掉重复扣费路径。主模型、摘要、决策、transport retry、工具入口全部计量；每个真实 retry 有稳定新请求身份，cache/receipt replay 零重计。未知消耗继续占额；handler_entered 缺证据不能退款。tokens/cost 没有可信硬上界就不声称硬限制，usage 缺失不填零；replan/retry/recovery 不刷新额度或绝对期限。
>
> Step materials 通过服务端 source adapter 解析/recheck 项目、POV、故事时点、版本与原文引用，仅取当前 Step 和选定直接前驱 accepted 结果。required 越权/变化/缺失/超限在 Provider 前拒绝，manifest/rendered digest 先持久提交再发送；实际 Provider body 对照。保留 W-R-S、完整原文归档和上下文圆环口径；候选资料不变成 system 权限。
>
> 模型只产生待审 Plan 候选；作者批准绑定完整 revision/envelope，计划修改或重规划重新审阅。计划批准不替代章节正典或外部 MCP 的具体审批，普通对话不强制建计划。Task completed 不是 Step accepted；证据缺失/unknown/源变化是 inconclusive，不能解锁后继。verifier 只读且不发模型或 shell；模型审校应作为普通受预算步骤，文学质量不靠字段存在自证。暂停/撤权关闭新准入，重规划等待旧执行静止和 unknown 结算。
>
> 每阶段先 RED 再最小实现 GREEN，使用临时 vault、临时用户配置、哨兵秘密、scripted provider 和真 stdio/loopback 服务。跨进程 os._exit 覆盖实际入口后的崩溃窗口；不能只循环 charge 或手填数据库证明真实调用恢复。核对 A已结算/B未知/C未发、双进程 claim/恢复、outbox重投、manifest提交失败、receipt与预算结算期间取消。HTTP/DTO/现有 UI 和重启后重读必须连通。
>
> 按 H50-AC01–54 填真实 node/命令/结果，并持续更新 progress 与 rebuild-progress。跑当前全量 Python、前端 typecheck/test/build/browser、base/extra树外安装、数据生命周期和桌面sidecar/smoke门禁；既有失败逐 node 同源对照，skip/平台/环境/性能/真实模型未验如实列出，不能借旧数字宣布全绿。
>
> 不运行真实付费 Provider 或作者现有 MCP，不读取真实秘密/正文，不迁移真实 vault，不重启作者正在运行的服务，不提交/推送/发布。方案内的可逆实现选择自行推进；出现单一权威/原子性/审批/公开接口无法满足时记录具体阻塞并停止依赖工作，其他可做项继续。最后分别报告 M1 兼容升级、M2 功能验收与发布就绪状态；没有证据的项保持待验收。

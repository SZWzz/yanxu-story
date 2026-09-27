# 原 B05 重新盘点与去重台账

日期：2026-09-25。范围：旧 B05-01…05、当前 backend/frontend 相关实现、P/F/K/R/M 计划。**本次是静态盘点，不是产品验收；未运行测试或真实 Provider。** “已有实现”不等于本轮通过，“未找到完整链路”也不等于全仓不存在任何相关代码。

新排期 **F → K → R → N → M**。旧 B05 不整套恢复执行；[新 N01–N10 计划](../superpowers/plans/2026-09-25-backend-capabilities-qwen-plan.md)承接剩余能力，K/R 继续负责已安排范围，M 负责最终体验收尾。

## 1. 逐项处置

| 旧项/要求 | 当前证据与限制 | 处置与唯一主责 |
| --- | --- | --- |
| B05-01 会话、持久历史、跨重启继续 | `agent_store.py#create_session`、history envelope、checkpoint/interaction 恢复已存在；会话历史存在不等于多会话任务目标与决定摘要完整 | 原能力保留；N02 补多目标任务与跨会话关联，N03 补任务控制 |
| 多章/多文件目标 | create_session 有单 chapter_id 和 context_json；本轮未确认显式多目标任务项及版本绑定全链路 | N02；不是把 ID 数组塞进任意 context 就算完成 |
| 持久目标、决定与摘要 | 会话标题、记忆/历史已有；未确认任务级决定清单、摘要版本及来源失效协议 | N02；复用 K 来源与记忆边界 |
| 成果版本/比较/应用 | `AgentStore.revise_artifact/list_artifacts`、artifact_version/supersedes/base_fingerprint，`Artifacts.tsx` 对比与应用已有 | 不重建；N04 只补跨回合/任务的谱系可见性、失败/重试来源和用量关联 |
| 分批执行、安全暂停继续 | attempt lease、cancel、审批 suspend/resume 已有；未确认作者主动暂停的任务级多项进度协议 | N03；审批等待、暂停、取消、unknown 四者分开 |
| 重试/归档/保留 | `create_retry_attempt`、session metadata/archived、usage 已有 | N04 补来源与成本语义，N07 独立事件保留；归档不等于删除审计 |
| B05-02 时间/POV/计划/正典/失效 | K02–K07 已明确规划这些语义，K10 有集成验收；不是当前已经全部实现 | K 主责；N 不建第二套过滤/上下文机制 |
| 中文小说评测 | K 第 7 节已列同名、时点、误解、计划、长章、来源/预算等夹具与硬指标；别名/否定/回忆的逐条覆盖及可重复评测报告需核对 | K 交付基本语义；N08 核销并只补漏项/报告工具 |
| 真实模型写作质量 | P canary 有既有作者裁定；K10 将真实质量单列 | N08/N10 只记录授权与实测状态，不把授权前置到其他确定性实现 |
| B05-03 lease/取消/超时 | Agent attempt/operation lease、heartbeat、unknown/reconcile；story_jobs 的 claim/heartbeat/cancel/retry；provider timeout 已有 | 复用；N05 检查统一 admission/限额/取消链，不新建平行 job 引擎 |
| 项目/会话限额、背压、公平调度 | `_schedule_queued_attempts` 遍历 queued 并 schedule；本轮未确认统一持久容量判据及公平性 | N05；需排查其他入口后再定缺口 |
| 有界载荷与秘密保护 | `agent_limits.py#bounded_value/redact_secrets`、Provider snapshot、SSE queue maxsize=1000、event limit≤500 已有 | 保留；N05 核限额覆盖和单位，N06 核诊断泄露。serialized_size 当前为序列化字符数，不能当 UTF-8 字节数 |
| trace、耗时、usage、恢复次数、费用 | run/turn/attempt/operation 身份及 `run_usage` 持久投影已有；未确认统一 trace 报告与版本化估价全链路 | N06，不重造现有身份。缺 usage/价格用 unknown/null |
| durable event 保留/压缩、cursor 失效、snapshot 重建 | `list_events` 有 sequence 分页，`get_timeline` 有当前窗口；分页限制不是磁盘保留策略，未确认压缩及游标过期握手 | N07；客户端和服务端同时实现后才允许清理 |
| 多 worker | 有持久 lease 不等于跨进程调度/取消/SSE 全链路受支持 | N05 专项实测后按证据声明，默认仍单 worker；不增加分布式基础设施 |
| B05-04 API/生命周期/兼容 | R02/R03/R08 已安排装配、路由、契约、兼容与 wheel | 全部归 R。N 仅验证新增能力服从 R 边界 |
| B05-05 安装/资源位置 | `backend/cli.py`、`p10_install_start_proof.py`、release/bootstrap 测试已有；R08 负责迁包后安装证明 | R 主责，N09 验证新增能力安装与升级，不重新修已交付 CLI |
| 升级前备份、失败恢复、降级检查 | `StoryStateStore` 已拒绝高于支持版本的 schema，backup/restore 已有；不能据此宣称迁移前只读预检/全 vault 恢复/降级全过程已完成 | N09，尤其核对检查发生前是否已有写盘副作用 |
| 脱敏诊断命令 | CLI 当前主要为启动与资源提示；本轮未确认统一只读诊断出口 | N06 提供诊断数据，N09 接入安装版命令 |
| 固定大负载 | P 有性能仪器，K 有 60 章/长章/多档知识量，F/M 有 UI 门禁 | N09 补 1000 文件/多项目/长历史/并发与资源增长，复用已有量具和预算 |
| Docker/发布/旧数据/真实 Provider | compose config、canary 与 fixture 各有既有记录，不能合并成全面通过 | R 验迁移兼容；N10 验新增能力发布；M 再做最终交互/离线交付 |

## 2. 后续验收规则

N01 在 R09 的最终 HEAD 上重新逐格更新状态：已有且本次通过／已有但回归失败／前置阶段负责／剩余待实现／环境阻塞。每格必须有当前符号或测试证据，不沿用本表推断为已完成。

新增任务项/摘要/限额/事件快照等数据必须纳入项目备份、恢复、删除、秘密检查和 schema 兼容。不能在名为“补齐”的阶段破坏作者授权、单工具网关、唯一模型循环、operation/CAS/unknown 或 K 的时点/认知范围。

旧 B05 的五项均已找到去向；未来新增要求另记，不继续往旧 0.5.0 版本壳里追加。

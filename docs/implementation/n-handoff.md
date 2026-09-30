# N10 → M 交接草案

更新：2026-10-01。状态：**N10 已验收通过；交接材料齐备，M 尚未启动**。最终代码的 P06 A long-turn P95 两次低于固定 80 ms，P06 B 正文 delta P95 低于 50 ms；其余强制门及复验见 [n-acceptance.md](n-acceptance.md)。

## 已交付能力与关键边界

| 领域 | 当前交付事实 | M 接手时必须保留 |
| --- | --- | --- |
| 持久数据 | Story schema v2；Agent schema v9。task/item/batch、session link、summary/decision、attempt usage、artifact lineage/apply 证据、event epoch/watermark/snapshot 均在现有 project SQLite 边界内，纳入 backup/restore/delete。 | 所有查询按服务端解析的 `project_id` 限定。费用没有显式 price version 时继续报告未知。 |
| 多目标执行 | N03 batch 按 ordinal 串行，durable pause 与 CAS resume；重启后不会自动续跑可能有副作用的执行；作者显式恢复。 | 不另造模型循环、worker 或并行 runtime；`outcome_unknown` 不得伪装成失败或成功。 |
| 容量与进程 | 默认全局/项目/Agent session running slots 为 **1/1/1**；混合队列上限 **200/50/32**；执行 JSON payload 上限 **512 KiB UTF-8**。仅支持单 StoryIDE 进程、单 Uvicorn worker。 | SQLite 跨进程 claim 保护不等于多 worker 全链路支持；不在 UI 中隐去容量拒绝。 |
| 事件恢复 | event replay 上限 **1,000 回合 / 10 MiB UTF-8**；SSE opaque cursor 绑定 project/session/epoch/sequence。自动事件清理关闭；活动回合、审批、unknown 与 operation audit 必须保留。 | 保留 epoch、游标、快照、watermark 和清理事务的原子性；快照过限要显式失败，不能截断成功。 |
| 生成成果 | 模型草稿、方向、提纲、审阅和修订结果保持 staged/reviewable；append/apply 需绑定目标版本与 fingerprint，并由作者明确确认。Story Commit 仍由现有作者流程独立创建。 | M 的审稿和逐段接受不能隐式定稿、写正典或绕过版本复核。 |
| 升级与恢复 | diagnose/preflight 只读源库；upgrade 发布到全新目标，并另存已验证的预升级 SQLite 快照，不覆盖源目录。ZIP project restore 也要求新目标。运行维护命令前先停止服务，因 Markdown 文件不在数据库 WAL 指纹锁定范围。 | 将原 vault 保留为整体回退副本；不要让旧引擎打开已升级目标。`.sqlite3` 恢复快照不是项目 ZIP。 |
| Provider / RET | 本地 StubProvider 覆盖确定性协议和功能路径，**没有运行真实 Provider canary，真实写作质量未知**。N 阶段没有删除或迁移 RET 兼容面。 | 真实质量需独立凭据、额度和作者授权；旧 API、插件/示例、themes、locales 和证据继续保留，退役只按 RET 独立方案评审。 |

## 已复核证据

- 三目标 batch 的暂停、关闭后不自动续跑、显式恢复、成果审阅/作者应用与 ZIP 恢复链：70 个相关 pytest 通过，vaultguard clean。
- P10 当前合同差分：431 个比较格、11 个命名豁免、0 个未预期差异；旧库恢复差分：26 格、0 个未预期差异。
- Python 全量在完整临时源码/Git 快照：1852 passed、4 skipped、1 warning，vaultguard clean。前端 typecheck、695 Vitest、build、99 browser tests 通过；最终代码的 wheel 7/7 claims、Docker 配置、116 个提交 fixture 和外部 pins 均通过。
- 最终代码下 P06 A 两趟安静窗口 long-turn P95 为 **79.719 ms / 78.385 ms**，short/long 各 n=104，0 ID 错配、0 时钟异常；P06 B 安静窗口 progress P95 **21.105 ms**、正文 delta P95 **44.669 ms**，0 错配 / 异常。按固定预算判定，A/B 均通过，N10 已关闭。
- 真实 vault 未读写、真实 Provider 未调用、RET 未退役。平台/断电/实际磁盘耗尽验证范围见 [验收记录](n-acceptance.md) 与 [升级证明](n-upgrade-proof.md)。

## N10 退出与后续阶段

1. N10 的 P06 A 两个独立有效窗口均低于 80 ms，B 的交付 P95 低于 50 ms；预算没有调整，也没有从旧窗口挑选结果。
2. [N10 验收](n-acceptance.md)、本文、[N 合同](n-contracts.md)和[开发档案](../DEVELOPMENT.md)已同步记录关闭结果与平台/真实 Provider 边界。
3. N 阶段完成。M01–M07 是后续单独阶段，本轮没有启动；其估算为 41 个有效工作日加约 25% 缓冲，真实环境等待与 RET 独立工作不计入该估算。

当前记录属于功能、数据和证据边界交接，不是“发布就绪”声明。没有暂存或提交工作树变更；接手时继续保护当前用户工作树。

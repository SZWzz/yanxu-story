# N10 全链路验收

更新：2026-10-01。状态：**N10 验收通过**。最终代码的两次合格 P06 A 长答整回合 P95 为 79.719 ms 和 78.385 ms，均低于计划固定的 80 ms 门；最终 P06 B 正文 delta 交付 P95 为 44.669 ms，低于 50 ms 门。全量 Python、旧库/合同差分、前端、wheel、Docker 与证据夹具门均有通过记录。M 尚未开始。

本报告基于 HEAD `78ef62061f0e2b8eff7ac958f7719f54f23dadd2` 上的共享脏工作树。保留了原有修改；未暂存、提交、推送、重置、清理，未访问真实 `data/.storyide/`，未调用真实 Provider，也未实施 RET 删除。性能、迁移和全链路证明均使用合成数据、StubProvider、loopback 和临时目录。

## 验收结果

| 验收项 | 证据与结果 | 判定 |
| --- | --- | --- |
| 空项目多目标链 | `tests/agent_runtime/test_core_service_flow.py::test_n10_batch_review_apply_and_backup_restore_chain` 覆盖三目标批次、安全边界暂停、进程重启后不自动续跑、作者显式恢复、每目标只执行一次、成果审阅、预览 append、作者显式应用，以及 ZIP 备份恢复后批次/成果/章节内容保留。聚焦回归 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_core_service_flow.py tests/test_agent_artifacts_apply.py tests/test_backup_restore_gates.py --tb=short`：**70 passed，vaultguard clean**。 | 通过 |
| N01→当前合同差分 | `scripts/p10_engine_contract_probe.py --compare /tmp/storyide-n10-contract-old-v3.json /tmp/storyide-n10-contract-current-v2.json`：**431 格、11 个已命名豁免、0 个未预期 shape 差异**。对照报告为同一探针字节副本生成。报告在临时目录，没有复制包含本机路径的原始报告进仓库。 | 通过 |
| 旧库恢复复演 | `scripts/p10_legacy_vault_proof.py --compare /tmp/storyide-n10-legacy-old.json /tmp/storyide-n10-legacy-current.json`：**26 格、0 个未预期差异**。两侧都使用合成临时 vault；未触碰真实项目库。 | 通过 |
| Python 全量 | 在 `/tmp/storyide-n10-clean-snapshot-20260930-v3` 的完整 Git 历史与当前源码快照中，`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`：**1852 passed, 4 skipped, 1 warning in 192.74s；vaultguard clean**。4 个 skip 来自未包含的可选 raw 报告夹具。快照中 release clean-checkout 守卫看到的候选文件均已进入该临时索引；共享工作树索引未改动。 | 通过 |
| 前端 | `npm --prefix frontend run typecheck`、`npm --prefix frontend test`（54 files / **695 passed**）、`npm --prefix frontend run build` 和构建后的 `npm --prefix frontend run test:browser`（**99 passed**）均通过。构建有主 JS chunk 超过 Vite 500 KB 建议值的提示。N10 没有新增前端产品实现。 | 通过 |
| wheel / Docker / 夹具 | 最终代码 `.venv/bin/python scripts/n09_install_upgrade_proof.py`：临时 wheel 证明 **7/7 claims**；`docker compose config --quiet` 通过；提交版 **116 个**净化 fixture 均有外部摘要 pin；`prepare_commit_fixtures.py --check`、`--verify-pinned` 和完整性测试（12 passed）通过。 | 通过 |
| 文档与变异锚点 | `docs_anchor_check.py --show-unverifiable`：2,838 个锚点，0 缺陷；762 个“无从判断”按成因列出，不计为通过。`scripts/p02_mutation_proof.py --check-anchors`：382 项、0 个坏锚点、2 个既有重复锚点；未运行会原位改写源码的 mutation battery。 | 通过 |
| P06 A：短/长回合 | 最终代码的两次窗口均为 4×27、每进程丢首回合、`STUB_DELAY=0`、short+long，各形状 n=104；安静峰值 1.700 与 1.834 / 2.0。Long 回合 P95 为 **79.719 ms** 与 **78.385 ms**；0 ID 错配、0 时钟异常。 | 通过（long ≤80 ms） |
| P06 B：交付窗口 | 最终代码 4×27、每进程丢首回合、`STUB_DELAY=0.25`、short，104 回合；安静峰值 1.992 / 2.0；进度生成→交付 P95 **21.105 ms**，正文 delta P95 **44.669 ms**；416/728 帧配对，0 ID 错配、0 时钟异常。 | 通过（P95 ≤50 ms） |

## P06 固定门结果

桩端测量改为可选逐帧写出并 flush，使首次正文测量不再包含预先构造全部 SSE 尾帧的工作。默认桩行为不变；P06 基准明确启用逐帧模式。第一次沿用整包序列化的 N10 窗口保留但不纳入验收。

另发现 SSE 的 `assistant_message_completed` 早于 `AgentService.finalize_success`、记忆投影和 `run_finished`。旧收集器在 `assistant_message_completed` 就退出并开启下一条新 session，可能让相邻样本与上一回合的耐久收尾重叠；load1 门不能发现进程内重叠。新增聚焦判据后，收集器仅在 `run_finished`/失败/取消/未知终态结束样本。修正前两次流式 A（81.039 ms、80.404 ms）及 B（41.475 ms）保留为诊断报告，不作为最终孤立窗口预算判断。

回合准备阶段的末轮优化保留数据语义：无 active long-term memory 时搜索提前返回；上下文验证后复用同一份 memory-source 快照；POV 缺失时跳过 memory 正文候选发现，但仍以轻量计数维持 `memory_scope.unjudged_prose` 审计；短期记忆 compaction 在 80% 容量阈值启动。随后把 `run_started` 和 `model_started` 两条有序耐久事件合并到一个 `BEGIN IMMEDIATE` 事务，仍各自保留事件行并按原次序逐条发布。新增失败注入测试证明第二条写失败会回滚第一条，成功序号连续。

| 最终原始报告 | 负载峰值 / 安静门 | 样本 | 首事件 P95 short/long | 整回合 P95 short/long | long 首个 delta P95 | 结论 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `n10-p06-A-final-batched-start-events-20260930.json` | 1.700 / 2.0 | 各 n=104 | 24.903 / 25.622 ms | 67.477 / **79.719 ms** | 79.597 ms | 通过 |
| `n10-p06-A-final-batched-start-events-repeat1-20260930.json` | 1.834 / 2.0 | 各 n=104 | 25.413 / 26.293 ms | 75.351 / **78.385 ms** | 78.231 ms | 通过 |

两趟 A 均为 `4×27, DROP_FIRST=1, STUB_DELAY=0, short+long`；0 cursor mismatch、0 clock anomaly。long 回合最慢单样本分别 89.256 与 94.838 ms；固定门按 P95 判定，不另设 worst 限值。A 的 delay 为 0，不具备生成→交付预算资格。

| 最终原始报告 | 负载峰值 / 安静门 | 样本与帧配对 | progress P95 | 正文 delta P95 | 最慢 progress / delta | 结论 |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `n10-p06-B-final-batched-start-events-20260930.json` | 1.992 / 2.0 | 104 回合；416 / 728 帧 | 21.105 ms | 44.669 ms | 93.017 / 88.712 ms | 通过 P95 ≤50 ms |

B 使用 `4×27, DROP_FIRST=1, STUB_DELAY=0.25, short`；时钟漂移 0.000143 s，低于 5 ms 容差，0 ID 错配、0 时钟异常。最慢单帧高于 50 ms，但门槛为 P95 ≤50 ms，故报告 P95 与 worst 两项，不把 P95 门改成最大值门。所有最终和迭代 raw 窗口均保留在忽略目录 `docs/implementation/fixtures/p01-perf/`；116 份净化副本及外部 hash pins 位于 `fixtures-for-commit/`。

早期迭代窗口不作为最终 A/B 结论，但均保留并纳入净化夹具：串行 A 为 80.144/81.877 ms；收集器边界修正前的 streaming A 为 81.039/80.404 ms、B delta P95 41.475 ms；context-reuse A 为 86.079 ms；empty-search retry 为 82.639 ms，第一次窗口因 peak 2.072 无效；memory-headroom repeat 为 82.748 ms，第一次窗口因 peak 2.039 无效；no-reader fast path 一趟 77.788 ms、复测 89.107 ms。最终选用的是最后代码状态下的两趟 A 与一趟 B，所有固定安静/配对门均通过，不从中间窗口择优。

## N10 退出条件

N10 计划要求没有未解释的必需门失败。三目标端到端链、N01 合同差分、旧库恢复、Python 全量、前端全套、安装/Docker、文档与证据夹具，以及固定 P06 A/B 门均已通过。**N10 验收关闭。** M01–M07 仍未启动；如进入 M，应单独按其计划接续，不将 N 阶段的交接文档视为已开始 M。

## 环境边界

已执行的 wheel、P10 对照与性能测量均使用隔离临时目录。未验证 Windows/Linux、实际磁盘耗尽、断电级中断及生产 vault；未运行真实 Provider canary，因此真实写作质量未知。RET 的 API、插件、示例、主题、语言包与证据均保留。N10 已关闭；M01–M07 方案已写好但本轮没有启动 M。

# 审批续跑在长会话中无声停止：分页与异常收尾修复

## 结论

本次不是审批点晚或 Provider 故障。审批在有效期内已接受，但长会话的检查点读回只取到第一页 500 条消息，快照实际有 588 条，恢复按完整性检查拒绝。准备阶段又将 AgentConflict 一概静默返回，没有明确失败终态；随后租约过期被回收成 outcome_unknown / service_restarted。页面因此先一直显示运行，后出现不准确的重启提示。

已修复分页元数据缺失和持有有效租约时的准备冲突收尾。原始消息校验、快照索引/哈希、权限、参数、版本绑定、审批与已失效 worker 的 fencing 均保留。未替作者重试或落笔。

## 现场证据（只读）

- turn：agent_turn_17e2d7ac31684b08868ade4427ac6975。
- 首次 attempt：agent_attempt_5af05e73a2aa4b6d935ee7fd301d83b6；续跑 attempt：agent_attempt_2bf59a12d44244ddb18ff2b48fc1db2f。
- write_chapter 审批 UTC 05:51:09.504 创建、06:21:09.504 到期；作者 06:14:02.080 批准，间隔约 22 分 53 秒，**未到期**。interaction 已 resolved，approved=true。
- 续跑于 06:14:02.173 开始，只留下 run_started / model_started。没有新 context_dispatched / Provider 流 / 工具落地记录；06:15:54.666 被标记 outcome_unknown。model_started 仅表示宿主阶段开始。
- 服务仍是重启时启动的 PID 2884，没有再次启动记录；服务日志 /tmp/yanxu-server-20261019-132847.log。service_restarted 在当前实现也是租约过期恢复的错误码，不能据该码断言发生过进程重启。
- 检查点 transcript_ref：snapshot_id=agent_transcript_snapshot_8a9b3e13396147c089a90784048e1887；committed_sequence=588；snapshot_message_count=588；待恢复消息 81 条，最大索引 513。只读取第一页无法满足数量/索引校验。
- 第五章 chapter_6136d9a53a5c4286b09bc1d17b03ff8a 仍 planned，current_revision_id=chapter_rev_106bb6f477784a16babaf0f0cded363d，与批准调用的 expected_revision_id 相同；第一卷/第五章.md 为 0 bytes。该 turn 无 operation 行。待写正文仍在审批/checkpoint 中，长度 2179 字符，未丢失，也未提交正文。

## 根因与最小修改

backend/agent_store.py#AgentStore.list_transcript_entries 已计算 has_more，但返回值只包含 next_after_sequence。backend/agent_store.py#AgentStore.load_checkpoint_record 用 page.get("has_more") 判断是否继续，导致超过 MAX_TRANSCRIPT_PAGE_SIZE=500 的快照都只读第一页。新增返回 has_more，与已有游标保持一致，仍逐页限制读取，不取消完整性校验。

backend/agent_service.py#AgentService._run_turn 的准备阶段原先遇到任意 AgentConflict 直接 return。现在先判断当前 worker 是否仍持有有效租约：失去租约时继续静默退出，避免覆盖新 owner；持有租约时明确 finalize failed，错误码 agent_preparation_conflict，保留脱敏具体原因，retryable=false，不追加 Provider / HTTP 诊断。不再把确定的本地准备失败遗留为 running 等待过期回收。

## 复现与验证

现场三份 SQLite 从 mode=ro 连接经 SQLite backup API 复制到 TemporaryDirectory；只在临时副本恢复 running/lease 并调用准备阶段。模型工厂被显式拒绝，未执行工具、未访问真实 Provider。修复前稳定报 AgentConflict: 暂停 checkpoint transcript 消息数量不匹配；修复后正常通过检查点读取，完整还原 81/81 条消息与 2179 字符正文，随后在模型工厂处按诊断设计主动停止。临时副本退出后清理。

本地 RED：长检查点增加 588 / 1001 条前序归档后，2 failed / 1 passed；准备冲突端到端 1 failed（保持 running，未进入终态）。GREEN 覆盖多页重开恢复、准备冲突明确失败、fenced worker 不覆盖新 owner，以及长会话审批后恰好写入一次、重复批准不再次派发/写入。模型均为注入式本地脚本，不能替代真实 Provider 验收。

```sh
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_preparation_conflict_terminal.py tests/test_agent_transcript_archive.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_transcript_archive.py tests/test_agent_retry_effects.py tests/test_agent_durability.py tests/test_backup_restore_gates.py tests/test_agent_context_binding.py tests/test_backend_bootstrap.py
.venv/bin/python -m py_compile backend/agent_store.py backend/agent_service.py
git diff --check
```

日志 /tmp/yanxu-approval-recovery-{red,green,regression}.log、/tmp/yanxu-preparation-conflict-red.log、/tmp/yanxu-late-approval-copy-green.log。修改前源文件副本保留在 .git/codex-backups/late-approval-20261019/。未运行 mutation battery、未新增真实模型请求、未自动重试已批准写入或手改真实账本。

结果：聚焦 16 passed，vaultguard clean；完整上述相关回归 1421 passed / 1 skipped，175.77 秒。该全量运行期间本诊断也在只读检查现场，守卫标记两次真实 story.sqlite3-shm 触碰（归属 child timeline / slow retrieval cancellation 两个 node），全量命令因守卫退出 1，**不能记作全量守卫 clean**。随后关闭空闲常驻服务，避免现场访问干扰，隔离复跑这两个 node 加全部聚焦用例：18 passed，vaultguard clean，日志 /tmp/yanxu-approval-recovery-isolated-guard.log。未改这些两个在册用例以消除告警。py_compile、diff check 通过，报告代码锚点 3/3 OK。

确认当时没有 queued/running 任务后完成服务重新加载：旧 PID 2884 退出，新 PID 11046；日志 /tmp/yanxu-server-20261019-142409.log；首页 HTTP 200 / title=Yanxu，/api/config HTTP 200，8765 唯一监听正常。原 turn 保持 outcome_unknown / attempt_count=2，不伪改成成功、不新建 attempt。作者若继续，可在页面显式重试，仍由正常恢复链核验原批准内容、参数哈希与目标版本，不能绕过审批或重新生成一份冒充原批准正文。

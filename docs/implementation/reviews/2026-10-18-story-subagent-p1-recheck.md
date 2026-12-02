# 子 Agent 三个 P1 修复独立复验（2026-10-18）

**后续状态**：本文为再次修复前的历史失败；R-SA02现已独立复验通过，当前证据见[最终报告](2026-10-18-story-subagent-budget-acceptance.md)。

结论：**R-SA01 取消与 R-SA03 POV 的原反例已修复；R-SA02 根预算仍不通过，SA06 / HA05 子 Agent 仍不能收口。** 原三个独立探针与实施方新增五例全部通过，不代表预算恢复的一般情况已闭环。

范围：`main` / HEAD `bcec821` 加当前未提交实施；本轮仅增加独立探针和验收记录，没有修改生产代码、发行物、真实作者库，没有提交或推送。[上一轮报告](2026-10-18-story-subagent-independent-review.md)保留为历史。

## 仍需修复的 P1：R-SA02，恢复时仍获得完整划拨

生产源码：`backend/agent_store.py#claim_child_attempt`、`backend/agent_store.py#_unknown_attempt_usage`、`backend/agent_child_runner.py#_plan_from_row`、`backend/agent_child_runner.py#_run_child`、`backend/agent_store.py#settle_budget_reservation`。

现修复只在领取时检查 `spent + 1 <= granted`。它没有将执行可用额度收窄为剩余额度：`_plan_from_row` 仍把原 `budget_reserved` 全部传入，`_run_child` 仍用该全额配置 `max_turns`，且逐次派发没有持久 child 预算扣减。失联用量仍统一估为 `max(reported, 1)`，两次以上已发请求也会只记一次。

新增[独立探针](2026-10-18-story-subagent-p1-recheck-probes.py)保持原来的完成提交前故障边界，仅将根额度和孩子划拨从 1 改为合法的 2，恢复模型正常先读资料再回答：

| 根上限 / 孩子划拨 | 失联前实际请求 | 恢复后实际请求 | 总实际请求 | 根 used | attempt 记账 |
| --- | --- | --- | --- | --- | --- |
| 2 / 2 | 1 | 2 | **3** | 2 | unknown 1 + succeeded 2 |
| 2 / 2 | 2 | 2 | **4** | 2 | unknown 1 + succeeded 2 |

两例均为 **FAIL**。结算行还记录 `actual 3.0 capped to reservation 2.0`：账本表面未超上限，但实际调用已超额。第二例连这个 actual=3 都少于真实的 4。原根 limit=1 探针变绿，只是因为最低收费 1 恰好耗尽该特例的全部划拨。

探针经过实际宿主委派登记、已安装 Harness 模型循环、真实临时持久库与生产 `run_pending_child_runs` 恢复；Provider 是依赖注入的本地脚本，首趟请求实跑。故障注入点为 Provider 完成之后、usage/终态提交之前；这是实例恢复证明，**不是 OS 退出证明**。

修复退出条件：

1. 每次子模型派发前，通过同一持久账本按 child/attempt/request 原子占用划拨，包含失败、重试和未知派发；恢复只可使用真实剩余额度。
2. 无法证明未消费的部分保守保留；若没有逐次证据，应保守占用该 attempt 可能消费的额度，不能把未知固定折算成 1 后继续重发全额。领取租约本身也不等于已证明真实发出一次请求。
3. 结算如实保留消耗/未知事实，不能靠截断 actual 制造守恒。终态、结算与待唤醒事实的崩溃窗口继续验证。
4. 保留 limit=1 原反例，补本轮 limit=2 两例以及等价的真实进程退出测试；比对实际 Provider 派发次数与持久占用，不能仅断言 `used <= limit`。

## 已取得的修复证据

- **R-SA01**：活动孩子取消返回后不再发出下一次模型请求。原服务层探针与实施方取消用例均通过；代码为孩子构造查询持久取消版本的信号，并在宿主请求派发前检查。结论覆盖本轮被测取消场景，不代替所有 lease/deadline 竞争边界的证明。
- **R-SA03**：同一 fact 的人物信念与正典不同，正常子委派的实际模型输入只包含人物信念，未出现正典 sentinel。原生产链探针及实施方信念/无法投影两例通过；初始资料已调用既有 `belief_projection_text`，无法投影时关闭读取。

## 实测与复跑

```bash
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-story-subagent-independent-probes.py \
  tests/agent_runtime/test_child_p1_defects.py \
  docs/implementation/reviews/2026-10-18-story-subagent-p1-recheck-probes.py
```

结果：**8 passed / 2 failed，5.92s，vaultguard clean**。日志 `/tmp/yanxu-sa-p1-rereview-probes.log`。

Agent runtime 全套：**1195 passed / 1 skipped，133.16s，vaultguard clean**。命令 `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime`，日志 `/tmp/yanxu-sa-p1-rereview-runtime.log`。这包含实施方现有真实进程窗口；本轮两个新反例仍失败，现有测试通过不足以关闭 R-SA02。

迁移/备份/删除/固定制品/唯一 Core/SA05 评测六文件：**90 passed，21.05s，vaultguard clean**。命令为 `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/test_harness_adoption_migration_rehearsal.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py tests/test_sa05_child_eval_report.py`，日志 `/tmp/yanxu-sa-p1-rereview-gates.log`。

ChildRuns 单测：**9 passed**。命令 `npm --prefix frontend test -- --run src/features/agent/ChildRuns.test.tsx`，日志 `/tmp/yanxu-sa-p1-rereview-child-ui.log`。

未重新运行完整 Python、前端 build/全部 unit/browser、离线安装脚本、真实性能、真实 Provider、跨平台、真实旧库或 mutation battery；不将实施方全量结果冒充本轮实测。当前预算反例已足以阻断首版退出。

本轮审查源码 SHA256（用于绑定未提交工作树）：

| 文件 | sha256 |
| --- | --- |
| `backend/agent_child_runner.py` | `d5575fdd978b5be159eaca71d28c6bc83a310ac7d7b0e6c618fd10972a72a8f1` |
| `backend/agent_store.py` | `1dd790b014e84cc43d90acf6bd0b9c991091046ba58c0d140829e3ebc3ed85f2` |
| `backend/agent_child_scope.py` | `de1d139217a7ad1964b7cc8819f71e39fad64618227a07c10c4fa9b2e6185c10` |
| `backend/agent_runtime/runner.py` | `3afdb8e05dd8e9020a5b2a7e0f8aaf157486b55a1e18da036f1a76da7b36bc81` |

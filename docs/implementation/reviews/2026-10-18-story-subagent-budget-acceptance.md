# 子 Agent 根预算 R-SA02 独立复验通过（2026-10-18）

**结论：R-SA02 关闭，R-SA01 / R-SA03 保持关闭；子 Agent 只读、一层首版的本轮阻断已解除，SA06 可按既有逐项证据收口。** HA05 其他长期任务、SA07–09、性能、真实 Provider 质量和发布环境仍分别验收；本结论不代表整个 Harness 接入全绿。

范围：`main` / HEAD `a8b341a` 加当前未提交实施。本轮未修改生产实现、安装制品或作者数据，未提交/推送，仅新增独立故障探针并更新验收记录。[上轮失败报告](2026-10-18-story-subagent-p1-recheck.md)保留为历史。

## 四条退出条件与实测

1. **逐次派发前持久占用**：`backend/agent_store.py#charge_child_request` 在 `BEGIN IMMEDIATE` 中检查当前 child/attempt、比较已用与划拨并同时增加 child/attempt 的占用。`backend/agent_child_runner.py#_run_child` 为同一 CoreHarness 绑定 dispatch guard，额度耗尽时不发模型请求。原 limit=1 及 limit=2 两个独立反例全部变绿。
2. **恢复不重获已用额度**：持久占用在失联后保留，`backend/agent_store.py#_unknown_attempt_reconcile` 不再把领取租约直接估为一次调用。实际已发请求由派发前占用记录保护，恢复只使用剩余额度；旧 attempt 留为 outcome_unknown。
3. **结算与实际调用对应**：正常完成及终态补结算读取 `child_charged_requests`；完成写入合并已占用 usage，不覆盖原计数。独立进程用例逐一断言 `实际调用 == 持久占用 == 根 used <= limit`、预留归零、重复恢复不重复调用/结算，并检查 grant note **无 capped**。
4. **实际模型调用后的真实进程退出**：补[独立进程探针](2026-10-18-story-subagent-budget-process-probes.py)。子进程经生产委派登记、实际 `_run_child` 与已安装 Harness 调用注入式 Provider，确认返回后 `os._exit(9)`，不提交 completion/usage；另一进程在 lease 过期后经生产驱动恢复。实测如下：

| 根上限 / grant | 退出前实际调用 | 恢复实际调用 | 持久占用 | 根 used | 截断 |
| --- | --- | --- | --- | --- | --- |
| 1 / 1 | 1 | 0 | 1 | 1 | 未触发 |
| 2 / 2 | 1 | 1 | 2 | 2 | 未触发 |
| 2 / 2 | 2 | 0 | 2 | 2 | 未触发 |

模型实际 Provider 为本地注入脚本；它证明调用计数、调度和持久化合同，不证明真实模型质量或线上计费。派发前已占用而尚未调用就退出时，仍需保守保留不确定占用，不能将其当已证明可退款。

**实施方真实进程证据需纠正口径**：`tests/agent_runtime/child_fault_script.py#main` 的 `claim_and_die_silent` 目前仅循环调用 `charge_child_request` 后退出，没有执行模型请求。因此这几个原用例证明的是“占用提交后、模型调用前退出”，不能称为“Provider 已返回后退出”，也不能把参数 `charges` 直接当实际调用次数。本轮独立三例补足了所需的实际调用后退出证据；此处为量具/文档口径纠正，不是新发现的生产 P1。原夹具仍保留，不删除它覆盖的占用后退出窗口。

## 当次运行

| 门 | 结果 |
| --- | --- |
| 原三 P1 探针 + 上轮两个预算反例 + 实施方 P1 文件 | **14 passed**，6.59s，vaultguard clean |
| 新增实际调用后 OS 退出与恢复 | **3 passed**，5.20s，vaultguard clean |
| 全部 agent_runtime + 迁移/备份/删除/制品/唯一 Core/SA05 六文件 | **1289 passed / 1 skipped**，160.70s，vaultguard clean |
| ChildRuns 前端单测 | **9 passed** |
| 前端 typecheck + build | PASS |
| 子 Agent 隔离浏览器产品链 | **2 passed**，24.2s（HTTP + 本地桩 Provider） |
| 源码外离线安装证明 | **11/11 PASS**，版本 0.2.0a1，固定 wheel/pin 摘要一致 |

复跑命令：

```bash
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-story-subagent-independent-probes.py \
  docs/implementation/reviews/2026-10-18-story-subagent-p1-recheck-probes.py \
  tests/agent_runtime/test_child_p1_defects.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -s -p vaultguard \
  docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_harness_adoption_migration_rehearsal.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py \
  tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py \
  tests/test_sa05_child_eval_report.py
npm --prefix frontend test -- --run src/features/agent/ChildRuns.test.tsx
npm --prefix frontend run build
npm --prefix frontend run test:browser -- browser-tests/child-runs.spec.ts
.venv/bin/python scripts/ha01_harness_install_proof.py
```

日志：`/tmp/yanxu-sa-budget-final-{probes,process,runtime,ui,build,browser,install}.log`。其中日志花括号为文件名集合说明，不是单个文件名。

本轮未重新运行整库 Python、全部前端 unit/browser、真实性能、真实 Provider、跨平台、真实旧库或 mutation battery。实施方所报整库 37 failed / 4741 passed / 19 skipped 的归因保留为实施侧证据，不冒充本轮独立重认证。原性能未达状态与发布阻塞不因本次预算验收解除。

审查工作树源码 SHA256：

| 文件 | sha256 |
| --- | --- |
| `backend/agent_child_runner.py` | `013ceb4c6f0af505c9c096c7743fa09df7be62fafed8e5f2a7cc7918b70df70f` |
| `backend/agent_store.py` | `abc39dfd126dfe8628d7ed7ccb81e7717270c3260546a45ae1af12542adc9f74` |
| `backend/agent_runtime/runner.py` | `d59db96b3f3edf2537bcf7204d526c5dfdc27980e3ba81df9d660b6c24c59f6c` |

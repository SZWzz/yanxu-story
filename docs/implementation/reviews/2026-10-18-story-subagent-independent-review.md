# 子 Agent 首版独立验收复核（2026-10-18）

**后续状态（同日修复复验）**：本文为修复前历史反例。取消与POV原反例已通过；根预算仍有limit=2恢复超用反例。当前判定、命令与证据见[修复复验报告](2026-10-18-story-subagent-p1-recheck.md)。

结论：**首版不通过；HA05 子 Agent 仍为部分完成。** 同批多委派与普通工具、浏览器产品链均已通过本轮定向复验，沿用固定 Harness 0.2.0a1 有实测支持。但取消、失联预算与 POV 投影存在三个已复现的 P1，不能接受“SA-AC01–26 全部通过”的整体结论。

范围：`main` / HEAD `a8b341a` 加当前未提交的 HR/SA 实施。未提交状态不等于未实施，也不因状态为 dirty 就否定测试；结论针对当次工作树。原报告见 [SA 验收表](../story-subagent-acceptance.md)、[SA 进度](../story-subagent-progress.md)，要求见[实施计划](../../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md)。

本轮只新增独立探针、报告和状态记录；没有修改生产代码、发行物或真实作者数据，没有执行真实 Provider/canary、提交或推送。

## R-SA01 · P1：取消已返回成功，活动孩子仍派发新的模型请求

落点：`backend/agent_service.py#_run_one_child_run`、`backend/agent_service.py#cancel_child_run`、`backend/agent_child_runner.py#_run_child`。

生产驱动构造孩子上下文时没有绑定持久取消查询；`ReadonlyChildRunner` 也没有获得有效的取消 token，默认 `cancellation_token=None`。`_is_cancelled` 因而一直为 false，`_watch_parent_cancel` 不启动。取消入口把关系/attempt 标成 cancelled 并结算父等待，但正在执行的模型循环没有收到停止事实。

**服务层实测**：经实际 `submit_message` 启动孩子，在它第一次模型请求进行中暂停注入式 Provider；调用实际 `cancel_child_run` 得到 `child.status="cancelled"`；释放已有请求后，孩子继续完成工具调用并发出 **1 次新的模型请求**。数据库和界面依然显示 cancelled。现有浏览器“取消一个孩子”用例通过，不证明该孩子在运行中停止新派发。

影响：取消后的模型成本和资料外发仍继续，也会过早释放实际执行资源的计数；与 SA-AC09/20 要求不符。检查前一次调用已经开始，与取消成功之后又产生新调用是不同边界，本探针断言的是后者。

修复要求：把子 run/attempt 的持久取消、父终态和有效 lease 绑定到每次模型/工具派发，并给在途等待传播真实 token；仅写终态或仅拒绝末尾结果提交不足。根取消、单孩子取消和迟到 worker 分别验证，保持兄弟与父任务隔离。

## R-SA02 · P1：失联孩子重用同一份划拨，根额度可被实际超用

落点：`backend/agent_service.py#_run_one_child_run`、`backend/agent_child_runner.py#_run_child`、`backend/agent_child_runner.py#_settle_grant`、`backend/agent_store.py#claim_child_attempt`。

父模型有派发前预算 wrapper；孩子的 stream 则直接走 `_core_stream_fn`。孩子的请求数只在 `_run_child` 完成后汇总，整份 grant 在 `complete_child_attempt` 之后结算。若 Provider 已请求/返回但进程还未提交完成，持久账本没有这次请求扣减。过期领取只把旧 attempt 标为 unknown，新 attempt 继续用原行完整的 `budget_reserved`；最终同一 grant 仅按最后一趟实际次数结算。

**故障边界实测**：根 limit=1、孩子 grant=1。第一次真实调用注入式 Provider 一次并得到 completed；模拟在完成提交前中断（保留 running 行），等其 lease 过期；另建 AgentService，经生产 `run_pending_child_runs` 恢复。

| 观察 | 结果 |
| --- | --- |
| 第一趟实际模型请求 | 1 |
| 恢复后新增模型请求 | 1 |
| 根 limit | 1 |
| 根最终记录 used | 1 |
| 两个 attempt | outcome_unknown / succeeded |

因此**实际 2 次 > 根上限 1 次**，但账本看起来仍守恒。此次反例用真实临时持久库、第一次模型实际执行和新的服务实例注入故障边界；**没有声称它是 OS 退出测试**。现有真实进程用例通过，也不能弥补此窗口没有累计实际请求的实现缺口。

修复要求：孩子每次 Provider 派发前具有持久、按 attempt/request 区分的占用/扣减，恢复不能重获已用或不确定消耗；重领必须核对原 grant 的真实剩余额度或保守消费未知份额后重新准入。不要仅提高上限、把超额 actual 截成 grant 金额，或只断言账本数值小于 limit。补对应真实进程退出窗口，分别比对实际派发次数、原 attempt 消耗、根 used/预留和恢复决策。

另一个需在修复时覆盖的提交边界：子终态落库与 `_settle_grant` 是两次提交；结果/预算/待唤醒事实的 crash 一致性须一起验证，而不是仅复读终态。

## R-SA03 · P1：POV 初始资料绕过人物认知投影，泄漏正典真相

落点：`backend/agent_child_scope.py#ChildMaterialScope` 的 `material/_project`。它先判断 `record_scope.allowed`，再直接读取行的 `object_value` 等正典字段。允许讨论某条记录不等于允许给该人物看记录的正典真相。

正常的 `backend/agent_tool_scope.py#_project_direct_cognitive_record` 会按认知状态产生人物信念投影；子任务初始 prompt 没有走这一投影。

**生产委派/驱动实测**：同一 fact 的正典值为 `CANON_SECRET_731`，人物的 `stance="believes"`、信念内容为 `BELIEF_ONLY_842`。

| 同一 POV、同一资料 | 实际内容 |
| --- | --- |
| 正常 `_get_story_fact` 读取 | epistemic=believed，只有 `BELIEF_ONLY_842`，无正典 sentinel |
| 子任务初始模型请求 | summary 内出现 `CANON_SECRET_731`，没有所需信念投影 |

委派和子运行都成功，泄漏出现在模型**实际收到的消息**，不只是一个脱离生产的 helper 返回值。现有 POV 测试主要检查“知道/不知道的不同条目”，未覆盖“同一条目的人物信念与正典内容不同”。

修复要求：复用现有认知/披露/时点投影 owner，不能把 allowed 当完整内容许可；初始资料与后续工具读取采用一致投影及读时来源。至少覆盖相信错误、被误导、只知部分、已撤销认知等已有语义，以及 author scope 正常读取的正控制。不通过禁止所有合法 POV 委派消除泄漏。

## 其他验证与证据边界

- 旧 HR 六探针本轮为 **5 passed / 1 failed**。唯一失败是替身 `_run_child` 仍按旧签名，收到新增 `run_id` 参数报 TypeError；这是测试接口漂移，不是新的生产终态错误。正式子任务终态回归已在 227 项中通过。交付不能继续把这份未适配的探针写作当前“6 passed”，也不应删除原语义断言。
- 安装版本、pin 与 wheel 字节一致：**0.2.0a1** / sha256 校验一致，离线安装证明 **11/11 PASS**。不因最初怀疑包挂起协议而强制换版；当前同批委派路径有正向证据，问题在首版其他运行边界。
- 计划索引/方案顶部仍写“待实施”，而专项表已宣称全通过，状态有漂移。本轮补充独立复核状态；原实施测试结果保留为历史，不能继续用作无条件收口结论。

## 本轮实际运行

| 门 | 本轮结果 |
| --- | --- |
| 子任务策略/关系/执行/范围/终态/准入/预算/身份/故障/产品链/API/resume + 迁移/备份/删除/制品/边界/SA05 评测 | **227 passed**，40.80s，vaultguard clean |
| 新增独立反例 | **3 failed**，vaultguard clean；分别对应 R-SA01/02/03 |
| 原 HR 六探针 | **5 passed / 1 failed**，失败为替身签名漂移，见上 |
| 前端 ChildRuns 单测 | **9 passed** |
| 前端 typecheck + build | PASS（build 包含 typecheck） |
| 隔离子任务浏览器两例 | **2 passed**，23.1s，真 HTTP + 本地桩 Provider |
| 源码外离线安装证明 | **11/11 PASS** |

独立反例：[可复跑 Python 探针](2026-10-18-story-subagent-independent-probes.py)。命令：

```bash
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-story-subagent-independent-probes.py
```

227 项原回归命令：

```bash
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_child_delegation_policy.py tests/agent_runtime/test_child_run_store.py \
  tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_child_material_scope.py \
  tests/agent_runtime/test_child_terminal_state.py tests/agent_runtime/test_child_delegation_admission.py \
  tests/agent_runtime/test_child_root_budget.py tests/agent_runtime/test_child_run_identity.py \
  tests/agent_runtime/test_child_fault_windows.py tests/agent_runtime/test_child_product_chain.py \
  tests/agent_runtime/test_child_timeline_api.py tests/agent_runtime/test_resume_batch_contract.py \
  tests/test_harness_adoption_migration_rehearsal.py tests/test_backup_restore_gates.py \
  tests/test_project_deletion_gates.py tests/test_harness_artifact_lock.py \
  tests/test_agent_core_boundaries.py tests/test_sa05_child_eval_report.py
```

日志：`/tmp/yanxu-sa-independent-acceptance.log`、`/tmp/yanxu-sa-review-independent-probes.log`、`/tmp/yanxu-sa-review-hr-probes.log`、`/tmp/yanxu-sa-review-child-ui.log`、`/tmp/yanxu-sa-review-build.log`、`/tmp/yanxu-sa-review-browser.log`、`/tmp/yanxu-sa-review-install.log`。

本轮没有重跑整库 Python、全部前端 unit/browser、真实性能/Provider、跨平台、真实旧库或 mutation battery。旧报告的 37 个全量失败归因仍是实施者证据，本轮没有重新认证其集合；当前三个相关生产反例已足以阻断 SA06 首版验收。先修 R-SA01–03、保持对应原保护，再补真实进程联合回归和终局验收。

# 子 Agent 实施进度（SA00–SA09）

唯一实施入口：[SA00–SA09 实施计划（2026-10-18 修订）](../superpowers/plans/2026-10-17-story-subagent-implementation-plan.md)。
首版验收表：[story-subagent-acceptance.md](story-subagent-acceptance.md)。
前置事实：[HR 修复验收](harness-adoption-repair-acceptance.md)、[HA 接入进度](standalone-harness-adoption-progress.md)。

口径：每一步先 RED → 最小实现 → GREEN → 影响回归 → 记录命令与原始输出；「未跑」按实际原因登记，
不折算通过；脚本/实例测试与真实进程测试分开记。

## SA00 基线冻结与 owner 映射（2026-10-18）

### 1. 冻结的实际基线

| 项 | 冻结值 |
| --- | --- |
| 分支 / HEAD | `main` / `a8b341aa26be10b2452f9d34144406454df12b4c` |
| 工作树 | 28 个已跟踪文件修改（+1197 / −147），16 项未跟踪；`git diff \| sha256` = `30f338c5d4ce11fbcb78f7157002bd6642b6ce440028cb14b4acfdd1360aa4bb` |
| HR 修复状态 | 作为未提交工作树改动存在（不重做、不应用旧 stash：`stash@{0}`「codex: preserve work…」保持不动） |
| 未跟踪关键文件 | `backend/agent_child_scope.py`、`scripts/summarize_turn_timeline.py`、`tests/agent_runtime/test_child_{material_scope,terminal_state,delegation_admission}.py`、`tests/test_{rss_controlled_probe,turn_timeline_summary,ha06_story_eval_entry}.py`、`docs/implementation/{harness-adoption-repair-acceptance,harness-adoption-repair-progress,story-subagent-deepseek-handoff}.md`、`docs/implementation/reviews/` |
| Harness 制品 | `vendor/harness/yanxu_harness-0.2.0a1-py3-none-any.whl` sha256 `e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a`（与 `scripts/harness_artifact_pins.py#HARNESS_WHEEL_SHA256` 一致） |
| 安装树 | `.venv/lib/python3.12/site-packages/yanxu_harness`，92 个 `.py`，逐文件合并 sha256 `3bd7c20299c8784ad43b672b342ae3fba8ab46da90174645ff33aff8c208e9f0`；来源提交 `20731b1d0a5476588fc0a4662ec6d50a03b2b6db` |
| 活动提示词指针 | 唯一模型循环仍是安装发行的 `yanxu_harness.core.agent_loop`；宿主适配在 `backend/agent_runtime/` |

基线复跑（本轮实际执行，2026-10-18）：

```bash
# 六探针 + 范围/终态/准入/量具/入口（计划 §9）
env PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py \
  tests/agent_runtime/test_child_material_scope.py tests/agent_runtime/test_child_terminal_state.py \
  tests/agent_runtime/test_child_delegation_admission.py tests/test_rss_controlled_probe.py \
  tests/test_turn_timeline_summary.py tests/test_ha06_story_eval_entry.py
# → 67 passed, 5.98s, vaultguard clean（与计划 §1 记录一致）

# 现有 child 族（SA 聚焦门，SA 新测试创建后并入同一命令）
env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_child_delegation_policy.py tests/agent_runtime/test_child_run_store.py \
  tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_child_material_scope.py \
  tests/agent_runtime/test_child_terminal_state.py tests/agent_runtime/test_child_delegation_admission.py \
  tests/agent_runtime/test_resume_batch_contract.py tests/agent_runtime/test_run_deadline.py \
  tests/agent_runtime/test_story_eval_protocol.py
# → 99 passed, 9.27s, vaultguard clean
```

这是定向基线，不是完整 HR/HA 重验；不替换 HR 验收记录里的全量数字。

### 2. 并发实施者检查

- 无其它实施会话：无其它活动 goal 文件、无 pytest/xdist 进程、近 15 分钟无他处写入。
- 有 1 个并发**读者**：`uvicorn backend.main:app --host 127.0.0.1 --port 8765`（pid 94297，07:33 启动，
  cwd = 仓库根）。因此：`p02_mutation_proof.py` 及其它整树改写工具在它退出前**不得**运行；
  浏览器门自己另起临时 vault 的 uvicorn，不受影响。
- 旧 stash 与远端推送不属于本次启动门；按当前工作树接续。

### 3. 唯一 owner 映射（现状 → SA 目标）

| 对象 | 现有权威事实（源码位置） | 现状 owner | SA 目标 owner |
| --- | --- | --- | --- |
| project | 路由解析的 `project_id`；项目库 `data/.storyide/story.sqlite3` | 项目存储边界 | 不变；子运行一律带同一 `project_id` |
| 作者 session | `agent_v2_sessions` | `backend/agent_store.py#AgentStore` | 不变；子运行归当前作者对话，不新开 session |
| parent task | `agent_v2_turns`（`turn_id`）；`parent_task_id` 目前= 父 turn id | `AgentStore` | SA01a 增加**根绑定**（root task id 在首次委派时固定），跨 attempt/重启/子代不变 |
| 父 run / attempt | `agent_v2_runs` / `agent_v2_attempts`（含 lease/fencing/版本） | 宿主执行存储 `AgentStore#_attempt_row` | 不变（父执行身份的唯一 owner） |
| child 关系 | `agent_v2_child_runs`（`spawn_identity` 唯一、原始请求 hash、策略字段） | `AgentStore#register_child_run_admitted`（单事务准入） | 不变；继续由它做名额/去重/预留同事务 |
| child run / attempt | **当前不是独立对象**：`run_id=f"{parent_run_id}:child:{child_run_id}"`、`attempt_id=child_run_id`（`backend/agent_service.py#_run_one_child_run`） | 父执行身份拼接 | SA01a：独立持久 child run + 每次领取新 attempt（含 lease/fencing/cancel version/deadline），复用宿主执行存储，不拼字符串 |
| 调用身份 | `call_id` + `model_action_id` 落 `agent_v2_child_runs`；`spawn_identity = derive_spawn_identity(parent_task_id, model_action_id, call_id)` | `backend/agent_child_policy.py#plan_child_delegation`（包内 `yanxu_harness.tasks.derive_spawn_identity`） | 不变 |
| scope | `ChildMaterialScope` + 持久 `scope_fact_json` / `scope_fingerprint` | `backend/agent_child_scope.py`（HR01） | 不变；SA01b 把「后续检索/发现/文件读取/新进程恢复」全部接到同一判定 |
| budget（父会话内） | `agent_v2_child_runs.budget_requested/reserved/used`；准入算术在 `register_child_run_admitted` | `AgentStore`（仅父回合内汇总） | SA01c：新增**根任务预算**（limit/used/outstanding_reserved）；子关系预留仍由上面那一处原子提交，但额度来自根账本 |
| budget（根任务） | **缺失**：生产入口 `parent_remaining_budget=float("inf")`（`backend/agent_service.py#_child_delegator_for_run`、`#_run_one_child_run`）；`DEFAULT_REQUEST_LIMIT = 48` 只是单次运行的 `max_turns`（`backend/agent_harness.py#DEFAULT_REQUEST_LIMIT`），不是跨父+子+重试的根额度 | 无 | SA01c：根预算唯一 owner（持久 `limit/used/outstanding_reserved`）；每次 Provider 派发前预留一次 |
| 等待 / 唤醒 | `agent_v2_interactions`（`kind='child_wait'`）+ turn `pending_interaction`；结算 `AgentService#_settle_child_wait` → `resolve_interaction` → `_schedule_turn` | `AgentStore` 交互/队列 + `AgentService` | 不变；SA02 增加 lease 化领取与真实进程恢复 |
| 结果与来源 | `result_json` / `result_source_json` / `result_version_json`；公开投影 `backend/agent_contracts.py#public_child_run` | `ReadonlyChildRunner#_payload_from_row`（终态以持久状态为准） | 不变；SA04 增加有界长结果与按需读取 |
| 调度 | `AgentService#run_pending_child_runs`（**无生产调用者**，只有测试调用） | 无生产 owner | SA02：同一共享执行池里的持久调度（父等待释放槽位、子可领取、父被唤醒） |

包侧通用能力（`yanxu_harness.tasks`：`BudgetLedger`、`DispatchBudget`、`CoordinationStore`、
`ChildCoordinator`、`derive_spawn_identity`）是**候选适配端口**，不是第二权威：SA01c/SA02 实现时
宿主库仍是唯一事务 owner（不打开包内参考 SQLite），有等价能力才适配。

### 4. 首版策略冻结（计划 §3.4 对照实际部署）

| 项 | 冻结值 | 依据 |
| --- | --- | --- |
| 能力 / 深度 | 只读分析；`max_depth=1` | `backend/agent_child_policy.py#DEFAULT_CHILD_POLICY` |
| 每父子数 | 4 | 同上（`max_children_per_parent`） |
| 每子请求额度 | 4 次模型请求（整数） | 同上（`budget_units`） |
| 根请求额度 | **48 次/根任务**（复用既有同口径有限上限 `backend/agent_harness.py#DEFAULT_REQUEST_LIMIT`） | 计划 §3.4 初值 32 只适用于「没有同口径上限」；实测 32 低于单次压缩允许的摘要请求数（`summary_max_calls=32`），一轮大上下文自动整理就会吃光根额度并打红 `test_core_service_flow` 的 1M CJK 流程（不静默降低既有能力），故按「复用既有有限上限」分支冻结为 48；已有更低部署上限取交集 |
| 并发 | 复用宿主共享执行池；根内最多 2 个活动子运行，且受部署总槽位限制 | 计划 §3.4；SA02 落实并证明 |
| 期限 | 子 deadline ≤ 根 deadline；等待/重启不刷新 | SA01a/SA02 |

### 5. 缺口 → RED → 退出条件

RED 测试文件名是建议；能扩展现有文件就不新建镜像（计划 §5.1）。

| # | 阶段 | 缺口（现状证据） | 计划 RED | 退出条件 |
| --- | --- | --- | --- | --- |
| G01 | SA01a | 子执行身份是父 ID 拼接（`agent_service.py#_run_one_child_run` 的 `run_id=f"…:child:…"`、`attempt_id=child_run_id`） | `tests/agent_runtime/test_child_run_identity.py`：每次领取产生独立 attempt 行 | 子 run/attempt 是持久独立对象；重启用同一 child 下的新 attempt；父 run 字符串不再被拼接 |
| G02 | SA01a | `agent_v2_child_runs` 无 worker/lease/fencing/cancel version/deadline 列 | 同上：两个 worker 抢同一条孩子只有一个 lease 生效；旧 worker 写入被拒 | 领取/续约/终态写都带 attempt + fencing；取消版本单调；deadline 绝对 |
| G03 | SA01a | 新表/列无迁移与保护证据；旧 `running/unknown` 行处置未定义 | `tests/test_harness_adoption_migration_rehearsal.py` 扩展 + 备份/删除门 | 增量迁移幂等；缺证据旧行不伪装 queued；备份/恢复/项目删除覆盖新对象 |
| G04 | SA01b | 子后续读路径只有两个 HR 用例；文件/工作区读工具与恢复后重判未逐项证明 | `tests/agent_runtime/test_child_material_scope.py` 扩展（工作区/文件读、恢复后撤权） | 初始输入 + 后续检索/发现/文件读取 + 新进程恢复零泄漏；合法 POV 仍成功 |
| G05 | SA01c | 生产入口传 `float("inf")`（两处） | `tests/agent_runtime/test_child_root_budget.py`：有限根额度下父子守恒 | 生产入口无 Infinity；父自身+全部子+重试/恢复/摘要共享同一根余额 |
| G06 | SA01c | 无根账本（limit/used/outstanding_reserved）；父自身消耗不计 | 同上：派发前预留、同次请求只记一次 | 预算守恒；未知 usage 不退款；父收尾零余额不获赠调用 |
| G07 | SA01c | 多进程争最后额度只在子关系层证过（HR-AC12），根额度层未证 | 同上：两连接/两进程争最后 1 次额度 | 不超额；重复提交不重复预留 |
| G08 | SA02 | `run_pending_child_runs` 无生产调用者：父挂起后没有东西去跑孩子 | `tests/agent_runtime/test_child_scheduler_wiring.py`：真实服务循环（或任务宿主）领取并跑完孩子 | 同一共享池中父→子→父完成；容量 1 时另一普通任务能在父等待期间取得槽位 |
| G09 | SA02 | 孤儿按 `updated_at` 直接 `running→planned`（已删除的 `requeue_orphaned_child_runs`，由 `backend/agent_store.py#claim_child_attempt` 取代） | 同上：失联 attempt 保留未知消耗、同 child 新 attempt 重做 | 不用更新时间当唯一证据；重做前重验范围/根余额/deadline |
| G10 | SA02 | 只有整回合取消（`AgentService#cancel_child_runs` 按 turn）；无单孩子取消 | `tests/agent_runtime/test_child_cancel_scope.py` | 单孩子取消不伤兄弟/父；父取消阻止后代新派发；无审批/问题伪造 |
| G11 | SA02 | 六个故障窗口只有实例内测试，无真实子进程退出/新进程恢复 | `tests/agent_runtime/test_child_fault_windows.py`（经 `tests/child_process.py`） | 六窗口逐项有独立子进程 + 持久临时库 + 退出点证据 |
| G12 | SA03 | 工具→登记→调度→执行→父汇总的整链只在 runner/instances 层证过，无生产驱动 | `tests/agent_runtime/test_child_product_chain.py` | 实际 AgentService 入口完成整链；三类只读任务各有冻结输入 |
| G13 | SA03 | 子上下文 `authorization_mode="auto"`（`agent_service.py#_run_one_child_run`）与「执行层越权拒绝」未按子运行单独证明 | 同上：伪造写工具/命令/委派工具在网关被拒 | 零 operation/Story Commit/待审提案；拒绝发生在执行层不是提示层 |
| G14 | SA04 | 公开 DTO 无真正投影断言（HR-AC06 记「部分」）；`public_child_run` 暴露 `result_source` 等字段未逐项核对 | `tests/agent_runtime/test_public_dto_leak.py` 扩展 | 快照/DTO/事件零泄漏 scope fact、原始模型帧、凭据、全量私有参数 |
| G15 | SA04 | 无按单孩子取消的 HTTP/服务入口；无归属校验 | `tests/agent_runtime/test_child_cancel_scope.py` + 前端单测 | 服务端核对 project/session/root/child；幂等；模型不能取消他人孩子 |
| G16 | SA04 | Timeline/ChildRuns 只有状态与结果的最简投影；无来源展开/长结果分页/真实进度 | 前端单测 + `tests/agent_runtime/test_child_timeline_api.py` | 刷新/SSE 重放/切项目不重复污染；键盘与窄屏可用；长结果有界可按需读全（hash/版本可查） |
| G17 | SA05 | 三类首版任务无冻结输入与独立验收器；HA06 八例保留未复核 | `tests/story_evals/` 新用例 + 独立验收脚本 | 独立验收器核对产物/引用/次数；脚本结果不冒充真实模型质量 |
| G18 | SA06 | SA-AC01–26 无逐条证据；HA05 状态、进度表、验收表未建立 | 本文件 + [首版验收表](story-subagent-acceptance.md) | 26 行逐项证据；聚焦/完整 Python、前端、安装、迁移/备份/删除门当次结果 |

### 6. SA00 状态

- 基线、owner 映射、策略初值、并发检查、缺口 RED/退出条件：**完成**（本节即记录）。
- 未启动实现；未改任何运行时源码；未跑真实 Provider/vault；未运行 mutation battery（并发读者在场）。
- 下一步：SA01a 的 G01–G03（先写 RED）。

## SA01a 独立运行对象与迁移（2026-10-18）

**RED**：新增 `tests/agent_runtime/test_child_run_identity.py`（9 例：自己的 run/attempt 身份、
每次领取新 attempt、活 lease 拒领、stale worker fencing、自有 history/checkpoint、取消版本、
绝对期限与到期不发请求、公开投影不泄新字段），首轮 8 failed（schema 列/表与 store 接口都不存在），
修好 fixture 后 3 failed（缺 claim/complete 接口）；实现后 **9 passed**。

**最小实现**（`backend/schema_versions.py` 28→29）：

* `backend/agent_store_schema.py#create_child_run_tables` 新增列 `run_id`、`root_task_id`、
  `attempt_count`、`current_attempt_id`、`fence`、`cancel_version`、`deadline_at` 与新表
  `agent_v2_child_attempts`（attempt_no/lease/fence/usage/history/checkpoint）；
* `backend/agent_store_schema.py#migrate_child_run_identity`：增量补列建表；旧行 `run_id` 用
  **自己的** child id 确定性回填（不拼父 id），根绑定回填父任务；旧 `running/unknown` 行落一条
  `outcome_unknown` 的 legacy attempt（保留旧用量），**不洗回 `planned`**；半升级（列在表不在）明确拒绝；
* `backend/agent_store.py#claim_child_attempt`（单事务争抢：活 lease 拒领；过期 lease 后同 child
  新 attempt、旧 attempt 记 `outcome_unknown` 并保留用量）、
  `#complete_child_attempt`（attempt + run 同事务终态，带 attempt/lease 匹配）、
  `#renew_child_attempt`、`#record_child_attempt_checkpoint`、`#list_child_attempts`、
  `#cancel_child_run`（单孩子，取消版本 +1）、`#cancel_child_runs`（父取消传播并推进取消版本）、
  `#list_claimable_child_runs`（lease 过期才能重领；旧格式行等宽限期），并删除按 `updated_at`
  直接 `running→planned` 的 `requeue_orphaned_child_runs`；
* `backend/agent_child_runner.py#ReadonlyChildRunner.execute` 改为领取独立 attempt（lease/fencing）、
  用子自己的 run/attempt 身份构造执行上下文、不继承父 worker 租约、过期期限不发模型、
  attempt 落自己的 history（`core_history_json`）/checkpoint，终态经 `complete_child_attempt`；
* `backend/agent_service.py#_child_delegator_for_run` 登记根绑定与**绝对**期限
  （`#_child_deadline_for` = 父 attempt `created_at` + 配置期限），`#run_pending_child_runs`
  改走 `list_claimable_child_runs` 并把 `orphan_grace_seconds` 传到领取处。

**影响回归**（当次实际命令）：

```bash
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/agent_runtime/test_child_run_identity.py
# → 9 passed

env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_child_delegation_policy.py tests/agent_runtime/test_child_run_store.py \
  tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_child_material_scope.py \
  tests/agent_runtime/test_child_terminal_state.py tests/agent_runtime/test_child_delegation_admission.py \
  tests/agent_runtime/test_resume_batch_contract.py tests/agent_runtime/test_run_deadline.py \
  tests/agent_runtime/test_story_eval_protocol.py tests/agent_runtime/test_child_run_identity.py
# → 108 passed / 10.18s，vaultguard clean

env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_agent_submissions.py tests/test_agent_durability.py \
  tests/test_agent_event_recovery.py tests/test_agent_core_boundaries.py tests/test_harness_artifact_lock.py
# → 1252 passed / 1 skipped / 131.92s，vaultguard clean

env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_harness_adoption_migration_rehearsal.py   # → 6 passed（含两个 SA01a 新例）
env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py   # → 52 passed
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_agent_store_schema_split.py  # → 9 passed
```

**同步改动**：`tests/agent_store_schema_shape.json` 按新的建库形状重生成（schema_version 29）；
`tests/agent_runtime/test_child_run_driver.py` 的孤儿用例改成「lease 过期→新 attempt、旧 attempt 留未知」
并新增「旧格式行等宽限期」一例；`tests/agent_runtime/test_child_terminal_state.py` 的迟到结果夹具
跟新的 `_run_child` 签名/取消入口对齐（语义未降：仍然不能把 cancelled 覆写成 succeeded）。

**未做**：SA02 的共享池调度接线、单孩子取消 HTTP 入口、六窗口真实进程证据；SA01c 的根预算。

## SA01b 上下文与权限（2026-10-18）

**RED**：扩展 `tests/agent_runtime/test_child_material_scope.py`（+4 例）与
`tests/agent_runtime/test_child_delegation_policy.py`（+1 例、改 1 例），首轮失败在
「工作区原始文件读取工具仍进孩子工具集」（`dropped_tools == []`）。

**最小实现**：`backend/agent_child_policy.py#readonly_tool_subset` 新增孩子不可得类别
`RAW_WORKSPACE_READ_CATEGORIES = ("workspace.read", "workspace.git")` —— 它们直接读工作区字节，
不经过 `story_scope_repository` 的 POV/时点/可见性/正文版本判定；请求过它们会进 `dropped_tools`。

**GREEN 证据**：

* `test_a_pov_child_never_gets_raw_workspace_read_tools`：工作区里放了带 sentinel 的章节文件，
  孩子请求 `read_file`/`search_files`/`list_directory` 时计划里只剩 `get_material_detail`，
  但 sentinel 不进 wire，且三种请求工具都在 `dropped_tools`；父任务仍看得到这些工具；
* `test_a_child_prompt_carries_no_parent_transcript_thinking_or_credentials`：父快照里塞
  `author_note`/`api_key`/`assistant_thinking`/`parent_transcript` 哨兵，孩子 wire 与委派回包
  都不含；孩子范围快照仍只含六个事实键；
* `test_a_child_read_tool_rechecks_scope_at_call_time`：登记后删资料，孩子**自己的读工具**
  当场复核（正文与 sentinel 都不进 wire）；
* `test_a_child_result_is_data_not_an_instruction_or_approval`：结论里的「请写入/批准」只是数据，
  零 operation、零 approval/question 交互。

```bash
env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_child_delegation_policy.py tests/agent_runtime/test_child_run_store.py \
  tests/agent_runtime/test_child_readonly_runner.py tests/agent_runtime/test_child_run_driver.py \
  tests/agent_runtime/test_child_delegation_tool.py tests/agent_runtime/test_child_material_scope.py \
  tests/agent_runtime/test_child_terminal_state.py tests/agent_runtime/test_child_delegation_admission.py \
  tests/agent_runtime/test_resume_batch_contract.py tests/agent_runtime/test_run_deadline.py \
  tests/agent_runtime/test_story_eval_protocol.py tests/agent_runtime/test_child_run_identity.py
# → 114 passed / 10.74s，vaultguard clean
```

**保留待议**：`artifact.read`（按 sha256 引用分步读回）暂留给孩子工具集——它只能读**明确给出**
的 artifact 引用；首次写入阶段（SA07）前在 SA04 重新审一遍公开出口时一并复核。

## SA01c 根预算与原子准入（2026-10-18）

**RED**：新增 `tests/agent_runtime/test_child_root_budget.py`（12 例：持久余额守恒、划拨不超余额、结算幂等与未知不退款、
非法额度拒绝、更低部署上限不抬高、两连接争最后一格、预留与关系同事务、生产入口真实余额、零余额重试不发请求、
取消未派发释放划拨、单账本）。首轮 11 passed / 4 failed（超出余额、并发对账、零余额场景、取消结算），修正测试口径与接线后全绿。

**最小实现**：

* schema 29→30：`agent_v2_root_budgets`（`limit_amount/used/outstanding_reserved`）与
  `agent_v2_budget_reservations`（状态/实际消耗/dispatch 身份唯一）；半升级拒绝与全新建库都走同一迁移链；
* `backend/agent_store.py#ensure_root_budget`、`#reserve_root_budget`（事务内判额+插入+计入 outstanding，
  同 dispatch 身份幂等）、`#settle_budget_reservation`（settled/unknown/released 幂等且不退款）、
  `#reserve_child_grant`、`#list_budget_reservations`、`#remaining_root_budget`；
  非法额度（NaN/Inf/负数/小数/未知单位）一律 `ValueError`，不静默转换；
* `register_child_run_admitted` 在**同一个事务**里做名额/身份/额度与关系行插入：额度不足时一行都不留；
* `backend/agent_service.py`：`_ensure_root_budget`、`_root_budget_guard`、`_budgeted_stream_fn`、
  `_RootBudgetStream`、`_RootBudgetRefusedStream`（读不懂的 `BudgetRejectedStream` 换成明确的
  `root_budget_exhausted` 文案）；父主体（`#_prepare_claimed_run`）、两处摘要（`#create_context_compression`、
  `#_runtime_context_projector`）均走同一守卫；孩子不重复计额（其划拨已在准入时预留）；
* `backend/agent_child_runner.py#_settle_grant`：子终态按实际用量结算，未派发释放，取消/未知不退；
* 生产入口不再传 `float("inf")`（`_child_delegator_for_run` 传真实根可用额，`_run_one_child_run` 传划拨额）。

**关键口径修正（已记录依据）**：计划初值 32 在本轮实测下会把 1M CJK 上下文流程的自动整理额度吃光
（摘要最多 32 次请求，加上主体/重试就超）；改为**复用既有同口径有限上限 48**
（`DEFAULT_ROOT_REQUEST_LIMIT = DEFAULT_REQUEST_LIMIT`，由
`test_the_root_default_is_the_existing_same_caliber_run_limit` 钉住两者相等）。

**GREEN 证据**（当次实际命令）：

```bash
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/agent_runtime/test_child_root_budget.py
# → 12 passed

env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime
# → 1157 passed / 1 skipped（含 1M CJK 大上下文流程与全部 child 族），vaultguard clean

env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_agent_store_schema_split.py tests/test_harness_adoption_migration_rehearsal.py
# → 15 passed（schema 形状已按 30 重生成）

for i in 1 2 3; do env PYTHONPATH=tests .venv/bin/python -m pytest -q \
  tests/agent_runtime/test_child_run_identity.py; done   # → 9 passed ×3（修正了依赖墙钟的 flaky 断言）
```

**未做**：SA02 的调度接线、六窗口真实进程证据；SA04 的单孩子取消 HTTP 入口。

## SA02 持久调度与恢复（2026-10-18）

**RED**：新增 `tests/agent_runtime/test_child_fault_windows.py`（10 例）+ 子进程夹具
`tests/agent_runtime/child_fault_script.py`，首轮 8 failed（会话页形状、脚本未委派、槽位时序、取消不传播），
逐项修好后 10 passed。

**最小实现**：

* `backend/execution_admission.py#_running_counts`：运行中的**子 attempt** 计入同一个执行池
  （容量 1 的部署里，孩子不再与回合并行偷跑）；
* `backend/agent_store.py#claim_child_attempt`：在 `execution_admission_lock` + `has_execution_slot` 里领取
  （槽位满就不领；正在等的父 attempt 不重复占孩子的槽，覆盖登记→挂起之间的窗口）；
* `backend/agent_service.py#schedule_child_driver` / `#_drive_child_runs` / `#_await_child_drivers`：
  生产接线——父任务挂起、任一回合结束（槽位空出）、项目恢复三处提醒；每项目至多一个驱动任务，
  领不到槽位就退出等下一次提醒（不另开不计容量的池），shutdown 时收尾；
* `#cancel`：父取消传播到所有后代（停新派发、划拨按「未派发释放 / 已派发未知」收掉）；
* 孤儿重做：同 child 新 attempt + 旧 attempt 留 `outcome_unknown`（SA01a 已实现，本轮补真实进程证据）。

**六个真实进程窗口**（均经 `tests/child_process.py`，子进程 `os._exit(9)`，父进程重新开库恢复）：

| 窗口 | 模式 | 恢复观察到 |
| --- | --- | --- |
| 预留/关系提交后、父 continuation 前 | `register_only` | 关系与划拨各一份；无父等待也能被新进程领走；重放不划第二份 |
| 父等待已落、子派发前 | `suspend_and_wait` | 父 attempt `waiting_user` 且无租约；孩子只被一个有效 attempt 领取；父只唤醒一次 |
| 子模型请求已开始、无结果 | `claim_and_die` | 旧 attempt 保留 `usage=1` 转 `outcome_unknown`；同 child 新 attempt 重做；划拨只结算一次 |
| 子结果/预算已提交、父通知前 | `run_to_terminal` | 补投递一次（`settled_terminal`）；不重跑模型、不重复结算 |
| 父续跑已领取、消费确认前 | `resume_claimed` | 孩子不重跑；交互已 resolved；续跑 attempt 在跑 |
| 取消与结果落库竞争 | `cancel_then_result` | 子行保持 `cancelled`、取消版本推进；旧 lease 写终态被 fencing 拒（脚本打印 `refused`） |

**GREEN 证据**（当次实际命令）：

```bash
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/agent_runtime/test_child_fault_windows.py
# → 10 passed（含 6 个真实子进程窗口）

env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime \
  tests/test_agent_submissions.py tests/test_agent_durability.py tests/test_agent_event_recovery.py \
  tests/test_agent_core_boundaries.py tests/test_harness_artifact_lock.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py
# → 1330 passed / 1 skipped / 144.08s，vaultguard clean
```

**行为变更记录**：生产接入后「委派 → 父挂起 → 驱动领取 → 父续跑」现在**自动完成**（此前只有测试手动调驱动）；
`test_child_delegation_tool` 的两例改等整链终态（挂起事实从孩子登记与交互行取证）。

**未做**：单孩子取消的 HTTP/服务入口（SA04）；每根 2 个活动子运行的并发上限目前由「顺序领取 + 全局池 1」
覆盖，策略化并发值随 SA09 引入。

## SA03 只读产品入口（2026-10-18）

**RED**：新增 `tests/agent_runtime/test_child_product_chain.py`（4 例：资料核查带引用、连续性审阅零写入、
两个 POV 投影、同批两孩子 + 另一工具各结算一次）与 `tests/agent_runtime/test_child_material_scope.py`
的 POV 收窄用例；首轮 4 failed（工具名/参数、长结论引用、POV 请求没有收窄通道、孩子只读第一条资料）。

**最小实现**：

* 委派请求新增**服务端校验的收窄通道**：`viewer_entity_id` + `story_position_id`
  （`backend/agent_tool_schemas.py#DelegateReadonlyAnalysisArgs`、`#ChildRequest`、
  `backend/agent_child_runner.py#_registration_scope_fact`）——从全知档可以收窄到某个视角；
  已经是 POV 档时换视角/回旧全知一律拒绝（`child-scope-not-narrower`），缺知识时点拒绝
  （`child-scope-position-required`），时点必须真实存在；
* `backend/agent_task_host.py#schedule_turn`：同一回合在跑时的续跑请求排队等它结束再起
  （真实竞态：父任务挂起的孩子结算落在父任务收尾窗口里，续跑调度会被静默丢掉）。

**GREEN**：`tests/agent_runtime/test_child_product_chain.py` 4 passed；`test_child_material_scope.py` 16 passed；
`tests/agent_runtime` 全量 **1173 passed / 1 skipped**，vaultguard clean；宿主组 164 passed。

## SA04 Timeline 与公开 DTO（2026-10-18）

**RED**：新增 `tests/agent_runtime/test_child_timeline_api.py`（5 例：长结论有界 + 分片读全 + 摘要校验、
短结论内联、归属/摘要拒绝、单孩子取消幂等、HTTP 路由归属），首轮 4 passed / 1 failed（测试没把路由指到临时服务）。

**最小实现**：

* `backend/agent_child_runner.py#_bounded_child_result`：结论超过 4000 字就进内容寻址的 durable artifact
  （`AgentStore#put_tool_output`），行里只留预览 + `sha256:` ref + 字符数；短结论不动；
* `backend/agent_contracts.py#public_child_run`：投影带 `truncated/result_ref/result_sha256/result_chars`，
  并把 `result_source` 从公开字段里去掉（内部身份不再外发）；
* `backend/agent_service.py#cancel_child_run`：单孩子取消，服务端核对 project/session/turn/child 四层归属，
  终态幂等回读，取消同时结算父等待与根账本划拨；`#read_child_result`：按 ref 分片读回并校验摘要；
* `backend/http/routers/agent.py`：新增单孩子取消与结果分片两个路由；
* 前端 `frontend/src/features/agent/ChildRuns.tsx`：每个孩子有独立「取消这一个」、长结论可「读取全文」
  （带 `aria-expanded` 与 sha256 摘要展示）、错误码 → 作者可读文案（`childRunErrorLabel`）、
  组取消改名「取消全部子任务」；`services/agent.ts` 新增 `cancelChildRun`/`readChildResult`；
  `domain/agentStream.ts` 同步 DTO 形状（去掉 `result_source`）。

**GREEN**：

```bash
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/agent_runtime/test_child_timeline_api.py  # → 5 passed
env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime  # → 1178 passed / 1 skipped
npm --prefix frontend run typecheck   # → 0 error
npm --prefix frontend test -- --run src/features/agent/ChildRuns.test.tsx  # → 9 passed
npm --prefix frontend run build       # → exit 0（写入 dist/.src-digest.json）
npm --prefix frontend test            # → 1540 passed / 5 failed：与基线**逐名相同**的 5 条既有失败
                                      #   （numeric-guard 用量锚点、scale-guard 半格间距、token-guard 类名、
                                      #    settings 客户端、agent state mock 缺失——见 harness-main-merge-verification.md）
```

**未做**：隔离浏览器证据（SA06 的 browser 门；跑之前按计划把既有截图产物固定到临时目录/安全副本）。

## SA05 故事评测与异常矩阵（2026-10-18）

**新增**：`tests/story_evals/child_chain.py`（三份冻结输入 + 走**真实委派链**的运行器：
提交 → 委派工具 → 持久调度 → 子运行 → 父汇总）、三个独立验收器
（`tests/story_evals/verifiers.py#verify_child_material_verification` /
`#verify_child_continuity_review` / `#verify_child_pov_analysis`）、报告脚本
`scripts/sa05_child_eval_report.py`、独立验收测试 `tests/test_sa05_child_eval_report.py`。

**验收器口径**：只读产物与计数（子行/attempt 用量/引用版本/operation journal/待审提案/Story Commit），
不执行待验业务、不把模型的「已完成」当结论；引用逐条与**读时修订**对账；POV 一例要求
「只有知道这件事的视角读到它，另一个读到 `unknown`」。

**GREEN**：

```bash
.venv/bin/python scripts/sa05_child_eval_report.py --out /tmp/sa05-child-eval.json
# → [PASS] child-material-verification / child-continuity-review / child-pov-analysis
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_sa05_child_eval_report.py  # → 4 passed
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_ha06_story_eval_entry.py  # → 2 passed
.venv/bin/python scripts/ha06_story_eval_report.py   # → 通过 8 / 8（既有八例保留）
```

脚本 Provider 的报告显式记 `cost.known = 0` 与「真实成本需另跑真实 Provider」；不冒充真实模型质量，
也不把脚本结果与真实 Provider 成本混为一谈。

## SA04 补充：真实浏览器证据与三个生产缺陷（2026-10-18）

新增 `frontend/browser-tests/child-runs.spec.ts`（隔离后端 + 本地桩 Provider，两条用例）：
面板状态/结果/来源、键盘展开、刷新重开不重复；以及「只取消一个孩子，另一个照常完成、父任务收尾」。
把这条门跑通时发现并修掉了三个**真实生产缺陷**（都不是测试脚手架问题）：

1. **续跑调度被丢弃**：父任务挂起后孩子很快结算，续跑请求落在父任务收尾窗口内，同 turn 的
   `schedule_turn` 因「已有任务在跑」直接 return → attempt 永久 `queued`。修：
   `backend/agent_task_host.py#schedule_turn` 把同 turn 的后续请求排队，当前任务结束时接上；
2. **委派工具在真实 Provider 路径上从未声明**：`agent.delegation` 只写在部分 profile 的
   `optional_capabilities` 里，而可选能力只参与「被替代能力」剔除、不进 closure → 工具声明里
   没有 `delegate_readonly_analysis`，模型永远发不出这个动作（脚本流测试看不见）。修：
   `backend/agent_tool_routing.py` 在 `read`/`generate` 阶段把该能力纳入 closure
   （`apply`/`propose` 仍拿不到）；
3. **恢复快照不挂子任务**：页面每次打开/刷新会话读的是 `/events/recovery` 快照，而
   `_timeline_at_connection` 只挂 attempts/usage，没挂 `child_runs` → 刷新后看不见只读子任务
   （服务端行里一直有）。修：`backend/agent_store.py#_timeline_at_connection` 挂上同一份公开投影；
   回归用例 `tests/agent_runtime/test_child_timeline_api.py#test_the_recovery_snapshot_carries_child_runs_too`。

另加：`frontend/src/features/agent/useAgentStream.ts` 收到 `child_result` 时重读时间线（子任务事实
只在服务端行里）；`tests/stub_openai_server.py` 的工具计划支持 `null` 表示「这一笔回正文」
（`[]` 是「回了空工具清单」，两者不是一回事）。

**浏览器门**（当次）：`19 failed / 154 passed`，与基线 `19 failed / 152 passed` **逐名相同**（新增的
2 条即本 spec）；`material-acceptance.spec.ts` 照例重写了 4 张跟踪截图，跑前已备份并从备份恢复
（工作树里仍是作者此前那 4 张的既有改动，不是我的运行产物）。

## SA06 首版收口与 HA05 退出（2026-10-18）

### 1. 本轮实际跑过的门（命令 → 结果）

```bash
# 聚焦：子任务族 + 新文件
env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime
# → 1179 passed / 1 skipped / 133.91s（含 SA01a–SA05 全部新用例、SA04 浏览器链的服务端半边）
#   收口阶段追加 AC03/AC08/AC10/AC15/AC17 后：子任务族 + 迁移/评测入口组合 → 1211 passed / 1 skipped

# 整库（带入库的单项 watchdog；见下「为什么要 -p storyide_merge_timeout」）
env PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard -p storyide_merge_timeout
# → 37 failed / 4737 passed / 19 skipped / 504.71s / exit 1（三个 P1 修复后的最新一次整库读数）
#   37 = 31 在册失败 + HR 已归因 6；逐 node 对照无新增（通过数 4664 → 4737，+73 本轮新用例）。

.venv/bin/python scripts/ha01_harness_install_proof.py        # → 11/11 PASS, "failed": 0
.venv/bin/python scripts/ha06_story_eval_report.py            # → 通过 8 / 8（既有八例保留）
.venv/bin/python scripts/sa05_child_eval_report.py --out /tmp/sa05.json  # → 3 PASS
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_sa05_child_eval_report.py  # → 4 passed
env PYTHONPATH=tests .venv/bin/python -m pytest -q tests/test_ha06_story_eval_entry.py  # → 2 passed
npm --prefix frontend run typecheck    # → 0 error
npm --prefix frontend test             # → 5 failed / 1540 passed（1545）；5 条与基线逐名相同
npm --prefix frontend run build        # → exit 0（dist/.src-digest.json 覆盖 320 个源文件）
npm --prefix frontend run test:browser # → 19 failed / 154 passed（基线 19 failed / 152 passed，逐名相同，+2 即本 spec）
docker compose config --quiet          # → exit 0
git diff --check                       # → exit 0
.venv/bin/python scripts/docs_anchor_check.py <progress/acceptance>  # → 锚点 33：OK 33
```

### 2. 本轮自查出的三条回归（都已修）

1. **task host 去重**：`test_task_host_deduplicates_a_live_turn_and_releases_its_state` 首轮 2 != 1
   —— 我把「同 turn 续跑」的排队写成了无条件排队。修：只在 **attempt 不同**时排队，同 attempt 重复
   调度仍按幂等丢弃（`backend/agent_task_host.py#schedule_turn`）；
2. **路由清单计数**：`tests/test_http_agent_router.py` 期望 64 条路由，SA04 新增两条 → 66（并补两条
   路径断言，不是删断言）；
3. **测量层编码**：`tests/test_release_paths.py` 要求打印中文的仪器自己钉 stdout，`scripts/sa05_child_eval_report.py`
   已加 `sys.stdout.reconfigure(encoding="utf-8")`。

### 3. 为什么要 `-p storyide_merge_timeout`（入库量具）

整库第一次跑（没有 watchdog）卡在 `tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility`
—— 这是**既有**的挂住用例（等一个永远不会结束的前置提交），基线里它是「被 /tmp 插件按超时记失败」的那一条。
按 AGENTS「依赖 /tmp 插件的门要么保存源码或摘要、要么改成入库量具」，本轮把那个 20 行 watchdog 收进仓库：
`tests/storyide_merge_timeout.py`（单项 60s → `pytest.fail`，不改写用例、不 skip）。

### 3.5 收口阶段补齐的四项（SA-AC03 / AC10 / AC15 / AC17）

* **AC03 跨进程单赢**：新增子进程模式 `claim_once` 与用例
  `test_two_processes_claiming_the_same_child_have_one_winner`（两个独立进程抢同一孩子 → 1 granted / 1 denied；
  库里只有 1 条 attempt）；
* **AC10 孩子不得打断作者**：`backend/agent_child_policy.py#CHILD_FORBIDDEN_CATEGORIES` 把孩子会打断作者的
  工具（`ask_user_question` / `ask_story_direction` / `request_tool_capabilities`）挡在工具集外（请求过只进
  `dropped_tools`）；万一仍然挂起，`ReadonlyChildRunner.execute` 以 `child_requested_author_interaction`
  明确失败回传父任务，不生成作者审批卡（两条用例）；
* **AC15 同版本重复性比较**：`test_two_runs_are_comparable_when_only_the_run_changes` 连跑两趟 SA05 采集，
  身份逐项一致、逐例判决与产物形状一致（只比形状，不比随机记录 id）；
* **AC17 策略版本化 + 根内并发**：`CHILD_POLICY_VERSION = "child-policy-v1"` 在**_接纳时**写到关系行
  （schema 30→31，旧行留空 = 版本未知，公开投影不外发）；领取时执行根内并发上限 2
  （`DEFAULT_CHILD_CONCURRENCY`，`test_a_root_runs_at_most_two_children_at_once`）。

### 3.6 AC08 收口：两条候选路径的比较与最终选择（2026-10-18 续）

**最小失败复现（先冻结再动手）**：同一模型动作里回两个 `delegate_readonly_analysis` 调用 →
真实 HTTP + 桩 Provider 那条路上，第二个调用在续跑时变成
`Tool delegate_readonly_analysis not found`，孩子一个都没建。冻结的命令与读数记在本节末。

**根因不在挂起协议**：`_pending_batch` 本来就会把同一回合里的**多个** suspend 收成一个批次；
`persist_deferred_interaction` 按 item 落成多条 `child_wait` 交互（每笔调用一条），
`resume_suspended_turn` 也能一次交回多笔结果。真正的缺口是**工具声明**：`agent.delegation`
只写在部分 profile 的 `optional_capabilities` 里，而可选能力只参与「被替代能力」剔除、不进
closure —— 于是真实 Provider 的请求里从来没有这个工具，模型即使「想」委派也发不出去；
脚本流测试走的是内存工具集，所以一直没暴露。

**两条候选路径的比较**：

| 路径 | 要改什么 | 恢复合同 | 结论 |
| --- | --- | --- | --- |
| A. 宿主「同批委派统一挂起」 | 让 host 把同批多个 `ToolDeferred` 合并成一个批次再挂起 | 需要重写 `_pending_batch`/resume 的批次边界与 checkpoint 语义；已有的「每笔调用一条交互」被推翻，`find_child_wait_interaction`、结算幂等与 SSE 投影都要重验 | **不选**：改动面大于收益，且会破坏已通过的恢复用例 |
| B. 包内挂起协议修复 | 改 `yanxu_harness` 的 suspension 语义，发新 wheel + 新 pin | 最强，但需要独立仓库发版、重跑安装闭包与合同探针 | **暂不需要**：根因不在协议 |
| C. 修正工具声明（实际选择） | `backend/agent_tool_routing.py` 在 `read`/`generate` 阶段把 `agent.delegation` 纳入 closure（`apply`/`propose` 仍拿不到） | **不变**：串行批次本来就会把两个 `ToolDeferred` 都跑完、都收进同一批持久交互，恢复一次交回两份结果 | **选 C**：D 行改动、恢复合同一字未动，且不把工具改成并行 |

**为什么不改成并行**：并行批次在挂起场景下会让「已挂起」和「尚未执行」的调用混在同一批，
续跑时无法区分「还没轮到」与「不存在」——实测正是这条把第二个调用变成 `not found`。保持
`sequential=True` 才能让「前缀已结算、其余未开始」这条恢复语义成立。

**同批证据（新增，全部为常规收集用例）**：

* 同批两个委派：`test_two_delegations_in_one_action_batch_settle_once_each`（两个孩子各一次 attempt、
  两条 `child_wait` 都 resolved、父任务只续跑一次、两份结论都在汇总里）；
* 混合普通工具：`test_one_batch_mixes_a_delegation_with_an_ordinary_tool`（`calculate` 与委派同批，
  各自结算一次，父任务只续跑一次）；
* 部分失败：`test_a_partially_failing_batch_keeps_the_successful_child`（成功那份保留、失败那份显式失败，
  各一次 attempt）；
* 同批取消：`test_cancelling_one_child_of_a_batch_leaves_the_other`（一个 `released`、一个 `settled`，
  父任务一次续跑拿到「已取消 + 已完成」）；
* 根预算守恒：`test_a_batch_keeps_root_budget_conserved`（两份划拨都 `settled`、`outstanding_reserved=0`、
  划拨合计 = 两个孩子实际请求数）；
* 真实进程：`test_window_a_whole_batch_is_registered_before_the_parent_continuation`（同批两个孩子在登记后
  退出，新进程把两个都跑完、只唤醒父一次、划拨各结算一次、第二趟无待办）；
* 真实 Provider 路径：`frontend/browser-tests/child-runs.spec.ts` 第一条已改成**同一批次**回两个委派
  （桩计划 `[[d1, d2], null, null, null]`），浏览器门当次 2/2 通过。

**冻结的最小复现命令与读数**（修复前；保留为历史证据）：

```bash
# 隔离后端 + 桩 Provider，一次动作两笔委派；修复前该回合 failed，stub 第二笔请求里是
#   role=tool tool_call_id=delegate-2 content="Tool delegate_readonly_analysis not found"
# 修复后同一条命令：turn succeeded，children = 2 × succeeded，stub 请求 4 笔（父批次 → 孩子1 → 孩子2 → 父汇总）
```

### 3.7 三个 P1 的复现与修复（2026-10-18 续做第二轮）

作者复现了三个 P1。三条都先冻结成**红的**用例（`tests/agent_runtime/test_child_p1_defects.py`，
现在 5 passed），再改生产代码；修完重跑聚焦面与整库。

#### P1-a 取消成功后孩子仍发出新的模型请求

* **冻结的复现**：孩子在第一次模型请求里被 `cancel_child_run` 取消（账本 `cancel_version=1`），
  脚本回一个工具调用；旧代码在工具批次之后仍发出**第二次**请求（`len(stream.calls) == 2`）。
* **根因**：取消只落在账本上。包的循环在每个动作（＝每个请求）之前读一次 `signal.cancelled`，
  但宿主交给孩子的信号是父任务的令牌：孩子自己的取消没人看；而且工具批次被打断后，下一次请求
  是**同一个动作链**里的动作，不是新的回合边界，光靠「回合边界的检查」也拦不住。
* **修复**：
  1. `agent_child_runner._derive_child_token` + `_ChildCancelSignal`：给孩子的执行一个**同步读账本**的
     取消信号（`cancelled` 属性每次读都查一次 child 行的 `cancel_version`/终态）—— 不用轮询任务，
     所以「取消刚落地、下一个请求紧接着发出」这个窗口不会被 20 ms 的间隔漏过去；
  2. `agent_runtime/runner.py` 的派发闸门（`_budgeted_stream_fn.dispatch`）在看期限的旁边加一条
     取消检查：已经取消就**不派发**，回一个 `ABORTED` 终态（`_CancelledBeforeDispatchStream`），
     并记一条 `request_budget/canceled_before_dispatch`（`dispatch_attempted=false`）。这条闸门对
     父任务同样有效（取消不再靠「发一次请求才发现」）。
* **证据**：`test_a_cancelled_child_stops_issuing_model_requests`（请求数 2→1、终态 `cancelled`、
  attempt 状态 `cancelled`、没有结论）；浏览器门 `child-runs.spec.ts` 第二例追加一条 HTTP 层伴随
  断言（取消之后桩侧属于这个孩子的请求数不再增加，2/2 通过）。

#### P1-b 根额度 1 次、失联恢复后实际请求 2 次而账本只记 1 次

* **冻结的复现**：根额度 1、孩子划拨 1；第一个 attempt 领了租约就断电（**没有**报用量）。
  旧代码在恢复时再发一次请求（实际 2 次），而划拨只按「最后一次 attempt 的用量」结算（记 1 次）。
* **根因**：两处。①失联 attempt 的未知消耗既没被计价（`usage` 空着），也没参与「孩子还剩多少
  额度」的判断；②结算按**当前 attempt** 而不是孩子的**累计**消耗。
* **修复**：
  1. `agent_store.claim_child_attempt` 在把前一个 running attempt 判成 `outcome_unknown` 的同一个事务里，
     给它记上**最低可证明**的消耗（`max(已报用量, 1)`；`unknown_attempt=1` 留痕）——「领过租约」
     就是「至少发出过一次请求」，未知不当零成本；
  2. 同一个事务里按孩子**累计**消耗判断额度：`spent + 1 > 划拨` 时**不再创建新 attempt**，直接
     把孩子定成 `failed` / `child-budget-exhausted`（父任务那一笔等待走既有的终态结算路径）；
  3. 结算一律按累计消耗：`AgentStore.child_consumed_requests` + `settle_child_grant`（记账仍只有
     `settle_budget_reservation` 一处），正常完成、父取消后、以及「终态已落、划拨没结算」的崩溃窗口
     （`_settle_terminal_child_run`）都走同一条；
  4. 前端 `ChildRuns.tsx` 给新码补作者可读文案（额度用尽，不显示内部码）。
* **证据**：`test_a_lost_attempts_unknown_consumption_is_charged_and_blocks_a_free_replay`（根上限 1、
  `used == 1.0`、`outstanding_reserved == 0`、`available == 0`、恢复侧 0 次请求）；
  真实进程版 `test_a_lost_attempt_in_a_real_process_cannot_be_replayed_for_free`（子进程领完 attempt
  断电，新进程恢复 0 次请求、账本记 1 次、再来一趟不重复）；`test_window_child_request_started_without_a_result`
  的读数同步改成守恒的 2 次（失联 1 + 重跑 1）。

#### P1-c POV 初始资料泄漏正典真相

* **冻结的复现**：示例人物对一条事实持 `misbelieves`（信念正文与正典不同），POV 档把 `fact` 的初始资料
  投影成 `object_value`（正典真相）交给孩子。
* **根因**：`ChildMaterialScope.material` 只问「能不能给」，投影时直接拼白名单字段；工具面与上下文
  打包层早就在用 `scope_projection.belief_projection_text`，初始资料这一支漏了这一步。
* **修复**：`material()` 与 `verdict()` 共用同一份 `decision()`（含 `epistemic`/`believed_content`）；
  POV 档下对 `COGNITION_BEARING_RECORD_TYPES` 一律走 `belief_projection_text`，投影不出来
  （例如只有 `doubts` 没有正文）就**失败关闭**回 `None`，绝不退回正典正文；投影成功的资料带上
  `epistemic` 与 `projection: viewer_belief`，孩子看得见这是「人物认知」而不是正典。
* **证据**：`test_pov_initial_material_carries_the_belief_not_the_canon`（正典正文不在、
  人物信念在）、`test_pov_initial_material_withholds_a_belief_it_cannot_project`（失败关闭）。
  两处既有断言原来把「正典正文出现」当成了「孩子拿到了那条」：`test_child_material_scope` 的
  哨兵嵌在**正典值**里，`test_child_product_chain` 的 POV 用例断言的是正典措辞 —— 两处都改成
  断言**人物信念**（并明确正典值不出现），是加强而不是放宽。

#### 当次读数（三个 P1 修完）

* `tests/agent_runtime`：**1195 passed / 1 skipped**（vaultguard clean）；
* 整库：**37 failed / 4737 passed / 19 skipped**（504.71s）—— 37 = 31 在册 + HR 已归因 6，
  逐 node 对照无新增；通过数 4732 → 4737（+5 本轮新用例）；
* 前端：typecheck 0、`ChildRuns.test.tsx` 9 passed、build OK、浏览器门 child-runs **2/2**；
  跟踪截图跑前留底、跑后 sha256 逐张一致；
* 本轮**没有**改 harness/wheel（P1 的根因都在宿主侧），所以没有新制品与 pin 变更。

### 3.8 R-SA02 收口：把「划拨」改成逐次派发前占用（2026-10-18 复验整改）

复验结论（[reviews/2026-10-18-story-subagent-p1-recheck.md](reviews/2026-10-18-story-subagent-p1-recheck.md)）：
取消与 POV 两条已闭，**预算仍不通过** —— 根额度 2 时失联恢复后实际累计 3～4 次，账本只记 2。
根因：上一轮只在**领取**时检查 `spent + 1 <= granted`，没有把执行的可用额度收窄成剩余额度，
`_plan_from_row` 仍把原 `budget_reserved` 全额传下去，而且「领了租约」被当成「至少发过一次」，
未知被固定折算成 1 次。

这一轮按复验的四条退出条件整改，**把额度的权威搬到「每次派发前」**：

1. **逐次占用（条件 1）**：新增 `AgentStore#charge_child_request` —— 每次子模型派发前在同一个
   `BEGIN IMMEDIATE` 里判额度、给 `child_runs.budget_used` +1、并给这次 attempt 的
   `usage_json.charged_requests` +1；额度不够就**不发请求**（回 `child-budget-exhausted`）。
   宿主侧由 `CoreHarness(dispatch_guard=...)` 在 `_budgeted_stream_fn.dispatch` 的最前面调用它，
   拒绝时返回 `_DispatchRefusedStream`（ERROR + `代码: 人话`），并记
   `request_budget/dispatch_refused`（`dispatch_attempted=false`）。
2. **不再凭空收费（条件 2）**：删掉 `_unknown_attempt_usage` 的「最少 1 次」；失联 attempt 只在
   `claim_child_attempt` 里做 **reconcile**：把它**自己报过的**用量与**已逐次占用**的差额补进
   child 账（`_unknown_attempt_reconcile`），领取租约本身不再等于消耗。
3. **结算如实（条件 3）**：正常完成、父取消、终态补结算、不可核验范围几条路都改成
   `state=settled, actual=child_charged_requests(...)`（持久占用）；`cancelled/unknown` 不再
   「吃掉整份预留」，也不再用 `actual > reservation` 的截断来制造守恒（占用在派发前就受额度约束，
   截断本该永不触发）。`complete_child_attempt` 改成**并进**已占用的账（不覆盖），
   `usage_json.model_requests` 取本次 attempt 的占用（不是 child 累计）。
4. **证据（条件 4）**：保留 limit=1 原反例；补 limit=2 的 1 次/2 次两种失联，且**同时**有同进程
   与真实子进程版；判据是「实际 Provider 派发次数 == 持久占用 ≤ 额度」，不是 `used <= limit`。

| 用例 | 形状 | 读数 |
| --- | --- | --- |
| `test_a_lost_attempts_unknown_consumption_is_charged_and_blocks_a_free_replay` | 额度 1、失联前占用 1 | 恢复 0 次；`used=1`、`available=0`、无悬空预留 |
| `test_a_lost_attempt_in_a_real_process_cannot_be_replayed_for_free` | 真实子进程领租约后断电 | 恢复 0 次；`used=1` |
| `test_a_two_request_grant_is_not_reissued_after_a_lost_attempt[1/2]` | 额度 2、失联前 1/2 次 | 恢复 ≤ 剩余额度（1/0 次）；`实际派发 == 持久占用 == used` |
| `test_a_two_request_grant_is_not_reissued_after_a_real_process_exit[2.0-1/2.0-2]` | 同上，真实子进程退出 | 同上 |
| 作者复验探针 `reviews/2026-10-18-story-subagent-p1-recheck-probes.py` | 额度 2、失联前 1/2 次 | **2 passed**（原 2 failed） |

当次读数：作者两个探针文件 + 本仓 7 例 = **12 passed**（vaultguard clean）；`tests/agent_runtime`
**1199 passed / 1 skipped**；迁移/备份/删除/固定制品/唯一 Core/SA05 六文件 **90 passed**；
整库 **37 failed / 4741 passed / 19 skipped**（510.49s，逐 node 无新增）；前端 typecheck 0、
ChildRuns 9 passed、浏览器 child-runs 2/2、跟踪截图跑后一致。

**状态**：R-SA02 的实现侧证据已齐，但**HA05 仍为部分完成** —— 复验方要按上表重新独立验证之后
才能收口（本文档不代替复验读数）。

### 4. 首版结论与仍然部分完成的项

**最新独立复验覆盖下方旧状态**：R-SA02已关闭，首版26行已有证据通过；见[最终独立复验报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)。下列“等复验”是本轮复验前的阶段快照。

* **26 行里 25 行通过、1 行（SA-AC26 汇总）仍为部分**：AC08 由「部分」转通过（根因是工具声明，
  见 §3.6），但第二批复验又发现 **R-SA02 预算恢复**不通过（见 §3.8）—— 该条实现侧证据已齐，
  仍等复验方独立复核。
* **HA05 继续部分完成**（按复验方 2026-10-18 的判定）：预算恢复未复验通过前不收口。
  HA05 的其余长期任务项、HA06（8/8）、真实性能（RSS 超预算 ≈1.9 MiB **未达**）、真实 Provider
  质量与发布面各自保持独立退出门，不互相折算。
* **明确不在首版、另行记录**：① 候选版本比较（换宿主或 harness 制品）需显式指定唯一实验变量，
  本轮只做了同版本重复性比较（`test_two_runs_are_comparable_when_only_the_run_changes`）；
  ② SA07 自有草稿、SA08 受限业务写入、SA09 多层委派按计划各自分期验收，不能仅改深度数字就算实现。
* 本轮未跑：真实 Provider canary（需作者授权）、旧库真实副本、跨平台 CI、mutation battery（共享树有并发读者，
  按 AGENTS 不并发跑）。


## 2026-10-18：独立验收复核（首版仍未通过）

本轮独立复核见[报告](reviews/2026-10-18-story-subagent-independent-review.md)与[三项反例](reviews/2026-10-18-story-subagent-independent-probes.py)。原专项 **227 passed / 40.80s**、前端 ChildRuns **9 passed**、typecheck/build 通过、隔离浏览器 **2 passed / 23.1s**、源码外安装 **11/11**，固定 wheel/pin/安装版本 0.2.0a1 摘要一致；同批多委派已取得正向证据。

但新增反例 **3 failed / 2.21s**，vaultguard clean：R-SA01（P1）活动孩子取消返回 cancelled 后继续派发新模型请求；R-SA02（P1）Provider 返回而完成未落库的失联窗口，根 limit=1 实际请求2次、只记used=1；R-SA03（P1）正常工具只返回人物信念，子 prompt 却发送同条目的正典真相。失联反例是持久边界注入+新服务实例，未冒称OS退出。必须补同窗口真实进程回归。

原HR六探针本轮5过1失败，失败为旧替身未接受新run_id参数的接口漂移，非生产终态缺陷。对应正式终态测试已绿，需维护探针兼容性，不删除原保护语义。未复跑完整Python/前端/browser/真实性能及Provider，原37项全量失败归因本轮未重认证。

验收表相关行已更新，原测试证据作为历史保留；**SA06首版未通过，HA05子Agent继续部分完成**。本轮仅新增审查材料与状态文档，未修改生产实现、发行物或真实数据，未提交/推送。


## 2026-10-18：三个 P1 修复后的独立复验（预算仍未通过）

当前结论见[修复复验报告](reviews/2026-10-18-story-subagent-p1-recheck.md)：取消与POV原反例已修复，原三个独立探针及新增五例共8 passed；但新增limit=2/grant=2恢复反例两项failed，实际总请求3/4次，根used仅2。失联固定估1且新attempt仍使用完整原划拨，R-SA02（P1）仍需修复，SA06 / HA05子Agent保持部分完成。先前“3项均失败”和“全部关闭”均由本条当前状态取代，原证据保留为历史。

本轮实际运行Agent runtime全套1195 passed / 1 skipped（133.16s）、迁移/备份/删除/制品/唯一Core/SA05门禁90 passed（21.05s）、ChildRuns9 passed，Python均vaultguard clean。新增反例是Provider完成、usage/终态提交前的持久边界注入+实例恢复，不冒充OS退出证明。未重跑整库Python、全部前端/build/browser、安装脚本、性能、真实Provider、跨平台或mutation battery。本轮只增加独立探针、报告和验收状态，不改生产实现/制品/真实作者库，不提交推送。


## 2026-10-18：根预算最终独立复验通过

R-SA02已关闭，R-SA01/03保持关闭；当前SA06只读一层首版的独立缺陷阻断解除，按既有逐项证据收口，HA05其他任务与SA07–09、性能、真实Provider质量、发布面仍分别验收。原“预算失败/等复验”的当前状态由本条取代，原计数作为历史保留。[最终独立复验报告](reviews/2026-10-18-story-subagent-budget-acceptance.md)包含四条退出条件、实际读数和复跑命令。

本轮原反例+实施方P1文件14 passed；独立实际Provider调用后os._exit(9)三例3 passed：limit=1时1+0、limit=2时1+1或2+0，实际派发=持久占用=根used，预留归零，无capped，重复恢复不重发/重计。全部runtime+迁移/备份/删除/制品/唯一Core/SA05六文件1289 passed / 1 skipped（160.70s，vaultguard clean）；ChildRuns9 passed、typecheck/build通过、隔离浏览器2 passed（24.2s）、离线安装11/11。

量具口径已纠正：实施方claim_and_die_silent只循环charge_child_request后退出，证明占用后/模型调用前窗口，不证明实际Provider已调用。本轮新增独立进程三例真正经_run_child调用注入式Provider后退出，补足调用后/终态提交前窗口；不删原窗口。未重新认证整库37项失败归因，未跑全量前端/真实性能/真实Provider/跨平台/真实旧库/mutation battery。本轮只增加独立探针和验收材料，未改生产实现/制品/真实作者库，未提交推送。

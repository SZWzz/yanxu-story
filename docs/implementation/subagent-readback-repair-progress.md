# 子 Agent 读回 / 收尾 / 完整历史修复：实施进展

计划：`docs/superpowers/plans/2026-10-19-subagent-readback-budget-history-repair-plan.md`。
交接：`docs/implementation/subagent-readback-repair-handoff.md`。
验收台账：`docs/implementation/subagent-readback-repair-acceptance.md`（RB-AC01–28）。

状态：**RB00 进行中 → 见文末阶段表**。真实 Provider 一律未运行（本计划无新增真实模型调用授权）。

---

## RB00 冻结基线与六项合同

### 1. 基线事实（当次采集）

原始输出：`docs/implementation/evidence/rb00/baseline-facts.txt`（由本节的命令现算，不手抄）。

| 项 | 值 |
| --- | --- |
| 分支 / HEAD | `main` / `a8b341aa26be10b2452f9d34144406454df12b4c` |
| 工作树 | 331 个 dirty 条目：212 已跟踪修改 + 119 未跟踪（其中 `frontend` 157/51、`backend` 24/1、`tests` 14/24、`docs` 11/21） |
| Harness 发行物 | `vendor/harness/yanxu_harness-0.2.0a1-py3-none-any.whl`，sha256 `e61c3019…ab61a`，500,978 字节；`.venv` 里装的是同一版 `0.2.0a1` |
| 子策略版本 | `child-policy-v1`：`max_depth=1`、`max_children_per_parent=4`、`budget_units={model_requests: 4.0}` |
| 根额度 | `DEFAULT_ROOT_REQUEST_LIMIT = 48.0`（父自身、全部孩子、重试/恢复/摘要共享） |
| 并发 | `DEFAULT_CHILD_CONCURRENCY = 2` |
| 孩子禁区 | access `propose/mutate/author_action`；category `workspace.read/workspace.git`、`conversation.question(.discovery)/conversation.story_direction` |
| 结论内联上限 | `CHILD_RESULT_INLINE_CHARS = 4_000`（更长进内容寻址 artifact） |
| 权威历史裁剪 | `complete_child_attempt` 与 `record_child_attempt_checkpoint` 都含 `bounded_value(list(history), 48_000)` —— **两处都在**（脚本探测：`complete_child_attempt_48k: True`、`checkpoint_48k: True`） |
| 前端产物 | `frontend/dist` 348 个文件 / 17,124,944 字节，`index.html` sha256 `e2f9acb0…18a3b` |
| 既有杂物（非本次产生） | 根目录未跟踪 `人物.md`（2026-10-18 23:47，之前某次运行留下的落点），保留不动 |

`AGENTS.md#0.6.0 instruments` 的告警适用于本轮：`scripts/p02_mutation_proof.py` 会**原地改写在产文件**，
因此它与任何读取进程（测试、审计）都不能同时跑。本轮不使用它。

### 2. 脱敏固定夹具

`tests/subagent_readback_fixtures.py`（只用 `tmp_path`，内容由固定公式派生，可重复、可提交）：

* 88K 量级规则资料：150 条世界规则 + 一条人物条目；`get_story_rules` 的 wire 文本 **89,198 字符**
  （现场 88,060），越过该工具自己的 80,000 上限，因此**必然**被换成有界视图；
* 中段关键句 `MIDDLE_MARK`（"顾宁十三岁入丹药铺，十七岁（入铺第五年），此前熬过五年"）落在第
  **21,849** 字符处 —— 不在 head（16,000）里，也不在 tail（1,500）里，只能按 offset 读回；
* 六个业务工具 = 现场那一组（`get_story_entity/get_story_rules/list_story_chapters/list_story_entities/
  list_story_facts/read_blueprint`）；现场额度 3 次；
* `ReadbackScript` 是一条按工具结果推进的脚本流（读规则 → 按引用读回 → 收尾），不需要真实 Provider。

三条验收输入来自公开复核的**句式**（"十三岁入铺" / "熬过五年" / "入铺第五年"），不含作者私有正文；
夹具不写死"最终必须十七岁"，也不改任何正典。

### 3. 包侧宿主钩子盘点（结论：**不需要新包版本**）

当次安装的 `yanxu_harness 0.2.0a1` 已提供本轮所需的全部合法宿主钩子，逐项对照：

| 需要的能力 | 已有钩子 | 落点 |
| --- | --- | --- |
| 每轮之间做收尾准备、换掉下一次请求的上下文/工具 | `AgentLoopConfig.prepare_next_turn` → `PrepareNextTurnContext{message, tool_results, context, new_messages}`；返回 `{"context": …}` 会同时替换声明与**可执行**工具（`core/runner.py#_prepare_turn`：`self._executable = list(context.tools or [])`） | RB01 增量归档 + RB03 收尾收紧 |
| 每轮工具批结算后拿到完整批次 | `on_tool_batch_complete(assistant_message, tool_results)` | RB01 批次关系 |
| 派发前的预算闸门（逐次占用） | `reserve_dispatch` / `settle_dispatch`；宿主当前用 `CoreHarness.dispatch_guard` 接在同一位置（`runner.py#_budgeted_stream_fn`），拒绝时回 `dispatch_refused` 且**不派发** | RB03 逐次占用（沿用现有闸门，不改语义） |
| 请求视图与投影事实 | `prepare_context`（宿主已接 `_prepare_context`） | 不改 |
| 轮数上限与"已用轮数"续跑 | `max_turns` + `initial_turns_used` | RB03 恢复不重获额度的第二道保险 |
| 终态判定 | 宿主的 `CoreHarness._finish`（`usage_limit_exceeded` 等） | RB03 完成度/停止原因 |

结论：**不新增 Harness 版本、不新增 wheel、不改 pin**；实现全部落在宿主适配点与宿主存储层。
（若后续阶段发现某个钩子确实缺失，按仓库正常发行流程发新版本并补包级/安装/升级门，而不是改
`site-packages` 或用同版本新 wheel 覆盖旧发行物。）

### 4. 冻结的六项合同语义

**4.1 额度四元组（持久事实）**

| 字段 | 含义 | 落点 |
| --- | --- | --- |
| `requested` | 模型/作者请求的次数（`agent_v2_child_runs.budget_requested`，已有列） | 准入时写 |
| `granted` | 服务端**实际**批准的次数 = `min(requested, child-policy cap)`，再受根预算原子准入 | 准入时写 |
| `charged` | 已经**真的**发出去的请求数（派发前逐次 `charge_child_request`），只增不减 | 每次派发前 |
| `remaining` | `max(0, granted - charged)` | 读取时算 |

公开 DTO 必须同时展示四个值；"申请 8、获批 4"必须显示 4/8 两个数，不能只显示一个。

**4.2 收尾（finalization）**

* 单位是**模型请求次数**；同批多个工具调用不等于多次请求。
* `N=0` 在准入拒绝（不得把显式 0 当成"没填"）。
* `N≥1`：第 N 次请求（原额度内，不多不少）是收尾请求 —— 它的上下文给真实剩余次数、已读来源与缺项，
  要求交付结果/缺项；服务端把该次请求的**可声明工具集**收紧到收尾集（默认空集），声明/manifest/
  网关/wire 一致。
* 取消、期限、Provider 故障、context overflow 重发都服从同一逐次占用；任何实际重发先过预算闸门。
* 收尾时模型仍请求新工具 → 明确拒绝该探索、留证据、按未完成交付；**不**多发一次解释拒绝。
* 孤儿恢复不重新获得收尾次数。

**4.3 完成度与终态分开**

| 字段 | 取值 |
| --- | --- |
| `completion` | `complete` / `partial` / `none` / `unknown`（旧记录缺字段 = `unknown`） |
| `stop_reason` | 安全分类：`child_request_budget_exhausted`、`parent_cancelled`、`child_deadline_exceeded`、`provider_*`… |
| `findings` / `sources` / `checked` / `unverified` | 有证据的结论预览、实际读入的来源与版本、已核/缺项 |
| 终态 | 保持现有枚举：`succeeded` / `failed` / `cancelled` / `outcome_unknown` |

映射：完整成功 = `succeeded + complete`；因额度停止但有部分结论 = `failed + partial`；无结论 =
`failed + none`；取消/未知**不**改成成功；部分结果**不**掩盖原错误。

**4.4 引用授权（不是 hash 凭据）**

引用签发记录持久保存并可跨进程核验 `project_id / child_run_id / attempt_id / call_id / artifact_id(内容 hash) /
来源工具与版本 fingerprint / 范围 fingerprint`。可读的条件是「这条引用由**这一个**孩子在这一趟获准的
范围里签发过」，而不是「同一个 session 里有这些字节」。天然拒绝：跨项目、跨会话、同 session 的父/兄弟、
POV 收窄后越界、以及重启后换 attempt 去读父的其他资料。分页/offset 复用包实现；`artifact.read` 的结果
**不**再递归 offload 成它自己的新引用。

**4.5 归档语义**

子运行有**独立** owner（child run + attempt）的不可变消息归档：序号、分块、hash、幂等、head、快照，
复用现有底座的能力但不能把子消息 append 进父 session 的普通对话流（那是 session-head CAS，且会造成
父子同流）。权威历史 = 归档；`history_json` 48K 只做**预览**。不完整状态显式：`legacy_incomplete`
（旧数据）与缺块/坏 hash/head 冲突（显式失败），两者都不许被读成 `complete`。

**4.6 旧数据**

增量、幂等迁移；旧运行、已取消任务、失败终态不复活；被截断的旧历史保留剩余字节并标
`legacy_incomplete`/`unknown`；不自动补跑、不重读当前资料冒充旧版本；旧引用不自动变成新孩子的读授权。

### 5. 三个原缺陷的聚焦 RED 证据（本轮退出条件之一）

| # | 缺陷 | 用例 | 当次结果 |
| --- | --- | --- | --- |
| 1 | 有界结果缺少读回依赖 | `tests/agent_runtime/test_child_artifact_scope.py` | 4 failed / 1 passed |
| 2 | 额度耗尽前无法可靠收尾 | `tests/agent_runtime/test_child_budget_finalization.py` | 6 failed |
| 3 | 子 attempt 原始历史被 48K 裁剪 | `tests/agent_runtime/test_child_transcript_archive.py` | 3 failed / 1 passed |

原始输出：`docs/implementation/evidence/rb00/red-*.log`。三条失败都不是"旧断言失败"，而是对着**业务事实**
失败（引用读不回来、收尾没有完成度、归档重建不出尾部），并已核对不是夹具自身的问题：

* 缺陷 1：`payload["authorization"]["tools"]` 里没有 `artifact.read`，且第一次请求的声明里也没有 ——
  88K 资料的中段在视图之外，孩子按任何办法都读不回来；
* 缺陷 2：`budget=0` 被 `_as_request` 的 `or 4.0` 补成 4.0 并真的跑了一次（"赠送一次"）；3 次耗尽时
  最后一次请求仍声明探索工具，结果只有 `failed + usage_limit_exceeded`，没有 `completion`/`stop_reason`，
  也没有 `budget.charged/remaining`；
* 缺陷 3：三个归档用例都因为没有"子运行自有归档"这一能力而失败（`list_child_transcript_entries` 不存在、
  attempt 行没有 `archive_entry_count/head_sha256`）；48K 裁剪点在基线探测里确认仍存在。

### 6. owner / 迁移设计 / 验证矩阵

**owner（接入位置，按计划 §3 核对后确认）**

| 领域 | owner | 本轮动作 |
| --- | --- | --- |
| 子工具闭包 | `backend/agent_child_policy.py#readonly_tool_subset` / `#plan_child_delegation`；`backend/agent_child_runner.py#ReadonlyChildRunner.start` | 加"读回依赖"最小闭包 + 机器可读理由 |
| artifact 授权/读写 | `backend/agent_runtime/tool_output_store.py`（`AgentToolOutputStore`）、`backend/agent_runtime/artifact_read_tool.py#_store_for`、`AgentStore` | 在 session 隔离之外补 child/来源/范围校验与签发记录 |
| 预算/终止 | `backend/agent_child_runner.py#ReadonlyChildRunner._run_child`、`backend/agent_runtime/runner.py#CoreHarness`、`backend/agent_store.py#AgentStore.charge_child_request` | 收尾窗口、完成度、逐次占用保持 |
| 消息持久化 | `backend/agent_store_transcript.py#append_transcript_entries`（复用分块/head 设施）与新的 child owner、`agent_store_schema.py` | 独立 child 归档 + 增量写入 + 去掉两处 48K 权威裁剪 |
| 父任务/展示 | `AgentService` 子运行结算、`agent_contracts`、`frontend/src/features/agent/ChildRuns.tsx`、`agentStream` | 完成度/缺项/预算一致 |

**迁移设计（RB05 收口，RB01 先立列）**

* 新增列一律 `ALTER TABLE … ADD COLUMN … DEFAULT`（增量、幂等），旧行落到 `legacy_incomplete=1` 或
  `unknown`；不复活、不补跑。
* 新表/新列进入 schema 形状门（`tests/test_agent_store_schema_split.py` 与
  `tests/agent_store_schema_shape.json`）与备份/恢复/删除门。
* 语义迁移（不是数据迁移）：`completion` 缺字段 = `unknown`。

**验证矩阵（命令 → 覆盖的 AC）**

| 命令 | 覆盖 |
| --- | --- |
| `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime` | RB-AC01–20、26 |
| `… tests/test_agent_transcript_archive.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_harness_artifact_lock.py` | RB-AC16–22、27 |
| `… docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py` | RB-AC08、14、15、26 |
| `.venv/bin/python -m pytest -q` | 全量回归 |
| `npm --prefix frontend run typecheck / test / build`、`run test:browser -- child-runs.spec.ts` | RB-AC23、24 |
| `.venv/bin/python scripts/docs_anchor_check.py`、`scripts/p10_install_start_proof.py`、`docker compose config --quiet`、`git diff --check` | RB-AC27、28 |

---

## RB01 完整独立子归档（已实施）

### 改了什么（owner 与落点）

| 文件 | 动作 |
| --- | --- |
| `backend/agent_store_schema.py#AGENT_CHILD_ARCHIVE_SCHEMA_VERSION`（32）、`#create_child_archive_tables`、`#migrate_child_archive` | 新增两张 owner 表 + attempt 归档列；旧行标 `legacy_incomplete`；preflight 能区分"迁移跑到一半" |
| `backend/agent_store.py#AgentStore.append_child_transcript_entries` / `#list_child_transcript_entries` / `#_read_child_transcript_payload` | 消息级、幂等、分块、fenced 的写入与读回；缺块/坏 hash/head 不一致一律 `StoryStateError` |
| `backend/agent_store.py#complete_child_attempt` / `#record_child_attempt_checkpoint` | 两处 48K 从"权威历史"降为**有界预览**，并写 `history_preview_truncated` 标记；权威换到归档 head |
| `backend/agent_runtime/runner.py#CoreHarness.prepare_next_turn`（新宿主钩子接线） | 每轮结算后、下一次请求之前调宿主钩子（归档就装在这里） |
| `backend/agent_child_runner.py#_ChildArchive`、`#_child_entries`、`#ReadonlyChildRunner._run_child`（接 `worker_id`/`lease_token`） | 增量 ingest + 收尾定完整性；归档先、终态后 |
| `backend/schema_versions.py` | `AGENT_SCHEMA_VERSION = 32` |
| `tests/agent_store_schema_shape.json` | 按新形状重生成两次（RB01：32 版 / 51 表；RB02 加 grants 表后：32 版 / 52 表 / 102 对象） |

### 语义（可复核的三条）

1. owner 是 `(project_id, child_run_id, attempt_id)`，**不是**父 session —— 结构上不可能把子消息 append 进父对话流，也不与父争同一个 session head（CAS）。
2. entry id = `childmsg:<下标>:<内容 hash 前 20>`：下标 + hash 两个都要（光靠 hash 抹平位置，光靠下标不能幂等）。重放同一批消息不会重复写、不重复推进 head。
3. 终态与归档是**两笔**：先归档（含完整性置位）再写终态，所以"终态说完整"一定意味着消息已落盘；反过来，归档没定完整性时 `complete=False`。取消/失联的 attempt 取消前已拿到的消息仍如实归档（判据是尝试的 lease + 当前 attempt，不是 run 的终态）。

### RED → GREEN

| 用例 | RED（RB00 取证） | GREEN（本次） |
| --- | --- | --- |
| `test_child_transcript_archive.py`（4 项） | 3 failed / 1 passed | 4 passed |
| `test_child_archive_windows.py`（新增 4 项） | — | 4 passed（独立进程 `os._exit(9)` 后重建 head；迁移标 `legacy_incomplete`；坏 hash / head 冲突显式失败） |
| `tests/test_agent_store_schema_split.py` | 2 failed（形状与版本） | 9 passed |
| 既有子任务簇（readonly runner / p1 / root budget / delegation tool / material scope / product chain / run identity / terminal state / provider tool names / timeline） | 8 项因契约变化 failed | 全绿 |
| `docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py` | 3 failed（`_run_child` 返回值变化） | 3 passed（实际请求占用/失联不免费重跑仍成立） |

命令与当次结果：`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime` →
**1221 passed / 1 skipped / 10 failed**，10 项全部是 RB02/RB03 的 RED（见下两节），无新增无关失败。

### 契约变化的两个后果（已写进用例，不是无声改绿）

* 额度 DTO 由 `{reserved, used, unit}` 换成 `{requested, granted, charged, remaining, unit, limited_by_cap, finalization_used}`；
* "结论正文非空即成功"改为"完整交付需要结构证据"（详见 RB03）：`sources` 仍只放材料引用，新增 `checked`（实际读到的工具/引用/区间）与 `unverified`（缺项）。

### 未验证 / 边界

* `recovered-append`（旧 worker 在终态之后迟到 append）已由 lease/current-attempt 判定拒绍，但"同一 attempt 取消后继续 append"在实现上是允许的；AC19 的迟到写反例由 RB05 的故障窗口统一取证。
* 子归档的备份/恢复/项目删除门（AC22）在 RB05 统一跑。

---

## RB02 最小读回闭包与精确引用授权（已实施）

### 改了什么

| 文件 | 动作 |
| --- | --- |
| `backend/agent_child_policy.py#readback_dependency` | 服务端算最小读回闭包；部署里没有就返回 `child-readback-dependency-unavailable`（派发前拒绝） |
| `backend/agent_child_policy.py#ChildPlan.dependency_tools` / `#authorization_payload` | 依赖连同**机器可读来源理由**（`bounded-tool-result-readback`）进计划与授权载荷 |
| `backend/agent_store_schema.py#create_child_artifact_grant_tables` | 新表 `agent_v2_child_artifact_grants`（owner_kind = `session` / `child`）；旧原文回填 session owner |
| `backend/agent_store_artifacts.py#put_tool_output` / `#resolve_tool_output_grant` / `#get_tool_output` / `#holds_tool_output` | 原文与**签发记录同一事务**落库；读回先过授权（孩子按 child run + 范围指纹，父按 session） |
| `backend/agent_runtime/tool_output_store.py#AgentToolOutputStore` | 带 `child` 身份的 store：put 写 child 签发，get/holds 按 child 读 |
| `backend/agent_tools.py#_offloaded_tool_result` | 孩子的超限结果按 `_child_artifact_scope` 事实签发给孩子（父任务自己的结果照旧签发会话） |
| `backend/agent_child_scope.py#child_artifact_scope` | 服务端写入的快照事实（child run / attempt / 范围指纹）；模型参数碰不到 |
| `backend/agent_child_runner.py#_run_child` | 孩子上下文带上该事实；`scope_fingerprint` 取自持久范围事实 |
| `backend/agent_runtime/artifact_read_tool.py#_store_for` | 读回时按调用者的读主体构造 store |

### 语义：为什么 hash 不是凭据

`agent_v2_tool_outputs` 按 `(project, session, artifact)` 存字节，而孩子与父**共用** session；
所以“同一字节在这个会话里”不能当授权。现在每一笔原文落地都有一条 owner：父侧 `session`、
孩子侧 `child`（记 child run / attempt / call / 工具名 / 范围指纹 / 来源版本）。同一份字节可以被
两个 owner 分别引用，授权**不合并**。读回时：

* 孩子：必须存在属于**这一个孩子**的 `child` 签发，且签发的范围指纹 = 孩子**当前**的持久范围指纹；
* 父/会话：必须存在 `session` 签发（不能是孩子的结果）；
* 跨项目/跨会话：store 上根本不存在那个 id（结构隔离）；
* 读不回来一律是显式拒绝（`ToolArgsInvalid`），**不会**变成空结果被读成“原文里没有”。

恢复：引用授权是持久行，换 attempt、重启都能读（按 child run 而不是 attempt 匹配）；范围变了旧引用失效。

### RED → GREEN

| 用例 | RED | GREEN |
| --- | --- | --- |
| `test_child_artifact_scope.py`（8 项：AC01–06） | 4 failed / 1 passed | 8 passed |
| 既有子任务簇回归 | 14 项（闭包/额度 DTO/证据门槛） | 全部按新合同更新后通过 |
| `tests/agent_runtime`（全目录） | — | **1231 passed / 1 skipped / 4 failed**，4 项均为 RB03 的 RED |
| `… budget-process-probes.py`（失联不免费重跑） | — | 3 passed |

当次命令：`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime`。

### 实施中发现并修正的一处**自查缺陷**

给关系行加 `dependency_tools_json` 时，INSERT 的值列表少补一个 `?`，导致 `budget_reserved`
被字面 `0` 填、`budget_used` 被预留量填（`granted` 于是只能回退到 request 值）。它是被 RB02 的
“第一次请求就要看到 artifact.read 声明”那条断言抓到的（子任务根本没跑起来）。已修正并把列/值
位置当次核了一遍（`budget_reserved <- ?`、`budget_used <- 0`）。

### 未验证 / 边界

* 真实 Provider 链路未跑；“外发别名”沿用 2026-10-19 已完成的 Provider 名称修复，本轮未改它。
* 网关把工具返回值**双层包装**（`content[0].text` 是宿主返回值 JSON）是**既有**形状，本轮未改：
  `artifact_ref` 仍在模型可读的正文里，测试夹具按同一层解开（见
  `tests/agent_runtime/test_tool_output_offload.py#_payload`）。它会让模型多解一层 JSON，已记入
  遗留观察，不在本轮 AC 内。

---

## RB03 预算内收尾与部分结果（已实施）

### 改了什么

| 文件 | 动作 |
| --- | --- |
| `backend/agent_child_policy.py#remaining_child_budget`（既有）+ `backend/agent_child_runner.py#_as_request` | 显式的 `0` 就是 0（不再被 `or 4.0` 补成"没填"）→ N=0 在准入被拒、不派发 |
| `backend/agent_child_runner.py#_FinalizationState`、`#turn_hook`、`#tool_policy`、`#_finalization_message` | 额度内**最后一次**请求是收尾请求：上下文给出真实剩余次数/已读来源/缺项，声明集收成空集 |
| `backend/agent_runtime/runner.py#CoreHarness.tool_policy`、`#_narrow_exposure` | 服务端逐请求工具集策略：收紧时同步重算 manifest 与声明/执行合同指纹（声明 / manifest / 网关 / wire 一致） |
| `backend/agent_runtime/runner.py`（溢出重发处） | **重发也过同一道预算闸门**：context overflow 重发不再是免费线路 |
| `backend/agent_child_runner.py#_completion_facts`、`#_cites_read_evidence`、`#_budget_state` | 完成度 / 停止原因 / 已读证据 / 缺项 / 额度四元组；`complete` 要过**结构校验**（有正文 + 有来源证据），收尾轮还要指名已读来源 |
| `backend/agent_child_runner.py#_answer_text` | 不再用"子任务没有产出结论。"这种占位句冒充交付；没有正文就是没有正文，走 `unverified` |
| `backend/agent_service.py#_settle_child_wait`、`backend/agent_runtime/resume_messages.py#_child_wait_result`、`backend/agent_tools.py#_delegate_readonly_analysis` | 父任务那一笔的结果/事件/续跑消息都带上完成度、缺项与额度；部分结论以 `partial` 块随失败一起回到父任务 |
| `backend/agent_child_runner.py#policy` / `max_turns_cap` | 策略可显式注入（测试 N=8 必须显式配置）；轮数上限默认**跟随获批额度**（不再"申请 8、暗中给 4"） |

### 语义

* `requested / granted / charged / remaining` 是四个分开的持久事实（`budget_requested` / `budget_reserved` /
  `budget_used` / 现算），公开载荷里同时出现；申请 8、批准 4 时 `limited_by_cap` 为真；
  `charged` 取**孩子的持久占用**（含失联 attempt 真发出去的那些），不是这一次 attempt 的用量。
* 收尾窗口：`charged + 1 >= granted` 的那一次就是最后一次。`granted=1`、以及"恢复后只剩一格"两种情形下，
  **第一次**请求就是收尾请求（声明集从一开始就是空集）。收尾请求里模型再要探索 → 声明里已经没有它，
  宿主按"工具不存在"拒绝，并把它记进 `budget_violations`；**不**多发一次请求解释拒绝。
* 完成度与终态分开：`succeeded` 只在 `completion == complete`；因额度停止但有结论 → `failed + partial`；
  无结论 → `failed + none`；取消/Provider 故障各有自己的 `stop_reason`；旧记录 = `unknown`。
* `sources` 仍是**资料引用**（请求里获准并读入的那一组）；真正"读到了什么"在 `checked`
  （工具名 + 调用 id + artifact 引用 + 区间 + 资料版本）。两者合起来满足"不能只抄 material_refs"。

### RED → GREEN

| 用例 | RED | GREEN |
| --- | --- | --- |
| `test_child_budget_finalization.py`（11 项，AC07–15） | 6 failed | 11 passed |
| `tests/agent_runtime` + 进程探针 | — | **1246 passed / 1 skipped** |
| 入口：`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py` | | |

### 实施中发现并修正的三处**自查缺陷**

1. `turn_hook` 里的 `messages` 只在有归档时赋值，没有执行身份的那条路径会 `UnboundLocalError`
   （孩子根本发不出下一次请求）；
2. `max_turns_cap` 默认 4 会把显式策略 N=8 暗中砍回 4 —— 正是计划里"不能申请 8 却暗中仍给 4"要禁止的形状；
3. context overflow 重发走 `self.stream_fn(...)` 直呼，**绕过**了 `dispatch_guard`：那是一次真实派发却
   不计额。现在重发前必须再过一次闸门（拒绝就不发）。

### 未验证 / 边界

* 真实 Provider 的上下文溢出、真实 429/超时链路未跑；本轮用本地脚本/桩证明闸门与计数。
* 收尾"完成度声明块"（`{"completion": ...}`）是可选的机械声明：没声明但有指名的已读来源也算 complete；
  两者都没有就只有 partial。宿主只校验结构，不冒充语义验收。

---

## RB04 父任务与作者界面（已实施）

### 改了什么

| 文件 | 动作 |
| --- | --- |
| `backend/agent_contracts.py#public_child_run` / `#_child_run_budget` | 作者侧投影新增 `completion` / `stop_reason` / `unverified` / `checked` / `completion_downgrades` / `budget`（四元组）；旧记录给 `unknown`；缺项与已读证据有界（32 条、每条 400 字）且**不含正文副本** |
| `backend/agent_tool_schemas.py#DelegateReadonlyAnalysisArgs` | 工具说明同步新语义：预算按 requested/granted/charged 如实申报、最后一次是收尾、结果可能带缺项、读回依赖由服务端补 |
| `backend/agent_tool_registry.py`（委派工具描述） | 说明完成度与部分结果的读法、触限不等于服务商冷却、重复委派不恢复额度 |
| `frontend/src/domain/agentStream.ts` | `AgentChildRunView` 增加 `budget` / `completion` / `stop_reason` / `unverified` / `checked` / `completion_downgrades` |
| `frontend/src/features/agent/ChildRuns.tsx` | 完成度与停止原因单独显示；额度显示为「已用 X / 获批 Y 次请求（申请 8，按上限批准）」；新增缺项与已读证据两块；`usage_limit_exceeded` / `child_requested_author_interaction` 文案；仍不显示冷却/限频 |
| `frontend/browser-tests/child-runs.spec.ts` | 新增第三例：获批 1 次 → 收尾轮交付无来源正文 → 界面显示「部分结论 + 请求次数用完 + 已用 1 / 获批 1 + 缺项」，刷新后不重跑 |
| `tests/story_evals/cases.py` / `runner.py` / `verifiers.py` | 新增 `story-age-scope`（脱敏年龄口径核查）与验收器 `age-scope-review`；夹具 `_run_age_scope_case` 走真 `ReadonlyChildRunner` |
| `tests/test_ha06_story_eval_entry.py` | 夹具数 8 → 9：判据改为与 `STORY_CASES` 对齐（不再写死数字） |

### 语义（作者看到什么）

* 完成度与执行终态**分开**：失败不等于没有结论；`partial` 会把缺项逐条列出来；
* 额度四元组：`已用 X / 获批 Y 次请求`，申请超过策略上限时如实标注"申请 8，按上限批准"；
* 旧记录没有完成度字段 → 显示「完成度未知」，不补一个"已完成"；
* 触限/额度用尽按**这一次分析自己的请求次数**说，不说成服务商冷却或"稍后再试"；
* 私有身份（spawn/run id/模型动作）、原始消息帧、私有头与越界正文都不进 DTO。

### RED → GREEN

| 用例 | 结果 |
| --- | --- |
| `frontend/src/features/agent/ChildRuns.test.tsx` | 15 passed（含新增 5 项：额度四元组、partial+缺项、legacy unknown、none+cancelled、provider failure 区分） |
| `frontend/browser-tests/child-runs.spec.ts` | 3 passed（含新增「额度用尽 → 部分结论与缺项，刷新不重跑」） |
| `tests/agent_runtime/test_child_public_projection.py`（新增 5 项，AC24） | 5 passed |
| `scripts/ha06_story_eval_report.py` | 9 / 9 通过（含新增 `story-age-scope`） |
| `tests/agent_runtime` + 评测入口 | **1275 passed / 1 skipped**（含本轮新增的 39 项） |

### 前端基线（当次采集，**不是**本轮引入）

`npm --prefix frontend test` → 20 failed / 1644 passed；失败节点全部落在 `Timeline.test.tsx`、
`Composer.test.tsx`、`App.test.tsx`、`services/agent.test.ts` 与三个 design guard
（`token-guard` / `scale-guard` / `numeric-guard`），逐条清单见
`docs/implementation/evidence/rb04/baseline-frontend-failures.txt`。其中 design guard 指向的是
`frontend/src/features/agent/Timeline.tsx` 与 `frontend/src/shell/LazyFeatureRegion.tsx`
（工作树里别人正在改的文件），与 `ChildRuns.tsx` / `agentStream.ts` 无关；本轮不改这些断言，
也不为凑全绿去动它们。

### 未验证 / 边界

* 浏览器门只跑 `child-runs.spec.ts`（本轮的界面范围）；全量浏览器门在 RB05 按需再跑。
* 真实 Provider 链路仍未跑。

---

## RB05 迁移、故障窗口与独立交付（已实施）

### 迁移（增量、幂等、旧数据不复活）

Schema 31 → **32**（`backend/schema_versions.py#AGENT_SCHEMA_VERSION`、`agent_store_schema.py#AGENT_CHILD_ARCHIVE_SCHEMA_VERSION`）：

| 变更 | 内容 |
| --- | --- |
| 新表 `agent_v2_child_transcript_entries` / `_chunks` | 子运行自有归档（owner = child run + attempt） |
| 新表 `agent_v2_child_artifact_grants` | 引用签发/授权（owner_kind = `session` / `child`） |
| `agent_v2_child_attempts` 新列 | `archive_head_revision` / `archive_committed_sequence` / `archive_head_sha256` / `archive_entry_count` / `archive_complete` / `archive_incomplete_reason` / `history_preview_truncated` |
| `agent_v2_child_runs` 新列 | `dependency_tools_json`（读回依赖的机器可读来源理由） |
| 迁移函数 | `#migrate_child_archive`：建表 + 加列 + 把「有 history、无归档」的旧 attempt 标 `legacy_incomplete`；旧原文回填 `session` owner（保住"首次启动仍能看旧结果"），**不**给任何孩子发授权 |
| 形状门 | `tests/agent_store_schema_shape.json` 重生成（52 表 / 102 对象 / version 32）；`tests/test_agent_store_schema_split.py` 9 passed |
| 部分升级检测 | preflight 能区分"迁移跑到一半"与"完整但版本号被调低"（`_CHILD_ARCHIVE_COLUMNS`） |

旧数据纪律（AC21）：`test_child_archive_windows.py::test_a_legacy_truncated_attempt_is_marked_incomplete_not_rewritten`
—— 走**真实** `initialize_agent_schema` 迁移入口，断言 `archive_complete=0`、`archive_incomplete_reason='legacy_incomplete'`、
旧 `history_json` 逐字节未改、归档读回为空（旧预览不冒充历史）。

### 备份 / 恢复 / 项目删除（AC22）

`tests/agent_runtime/test_child_archive_backup_gates.py`（2 项）：

* 备份对账是**派生**的（`story_backup._snapshot_counts` 遍历带 `project_id` 的 `agent_*` 表），所以判据是
  「manifest 的 `counted_tables` 里真的有这三张表、计数 > 0」；恢复后归档可逐条重建（含**分块表尾部**）、
  孩子按自己的签发仍能读回原文、父的那台 store 仍然读不回；结果里的 `completion`/`budget` 元数据一起回来。
* 删除走**产品路径**（HTTP `DELETE /api/story/projects/{id}` + 项目目录 + `delete_agent_project_rows`），
  逐表 `deleted_rows` 里有这三张表，删完再打开同一个项目也看不到旧孩子。
  （第一版误用了 `store.delete_project()`——那只是故事库的第一步，Agent 行由产品路径删；这条已写进用例注释。）

### 真实进程退出窗口（每个窗口一个独立进程，`os._exit(9)`）

`tests/agent_runtime/test_child_archive_crash_windows.py`（4 项新增）+ 既有 `test_child_fault_windows.py`（8 项）
+ `test_child_p1_defects.py` 的进程探针（2 项）：

| 窗口 | 证明 |
| --- | --- |
| 引用已落、响应未回（`artifact_then_die`） | 重开进程：签发记录在、孩子读得回、父读不回、归档 `complete=False`、run 非终态 |
| 工具批已执行、归档未轮到（`batch_before_archive_die`） | 归档 `entry_count=0` 且 `complete=False`（如实说"这一轮还没保存"），attempt 仍 `running` |
| 归档完整、终态未提交（`archive_complete_no_terminal`） | 归档 `complete=True` 可重建；新 worker 接管后旧 attempt 判 `outcome_unknown`，旧归档 head/内容/完整性**逐字未变** |
| 旧 attempt 迟到写（`late_append_after_supersede`） | 接替之后拿旧 lease 追加归档被 fencing 拒（`refused`），归档里没有那条迟到消息 |
| 既有失联三例（请求已发、结果未知、父恢复） | 全绿（无新增失败） |

### 交付物与安装门（AC27）

| 门 | 结果 |
| --- | --- |
| `scripts/harness_artifact_pins.py --verify` | exit 0 |
| `tests/test_harness_artifact_lock.py` | 6 passed |
| Harness wheel sha256 | `e61c3019…ab61a`，与 RB00 基线**逐字节相同** —— 没有新版本、没有同版替包、没有改 `site-packages` |
| `docker compose config --quiet` | exit 0 |
| `git diff --check` | 见下 |

### 当次全量回归（逐 node 比对）

命令：`.venv/bin/python -m pytest -q -p no:cacheprovider --ignore=tests/test_agent_skills.py`
→ **38 failed / 4828 passed / 19 skipped（7 分 53 秒）**。这一轮**故意不导出 `PYTHONPATH`**：全量门不能靠调用方的
环境变量才成立（见下面那条自查修正）。

`--ignore` 的那一个文件是**基线也挂住**的：`tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility`
在 HEAD 干净工作树（`git worktree add /tmp/rb05-head HEAD`）里同样 220 秒以上不返回、且无输出 —— 已用独立
worktree 复现，记为基线挂起，不是本轮引入。

基线：同一命令在 HEAD worktree 上跑 `--ignore` 同名文件 → **33 failed / 4582 passed / 23 skipped**。
逐 node 差集（`comm`）：

* 工作树独有 6 项，逐条归因都不是 RB：
  * `test_021_branding` / `test_032_branding`（3）：工作树已改名"砚叙"、favicon 换成新品牌，而断言仍写 `StoryIDE` 蓝 —— 别人正在做的品牌改名；
  * `test_commit_fixture_integrity`（2）：未提交的 `docs/implementation/fixtures/` 里记录的是**旧检出路径** `<REPO>/...`（仓库目录已从 StoryIDE 改名为 Yanxu），`<REPO>` 变换因此对不上；
  * `test_release_paths`（1）：Dockerfile 复制的 64 个路径里有 53 个是工作树**未跟踪**文件（品牌图、browser-tests、`backend/agent_child_scope.py`、`backend/agent_runtime/stream_diagnostics.py`）—— 一个都不是本轮新增的（本轮新增都在 `tests/`、`docs/` 与已跟踪的 `backend/` 文件里）。
* HEAD 独有 1 项：`test_agent_tool_contracts.py::test_agent_tool_contracts_are_shared_with_the_compatibility_facade` —— 工作树里已修好（别人的改动）。
* 其余 32 项两边同红（既有失败），与 RB00 采集的基线同一批。

**全量门逮到的两条自查问题（都已修）**

(a) **量具依赖环境变量**：`tests/agent_runtime/child_fault_script.py` 只把仓库根放进 `sys.path`，子进程要
`import core_script`（住在 `tests/`）时就必须由调用方导出 `PYTHONPATH=tests`。不导出时，17 条子进程用例
（既有 `test_child_fault_windows.py` / `test_child_p1_defects.py` 与我新加的两组）全部报成产品缺陷 —— 实测
`59 failed`（带 `PYTHONPATH` 是 `38 failed`）。修法：子脚本自己把 `tests/` 也放进 `sys.path`（一行，
不靠环境），修后不带 `PYTHONPATH` 跑这 29 条全绿（`29 passed in 11.33s`），全量与带变量的结果一致（38）。

(b) **一条本轮真实回归**：`tests/test_sa05_child_eval_report.py` 的 POV 用例两个孩子被判 `failed`。
根因是 RB03 把"请求里读不到的资料"一律当缺项、并把完成度降成 `partial`；而 POV 档下"读不到"里有一类是
**范围按规则没提供**（这个人物不知道那条事实 / 认知投影不出来），那是判定正确的结果，不是这一跑的缺项。
修法：`agent_child_scope.material_reader` 返回的读取器带 `explain(ref)`（= `ChildMaterialScope.verdict`），
runner 据此把「范围未提供」记进新的 `scope_withheld`（**不**降级），只有真正读不到才进 `unverified` 并降级。
`agent_service` 的两处构造改用 `material_reader(scope)`。修后 `test_sa05_child_eval_report.py` 5 passed、
`tests/test_ha06_story_eval_entry.py` 2 passed。

### 阻塞 / 未跑（各自写明原因）

| 门 | 状态 | 原因 |
| --- | --- | --- |
| `scripts/p10_install_start_proof.py` | **不成立（环境）** | 两条 claim 失败：`所有发行模块源码均已纳入 Git 索引`（缺 `backend/agent_child_scope.py`、`backend/agent_runtime/stream_diagnostics.py`、`skills/__init__.py`——都是工作树里未提交的既有文件，不是本轮新增）与 `安装证明从干净的 Git 工作树构建`（工作树含 331 个改动）。这两条是本任务"在未提交工作树上实施"的**前提冲突**，只能由提交动作解除；其余 12 条 claim 全 PASS（wheel 形状、仓库外导入、临时 vault 建项目/会话、503 未构建 UI）。 |
| `scripts/p01_vendor_reference.py --verify` | **不成立（环境）** | `vendor/` 里只有 harness 发行物；P01 参考样本（`upstream/packages/agent/...` 11 个文件 + LICENSE）在这棵树上不存在，脚本报"缺失 / 样本字节合计 0 ≠ 冻结值 167141"。既有缺口，与本轮无关。 |
| `scripts/docs_anchor_check.py` | exit 1（**与基线同一批**） | 25 条缺陷与 RB00 采集逐条相同（`diff` 为空）；`grep subagent-readback` 为 0，即本轮的 progress/acceptance 文档没有新增缺陷。这 25 条全部指向 `docs/implementation/v0.6.0-p01-port-matrix.md` 里对已删文件的引用与一处旧测试符号。 |
| 真实 Provider 端到端 | **未运行** | 本轮无新增真实模型调用授权。 |

---

## 交付核对（当次最终一轮）

| 门 | 命令 | 结果 |
| --- | --- | --- |
| 子 Agent 全目录 + 进程探针 | `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py` | **1275 passed / 1 skipped**（163.77s），vaultguard 干净 |
| 归档/备份/删除/形状/评测门 | `… tests/test_agent_transcript_archive.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_harness_artifact_lock.py tests/test_agent_store_schema_split.py tests/test_ha06_story_eval_entry.py tests/test_sa05_child_eval_report.py` | **87 passed**（21.45s） |
| 前端类型 + 单测 | `npm --prefix frontend run typecheck` / `vitest run src/features/agent/ChildRuns.test.tsx` | 通过 / **15 passed** |
| 前端构建 | `npm --prefix frontend run build` | exit 0（347 文件，无 map） |
| 子任务浏览器门 | `npm --prefix frontend run test:browser -- child-runs.spec.ts` | **3 passed**（含新增 partial+缺项+刷新不重跑） |
| 发行物 pin | `scripts/harness_artifact_pins.py --verify` / `test_harness_artifact_lock.py` | exit 0 / 6 passed；wheel sha 未变 |
| 容器配置 | `docker compose config --quiet` | exit 0 |
| 文档锚点 | `scripts/docs_anchor_check.py` | exit 1，25 条与基线**逐条相同**（`diff` 空；本轮文档 0 新增） |
| 全量（不导出 `PYTHONPATH`） | `.venv/bin/python -m pytest -q --ignore=tests/test_agent_skills.py` | 38 failed / 4828 passed / 19 skipped；与 HEAD 基线逐 node 差集 6 项全部归因为既有工作树状态；`agent_runtime/` 0 失败 |
| 安装证明 | `scripts/p10_install_start_proof.py` | **不成立（环境）**：需要干净且全部入索引的工作树；12 条可判 claim 全 PASS |
| 真实 Provider | — | **未运行**（无授权） |

---

## 阶段表

| 阶段 | 状态 | 证据 |
| --- | --- | --- |
| RB00 冻结基线与合同 | 已完成 | `evidence/rb00/`、本文件 §RB00 |
| RB01 完整独立子归档 | 已完成 | 本文件 §RB01、`test_child_transcript_archive.py`、`test_child_archive_windows.py` |
| RB02 最小读回闭包与精确引用授权 | 已完成 | 本文件 §RB02、`test_child_artifact_scope.py`（8 项，AC01–06） |
| RB03 预算内收尾与部分结果 | 已完成 | 本文件 §RB03、`test_child_budget_finalization.py`（11 项，AC07–15） |
| RB04 父任务与作者界面 | 已完成 | 本文件 §RB04、`test_child_public_projection.py`、`ChildRuns.test.tsx`、`child-runs.spec.ts`、`story-age-scope` 评测 |
| RB05 迁移、故障窗口与独立交付 | 已完成 | 本文件 §RB05（全量 38 failed / 4828 passed，逐 node 差集 6 项全部归因为既有工作树状态；SA05 回归已修） |

## 并发工作树（读证据前必须先知道的一件事）

这份工作树在本轮实施期间**同时有别的实现在改动**：`backend/agent_runtime/provider.py` 与
`backend/agent_runtime/stream_diagnostics.py` 在 2026-10-19 13:23 被本次实施之外的进程改过，
`tests/agent_runtime/test_preparation_conflict_terminal.py` 在 14:22 被改过 —— 都不在本轮改动清单里
（本轮改的是 `agent_child_*` / `agent_store*` / `agent_contracts` / `ChildRuns` 与新增测试文件）。
因此：

* 下面的全量数字是**当次**事实（15:5x 采集），别人的改动会继续移动那几个与 RB 无关的失败；
* 归因只看逐 node 差集，不看总数：`agent_runtime/` 0 失败、差集 6 项各有独立原因；
* 本轮没有 reset/整树回退，也没有覆盖这些并发改动。


## 未验证 / 边界

* 真实 Provider 端到端：**未运行**（本计划无新增授权）。全部证据来自脚本流 + 真账本 + 真工具注册表。
* `scripts/p02_mutation_proof.py`：未运行（会原地改写在产文件，与读取进程互斥）。
* 前端浏览器门：RB04 阶段跑，RB00 未跑。

## 2026-12-31 共享右栏与子代理追问

1. **额度和时限**。原来晚委派会用掉从父任务开始至今的时间，申请大于可用余额时也可能整笔被拒绝。现在每次新登记从当时开始计时，普通委派仍受原父任务截止时间约束，重试、恢复沿用已存期限。普通委派默认申请 48 次，模型续跑默认申请 24 次，单次最多 64 次，按根任务实时余额收窄，运行中的主任务留 1 次汇总。作者追问申请本次上限，未使用的额度随结算释放。默认每回合共用 1000 次模型请求，独立剧情图审查保留每次 4 次的专用上限。临近截止、请求用尽和模型错误分别展示。先复现时限、余额、状态标记错误，再运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` 的子代理时限、预算和委派等相关用例，阶段验证 167 项通过。
2. **作者追问**。新增 `POST /api/agent/sessions/{session_id}/turns/{turn_id}/child-runs/{child_run_id}/messages`，按项目、会话、回合和原任务核对归属，沿用只读范围，同一请求编号重试不重复扣费或唤醒主代理。已发布剧情图审查只把可核验的原结论和此前追问交给模型，禁用工具，不读取原图快照。先复现接口缺失和审查追问被拒绝，再用 `tests/agent_runtime/test_child_author_messages.py` 等覆盖历史、重试、权限、取消、余额不足、不可用和结论校验。相关 357 项通过，收紧审查任务说明后又验证 45 项。
3. **界面**。子代理与文稿共用右栏标签。任务列表按追问链合并，正文与追问草稿分别保存，后台应答不抢走其他标签。组件测试先复现没有可输入对话、没有右栏标签和切换丢失原文稿标签。第一次浏览器验证通过后检查 390 × 800 截图，发现单栏仍按桌面保存宽度渲染。补充完整可见性检查，复现 700px 的溢出后改用单栏容器宽度。`npm --prefix frontend test -- ProjectShell.test -t 子代理` 两项通过。
4. **统一对话**。按作者反馈去除独立的对话、推理、结论页签。用主对话的 UserPrompt、ExecutionProcessList、ToolCallRow、AnswerBody、PromptFrame、PromptTextarea 和 PromptAction 展示每轮提问、可展开的执行过程、回答和输入。来源与核查在回答下展开，用户未翻到的旧轮次延迟读取。仅返回正文时不插入空白过程。团队按钮的运行计数按任务编号合并快照与实时状态，收起弹层后也会减去已结束的任务。修正剧情审查意见的半格间距。先复现独立页签、跨轮记录重复、计数滞留和间距越界，再运行 `npm --prefix frontend test -- ChildRunInspector.test ChildPrompt.test scale-guard.test Timeline.test TeamCollaborationPanel.test`，153 项通过。主、子输入和时间线另验证 224 项通过。
5. **过程归属**。实测发现归档包含重放上下文，只输出正文的第二次追问仍显示上一轮的思考和工具调用。现在先按本次任务起点选取步骤，再应用展示长度限制。原始归档和模型收到的历史保持不变。找不到任务起点的旧续跑记录只保留可确认的回答，不归入前一轮的过程。后端专项 92 项通过。

### 本次最终验证

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_child*.py tests/agent_runtime/test_host_child_scope_regression.py tests/agent_runtime/test_goals_plans_child_audit.py tests/test_agent_plot_reviewer.py tests/test_agent_team_collaboration.py tests/test_http_agent_router.py tests/test_license_gates.py tests/test_backend_static_checks.py tests/test_backend_bootstrap.py --tb=short` 通过 408 项，未访问真实资料库。
- `npm --prefix frontend test -- --maxWorkers=4` 通过 270 个文件、2869 项。早先全量测试运行期间剧情审查组件和用例也在更新，曾有 10 项审查展示和 1 项间距检查失败，最终全量已复验通过。
- `npm --prefix frontend run lint`、`npm --prefix frontend run build`（含类型检查）、本次涉及的后端文件 Ruff 检查和 `git diff --check` 通过。构建仍提示普通脚本 theme-boot.js 不参与模块打包。
- `npm --prefix frontend run test:browser -- child-conversation.spec.ts child-runs.spec.ts right-workspace.spec.ts` 通过 12 项。关闭截图动画后单独复验后台子代理用例通过。检查了桌面展开过程、两轮问答和 390 × 800 窄屏截图。浏览器用临时资料库、本地后端和模拟模型。执行过程展开用例为响应补充思考与工具步骤，独立追问用例经真实接口发送并验证模型输入与持久化。未调用真实模型服务。

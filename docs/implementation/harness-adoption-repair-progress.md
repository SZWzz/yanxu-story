# Harness 接入验收缺陷修复进度（HR00–HR07）

方案：[HR00–HR07 修复实施方案](../superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md)。
验收表：[harness-adoption-repair-acceptance.md](harness-adoption-repair-acceptance.md)。
来源：[独立验收报告](reviews/2026-10-18-deepseek-adoption-acceptance.md)、[六项独立探针](reviews/2026-10-18-deepseek-adoption-probes.py)。

约定：每阶段按「RED → 最小实现 → GREEN → 影响回归」追加一节；只记当次实际执行的命令与数字，
不照抄旧总数。未跑的门写「未跑」并给原因。

## HR00 · 本轮基线与复现（2026-10-18）

### 基线与来源

| 项 | 值 |
| --- | --- |
| HEAD | `a8b341aa26be10b2452f9d34144406454df12b4c`（`main`，上游 `origin/main`） |
| 编制时 HEAD（方案依据） | `254d3e7`（分支 `codex/heroui-settings-trial`）；`main` 相对它另有 250 个文件 / 42136 行新增 |
| 本轮目标文件 | `backend/agent_child_runner.py`、`backend/agent_service.py`、`backend/agent_store.py`、`backend/agent_child_policy.py`、`scripts/p01_rss_controlled.py`、新增子任务范围适配与汇总量具 |
| 运行发行物 | `yanxu_harness==0.2.0a1`（`.venv/lib/python3.12/site-packages`，安装树 sha256 `b367e7fe32a5a56e42a364bb871fa4a2e88415419d8cdd648b80be7e43478b5f`，194 文件） |
| 钉住的 wheel | `vendor/harness/yanxu_harness-0.2.0a1-py3-none-any.whl` = `build/harness-0.2.0a1/artifacts/…whl`，sha256 `e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a`（与契约表一致） |
| 解释器 | `.venv/bin/python` = Python 3.12.13 |
| 本轮开工时的「脏」文件 | 仅文档：`docs/superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md`、`docs/implementation/harness-adoption-repair-deepseek-handoff.md`、`docs/implementation/reviews/`（未跟踪） |
| 原始性能证据 | `docs/implementation/evidence/turn-timeline-2026-10-17.json`，sha256 `c417ef45d107482f39d7c68031c4a85f6ba61c16e69192bbe6190169ecb87f72`（本轮只读，未改一个字节） |

说明：这批文档此前未提交，切到 `main` 时被存进 `stash@{0}`（`79b02dd`，含未跟踪文件）。本轮从
`git show 'stash@{0}^3:<path>'` 取回原文并记录 blob 摘要，未修改内容：

| 文件 | stash blob |
| --- | --- |
| `docs/superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md` | `262ab9b331f5ab0b5945abb1224e27490091e279` |
| `docs/implementation/harness-adoption-repair-deepseek-handoff.md` | `a79486090f90a09c9a1119f950d9f9a98bacced8` |
| `docs/implementation/reviews/2026-10-18-deepseek-adoption-acceptance.md` | `938a2645885296ffaa83671e3047513de07ea4a8` |
| `docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py` | `9c66e1db1dc7f4fdc9f8c625d69014fed0c4996a` |

### 六项独立探针（先 RED）

```bash
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py
```

结果：**6 failed**（退出码 1，1.45s，vaultguard clean）。逐条与机制：

| node | 断言 | 观测 |
| --- | --- | --- |
| `…::test_author_only_material_never_enters_a_child_model_request` | 仅作者资料不得进脚本 Provider 的 request | 实际 wire 里出现 `CHILD_SCOPE_LEAK_SENTINEL`（R1） |
| `…::test_failed_child_remains_failed_when_its_durable_result_is_read_again` | 重读必须保持 durable 终态 | 账本 `failed`，`execute` 重读回 `succeeded`（“子任务没有产出结论。”）（R2） |
| `…::test_existing_delegation_replays_even_when_new_delegations_hit_the_limit[budget]` | 额度用满后同一委派仍可幂等重读 | `refused / parent-budget-insufficient`（R3） |
| `…::test_existing_delegation_replays_even_when_new_delegations_hit_the_limit[children]` | 名额用满后同一委派仍可幂等重读 | `refused / too-many-children-for-parent`（R3） |
| `…::test_rss_probe_finishes_and_writes_insufficient_after_exhausting_attempts` | 尝试耗尽后有界结束并写 `insufficient` | 只调用两次 `_run_once` 后空转，报告不存在（R4） |
| `…::test_committed_turn_timeline_reproduces_the_published_client_p95` | 发布值必须由原始记录机械复算 | `raw_n=80, recomputed=88.42, published=84.10`（R5） |

结论：六项在 `main`（`a8b341a`）上同样 RED —— 缺陷不是编制分支所特有。未修改任何生产代码、
未人为恢复旧行为来凑红数（编制时探针的来源树与当前树不同，逐条核对失败机制后确认一致）。

### 基线门（记具体 node 与数量）

| 门 | 命令 | 结果 |
| --- | --- | --- |
| 运行时/制品/迁移/存储生命周期 | `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py tests/test_harness_adoption_migration_rehearsal.py tests/test_agent_preflight_dry_run.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py` | **1187 passed, 1 skipped**（139.14s，vaultguard clean） |
| 宿主组合（上次出现顺序失败的原命令） | `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py tests/test_agent_authorization.py tests/test_agent_durability.py tests/test_agent_event_recovery.py tests/test_agent_submissions.py tests/test_agent_interaction_host.py tests/test_agent_interaction_expiry.py tests/test_agent_p08_checkpoint.py` | **256 passed, 1 failed**（35.20s）；失败 node = `tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped` |
| 授权 API 单跑 | 同上加 `::test_authorization_mode_api_is_session_scoped` | **1 passed**（1.11s） |

与验收报告（1188 passed / 1 skipped）差 1 条：报告是在 `254d3e7`+大量未提交内容的工作树上跑的，
本轮基线按**当前树**实测记录，差值未逐条归因，按「不同树、不同清单」处理，不作为任何结论。

### HR00 退出

- 复现落到实际生产入口与持久读取路径（委派入口 + `run_pending_child_runs` + 账本行 + 原始证据 JSON）。
- 没有真实 Provider、没有真实 vault、没有改发行物字节。
- 待办：把等价行为断言补进正式 `tests/`（随各阶段 RED 落地，见后续各节）；进度/验收/原接入进度与
  `rebuild-progress.md` 更新。

## HR01 · R1 子任务资料范围（P1）

### 根因（与验收报告一致，已在 `main` 复现）

1. `AgentService._child_delegator_for_run` 的读资格是「同项目 `get_entity(id)` 存在」，资料正文直接
   用 `get_entity` 取原始记录 → 仅作者资料（`generic`/自定义绑定/`private`）照样进孩子的 prompt。
2. `_run_one_child_run` 另造 `AgentToolContext` 时**不带** `context_snapshot`，孩子的读工具拿不到
   父任务的 POV/时点（等价于「缺视角人物」），而资料读取器同样是 `get_entity`。
3. 没有持久范围事实：换进程/迟到领取只能靠内存里的委派参数猜范围。

### 改动（宿主侧，不碰 `packages/agent-harness/` 与已装 wheel）

| 文件 | 改动 |
| --- | --- |
| `backend/agent_child_scope.py`（新增） | 唯一入口：`build_scope_fact` / `verify_scope_fact` / `ChildMaterialScope`（`allowed` + `material`）。判定仍调用唯一的 `story_scope_repository.record_scope`（含 AM09 闸门），本模块只做「id → 类型」归并与**有界投影**（每类记录只放白名单字段） |
| `backend/story_scope_repository.py`、`backend/story_state.py` | 新增 `record_type_of`：一个 id 在本项目里属于哪类记录（读不到/跨项目回 `None`），把「归一成类型 + id」收在同一个 owner 里 |
| `backend/agent_service.py` | 登记侧用 `resolve_turn_scope` 解析**服务端已解析的**范围（本章 POV 在快照里没有那个 id，直接取字段会把 POV 档退化成作者档）→ 算事实 → `scope_validator`/`material_reader` 都来自它；执行侧按持久事实重建同一份判定与同一份 `context_snapshot`；拿不出可核验事实的行走 `_fail_unprovable_child_run`（不调用模型、写失败终态、结算父等待），旧行允许从**父提交的 `scope_snapshot`** 确定性回填 |
| `backend/agent_child_runner.py` | `scope_fact` 字段 + `_registration_scope_fact`（构造时的快照也走 `resolve_turn_scope`）；POV 档解析不出视角人物就**拒绝登记**；资料只读一次，`_bound_material_versions` 用**送进 prompt 的那一份**算版本 |
| `backend/agent_store_schema.py`、`backend/schema_versions.py`、`backend/agent_store.py` | 迁移 27：`agent_v2_child_runs` 增 `scope_fact_json`、`scope_fingerprint`；事实随孩子落库，指纹进重复委派的一致性检查 |
| `tests/agent_runtime/test_child_material_scope.py`（新增，10 条） | 见下 |
| `tests/test_harness_adoption_migration_rehearsal.py`（+1 条） | 旧库增量补齐两列、连开两次不变、旧行不编范围 |

因合同变更同步的既有夹具（不改断言、只补「这份上下文是什么档」）：`test_child_readonly_runner.py`、
`test_child_run_driver.py`、`tests/story_evals/runner.py` 的 `AgentToolContext` 显式声明
`context_snapshot={"scope": "author"}`（作者直属入口），不再靠「快照为空」隐式落回作者档。

### RED → GREEN

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_child_material_scope.py
```
实施前 **5 failed / 1 passed**（跨项目那条本来就拒，如实记为「已关闭路径」）；实施后 **10 passed**。

| 断言 | 覆盖 |
| --- | --- |
| 仅作者资料不进 wire；拒绝理由不回显名称/正文 | HR-AC02 |
| POV 知道/不知道 × 故事时点之前/之后 × 跨项目；合法资料仍成功 | HR-AC03 |
| 孩子自己的 `get_material_detail`/`get_story_fact` 与初始资料同一份判定 | HR-AC04 |
| 登记后派发前删资料；新实例按**持久事实**（不是会话当前档）复核 | HR-AC05 |
| 事实版本化/有界/无凭据/带指纹；报告不携带事实 | HR-AC06（DTO 侧） |
| 无可核验事实 → 不调用模型、失败终态、结算父等待 | HR-AC06 |

独立探针：`test_author_only_material_never_enters_a_child_model_request` **GREEN**。

### 未解决 / 边界

- 子任务没有 HTTP 公开 DTO 出口（S3b 才接），所以「公开投影过滤」的当次证据是「驱动报告不含事实 +
  行内私有列不随报告外流」；接 UI 时必须补一条真正的公开投影断言。
- `validate: 无真实 Provider、无真实旧库副本`；旧库演练用的是合成降级夹具（列被 DROP + 版本号回退）。


## HR02 · R2 终态以持久事实为准（P1）

### 根因

`agent_child_runner._payload_from_row` 的判据是「`result.findings` 非空 → `succeeded`」，行内终态被
完全忽略；而 `execute` 失败时**也会**存 findings（还补一句「子任务没有产出结论。」），于是失败子任务
一旦被重读就变成成功。另外 `execute` 写终态时**没有 CAS**，迟到 worker 能把父取消/未知覆写成成功。

### 改动

| 位置 | 改动 |
| --- | --- |
| `_payload_from_row` | 以 durable `status` 为首要事实；失败/取消/未知带非空部分正文仍是失败（标 `partial`）；状态不合法/载荷损坏 → `failed` + `child_run_status_invalid`，绝不默认成功 |
| `ReadonlyChildRunner.execute` | 终态写入加 `expected_statuses=("running",)` CAS；CAS 失败时以账本为准返回既有结果；两个取消分支同样加 CAS 且不覆盖别人的终态 |
| `AgentStore.list_unsettled_terminal_child_runs`（新增） | 找出「孩子终态已落、父 `child_wait` 交互未结算」的故障窗口（匹配复用 `find_child_wait_interaction`，不另造对应关系） |
| `AgentService.run_pending_child_runs` + `_settle_terminal_child_run`（新增） | 先结算这一类既有结果再领新孩子：不跑模型、不新增行/额度，`_settle_child_wait` 本身幂等 |

### RED → GREEN

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_child_terminal_state.py
```
实施前 **11 failed**；实施后 **11 passed**。矩阵覆盖
`succeeded/failed/cancelled/outcome_unknown` × 空/非空部分正文 × 首读/重读/重复 start，
外加「载荷损坏/非法状态」「迟到结果不覆写已取消行」「故障窗口只结算一次」。

独立探针：`test_failed_child_remains_failed_when_its_durable_result_is_read_again` **GREEN**。

## HR03 · R3 幂等重读与原子准入（P2）

### 根因

`ReadonlyChildRunner.start` 把 `plan_child_delegation`（含名额/额度判定）排在 `register_child_run`
（按 spawn 身份去重）**前面**，于是「名额用满/额度用满之后重放同一次委派」被当成新增需求拒掉。
限额判定与插入也不在同一个事务里 —— 进程内锁证明不了多 worker 正确。

### 改动

- 迁移 28：`agent_v2_child_runs` 增 `budget_requested`（区分**原始请求**与**已批准/预留**；旧行按
  「旧语义里两者同一格」用 `budget_reserved` 回填，不清零）。
- `AgentStore.register_child_run_admitted`（新增）：查重 → 行为参数一致 → 名额/额度 → 插入，
  **全在一个 `BEGIN IMMEDIATE` 里**；`register_child_run` 变成它的无限额包装（既有调用不变）。
  一致性用规范化后的 `call_id / model_action_id / instruction / tools / material_refs /
  budget_requested / scope_fingerprint` 比，不比「已预留/已消费」那一格。
- `ReadonlyChildRunner.start`：`plan_child_delegation` 只做结构检查（一层、工具交集、资料范围），
  名额/额度交给上面的原子准入；`parent_budget` 只在有限时启用（生产入口现在传 `inf`）。

### RED → GREEN

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_child_delegation_admission.py
```
实施前 **6 failed / 1 passed**；实施后 **7 passed**：名额用满后重放取回同一条、第五个新委派仍拒；
额度恰好用满后重放取回同一条、新委派仍拒；跑完并释放额度后重放直接拿回终态结果；请求 10/上限 4
的重放不产生假冲突；同身份改 instruction/tools/budget 一律 `AgentConflict`；不同父任务不共用身份；
**4 个独立连接同时争最后一个名额 → 恰好 1 个创建、3 个拒绝、表里 1 行**。

独立探针：`test_existing_delegation_replays_even_when_new_delegations_hit_the_limit[budget|children]`
两项 **GREEN**。

### 未解决（如实记录，留给 SA）

`_child_delegator_for_run` 与 `_run_one_child_run` 目前仍传 `parent_remaining_budget=float("inf")`：
即**根总预算还没接通**，本轮只保证「有限额度配置下的准入语义正确」，不声称根预算已生效。

## 影响回归（HR01–HR03 后）

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime \
  tests/test_harness_adoption_migration_rehearsal.py tests/test_harness_artifact_lock.py \
  tests/test_agent_core_boundaries.py tests/test_agent_preflight_dry_run.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py
```
**1216 passed, 1 skipped**（HR00 基线 1187 + 本轮新增 29 条），vaultguard clean。

独立探针整体：**4 passed / 2 failed**（剩 R4、R5）。

## HR04 · R4 RSS 量具有界退出（P2）

### 根因

`scripts/p01_rss_controlled.py#main` 的外层条件是 `max(attempts) < max_attempts * 2`，内层却在各自
`attempts >= max_attempts` 时 `continue`：任一侧有效样本不足而所有尝试耗尽后 attempts 不再增长，外层
**永远成立** → 空转、报告不落盘。另外空输出/坏 JSON 会直接抛异常（不是「标为无效」），健康检查非 200
也算有效，`runs/max-attempts` 非法值无人校验，两个分支都返回 0。

### 改动

| 位置 | 改动 |
| --- | --- |
| 主循环 | 每轮先算「还有哪棵树能继续采样」（有效不足 **且** 尝试未耗尽），没有就立刻汇总；另加 `sampled == 0` 保险 |
| `_run_once` | 空输出 / 坏 JSON / 非对象 / 健康检查非 200 / 缺 RSS 数值 / 子进程 OSError 一律**标 invalid 并留档**（原因 + 尝试号 + 资源条件都在记录里） |
| 参数 | `--runs`/`--max-attempts` 必须 ≥ 1，否则 `parser.error`（退出码 2 + usage），不静默抬高上限 |
| 退出码 | 写进报告：比较成立 `0` / 证据不足 `2` / 起不来 `3`；起不来的树不再被当成一次成功比较 |
| 子进程单位 | `rss_kib()` 显式区分平台：macOS 字节 `//1024`、Linux 原值、其他平台 `SystemExit` 拒绝（不把前者套到后者） |

### RED → GREEN

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_rss_controlled_probe.py
```
实施前 **16 failed**（首轮还因为空转而无法结束，测试里加了墙钟上限把「没终止」变成断言失败）；
实施后 **17 passed**：双侧耗尽 / 单侧耗尽 / 先无效后有效 / 双侧有效 / 默认上限（每侧 9 次）/
6 类坏样本 / 4 组非法参数 / 缺树 / 平台单位。

独立探针 `test_rss_probe_finishes_and_writes_insufficient_after_exhausting_attempts`：**GREEN**。

### 真实量具复跑（本机，串行、无并发测试）

```bash
.venv/bin/python scripts/p01_rss_controlled.py --baseline /private/tmp/baseline-543d599 \
  --candidate . --runs 3 --out docs/implementation/evidence/rss-controlled-2026-10-18.json
```
两侧各 3 次有效、**0 无效**（有界结束，退出码 0）；启动后 RSS 中位：基线 108 608 KiB、候选 101 888 KiB，
`candidate_lower`，候选中位**超 97.6 MiB 预算 1 945.6 KiB（≈1.9 MiB）**。
**RSS 预算仍未达**；且这 6.7 MiB 的差仍是「两棵快照之间」的差（基线是干净 `543d599`，接入起点另有
515 项 dirty），**不归因于本次接入**（无等价旧 dirty 快照就不造因果 A/B）。

## HR05 · R5 性能证据闭环（P2）

### 7.1 离线修正已提交证据

- 新增 `scripts/summarize_turn_timeline.py`（只依赖标准库）：按量具同一次序统计定义机械复算，产出可提交
  摘要 `docs/implementation/evidence/turn-timeline-2026-10-17.summary.json`，并提供 `--check` 只读比较
  （报告与原始数据不一致 → 退出码 1）。**原始 JSON 一个字节未改**（sha256 仍是
  `c417ef45d107482f39d7c68031c4a85f6ba61c16e69192bbe6190169ecb87f72`）。
- `docs/implementation/evidence/p06-adoption-perf-2026-10-17.md` §5.3 加 2026-10-18 勘误并替换被引表：
  客户端整回合 P95 **84.10 → 88.42**、服务端四段合计 **56.93 → 60.39**、`core` **29.17 → 32.41**；
  "最慢那一批"换成原始记录里真实存在的三条（141.81 / 121.64 / 119.88）；说明原报告的 84.10、56.93
  在原始文件里**不存在**，P50 也有 0.1 ms 量级差异 ⇒ **不能确认那张表与所引 JSON 同窗**。
- **SSE 子段归因（3.09 / 25.05 ms）撤回为未验证**：提交的原始记录没有同窗 marks；`yield` 不等于网络已发出；
  分段 P95 不能相加相减。`TCP_NODELAY` 那组对照的基线是错值，也不再作为「已排除主因」的证据。
  要恢复该结论必须补交 opt-in 采集入口与同窗口逐请求 marks（默认关闭，本轮未新增采集钩子）。
- 80 条只是诊断窗口：摘要显式写 `thin_sample=true` / `usable_for_budget_gate=false`
  （`MIN_N_FOR_PERCENTILE=100`），不得据它裁预算。

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_turn_timeline_summary.py
```
实施前 **13 failed**（探针那一项也 RED）；实施后 **13 passed**：勘误三值可复算、与 `p06._quantiles` 逐值一致、
提交摘要 `--check` clean、摘要漂移/来源哈希漂移/缺字段/配对错/非有限值/重复 id/窗口声明不符**都能失败**、
样本量不足不会被当预算门。

### 7.2 两扇窗口（本机串行复跑，未与测试并发）

| 窗口 | 条件 | 结果 | 证据 |
| --- | --- | --- | --- |
| 预算窗 | `P06_STUB_DELAY=0 P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1`，load1 1.07 | 两形状各 104/104 有效、0 错配、0 时钟异常；整回合 P95 **short 71.89 / long 76.63 ms**（≤80 ✅），首事件 P95 33.36 / 33.51 | `evidence/p06-repair-2026-10-18-budgets.json` |
| 交付窗 | `P06_STUB_DELAY=0.25 P06_SHAPES=short P06_PROCESSES=4 P06_TURNS=27 P06_DROP_FIRST=1`，load1 1.67 | 104/104 有效；生成→交付（进度帧）P95 **29.19 ms**（n=416）、（正文帧）P95 17.77（n=832） | `evidence/p06-repair-2026-10-18-delivery.json` |

口径纪律：两窗分开运行、不改帧数/延时/起止点、不删冷启动；**这两趟只作本机当次记录**，不回溯改写
2026-10-17 那两趟的历史判定（那次记的是整回合 87.88 ✗）。启动 RSS 预算仍未达（见 HR04），
"修复验收通过 / 性能达标 / HA 整体验收通过"仍是三个分别需要证据的结论。

### 7.3 RSS 因果与勘误同步

- `docs/implementation/evidence/p06-adoption-perf-2026-10-17.md` §5.2、
  `standalone-harness-adoption-acceptance.md`、`standalone-harness-adoption-progress.md` 同步勘误：
  6.9 MiB 是两棵快照的中位差、不等于"本次接入降低了 6.9 MiB"（HA00 起点另有 515 项 dirty）；
  历史段按原样保留，勘误以「2026-10-18 勘误」小节点明。
- 两条预算（整回合 ≤80 ms、启动 RSS ≤97.6 MiB）**条件不变**，RSS 未达继续标红。

## HR06 · 相邻门禁收口

### 8.1 授权 API 组合运行 500（顺序依赖）

**最小前置组合**（用二分从 10 个文件 250+ 用例缩到 2 个 node）：

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_backend_bootstrap.py::test_lifespan_releases_started_agent_service_when_later_startup_step_fails \
  tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped
```
修复前：**1 failed**（`创建会话` 断言 500）；单跑该 node：1 passed —— 是**顺序依赖**，不是既有失败。

**根因（产品侧，不是夹具）**：`backend/bootstrap/lifecycle.py` 的 `finally` 会 `await service.shutdown()`，
但**不清运行时缓存**。于是同一个进程里的下一次启动（`TestClient` 多次、嵌入宿主重建 app、失败启动后重试）
会被 `agent_host.get_story_agent_service()` 直接复用那个**已经 shutdown** 的对象；`create_session` 撞在
它的已停内部状态上 → 500。`local_rag_model_manager` 是同一个形状（`manager_for_runtime` 也是「缓存里没有
才新建」）。修法是**产品侧清缓存**（关掉之后 `agent_service = None`、`agent_service_root = ""`、
`local_rag_model_manager = None`），不是给测试加 sleep/retry，也没有改任何 200 预期。

**先红后绿**：新增 `tests/test_backend_bootstrap.py::test_startup_failure_leaves_no_shut_down_agent_service_cached`
（修复前 1 failed，修复后通过）。三种运行都必须过：

| 运行 | 修复前 | 修复后 |
| --- | --- | --- |
| 最小组合（上面两个 node） | 1 failed / 1 passed | **2 passed** |
| 授权 node 单跑 | 1 passed | **1 passed** |
| 原宿主组合（10 文件那条原命令） | 256 passed / **1 failed** | **258 passed** |

### 8.2 故事评测脚本入口

**根因**：`scripts/ha06_story_eval_report.py` 只把 `tests/` 插进 `sys.path`，没有插仓库根 ——
而文档里那条命令不带 `PYTHONPATH`，于是干净子进程报 `No module named 'backend'`（显式 `PYTHONPATH=.`
才 8/8）。按本仓库脚本既有规范（`scripts/ha04_dry_run_report.py`、`scripts/ha05_child_resume_probe.py`
同样先插 `REPO`）修入口，而不是把文档改成「请自带 PYTHONPATH」。

新增 `tests/test_ha06_story_eval_entry.py`：经 `tests/child_process.py` 起子进程，**移除继承的
`PYTHONPATH`**、固定临时输出目录，验证

* 正常路径：退出码 0、报告里 8 个互不相同的夹具**全部通过自己的验收器**、`cost.known == 0`（脚本 Provider）、
  stdout 打「通过 8 / 8」；
* 失败路径：未知夹具 → 退出码 **2** + 可读原因、且**不写出报告**（不许留下"看起来成功"的产物）。

**2 passed**（约 3s）。

## HR07 · 影响回归、验收表与交接

### 9.1 执行矩阵（每项都是当次实际运行）

| 门 | 命令 | 结果 |
| --- | --- | --- |
| 六项独立复现 | `PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py` | **6 passed**（退出码 0） |
| 运行时/制品/迁移/存储生命周期 | `PYTHONPATH=tests … tests/agent_runtime tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py tests/test_harness_adoption_migration_rehearsal.py tests/test_agent_preflight_dry_run.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py` | **1216 passed, 1 skipped**（125s，vaultguard clean；HR00 基线 1187 + 本轮 29 条） |
| 上次组合失败的原命令 | 见 §HR06 那 10 个文件 | **258 passed**（HR00 为 256 passed / 1 failed） |
| 发行物安装证明 | `.venv/bin/python scripts/ha01_harness_install_proof.py` | **11/11 PASS**，`"failed": 0`，退出码 0 |
| 评测入口（八例） | `PYTHONPATH=. .venv/bin/python scripts/ha06_story_eval_report.py --out /tmp/hr-story-eval.json` | **通过 8 / 8**，退出码 0；另有无继承 `PYTHONPATH` 的干净子进程验证（§HR06.2 两条） |
| 整库 Python | `PYTHONPATH=/tmp:tests .venv/bin/python -m pytest -q -p vaultguard -p storyide_merge_timeout` | **37 failed / 4664 passed / 19 skipped**（474s，退出码 1）—— 逐条对照见下 |
| 前端 typecheck | `npm --prefix frontend run typecheck` | **0 error**（修复前 4 条既有 TS2322，见下） |
| 前端单元 | `npm --prefix frontend test` | **5 failed / 1537 passed（1542）**，5 个 unhandled error |
| 前端构建 | `npm --prefix frontend run build` | **退出码 0**，`dist/.src-digest.json` 覆盖 320 个源文件 |
| 浏览器门 | `npm --prefix frontend run test:browser` | **19 failed / 152 passed**（7.5m） |
| Docker 配置 | `docker compose config --quiet` | 退出码 0 |
| 文本差异 | `git diff --check` | 退出码 0 |
| 文档锚点（本轮四份） | `.venv/bin/python scripts/docs_anchor_check.py <plan/handoff/progress/acceptance>` | **锚点 13：OK 13**，退出码 0 |
| 文档锚点（全库） | `.venv/bin/python scripts/docs_anchor_check.py` | 退出码 1（既有缺陷：文件不存在 24、无从判断 792…）；**缺陷列表里没有任何本轮文件** |
| 变异电池 | `.venv/bin/python scripts/p02_mutation_proof.py --check-anchors`（只读预检） | 退出码 1：301 条里 **1 条 BROKEN**（`MX9`，锚点文字已不在 `docs/implementation/v0.6.0-p01-port-matrix.md`，历史冻结证据的既有腐化，与本轮无关）。按 AGENTS，运行器会拒绝整趟 ⇒ **完整电池本轮未跑**（不打断、不并发的纪律优先） |
| 两扇 P06 窗口 | 见 §HR05 7.2 | 预算窗整回合 P95 short 71.89 / long 76.63（≤80 ✅，本机当次）；交付窗生成→交付 P95 29.19（进度帧 n=416） |
| RSS 受控窗 | 见 §HR04 | 候选中位超预算 **1 945.6 KiB** ⇒ **仍未达** |

### 整库 Python 失败集与基线的逐项对照

基线 = 接入轮记录在 `docs/implementation/evidence/harness-main-merge-verification.json#full_python`
（4601 passed / 37 failed / 20 skipped、`known_failure_nodes` 31 条）。本轮：**37 failed**。

* 记录在册的 31 条**全部仍然失败**（没有一条"变绿"，也没有一条被 skip/xfail 掉）；
* 另外 6 条逐条归因如下（都不是本轮行为改动引起）：

| node | 归因（证据） |
| --- | --- |
| `test_docs_anchor_check.py::test_the_whole_corpus_is_clean_even_without_the_upstream_tree` | 在 `a8b341a` 干净工作树里**同样失败**（同一 node）；全库锚点缺陷列表里没有本轮文件 |
| `test_reference_integrity.py::test_the_cli_verify_reports_the_frozen_commit` | 同上：干净工作树里同样失败（参考样本未 vendored） |
| `test_reference_integrity.py::test_the_default_verify_never_runs_git_or_touches_the_network` | 同上 |
| `test_commit_fixture_integrity.py::test_the_transform_is_deterministic_from_the_originals` | 差异是 `interpreter: '<REPO>/.venv/bin/python'` vs 已存 `<REPO>/…`（仓库改名前录的清理样本）；该 node 在没有 `docs/implementation/fixtures/` 原件的树里是 **skip** |
| `test_commit_fixture_integrity.py::test_the_provenance_fallback_rejects_a_wrong_original_digest` | 同一族：`docs/implementation/fixtures/` 是**不入库的一次性原件**，其摘要与提交样本不符（P01 清单不符）——机器/原件状态，不是代码 |
| `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` | 失败清单**恰好只有一条**：`backend ← backend/agent_child_scope.py` —— 本轮新增、尚未入索引的文件。提交后应消失（不是代码缺陷） |

本轮新增量具/范围/迁移测试都进了常规收集（29 条），并且**没有**用「跳过/改弱断言」换绿。

### 前端四门的基线与归因

* **typecheck**：修复前 4 条 `TS2322`（`src/components/editor/MarkdownEditor.test.tsx` 的
  `Spies` 用 `ReturnType<typeof vi.fn>` 定型）。在 `a8b341a` 工作树里跑同一命令得到**同样的 4 条** ⇒
  既有失败。本轮做的是**纯类型收紧**（按各回调自己的签名定型 + 把 `at(-1)?.[1]` 改成 `at(-1)![1]`），
  不改任何断言；改完 typecheck 归零，`npm run build` 才跑得起来，浏览器门也才有当前 bundle 可测。
* **单元**：本轮 **5 failed / 1537 passed（1542）**，失败 node 与 `a8b341a` 工作树**逐名相同**
  （numeric-guard / scale-guard / token-guard / settings / agent state），unhandled error 同样是 5。首轮
  多出的一条 `ProjectShell.test.tsx` 脏设置切换用例在单文件重跑两次都是 35/35 通过 ⇒ 全量并发下的既有摇摆，
  不折算通过、也不计为新回归。
* **浏览器门**：本轮 **19 failed / 152 passed**；`a8b341a` 工作树（同一批 spec、同一次构建）**20 failed /
  151 passed**。逐名比对：**本轮没有任何新增失败**（"only in mine" 为空），差别是基线那条
  `graph-face.spec.ts:43:1 › 画布支持拖动摆放、缩放平移…` 在本轮通过（时序摇摆）。
* **副作用（必须点名）**：浏览器门的 `material-acceptance.spec.ts` 会**重写**
  `docs/implementation/author-materials-ac-screenshots/*.png`（4 个跟踪的截图证据，本轮跑门后字节有变）。
  这属于门自身的产物写入；按 AGENTS「不擅自用 `git checkout --` 还原」，本轮**没有**回滚，
  留作者裁定保留或恢复。

### 9.3 交付与同步

* 本方案、交接、进度、验收表四份文档锚点逐文件校验通过（13/13）。
* `docs/implementation/standalone-harness-adoption-{acceptance,progress}.md` 已同步勘误与状态；
  独立验收报告保留为历史并追加修复证据链接。
* 本轮不动远程：没有提交、没有推送，也没有跑真实 Provider / canary / 真实旧库 / 发布动作。

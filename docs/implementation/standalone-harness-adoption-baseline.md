# 独立 Harness 接入：宿主基线与契约差异（HA00）

日期：2026-10-17（Asia/Shanghai）。发起计划：
[独立 Harness 0.2.0a1 接入后置规划](../superpowers/plans/2026-10-16-yanxu-harness-release-adoption-plan.md) §5。
状态：**HA00 已执行；HA01–HA06 未开始。** 本文是当次冻结证据，不是产品接入验收。

配套文档：[契约差异表](standalone-harness-adoption-contracts.md)（逐条差异、证据、归属）、
[本地安装记录](standalone-harness-local-install.md)。

## 1. G0 前置核对（计划 §1）

独立仓库 `<VOLUME>/coding/yanxu_harness`（工作树干净、`git status --porcelain` 为空）：

| 前置 | 证据（本次实际读到） | 判定 |
| --- | --- | --- |
| 方向 1 上下文工程 | `docs/context-engineering-acceptance-review.zh-CN.md`（R1 摘要吞取消、R2 预算隔离两项修复 + `tests/test_context_summary_isolation.py` T1–T14 修复后 18/18） | 通过 |
| 方向 2 逐工具结算与恢复 | `docs/per-tool-settlement-recovery-acceptance-review.zh-CN.md` §7 修复记录（PTR-R1 `dccf06b`、PTR-R2 `e652656`、PTR-R3 `1ee55c9`，各自带回归） | 通过 |
| 方向 3 运行诊断与任务评测 | `docs/runtime-diagnostics-evaluation-acceptance-review.zh-CN.md`（D 线只读诊断、E 线八个冻结离线案例；真实模型评测记为 `not_run`） | 通过（离线部分） |
| 方向 4 持久输入与任务编排 | `docs/durable-input-orchestration-rf-acceptance-review.zh-CN.md` 记录的五项 + RF-A 三项缺陷，其后由 `durable-input-orchestration-release-fix-report.zh-CN.md` 与 `20731b1` 关闭；发行报告的独立探针 `release probes: 5 passed, 0 failed`、`RF lifecycle probes: 3 passed, 0 failed` | 通过 |
| PTR-R1 配置漂移不得派发 | `acceptance-report.md` 探针 `DIO2-I1 mixed input watermark` PASS；仓库 §7 修复表 | 关闭 |
| PTR-R2 统一期限/取消边界 | 同上 + `a51213b`（committed-state 恢复接入原任务绝对期限，过期后零新增模型请求，含红测） | 关闭 |
| PTR-R3 已确认失败不得再卡 uncertain | 同上（按业务分类接纳所有已终结结果） | 关闭 |
| 可安装发行物 | `build/harness-0.2.0a1/artifacts/`：wheel + sdist + `SHA256SUMS` + 验收报告 + 验证报告，wheel 已在 `.venv` 安装 | 齐备 |

**缺口如实登记**：方向 3 的真实模型任务评测（仓库 `not_run`）、跨平台（Linux/Windows）、
Python 3.10/3.11 运行结论均不在本机证据内；本次也不产生这些证据。

## 2. 冻结的两个工作树

| | StoryIDE（宿主） | 独立 Harness |
| --- | --- | --- |
| 路径 | `<REPO>` | `<VOLUME>/coding/yanxu_harness` |
| 分支 | `codex/heroui-settings-trial` | `codex/release-0.2.0a1` |
| HEAD | `543d59973f8553127ae6626df7c7269d49bd6212` | `20731b1d0a5476588fc0a4662ec6d50a03b2b6db` |
| dirty | **515 项**（含 194 未跟踪）；采集时间 `2026-10-16T16:14:32Z` | 0（干净） |

宿主未提交改动（与本次接入直接相关，27 项）：
`backend/agent_runtime/{runner,provider,history,tools,event_projection,tool_exposure,tool_semantic_router,extensions,decision_model_router,request_budget}.py`、
`backend/agent_service.py`、`backend/agent_store.py`、`backend/agent_harness.py`、`backend/agent_core/__init__.py`（旧实现文件已删）；
未跟踪新增 `backend/agent_context_compaction.py`、`backend/agent_context_policy.py`、`backend/agent_runtime/harness_gateway.py`、
`backend/agent_runtime/harness_ports.py`。**本节只记录，不整树重置；后续阶段继续在这棵树上做最小改动。**

## 3. 发行物与安装来源

| 项 | 值 | 证据 |
| --- | --- | --- |
| 分发名/版本 | `yanxu-harness==0.2.0a1` | `.venv/bin/python -m pip show yanxu-harness` |
| wheel | `yanxu_harness-0.2.0a1-py3-none-any.whl`，500978 bytes | `verification-report.md` |
| wheel SHA256 | `e61c30191e1e335ca7199c4598b8b20b92a75d98e07d7b45e127d620b98ab61a` | 同上；安装后 `direct_url.json` 记录同一哈希 |
| sdist SHA256 | `9e38946c2701b4265456e57ff00b3934ed1195e662ca89948ae33c096ff81b92` | 同上 |
| 来源提交 | `20731b1d0a5476588fc0a4662ec6d50a03b2b6db`（构建时工作树干净） | 同上 |
| 本地副本 | `build/harness-0.2.0a1/artifacts/`（wheel、sdist、INSTALL、验收、完整性清单、许可证；`build/` 不入库） | `ls build/harness-0.2.0a1/artifacts/` |
| 实际导入 | `.venv/lib/python3.12/site-packages/yanxu_harness/__init__.py`，`__version__ = 0.2.0a1` | 安装后具名检查 |
| 安装方式 | `pip install --no-index --no-deps build/.../yanxu_harness-0.2.0a1-py3-none-any.whl`（非 editable，无 `.pth` 指向源码） | 站点目录内无 harness 的 editable 残留 |
| 依赖检查 | `No broken requirements found.` | `.venv/bin/python -m pip check` |

解释器：`.venv/bin/python` = Python 3.12.13（Clang 21.1.1.101，Darwin arm64）。

**尚未切换的入口（HA01 范围，本次未改）**：`pyproject.toml:63` 与 `requirements.txt:22` 仍写
`yanxu-harness>=0.1.0a1`；`Dockerfile:63` 与 `.github/workflows/quality.yml`（4 处）仍
`COPY packages/agent-harness` + `python scripts/build_harness_wheel.py`；
`scripts/build_harness_wheel.py:28` 仍以 `REPO/packages/agent-harness` 为唯一打包源。
也就是说：**当前开发环境已经是 B，但构建/CI/容器仍会重新打包 A。**

## 4. 表面快照命令（可复跑）

```bash
# 宿主实际依赖名单 + 旧路径 shim 身份 + AgentLoopConfig 字段
.venv/bin/python scripts/ha00_harness_contract_probe.py                       # B：exit 1（见 §6）
PYTHONPATH=packages/agent-harness/src .venv/bin/python scripts/ha00_harness_contract_probe.py   # A：exit 0

# 模块面/符号面快照（一次性内省脚本，输出模块→导出名 JSON，比较 A/B）
.venv/bin/python /tmp/ha00_surface_dump.py                       # B：91 个模块
PYTHONPATH=packages/agent-harness/src .venv/bin/python /tmp/ha00_surface_dump.py   # A：47 个模块
```

`/tmp/ha00_surface_dump.py`、`/tmp/ha00_vocab_dump.py` 是本次的一次性内省工具（不属于仓库制品）；
常驻可复跑的是 `scripts/ha00_harness_contract_probe.py`。逐条差异见
[契约差异表](standalone-harness-adoption-contracts.md) §3–§6。

## 5. 宿主资产盘点（HA00 要求点名，HA02–HA05 的处理对象）

| 资产 | 位置 | 体量 | 与包的接口 |
| --- | --- | --- | --- |
| 运行时适配层 | `backend/agent_runtime/`（17 个模块） | 约 9.9k 行 | `runner.py` 组装 `AgentLoopConfig`；`provider.py` 做 Provider 适配；`history.py`/`checkpoint.py`/`resume_messages.py` 是历史与 continuation codec |
| 旧路径 shim | `backend/agent_core/__init__.py` | 57 行 | 把 9 个同名模块对象注册回旧路径；`backend/agent_core/` 下只剩 `__init__.py`（`agent*.py`、`types.py` 等 9 个实现文件已删） |
| 故事上下文 | `backend/agent_context_policy.py`（220 行）、`backend/agent_context_compaction.py`（322 行，未跟踪新增） | — | 当前直接依赖 A 的 `project_context` 钩子（见 §6 F1） |
| 服务与回合 | `backend/agent_service.py`（8123 行） | — | `_drive_harness` → `harness.run`；持有 `DecisionCache` |
| 存储 | `backend/agent_store.py`（10078 行）+ `backend/agent_store_schema.py` | — | run/session/turn/approval/事件/事件恢复快照（`get_event_recovery_snapshot`）都在这里 |
| 工具注册表与网关 | `backend/agent_tools.py#AgentToolRegistry`（`invoke_tool_neutral`）、`backend/agent_runtime/{tools,harness_gateway,harness_ports}.py` | — | delegated 模式：包内 `ToolGateway` → `HostToolGatewayBackend` → 宿主注册表 |
| 审批/问题存储 | `backend/agent_runtime/harness_ports.py#AgentStoreApprovalStore` | — | 宿主是 intent/approval/Story Commit 的唯一写入者 |
| 备份/恢复/删除 | `backend/agent_database.py#{_copy_agent_tables,delete_agent_project_rows}` | — | 门：`tests/test_backup_restore_gates.py`、`tests/test_project_deletion_gates.py` |
| 前端事件恢复 | `frontend/src/features/agent/useAgentStream.ts`（`cursor-expired` → 从游标重连） | — | 依赖服务端 SSE `sequence` 与快照水位规则 |

## 6. 基线测试结果（本次实际运行）

### 6.1 计划 §13 第一组（vaultguard，`-p vaultguard`）

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime/test_dual_execution_contract.py \
  tests/agent_runtime/test_host_harness_ports.py \
  tests/test_agent_core_boundaries.py tests/test_agent_durability.py \
  tests/test_agent_event_recovery.py tests/test_backup_restore_gates.py \
  tests/test_project_deletion_gates.py
```

B 下：**174 passed, 6 failed in 34.01s**（vaultguard clean）。失败 node ID：

| node ID | B 下的原因 |
| --- | --- |
| `tests/test_agent_core_boundaries.py::test_the_old_core_path_is_an_alias_not_a_second_implementation` | `AttributeError: module 'yanxu_harness.core.agent_loop' has no attribute '_run_loop'`（差异 D2） |
| `tests/test_agent_durability.py::test_queued_attempt_is_claimed_after_service_restart` | 回合以 `TypeError: AgentLoopConfig.__init__() got an unexpected keyword argument 'project_context'` 失败 → `agent_failed`，重启后未领取（差异 D1） |
| `tests/test_agent_durability.py::test_approval_decision_and_deferred_results_survive_restart` | 同上；approval 未持久化 |
| `tests/test_agent_durability.py::test_retry_after_a_changed_provider_configuration_dials_the_current_one` | 同上；turn 记录为 `failed` 而非 `succeeded` |
| `tests/test_agent_durability.py::test_checked_recovery_continuation_completes_as_a_separate_staged_artifact` | 同上 |
| `tests/test_agent_durability.py::test_cancelled_partial_run_keeps_exact_candidate_bound_to_starting_source` | 同上（可见增量未先持久化，`agent_service_settlement.py#_settle_failed_run` 记录 `agent_failed` / `TypeError`） |

**差异对照（关键证据）**：同样这 6 个 node ID 在源码 A 下（`PYTHONPATH=tests:packages/agent-harness/src`）

```bash
PYTHONPATH=tests:packages/agent-harness/src .venv/bin/python -m pytest -q -p vaultguard <上述 6 个 node ID>
# 6 passed in 1.58s；vaultguard clean
```

即：这 6 项失败**归因于包版本切换（A→B）**，不是工作树里既有的未提交改动造成的。同一批里
`test_dual_execution_contract.py`（双路执行合同）、`test_host_harness_ports.py`（宿主工具端口）、
`test_agent_event_recovery.py`、`test_backup_restore_gates.py`、`test_project_deletion_gates.py`
在 B 下全绿 —— 工具网关/审批端口这一层暂时不受影响。

### 6.2 计划 §13 第二组

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py
```

B 下：**103 passed in 14.29s**（vaultguard clean）。

### 6.3 广域基线（`tests/agent_core` + `tests/agent_runtime` + `tests/test_agent_*.py`，2100 项）

同一批 node ID 在 A/B 两侧各跑一次（A 侧用 `PYTHONPATH=tests:packages/agent-harness/src`），
失败集合逐项相减；`tests/test_agent_*.py` 按 67 个文件分 6 块跑，避免单轮被慢测拖死。

| 分组 | 项数 | B · 0.2.0a1 | A · 0.1.0a1 |
| --- | --- | --- | --- |
| `tests/agent_core` | 188 | 188 passed | 188 passed |
| `tests/agent_runtime` | 940 | **168 failed / 772 passed**（116s） | **940 passed**（99s） |
| `tests/test_agent_*.py` | 972 | **100 failed / 872 passed** | 10 failed（第 5 块被 900s 告警中断，见下） |

归因（node ID 集合差）：

- **agent_runtime：168 项全部只在 B 失败** —— 该目录在 A 下 940 全绿。
- **`test_agent_*.py` 这一类文件里，90 项只在 B 失败**；两侧共同失败的 10 项是既有失败
  （`test_agent_artifacts`、`test_agent_contracts`×3、`test_agent_planning`… 等，A 下同样红）。
  第 5 块（`route_holdout_evaluator`…`tool_contracts` 12 个文件）在 A 下跑到 900s 告警被杀，
  该块 A 侧未取全，因此上面这个 90 是**下界**。

| 失败签名（对 23 个失败文件取 `--tb=line`） | 次数 | 归属 |
| --- | --- | --- |
| `TypeError: AgentLoopConfig.__init__() got an unexpected keyword argument 'project_context'`（`backend/agent_runtime/runner.py:2281`） | 18 次直接抛出 + 60 条 `agent_service_settlement.py#_settle_failed_run` `agent_failed` 日志 | **D1** |
| 回合失败后的下游断言（`status == 'failed'`、缺事件、缺审批行） | 33 | D1 下游 |
| `Agent context compression failed … TypeError`（`backend/agent_service_projection.py#_runtime_context_projector`；基线当次记的是行号，改符号名以免漂移） | 9 | D1 下游（`context_projector` 走不到） |
| `TypeError: 'NoneType' object is not subscriptable`（已删除的历史文件 `tests/test_agent_tasks.py` 原第 259/319 行） | 5 | **未归因**，HA02 逐条查 |
| 端点没收到请求 / `compression_failed` / `IndexError` / 正则不匹配 / 空列表断言 | 3/3/2/2/2 | **未归因**，HA02–HA03 逐条查 |
| `sqlite3.OperationalError: disk I/O error` | 2 | 环境抖动，需复跑确认 |
| 60s 看门狗的 `TimeoutError` | 2 | 见下 |

关于两条看门狗命中：`test_agent_retry_effects.py::test_service_retry_continues_saved_transcript_without_resubmitting_prompt`
与 `test_agent_session_metadata.py::test_the_http_session_page_carries_attention_for_every_row` 单独复跑时不再超时
（前者在 B 下是 D1，后者在 A/B 下都红，属既有失败的顺序敏感项），因此**不计入**「归因于 A→B」的 258 项。

**合计归因于 A→B 的失败：258 项以上**（168 + 90；A 侧第 5 块未取全，数字可能更大）。这与仓库旧文档
「A 环境下整库 32 failed」不是同一批：B 改变了每个宿主回合的构造契约，凡真正跑回合的用例都会命中 D1。


### 6.4 与前一次空白基线的区别

此前仓库文档里的「32 failed / 4405 passed」是 **A 环境**下的整库基线。本次 B 环境的数字
不能与之直接相减：B 改变了 `AgentLoopConfig` 的构造契约，凡是在宿主路径上真实跑回合的用例都会
命中 D1，与「32 项开工前既有失败」不是同一批。归因必须在同一批 node ID 上做 A/B 对照（§6.1/§6.3）。

测量工具说明：广域运行里用过一个一次性看门狗插件（`/tmp/ha00_timeout.py`，每个测试 60s），
它把超预算的测试判成 `TimeoutError` —— 有 2 个 node 命中，单独复跑后并不超时且不是同一原因，因此
不计入归因集合。看门狗不是仓库制品，也没有写进任何测试路径。

## 8. HA01 之后的复测（2026-10-17）

HA01 完成发行物/构建来源切换与 D1/D2 桥接后，同一批 node ID 复跑：

| 分组 | HA00（仅换包） | HA01 之后 |
| --- | --- | --- |
| `tests/agent_core` | 188 passed | 188 passed |
| `tests/agent_runtime` | 168 failed / 772 passed | **940 passed**（105s） |
| `tests/test_agent_*.py`（aa–ad/af 五块） | 90+ 项归因于 D1 | **10 failed**，与 A 侧既有失败集合 `diff` 逐项相同 |
| 计划 §13 第一组七份文件 | 174 passed / 6 failed | **183 passed / 5 failed**（只剩 `test_agent_durability` 的 5 项，均已验证为 D1 下游，现已随桥接转绿）|

补充测量与遗留：

- 第 6 块（`/tmp/ha00-chunk-ae`，12 个文件）在 A 与 B 两侧均被 900s 告警中断，根因是 `tests/test_agent_skills.py`：
  不带看门狗时整文件 >150s；带 60s/用例看门狗后 61s 跑完（**2 failed / 18 passed**），且这 2 项在 A 与 B 下
  **完全一致**（`test_message_submission_re_resolves_skill_fingerprint_and_visibility`、
  `test_builtin_prose_skill_is_discoverable_for_every_project`）→ 既有问题，与本次切换无关，未归因给接入工作。
- 该块其余文件单跑：`task_policy` / `tasks` / `tool_contracts` 各 1 项失败、`session_metadata` 1 项失败 ——
  它们在 A 侧未被取全，因此**不计入**归因集合，留 HA02/HA03 逐条核。
- 安装/启动面：`scripts/ha01_harness_install_proof.py` 在仓库外一次性环境全部通过；
  `scripts/p10_install_start_proof.py` 唯一的失败是既有「工作树脏」两项（23 个未入索引的 backend 模块），
  与 harness 无关；其「唯一循环来源」断言已改成对着发行物核。`docker compose config --quiet` 通过。

1. **G0 满足**（§1），可以进入 HA01；方向 3 的真实模型评测与跨平台仍按未执行登记。
2. **HA00 的核心结论**：宿主与 B 的差距集中在两处代码级契约（D1 `project_context`、D2 `_run_loop`），
   其余是 B 新增能力面需要宿主显式接线（D3–D6，见契约差异表）；本次实测 **258 项以上**既有测试
   因 D1 从绿转红（§6.3），修 D1 是 HA01「源码树外可运行/可恢复」验收的前置。
3. **权威声明待改**：`RTK.md:73` 仍称唯一活动模型循环的权威源码是
   `packages/agent-harness/src/yanxu_harness/core/agent_loop.py`；HA01 必须把源码权威、构建入口与守卫同步到发行物。
4. 本轮未改宿主运行代码、依赖声明、Docker/CI、数据库；未重启作者服务；未调用真实 Provider；
   未读取真实 vault（两组门均 vaultguard clean）。

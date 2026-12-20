# DeepSeek 最新接入实施独立验收（2026-10-18）

结论：**不通过整体验收**。固定制品、现有运行时专项和脚本故事评测可复验；但本次发现 **2 个 P1、3 个 P2**，其中子任务资料范围绕过和失败终态伪成功必须先修复。现有测试全绿不能覆盖这些缺口。

范围：当前工作树，HEAD `254d3e7bd5c8486e78e490bcea3fd164664ab9dc`；重点核对 `4f007f8` 的 HA00–HA06/C4/声明缓存，以及 `5022348`、`254d3e7` 的性能取证。相关生产文件相对 HEAD 没有额外差异；仓库其他大量未提交内容按原状保留。本轮只新增独立验收报告/探针并追加进度记录，未修生产行为、未提交或推送。

## 发现

### R1 · P1：子任务直接把仅作者资料发给模型

位置：`backend/agent_service.py#AgentService._child_delegator_for_run` 的 `_may_read`（7816–7818）与 `material_reader`（7836）；执行端 `AgentService._run_one_child_run`（7929）。

委派范围只判断 `get_entity(id)` 是否存在，读取器也直接使用 `get_entity`，没有经过父任务的 `record_scope`、POV/知识时点或模型资料资格判定。执行端另造的 `AgentToolContext` 也没有恢复父任务的 `context_snapshot`。这些原始资料随后由 `ReadonlyChildRunner._child_prompt` 直接拼进请求，绕过正常资料读取工具的过滤。

临时项目中创建 `kind="generic"` 的资料，`record_scope(...)["allowed"] == False`；使用**生产服务的委派入口与 `run_pending_child_runs` 驱动**后，委派为 `waiting`、孩子为 `succeeded`，脚本 Provider 实际收到 `CHILD_SCOPE_LEAK_SENTINEL`。不是只测试一个脱离生产的策略函数。

修复要求：登记和执行都使用同一服务端范围判定，持久绑定父任务有效范围，在执行/恢复时复核；仅把经过范围投影的资料交给孩子。范围不足或变化应明确拒绝/阻塞。

### R2 · P1：失败子任务的持久结果重读会变为成功

位置：`backend/agent_child_runner.py#_payload_from_row`（390–400）。

只要 `result.findings` 非空就返回 `status="succeeded"`，没有读取行内终态。而 `execute` 即使失败也会保存 findings，缺少回答时还会填入“子任务没有产出结论。”。

注入一次明确的子运行失败，首次 `delegate` 返回 `failed`、数据库也是 `failed`；再次 `execute` 读取同一行却返回 `succeeded`，正文仍是“子任务没有产出结论。”。重复调用/恢复消费因此不能保持原终态。

修复要求：始终以持久状态为准，失败、取消、unknown 不得因有文本变成成功；保留错误码和来源。补无正文失败、有部分正文失败及恢复重读回归。

### R3 · P2：数量或预算耗尽后，同一次委派不能幂等重读

位置：`backend/agent_child_runner.py#ReadonlyChildRunner.start`（94–112）。

先跑“新委派”的数量/额度检查，再进入按 spawn 身份去重的 `register_child_run`。于是已登记的调用也被再次当成新增需求。

两个复现：① 四个孩子登记后重放第一个调用，返回 `too-many-children-for-parent`；② 父余额 2、已有同一调用预留 2，再次提交它返回 `parent-budget-insufficient`。均没有新增行，但也没有取回已有任务，违反该入口声明的重复启动合同。第一种适用于生产当前最多四个孩子的配置；第二种验证有限额度配置。

修复要求：先按稳定身份识别并校验已有委派；只有确实新增才预留额度、检查数量。去重与准入仍须保持事务约束，不能通过跳过参数一致性校验解决。

### R4 · P2：RSS 量具耗尽尝试后无限空转，不写报告

位置：`scripts/p01_rss_controlled.py#main`（207–210）。

外层条件是 `max(attempts) < max_attempts * 2`，内层却在各自 `attempts >= max_attempts` 时跳过。任一侧有效样本不足而所有可用尝试均耗尽后，attempts 不再增加，外层永远成立。

内存注入两侧均 invalid、`--max-attempts 1`：只调用两次 `_run_once`，随后空转，报告不存在。探针用 0.2 秒 POSIX 定时器终止循环，没有启动真实测量子进程。默认九次都遭遇资源竞争时也会命中。

修复要求：无可继续采样的一侧时结束循环，输出所有 invalid 样本和 `insufficient` 结论，并覆盖单侧/双侧耗尽。

### R5 · P2：最新性能表与所引用的提交原始数据不一致

位置：`docs/implementation/evidence/p06-adoption-perf-2026-10-17.md` 的同请求时间线表（270 行附近）；其链接指向 `turn-timeline-2026-10-17.json`。

对所提交的 80 条记录，按仓库 `scripts/p06_perf_stream_baseline.py#_quantiles` 的次序统计定义重算：

| 指标 | 报告 | 原始记录重算 |
| --- | ---: | ---: |
| 客户端整回合 P95 | 84.10 ms | **88.42 ms** |
| 服务端合计 P95 | 56.93 ms | **60.39 ms** |
| core P95 | 29.17 ms | **32.41 ms** |

报告列举的 `client=84.10` 样本在这份原始数据里也不存在。该文件没有 SSE 交出/客户端接收打点，因而无法凭它复核文中“3.09 + 25.05 ms”的进一步归因。不能确认报告与 JSON 是否来自同一趟。

修复要求：把采集入口、原始逐请求数据、汇总及具体窗口对应起来，机械生成汇总；保留原预算和无效窗口规则。80 条只作诊断：原量具的 `MIN_N_FOR_PERCENTILE=100` 不允许拿这扇窗口裁预算。

RSS 已提交数值可以复算为候选中位 101,504 KiB、超预算 1,561.6 KiB；但对照使用干净 `543d599`，HA00 实际起点另有 515 项 dirty 改动。因此“这两棵快照相差约 6.9 MiB”有数据支持，不能把差异全部因果归于本次接入。整回合 ≤80 ms 与 RSS ≤97.6 MiB 仍未达标。

## 本轮实际验证

| 检查 | 本轮结果 |
| --- | --- |
| `tests/agent_runtime` + 制品/边界/迁移/preflight/备份/删除 | **1188 passed / 1 skipped**，vaultguard clean |
| bootstrap、story state/API、授权、耐久、事件恢复、提交及交互/checkpoint | **256 passed / 1 failed**，vaultguard clean |
| 上述唯一失败单独重跑 | **1 passed**；`tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped` 组合运行创建会话返回 500、单跑通过，暂记顺序依赖待查，不冒称已证实的接入新增回归或既有失败 |
| `scripts/ha01_harness_install_proof.py` | **11/11 PASS**，隔离解释器离线安装及运行时门 |
| `PYTHONPATH=. .venv/bin/python scripts/ha06_story_eval_report.py --out /tmp/yanxu-deepseek-story-eval.json` | **8/8 PASS**，脚本 Provider |
| 前端 typecheck | PASS |
| `ChildRuns.test.tsx` | **6 passed** |
| 新增独立验收探针 | **6 failed**，分别对应 R1、R2、R3 两种上限、R4、R5；vaultguard clean |

核心回归命令：

```bash
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/agent_runtime tests/test_harness_artifact_lock.py tests/test_agent_core_boundaries.py \
  tests/test_harness_adoption_migration_rehearsal.py tests/test_agent_preflight_dry_run.py \
  tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py \
  tests/test_agent_authorization.py tests/test_agent_durability.py \
  tests/test_agent_event_recovery.py tests/test_agent_submissions.py \
  tests/test_agent_interaction_host.py tests/test_agent_interaction_expiry.py tests/test_agent_p08_checkpoint.py

PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard \
  docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py
```

可复跑缺陷证据保存在相邻的 `2026-10-18-deepseek-adoption-probes.py`。本轮日志为 `/tmp/yanxu-deepseek-{acceptance-pytest,host-regression,authorization-isolated,install-proof,story-eval,typecheck,child-ui,independent-probes}.log`。故事评测首次按文档裸命令运行报 `ModuleNotFoundError: No module named 'backend'`；显式添加 `PYTHONPATH=.` 后通过，需修正运行入口或复跑说明。

未重跑整库 Python、完整前端 unit/build/browser、正式性能窗口、mutation battery、Docker 镜像、远程 CI、跨平台或真实旧库副本。本轮没有调用真实 Provider，未触碰真实 vault；历史全量失败数字不能当本轮实测通过。建议先关闭 R1–R5，再处理组合运行失败并按原计划复验，不宣告 HA 接入整体验收通过。

---

**2026-10-18 后续（修复轮）**：本报告的 R1–R5 与两个相邻门禁已在本轮全部关闭，实施与逐 node 证据见
[harness-adoption-repair-progress.md](../harness-adoption-repair-progress.md) 与
[harness-adoption-repair-acceptance.md](../harness-adoption-repair-acceptance.md)（HR-AC01–24）。
本报告保留为**历史证据**（其结论、数字与当次树状态均不追改）；两处需要读者注意的更新：
① 报告引用的时间线表格数字已在
[evidence/p06-adoption-perf-2026-10-17.md](../evidence/p06-adoption-perf-2026-10-17.md) §5.3 勘误
（88.42 / 60.39 / 32.41 为可复算值）；② 「授权 API 组合 500」的根因已定位为生命周期不清缓存（见 HR06）。
**本报告未验证的项（真实 Provider 质量、真实旧库副本、跨平台、发布面）仍然未验证。**

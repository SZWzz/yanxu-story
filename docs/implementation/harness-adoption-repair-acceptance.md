# Harness 接入验收缺陷修复验收表（HR-AC01–24）

方案：[HR00–HR07 修复实施方案](../superpowers/plans/2026-10-18-harness-adoption-repair-deepseek-plan.md)（§9.2）。
进度：[harness-adoption-repair-progress.md](harness-adoption-repair-progress.md)（每阶段的 RED/GREEN、
命令与原始数字都在那里）。
来源（历史）：[独立验收报告](reviews/2026-10-18-deepseek-adoption-acceptance.md)、
[六项独立探针](reviews/2026-10-18-deepseek-adoption-probes.py)。

填写口径：每行只能是 **通过 / 部分 / 未开始 / 失败**；证据是当次实际运行的 node、命令与源码位置。
「未跑」按实际原因登记，不折算通过。**三个结论分别报告**（见文末）：本轮缺陷关闭情况、
实际性能达标情况、整个 HA 验收状态。

| 编号 | 必须证明 | 状态 | 证据（node / 命令 / 源码） |
| --- | --- | --- | --- |
| HR-AC01 | 实施前复现与源码/制品/dirty 基线可核对，六项保护未弱化 | 通过 | HR00 全量记录（HEAD `bcec821`、分支 `main`、wheel sha256 `e61c3019…`、安装树 `b367e7fe…`、timeline `c417ef45…`）；六项探针实施前 **6 failed**、修复后 **6 passed**（`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/reviews/2026-10-18-deepseek-adoption-probes.py`）；探针文件只读未改（stash blob `9c66e1db…` 原样取回），断言一条没删/没 skip/xfail |
| HR-AC02 | generic/自定义/私密资料不进入子模型 wire、结果或错误回显 | 通过 | `tests/agent_runtime/test_child_material_scope.py::test_author_only_material_never_reaches_a_child_provider`（拒绝理由不回显名称/正文；wire 无 sentinel）；`backend/agent_child_scope.py#ChildMaterialScope` + `backend/agent_service.py#_child_delegator_for_run` |
| HR-AC03 | POV、时点、作者较窄范围、项目与工作区约束继承且不扩权，合法路径仍成功 | 通过 | 同文件 `…test_pov_known_material_is_readable_while_pov_unknown_and_future_material_are_refused`、`…test_cross_project_reference_is_refused_without_leaking`（合法资料仍完成分析，不是「一律禁掉」） |
| HR-AC04 | 后续工具/检索/发现不能绕过初始范围过滤 | 通过 | `…test_child_own_read_tool_keeps_the_parent_scope`（具体读工具）+ `…test_child_discovery_tool_cannot_reach_material_outside_the_parent_scope`（发现类 `list_story_facts`）；孩子在 `_run_one_child_run` 里拿到的 `context_snapshot` 就是持久事实那一份 |
| HR-AC05 | 撤权、版本变化、新进程恢复和迟到结果均执行范围复核，来源绑定读时内容 | 通过 | `…test_scope_is_rechecked_between_registration_and_dispatch`（登记后删资料）、`…test_a_new_instance_rebuilds_the_same_scope_from_the_persisted_fact`（新实例按持久事实、不按会话当前档）、`…test_material_version_is_bound_to_what_was_actually_sent`（读时绑定版本）；迟到结果见 `tests/agent_runtime/test_child_terminal_state.py::test_a_late_child_result_cannot_overwrite_a_cancelled_row` |
| HR-AC06 | 无有效范围的旧记录安全处理；迁移可重入，备份/删除/DTO 不泄漏 | 通过（DTO 一栏部分） | `…test_a_child_without_a_provable_scope_fact_fails_closed_and_settles_the_parent`（不调用模型、失败终态、结算父等待）；`tests/test_harness_adoption_migration_rehearsal.py::test_child_scope_fact_columns_migrate_incrementally_and_stay_idempotent`（旧库增量、连开两次不变、旧行不编范围）；备份/删除门 `tests/test_backup_restore_gates.py`、`tests/test_project_deletion_gates.py` 通过。**部分**：子任务还没有 HTTP 公开 DTO 出口（S3b 才接），所以「公开投影过滤」的当次证据限于「驱动报告不含事实 + 指纹列不外流」（`…test_scope_fact_is_not_exposed_in_the_driver_report`），接 UI 时必须补一条真正的公开投影断言 |
| HR-AC07 | 所有终态在有/无正文时均以持久状态为准，重读不变成功 | 通过 | `tests/agent_runtime/test_child_terminal_state.py::test_a_non_success_terminal_state_is_never_read_back_as_success`（3 状态 × 空/非空正文）、`…test_a_succeeded_child_without_a_final_answer_stays_succeeded`、`…test_the_payload_builder_never_defaults_a_corrupted_row_to_success`；`backend/agent_child_runner.py#_payload_from_row` |
| HR-AC08 | 终态后父等待结算故障可恢复，模型/子行/交互/额度不重复 | 通过 | `…test_a_terminal_child_with_an_unsettled_parent_wait_is_settled_once`（第二趟不重复唤醒、不新增行/额度、不再跑模型）；`backend/agent_store.py#list_unsettled_terminal_child_runs` + `backend/agent_service.py#_settle_terminal_child_run` |
| HR-AC09 | 父取消及 unknown 不被迟到 worker 覆写为成功 | 通过 | `…test_a_late_child_result_cannot_overwrite_a_cancelled_row`、`…test_a_child_row_whose_terminal_status_was_written_by_another_worker_keeps_its_result`；`execute` 的终态写入改成 `expected_statuses=("running",)` CAS |
| HR-AC10 | 名额用满、额度用满、消费/释放后，已有同一委派仍幂等；新委派继续受限 | 通过 | `tests/agent_runtime/test_child_delegation_admission.py` 前四例（名额用满、额度恰好用满、跑完释放后重放、请求超上限重放）；每例都同时断言「第五个/新的仍被拒」 |
| HR-AC11 | 同身份改行为参数明确冲突，不串其他父任务或项目结果 | 通过 | `…test_the_same_identity_with_changed_behaviour_is_a_conflict`（instruction/tools/预算请求）、`…test_distinct_parent_tasks_do_not_share_a_child_identity`；`backend/agent_store.py#_assert_child_identity_matches` 按**原始请求**比，不比已预留/已消费 |
| HR-AC12 | 跨连接/进程争最后名额/额度不超额；有限预算通过不等于根总预算已接通 | 通过（根预算仍缺，已标红） | `…test_concurrent_admission_for_the_last_slot_never_overbooks`（4 个独立连接 + 屏障，恰好 1 创建 / 3 拒绝 / 表里 1 行）；`register_child_run_admitted` 在**一个** `BEGIN IMMEDIATE` 里做查重→一致性→名额/额度→插入。**根总预算未接通**：生产入口仍传 `float("inf")`，如实记录、留给 SA |
| HR-AC13 | RSS 双侧/单侧耗尽均有界退出并写不足报告 | 通过 | `tests/test_rss_controlled_probe.py::test_two_sided_exhaustion_terminates_and_writes_an_insufficient_report`、`…test_one_sided_exhaustion_terminates`、`…test_the_default_attempt_limits_also_terminate`（每侧 9 次）；独立探针那条也 GREEN |
| HR-AC14 | RSS 参数、异常、健康检查、退出码和平台单位明确；所有 invalid 样本保留 | 通过 | 同文件 6 类坏样本（超时/非零退出/空输出/坏 JSON/健康检查 500/缺 RSS 字段）+ 4 组非法参数（argparse 退出码 2）+ 缺树（环境码 3）+ `…test_ru_maxrss_units_are_explicit_per_platform`（macOS 字节 //1024、Linux 原值、其他平台 SystemExit）；`scripts/p01_rss_controlled.py` 报告的 `exit_code_contract` |
| HR-AC15 | 已提交原始时间线未被改成迎合摘要，当前汇总机械复算一致 | 通过 | `docs/implementation/evidence/turn-timeline-2026-10-17.json` sha256 仍是 `c417ef45…ecb87f72`（`tests/test_turn_timeline_summary.py::test_the_committed_timeline_reproduces_the_published_erratum_numbers` 同时断言复算值 88.42/60.39/32.41）；摘要 `…summary.json` 由 `scripts/summarize_turn_timeline.py` 机械产出 |
| HR-AC16 | 汇总不一致检查真能失败，窗口/来源/摘要/错配及样本量可核对 | 通过 | `…test_check_fails_when_the_summary_drifts`（84.10 → 失败）、`…test_check_fails_when_the_source_bytes_change`（sha 漂移）、`…test_missing_fields_and_duplicate_request_ids_are_refused`、`…test_the_window_declaration_must_match_the_sample_count`、`…test_non_finite_numbers_never_become_a_sample`、`…test_broken_samples_are_listed_and_fail`、`…test_the_summary_statistic_matches_the_p06_instrument`（与 `scripts/p06_perf_stream_baseline.py#_quantiles` 逐值一致） |
| HR-AC17 | SSE 归因有同窗原始 marks；缺失时撤回强归因，不把 yield 称网络已发出 | 通过 | `docs/implementation/evidence/p06-adoption-perf-2026-10-17.md` §5.3「已撤回的强归因」明确写下 3.09 / 25.05 缺同窗 marks、`yield`≠网络已发出、分段 P95 不能相加相减；未新增临时改写探针的采集（opt-in 入口留给后续），`TCP_NODELAY` 对照不再作为排除依据 |
| HR-AC18 | 小样本/噪声窗口 withheld；原预算与两窗口条件不改变，未达继续标红 | 通过 | 摘要显式 `thin_sample=true` / `usable_for_budget_gate=false`（`MIN_N_FOR_PERCENTILE=100`），`…test_a_small_window_is_never_usable_as_a_budget_gate`；两扇窗口本轮按原条件各跑一次（`evidence/p06-repair-2026-10-18-{budgets,delivery}.json`），**预算条件未改**；RSS 与整回合两条预算**仍未达**（见文末） |
| HR-AC19 | RSS 两快照差异与接入因果分开；没有旧 dirty 快照不造 A/B | 通过 | `evidence/p06-adoption-perf-2026-10-17.md` §5.2 与 `standalone-harness-adoption-{acceptance,progress}.md` 的 2026-10-18 勘误：6.9 MiB 是两棵快照差、HA00 起点另有 515 项 dirty，不归于本次接入；本轮 RSS 复跑（`evidence/rss-controlled-2026-10-18.json`）同样只报「两棵快照差 + 候选超预算」，不造因果 A/B |
| HR-AC20 | 授权 API 原组合、最小复现及单跑均通过，根因有证据 | 通过 | 最小组合 = `tests/test_backend_bootstrap.py::test_lifespan_releases_started_agent_service_when_later_startup_step_fails` + `tests/test_agent_authorization.py::test_authorization_mode_api_is_session_scoped`（二分定位），三种运行分别为 2 passed / 1 passed / 258 passed；根因 `backend/bootstrap/lifecycle.py` 关掉 service 后**不清运行时缓存** → 下一趟复用已 shutdown 的对象；新增 `tests/test_backend_bootstrap.py::test_startup_failure_leaves_no_shut_down_agent_service_cached` |
| HR-AC21 | 评测入口在无继承 PYTHONPATH 的受控子环境可运行，八例与退出码正确 | 通过 | `tests/test_ha06_story_eval_entry.py`（经 `tests/child_process.py`、去掉继承的 `PYTHONPATH`、固定临时输出目录）：正常路径退出码 0 + 8 个夹具全过 + `cost.known==0`；失败路径（未知夹具）退出码 2 且不写报告。~~`PYTHONPATH=.` 才 8/8~~ 已修 `scripts/ha06_story_eval_report.py`（补 `sys.path.insert(0, REPO)`，与 ha04/ha05 同一规范） |
| HR-AC22 | 正式测试进常规收集，六项独立探针及受影响回归通过 | 通过 | 本轮新增 **63** 条并全部进常规收集：`tests/agent_runtime/test_child_material_scope.py` 11、`…test_child_terminal_state.py` 11、`…test_child_delegation_admission.py` 7、`tests/test_rss_controlled_probe.py` 17、`tests/test_turn_timeline_summary.py` 13、`tests/test_ha06_story_eval_entry.py` 2、`tests/test_harness_adoption_migration_rehearsal.py` +1、`tests/test_backend_bootstrap.py` +1。运行时组因此 **1187 → 1216**（+29：该组只含 `tests/agent_runtime` 与迁移/备份/删除那几个文件）；宿主组 **256 → 258**（+1 新用例、1 条原本失败转绿）；六探针 6 passed；vaultguard clean |
| HR-AC23 | 全量 Python/前端/安装等实际运行结果及失败逐项对照齐全，未跑门不折算通过 | 通过（附未跑项） | 整库 Python **37 failed / 4664 passed / 19 skipped**，与接入轮基线逐条对照：31 条在册失败**一条没变绿**，其余 6 条逐条归因（3 条在 `bcec821` 工作树同样失败、2 条为 `fixtures/` 一次原件状态、1 条是本轮未入索引的新文件）；前端 typecheck 0 error（原 4 条既有已按类型收紧修掉）、单元 5 failed 与基线逐名相同、build 0、浏览器 19 failed vs 基线 20 failed（**无新增**）、docker 0、`git diff --check` 0。**未跑**：完整 mutation battery（只读预检报 `MX9` 锚点既有腐化，运行器会拒绝整趟）、真实 Provider/canary、真实旧库副本、Docker 镜像构建、远程 CI、跨平台 |
| HR-AC24 | 文档状态、计划索引、进度、证据与最终代码一致，交接可独立复跑 | 通过 | 四份本轮文档锚点 **37 条：OK 36 / 0 缺陷 / 1 条「上游未 vendored」**（`scripts/docs_anchor_check.py` 退出码 0；该分类不在量具的缺陷清单里，指的是指向未 vendored 上游包的符号）；全库锚点缺陷列表里无本轮文件；计划索引 `docs/superpowers/plans/README.md` 已登记本方案；`standalone-harness-adoption-{acceptance,progress}.md` 已同步勘误与状态；独立验收报告保留为历史并追加修复证据链接 |

## 结论（三个分别报告）

1. **本轮缺陷关闭情况：R1–R5 与两个相邻门禁全部关闭**（六项独立探针由 6 failed 转为 6 passed，
   语义未降低；每条都有进常规收集的行为断言）。唯一保留的口径缺口：**根总预算仍未接通**
   （生产入口 `float("inf")`），以及公开 DTO 侧要等 S3b 接 UI 时补断言。
2. **实际性能达标情况：未达标，且不因本轮修复而改变判定。**
   * 启动 RSS：本轮受控复跑候选中位 **101 888 KiB**，超 97.6 MiB 预算 **1 945.6 KiB（≈1.9 MiB）** ⇒ 未达；
   * 整回合：本轮预算窗（`STUB_DELAY=0`、`4×27` 丢首、load1 1.07）短形状 P95 **71.89 ms**、长形状 **76.63 ms**，
     当次 ≤80 ms；但这只是本机当次窗口，**不改写 2026-10-17 那趟记下的 87.88 ✗**，也不代表预算已达标；
   * 已提交证据的三处数字已勘误（84.10→88.42、56.93→60.39、29.17→32.41），SSE 子段归因撤回为未验证。
3. **整个 HA 验收状态：仍不通过。** 本轮关闭的是独立验收报告里那 2 个 P1 + 3 个 P2 和两个相邻门禁；
   原 HA/SA 计划的其他退出条件（草稿子任务、受限写入、真实 Provider 质量、跨平台、发布面…）不在本轮范围，
   也**没有**被本轮的绿灯折算成通过。

## 副作用与需要作者裁定的一项

- 浏览器门的 `frontend/browser-tests/material-acceptance.spec.ts` 会重写跟踪的截图证据
  `docs/implementation/author-materials-ac-screenshots/*.png`（4 个文件）。本轮跑门后这 4 个 PNG 字节有变；
  按 AGENTS「不擅自用 `git checkout --` 还原」，**未回滚**，留作者裁定保留或恢复。
- 前端 typecheck 的 4 条既有错误按类型收紧修掉（`frontend/src/components/editor/MarkdownEditor.test.tsx`，
  仅类型、未改断言）—— 这是让 `npm run build` 与浏览器门能跑的必要前提；若作者希望严格不动前端，
  可单独回滚这一处，但 build / 浏览器门会随之回到「无法运行」。

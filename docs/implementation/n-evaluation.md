# N08 确定性评测与性能记录

日期：2026-09-30。评测版本：`n-evaluation-v1`。范围：K10 合成小说硬断言与 N02–N07 的任务、谱系、用量、流恢复合同。本文把确定性正确性、性能和真实写作质量分开；任何一栏都不替代另一栏。

## 固定输入与指纹

K 场景只用原创合成 fixture `tests/synthetic_novel.py#build_k10`，不读取作者连载稿。固定形状为两个隔离 project、同名人物但不同稳定 ID、60 章、500 条以上混合记录、30,000 字以上长章，以及第 3/20/50 章的结盟、决裂、再结盟阶段。N 任务/流场景使用临时 SQLite vault：3 个 task item、2 个 session、不同 project 的同名/相同数值 sequence 交叉查询；事件压力另外使用 1,000 turns / 5,000 events。

固定指纹命令：

```sh
.venv/bin/python scripts/n_evaluation.py
```

该脚本将 `backend/`、`frontend/src/`、`scripts/`、`tests/` 下相对路径与文件 SHA-256 排序后再计算 SHA-256；忽略 `__pycache__`、`.pytest_cache`、`.mypy_cache` 与 Python bytecode。fixture 指纹只覆盖 `tests/synthetic_novel.py` 和 `tests/test_k10_acceptance_fixture.py`。本次运行环境与指纹：

| 字段 | 值 |
| --- | --- |
| Fixture | `k10-synthetic-v1` |
| Fixture SHA-256 | `5f876428581a6d6710054ae6c1a40118c5ca0236eb9b3fd185a289cbf8bcb1ce` |
| 源码文件数 | 423 |
| Code SHA-256 | `4f404e60cc74c96f71ae60273d7e0aa212fdd3f566b27fb699d2f5afa445bc6d` |
| Runtime | CPython 3.12.13；SQLite 3.54.0；macOS 27.0.1 arm64 |
| 前端浏览器环境 | Chromium；Node 22.23.1；Apple M4 10 核 / 16 GiB |

## 确定性正确性

| 场景 | 固定硬判据 | 代表测试 |
| --- | --- | --- |
| 同名、别名、项目身份 | 同名角色保持不同 ID；别名搜索回到同一 ID；模糊名称不猜；跨项目资源统一拒绝 | `tests/test_k10_acceptance_fixture.py#test_k10_fixture_has_isolated_same_name_projects_and_the_required_story_scale`、`tests/test_story_revision_contract.py#test_same_name_entities_keep_distinct_ids_and_ambiguous_name_resolution_refuses`、`tests/test_semantics.py#test_semantic_service_reports_ambiguous_aliases_and_preview_is_not_a_write` |
| 否定、误解与回忆 | 人物的否定/误解陈述保留为其信念，不能覆盖正典；回忆/历史 projection 不把信念改写成事实 | `tests/test_story_cognition_scope.py#test_a_misbelief_sits_beside_the_canon_without_rewriting_it`、`tests/test_story_cognition_api.py#test_a_misbelief_written_over_http_still_does_not_touch_the_canon`、`tests/test_agent_history_scope.py#test_allowed_misbelief_in_history_is_projected_without_canonical_text` |
| 时点、认知、披露 | 发生位置与人物获知/读者披露位置分别判定；切换 POV 改变可见集合；旧证据过期后降级 | `tests/test_story_cognition_scope.py#test_a_flashback_gates_pov_material_by_disclosure_not_by_occurrence`、`tests/test_story_cognition_scope.py#test_cognition_intervals_are_half_open_and_an_unranked_position_degrades` |
| 计划与正典 | planned event / phase 不可回答为已发生；时序边不伪装因果 | `tests/test_story_events_and_threads.py#test_a_planned_event_never_reads_as_a_payoff_that_already_happened`、`tests/test_story_relationship_phases.py#test_a_planned_phase_never_answers_as_something_that_already_happened` |
| 长章与上下文窗口 | 章末必需来源保留；反向/越界选段拒绝；短预算明确报告缺口；manifest 对应实际发送字节 | `tests/test_context_prep_fixture.py#test_the_long_chapter_tail_reaches_the_continuation_pack`、`#test_a_selection_that_runs_past_the_end_or_backwards_is_refused`、`#test_the_manifest_describes_the_bytes_that_are_actually_sent` |
| 目标漂移与摘要失效 | 文稿版本变化后拒绝旧 apply；turn/artifact 来源版本改变后摘要标 stale 且不可接受 | `tests/test_agent_artifacts_apply.py#test_a_target_changed_outside_is_stale_rather_than_overwritten`、`tests/test_agent_tasks.py#test_task_summary_edit_accept_decision_and_source_invalidation`、`#test_task_summary_bound_to_artifact_version_becomes_stale_after_revision` |
| 批次暂停/继续 | 审批保持 pending；unknown 阻止普通 resume；安全边界与 control-version CAS 决定是否继续 | `tests/test_agent_tasks.py#test_pause_request_leaves_waiting_user_approval_pending`、`#test_unknown_operation_outcome_keeps_batch_from_resuming`、`#test_resume_task_batch_route_is_idempotent_and_uses_control_cas` |
| 谱系与重复用量 | parent 同项目且无环；重复 usage event 不重复计数，retry 保留每 attempt 用量 | `tests/test_agent_artifacts.py#test_artifact_lineage_rejects_a_parent_from_another_project_as_not_found`、`#test_artifact_lineage_rejects_cycles`、`tests/test_agent_durability.py#test_retry_preserves_per_attempt_usage_and_aggregate_ignores_duplicate_events`、`tests/test_agent_tasks.py#test_batch_usage_sums_each_durable_attempt_once_across_retry` |
| 事件恢复与漏页 | cursor 绑定 project/session/epoch；sequence 不复用；分页间写入不丢失/不重复；快照上限超出时明确拒绝 | `tests/test_agent_event_recovery.py#test_event_cursor_project_binding_is_checked_before_epoch_resolution`、`#test_deleted_event_sequences_are_not_reused`、`#test_recovery_snapshot_refuses_more_than_the_hard_turn_limit`、`tests/test_agent_stream_recovery.py#test_events_written_between_pages_are_still_delivered_in_order` |

四项计划要求的反例 oracle 均有直接断言：错 project 的 opaque cursor、移除 summary stale 判定、重复聚合 usage、事件分页漏行。N08 没有以伪造的“变异通过”替代这些检查；本轮将上述具体测试作为回归 oracle，并扩充了 project-only cursor 用例，使 session/epoch 检查无法替 project 检查误挡缺陷。

确定性主套件固定命令（两轮逐字相同）：

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard \
  tests/test_k10_acceptance_fixture.py tests/test_context_prep_fixture.py \
  tests/test_story_revision_contract.py tests/test_agent_context_scope.py \
  tests/test_agent_tool_scope.py tests/test_story_cognition_scope.py \
  tests/test_story_cognition_api.py tests/test_story_events_and_threads.py \
  tests/test_story_phases_api.py tests/test_story_relationship_phases.py \
  tests/test_semantics.py tests/test_agent_history_scope.py \
  tests/test_agent_tasks.py tests/test_agent_durability.py \
  tests/test_agent_artifacts.py tests/test_agent_artifacts_apply.py \
  tests/test_agent_event_recovery.py tests/test_agent_event_stream.py \
  tests/test_agent_stream_recovery.py tests/test_n_evaluation_fingerprint.py \
  --tb=short
```

| Round | Outcome | Vault boundary | Skips / failures |
| --- | --- | --- | --- |
| 1（允许本机 loopback stub） | 309 passed；0 failed | vaultguard 报 2 次 `story.sqlite3-shm` mtime 变化，测试窗口分别落在 SSE reconnect 与分页竞态用例 | pytest skip 0；确定性断言失败 0 |
| 2（同一命令、同一 fixture 与环境） | 309 passed；0 failed | vaultguard 再报 2 次 mtime 变化，但对应 `test_agent_tool_scope.py` 与 recovery backup 测试，和 Round 1 命中项不同 | pytest skip 0；确定性断言失败 0 |

两轮 vaultguard 指向不同的 `tmp_path` 用例窗口，未读取或修改真实 vault 内容。四个命中的用例合并复跑为 4 passed；唯一再次落在 mtime 窗口的 `test_events_written_between_pages_are_still_delivered_in_order` 单独复跑 **1 passed、vaultguard clean**。因此重复评测的硬判定一致；合并批次的真实 vault mtime guard 不标为 clean，来源未确认。三个需要 loopback 的 `StubProvider` 用例第一次在默认沙箱因 socket bind 被拒；获准本地绑定后，两轮均通过。真实网络 Provider 没有运行。

## 性能

性能不合并进正确性计数，不以最短样本宣告达标。

| 场景 / 条件 | 实测 | 判定 |
| --- | --- | --- |
| K10 上下文准备，原固定 fixture，五轮 | 四任务中位数：续写 326.2 ms / 400 ms；改写 286.3 / 350；连续性 272.4 / 335；规划 286.9 / 355 | 四项均在既有硬上限内；完整条件见 [K10 验收](k10-acceptance.md) |
| K10 规模基线 | 10,000 条记录：建立中位数 31,837.3 / 40,000 ms；探测 4,292.2 / 5,400 ms；RSS 49,201,152 / 67,108,864 bytes | 在既有上限内；报告 K10 历史读数，不冒充本轮重测 |
| 生产浏览器 1,000 文件树 / 100,000 字文稿 | 树 994 ms；文档打开 P95 196 / 300 ms；输入反馈 P95 10.4 / 50 ms；小文稿控制 P95 0.9 / 100 ms | 10 核满足原 4 核判定前置，三项预算成立 |
| 生产浏览器 1,000 回合历史、5,000 events | 1,000 条都渲染且都有原话；首绘 640 ms、最新行可见 691 ms、完整打开 733 ms、滚底 84 ms | 无毫秒预算；规模/完整性硬断言成立，时间仅记录 |
| N07 临时数据库压缩，40 × 2,048 CJK delta | 40/40 删除；page_count 301 不变；freelist 0→80 页（320 KiB）；文件 1,232,896 bytes 不变 | 页可复用，但文件没有缩小；未运行 VACUUM |

## 真实写作质量与未运行项

- 真实 Provider 写作质量：**未运行**。本轮没有新的作者 canary 授权、凭据或评估样本；stub 与确定性 K10/N 语义门不替代真实写作质量结论。
- 平台单 worker 边界和真实 Provider 探针均不在这份离线结果内；N09/N10 仍须独立验证安装版、升级恢复、旧库与端到端合同。
- 文档锚点扫描有 762 条“无从判断”以及 40 条上游文件未 vendored、52 条上游同名多处；没有确认行号/符号缺陷，但不可判断项不算通过。原因分区见 `docs_anchor_check.py --show-unverifiable` 输出；该历史档案债务不构成真实写作质量证据。

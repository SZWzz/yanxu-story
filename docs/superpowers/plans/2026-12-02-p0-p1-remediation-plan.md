# P0–P1 实施计划：先把门禁恢复成"绿=真绿"，再补"能卖"

- 日期：2026-12-02
- 状态：**执行中**；2026-12-02 作者授权本会话代裁 §8 四项，全部选 A（记录见 §8）
- 依据：[2026-12-02 评分与下一步](../../implementation/reviews/2026-12-02-project-scorecard.md)、[免费版与买断版方案](2026-12-02-free-and-buyout-packaging-plan.md)
- 范围：P0 = 门禁归零（本周）；P1 = 发布合规 + 授权闸门（两周）。订阅/协作/发布页不在本计划
- 基线：`main` @ `d71a1ea8`；Python 5,635 passed / **26 failed**（换新 `PYTHONPYCACHEPREFIX` 后）；前端 2,042、浏览器 371/0、桌面 86 全绿

## 0. 一句话

**P0 不新增功能，只把 26 条红和 2 道红门逐条归零，并用"已知红名单"把套件锁成只许减不许增；P1 只做两件商业化必需的事 —— 把第三方 notices 打进安装包，把买断授权做成默认全免费、可分阶段开启的闸门。**

## 1. 退出条件

| 阶段 | 退出条件（可复核） |
| --- | --- |
| P0 | `pytest -q` 只剩名单里的条目且 **xfail 数 = 名单数**；`docs_anchor_check.py` exit 0；`p01_vendor_reference.py --verify` exit 0；名单外的任何失败都让 CI 红 |
| P1 | 免费档零行为变化（回归 1 条）；买断态下 7 个能力逐个 200；未授权态 403 `license_required`；`/api/license` 不泄露签名；安装包内含 `docs/licenses/` 且界面可读；备份保留策略有判据；canary 有新的真实报告或记名阻塞 |

## 2. 26 条红的处置表

先给结论：**没有一条是今天引入的**（25 条在 `27ff6d8d` 已存在；1 条是路径依赖的夹具校验，在有原件的树上才红）。处置分四类：`修代码` / `修测试` / `修夹具或仪器` / `需判定`。

| # | 用例 | 归因（实测） | 处置 | 任务 |
| --- | --- | --- | --- | --- |
| 1 | `tests/agent_runtime/test_core_service_flow.py::test_replayed_capability_request_keeps_one_identity_and_two_status_events` | 重放同一 `tool_call_id` 多了 1 行 `tool_finished`（3 ≠ 2） | **需判定**：是幂等回归还是事件账本语义变了 | P0-6b |
| 2 | `tests/test_agent_artifacts.py::test_agent_schema_v6_upgrade_preserves_artifacts_and_adds_lineage_field` | 合成 v6 库时没 DROP 掉 v17 才有的 `agent_v2_context_compression_revisions`；preflight 正确拒绝 | 修夹具（重建 v6 库，见 P0-7） | P0-7 |
| 3 | `tests/test_agent_contracts.py::test_agent_submit_carries_one_shot_reasoning_to_provider_and_idempotency` | 期望 `different request options`，实际 `different payload` | 修测试 | P0-5 |
| 4 | `tests/test_agent_contracts.py::test_agent_http_forwards_one_shot_reasoning_effort` | 用例把 `_schedule_turn` 打成空函数 → 永远没有 `turn`（测试自身缺陷，文档已记名） | 换测试缝：打桩执行器而不是调度器 | P0-5 |
| 5 | `tests/test_agent_contracts.py::test_agent_http_rejects_a_context_preview_after_a_fact_revision` | 提交后立刻改事实再预览，期望 409 实得 202（回合还没准备） | 修测试（等回合落地） | P0-5 |
| 6 | `tests/test_agent_contracts.py::test_opencode_go_requests_carry_a_stable_session_header_and_client_identity` | 断言 `StoryIDE/`，代码发 `Yanxu/0.6.0`（2026-11 改名） | 修测试 | P0-5 |
| 7 | `tests/test_agent_core_boundaries.py::test_no_unguarded_tomllib_import_left_in_the_repo` | 新许可用例顶层 `import tomllib`，3.10 没有 | 修 `tests/test_license_posture.py` | P0-2 |
| 8 | `tests/test_agent_planning.py::test_harness_emits_plan_before_model_events` | 事件序列里多了 `context_dispatched` | 修测试 | P0-5 |
| 9 | `tests/test_agent_rebuild.py::test_write_tool_is_deferred_until_author_approval` | 同上（`context_dispatched` 插在 `tool_requested` 前） | 修测试 | P0-5 |
| 10 | `tests/test_agent_release_hardening.py::test_request_id_is_idempotent_but_cannot_change_message_content` | 期望 `different content`，实际 `different payload` | 修测试 | P0-5 |
| 11 | `tests/test_agent_session_metadata.py::test_the_http_session_page_carries_attention_for_every_row` | 提交异步准备，页面读到时还没有 attempt → `attention=None` | 修测试（等回合） | P0-5 |
| 12 | `tests/test_agent_task_policy.py::test_unselected_new_task_is_author_and_explicit_author_overrides_chapter_pov` | 作者点名的实体被 `pins.refused: story_entry_missing_or_stale` 拒掉，清单里 `selected=False` | **需判定**（见 §2.1） | P0-6 |
| 13 | `tests/test_agent_task_policy.py::test_required_context_is_in_the_actual_core_instructions_and_records_consumption` | 同一根因：pin 被拒 → 指令里没有 `<prepared-story-context>` 的地点文本 | **需判定** | P0-6 |
| 14 | `tests/test_agent_tasks.py::test_task_batch_binds_selected_item_to_existing_turn_and_attempt` | `turn` 为 null（异步准备） → `TypeError` | 修测试（`submitted_turn`） | P0-5 |
| 15 | `tests/test_ai_providers.py::test_opencode_go_sends_required_client_and_session_headers` | 同 #6 | 修测试 | P0-5 |
| 16 | `tests/test_ai_providers.py::test_list_provider_models_uses_draft_api_key_without_persisting_it` | 新增合法来源标签 `deepseek-docs` 不在白名单 | 修测试（加白名单并注明） | P0-5 |
| 17 | `tests/test_commit_fixture_integrity.py::test_the_transform_is_deterministic_from_the_originals` | 原件里是旧仓库绝对路径（仓库已改名），而变换只替换当前仓库路径；**原件不入库，CI 里这条会 skip，只在作者机红** | 一次性把原件里的旧路径归一（或按当前机器重采）后重跑 `prepare_commit_fixtures.py`；若清理版字节变化，同时更新 `PINNED_CLEANED_SHA256` 并写明原因 | P0-4 |
| 18 | `tests/test_context_prep_fixture.py::test_added_unrelated_records_do_not_squeeze_out_the_named_source` | 必需项没进 `included`（与 #12/#13 同族，待确认） | **需判定** | P0-6 |
| 19 | `tests/test_docs_anchor_check.py::test_the_whole_corpus_is_clean_even_without_the_upstream_tree` | 25 处引用已删的 `backend/agent_core/*` + 1 处改名符号 | 修文档 | P0-3 |
| 20 | `tests/test_reference_integrity.py::test_the_default_verify_never_runs_git_or_touches_the_network` | `p01_vendor_reference.py:41` 写死旧仓库绝对路径 | 修脚本 | P0-1 |
| 21 | `tests/test_reference_integrity.py::test_the_cli_verify_reports_the_frozen_commit` | 同 #20 | 修脚本 | P0-1 |
| 22 | `tests/test_run_turn_phases.py::test_run_turn_phases_keep_the_same_event_sequence_and_terminal` | 事件序列漂移（`context_dispatched`） | 修测试 | P0-5 |
| 23 | `tests/test_story_commit_protocol_split.py::test_the_commit_restore_cycle_is_unchanged_by_the_protocol_lift` | golden 缺两个新域 `state_changes`、`time_settings`；行为键全一致 | 重抓 golden | P0-4 |
| 24 | `tests/test_story_material_association_projection.py::test_two_parents_do_not_fabricate_a_breadcrumb` | 投影新增合法键 `entity_state`，`TIMELINE_KEYS` 没跟 | 修测试常量 | P0-4 |
| 25 | `tests/test_story_tombstone_lifecycle.py::test_the_snapshot_matrix_covers_every_table_a_record_delete_touches` | `story_state_changes` 被级联带走却不在快照矩阵 | **需判定**（见 §2.2） | P0-4 |
| 26 | `tests/test_ta01_write_gateway_audit.py::test_durable_chapter_draft_stagers_are_accounted_for_without_a_gateway_journal` | `stage_story_changeset` 未登记豁免 | **需判定**（见 §2.3） | P0-4 |

### 2.1 #12/#13/#18 的根因（已实测，待裁语义）

`preview_context` 对作者点名的结构化资料走 `backend/context_builder.py#_entity_markdown_entry_source`：**只认"当前正典 Markdown 条目"**，拿不到就 `merged.pop()` 并记 `pins.refused: story_entry_missing_or_stale`。实测：

```text
pins: {"resolved": [], "refused": [{"source_id": "entity:ent_7e41…", "reason": "story_entry_missing_or_stale"}]}
manifest: entity:ent_7e41… selected=False（同一条被保留为未选中的排名行）
```

该分支是 `293d8735`（2026-10-17 harness 合并）引入的，当时没有同步更新这三条断言。所以现在有两种可能，必须由作者选：

- **A（推荐）回退摘要**：没有正典 Markdown 条目时，用已有的实体摘要作为 pin 内容，`pins.resolved` 里标 `via: summary_fallback`，界面提示"该资料没有全文条目，已按摘要固定"。理由：作者明确 @ 了它，静默丢掉比给摘要更坏；摘要本来就是自动发现用的那份。
- **B 维持拒绝**：保持"pin 承诺全文"，则三条用例改成断言 `pins.refused`，并在 Composer 的 @ 候选里把没有条目的资料标灰 + 说明。理由：不把摘要冒充全文。

**选 A 的代价**：模型可能拿到比作者预期更短的文本（但有 `via` 可追溯）。**选 B 的代价**：作者最常用的"在对话里 @ 一条资料"对未同步到 `规则文档` 的资料完全失效。

### 2.2 #25 `story_state_changes`

`story_state_changes` 有 `entity_id … ON DELETE CASCADE`，删实体就带走；它不在 `backend/story_entry_tombstones.py#_RESTORE_ORDER` 也不在 `MATRIX_EXCLUSIONS`。两条路：

- **A（推荐）进快照**：加到 `_RESTORE_ORDER["entity"]` 的 `entities` 之后（它只依赖 entities；`effective_position_id` 指向项目级时点，删除实体不会删时点）。判据：tombstone 一个实体 → 粘回 → `list_story_state_changes()` 行数与删除前一致。
- **B 排除**：在 `MATRIX_EXCLUSIONS` 写明"变更流水是审计历史，不随记录复活"，并接受"删了再粘回少一份历史"。

### 2.3 #26 `stage_story_changeset`

它是 `candidate_write` 工具，落的是 pending 候选（`StoryEngineChangeService.stage`，`idempotency_key` = `session:turn:tool_call_id`），正典不变 —— 与已豁免的 `stage_material_change` 同族。

- **A（推荐）登记豁免**：`scripts/ta01_write_gateway_audit.py#STAGING_EXEMPTIONS` 加一条，理由写"candidate staging is non-canonical; pending proposal carries its own operation_id idempotency key"。
- **B 接网关 journal**：如果审计认为"候选也要留网关账"，就给它加 journal 行（改动大，且与既有三个豁免不一致）。

## 3. P0：门禁归零（本周，约 2.5 人日）

### P0-0 已知红棘轮（先做，否则后面每一步都在噪声里判断）

**判据（先红）**：新建 `tests/known_failures.txt`（26 行，`tests/…#test_…`，排序去重），并在 `tests/conftest.py` 加一个 `pytest_collection_modifyitems` 钩子（不加新插件、不改命令）：

1. 名单里的用例被 `xfail(strict=True)` 标记（仍然运行，但不计入失败）；
2. 名单里某条**变绿** → `XPASS(strict)` → 套件红，提示"从名单删除"；
3. 不在名单里的失败 → 照旧红；
4. `STORYIDE_IGNORE_KNOWN_RED=1` 时不做任何标记（用于真查全红）；
5. 用 `tests/test_known_failures_manifest.py` 钉住：文件存在、排序、无重复、每行形如 `tests/...::test_...`；另加一条独立小检查（脚本或 CI 步骤）用 `pytest --collect-only -q <ids>` 证明每条都还能被收集 —— 改名/删文件后名单不会悄悄失效。

**实施**：名单从本文件 §2 的 26 个 nodeid 直接生成；钩子只对 `tests/` 下有 nodeid 的条目生效。**不要**改成 `--deselect`、`--ignore` 或 `-k`：那等于把红藏起来。

**验收**：

```bash
.venv/bin/python -m pytest -q          # 26 xfailed，其余全绿，退出 0
STORYIDE_IGNORE_KNOWN_RED=1 .venv/bin/python -m pytest -q   # 仍 26 failed（证明名单没吞掉执行）
```

**边界**：
- 名单只放本计划认领的 26 条；每修一条就在同一改动里删一条 —— 严格 XPASS 会强制这件事。
- 其中 #17 只在"有原件"的机器上会红（CI/干净检出会 skip）。名单对该条的作用是"本机也绿"，不是"CI 修好了"；在名单里注明 `local-only`。
- 名单不是永久豁免：P0 结束时目标是把 26 条清到 0，棘轮只是让"从 26 到 0"的过程可验证。

### P0-1 硬编码旧仓库路径

**判据**：`tests/test_reference_integrity.py` 两条 CLI 用例先红（现状已红，保留为判据）。

**实施**：`scripts/p01_vendor_reference.py:41` `REPO = Path("<REPO>")` → `REPO = Path(__file__).resolve().parents[1]`。顺手扫同类字面量：`tests/agent_runtime/test_legacy_vault_comparator.py:23`、`tests/agent_runtime/test_contract_probe_guard.py:22`（作为夹具文本是否也要改，逐条判）。

**验收**：`.venv/bin/python scripts/p01_vendor_reference.py --verify` → exit 0、`11/11`、字节合计 `167141`；两条用例绿。

### P0-2 Python 3.10 兼容

**判据**：`test_no_unguarded_tomllib_import_left_in_the_repo` 先红（已红）。

**实施**：`tests/test_license_posture.py:11` 改成动态取模块：

```python
def _toml_loader():
    for name in ("tomllib", "tomli"):
        try:
            return __import__(name)
        except ImportError:
            continue
    return None
```

3.10 上两者都没有时，**不要 skip**：改走仓库已有的手写最小解析（`tests/test_agent_core_boundaries.py` 里那套 `_toml_scalar` / `_toml_array`，可提到 `tests/pyproject_min.py` 共用），只解析 `project.license.text` 与 `project.classifiers` 两个字段，并补一条"手写解析与 `tomllib` 逐字段一致"的判据（3.11+ 跑）。

**验收**：3.12 全套绿；有 3.10 解释器时跑 `tests/test_license_posture.py` 绿（没有就记名，不谎报）。

### P0-3 文档锚点门

**判据**：`test_the_whole_corpus_is_clean_even_without_the_upstream_tree` 先红（已红）；`docs_anchor_check.py` exit 1。

**实施**（已在本机副本上验证，改完这三份文档即 exit 0）：

1. 23 处以 `backend/agent_core/` 为前缀、带 `#CancellationToken` 的符号锚点 → 改成点分模块 `backend.agent_core.cancellation` 加同名符号（模块别名今天仍可 import；实测解析到 `yanxu_harness/core/cancellation.py`，不是死引用）；
2. 2 处只写文件名的同类锚点（`v0.6.0-p01-port-matrix.md:2594`）同样改；
3. 纯路径写法（无符号）也一并换成点分模块；
4. `docs/implementation/standalone-harness-adoption-progress.md:389` 的 `test_an_orphaned_running_child_is_requeued_after_the_grace_period` → `test_an_orphaned_running_child_is_reclaimed_with_a_new_attempt`；
5. 两份 0.6.0 记录头部各加一句说明：core 已由 `yanxu_harness` wheel 提供，点分模块名是**可 import 的实时锚点**，不再按仓库文件量。

**不要**用"加 `锚点基准：<commit>`"：实测会让上游 TS 路径不再走上游树，缺陷 27 → **803**。

**验收**：`docs_anchor_check.py` exit 0（本轮在受影响的三份文档上实测：1,010 格 / OK 756 / 无从判断 248 / 上游未 vendored 4 / 多处同名 2；全语料门槛由 `tests/test_docs_anchor_check.py` 守）；`pytest tests/test_docs_anchor_check.py` 绿（含 `test_the_pin_lives_outside_the_tree_it_verifies`）。

### P0-4 三处守卫登记 + golden + 夹具 provenance

| 子项 | 实施 | 判据先红 |
| --- | --- | --- |
| `story_state_changes` | 若选 A：加进 `backend/story_entry_tombstones.py#_RESTORE_ORDER["entity"]`（`entities` 之后） | 删实体 → 粘回 → 变更流水行数一致 |
| `stage_story_changeset` | 若选 A：`scripts/ta01_write_gateway_audit.py#STAGING_EXEMPTIONS` 加理由 | `report["uncovered"] == []` |
| `entity_state` | `tests/test_story_material_association_projection.py#TIMELINE_KEYS` 加 `entity_state`（并断言它只在该出现时出现） | 现有用例绿 |
| commit-restore golden | `COMMIT_PROTOCOL_CAPTURE=1` 重抓，diff 只允许 `state_changes`、`time_settings` 两个键（已实测：其余行为键逐字一致） | 抓到的 JSON 与旧 golden 的差集只有这两个 |
| 夹具 provenance（#17） | 把原件里的旧仓库绝对路径归一（或按当前机器重采）后重跑 `scripts/prepare_commit_fixtures.py`；清理版若有字节变化就按规则同时改 `PINNED_CLEANED_SHA256` 并写明原因 | 重新生成的 116 个已钉文件与 `fixtures-for-commit` 一致，或差异逐条有解释 |

> 边界：`story_state_changes.effective_position_id` 外键指向 `story_positions`（实测三列：`story_positions` / `entities` / `projects`）。实体删除不会删时点，所以正常路径可粘回；**若时点本身已被删**，粘回会撞外键 —— 那是"快照指向已不存在的父"，按既有口径记 `missing` 而不是静默丢行。

**验收**：`.venv/bin/python -m pytest -q tests/test_story_tombstone_lifecycle.py tests/test_ta01_write_gateway_audit.py tests/test_story_material_association_projection.py tests/test_story_commit_protocol_split.py`

### P0-5 契约漂移（12 条：品牌 2、文案 2、事件 4、异步 4）

原则：**先判定"产品有意变了"还是"测试没跟"，再改测试**；每条改动在提交说明里写一句为什么。

| 子项 | 实施 |
| --- | --- |
| 品牌 UA（#6、#15） | 断言改 `Yanxu/`；同时确认 `http-referer: https://storyide.local` 是有意保留的稳定标识，不是漏改 |
| 错误文案（#3、#10） | 断言改 `different payload`；在用例里断言**语义**（"同一 request_id 不同载荷必须拒"），不去钉整句 |
| 事件序列（#8、#9、#22） | 把 `context_dispatched` 加进期望序列；用例要表达的仍是"plan 先于模型事件 / 写工具在批准前不派发"，不是逐字快照 |
| 异步回合（#4、#5、#11、#14） | #4 把桩从 `_schedule_turn` 换到执行器（让回合真的建出来）；#5、#11 用 `tests/conftest.py#wait_for_submitted_turn`；#14 用 `submitted_turn` 取回合 |
| 模型目录（#16） | `context_window_source` 白名单加 `deepseek-docs`（`backend/model_catalog.py:64` 的真实来源标签） |

**验收**：这 12 条逐个绿；`pytest -q tests/test_agent_contracts.py tests/test_agent_planning.py tests/test_agent_rebuild.py tests/test_run_turn_phases.py tests/test_agent_tasks.py tests/test_ai_providers.py tests/test_agent_session_metadata.py`。

### P0-6 上下文 pin 诊断（#12、#13、#18）

**判据（先红）**：新建 `tests/test_agent_pinned_source_fallback.py` 一条，直接钉住实测形状：

```python
preview = service.preview_context(..., context={"source_ids": [f"entity:{place['id']}"], ...})
if 决策 == "A":
    assert preview["pins"]["resolved"] == [f"entity:{place['id']}"]
    assert any(row["source_id"] == f"entity:{place['id']}" and row["selected"] for row in preview["manifest"])
    # 摘要确实进了包，且标了 via
else:
    assert preview["pins"]["refused"] == [{"source_id": ..., "reason": "story_entry_missing_or_stale"}]
```

**实施（选 A 时）**：`backend/context_builder.py` 的 pin 分支，在 `_entity_markdown_entry_source` 返回 `None` 时回退到已发现的摘要行（`merged[source_id]`）。**不要改 `pins.resolved` 的类型**（前端 `frontend/src/services/agent.ts:119` 已经按 `string[]` 消费），改为**加一个并发字段** `pins.resolved_via: {"entity:…": "entry" | "summary_fallback"}`，老客户端无感；`StoryPanel` / Composer 的 @ 提示按它显示"已按摘要固定"。

```json
{"pins": {"resolved": ["entity:ent_…"], "resolved_via": {"entity:ent_…": "summary_fallback"}, "refused": []}}
```

**调查（选 B 或 A 都要做）**：确认 #18 的 `fixed_source_ids` 走的不是同一条 pin 分支（`context_prep.py`），若是同一根因就在同一片里收；若不是，单列一条"必需项被预算挤掉"的判据。

**验收**：三条用例绿 + 新判据绿；`tests/test_context_prep_fixture.py` 的 500 条夹具仍产生 `omitted > 0`（说明判据没被架空）。

### P0-6b 事件重放幂等（#1）

**现状**：同一 `tool_call_id` 重放时 `tool_finished` 从 2 行变 3 行。事件表是 append-only 账本，重复行会让"一次调用"在下游被读成两次（Timeline、用量、审计都按行数算）。

**判定顺序**：
1. 先看重复行是否来自宿主自己的 `record_*`（`backend/agent_store.py` 的写入点）—— 若是，按 `(turn_id, tool_call_id, kind)` 幂等去重，属**真缺陷**；
2. 若来自 harness wheel 的 `core` 事件流，宿主侧在落库前按同一键去重（并记 `deduped_events` 计数，不静默丢）；
3. 只有当"账本语义就是每次重放都追加一行"被作者确认时，才改测试断言 —— 且要在用例里写明"行数不再代表调用次数"。

**验收**：该用例绿；另加一条"重放两次仍只有一行 `tool_finished`、且 `deduped_events` 如实计数"的判据。**时限**：2h 内定不了性就记名转 P1 之后，不硬改。

### P0-7 v6 升级夹具

现状：合成 v6 库靠"从当前库 DROP 掉新东西"，而 `agent_v2_context_compressions` 被 DROP 后，v17 的 `backfill_context_compression_revisions` 找不到表 —— 不是一行能补的。

**实施（2026-12-02 改定，已落地）**：不做"从 v6 时代源码再生成一份二进制夹具"，而是把合成方式从**枚举式 DROP** 换成**白名单式拆表**：

1. 在测试里写下 v6 已有的表集合（17 张：schema_meta/sessions/turns/attempts/events/artifacts/tasks 族/interactions/operations/checkpoints）；
2. 拆表期间 `PRAGMA foreign_keys = OFF`，把其余 `agent_v2_*` **整表**拆掉，最后再拆 v7 才有的四列（`parent_artifact_id`/`applied_result_json`/`retry_of_attempt_id`/`usage_json`）；
3. 于是"v6 之后新增的表"再也不用逐条登记 —— 原来每加一张表就漏一张（实测先漏 compression revisions、再漏 submissions、再漏 child/tool/MCP 表），preflight 每次都在正确地拒绝一份自相矛盾的输入，迁移链根本跑不到。

**为什么不生成真 v6 文件**：那需要回到 `293d8735^` 的树里跑当时的代码，产出与今天 deps 兼容的 100KB 二进制，且它同样会在下一次 schema 变更后腐烂；白名单式的合成随代码自动覆盖新表，且判据仍由 preflight + 迁移链把关。

**验收**：用例绿；夹具 digest 与 pin 一致；测试不写真实 vault。

**不做**：为了让这条变绿去改 preflight 的拒绝逻辑 —— 那道拒绝是对的。

### P0 工期

| 任务 | 估算 |
| --- | --- |
| P0-0 棘轮 | 2h |
| P0-1 + P0-2 | 1.5h |
| P0-3 文档锚点 | 1.5h |
| P0-4 守卫登记 | 2h |
| P0-5 契约漂移 | 3h |
| P0-6 pin 判定与实施 | 4h（含 A/B 分支） |
| P0-6b 事件重放 | 2h（超时就记名转出） |
| P0-7 v6 夹具 | 3h |
| 合计 | **约 2.5 人日** |

## 4. P1：发布合规 + 授权（两周）

### P1-1 授权核心（T01/T02）

**文件**：`backend/licensing.py`（新）、`backend/http/routers/licenses.py`（新，或并入 system）、`tests/test_licensing.py`（新）。

**判据（先红，6 条）**：合法签名 → `active`；篡改 payload → `invalid`；截断/非 JSON → `invalid`；未知字段 → `invalid`；公钥不匹配 → `invalid`；文件缺失 → `none`。
**再加 3 条**：`/api/license` 不返回 `sig`；`/api/config.licenseState` 与之一致；读 license 不碰 vault（`vaultguard` clean）。

**实施**：
- Ed25519 用 `cryptography`（已是依赖，`requirements.txt:14`），不新增包；
- 文件位置复用 `backend/remote/token_store.py#identity_store_path` 的**平台根**，但放在根下 `license.json`（不嵌 `identity/`）：Linux `~/.config/storyide/license.json`、macOS `~/Library/Application Support/StoryIDE/license.json`、Windows `%APPDATA%/StoryIDE/license.json`，`0600`；
- payload 规范化：`json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()` 之后验签，签名 `base64url` 无 padding；
- `LICENSE_FEATURES = ("agent.plans","agent.child_runs","agent.long_tasks","agent.memory","retrieval.local_rag","tools.mcp","knowledge.cross_project")`；
- 公钥作为模块常量（`_PUBLIC_KEY_HEX`），测试用临时密钥对 monkeypatch；
- **`invalid` 显示"授权文件无法验证"，绝不显示"已过期"**；`none` 是免费档，不报错。

**验收**：`pytest -q tests/test_licensing.py`；`GET /api/license` 三态各一条。

### P1-2 能力闸门（T03）——先关后开

**关键顺序**：T03 的所有闸门受 `config.licensing.enforce` 控制，**默认 false**，即：代码合入后行为零变化；作者装好自己的买断 license 后再翻 true。这样不会在实现期把作者每天在用的 RAG/MCP/计划断掉。

**判据（先红，每能力 1 条 403 + 1 条买断后 200 + 1 条免费档回归）**：

| 能力 | 唯一权威闸门（建议） | 覆盖入口 |
| --- | --- | --- |
| `agent.plans` | `backend/agent_plan_capability.py`（已有 config 判定的同一处） | `/api/projects/{p}/agent/plans/*`、`schedule_plan` 工具、slash |
| `agent.child_runs` | `backend/agent_child_runner.py` 入口 | child 路由 + 工具 |
| `agent.long_tasks` | `backend/agent_task_service.py` 入口 | 任务路由 + 工具 |
| `agent.memory` | `backend/agent_memory.py` 入口 | 记忆路由 + 工具 |
| `retrieval.local_rag` | `backend/story_rag_index_service.py` / `story_rag.py` | 索引刷新/检索路由 + 工具 |
| `tools.mcp` | `backend/plugin_host.py` / `mcp_settings.py` | MCP 路由 + 工具 |
| `knowledge.cross_project` | `backend/knowledge_mount.py` | 知识挂载路由 |

**响应契约**：`403 {"detail": {"code": "license_required", "capability": "agent.plans", "message": "…"}}` —— 沿用既有 `project_not_found` 一类 code 的写法。

**配置语义（需裁定，见 §8-4）**：许可证生效时，`agent_plans_enabled` 这类默认关闭的开关如何自开。

**验收**：`pytest -q tests/test_license_gates.py`；关 `enforce` 时全量套件与今天一致（逐条同名单）。

### P1-3 前端能力态（T04）

**文件**：`frontend/src/services/license.ts`、`frontend/src/state/license.ts`（Provider）、`frontend/src/features/settings/LicensePanel.tsx`。

**判据（组件测试）**：无授权 → 入口可见但禁用，点击打开升级面板并说明解锁什么；有授权 → 可点；`invalid` → 单独文案"授权文件无法验证"，不渲染"过期"；免费档已有数据（历史会话/索引）照常可读。

**入口**：计划面板、任务面板、记忆设置、检索设置、MCP 设置、跨项目知识入口；`AboutPanel` 加"授权状态/导入/替换/清除"。

**验收**：`npm --prefix frontend test`；浏览器门加 2 条（锁定态与升级面板各 1）。

### P1-4 CLI 与桌面（T05/T06）

- `scripts/issue_license.py`：`--generate-keypair --out <路径>`（私钥 0600、打印公钥）、`--payload`（JSON 文件）→ 写 license；私钥路径必须显式传入，**不进 argparse 默认值**；
- 桌面：`desktop/scripts/smoke-sidecar.py` 增 `/api/license` 与 license 文件路径断言；首页无授权不阻断；设置页显示状态；
- 判据：签出的文件 T01 能验；桌面 node:test 1 条 + packaged smoke 1 条。

**验收**：`.venv/bin/python scripts/issue_license.py --generate-keypair --out /tmp/k.pem` → 用测试公钥验签通过；`npm --prefix desktop test`。

### P1-5 安装包第三方 notices（合规，必做）

**现状**：`desktop/sidecar/yanxu-sidecar.spec` 的 `datas` 只有 dist/themes/locales/plugins/skills/config/VERSION；`desktop/forge.config.js#extraResource` 只有 sidecar。**Dockerfile 已经 COPY `docs/licenses`，桌面两处都没有。**

**实施**：
1. spec 加 `datas += [(str(REPO_ROOT / "docs" / "licenses"), "docs/licenses")]`；
2. 新增 `GET /api/licenses`（列表）与 `GET /api/licenses/{name}`（只允许 `docs/licenses` 下的普通文件，白名单正则，禁止 `..`；`text/plain; charset=utf-8`）；
3. `AboutPanel.tsx` 列出许可全文链接（浏览器与桌面同一入口）；
4. `desktop/scripts/smoke-sidecar.py` 增 `/api/licenses` 200 + 至少一个文件名；
5. 判据：后端 3 条（列表/取文件/穿越 404）、前端 1 条、桌面 smoke 1 条；
6. **顺带核对清单时效**：`docs/licenses/` 里还留着 `pydantic-ai-slim-2.43.0.md`，而 P10 已把它从依赖中移除（`pyproject.toml` 注释自证）。处理方式二选一并写进 README：移进 `docs/licenses/historical/` 并在索引里说明"旧版本曾分发"，或直接删掉并在 `docs/licenses/README.md` 记一句"0.6.0 起不再随包"。**不要**在没核对的情况下把清单当成当前依赖闭包。

**验收**：`python desktop/scripts/smoke-sidecar.py`；`npm --prefix frontend run build && npm --prefix desktop test`。

### P1-6 备份保留策略

**实施**（`backend/story_backup.py`）：
- `prune_story_backups(store, notes_root, *, keep=14, max_total_bytes=…)`：只考虑 `auto-*.zip`；按 mtime 新→旧；先删旧的，直到份数与总量都满足；**永不删最新一份**；删前校验 zip 内 `manifest.json` 可读，坏 zip 跳过并记日志；
- 在 `ensure_fresh_backup` 成功之后调用；prune 失败只记日志，不让启动失败（与既有 `ensure_fresh_backup` 同规矩）；
- 所有删除都限制在 `backup_directory` 内，符号链接不跟随。

**判据（先红，5 条）**：保留 N 份；总量超限删最旧；不删最新；不删手动备份/非 `auto-*`；坏 zip 不删且不抛。

**验收**：`pytest -q tests/test_backup_freshness.py tests/test_backup_retention.py`；真实 vault 只读验证（打印计划删除清单，不真删）。

### P1-7 真实 Provider canary + 签名/Windows（作者门）

- **canary**：`STORYIDE_PROVIDER_CANARY=1 STORYIDE_CANARY_API_KEY_FILE=<0600 文件> .venv/bin/python scripts/p10_provider_canary.py --provider <p> --model <m>`，报告写 `docs/implementation/canary/p10-provider-canary.json`。现有报告是 10-30 的 401；没有新报告就记"环境阻塞"，**不许用桩代替**。
- **签名/公证**：`forge.config.js` 增加 `osxSign`/`osxNotarize` 钩子（凭证走环境变量，缺失时明确报"未签名"，绝不假装签过）；`desktop-installers.yml` 在 `windows-latest` 真跑一次 `workflow_dispatch`，收 `YanxuStorySetup.exe` + `artifact-manifest.json`。
- **验收**：canary 报告 `verdict` 非 error（或记名阻塞）；Windows 产物存在且 manifest `signed=false` 写得清楚。

### P1 工期

| 任务 | 估算 |
| --- | --- |
| P1-1 授权核心 | 1.5d |
| P1-2 能力闸门 | 2d |
| P1-3 前端 | 2d |
| P1-4 CLI/桌面 | 1d |
| P1-5 notices | 1d |
| P1-6 备份保留 | 0.5d |
| P1-7 canary + 签名/Windows | 1d（其中签名与 Windows 依赖作者凭证） |
| 合计 | **约 8–9 人日** |

## 5. 顺序与依赖

```text
P0-0 棘轮
  └─ P0-1 P0-2 P0-3（互不依赖，可并行）
       └─ P0-4（需 §8-2/§8-3 裁定）
       └─ P0-5（纯测试缝，可并行）
            └─ P0-6（需 §8-1 裁定）
            └─ P0-6b（独立，可并行）
                 └─ P0-7
P1-1（授权核心，默认零行为变化）
  └─ P1-2（闸门，enforce=false 合入）
       └─ P1-3（前端能力态）
            └─ P1-4（CLI/桌面）
P1-5 / P1-6 可与 P1-1 并行（互不依赖）
P1-7 最后做（需要作者凭证）
```

## 6. 总验收命令

```bash
# P0 之后
.venv/bin/python -m pytest -q                      # 只剩名单条目（xfailed），退出 0
.venv/bin/python scripts/docs_anchor_check.py      # exit 0
.venv/bin/python scripts/p01_vendor_reference.py --verify   # exit 0
.venv/bin/python -m ruff check backend
npm --prefix frontend test && npm --prefix frontend run build

# P1 之后（在 P0 基础上）
.venv/bin/python -m pytest -q tests/test_licensing.py tests/test_license_gates.py tests/test_backup_retention.py
npm --prefix frontend test && npm --prefix frontend run test:browser
npm --prefix desktop test
python desktop/scripts/build-sidecar.py --clean && python desktop/scripts/smoke-sidecar.py
STORYIDE_PROVIDER_CANARY=1 STORYIDE_CANARY_API_KEY_FILE=<key> .venv/bin/python scripts/p10_provider_canary.py
```

## 7. 风险与回退

| 风险 | 处理 |
| --- | --- |
| 棘轮变成新的"藏红" | 严格 `XPASS` 强制删名单；`STORYIDE_IGNORE_KNOWN_RED=1` 可随时看全红；名单每行带日期与任务号 |
| 改测试被读成"放水" | 每条测试改动必须在提交说明与计划表里写"为什么是产品变了"；事件序列类断言改成语义断言，不钉整句 |
| P1-2 闸门误伤作者日常 | `licensing.enforce` 默认 false；先在作者的临时 vault 上开 true 跑一遍全量，再开真实 vault |
| pin 回退摘要被读成"降级" | `pins.resolved` 带 `via`，界面明示；作者可随时把资料同步成 Markdown 条目换回全文 |
| notices 路由成为目录穿越入口 | 白名单文件名 + `Path.resolve()` 后必须仍在 `docs/licenses` 下；含 `..`、绝对路径、软链一律 404 |
| 签名/公证无凭证 | 钩子缺失时明确报"unsigned"，不把 ad-hoc 说成已签名 |

## 8. 语义裁定（2026-12-02 作者授权本会话代裁，四项全选 A）

1. **pin 语义**：**A 回退摘要**。没有正典 Markdown 条目时，用实体摘要作为 pin 内容，并在 `pins` 里**新增** `resolved_via: {source_id: "entry"|"summary_fallback"}`；`resolved` 仍是 `string[]`（前端 `frontend/src/services/agent.ts:119` 已按此消费，不改类型）。界面在 @ 提示里显示"已按摘要固定"。
2. **`story_state_changes`**：**A 随记录复活**。进 `_RESTORE_ORDER["entity"]`（`entities` 之后）；时点已被删时按既有口径记 `missing`，不静默丢行。
3. **`stage_story_changeset`**：**A 登记候选豁免**。理由写"candidate staging is non-canonical; pending proposal carries its own operation_id idempotency key"，与 `stage_material_change` 同族。
4. **授权开启**：**A 许可证生效即视为开启** `agent.plans` 等默认关闭能力；`config.storage.<cap>_enabled` 显式写 `false` 仍是硬关（三态：未写 → 由 license 决定；`false` → 关；`true` → 开）。**注意**：这一条在 P1-2 实现，且整个闸门受 `licensing.enforce`（默认 false）控制，所以合入当天不改变任何现有行为。

## 9. 不做 / 边界

- 不做订阅、云托管、公网发布、同步、支付、自动更新（更新需要发布宿主，另立项）。
- 不为了让数变绿去改 preflight 的拒绝逻辑、不 deselect/ignore 测试、不加 `--continue-on-collection-errors`。
- P1-7 的签名与 Windows 真机验证需要作者凭证与机器，未完成按"环境阻塞"记名，不算通过。
- 本计划不重写 `docs/DEVELOPMENT.md` / `docs/FUTURE_WORK.md` 的过期索引；那是另一件独立的小任务。

## 10. 实施记录（P0，2026-12-02）

按 §8 的四项 A 裁定执行。**26 条 → 0**，三道门全绿；已知红名单现在是空的（机制保留）。

**终验（2026-12-02，稳定树、全新 `PYTHONPYCACHEPREFIX`）**：

```text
.venv/bin/python -m pytest -q   →  5666 passed, 20 skipped, 1 xfailed, 0 failed  (10:34)
                                  （名单已空；那 1 xfailed 是既有的 strict-xfail，与本计划无关）
scripts/docs_anchor_check.py    →  exit 0（3,055 格）
scripts/p01_vendor_reference.py --verify → exit 0（11 文件 / 167,141 字节）
ruff check backend               →  All checks passed
```

**过程中踩到的一个坑（记名）**：第一次全量跑在 63% 处冒出 4 条 `*_freshness/staleness` 红 —— 因为我在跑的同时改了 `backend/agent_store.py`，代码摘要门读到了「磁盘比进程新」。树稳定后同样 4 条立刻转绿。教训与变异电池同一条：**跑全量期间不要改后端源码**。

| 任务 | 改动 | 证据 |
| --- | --- | --- |
| P0-0 棘轮 | 新增 `tests/known_failures.txt`（26 行起）、`tests/conftest.py` 的 `pytest_collection_modifyitems`、`tests/test_known_failures_manifest.py`；`STORYIDE_IGNORE_KNOWN_RED` 开关 | 26 条 xfailed / exit 0；`STORYIDE_IGNORE_KNOWN_RED=1` 仍 26 failed；原型另测过 setup 级错误也被 xfail 接住、变绿即 XPASS 硬红 |
| P0-1 死路径 | `scripts/p01_vendor_reference.py` 的 `REPO` 改为 `Path(__file__).resolve().parents[1]` | `--verify` exit 0：11 文件、合计 167,141 字节 |
| P0-2 3.10 | `tests/test_license_posture.py` 改动态 loader + 最小解析，并加"与 `tomllib` 逐字段一致"的对账判据 | `test_no_unguarded_tomllib_import_left_in_the_repo` 绿；许可守卫全绿（当前为 `tests/test_license_posture.py` 的 AGPL 守卫） |
| P0-3 文档锚点 | 23+2 处 `backend/agent_core/cancellation.py` 锚点改点分模块、1 处改名符号、2 份记录头部加说明 | `docs_anchor_check.py` exit 0：**3,055 格 / OK 2,200 / 无从判断 795 / 上游未 vendored 53 / 多处同名 7**；`test_the_whole_corpus_is_clean_even_without_the_upstream_tree` 绿 |
| P0-4 守卫登记 | `story_state_changes` 进 `_RESTORE_ORDER["entity"]` + 快照查询；`stage_story_changeset` 进 `STAGING_EXEMPTIONS`；`TIMELINE_KEYS` 加 `entity_state`；commit golden 重抓 | 新增 `test_pasting_back_restores_the_records_field_change_history`（先红后绿）；矩阵/审计/投影/协议 4 个文件绿 |
| P0-5 契约漂移 | 12 条：UA 2、错误文案 2、事件序列 3、异步 4、模型目录 1；`wait_for_submission` 新 helper | 逐条绿；事件断言改成"计划先于真正要做的事"，不再钉逐字快照 |
| P0-6 pin | 无正典条目时回退摘要，`pins` 新增 `resolved_via`（`resolved` 保持 `string[]`） | 3 条绿；`pins: {resolved:[…], resolved_via:{…:"summary_fallback"}}` 实测 |
| P0-6b 重放 | `AgentStore.append_event` 对 `(turn, run, attempt, tool_call_id)` 的 `tool_finished` 去重（`json_extract` + `ORDER BY sequence LIMIT 1`；换 attempt 的重试仍留行） | 重放用例绿；同一 tool_call_id 不再产生第 3 行 |
| P0-7 v6 夹具 | 改用**白名单拆表**（v6 已有的 17 张留下，其余 `agent_v2_*` 整表拆掉，FK 临时关闭），不再枚举式 DROP | 用例绿；迁移链真的跑到 `AGENT_SCHEMA_VERSION` |

### 夹具 provenance（原 #17）：不是"留着不修"，是换了个正确修法

原件（`docs/implementation/fixtures/`，不入库）里嵌着改名前的仓库根 `<REPO>`。
不把旧路径当**历史根**识别，变换就只能在旧目录名下复现；而把原件里的旧路径手改成当前路径再跑，
等于让"清理版由原件确定性产出"自我证明。

做的两件事：

1. `scripts/prepare_commit_fixtures.py` 新增 `LEGACY_REPO_ROOTS`，变换把历史根也归一成 `<REPO>`。
   先做过对照：把 `REPO` 指到旧路径时，**113 份带 provenance 的原件逐份变换与清理版完全一致**（0 差异）；
2. 原件树里还有采集脚本第二次落盘的 `p01-perf/docs/implementation/fixtures/…`（118 份）——
   它们不是采集输入、也没有对应的清理版。变换与确定性判据都按 `IGNORED_ORIGINAL_PREFIXES` 跳过，
   两边共用同一个常量，不各写一份。

结果：`tests/test_commit_fixture_integrity.py` **11 passed / 1 skipped**。那条 skip 是判据自己写的
「本机这份原始采集的 provenance 与提交副本不同，不能当同一输入重跑」（`p01-perf/p10-install-start.json`），
是**设计好的**状态，不是红；哪天作者要在本机重采，它会自己跑起来。


## 11. P1 实施记录

### T01/T02 授权核心（2026-12-03，完成）

- **新增** `backend/licensing.py`：`LICENSE_FEATURES` 七项；`license_path()`（用户配置目录，平台根与
  `backend/remote/token_store.py` 同一套，可用 `STORYIDE_LICENSE_FILE` 覆盖）；`canonical_payload()`
  （`sort_keys + separators + ensure_ascii=False`）；`license_status()` 三态；`license_summary()`。
- **签名口径**：`base64url(ed25519(canonical))`，无 padding；payload 严格白名单，未知字段 / 未知能力 /
  未知档位一律 `invalid`；`invalid` 的 reason 是 `bad_json|bad_schema|product|plan|features|signature|no_public_key|unreadable`，
  **没有"过期"这一档**（买断无到期）。
- **公钥默认留空**：`_PUBLIC_KEY_HEX = ""` 时任何 license 都 `invalid/no_public_key` —— 不拿开发密钥冒充发布密钥；
  发布前用 T05 的 CLI 生成并粘入。
- **HTTP**：`GET /api/license`（不含 `sig`）；`/api/config` 增 `licenseState` / `licensePlan`。
- **判据**：`tests/test_licensing.py` **13 passed**（三态、篡改、截断/非 JSON、未知字段、未知能力/档位、
  换签名者、未配置公钥、`features=["all"]`、文件位置、HTTP 不泄露签名、`/api/config` 一致、invalid 降级）。
- **行为边界**：未装授权 = 免费档；**T03 之前没有任何闸门**，所以现状行为零变化。
- 回归：`tests/test_licensing.py + test_backend_bootstrap.py + test_static_cache_gates.py +
  test_frontend_api_paths.py` **57 passed**；`ruff check backend` 全绿。

**下一步**：T03 能力闸门（`config.licensing.enforce` 默认 false；七个能力各一条权威闸门 +
403 `license_required` + 买断后 200 + 免费档回归），随后 T04 前端能力态。


### T03 能力闸门（2026-12-03，完成）

- **新增** `backend/licensing_gate.py`：`ROUTE_FEATURES`（路线表）、`TOOL_FEATURES`（工具表）、
  `enforce_enabled()`、`active_features()`、`capability_denied()`、`denial_detail()`、
  `capability_for_tool()`（`mcp.` 前缀兜底）、`feature_for_path()`、`require_capability()`、
  `LicenseGateMiddleware`（纯 ASGI，非匹配路径原样放行）。
- **配置**：`licensing.enforce` 默认 false（`_validate_and_default` 里做布尔归一，`config.yaml` 也写出来）；
  没有这个开关，"先合代码、再发 license"没法分两步走。
- **执行面**：HTTP 走中间件（一处路线表，加路由只改一处）；工具走
  `AgentToolRegistry._invoke_definition` 唯一网关，**在参数校验与授权判定之前**挡 ——
  免费档缺的是"这项能力"，不是"参数写错了"或"这次没批"。
- **计划三态（裁定 A）**：`plan_capability_config_enabled` 在键**未写**时，若闸门开启且 license
  解锁 `agent.plans` 则视为开启；**显式 false 仍是硬关**；闸门关闭时保持旧默认（关）。
- **知识库**今天没有 HTTP 入口（只有 `open_story_knowledge` 工具），所以只在工具表里登记。
- **判据**：`tests/test_license_gates.py` **14 passed** —— 路线表一一对应、默认不生效、
  六个能力入口逐个 403 + code、`/api/config` 基础面照常 200、license 只开它列出的能力、
  计划三态、工具网关先挡且 `enforce=false` 时不挡。
- 回归：`licensing + gates + planning + tasks + memory + bootstrap` **146 passed**；`ruff` 全绿。
- 全量首跑的两条红都是**预期内的契约变化**：系统 router 组多了 `/license`（已更新判据）、
  `Dockerfile` 复制 `backend` 时新文件还没进 git（提交后即消失，见 `test_release_paths`）。
- **终验**：`.venv/bin/python -m pytest -q` → **5693 passed, 20 skipped, 1 xfailed, 0 failed**（11:03）；
  `ruff check backend` 全绿。


### T04 前端能力态（2026-12-03，完成）

- **后端补一格**：`/api/config` 增 `licenseEnforced`（前端必须知道闸门开没开；关着时任何入口都不许显示成"已锁定"）。
- **前端结构**：`services/license.ts`（类型化 `/api/license`）、`state/licensing.ts`（zustand：`hydrate/reload` +
  `useCapability`）、`components/licensing/CapabilityNotice.tsx`（`CapabilityNotice` / `CapabilityGate`）、
  `features/settings/LicensePanel.tsx`、`features/agent/ChapterTaskPanelGate.tsx`。
- **Hydrate**：`App` 在 `/api/config` 就绪后调用 `hydrate(config.licenseEnforced === true)`；闸门关着时**不发**
  `/api/license` 请求。
- **已接闸门的入口**：计划面板（`AgentWorkspace`）、本章任务面板（`Composer` → 专用 Gate 组件）、
  MCP 设置（`SettingsPanel`）、知识检索设置（`SettingsPage`）、关于页的授权区块（`AboutPanel`）。
  记忆与跨项目知识**今天没有 UI 入口**（只有工具/后端面），记录在此，不假装有开关。
- **文案纪律**：三态严格区分「免费档 / 已授权 / 授权文件无法验证」；读取失败单独一条，不冒充"没有授权"；
  **"过期"这个词不出现在界面里**。授权文件位置与"不进 vault/备份/导出"写在面板里。
- **顺带修**：`AboutPanel` 的许可文案已随 2026-12-16 的 `AGPL-3.0-or-later` 切换更新为「本软件许可」、项目源码链接与第三方 notices（见 `docs/implementation/rebuild-progress.md`）。
- **判据**：新增前端 13 条（store 6 / LicensePanel 4 / CapabilityNotice 3）；`LicensePanel` 的四态与
  "绝不说过期"都有断言。`npm --prefix frontend test` **196 文件 / 2055 用例全过**；`typecheck`、`build`、
  `lint`（0 error / 34 warning）通过。
- **浏览器门**：新增 `browser-tests/license-lock.spec.ts` 3 条（未授权锁知识检索、有效授权解锁并显示持有人、
  invalid 说原因不说过期），用改写 `/api/config` + `/api/license` 只读响应的方式在真后端上跑。
  全套浏览器门 **374 passed / 0 failed**（16.7min，含这 3 条）。首版被"临时 vault 的初始化弹窗"挡住 ——
  用既有 `ensureExistingStoryWorkspace` 修掉，并记名：新 spec 必须自己认领项目，别依赖字母序。
  另踩到 `dist-staleness` 门：改完 src 注释后没重建，浏览器门直接拒绝跑 —— 这是它该做的事，
  重跑前 `npm --prefix frontend run build` 即可。
- **守卫适配**：`Composer` 有行数上限（2584），把闸门收进 `ChapterTaskPanelGate` 后仍是 2583 行；
  `CapabilityNotice` 初版用了色板里没有的 `bg-surface-2`，token guard 抓到后改为 `bg-surface`。
- 全量后端首跑 5691 passed + 2 条预期红（系统路由/未入库新文件），修完后逐条转绿。


### T05 签发 CLI（2026-12-03，完成）

- **新增** `scripts/issue_license.py`：`--generate-keypair`（私钥 0600、最后一行打印公钥 hex）、
  `--private-key`（无默认、不读环境变量）、`--holder/--license-id/--features`（逗号或 `all`）、
  `--issued-at/--nonce`、`--verify <file> --public-key <hex>`。
- **canonical 只有一份**：直接 import `backend.licensing.canonical_payload`；签名 `base64url` 无 padding。
- **拒绝而不是将就**：私钥文件权限不是 `0600`、未知能力、`all` 与显式能力混写、缺必填项 → 不落盘；
  退出码 2 = 用法/私钥配置，3 = 内容或签名不合法。
- **判据**：`tests/test_issue_license.py` **8 passed**（密钥权限、签出的文件能被产品端验、未知能力不落盘、
  `all` 展开、CLI 必须显式 `--private-key`、CLI 签名+复核+篡改拒绝、未知能力退出码 3）。
- 踩到仓库自己的守卫：脚本打印中文必须自行 pin stdout 编码（`test_release_paths` 抓到），已按既有写法补上。

### P1-5 安装包第三方 notices（完成）

- **后端**：`backend/http/routers/licenses.py` —— `GET /api/licenses`（列表）与 `GET /api/licenses/{name}`
  （纯文本）；只从 `resource_root()/docs/licenses` 读，文件名白名单 + `resolve()` 后必须仍在目录内；
  目录缺失返回空表（未安装分发的树里是正常状态）。
- **打包**：`desktop/sidecar/yanxu-sidecar.spec` 的 `datas` 增加 `docs/licenses`；
  构建后实测 `_internal/docs/licenses/` 有 3 份全文。
- **桌面 smoke**：新增 `/api/license`（三态之一）与 `/api/licenses`（非空 + 能取到第一份）两项检查；
  实跑 `smoke: 3 third-party notices served` / `smoke: ok`。
- **界面**：`services/licenses.ts` + `ThirdPartyNotices`（关于页）；只链接到原文，不在前端内置摘要。
- **判据**：后端 `tests/test_licenses_endpoint.py` **5 passed**（列表、单文件、404/穿越、缺目录空表、
  解析器拒绝点文件名）；前端 `ThirdPartyNotices.test.tsx` 3 条；桌面 `packaging-contract`
  增一条"sidecar 必须随附 docs/licenses"。

### T06 桌面接入（完成，边界记名）

- `/api/license` 与 `/api/licenses` 在冻结 sidecar 里都能用（smoke 实测，含首次启动无授权不阻断：
  state=none 且 `/health` healthy）。
- 设置页授权区块在桌面与浏览器同一份前端里，无需单独实现。
- 边界：**Electron `package` 与签名/公证未跑**（作者门）；本轮证据是"冻结 sidecar + 资源目录"这一层，
  不是安装包层。

### P1-6 备份保留策略（完成）

- `backend/story_backup.py` 新增 `prune_story_backups(store, notes_root, *, keep=14, max_total_bytes=10GiB)`：
  只碰 `auto-*.zip`；份数优先；总量超限继续从最旧删但**永不删最新一份**；坏 zip 跳过并在 `skipped` 里报名；
  删除失败只记日志。`ensure_fresh_backup` 在备份**成功之后**调用它，清理失败不把"备份成功"降级。
- **判据**：`tests/test_backup_retention.py` **6 passed**（份数、总量、手动备份与杂项不动、坏 zip、
  空目录 no-op、备份成功后确实调用 prune）。
- 现状：真实 vault 的 `backups/` 仍是 1.1GB；下一次启动会按新策略清理 `auto-*`（历史手动备份不动）。


### P1 终验（2026-12-03）

| 门 | 结果 |
| --- | --- |
| `.venv/bin/python -m pytest -q` | **5712 passed / 20 skipped / 1 xfailed / 0 failed**（11:04） |
| `npm --prefix frontend test` | **197 文件 / 2058 用例** |
| `npm --prefix frontend run test:browser` | **374 passed / 0 failed**（16.6min） |
| `npm --prefix frontend run typecheck / build / lint` | 通过（lint 0 error / 34 既有 warning） |
| `npm --prefix desktop test` | **87 / 87** |
| `build-sidecar.py --clean` + `smoke-sidecar.py` | ok：`/api/license state=none`、**3 third-party notices served**、vault 落点正确、SIGTERM 限时退出 |
| `ruff check backend` | All checks passed |

**P1 退出条件逐条**：免费档零行为变化（`licenseEnforced=false` 时前端不发 `/api/license`，
`licensing.enforce=false` 时七条闸门全 no-op，各有判据）；买断态逐个能力通过 HTTP 闸门
（`test_a_full_license_opens_every_gated_surface`，知识库只有工具面）；未授权 403 `license_required`
（六条路线 + 工具网关）；`/api/license` 不含签名；安装包含 `docs/licenses` 且界面可读；
备份保留有 6 条判据。

### 未完成（作者门，按计划记名阻塞）

1. **真实 Provider canary**：需要作者提供一次性 key（`STORYIDE_CANARY_API_KEY_FILE`），
   本轮未调用、未用桩替代；现有报告仍是 2026-10-30 的 401。
2. **macOS 签名 + 公证**：需要 Developer ID 证书与 Apple 账号；本轮未签。
3. **Windows 真机安装**：需要 Windows 机器；NSIS 工作流未在本轮触发。
4. **Electron 安装包层**：本轮验证到"冻结 sidecar + `_internal/docs/licenses` + sidecar smoke"，
   未跑 `npm --prefix desktop run package`；安装包层属上述签名/真机验收。
5. **P1-5 的 notices 清单时效**：`docs/licenses/` 里仍留 `pydantic-ai-slim-2.43.0.md`
   （P10 已移除该依赖）。是否移入 `historical/` 还是删除，需要作者决定；本轮只保证"现有的随包分发"。

# Agent 可靠性与作者工作流验收

日期：2026-10-08。实施在 `<HOME>/.codex/worktrees/agent-author-workflow/StoryIDE` 隔离 worktree；源 checkout `<REPO>` 保持原样。基线和 AW00–AW10 的 RED/GREEN 证据见[实施基线](agent-author-workflow-baseline.md)。

## 结论

AW00–AW11 的实现与交接材料已完成。新发现的叙事任务过期问题已按先红后绿修复；项目全量门均已运行，但 Python、前端和浏览器门仍有下文列出的既有 WIP、平台或测试夹具失败，因此本记录不宣称全项目全绿。真实 Provider、真实作者 vault、mutation battery 和 Git 交付均未执行。

| 结论维度 | 状态 | 证据 |
| --- | --- | --- |
| 代码完成 | 完成 | AW00–AW10 阶段记录及 `tests/test_agent_author_workflow_integration.py`；新增的持久叙事任务 working-memory 回归 |
| 定向验证 | 通过 | 上下文、记忆、worker 与 Agent 集成 **125 passed / 1 warning**；新增集成场景也通过全量 Python 复跑 |
| 全项目门 | 已执行，存在未关闭失败 | 全量 Python **12 failed / 3380 passed / 19 skipped**；Vitest **7 failed / 1502 passed**；typecheck/build 与 Docker 配置通过；浏览器 **6 failed / 164 passed** |
| 真实 Provider | 未验证 | AW11 只使用本地确定性 Provider stub；真实 canary 未获授权、未运行 |
| Git 交付 | 未交付 | 未暂存、未提交、未推送；所有工作仍在隔离 worktree |

全量 Python 命令 `PYTHONPATH=tests PYTHONIOENCODING=utf-8 .venv/bin/python -m pytest -q -p no:cacheprovider -p vaultguard`：**12 failed, 3380 passed, 19 skipped, 1 warning in 267.37s**；vaultguard clean。12 项逐名分类如下。

| 测试 | 观测与归类 |
| --- | --- |
| `tests/test_http_story_records_router.py::test_story_record_routes_live_in_a_main_independent_router` | 断言 72 条、当前路由 97 条；AW01 相邻门已于集成前记录同一差异。 |
| `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` | 14 个 Docker COPY 覆盖的路径未纳入 Git 索引；包括当前 worktree 未跟踪源码与 `frontend/node_modules`。没有暂存文件来压掉此检查。 |
| `tests/test_sqlite_vec_retrieval_gate.py::test_the_correctness_probe_drives_the_real_product_path` | 当前 sqlite-vec 检索探针中 `excluded_highest_filtered` 与 `long_chapter_keeps_second_document` 为 false；检索性能/正确性不是本计划范围。 |
| `tests/test_story_knowledge.py::test_structured_story_records_are_appended_to_author_rule_documents` | 夹具创建 world 后读取的 `世界.md` 不存在。 |
| `tests/test_story_knowledge.py::test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values` | `世界.md` 仍为 scaffold 模板，没有期望中的实体行。 |
| `tests/test_story_knowledge.py::test_story_delete_is_bidirectional_for_entities_world_and_relationships` | 删除 world 后 `世界.md` 读取响应没有 `content`。相关故事知识模块本轮未修改。 |
| `tests/test_story_rag_installation.py::test_extension_loading_is_a_declared_platform_fact` | 测试期待 `extension-loading-disabled`，当前 macOS sqlite 返回 `import-ModuleNotFoundError`。 |
| `tests/test_story_rag_native.py::test_a_failing_load_returns_python_and_restores_the_extension_ban` | 当前 macOS Python sqlite 没有 `Connection.enable_load_extension`，无法执行/恢复扩展加载开关。 |
| `tests/test_story_rag_native.py::test_a_connection_that_already_registers_the_function_is_not_reloaded` | 同一缺失的 `enable_load_extension` 平台 API。 |
| `tests/test_story_rag_native.py::test_native_status_reports_without_a_connection` | 同一缺失的 `enable_load_extension` 平台 API。 |
| `tests/test_story_rule_sync_projection.py::test_sync_projection_matches_the_pre_refactor_baseline` | 旧 golden 中关系类型“守护着”当前被拒为 unsupported；此差异已在 AW01 邻接复核记录。 |
| `tests/test_vault_note_modules.py::test_templates_lists_and_renders` | 当前系统 `strftime("%Q")` 输出 `Q`，而测试期待保留 `{{date:%Q}}`。 |

`npm --prefix frontend test`：**7 failed / 1502 passed**（139 files）。失败项为 `src/design/numeric-guard.test.ts`（旧 `story-entity-tally` anchor 已挪走）、`src/design/scale-guard.test.ts`（6 个 4pt spacing violation）、`src/design/token-guard.test.ts`（2 个不在色板的类名）、`src/features/graph/StoryGraphWorkspace.test.tsx` 两项（仍期待 `资料 2` / `中心度 1`）及 `src/features/story/StoryPanel.test.tsx` 两项（仍期待旧资料类型筛选标签）。这些 UI WIP 未由 AW11 修改。`npm --prefix frontend run typecheck` 与 `npm --prefix frontend run build` 通过；build 有既有的大 JS chunk advisory。

全量 `npm --prefix frontend run test:browser`：**6 failed / 164 passed**。`agent-workspace.spec.ts:80` 在共享项目并行状态下收到 409 stale（独立目标复跑通过）；`blueprint-workflow.spec.ts:681` 的旧运行记录因动态 working memory 变化过期（由本轮修复）；`document-tree.spec.ts:154` 找到两个“恢复”按钮；`material-types.spec.ts:21` 仍查询旧“按资料类型筛选”标签，`:83` 与 `:144` 仍查询当前没有的“类型管理”按钮。修复后目标浏览器命令 `npm --prefix frontend run test:browser -- browser-tests/agent-workspace.spec.ts:80 browser-tests/blueprint-workflow.spec.ts:681` 得 **1 passed / 1 timeout**：蓝图脚本已执行实际 Provider 请求内容、跨会话候选审阅和修订断言，最终停在旧脚本第 1276 行，用分组标题筛选不包含标题的 `listitem`，导致 360 秒超时。该测试文件是已有 WIP，本轮未改写断言。

其他验证：Agent 作者工作流重点集 **125 passed / 1 warning**，vaultguard clean；`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`docker compose config --quiet`、`git diff --check` 通过。对计划、验收和交接文档运行 `scripts/docs_anchor_check.py` → exit 0，37 个锚点中 28 OK、3 无从判断、6 个上游未 vendored；无从判断不计作通过，原因与样本由 `--show-unverifiable` 列出。全量 Python 前后对 552 个 `backend/` 与 `frontend/src/` 源文件摘要完全一致。浏览器 harness 报 7 个分享/打印 vendor 文件缺失；本批页面路径未用到这些页面。

## 集成验收

- `tests/test_agent_author_workflow_integration.py#test_agent_core_stages_profile_candidate_then_author_adopts_one_real_commit` 使用真实 `AgentService`、Python core、生产 registry 和临时项目；断言资料建议先保持 pending，作者采用后结构化档案、来源 Markdown、Story Commit 与 operation receipt 一致。
- `tests/test_agent_author_workflow_integration.py#test_queued_narrative_run_ignores_later_parent_agent_memory_updates` 先建立带 working/long-term memory 的项目，再通过生产叙事工具排队子任务、更新父 Agent 工作记忆，并在真实 worker 的派发前 freshness 检查确认任务仍有效。旧代码 RED 为 `排队前记忆` 被打入子任务上下文；修复后工作记忆不进入可重放快照，已确认的长期记忆仍保留，worker 返回非 stale。
- AW00 的真实宿主诊断与 AW01–AW10 各阶段测试共同覆盖第 7 节矩阵：资料和文稿写入协调、审批 CAS、scope/history、恢复与租约、请求预算、完成状态、章节操作、任务视角和 profile 候选。覆盖索引见[实施基线](agent-author-workflow-baseline.md)对应阶段。
- 本地 stub 的浏览器跨会话写作脚本 `frontend/browser-tests/blueprint-workflow.spec.ts:681` 在修复后运行至最终交付导航。V1 蓝图与 O1 提纲的起草、实际 Provider 请求核对、跨会话候选审阅/工作副本/修稿及正文采用断言均先于最终一步执行。最后一步因该既有测试将组标题文本用于筛选 `listitem` 而定位不到按钮，360 秒超时；没有修改该 WIP 测试断言来隐藏失败。详细分类见 DEV-20261008-001。

## 主要行为边界

- 普通 Agent 作者请求默认 author；POV 与 `@` 来源选择独立。资料、文稿、审批和应用沿用现有来源协调、CAS、Review、Story Commit 与操作回执。
- 叙事与设定任务是排队的持久子任务。其快照排除可自动变化的 `agent-memory:working`，避免父回合结束时更新记忆让子任务立刻过期；其他上下文仍做完整 fingerprint 核对。长期作者确认记忆和普通 Agent 上下文默认不变。
- 所有生成产物保持候选或待作者审阅；未知副作用须核对 operation receipt，不能盲目重放。真实 Provider 与真实 vault 仍由作者另行授权。

## 未闭合项目

- 项目级全量 Python、Vitest 和 Playwright 门有当前树的失败，逐条名称与原因/边界见 DEV-20261008-001；未更改这些既有测试或其产品实现以追求全绿。
- `frontend/browser-tests/blueprint-workflow.spec.ts:1276` 的旧终点定位器需要后续单独修复：列表项的内容不含父分组标题，当前 `filter({ hasText: '有章节还没标成已完成' })` 永远匹配不到。错误上下文与 trace 保存在忽略的 `frontend/test-results/`。
- 分享/打印用离线浏览器 vendor 文件在本地缺失，不影响本批验证路径；真实 Provider canary 与共享 vault 未验证。
- Git 交付、合并和提交均未执行；恢复工作请在上述隔离 worktree 继续，先读本档案、[交接说明](agent-author-workflow-handoff.md)及开发记录。

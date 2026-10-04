# StoryIDE 蓝图 B00–B14 验收记录

日期：2026-10-05。执行依据为[蓝图集成计划](../superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md)及[浏览器门交接](blueprint-browser-handoff.md)；完整开发过程和命令见 [DEVELOPMENT.md](../DEVELOPMENT.md) DEV-20261004-042…044、DEV-20261004-046…082、DEV-20261005-001/002。

## 验收结论

B14 的功能与浏览器退出条件均满足。DEV-080 原列 22 个全量浏览器失败当前全部通过；六份 B14 专项 spec 21/21、全量 Playwright 136/136。B14 步骤 1–4、B02 marker/恢复相关条款与计划第 3 节完成判据均已按证据勾选。

这不代表整个仓库测试全绿。全量 Vitest 还有 1 个既有色板守卫失败，全量 Python 有 11 个已记录的旧失败，另有 1 个由本轮未入 Git index 的新 browser spec 触发的 clean checkout COPY 守卫；Docker 配置命令不可用。下面列出准确范围与退出码。

## B00–B14 结果

| 阶段 | 结果 | 验收证据 |
| --- | --- | --- |
| B00 | 完成：基线与 WIP 清单冻结 | [blueprint-baseline.md](blueprint-baseline.md)：基线 HEAD `e7ac8e8`、WIP 路径、后端聚焦结果与 typecheck。 |
| B01 | 完成：人工合并稿、正文采用与章节读取受保护 | DEV-041…；脏稿/保存回执/revision/CAS 相关 RED→GREEN 记录。 |
| B02 | 完成：同步暂停、恢复路径与 marker/IME 保留 | DEV-041…082；蓝图恢复 spec 覆盖刷新、关页、切章/项目、冲突、迟到 ack 与 unknown；深色键盘路线实测。 |
| B03 | 完成：规则、schema、repository 与只读投影 | DEV-046：蓝图四表、规则/hash、项目隔离、只读路径；规则/schema/repository/service 26 passed。 |
| B04 | 完成：保存、采用、历史、CAS/幂等与 HTTP | DEV-047：adopt 不动正文 revision/status；API 与事务回归通过。 |
| B05 | 完成：蓝图表备份、项目删除与历史恢复 | 蓝图生命周期/备份恢复测试通过；通用 story table inventory 仍有既有失败，见“未闭合的全局回归”。 |
| B06 | 完成：蓝图入口、导航、重试与恢复位置 | DEV-041…077：单工作区接线、恢复位置与导航回归。 |
| B07 | 完成：全书/章节编辑器、建章、提案比较与作者采用 | 两个无模型及 AI 提案浏览器场景通过；保存与采用分开，正文/正典保持不变。 |
| B08 | 完成：跨任务成果、失败状态与恢复入口 | 章节任务面板与蓝图共用成果来源；有界读取、恢复片段与状态语义回归通过。 |
| B09 | 完成：Agent 读取蓝图与暂存提案 | `read_blueprint`、`stage_blueprint_proposal`；无 adopt 工具。工具现在归 `novel` 扩展，并以审批/journal 网关写入；相关守卫与蓝图工具共 36 passed。 |
| B10 | 完成：采用蓝图/指定提纲冻结到真实请求 | 浏览器全链测试捕获本地 Provider 的 `workflow_source`、`plan_layers` 和审稿候选 hash/body；来源变化会阻断/标 stale，不回退到 latest。 |
| B11 | 完成：审阅指定候选而不改正文 | 候选来源冻结、报告与引文针对被选候选；DEV-082 记录确认前后候选变化守卫。 |
| B12 | 完成：从报告创建新修稿候选并一致采用 | 新候选保留原来源与报告；作者可逐段选择并复用正文采用能力。 |
| B13 | 完成：Agent 收简、文稿与交付往返 | 本章蓝图、文稿、审稿报告、交付问题可互相定位；未新增蓝图阻断规则。 |
| B14 | 完成：生命周期、失败边界、视口与全量浏览器 | 六份 B14 spec 21/21；全量 Playwright 136/136；原 22 项失败清零。结果与限制见下文。 |

具体的每项 RED/GREEN 命令、退出码及原因留在各 DEV 记录；此处只汇总退出判据与当前门结果，避免把历史首次运行误写为最终状态。

## 生产接口与作者控制

- 蓝图 HTTP 面：`/api/story/blueprints/*` 提供 current、章目录、draft save/adopt/reject、提案、历史/restore、operation receipt；`/api/story/chapters/{id}/workflow` 提供章成果与工作流读取。
- Agent 工具只有 `read_blueprint` 与 `stage_blueprint_proposal`。提案停留在 proposed 草稿，通过项目工具扩展与 operation journal；没有 adopt 工具，作者必须在蓝图面明确采用。
- `frontend/src/services/story.ts` 导出 `NarrativeRunRecoveryState`、`NarrativeRunRetryResult`、`readNarrativeRunRecoveryState`、`retryAndRunNarrativeRun`。恢复使用原失败 run/idempotency key；写请求结果不确定时只读核对。
- `frontend/src/features/blueprint/ChapterWorkflowPanel.tsx` 仅对最近一次明确 failed 的 narrative run 显示重试，并呈现服务端错误码。`provider_timeout`、`invalid_model_output` 通过同一原运行重试。
- 缺失蓝图资料引用的恢复入口只改变本地待编辑副本。保存只形成服务端工作副本；current 仅在作者明确采用后变化。
- `backend/story_blueprint_service.py#_draft_freshness` 在读取时对照采用版本及 book dependency 动态计算 AI 提案 freshness，不持久化读时状态。
- 来源工作流将作者选择冻结到真实 Provider 输入的 `workflow_source` 与 `plan_layers`；浏览器请求捕获是本地 stub 证据，不是模型质量评价。

## 浏览器与截图证据

最终命令均使用项目 Python 3.12、Playwright Chromium 153.0.8010.12 和 Playwright 临时 vault：

```bash
STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="/Users/shenzhiwei/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser -- blueprint-workflow.spec.ts blueprint-recovery.spec.ts blueprint-provider-recovery.spec.ts chapter-task-panel.spec.ts chapter-review-revision.spec.ts novel-workflow.spec.ts
STORYIDE_PYTHON="$PWD/.venv/bin/python" env PATH="/Users/shenzhiwei/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/bin:$PATH" npm --prefix frontend run test:browser
```

结果：专项 **21 passed，exit 0（43.6s）**；全量 **136 passed，exit 0（3.0m）**。新恢复 spec 实测章节目标 API 漂移、book 改版后 stale、删除资料引用本地移除，以及 timeout/invalid-output 显错并安全重试。

真实 Chromium 截图位于本地 `frontend/test-results/`：

- 浅色全书空态/采用态：`blueprint-book-empty-1280.png` 与 `blueprint-book-adopted-1280.png`，1280×720；`blueprint-book-768.png`，768×844；`blueprint-book-390.png`，390×844。
- 深色键盘路线：`blueprint-keyboard-dark-1280x720.png`、`blueprint-keyboard-dark-768x844.png`、`blueprint-keyboard-dark-390x844.png`；键盘走目录、编辑、保存/采用、引用并返回，同时检查焦点恢复、inert 与横向宽度。
- 章节编辑/采用：`blueprint-chapter-1280.png`；提案采用：`blueprint-book-proposal-adopted-1600.png` 与 `blueprint-chapter-proposal-adopted-1600.png`。
- 来源冻结完整链：`blueprint-source-full-chain-1280x720-light.png`；对应测试捕获本地 Provider 的 source prompt 字段和候选正文/hash。

## 验证结果与未闭合的全局回归

| 命令/门 | 最终结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` / `npm --prefix frontend run build` | 均 exit 0；只有既有大 chunk 警告。 |
| `npm --prefix frontend test -- --run src/services/story.test.ts src/features/blueprint/ChapterWorkflowPanel.test.tsx` | 63 passed，exit 0。 |
| `npm --prefix frontend test` | 使用 Node v26.8.1 与 `NODE_OPTIONS=--no-experimental-webstorage` 后，1181 passed / 1 failed，exit 1。只剩 `src/design/token-guard.test.ts`：`EntityTimelineSection.tsx:text-amber`、`RelationTypeManager.tsx:divide-y`。 |
| 蓝图 freshness/proposal 后端聚焦回归 | 32 passed，exit 0。 |
| Agent 工具/扩展/journal 聚焦回归 | 36 passed，exit 0；修复前的两个蓝图守卫均已转绿。 |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` | 2820 passed / 12 failed / 13 skipped，exit 1；vaultguard clean。 |
| `docker compose config --quiet` | exit 127：`zsh: command not found: docker`。 |
| `.venv/bin/python scripts/docs_anchor_check.py` | exit 0；2899 条中 804 OK、419“无从判断”、1676 上游不可核对。“无从判断”不视为通过。 |
| `git diff --check` / `git diff --cached --check` | exit 0。 |

全量 Python 的 12 个失败：

1. `tests/test_agent_store_schema_split.py::test_the_built_database_shape_is_unchanged` — 数据库 shape 与 golden 不同。
2. `tests/test_agent_tool_scope.py::test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces` — 规则文档槽位实为 5，夹具期望 4。
3. `tests/test_http_story_records_router.py::test_story_record_routes_live_in_a_main_independent_router` — 路由数 97，夹具期望 72。
4. `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` — COPY 守卫命中本轮未入 index 的 `frontend/browser-tests/blueprint-provider-recovery.spec.ts`。
5. `tests/test_run_turn_phases.py::test_run_turn_phases_keep_the_same_event_sequence_and_terminal` — cancel 事件顺序与 golden 不同；日志另有本地 provider 连接拒绝。
6. `tests/test_story_knowledge.py::test_structured_story_records_are_appended_to_author_rule_documents` — 临时世界文档缺失。
7. `tests/test_story_knowledge.py::test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values` — 世界条目的中文类型未出现在文档中。
8. `tests/test_story_knowledge.py::test_story_delete_is_bidirectional_for_entities_world_and_relationships` — 删除响应缺少 `content`。
9. `tests/test_story_navigation.py::test_every_project_scoped_table_is_backed_up_or_registers_a_reason` — 既有项目表未登记备份理由。
10. `tests/test_story_navigation.py::test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory` — 既有项目表未登记备份理由。
11. `tests/test_story_rule_sync_projection.py::test_sync_projection_matches_the_pre_refactor_baseline` — projection 与 golden 不同，关系类型不支持、世界文档缺失。
12. `tests/test_vault_note_modules.py::test_templates_lists_and_renders` — 无效 `strftime` token 被渲染成 `Q`。

除第 4 项由未入 Git index 的新 browser spec 引起外，其他 11 个 Python 失败已在此前开发记录中出现。交接约束要求保留共享工作树状态，本轮没有暂存新文件或重写这些测试。前端色板守卫也没有通过改色/删断言处理。

## 截止状态

- B14 浏览器目标与受影响聚焦回归完成；没有未闭合的蓝图浏览器场景。
- 未运行真实 Provider canary，未读写 `data/.storyide/`；vaultguard 输出 clean。
- 未 commit/push；未更改共享 index。工作树含作者及蓝图实施线的大量既有 staged/unstaged WIP；`frontend/browser-tests/blueprint-provider-recovery.spec.ts` 与 `scripts/sqlite_vec_benefit_probe.py` 保持 untracked。
- 该 B14 截止记录完成后，作者另行授权 GitHub 发布；发布副本使用隔离分支 `codex/blueprint-browser-handoff-20261005`，不包含作者明确列出的 sqlite-vec 与其他同期 WIP，原 `main` 工作树和共享 index 不作改写。
- 旧方案的 F01–F09 / I01–I06 映射仍保留在实施计划对应关系表中，供追溯；未另建平行运行时或超出计划范围。

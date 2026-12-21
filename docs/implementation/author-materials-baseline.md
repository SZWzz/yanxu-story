# 面向作者的故事资料库专项：开工基线（AM00）

日期 / 执行者：2026-10-05 / DeepSeek 执行会话（goal `muva765m-lf96mk`）。
依据：[实施计划](../../superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md) AM00；[交接指令](./author-materials-deepseek-handoff.md)。

本文只记录**本轮实测**：分支/HEAD、解释器与依赖、真实服务状态、各基线门的命令与 exit、
失败名与归因分区、临时 vault 证据、以及不属于本专项的同期 WIP。不含历史测试数字。

## 1. 开工快照

| 项 | 实测值 |
| --- | --- |
| 分支 | `main` |
| HEAD | `034173f83beb92c7518d2d7148afc4965a444ebb`（`feat(agent): restructure composer interaction`, 2026-10-05） |
| 已跟踪修改 | 34 个文件（未暂存） |
| 未跟踪 | 54 条（含本专项新增 2 个测试文件） |
| 项目解释器 | `.venv\Scripts\python.exe` → Python 3.12.14（MSC v.1944 64 bit）；裸 `python` 不是项目环境 |
| Story schema | `backend/schema_versions.py` `STORY_SCHEMA_VERSION = 2`；`AGENT_SCHEMA_VERSION = 10` |
| 最新 DEVELOPMENT 编号 | `DEV-20261005-024` |
| 当轮真实服务 | **在运行**：`127.0.0.1:8765` LISTENING，PID 50400（即 DEV-024 启动的临时验证实例；端口 8765 非默认端口） |

依赖版本（项目 venv 实测）：pytest 9.1.1、fastapi 0.141.1、starlette 1.7.0、httpx 0.28.1、
uvicorn 0.24.0、pydantic 2.12.5；Node v24.16.0、npm 11.13.0。

真实服务只作**只读核对**：本轮没有启动第二个服务、没有停止该进程、没有经它读写任何项目。
`data/.storyide/story.sqlite3` 未被本轮任何测试打开（见 §3 vaultguard）。

## 2. 接入点只读核对

- `backend/story_state.py#StoryStateStore.create_project` 为**关键字调用**：`create_project(*, project_id, name, description="")`。
- `backend/project_context.py#ProjectContext.notes_root`：默认项目 → `vault_root`；非默认项目 → `vault_root/.storyide/projects/<project_id>/notes`。
- `ProjectContextRegistry.get(vault_root, project_id)` 以 `(root, project_id)` 为键缓存；`vault_root` 取自 `main.config["storage"]["notes_dir"]`。
- `backend/main.py` 暴露 `config`、`_story_project_id`、`_project_contexts`（后者可用 `ProjectContextRegistry` 整体替换）。
- `.codegraph/` 索引存在，但当前索引里含 `.scratch/` 副本，定位时不能把 `.scratch/**` 当现行运行时。

## 3. 临时 vault 与安全夹具

`tests/material_fixtures.py`（本任务新增）：

| 名称 | 作用 |
| --- | --- |
| `material_store(tmp_path, project_id="alpha")` | 在 `tmp_path/vault` 建临时 vault 并 `create_project` |
| `open_material_store(tmp_path, project_id)` | 只打开同一临时 vault，不建项目（HTTP 已建项目后回读） |
| `material_notes(tmp_path)` | 显式临时 notes 根（`tmp_path/notes`） |
| `material_api_client`（pytest fixture） | 完整替换 `main.config["storage"]` 与 `main._project_contexts` 的 `TestClient` |
| `create_material_project(client, project_id)` | 经 HTTP 建项目 |

夹具自身证据（不是产品行为用例，AM00 无行为改动、不伪造 RED）：
`tests/test_material_fixtures.py` **5 passed / EXIT=0**，命令

```bash
PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard tests/test_material_fixtures.py
```

并输出 `[vaultguard] clean: no test touched …data\.storyide`。

## 4. 基线门实测

| # | 命令 | exit | 结果 |
| --- | --- | --- | --- |
| 1 | `.venv/Scripts/python.exe -m pytest -q tests/test_story_state.py tests/test_story_api.py` | 0 | 76 passed |
| 2 | `.venv/Scripts/python.exe -m pytest -q tests/test_backend_bootstrap.py` | 0 | 24 passed |
| 3 | `PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard`（全量） | 1 | **23 failed / 3032 passed / 12 skipped**，517.25s；vaultguard clean |
| 4 | `npm --prefix frontend run typecheck` | 0 | 通过 |
| 5 | `npm --prefix frontend test` | 1 | **1231 passed / 2 failed**（109 文件） |
| 6 | `npm --prefix frontend run build` | 0 | 通过（`dist/.src-digest.json` 记录 253 个文件） |
| 7 | `STORYIDE_PYTHON=<项目解释器> npm --prefix frontend run test:browser` | 1 | **137 passed / 2 failed**（7.2m）；首次未设置该变量时 webServer 启动失败，见 §7 |
| 8 | `docker compose config --quiet` | 0 | 通过 |
| 9 | `git diff --check` | 0 | 通过，仅 Git 报告 LF→CRLF 提示 |

## 5. 现有失败归因分区

为区分「HEAD 已有失败」与「同期 WIP 引入」，本轮把上述 23 个 Python 失败名在
**HEAD 的 detached worktree**（临时目录，仅 `HEAD`，不含任何未跟踪 WIP）中逐名重跑：
**22 个在 HEAD 上同样失败，1 个（`test_release_paths::test_dockerfile_only_copies_files_a_clean_checkout_has`）
在 HEAD 上通过** —— 即只有它由同期 WIP 造成。

### 5.1 E1 · Windows 符号链接权限（10）

`OSError: [WinError 1314] 客户端没有所需的特权`（`os.symlink` 需要开发者模式/提升权限）：

- `test_attachment_service.py::test_upload_rejects_an_escaping_parent_before_creating_attachment_directory[symlink]`
- `test_attachment_service.py::test_upload_media_route_does_not_create_outside_attachments`
- `test_document_workspace.py::test_symlinked_files_are_not_registered`
- `test_document_workspace.py::test_version_probe_refuses_a_symlink_escape`
- `test_k01_context_baseline.py::test_baseline_temp_root_accepts_database_path_through_symlink_alias`
- `test_project_backup_service.py::test_restore_route_refuses_a_symlinked_restore_parent`
- `test_project_deletion_gates.py::test_a_symlinked_recycle_bin_stops_the_deletion`
- `test_project_deletion_gates.py::test_a_symlinked_project_storage_parent_stops_the_deletion`
- `test_project_deletion_gates.py::test_a_symlinked_auxiliary_storage_parent_stops_project_deletion[trash]`
- `test_project_deletion_gates.py::test_a_symlinked_auxiliary_storage_parent_stops_project_deletion[deliveries]`

环境阻塞，不是产品回归。**注意**：`test_project_deletion_gates.py` 与
`test_backup_restore_gates.py` 属 AM04/AM13 的受影响回归，届时这些名字必须继续按
「基线已失败」处理，不能算本专项新失败。

### 5.2 E2 · Windows 缺少 POSIX 可执行（4）

`StoryStateError: allowlisted executable is not available: <printf|cat|sleep>`：

- `test_agent_bash_safety.py::test_run_bash_executes_the_parsed_argv_without_bash`（printf）
- `test_agent_bash_safety.py::test_run_bash_drains_pipes_without_retaining_unbounded_output`（cat）
- `test_agent_rebuild.py::test_basic_workspace_tools_are_scoped_and_operational`（printf）
- `test_agent_rebuild.py::test_bash_cancellation_terminates_the_child_process`（sleep）

环境阻塞，不是产品回归。

### 5.3 E3 · 规则文档投影缺口（4，HEAD 已提交缺口）

`POST /api/story/entities` 建 `world` 之后，测试期望的
`.storyide/projects/alpha/notes/世界.md` **不存在**（`FileNotFoundError`；同族用例另有
`KeyError: 'content'`）。在隔离重跑与 HEAD worktree 中均稳定复现：

- `test_story_knowledge.py::test_structured_story_records_are_appended_to_author_rule_documents`
- `test_story_knowledge.py::test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values`
- `test_story_knowledge.py::test_story_delete_is_bidirectional_for_entities_world_and_relationships`
- `test_story_rule_sync_projection.py::test_sync_projection_matches_the_pre_refactor_baseline`

这不是编码问题（traceback 里路径与中文字面量均正常），而是「规则文档模块/投影」在
HEAD 上已与这些旧基线用例不一致。**与 AM12（Markdown 往返与来源协调）和 AM07（世界/世界规则专属查阅）
直接相邻**：本专项修改该域时必须先决定这些名字是「继续作为既有失败」还是「由本专项收敛」，
不能把它们的通过算成新实现证据。

### 5.4 E4 · 已提交的清单/前置断言漂移（4）

- `test_http_story_records_router.py::test_story_record_routes_live_in_a_main_independent_router` — `assert 97 == 72`（路由清单已增长，测试常量未跟随）
- `test_agent_tool_scope.py::test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces` — `assert 5 == 4`（作者规则文档模块数已增到 5，测试的既定前提仍是 4）
- `test_story_navigation.py::test_every_project_scoped_table_is_backed_up_or_registers_a_reason` — 未登记的表：`project_relation_types`、`story_entity_profiles`、`story_faction_profiles`、`story_object_profiles`、`story_organization_profiles`、`story_place_profiles`、`story_term_profiles` …
- `test_story_navigation.py::test_a_lazily_created_project_table_cannot_stay_off_the_backup_inventory` — 同族

**AM04/AM13 必读**：这两个 `test_story_navigation` 名字就是新表必须登记备份/删除/生命周期的门；
当前它们已经是失败状态，不能因此把「新增表未登记」当作可接受。

### 5.5 E5 · 同期 sqlite-vec WIP 引入（1）

- `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` — 额外项
  `backend → backend/story_rag_index_contracts.py`：同期未跟踪模块未被 `Dockerfile` 的
  `COPY` 覆盖。**在 HEAD 上该用例通过**，故归因于同期 WIP，不由本专项修复。

### 5.6 前端既有失败（2）

| 文件 | 用例 | 原因 |
| --- | --- | --- |
| `src/design/token-guard.test.ts` | 颜色类名必须来自那一张色板 > 没有任何用了但色板里没有的颜色类名 | `features/story/entity-timeline/EntityTimelineSection.tsx: text-amber`、`features/story/relation-types/RelationTypeManager.tsx: divide-y` |
| `src/features/agent/Composer.test.tsx` | composer project context mentions > sets a character POV from the slash palette and carries it through preview, skills, and submission | `fetchAgentSkills` 未被按预期调用（DEV-023/024 的 POV WIP） |

`EntityTimelineSection.tsx` 是 **AM07 要修改的文件**：在那个文件里引入的任何新颜色类
都要按色板来；上述 `text-amber` 是开工即存在的失败，不是 AM07 的，也不能用「反正本来就红」放过。

### 5.7 前端浏览器门既有失败（2）

`STORYIDE_PYTHON=<项目解释器> npm --prefix frontend run test:browser` → 137 passed / 2 failed：

| spec | 失败 | 原因 |
| --- | --- | --- |
| `browser-tests/blueprint-workflow.spec.ts:117:1`（无模型：全书蓝图手工编辑→保存→采用） | `expect(locator).toBeVisible()` | strict mode 命中 2 个标题：`h2 全书蓝图` 与 `h3 全书蓝图工作副本`；选择器缺 `exact: true`，属已提交 UI 漂移 |
| `browser-tests/perf-budget.spec.ts:107:3`（T20 §10.3：1000 个 MD 的树 P95） | `treeitem` /十万字草稿/ 5s 内不存在 | 既有性能/夹具前提未满足，非本专项行为 |

两个都属开工即存在，且都在本专项影响范围之外（AM08 新增的是 `material-library/material-details` spec，
不得用它们「反正是红的」掩盖新 spec 的失败）。

## 6. 不属于本专项的同期 WIP（不得覆盖）

- **sqlite-vec / 检索（SV）专项**：未跟踪 `backend/story_rag_index_*.py`、`backend/story_rag_native.py`、
  `scripts/sqlite_vec_*.py`、`tests/test_story_rag_*.py`、`tests/test_sqlite_vec_*.py`、
  `docs/implementation/sqlite-vec-*.md` 与 `docs/implementation/sqlite-vec-evaluation/**`、
  `docs/superpowers/plans/2026-10-05-sqlite-vec-performance-followup.md`、
  `frontend/browser-tests/retrieval-index.spec.ts`、`frontend/src/services/retrieval-index.test.ts`；
  已跟踪修改 `backend/story_rag.py`、`backend/story_backup.py`、`backend/http/routers/context.py`、
  `backend/story_job*.py`、`frontend/src/services/retrieval.ts`、`frontend/src/features/settings/SettingsPage.*`、
  `tests/test_story_rag_invalidation.py`、`tests/test_backup_restore_gates.py`、`.github/workflows/quality.yml`、
  `pyproject.toml`、`README.md`。
- **Agent / POV 与 Provider 诊断**：`backend/agent_runtime/provider.py`、`backend/agent_tool_scope.py`、
  `frontend/src/features/agent/**`、`frontend/src/services/agent.ts`、`frontend/src/state/agent.ts`、
  `tests/agent_runtime/**`、`tests/test_agent_history_scope.py`。
- **项目管理 / 文档流程**：`backend/document_service.py`、`backend/http/routers/context.py`、
  `tests/test_http_context_router.py`、`tests/test_job_late_result.py`、`tests/test_docs_anchor_check.py`、
  `tests/test_project_deletion_gates.py`、`tests/test_story_context_connection_scope.py`、`docs/DEVELOPMENT.md`、
  `docs/superpowers/plans/README.md`、`docs/superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md`。
- **规划与运行时目录**：`.pi/`、`.planning/2026-10-03-ai-novel-writer-review/`、
  `.planning/2026-10-03-world-rule-profile/`、`.planning/2026-10-04-story-material-type-profiles/`、
  `.planning/2026-10-05-author-materials-experience/`、`.scratch/`。
- **本专项自身（本轮新增）**：`tests/material_fixtures.py`、`tests/test_material_fixtures.py`、
  `docs/implementation/author-materials-deepseek-handoff.md`、本文件及其后续附件。

## 7. 未验证 / 环境阻塞（精确记录）

- **浏览器门首次启动失败**：`npm --prefix frontend run test:browser` 未设 `STORYIDE_PYTHON` 时，
  Playwright webServer 报 `[WebServer] 系统找不到指定的路径。 Process from config.webServer was not
  able to start. Exit code: 1`。原因是 `frontend/browser-tests/pythonCommand.ts` 的默认值是
  `.venv/bin/python`（Windows 检出没有该文件）。按计划 §8 设
  `STORYIDE_PYTHON=<REPO>/.venv/Scripts/python.exe` 后重跑，结果见本节下方与 DEVELOPMENT 记录。
  这是「宿主平台缺省路径」阻塞，不是产品缺陷；本专项落地 browser spec 时必须继续显式设置该变量。
- **测量层编码**：不设 `PYTHONIOENCODING` 时 pytest 输出按宿主 cp936 落盘（`.scratch/am00/full-python.txt`
  需按 gbk 解码）。本轮之后统一 `PYTHONIOENCODING=utf-8`；这不改变被测行为，只固定证据可读性。
- **未运行**：真实 Provider / `STORYIDE_PROVIDER_CANARY`、`scripts/p02_mutation_proof.py`（会原地改生产源码，
  且被明令排除）、`scripts/p10_engine_contract_probe.py`（需跨树，约 13 分钟）、真实作者 vault 的任何读写。
- **未验证**：Figma 像素级一致；真实 Provider 成功路径；本机无符号链接权限下的 E1 断言。
- **Docker/Tauri**：`docker compose config --quiet` 通过；本仓库无 `frontend/src-tauri`，无 cargo 门。

## 8. 本轮比较规则（后续任务沿用）

「新增失败」= 本轮失败名集合 − 本文 §5 的失败名集合。E1/E2 属环境阻塞、E3/E4 属 HEAD 既有缺口、
E5 属同期 WIP；任何一项若由本专项收敛，必须在 DEVELOPMENT 记录中显式说明是收敛既有失败而非新功能证据。
全项目通过与否和专项门通过与否分别报告。

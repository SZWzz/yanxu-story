# SQLite + sqlite-vec 检索优化：交接（SV00–SV09）

日期：2026-10-05。依据 [SV00–SV09 计划](../superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md)；验收记录见 [sqlite-vec-acceptance.md](sqlite-vec-acceptance.md)；逐日实施记录见 [DEVELOPMENT.md DEV-20261005-003…012](../DEVELOPMENT.md)。

## 1. 一句话状态

SV00–SV09 全部实施完毕：向量编码/身份、四张普通表与仓储、legacy 迁移、可选 native adapter、密集查询切换到普通表、按文件增量刷新、显式整库刷新 job 与状态/刷新 API、设置页状态/刷新/核对、备份/删除隔离与安装面、生产路径 gate 与回归。**检索质量未评测**；**绝对 p95 预算仍未通过**（当前数字见§4；相对加速达标）；所有改动**未提交**。

## 2. 交付物地图（每个责任一个 owner）

| 任务 | 新增 | 主要修改 |
| --- | --- | --- |
| SV00 | `scripts/sqlite_vec_retrieval_gate.py`、`tests/test_sqlite_vec_retrieval_gate.py`、`docs/implementation/sqlite-vec-baseline.md`、`docs/implementation/sqlite-vec-evaluation/product-baseline.json` | `docs/DEVELOPMENT.md` |
| SV01 | `backend/story_rag_index_contracts.py`、`tests/test_story_rag_vector_contracts.py` | `backend/story_rag.py`（`embedding_spec` 读取接线） |
| SV02 | `backend/story_rag_index_schema.py`、`backend/story_rag_index_repository.py`、`tests/test_story_rag_index_repository.py`、`tests/test_story_rag_index_migration.py` | `backend/story_rag.py`（legacy DDL 委托 + `rag_index_repository`）、`backend/story_backup.py`（四表入 `BACKUP_EXCLUSIONS`） |
| SV03 | `backend/story_rag_native.py`、`tests/test_story_rag_native.py` | `pyproject.toml`（`retrieval-native` extra）、`README.md`、仪器 `native_availability` 委托 |
| SV04 | `tests/test_story_rag_dense_parity.py` | `backend/story_rag.py`（`ensure_rag_index`/`_dense_search` 走新表）、`backend/story_rag_index_repository.py`（native/候选 SQL、`document_hashes`/`document_paths`）、`tests/test_story_rag_invalidation.py`、`tests/test_job_late_result.py`、`tests/test_story_context_connection_scope.py` |
| SV05 | `backend/story_rag_index_service.py`、`tests/test_story_rag_incremental.py` | `backend/story_rag.py`（委托 service）、`backend/story_rag_index_repository.py`（stamp/计数/dirty）、`backend/document_service.py`（保存/垃圾箱/恢复后标 dirty） |
| SV06 | `backend/story_rag_index_jobs.py`、`tests/test_story_rag_index_jobs.py`、`tests/test_story_rag_index_api.py` | `backend/story_job_worker.py`（按 task 分发）、`backend/http/routers/context.py`（状态/刷新 route）、`backend/story_jobs.py`（`job_payload_hash`）、`tests/test_http_context_router.py` |
| SV07 | `frontend/src/services/retrieval-index.test.ts`、`frontend/browser-tests/retrieval-index.spec.ts` | `frontend/src/services/retrieval.ts`、`frontend/src/features/settings/SettingsPage.tsx`、`SettingsPage.test.tsx` |
| SV08 | `tests/test_story_rag_installation.py` | `.github/workflows/quality.yml`（`retrieval-native` job）、`tests/test_backup_restore_gates.py`、`tests/test_project_deletion_gates.py` |
| SV09 | `docs/implementation/sqlite-vec-acceptance.md`、`docs/implementation/sqlite-vec-handoff.md`、`docs/implementation/sqlite-vec-evaluation/production-gate.json` | `scripts/sqlite_vec_retrieval_gate.py` + `tests/test_sqlite_vec_retrieval_gate.py`（gate/预算/正确性探针）、`docs/DEVELOPMENT.md`、计划勾选 |

## 3. 合同（下一位维护者需要知道的固定形状）

- **表**：`story_rag_index_heads`（`project_id` PK、`schema_version=1`、`root_key`、`config_id`、`space_id`、`dimensions`、`active_generation`、`building_generation`、`revision`、`phase`、`build_job_id`）、`story_rag_index_documents`（`(project_id, generation_id, path)` PK，含 `content_hash/size/mtime_ns/ctime_ns/state`）、`story_rag_index_vectors`（含 `space_id/content_hash/chunk_start/text/embedding_blob`，`CHECK(typeof(blob)='blob')`）、`story_rag_index_tokens`（共同词元投影）。全是普通表：无 vec0、无 UDF CHECK；不覆盖 `user_version`。
- **身份**：`config_id` 绑 provider/规范化 endpoint/model/请求维度/预处理版本/切片；`vector_space_id` 再加实际响应维度与 `float32-le-v1`；`root_key` 是规范化 notes root 的 sha256。key/timeout/时间戳**不入**身份。
- **发布**：staging 用 `head.revision` CAS；`publish_generation` 校验 root/config/revision/manifest/文档 state 与向量一致性后切 active 指针，并只清理本项目 legacy 行与其他 generation。未发布的 generation **不可查询**。
- **HTTP**：`GET /api/story/rag/index/status?project_id=`（真正只读，返回 phase/backend/backend_reason/generation_id/index_revision/ready_documents/dirty_documents/chunk_count/coverage/refresh_job_id）；`POST /api/story/rag/index/refresh`（202，body `{request_id,mode:changed|full}`，4 KiB 预算；同 request_id 换输入 409；同一项目只允许一个活动刷新）。
- **任务**：`story.rag_index.refresh` 由 `StoryJobWorker` 在创建 `ModelRequest` 之前分发；输入只含 `/root/config/mode/budget`（无正文、无路径、无 key）；每批 ≤ inline 预算 + 每批前 heartbeat；**发布与 `jobs.finish` 同一事务**（finish 报租约失效则指针一起回滚）。
- **回退**：`STORYIDE_RAG_BACKEND=python` 强制关闭 native；`prepare_native` 只在**连接真的注册了 `vec_version()`** 时返回 `backend=sqlite-vec`；失败原因分 `policy-python` / `import-*` / `load-*` / `extension-loading-disabled` / `load-not-registered`。native 出错（含坏 BLOB 被原生函数拒绝）映射为 `unavailable`，不伪装成功。
- **inline 预算**：8 文件 / 64 片段 / 80,000 字符，embedding 每批 ≤16；超限报 `refresh_required` 且 phase 保持 dirty；`full=True`（或 job）才无上限。首次 reconcile 与每 300 秒一次做深度内容对账，其余为 metadata 快路。

## 4. 当前性能与优化交接

最终原六档生产门：`gate-failed`，exit1，violations=2；5k×384 p95 **70.3 ms**（≤50），20k×768 **234.8 ms**（≤150）。详细六档及历史对照见[验收](sqlite-vec-acceptance.md)，优化前报告另存before-followup，未改夹具/预算/采样。

| 档 | 优化前p95 ms | 当前p95 ms | 原预算 ms |
| --- | ---: | ---: | ---: |
| 5000×384 | 299.3 | 70.3 | ≤50 |
| 20000×768 | 1187.3 | 234.8 | ≤150 |

本轮保留一次完整scandir+stat快照复用、每片段一次native计分。没有跨查询缓存；新查询继续发现外部变化，局部扫描错误保护未观察子树，资格、hash和排序不变。词元/连接顺序/64MiB缓存/覆盖索引的等价实验无稳定收益，均未采用；详见[缺口与实测](sqlite-vec-perf-gap.md)。每样本warm_text_reads=10、warm_updated_chunks=0，正确性5/5。

## 5. 原SV09历史验证读数（DEV-012，本轮未重跑全项目门）

| 命令 | 结果 |
| --- | --- |
| `PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -p vaultguard` | **24 failed / 2963 passed / 12 skipped**（542.75s，vaultguard clean） |
| `STORYIDE_REQUIRE_NATIVE=1 .venv/Scripts/python.exe -m pytest -q tests/test_story_rag_native.py tests/test_story_rag_dense_parity.py` | **28 passed**（0 skipped，真 native） |
| `npm --prefix frontend test` | **1195 passed / 1 failed**（`src/design/token-guard.test.ts`，B14 既有） |
| `npm --prefix frontend run typecheck` / `run build` | exit 0 / exit 0（`dist/.src-digest.json` 251 文件） |
| `STORYIDE_PYTHON=<venv>/Scripts/python.exe npm --prefix frontend run test:browser` | **138 passed / 1 failed**；失败是 `browser-tests/perf-budget.spec.ts` 的 1000 文件树 P95 门（单跑复验 **2 passed**，`budgetVerdict=judged`）——负载下的计时抖动，非本范围回归 |
| `.venv/Scripts/python.exe scripts/docs_anchor_check.py` | exit 0：2905 条中 810 OK、419 无从判断、1676 上游不可核对（“无从判断”不算通过） |
| `git diff --check` | exit 0 |
| `docker compose config --quiet` | exit 0 |

**全量后端的 24 项失败（全部非本范围语义失败）**：10 项 Windows 符号链接权限（`attachment_service`×2、`document_workspace`×2、`k01_context_baseline`、`project_backup_service`、`project_deletion_gates`×4）；4 项本机缺 `printf` 的 agent bash 用例（`agent_bash_safety`×2、`agent_rebuild`×2）；9 项 B14 已登记旧失败（`agent_store_schema_split`、`agent_tool_scope`、`http_story_records_router`、`story_knowledge`×3、`story_navigation`×2、`story_rule_sync_projection`）；1 项 `release_paths` 的 Dockerfile COPY 守卫（新文件未入 git index，提交后自消）。检索/索引相关用例 **0 失败**；相比全计划开工时（SV05 读数 25 failed / 2922 passed / 16 skipped），pass 数 +41、skip 数 −4（native 专用用例改为真跑）。

SV09 期间自己发现并修掉的三项（否则会多出 3 项失败）：native 打分撞上存坏的 BLOB 时裸抛 `sqlite3.Error`（现映射为 `unavailable`）；新增 CI job 缺 `fetch-depth: 0`（历史基准读不到）；`dev`文档里的 `*.test.tsx::用例名` 写法被锚点尺子当成符号引用（已改为普通路径引用）。

## 6. 明确未完成 / 未验证

1. **绝对 p95 预算仍未通过**（当前§4），失败项继续开放。[性能跟进](sqlite-vec-perf-gap.md)已实施扫描复用与计分屏障；完整生产门使用原夹具/原预算，不能靠删样本换绿。下一步围绕完整资格SQL继续验证新假设，不能宣称取消每查询对账必可达标。
2. **平台矩阵**：仅 Windows x86_64 实跑（含真 native）。Linux x86_64 / macOS ARM64 未跑；macOS x86_64 / Linux ARM64 仅有 wheel。
3. **安装形态**：未做 wheel 构建 + 新 venv 端到端安装；CI 已加 `retrieval-native` job，本地只覆盖当前 venv。
4. **语义质量**：全部读数来自受控 stub / 本地特征哈希；中文语义模型选型与真实 Provider 质量评测另排。
5. **浏览器覆盖**：`retrieval-index.spec.ts` 覆盖“只读打开 / 点击刷新 / 回执丢失核对 / 基础模式回退”；**取消**与**项目切换**只有组件/Vitest 覆盖，真浏览器未跑。
6. **tokens 成本**：20k×768 档共同词元表 80.6 万行；整库空间由 `text` + `tokens` 主导（向量仅约 19%）。保留数据，交回相关 owner 决定是否收敛。
7. **既有红**：全量浏览器门里 `src/design/token-guard.test.ts` 与 Python 侧 10 项符号链接 / 4 项 `printf` / 1 项 Dockerfile COPY 守卫是环境或既有工作线问题，本计划未修。

## 7. WIP / 提交状态与下一步

- 本范围所有新增与修改文件**未暂存、未提交**；`frontend/dist` 是构建产物（未提交）；`docs/superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md` 的勾选已按真实证据更新，绝对预算那一项在验收文档里明确记为未达。
- 环境变更：`sqlite-vec==0.1.9` 已装入项目 venv（`retrieval-native` extra，为 native 验收所需）；基础安装路径的证据在装入前已记录（DEV-011），且仍可用 `STORYIDE_RAG_BACKEND=python` 复现回退。
- 本轮最终代码综合回归254 passed，排序收敛过程另49聚焦passed，强制native且vaultguard clean；静态审查问题已闭合。未复跑全项目前端/浏览器门，历史读数保持历史标签。
- 下一步：剩余绝对预算以当前gate为准；新的SQL结构/vec0/ANN或对账时限变更另立设计和验证，不改变来源资格。提交前按仓库约定分批暂存，保留同期WIP。

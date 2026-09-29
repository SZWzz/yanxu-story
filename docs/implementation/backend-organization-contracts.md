# R01 后端合同、基线与迁移台账

采集日期：2026-09-28。实施状态截至 2026-09-29：R01–R09 已按顺序验收，N01 尚未开始。R01 基线、R02 配置/装配/生命周期、R03 HTTP 路由、R04 文稿用例/文件数据库边界与 R05 故事/K 持久化均已验收。R03 final gate 见 DEV-20260929-047；R04/R05 证据见 DEV-20260929-050/056。固定树与当前树仍由同一探针生成；R06 已拆工具 contracts/schema、context/scope/workspace、context/search adapters、story read/report adapters、文件读写、故事 proposal staging、task host、turn gate、approval policy、SSE fanout、唯一 tool-definition catalog、Skills adapters、唯一历史 scope projector、memory read/write、共享范围结果过滤、command/Git 与 narrative workflow adapters（DEV-20260929-057–072）。76 项工具合同保持，860 项 Agent/core/runtime/story 组合回归通过；`agent_tools` 仅保留唯一 authorization/journal gateway 与兼容入口；R07 项目 lifecycle、ZIP、attachment 与 archive temp services 已收口（DEV-20260929-073–075）；R08 依赖方向/纯模块 I/O/router 注册守卫、wheel/安装及合同差分已收口（DEV-20260929-076）。R09 最终全链路与性能验收见 DEV-20260929-078。

## 1. 采集来源与复跑

- 固定基准：`7df57322925292a6d5df128540d6a4cd6d2861f2`，分支 `codex/k-context-contract-repairs`；固定工作树 checkout 与当前 HEAD 一致。
- 当前树：HEAD 仍为上述 revision，工作树有 K 修复/报告的既有改动；R01 新增并发文稿写入修复、探针与验证记录。没有将当前工作树误称为干净 checkout。
- 环境：macOS 27.0，arm64，Python 3.12.13，Node v22.23.1，npm 10.9.8。
- 固定树和当前树使用逐字节相同的 `scripts/r01_contract_probe.py` 与 `tests/test_r01_contract_probe.py`：probe SHA-256 `d37d9c34f3e35b52e4962aaf716dfe342a5eba9553c4f78d4d255f3ea13d3817`；test SHA-256 `d996bcd6739570b834e48197f7183e45ddd39052230f80ca8baf64409b8d438f`。
- 固定报告：[r01-fixed-7df5732-20260928.json](baseline/r01-fixed-7df5732-20260928.json)，SHA-256 `eea7c72f28c569c63f70423d2063ec473ba181ada2918a92541a85c563a9094ff`。
- 当前报告：[r01-current-20260928.json](baseline/r01-current-20260928.json)，SHA-256 `78165a0ef3a6f212dff204037a7da04284f3686316b7ca6f6c742cdbf289a12d`。两个 JSON 只含合成临时 vault；临时路径归一为 `<temporary-root>`；无 Provider、没有读写真实 `data/.storyide/`。

复跑命令（固定工作树先复制相同 probe/test 文件，再分别执行）：

```sh
R01_OUT=/Volumes/etx/coding/StoryIDE/docs/implementation/baseline/r01-fixed-7df5732-20260928.json \
PYTHONPATH=tests:. /Volumes/etx/coding/StoryIDE/.venv/bin/python -m pytest -q -p vaultguard tests/test_r01_contract_probe.py

R01_OUT=/Volumes/etx/coding/StoryIDE/docs/implementation/baseline/r01-current-20260928.json \
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard tests/test_r01_contract_probe.py

.venv/bin/python scripts/r01_contract_probe.py --compare \
  docs/implementation/baseline/r01-fixed-7df5732-20260928.json \
  docs/implementation/baseline/r01-current-20260928.json
```

每边采集为 `1 passed`、vaultguard clean，单次 Starlette/AnyIO `BlockingPortal` 弃用提示。比较按 `probe_version + contract_snapshot + behavior`；计时和内存是单次观测，不进入等同性判定。

## 2. 固定树到当前树的已解释差异

| 差异 | 固定树读数 | 当前树读数 | 处置/含义 |
| --- | --- | --- | --- |
| K 最终模型输入中的已发生事件卡片 | 事件标题仅在 `[event]` 标签中，没有正文 `事件：…` 字段；198 字符 | 正文新增 `事件：基准事件：船钟响起`；211 字符 | 当前行为是 K 的上下文标题修复；无新 Schema/API 变化。完整输入、哈希和选择/遗漏数据在两个 JSON。 |
| 8 路独立文稿创建 | 本轮固定采样成功 5/8，SQLite busy 错误 3 次 | 8/8 applied，8 条均登记 | R01 RED/GREEN 修复：`DocumentStore.register()` 和 `begin_operation()` 的读后写操作先拿 SQLite writer slot（`BEGIN IMMEDIATE`）；不改变文件路径/API/数据库形状。并发样本的调度结果有波动；重复固定树采样范围为 3–6/8，不能把单次错误数当确定阈值。 |

固定/当前对比没有其他 schema、OpenAPI、工具定义、后端静态 import 图、项目隔离、备份范围、删除顺序或 SSE 合同差异。当前采样显示两个项目分行且缓存分隔（同 vault 不同 project、同 project 不同 vault 均为独立 context），备份中的外项目行数为 0。

## 3. HTTP、OpenAPI 与非 JSON 响应

FastAPI 当前只有一个 `backend.main:app`。探针递归展开 FastAPI `_IncludedRouter` 得到 `240` 条真实注册（包括隐藏路由、static mount 与 catch-all）；OpenAPI 为 `230` 个 method/path operation。注册总顺序与每条 route 的 handler 名、HTTP 方法、schema 可见性、直接依赖和 tag 在下方完整列出；每个 operation 的参数 required/default/nullable、requestBody 必填状态、schema、响应状态/媒体类型和 security 原文都在当前 JSON 的 `openapi.paths` 中。

- 方法计数：`DELETE` × 15, `GET` × 104, `PATCH` × 15, `POST` × 88, `PUT` × 8。
- OpenAPI security：`受保护` × 223, `无 OpenAPI security` × 7。无 OpenAPI security 的 operation：`GET /api/themes/{theme_id}`, `GET /api/locales`, `GET /api/locales/{locale_code}`, `GET /share/{token}`, `GET /health`, `GET /health/live`, `GET /health/ready`。`require_auth` 在认证关闭时放行；开启时检查 Bearer API key、`X-API-Key` 或 session cookie。无认证的 token 分享页面仍按 bearer link 访问策略公开。
- 响应状态文档计数（按 operation occurrence）：`200` × 229, `201` × 1, `422` × 220。当前 OpenAPI 明示 200 / 201 / 422；业务运行时另有 400/401/403/404/409/410/413/500 等，不能由这份 OpenAPI 状态集合推断为不存在。
- response media：`application/json` × 448, `text/html` × 2；request media：`application/json` × 106, `multipart/form-data` × 1。存在 107 个 request body，其中 96 个为 required；JSON schema 全字段见 OpenAPI 快照，包含 nullable / defaults / bounds。
- 代表性运行时错误体来自临时 TestClient：API 未授权 `401 {"detail":"Not authenticated"}`；页面未授权 `303 Location: /login`；缺少 `/api/search?q=…` 的 `q` 得 422 `detail` 列表，含 `type=missing, loc=[query,q], msg=Field required, input=null`；不存在实体为 404 `{"detail":"entity not found"}`。自定义 HTTPException handler 对 API 401 返回 JSON，对页面 401 redirect，对其余 HTTPException 返回 `{"detail": exc.detail}`，其中 `detail` 可以是 string 或结构化对象。

### 路由注册顺序

`/openapi.json`、Swagger `/api` 与 OAuth redirect 先注册，接着 `/static`、`/manifest.json`、`/sw.js`、登录/退出、公开 theme/locale/share/health，再按业务组注册 API。最后有认证依赖的 `/{full_path:path}` SPA catch-all（order 239）；R03 必须维持最后顺序并确保未知 API 不被 SPA 吞掉。下表是 240 个注册项原样摘录。

| 顺序 | 方法 | 路径 | handler | route 类型 | OpenAPI | 直接依赖 | tag |
| --- | --- | --- | --- | --- | --- | --- | --- |
| 0 | GET,HEAD | /openapi.json | openapi | Route | 否 | — | — |
| 1 | GET,HEAD | /api | swagger_ui_html | Route | 否 | — | — |
| 2 | GET,HEAD | /docs/oauth2-redirect | swagger_ui_redirect | Route | 否 | — | — |
| 3 | — | /static | static | Mount | 否 | — | — |
| 4 | GET | /manifest.json | pwa_manifest | APIRoute | 否 | — | — |
| 5 | GET | /sw.js | service_worker | APIRoute | 否 | — | — |
| 6 | GET | /login | login_page | APIRoute | 否 | — | — |
| 7 | POST | /login | login | APIRoute | 否 | — | — |
| 8 | GET | /logout | logout_get_not_allowed | APIRoute | 否 | — | — |
| 9 | POST | /logout | logout | APIRoute | 否 | — | — |
| 10 | GET | /api/themes/{theme_id} | get_theme | APIRoute | 是 | — | Themes |
| 11 | GET | /api/locales | get_available_locales | APIRoute | 是 | — | Locales |
| 12 | GET | /api/locales/{locale_code} | get_locale | APIRoute | 是 | — | Locales |
| 13 | GET | /share/{token} | view_shared_note | APIRoute | 是 | — | Sharing |
| 14 | GET | /health | health_check | APIRoute | 是 | — | System |
| 15 | GET | /health/live | health_live | APIRoute | 是 | — | System |
| 16 | GET | /health/ready | health_ready | APIRoute | 是 | — | System |
| 17 | GET | /api/config | get_config | APIRoute | 是 | backend.main.require_auth | System |
| 18 | GET | /api/story/projects | list_story_projects | APIRoute | 是 | backend.main.require_auth | Story |
| 19 | POST | /api/story/projects | create_story_project | APIRoute | 是 | backend.main.require_auth | Story |
| 20 | DELETE | /api/story/projects/{project_id} | delete_story_project | APIRoute | 是 | backend.main.require_auth | Story |
| 21 | POST | /api/story/projects/{project_id}/claim | claim_story_project | APIRoute | 是 | backend.main.require_auth | Story |
| 22 | POST | /api/story/scaffold | scaffold_story_entry | APIRoute | 是 | backend.main.require_auth | Story |
| 23 | GET | /api/story/rules | list_story_rule_documents | APIRoute | 是 | backend.main.require_auth | Story |
| 24 | GET | /api/story/project | get_story_project | APIRoute | 是 | backend.main.require_auth | Story |
| 25 | PUT | /api/story/project | update_story_project | APIRoute | 是 | backend.main.require_auth | Story |
| 26 | GET | /api/story/model-settings | get_story_model_settings | APIRoute | 是 | backend.main.require_auth | Story |
| 27 | PUT | /api/story/model-settings | update_story_model_settings | APIRoute | 是 | backend.main.require_auth | Story |
| 28 | POST | /api/story/model-settings/models | list_story_model_settings_models | APIRoute | 是 | backend.main.require_auth | Story |
| 29 | POST | /api/story/ai/test | test_story_provider | APIRoute | 是 | backend.main.require_auth | Story |
| 30 | GET | /api/story/rag/search | search_story_rag | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 31 | POST | /api/story/context/preview | preview_story_context | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 32 | GET | /api/story/rag-settings | get_story_rag_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 33 | PUT | /api/story/rag-settings | update_story_rag_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 34 | GET | /api/story/agentic-rag-settings | get_story_agentic_rag_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 35 | PUT | /api/story/agentic-rag-settings | update_story_agentic_rag_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 36 | POST | /api/story/agentic-rag-settings/models | list_story_agentic_rag_models | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 37 | GET | /api/story/embedding-settings | get_story_embedding_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 38 | PUT | /api/story/embedding-settings | update_story_embedding_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 39 | GET | /api/story/reranker-settings | get_story_reranker_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 40 | PUT | /api/story/reranker-settings | update_story_reranker_settings | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 41 | POST | /api/story/audits | create_story_audit | APIRoute | 是 | backend.main.require_auth | Story |
| 42 | GET | /api/story/audits | list_story_audits | APIRoute | 是 | backend.main.require_auth | Story |
| 43 | GET | /api/story/audits/{audit_id} | get_story_audit | APIRoute | 是 | backend.main.require_auth | Story |
| 44 | POST | /api/story/audits/{audit_id}/findings | add_story_finding | APIRoute | 是 | backend.main.require_auth | Story |
| 45 | POST | /api/story/findings/{finding_id}/waive | waive_story_finding | APIRoute | 是 | backend.main.require_auth | Story |
| 46 | POST | /api/story/review/commit | create_reviewed_story_commit | APIRoute | 是 | backend.main.require_auth | Story Control |
| 47 | POST | /api/story/backups | create_story_backup_route | APIRoute | 是 | backend.main.require_auth | Story Control |
| 48 | POST | /api/story/backups/restore | restore_story_backup_route | APIRoute | 是 | backend.main.require_auth | Story Control |
| 49 | POST | /api/story/jobs | enqueue_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 50 | GET | /api/story/jobs | list_story_jobs | APIRoute | 是 | backend.main.require_auth | Story |
| 51 | POST | /api/story/jobs/{job_id}/run | run_story_job_once | APIRoute | 是 | backend.main.require_auth | Story |
| 52 | GET | /api/story/jobs/{job_id} | get_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 53 | GET | /api/story/jobs/{job_id}/events | list_story_job_events | APIRoute | 是 | backend.main.require_auth | Story |
| 54 | POST | /api/story/jobs/{job_id}/claim | claim_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 55 | POST | /api/story/jobs/{job_id}/heartbeat | heartbeat_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 56 | POST | /api/story/jobs/{job_id}/finish | finish_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 57 | POST | /api/story/jobs/{job_id}/cancel | cancel_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 58 | POST | /api/story/jobs/{job_id}/retry | retry_story_job | APIRoute | 是 | backend.main.require_auth | Story |
| 59 | POST | /api/story/card-sets | create_story_card_set | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 60 | GET | /api/story/card-sets | list_story_card_sets | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 61 | GET | /api/story/card-sets/{card_set_id} | get_story_card_set | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 62 | PATCH | /api/story/card-sets/{card_set_id}/cards/{card_id} | update_story_card | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 63 | POST | /api/story/card-sets/{card_set_id}/cards/{card_id}/replace | replace_story_card | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 64 | POST | /api/story/card-sets/{card_set_id}/select | select_story_card | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 65 | POST | /api/story/card-sets/{card_set_id}/discard | discard_story_card_set | APIRoute | 是 | backend.main.require_auth | Story Control (legacy) |
| 66 | POST | /api/story/narrative-runs | create_story_narrative_run | APIRoute | 是 | backend.main.require_auth | Story Control |
| 67 | POST | /api/story/setting-runs | create_story_setting_run | APIRoute | 是 | backend.main.require_auth | Story Control |
| 68 | GET | /api/story/setting-runs | list_story_setting_runs | APIRoute | 是 | backend.main.require_auth | Story Control |
| 69 | POST | /api/story/narrative-runs/{run_id}/stage-settings | stage_story_setting_candidates | APIRoute | 是 | backend.main.require_auth | Story Control |
| 70 | GET | /api/story/setting-candidates | list_story_setting_candidates | APIRoute | 是 | backend.main.require_auth | Story Control |
| 71 | GET | /api/story/setting-candidates/{candidate_id} | get_story_setting_candidate | APIRoute | 是 | backend.main.require_auth | Story Control |
| 72 | POST | /api/story/setting-candidates/{candidate_id}/apply | apply_story_setting_candidate | APIRoute | 是 | backend.main.require_auth | Story Control |
| 73 | POST | /api/story/setting-candidates/{candidate_id}/reject | reject_story_setting_candidate | APIRoute | 是 | backend.main.require_auth | Story Control |
| 74 | GET | /api/story/narrative-runs | list_story_narrative_runs | APIRoute | 是 | backend.main.require_auth | Story Control |
| 75 | GET | /api/story/narrative-runs/{run_id} | get_story_narrative_run | APIRoute | 是 | backend.main.require_auth | Story Control |
| 76 | POST | /api/story/narrative-runs/{run_id}/run | run_story_narrative | APIRoute | 是 | backend.main.require_auth | Story Control |
| 77 | POST | /api/story/narrative-runs/{run_id}/cancel | cancel_story_narrative | APIRoute | 是 | backend.main.require_auth | Story Control |
| 78 | POST | /api/story/narrative-runs/{run_id}/retry | retry_story_narrative | APIRoute | 是 | backend.main.require_auth | Story Control |
| 79 | POST | /api/story/narrative-runs/{run_id}/stage-draft | stage_story_draft | APIRoute | 是 | backend.main.require_auth | Story Control |
| 80 | GET | /api/story/draft-candidates | list_story_draft_candidates | APIRoute | 是 | backend.main.require_auth | Story Control |
| 81 | GET | /api/story/draft-candidates/{candidate_id} | get_story_draft_candidate | APIRoute | 是 | backend.main.require_auth | Story Control |
| 82 | POST | /api/story/draft-candidates/{candidate_id}/apply | apply_story_draft_candidate | APIRoute | 是 | backend.main.require_auth | Story Control |
| 83 | POST | /api/story/draft-candidates/{candidate_id}/reject | reject_story_draft_candidate | APIRoute | 是 | backend.main.require_auth | Story Control |
| 84 | GET | /api/story/deliveries/preview | preview_story_delivery | APIRoute | 是 | backend.main.require_auth | Story Delivery |
| 85 | POST | /api/story/deliveries/preview | preview_story_delivery_post | APIRoute | 是 | backend.main.require_auth | Story Delivery |
| 86 | POST | /api/story/deliveries | create_story_delivery | APIRoute | 是 | backend.main.require_auth | Story Delivery |
| 87 | GET | /api/story/deliveries | list_story_deliveries | APIRoute | 是 | backend.main.require_auth | Story Delivery |
| 88 | GET | /api/story/deliveries/{artifact_id} | get_story_delivery | APIRoute | 是 | backend.main.require_auth | Story Delivery |
| 89 | GET | /api/story/deliveries/{artifact_id}/download | download_story_delivery | APIRoute | 是 | backend.main.require_auth | Story Delivery |
| 90 | GET | /api/story/chapters | list_story_chapters | APIRoute | 是 | backend.main.require_auth | Story |
| 91 | POST | /api/story/drafts/promote | promote_story_draft | APIRoute | 是 | backend.main.require_auth | Story |
| 92 | POST | /api/story/chapters | create_story_chapter | APIRoute | 是 | backend.main.require_auth | Story |
| 93 | GET | /api/story/chapters/{chapter_id} | get_story_chapter | APIRoute | 是 | backend.main.require_auth | Story |
| 94 | GET | /api/story/chapters/{chapter_id}/revisions | list_story_chapter_revisions | APIRoute | 是 | backend.main.require_auth | Story |
| 95 | PATCH | /api/story/chapters/{chapter_id} | update_story_chapter | APIRoute | 是 | backend.main.require_auth | Story |
| 96 | GET | /api/story/chapters/{chapter_id}/semantic | analyze_story_chapter_semantics | APIRoute | 是 | backend.main.require_auth | Story |
| 97 | POST | /api/story/semantic/refactor/preview | preview_story_semantic_refactor | APIRoute | 是 | backend.main.require_auth | Story |
| 98 | POST | /api/story/semantic/refactor/apply | apply_story_semantic_refactor | APIRoute | 是 | backend.main.require_auth | Story Control |
| 99 | GET | /api/story/semantic/references | find_story_semantic_references | APIRoute | 是 | backend.main.require_auth | Story |
| 100 | GET | /api/story/entity-types | list_story_entity_types | APIRoute | 是 | backend.main.require_auth | Story |
| 101 | GET | /api/story/entities | list_story_entities | APIRoute | 是 | backend.main.require_auth | Story |
| 102 | GET | /api/story/entities/{entity_id} | get_story_entity | APIRoute | 是 | backend.main.require_auth | Story |
| 103 | GET | /api/story/relation-types | list_story_relation_types | APIRoute | 是 | backend.main.require_auth | Story |
| 104 | POST | /api/story/entities | create_story_entity | APIRoute | 是 | backend.main.require_auth | Story |
| 105 | PATCH | /api/story/entities/{entity_id} | update_story_entity | APIRoute | 是 | backend.main.require_auth | Story |
| 106 | DELETE | /api/story/entities/{entity_id} | delete_story_entity | APIRoute | 是 | backend.main.require_auth | Story |
| 107 | GET | /api/story/relationships | list_story_relationships | APIRoute | 是 | backend.main.require_auth | Story |
| 108 | POST | /api/story/relationships | create_story_relationship | APIRoute | 是 | backend.main.require_auth | Story |
| 109 | PATCH | /api/story/relationships/{relationship_id} | update_story_relationship | APIRoute | 是 | backend.main.require_auth | Story |
| 110 | DELETE | /api/story/relationships/{relationship_id} | delete_story_relationship | APIRoute | 是 | backend.main.require_auth | Story |
| 111 | GET | /api/story/facts | list_story_facts | APIRoute | 是 | backend.main.require_auth | Story |
| 112 | POST | /api/story/facts | create_story_fact | APIRoute | 是 | backend.main.require_auth | Story |
| 113 | GET | /api/story/facts/{fact_id} | get_story_fact | APIRoute | 是 | backend.main.require_auth | Story |
| 114 | PATCH | /api/story/facts/{fact_id} | update_story_fact | APIRoute | 是 | backend.main.require_auth | Story |
| 115 | GET | /api/story/threads | list_story_threads | APIRoute | 是 | backend.main.require_auth | Story |
| 116 | POST | /api/story/threads | create_story_thread | APIRoute | 是 | backend.main.require_auth | Story |
| 117 | GET | /api/story/threads/{thread_id} | get_story_thread | APIRoute | 是 | backend.main.require_auth | Story |
| 118 | PATCH | /api/story/threads/{thread_id} | update_story_thread | APIRoute | 是 | backend.main.require_auth | Story |
| 119 | GET | /api/story/catalogs | list_story_catalogs | APIRoute | 是 | backend.main.require_auth | Story |
| 120 | POST | /api/story/catalogs | create_story_catalog | APIRoute | 是 | backend.main.require_auth | Story |
| 121 | PATCH | /api/story/catalogs/{catalog_id} | move_story_catalog | APIRoute | 是 | backend.main.require_auth | Story |
| 122 | DELETE | /api/story/catalogs/{catalog_id} | delete_story_catalog | APIRoute | 是 | backend.main.require_auth | Story |
| 123 | GET | /api/story/catalogs/{catalog_id}/members | list_story_catalog_members | APIRoute | 是 | backend.main.require_auth | Story |
| 124 | POST | /api/story/catalogs/{catalog_id}/members | add_story_catalog_member | APIRoute | 是 | backend.main.require_auth | Story |
| 125 | DELETE | /api/story/catalog-members/{member_id} | remove_story_catalog_member | APIRoute | 是 | backend.main.require_auth | Story |
| 126 | GET | /api/story/positions | list_story_positions | APIRoute | 是 | backend.main.require_auth | Story |
| 127 | POST | /api/story/positions | create_story_position | APIRoute | 是 | backend.main.require_auth | Story |
| 128 | POST | /api/story/positions/precedence | add_story_position_precedence | APIRoute | 是 | backend.main.require_auth | Story |
| 129 | POST | /api/story/positions/cause | add_story_position_cause | APIRoute | 是 | backend.main.require_auth | Story |
| 130 | GET | /api/story/positions/{position_id}/order | get_story_position_order | APIRoute | 是 | backend.main.require_auth | Story |
| 131 | GET | /api/story/relationships/{relationship_id}/episodes | list_story_relationship_episodes | APIRoute | 是 | backend.main.require_auth | Story |
| 132 | POST | /api/story/relationships/{relationship_id}/episodes | add_story_relationship_episode | APIRoute | 是 | backend.main.require_auth | Story |
| 133 | GET | /api/story/relationships/{relationship_id}/episode-at | read_story_relationship_episode_at | APIRoute | 是 | backend.main.require_auth | Story |
| 134 | DELETE | /api/story/episodes/{episode_id} | remove_story_relationship_episode | APIRoute | 是 | backend.main.require_auth | Story |
| 135 | GET | /api/story/events | list_story_events | APIRoute | 是 | backend.main.require_auth | Story |
| 136 | POST | /api/story/events | create_story_event | APIRoute | 是 | backend.main.require_auth | Story |
| 137 | PATCH | /api/story/events/{event_id} | update_story_event | APIRoute | 是 | backend.main.require_auth | Story |
| 138 | DELETE | /api/story/events/{event_id} | delete_story_event | APIRoute | 是 | backend.main.require_auth | Story |
| 139 | GET | /api/story/threads/{thread_id}/nodes | list_story_thread_nodes | APIRoute | 是 | backend.main.require_auth | Story |
| 140 | POST | /api/story/threads/{thread_id}/nodes | add_story_thread_node | APIRoute | 是 | backend.main.require_auth | Story |
| 141 | PATCH | /api/story/thread-nodes/{node_id} | update_story_thread_node | APIRoute | 是 | backend.main.require_auth | Story |
| 142 | GET | /api/story/threads/{thread_id}/roadmap | read_story_thread_roadmap | APIRoute | 是 | backend.main.require_auth | Story |
| 143 | GET | /api/story/threads/{thread_id}/progress-at | read_story_thread_progress_at | APIRoute | 是 | backend.main.require_auth | Story |
| 144 | DELETE | /api/story/thread-nodes/{node_id} | remove_story_thread_node | APIRoute | 是 | backend.main.require_auth | Story |
| 145 | GET | /api/story/cognitions | list_story_cognitions | APIRoute | 是 | backend.main.require_auth | Story |
| 146 | POST | /api/story/cognitions | record_story_cognition | APIRoute | 是 | backend.main.require_auth | Story |
| 147 | DELETE | /api/story/cognitions/{cognition_id} | remove_story_cognition | APIRoute | 是 | backend.main.require_auth | Story |
| 148 | GET | /api/story/disclosures | list_story_disclosures | APIRoute | 是 | backend.main.require_auth | Story |
| 149 | POST | /api/story/disclosures | record_story_disclosure | APIRoute | 是 | backend.main.require_auth | Story |
| 150 | DELETE | /api/story/disclosures/{disclosure_id} | remove_story_disclosure | APIRoute | 是 | backend.main.require_auth | Story |
| 151 | GET | /api/story/visibility-grants | list_story_visibility_grants | APIRoute | 是 | backend.main.require_auth | Story |
| 152 | POST | /api/story/visibility-grants | add_story_visibility_grant | APIRoute | 是 | backend.main.require_auth | Story |
| 153 | DELETE | /api/story/visibility-grants/{grant_id} | remove_story_visibility_grant | APIRoute | 是 | backend.main.require_auth | Story |
| 154 | GET | /api/story/scope | read_story_record_scope | APIRoute | 是 | backend.main.require_auth | Story |
| 155 | POST | /api/story/scope/check | filter_story_records_by_scope | APIRoute | 是 | backend.main.require_auth | Story |
| 156 | GET | /api/story/graph | get_story_graph | APIRoute | 是 | backend.main.require_auth | Graph, Story |
| 157 | GET | /api/story/search | search_story_state | APIRoute | 是 | backend.main.require_auth | Search, Story |
| 158 | GET | /api/story/diagnostics | list_story_diagnostics | APIRoute | 是 | backend.main.require_auth | Story |
| 159 | GET | /api/story/commits | list_story_commits | APIRoute | 是 | backend.main.require_auth | Story Control |
| 160 | POST | /api/story/commits | create_story_commit | APIRoute | 是 | backend.main.require_auth | Story Control |
| 161 | GET | /api/story/commits/{commit_id}/diff | diff_story_commit | APIRoute | 是 | backend.main.require_auth | Story Control |
| 162 | GET | /api/story/commits/{commit_id} | get_story_commit | APIRoute | 是 | backend.main.require_auth | Story Control |
| 163 | POST | /api/story/commits/{commit_id}/restore | restore_story_commit | APIRoute | 是 | backend.main.require_auth | Story Control |
| 164 | GET | /api/story/proposals | list_story_proposals | APIRoute | 是 | backend.main.require_auth | Story |
| 165 | POST | /api/story/proposals | create_story_proposal | APIRoute | 是 | backend.main.require_auth | Story |
| 166 | PATCH | /api/story/proposals/{proposal_id} | update_story_proposal | APIRoute | 是 | backend.main.require_auth | Story |
| 167 | GET | /api/agent/memory | get_agent_memory | APIRoute | 是 | backend.main.require_auth | Agent |
| 168 | POST | /api/agent/memory/short-term | replace_agent_short_term_memory | APIRoute | 是 | backend.main.require_auth | Agent |
| 169 | POST | /api/agent/memory/long-term | propose_agent_long_term_memory | APIRoute | 是 | backend.main.require_auth | Agent |
| 170 | POST | /api/agent/memory/{memory_id}/activate | activate_agent_long_term_memory | APIRoute | 是 | backend.main.require_auth | Agent |
| 171 | DELETE | /api/agent/memory/{memory_id} | forget_agent_long_term_memory | APIRoute | 是 | backend.main.require_auth | Agent |
| 172 | GET | /api/agent/sessions | list_agent_sessions | APIRoute | 是 | backend.main.require_auth | Agent |
| 173 | PATCH | /api/agent/sessions/{session_id} | update_agent_session | APIRoute | 是 | backend.main.require_auth | Agent |
| 174 | GET | /api/agent/sessions/{session_id}/artifacts | list_agent_artifacts | APIRoute | 是 | backend.main.require_auth | Agent |
| 175 | GET | /api/agent/sessions/{session_id}/artifacts/{artifact_id} | get_agent_artifact | APIRoute | 是 | backend.main.require_auth | Agent |
| 176 | GET | /api/agent/sessions/{session_id}/artifacts/{artifact_id}/apply-preview | preview_agent_artifact_apply | APIRoute | 是 | backend.main.require_auth | Agent |
| 177 | PATCH | /api/agent/sessions/{session_id}/artifacts/{artifact_id} | revise_agent_artifact | APIRoute | 是 | backend.main.require_auth | Agent |
| 178 | POST | /api/agent/sessions/{session_id}/artifacts/{artifact_id}/apply | apply_agent_artifact | APIRoute | 是 | backend.main.require_auth | Agent |
| 179 | POST | /api/agent/sessions | create_agent_session | APIRoute | 是 | backend.main.require_auth | Agent |
| 180 | PATCH | /api/agent/sessions/{session_id}/authorization | update_agent_authorization | APIRoute | 是 | backend.main.require_auth | Agent |
| 181 | GET | /api/agent/sessions/{session_id} | get_agent_timeline | APIRoute | 是 | backend.main.require_auth | Agent |
| 182 | POST | /api/agent/sessions/{session_id}/messages | send_agent_message | APIRoute | 是 | backend.main.require_auth | Agent |
| 183 | POST | /api/agent/sessions/{session_id}/context-preview | preview_agent_context | APIRoute | 是 | backend.main.require_auth | Agent |
| 184 | GET | /api/agent/sessions/{session_id}/events | list_agent_events | APIRoute | 是 | backend.main.require_auth | Agent |
| 185 | GET | /api/agent/sessions/{session_id}/events/stream | stream_agent_events | APIRoute | 是 | backend.main.require_auth | Agent |
| 186 | POST | /api/agent/sessions/{session_id}/turns/{turn_id}/interaction | resolve_agent_interaction | APIRoute | 是 | backend.main.require_auth | Agent |
| 187 | POST | /api/agent/sessions/{session_id}/turns/{turn_id}/cancel | cancel_agent_turn | APIRoute | 是 | backend.main.require_auth | Agent |
| 188 | POST | /api/agent/sessions/{session_id}/turns/{turn_id}/retry | retry_agent_turn | APIRoute | 是 | backend.main.require_auth | Agent |
| 189 | GET | /api/agent/sessions/{session_id}/turns/{turn_id}/operations | list_agent_operations | APIRoute | 是 | backend.main.require_auth | Agent |
| 190 | POST | /api/agent/sessions/{session_id}/turns/{turn_id}/operations/{operation_id}/reconcile | reconcile_agent_operation | APIRoute | 是 | backend.main.require_auth | Agent |
| 191 | GET | /api/themes | list_themes | APIRoute | 是 | backend.main.require_auth | Themes |
| 192 | POST | /api/folders | create_new_folder | APIRoute | 是 | backend.main.require_auth | Folders |
| 193 | GET | /api/media/{media_path:path} | get_media | APIRoute | 是 | backend.main.require_auth | — |
| 194 | PUT | /api/media/{media_path:path} | put_media | APIRoute | 是 | backend.main.require_auth | — |
| 195 | POST | /api/upload-media | upload_media | APIRoute | 是 | backend.main.require_auth | Media |
| 196 | POST | /api/media/move | move_media_endpoint | APIRoute | 是 | backend.main.require_auth | Media |
| 197 | POST | /api/notes/move | move_note_endpoint | APIRoute | 是 | backend.main.require_auth | Notes |
| 198 | POST | /api/folders/move | move_folder_endpoint | APIRoute | 是 | backend.main.require_auth | Folders |
| 199 | POST | /api/folders/rename | rename_folder_endpoint | APIRoute | 是 | backend.main.require_auth | Folders |
| 200 | DELETE | /api/folders/{folder_path:path} | delete_folder_endpoint | APIRoute | 是 | backend.main.require_auth | — |
| 201 | GET | /api/tags | list_tags | APIRoute | 是 | backend.main.require_auth | Tags |
| 202 | POST | /api/tags/preview | preview_tag_batch_endpoint | APIRoute | 是 | backend.main.require_auth | Tags |
| 203 | POST | /api/tags/apply | apply_tag_batch_endpoint | APIRoute | 是 | backend.main.require_auth | Tags |
| 204 | GET | /api/tags/{tag_name} | get_notes_by_tag_endpoint | APIRoute | 是 | backend.main.require_auth | Tags |
| 205 | GET | /api/templates | list_templates | APIRoute | 是 | backend.main.require_auth | Templates |
| 206 | GET | /api/templates/{template_name} | get_template | APIRoute | 是 | backend.main.require_auth | Templates |
| 207 | POST | /api/templates/create-note | create_note_from_template | APIRoute | 是 | backend.main.require_auth | Templates |
| 208 | GET | /api/notes | list_notes | APIRoute | 是 | backend.main.require_auth | Notes |
| 209 | PATCH | /api/notes/{note_path:path}/tags | update_note_tags_endpoint | APIRoute | 是 | backend.main.require_auth | — |
| 210 | GET | /api/notes/{note_path:path}/backlinks | get_note_backlinks_endpoint | APIRoute | 是 | backend.main.require_auth | — |
| 211 | GET | /api/notes/{note_path:path} | get_note | APIRoute | 是 | backend.main.require_auth | — |
| 212 | POST | /api/notes/{note_path:path} | create_or_update_note | APIRoute | 是 | backend.main.require_auth | — |
| 213 | PATCH | /api/notes/{note_path:path} | append_to_note | APIRoute | 是 | backend.main.require_auth | — |
| 214 | DELETE | /api/notes/{note_path:path} | remove_note | APIRoute | 是 | backend.main.require_auth | — |
| 215 | GET | /api/documents | list_documents | APIRoute | 是 | backend.main.require_auth | Documents |
| 216 | GET | /api/documents/trash | list_document_trash | APIRoute | 是 | backend.main.require_auth | Documents |
| 217 | GET | /api/documents/{document_id} | get_document | APIRoute | 是 | backend.main.require_auth | Documents |
| 218 | PUT | /api/documents/{document_id}/content | save_document_content | APIRoute | 是 | backend.main.require_auth | Documents |
| 219 | GET | /api/documents/{document_id}/fingerprint | get_document_fingerprint | APIRoute | 是 | backend.main.require_auth | Documents |
| 220 | GET | /api/documents/operations/{operation_id} | get_document_operation | APIRoute | 是 | backend.main.require_auth | Documents |
| 221 | POST | /api/documents/scan | scan_documents | APIRoute | 是 | backend.main.require_auth | Documents |
| 222 | POST | /api/documents/trash | trash_document | APIRoute | 是 | backend.main.require_auth | Documents |
| 223 | POST | /api/documents/restore | restore_document | APIRoute | 是 | backend.main.require_auth | Documents |
| 224 | POST | /api/documents/import | import_documents | APIRoute | 是 | backend.main.require_auth | Documents |
| 225 | POST | /api/documents/export | export_documents | APIRoute | 是 | backend.main.require_auth | Documents |
| 226 | GET | /api/archive | download_folder_archive | APIRoute | 是 | backend.main.require_auth | Export |
| 227 | GET | /api/export/{note_path:path} | export_note_to_html | APIRoute | 是 | backend.main.require_auth | — |
| 228 | GET | /api/search | search | APIRoute | 是 | backend.main.require_auth | Search |
| 229 | GET | /api/graph | get_graph | APIRoute | 是 | backend.main.require_auth | Graph |
| 230 | GET | /api/plugins | list_plugins | APIRoute | 是 | backend.main.require_auth | Plugins |
| 231 | POST | /api/plugins/{plugin_name}/toggle | toggle_plugin | APIRoute | 是 | backend.main.require_auth | Plugins |
| 232 | GET | /api/index/stats | get_index_stats | APIRoute | 是 | backend.main.require_auth | System |
| 233 | GET | /api/stats | get_stats | APIRoute | 是 | backend.main.require_auth | Stats |
| 234 | POST | /api/share/{note_path:path} | create_share | APIRoute | 是 | backend.main.require_auth | — |
| 235 | GET | /api/share/{note_path:path} | get_share_status | APIRoute | 是 | backend.main.require_auth | — |
| 236 | GET | /api/share-slug | check_share_slug | APIRoute | 是 | backend.main.require_auth | Sharing |
| 237 | GET | /api/shared-notes | list_shared_notes | APIRoute | 是 | backend.main.require_auth | Sharing |
| 238 | DELETE | /api/share/{note_path:path} | delete_share | APIRoute | 是 | backend.main.require_auth | — |
| 239 | GET | /{full_path:path} | catch_all | APIRoute | 是 | backend.main.require_auth | — |

### SSE cursor 与运行时媒体类型

临时 TestClient 创建 durable session 与一条带 sequence 的事件，再调用同一个 `stream_agent_events` handler 只消费第一帧，未用会卡住的无限 TestClient body stream。运行时为 status 200，headers `{"content-type": "text/event-stream; charset=utf-8", "cache-control": "no-cache, no-transform", "x-accel-buffering": "no"}`；`after=0` 的 probe 第一业务帧 `id=1`、event `assistant_message_delta`、payload sequence 1。JSON 中还保留首次 heartbeat 与 payload 文本。OpenAPI 对该 operation（`GET /api/agent/sessions/{session_id}/events/stream`）当前描述 `application/json`，与运行时 `text/event-stream` 有差异；登记为 R03 独立契约修复，重构时先确保 cursor/sequence、断线恢复与取消语义不变。

下载/分享/静态面的代码合同：`GET /api/archive` 成功返回 `application/zip`、identity encoding、附件名，并用 BackgroundTask 删除临时 zip；`GET /api/export/{note_path:path}` 下载为 `text/html` 附件，`download=false` 为 inline HTML 且离线库缺失时返回 vendor-assets 错误；`/share/{token}` 是不要求作者登录的公开 HTML 页面，分享 API 本身需认证；`/static` 是 static mount，manifest 是 `application/manifest+json`，service worker 是 `application/javascript`。这些由当前 handler 源码及 probe OpenAPI/route mapping 核对；完整响应协议应由 R03 浏览器门实测。

## 4. Agent tools schema、风险、审批和结果上限

当前注册表有 `76` 个工具。按 access：`mutate` × 19, `propose` × 9, `read` × 48；按风险：`high` × 4, `low` × 49, `medium` × 23；approval required：28，其中 approval 后自动 commit：6。model-visible `61` / 隐藏 `15`；legacy `14`。每个工具的参数完整 JSON schema、schema hash、sequential 标志和结果字符上限逐项列在报告 `agent_tools` 中；以下表便于审阅签名/策略差异。

| 工具名 | category | access / risk | 需批准 / 自动提交 | 模型可见 | legacy | 串行 | 结果字符上限 | 参数 schema SHA-256 前缀 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| analyze_chapter_semantics | story.semantics | read / low | 否 / 否 | 是 | 否 | 否 | 28000 | 26e340ecda9dcb10 |
| apply_patch | workspace.write | mutate / medium | 是 / 否 | 是 | 否 | 是 | 20000 | c6c3db1512de852f |
| ask_story_direction | conversation.story_direction | read / low | 否 / 否 | 是 | 否 | 是 | 20000 | 3714b2592e26d0f9 |
| ask_user_question | conversation.question | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 7a7529b545da7bfe |
| create_story_audit | story.review | mutate / medium | 是 / 否 | 是 | 否 | 是 | 20000 | 6ca9c65283f9322a |
| create_story_card_set | story.narrative | mutate / medium | 是 / 否 | 否 | 是 | 是 | 20000 | 5cc4a3aa2844415a |
| create_story_delivery | story.delivery | mutate / high | 是 / 否 | 是 | 否 | 是 | 20000 | 0bfe4aad5cd3e0bb |
| create_story_narrative_run | story.narrative | mutate / medium | 是 / 否 | 是 | 否 | 是 | 20000 | 84c4ebdc1908005d |
| create_story_setting_run | story.narrative | mutate / medium | 是 / 否 | 是 | 否 | 是 | 20000 | d6d5efbdb61e1040 |
| diff_story_commit | story.history | read / low | 否 / 否 | 是 | 否 | 否 | 24000 | 647dfdbaf77bda50 |
| discard_story_card_set | story.narrative | mutate / medium | 是 / 否 | 否 | 是 | 是 | 20000 | 1e7cc2004a536aa9 |
| draw_cards | conversation.story_direction | read / low | 否 / 否 | 否 | 是 | 是 | 20000 | 3714b2592e26d0f9 |
| find_story_semantic_references | story.semantics | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 807cf183a526920f |
| forget_agent_memory | agent.memory | mutate / medium | 是 / 否 | 是 | 否 | 是 | 12000 | 5385b03e5386714e |
| get_agent_memory | agent.memory | read / low | 否 / 否 | 是 | 否 | 否 | 12000 | 46aa35f53d5e9335 |
| get_agent_runtime | runtime.read | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | e3b96fabb3c3281b |
| get_current_context | story.context | read / low | 否 / 否 | 是 | 否 | 是 | 80000 | e3b96fabb3c3281b |
| get_story_card_set | story.narrative | read / low | 否 / 否 | 否 | 是 | 否 | 24000 | 911aa394288e3918 |
| get_story_delivery | story.delivery | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | de57f1f096eb2034 |
| get_story_entity | story.entities | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 77fe62bf6865caba |
| get_story_fact | story.facts | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 77fe62bf6865caba |
| get_story_graph | story.graph | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | e3b96fabb3c3281b |
| get_story_narrative_run | story.narrative | read / low | 否 / 否 | 是 | 否 | 否 | 24000 | c383229213b567fe |
| get_story_project | story.project | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | e3b96fabb3c3281b |
| get_story_relationship | story.relationships | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 77fe62bf6865caba |
| get_story_rules | story.rules | read / low | 否 / 否 | 是 | 否 | 否 | 80000 | e3b96fabb3c3281b |
| get_story_thread | story.threads | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 77fe62bf6865caba |
| git_diff | workspace.git | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | dc2674c5092229eb |
| git_status | workspace.git | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 3d5a06e9d0ddda54 |
| list_directory | workspace.read | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 470c420ed62bd162 |
| list_pending_proposals | story.proposals | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 48afbdcf25c63fea |
| list_skills | skills.catalog | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 42a729827568d695 |
| list_story_audits | story.review | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | b871f70354edf197 |
| list_story_card_sets | story.narrative | read / low | 否 / 否 | 否 | 是 | 否 | 20000 | c295b4665fec7b6c |
| list_story_chapters | story.chapters | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | b30a4559bb430fd6 |
| list_story_commits | story.history | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 6eb4405fd0da8155 |
| list_story_deliveries | story.narrative | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | a8c4e1c671b90c2c |
| list_story_diagnostics | story.diagnostics | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | e3b96fabb3c3281b |
| list_story_draft_candidates | story.narrative | read / low | 否 / 否 | 否 | 是 | 否 | 20000 | 6c6a96fc139849e3 |
| list_story_entities | story.entities | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 89aa085a54b0d782 |
| list_story_facts | story.facts | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 73785a6d213c897c |
| list_story_findings | story.review | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 17a79270015e85aa |
| list_story_narrative_runs | story.narrative | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 54c5e553a5a5c643 |
| list_story_relation_types | story.relationships | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | e3b96fabb3c3281b |
| list_story_relationships | story.relationships | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 063bae9e1cd642c1 |
| list_story_setting_candidates | story.narrative | read / low | 否 / 否 | 是 | 否 | 否 | 24000 | 11c41b829cee0c36 |
| list_story_threads | story.threads | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 225418040f6b9785 |
| manage_chapter | story.chapters | mutate / medium | 是 / 是 | 是 | 否 | 是 | 20000 | ab54cc50c396e830 |
| manage_skill | skills.write | mutate / high | 是 / 否 | 是 | 否 | 是 | 20000 | 6002b90857f59ac6 |
| preview_story_context | story.context | read / low | 否 / 否 | 是 | 否 | 否 | 32000 | 2636841ca5617b37 |
| preview_story_delivery | story.delivery | read / low | 否 / 否 | 是 | 否 | 否 | 28000 | 6a5171eb1d8892d1 |
| propose_agent_memory | agent.memory | mutate / medium | 是 / 否 | 是 | 否 | 是 | 12000 | a0d8655cbc41ae15 |
| read_chapter | story.read | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | f9e64cb912bb76d7 |
| read_file | workspace.read | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | c881747410087ee6 |
| refactor_story_semantics | story.propose | mutate / medium | 是 / 是 | 是 | 否 | 是 | 20000 | 4e9af045bed48db1 |
| replace_story_card | story.narrative | mutate / medium | 是 / 否 | 否 | 是 | 是 | 20000 | 19199f5c238193f3 |
| run_bash | workspace.command | mutate / high | 是 / 否 | 否 | 否 | 是 | 20000 | 3dfe2401af7c10e5 |
| run_story_narrative | story.narrative | mutate / high | 是 / 否 | 是 | 否 | 是 | 20000 | a2cd890cc745b39f |
| search_agent_memory | agent.memory | read / low | 否 / 否 | 是 | 否 | 否 | 24000 | a69fa0b2f393e84a |
| search_files | workspace.read | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 3c5a1a4286fa795e |
| search_story | story.read | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | 98344ab85ef43a99 |
| search_story_context | story.context | read / low | 否 / 否 | 是 | 否 | 否 | 28000 | f84d734beab0fd1d |
| select_story_card | story.narrative | mutate / medium | 是 / 否 | 否 | 是 | 是 | 20000 | 1caa14c727bc651f |
| stage_chapter_change | story.propose | propose / medium | 是 / 否 | 否 | 是 | 是 | 20000 | ab54cc50c396e830 |
| stage_entity_change | story.propose | propose / medium | 是 / 是 | 是 | 否 | 是 | 20000 | 6bde9f151d57262e |
| stage_fact_change | story.propose | propose / medium | 是 / 是 | 是 | 否 | 是 | 20000 | 6cc2eec7bd17d3e4 |
| stage_relationship_change | story.propose | propose / medium | 是 / 是 | 是 | 否 | 是 | 20000 | 27b9aff05cbc7c3f |
| stage_semantic_refactor | story.propose | propose / medium | 是 / 否 | 否 | 是 | 是 | 20000 | 4e9af045bed48db1 |
| stage_story_change | story.propose | propose / medium | 是 / 否 | 否 | 是 | 否 | 20000 | fa184e99a4158dc7 |
| stage_story_draft_candidate | story.narrative | propose / medium | 是 / 否 | 否 | 是 | 是 | 20000 | e87e17e6cf3050f1 |
| stage_story_setting_candidates | story.narrative | propose / medium | 是 / 否 | 否 | 是 | 是 | 20000 | 1eaede6f43743107 |
| stage_thread_change | story.propose | propose / medium | 是 / 是 | 是 | 否 | 是 | 20000 | d9d886406aa81637 |
| update_story_card | story.narrative | mutate / low | 是 / 否 | 否 | 是 | 是 | 20000 | 961f18b86a694353 |
| view_skill | skills.content | read / low | 否 / 否 | 是 | 否 | 否 | 20000 | dd20aa1a347f2c59 |
| write_chapter | story.write | mutate / medium | 是 / 否 | 是 | 否 | 是 | 20000 | 0d8512421722a873 |
| write_file | workspace.write | mutate / medium | 是 / 否 | 是 | 否 | 是 | 20000 | 6b68ddd54137f571 |

## 5. CLI、配置与环境变量

安装入口来自 `pyproject.toml`：`storyide → backend.cli:main`，`storyide-mcp → mcp_server:main`；开发入口 `run.py` 仍保留。CLI bind 先 `STORYIDE_HOST` / `PORT`，否则读已载入 `config['server']`，再回退 `127.0.0.1` / `8000`；源码树可按 config 开 reload，installed layout 强制关闭。

| 配置面 | 当前实际优先级 / 形状 |
| --- | --- |
| 配置文件 | `STORYIDE_CONFIG_FILE` 显式覆盖（文件不存在直接 `FileNotFoundError`）→ 源码/应用根 `config.yaml` → cwd `config.yaml`；三者全无时导入失败。当前值在 import `backend.main` 时读并合并，不是每个 app 的独立配置。 |
| 版本 | 应用根 `VERSION` → cwd `VERSION` → installed package metadata；都缺失会显式失败。 |
| app 名/host | `APP_NAME` → config/default；`STORYIDE_HOST` 覆盖 config server.host。 |
| auth | `AUTHENTICATION_ENABLED` 可覆盖 enabled；password/API key/secret key 的 env 变量覆盖相应 config 字段；当前默认 auth disabled。认证打开但无凭据或默认 session secret 会记 critical/error log。 |
| notes/plugins | `NOTES_DIR`、`PLUGINS_DIR` 覆盖 config.storage 路径；`STORY_PROJECT_ID` 选默认故事项目。 |
| theme/share/upload/archive/UI | `DEFAULT_THEME`、`SHARE_PUBLIC_ORIGIN`、各 `UPLOAD_MAX_*_MB`、`ARCHIVE_MAX_FOLDER_MB`、`AUTOSAVE_DELAY_MS`、`ALREADY_DONATED`、`DEMO_MODE` 等按 main 模块 env 覆盖。 |
| provider/凭据/cache | `STORYIDE_PROVIDER`、`STORYIDE_MODEL`、`STORYIDE_BASE_URL`、`STORYIDE_API_KEY`、OpenCode/XDG/AppData/LocalAppData cache/config 环境由 `ai`/`provider_credentials` 读取；Embedding/Reranker key 在 `story_rag`。provider secrets 在安装级凭据路径，未发现写入 project story DB 的 provider key 列。 |
| Agent | `STORYIDE_AGENT_REASONING_EFFORT` 在 agent service 读取。 |

| 模块 | 采集到的 environment names |
| --- | --- |
| `backend/agent_service.py` | `STORYIDE_AGENT_REASONING_EFFORT` |
| `backend/ai.py` | `LOCALAPPDATA`, `OPENCODE_AUTH_FILE`, `STORYIDE_API_KEY`, `STORYIDE_BASE_URL`, `STORYIDE_MODEL`, `STORYIDE_MODELS_DEV_CACHE_FILE`, `STORYIDE_PROVIDER`, `XDG_CACHE_HOME`, `XDG_DATA_HOME` |
| `backend/cli.py` | `PORT`, `STORYIDE_HOST` |
| `backend/main.py` | `ALREADY_DONATED`, `APP_NAME`, `ARCHIVE_MAX_FOLDER_MB`, `AUTHENTICATION_API_KEY`, `AUTHENTICATION_ENABLED`, `AUTHENTICATION_PASSWORD`, `AUTHENTICATION_SECRET_KEY`, `AUTOSAVE_DELAY_MS`, `DEFAULT_THEME`, `DEMO_MODE`, `NOTES_DIR`, `PLUGINS_DIR`, `SHARE_PUBLIC_ORIGIN`, `STORYIDE_HOST`, `STORY_PROJECT_ID`, `UPLOAD_MAX_AUDIO_MB`, `UPLOAD_MAX_IMAGE_MB`, `UPLOAD_MAX_NOTE_MB`, `UPLOAD_MAX_PDF_MB`, `UPLOAD_MAX_VIDEO_MB` |
| `backend/provider_credentials.py` | `APPDATA`, `OPENCODE_AUTH_FILE`, `XDG_CONFIG_HOME` |
| `backend/story_rag.py` | `STORYIDE_EMBEDDING_API_KEY`, `STORYIDE_RERANKER_API_KEY` |

## 6. SQLite、事务、快照、备份与删除

- 临时 vault 的 Story State schema `storyide-story-state` v2（target v2），DB 位于 `<temporary-root>/vault/.storyide/story.sqlite3`。探针初始化得到 49 张业务表、49 个非 SQLite 内建索引；完整 column type/not-null/default/PK、CREATE TABLE 与 index SQL 在 JSON `database`。
- 全表：`agent_memory_chunks`, `agent_memory_events`, `agent_memory_items`, `agent_profiles`, `agent_v2_artifacts`, `agent_v2_attempts`, `agent_v2_checkpoints`, `agent_v2_events`, `agent_v2_history_envelopes`, `agent_v2_interactions`, `agent_v2_operations`, `agent_v2_sessions`, `agent_v2_turns`, `card_sets`, `chapter_revisions`, `chapters`, `delivery_artifacts`, `document_operations`, `documents`, `draft_candidates`, `entities`, `facts`, `narrative_runs`, `projects`, `proposals`, `relationship_episodes`, `relationships`, `schema_meta`, `setting_candidates`, `story_audits`, `story_cards`, `story_catalog_members`, `story_catalogs`, `story_cognitions`, `story_commits`, `story_disclosures`, `story_events`, `story_findings`, `story_job_events`, `story_job_idempotency`, `story_jobs`, `story_position_edges`, `story_positions`, `story_proposal_meta`, `story_review_idempotency`, `story_thread_nodes`, `story_visibility_grants`, `story_waivers`, `threads`。
- 全索引：`idx_agent_memory_chunks_search`, `idx_agent_memory_events_scope`, `idx_agent_memory_items_fingerprint`, `idx_agent_memory_items_scope`, `idx_agent_profiles_project`, `idx_agent_v2_artifacts_session`, `idx_agent_v2_artifacts_target`, `idx_agent_v2_attempts_claim`, `idx_agent_v2_attempts_one_active`, `idx_agent_v2_checkpoints_turn`, `idx_agent_v2_events_session_sequence`, `idx_agent_v2_history_status`, `idx_agent_v2_interactions_pending`, `idx_agent_v2_operations_turn`, `idx_agent_v2_turns_session`, `idx_card_sets_project_chapter`, `idx_card_sets_project_idempotency`, `idx_chapter_revisions_chapter_created`, `idx_chapters_project_order`, `idx_delivery_artifacts_project_created`, `idx_documents_project_id`, `idx_documents_project_path`, `idx_draft_candidates_project_chapter`, `idx_entities_project_kind`, `idx_facts_project_object`, `idx_facts_project_subject`, `idx_narrative_runs_project_chapter`, `idx_proposals_project_idempotency`, `idx_proposals_project_status`, `idx_relationship_episodes_project_relationship`, `idx_relationships_project`, `idx_relationships_project_target`, `idx_setting_candidates_project_run`, `idx_story_cards_project_set_position`, `idx_story_catalog_members_project_catalog`, `idx_story_catalogs_project_parent`, `idx_story_cognitions_project_knower`, `idx_story_commits_project_created`, `idx_story_disclosures_project_record`, `idx_story_events_project_position`, `idx_story_findings_audit_status`, `idx_story_job_events_project_job`, `idx_story_jobs_project_status`, `idx_story_position_edges_project_kind`, `idx_story_positions_project_ordinal`, `idx_story_thread_nodes_project_thread`, `idx_story_visibility_grants_project_record`, `idx_story_waivers_finding`, `idx_threads_project_updated`。
- Story snapshot section（25）：`audits`, `catalog_members`, `catalogs`, `chapter_revisions`, `chapters`, `cognitions`, `disclosures`, `entities`, `events`, `facts`, `findings`, `job_events`, `jobs`, `narrative`, `position_edges`, `positions`, `project`, `proposal_meta`, `proposals`, `relationship_episodes`, `relationships`, `thread_nodes`, `threads`, `visibility_grants`, `waivers`。schema snapshot 与 backup manifest 都从 store 当前生成；项目 deletion inventory 有 47 张 scoped tables。删除真实执行的顺序记录于 `project_deletion_behavior.table_order`，未用字母排序替代服务端顺序。
- ZIP manifest：format `storyide-backup`，schema `storyide-story-state` v2；包含成员 `story.sqlite3`，计数 45 张表。排除的全局表由 schema/dump contract 表示；临时 probe 项目 Alpha ZIP 中 Beta 行数 `0`。
- 删除 scoped inventory（47）：`agent_memory_chunks`, `agent_memory_events`, `agent_memory_items`, `agent_profiles`, `agent_v2_artifacts`, `agent_v2_attempts`, `agent_v2_checkpoints`, `agent_v2_events`, `agent_v2_history_envelopes`, `agent_v2_interactions`, `agent_v2_operations`, `agent_v2_sessions`, `agent_v2_turns`, `card_sets`, `chapter_revisions`, `chapters`, `delivery_artifacts`, `document_operations`, `documents`, `draft_candidates`, `entities`, `facts`, `narrative_runs`, `proposals`, `relationship_episodes`, `relationships`, `setting_candidates`, `story_audits`, `story_cards`, `story_catalog_members`, `story_catalogs`, `story_cognitions`, `story_commits`, `story_disclosures`, `story_events`, `story_findings`, `story_job_events`, `story_job_idempotency`, `story_jobs`, `story_position_edges`, `story_positions`, `story_proposal_meta`, `story_review_idempotency`, `story_thread_nodes`, `story_visibility_grants`, `story_waivers`, `threads`。
- 事务：`StoryStateStore.transaction()` 以实例 `ContextVar` 复用嵌套调用中的同一 SQLite connection；最外层 `BEGIN`，`immediate=True` 时 `BEGIN IMMEDIATE`，并统一 commit/rollback/close。canonical mutation + commit snapshot/失效标记应由一个用例事务持有，提取协作者不能各自提交。`DocumentService` 是文件与 SQLite 操作日志协调者；`DocumentStore` journal 记录 `running/applied/failed/outcome_unknown`，进程中断不盲目重做。
- 本轮并发缺陷：`register` 与 `begin_operation` 原为 deferred transaction 的读后写升级，独立创建竞争时发生 `SQLITE_BUSY` / `SQLITE_BUSY_SNAPSHOT`；两处改为 `BEGIN IMMEDIATE` 并由 RED/GREEN 检验 8 个独立路径都已登记。该写入修复没有新增列、表或 schema 版本。

## 7. 模块职责、现行调用图和迁移批次

探针 AST 遍历 `backend/**/*.py`，得到 `58` 个模块、189 条源码字面 import 边。它不覆盖 `importlib`/运行时插件动态加载，图仅作为静态证据。强连通分量当前包括：`agent_core.messages ↔ agent_core.types`；`note_index ↔ utils`；以及以 `agent_tools / story_state / context / document / story services` 为主体的 19 模块组件。原始逐模块邻接表在 JSON `backend_import_graph`。

目标路径是按 R 计划锁定的候选归属，不声称当前已经移动；保留模块明确标“留在当前 path”，仅在真实调用需要拆分时动手。下表覆盖 58 个 backend module；路由表覆盖所有 main handler，工具表覆盖所有 registry entry。Caller 列为后端模块直接 importer；全部模块级类/函数名（含 private compatibility symbols）在 JSON `backend_symbols`，完整邻接在 JSON `backend_import_graph`。报告包含 58 个模块的 1278 个模块级 function/class declarations；route/tool 表逐项给出 main handler 与 registry entry。

| 当前模块 | R 批次 | 公开符号样本 | 后端直接调用者 | 候选目标模块/兼容面 | 事务 / 生命周期 / project owner | 迁移状态 |
| --- | --- | --- | --- | --- | --- | --- |
| `backend` | R02 / R08 | — | `backend.cli`, `backend.document_service`, `backend.main`, `backend.story_knowledge`, `backend.utils` | 保持包根与发行入口兼容；配置/运行时实现进入 `backend/bootstrap/` | `backend/__init__.py` 包兼容面；被 `backend.cli`、`document_service`、`main`、`story_knowledge`、`utils` 引用 | 未迁移 |
| `backend.agent_authorization` | R06 | `normalize_authorization_mode`, `ToolAuthorization`, `decide_tool_authorization` | `backend.agent_service`, `backend.agent_store`, `backend.agent_tools` | 保持纯授权策略模块；工具网关与 Agent 用例共用 | 工具批准策略；`AgentService` / 网关负责调用身份与批准绑定 | 未迁移 |
| `backend.agent_contracts` | R03 / R06 | `AgentRequestModel`, `AgentSessionRequest`, `AgentSessionUpdateRequest`, `AgentAuthorizationRequest`（另 14 个；入口/契约见 JSON） | `backend.agent_service`, `backend.agent_store`, `backend.main` | HTTP DTO 与 Agent wire DTO 按调用者拆分；没有差异时留在当前模块 | 请求/响应模型；`main`、`AgentService`、`AgentStore` | 未迁移 |
| `backend.agent_core` | R06（保留） | — | 后端无直接 importer | 保留通用模型循环的 facade，不加入故事用例 | core 导出；具体调用见 agent_core 子图 | 未迁移 |
| `backend.agent_core.agent` | R06（保留） | `AgentState`, `Agent` | 后端无直接 importer | 保留 `Agent` 公共入口与循环协调 | 通用 Agent 实现；内部调用 agent_loop / cancellation / queues / events / types | 未迁移 |
| `backend.agent_core.agent_loop` | R06（保留） | `TurnEndContext`, `PrepareNextTurnContext`, `AgentLoopConfig`, `run_agent_loop`（另 1 个；入口/契约见 JSON） | `backend.agent_core.agent`, `backend.agent_runtime.runner` | 保留 `AgentLoop` 通用运行算法 | CoreHarness 与 Agent | 未迁移 |
| `backend.agent_core.cancellation` | R06（保留） | `CancellationToken` | `backend.agent_core.agent`, `backend.agent_service` | 保留通用 cancellation token | Agent 与 AgentService | 未迁移 |
| `backend.agent_core.events` | R06（保留） | `AgentStart`, `AgentEnd`, `TurnStart`, `TurnEnd`（另 7 个；入口/契约见 JSON） | `backend.agent_core.agent`, `backend.agent_core.agent_loop`, `backend.agent_core.tool_execution`, `backend.agent_runtime.event_projection`, `backend.agent_runtime.runner` | 保留引擎事件类型 | Agent / runtime runner / projector | 未迁移 |
| `backend.agent_core.messages` | R06（保留） | `ToolStateChanges`, `TranscriptTools`, `content_text`, `to_tool_declaration`（另 20 个；入口/契约见 JSON） | `backend.agent_core`, `backend.agent_core.agent`, `backend.agent_core.agent_loop`, `backend.agent_core.types`, `backend.agent_runtime.provider`, `backend.agent_runtime.runner` | 保留通用消息与工具声明 codec | core 与 runtime Provider/runner；与 `agent_core.types` 有静态循环 | 未迁移 |
| `backend.agent_core.queues` | R06（保留） | `MessageQueue` | `backend.agent_core.agent` | 保留通用消息队列 | Agent | 未迁移 |
| `backend.agent_core.stream` | R06（保留） | `EventStream` | `backend.agent_core` | 保留事件流原语 | core facade | 未迁移 |
| `backend.agent_core.tool_execution` | R06（保留） | `tool_call_blocks`, `FinalizedToolCall`, `ToolBatch`, `error_result`（另 1 个；入口/契约见 JSON） | `backend.agent_core.agent_loop` | 保留通用工具执行与结果归一 | AgentLoop | 未迁移 |
| `backend.agent_core.types` | R06（保留） | `now_ms`, `StopReason`, `TextContent`, `ThinkingContent`（另 24 个；入口/契约见 JSON） | `backend.agent_core`, `backend.agent_core.agent`, `backend.agent_core.agent_loop`, `backend.agent_core.messages`, `backend.agent_core.tool_execution`, `backend.agent_runtime.checkpoint`（另 7 个；见 JSON import graph） | 保留通用引擎类型；避免故事 DTO 泄入 | core 与 runtime；与 `agent_core.messages` 有静态循环 | 未迁移 |
| `backend.agent_harness` | R06 | `HarnessEvent`, `ExecutionPlan`, `build_execution_plan`, `context_token_budget`（另 4 个；入口/契约见 JSON） | `backend.agent_runtime.event_projection`, `backend.agent_runtime.runner`, `backend.agent_service`, `backend.agent_tools`, `backend.ai`, `backend.story_rag` | 保留宿主策略/上下文预算模块；用例与工具 adapter 单向依赖 | AgentService、runtime projector/runner、AI 与 RAG | 未迁移 |
| `backend.agent_limits` | R06 | `redact_secrets`, `serialized_size`, `bounded_value`, `payload_too_large` | `backend.agent_contracts`, `backend.agent_harness`, `backend.agent_runtime.event_projection`, `backend.agent_runtime.provider`, `backend.agent_service`, `backend.agent_skills`, `backend.agent_tool_proposals`（另 2 个；见 JSON import graph） | 保留边界序列化/截断规则，登记 HTTP 与工具共享调用 | contracts、harness、runtime、service、skills、store、tools | 未迁移 |
| `backend.agent_memory` | R06 / R07 | `AgentMemoryError`, `AgentMemoryConflict`, `AgentMemoryLimitError`, `partition_memory_sources`（另 2 个；入口/契约见 JSON） | `backend.agent_service`, `backend.agent_tools`, `backend.context_builder`, `backend.context_prep`, `backend.main`, `backend.story_backup` | 保留 Agent memory service；备份只通过 R07 backup API | AgentService、tools、context、main、story_backup | 未迁移 |
| `backend.agent_runtime` | R06（保留） | — | 后端无直接 importer | 保留 runtime 包导出，不另建会话协议 | runtime envelope export | 未迁移 |
| `backend.agent_runtime.checkpoint` | R06（保留） | `tools_fingerprint`, `checkpoint_from_pause`, `checkpoint_from_legacy_batch`, `as_record`（另 6 个；入口/契约见 JSON） | `backend.agent_runtime.runner`, `backend.agent_service` | 保留 checkpoint、resume 与旧协议恢复 | runner、AgentService | 未迁移 |
| `backend.agent_runtime.envelope` | R06（保留） | `is_terminal`, `SecretReference`, `PendingInteraction`, `HostOutcome`（另 1 个；入口/契约见 JSON） | `backend.agent_runtime`, `backend.agent_runtime.checkpoint`, `backend.agent_runtime.history` | 保留 durable outcome/checkpoint wire envelope | runtime facade、checkpoint、history | 未迁移 |
| `backend.agent_runtime.event_projection` | R06（保留） | `EventProjector` | `backend.agent_runtime.runner` | 保留内部→公开事件投影唯一实现 | CoreHarness runner | 未迁移 |
| `backend.agent_runtime.extensions` | R06（保留） | `Extension`, `extension_of`, `tool_names_for`, `core_tools_for`（另 1 个；入口/契约见 JSON） | `backend.agent_runtime.runner` | 保留工具扩展选择与 core tool eligibility | runner | 未迁移 |
| `backend.agent_runtime.history` | R06（保留） | `MigrationBlocked`, `MigrationResult`, `migrate_history`, `core_history_json`（另 7 个；入口/契约见 JSON） | `backend.agent_runtime.selection`, `backend.agent_service` | 保留历史 codec/migration 与 UNKNOWN 输入策略 | selection 与 AgentService | 未迁移 |
| `backend.agent_runtime.provider` | R06（保留） | `classify_http_failure`, `provider_failure`, `ProviderCapability`, `capability_for`（另 5 个；入口/契约见 JSON） | `backend.agent_service` | 保留 Provider wire adapter；配置快照归 R02 | AgentService | 未迁移 |
| `backend.agent_runtime.runner` | R06（保留） | `CoreRunOutcome`, `CoreHarness` | `backend.agent_service` | 保留 core host runner 与单回合执行协调 | AgentService | 未迁移 |
| `backend.agent_runtime.selection` | R06（保留） | `EngineDecision`, `decide_engine` | `backend.agent_service` | 保留引擎选择与决策记录 | AgentService | 未迁移 |
| `backend.agent_runtime.tools` | R06（保留） | `run_gateway_tool`, `argument_validator_for`, `core_tools`, `suspension_payload`（另 2 个；入口/契约见 JSON） | `backend.agent_runtime.checkpoint`, `backend.agent_runtime.event_projection`, `backend.agent_runtime.extensions`, `backend.agent_runtime.runner` | 保留 gateway 调用边界与 adapter contract | checkpoint/projector/extensions/runner | 未迁移 |
| `backend.agent_service` | R06 | `AgentEngineBlocked`, `AgentContextPreviewConflict`, `CoreRunCanceled`, `CoreRunFailed`（另 2 个；入口/契约见 JSON） | `backend.main` | 提取到 `backend/application/agent_service.py` 候选；`backend.main` 只兼容委托 | HTTP 路由、checkpoint/history/runner/store/context/document/story | 部分迁移：任务/审批/SSE host 协调分出组件；其余 durable use cases 仍由此服务持有 |
| `backend.agent_skills` | R06 / R07 | `SkillError`, `project_skill_roots`, `SkillRuntime` | `backend.agent_harness`, `backend.agent_tools`, `backend.project_text` | 技能纯规则与文件读写边界分开；保留受限 workspace path | harness、tools、project_text | 未迁移 |
| `backend.agent_store` | R06（保留） | `AgentConflict`, `AgentExpired`, `assert_attempt_transition`, `AgentStore` | `backend.agent_runtime.checkpoint`, `backend.agent_runtime.runner`, `backend.agent_runtime.selection`, `backend.agent_service`, `backend.agent_tools`, `backend.main` | 保留 durable Agent SQLite store；事务仍复用 StoryStateStore | runtime、AgentService、tools、main | 未迁移 |
| `backend.agent_tool_outcomes` | R06（保留） | `ToolOutcome`, `ToolRejected`, `ToolArgsInvalid`, `ToolDeferred`（另 4 个；入口/契约见 JSON） | `backend.agent_runtime.checkpoint`, `backend.agent_runtime.tools`, `backend.agent_tools` | 保留 typed tool outcome codec | runtime tools/checkpoint 与工具 adapter | 未迁移 |
| `backend.agent_tool_contracts` | R06 | `AgentToolContext`, `ToolDefinition`, `ToolAccess`, `ToolHandler`, `ToolPreview` | `backend.agent_tools` | 只放 server-owned tool context 与元数据类型；不拥有 handler/gateway/registry | Agent tools facade；runtime/service 继续经兼容导出 | 已迁移 |
| `backend.agent_tool_context` | R06 | `get_current_context` | `backend.agent_tools` | 持有当前上下文读取 handler；旧 facade 用薄 wrapper 绑定原有可注入 `build_context` seam | 工具 registry 与既有 monkeypatch/注入调用面 | 已迁移；prepared bundle、budget、manifest 不变 |
| `backend.agent_tool_files` | R06 | `list_directory`, `read_file`, `search_files`, `write_file`, `apply_patch` 与 previews | `backend.agent_tools` | 持有文件读写 handlers、统一 workspace/项目文本隐藏规则和直接章节写保护；章节 scope verdict 与 hash/diff helpers 经 facade 显式注入；DocumentService 的文件根与 workspace root 一致 | 工具 registry、write/search/context handlers 复用 helpers | 已迁移；范围顺序、CAS、journal 与输出合同保留 |
| `backend.agent_tool_memory` | R06 | `_memory_gate`, `_search_agent_memory`, `_get_agent_memory` | `backend.agent_tools` | 持有 memory read adapter；scope-aware reference judgement / 先判后切复用 `agent_tool_scope`，项目记忆实际存取仍由 `AgentMemoryStore` 单一负责 | 唯一 catalog 与旧工具 handler 调用方 | 已迁移；记忆投影、unjudged 计数与工具回包不变；提案/forget 写 handlers 仍在 facade |
| `backend.agent_tool_story_reads` | R06 | `_get_story_entity`, `_get_story_relationship`, `_get_story_fact`, `_get_story_thread` | `backend.agent_tools` | 持有按 ID 直接读正典记录 handlers；逐条范围裁定/信念投影与安全 scrub 调用 `agent_tool_scope` 唯一实现 | 唯一 catalog、工具 scope/inventory 回归与原兼容调用方 | 已迁移；模型侧被挡/不存在的同态、withheld 身份与 author audit 保留 |
| `backend.agent_tool_proposals` | R06 | `_stage_typed_proposal`, `_stage_entity_change`, `_stage_relationship_change`, `_stage_fact_change`, `_stage_thread_change`, `_stage_chapter_change`, `_stage_semantic_refactor`, `_stage_story_change` | `backend.agent_tools` | 持有 typed proposal 构造与 staging handler；只创建候选、不直接应用正典；schema/事务仍归 Store，批准提交留在现有授权路径 | 唯一工具 registry 与兼容 facade | 已迁移；候选状态、expected revision、commit message 与 operation identity 保留 |
| `backend.agent_tool_registry` | R06 | `build_story_tool_catalog`, `MAX_CONTEXT_TOOL_RESULT_CHARS`, `MAX_STORY_RULES_TOOL_RESULT_CHARS` | `backend.agent_tools` | 唯一工具定义目录，拥有 name/schema/access/risk/approval/visibility/result limit 元数据；handlers 通过显式 mapping 注入，模块不反向 import facade | `AgentToolRegistry` compatibility builder；tool inventory tests | 已迁移；76 项工具名、顺序与定义合同保持 |
| `backend.agent_tool_schemas` | R06 | `StrictToolArgs`, `_validate_nested_payload`, 各工具参数模型 | `backend.agent_tools`, `backend.agent_tool_proposals` | 只放 Pydantic tool input schema 与递归边界；旧符号从 facade 同对象导出 | Agent tools facade / argument validator | 已迁移 |
| `backend.agent_tool_skills` | R06 / R07 | `skill_runtime`, `list_skills`, `view_skill`, `preview_manage_skill`, `manage_skill` | `backend.agent_tools` | 持有 Skills tool adapters；路径/隐藏规则复用 `agent_tool_workspace` 与 `agent_tool_files`，底层发现/写入仍归 `agent_skills.SkillRuntime` | 唯一 tool catalog 与旧私有符号兼容调用面 | 已迁移；项目 Skill 隐藏、excluded 计数、截断和 preview hash 保持 |
| `backend.agent_tool_scope` | R06 / R07 | `resolve_turn_scope`, `tool_scope`, `scope_history_for_turn`, `_scope_window`, `_unique_withheld`, `_record_verdict`, `_record_scope_details`, `_project_direct_cognitive_record`, `_withheld_record`, `_records_inside`, `_project_history_tree`, `_judgeable`（及历史载体解析 helpers） | `backend.agent_service`, `backend.agent_tools`, `backend.agent_tool_files`, `backend.agent_tool_memory`, `backend.agent_tool_story_reads` | 单一 turn POV/scope 与 fail-closed 入口；唯一持有历史 tool-result 身份抽取、范围复判、人物认知投影/withhold、单记录直接判定、先判后切与 project-scoped judgeable 过滤。AgentService 直接依赖；`agent_tools` 只保留同对象兼容导出 | AgentService 历史准备、story/read 与 memory adapters、旧工具调用方 | 已迁移；Store policy 与 durable history codec 不变 |
| `backend.agent_tool_workspace` | R06 | `workspace_root`, `workspace_path_text`, `workspace_path` | `backend.agent_tools`, `backend.agent_tool_files`, `backend.agent_tool_proposals` | 单一 workspace root/path 校验，阻止越界和隐藏路径 | 文件、写入、命令工具兼容 facade | 已迁移 |
| `backend.agent_event_stream` | R06 | `AgentEventFanout` | `backend.agent_service` | 仅持有 project/session bounded volatile subscriber queues；durable event log 与公开投影仍由 Store/contract owner 控制 | `AgentService._publish`, `AgentService.events_stream` | 已迁移；队列只是唤醒信号，重连/顺序由 durable log 保证 |
| `backend.agent_interaction_host` | R06 | `PendingDecision`, `resolve_pending_decision` | `backend.agent_service` | 纯选择/decision/event payload 规则；不处理交互 CAS、持久化、幂等恢复或调度 | `AgentService.resolve_interaction` | 已迁移；CAS/attempt resume 留在原持久化链 |
| `backend.agent_task_host` | R06 | `AgentTaskHost`, `TurnRunner` | `backend.agent_service` | 当前服务实例 task/token 唯一 owner，负责 turn 去重、完成回收与关闭宽限期 | `AgentService.start`, `shutdown`, `_schedule_turn`；私有旧状态访问点为同一字典视图 | 已迁移；单循环、取消 fencing 与 unknown 恢复保持 |
| `backend.agent_turn_order` | R06 | `AgentTurnOrder`, `CancellationState` | `backend.agent_service` | project/session 条件通知和单会话 turn 排序；turn 状态仍由 AgentStore 读取 | `AgentService._wait_for_turn_order`, `_notify_session` | 已迁移；跨进程 250ms durable poll 保留 |
| `backend.agent_tools` | R06 | `AgentLoopCircuitOpen`, `AgentPlanBudgetExceeded`, `AgentPlanPhaseViolation`, `ToolLoopGuard`（另 73 个；入口/契约见 JSON） | `backend.agent_harness`, `backend.agent_runtime.checkpoint`, `backend.agent_runtime.extensions`, `backend.agent_runtime.runner`, `backend.agent_runtime.tools`, `backend.agent_service` | 保留唯一 authorization/journal gateway 与兼容 handler 入口；tool definition catalog 委托 `agent_tool_registry`，各类 handler 通过显式 adapter map 接入。typed proposal commit finalizer 保留在批准网关中；其余 story/context、memory、files、command/Git 与 narrative workflow 实现归属到单一 owner | AgentService、runtime runner/gateway/extensions、harness 与原 Python callers | 已收口；单一工具目录、handler owner、authorization/preview/journal/lease 入口与旧兼容 facade 均有回归证据；无 HTTP/工具授权旁路 |
| `backend.ai` | R02 / R06 / R07 | `register_provider`, `reasoning_effort_options`, `agent_wire_headers`, `normalize_reasoning_effort`（另 23 个；入口/契约见 JSON） | `backend.agent_runtime.provider`, `backend.agent_service`, `backend.main`, `backend.story_job_worker`, `backend.story_rag`, `backend.http.routers.story_settings` | 保留 `get_model_settings_snapshot` 与模型设置 service 作为 vault-wide 非秘密 provider/model 配置 owner；API key 只由 adapter 入口现取，不复制进 AppRuntime 或 project ZIP | main、AgentService、RAG、job worker、runtime Provider、Story settings router | R07 验证项目删除保留 global provider/model 选择，外部凭据不进 ZIP（DEV-20260929-075） |
| `backend.cli` | R02 | `resolve_bind`, `main` | 后端无直接 importer | 保留 `backend.cli:main` 发行 facade；bind/config 复用 `bootstrap.config.resolve_server_bind` | pyproject console script `storyide`；run.py 的兼容边界 | R02 完成 |
| `backend.context_builder` | R05 / R06 | `estimate_context_tokens`, `truncate_context_tokens`, `collect_context_candidates`, `build_context` | `backend.agent_service`, `backend.agent_tool_context`, `backend.agent_tools`, `backend.context_prep`, `backend.main`, `backend.story_narrative` | 保留打包/manifest/fingerprint owner；ContextBundle fingerprint 直接包含最终 model_input SHA-256；Agent adapter 仅调用 prepared output | AgentService、tools、context_prep、main、narrative | R05 fingerprint 修复已完成 |
| `backend.context_prep` | R05 / R06 | `ContextRequestError`, `resolve_reader`, `prepare_task_context`, `check_preview` | `backend.agent_tools`, `backend.context_builder` | 保留候选选择、最终模型输入与预览绑定的唯一 owner | tools、context_builder；存在 context 双向 import | 未迁移 |
| `backend.document_service` | R04 / R06 | `TrashConfirmationRequired`, `DocumentService` | `backend.agent_tool_files`, `backend.agent_service`, `backend.main`, `backend.story_knowledge` | 保留/收敛为唯一文稿用例与跨文件/SQLite协调 owner；workspace write adapter 按解析后的 workspace root 构造 | HTTP、AgentService、story_knowledge、Agent file tools | 未迁移 |
| `backend.document_store` | R04 | `DocumentStore` | `backend.document_service`, `backend.story_backup` | 保留 document registry 与 operation journal；与 DocumentService 共用 StoryStateStore 事务 | DocumentService、story_backup | 未迁移 |
| `backend.export` | R07 | `parse_image_size_spec`, `get_media_as_base64`, `get_image_as_base64`, `strip_frontmatter`（另 7 个；入口/契约见 JSON） | `backend.http.routers.exports`, `backend.http.routers.sharing`, `backend.main`（兼容面） | 继续作为 HTML 导出/分享页面渲染器；HTTP status/theme/plugin hooks 归 routers，归档临时文件归 `archive_service` | authenticated note export 与 public share page | render service 保留；route/service 所有权经 R07 审核（DEV-20260929-075） |
| `backend.main` | R02 / R03–R07 | `validate_runtime_security`, `safe_error_message`, `resolve_static_root`, `VersionedStaticFiles`（另 258 个；入口/契约见 JSON） | 后端无直接 importer | config/runtime/lifecycle 已进入 `backend/bootstrap/`；system/presentation、projects/documents、story settings/context、chapter/semantic routes 已进入 `backend/http/routers/`；始终导出唯一 `backend.main:app` | CLI、MCP/根入口、测试和兼容 importer；main 保留必要的 handler/service 兼容导出并组合 router | R02 完成；R03 其余 story、Agent/SSE、share/export/static routes 进行中 |
| `backend.http.dependencies` | R03 | `auth_enabled`, `get_api_key`, `verify_api_key`, `require_auth`, `verify_password` | `backend.main`, `backend.http.routers.*` | 认证依赖读取当前 app runtime；main 保留同对象兼容导出 | API/page router auth、登录 adapter、测试 monkeypatch compatibility | 已迁移，剩余依赖组待做 |
| `backend.http.errors` | R03 | `safe_error_message`, `http_exception_handler`, `story_http_error`, `workflow_http_error`, `narrative_http_error` | `backend.main`、HTTP router handlers | 安全错误、Story revision、Provider/job 与 narrative 错误转换独立于 app 装配；main 保留同对象兼容导出并注册 handler | 业务 handler 与 FastAPI exception dispatch | error adapters 已迁移 |
| `backend.http.rate_limits` | R03 | `create_limiter`, `rate_limit` | `backend.main`, `backend.http.routers.documents` | limiter 每 app 创建；限速 wrapper 在请求时读取该 app 的 limiter，避免 import-time limiter 跨 app 共享 | app factory、受限 HTTP routes；`main.limiter` 保留兼容对象 | per-app limiter 已修复（DEV-20260929-036） |
| `backend.http.routers.context` | R03 | `search_story_rag`, `preview_story_context`, `get_story_rag_settings`, `update_story_rag_settings`, `get_story_agentic_rag_settings`, `update_story_agentic_rag_settings`, `list_story_agentic_rag_models`, `get_story_embedding_settings`, `update_story_embedding_settings`, `get_story_reranker_settings`, `update_story_reranker_settings` | `backend.main` router assembly | 通过当前 runtime 的 vault/project context 访问文稿和 Story store；不反向 import main；错误经共享 adapter 转换 | authenticated `/api/story/{rag,context,agentic-rag,embedding,reranker}*` routes；main 同对象兼容导出 | 已迁移（DEV-20260929-037） |
| `backend.http.routers.story_settings` | R03 | `scaffold_story_entry`, `list_story_rule_documents`, `get_story_project`, `update_story_project`, `get_story_model_settings`, `update_story_model_settings`, `list_story_model_settings_models`, `test_story_provider` | `backend.main` router assembly | Store、notes root、Provider settings 与测试请求都由当前 app runtime/project resolver 提供；main 同对象兼容导出 | authenticated `/api/story/scaffold`, rules, project, model-settings 和 AI test routes | 已迁移（DEV-20260929-038） |
| `backend.http.routers.chapters` | R03 / R04 | `list_story_chapters`, `promote_story_draft`, `create_story_chapter`, `get_story_chapter`, `list_story_chapter_revisions`, `update_story_chapter`, semantic/refactor/reference endpoints | `backend.main` router assembly | 用当前 app project context 构造 ChapterDocumentAdapter；保留章节 CAS、revision、author path、语义预览/应用错误处理 | authenticated chapters/draft promotion/semantic routes；main 同对象兼容导出 | R03 route 已迁移；DocumentService 统一写入边界留待 R04 |
| `backend.http.routers.documents` | R03 / R04 | `list_documents`, `get_document`, `save_document_content`, `scan_documents`, `trash_document`, `restore_document`, `import_documents`, `export_documents`（及其余文稿 routes） | `backend.main` router assembly | 路由通过 project context 构造 DocumentService，保留操作日志/CAS/路径错误形状 | authenticated document API、main 同对象兼容导出 | R03 route 已迁移；R04 service 收敛待做 |
| `backend.http.routers.projects` | R03 / R07 | `list_story_projects`, `create_story_project`, `delete_story_project`, `claim_story_project` | `backend.main` router assembly | 保留 HTTP 参数/错误适配，项目生命周期委托 `backend.project_service`；main 兼容导出与 API response 不变 | authenticated project API、main 同对象兼容导出 | R03 route 已迁移；R07 route/service 边界已拆（DEV-20260929-073） |
| `backend.project_service` | R07 | `list_projects`, `create_project`, `delete_project`, `claim_project`, `_project_storage_path` | `backend.http.routers.projects` | 项目生命周期 application service；删除先验证 `.storyide/projects|trash|deliveries/<project_id>` 的逐层路径，再删 Store 行、项目文件和对应 caches | HTTP project routes；主状态仍由 StoryStateStore 与 ProjectContextRegistry 持有 | 已提取；项目/vault cache 隔离、选择性 discard、符号链接父目录拒绝有回归（DEV-20260929-073） |
| `backend.project_backup_service` | R07 | `create_project_backup`, `restore_project_backup`, `_restore_target` | `backend.http.routers.story_workflows` | 解析 app/project context、约束 vault-local archive/restore 路径并委托 `story_backup`；恢复父路径拒绝 symlink/非目录，ZIP 校验仍由底层实现 | authenticated project backup routes；provider secrets 仍归安装级凭据服务 | 已提取；symlinked restore parent 不再越界写入，backup/legacy restore 回归通过（DEV-20260929-074） |
| `backend.attachment_service` | R07 | `save_uploaded_image` | `backend.http.routers.workspace`, `backend.utils`（兼容 facade） | 持有 project notes 的附件/绘图写入；越界和 symlink 路径在目录创建前验证，写后仍复核路径并失效 scan cache | multipart upload route、legacy utils/main helper | owner 已迁；拒绝路径不会在 vault 外创建目录，普通附件与 drawing 路径通过（DEV-20260929-075） |
| `backend.archive_service` | R07 | `create_archive_temp_file`, `sweep_stale_archives`, archive prefixes/extensions | `backend.http.routers.exports`, `backend.main` | 持有 archive temp name/create/sweep；清理只移除过期且 owner process 已退出的 PID-tagged 下载，保留 legacy prefix 和 main compatibility wrapper | archive FileResponse/background cleanup、startup lifecycle | 已迁；完成下载清理、stale restart cleanup 与活进程保护有回归（DEV-20260929-075） |
| `backend.http.routers.story_workflows` | R03 / R05 / R07 | review、backup、durable job handlers | `backend.main` router assembly | HTTP 请求/错误适配；project backup/restore 委托 `project_backup_service`，review/jobs 保留各自 use case service | authenticated Story routes 与 main 同对象兼容导出 | backup application boundary 已拆，其他 handler 已迁移（DEV-20260929-074） |
| `backend.http.routers.workspace` | R03 / R07 | media upload/move 与 legacy note handlers | `backend.main` router assembly | 上传 route 校验请求 MIME/大小；附件落盘委托 `attachment_service`，notes/file compatibility paths 继续使用现有 project resolver | authenticated workspace/media routes、main handler re-export | upload writer 已迁至 service；既有 workspace API 合同保持（DEV-20260929-075） |
| `backend.http.routers.exports` | R03 / R07 | `download_folder_archive`, `export_note_to_html`, `_attachment_headers` | `backend.main` router assembly | HTTP status/headers、theme 与 plugin hooks；symlink-aware file collector 负责归档枚举，archive temp 创建/清理归 `archive_service`，HTML transform 归 `backend.export` | authenticated archive/export routes、main compatibility exports | 临时文件 lifecycle 已抽取，下载结束/启动恢复有回归（DEV-20260929-075） |
| `backend.http.routers.sharing` | R03 / R07 | authenticated token handlers、public `view_shared_note` | `backend.main` router assembly | 公共 share router 与作者认证 API router 分开注册；按已知 project ID 解析 token 数据；token mutation/read owner 归 `backend.share` | authenticated share management 与 public `/share/{token}` 页面 | project-bound token、撤销和匿名 router 边界经回归（DEV-20260929-075） |
| `backend.http.routers.system` | R03 | `get_config`, `health_check`, `health_live`, `health_ready` | `backend.main` router assembly | 配置/健康端点只读 `request.app.state` 与所属 runtime；health 保持公开，`/api/config` 继承 API auth | app factory 的 system routes；main 同名兼容导出 | 已迁移 |
| `backend.http.routers.presentation` | R03 | `list_themes`, `get_theme`, `get_available_locales`, `get_locale` | `backend.main` router assembly | theme CSS/list 与 locale 文件读取由 app state 提供目录；公开/认证边界分别声明，locale code 路径继续校验 | app factory 的 presentation routes；main 同名兼容导出 | 已迁移 |
| `backend.note_index` | R02 / R04 | `extract_links_from_content`, `extract_search_terms`, `NoteRecord`, `NoteIndex`（另 16 个；入口/契约见 JSON） | `backend.utils` | 保留索引实现；warmup task 由 bootstrap lifecycle 持有并 await，文稿写入失效留待 R04 | `backend.utils`；runtime lifespan 持有 warmup task | R02 生命周期已接入；索引实现留待 R04 |
| `backend.plugins` | R02 / R07 | `HookSpec`, `PluginContext`, `Plugin`, `PluginManager` | `backend.main` | 保留 manager API；每个 runtime 在 startup 发现/挂载插件路由、dispatch `on_app_startup`，关闭 dispatch `on_app_shutdown` | per-app PluginManager 和插件路由由 runtime/lifespan 管理，路由移组留待 R03 | R02 生命周期已接入 |
| `backend.project_context` | R02 / R03 / R07 | `ProjectContext`, `ProjectContextRegistry`, `context_for_runtime`, `story_store_for_runtime`, `notes_dir_for_runtime` | `backend.main`, `backend.http.routers.{projects,documents,context}`, `backend.project_service` | 保留 project context；显式 runtime helpers 解析每 app 的 vault、project registry 与已知项目；cache key `(resolved vault root, project_id)`，删除只 discard 对应 vault/project | app runtime registry；project lifecycle service 与 route adapters | R02 runtime/R03 helpers 已接入，R07 cache isolation/selective discard 有回归（DEV-20260929-073） |
| `backend.project_text` | R05 / R06 | `project_free_text_paths`, `inside_hidden_path` | `backend.agent_tool_files`, `backend.context_prep` | 保留纯文本路径/隐藏目录规则，不读环境或启动服务 | context/tools/skills/story knowledge | 未迁移 |
| `backend.provider_credentials` | R02 / R07 | `ProviderCredentialError`, `normalize_provider_name`, `provider_credentials_path`, `secret_file_paths`（另 8 个；入口/契约见 JSON） | `backend.ai`, `backend.story_backup`, `backend.story_rag` | 保留安装级凭据文件服务；project DB/ZIP 仅保存非秘密 provider 配置选择，不持有 API key | AI provider、RAG 配置与 backup 排除检查 | secret/file separation 经 R07 ZIP 检查（DEV-20260929-075） |
| `backend.scope_projection` | R05 / R06 | `belief_projection_text`, `project_cognitive_record`, `is_scope_omitted`, `trim_scope_rows`（另 1 个；入口/契约见 JSON） | `backend.agent_tools`, `backend.context_builder`, `backend.context_prep` | 保留独立纯投影/范围规则的唯一实现 | Agent tools、context builder/prep | 未迁移 |
| `backend.story_graph_rules` | R05 | `build_story_graph` | `backend.story_state` | 只接收已解码行并产出兼容 graph DTO；不读 Store/环境 | StoryStateStore 的 graph facade | 已迁移 |
| `backend.story_timeline_rules` | R05 | `interval_for_episode`, `intervals_conflict`, `resolve_thread_node_stage` | `backend.story_state` | 纯时点区间/阶段规则；StoryStateStore 继续导出兼容常量、helper 与错误形状 | StoryStateStore timeline facade | 已迁移 |
| `backend.share` | R07 | `ShareSlugError`, `validate_slug`, `is_slug_available`, `prune_inaccessible_share_tokens`（另 12 个；入口/契约见 JSON） | `backend.http.routers.sharing`, `backend.http.routers.workspace`, `backend.main`（兼容面） | 保留 token 与 project-local share path service；公共页面使用已知 project resolver，独立于作者认证依赖 | authenticated token management、public share lookup/render | project-bound token、撤销与 router auth boundary 经 R07 回归（DEV-20260929-075） |
| `backend.story_backup` | R07 | `BackupError`, `counted_table_names`, `create_story_backup`, `restore_story_backup` | `backend.project_backup_service`, `backend.main`（兼容导出） | 保留低层 project-scoped ZIP 校验/归档/发布实现；app/project 路径解析归 `project_backup_service` | project backup application service；读取 agent memory/document store/provider credentials policy | 底层 ZIP service 保留，route application boundary 已迁（DEV-20260929-074） |
| `backend.story_documents` | R04 / R05 | `StoryDocumentError`, `normalize_note_path`, `content_fingerprint`, `ChapterDocumentAdapter` | `backend.agent_service`, `backend.agent_tools`, `backend.document_service`, `backend.main`, `backend.story_knowledge`, `backend.story_narrative`（另 1 个；见 JSON import graph） | 保留 ChapterDocumentAdapter；通过 DocumentService 做文件操作 | AgentService/tools/document service/main/story modules | 未迁移 |
| `backend.story_job_worker` | R02 / R05 | `StoryJobWorker` | `backend.agent_tools`, `backend.main` | 保持单一 worker；启动/停止归 runtime，claim/recover 使用 DurableJobService | main lifespan 与 story tools | 未迁移 |
| `backend.story_jobs` | R02 / R05 | `JobError`, `DurableJobService` | `backend.main`, `backend.story_job_worker`, `backend.story_narrative` | 保留 durable jobs/lease/retry store；runtime 不复制 scheduler | main recovery、worker、narrative use cases | 未迁移 |
| `backend.story_knowledge` | R05 / R07 | `parse_story_rule_document`, `read_story_rule_documents`, `story_rule_document_paths`, `story_rule_module_for_path`（另 12 个；入口/契约见 JSON） | `backend.agent_tools`, `backend.context_builder`, `backend.main`, `backend.project_text`, `backend.story_narrative`, `backend.story_rag` | 按正典读写/Markdown sync/事务内协作者梳理，留统一 Store facade | main/tools/context/rag/document service | 未迁移 |
| `backend.story_narrative` | R05 | `NarrativeError`, `NarrativeStore` | `backend.agent_tools`, `backend.main`, `backend.story_state` | 保留 narrative store/workflow；事务 owner 为 use case | main/tools/story_state/context/review/jobs | 未迁移 |
| `backend.story_rag` | R05 / R07 | `get_agentic_rag_settings`, `update_agentic_rag_settings`, `list_agentic_rag_models`, `get_rag_settings`（另 11 个；入口/契约见 JSON） | `backend.agent_tools`, `backend.context_builder`, `backend.main`, `backend.story_knowledge`, `backend.http.routers.context` | 保留 retrieval runtime 和 vault-wide RAG settings service；provider secrets 与 embedding/reranker keys 继续从安装凭据/环境读取 | tools/context/story knowledge/AI 与 Story settings routes | R07 验证设置跨项目共享且 secret response/ZIP 不泄露（DEV-20260929-075） |
| `backend.story_review` | R05 | `ReviewError`, `ReviewService` | `backend.agent_tools`, `backend.main`, `backend.story_narrative` | 保留 review use case；提交原子性不拆散 | main/tools/narrative/story semantics | 未迁移 |
| `backend.story_semantics` | R05 / R06 | `SemanticError`, `build_symbol_index`, `analyze_story_document`, `find_story_references`（另 2 个；入口/契约见 JSON） | `backend.agent_tool_proposals`, `backend.agent_tools`, `backend.main`, `backend.story_review` | 保留纯语义解析与索引；HTTP/tool adapter 不复制 | main/tools/review/story_state | 未迁移 |
| `backend.story_schema` | R05 | `initialize_extension_schema` | `backend.story_state` | 唯一承载 review/jobs/narrative 扩展表 DDL 与旧列补迁移；只由 StoryStateStore 初始化调用 | StoryStateStore schema owner | 已迁移 |
| `backend.story_state` | R05 / R06 | `canonical_relation_type`, `StoryStateError`, `StoryRevisionError`, `StoryStateStore` | `backend.agent_memory`, `backend.agent_service`, `backend.agent_skills`, `backend.agent_store`, `backend.agent_tool_proposals`, `backend.agent_tools`, `backend.context_builder`（另 12 个；见 JSON import graph） | 保持唯一 schema/migration 初始化入口与 Store facade；图/时点纯规则委托专用模块；用例共用一个连接和事务 | 18 个后端直接 importer；初始化/snapshot/delete owner | R05 收口；R06 后续仍会检查导入边界 |
| `backend.themes` | R03 / R07 | `parse_theme_metadata`, `get_available_themes`, `get_theme_css` | `backend.http.routers.presentation`, `backend.main` | 保留纯 theme metadata/CSS service；list/detail HTTP adapters 已迁入 router，导出/分享仍从 main 调用该 service | HTTP themes、document export、public share | HTTP adapter 已迁；R07 辅助服务归属待整理 |
| `backend.utils` | R04–R07 | `PaginationResult`, `paginate`, `ensure_index_built`, `get_tags_and_links_cached`（另 26 个；入口/契约见 JSON） | `backend.agent_tool_proposals`, `backend.agent_tools`, `backend.context_builder`, `backend.context_prep`, `backend.export`, `backend.main`, `backend.note_index`（另 5 个；见 JSON import graph） | 继续承载尚未按实际 owner 拆开的通用文件/索引工具；`save_uploaded_image` 已收为 `attachment_service` 兼容 facade | note_index/export/main/document/story/share/context；新上传 route 直接依赖 attachment service | R07 仅迁附件 writer，其他 utils 拆分由后续实际依赖决定（DEV-20260929-075） |

### 明确的入口 owner

| 面 | 当前 owner | 不变量 / 目标 owner |
| --- | --- | --- |
| App/config | 原 `backend.main` import-time 配置解析与 mutable globals | `bootstrap.config` 负责解析/校验和 bind resolver；`AppRuntime` 拥有每 app 快照；`ConfigProxy` 保持兼容，唯一入口仍是 `backend.main:app`。 |
| Runtime lifecycle | 原 `main._runtime_lifespan` 把启动排在 `try: yield` 前且 `finally` 空置 | `bootstrap.lifecycle` 以每 app runtime 运行；启动顺序为目录→插件发现/挂载/startup→archive sweep→Story job recovery→索引 warmup→Agent recovery；关闭依次 await Agent、索引、插件 shutdown，异常也复位 runtime。 |
| Project context | `ProjectContextRegistry` cache key `(canonical vault root, project_id)` | runtime owner 每 app registry；删除后 `discard(vault, project_id)`，不得换成 project id 单键或全局粗暴 clear。 |
| SQLite transactions | `StoryStateStore.transaction` 最外层 transaction owner；嵌套复用同 connection | 多表用例负责原子边界；`AgentStore`、narrative/review/knowledge 不各开独立 commit。 |
| File + SQLite | `DocumentService` orchestration + `DocumentStore` registry/journal + filesystem replace | 保留 operation id、CAS/version check、恢复判定；未知落盘是 `outcome_unknown`，不能因为分层改成“重试一次”。 |
| Auth/approval | main `require_auth`、Agent tool authorization gateway；业务用例检查 project/approved op 绑定 | HTTP 认证只能在依赖适配层，工具/用例也保留项目边界；分享 token URL 是公开内容访问例外。 |
| Context/POV | `context_prep` 选择，`context_builder` 最终打包，`scope_projection` 纯规则 | 同一份最终 prepared input 绑定 manifest/fingerprint/preview；不得让 router/tool 各算一遍范围。 |
| Provider secrets | `provider_credentials` 安装级密钥文件和 `ai`/`story_rag` 读取 | 与 project DB / project backup 分离；`ai.get_model_settings_snapshot` 只返回非秘密设置/密钥版本，Provider key 在 adapter 入口现取，不进入 `ConfigSnapshot` 或 `AppRuntime.options`。 |


## 18. R03 片 6：story records routes

DEV-20260929-040 将 67 条 story knowledge records、scope/query、graph、diagnostics、commits 与 proposals routes 迁到 `backend/http/routers/story_records.py`。Agent helper functions 留在 main；records router 通过 app-owned runtime 解析 project store/context/notes，不反向 import main；main 在旧位置 include router 并保留同对象 handler exports。revision/CAS 与现有错误映射保持原状。

R01 probe contract SHA-256 为 `3d7d3aab44978c216fa3d73bf61bbaee7f303eddd279ea2bc9e2c14111b299aa`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。对比 `/tmp/storyide-r03-workflows.json`：240 条 route registration（含依赖）、OpenAPI snapshot/hash、其他 contract fields 与完整 behavior snapshot 都相同；仅 backend import graph 和 backend symbol inventory 因模块提取而变化。探针通用 `--compare` 的严格全快照比较因此 exit 1，不能记成全报告等值通过。

焦点 suites **168 passed**，package/release gate **23 passed**，vaultguard 均 clean；compileall、`git diff --check HEAD` 和 P02 read-only anchor preflight（382 条、broken 0、两条既知重复文字）通过。R03 仍未关闭，Agent/SSE、share/export/static 及 reconnect/cancel/browser path 继续实施。


## 19. R03 片 7：Agent routes 与 SSE

DEV-20260929-041 将 24 条 Agent memory/session/artifact/interaction/operation routes 迁到 `backend/http/routers/agent.py`，并把 AgentService 的当前 runtime 构造/notes-root 绑定放入 `backend/agent_host.py`；`backend.main` 继续导出相同 handler 与服务解析函数。router 不反向 import main。SSE handler 仍产出原 sequence id、event type、JSON data 和断连退出；FastAPI OpenAPI response_class 现明确 `text/event-stream`，修复 R01-E。

与 `/tmp/storyide-r03-story-records.json` 的 R01 probe 对比：240 route registrations 与 behavior snapshot 完全一致；除 import graph/symbol inventory 的模块迁移外，OpenAPI 只有 `/api/agent/sessions/{session_id}/events/stream` 的 200 content 改为 `text/event-stream` string schema。新报告 contract SHA-256 `566efb62ce0be91d2e150c0683e40708254c3c9b388a75edba6cf8435755010d`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。

Agent/authorization/durability/stream 回归 **184 passed**；package/release gate **24 passed**，vaultguard 均 clean。R03 还需迁 share/export/static，并做实际浏览器路径、SSE reconnect/cancel 与 unknown API catch-all 检查。


## 20. R03 片 8：分享管理与公开分享页

DEV-20260929-042 将 5 条 authenticated `/api/share*` 管理 routes 和公开 `/share/{token}` page 迁到 `backend/http/routers/sharing.py` 的两个 router；以原 include 位置保持 API 与 public route registration。ProjectContext/notes/share-public-origin 从当前 runtime 读取，主题与 offline-assets root 由当前 ASGI app state 提供，不 import main。

`/tmp/storyide-r03-sharing.json` 对比上一片：240 route registrations、OpenAPI snapshot/hash、其他合同字段和 behavior snapshot 完全一致；contract SHA-256 `db6a3b9a2b3ce32a4a8c6e27677f2503d1cb1fd1d777bf4a08059ff751ec869c`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。分享/发布路径焦点回归 **95 passed**，package/release gate **23 passed**，vaultguard clean。

R03 仍需迁 search/graph/plugins/stats 与 static/login/SPA fallback routes，并完成浏览器、SSE 与 unknown-path 末门。


## 21. R03 片 9：archive/export routes

DEV-20260929-043 将 `/api/archive` 与 `/api/export/{note_path}` 迁到 `backend/http/routers/exports.py`，在文档 router 后、search router 前 include，保持 catch-all 路径和下载返回类型。`backend/http/offline_assets.py` 单一持有离线库清单/拒绝 adapter，`backend/plugin_host.py` 提供 app-owned plugin manager 构造；main re-export 常量、attachment header 与 plugin resolver 兼容面，startup archive sweep 继续清理同前缀文件。

与分享片的 R01 probe 比较：240 routes、OpenAPI snapshot/hash 和 behavior snapshot 完全一致，仅 backend import graph/symbol inventory 改变。新 contract SHA-256 `2641579e67f9650ef2ec12e60df34717402375deb15cc1661569286bace3c0ae`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。焦点回归 **80 passed**，package/release gate **23 passed**，vaultguard clean。

R03 的 static/login/SPA fallback 已迁；仍需完成 browser、SSE 与 unknown-path 末门。


## 22. R03 片 10：legacy workspace routes

DEV-20260929-044 将 23 条 folders、media/upload、note/folder moves、tags、templates 与 legacy note routes 迁到 `backend/http/routers/workspace.py`，并在原 API 注册位置嵌入。router 通过当前 app runtime 解析项目 notes/store/context，章节适配和 rule-document sync helpers 由该 router 持有；`backend.main` re-export 相同对象，既有 `DocumentService` 写事务继续作为权威实现。

边界 RED 先因模块缺失而 **2 failed**。workspace、story API、document workspace、项目删除、chapter/revision、bootstrap、release-path 与 R01 probe 聚焦回归 **197 passed**，vaultguard clean；package/release gate **23 passed**。`.venv/bin/python scripts/r01_contract_probe.py --output /tmp/storyide-r03-workspace.json` 得 contract SHA-256 `cc249238fdee93e307643b0d8605f2a1490e2878d662fa225e2c5620af499e31`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 export/archive 片比较，240 route registrations、OpenAPI、其他合同字段及 behavior snapshot 完全一致，仅 import graph/symbol inventory 改变。compileall、`git diff --check HEAD` 与 P02 read-only anchor preflight 通过；382 entries、broken 0，另有 MX9/MX134 两条既知重复 literal。


## 23. R03 片 11：search/graph/plugins/stats routes

DEV-20260929-045 将 6 条 search、unified graph、plugin list/toggle、index stats 与 dashboard stats routes 迁到 `backend/http/routers/discovery.py`，保持 workspace 后、sharing 前的原注册顺序。Search configuration 与 project notes/store 从当前 app runtime 获取；索引仍通过按 notes directory 分区的 `note_index`，插件仍由 app runtime 的 plugin host 管理；main 保留同对象 handler 与 `SEARCH_MIN_QUERY_LENGTH` 兼容导出。

边界 RED 先因模块缺失而 **2 failed**。story API/search、story knowledge/graph、canon、runtime isolation、bootstrap、plugin lifecycle、release-path 和 R01 probe 聚焦回归 **93 passed**，vaultguard clean；package/release gate **23 passed**。新 probe contract SHA-256 `6f994329295c166d1abb53f79b8bf87231a6a20d8c36f11b0c7a37817a200424`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与 workspace 片比较，240 route registrations、OpenAPI、其他合同字段及 behavior snapshot 完全一致，仅 import graph/symbol inventory 改变。compileall、`git diff --check HEAD` 与 P02 read-only anchor preflight 通过；382 entries、broken 0，MX9/MX134 为已知重复 literal。


## 24. R03 片 12：static、authentication 与 SPA routes

DEV-20260929-046 将 static file handling 与 cache policy、manifest/service worker、login/logout、protected SPA catch-all 实现迁到 `backend/http/routers/pages.py`。`backend.main` 只在原位置调用 static mount helper，并在原注册时点分别 include PWA/auth/protected-pages routers；catch-all 仍是 app route 的最后一组，动态 plugin routes 仍插在它之前。页面以 `request.app.state.static_root` 读取 build output，认证与主题通过 active runtime 读取；main 保留原 helper/handler/class 兼容导出。

`tests/test_http_pages_router.py` 先因模块缺失而 **3 failed**，加入未知 `/api/route-that-does-not-exist` 必须得到 `404 {"detail":"Not found"}` 的公开请求判据。页面、bootstrap、static cache、CLI、release/package、runtime 与 discovery suites **69 passed**，vaultguard clean。R01 probe contract SHA-256 `3f4ceb68ed6e191de07e9511e427d41d00a070fe339a7ead798e8ddad781bcdc`，behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`；与 discovery 片的 240 route registrations、OpenAPI、其他合同字段及 behavior snapshot 一致，只变 import graph/symbol inventory。compileall、`git diff --check HEAD` 和 P02 read-only anchor preflight 通过，382 entries、broken 0。

R03 退出门已由 DEV-20260929-047 收口：240 条 route core 精确对照相同、behavior snapshot 相同，OpenAPI 只有 SSE `text/event-stream` 的计划内差异；browser 98 passed，SSE 聚焦门 13 passed，未知 API 保持 404。docs anchor checker 的不可验证与 upstream 类别保留为未核实，不视为通过。

### 测试与根入口对 `backend.main` 的直接兼容调用

下表由 Python AST 扫描 `tests/**/*.py` 与 `run.py` / `mcp_server.py` 得到；共 31 个文件。它列出模块调用面，调用行和 monkeypatch 目标会随迁移在开发档案逐阶段更新。`backend.main:app`、`config` 与被 route dependency 使用的符号必须保留或提供真正工作的兼容委托，不能只改 monkeypatch 路径。

| 文件 | 直接导入面 |
| --- | --- |
| `tests/agent_runtime/test_interaction_wire_contract.py` | `backend.main module` |
| `tests/conftest.py` | `backend.main module` |
| `tests/test_agent_artifacts.py` | `backend.main module` |
| `tests/test_agent_artifacts_apply.py` | `backend.main module` |
| `tests/test_agent_authorization.py` | `backend.main module` |
| `tests/test_agent_contracts.py` | `backend.main module` |
| `tests/test_agent_memory.py` | `backend.main module` |
| `tests/test_agent_rebuild.py` | `backend.main module` |
| `tests/test_agent_session_metadata.py` | `backend.main module` |
| `tests/test_agent_workflows.py` | `backend.main module` |
| `tests/test_ai_api.py` | `backend.main module` |
| `tests/test_backend_bootstrap.py` | `backend.main module` |
| `tests/test_backend_cli_entrypoint.py` | `backend.main module` |
| `tests/test_canon_extensions.py` | `backend.main module` |
| `tests/test_chapters.py` | `backend.main module` |
| `tests/test_document_workspace.py` | `backend.main module` |
| `tests/test_project_deletion_gates.py` | `backend.main module` |
| `tests/test_project_entry.py` | `backend.main module` |
| `tests/test_release_paths.py` | `backend.main module` |
| `tests/test_review_api.py` | `backend.main module` |
| `tests/test_security_defaults.py` | `validate_runtime_security` |
| `tests/test_semantics.py` | `backend.main module` |
| `tests/test_static_cache_gates.py` | `backend.main module` |
| `tests/test_story_api.py` | `backend.main module` |
| `tests/test_story_cognition_api.py` | `backend.main module`, `get_story_store` |
| `tests/test_story_knowledge.py` | `backend.main module` |
| `tests/test_story_knowledge_cas.py` | `backend.main module` |
| `tests/test_story_navigation.py` | `backend.main module` |
| `tests/test_story_phases_api.py` | `backend.main module` |
| `tests/test_story_revision_contract.py` | `backend.main module` |
| `tests/test_story_surfaces.py` | `backend.main module` |

## 8. 启动、上下文、并发与 SSE 单次测量

R01 probe 的每项 runtime timing 都是同机同日的一次观察，没有质量门阈值；与采集时系统负载一起留档。两个 current/fixed 报告测得：

| 指标 | 固定树观测 | 当前树观测 | 解释 |
| --- | --- | --- | ---
| import backend.main | 308.815 ms | 303.477 ms | 单次导入观测 |
| TestClient lifespan startup | 39.140 ms | 40.654 ms | 临时 vault；启动/agent恢复路径 |
| 首个 `/api/config` | 2.175 ms | 2.204 ms | 单次请求 |
| build_context final prepare | 22.693 ms | 27.832 ms | current model_input 211 chars; SHA d3fb901f3f7ca26e… |
| 8 并发 DocumentService create | 15.222 ms | 33.958 ms | 固定树有 SQLite 错误；修后 8/8 登记 |
| AgentService SSE generator delivery | 4.667 ms | 4.611 ms | peak traced memory 17313 / 17313 bytes; in-process, not socket P95 |

P06 同条件采样依既有双窗口纪律执行，原始 JSON 当前保留在本机 `/tmp/storyide-r01-measurements-20260928/`（未复制到测试扫描的 `fixtures/` 目录）：

| 窗口 | 条件 | 结果与限制 |
| --- | --- | --- |
| 预算窗口 | `P06_STUB_DELAY=0`，short+long，3 processes × 9 rounds、每 process drop 1，quiet load1 peak 1.731 < 2.0 | short/long 各 24 个 turns、全成功；first-event p50 38.375 / 38.924 ms；first-delta p50 113.706 / 135.013 ms。delay=0，generation→delivery 不 eligible。n=24 的 p95 是 thin sample，不作硬门。 |
| generation→delivery 窗口 | `P06_STUB_DELAY=0.3`（满足 ≥200ms），`P06_SHAPES=short`，96 progress / 96 delta events，quiet load1 peak 1.843 < 2.0，clock drift 34µs < 5ms | eligible；progress p50 21.054ms，delta p50 28.956ms、report p95 35.291ms。n=96 仍标 `thin_sample`，不把该 p95 用作预算通过。 |

命令为 `P06_OUT=/tmp/storyide-r01-measurements-20260928/r01-budgets-20260928.json P06_STUB_DELAY=0 .venv/bin/python scripts/p06_perf_stream_baseline.py` 与 `P06_OUT=/tmp/storyide-r01-measurements-20260928/r01-delivery-short-20260928.json P06_STUB_DELAY=0.3 P06_SHAPES=short .venv/bin/python scripts/p06_perf_stream_baseline.py`。Stub 数据仅证明本机协议和排队/交付度量，不代表 Provider 质量；没有改变任何预算。

## 9. R01 修复与 RED/GREEN 证据

- 新判据：`tests/test_document_workspace.py::test_concurrent_independent_document_creates_are_all_journalled`。8 个线程用 barrier 同时写不同路径，验证没有 busy failure、registry/operation journal 8/8 完整。
- RED（改生产代码前）：该判据因 sqlite3 `OperationalError` 失败，报告 `SQLITE_BUSY`/事务锁升级错误；之前 probe 固定树复采得到 4–6/8 成功，证明不是理论风险。
- GREEN：`DocumentStore.register()` 与 `begin_operation()` 改 `store.transaction(immediate=True)`，focused test 与新文稿相邻前置判据 **2 passed**。无表/schema/API 变化。
- 当前探针新增 representative HTTP error response 行为，两个同 hash 的固定/current probe tests 均 `1 passed`，vaultguard clean；错误体 401/422/404 与 redirect 结果见 §3。
- K 审查六项复现（最终重跑）：`PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/k-plan-review-repro-20260928.py`，**6 passed**，vaultguard clean。

## 10. R01 基线门、失败名和环境限制

R01 关门读数如下。真实 vault 触碰事件的边界与后续隔离结果见第一行和最终 DEV 条目。

| 门 | 结果 | 解释 |
| --- | --- | --- |
| Python full suite + vaultguard | 修复后：`1576 passed, 1 skipped, 1 warning in 178.80s`；vaultguard clean。首次全量运行曾因 probe 复用已导入的 `backend.main` 触碰真实 vault 的 `story.sqlite3`、`-wal`、`-shm`；同时暴露 `pytest.ExitCodes` 拼写错误。probe 已改为独立子进程并在同进程预导入时 fail-fast，guard 改用 `pytest.ExitCode`。 | 首次全量运行不计通过。真实库可能包含 R01 合成 session/turn/event 或启动恢复副作用；没有读取、检查或回滚。修复后的全量运行没有新增真实 vault 触碰。唯一警告为 Starlette/AnyIO BlockingPortal 弃用。 |
| K 六项修复复现 + vaultguard | 最终 `6 passed`，vaultguard clean | `docs/implementation/k-plan-review-repro-20260928.py`。 |
| Frontend typecheck | pass | Node 22 / npm 10。 |
| Frontend unit | 53 files / 665 passed | 最终重跑。 |
| Frontend build | pass；主 chunk 1,126.42 kB（gzip 363.26 kB） | Vite >500 kB 提示仍在。 |
| Browser gate | 修复后 `98 passed`（约 2.3 min） | throwaway vault；未调用真实 Provider。offline libs 已存在于本地 vendored tree。 |
| Installed layout proof | 1 passed + vaultguard clean | 临时安装/临时 vault；源码外 import、CLI/health/session read-write 与真实 vault 不变；原始 report 在本机临时路径。 |
| Docker | `docker compose config --quiet` pass | 当前没有 Docker 配置改动。 |
| Vendored bytes | `scripts/p01_vendor_reference.py --verify` pass；11 files 与 pinned commit `c7cdb460` 匹配 | 不需要网络/Provider。 |
| Docs anchor | exit 0：2800 anchors / 1939 OK / 769 无从判断 / 40 upstream 未 vendored / 52 duplicate-symbol | 本次 ledger 加入后复跑；无从判断不算通过，未发现缺失/漂移/无效锚点。 |
| P02 anchor preflight | pass，382 entries；broken 0；MX9/MX134 为已知重复 literal | 完整会改写生产文件的 mutation battery **未运行**。 |
| `git diff --check` | pass | R01 关门前复跑。 |
| Real Provider / real vault | Provider canary 未运行。仅最初失隔离的测试运行曾触碰真实 vault；其后的聚焦/全量 vaultguard 复跑均 clean。 | 真实库可能已包含该测试造成的 session/turn/event 或启动恢复副作用；没有读回或回滚，需作者按自己的数据恢复策略处理。 |

## 11. 风险清单、批次与 R02 开工输入

| ID | 发现 | 风险 / 处置阶段 |
| --- | --- | --- |
| R01-A | `backend.main` import 时读取配置、VERSION、环境变量并构造全局 mutable config/app；全请求函数绑定模块 globals。源码外安装使用同一链但读文件位置不同。 | R02 已抽 config snapshot / app runtime 与共享 CLI bind resolver，保留 `backend.main:app` 和 `config` 兼容面；app/route 装配剩余项按 R03 分组处理。 |
| R01-B | lifespan 的所有启动调用都在 `try: yield` 之前，`finally` 为空；Agent supervisor/NoteIndex 的 app 所有权和停止/await 对应关系未建立。 | R02 已将顺序与逆序释放移入 `bootstrap.lifecycle`，添加插件 shutdown hook，并验证中途失败及重复启停。 |
| R01-C | static AST 图里存在 `story_state ↔ story_narrative`、`context_builder ↔ context_prep` 及扩散成的 19 模块强连通分量；`note_index ↔ utils`；Agent core `messages ↔ types`。 | R04/R05/R06 按事务/use case 拆，不先批量搬目录；core/runtime 两对循环要判断能否减弱、不可为了强行无环改变 wire types。 |
| R01-D | main 里的 route funcs 使用全局 config/registry/service；测试直接导入 `main.app/config` 并依赖 monkeypatch 的文件较多。 | R02 已以 runtime context、`ConfigProxy`、每 app plugin manager 和 registry 保持兼容；R03 继续迁路由依赖，不能只改测试 monkeypatch。直接 importer 仍需逐组回归。 |
| R01-E | 初始 OpenAPI SSE 200 body 声明为 `application/json`，运行时是 `text/event-stream`。 | DEV-20260929-041 已将 OpenAPI 声明修为 `text/event-stream`；R03 末门继续验证 cursor/sequence/reconnect/cancel 和浏览器真实读取。 |
| R01-F | import graph 是语法树静态图，不包含动态 plugin import；一次启动/测量和 P06 小样本不能代表生产吞吐。 | R08 dependency guard 加静态边界；R09 重放相同条件；预算维持既有值。 |
| R01-G | 并发 document registration busy 读后写竞态 | R01 已用 RED/GREEN 关；R04 仍需做文件落库失败窗口/outcome_unknown 故障注入与恢复证明。 |

**R01 退出核对**：合同采集可复跑；同一探针差分仅已解释的 K title 修复和并发正确性修复；数据隔离/备份/ProjectContext 读数已记录；K 六项、并发事务竞态、Python/前端/浏览器及静态/安装基线均已按 §10 复核；真实 provider 未混入。真实 vault 的一次意外触碰不作“未触碰”声明，按 §10 保留为明确未恢复事项；后续隔离复跑无新增触碰。R01 基线关门。R02 输入顺序：配置解析 → runtime container/依赖注入 → lifespan/release → main + CLI 兼容层。首先建立配置来源/错误形状、两个临时 app/vault、重复启停、启动中途失败、Agent recovery 一次性与无遗留后台资源的行为判据。

## 12. R02 实施结果与 R03 开工边界

2026-09-29，R02 按 DEV-20260929-034 收口。`backend/bootstrap/config.py` 解析文件/env/default、验证安全组合和 typed options；`PORT`/`STORYIDE_HOST` 与 CLI 共用 `resolve_server_bind`。`AppRuntime` 持有快照、ProjectContextRegistry、插件/Agent 服务与预热 task；请求中由 ContextVar + ASGI middleware 绑定，`backend.main.config` 仍是兼容代理。`backend/bootstrap/lifecycle.py` 单独拥有启动/退出顺序，main 只传入业务适配器并继续导出唯一 app。插件发现不再发生于模块导入；每 app startup 建立其插件 manager、把插件 API 挂到认证依赖下并排在 SPA fallback 前，插件 startup/shutdown 对应；重复启动不会重复挂载路由。AgentService 在退出时停止领取、宽限后取消并 await 自有任务；已有 running lease 仍由既有恢复流程判为 unknown。

Provider 配置沿用 `ai.get_model_settings_snapshot` 的非秘密原子快照及 settings/secret epoch；实际 key 仍从安装级 `provider_credentials` 在 Provider adapter 创建处获取。没有复制 Provider key 到 app config、runtime options、项目库、公开 DTO 或日志。R03 需继续解决 SlowAPI decorator 的进程级绑定与 per-app DEMO_MODE 的实际限流边界，并从健康/配置与依赖错误适配开始迁移 core APIRouter；当前 `create_app` 和多数 core route funcs 仍在 `backend.main`，不能据 R02 收口声称路由已拆完。

## 13. R03 片 1：依赖、错误、system 与 presentation routes

DEV-20260929-035 完成了 R03 首批边界：auth/security dependencies 与 HTTP error adapters 位于 `backend/http/`；`/api/config`、`/health*`、theme 和 locale endpoints 分别由 system/presentation router 负责。`backend.main` 仍保留对外兼容导出并组合 routers；这只是分组迁移，不代表项目/文稿、story/context、Agent/SSE、share/export/static 已迁出。

本片复核使用修正后的 R01 route collector：FastAPI 延迟 include 的嵌套 router 通过 effective route context 展开，以捕获前缀与继承依赖。对 R01 current snapshot，240 条 route 的路径、方法、注册顺序、handler 名、route 类型及 schema 可见性完全相同；OpenAPI snapshot 完全相同；probe 的 behavior SHA-256 与 R01 current 相同。认证模块路径由兼容 facade 移至 `backend.http.dependencies` 是有意边界变化；API key/session 行为由请求级回归验证。此前直接走 `original_router.routes` 的 collector 在嵌套 `/api` router 上输出相对路径并漏掉依赖，因此该旧扁平读数不作为合同差分依据，测试现在固定检查 effective path 和 inherited `require_auth`。

定向门：`test_http_presentation_router`、`test_http_system_router`、bootstrap/auth、`test_story_api`、R01 contract probe 与 release paths 合跑 **82 passed**，vaultguard clean；compileall 与 `git diff --check HEAD` 通过。详细命令、RED/GREEN 与风险见开发档案 DEV-20260929-035。R03 后续仍需迁移其余 route groups、解决 per-app SlowAPI limiter 绑定，并覆盖 SSE reconnect/cancel 与浏览器实际路径。

## 14. R03 片 2：projects/documents routes 与 per-app limiter

DEV-20260929-036 将 `/api/story/projects*` 与 `/api/documents*` 迁入独立 router，并把 SlowAPI limiter 建立/装饰器解析改为 app-owned runtime 行为。project 删除仍按本项目清理数据库、notes、trash、deliveries 与对应 context cache；documents router 仍委托 DocumentService，保留已有错误码、CAS、文件响应和 operation journal。

R01 probe 相对 R01 current：240 route 的 path/method/order/name/type/schema 形状相同，OpenAPI 与 behavior snapshot 相同（contract SHA-256 `5b6b570d84e09e5d3e525884789f28f60da3c86b8a42cf3a729578dff017e2fe`；behavior SHA-256 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`）。浏览器 build 通过；throwaway vault browser gate 98 passed。详细聚焦回归见 DEV-20260929-036。

## 15. R03 片 3：context/RAG routes

DEV-20260929-037 将 11 个上下文预览、RAG 搜索与检索设置 route 移至 `backend/http/routers/context.py`。模块不 import `backend.main`，以当前 app runtime 的 `ProjectContextRegistry` 解析 store/notes；`main` re-export 相同 handler 对象，且在原注册点嵌入 router。`workflow_http_error` / `narrative_http_error` 进入共享 HTTP errors，保留既有状态码与 detail shape。测试覆盖 route shape、兼容导出、两个独立 app 的全局 RAG 设置隔离。

`r01_contract_probe.py` 的本片临时报告 contract SHA-256 为 `7bf2249cd63d7f58b3006e6fa4490117bce6d52ecfa7599290e362fc4bf89d65`，behavior SHA-256 仍为 `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与上一片本机临时报告比较：两边均 240 routes，完整 route registration shape（包括 inherited dependency）相同，OpenAPI snapshot/hash 相同，behavior snapshot 相同；contract hash 改变只反映模块符号/import 图随拆分调整，不是公开合同变化。报告留在 `/tmp`，未提交为 fixture。

R03 仍未收口：剩余 story handlers、Agent/SSE、share/export/static 尚在 `backend.main`；SSE reconnect/cancel 与浏览器完整迁移路径仍需覆盖。继续先迁余下 `/api/story/*` route groups，再做 Agent/SSE 与 share/export/static。

## 16. R03 片 4：story settings 与 provider test routes

DEV-20260929-038 将 scaffold/rules/project/model-settings/provider test 8 条 routes 迁到 `backend/http/routers/story_settings.py`，不改变原注册顺序；main 同对象 re-export handler，router 不反向 import main。Provider model catalog 仍在线程池执行，Provider secret 只作为既有本次请求输入流转。

本片 probe SHA-256：contract `261b75c7ea66609eb960579cb20be97231dd1ed8018876e83a84a98267ea25cf`，behavior `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与片 3 临时报告比较：240 条 route registration（含依赖）完全相同，OpenAPI snapshot/hash 与 behavior snapshot 相同；仅 backend import graph 和 symbol inventory 改变。R03 仍有大部分 story routes、Agent/SSE 与 share/export/static 待迁。

## 17. R03 片 5：chapter/semantic routes

DEV-20260929-039 将 10 条 `/story/chapters*`、draft promotion 与 semantic refactor/reference routes 迁到 `backend/http/routers/chapters.py`；router 用 app-owned runtime/project context 构造 `ChapterDocumentAdapter`，没有反向 import main。章节内容写仍要求 `expected_revision_id` 或既有 `expected_updated_at`，refactor apply 仍验证输入 fingerprint 和 revision。

本片 probe SHA-256：contract `4a0b19117e7dc7bf4ca7cbc402ab880f1ec467b0d602aa0ae76c56e4e444baad`，behavior `35009060f035e417ddd10ebe1aa8d9475902e86f350f836a1bec9c6a503cfeeb`。与片 4 临时报告比较：240 条 route registration（含 dependencies）完全一致，OpenAPI snapshot/hash 与 behavior snapshot 相同；只有 backend import graph/symbol inventory 变化。剩余故事管理 CRUD、审计/任务/叙事工作流、Agent/SSE 与 share/export/static 仍待迁。

## 25. R04 片 1：save operation journal 与 Agent `write_file`

DEV-20260929-048 的 RED 复现三类安全问题：applied save operation ID 没比较参数，失败 create 的 ID 可在磁盘前置改变后重用，Agent `write_file` 对创建重试在查询 journal 前就拒绝。现已为 save journal 绑定规范化完整参数，禁止 ID 冲突、已失败 ID 重用及 `running`/`outcome_unknown` 盲重试；applied replay 使用已记 fingerprint。Agent `write_file` 的 create/replace/append 统一经 `DocumentService.save_path`，raw tool args 指纹绑定 journal；临时文件/SQLite 判据确认 append retry 不会二次追加。相关八组聚焦回归计数更正为 **207 passed**（DEV-20260929-049），vaultguard clean。

R04 未完：`ChapterDocumentAdapter` 与 `story_knowledge.update_note_tags` 仍经 `utils.save_note` 写正文，`Agent apply_patch` 仍原子直写；需要保持 chapter revision、Story Commit/draft callback 与数据库事务一致，再收敛 tag batch。文件 replace、数据库登记/章节 revision 与 journal result 的失败窗口及恢复证据尚需补齐。

## 26. R04 收口与 R05 开工

DEV-20260929-050 完成了 R04 的收口：HTTP、Agent、章节和标签正文写入复用 `DocumentService`；operation journal 对 save/move/folder move/trash/restore/import/tag batch 绑定请求参数，`failed`、`running`、`outcome_unknown` 不允许盲目复用。保存的文件替换、文稿登记、章节修订、Story Commit/调用方回调及 applied 结果位于同一 SQLite 事务；文件系统与 SQLite 仍不能组成物理原子事务，无法由 token 证明安全补偿时保留 `outcome_unknown`，由作者检查 operation 状态和文稿 fingerprint 后决定恢复。文件组织操作在数据库失败时仅于 token 未变化且源路径可用时回补。

退出复验为聚焦 Python **261 passed, 1 warning**（vaultguard clean）、前端 build 通过、throwaway vault browser gate **98 passed**。未跑全量 Python、真实 vault、真实 Provider、P02 mutation battery 或安装布局证明；这些全链路/安装门留到 R09。R04 已收口；下一片按 R05 计划从正典写/Story Commit 与依赖失效事务纵切，随后处理关系阶段/事件/节点/认知及导航、上下文、历史/备份协作，不新增 schema 代次。

## 27. R05 片 1：设定候选正典提交事务

DEV-20260929-051 的 RED 重现 `NarrativeStore.apply_setting_candidate` 在 Story Commit 创建失败后，仍留下新正典记录、applied 候选和带记录标记的作者 Markdown。现在候选状态 CAS、正典创建/来源修订、Markdown 同步和 Story Commit 在同一 SQLite 写事务内协调；`DocumentService.before_finalize` 在文件 replace 后、applied operation result 前执行候选状态与 Commit 写入。新建规则文档的模板与记录块合为一次 CAS 写入，避免 Commit 失败后留下空模板。文件回补使用写入 fingerprint 作令牌；无法证明安全回补时持久化候选 `outcome_unknown`，HTTP 返回 409 并拒绝再次应用。

RED 为两条提交失败/补偿不确定判据与一条 unknown HTTP 映射判据，均复现预期失败；GREEN 包括成功提交、候选重放拒绝和文稿/Store/Commit 同步。`tests/test_narrative_director.py`、story knowledge/API/revision/phases 与 `test_document_workspace.py` 聚焦合跑 **213 passed, 1 warning**，vaultguard clean；没有真实 Provider。尚未完成 R05：下一片复核关系阶段、事件、节点与认知写用例，再按顺序处理导航/图查询、上下文失效和历史/备份。无新 schema 代次。

## 28. R05 片 2：抽出故事时点纯规则

DEV-20260929-052 将 occurrence/origin/edge/node stage 词表与中文别名、左闭右开 episode interval、重叠判断和 thread-node stage 归一抽到无数据库/文件依赖的 `backend.story_timeline_rules`。`StoryStateStore` 保持既有常量导出与 `_interval`、`_intervals_conflict`、`_resolve_thread_node_stage` 兼容面，规则错误由 facade 转回 `StoryStateError`；存取、事务和 schema 仍留在原 Store owner。

先加 standalone rule/facade 判据，模块缺失时 **1 failed**；之后关系阶段与 Store suites **32 passed**，vaultguard clean。此片只抽纯规则，未改变 K 的输入语义或 schema。R05 继续顺序：事件/节点/CAS 与版本联动 → 导航/图查询 → 上下文依赖与最终 manifest → history/backup。

## 29. R05 片 3：统一故事扩展 schema 初始化

DEV-20260929-053 将 narrative、review 与 durable job 的表定义/索引集中到 `backend.story_schema`，并将 `draft_candidates.author_message`、`setting_candidates.applied_thread_id`、`card_sets.idempotency_key/context_manifest_json` 的旧库补列迁移集中到同一处。`StoryStateStore._initialize` 是唯一调用入口；三个领域服务构造函数不再连接数据库或发 DDL，避免只读 API 每次构造服务时重复跑 schema 代码。schema version 未改变。

先加两条目标判据，初始结果 **2 failed**：Store 初始化后扩展表缺失、服务构造期执行建表。改后 StoryStateStore 与 R05 相关 story/review/jobs/backup 测试合跑 **225 passed, 1 warning**，vaultguard clean；compileall 和 diff check 通过。只读服务构造已不触发 DDL；Store 显式打开旧库仍会运行既有幂等迁移，这是统一入口的升级边界。事件/节点/认知版本联动、图查询、上下文最终指纹和 history/backup 事务仍待完成。

## 30. R05 片 4：事件与关联节点 CAS 联动

DEV-20260929-054 复核 `StoryStateStore.update_event`：它在 occurrence 从 planned/occurred 切换时同步关联节点的 occurrence、revision、updated_at，但原代码未检查节点 UPDATE 的 rowcount。通过 SQLite `BEFORE UPDATE ... RAISE(IGNORE)` 注入模拟 CAS 零行，旧实现提交了事件却留下节点旧投影。现将零行作为 `revision_conflict` 409，并由同一个 immediate transaction 回滚事件与关联节点变更。

修前新增判据 **1 failed**；修后另覆盖一个事件关联多线节点时 revision/updated_at 一并轮换，旧 node token 被拒绝。R05 story/review/jobs/backup 与 Agent scope 聚焦回归 **227 passed, 1 warning**，vaultguard clean。下阶段处理导航/图查询，再处理上下文输入指纹与 history/backup；不扩大 schema 代次。

## 31. R05 片 5：graph 投影与范围后截断

DEV-20260929-055 把旧全图 DTO 的纯行→节点/边转换抽到 `backend.story_graph_rules#build_story_graph`，`StoryStateStore#story_graph` 保留查询 facade。POV 全图在 `StoryStateStore#story_graph_for_scope` 的只读事务快照内读取同一批行、逐记录走统一 scope owner，再分别对可见节点/边应用输出上限；原先先 slice 后 scope 的顺序会让隐藏边吃掉模型可见名额。输出中的隐藏边仍只含安全 withheld stub；结构边与节点端点一致。

新 DTO 模块在加入前无法导入（1 failed）；隐藏边先于可见边的 `edge_limit=1` 场景也先失败（1 failed）。改后 navigation、cognition API/scope、story knowledge 与 Agent tool scope **124 passed, 1 warning**，vaultguard clean。当前仍从 legacy 全图加载再过滤，scope 顺序与读快照正确但不是大型图的数据库分页实现；在 R09 性能门实测后再决定是否需要专用邻接查询优化。

## 32. R05 收口：最终模型输入与 snapshot/backup 协作

DEV-20260929-056 将 `backend.context_builder#build_context` 的 ContextBundle fingerprint 绑定 `model_input` 最终 UTF-8 字节 SHA-256；builder version 为 `0.4.2`。Narrative freshness 使用同一 bundle fingerprint，因此最终输入变化、候选 manifest 未变化时也会拒绝旧候选；Agent preview 继续额外绑定 `context_prep#preparation_id` 与会话/provider budget 参数。未新增表或 schema 代次。

history/restore 检查通过 R05 聚焦回归：Story Commit narrative snapshot、恢复后候选 freshness、所有 project-scoped 表进入 backup counted list 或列入具名 exclusion、项目删除覆盖全部 scoped 表、ZIP 旧/新格式与恢复校验。最终输入 hash 和完整 context manifest 同在现有 narrative run input/context manifest JSON 内，随既有 snapshot/ZIP 库备份保存。328 tests passed，vaultguard clean；详细命令和功能 RED/GREEN 见开发档案 DEV-20260929-056。全量 suite/browser/install/performance 仍属于 R09。

## 33. R06 片 1：工具 context 与 Pydantic schema 所有权

DEV-20260929-057 将共享 `AgentToolContext` / `ToolDefinition` / access-handler-preview 类型提到 `backend.agent_tool_contracts`，所有现有调用仍从 `backend.agent_tools` 读到同一 Python 对象。`StrictToolArgs`、嵌套值深度/数量限制与工具入参模型移到 `backend.agent_tool_schemas`；该文件不注册工具也不拥有 handler。`AgentToolRegistry`、授权判定、网关以及单一 `build_story_tool_registry` 继续在 agent_tools facade，R06 后续再按计划拆 handlers 与宿主协作。

新模块导入与旧 facade 对象身份测试分别在模块不存在时 RED 1 项；抽取后 contract/schema identity 测试 2 passed。授权、schema consumer、scope、tool gateway、extension selection、core service/runner 等 R06 聚焦回归共 286 passed、vaultguard clean。该片未改变公开 schema/risk/approval/tool visibility，也没有搬动工具注册数据。详细命令见 DEV-20260929-057。

## 34. R06 片 2：scope/path/context 与文件只读工具

DEV-20260929-058 将 workspace root/path policy 迁至 `backend.agent_tool_workspace`，turn scope 解析迁至 `backend.agent_tool_scope`；`AgentService` 直接用 scope 模块而非经 `agent_tools` 取 helper。当前上下文 handler 移至 `backend.agent_tool_context`，文件目录/list/read/search handlers 与隐藏项目文本、UTF-8 限幅 helpers 移至 `backend.agent_tool_files`。`agent_tools` 保持原符号入口，registry 仍为唯一实例；三种章节文件读取通过显式注入既有 `_chapter_verdict`，而 `get_current_context` facade wrapper 运行时传入 facade 上的 `build_context`，保住已有替换 seam。范围 policy、path policy、prepared bundle、结果字段均未另写一套。

边界判据对新模块不存在时 **1 failed**；context handler 初迁后旧 facade `build_context` monkeypatch 失效（预算用例 RED），更新兼容注入判据后 **2 failed**（handler 链接判据与 20k provider-sized payload），wrapper 修复后对应 **6 passed**。文件只读/范围/上下文聚焦回归为 **113 passed**；完整 R06 选定回归在文件迁移后为 **290 passed, 1 warning**，vaultguard clean。编译与 `git diff --check HEAD` 通过；完整 suite/browser/install/performance 留待 R09。

## 35. R06 片 3：Agent 工作区文件写工具

DEV-20260929-059 将 `write_file` / `apply_patch` 及各自 preview、直接章节正文写保护迁至 `backend.agent_tool_files`。`agent_tools` 保留兼容 handler 包装，并注入原有参数哈希、内容哈希与 diff preview helper；文件副作用仍只经 `DocumentService.save_path` 和 operation journal，原有 expected hash/CAS、retry/result replay 与章正文保护不变。

本片发现 `AgentToolContext.workspace_root != notes_root` 时工具以 workspace 相对路径作读校验、却用 notes 根初始化 `DocumentService` 的写入错位；新 RED 判据证明文件未出现在 workspace（**1 failed**），并与既有 split-root patch 集成用例的 `document not found on disk` 红形一致。写服务按已经验证的 `workspace_root(ctx)` 构造后两者通过；StoryStateStore / operation journal 仍是同一项目库。本片不是物理文件/SQLite 原子性改造，也没有引入新的持久化 owner。

新 handler 归属判据先 RED **1 failed**，迁移后通过。facade/gateway、write replay/append、patch CAS、split-root、scope 与 R06 所选完整回归为 **796 passed, 1 warning in 84.92s**，vaultguard clean；`compileall` 与 `git diff --check HEAD` 通过。全量 suite/browser/install/performance 仍属 R09。下一片按计划迁故事 proposal/write handler，再处理 Agent task/approval/SSE host。

## 36. R06 片 4：故事变更 proposal staging handlers

DEV-20260929-060 将 `_source_revision`、`_stage_typed_proposal`、候选归一 helper 与实体/关系/事实/故事线/章节/语义重构/通用 story staging handlers 移至 `backend.agent_tool_proposals`。兼容 facade 继续 re-export 同一对象，preview 仍复用相同归一 helper；模块只创建 `proposal` 候选，不直接应用正典、不创建额外事务或 schema。作者批准后的应用、Story Commit、CAS 与 unknown/补偿仍走原 gateway/Review/Narrative/DocumentService 路径。

模块 owner identity 判据先 **1 failed**，迁移后通过。首轮组合回归暴露一个 `_workspace_path` 别名遗漏（`test_agent_has_approved_chapter_lifecycle_and_can_create_a_chapter`），修复后复跑同一组 Agent/core/runtime/story proposal 回归为 **839 passed, 1 warning in 87.18s**，vaultguard clean；详情见 DEV-20260929-060。compileall、P02 anchor preflight（382 条，坏锚点 0）、文档锚点检查（2818 格、OK 1962、坏引用 0）和 `git diff --check HEAD` 通过。full release/browser/install/performance 属 R09；R06 后续 task/approval/SSE host 与 registry facade 尚未开始。

## 37. R06 片 5：Agent task、approval 与 SSE 宿主协调

DEV-20260929-061 将单实例 task/token map、turn task 去重、完成回收与 grace shutdown 移至 `backend.agent_task_host#AgentTaskHost`；`AgentService._tasks` / `_tokens` 是原字典的兼容视图，没有第二份 mutable state。`backend.agent_turn_order#AgentTurnOrder` 唯一持有 project/session 条件通知，并继续从 AgentStore 读 durable turn rows；`backend.agent_event_stream#AgentEventFanout` 只管理内存唤醒队列，SSE 仍分页回读 Store durable log 并保留 1000 队列容量及 public-event projection。`backend.agent_interaction_host#resolve_pending_decision` 只拆出 pending item selection 与 question/approval decision/event payload 规则；CAS、重复决策幂等、版本冲突、resume attempt、历史/checkpoint 编解码及事件 append 仍在既有 Store/service/runtime owner。

四个新模块的边界判据在模块创建前共 **9 failed**，实现后各 standalone contract 通过。组合回归验证重复批准/重启恢复、attempt lineage、取消/重试与 unknown、turn 排序、跨实例 durable log、SSE cursor/replay/队列满、core single-loop/history/checkpoint；R06 选定组 **848 passed, 1 warning in 87.59s**，vaultguard clean。完整命令见开发档案 DEV-20260929-061。下一片仅剩 `agent_tools` 唯一注册 facade 归位与兼容身份/工具库存量末门；R06 仍进行中。

## 38. R06 片 6：工具定义目录与兼容构造门面

DEV-20260929-062 将原 `build_story_tool_registry` 中的 76 个 `ToolDefinition` 声明搬至 `backend.agent_tool_registry#build_story_tool_catalog`。新模块持有唯一 name/description/schema/category/access/risk/approval/visibility/sequential/result-limit 元数据；函数通过显式 `Mapping[str, ToolHandler]` 接收 handler，模块顶层不 import `agent_tools`，不产生反向静态依赖。`agent_tools._story_tool_handlers` 显式绑定 83 个仍由当前文件/已拆 handler modules 提供的对象；旧 `agent_tools.build_story_tool_registry()` 继续返回现有唯一 gateway `AgentToolRegistry`。运行时授权/journal/preview/执行逻辑未迁移到第二处，两个 context/rule 输出 limit 常量由新 catalog owner 导出。

新的 catalog owner/integration test 在模块不存在时 **1 failed**；迁移后 registry owner、旧入口输出、76 项名称顺序、定义对象均通过。tool inventory、授权、gateway 与 extension focused group **77 passed, 1 warning**；R06 组合回归 **849 passed, 1 warning in 87.10s**，vaultguard clean，详见 DEV-20260929-062。AgentToolRegistry gateway 和剩余 story read/context prep/memory/skills/command/workflow handlers 仍在 `agent_tools`；注册元数据唯一不等同于 handler 组织完成，阶段仍开放。

## 39. R06 片 7：Skills handler adapters

DEV-20260929-063 把 skill runtime 构造与 list/view/manage/preview adapters 移至 `backend.agent_tool_skills`；目录/查看逻辑复用 `agent_tool_files.project_skill_material_hidden`、bounded text 与 `agent_tool_workspace.workspace_root`，底层安全发现和文件修改仍由 `backend.agent_skills.SkillRuntime` 单一持有。`agent_tools` 通过导入别名保留 `_skill_runtime`、`_list_skills`、`_view_skill`、`_preview_manage_skill`、`_manage_skill` 的对象入口，注册目录无需改动。

owner identity 判据在模块添加前 **1 failed**，迁出后通过。技能、POV hidden/excluded、scope、工具清单、authorization 及相关 Agent/core/runtime R06 组合回归为 **850 passed, 1 warning in 87.39s**，vaultguard clean；见 DEV-20260929-063。仍待拆 `agent_tools` 中 story read/context prep、memory、command/Git 与 narrative workflow adapters；本片不关闭 R06。

## 40. R06 片 8：历史 scope projector 所有权

DEV-20260929-064 将历史 tool-result 的身份抽取、当前 turn scope 复判、人物认知投影/withhold 和 `scope_history_for_turn` 迁至 `backend.agent_tool_scope`；同模块继续拥有 turn scope 解析及 project-scoped `_judgeable`。`AgentService` 改为直接依赖该 owner，`agent_tools` 只通过同对象导入兼容旧调用面，且 story-read scope handler 继续调用同一 canonical-text/judgeable 实现。历史 role/content/details 形状、工具调用配对、scope actions、审计与 durable history codec 未变。新 owner identity 判据先 **1 failed** 后通过；范围/历史/上下文聚焦组 **110 passed**，R06 组合回归 **851 passed, 1 warning in 88.92s**，vaultguard clean。文档锚点的两条旧模块定位已更正，修正后的全量结果见 DEV-20260929-064。

## 41. R06 片 9：scope pagination 与 memory read adapters

DEV-20260929-065 将先判后切 `_scope_window` 与 `_unique_withheld` 收入 `backend.agent_tool_scope`，文件适配器继续通过旧名字重导出去重 helper。新增 `backend.agent_tool_memory`，唯一持有 `_memory_gate`、`search_agent_memory` 与 `get_agent_memory` 读取 handlers；范围读取直接复用 scope owner，记忆存储、引用解析与投影规则仍归 `AgentMemoryStore`/既有 scope policy。`agent_tools` 兼容出口导出相同 handler/helper 函数对象。未移动 memory proposal/forget author-action 写 handlers。

新增 owner 判据对 scope window 与 memory read owner 先 **2 failed**；迁移后的第一次聚焦运行抓到 `_project_skill_material_hidden` 别名遗漏（9 failed，其余 113 passed），对齐 facade 的显式 import alias 后复跑聚焦组 **122 passed, 1 warning in 11.46s**，vaultguard clean。R06 Agent/core/runtime/story 组合回归 **853 passed, 1 warning in 87.87s**，vaultguard clean。`.venv/bin/python -m compileall -q backend`、P02 anchor preflight（382 项，stale 0、既有重复 2）及 `git diff --check HEAD` 通过；旧文档中 `_scope_window` 与 `_memory_gate` 的定义路径已更新为唯一 owner，完整文档锚点扫描见 DEV-20260929-065。

## 42. R06 片 10：直接 story record getters

DEV-20260929-066 将 `_record_verdict`、`_record_scope_details`、`_project_direct_cognitive_record`、`_scrub` 与 `_withheld_record` 归入 `backend.agent_tool_scope`。新增 `backend.agent_tool_story_reads`，唯一持有 entity/relationship/fact/thread 按 ID 直读 handlers；`agent_tools` 同对象导出供旧 Python callers 和唯一 tool catalog 使用。记录所有权、empty-id 的项目级行为、POV/作者双档范围判定、belief projection、模型侧被挡/不存在同态和 author withheld audit 继续使用原实现。

owner identity 判据在新 adapter 缺失时 **1 failed**。scope/history/memory/direct-read/inventory 聚焦组 **115 passed**、vaultguard clean；R06 Agent/core/runtime/story 组合回归 **854 passed, 1 warning in 89.86s**，vaultguard clean。P02 preflight 起初暴露 MX123 仍锚定旧 getter helper 文件；将它改到 scope policy owner 后 382 项 stale 0（既有重复 2）。全量文档锚点与 diff 检查证据见 DEV-20260929-066。

## 43. R06 片 11：共享范围结果过滤 adapters

DEV-20260929-067 将 `_scope_partition`、`withheld_for_model`、`scope_lookup_unavailable_for_model`、通用树/列表/嵌入 JSON/差分过滤及其范围投影辅助符号迁到 `backend.agent_tool_scope_filters`。它复用 `agent_tool_scope` 的记录身份判定、judgeable universe、单条 scope verdict、认知投影输入、先判后切分页与 withheld 去重；模型结果和作者审计仍在原出口分离。`agent_tools` 导入同一函数对象，兼容调用路径与 catalog handler 接线不变。

owner identity 判据在目标模块缺失时 **1 failed（ImportError）**；迁移后 scope/filter/handler 九个入口身份均一致。scope/history/context/memory/inventory 聚焦组 **116 passed**，vaultguard clean；R06 Agent/core/runtime/story 组合回归 **855 passed, 1 warning in 87.52s**，vaultguard clean。`compileall`、`git diff --check HEAD` 通过。P02 锚点随 `_scope_partition` 与结果投影搬迁后更新 MX124/MX136/MX137，382 项 stale 0、既有重复 2；完整文档锚点结果见 DEV-20260929-067。剩余 story context/list/search handlers、memory proposal/forget、command/Git、narrative workflows 与 gateway 仍未收口。

## 44. R06 片 12：story context/search adapters

DEV-20260929-068 将 `_arg_or_turn`、`_arg_list_or_turn`、`_context_bundle`、`_preview_story_context`、`_search_story` 与 `_search_story_context` 迁入既有 `backend.agent_tool_context`。该模块现同时持有 current-context read 与 context preparation/search adapters；story search 使用唯一 `agent_tool_scope` 先判后切策略，RAG context search 使用唯一 `agent_tool_scope_filters` 结果过滤。`build_context` 仍生成 context manifest/fingerprint/budget，preview 与 create-card-set/create-narrative-run/create-setting-run 共用同一 bundle helper。`agent_tools` 导出同对象，current-context 旧 wrapper 的 builder 注入能力保留。

owner identity 判据迁移前 **1 failed**、迁移后 6 个 helper/handler identity 全通过。context/search/scope/inventory 聚焦组 **113 passed**，R06 Agent/core/runtime/story 组合回归 **856 passed, 1 warning in 88.30s**，vaultguard clean；warning 为现存 AnyIO portal 弃用提示。compileall、diff、P02 preflight（382 项 stale 0、既有重复 2）通过；文档锚点最终结果见 DEV-20260929-068。剩余读/list/report handlers、memory write、command/Git、narrative workflow 与 gateway 尚未关闭。

## 45. R06 片 13：story list/read/report adapters

DEV-20260929-069 将 27 个额外 story read/list/report handlers 与 `_narrative_store` helper 迁入 `backend.agent_tool_story_reads`；连同此前四个按 ID getter，该模块持有 31 个故事读取 handlers。分页 list adapter `_sliced` 与章节 scope wrapper `_chapter_verdict` 移至 `backend.agent_tool_scope`，继续调用唯一的 scope window / record verdict。`agent_tools` 同对象导出大部分 handler；`_get_story_rules` 和 `_list_story_findings` 保留薄 facade wrapper，将原 reader 与 audit-to-chapter lookup 注入 owner，实现的查询/范围逻辑没有第二份。

owner 判据迁移前 **2 failed**、迁移后 read handler 与 pagination helpers 所有身份断言通过。scope/context/history/memory/inventory/audit 聚焦组 **132 passed**，R06 Agent/core/runtime/story 组合回归 **858 passed, 1 warning in 88.01s**，vaultguard clean；编译、diff、P02 preflight（382 项 stale 0，既有重复 2）通过。文档锚点重定位后结果见 DEV-20260929-069。剩余 memory write、command/Git、narrative workflow 与 authorization/journal gateway 尚未结束 R06。


## 46. R06 片 14：Agent memory author-action adapters

DEV-20260929-070 将候选记忆 preview/propose 与长期记忆 preview/forget handlers 移至 backend.agent_tool_memory。候选仍记录当前 session/turn 来源引用并使用原 tool-call 幂等键；提议只创建待作者确认的 candidate，遗忘仍要求 preview revision 与实际删除 CAS 相符。AgentToolRegistry 的 authorization/approval/journal gateway、工具名、schema、risk 与审批模式未变。

共享 _agent_idempotency_key 归入 backend.agent_tool_contracts，供不同写 adapter 复用；agent_tools 保留同对象兼容导出。author-action owner identity 判据在新 owner 未含写 handlers 时 1 failed，迁移后四个 preview/handler 与 facade identity 通过，幂等 helper 也保持同一对象。

记忆/范围/授权/合同聚焦组 48 passed, 1 warning in 2.30s，vaultguard clean；R06 Agent/core/runtime/story 组合回归 858 passed, 1 warning in 87.67s，vaultguard clean。compileall、git diff --check HEAD 及 P02 preflight（382 项 stale 0、既有重复 2）通过。全量文档锚点重扫待 DEV-070 同步完成后运行。

候选未自动激活，忘记动作仍走作者确认和 revision 检查；真实 Provider 未运行，真实 vault 未访问。R06 仍未收口，command/Git、narrative workflow adapters 与 authorization/journal gateway 尚待完成。

## 47. R06 片 15：command/Git adapters

DEV-20260929-071 新增 `backend.agent_tool_commands`，集中持有 command allowlist 与 Git read-only policy、workspace/Git argv 验证、受限进程环境、输出归一/上限、subprocess 执行与取消/超时、bash preview/run/runtime，以及 Git status/diff 的路径识别、章节映射和范围过滤。`agent_tools` 兼容入口导出同一组函数和常量；完整 owner identity 判据覆盖迁出面。Git 状态行与 diff block 仍在交给模型前按当前 turn scope 过滤，授权/journal gateway 继续只有一份实现。

目标模块缺失时 owner 判据 **1 failed（ImportError）**；command/Git 安全、scope、gateway 聚焦组 **177 passed**，R06 Agent/core/runtime/story 组合回归 **859 passed, 1 warning**，vaultguard clean。`compileall`、`git diff --check HEAD`、P02 preflight（382 项 stale 0、既有重复 2）及全量文档锚点检查（2819 anchors、0 越界/缺符号/重复定义）通过，具体命令和结果见 DEV-20260929-071。

本片未改变 tool names/schema/risk/approval，也未新增 shell 能力。R06 仍开放：narrative workflow author-action adapters 与 authorization/journal gateway 边界审查待完成；真实 Provider、真实 vault 与 git 发布操作均未执行。

## 48. R06 片 16：narrative workflow adapters 与 gateway 退出复核

DEV-20260929-072 将 card-set、narrative/setting run、draft/setting candidate、audit/delivery 与 `ask_story_direction` handler 归入 `backend.agent_tool_narrative_workflows`；作者审阅、持久任务 worker、候选状态与正典边界保持原样。`agent_tools` 通过同对象兼容导出；run handler 留一个只传入旧 worker factory 的 facade wrapper，业务执行仍只有 owner 一份。`_draw_cards` 仍是同一 direction handler 的旧别名。

gateway 复核结果：`AgentService` 是产品代码中 `build_story_tool_registry` 的唯一 backend caller；唯一目录 builder 为 `build_story_tool_catalog`，76 项唯一名称与 definitions 由 registry 测试核对。生产 handler invocation 只发生在 `AgentToolRegistry._invoke_definition`；该入口统一做 authorization、approval-bound argument hash、preview、operation journal、lease/CAS 与明确 unknown/stale 结算。typed proposal finalizer 仅由目录显式标记 `auto_commit_on_approval` 且存在 journal operation ID 时触发。直接工具路由仍由 HTTP 合同拒绝；授权、durability、工具目录、候选应用和 core runtime 回归均通过。没有发现第二个 catalog、handler dispatch 或授权旁路。

叙事 handler owner 判据先 **1 failed（ImportError）**；workflow 聚焦组 **205 passed**，R06 Agent/core/runtime/story 组合门 **860 passed, 1 warning**，vaultguard clean。编译、diff、P02 382 项锚点预检通过。该片关闭 R06；全量 Python/browser/install/performance 仍按计划留到 R09，真实 Provider 未运行，真实 vault 未访问。详细命令与文档锚点最终扫描见 DEV-20260929-072。

## 49. R07 片 1：项目 lifecycle service 与删除路径边界

DEV-20260929-073 将 project list/create/delete/claim 用例从 `backend.http.routers.projects` 提到 `backend.project_service`；router 留 HTTP 请求/错误映射。`ProjectContextRegistry` 继续拥有按 resolved vault root 与 project ID 组合键隔离的缓存，service 删除后只 discard 对应 entry。数据库删除、项目目录/trash/deliveries 清理与文稿扫描缓存失效的先后顺序不变。

三个先红用例证明旧 `resolve()` 路径校验未检查父目录符号链接：`projects`、`trash`、`deliveries` 被指到 vault 外时，旧路由返回 200 并删除临时 sentinel。service 现在逐层拒绝符号链接和非目录父级，且在 StoryStateStore 删除前预检所有目标。项目/service/deletion/API 组合 **33 passed, 1 warning**，vaultguard clean；compileall 与 diff check 通过。详细命令与结果见 DEV-20260929-073。备份/恢复、分享/导出、附件和临时文件职责仍属 R07 未完成范围。

## 50. R07 片 2：项目备份服务与恢复路径边界

DEV-20260929-074 将 backup/restore runtime/project context、vault path policy 与 ZIP service 调用移入 `backend.project_backup_service`；`story_workflows` 只保留 HTTP DTO/error adapter。先红 API 用例证实原 restore path 算法在 `.storyide/restored-projects` 为指向 vault 外的 symlink 时仍返回 200；新 owner 逐层拒绝现有 symlink/非目录，并按 vault root 检查最终目标。

backup/restore HTTP 与 workflow gates **31 passed**，跨模块 ZIP/历史/Agent memory/story/document restore cases **57 passed**，vaultguard clean；compileall、diff、P02 preflight 通过（382 项 stale 0，既有重复 2）。底层 ZIP manifest、counts/checksum、secret separation、legacy restore 和 outcome_unknown 恢复路径未变；真实 vault/Provider 未使用。更多命令与限制见 DEV-20260929-074。R07 尚有 global settings、sharing/export、attachments 与 archive temporary-file ownership 待实施。

## 51. R07 片 3：设置边界、附件写入与归档临时文件

DEV-20260929-075 将附件落盘迁至 `backend.attachment_service`，兼容 `utils.save_uploaded_image` 保留；path traversal 与外部 symlink 在 `mkdir` 前被拒绝。`backend.archive_service` 统一持有 archive temp path/prefix、压缩格式集合、响应临时文件创建与启动清理；PID-tagged、超过一小时且 owner 已退出的 archive 才被 sweep，活进程慢下载保留。分享/导出路由继续使用 `backend.share` token owner、`backend.export` renderer 与 symlink-aware folder collector；public share route 独立于作者认证并按 project token lookup。

全局模型/RAG 配置现有语义在 R07 核对并加门：配置位于 vault-wide `__global__` scope；删除 project 不删除配置；凭据 API key 仍由安装级 `provider_credentials`/环境读取，ZIP 只保留非秘密 provider/model choice。附件/归档 service owner 首先红；旧附件拒绝路径先在临时 vault 外创建 `_attachments`，旧 archive sweep 会删除仍由 live PID 拥有但 mtime 超过一小时的临时包，两项修复后均有回归。R07 组合 **171 passed, 1 warning**，backup/document filtered suite **15 passed**，vaultguard clean；浏览器门 **98 passed (2.2m)**。frontend build/typecheck 通过。`test_release_paths.py` 有 **19 passed/1 failed**：clean-checkout Docker guard 当前检测到 25 个未入索引 backend 文件，R08 会以发行包构建核验并在完整 index 可用后重跑该门。PID macOS 分支实测；Windows 查询遇到不确定状态时保留文件，但没有 Windows 主机验证。详细命令见 DEV-20260929-075；R07 已关闭。

## 52. R08：依赖边界、兼容面与安装证明

`tests/test_backend_organization_boundaries.py` 新增组合根/路由/服务依赖方向守卫（`#test_migrated_layers_do_not_import_the_composition_root_or_each_other_backwards`）、纯 `story_graph_rules.py` / `story_timeline_rules.py` 无 I/O（`#test_pure_story_rule_modules_have_no_io_imports_or_calls`）、router 单次注册（`#test_main_registers_each_router_once`）、MCP 导入不加载第二个故事应用/Store（`#test_mcp_import_does_not_load_a_second_story_service`），以及安装证明自身不探测 repository vault。既有 `tests/test_agent_tool_registry.py` 保持 **76 项唯一 tool definitions**；`tests/test_backup_restore_gates.py` 继续覆盖 ZIP manifest、旧版恢复、项目隔离与 scoped-table 备份边界。

wheel 覆盖守卫 `#test_install_proof_detects_any_runtime_python_module_missing_from_a_wheel` 与 `scripts/p10_install_start_proof.py#_expected_runtime_python_files` 将显式 setuptools 包内全部 `.py` 纳入发行核对。`#test_install_proof_reports_runtime_sources_missing_from_the_git_index` 通过临时 fake repo 验证未入 index 的运行模块会被识别；仓库外证明只使用自身临时目录，不读取 `data/.storyide/`。干净源码快照已证明 release-paths **20 passed**、安装证明全项通过，117 个显式包 Python 文件在 index、0 个遗漏；共享工作树保留原状态且仍有 25 个 backend 源文件未入 index，因此直接从该共享树构建的 clean-index/clean-worktree 声明会如实失败。

R01 探针 `scripts/r01_contract_probe.py#_environment_names` 递归识别环境读取。与 K 修复后 baseline 比较的 544 个原始差异均可分类：router dependencies、import graph、symbol inventory、环境读取模块归属和 lifespan call-site 属结构迁移；公开 route core 为 **240/240**，依赖 callable 名一致，35 个环境变量的并集相同，behavior snapshot 相同。OpenAPI 唯一行为差别是 R03 已记录的 Agent SSE 响应媒体类型由 `application/json` 改为 `text/event-stream`，由 `tests/test_http_agent_router.py::test_agent_event_stream_openapi_declares_sse_media_type` 守卫。R01 最终树复核、安装与全链路门已于 DEV-20260929-078 完成。

### 52.2 R09 最终复核（DEV-20260929-078）

当前树的同版本 R01 对照确认：240/240 route core、76/76 Agent tool definitions、35 个环境变量集合及数据库/schema/backup shape 不变；依赖 callable、环境键所属模块、import graph、symbol inventory 与 lifespan 调用名差异对应已实施的模块归属调整。OpenAPI 唯一公开合同变化仍是已登记的 Agent SSE media type 修正。K 修复后的模型输入带上事件细节；文稿并发写入是非确定性 SQLite 争用观察，不以单次读数判合同。当前快照 hash 见 DEV-20260929-078。

R09 的 P06 固定 A/B 性能窗口已在原 4×27 参数和原阈值下通过；全量 Python、前端/browser、schema 1 迁移、旧 Agent vault 跨树回放、干净安装、Docker、core-only demo、文档锚点和 mutation anchor preflight 均有当前证据。隔离源码快照覆盖当前全部 117 个发行 Python 模块；共享工作树仍保留 25 个原有未入索引模块，因此安装证明在该隔离快照运行，没有调整用户 index。报告与最终性能数值见 DEV-20260929-078 及 R→N handoff。

### 52.1 兼容面调用者与移除条件

| 兼容面 | 当前调用者/用途 | 移除条件 |
| --- | --- | --- |
| `backend.main:app` | `backend.cli`、uvicorn、README 与唯一公共 ASGI 启动入口 | 持续保留单一应用入口；只有明确改变发行/部署合同后才可改名。 |
| `backend.main.config` | `backend.cli` 读取 host/port/reload；API/TestClient 测试通过 `main.config` 注入临时存储与认证配置 | CLI 改为消费显式 runtime config 且所有测试改用 app factory/依赖覆盖之后再移除。 |
| `backend.agent_tools.build_story_tool_registry` / gateway | `AgentService` 是唯一生产 registry caller；core demo、R01 probe 与多组测试直接构建 registry。它仍连到唯一 `AgentToolRegistry` authorization/journal gateway | 这不是死兼容别名；只有 gateway 有唯一明确新 owner、生产与工具测试调用者已迁移且授权/journal 无旁路门仍通过时才移动/移除。 |
| `backend.utils.save_uploaded_image` | 旧 Python callers/tests 通过 utils facade 使用；HTTP workspace 直接调用 `backend.attachment_service.save_uploaded_image` | 公开兼容期限结束且仓库/下游调用者迁移之后移除 facade。 |
| `backend.main._sweep_stale_archives` | `backend.main` lifespan hook 经 `bootstrap` 注入调用；`tests/test_backend_bootstrap.py` 替换该 seam | lifespan hook 直接绑定 archive owner 且测试 seam 一并迁移后删除 wrapper。 |
| `backend.main.save_uploaded_image` | R08 调用点审计未发现使用者；仅为旧 import 重导出 | 已于 R08 删除；`backend.utils.save_uploaded_image` 兼容 facade 仍保留。 |

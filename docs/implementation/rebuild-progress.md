# StoryIDE 重建实施进度

- 执行分支：`rebuild/0.2.1`
- 基线：本地当前笔记工作区；远端 `origin/0.3.0` 仅作为能力盘点
- 目标：在同一 `backend.main:app`、同一项目目录/SQLite 和同一 `/` 工作区内完成 `0.2.2 → 0.3.0`
- 当前版本：`0.3.1`（项目基座、设置页与全局 AI/RAG 配置完成）
- 当前基座：`backend.main:app`、`.storyide/story.sqlite3`、`frontend/index.html` + `app.js`

## 版本完成情况

### 0.2.1 品牌与中文化：完成

- 用户可见产品身份、locale、PWA、主题、MCP 配置和兼容迁移统一为 StoryIDE。
- 中文项目、中文路径和中文长文本保持在当前笔记工作区内；没有新增第二个编辑器或 SPA。

### 0.2.2 基座契约与存储：完成

- `ProjectContext`/`ProjectContextRegistry` 将 vault、project、SQLite 和章节笔记根绑定到同一 FastAPI app。
- `StoryStateStore` 固定 schema name/version，提供 dry-run migration、WAL、项目隔离和原子 SQLite backup。
- 应用生命周期统一为 lifespan：启动时执行归档清理、任务租约恢复和 note index warmup。
- 保留当前 `/api/*` 和 `/api/story/*` 入口；`run.py`、Compose 和 CI 均指向 `backend.main:app`，没有并行 StoryOS 服务。

### 0.2.3 写作与故事正典：完成

- `ChapterDocumentAdapter` 复用现有 Markdown 文件、textarea、预览、撤销/重做、自动保存和 IME 路径。
- 章节 metadata、POV、参与者、契约、revision 和 expected-revision 冲突保护进入同一 Story SQLite。
- 实体、事实、关系、线程、证据、图谱和 Story search 使用稳定 ID 与 `project_id`；普通同名文本不会自动成为正典引用。
- 当前中央故事工作区复用 `story-entity-picker.js`、章节绑定列表、关系表单和任务 Dock。

### 0.2.4 AI、任务与 CJK RAG：完成核心垂直切片

- `backend/ai.py` 提供 offline/fake/OpenAI-compatible Provider、JSON 校验、typed task contract、输入 fingerprint 和脱敏模型设置。
- `DurableJobService` 提供同一 SQLite 内的幂等队列、租约、事件序号、heartbeat、取消、重试和 `outcome_unknown` 恢复。
- `StoryJobWorker` 已接入当前 app 的 `/api/story/jobs/{job_id}/run` 一次执行入口；离线、超时、无效输出和 Provider 错误会真实落库，成功结果仍是待审阅任务结果，不自动改正文/正典。
- `story_rag.py` 复用项目笔记目录做 lexical-first 检索，加入中文 CJK 全词/重叠二元组；向量和 reranker 保留为可选扩展。

### 0.2.5 审阅、版本与恢复：完成核心垂直切片

- `ReviewService` 提供 deterministic finding、audit、waiver、typed proposal metadata 和服务端 commit gate。
- 正典 fact/relationship 提案在 commit 前执行全量无副作用预检；任何一个提案非法时不写入部分正典，提案继续保持 pending。
- Story snapshot/diff/restore 覆盖章节、章节 revision、事实、线程、审阅、豁免、proposal metadata、任务和事件；恢复按依赖顺序执行并保留新历史节点。
- ZIP backup 提供 manifest、schema/identity/count 预检、成员 checksum、受控 staging、恢复到新目录和 `recovery_required` 任务状态。
- 语义重构与 AI 结果只能先形成预览/任务/提案；作者确认后才通过 revision 或 review commit 改变状态。

### 0.2.6 Web/宿主交付：完成 Web 核心

- `frontend/package.json`/lock、production copy pipeline、Node 单测、Playwright 配置和当前 StoryIDE `/` 工作区 browser smoke 已补齐。
- `host-adapter.js` 固定浏览器/Tauri 共用的窄边界；业务逻辑仍只在当前 API/服务内。
- Compose、CI quality workflow、PWA 资源和版本化缓存链已接入；浏览器 smoke 覆盖中文章节绑定、显式 StoryLink 和安全重构流程。

### 0.3.0 语义编辑器：完成核心垂直切片

- 后端 `story_semantics.py` 与前端 `story-language-service.js` 固定 `SemanticSnapshot`、StoryLink、token/reference/diagnostic 坐标、revision、canon head 和 fingerprint。
- Symbol Index/Resolver 按项目隔离，支持 stable ID、中文类型别名、确认、未解析、歧义、类型错误和归档 stale 状态。
- 原生 textarea 继续作为唯一编辑器；语义 gutter、overlay、高亮、hover、跳转定义、查找引用和诊断均为增量层。
- ChangeSet 重构先生成 preview，应用时校验 revision/fingerprint，并由 `ChapterDocumentAdapter` 生成新章节 revision；取消/过期预览不写文件。

### 0.2.2–0.3.0 前端同步与统一创建入口：完成

- 中央 Story 工作区已接入模型设置/测试、CJK RAG、durable jobs、审计与 finding 豁免、review commit、ZIP 备份恢复、事实/故事线/图谱/搜索入口；操作结果继续以当前项目为边界并保留作者确认门槛。
- 无项目首屏不再展示 `Untitled Story` 或伪造的故事数量；故事上下文栏只做项目检测、摘要和快捷入口，无项目时保留兜底创建入口。
- 文件侧栏“新建”已统一为“故事入口”（新建章节、新建项目、新建绘图）和“文档入口”（新建笔记、新建文件夹、从模板新建）；新建项目复用中央项目表单，新建章节在已有项目时定位到章节表单，无项目时先完成项目创建。
- 前端缓存键与 Service Worker 预缓存键已更新到 `ui=3`，避免独立前端继续命中旧版脚本。
- 详细方案与验收标准见 [`2026-09-09-frontend-sync-project-entry-spec.md`](../superpowers/specs/2026-09-09-frontend-sync-project-entry-spec.md) 和 [`2026-09-09-frontend-sync-project-entry-plan.md`](../superpowers/plans/2026-09-09-frontend-sync-project-entry-plan.md)。

### 0.3.1 项目基座与设置页改造：完成

- 普通文件工作区统一服从当前 `storyProjectId` 会话；初始化、项目切换和新建项目均先清理旧项目的笔记、目录、标签、模板、共享路径、统计、当前文档和 URL，再按新项目加载。
- 无项目是明确的空状态：文件区与中央区不展示默认项目、旧笔记或 `Untitled Story`；文档类新建、打开、绘图、搜索、分享、导出和写入操作都会要求先创建/选择项目，并在创建成功后继续待执行动作。
- 所有普通文档/模板/搜索/分享/图谱/媒体请求通过当前项目 ID 生成 URL；项目切换期间的过期响应会被丢弃，不能回填新项目。
- 原有设置页完成分组改造：当前工作区、AI API 配置、RAG 检索配置、设备偏好、创建与阅读行为、后端与功能状态、账户与关于。设置页接入 `/api/config`、主题/语言目录、项目目录、插件状态、全局模型设置 API 和全局 RAG 设置 API；没有故事项目也可读取/保存，读取失败显示真实错误与重试，已保存 secret 不回显。
- 故事上下文仍负责项目入口、世界设定、章节、正典以及 AI/RAG 的测试、生成、检索和审阅操作；普通设置只提供同一全局配置入口，不迁移故事内容，也不维护第二套配置状态。故事内容、结构化数据和检索结果继续按项目隔离。
- `story_rag_settings` 以全局作用域写入现有 vault Story SQLite，并通过 `/api/story/rag-settings` GET/PUT 暴露；RAG 关闭时返回显式 `provider_status=disabled`，启用时沿用当前标准库 lexical/CJK 检索。
- 设置开关改为可访问的命名操作，保留既有 localStorage 兼容键；编辑器仍是当前 Markdown textarea，未引入第二个编辑器或运行时。
- 前端缓存键与 Service Worker 预缓存键升级为 `ui=5`，发布标识统一为 `0.3.1`；本次全局配置修正会让已有浏览器重新获取最新脚本。
- 详细计划与 Spec：[`2026-09-09-0.3.1-project-base-settings-redesign.md`](../superpowers/plans/2026-09-09-0.3.1-project-base-settings-redesign.md)、[`2026-09-09-0.3.1-project-base-settings-redesign-spec.md`](../superpowers/specs/2026-09-09-0.3.1-project-base-settings-redesign-spec.md)。

## RED → GREEN / 回归记录

| Gate | 命令 | 结果 |
| --- | --- | --- |
| Python focused | `python -m pytest -q tests/test_base_contract.py tests/test_chapters.py tests/test_canon_extensions.py tests/test_ai_jobs_rag.py tests/test_review_backup.py tests/test_semantics.py` | 通过 |
| Python full | `python -m pytest -q` | **52 passed**, 18 个 httpx deprecation warnings |
| Frontend install | `npm ci --prefix frontend` | 通过，0 vulnerabilities |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend build | `npm --prefix frontend run build` | 通过，生成 `frontend/dist/` |
| Browser | `npm --prefix frontend run test:browser` | **2 passed**，单 worker、临时数据目录、真实 FastAPI |
| Compose config | `docker compose config --quiet` | 通过 |
| Story entry/UI focused | `python -m pytest -q tests/test_project_entry.py tests/test_story_api.py tests/test_story_ui.py` | **14 passed**，11 个既有 httpx deprecation warnings |
| Brand/i18n | `python -m pytest -q tests/test_021_branding.py tests/test_story_ui.py` | 通过 |
| 0.3.1 Python focused | `python -m pytest -q tests/test_ai_jobs_rag.py tests/test_ai_api.py tests/test_story_ui.py` | **11 passed**，2 个既有 httpx deprecation warnings |
| 0.3.1 Python full | `python -m pytest -q` | **55 passed**, 19 个 httpx deprecation warnings |
| 0.3.1 Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck 通过；**3 passed**；构建通过 |
| 0.3.1 Browser existing data | `npm --prefix frontend run test:browser` | **3 passed**，真实 FastAPI、单 worker |
| 0.3.1 Browser clean data | `STORYIDE_BROWSER_URL=http://127.0.0.1:8771 npm --prefix frontend run test:browser` | **3 passed**，全新空数据目录、无项目设置页与创建项目流程 |
| 0.3.1 Compose config | `docker compose config --quiet` | 通过 |

## 环境阻塞与边界

- `docker compose build`：Docker CLI 可用，但 Docker daemon socket 未运行（`connect: no such file or directory`），因此只记录 Compose 配置通过，未冒充镜像构建通过。
- `cargo fmt --check`：当前 rebuild 基座没有 `frontend/src-tauri`；已交付浏览器/Tauri 共用的 `host-adapter.js` 契约，没有恢复远端 Tauri 业务实现。
- 浏览器 Chromium 已通过 Playwright 安装到本机缓存；它不进入仓库。CI 需执行 `npx playwright install --with-deps chromium` 或使用预装浏览器镜像。
- 未调用真实外部 Provider；fake/offline/OpenAI-compatible adapter 的协议和失败状态已验证，真实网络、密钥和模型行为留给部署环境验证。

## 已知限制与下一入口

- 0.3.0 不做三方语义合并、多 Agent、云同步、第二后端或自动接受 proposal。
- 结构化 Story commit restore 不伪造 Markdown 正文；完整正文与状态恢复由 ZIP backup 链提供，章节正文修改仍通过新 revision 保留历史。
- 下一步若继续产品化，应在拥有 Tauri 工程和运行中的 Docker daemon 后分别补平台证据，再扩展可选向量/Reranker 与真实 Provider 端到端测试。

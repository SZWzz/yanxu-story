# StoryIDE 重建实施进度

- 执行分支：`rebuild/0.2.1`
- 基线：本地当前笔记工作区；远端 `origin/0.3.0` 仅作为能力盘点
- 目标：在同一 `backend.main:app`、同一项目目录/SQLite 和同一 `/` 工作区内完成 `0.2.2 → 0.3.0`
- 当前版本：`0.3.2`（项目基座、设置页、全局 AI/RAG 配置与 StoryIDE 品牌系统完成）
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
- 文件侧栏“新建”保留“新建章节、新建项目、新建绘图”和“文档入口”（新建笔记、新建文件夹、从模板新建）；新建项目复用中央项目表单，新建章节在已有项目时按当前文件夹创建普通 Markdown，无项目时先完成项目创建。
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

### 0.3.2 StoryIDE 品牌系统：完成

- 默认产品身份、首页/登录页元信息、PWA manifest、启动日志和当前发布文档统一为 StoryIDE；默认版本为 `0.3.2`。
- 主 mark 改为“页面/正文承载体 + 连续故事线”，移除旧放大镜、铅笔叠加和紫色渐变语义；图标栏继续使用现有 `/static/logo.svg` URL，不破坏已有部署引用。
- 新增 StoryIDE Line Sans 自制 SVG path 字标，提供浅色 `wordmark.svg` 与深色 `wordmark-reversed.svg`；不加载外部字体，登录页保留语义 `h1` 和主题感知的反色切换。
- 首页与登录页副标题改为“本地优先的故事创作工作台”，英文同步为 `A local-first workspace for long-form writing`，不再把产品描述为通用知识库。
- 新增真实 PNG favicon、Apple touch icon、192/512 PWA 图标；修正 HTML 中 SVG/PNG MIME 与路径不一致的问题；生产 dist 已包含所有品牌资产。
- service worker、首页脚本和前端包版本同步为 `0.3.2` / `ui=6`；后端仍以 `VERSION` 为版本单一来源，未新增第二个运行时。
- 兼容 `APP_NAME`、旧主题 localStorage、旧 MCP 环境变量、client alias 和 archive 前缀继续保留；它们不进入新的用户可见品牌或新状态写入。
- 品牌规范记录在 [`docs/brand-guidelines.md`](../brand-guidelines.md)，实施计划和 Spec 见 [`2026-09-09-0.3.2-storyide-brand-refresh-plan.md`](../superpowers/plans/2026-09-09-0.3.2-storyide-brand-refresh-plan.md) 与 [`2026-09-09-0.3.2-storyide-brand-refresh-spec.md`](../superpowers/specs/2026-09-09-0.3.2-storyide-brand-refresh-spec.md)。

### 0.3.3 故事知识层与左侧独立面板：基础纵切完成，可靠性增强按版本计划推进

- 标签、双向链接、统一图谱、ContextBuilder 和 MCP 项目化适配的第一版已落到当前 `backend.main:app` 与当前 `/` 工作区；图谱节点、RAG 来源和 Story 对象可以按项目回溯。
- 世界设定、人物、关系/事实、故事线、检索与图谱已分别接入左侧独立面板，交互风格与设置面板一致；所有入口都在项目未选择时先进入创建/绑定流程。
- 世界、人物、关系和故事线面板首次打开时通过幂等 `POST /api/story/scaffold` 生成项目根目录下的 Markdown 规则入口：`世界.md`、`人物.md`、`关系.md`、`故事线.md`；已有正文不会被覆盖。
- 原先名为“故事设定”的综合入口已更名为“项目概览”，其内容是项目、章节绑定、结构化设定和审阅状态总览；真正的故事规则入口分别由“世界设定、人物、关系与事实、故事线”承担。
- 项目管理已支持删除显式创建的项目：接口要求 `confirm: true`，删除前由界面明确告知项目文件和 Story 状态会一并移除；默认工作区受保护，删除后自动切换到剩余项目或回到无项目入口。
- 项目文档现在以编程项目方式呈现：文件面板显示一个可折叠的 `<project_id>/` 根目录，根目录下可以自由创建子文件夹、普通文档和章节；世界/人物/关系/故事线规则文件直接位于该根目录，不强制生成 `章节/` 子目录。
- 章节不再提供独立故事面板；文件面板的“新建章节”会继承当前文件夹创建 Markdown，并通过 `ChapterDocumentAdapter` 同步 Story 章节元数据与首个 revision；未选择文件夹时使用项目根目录，作者仍可自由创建和移动子文件夹。
- 四份规则 Markdown 是作者可读来源：GUI 可创建带格式说明的空白入口，作者也可以手动编辑；`GET /api/story/rules` 只解析显式格式区块，不从普通 prose 自动推断人物或关系，左侧面板显示读取状态与已识别条目。
- 规则状态不再把“文件存在”当成“内容已读取”：缺失显示尚未创建，格式错误显示需要检查，文件存在但没有可识别条目显示“文档已存在，尚无条目”，只有识别到实际条目才显示“已读取并识别”。四个规则面板共用同一状态契约。
- 左侧图标顺序已收口为文档与故事能力在上部；弹性空白后的底部控制组依次放置隐藏/显示侧边栏和设置，设置保持最后一个入口。世界、人物、关系、故事线、检索、图谱分别使用不同语义图标，并增加组间分隔。
- 基础图标也完成去重：大纲改为有序条目、分享改为外发动作；关系使用三点关系网、故事线使用剧情曲线、RAG 使用资料层，避免与反向链接/大纲/全文搜索混淆。
- 故事上下文入口已从编辑器标题栏移出，改为右上方可自由拖动的悬浮球；拖动不会误触打开面板，位置按浏览器本地保存并在窗口尺寸变化时限制在可视区域内，键盘仍可直接触发打开。
- 故事上下文里的结构化创建已与作者文档打通：人物/组织/阵营追加到 `人物.md`，世界/地点/术语/规则等追加到 `世界.md`，关系与事实追加到 `关系.md`，故事线追加到 `故事线.md`；后端统一写入、保留手写正文，并用稳定 marker 防止重试重复追加。
- 结构化创建成功后，前端同步刷新项目文件树和规则解析状态；规则 Markdown 仍是作者可见来源，数据库继续作为结构化索引，不再出现“界面显示已创建但对应 md 没有内容”的分裂状态。
- 规则 Markdown 的反向同步也已打通：显式提交项目根目录的 `世界.md`、`人物.md`、`关系.md`、`故事线.md` 后，后端按显式格式将实体、关系、事实和故事线幂等 upsert 到当前 `project_id` 的 Story SQLite；编辑器自动保存只落 Markdown 草稿，`Ctrl/Cmd+S`、编辑器失焦或切换文档才提交结构化同步，避免输入法和复制编辑的中间值污染正典。
- 规则 Markdown 的作者值已中文化：新建模板和结构化回写使用“人物、世界、朋友、有效、进行中”等中文值；解析器继续兼容 `character`、`world`、`friend`、`active`、`open` 等既有英文枚举，并在同步到 Story SQLite 时转换为内部标准值。已有作者文档不会在打开时被静默重写。
- 反向同步只解析四个项目根规则文件；普通 prose、嵌套同名文件和未知关系类型不会被猜测成正典。无法解析的端点、类型或状态会通过 `story_sync.status/errors/warnings` 显式返回，Markdown 文件本身仍保留作者刚刚保存的内容。
- 角色、世界和关系已补齐双向删除：GUI 删除要求确认并携带当前 revision/更新时间，后端按项目范围删除对应 Story 记录并移除 `人物.md`、`世界.md`、`关系.md` 中的来源区块；作者从规则 Markdown 删除明确条目后，显式保存会把对应结构化记录同步删除。删除角色或世界时，关联关系、事实和线程引用也会清理，避免留下悬挂图谱节点。
- 人物/故事线解析补上早期手写文件兼容：区块内带字段的未知 `##` 标题也会作为条目读取，已知兄弟区块仍是边界；模板示例改为单行注释，避免作者误把真实内容写进多行注释而只得到部分读取结果。非法类型（例如 `ç`）不会被猜测为人物，仍会在 `story_sync.errors` 中明确提示。
- 规则条目补上稳定来源身份：GUI marker 优先，复制 marker 使用副本序号，手写条目首次导入后使用文档位置兼容键并写入实体 metadata；因此同一条目从 `gu` 逐步编辑到 `顾源` 会更新一条记录，不会持续创建新人物。旧项目中的历史污染记录不会被静默删除，需由作者确认后清理。
- MCP 能力审计、旧能力保留矩阵和 Tauri 桌面端 ADR 已记录在 [`docs/audits/0.3.3-mcp-capability-audit.md`](../audits/0.3.3-mcp-capability-audit.md)、[`docs/audits/0.3.3-capability-retention-matrix.md`](../audits/0.3.3-capability-retention-matrix.md) 和 [`docs/architecture/adr-0.3.3-desktop-shell.md`](../architecture/adr-0.3.3-desktop-shell.md)。
- 完整实施规范见 [`2026-09-09-0.3.3-story-knowledge-layer-spec.md`](../superpowers/specs/2026-09-09-0.3.3-story-knowledge-layer-spec.md)。
- 侧边栏交互缓存回归已修复：页面与 Service Worker 的 `app.js` 地址统一升级为 `ui=18`，避免浏览器把新版 HTML 与旧版运行时配对，导致故事入口、图谱状态、新建章节、项目删除、规则状态、上下文悬浮球、结构化 Markdown 同步和故事设定删除方法被 Alpine 报为未定义。规则文档解析、项目根目录模型、项目删除、当前文件夹章节创建、空模板状态语义、上下文悬浮球、结构化创建后的文档刷新、Markdown 反向同步、规则草稿/正典同步边界、中文规则值显示和双向删除本次也纳入该缓存版本。

## 0.3.3 当前验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Story knowledge/UI/MCP focused | `python -m pytest -q tests/test_story_ui.py tests/test_story_knowledge.py tests/test_mcp_story_tools.py` | 通过；覆盖项目根目录、四份规则解析、中文规则值、双向删除、侧栏入口与 MCP，保留既有 httpx deprecation warnings |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend build | `npm --prefix frontend run build` | 通过 |
| Frontend browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **15 passed**，包含左侧图标位置、语义、六个故事入口切换、根目录/当前文件夹章节创建、无项目续接、项目删除、规则面板状态、手写规则保存后侧栏同步、上下文悬浮球拖动、故事上下文新建人物/世界同步 Markdown，以及人物/世界/关系左侧删除同步 Markdown 回归 |
| Compose config | `docker compose config --quiet` | 通过 |
| Locale/compile/diff | `python -m json.tool locales/zh-CN.json`; `python -m json.tool locales/en-US.json`; `git diff --check` | 通过 |
| Story entry scaffold/reverse sync | `test_story_entry_scaffold_is_idempotent_and_rejects_chapter_module`、`test_structured_story_records_are_appended_to_author_rule_documents`、`test_editing_all_story_rule_markdown_documents_reconciles_project_state`、`test_person_rule_parser_keeps_following_entries_after_a_level_two_person_heading`、`test_story_rule_autosave_can_defer_structured_sync_until_explicit_commit`、`test_editing_a_marked_entity_block_updates_the_original_instead_of_creating_transient_names`、`test_copying_a_marked_entity_block_gets_a_stable_copy_identity` | 通过；四个入口不覆盖正文，结构化记录会增量写入对应 Markdown，作者编辑四份规则文档会幂等回流 Story 状态，早期二级人物标题不会截断后续条目，自动保存不写入结构化状态，连续改名只更新原条目，复制条目与原条目保持独立 |
| Bidirectional deletion | `test_story_delete_is_bidirectional_for_entities_world_and_relationships`、`test_story_entity_delete_cascades_relationships_and_facts_in_markdown`、浏览器左侧删除回归 | 通过；GUI 删除会移除来源 Markdown 区块，Markdown 显式删除会清理结构化记录，实体删除会级联关系/事实并解除线程引用 |
| Sidebar placement and icon semantics | `test_035_sidebar_navigation_keeps_all_features_above_settings`; `test_036_story_navigation_icons_have_distinct_semantic_shapes` | 通过；仅设置位于 spacer 后，故事图标语义各不重复 |

### 项目文档与章节入口收口

- 新项目和旧项目认领都会幂等准备当前项目的文档根；文件面板将其显示为 `<project_id>/`，不再自动创建 `章节/` 文件夹。
- 文件面板“新建章节”不再调用普通笔记创建；它请求现有 `POST /api/story/chapters`，由 `ChapterDocumentAdapter` 一次建立当前文件夹下的 `<project_id>/<文件夹>/<标题>.md`（无文件夹上下文时回退到项目根，API 路径仍以项目根为相对根）、章节 metadata 和首个 revision，然后回到原生 Markdown 编辑器。
- `世界.md`、`人物.md`、`关系.md`、`故事线.md` 的 Markdown 模板和显式解析契约已接入；手动编辑并保存后，对应左侧面板自动刷新解析状态与条目摘要。
- 普通“新建文档”保持原有当前目录行为；已有 Markdown 仍可通过 Story 工作区的辅助绑定入口接入章节 metadata。

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Project structure focused | `python -m pytest -q tests/test_project_entry.py::test_new_story_project_provisions_a_visible_project_root` | 通过；新项目返回 `<project_id>/` 根目录，不生成强制 `章节/` |
| Project lifecycle focused | `python -m pytest -q tests/test_story_state.py::test_project_catalog_can_delete_named_project_without_touching_default tests/test_project_entry.py::test_story_project_delete_requires_confirmation_and_removes_project_documents` | 通过；删除要求显式确认，清理指定项目文件和 Story 状态，并保留默认工作区与其他项目 |
| Rule document parsing/reverse sync focused | `python -m pytest -q tests/test_project_entry.py::test_story_rule_markdown_is_readable_after_gui_scaffold_or_manual_edit tests/test_project_entry.py::test_editing_all_story_rule_markdown_documents_reconciles_project_state tests/test_project_entry.py::test_person_rule_parser_keeps_following_entries_after_a_level_two_person_heading` | 通过；GUI 模板与作者手写四份规则 Markdown 都可被读取，并会按项目幂等回流实体、关系、事实和故事线；早期二级人物标题不会截断后续条目 |
| Unified chapter browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --grep "新建章节"` | 通过；验证项目根目录与当前文件夹下 Markdown 均与 Story 章节记录同步 |

第一版纵切的全量验证已完成；`python -m pytest -q` 当前为 **91 passed**，真实浏览器 **15 passed**。浏览器已确认六个故事入口均在左侧上部、设置独占底部锚点，项目概览不会再冒充故事设定，项目上下文已有项目时可正常进入对应面板，章节创建会同时落到文件层和 Story 层，项目删除会清理指定项目且保留其他项目，手写规则文档显式提交后能回流到侧栏和结构化 Story 状态，自动保存不会把中间输入写入正典，规则 Markdown 新模板和结构化回写默认使用中文枚举值，角色/世界/关系 GUI 删除会同步移除 Markdown 来源区块。标签恢复/事务语义、统一边 schema、RAG 生命周期、ContextBuilder 场景语义和 MCP 全量隔离属于后续版本出口，不以本表的接通测试提前宣称完成。

## 0.3.3–0.4.0 版本重划分

- 0.3.3：标签可靠性、统一图谱基础投影、双向链接、边 `schema_version`/`metadata`、请求级 RAG 节点和图谱基础观测。
- 0.3.4：ContextBuilder 四场景模板与优先级、`builder_version`/指纹回归、MCP schema/隔离审计、RAG 去重/短 TTL/失效/回源。
- 0.4.0：Tauri shell、FastAPI sidecar、host adapter 本地文件抽象和桌面发布链路。
- 详细版本出口见 [`2026-09-09-0.3.3-story-knowledge-layer-plan.md`](../superpowers/plans/2026-09-09-0.3.3-story-knowledge-layer-plan.md)。

## 0.3.2 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Branding focused | `python -m pytest -q tests/test_021_branding.py tests/test_032_branding.py tests/test_delivery.py tests/test_story_ui.py` | **13 passed** |
| Python full | `python -m pytest -q` | **60 passed**, 19 个既有 httpx deprecation warnings |
| Frontend install | `npm ci --prefix frontend` | 通过，0 vulnerabilities |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend build | `npm --prefix frontend run build` | 通过，dist 包含 5 个 PNG 与 4 个 SVG 品牌资源 |
| Browser | `npm --prefix frontend run test:browser` | **4 passed**，真实 FastAPI、单 worker |
| Runtime brand smoke | Playwright against `127.0.0.1:8765` and auth-enabled login fixture | 通过：首页/登录标题、Logo alt、深色反色字标、manifest、MIME 和 0.3.2/ui=6 |
| Compose config | `docker compose config --quiet` | 通过 |
| Diff check | `git diff --check` | 通过 |

## 1–7 收口验证（0.3.2 基座）

- 旧默认故事项目增加 `is_implicit` 标记：保留原有 SQLite/故事数据，但不再把 `Untitled Story` 当作作者创建的项目；有故事数据时只在项目入口提供“认领并打开”，认领后才进入正式项目目录与列表。
- `/api/locales` 对 `settings`/`story` 的英文基线缺口提供 `storyide_ready`/`storyide_fallback` 元数据；中文与英文完整，其他未完成语言在选择器中明确显示 Story 功能使用英文，并由现有 `t()` 逐项回退。
- 文件侧栏新建配置与故事上下文共用同一入口：新建章节、新建项目、新建绘图归入故事入口，文档/文件夹/模板继续兼容；无项目时创建后自动继续原动作。
- 设置页的 AI API/RAG 配置保持全局作用域，故事工作区的检索和正典操作保持 `project_id` 隔离；模型状态、Provider、RAG 模式/范围/状态均通过本地化标签显示，不再直接暴露枚举值。
- 主中文/英文产品文案、MCP 工具说明和包元数据改为 StoryIDE 写作工作区/项目文档语义；保留旧 API 名称与迁移别名，不新增旧品牌输出。

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| 收口 RED → GREEN | `python -m pytest -q tests/test_032_branding.py tests/test_story_api.py` | RED 复现 4 项后修复；GREEN **19 passed** |
| Python full | `python -m pytest -q` | **66 passed**，21 个既有 httpx deprecation warnings |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend build | `npm --prefix frontend run build` | 通过 |
| Browser | `npm --prefix frontend run test:browser` | **4 passed**，真实 FastAPI、显式项目夹具 |
| Compose config | `docker compose config --quiet` | 通过 |
| Diff check | `git diff --check` | 通过 |
| Rust format | `cargo fmt --check` from `frontend/src-tauri` | 未执行：当前基座不存在 `frontend/src-tauri`，工具返回 `No such file or directory` |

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

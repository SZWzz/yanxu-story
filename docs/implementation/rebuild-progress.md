# StoryIDE 重建实施进度

- 执行分支：`rebuild/0.2.1`
- 基线：本地当前笔记工作区；远端 `origin/0.3.0` 仅作为能力盘点
- 目标：在同一 `backend.main:app`、同一项目目录/SQLite 和同一 `/` 工作区内完成 `0.2.2 → 0.3.0`
- 当前版本：`0.3.2`（项目基座、设置页、全局 AI/RAG 配置与 StoryIDE 品牌系统完成）
- 当前基座：`backend.main:app`、`.storyide/story.sqlite3`、`frontend/index.html` + `app.js`

> 状态更新（2026-09-10）：M5/M6 已完成本轮承诺的 Web 核心闭环；M7 及之后的 Tauri、协作、多 Agent、云端能力继续冻结。真实 Provider、Docker daemon 和 Tauri 原生发布仍按环境证据单独记录，不将未验证平台能力伪装成已交付。

## 2026-09-13 混合 RAG 与 Agent 检索收口

- `backend/story_rag.py` 已从词法占位实现扩展为项目级混合检索：CJK/ASCII 词法、惰性 chunk/vector 索引、内置本地向量基线、统一知识图谱邻域和 wikilink/Markdown link 反向链接证据共同参与候选融合。
- 图谱和反向链接是检索维度，不是第二份正典：图谱读取 `build_unified_graph(view="unified")` 的当前节点/边，反向链接由规范文档链接派生，返回 `channels`、`graph_evidence` 和可追溯分数。
- Agent 的 `ContextBundle`、`context_snapshot`、`ask_agent` 与 `search_project` 已使用同一 RAG 入口，并透传索引、图谱、反向链接及 reranker 状态；所有写入仍需作者确认。
- 重排序支持标准库本地可解释基线和 OpenAI 兼容 `/rerank` 云端适配。远端未配置、超时、无效响应会明确返回 `unavailable/fallback`，不会伪造成功；密钥不写入项目数据库。
- 设置页新增混合模式/权重和重排序配置，Embedding 仍支持内置本地或 OpenAI 兼容接口。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Python full | `python -m pytest -q` | **133 passed**；仅保留既有 httpx deprecation warnings |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 通过；单测 **3 passed** |
| Diff/locale | `git diff --check`; JSON parse `locales/zh-CN.json`, `locales/en-US.json` | 通过 |

## 2026-09-10 最终实施收口

- M5 AI 叙事导演已落地：`card_sets`、`story_cards`、`narrative_runs`、`draft_candidates` 和 `setting_candidates` 提供项目隔离、确定性 seed、AI 人物/世界/关系候选、锁定/替换/选择、方向→大纲→草稿→审阅的前序结果传递、revision stale、durable job 绑定和作者应用闸门；应用草稿会通过 `ChapterDocumentAdapter` 生成新的章节 revision，设定候选确认后生成 Story Commit。
- M6 小说交付已落地：`delivery_artifacts` 支持 Markdown/HTML，交付前检查章节完成状态、正文可读性、待处理 proposal、阻断 finding 和 stale result；产物写入项目受控 `.storyide/deliveries/<project_id>/`，并带章节顺序、revision 和 manifest。
- Story Commit/restore 与 ZIP backup 已覆盖新增叙事表；删除项目会清理新增状态。新导演 API 返回稳定 `detail.code/message`，stale 状态使用 409，旧 `/api/story/jobs/*` 保持兼容。
- 当前工作区新增一级“AI 导演”和“小说交付”入口；AI 结果仍显示为候选，作者必须明确应用；移动端上下文 drawer 改为全屏 scrim，编辑器、主工具栏图标按钮补充可访问名称。

### 最终收口验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Narrative director focused | `python -m pytest -q tests/test_narrative_director.py tests/test_story_api.py` | **22 passed**；设定候选、卡片、步骤链路、stale、项目隔离、草稿新 revision、invalid output、commit restore、交付预检/下载和稳定错误码通过 |
| Python full | `python -m pytest -q` | **103 passed**；仅保留既有 httpx deprecation warnings |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 通过；单测 **3 passed** |
| Frontend browser | `npm --prefix frontend run test:browser` | **18 passed**；新增 AI 设定离线边界、AI 导演卡片选择和小说交付下载/历史回归 |
| Config/diff | `docker compose config --quiet`; `git diff --check` | 通过 |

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

## 0.4.1 Agent-first 全面收口：完成

- 已按全面审计结论写入权威 Spec 与实施计划：[`2026-09-10-storyide-agent-first-hardening-spec.md`](../superpowers/specs/2026-09-10-storyide-agent-first-hardening-spec.md) 与 [`2026-09-10-storyide-agent-first-hardening-plan.md`](../superpowers/plans/2026-09-10-storyide-agent-first-hardening-plan.md)。
- Agent 会话现在把同一项目内最近最多 12 条消息和上一工具结果带入 `ask_agent`，工具清单补齐选卡、锁卡、替换卡、任务状态、草稿应用和草稿转章节；所有写入工具保持 `author_confirmation_required` 协议。
- Agent 结果不再只显示计数：检索结果支持来源片段和打开文档，交付预检显示阻断项，任务显示 queued/running/succeeded/failed/stale/canceled，抽卡结果直接支持选择/锁定/替换/下一步生成，草稿转章节和应用草稿均在 Agent 内展示明确确认动作。
- 会话顶部增加切换、新建和归档；归档只影响当前项目的 active 列表，API 仍按 `project_id` 校验，跨项目更新返回 404。
- 旧 Director 表单已从 Task Dock 隐藏；编辑器抽卡、AI 导演和历史入口统一转到全局 Agent，Task Dock 保留摘要和状态。Agent 抽屉补齐 dialog/ARIA、键盘 Escape、打开聚焦和关闭焦点恢复，文档标题补齐可读标签，增加 `<main>` landmark。
- 默认浅色主题 accent 改为满足普通文本 AA 的深蓝，错误/成功/警告色同步加深；关键按钮补齐可见 focus ring 和触控尺寸，二维码在 URL 生成前不挂载空 `src`。
- MathJax 与 vis-network 改为按需加载，插件状态请求增加 in-flight 缓存，前端资源缓存版本更新为 `ui=20`。

### 0.4.1 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Agent hardening RED → GREEN | `python -m pytest -q tests/test_agent.py` | **6 passed**，含历史上下文、工具闭环、草稿确认和会话归档；新增归档测试先以 405 RED，再实现后 GREEN |
| Python full | `python -m pytest -q` | **113 passed**，50 个既有 httpx deprecation warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；单测 **3 passed** |
| Story UI focused | `python -m pytest -q tests/test_agent.py tests/test_story_ui.py` | **20 passed** |
| Browser clean data | `npm --prefix frontend run test:browser` | **20 passed**，含 Agent 焦点/主题可读性门禁 |
| Browser live user instance | `STORYIDE_BROWSER_URL=http://127.0.0.1:4174 npm --prefix frontend run test:browser -- --grep "Agent|编辑器直接抽取本章卡片"` | **3 passed** |
| Compose | `docker compose config --quiet` | 通过 |
| Locale/diff | `python -m json.tool locales/zh-CN.json`; `python -m json.tool locales/en-US.json`; `git diff --check` | 通过 |

### 环境边界

- `cargo fmt --check` 仍未执行：当前仓库没有 `frontend/src-tauri`，命令返回 `zsh:cd:1: no such file or directory: frontend/src-tauri`。
- 未调用真实外部 Provider；Agent 继续保留 provider unavailable、失败、stale、canceled 和未知状态，真实模型与密钥需在部署环境验证。

## 已知限制与下一入口

- 0.3.0 不做三方语义合并、多 Agent、云同步、第二后端或自动接受 proposal。
- 结构化 Story commit restore 不伪造 Markdown 正文；完整正文与状态恢复由 ZIP backup 链提供，章节正文修改仍通过新 revision 保留历史。
- 下一步若继续产品化，应在拥有 Tauri 工程和运行中的 Docker daemon 后分别补平台证据，再扩展可选向量/Reranker 与真实 Provider 端到端测试。

## 0.3.4 编辑器中心化故事工作区：完成 Web UI 垂直切片

- 当前章节成为编辑器内的唯一故事工作锚点；绑定章节时，编辑器标题区直接显示章节状态、卡片状态、上下文入口和“抽取卡片”动作。
- 抽卡动作会先识别编辑器脏状态，必要时先保存 Markdown 和章节 revision；保存失败时不会启动生成，也不会伪造卡片成功。
- 原全屏 AI 导演视图已移入现有 Story Task Dock；卡片集、选择/锁定/替换、方向、大纲、草稿候选和作者应用都在正文下方连续完成，保留同一套 narrative run 与作者确认边界。
- Task Dock 增加摘要/导演模式，收起后保留当前章节和下一步状态；打开导演时不离开当前正文，不新增第二编辑器或第二 SPA。
- 右侧上下文栏增加当前章节上下文摘要，并按章节语义引用显示关联人物、世界和关系；项目管理保持兼容可访问，全局设定与工作流工具降为可展开的辅助区，避免默认与章节写作竞争。
- 项目概览改为故事地图入口，增加“继续写作”深链，能回到当前章节或直接打开本章导演；交付仍保持独立最终预检流程。
- 文档切换时按 `note_path` 重新绑定章节并清理旧卡组、运行和候选，避免普通笔记沿用上一章的 AI 状态。

### 0.3.4 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| UI RED → GREEN | `python -m pytest -q tests/test_story_ui.py::test_037_editor_is_the_anchor_for_chapter_cards_and_director_dock` | 先失败于缺少编辑器抽卡入口，实施后通过 |
| Story UI focused | `python -m pytest -q tests/test_story_ui.py` | **10 passed** |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend build | `npm --prefix frontend run build` | 通过 |
| Locale/compile/diff | `python -m json.tool locales/zh-CN.json`; `python -m json.tool locales/en-US.json`; `git diff --check` | 通过 |
| Browser | `npm --prefix frontend run test:browser` | **18 passed**，包含编辑器直接抽卡、Story Dock 选择、当前章节上下文和故事地图继续写作流程 |

### 环境边界

- 曾有一次浏览器回归因重复运行遗留的 `.playwright-data` 测试项目导致删除项目断言污染；该目录已移动到 `/tmp/StoryIDE-playwright-data-recovery-20260910-01` 至 `/tmp/StoryIDE-playwright-data-recovery-20260910-05` 备份，并在干净目录下重新验证通过。
- `RTK.md`：`AGENTS.md` 引用的仓库根目录文件当前不存在，本阶段未自行补造该说明文件。

## 0.3.5 编辑器内故事上下文融合：完成

- 评审结论为分层融合：本章上下文进入编辑器，全局设定、项目管理、工作流和交付继续留在故事地图/全局 fallback，不把完整管理表单复制到正文区域。
- 章节动作条的“本章上下文”现在打开编辑器内联抽屉，显示章节状态、revision、卡片集、待审阅草稿、语义引用/诊断、关联人物/世界和本章关系，并可直接打开导演或故事地图。
- 当前章节打开时隐藏拖动悬浮球、全局上下文 rail 和 backdrop，避免同一章节出现两套入口；首页、普通文档和项目管理流程继续保留全局 fallback。
- 新增 `storyEditorContextOpen` 与 `storyEditorHasChapter()`，与已有 `storyContextOpen` 解耦；章节/项目切换、故事地图、导演、交付和工具入口会关闭编辑器局部上下文，保持状态边界清晰。
- 桌面和移动端均使用普通文档流内联区域，不遮挡正文、不使用模态框；移动端回归覆盖 390px 视口无横向溢出，保留键盘 Escape、ARIA 展开状态和 reduced-motion 策略。
- 方案与验收标准见 [`2026-09-10-story-editor-context-integration-spec.md`](../superpowers/specs/2026-09-10-story-editor-context-integration-spec.md)，实施步骤见 [`2026-09-10-story-editor-context-integration-plan.md`](../superpowers/plans/2026-09-10-story-editor-context-integration-plan.md)。

### 0.3.5 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| UI RED → GREEN | `python -m pytest -q tests/test_story_ui.py::test_038_story_context_is_inline_to_the_chapter_editor_with_global_fallback` | 先失败于缺少内联抽屉，实施后通过 |
| Story UI focused | `python -m pytest -q tests/test_story_ui.py` | **11 passed** |
| Python full | `python -m pytest -q` | **104 passed**；44 个既有 httpx deprecation warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；单测 **3 passed** |
| Browser focused | `npm --prefix frontend run test:browser -- --grep "章节编辑器内联故事上下文"` | **1 passed**；含移动端无横向溢出断言 |
| Browser full | `npm --prefix frontend run test:browser` | **18 passed**，干净 Playwright 数据 |
| Locale/diff | `python -m json.tool locales/zh-CN.json`; `python -m json.tool locales/en-US.json`; `git diff --check` | 通过 |

## 0.4.0 Agent-first 核心纵切：完成

- 已将 Agent 定义为唯一 AI 产品入口：右侧中部固定入口在编辑器、人物页和项目概览复用同一会话模型；编辑器按钮只负责预填意图，不再创建第二套 AI 对话。
- 新增项目隔离的 `agent_sessions`、`agent_messages`、`agent_tool_calls` 存储与 API；会话、消息、上下文快照和工具结果均携带 `project_id`，删除项目时一并清理。
- 已接入 `get_current_context`、`search_project`、`draw_cards`、`check_delivery`，并把方向/大纲/草稿/连续性检查接到既有 durable narrative job；Provider 不可用、任务失败和未知状态保持显式，不伪造成功。
- 抽卡结果直接进入 Agent 消息流，保留卡片选择、下一步生成方向和现有 Story Dock 的作者确认边界；卡片与生成结果继续受章节 revision/stale 规则保护。
- 旧故事上下文悬浮球已关闭重复展示，改由 Agent 的“查看故事上下文”进入兼容 rail；编辑器保留紧凑的本章上下文和草稿转章节入口，普通文档可由作者确认转为章节并创建首个 revision。
- 权威方案见 [`2026-09-10-storyide-agent-first-spec.md`](../superpowers/specs/2026-09-10-storyide-agent-first-spec.md)，实施步骤见 [`2026-09-10-storyide-agent-first-plan.md`](../superpowers/plans/2026-09-10-storyide-agent-first-plan.md)。

### 0.4.0 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Agent RED → GREEN | `python -m pytest -q tests/test_agent.py` | 新增会话隔离、上下文/交付、抽卡/生成/草稿转章节回归，**3 passed** |
| Story UI focused | `python -m pytest -q tests/test_agent.py tests/test_story_ui.py` | **16 passed** |
| Python full | `python -m pytest -q` | **109 passed**；47 个既有 httpx deprecation warnings |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend build | `npm --prefix frontend run build` | 通过 |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **19 passed**，包含 Agent 抽卡、编辑器上下文、移动端无横向溢出 |
| Compose config | `docker compose config --quiet` | 通过 |
| Locale/diff | `python -m json.tool locales/zh-CN.json`; `python -m json.tool locales/en-US.json`; `git diff --check` | 通过 |

### 环境边界

- 当前用户浏览器已有的 `127.0.0.1:4174` 进程保持未重启；新代码已在独立 `127.0.0.1:8765` 实例完成浏览器验证。若 4174 仍使用未 reload 的旧进程，需要重启该进程后才能调用新增 Agent 后端路由。
- 本轮未调用真实外部 Provider；需要模型的 Agent 工具继续遵守显式 Provider 状态和作者确认边界。

## 0.4.2 Agent 核心收口与全面审计：完成

- 已将“开始本章创作”收口为 Agent 的可审阅工作流：`plan_workflow` 会复用或生成卡片集，并返回阶段、下一步动作、工具轨迹、章节和 workflow id；卡片选择后继续进入方向、大纲、草稿、连续性检查，所有写入仍需作者确认。
- Agent 任务结果不再只显示排队文案：方向、大纲、草稿和连续性检查会在消息流中展示输出、候选正文和审阅发现；任务明确显示 queued/running/succeeded/failed/canceled/stale/unknown，并提供取消和带幂等键重试。
- 上下文来源统一采用 `path` / `source_id` 定位协议。Agent 检索结果和当前上下文来源可以直接回到 Markdown 正文、章节或设定实体，不再依赖失效的 `note_path` 字段。
- 删除 Task Dock 中隐藏的旧 Director 表单和 Director 切换入口；概览、编辑器和 Task Dock 均回到唯一的全局 Agent 表面，编辑器仍保留抽卡和本章上下文的快捷入口。
- Agent 对话框补齐焦点循环、背景 inert 隔离、关闭后的焦点恢复和动态消息标识，移除 x-for 中重复 DOM id；关键 Agent、Task Dock、编辑器动作统一到 44px 最小触控高度。
- 修正所有主题的 accent/status 文本对比度，并引入 `on-accent`，保证强调色按钮在浅色、深色和高对比主题中可读；实体选择器增加共享 in-flight 请求去重，减少初始化重复请求。
- 前端资源查询串升级为 `ui=21`，让已安装 PWA/service worker 在本轮 UI 收口后主动拉取新 Agent 代码。
- Spec 与计划：[`2026-09-10-storyide-agent-core-closure-spec.md`](../superpowers/specs/2026-09-10-storyide-agent-core-closure-spec.md)、[`2026-09-10-storyide-agent-core-closure-plan.md`](../superpowers/plans/2026-09-10-storyide-agent-core-closure-plan.md)。

### 0.4.2 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Agent workflow RED → GREEN | `python -m pytest -q tests/test_agent.py tests/test_story_ui.py` | **23 passed**；新增工作流、取消/重试、唯一 Agent 表面、结果展示和来源定位契约 |
| Python full | `python -m pytest -q` | **116 passed**，52 个既有 httpx deprecation warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；单测 **3 passed** |
| Browser clean data | `npm --prefix frontend run test:browser` | **20 passed**，含 Agent 来源回正文、焦点循环、背景 inert 和重复 id 门禁 |
| Browser live user instance | `STORYIDE_BROWSER_URL=http://127.0.0.1:4174 npm --prefix frontend run test:browser -- --grep "StoryIDE brand assets|Agent 抽屉具备焦点恢复|编辑器直接抽取本章卡片"` | **3 passed**；4174 已重启并运行当前代码 |
| Theme contrast | 全部 `themes/*.css` 的 accent/status 对 primary/secondary background 与 `on-accent` 计算 | 全部达到 **4.5:1** |
| Compose/locale/diff | `docker compose config --quiet`; 两个 locale `json.tool`; `git diff --check` | 全部通过 |

### 环境边界

- `cargo fmt --check` 仍未执行：仓库当前没有 `frontend/src-tauri`，命令会返回 `no such file or directory`；本次收口范围为现有 Web runtime。
- 未调用真实外部 Provider；真实模型结果仍需在配置 Provider 的环境中验证，离线/超时/无效输出不会被伪造成成功。

## 0.4.3 Agent 工作流内部状态清理：完成

- 针对全面验收发现的残留问题，先新增前端回归断言，确保旧 `storyDirector` 状态和死方法不再回到运行时代码。
- 将设置候选、章节卡片摘要、Agent 任务和交付状态统一命名为 `storyWorkflow`，编辑器抽卡入口改为直接调用全局 Agent 的抽卡工具。
- 删除旧 Director 的卡片集 CRUD、叙事步骤、草稿应用/拒绝和旧加载流程；避免隐藏的第二条 AI 工作流重新出现。
- 编辑器入口仍保留作者可见的“抽取本章卡片”快捷动作，但动作只打开全局 Agent 并发送 `draw_cards` 意图，结果回到统一消息流。

### 0.4.3 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| UI RED → GREEN | `python -m pytest -q tests/test_story_ui.py::test_043_legacy_director_state_and_dead_methods_are_removed` | 先验证失败（仍存在旧状态），清理后通过 |
| Agent/UI focused | `python -m pytest -q tests/test_story_ui.py tests/test_agent.py` | **24 passed** |
| Python full | `python -m pytest -q` | **117 passed**，52 个既有 httpx deprecation warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；单测 **3 passed** |
| Browser clean data | `npm --prefix frontend run test:browser` | **20 passed** |
| Browser live user instance | `STORYIDE_BROWSER_URL=http://127.0.0.1:4174 npm --prefix frontend run test:browser -- --grep "Agent 抽屉具备焦点恢复|编辑器直接抽取本章卡片|小说交付在预检通过后生成可下载的有序文件"` | **3 passed** |
| Compose/locale/diff | `docker compose config --quiet`; 两个 locale `json.tool`; `git diff --check` | 全部通过 |

### 环境边界

- `cargo fmt --check` 仍无法执行：`frontend/src-tauri` 在当前仓库不存在（`zsh:cd:1: no such file or directory: frontend/src-tauri`）；本次验收涉及的 Web runtime 已完成对应门禁。
- 4174 当前实例健康检查返回 `{"status":"healthy","app":"StoryIDE","version":"0.3.2"}`。

## 0.4.4 内置离线 Embedding provider：完成

- 将 Embedding 设置页的“离线（不调用在线服务）”改为真正可用的“内置本地模型（无需下载）”，默认模型为 `storyide-local-hash-384`，固定输出 384 维归一化向量。
- 新增零依赖的确定性特征哈希向量运行时；它不是预训练语义模型，因此 UI 和 provider 名称明确保留 lightweight/local/hash 边界，避免把词法回退或伪造的模型成功状态展示成云端语义能力。
- 保留 OpenAI-compatible provider；选择内置本地模型时，接口地址、超时和 API Key 控件禁用，切换远程 provider 后恢复编辑。旧数据库中的 `offline` provider 会兼容映射到内置本地模型。
- 设置接口返回 `runtime`、`dimensions`、`status=ready` 等可审阅状态，并继续保证 API Key 只驻留进程内、不写入数据库。
- 增加后端向量确定性/归一化回归、设置页内置模型选项回归；资源查询串推进至 `ui=29`，确保运行中的 Service Worker 拉取新前端。

### 0.4.4 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Embedding RED → GREEN | `python -m pytest -q tests/test_ai_api.py::test_global_embedding_settings_are_available_and_keep_api_keys_redacted`; `npm --prefix frontend run test:browser -- --grep "设置页按工作区、设备偏好和后端状态分组呈现"` | 先分别验证默认 provider/选项缺失，实施后 **1 passed / 1 passed** |
| Python full | `python -m pytest -q` | **120 passed**；53 个既有 httpx deprecation warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；单测 **3 passed** |
| Browser full | `npm --prefix frontend run test:browser` | **38 passed** |
| Locale/diff | `python -m json.tool locales/zh-CN.json`; `python -m json.tool locales/en-US.json`; `git diff --check` | 全部通过 |

### 环境边界

- 项目当前没有随仓库分发的 `sentence-transformers`、`transformers`、ONNX 模型文件或 Qwen/BGE 预训练权重；本轮没有联网下载大模型，也没有把未安装的模型标成已就绪。
- 8765 本地实例已重启并展示新的内置模型设置；真实云端 provider 仍未调用。

## 0.4.5 设置页工作区化与状态收口：完成

- 将设置页从左侧窄栏提升为主工作区页面：保留左侧图标导航，隐藏编辑主区与调整柄，避免表单被压缩成侧边抽屉。
- 增加设置页标题、全局配置说明、分区锚点导航和统一的“设置已同步 / 有未保存更改”状态；模型、Embedding、RAG 草稿变化会统一反馈。
- 将工作区、模型连接、检索配置、编辑体验、创建行为和系统状态组织为响应式网格；模型与检索、Embedding 与设备偏好在宽屏并排，窄屏自动单列。
- 删除 AI、RAG、Embedding 卡片内重复的全局范围说明；保留单一全局边界提示，Agent 入口继续保持全局可见。
- 资源查询串推进至 `ui=30`，避免 Service Worker 继续复用旧 UI。

### 0.4.5 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Settings RED → GREEN | `tests/test_story_ui.py` 设置页静态断言；新增布局/状态/导航标记后通过 | **2 passed** |
| Frontend typecheck/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | 全部通过 |
| Settings live interaction | 设置页专项浏览器回归；手动验证草稿改动显示“有未保存更改”、恢复后显示“设置已同步”、分区导航滚动和 Agent 全局入口 | 通过 |
| Browser focused | `npm --prefix frontend run test:browser -- --grep "设置页按工作区、设备偏好和后端状态分组呈现"` | **1 passed** |
| Python/frontend full | `python -m pytest -q`; `npm --prefix frontend test`; `npm --prefix frontend run test:browser` | **120 passed / 3 passed / 38 passed** |
| Locale/diff | 两个 locale `json.tool`; `git diff --check` | 全部通过 |

## 0.4.6 故事概览连续工作区收口：完成

- 故事概览页沿用设置页的页头、内容宽度、分区导航、摘要状态和响应式间距，不再使用割裂的全屏工作区视觉。
- 故事概览只替换中间内容区，左侧文件树、故事导航、调整柄和 Agent 全局入口保持可见，编辑器与项目地图之间可以连续切换。
- 增加章节正文、AI 设定候选、设定、关系和确定性检查的页内导航；锚点滚动兼容 reduced-motion，并修正“确定性检查”锚点目标。
- 保留原有章节绑定、设定候选、关系、检查点和交付工具行为，没有改变作者确认边界。

### 0.4.6 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| UI RED → GREEN | `test_story_project_entry_and_workflow_tools_have_current_workspace_surfaces`; 故事概览专项浏览器回归 | 先验证缺少连续工作区标记失败，实施后静态测试 **1 passed**、专项浏览器 **1 passed** |
| Full Python/frontend | `python -m pytest -q`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build`; `npm --prefix frontend test` | **120 passed / 通过 / 通过 / 3 passed** |
| Browser full | `npm --prefix frontend run test:browser` | **38 passed** |
| Live 8765 | 浏览器确认项目概览显示左侧文件树，故事工作区使用中心区布局 | 通过 |
| Diff | `git diff --check` | 通过 |

## 0.4.7 故事/设置工作区互斥收口：完成

- 修正从故事概览进入设置、再返回故事概览时的状态残留：`activePanel=settings` 与 `storyWorkspaceOpen=true` 不再同时存在。
- 进入故事概览时恢复文件面板作为左侧资源导航；进入设置或其他侧栏面板时关闭故事工作区及其上下文/任务坞，避免两个主工作区并排渲染。
- 新增浏览器回归覆盖“设置 → 故事概览 → 设置页隐藏、文件侧栏保留”的完整切换路径。
- 资源查询串推进至 `ui=31`，让已有 Service Worker 失效并重新拉取互斥状态逻辑。

### 0.4.7 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| UI RED → GREEN | 故事概览互斥切换浏览器回归 | 先复现设置页仍可见，修正后 **1 passed** |
| Browser full | `npm --prefix frontend run test:browser` | **38 passed** |
| Diff | `git diff --check` | 通过 |

## 0.4.8 故事主画布扩展收口：完成

- 故事页改为与设置页一致的工作区级布局：保留最左侧图标轨道，折叠原文件面板和调整柄，故事主画布扩展到右侧全部核心区域。
- 故事上下文栏不再默认占用右侧空间；“切换上下文栏”仍可按需打开，Agent 入口继续保持全局可见。
- 项目列表刷新增加请求序列保护，删除后立即移除旧项目选项，避免异步响应把已删除项目重新写回上下文栏。
- 增加布局回归，覆盖文件面板、上下文栏隐藏以及“设置 → 故事概览”切换后的全宽画布状态。
- 资源查询串推进至 `ui=32`，确保 Service Worker 拉取新的故事工作区脚本。

### 0.4.8 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| UI RED → GREEN | 故事主画布布局浏览器回归 | 先复现三栏布局，修正后 **1 passed** |
| Live 8765 | 新实例确认图标轨道 + 全宽故事主画布，文件面板和上下文栏默认收起 | 通过 |
| Python/frontend full | `python -m pytest -q`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build`; `npm --prefix frontend test` | **120 passed / 通过 / 通过 / 3 passed** |
| Browser full | `npm --prefix frontend run test:browser` | **38 passed**；项目删除用例改用唯一名称，避免持久化测试数据同名误判 |
| Diff | `git diff --check` | 通过 |

## 0.4.9 反向链接融合统一知识图谱：完成

- 将反向链接入口收口到统一图谱工作区：导航入口打开图谱，不再维护独立的重复关系页面。
- 在图谱响应中增加 `dimensions.backlinks` 关系维度；它是 Wikilink/Markdown link 的入链投影，保留 canonical `edges` 不变，避免把同一条引用持久化两次。
- 图谱支持“关系网络 / 反向链接”两个视图；反向链接视图以当前文档为根，右侧检查器展示入链来源、引用类型和上下文，并可回到来源文档。
- 修正 vis-network 初始化容器边界：画布单独挂载到 `#graph-canvas`，重绘不会再删除图谱模式工具栏或反向链接检查器。
- 资源查询串推进至 `ui=36`，确保 Service Worker 拉取新的图谱工作区脚本。

### 0.4.9 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| API RED → GREEN | `python -m pytest -q tests/test_story_knowledge.py::test_unified_graph_connects_tags_documents_story_objects_and_backlinks` | 先验证缺少 `dimensions.backlinks` 失败，实施后 **1 passed** |
| Browser RED → GREEN | `npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g "反向链接入口与统一图谱共享关系工作区"` | 先复现入口打开旧面板及图谱重绘清空外层 UI，修正后 **1 passed** |
| Browser full | `npm --prefix frontend run test:browser` | **39 passed**；并确认统一图谱打开时旧反向链接窄栏不再重复显示 |
| Live 8765 | 刷新当前章节，点击“知识图谱与反向链接”入口 | 通过；`ui=35`、画布/工具栏/检查器均正常，左侧保留文件资源导航 |
| 环境边界 | 未调用真实外部模型；反向链接复用本地笔记索引与现有 backlinks API | 符合本地优先边界 |

## 0.4.10 统一图谱工作区视觉收口：完成

- 为图谱画布预留底部来源列表空间，网络视图不再与来源卡片重叠；窄屏时恢复全高画布并隐藏非核心来源列表。
- 节点标签统一显示“名称 + 类型”，初次稳定后按视图自动适配全图；反向链接视图只对当前文档做轻量聚焦，关系网络保持完整概览。
- 资源查询串推进至 `ui=36`，确保当前浏览器和 Service Worker 获取本次图谱视觉修复。

### 0.4.10 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Python 全量 | `python -m pytest -q` | **120 passed**，53 warnings |
| Frontend 静态与单测 | `npm --prefix frontend run typecheck && npm --prefix frontend run build && npm --prefix frontend test` | 全部通过；Node 单测 **3 passed** |
| Browser 全量 | `npm --prefix frontend run test:browser` | **39 passed** |
| Live 8765 | 当前章节打开统一图谱，分别检查关系网络与反向链接视图 | 通过；`ui=36`，画布、来源列表、右侧检查器无重叠，节点标签带类型 |
| Diff hygiene | `git diff --check` | 通过 |

## 0.4.11 图谱检查器分栏收口：完成

- 反向链接视图的顶部工具栏改为只占用主画布区域，不再横跨右侧检查器。
- 搜索条件在窄主画布中改为两行布局，右侧检查器继续独立承载当前文档的入链信息。
- 资源查询串推进至 `ui=37`，避免旧样式缓存继续覆盖分栏修复。

### 0.4.11 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | `npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g "反向链接入口与统一图谱共享关系工作区"` | 先验证工具栏越过检查器失败，修正后通过 |
| Live 8765 | 当前章节反向链接视图 | 通过；工具栏右边界停在检查器之前，右栏不再被顶部 UI 压住 |

## 0.4.12 图谱工具栏与画布纵向关系收口：完成

- 关闭按钮固定在工具栏右上角，主画布在反向链接视图中从工具栏下方开始，避免按钮换行和画布内容被顶栏遮挡。
- 资源查询串推进至 `ui=38`，确保最终样式在本地开发服务中立即生效。

### 0.4.12 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | 统一图谱工作区几何边界断言 | 先验证工具栏越过检查器失败，修正后 **1 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=dot` | **39 passed** |
| Live 8765 | 当前章节反向链接视图 | 通过；关闭按钮固定，画布从工具栏下方开始，右栏独立显示 |

## 0.4.13 反向链接检查器尺寸收口：完成

- 右侧检查器从整屏高度改为紧凑内容面板，桌面端限制为 `28rem`，入链内容超出时只在面板内部滚动。
- 空状态不再产生大面积垂直留白，继续保留右侧独立栏位与当前文档上下文。
- 资源查询串推进至 `ui=40`。

### 0.4.13 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | 统一图谱工作区检查器高度断言 | 从 `580px` 失败，收口后通过 |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=dot` | **39 passed** |
| Live 8765 | 当前章节反向链接视图 | 通过；检查器缩小为内容面板，不再占满右侧 |

## 0.4.14 图谱与反向链接卡片顶线对齐：完成

- 反向链接检查器与图谱工具卡共享同一顶线，形成平行的双栏工作区。
- 移动端仍按原有规则转为底部浮层，不影响窄屏操作。
- 资源查询串推进至 `ui=41`。

### 0.4.14 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | 图谱工具栏与反向链接检查器顶线断言 | 先验证垂直偏移 `108px` 失败，修正后通过 |
| Live 8765 | 当前章节反向链接视图 | 通过；两个卡片顶部平行对齐 |

## 0.4.15 图谱与反向链接卡片等宽：完成

- 桌面端将主图谱工具卡与反向链接检查卡收口为等宽双栏，避免右卡显得更窄。
- 图谱画布同步避让右侧半栏；窄屏恢复全宽画布和底部检查器。
- 资源查询串推进至 `ui=41`。

### 0.4.15 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | 图谱与反向链接卡片宽度断言 | 先验证宽度差 `220px` 失败，等宽双栏后通过 |
| Live 8765 | 当前章节反向链接视图 | 通过；两个卡片等宽并保持顶线对齐 |

## 0.4.16 图谱与反向链接卡片等高：完成

- 桌面端将图谱工具卡与反向链接检查卡统一为 `15rem` 高度，保持同一顶线、底线和视觉层级。
- 图谱画布从卡片下方开始渲染，避免节点被顶部工具卡遮挡；窄屏继续使用自适应工具卡和底部检查器。
- 资源查询串推进至 `ui=42`。

### 0.4.16 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | 图谱与反向链接卡片高度断言 | 先验证高度差 `261.5px` 失败，统一固定高度后通过 |
| Live 8765 | 当前章节反向链接视图 | 通过；两个卡片等高，画布从卡片下方开始 |

## 0.4.17 图谱入口去重：完成

- 左侧导航移除独立的“反向链接”入口，保留故事工具组中的“统一图谱”作为唯一关系工作区入口。
- 统一图谱内部继续提供“关系网络 / 反向链接”视图切换，反向链接数量徽标迁移到唯一图谱入口，原有能力不丢失。
- 点击唯一图谱入口直接打开统一图谱，不再先进入重复的图谱侧栏面板。
- 资源查询串推进至 `ui=43`。

### 0.4.17 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Browser RED → GREEN | 左侧图谱入口唯一性与视图切换断言 | 先验证旧反向链接入口仍存在失败，移除重复入口后通过 |
| Live 8765 | 当前章节左侧导航与统一图谱 | 通过；仅保留一个图谱入口，内部可切换反向链接 |

## 0.4.18 多供应商模型适配：完成

- 新增 OpenAI、DeepSeek、GLM/智谱、OpenCode Go、MiniMax、Grok 六个具名模型提供方；均复用 OpenAI 兼容 Chat Completions 适配层，仍支持自定义接口地址和模型名覆盖。
- OpenCode Go 自动补充 StoryIDE \`User-Agent\` 与稳定的 \`x-opencode-session\`，请求密钥继续只保存在进程内存。
- 设置页和故事工具页的提供方选择会自动填充对应默认地址与推荐模型；模型字段按供应商显示下拉选项，兼容接口仍保留手动输入。
- 填写 API Key 后可直接获取供应商 \`/models\` 远程列表；草稿密钥只用于本次请求，不写入配置，获取失败时保留推荐模型。
- 如果供应商返回 \`context_length\`、\`context_window\` 或等价字段，会同步展示上下文窗口，并自动限制 Chat Completions 的请求预算；未提供时明确显示未知，不猜测数值。
- 资源查询串推进至 \`ui=46\`，避免旧浏览器缓存覆盖新增供应商配置界面。

### 0.4.18 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | \`python -m pytest -q tests/test_ai_providers.py\` | 先验证新 provider 不受支持失败，适配后 **4 passed** |
| Model list contract | \`python -m pytest -q tests/test_ai_providers.py\` | **4 passed**；验证远程模型元数据、预算上限和草稿 API Key 不落盘 |
| Python focused | AI API、任务/RAG、品牌与 Story UI | **36 passed**，3 warnings |
| Python full | \`python -m pytest -q\` | **124 passed**，53 warnings |
| Frontend | \`npm --prefix frontend run typecheck && npm --prefix frontend run build\` | 通过 |
| Browser focused | 设置页供应商、模型下拉、OpenCode Go 默认值 | **1 passed** |
| Browser full | \`npm --prefix frontend run test:browser -- --reporter=dot\` | 两次各 **38 passed / 1 failed**；失败点为既有 UI 颜色断言与故事工作区点击拦截，供应商设置用例单独通过 |
| Diff hygiene | \`git diff --check\` | 通过 |

## 0.4.19 Agent 卡片接入真实模型：完成

- 修复 Agent 抽卡仍使用前端/后端固定示例内容的问题。配置非离线 provider 后，`draw_cards` 会把当前章节正文、故事上下文和作者要求提交给已配置模型。
- 模型必须返回严格的卡片 JSON；数量、类型、标题和前提校验失败时，Agent 明确进入失败状态，不回退为伪造的本地成功。
- 本地离线模式保留规则预览，并在卡片集上明确标注“未调用模型”；模型生成结果显示实际 provider 与 model。
- `plan_workflow` 不再复用与当前 provider/model 不匹配的旧本地卡片；已被作者选中的卡片仍保持不变。
- 资源查询串推进至 `ui=47`，确保新的 Agent 卡片来源标识在浏览器中生效。

### 0.4.19 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_agent.py -k configured_provider_output` | 先确认 provider 未被调用失败，接入后通过 |
| Python full | `python -m pytest -q` | **125 passed**，54 warnings |
| Frontend | `npm --prefix frontend run typecheck && npm --prefix frontend run build` | 通过 |
| Diff hygiene | `git diff --check` | 通过 |

## 0.4.20 Agent 故事正典工具补齐与全工具审计：完成

- Agent 工具补齐人物、关系、事实、故事线和统一图谱读取：`get_story_entities`、`get_story_relationships`、`get_story_facts`、`get_story_threads`、`get_graph_context`；返回稳定 ID、对象端点、类型目录、筛选结果和反向链接维度。
- Agent 接入当前设定候选链：`generate_setting_candidates`、`list_setting_candidates`、`apply_setting_candidate`、`reject_setting_candidate`。生成只进入 staged，应用复用 `NarrativeStore.apply_setting_candidate`，支持 `entity/relationship/fact/thread` 四类，必须 preview → `confirm: true`，并沿用 Story Commit。
- Agent 工具层完成一次全量审阅：显式未知 intent 不再静默回退；常见“人物关系 / 世界观 / 事实”表达会映射到结构化正典工具；写入确认改为严格布尔值；读取和图谱工具限制结果规模；失败、取消、stale、outcome_unknown 不再暴露错误的应用动作。
- Agent 应用候选后统一调用 `sync_story_record`：人物实体落到 `人物.md`，世界实体落到 `世界.md`，关系与事实落到 `关系.md`，故事线落到 `故事线.md`，结构化 Story 状态与作者可见 Markdown 不再分叉。
- 修复 Agent 普通问答只读取当前章节的问题：项目级上下文现在保留当前章节优先级，并自动纳入人物、世界、关系/事实、故事线文档和结构化实体。
- Agent UI 接入实体/关系/事实/故事线/图谱摘要、设定候选预览/确认/拒绝，以及异步设定任务完成后的候选 stage；资源查询串升级为 `ui=48`。
- 详细审计记录见 [`0.4.20-agent-tool-audit.md`](../audits/0.4.20-agent-tool-audit.md)。

### 0.4.20 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Agent RED → GREEN | `python -m pytest -q tests/test_agent.py -k story_tools` | 工具未接入时失败；接入后通过 |
| Agent focused | `python -m pytest -q tests/test_agent.py` | **13 passed** |
| Story/Agent focused | `python -m pytest -q tests/test_agent.py tests/test_story_api.py tests/test_story_ui.py` | **46 passed** |
| Python full | `python -m pytest -q` | **129 passed**，57 warnings |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend | `npm --prefix frontend run typecheck && npm --prefix frontend run build` | 通过 |
| Browser Agent/graph focused | `npm --prefix frontend run test:browser -- --grep 'Agent|候选|图谱入口'` | **11 passed** |
| Browser full | `npm --prefix frontend run test:browser` | **39 passed** |
| Diff hygiene | `git diff --check` | 通过 |

### 0.4.20 Agent 项目正典上下文补丁

- RED：新增 Agent 问答上下文回归，确认模型请求中缺少 `[entity]` 正典和 `世界.md` 等故事文档。
- GREEN：改为项目级上下文，当前章节仍保持最高优先级；运行服务实测来源数由 2 个提升到 18 个。
- 回归：`python -m pytest -q`：**129 passed**，57 warnings；`git diff --check`：通过。

## 0.4.21 OpenCode Go 模型级推理适配：完成

- 对齐 Hermes Agent 的 OpenCode Go provider 适配：DeepSeek V4、Kimi K2、GLM-5/5.2 按模型使用不同的推理等级集合，不再把同一个 `reasoning_effort` 原样发给所有模型。
- `xhigh` 对 DeepSeek 和 GLM 映射为 `max`；不支持的等级按模型能力向下收敛，不提升作者请求的推理成本。
- DeepSeek/Kimi 在选择 `none` 时发送顶层 `thinking: {type: "disabled"}`；启用推理时只发送顶层 `reasoning_effort`，保证两个字段互斥。
- OpenCode Go 不再首选发送容易被 relay 拒绝的 `response_format`，改由提示词约束 JSON，并保留无推理降级重试。
- 请求头补齐 `HTTP-Referer` 与 `X-Title`，保留 StoryIDE User-Agent 和稳定会话标识。

### 0.4.21 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_ai_providers.py::test_opencode_go_maps_deepseek_reasoning_to_plain_json_wire_contract` | 先验证 `xhigh` 原样发送失败，按模型映射后通过 |
| Provider focused | `python -m pytest -q tests/test_ai_providers.py` | **11 passed** |
| Python full | `python -m pytest -q` | **149 passed**，61 warnings |
| Diff hygiene | `git diff --check` | 通过 |

## 0.4.22 PydanticAI Agent Runtime 阶段 0–3：完成

- 锁定 `pydantic-ai-slim[openai]==2.43.0`，补充许可证和依赖记录；同步把 FastAPI 最低版本提升到 `0.115.0`，避免 PydanticAI 的 AnyIO 4 依赖与旧 FastAPI `anyio<4` 约束冲突。
- 新增独立的 `agent_runs`、`agent_run_attempts`、`agent_events`、审批、操作和请求幂等存储；产品 `agent_messages` 与 PydanticAI protocol history 分离，history 通过 `ModelMessagesTypeAdapter` 保存和恢复。
- 新增 provider/model 适配、可信运行元数据、OpenCode Go 请求头隔离、错误归一化、项目级工具注册和累计限额策略；模型不可提交 `project_id`、`session_id`、`run_id` 等服务端权威字段。
- 新增 PydanticAI 流式执行器、detached worker 和 `/api/agent/runtime-runs/*` 查询、SSE、取消、重试、审批 API；旧 `/api/agent/sessions/{id}/messages` 与旧 runs API 保持不变。
- 审批恢复创建新的 attempt 和新的 PydanticAI run ID，共享同一 `conversation_id`；批准前不会执行 deferred tool，API 只返回安全事件 DTO，不返回原始 PydanticAI event、完整请求或密钥。
- `STORYIDE_AGENT_RUNTIME` 默认仍为 `legacy`；`pydanticai` 为显式 opt-in，非法值在应用 lifespan 启动时失败。

### 0.4.22 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_agent_runtime_executor.py` | 执行器模块缺失时先失败；完成执行器后 **4 passed** |
| Runtime focused | `python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime_executor.py tests/test_agent_runtime_worker.py tests/test_agent_runtime.py tests/test_agent_models.py tests/test_agent_tools.py tests/test_agent_runtime_config.py tests/test_agent_api.py` | **28 passed** |
| Legacy regression | `python -m pytest -q tests/test_agent.py tests/test_ai_api.py` | **23 passed** |
| Static | `python -m py_compile backend/agent_runtime.py backend/agent_runtime_store.py backend/agent_tools.py backend/main.py` | 通过 |

## 0.4.22 PydanticAI Agent Runtime 阶段 4–8：完成

- Deferred approval 已收敛为尾部结果确认后的单事务：attempt history、deferred requests/results、累计 usage、`waiting_approval`、approval batch 和 `approval_required` 事件一起落库，不再产生可批准的孤儿请求；审批恢复使用新的 attempt/PydanticAI run ID，并保持同一产品 conversation ID。
- Canon proposal 已覆盖 `entity_create/update/merge`、`relationship_batch`、`fact_create`、`thread_create`、`chapter_update`、`rule_document_patch` 和 `canon_reconciliation`；所有应用先写 `agent_operations(planned)`，按 DB/Markdown 步骤记录 progress，完成后创建 Story Commit。DB 已成功而文档/commit 结果不确定时进入 `outcome_unknown`，`reconcile` 只复用原 proposal、payload hash 和幂等键；未知 candidate operation 也不会自动重放。
- 正典应用会调用现有 `sync_story_record` / `sync_story_rule_documents`，保持 SQLite、作者 Markdown 和 Story Commit 的可追溯边界；同时补充跨媒体提交失败恢复、旧版 `agent_event_sequences` 备份统计兼容、proposal 已 committed 但状态尚未回写时的收尾恢复。
- 生成工具统一通过项目级 `AgentGenerationService` 复用既有 Narrative durable job/card set/candidate 链，服务端派生逻辑幂等键；setting/draft/direction/outline/review 仍是可审阅产物，不在模型工具内嵌套 provider，不自动写正文或正典。上下文继续复用 ContextBuilder、混合 RAG、统一图谱、反向链接和四份规则文档，并返回 fingerprint/provenance/fallback 状态。
- 前端 runtime 页面已支持 202 创建、持久化事件 cursor、SSE 断线后 polling、重复 sequence 去重、刷新恢复、approval 逐项决策、取消/重试/reconcile；执行拒绝与永久拒绝 proposal 的动作和文案分离，reasoning requested/effective/fallback、风险和来源可见，原始 PydanticAI event、请求头和 secret 不出现在 UI。
- 阶段 8 已补齐模型失败、lease 过期、审批取消/重复决定、commit 失败 reconcile、旧备份 schema、跨项目 worker 并发和 legacy 回滚路径的自动化回归；worker 与 SSE 生命周期保持解耦，runtime 表随项目删除/备份隔离。

### 0.4.22 阶段 4–8 验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Runtime/canon/generation focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_tools.py tests/test_agent_models.py tests/test_agent_api.py tests/test_ai_providers.py tests/test_agent_canon.py tests/test_agent_generation.py` | **62 passed**，8 warnings |
| Legacy focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent.py tests/test_ai_api.py` | **20 passed**，20 warnings |
| Story/recovery focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_story_api.py tests/test_ai_jobs_rag.py tests/test_story_knowledge.py tests/test_review_backup.py tests/test_story_snapshot_extensions.py` | **40 passed**，26 warnings |
| Python 全量 | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | **220 passed**，69 warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`；`npm --prefix frontend test`；`npm --prefix frontend run build` | 全部通过；Node 单测 **3 passed** |
| Frontend browser gate | `npm --prefix frontend run test:browser` | **39 passed** |
| Docker/config/static | `docker compose config --quiet`；changed backend `py_compile`；locale JSON/`node --check frontend/app.js`；`git diff --check` | 全部通过 |
| Dependency lock | `importlib.metadata.version` | `pydantic-ai-slim==2.43.0`、`pydantic-graph==2.43.0` |

### 阶段 8 环境边界

- `frontend/src-tauri` 当前不存在，因此 `cargo fmt --check` 无可执行目标，已明确跳过；没有伪造 Rust 验证结果。
- 本轮未提供真实 provider 临时凭证，真实 provider canary 未执行；默认 `STORYIDE_AGENT_RUNTIME` 仍保持 `legacy`，只有显式设置 `pydanticai` 才启用新运行时。

### 最终事件语义修正

- 延迟工具调用在首个 attempt 中只持久化 `tool_requested`，并在完整 `AgentRunResultEvent` 确认后进入 `approval_required`；未实际执行的 deferred tool 不再伪造 `tool_started` / `tool_finished`。
- 修正后最终 Python 全量回归仍为 **220 passed**；runtime/store/canon 回归为 **27 passed**，`git diff --check` 与 changed-backend `py_compile` 均通过。

## 2026-09-14 Agent 侧栏工作进展可视化：完成

- Agent 侧栏完成一轮视觉收口：头部增加运行状态、作者控制边界和安全摘要标识；上下文区、消息区、输入区和审批卡统一为克制的工作面板层级。
- legacy activity 与 PydanticAI runtime event 统一为 Codex 风格的安全阶段时间线，展示排队、上下文、模型处理摘要、工具、审批、结果和失败状态；不渲染隐藏 chain-of-thought、原始 provider payload 或敏感字段。
- 新增中英文阶段文案、推理摘要和工具/审批状态样式；前端脚本 cache-buster 升级为 `ui=54`，确保 Service Worker 不再复用旧版 Agent 脚本。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_agent_ui.py` | 先失败后 **4 passed** |
| Python full | `python -m pytest -q` | **221 passed**，69 warnings |
| Frontend typecheck/build | `npm --prefix frontend run typecheck`；`npm --prefix frontend run build` | 通过 |
| Frontend unit | `npm --prefix frontend test` | **3 passed** |
| Frontend browser | `npm --prefix frontend run test:browser` | **39 passed** |
| Browser smoke | `127.0.0.1:8765` Agent 侧栏截图/AX/console 复核 | 新版脚本加载、状态行可见；无新增 Alpine 表达式错误 |
| Diff/locale | `git diff --check`；两份 locale JSON parse | 通过 |

### 环境边界

- 本地服务由 `python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765` 保持运行；真实 PydanticAI runtime 仍需显式 `STORYIDE_AGENT_RUNTIME=pydanticai`，当前截图使用默认 legacy 模式。

## 2026-09-14 Agent Runtime + Beautiful UI 融合实施（目标模式）：完成

- Runtime 正确性先于视觉：新增 lease token、project scope 和 `outcome_unknown` 终态保护；成功路径把产品 assistant message、attempt/run terminal state 与 `final_message` 收敛到同一 SQLite finalize transaction，失败/取消也使用 lease-aware finalize。
- 事件语义改为显式阶段：`queued`、`running`、`ready`、`pending`、`waiting_approval`、`succeeded`、`failed`、`canceled`、`outcome_unknown` 不再由通用“Done”兜底；后端只追加 allowlist 的 `model_progress` 与安全 `reasoning_summary`，不写入原始思考内容。
- Agent UI 吸收 `/Volumes/etx/coding/beautiful-ui` 的 compact header、可折叠 trace、紧凑工具行、审批决策区、上下文摘要和 composer hierarchy；继续使用 StoryIDE 静态 HTML + Alpine 状态模型，不引入第二套 React/Next runtime、商业图标或远程素材。
- runtime card 保留 completed 历史 trace；session/project 切换前关闭 EventSource、清除 polling 与旧 projection；cancel/retry/approval 进入请求时禁用并显示进行中；panel 使用 `aria-busy`、状态 live region、inert/focus 约束和 reduced-motion 规则。
- 修复浏览器旧脚本命中问题：HTML 与 Service Worker 的 app.js 地址统一为 `ui=58`；独立 runtime browser config 使用 `.playwright-data/agent-runtime`，并从 legacy browser config 排除 runtime suite。
- 新增 `docs/design/agent-beautiful-ui-adaptation.md`，记录参考版本、token 映射、采用/排除模式和隐私/授权边界；`beautiful-ui` 本地 clone 保持在 `/Volumes/etx/coding/beautiful-ui`。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN runtime | `python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime_executor.py tests/test_agent_runtime_worker.py tests/test_agent_runtime.py` | lease race、finalize atomicity、unknown protection 与执行器回归通过；合计 **24 passed** |
| UI focused | `python -m pytest -q tests/test_agent_ui.py tests/test_story_ui.py tests/test_032_branding.py` | 与 runtime UI 合同及 cache-buster 断言合计 **68 passed**（联合命令） |
| Python full | `python -m pytest -q` | **229 passed**，69 warnings |
| Frontend typecheck/unit/build | `npm --prefix frontend run typecheck`；`npm --prefix frontend test`；`npm --prefix frontend run build` | 全部通过；Node 单测 **3 passed** |
| Legacy browser | `npm --prefix frontend run test:browser` | **39 passed** |
| Runtime browser | `npm --prefix frontend run test:browser:runtime` | **1 passed**；完成态安全 trace、阶段标签、无原始 payload/CoT、刷新恢复和 390px 无溢出通过 |
| Docker/static | `docker compose config --quiet`；`node --check frontend/app.js`；两份 locale JSON parse；`git diff --check` | 全部通过 |
| Live UI smoke | 8766 显式 PydanticAI fixture 页面刷新、打开 Agent、展开工作进展、AX/截图/console 复核 | 加载 `ui=58`；显示 `queued/running/ready/completed`；`aria-busy="false"`；刷新后无新增 Alpine 表达式错误 |

### 本阶段环境边界

- 8765 上的现有服务继续以 `/api/config -> mode=legacy` 运行；新 runtime 仍需显式 `STORYIDE_AGENT_RUNTIME=pydanticai`，未改变默认行为。
- `/Volumes/etx/coding/StoryIDE/frontend/src-tauri` 不存在，`cargo fmt --check` 无可执行目标；未伪造 Rust 验证结果。
- 本轮未提供真实 provider 临时凭证，真实 provider canary 保留为后续发布阶段；fake provider 仅存在于独立浏览器回归配置，不作为生产状态来源。

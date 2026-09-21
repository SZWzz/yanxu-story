# StoryIDE 重建实施进度

## 2026-09-21 0.6.0 后端分层：完整交接计划完成，未实施

- 新增 [分层与后续接口计划](../superpowers/plans/2026-09-21-storyide-0.6.0-backend-layering-qwen-plan.md)：L01–L10、现有模块迁移表、依赖/事务边界、旧 import facade、应用隔离、wheel/Docker 门禁及 0.7.0 接口包。
- 当前 Qwen 继续 0.4.0–0.5.0；仅要求在交付中补职责与耦合信息，不修改其任务状态。B05-04 局部清理继续，0.6.0 接收并复用。
- 只读观察：main 5707 行、agent_tools 4712 行，DocumentService 仍直接引用具体 Store；pyproject 显式顶层 packages 清单需在未来子包迁移时验证。观察依据为文件/AST，不是运行测试或完整架构审计。
- 本次只修改计划和交接入口；验证文档链接、L01–L10、围栏、测试文件存在性与 diff 空白检查。未运行产品测试，真实 vault 和运行时代码未改动。

## 2026-09-21 0.7.0 PydanticAI / 小说 Agent Harness：Qwen 计划完成，未实施

- 作者追加 pi 生态兼容目标：专项改为分层源码兼容，H02 先验证官方 SDK / Node sidecar；补充 Web/TUI 差异、固定版本矩阵、实际生态包验收与跨进程恢复门禁。本轮只修改文档，没有运行兼容原型或产品测试。

- 按作者最新要求，专项安排在 **0.7.0 开始**，不阻塞现有版本；[专项计划](../superpowers/plans/2026-09-21-storyide-0.7.0-harness-qwen-plan.md) 拆为 H01–H08，并附仅启动 H01 的交接提示词。
- 作者补充目标为类似 pi 的轻量 Harness，已重写专项 H01–H08：core / host / plugin 分层，工具、Provider、小说与上下文插件化；优先评估官方 pi SDK + Node sidecar 以兼容 TypeScript 插件，不预先锁定 0.7.0 引擎，复用现有 Service/Store。旧任务划分被替代，尚未实施。
- 核对 pi 官方介绍及 Provider 扩展文档，并检查现有 Tool Registry 与 backend/plugins.py；首版支持预装及显式可信本地插件，不扩张为插件市场。
- 规划依据为当前 harness/service/store/memory 与依赖声明；旧审计与测试数量未作为本轮验证。已有工作区变更保持不动，未修改运行时代码。
- 本次验证范围：文档本地链接、任务编号与 Markdown 围栏检查，以及所改跟踪文档的 `git diff --check`；没有运行产品测试，专项尚未实施。

## 2026-09-20 后端 0.4.0–0.5.0：审计与专项计划完成，未实施修复

- 按作者明确范围形成 [后端 0.4.0–0.5.0 完善计划](../superpowers/plans/2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md)，与全栈 T01–T20 映射，交由后续 Qwen3.8 Flash 实施。
- 独立领域/Agent 回归实测 **91 passed in 2.49s**；全量 `--collect-only -q` 实测 **237 collected / 12 errors**，共同原因是 `frontend` 缺失导致 main 静态目录挂载失败。
- 临时合成项目复现：单项目备份包含其他项目行、symlink 引入项目外内容、移动章节后关联失效、SSE 500→601 跳过 100 条、恢复副本保留可领取 queued；另以故障注入复现章节回滚覆盖更新，并验证 context_builder 丢失 uncertain 置信度标签。
- 命令、隔离环境、原始摘要、证据边界与代码位置见 [审计记录](backend-0.4.0-0.5.0-audit.md)。未操作用户 vault、未调用真实 Provider，未改动运行时代码；这些问题均未宣称修复。


## 2026-09-20 新 0.4.0 Agent 主工作区：计划建立，未开始实现

- 当前方向：将本轮讨论中的 0.7.0 Agent 主导方向提前到 0.4.0；左侧项目/任务、中央 Agent、右侧可展开的完整 Markdown 文件管理与编辑工作区。
- 执行计划：[0.4.0 Agent 工作区前后端计划](../superpowers/plans/2026-09-20-storyide-0.4.0-agent-workspace-plan.md)。本条优先于下方历史分支、版本、基座与完成状态描述。
- 后续执行者由作者指定为 Qwen3.8 Flash；已补 [20 项实施交接与首次提示词](../superpowers/plans/2026-09-20-storyide-0.4.0-qwen-handoff.md)，所有实现任务初始均为未开始。
- 盘点期间 HEAD 从旧重写进展推进到 `1299b42`（移除前端），随后到 `7f41eff`（归档更新）；本轮没有执行这些删除/归档操作，也没有恢复旧前端。
- 已完成：本地组件库与后端契约盘点、8 阶段实施计划、组件落点、右侧文件树/编辑器行为、文档并发和成果授权契约、验证矩阵；同步 PRODUCT/RTK/项目索引的产品方向。
- 本轮只变更文档；未运行产品测试、未安装依赖、未迁移数据、未修改前后端运行时代码。验证与已知阻塞见 [本轮发现记录](v0.4.0-agent-workspace-findings.md)。
- 2026-09-20 交接表 T01 已完成（基线盘点）：进度、契约、能力去向改由 [progress](v0.4.0-agent-workspace-progress.md)、[contracts](v0.4.0-agent-workspace-contracts.md)、[coverage](v0.4.0-agent-workspace-coverage.md) 三份记录持有；本节以下条目为历史记录，与三者冲突时以三者为准。

---

- 当前执行分支：`0.5.0-react`
- 历史基线：`rebuild/0.2.1`；本地当前笔记工作区，远端 `origin/0.3.0` 仅作为能力盘点
- 当前目标：在同一 `backend.main:app`、同一项目目录/SQLite 和同一 `/` 工作区内完成 0.5.0 全量 React 前端迁移
- 当前版本：`0.5.0-react`（Stage 0–5 核心切片已完成；Stage 6–7 收口进行中）
- 当前基座：`backend.main:app`、`.storyide/story.sqlite3`、`frontend/index.html` + `app.js`

> 状态更新（2026-09-10）：M5/M6 已完成本轮承诺的 Web 核心闭环；M7 及之后的 Tauri、协作、多 Agent、云端能力继续冻结。真实 Provider、Docker daemon 和 Tauri 原生发布仍按环境证据单独记录，不将未验证平台能力伪装成已交付。

## 2026-09-19 0.5.0 React 迁移 Stage 0：完成

执行计划：[`2026-09-19-react-full-frontend-migration-plan.md`](../superpowers/plans/2026-09-19-react-full-frontend-migration-plan.md)。本阶段冻结当前 React/Alpine 表面所有权、状态恢复不变量和 API 副作用边界，不改变运行时行为。

- 新增 `frontend/react/ownership-contract.mjs`，登记 17 个可见表面及其 React、legacy、adapter owner；新增静态测试，禁止旧 `app.js` 直接挂载 React，禁止已迁移 UI 直接跨入 legacy controller 或发起裸 `fetch`。
- 新增 [`react-migration-stage-0.md`](./react-migration-stage-0.md)，记录功能矩阵、项目/文档/故事/Agent/settings 状态合同、代表性 API 清单、作者授权/项目隔离/SSE cursor/CAS/unknown 不变量和迁移入口。
- `impeccable` 产品寄存器约束已纳入基线：中心写作面保持稳定，辅助 rail/dock 按需出现，loading/error/unknown/unsaved 必须有文本和键盘路径，React migration 不新增第二 SPA、第二编辑器或装饰性 dashboard。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `node --test frontend/react/ownership-contract.test.mjs` | 缺少 contract **RED** → **1 passed** |
| Frontend unit | `npm --prefix frontend test` | **19 passed** |
| Frontend type/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | 全部通过；agent bundle gzip **81.83 kB** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **354 passed**；1 warning |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **66 passed** |

浏览器门禁需要本地服务器绑定 `127.0.0.1:4173`，已在受控权限下完成；未执行真实 provider canary。Stage 1 从 typed `apiClient` 和错误/取消/项目上下文合同开始。

## 2026-09-19 0.5.0 React 迁移 Stage 1：完成

本阶段把 React 的网络副作用收敛到 typed service 边界，并将跨切片事件名集中管理；旧 Alpine UI 仍可继续运行，未改变后端 API 或作者授权路径。

- 新增 `react/services/api-client.ts`：统一同源凭据、`project_id` 注入、JSON/文本响应、结构化错误、请求取消和有界错误详情。
- 新增 project/document/story/settings/agent typed services；组件不再直接拼项目查询字符串或发起裸 `fetch`。文档保存把 `syncStoryRules` 映射为后端实际的 `sync_story_rules`。
- 新增 `react/state/events.ts`，React slice 使用固定事件目录；Agent、工作区、设置、编辑器和任务坞不再散落硬编码事件字符串。
- 新增 `react/state/document-session.ts` 与迟到保存、冲突/未知结果测试，为 Stage 3 的 draft/revision/CAS 状态迁移提供纯函数合同。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `frontend/react/services/api-client.test.mjs`、`service-contracts.test.mjs` | **4 passed** |
| Frontend unit | `npm --prefix frontend test` | **19 passed**（含 workspace/document/story/settings store 合同） |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Static | `git diff --check` | 通过 |

## 2026-09-19 0.5.0 React 迁移 Stage 2：项目文件工作区切片完成

本阶段完成 React 文件树的第一个可见所有权切片；完整 AppShell、项目管理和故事内容区仍按后续切片推进。

- `WorkspaceFilePanel` 通过 project/document service 加载项目、文件夹和文档，支持项目切换、创建、文件夹创建、文档创建、展开/折叠、拖拽移动和 Markdown 文档交接。
- 旧文件树保留为 mount 失败 fallback，但其运行时选择器已改为 `legacy-*`，React 可见 DOM 不再与旧树抢 `.note-item`、`.folder-item`、故事资料分组或项目标签选择器。
- React 面板对宿主文档树 revision 做受控刷新，旧故事上下文创建人物/世界后不会留下陈旧文件列表；项目边界仍由 scoped service 和服务端 `project_id` 决定。
- 新增浏览器所有权回归：React 文件树可打开文档，旧树隐藏，React 正文编辑器接管可见 `#note-editor`，旧 `#legacy-note-editor` 仅作 fallback。

### 当前验证补充

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Workspace/document/story focused | `npm --prefix frontend run test:browser -- --grep '(React file workspace owns|React story chapter section owns|中文章节|手写规则)'` | **4 passed** |
| Frontend unit/type | `npm --prefix frontend test`; `npm --prefix frontend run typecheck` | **19 passed**；typecheck 通过 |

## 2026-09-19 0.5.0 React 迁移 Stage 3：文档编辑器核心切片完成

React 已在原有编辑器布局内接管 Markdown 正文输入，不复制后端文档或章节数据；预览、语义装饰和故事面板继续通过明确的宿主 adapter 过渡，后续 Stage 6 再收敛为单一 React runtime。

- 新增 `react/app/DocumentEditor.tsx`：打开文档、draft 状态、自动保存、失焦同步、章节 `expected_revision_id` CAS、规则文档 `sync_story_rules`、保存失败/冲突/未知状态和 Ctrl/Cmd+S。
- 旧 textarea 改为 `#legacy-note-editor` 并在 React mount 成功后隐藏；`#note-editor` 只有 React 可见实例，保留旧 DOM 仅用于 mount 失败回退。
- 新增 `react/state/document-session.test.mjs`，验证迟到保存不会覆盖更新中的作者 draft，冲突不会伪装成成功。

### 当前 focused 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `react-workspace-migration.spec.mjs` 新正文所有权断言 | 先找不到 React editor **RED** → **1 passed** |
| Document/editor focused | `npm --prefix frontend run test:browser -- --grep '(章节编辑器内联|手写规则|中文章节|正文实体|编辑器正文列)'` | **5 passed** |
| React file + rules | `npm --prefix frontend run test:browser -- --grep '(React file workspace owns|手写规则 Markdown)'` | **2 passed** |
| Frontend unit/type | `npm --prefix frontend test`; `npm --prefix frontend run typecheck` | **19 passed**；typecheck 通过 |

### 已完成的交互边界修复

- Agent SSE 在 `approval_required/run_waiting` 到达后立即暂停；面板异步初始化不会为 `waiting_user` 轮次重复启动流，批准/回答仍是唯一续流动作。
- Agent 时间线合并保留交互项已有的 rich preview，避免并发回放把 `before/after/changed_fields` 降级为空 items。
- TaskDock 使用布局提交前清理旧壳，章节观察器只监听旧章节容器；React/legacy 不再产生重复任务坞 ID 或全页面 MutationObserver 压力。
- 语义重构预览/应用也已通过 typed `storyService` 接入 React 故事概览；继续复用服务端 revision/CAS 和当前编辑器 draft，不把 Markdown 解析结果写回 source。

## 2026-09-19 0.5.0 React 迁移 Stage 4：故事概览、工具与交付切片完成

- 新增 `react/state/story-store.ts`，以 project generation 隔离章节、设定、关系、图谱、诊断和交付投影；切换边界清空旧集合，迟到响应被拒绝。
- `StoryWorkspaceContent` 通过 `storyService` 接管故事概览的章节、设定、关系、图谱、确定性检查和 Story Commit 历史；旧概览 body 在 React 布局提交后移除，避免双渲染。
- `StoryDeliveryPanel` 接管交付预检、格式/标题、生成和下载历史；交付旧节点作为 mount 失败回退，并由 scoped observer 清理重现的 legacy 节点。
- `StoryToolsPanel` 接管 RAG 检索/上下文预览、任务队列、备份和事实/故事线数据 tab；所有请求走 typed `storyService`，保留既有四个 tab、入口 ID 和明确的 loading/error/unknown 状态。
- 语义重构预览/应用、设定 CRUD、关系删除和 Story Commit 读写均保持项目 scoped、revision/CAS 与明确 error/unknown 状态。
- 旧概览、工具和交付 body 只保留为 mount 失败回退；React 提交后通过布局清理/作用域观察器移除旧节点，避免重复 ID。

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `react/state/story-store.test.mjs`、`react-workspace-migration.spec.mjs` 概览/工具断言 | 缺少 store/概览 owner **RED** → **4 passed**；章节/概览/设置/工具所有权切片通过 |
| Focused story regression | `npm --prefix frontend run test:browser -- --grep '中文章节在当前原生编辑器内完成语义识别与安全重构|故事地图不重复渲染 AI 设置并把创作入口交给 Agent|小说交付在预检通过后生成可下载的有序文件'` | **3 passed** |
| Frontend unit/type/build | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | **19 passed**；typecheck/build 通过；agent bundle gzip **95.90 kB** |

## 2026-09-19 0.5.0 React 迁移 Stage 5：设置、全局新建、表单与确认交互完成

- 新增 `react/state/settings-store.ts`，集中管理非敏感设置 draft、saved snapshot、版本和保存生命周期；递归过滤 `secret/password/token/api_key/private_key/credential` 字段，避免 provider secret 进入 React 状态。
- `SettingsPage` 接管模型连接、Provider 模型目录/上下文窗口、Agentic RAG、RAG、Embedding、Reranker、设备/创作偏好和后端状态；秘密输入只存在于受控输入和一次性 save payload，不进入 store。
- 旧设置 body 标为 `#legacy-settings-page`，React 布局提交后移除；保留 mount 失败时的 Alpine fallback，设置滚动高亮继续使用宿主既有 section contract。
- `WorkspaceFilePanel` 接管全局新建菜单和文件夹级新建入口，保留章节/项目/绘图/文档/文件夹/模板入口语义；旧菜单改为 `legacy-*` 隐藏回退，React 菜单支持 Escape、点击外部关闭和唯一可见菜单 ID。
- `StoryProjectSetup` 通过 typed project service 创建项目，保留项目加载/故事状态的显式 adapter；`WorkspaceFilePanel` 的创建名称对话框通过 typed document/project/story service 创建文档、文件夹和章节，跨项目和未知结果均有明确反馈。
- `GlobalDialogs` 接管确认 alertdialog 的可见投影，危险操作仍必须转交既有 host confirm action；React 负责唯一节点、焦点、Escape 和取消路径。
- 主题/语言/命令面板、toast 和部分重命名/帮助弹窗仍由兼容 bridge 驱动；它们作为 Stage 6 的待收口适配面登记，不影响已迁移表面的唯一可见 DOM。

### 本阶段验证补充

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `react-workspace-migration.spec.mjs` React settings ownership | 无 React 设置 body **RED** → **1 passed** |
| Settings focused | `npm --prefix frontend run test:browser -- --grep '设置页按工作区、设备偏好和后端状态分组呈现'` | **1 passed** |
| Settings compatibility | `npm --prefix frontend run test:browser -- --grep '设置与故事地图导航标记当前位置'` | **1 passed** |
| Global new menu/chapter compatibility | `npm --prefix frontend run test:browser -- --grep 'React file workspace owns the global new menu|全局新建菜单统一故事入口并复用项目创建工作区|新建章节在项目根目录创建 Markdown|从文件夹入口新建章节|无项目新建章节'` | **5 passed** |
| Project/dialog/confirm focused | `npm --prefix frontend run test:browser -- --grep 'React story project setup|React file workspace owns the create-name dialog|React owns the confirmation dialog projection|项目管理可以在确认后删除当前项目并切换到剩余项目'` | **6 passed** |

## 2026-09-19 0.5.0 React 迁移：Stage 0–5 最终回归与 Stage 6–7 收口入口

本轮在 `0.5.0-react` 分支上完成目标模式的 Stage 0–5 核心实现，并修复了迁移期间发现的三个所有权/时序问题：项目创建后立即广播 React 状态交接、文件树保留隐藏的稳定 legacy fallback ID、设置页由 React ready 标记阻止 Alpine `x-if` 重插入。React 可见面仍保持单一 owner，旧节点只在 mount 失败时作为隐藏回退。

Stage 6–7 尚未宣称完成：剩余工作是把主题/语言/命令/toast/帮助与文档预览等兼容面纳入统一 React runtime，逐步删除 Alpine 启动和迁移期 observer，并完成资源缓存、无网络/超时/SSE 断线和发布性能矩阵。Tauri crate 当前不在仓库范围内，不虚构 Rust 发布验证。

### 最终回归

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Python full | `.venv/bin/python -m pytest -q` | **354 passed**；1 warning（Starlette/anyio 弃用） |
| Frontend unit | `npm --prefix frontend test` | **19 passed** |
| Frontend typecheck/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | 全部通过；agent bundle gzip **101.83 kB** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **73 passed** |
| Python compile | `.venv/bin/python -m py_compile backend/*.py` | 通过 |
| Docker/static | `docker compose config --quiet`; `git diff --check` | 全部通过 |

## 2026-09-19 0.5.0 React 迁移 Stage 6：单 React 根与全局交互收口切片

本轮开始 Stage 6 的运行时收口：`react/main.tsx` 现在只创建一个 `createRoot`，`ReactApp` 负责把各 feature 通过 portal 投影到静态宿主，并由唯一的 workspace observer 广播快照。动态 Alpine 模板出现的正文挂载点也会随快照重新评估，避免深链接/刷新时 React 编辑器漏挂载。

- 新增 `react/app/ReactApp.tsx`，统一 Agent、导航、文件树、正文、故事、设置、任务坞、弹窗和全局交互的生命周期；所有 React feature 不再各自创建根或启动 workspace interval。
- 新增 `react/app/GlobalInteractions.tsx`：接管 toast、Ctrl/⌘+Alt+P 快速切换、设备主题/语言偏好；主题/语言读取、CSS/translation 应用和文档结果加载分别走 typed settings/project service。旧 toast 区域和 quick switcher 只保留 mount 失败回退，React ready 后移除。
- `DocumentEditor` 对动态插入的 legacy textarea 建立局部 observer，React 正文成功后始终维持唯一 `#note-editor`；不改变 draft、CAS、冲突和 unknown 保存合同。
- Stage 0 ownership contract 扩展为单根/单 observer/global interaction 静态门禁；当前 `app.js` 只作为迁移期 host adapter 和失败回退，尚未宣称 Stage 6 完成。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `ownership-contract.test.mjs` 单根/单 observer/global interaction | 单根断言 **RED** → **GREEN**；全局交互 mount 断言 **RED** → **GREEN** |
| Frontend unit/type | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `git diff --check` | **21 passed**；typecheck/static 通过 |
| Browser focused | React workspace migration（含 global interaction） | **10 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **72/73 passed**；审批用例隔离重跑 **1 passed**；随后正文深链接发现的 legacy textarea 重复已补 observer，待下一轮全量确认 |

## 2026-09-16 去 AI 味写作 Skill 融合：完成

本阶段把 SkillHub 上的 Hermes `humanizer` 与中文 `humanizer-zh` 的有效规则转化为 StoryIDE 专用 Skill，而不是直接复制通用规则。普通正文生成/改写使用轻量自然化；作者明确要求“去 AI 味”“降 AI 味”“像人写的”或“自然一点”时，才按需加载中文模式参考并执行强化检查。

- 升级内置 `skills/humanized-chinese-prose/SKILL.md` 到 `2.0`，加入作者文风校准、事实/时间线/人物/设定保护、最小修改和停止条件；Skill 不会授予工具权限、创建候选草稿或绕过正典授权。
- 新增 `references/anti-ai-patterns-zh.md`，按需覆盖空泛拔高、宣传腔、模板连接、伪对立、三段式堆叠、同义词循环、解释性比喻、机械节奏和元话语；明确要求“不要机械禁用词”，保留对白、角色口癖、设定词和有意节奏。
- Harness 路由强化模式只响应作者明确触发，不把每条 Agent 消息、事实回答或结构化故事操作都强行过一遍；默认不输出四层评分报告。
- 参考来源和许可边界记录在 Skill 元数据：Hermes humanizer 的 MIT 来源可复用，Humanizer-zh 仅作规则参考，未把其未明确许可的内容整包复制进项目。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_skills.py` 新增内置版本、按需 reference 和 Harness 触发断言 | 先 **2 failed** → **9 passed** |
| Skill format | `python /Users/shenzhiwei/.codex/skills/.system/skill-creator/scripts/quick_validate.py skills/humanized-chinese-prose` | **Skill is valid** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **292 passed**；1 warning |
| Static | `git diff --check` | 通过 |

## 2026-09-16 Agent 章节写入边界收口：完成

本阶段把“候选草稿”从当前 Agent/UI 工作流中移除，收敛为一条作者可理解的写入链路：Agent 在对话中生成章节正文，作者按当前会话授权确认后通过 `write_chapter` 写入正典。历史 `draft_candidates` 表、API 和备份字段保留兼容，不做破坏性迁移。

- Agent Tool Registry 新增模型可见的 `write_chapter`：读取目标章节当前 revision，使用完整 Markdown 写入，通过 `ChapterDocumentAdapter` 生成新 revision，并创建 Story Commit。
- `list_story_draft_candidates`、`stage_story_draft_candidate` 仅保留历史兼容定义，不再进入模型工具目录；当前 Agent 不再创建新的章节候选草稿。
- `write_file` 与 `apply_patch` 服务端拒绝直接修改已注册章节文件，避免绕过 revision、Story Commit 和当前授权边界；普通资料文件仍沿用原有审批路径。
- Agent 批准卡片对正典写入显示独立的“确认写入正典”说明；`ask/auto/full` 仍由服务端会话授权决定，`ask` 才显示逐次确认。
- 故事地图、上下文栏和任务坞不再展示独立草稿候选状态；结构化正典变更按 Agent 授权直接处理并记录 Story Commit，旧的未处理提案仍可在上下文栏中清理。
- 前端资源缓存 epoch 升级到 `ui=84`；文案、产品规划和 Agent/Skill 使用说明同步更新。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_capability_integration.py -k 'writes_chapter_through_the_authorized_canon_path'` | 直接文件写入拦截 RED → **1 passed** |
| Agent/UI focused | `.venv/bin/python -m pytest -q tests/test_agent_capability_integration.py tests/test_agent_rebuild.py tests/test_story_ui.py tests/test_032_branding.py` | **66 passed**；1 warning |
| Python full | `.venv/bin/python -m pytest -q` | **270 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check`; locale JSON parse | 全部通过 |

## 2026-09-16 移除重复的“审阅与正典”门禁：完成

本阶段把作者授权和正典历史收敛到一条链路：Agent 在当前会话中请求授权，工具成功执行后直接写入正典并生成 Story Commit；故事地图保留提交历史的比较与恢复，不再要求作者进入第二个“审阅并提交”页面。

- 故事工具导航移除“审阅与正典” tab 及其表单，避免过期审阅记录、重复章节 ID 和 `proposal_stale` 把作者卡在二次门禁中。
- 故事地图的“正典变更”入口改为打开 Agent；“正典历史”直接定位到现有 Story Commit 比较/恢复区。
- 旧的 `audits`、`findings`、`review/commit` API、数据库表和前端兼容方法暂时保留，历史数据和外部调用不被破坏；旧的 `openStoryTools('review')` 调用安全映射到任务队列，不再渲染已删除的审阅页。
- 结构化正典变更在上下文栏中按 Agent 授权直接提交，成功后明确提示已生成 Story Commit；确定性检查继续作为诊断信息，不再成为第二次正典提交门槛。
- 前端资源缓存 epoch 升级到 `ui=85`，同步中英文产品文案和回归断言。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_story_ui.py -k redundant_review_gate` | 先失败后 **1 passed** |
| Story UI focused | `python -m pytest -q tests/test_story_ui.py -k 'redundant_review_gate or story_project_entry_and_workflow_tools'` | **2 passed** |
| Python full | `python -m pytest -q` | **271 passed**；51 warnings（既有依赖弃用警告） |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check`; locale JSON parse | 全部通过 |

## 2026-09-16 故事地图信息架构收口：完成

执行计划：[`2026-09-16-story-map-information-architecture-plan.md`](../superpowers/plans/2026-09-16-story-map-information-architecture-plan.md)。本阶段把故事地图收敛为故事状态与项目工作流入口，消除与全局设置页、Agent 的重复 AI 表面。

- 移除故事工具中的“AI 设置” tab 和 Provider/模型/密钥/模型测试重复表单；设置页的 `settings-ai-api`、`settings-rag` 继续作为唯一全局配置入口。
- 移除总览里的旧“AI 设定候选”直接生成面板；故事走向、设定分析和生成任务统一从 Agent 进入，历史 setting/narrative API 与数据仍保留兼容。
- 故事工具默认进入任务队列；旧调用传入 `ai` 时安全映射到任务队列，不会产生空白工具页。故事地图新增 Agent 和全局设置明确入口，候选状态跳转到 Story Control。
- 全局设置保留当前模型状态、Provider 和模型摘要，避免收口重复配置后失去运行状态可见性；Service Worker 与页面脚本统一刷新到 `ui=81`。
- 更新中英文文案、静态 UI 回归和浏览器回归，前端资源查询版本递增到 `ui=81`。

## 2026-09-16 AI API 设置自动获取模型上下文窗口：完成

执行计划：[`2026-09-16-model-context-window-settings-plan.md`](../superpowers/plans/2026-09-16-model-context-window-settings-plan.md)。本阶段把 Provider/模型上下文窗口变成全局 AI API 设置中的可见、自动更新的模型能力信息。

- Provider 切换后自动读取模型目录；模型切换在当前目录没有对应元数据时按需读取。目录返回 `context_length`、`context_window` 等标准字段时，设置页显示换算后的上下文窗口。
- 设置页的模型摘要新增上下文窗口项；当前目录元数据优先，刷新/重启后回退到已保存的全局 `context_window`。Provider 未提供窗口时明确显示未知，不猜测数值。
- 模型目录请求使用序列号丢弃过期响应，快速切换 Provider 不会把旧供应商的窗口写到当前选择；凭据仍沿用现有 provider credential 路径。
- 页面与 Service Worker 缓存 epoch 升级到 `ui=83`。

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Context focused UI | `.venv/bin/python -m pytest -q tests/test_story_ui.py -k 'context_window_for_selected_model or story_map_has_one_ai_entry'` | **2 passed** |
| Python full | `.venv/bin/python -m pytest -q` | **263 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser context interaction | `npm --prefix frontend run test:browser -- --grep '设置页按工作区'` | **1 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check`; locale JSON parse | 全部通过 |

## 2026-09-16 Hermes 风格 Provider 上下文解析升级：完成

在上一阶段的 Provider `/models` 解析之上，补齐 Hermes Agent 使用的 provider-aware 模型注册表链路，解决 OpenCode Go 目录只返回模型 ID 时上下文窗口仍显示“未知”的问题。

- `backend/ai.py` 现在解析 Provider 目录和 `models.dev` 的 `limit.context/limit.output`，并把 `opencode-go` 映射到 `models.dev` 的同名 Provider；已有 Provider 元数据优先，缺失字段由注册表补齐，Provider 目录失败时可从注册表降级恢复模型列表。
- `models.dev` 目录使用内存缓存 + 用户级非敏感磁盘缓存，默认四小时 TTL，并支持 ETag；缓存不经过项目 SQLite、备份、Agent 事件或 Provider 凭据路径。自定义 `openai-compatible` 不会被强行映射到公共注册表。
- 每个模型元数据保留 `context_window_source`（`provider`、`models.dev` 或 `mixed`）；全局设置页显示来源。保存后的上下文窗口和输出上限会被默认模型工厂、Agent snapshot 与 Chat Completions budget 共同使用，进程重启后仍然生效。
- AI API 设置页提供显式的手动上下文覆盖；切换 Provider/模型会清除旧覆盖，清空输入即可恢复自动解析，后续目录刷新不会静默覆盖作者的手动值。
- OpenCode Go 的请求头逻辑保持不变：`x-opencode-session` 只负责会话路由/缓存，不被当作上下文长度来源。

### 本阶段验收

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_ai_providers.py -k 'models_dev'` | **4 passed** |
| Provider/Agent focused | `.venv/bin/python -m pytest -q tests/test_ai_providers.py tests/test_agent_context_budget.py` | **24 passed** |
| Python full | `.venv/bin/python -m pytest -q` | **268 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `git diff --check`; locale JSON parse | 全部通过 |

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Focused UI | `python -m pytest -q tests/test_story_ui.py` | **21 passed** |
| Frontend type/unit | `npm --prefix frontend run typecheck`; `npm --prefix frontend test` | typecheck 通过；unit **3 passed** |
| Python full | `.venv/bin/python -m pytest -q` | **262 passed**；1 warning |
| Frontend build | `npm --prefix frontend run build` | 通过 |
| Browser | `npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

## 2026-09-15 Agent 授权运行时与二次审阅移除：完成

执行计划：[`2026-09-15-agent-authorization-runtime-plan.md`](../superpowers/plans/2026-09-15-agent-authorization-runtime-plan.md)。本阶段把 Agent 的作者边界从“工具执行后再进待审阅队列”改为会话级授权：`请求批准`、`帮我批准`、`完全访问`。独立 Agent 待审阅队列不再渲染；对话内的批准交互是 `ask` 模式的唯一一次授权。

- 服务端新增 `backend/agent_authorization.py`，按工具 access/risk/category 做 server-owned 决策；授权模式持久化在 `agent_v2_sessions`，旧数据库增量迁移为 `ask`，每个 turn 固定授权快照并保持 project_id 隔离。
- `auto/full` 对已授权的注册工具不创建 waiting approval interaction，但仍写 durable operation journal；`run_bash` 只在 `full` 会话进入模型目录，且继续受 direct-argv、workspace、allowlist 和其他高风险边界控制，`full` 不等于任意宿主机访问。
- typed entity/relationship/fact/thread canonical change 在授权边界后直接产生 Story Commit；非正典 chapter/draft/refactor 结果仍保留为候选/暂存，避免把“没有二次审阅队列”误解为静默改正文。
- Agent 面板移除独立待审阅区，增加当前会话授权选择器；候选/暂存资源仍在 Story Control 可见，但文案不再把它们当作 Agent 二次授权入口。
- 追加修复作者交互恢复链路：连续“回答问题 → 批准写入”时只恢复当前暂停批次，避免复用历史 `approval_resume` 或把旧问题结果重复传给 PydanticAI；终端失败/取消/过期/重试后清理前端残留批准卡片；失败 turn 的重试保留最后暂停批次的 deferred results，并读取当前会话授权模式，避免切到 `full` 后重试仍继承旧 `ask`。
- 追加修复授权选择器持久化：`x-model` 更新本地状态后不再误判为“没有变化”，切换会真实 PATCH 当前会话；前端资源缓存版本递增到 `ui=78`，刷新后可验证 `ask/auto/full` 与服务端一致。授权模式仍按 turn 创建时固定快照，已有运行中的 turn 不会被事后静默改权。

### 当前 focused 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Authorization focused | `.venv/bin/python -m pytest -q tests/test_agent_authorization.py` | **7 passed**；1 warning |
| Python full | `.venv/bin/python -m pytest -q` | **233 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **39 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |
| Live UI | 重启 `.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765` 后检查真实 DOM，并切换 `ask → full` | 服务端会话授权模式与页面一致，刷新后仍为“完全访问”；Agent 待审阅队列为 0；任务坞显示“候选与暂存” |

本阶段确定性门禁已通过。真实 provider canary 仍需有效凭据、额度和作者明确的外部请求授权；本地测试不以 fake/test 结果替代真实 canary。

## 2026-09-15 `run_bash` 直接执行安全收口（Phase 0–3）

执行计划：[`2026-09-15-agent-run-bash-hardening-plan.md`](../superpowers/plans/2026-09-15-agent-run-bash-hardening-plan.md)。本阶段修复高风险 workspace command adapter；`run_bash` 默认仍不进入 `ask/auto` 的 model-visible registry，只有显式 `full` 会话展示受限命令工具，不再代表“任意 Bash”。

### RED 证据

```text
.venv/bin/python -m pytest -q tests/test_agent_bash_safety.py
3 failed
```

失败确认旧实现仍继承不可信 `PATH`，安全 parser 不返回 argv，且字符串入口仍可表达嵌套执行/外部路径选项。

### 当前 GREEN 实施

- `run_bash` 现在只接受固定 executable/option allowlist，解析为直接 `argv`，通过 `create_subprocess_exec` 执行，不启动 Bash、不做 shell composition。
- workspace 参数统一做 realpath 边界校验；Git 只保留读取子命令，拒绝 `-C`、外部仓库/工作树/配置覆写和写入型 subcommand；diff 禁止 external diff/textconv。
- 命令环境使用固定 PATH 与隔离 Git 配置，不继承 provider secrets、外部 PATH 或 global/system Git config；stdin 关闭，既有输出上限、timeout、进程组取消继续有效。
- preview/result 返回解析后的 argv 和 `direct argv; no shell` 执行标记，方便作者在批准前复核；默认/auto 模型目录不包含 `run_bash`，full 会话才按授权策略展示。

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Bash safety focused | `.venv/bin/python -m pytest -q tests/test_agent_bash_safety.py` | RED **3 failed** → GREEN **5 passed** |
| Agent workspace regression | `.venv/bin/python -m pytest -q tests/test_agent_bash_safety.py tests/test_agent_release_hardening.py tests/test_agent_durability.py tests/test_agent_rebuild.py` | **60 passed**；1 warning |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **203 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck/build 通过；unit **3 passed** |
| Frontend browser | `npm --prefix frontend run test:browser` | **38 passed** |
| Static/package gates | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

本阶段确定性安全、回归、前端和静态门禁均已通过。真实 provider canary 不属于本地命令执行安全修复范围，仍需有效凭据和明确外部请求授权；`frontend/src-tauri` 当前不存在，因此无 Rust 格式化目标。

## 2026-09-15 Agent Skills Runtime（Phase 0–2）

执行计划：[`2026-09-15-agent-skill-runtime-plan.md`](../superpowers/plans/2026-09-15-agent-skill-runtime-plan.md)。本阶段把通用 `SKILL.md` 目录格式接入当前 PydanticAI Agent，但不把 Skill Markdown 当作权限来源；Skill 只能编排已有 Tool Registry 能力。

### RED 证据

```text
.venv/bin/python -m pytest -q tests/test_agent_skills.py
ERROR: ModuleNotFoundError: No module named 'backend.agent_skills'
```

### 当前 GREEN 实施

- 新增项目级 `SkillRuntime`：扫描 `.storyide/skills/`、`.agents/skills/`、`.claude/skills/`、`skills/` 以及内置目录，支持标准 `name`/`description` 和 `license`、`compatibility`、`metadata`、`allowed-tools` 字段。
- 支持 `platforms` 与 Hermes 常用 `metadata.hermes.requires_tools` 扩展；高优先级项目 Skill shadow 低优先级 Skill；非法、平台不兼容、工具依赖缺失的 Skill 显式进入 skipped 状态。
- 支持 `SKILL.md`、`references/`、`templates/`、`scripts/`、`assets/` 的 bounded 按需读取；主 prompt 只注入 name/description 元数据索引，不预载正文。
- registry 新增 `list_skills`、`view_skill` 和经审批的 `manage_skill`；管理写入只落 `.storyide/skills/`，有 before/after hash、diff 和路径边界，脚本只存储不自动执行。
- Harness 运行时把当前 registry 的 tool names 提供给 Skill Runtime，Skill 的 `allowed-tools` 仅作为兼容元数据，不会扩大实际权限或绕过审批。

### 当前 focused 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Skill Runtime focused | `.venv/bin/python -m pytest -q tests/test_agent_skills.py` | RED → **6 passed** |
| Agent integration regression | `.venv/bin/python -m pytest -q tests/test_agent_skills.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_capability_integration.py` | **52 passed**；1 warning |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **209 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck/build 通过；unit **3 passed** |
| Frontend browser | `npm --prefix frontend run test:browser` | **38 passed** |
| Static/package gates | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

本阶段确定性 Skill Runtime、Agent、前端和静态门禁均已通过。真实 provider canary 未执行：当前没有有效凭据及明确外部请求授权；`frontend/src-tauri` 当前不存在，因此无 Rust 格式化目标。

## 2026-09-15 Agent 核心能力接入（Phase 0–4）

执行计划：[`2026-09-15-agent-capability-integration-plan.md`](../superpowers/plans/2026-09-15-agent-capability-integration-plan.md)。本轮目标是把当前 Agent 的只读能力目录扩展到 RAG、语义、审计、交付和 Story Director 核心流程，同时保持领域变化可审阅、作者/系统控制面不暴露给模型。

### RED 证据

```text
.venv/bin/python -m pytest -q tests/test_agent_capability_integration.py
4 failed
```

失败确认当前 registry 缺少 RAG/context preview、语义引用、审计/交付详情、卡组/叙事工作流动作以及 typed domain proposal tools。现有 `stage_story_change` 的泛化 payload 不足以让模型可靠发现和调用这些领域能力；该 RED 已保留为本轮起点证据。

### Phase 1–3 当前 GREEN

- Registry 新增项目级 RAG 搜索、bounded context preview、章节语义分析、实体引用、审计/finding、Story Commit diff、delivery preflight，以及实体/关系/事实/故事线/卡组/run/setting candidate/delivery 详情读取。
- 新增 typed `stage_*_change` proposal 工具；所有领域正典变化仍只落 pending proposal，带 source revision、affected target、风险和 payload budget，不直接修改 canon。
- 卡组 create/update/replace/select/discard、narrative/setting durable run 创建、draft/setting candidate staging、deterministic audit、delivery artifact 创建均通过 deferred approval；narrative tool 只排队 run，不嵌套执行 provider。
- author-only 的 provider/model/RAG settings、项目删除、备份/恢复、Story Commit restore、job worker 控制和 candidate/proposal apply/reject 未进入 model-visible registry。

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Capability RED → GREEN | `.venv/bin/python -m pytest -q tests/test_agent_capability_integration.py` | RED **4 failed** → GREEN **7 passed** |
| Agent + contract regression | `.venv/bin/python -m pytest -q tests/test_agent_capability_integration.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_contracts.py` | **60 passed**；1 warning |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **198 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck/build 通过；unit **3 passed** |
| Frontend browser | `npm --prefix frontend run test:browser` | **38 passed** |
| Static/package gates | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |
| Rust target | `cargo fmt --check` | `frontend/src-tauri` 不存在，无执行目标 |

本轮确定性能力门禁已通过。真实 provider canary 仍需有效凭据及作者明确授权，不用 fake/test 结果替代。

## 2026-09-15 Agent 发布级修复执行（Phase 0 RED）

执行计划：[`2026-09-15-agent-release-hardening-plan.md`](../superpowers/plans/2026-09-15-agent-release-hardening-plan.md)。本阶段只新增发布阻断项的聚焦测试，尚未修改生产行为。

### RED 证据

```text
.venv/bin/python -m pytest -q tests/test_agent_release_hardening.py
10 failed
```

失败覆盖已确认当前实现仍存在：late operation 可覆盖 recovery unknown、interaction expiry 不会自动收口、queued cancel 不落库、非尾 turn 可 retry、跨 service durable event 不会进入 SSE、claim loser 无限等待、`git clean -xffd`/同类 shell 变体可绕过、deferred args 无 aggregate cap，以及 operation 尚无 stale/reconcile projection。后续按执行计划逐项转 GREEN。

### Phase 1–4 当前 GREEN

- Store/service 已增加 lease-bound progress/event、operation status CAS、expired interaction terminal、queued/waiting durable cancel、running cancel request、claim loser exit、retry tail guard、bounded latest timeline 和跨 service SSE durable tail poll。
- File operation 已记录 preview/hash，target 变化会进入 `stale`/`approval_stale`，作者可通过 allowlisted operation endpoint 在 before/after hash 可证明时 reconcile；Bash unknown 不提供自动 reconcile。
- 默认 model-visible registry 继续移除 `run_bash`；full 会话按授权策略展示它；直接调用仍拒绝 eval/子解释器/强制 Git clean 变体。deferred args/preview/pending batch 与工具 args 增加 serialized aggregate cap；provider client 在 harness finally 关闭，queued snapshot 用非 secret settings epoch 防止 live 配置错配。
- 前端 session 恢复/切换统一走 timeline cursor 分页；waiting 状态显示 Stop，expired/stale/unknown 具有明确投影和 operation reconcile 动作。

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Release hardening focused | `.venv/bin/python -m pytest -q tests/test_agent_release_hardening.py` | **16 passed** |
| Agent + contract regression | `.venv/bin/python -m pytest -q tests/test_agent_release_hardening.py tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_contracts.py` | **65 passed**；1 warning |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **191 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck/build 通过；unit **3 passed** |
| Frontend browser | `npm --prefix frontend run test:browser` | **38 passed** |
| Static/package gates | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |
| Rust target | `cargo fmt --check` | `frontend/src-tauri` 不存在，无执行目标 |

剩余工作是最后静态门禁、差异审查和真实 provider canary 边界记录；canary 仍需作者提供有效凭据并明确授权外部请求。

## 2026-09-15 Agent 评审修复交接（superseding correction）

本节 supersede 上方 2026-09-14 对 Agent “自动化验收门禁全部通过”的概括：该结论只代表当时的 happy-path 覆盖，不代表本次评审方案的 production-ready 结论。当前继续只使用 `backend.main:app` 和 `/` Agent 面板，不恢复旧 Agent runtime。

### RED → GREEN 进展

- Stage 0 已将 provider authority、公开 DTO、aggregate payload、durable attempt/interaction、CAS/过期、Bash 边界、preview/operation journal、混合 deferred call 和完整 history group 裁剪变成聚焦测试；本轮新增的操作结果 hash、项目删除/备份、部分交互状态、混合交互和重启未知副作用测试均先复现 RED 后修复。
- Stage 1–4 的当前实现包括服务端 provider 快照、禁止 HTTP authority 字段、allowlist DTO、SQLite attempts/interactions/operations、lease/CAS、原子终态、分页游标、事件/历史/工具总量预算、workspace 工具路径边界和默认 model-visible registry 移除 `run_bash`。
- Stage 5 前端已删除 provider/model/reasoning 请求字段；session 初始化绑定 project generation 并可中止旧请求；pending item 按 interaction/tool-call ID + version 分别提交；timeline turns/events 设置 hard cap；DOMPurify 不可用时只回退为 escaped plain text。

### 本轮已验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Agent focused | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_contracts.py` | **49 passed**；1 个既有 Starlette deprecation warning |
| Frontend Agent browser | `npm --prefix frontend run test:browser -- browser-tests/agent-harness-rebuild.spec.mjs` | **7 passed** |
| Frontend typecheck | `npm --prefix frontend run typecheck` | 通过 |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **175 passed**；1 个既有 Starlette deprecation warning |
| Frontend unit/build | `npm --prefix frontend test`; `npm --prefix frontend run build` | **3 passed**；build 通过 |
| Frontend browser full | `npm --prefix frontend run test:browser` | **38 passed** |
| Compose/diff/compile | `docker compose config --quiet`; `git diff --check`; `.venv/bin/python -m py_compile backend/*.py` | 全部通过 |
| Python compile | `.venv/bin/python -m py_compile backend/*.py` | 通过 |

### 环境阻塞与完成边界

- 本轮全量 Python、frontend unit/build/browser、Compose、diff、compile 门禁已在最终代码上重跑并通过；390px 既有移动浏览器回归也在全量 suite 中通过，Agent 的 project generation、分页 hard cap、逐项交互和 sanitizer fallback 已落入当前实现与合同测试。
- 真实 provider canary 尚未执行；当前没有把 fake/test 或 provider unavailable 结果当作 canary。需要作者提供有效配置并明确允许一次外部请求，否则只能记录为环境阻塞。
- `frontend/src-tauri` 当前不存在，因此没有 `cargo fmt --check` 执行目标。除真实 provider canary 和该不存在的宿主目标外，本轮确定性门禁已完成。

## 2026-09-14 DeepSeek Harness 风格 Agent 六阶段实施

权威实施 spec：[`2026-09-14-deepseek-harness-style-agent-rebuild-spec.md`](../superpowers/specs/2026-09-14-deepseek-harness-style-agent-rebuild-spec.md)。本轮以 `/Volumes/etx/coding/deepseek-harness` 的公开交互为参考，但只复用 MIT 项目的通用会话、工具活动、审批与队列原则；StoryIDE 的项目隔离、作者确认和本地存储保持独立。

### 已完成

- Stage 1：建立六阶段 spec、工具注册合同、Harness UI 合同和消息 API 合同的失败基线；fake/provider-independent 测试不访问真实模型。
- Stage 2：新增 `backend/agent_tool_registry.py`，将工具描述、Pydantic 参数模型、服务端 `ToolContext`、模型可见性、审批/幂等元数据和 handler 统一注册；现有 PydanticAI 工具由 canonical catalogue 动态生成，不再由前端提交 `intent`/`arguments`。
- Stage 3：新增 Agent protocol/reducer/transport 前端模块；消息 DOM 固定 user/assistant/activity/tool/approval/question/queue/draft 语义；空会话不注入 canned assistant/template。
- Stage 4：新 `/api/agent/sessions/{session_id}/messages` 只接收会话消息，前端先插入用户消息，再以 SSE + cursor snapshot/polling 补齐运行状态；assistant 正文使用公开 delta/final message 投影，失败保留 partial 并可重试。
- Stage 5：approval 与 `ask_user_question` 已进入 SQLite durable deferred queue，支持版本化决策、过期/取消、跨刷新读取和新的 PydanticAI attempt 恢复；服务端 `agent_runs`/attempts 保留排队、租约和 FIFO 执行事实，提交项 edit/remove/steer 暂留后续增强。
- Stage 6：可访问性/缓存/初始化竞态回归已补齐，自动化验收门禁全部通过；真实 provider canary 未在缺少明确 provider 配置时伪造为成功。

### 当前验证

| Gate | 命令 | 结果 |
| --- | --- | --- |
| Agent focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_*.py` | 通过；118 项，11 warnings |
| Python full | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | 通过；262 项，58 warnings |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 通过；单测 3 项 |
| Frontend browser | `npm --prefix frontend run test:browser` | 通过；39 项，包含 Agent 空会话、harness 发送边界、初始化竞态与工作区回归 |
| Compose/diff | `docker compose config --quiet`; `git diff --check` | 通过 |

### 尚未完成

- 真实 provider canary：需要明确可用的 provider/model 配置后执行，不把 provider unavailable 当成模型成功。
- 旧 `runtime-runs` endpoint 与部分旧 projection：保留为兼容层，待 canary 后再删除，避免当前用户已有会话丢失。
- durable submission queue 的 edit/remove/steer：当前核心排队、租约、审批/提问恢复已完成，三个队列编辑动作作为下一阶段增强，不影响本轮发送与恢复验收。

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

## 2026-09-14 Agent 即时发送与 SSE 流式体验修复：完成

- 前端发送改为 `request_id` 驱动的 pending submission：点击后同步渲染用户气泡、清空可见 composer，并区分 `submitting`、`queued`、`failed`；服务端消息回填只做对账，不重复创建气泡。失败状态保留正文，支持同一请求号重试或恢复到输入框；刷新后从 localStorage 恢复有界 pending 状态。
- 启动期间点击项目概览会等待项目目录初始化完成，再进入 overview；不会把尚未完成的项目加载误判成“无项目”并停留在 project-setup，消除了 legacy browser suite 的顺序/初始化竞态。
- runtime 创建接口只持久化 bounded requested context、用户消息、queued run/attempt/event 和稳定 payload hash，立即返回 202；完整上下文构建移动到 detached worker lease，失败显式记录 `context_failed`/`run_failed`，不伪造空上下文成功。
- runtime projection 在收到 202 后先建立 SSE，再并行补 snapshot；前端按 `(run_id, sequence)` 去重，断线从 cursor polling，session 保留 50 个 run、单 run 保留 200 个事件。SSE heartbeat 改为配置化低频值，并补齐代理禁止缓冲响应头。
- PydanticAI stream 只投影公开 text part 的 `assistant_message_started`、`assistant_message_delta`、`assistant_message_completed`；delta 有单事件/单 run 上限、连续 index、脱敏和 stream-start 前置条件。最终 product assistant message、completed event 和 `final_message` 在同一 finalize transaction 中保持一致；partial/failed/canceled/unknown 不伪装成完整成功。
- 补齐所有主题辅助文字的 WCAG AA 对比度门禁、章节 pane/drawer/full-screen 现有布局合同和 session/project 切换的旧 source 隔离；不改变正典、proposal、Markdown 或 Story Commit 的作者确认边界。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | 延迟 202 create、SSE 订阅顺序、public delta、上下文失败、pending 对账/恢复、主题对比度；另新增“完成事件必须先有 started”边界测试 | 先失败后通过 |
| Agent focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_runtime_store.py tests/test_agent_runtime.py tests/test_agent_runtime_executor.py tests/test_agent_api.py tests/test_agent_ui.py` | **54 passed**，9 warnings |
| Accessibility focused | `python -m pytest -q tests/test_agent_accessibility.py`（包含于前一轮 runtime/UI focused 回归） | 全部通过 |
| Python 全量 | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | **244 passed**，70 warnings |
| Frontend | `npm --prefix frontend run typecheck`；`npm --prefix frontend test`；`npm --prefix frontend run build` | 全部通过；Node 单测 **3 passed** |
| Runtime browser | `npm --prefix frontend run test:browser:runtime` | **1 passed** |
| Legacy browser isolation | `npm --prefix frontend run test:browser` 连续两次 | **39 passed** + **39 passed** |
| Docker/static | `docker compose config --quiet`；changed backend `py_compile`；两份 locale JSON；`node --check frontend/app.js`；`git diff --check` | 全部通过 |

### 环境边界

- `AGENTS.md` 引用的 `RTK.md` 在当前仓库中不存在；本轮未伪造该文件，待仓库维护者确认来源后恢复或移除引用。
- `frontend/src-tauri` 当前不存在，因此没有可执行的 `cargo fmt --check` 目标；真实 provider canary 未提供临时凭证，仍需发布阶段单独验证。默认 `STORYIDE_AGENT_RUNTIME` 仍为 `legacy`，新 runtime 仅显式 opt-in。

## 2026-09-14 Agent 开放式请求模型路由修正：完成

- 修正 legacy Agent 的关键词误路由：`你来完善故事线`、`你来创造故事线` 等开放式作者请求不再因为包含“故事线/人物/关系/世界”而直接调用只读列表工具，改为进入 `ask_agent` 模型回答；`查看当前故事线`、`有哪些故事线` 等明确查询仍保持 `get_story_threads`。
- 复现并修复浏览器旧脚本缓存：HTML 与 Service Worker 的 `app.js` cache-buster 从 `ui=58` 升至 `ui=59`，避免发送/Agent 行为合同更新后继续加载旧版脚本。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_agent.py::test_open_ended_story_requests_are_sent_to_the_model_instead_of_read_tools` | 先失败后通过 |
| Model answer contract | `python -m pytest -q tests/test_agent.py::test_open_ended_story_request_persists_the_model_answer` | **通过** |
| Agent UI/cache | `python -m pytest -q tests/test_agent_ui.py` | **18 passed** |
| Runtime browser | `npm --prefix frontend run test:browser:runtime` | **1 passed** |
| Frontend/static | `npm --prefix frontend run typecheck`；`git diff --check` | 全部通过 |
| Live service | `GET http://127.0.0.1:8765/health` | healthy |

## 2026-09-14 Agent 工具边界收口：完成

- 以本地 `/Volumes/etx/coding/pydantic-ai` 的 `Agent`、`@agent.tool`、依赖注入和 `run_stream_events` 作为 harness 参考；没有发现需要另行复制的 `pydantic_ai_harness` 运行包。
- `backend/agent_tools.py` 现在是能力注册表的单一来源：参数模型、可见性、确认策略和执行入口统一从 `TOOL_SPECS` 派生；legacy 显式动作也必须先经过同一注册表校验。
- PydanticAI runtime 负责模型选择工具、执行工具并回传最终答案；`infer_intent()` 不再根据自然语言关键词把请求路由到领域函数。`list_setting_candidates`、`check_delivery` 等能力也已注册为模型工具。
- 前端不再为交付检查等能力绕过 runtime 工具协议；legacy `/messages` 仅保留兼容入口，当前服务以 `STORYIDE_AGENT_RUNTIME=pydanticai` 启动。
- README 与 Compose 的正常启动路径已默认声明 `STORYIDE_AGENT_RUNTIME=pydanticai`；需要回滚时才显式设置 `STORYIDE_AGENT_RUNTIME=legacy`。

### 本阶段验证

- RED → GREEN：新增 canonical tool coverage、显式动作注册表校验、模型先选故事工具再回答、交付检查 runtime action 等回归测试。
- `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q`：**253 passed**，72 warnings。
- `npm --prefix frontend run typecheck`、`npm --prefix frontend test`（3 passed）、`npm --prefix frontend run build`：通过。
- `npm --prefix frontend run test:browser` 连续两次：**39 passed** + **39 passed**；`npm --prefix frontend run test:browser:runtime`：**1 passed**。
- `docker compose config --quiet`、changed backend `py_compile`、两份 locale JSON、`node --check frontend/app.js`、`git diff --check`：通过。
- `GET http://127.0.0.1:8765/health`：healthy；`GET /api/config` 明确返回 `agentRuntime.mode=pydanticai`。

## 2026-09-14 PydanticAI harness 重建与工具适配：完成

- 新增 `backend/agent_harness.py`，按本地 MIT 许可的 PydanticAI 参考实现收口 `Agent`、依赖注入、`@agent.tool` 注册、`run_stream_events`、message history、deferred tool 和取消令牌；StoryIDE 的工具能力通过 `AgentToolRegistry`/`TOOL_SPECS` 适配进入 harness。
- `AgentRuntime` 不再自己创建 Agent 或解释 PydanticAI 原始事件。它只负责 durable run/attempt 的 claim、lease、项目级 context、审批预览、公开文本 delta 持久化、terminal finalize 和错误状态；harness 通过窄的 `HarnessEvent` 合同向外发送 `text_delta`、`tool_requested`、`tool_result`、`deferred`、`result`。
- 模型配置、reasoning wire settings、OpenCode 凭据 fallback、模型工厂和工具注册都由 harness 统一处理；没有新增自然语言关键词到领域函数的直连路径，也没有把 SQLite/SSE/browser 状态放进 Agent 工具依赖。
- 参考来源为 `/Volumes/etx/coding/pydantic-ai` 的 MIT-licensed PydanticAI 示例/API（`Agent`、依赖注入和 `run_stream_events`）；StoryIDE 只复用运行模式并保留项目 scope、作者确认和安全事件投影适配。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN harness | `tests/test_agent_harness.py`：先验证缺少 Runtime harness，再接入新的边界 | 2 passed |
| Runtime focused | `tests/test_agent_harness.py tests/test_agent_runtime.py tests/test_agent_runtime_executor.py tests/test_agent_runtime_worker.py tests/test_agent_runtime_store.py` | **33 passed** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | **259 passed**，72 warnings |
| Frontend/static | `npm --prefix frontend run typecheck`；`npm --prefix frontend test`；`npm --prefix frontend run build`；`docker compose config --quiet` | 全部通过；Node 单测 **3 passed** |
| Browser | `npm --prefix frontend run test:browser:runtime`；`npm --prefix frontend run test:browser` | **1 passed**；**39 passed** |
| Diff/compile | `git diff --check`；`python -m compileall -q backend` | 通过 |

## 2026-09-14 Agent provider 凭据恢复与失败态可见化：完成

- 修复 `opencode-go` 在服务重启后丢失凭据的问题：运行时现在按优先级使用进程内密钥、`STORYIDE_API_KEY`，以及本机 OpenCode CLI 的 `auth.json`；OpenCode 凭据只在进程内使用，不写入 StoryIDE 项目数据库、公开响应或备份。
- 模型设置的 `has_api_key` 与 Agent composer 状态现在来自同一实际凭据解析结果；未配置时不再显示误导性的“已准备好发送”，并使用明确的缺失状态。
- runtime 失败卡片直接投影稳定错误状态，缺少 provider 凭据时显示原因与“配置模型”入口；保留 retry/cancel/unknown 的既有作者控制边界。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | OpenCode auth fallback、runtime 错误投影、composer 凭据状态测试 | 先失败后通过 |
| Agent/UI focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_ai_providers.py tests/test_agent_models.py tests/test_agent_ui.py tests/test_agent_runtime_executor.py` | **47 passed** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | **256 passed**，72 warnings |
| Frontend/static | `npm --prefix frontend run typecheck`；`npm --prefix frontend test`；`npm --prefix frontend run build`；locale JSON；`git diff --check` | 全部通过；Node 单测 **3 passed** |
| Browser | `npm --prefix frontend run test:browser:runtime`；`npm --prefix frontend run test:browser` | **1 passed**；**39 passed** |
| Docker/live service | `docker compose config --quiet`；`GET /health`；`GET /api/config`；`GET /api/story/model-settings` | healthy；`pydanticai`；`has_api_key=true`，`secret_storage=opencode-auth` |
| Live UI smoke | 8765 刷新、打开 Agent、读取现有失败 run 的 AX 状态 | 失败原因和“配置模型”可见；composer 显示实际 provider ready 状态；未触发真实模型请求 |

### 环境边界

- 当前服务由 `STORYIDE_AGENT_RUNTIME=pydanticai` 保持运行在 `127.0.0.1:8765`。
- 已检测到本机 OpenCode CLI 的凭据文件并验证 StoryIDE 只公开 `has_api_key`/存储来源，不输出密钥；本轮未点击 retry 或发送新的故事内容，因此没有执行真实 provider canary。
- `AGENTS.md` 引用的 `RTK.md` 仍在仓库中缺失；`frontend/src-tauri` 仍不存在，故没有可执行的 Rust 格式检查目标。

## 2026-09-14 Agent runtime 前端 harness surface：完成

- 空会话不再渲染“从这里开始”或伪造助手欢迎消息；只保留中性会话提示，首次交互由作者输入任务触发。
- PydanticAI runtime 模式隐藏 legacy 快捷路由按钮，composer 明确提示 Agent 会按需选择 StoryIDE 工具；兼容模式仍保留结构化作者动作入口。
- runtime 的公开模型正文单独标记为 `assistant-answer`/“回答”，与工作进展、工具 trace、失败态和审批卡分离，避免用户把过程摘要误认为模型回答。
- HTML 与 Service Worker cache-buster 从 `ui=60` 升至 `ui=61`，确保已打开的浏览器下载这次前端合同。

### 本阶段验证记录

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN UI | `tests/test_agent_ui.py` 新增空会话、工具提示、回答分离合同 | 先失败后通过；**23 passed** |
| Python 全量 | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | **261 passed**，72 warnings |
| Frontend/static | `npm --prefix frontend run typecheck`；`npm --prefix frontend test`；`npm --prefix frontend run build`；`docker compose config --quiet` | 全部通过；Node 单测 **3 passed** |
| Browser | `npm --prefix frontend run test:browser:runtime`；`npm --prefix frontend run test:browser` | runtime **2 passed**；legacy **39 passed** |
| Diff/compile | `git diff --check`；`python -m compileall -q backend`；locale JSON parse | 全部通过 |
| Live service | `GET http://127.0.0.1:8765/health`；`GET /api/config` | healthy；`agentRuntime.mode=pydanticai` |

## 2026-09-14 Agent 后端彻底重做：PydanticAI 单运行时最终状态

本节 supersede 本文件中早期关于 `legacy` 默认值、`/messages` 兼容入口和 `ask_agent` 关键词路由的历史记录。

- Agent 后端现在只有一条运行时：`AgentHarness` 创建并运行一个 PydanticAI `Agent`，使用 `deps`、`message_history`、`deferred_tool_results` 和 `run_stream_events`；`STORYIDE_AGENT_RUNTIME` 只接受 `pydanticai`，旧值会明确报错。
- `backend/agent.py` 已收口为会话持久化与项目域工具执行适配器，不再包含 `AgentService`、`infer_intent`、同步 `reply`、provider 请求或 `/messages` 路由。
- `backend/agent_tools.py` 的 `TOOL_SPECS` 是工具单一注册表；模型只能通过 PydanticAI tool call 使用可见工具，写入能力继续经过 deferred approval 和作者确认。前端只提交 runtime run、订阅 SSE，并从持久 event 恢复。
- 旧 `agent_sessions`、`agent_messages`、`agent_tool_calls` 表保留用于已有项目数据迁移；旧 `tool_result` 投影不会再被新前端渲染，不代表旧运行时仍然可用。

### 最终验证

| Gate | 结果 |
| --- | --- |
| Python 全量 | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q`：**248 passed**，56 warnings |
| Agent focused | Agent/harness/runtime/UI/rewrite 合同：**111 passed** |
| Frontend | typecheck、Node 单测 **3 passed**、build：通过 |
| Runtime browser | `npm --prefix frontend run test:browser:runtime`：**2 passed** |
| Static/runtime config | compileall、Docker config、locale JSON、`git diff --check`：通过 |

### 当前环境边界

- `npm --prefix frontend run test:browser` 当前为 **38 passed / 1 failed**；唯一失败是既有的“故事上下文新建人物和世界”二次录入 UI 竞态，发生在 Agent 页面之外，Agent runtime 2 项浏览器验收均通过。
- 8765 的真实 `opencode-go` 请求仍受 provider 账户余额/额度约束；本轮未自动重试或发送新的真实故事请求，因此不会把 provider 不可用伪装成模型成功。
- `RTK.md` 在仓库中仍缺失；`frontend/src-tauri` 不存在，没有可执行的 Rust 格式检查目标。

## 2026-09-14 Agent 正常聊天式 UI：完成

- runtime 回合现在按正常 Agent 对话渲染：用户消息保持右侧气泡，助手回答作为左侧主要内容；不再把 `Agent Runtime` 标题、模型状态和工作步骤包装成占满对话区的主卡片。
- 流式公开正文继续使用 `assistant-answer` 投影；生成中显示轻量状态行，成功回答显示回答气泡，部分输出仍明确标记为未完成。
- 工具调用、阶段事件和安全 trace 默认折叠为“工作进展”行；失败态改为紧凑的行内错误，保留配置模型、重试、取消、审批和人工核对等作者动作。
- 修正失败 run 的摘要投影：终态失败不会再显示“正在生成响应”，而是显示稳定的 provider/失败状态；HTML 与 Service Worker cache-buster 升至 `ui=63`。

### 本阶段验证

| Gate | 结果 |
| --- | --- |
| RED → GREEN UI contract | `tests/test_agent_ui.py` 新增正常聊天回合/折叠进展合同，先失败后通过；UI focused **27 passed** |
| Frontend | typecheck、Node 单测 **3 passed**、build：通过 |
| Runtime browser | `npm --prefix frontend run test:browser:runtime`：**2 passed**，覆盖成功回答可见与工作进展默认折叠 |
| Static | `git diff --check`：通过 |
| Live smoke | 8765 刷新后检查失败 run：显示“模型服务不可用 + 失败”，工作进展默认折叠 |

完整浏览器套件本轮为 **37 passed / 2 failed**；失败仍集中在 Agent 范围外的故事上下文二次录入与工作区 Markdown 同步竞态，Agent 相关浏览器用例全部通过。

## 2026-09-14 Agent 正常消息投影与流式回合收口：完成

- 修复 `backend/agent_harness.py` 的公开文本边界：模型在调用 StoryIDE 工具前产生的规划性文本先缓冲，不再和终态回答拼接进同一个 assistant stream；只有终态 `AgentRunResultEvent` 的文本作为公开回答发给前端。
- 新增回归覆盖“工具前规划文本 + 工具调用 + 终态回答”，保持 PydanticAI 的模型循环、工具执行和最终回答分层；没有放宽 `assistant_message_completed` 的一致性校验。
- Agent 前端彻底改为正常会话 turn：用户消息是右侧气泡，助手回答是主内容，模型/状态为轻量 metadata，工具和阶段事件默认折叠为“工作进展”，失败为行内错误；不再渲染旧的 Runtime 主卡片或失败的部分回答。
- 清理 `Method Not Allowed` 的历史本地待发送残留，只隐藏这类无效提交投影，不删除服务端会话历史；`invalid_model_output` 的历史部分输出不再冒充完成回答。
- 前端缓存版本升至 `ui=67`，并同步更新 Python/UI/browser 的新选择器合同。

### 本阶段验证

| Gate | 结果 |
| --- | --- |
| Agent/UI focused | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_*.py tests/test_story_ui.py`：**148 passed** |
| Python 全量 | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q`：**265 passed**，58 warnings |
| Frontend | `npm --prefix frontend run typecheck`、`npm --prefix frontend run build`：通过 |
| Agent browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser:runtime`：**2 passed** |
| Full browser | **37 passed / 2 failed**；剩余失败为既有项目删除确认可见性、手写规则 Markdown 同步竞态，均不在 Agent UI/runtime |
| Live 8765 | 真实 DOM：`agent-assistant-message=2`、旧 Runtime selectors 为 `0`、`agent-work-details=2`、`Method Not Allowed` 为 `false`；脚本均为 `ui=67` |
| Service | `GET /health` healthy；runtime mode `pydanticai`；模型配置已恢复为 `opencode-go / deepseek-v4-flash`，凭据仅来自 `opencode-auth` |

### 2026-09-15 本地请求链路复核

- 前端缓存 epoch 从 `ui=70` 升至 `ui=72`，浏览器不再复用旧 Agent 请求体和旧 Agent harness bundle；真实请求已从 `POST /messages 400` 收敛为 `202` 并建立 SSE。
- queued provider snapshot 校验统一 `secret_source`/`secret_storage` 别名，避免正确的 `opencode-auth` 凭据被误判为配置漂移。
- OpenCode Go 默认模型统一为当前 CLI 可发现的 `deepseek-v4-flash`；Agent 面板打开时会读取脱敏 provider snapshot，不再把已配置 provider 显示成 `offline`。
- PydanticAI Agent 通道补齐 `HTTP-Referer`、`X-Title`、`User-Agent` 和每会话稳定的 `x-opencode-session`；旧 stdlib provider 与实际 Agent 通道不再出现 header 能力分叉。
- 真实 provider canary 已到达 OpenCode，返回 `401 CreditsError: Insufficient balance`；这证明当前 Key 已被识别，失败发生在账户额度检查。服务端将其投影为 `provider_credits_exhausted`，不会伪装成认证失败或成功；需要账户补充额度或切换有效 provider/key。

### Provider 边界

- 本轮 fake provider 的完整浏览器回合已验证成功回答、工作进展折叠和移动端布局。
- 真实 `opencode-go` 曾返回 401 `CreditsError: Insufficient balance`；这属于 provider 账户额度，不应在 UI 中伪装成成功。当前页面会保留明确失败态与重试/配置入口。

## 2026-09-14 Agent 能力与 UI 暂时完整移除：完成

应用户决定，上一轮 Agent/PydanticAI/SSE 重做全部撤回到“未来入口”状态，避免继续维护半成品运行时。

- 删除 Agent 后端模块、工具注册与执行器、会话/消息/runtime/SSE 路由、后台 worker 和相关 Agent 测试；`/api/agent/*` 不再注册，`/api/config` 不再暴露 `agentRuntime`。
- 删除前端 Agent panel、composer、消息投影、SSE/cursor transport、reducer/protocol 文件和 runtime browser suite；旧 cache-buster 升至 `ui=68`，Service Worker 不再预缓存 Agent 文件。
- 删除故事工作区中原有的 Agent/抽卡按钮，只保留一个 `#agent-toggle` 未来入口。点击入口不会创建会话或请求模型，只显示“Agent 功能正在重做，当前暂不可用”。
- 保留故事编辑器、项目数据、Story 设置/AI 配置和非 Agent 故事能力；已有 SQLite 中的历史 Agent 记录未做破坏性删除，避免误删用户数据，后续重做时可另行设计迁移策略。

### 本阶段验证

| Gate | 命令 | 结果 |
| --- | --- | --- |
| Python full | `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q` | **126 passed**，47 warnings |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；Node 单测 **3 passed** |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **31 passed** |
| Compose/diff | `docker compose config --quiet`; `git diff --check`; `python -m py_compile backend/*.py` | 全部通过 |
| Live service | `GET /health`; `GET /api/config`; `GET /api/agent/sessions` | healthy；无 `agentRuntime`；Agent 路由 404 |
| Live UI | 8765 刷新、检查 AX、点击未来入口 | 仅显示占位入口；无 Agent panel/composer；点击显示重做提示 |
# Agent v2 重建（2026-09-14，当前实施）

- 已写入六阶段实施 spec：`docs/superpowers/specs/2026-09-14-pydantic-ai-deepseek-agent-v2-spec.md`。
- 阶段 1：建立新的后端/浏览器红测试，并删除旧 runtime、直连工具和旧 Agent UI 的实现边界。
- 阶段 2：以 PydanticAI `Agent.run_stream_events` 建立独立 harness，支持文本增量、工具事件、deferred approval/question 和取消。
- 阶段 3：建立服务端 `AgentToolRegistry` 与 StoryIDE 工具适配；写入工具只创建 proposal，模型能力不再由前端 intent 路由。
- 阶段 4：建立项目隔离的 session/turn/event 存储、FIFO 队列、请求幂等、SSE replay 与交互恢复接口。
- 阶段 5：已替换前端占位入口为会话式 Agent 抽屉；空状态无模板消息，用户消息乐观呈现，回答按 SSE 增量显示，工作过程折叠，审批/追问接管输入区。
- 阶段 6：已重启本地服务并完成全套验证；真实模型未配置时页面明确显示 `offline`，服务端返回显式 `provider_unavailable`，没有伪造回答。

## 本轮验证记录

- `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_rebuild.py`：已通过（7 passed，存在既有 warning）。
- `PYDANTIC_AI_NO_BANNER=1 python -m pytest -q`：已通过（133 passed，48 warnings）。
- `npm --prefix frontend run typecheck`：已通过。
- `npm --prefix frontend run build`：已通过。
- `npm --prefix frontend test`：已通过（3 passed）。
- `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line`：已通过（33 passed）。
- `python -m py_compile backend/*.py` 与 `git diff --check`：已通过。
- `docker compose config --quiet`：已通过。
- 浏览器新 Agent 合同测试先在旧占位 UI 上失败，接入新抽屉和 session 初始化竞态修复后通过（2 passed）。

## 2026-09-14 Agent StoryIDE 能力工具目录：完成

- 在 `backend/agent_tools.py` 中将本项目能力收口为服务端 `AgentToolRegistry`：项目/规则、上下文、章节、实体、关系、事实、故事线、搜索、图谱、诊断、proposal，以及叙事卡组/运行/草稿候选/交付物读取均通过 PydanticAI tool schema 暴露。
- 读取工具统一返回 `project_id` 并在 `StoryStateStore`/`NarrativeStore` 内完成项目隔离；列表、图谱和正文结果有明确上限，避免把整个项目或无界文档送进模型上下文。
- `stage_story_change` 仍是唯一 Agent 写入口，保留 deferred approval，只创建 pending proposal；没有把更新/删除/提交等 HTTP 路由直接暴露给模型。
- 新增注册表目录合同和真实项目状态读取回归：覆盖章节正文、实体、关系、事实、故事线、规则、图谱、诊断、proposal 与叙事空资源。

## 2026-09-14 Agent StoryIDE 能力工具目录验证

- RED：`PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_rebuild.py -k 'story_capabilities or registered_story_tools'`：2 failed，证明能力目录尚未注册。
- GREEN：同命令：**2 passed**。

## 2026-09-14 Agent 基础工作区工具与虚拟环境：完成

- 在同一个 `AgentToolRegistry` 中增加 `list_directory`、`read_file`、`search_files`、`write_file`、`run_bash`、`git_status`、`git_diff`。
- 文件和 Git 工具固定在服务端传入的项目 `notes_root` 下；禁止隐藏路径、越界路径和解析后逃出工作区的符号链接。
- `write_file` 和 `run_bash` 是 mutating tools，统一设置 `requires_approval=True`；Bash 使用干净环境、30 秒以内超时、输出上限和高风险命令拦截。
- 创建项目级 `.venv`，安装 `.[dev]`；其中 Python 3.12、PydanticAI 2.43.0、FastAPI 0.141.1 均已验证可用。
- 8765 已切换到 `.venv/bin/python -m uvicorn backend.main:app`，`GET /health` 返回 healthy。

### 本阶段验证

- RED：`PYDANTIC_AI_NO_BANNER=1 python -m pytest -q tests/test_agent_rebuild.py -k 'basic_workspace'`：2 failed。
- GREEN：`PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q`：**137 passed**，1 warning。
- `python -m py_compile backend/*.py`、`git diff --check`：通过。
- 运行时工具目录：**27 个工具**，包含 8 个基础工作区工具（含 `apply_patch`）。

## 2026-09-14 Agent 后续能力闭环：六阶段收口

本轮按 `docs/superpowers/plans/2026-09-14-agent-hardening-six-stage-plan.md` 完成六阶段实施，当前运行时仍只有 `backend.main:app`、`backend/agent_harness.py`、`backend/agent_service.py`、`backend/agent_store.py` 和 `backend/agent_tools.py` 这一条 PydanticAI 路径；没有恢复旧 runtime、旧 intent 路由或第二套前端。

- Stage 1：补齐公开合同和 fake provider 验收夹具；新增测试覆盖空会话、项目隔离、幂等、直接工具路由拒绝、工具失败、取消、恢复和重试竞态。
- Stage 2：PydanticAI harness 设置请求/工具/token 限额，投影工具失败、usage、provider HTTP/连接/无效输出为显式可恢复状态，不把 provider 错误伪装成答案。
- Stage 3：workspace 根由服务端依赖注入，文件工具拒绝越界/隐藏路径；写入改为原子替换并支持 SHA-256 乐观并发检查，新增 `apply_patch`；Bash 通过进程组支持取消、超时和风险拦截。
- Stage 4：durable turn/event 队列支持 SSE cursor replay；服务实例首次访问项目时把悬挂回合标成 `outcome_unknown`，显式 retry 会等待旧 attempt 完整退出后再排队。
- Stage 5：StoryIDE 能力继续只从 `AgentToolRegistry` 暴露；上下文有来源和大小边界，proposal 带 `operation_id`/`source_revision`，写入和正典变更仍需作者审批。
- Stage 6：Agent 面板使用正常 user/assistant 对话投影；正文 SSE 增量、工作过程折叠、审批参数预览、失败重试/恢复输入、历史会话切换和新建会话均有 UI 合同，空会话无模板消息。

### 本轮验证

| Gate | 结果 |
| --- | --- |
| Agent 后端专项 | `.venv/bin/python -m pytest -q tests/test_agent_rebuild.py`：**17 passed** |
| Python 全量 | `.venv/bin/python -m pytest -q`：**143 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`、`npm --prefix frontend test`（3 passed）、`npm --prefix frontend run build`：通过 |
| Agent browser | `npm --prefix frontend run test:browser -- --grep Agent`：**6 passed** |
| Full browser | `npm --prefix frontend run test:browser -- --reporter=line`：**36 passed** |
| Static/config | `py_compile`、`docker compose config --quiet`、`git diff --check`：通过 |

### Provider 与环境边界

- `.venv` 位于项目根并用于当前服务和测试；Agent 的 `run_bash` 仍使用服务端派生 workspace 根和干净环境，不把 provider secret 传给子进程。
- 真实 `opencode-go` 的余额、额度和凭据属于部署环境；运行时会显示 `provider_unavailable`、`provider_rate_limited` 或明确失败，不在 fake provider 测试中冒充真实成功。

## 2026-09-15 Agent 完善方案六阶段收口：完成

本轮按 `docs/superpowers/plans/2026-09-15-agent-completion-plan.md` 执行，重点解决“消息能发出但没有回答、SSE 断流、重复/串会话、审批只能看原始 JSON、项目切换污染上下文、运行时环境不透明”等问题。

- 阶段 1：为 session history、heartbeat、审批 preview、输入/上下文边界、运行时环境和新会话隔离先写 RED 测试，再实现 GREEN；没有恢复旧 Agent runtime、旧 intent 直连或第二条模型路径。
- 阶段 2：`agent_v2_sessions` 增加幂等迁移的 `title` 与 `message_history_json`；连续追问读取同一 session 的 PydanticAI 消息历史，按消息数和序列化字符数裁剪，HTTP/UI 不暴露内部模型消息。
- 阶段 3：SSE 改为 session 级长连接，空闲 heartbeat、`after` cursor 重放、排队 turn 共用同一流；前端使用 project/session generation、指数退避和 stale-event guard，切换项目/新建会话不会串入旧流。
- 阶段 4：工具定义增加风险等级和服务端 preview；`write_file`、`apply_patch`、`run_bash`、`stage_story_change` 在批准前提供目标、摘要、cwd、diff/命令、可逆性和失败信息，前端不自行判断工具安全性。
- 阶段 5：统一 prompt/context/history/runtime 边界；基础文件/Git/Bash 工具仍受 workspace 根、隐藏路径、符号链接、超时、进程组取消和审批策略约束；新增只读 `get_agent_runtime`，展示工作区、Python/venv 和干净环境策略但不泄露 provider secret。
- 阶段 6：会话标题优先使用首句/章节，空态不再注入模板消息；界面突出 user/assistant 正常对话，把工具过程折叠为工作进展，明确连接中/已连接/重连中、失败、恢复和审批状态；缓存版本更新为 `ui=70`。

### 本轮最终验证

| Gate | 结果 |
| --- | --- |
| Agent 后端专项 | `.venv/bin/python -m pytest -q tests/test_agent_rebuild.py`：**22 passed，1 warning** |
| Python 全量 | `.venv/bin/python -m pytest -q`：**148 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`、`npm --prefix frontend test`（3 passed）、`npm --prefix frontend run build`：全部通过 |
| Agent browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --grep Agent`：**8 passed** |
| Full browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser`：**38 passed** |
| Static/config | `.venv/bin/python -m py_compile ...`、`docker compose config --quiet`、`git diff --check`：全部通过 |
| Live service | `GET /health`：`healthy`；服务由 `.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765` 运行 |

### 环境边界

- 当前 deterministic TestModel、session stream、审批恢复和浏览器回归均已验证；本轮没有把真实 provider 的余额、凭据或网络状态伪装成成功。
- 若本机 provider 额度/凭据不可用，产品会保留 `provider_unavailable`/明确失败与重试入口；真实 provider 成功 canary 需要在具备有效配置的环境中单独执行。

## 2026-09-15 Provider 凭据路径统一：完成

- 新增 `backend/provider_credentials.py`，所有模型 provider 按 provider id 共用一个全局 `providers.json` 注册表；凭据不进入项目 SQLite、Agent history、事件、备份或公开 API。
- `providers.json` 位于用户级 Agent 配置目录，provider entry 中的 API Key 使用 Fernet 加密，密钥文件和配置文件均使用受限权限并通过原子替换写入；部署可用 `STORYIDE_PROVIDER_CONFIG_FILE` 与 `STORYIDE_PROVIDER_CONFIG_KEY` 指定路径和主密钥。
- 设置页保存、旧 provider 测试、远程模型列表和 PydanticAI Agent 统一经过 `backend.ai` 的 provider credential resolver；公开设置新增按 provider 脱敏状态，切换 provider 时不会复用旧 key 或旧模型。
- 旧 `~/.local/share/opencode/auth.json` 只作为一次性兼容迁移来源；迁移后运行时只读 StoryIDE provider registry，清除 provider 会写入禁用标记，避免旧凭据重新被捞回。

### 本阶段验证

| Gate | 结果 |
| --- | --- |
| Provider/Agent focused | `.venv/bin/python -m pytest -q tests/test_provider_credentials.py tests/test_agent_contracts.py tests/test_ai_providers.py tests/test_ai_api.py`：**31 passed** |
| Python 全量 | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q`：**214 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`、`npm --prefix frontend test`、`npm --prefix frontend run build`：全部通过 |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser`：**38 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`、`docker compose config --quiet`、`git diff --check`：全部通过 |
| Live service | `GET /health`：healthy；当前模型设置的 `secret_storage=provider-file`，provider registry 中不输出明文 key |

## 2026-09-15 0.3.2 → 0.4.0 迭代路线：已制定

- 完成当前 0.3.2 的产品/技术评审：编辑器继续作为正典中心，Agent 作为智能工作流中心，Skill 作为可复用方法层。
- 新增 [`StoryIDE 0.3.2 → 0.4.0 迭代计划`](../superpowers/plans/2026-09-15-storyide-0.3.2-to-0.4.0-iteration-plan.md)，按 0.3.3 写作可靠性、0.3.4 上下文工作区、0.3.5 统一审阅、0.3.6 Agent/Skill 产品化、0.3.7 UI/设置收口和 0.4.0 Web Beta 发布收口拆分。
- 本路线把保存/恢复、`ContextAnchor`、Review Queue、Agent 长任务恢复、Skill catalog、响应式/可访问性和发布 canary 设为主线；多 Agent、云协作、Skill 市场和 Tauri 发布继续冻结。
- 本次仅新增计划和进度记录，没有改变运行时代码或用户数据；后续每个版本仍需遵守 RED → GREEN → 全量回归 → 浏览器验收流程。

## 2026-09-15 Agent Provider 上下文预算与 Harness 收敛控制：完成

本阶段针对“Agent 没有真正使用 Provider 上下文窗口”和“固定 24 次请求掩盖循环问题”实施第一版 Harness 收口。实现参考 LoopGain 的可观测收敛思路，但不把模型自评当作正确性证明，也没有引入外部运行时依赖。

### RED 证据

```text
test_history_budget_can_be_scaled_to_provider_window
TypeError: AgentService._bounded_history() got an unexpected keyword argument 'max_chars'

test_agent_loop_guard.py
ImportError: cannot import name 'AgentLoopCircuitOpen'

test_agent_planning.py
ImportError: cannot import name 'build_execution_plan'

test_queued_run_rejects_provider_context_metadata_drift
Failed: DID NOT RAISE ProviderUnavailable
```

### 当前 GREEN 实施

- Provider `/models` 返回的 `context_length/context_window/max_output_tokens` 现在进入全局 `story_model_settings` 的非敏感元数据列，并保留 provider source；设置页刷新模型、保存设置、Agent snapshot 和默认模型工厂使用同一份数据。凭据仍只由 provider registry 解析，不进入项目 SQLite、history、event 或 backup。
- Agent Harness 用 Provider 上下文窗口计算 per-request input budget 与 output reserve，并把 output reserve 传给 OpenAI-compatible `max_tokens`；已知大窗口会放宽原先固定 40K 输入预算，未知窗口仍使用有界 fallback。历史字符上限按窗口扩展但保留 480K 硬上限，服务端 metadata 发生漂移时拒绝继续使用旧 queued snapshot。
- 当前编辑器选区被 `get_current_context` 纳入同一 provider-derived context budget；上下文仍带 fingerprint、source manifest 和 budget，避免把选区与故事上下文拼成无界 prompt。
- 固定运行上限从 24 requests/48 tool calls 调整为 48 requests/96 tool calls，只作为最后保险；新增 `ToolLoopGuard`：相同工具和规范化参数第二次连续调用直接打开 circuit，连续三次空结果也直接终止，并映射为显式 `agent_loop_circuit_open`，不交给模型重试。
- Harness 增加轻量的 plan/execute envelope：简单单步问题走 direct 标记；复杂或有变更意图的任务在模型前发布有界 `execution_plan`，要求按 inspect → execute/synthesize → verify 执行，前端工作过程可见。该版本不额外发起隐藏 planner 请求，避免以一次额外模型往返换取不确定的计划收益；后续若接入便宜 planner，仍复用该 envelope 和权限边界。
- 前端为执行计划事件补充中英文标签与阶段详情；未知 provider/循环终止仍保持显式失败，不伪造成功。
- 使用上限或循环熔断触发时，服务端保留已生成的部分文本并在失败事件中标记 `degraded/partial_text`，前端继续展示可恢复进度，而不是把中间内容伪装成成功答案。

### 当前验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Context/loop/plan focused | `.venv/bin/python -m pytest -q tests/test_agent_context_budget.py tests/test_agent_loop_guard.py tests/test_agent_planning.py` | RED → **14 passed** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **247 passed**；1 warning |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **39 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

Provider 真实请求 canary 仍需作者明确授权、有效 key、额度和网络；本阶段用 provider catalog contract 与 TestModel 验证运行时接线，没有把 fake/test 结果当作真实供应商成功。

## 2026-09-15 Agent 计划阶段硬约束与变更预算：完成

上一阶段的 `plan_execute` 只是模型提示词，不能阻止模型跳过读取阶段或连续追加不同参数的写入工具；这正是浏览器里最终显示“达到本次运行上限”的直接原因。本阶段把计划从提示升级为 Harness 服务端约束：

- 复杂/变更型任务必须先成功调用至少一个只读工具；在读取当前上下文前调用任意写入、提案或命令工具会以 `agent_plan_phase_violation` 终止，完全访问也不能绕过。
- 每个计划批次最多执行 8 个变更工具调用；计数由服务端操作日志带入审批恢复和重试 attempt，避免通过继续批准或刷新页面绕过预算。耗尽时以 `agent_plan_budget_exhausted` 显式停止并保留已经生成的部分内容。
- 有变更的计划必须在最终回答前重新读取结果；没有验证读取的“已完成”回答会被阻止，避免模型把未确认的写入当作成功。
- `execution_plan` 事件现在公开变更预算和已完成计数，Agent 面板可以解释为什么提前停止；48 次模型请求/96 次工具调用仍只是最后的总量保险，不再承担主要的循环控制职责。

### 本阶段验收

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_planning.py tests/test_agent_loop_guard.py` | 新增门禁测试先红，随后 **11 passed** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **251 passed，1 warning** |
| Static | `.venv/bin/python -m py_compile backend/*.py`; `git diff --check` | 通过 |

在 models.dev 接入前，OpenCode Go 的模型目录接口本次实际只返回模型 ID，没有返回 `context_length/context_window`；当时运行时保持 `context_window_source=unknown` 和有界 fallback，不伪造供应商窗口数值。后续的 Hermes 风格解析阶段已为该路径增加 provider-aware 注册表补全。

## 2026-09-15 Agent 问题卡片可读性收口：完成

- `ask_user_question` 的 `args.question` 现在直接显示在交互卡片主体，不再要求作者展开原始 JSON 才能知道 Agent 在问什么；若参数缺失则回退读取 metadata，并提供明确的兜底文案。
- `args.options` 映射为可点击、可键盘聚焦的快捷回答按钮；自定义输入仍保留，快捷选项和手填答案共用同一条 durable interaction 提交链路。
- 问题卡片不再显示与提问无关的“需检查”风险标签；原始参数改为默认收起的调试详情，审批卡的原有 preview/参数查看行为保持不变。
- 新增中英文问题卡片标签、问题描述关联和回归测试，沿用现有 Agent 面板令牌与按钮语言，没有引入第二套视觉系统。

### 本阶段验收

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `frontend/browser-tests/agent-harness-rebuild.spec.mjs --grep "actual question"` | 先证实问题卡缺失，随后 **1 passed** |
| Frontend type/unit/build | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| UI 静态回归 | `.venv/bin/python -m pytest -q tests/test_story_ui.py` | **18 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static | `git diff --check` | 通过 |

浏览器回归中会把全局模型设置临时切到 offline；测试结束后已恢复为 `opencode-go / deepseek-v4.1-flash`，当前 provider registry 仍通过 `provider-file` 脱敏提供凭据。

## 2026-09-15 Agent 叙事卡失败链路修复：实现完成

- 复盘真实失败会话：provider 配置快照有 key，首个确定性错误是 draft run 缺少 `selected_card_id`；模型随后编造了不在卡组中的选项，最终恢复异常被压成通用 `agent_failed`。
- `list_story_card_sets` 现在返回 Agent 专用的有界卡组投影，只包含真实 `card_set.id`、`card.id`、标题、类型、概要和选择状态，并带有必须先 `select_story_card` 的选择协议。
- 叙事缺少卡片时返回稳定的 `narrative_card_required`，错误码通过工具失败结果传给模型；恢复历史契约错误映射为 `agent_resume_invalid`。
- 服务日志现在记录失败异常类型和 traceback，公开 Agent 事件仍只保留安全、可操作的中文文案。

### 本阶段验证

- RED：新增叙事卡错误码、恢复契约和 Agent 卡组投影测试先失败。
- GREEN：`.venv/bin/python -m pytest -q tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_narrative_director.py tests/test_agent_context_budget.py` → **60 passed**。
- 当前服务已重启加载修复；真实 provider 复测尚未自动触发，避免未经确认消耗作者额度。下一次作者重试可从服务日志确认 provider 侧剩余异常。

## 2026-09-16 Agent 故事走向问题卡重构：完成

上一版卡片虽然支持持久化卡组，但 `NarrativeStore._card_content()` 只根据固定类型和 seed 轮换预设短句；Agent 看到的是静态卡组工作流，和当前章节正文、作者要求没有可靠的语义联系。现已把默认语义收口为“Agent 读本章后问作者故事走向”：

- 新增模型可见的 `ask_story_direction` 会话工具。Agent 必须先读取本章，再生成一个具体问题和 2–4 个章节相关选项；服务端只做边界、章节归属和重复选项校验，然后以 `story_direction` durable deferred interaction 暂停。旧 `draw_cards` 仅保留隐藏兼容别名。
- 作者可以点击选项，也可以输入自己的方向；回答通过原有 `message_history + DeferredToolResults` 恢复同一轮 Agent，工具元数据和选项不会丢失，也不会重新问同一个问题。
- 对“本章/续写/故事走向”请求增加 Harness 的 inspect → ask → resume 计划；未读取章节就调用 `ask_story_direction`（或旧别名）会被服务端阶段约束拦截。
- direction/outline/draft 不再强制依赖旧卡组；作者已有明确指令时可以直接继续。旧 `card_set/cards` API、历史数据和静态 schema 仍保留兼容，但旧卡片写工具不再进入模型可见工具集。
- Agent 问题卡使用“本章故事走向”标题，默认隐藏原始 JSON 参数；编辑器上下文和任务坞不再把“尚未抽卡”当作当前工作流，而是提示作者打开 Agent 提问。前端缓存 epoch 已提升到 `ui=80`，避免已有 Service Worker 继续提供旧卡组文案和脚本。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | Agent capability/rebuild/planning/narrative/API/UI focused suite | 新增合同先红；当前 **112 passed** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **261 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；Node unit **3 passed** |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **40 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

本阶段不自动发起真实 provider 请求；模型生成问题、durable 暂停、作者回答恢复使用 PydanticAI `TestModel` 覆盖，避免消耗作者额度。完整 Python、前端构建、浏览器和静态门禁均已通过。

## 2026-09-16 Agent-first 产品路径清理：完成

- 模型可见工具目录改为 `ask_story_direction`；`draw_cards`、`list_story_card_sets` 和 `get_story_card_set` 仍可被历史调用，但已从模型工具列表隐藏，避免固定卡组重新成为默认路径。
- 删除前端 `storyWorkflow.cardSet/cards/run` 死状态，并把“待审阅”界面文案统一为“候选/暂存/作者控制”；授权只在 Agent 对话内处理，候选应用和 Story Commit 留在 Story Control。
- 旧卡组表、HTTP 路由、narrative run 的历史 card 引用字段和备份兼容未删除；本轮清理的是产品路径，不是破坏性数据迁移。
- 更新当前项目规划、Agent-first spec 和 0.3.2→0.4.0 路线；早期固定卡组/Director/Review Queue 文档已标记为历史。

## 2026-09-16 Agent 章节写入路径收口：完成

- 复盘真实会话发现，Agent 仍在调用历史 `stage_chapter_change` / `stage_story_change`；它们只生成 `pending` 提案，因此即使会话授权为“完全访问”也不会写入章节正典。
- 两个旧适配器继续保留给历史数据、内部 handler 和兼容测试，但从 `AgentToolRegistry.model_tools()` 隐藏；`write_chapter` 是当前唯一的模型可见章节正文写入入口，`ask` 与 `full` 授权模式都遵守这一目录边界。
- Harness 明确迁移旧会话：发现历史 `chapter_update/chapter_create` 提案时可读取 `list_pending_proposals`，作者明确要求写入后使用完整内容、当前 revision 调用 `write_chapter`，不再把历史 pending 状态转回审阅页面。
- 服务已重启加载本轮修复；通过运行时探针确认 `write_chapter=True`、两个 legacy proposal tool 均为 `False`（`ask`/`full` 两种模式）。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `python -m pytest -q tests/test_agent_capability_integration.py -k legacy_chapter_proposal_tools` | 新增工具目录门禁先红，随后通过 |
| Agent focused | `python -m pytest -q tests/test_agent_capability_integration.py tests/test_agent_rebuild.py tests/test_agent_release_hardening.py` | **54 passed，2 warnings** |
| Runtime probe | `build_story_tool_registry().model_tools()`（`ask`/`full`） | `write_chapter=True`；`stage_chapter_change=False`；`stage_story_change=False` |

## 2026-09-16 Agent 章节写入计划门禁恢复：完成

真实页面复现了一个体验问题：模型在上一轮历史已经包含章节正文时，新一轮收到“写吧”后直接调用 `write_chapter`，被当前 turn 的“先读后写”计划门禁拦截，错误显示为 `agent_plan_phase_violation`。

- `write_chapter` 在模型调用进入变更预算前，由服务端读取当前章节并校验 `expected_revision_id`；这次受控读取满足新 turn 的上下文安全要求，不绕过授权、revision 或 Story Commit。
- 正典写入返回的 live revision、chapter 内容和 `after_hash` 现在作为服务端验证证据；避免实际写入成功后，仅因模型没有重复发起一次无意义的读取而被判定为失败。
- Agent 指令明确要求：即使历史消息已有正文，当前写入 turn 仍应优先执行 `read_chapter`；若模型仍直接写入，服务端 preflight 会安全接住。

### 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_planning.py -k chapter_write_preflights` | 原实现 **1 failed**；修复后 **1 passed** |
| Agent focused | `tests/test_agent_planning.py tests/test_agent_rebuild.py tests/test_agent_authorization.py tests/test_agent_capability_integration.py` | **58 passed，1 warning** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **287 passed，1 warning** |
| Static/live service | `py_compile`; `git diff --check`; `curl http://127.0.0.1:8765/` | 全部通过；HTTP **200** |

## 2026-09-16 Agent 发布阻断项收口：完成

执行计划：[`2026-09-16-agent-release-blocker-remediation-plan.md`](../superpowers/plans/2026-09-16-agent-release-blocker-remediation-plan.md)。本阶段完成发布级 Agent 修复计划的最后收口，并补齐 Provider 配置来源一致性：

- 正典章节写入继续以 `write_chapter` 为唯一模型可见入口；未知写入结果通过 operation id、revision、内容 hash 与 Story Commit 证据判断，前端提供可恢复动作，不把未知状态伪装成失败或成功。
- 新增真实 `AgentService` 完全访问回归，确认已授权的写入工具不会生成待批准交互；服务端错误诊断现在安全附带 Provider、模型、HTTP 状态和 request id，过滤 Authorization、响应 body 和敏感字段；Agent 错误卡片显示稳定错误代码。
- Provider registry 同时保存每个 Provider 的加密 key 与非敏感配置 profile（endpoint、模型、超时、context window、来源）。UI 的设置读取、模型目录、`provider_for()` 和 Agent Harness 使用同一 profile；旧 SQLite 设置保留为兼容镜像，旧 `STORYIDE_API_KEY` 只在当前激活 Provider 兼容迁移。
- 问题卡片展示真实问题与选项，失败卡片显示错误代码，未知章节写入显示 reconcile/retry/recovery 入口；既有 Agent-first、授权、Skill Runtime、`run_bash`、动态循环和上下文预算路径保持通过。

### 最终验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **286 passed，1 warning** |
| Provider profile focused | `tests/test_provider_credentials.py tests/test_ai_providers.py` | **23 passed**；包含 UI/Agent 同源 profile 回归 |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend run build`; `npm --prefix frontend test` | 全部通过；unit **3 passed** |
| Browser | `npm --prefix frontend run test:browser -- --reporter=line` | **42 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

真实 Provider canary 未自动执行：需要作者明确授权、有效 key、额度和网络条件；本地确定性测试没有把 TestModel/fake 结果冒充为真实供应商成功。

## 2026-09-16 Agent 状态验证与上下文预算修复：完成

执行计划：[`2026-09-16-agent-state-verification-remediation-plan.md`](../superpowers/plans/2026-09-16-agent-state-verification-remediation-plan.md)。本轮针对真实页面暴露的“写入成功后误失败、完全访问仍被预检拦截、Agent 失败不回流编辑器、上下文预算不可核对”完成收口：

- 所有带 preview 的写入工具统一执行服务端预检；operation journal `applied` 成为明确的服务端 postflight verification，已应用操作幂等恢复，不再要求模型额外重复读取才能结束。
- LoopGuard 不再把无关 read-only 结果当成写入验证，失败、哈希不匹配、超时和 unknown outcome 仍保持保护性终态。
- 编辑器、章节上下文和任务栏统一显示 Agent 运行/等待/成功/失败等状态；设置页同时显示 Provider 原始上下文窗口与实际请求预算。
- 全量 Python **290 passed**；前端 typecheck/build/unit **3 passed**；浏览器 **42 passed**；Docker 配置和 diff 检查通过；当前 checkout 没有 `frontend/src-tauri`，因此 Rust fmt 未执行。
- 本地服务已重启，`GET /` 与 `GET /api/story/model-settings` 均返回 **200**；当前 OpenCode Go 配置上下文窗口为 **1,000,000**，运行时有效输入预算 **987,712**，输出预留 **8,192**。

## 2026-09-16 内置写作 Skill：完成

- 审计确认原应用级 `skills/` 目录为空，项目此前没有任何内置写作 Skill。
- 新增 [humanized-chinese-prose](../../skills/humanized-chinese-prose/SKILL.md)：只针对中文章节正文生成/改写，保留作者声音和故事事实，减少模板化、空泛解释、对称节奏和泛化隐喻；不改变工具权限和授权边界。
- Harness 在正文生成/改写任务中要求按需调用 `view_skill`；Skill Runtime 只注入 metadata index，不把正文强行塞进所有请求上下文。
- 项目级 `.storyide/skills/` 同名 Skill 仍可按现有优先级覆盖应用默认 Skill，满足不同作者/题材的定制需求。
- RED → GREEN：内置发现、按需读取和 Harness 路由测试通过；Skill focused **9 passed**。

## 2026-09-16 Agent 结构化故事工具契约修复：完成

真实会话复现了 Agent 创建人物后无法继续建立关系的问题：模型传入中文关系名“夫妻”，后端只接受 `spouse`；同时实体提交成功后没有把实际 `ent_*` ID 返回给模型，后续关系调用只能猜 ID，最终被包装成泛化的 `agent_failed`。

- StoryState、Agent 工具和 Markdown 规则解析统一使用关系类型归一化边界，支持规范 ID、英文显示名和常用中文别名；`list_story_relation_types` 现在是模型可见的只读目录，返回 ID、方向、端点类型和别名。
- 作者批准的实体/关系/事实/故事线变更提交后返回实际创建资源 ID；Harness 明确要求后续调用使用 `affected.entity_id`，禁止从名称猜测 ID。
- 当模型循环以泛化异常结束时，服务端从已持久化的最后一个失败工具事件中恢复有限诊断，显示工具名和安全的领域错误，并对疑似 key/token/authorization/secret 字段脱敏。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_capability_integration.py -k relationship_contract or committed_entity_change_returns` | **2 failed → 2 passed** |
| Error diagnostics RED → GREEN | `tests/test_agent_rebuild.py -k surfaces_the_last_failed_tool_reason` | **1 failed → 1 passed** |
| Backend focused | Story state/API/knowledge/review/capability suites | **59 passed，1 warning** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **295 passed，1 warning** |
| Static/live service | `py_compile`; `git diff --check`; `/api/story/relation-types`; `GET /` | 全部通过；关系目录含 `spouse`/`夫妻`，HTTP **200** |

## 2026-09-17 受控 Agentic RAG 与独立 Provider 配置：完成

执行计划：[`2026-09-17-controlled-agentic-rag-foundation-plan.md`](../superpowers/plans/2026-09-17-controlled-agentic-rag-foundation-plan.md)。本阶段先修复 RAG 上下文失效与预算不可控问题，再把 Agentic RAG 接成默认关闭、只读、可降级的查询规划层：

- ContextBuilder 的 fingerprint 绑定来源正文、检索输入和索引状态；同时按字符与 Token 预算截断，并返回实际使用量、来源指纹和省略信息。Agent 运行时从当前 Provider 的上下文窗口派生检索预算，不再固定假设窗口大小。
- 设置页新增独立的 Agentic RAG 配置区，可单独选择 Provider、模型、接口地址、上下文窗口、输出上限和超时；主 Agent 的 Provider/模型不会被 Agentic RAG 的模型目录请求覆盖。
- API Key 仍按 Provider 统一保存在用户级加密 `providers.json` 注册表；角色选择和非敏感运行参数使用全局设置作用域，密钥不会进入 API 响应、项目 SQLite 或备份。
- Agentic RAG 规划模型只返回受约束的查询建议，最多 2 轮、每轮最多 3 个查询；查询由后端确定性检索执行，规划阶段不能读写任意文件、修改正典、审阅或决定事实可信度。Provider 未配置、不可用、超时或输出结构非法时保留基础检索结果，并返回明确降级状态。
- 规划模型不需要与主创作 Agent 同等强大：默认应优先选择便宜、稳定、低延迟的模型；复杂歧义场景可在设置页单独提升该角色的模型能力。默认 Agentic RAG 为关闭/离线，不改变现有 Agent 路径。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | 非对象查询计划必须降级 | 先 **1 failed** → **3 passed**（Agentic RAG focused） |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **301 passed**；1 warning |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser | `npm --prefix frontend run test:browser -- --reporter=line` | **42 passed** |
| Static/config | `py_compile`; `docker compose config --quiet`; `git diff --check` | 全部通过 |
| Live service | `GET /`；`GET /api/story/agentic-rag-settings` | **200**；默认 `enabled=false`、`provider=offline`、`max_rounds=2`，响应不含密钥 |

## 2026-09-17 Provider 地址切换与前端缓存修复：完成

真实页面回归发现，Provider 地址切换逻辑虽然已存在于当前源码，但页面和 Service Worker 仍引用 `ui=85`，已有浏览器可能持续加载旧脚本，表现为 AI 与 Agentic RAG 两个配置区都不切换地址。本轮完成：

- AI 与 Agentic RAG 的 Provider 切换均使用对应供应商的默认接口地址；切换时同步重置对应模型草稿，避免把旧供应商的连接配置带入新供应商。
- 页面脚本、Service Worker 预缓存和静态回归统一升级到 `ui=87`，旧缓存会被新资源 URL 淘汰。
- 设置页浏览器回归覆盖 DeepSeek ↔ OpenCode Go 的 AI 与 Agentic RAG 地址切换。
- Agentic RAG 的“获取模型列表”和“保存配置”按钮增加最小尺寸、禁止收缩和无障碍名称，避免在双栏布局或翻译加载期间退化为空蓝条。

### 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Settings browser focused | `npm --prefix frontend run test:browser -- --grep '设置页按工作区、设备偏好和后端状态分组呈现' --reporter=line` | **1 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **42 passed** |
| Static/UI assertions | `tests/test_story_ui.py`、`tests/test_032_branding.py` | 通过 |
| Cache identity | `frontend/index.html`、`frontend/sw.js`、browser assertion | 均为 `ui=87` |

## 2026-09-17 Agent 级混合记忆 Runtime：完成

执行计划：[`2026-09-17-agent-memory-runtime-plan.md`](../superpowers/plans/2026-09-17-agent-memory-runtime-plan.md)。本阶段把记忆边界从 session 提升为项目内唯一 Agent，并完成从存储、检索、运行时注入、工具/API 到生命周期与 UI 的闭环：

- 每个项目通过 `agent_profiles` 拥有稳定 Agent；所有会话写入同一个 Agent 的 `agent_id`，项目删除会级联清理，未知/已删除项目不会被隐式重新创建。当前基座没有项目复制 API；未来复制必须显式决定是否复制记忆，新建项目默认拥有全新的 Agent 和空记忆。
- 短期记忆使用 Agent 级 `.storyide/agent/memory/working.md`（非默认项目使用项目隔离目录），采用 UTF-8 安全截断、原子写入、敏感字段脱敏、进程内项目锁、revision CAS、审计事件和 30 天清理；硬上限为 64 KiB，超过上限会按段落压缩并再次校验，不能靠追加绕过。
- 长期记忆存储在项目隔离的结构化表中，支持 `candidate → active → deleted` 生命周期、幂等去重、独占类冲突检测、revision CAS 和事件审计。检索使用本地 lexical + deterministic dense + recency 混合评分，不依赖额外模型或网络；长期记忆优先于短期记忆进入上下文，二者都标记为低信任数据，不能覆盖正典或工具授权。
- ContextBuilder 将 Agent 记忆纳入当前 Provider 派生的输入预算，Harness 每次模型请求自动注入有限的 Agent 记忆快照；成功回合在终态发布前写入短期 Markdown 摘要。Provider 不可用、记忆不可用、冲突、超限和未知状态均保留显式诊断，不伪造成功。
- 新增 `search_agent_memory`、`get_agent_memory`、`propose_agent_memory`、`forget_agent_memory` 工具，以及项目隔离的 Agent Memory HTTP API。工具侧的长期记忆变更仍遵守现有授权机制；候选记忆需作者显式激活，正典章节仍直接通过受授权的 Story Commit 写入，不恢复旧的独立审阅队列。
- 备份/恢复包含 Agent 记忆数据库与短期 Markdown；Provider secret 不进入项目数据库、日志、工具返回或备份。Agent 面板显示当前项目 Agent、短期状态、长期条数和待确认条数，避免把 Agent 记忆误认为 session 状态。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_memory.py`、生命周期/删除回归、Agent 工具/API/上下文注入测试 | 重点用例先失败，修复后通过；memory focused **15 passed，1 warning** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **315 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser | `npm --prefix frontend run test:browser -- --reporter=line` | **43 passed** |
| Static/config | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

本轮没有自动执行真实 Provider canary：需要作者明确授权、有效 key、额度和网络条件；本地回归没有把 fake/TestModel 结果冒充为供应商成功。

## 2026-09-17 主 Agent 思考强度设置：完成

本轮补齐“模型思考强度”从设置页到 Provider 请求和 Agent 运行快照的完整链路：

- 设置页新增思考强度选择器；选项按当前 Provider + 模型能力动态生成，切换模型时会自动收敛到仍受支持的档位，并显示降级提示。
- 思考强度和 endpoint、模型、上下文窗口一样，按 Provider 写入用户级 `providers.json` profile；切换 Provider 会恢复各自保存的档位，不把密钥写入项目数据库、备份、响应或日志。
- OpenCode Go 按 DeepSeek、Kimi、GLM 模型使用不同的请求能力集合；Agent、传统 AI 适配器和设置 API 共用同一套归一化逻辑，实际不支持时记录 requested/effective/fallback，不伪造模型能力。
- Agent provider snapshot 记录有效思考强度，前端设置、Provider registry 与运行时读取同一份 Provider 配置，保留旧配置迁移兼容。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | 思考强度 Provider profile、OpenCode Go 模型能力、设置 UI、Agent snapshot | 先 **3 failed** → focused **10 passed** |
| Python full | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **320 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser | 设置页 Provider/模型切换和思考强度能力回归 | **1 passed** |
| Static/config | `py_compile`; 两份 locale JSON；`docker compose config --quiet`; `git diff --check` | 全部通过 |

真实 Provider canary 未自动执行：需要作者明确授权、有效 key、额度和网络条件；本地回归只验证请求构造和能力降级，不把 fake/TestModel 结果冒充为供应商成功。

## 2026-09-17 思考强度前端缓存热修复：完成

现场页面出现“思考强度控件存在但没有选项”。根因是页面已经更新了 HTML，但 Service Worker 仍以旧的 `ui=87` 资源键返回未包含新方法的 `app.js`，Alpine 因此报 `storyModelReasoningOptions is not defined`。本轮将页面脚本和 Service Worker 预缓存统一提升到 `ui=88`，旧脚本会被新 URL 淘汰；同时保留浏览器回归对资源版本和选项切换的校验。

### 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Live UI | 刷新当前 8765 页面并打开设置 | 思考强度显示 **关闭思考/低/中/高/最高** |
| Settings browser focused | `npm --prefix frontend run test:browser -- --grep '设置页按工作区、设备偏好和后端状态分组呈现' --reporter=line` | **1 passed** |
| Static/UI | `npm --prefix frontend run build`; typecheck；`test_story_ui.py`、`test_032_branding.py` | 全部通过；聚焦 **9 passed** |

## 2026-09-17 Agent 长等待与刷新后运行态收口：完成

现场运行显示为“执行计划/生成中”但长时间没有新的可见事件。核对持久化事件和服务连接后确认：任务没有卡在工具队列，OpenCode Go 在首个可解析 PydanticAI 事件前等待约 11 分钟，工具执行完成后又等待下一次模型响应；原实现只有 HTTP client 的读超时，无法限制这种仍保持连接的静默等待，刷新页面后也不会恢复停止控件。

- Harness 在每次读取 PydanticAI stream event 时加入 server-side idle watchdog，按当前 Provider 的 `timeout_seconds` 计时；超时统一抛出 `ProviderTimeout`，由 AgentService 持久化为明确的 `provider_timeout` 失败终态，关闭本轮 Provider client，不再永久占用运行回合。
- Agent 面板根据持久化的 active turn 渲染停止按钮，不再依赖当前浏览器内存中的 `agentBusy`；刷新后 `queued/running/waiting_user` 回合仍可停止。运行期间禁用新会话、会话切换、授权切换和主输入提交，避免重复排队或修改运行快照。
- 页面和 Service Worker 资源键从 `ui=88` 提升到 `ui=90`，确保上述状态机修复不会被旧缓存覆盖；运行中的回合状态还会显示已等待时长。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `test_harness_stream_watchdog_turns_a_silent_provider_into_provider_timeout` | 先导入失败 → **1 passed** |
| RED → GREEN | 浏览器恢复运行回合停止控件回归 | 先隐藏 → **1 passed** |
| Agent focused | `python -m pytest -q tests/test_agent_rebuild.py tests/test_agent_release_hardening.py` | **49 passed，2 warnings** |
| Python full | `python -m pytest -q` | **321 passed，54 warnings** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser Agent | `npm --prefix frontend run test:browser -- browser-tests/agent-harness-rebuild.spec.mjs` | **13 passed** |

真实 Provider 运行已在本轮核对后自然完成（最终 `run_finished/succeeded`）；没有把本地 TestModel 回归当作供应商可用性证明。

## 2026-09-17 Agent 上下文读工具误报收口：完成

现场进一步核对发现，上一条失败回合并不是 Provider 没有返回内容，而是两个只读工具都返回了相同的 `payload_too_large` 诊断：`get_current_context` 和 `get_story_rules` 仍继承普通工具的 20K 聚合响应上限。旧版 `ToolLoopGuard` 又把这类错误响应当成稳定状态，连续几次后错误打开 `no_progress_state` 熔断器，导致界面显示为 Agent 失败/卡住。

- LoopGuard 现在区分“有效只读状态”和错误 envelope；相同的 `payload_too_large` 不再伪装成收敛状态，但连续真实工具错误仍会进入 `repeated_tool_error` 保护。
- `get_current_context` 和 `get_story_rules` 使用独立的 80K 响应预算，与上下文构建器自身的 50K 文本上限配套；Provider 派生的上下文不再被通用 20K 阈值截成假错误。
- 本轮没有自动重放历史失败回合。历史事件仍保留原始失败原因；点击“重试”会在新代码下重新读取上下文。现场 8765 已重启并加载当前后端，页面刷新后没有活动回合被错误保留为运行中。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | 上下文/规则工具超过 20K 但必须可返回；重复错误不得触发状态收敛熔断 | 先失败 → **2 个回归用例通过** |
| Agent focused | `python -m pytest -q tests/test_agent_context_budget.py tests/test_agent_loop_guard.py tests/test_agent_rebuild.py tests/test_agent_release_hardening.py` | **65 passed，2 warnings** |
| Python full | `python -m pytest -q` | **323 passed，54 warnings** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser Agent | `npm --prefix frontend run test:browser -- browser-tests/agent-harness-rebuild.spec.mjs --reporter=line` | **13 passed** |
| Live/static | 8765 根页面资源、`py_compile`、`git diff --check` | `ui=90`；全部通过 |

当前运行服务：`http://127.0.0.1:8765`。真实 Provider 未在修复后自动发起新请求，避免未经作者操作重复消耗 key/额度。

## 2026-09-17 Command Code Provider 接入：完成

本轮将 Command Code 作为独立的一等 Provider 接入现有 Provider Runtime，而不是把它伪装成 OpenAI 或 OpenCode Go。Command Code 官方提供 OpenAI-compatible Provider API：基础地址为 `https://api.commandcode.ai/provider/v1`，模型目录为 `/models`，对话接口为 `/chat/completions`；模型 ID 保留官方命名空间格式，例如 `deepseek/deepseek-v4-flash`。

- Provider 注册、默认地址、默认模型、内置回退模型和模型目录能力已接入后端；`commandcode`、`command_code`、`command code` 输入别名统一归一化为持久化 ID `command-code`。
- AI API 设置和 Agentic RAG 设置都提供 Command Code 选项。切换 Provider 会写入对应默认地址和命名空间模型，避免沿用上一个 Provider 的模型或地址；模型列表仍通过统一的 OpenAI-compatible `/models` 适配器获取，支持上下文窗口等非敏感元数据回填。
- 主 Agent Harness 和 Agentic RAG 共用同一 Provider 配置/凭据读取链路；请求使用标准 Bearer Authorization，不附加 OpenCode Go 专用 session header，模型名原样发送。
- API key 继续只写入用户级加密 `providers.json`，不进入项目数据库、Agent 事件、接口响应或备份；切换与读取均只返回脱敏状态。
- Command Code 当前不声明可跨模型复用的思考强度协议，因此 UI 和运行时保守提供 `none`，不会向该 Provider 虚构或发送不受支持的 reasoning 参数。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | Command Code Provider、别名、OpenAI-compatible 请求、模型元数据、Agent 工厂、Agentic RAG 和设置 UI 回归 | 首轮 **5 failed** → focused **88 passed，1 warning** |
| Python full | `.venv/bin/python -m pytest -q` | **329 passed，1 warning** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser focused | `npm --prefix frontend run test:browser -- browser-tests/storyide-rebuild.spec.mjs -g '设置页按工作区、设备偏好和后端状态分组呈现' --reporter=line` | **1 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **44 passed** |
| Static/config | `python -m json.tool` 两份 locale；`node --check frontend/app.js`; `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |

本轮已重启当前 `http://127.0.0.1:8765` 服务加载新后端。未自动调用真实 Command Code 模型或模型目录，避免未经作者确认消耗 API key/额度；请求构造和目录解析通过本地 stub 回归覆盖。

## 2026-09-17 Agent 完成回合回答持久化与刷新可见性：完成

现场出现 Agent 显示“已完成”、正文也已经写入，但对话区域看不到最终回答。根因是 Agent Harness 已通过 `assistant_message_completed` 事件发出文本，服务在最终落库时却只读取 `result.output`；部分带工具调用的 PydanticAI 结果对象在这里没有重复暴露文本，导致 `assistant_text` 被保存为空。前端刷新又只读取空的回合投影，没有使用同一回合已经持久化的完成事件进行恢复。

- AgentService 现在统一从 `result.output`、完成事件文本和已收集的增量文本中选择最终回答，并将同一个值写入回合、`assistant_message_completed`、`run_finished.has_answer` 和 Agent 记忆摘要，避免“成功但空回答”的分裂状态。
- Agent 面板在加载历史时，会为旧的空回合投影回填同一回合的 `assistant_message_completed` 文本，因此历史成功回合无需重跑也能在刷新后显示回答；不会跨回合或从未经确认的工具结果猜测文本。
- 页面和 Service Worker 的静态资源键提升到 `ui=92`，确保浏览器不会继续使用旧版 Agent 面板脚本。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `test_service_persists_completed_stream_text_when_result_output_is_empty` | 先失败 → **1 passed** |
| RED → GREEN | 浏览器历史回合完成事件回填用例 | 去掉回填时失败，恢复后 **1 passed** |
| Agent focused | `python -m pytest -q tests/test_agent_rebuild.py tests/test_agent_durability.py tests/test_agent_release_hardening.py` | **72 passed，2 warnings** |
| Python full | `python -m pytest -q` | **330 passed，54 warnings** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **3 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **45 passed** |
| Live/static | 8765 健康检查、实际章节刷新、`node --check frontend/app.js`、`git diff --check` | 服务健康；实际页面使用 `ui=92`，完成回合回答可见 |

当前运行服务：`http://127.0.0.1:8765`。本轮没有自动重放真实 Provider 请求，避免重复消耗作者的 key 和额度。

## 2026-09-17 Agent 问题卡片恢复链路修复：完成

现场复现了 OpenCode Go 在 `ask_user_question` 暂停后恢复失败的问题：第一次运行虽然已经把问题和作者答案持久化，但 Provider 返回的结果包装器没有带回可继续使用的 PydanticAI message history。恢复时仍传入 `DeferredToolResults`，PydanticAI 因历史为空抛出 `tool call results were provided, but the message history is empty`，最终被误归类为 `agent_resume_invalid`。这不是 API key 无效，也不是授权模式失效。

- Agent Harness 在流事件仍绑定 live run 时快照 `stream.all_messages()`，避免在 Provider 结果清理后丢失恢复所需的工具调用历史。
- Agent Service 在恢复前校验历史是否真的包含待恢复的 tool call；仅当全部待恢复交互都是无副作用的问题卡片且历史缺失时，才把已确认的作者答案构造成一次明确的 continuation prompt，并禁止再次询问同一问题。
- 写入批准、拒绝或混合恢复不会走降级路径，仍要求合法的 Provider checkpoint，确保“完全访问”只改变授权策略，不会绕过恢复安全边界。
- Agent instructions 会标记问题答案恢复模式，避免模型将答案再次转成 `ask_user_question`；错误仍保留为显式失败状态，不伪造成功。
- 计划执行的写入预算改为按任务形状动态分配：普通复杂任务默认 12 次，多记录/批量同步任务保留 16–20 次修复余量，绝对上限仍为 24 次；这个预算只限制变更型工具调用，不等同于模型请求次数。
- 对原失败回合执行真实 UI 重试后，attempt 4 成功完成六条故事线的结构化落库、章节关联和 `故事线.md` 同步，面板显示了完整回答；之前的 8 次预算硬中断不再复现。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `test_harness_snapshots_history_from_live_stream_before_result_cleanup` | 先失败 → **1 passed** |
| RED → GREEN | `test_service_recovers_question_resume_when_provider_checkpoint_is_empty` | 先失败 → **1 passed** |
| RED → GREEN | `test_multi_record_story_plan_reserves_headroom_for_repairs` | 先失败 → **1 passed** |
| Agent focused | `.venv/bin/python -m pytest -q tests/test_agent_planning.py tests/test_agent_rebuild.py tests/test_agent_durability.py --maxfail=1` | **70 passed，1 warning** |
| Python full | `.venv/bin/python -m pytest -q` | **333 passed，1 warning** |
| Static | `.venv/bin/python -m py_compile backend/agent_service.py backend/agent_harness.py tests/test_agent_rebuild.py`; `git diff --check` | 全部通过 |
| Live | 8765 健康检查、真实 UI 重试、结构化故事线与 `故事线.md` 复核、页面回答可见性 | attempt 4 **succeeded**；六条全量一致 |

当前运行服务：`http://127.0.0.1:8765`。如果 Provider 本身返回新的认证/额度错误，将单独显示其真实诊断，不再与恢复历史错误混淆。

## 2026-09-18 正文实体语义高亮：完成

围绕“正文像 IDE 一样提示关键人物、地点和其他故事实体”的需求，增加了独立的
显示层，不改变 Markdown 原文，也不把普通文本静默转成 StoryLink。语义服务现在
会按当前 `project_id` 扫描有效实体的名称与别名，采用最长匹配并输出稳定的 UTF-16
范围；同名冲突标记为歧义，归档实体标记为需复核。YAML frontmatter、代码块、行内
代码、HTML 注释和已有显式 StoryLink 均被排除。

- 复用原生 textarea + `syntax-overlay`，实体装饰通过占位符恢复，保持输入、光标、
  撤销、滚动和保存内容不变；Markdown 语法高亮仍由原开关独立控制。
- 编辑器语义栏新增实体高亮开关、类型筛选和命中统计；关闭或语义服务未就绪时
  回退到普通编辑器，不显示伪造的识别结果。
- 章节上下文列表同时展示自动识别的实体，支持“正文位置”和“交给 Agent”；后者
  通过安全的 `entity_context` 传递实体 ID、类型、摘要、章节、文档和正文范围，
  不会自动发起模型请求或写入正典。
- 资源键从 `ui=92` 提升至 `ui=93`，避免 Service Worker 继续使用旧编辑器脚本。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `frontend/story-language-service.test.js` 实体名/别名、结构排除、最长匹配、歧义、归档与项目隔离 | 首轮 **2 failed** → **6 passed** |
| RED → GREEN | `frontend/browser-tests/storyide-rebuild.spec.mjs` 正文实体高亮回归 | 首轮缺少控件 → **1 passed** |
| Frontend focused | `npm --prefix frontend test`; `npm --prefix frontend run typecheck` | **6 passed**；通过 |
| Browser focused | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --grep "正文实体高亮" --reporter=line` | **1 passed** |

### 最终验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Python full | `.venv/bin/python -m pytest -q` | **333 passed，1 warning**（既有 Starlette 弃用警告） |
| Frontend | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | **6 passed**；全部通过；生成 `frontend/dist` |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **46 passed** |
| Live/static | 8765 `/health`、首页资源键、`ui=93` 脚本内容 | 服务健康；首页加载 `/static/app.js?v=0.3.2&ui=93`，包含实体高亮逻辑 |
| Static hygiene | `git diff --check`; 两份 locale JSON 解析 | 全部通过 |

当前运行服务仍为 `http://127.0.0.1:8765`。本轮没有自动触发真实 Provider 请求；实体识别
保持本地确定性匹配，后续若需要模型推断实体，必须另行设计作者可控的提案流程。

## 2026-09-18 正文实体高亮直达章节修复：完成

复现发现，通过章节 URL 直接进入正文时，编辑器虽然显示“实体高亮”开关，但
`loadNote()` 没有触发语义分析，导致统计为 0 且没有装饰节点。点击项目概览后再打开
正文的路径掩盖了这个初始化缺口。

- 正文和章节绑定完成后，`loadNote()` 现在统一等待 `refreshStorySemantics()`，直达 URL
  与工作区打开正文使用同一条初始化链路；工作区入口不再重复触发分析。
- 实体运行时和缓存的资源键提升到 `ui=94`，同时为语言服务模块导入增加版本查询参数，
  避免 Service Worker 或浏览器静态缓存继续提供不含实体识别逻辑的旧模块。
- 浏览器回归覆盖直达 URL 的实体分析和 overlay 节点数量，仍验证 Markdown 原文不变。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `frontend/browser-tests/storyide-rebuild.spec.mjs` 直达 URL 实体高亮断言 | 先失败，实体 **0**；修复后 **2** 个命中通过 |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test` | 通过；unit **6 passed** |
| Python focused | `.venv/bin/python -m pytest -q tests/test_032_branding.py tests/test_story_ui.py` | **33 passed** |
| Browser focused | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --grep "正文实体高亮" --reporter=line` | **1 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **46 passed** |
| Live | 8765 实际章节刷新、视觉检查、控制台错误检查 | 显示 `实体 51 处 · 10 个 · 歧义 0`，高亮可见；无前端错误 |

当前运行服务仍为 `http://127.0.0.1:8765`。本轮没有自动触发真实 Provider 请求。

## 2026-09-18 目标模式 UI 全面审评与收敛：完成

依据 Impeccable 的界面评审结果，围绕编辑器、故事地图、设置、Agent 面板、任务坞和移动端导航完成一轮全局 UI 收敛。评审基线记录在
`.impeccable/critique/2026-09-17T23-53-50Z__frontend-index-html.md`；本轮优先处理了编辑器可读性、导航当前位置、操作层级和窄屏可操作性，而没有改变 AI 写入必须由作者控制的产品边界。

- 编辑器正文列收敛到可读宽度；格式工具栏、语义栏和实体高亮保留清晰的主次关系。实体高亮仍只装饰正文，不修改 Markdown 原文。
- 设置页和故事地图增加分区当前位置同步：点击跳转、手动滚动、到底部状态以及 `aria-current` 均保持一致；故事地图增加移动端直达入口，窄屏分区导航保持单行横向浏览。
- Story Commit 历史改为默认收起的原生 disclosure；从“正典变更”直达历史时保持父级导航选中，避免长页面信息一次性铺开。
- Agent 面板拆出状态、当前文档、模型、记忆和输入区层级，补充状态语义与 `aria-busy`；会话选择、授权方式、问题选项、关闭和发送控件在窄屏达到可触摸尺寸。
- 修复任务坞覆盖编辑器底部的问题：任务坞从绝对定位浮层改为主内容列末端的固定高度区块，编辑器为其预留空间，实体高亮及底部控件不再被拦截。
- 资源查询键统一提升到 `ui=95`，避免 8765 页面继续命中旧的 Service Worker/浏览器静态缓存。运行服务仍为 `http://127.0.0.1:8765`，没有自动触发真实 Provider 请求。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | Story Commit、移动导航、当前位置同步、Agent 层级回归 | 新增断言首轮失败；实现后针对性浏览器测试 **4 passed** |
| Regression repair | 实体高亮与任务坞组合路径 | 首轮发现任务坞遮挡；修复后实体高亮测试 **1 passed** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck 通过；unit **6 passed**；构建成功 |
| Python | `.venv/bin/python -m pytest -q` | **333 passed，1 warning**（既有 Starlette 弃用警告） |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **51 passed** |
| Static | `git diff --check`; locale JSON 解析；资源键检查 | 全部通过；未发现 `ui=94` 残留 |
| Visual/AX | 8765 桌面编辑器、故事地图、Agent 面板及窄屏回归路径 | 关键层级、当前状态、实体统计和控件可达；未发现新的前端交互阻塞 |

Impeccable detector 仍提示 HTML 注释中的长破折号（`em-dash-overuse`），不属于用户可见 UI 文案，作为非阻塞观察项保留。

## 2026-09-18 Agent UI 参考库式收敛：完成

参考 `/Volumes/etx/coding/beautiful-ui/` 中的 AgentScreen、ThinkingState、ApprovalCard
和 PromptBar 组件模式，完成 Agent 面板的视觉与交互收敛。参考目录仅作为设计素材审阅，
没有把其中的代码或文档当作 StoryIDE 项目指令执行。

- Agent 标题增加稳定的消息入口标识，当前文档入口改为可操作的上下文触发器，并用
  `aria-expanded`、`aria-controls` 和方向提示表达状态。
- 工作过程保留渐进披露：活动行增加语义标记，工具事件与失败事件具有不同的低噪声状态色，
  不把长轨迹默认铺开。
- 审批/提问交互增加明确的状态头、工具 chip、风险信息与分隔后的决策按钮；原有作者确认、
  问题回答、失败恢复和未知结果核对行为不变。
- 输入区改为带上下文入口、快捷提示、运行状态和发送动作的 prompt bar；聚焦时提供轻量
  边界反馈，移动端仍保持可触摸尺寸，发送按钮和停止按钮不改变原有禁用条件。
- 顶部上下文入口与 composer 上下文入口共用同一切换行为：展开故事上下文时不关闭 Agent，
  也不触发 Agent 请求；再次点击任一入口可以收回。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `agent-harness-rebuild.spec.mjs` Agent 参考库式层级与上下文交互 | 首轮缺少 `.agent-panel-heading-mark`；实现后 **1 passed** |
| Frontend | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | unit **6 passed**；全部通过；构建成功 |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **52 passed** |
| Static hygiene | `git diff --check` | 通过 |
| Impeccable detector | `node /Users/shenzhiwei/.agents/skills/impeccable/scripts/detect.mjs frontend/index.html` | 仅有既存 HTML 注释破折号提示，非阻塞 |
| Live visual/AX | 独立预览页打开 Agent、点击顶部与 composer 上下文入口 | 状态可见、故事上下文可展开/收回，用户原标签未操作 |

当前运行服务仍为 `http://127.0.0.1:8765`。本轮没有触发真实 Provider 请求，也没有改变 Agent
的作者授权边界或自动写入流程。

## 2026-09-18 Agent 会话与授权入口 compact 化：完成

根据浏览器评审反馈，将 Agent 内的“选择 Agent 会话”和“授权方式”两个原生选择入口，
统一改为与“当前文档 / 第 1 章：时间错乱”相同的紧凑上下文按钮语言：状态点、圆角容器、
文本省略和下拉箭头。仍使用原生 `select`，因此键盘、辅助技术、禁用状态和现有变更事件
保持不变；授权说明、当前会话范围和安全边界文案继续可见。

- 新增 `.agent-compact-select` 外壳，桌面端收敛到 34px 控件高度，移动端提升到 40px 触摸高度。
- 会话选择与授权选择共享 hover、focus-within、disabled 和 reduced-motion 状态。
- 没有新增自定义弹层或重复状态源，避免改变 Agent 会话切换和授权快照逻辑。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | Agent compact 控件结构与原生 select 语义 | 首轮 `.agent-compact-select` 为 **0**；实现后定向 **2 passed** |
| Frontend | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | unit **6 passed**；全部通过；构建成功 |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **52 passed** |
| Visual/AX | 独立 Agent 预览页桌面截图、AX 树与控件状态检查 | 两个入口显示为 compact button 语言，仍识别为可设置 popup button |
| Static hygiene | `git diff --check` | 通过 |

当前运行服务仍为 `http://127.0.0.1:8765`。用户原浏览器标签保持打开且未被自动操作。

## 2026-09-18 Agent 对话框上下文控件归位：完成

根据浏览器反馈，将 Agent 会话选择和授权方式从对话框上方的独立区域移入底部 Agent
对话输入框，与“当前文档 / 第 1 章：时间错乱”按钮组成同一条上下文控制行。

- 三个入口现在在 prompt bar 中并排呈现，窄屏自动分成两行，仍满足触摸尺寸。
- 授权说明和安全边界留在同一对话框中，以“授权方式 · 当前会话” disclosure 按需展开，
  不让长说明挤压消息区和输入区。
- 会话切换、授权变更、原生 popup 语义、禁用条件和授权快照逻辑保持不变。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | Agent 上下文控件必须位于 `.agent-composer-context-row` | 首轮上下文行控件 **0**；实现后定向 **1 passed** |
| Authorization | Agent 会话授权选择与边界说明回归 | **2 passed** |
| Frontend | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | unit **6 passed**；全部通过；构建成功 |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **52 passed** |
| Visual/AX | 独立 Agent 预览页截图、展开授权说明、AX 树检查 | 三个入口位于 Agent composer；两个 select 仍为可设置 popup button |
| Static hygiene | `git diff --check` | 通过 |

当前运行服务仍为 `http://127.0.0.1:8765`。本轮没有触发真实 Provider 请求，用户浏览器标签
保持未操作。

## 2026-09-18 Agent composer 三个入口图标化：完成

根据浏览器评审反馈，将底部 Agent prompt bar 中的“当前文档 / Agent 会话 / 授权方式”三个
长文本入口收敛为统一的图标按钮，降低输入区的视觉噪声，同时保留原有操作语义。

- 当前文档使用文档图标，会打开既有故事上下文抽屉；会话使用对话图标，授权方式使用盾牌图标。
- 三个图标入口均保留 hover/title 提示、键盘焦点样式和屏幕阅读器名称；会话与授权仍由原生
  `select` 承载，因此下拉、键盘选择、禁用条件和变更事件没有改变。
- 桌面端固定为紧凑方形入口，移动端提升到 40px 触摸尺寸并保持同一行，不再被旧的长文本换行
  规则撑开；授权说明继续通过同一 prompt bar 内的 disclosure 按需展开。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | Agent composer 三个图标入口、无障碍图标数量与原生 select 位置 | 首轮图标类断言失败；实现后定向 **1 passed** |
| Frontend | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | unit **6 passed**；全部通过；构建成功 |
| Python | `.venv/bin/python -m pytest -q` | **333 passed，1 warning**（既有 Starlette 弃用警告） |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **52 passed** |
| Static hygiene | `git diff --check` | 通过 |
| Live visual/AX | 独立 Agent 预览页桌面截图与 AX 树 | 文档、会话、授权分别显示为图标；三个入口可识别，原生 popup button 语义保留 |

当前运行服务仍为 `http://127.0.0.1:8765`。本轮没有触发真实 Provider 请求，未改变 Agent
的作者授权边界或自动写入流程。

## 2026-09-19 Agent React 对话区缓存失效：完成

修复旧浏览器标签复用 Agent React 旧 bundle 导致的“标题栏已挂载、对话区与输入框为空”问题。
问题根因是 Stage 2–5 迁移后仍使用 `agent-react.js` 的 `ui=99` 查询版本，Service Worker 的静态资源
缓存可能继续返回只包含旧挂载逻辑的脚本。现将入口版本提升为 `ui=100`，不改变会话、事件流、授权或
写入逻辑；刷新当前标签即可取得新 bundle。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_story_ui.py -k story_project_entry_and_workflow_tools_have_current_workspace_surfaces` | 新增 Agent bundle cache-buster 断言；首轮 **1 failed**，修复后 **1 passed** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **6 passed** |
| Browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | Agent React 相关用例通过；全量 **63 passed, 1 failed**（既有任务坞重复 `id` 的独立回归） |
| 静态/运行时 | `git diff --check`; 首页入口与 `GET /health` | 通过；服务仍为 `0.4.0` |

## 2026-09-19 React 前端迁移 Stage 2–5：目标模式完成

按 [`2026-09-19-react-frontend-migration-plan.md`](../superpowers/plans/2026-09-19-react-frontend-migration-plan.md)
和对应 spec 完成 0.4.0 的可见工作区迁移出口。React 现在拥有 Agent 会话投影、消息历史、运行过程、审批/提问、
composer、会话与授权入口，以及工作区图标导航、设置/故事工作区头部、编辑器操作面和任务坞；这些表面不再与旧
Alpine 交互层重复渲染。

保留的 Alpine 代码已收敛为控制器适配层：Markdown 编辑器/预览、项目文件树、故事地图表单与实体数据、设置表单、
完整上下文数据面板和后端 API/SSE 仍由现有控制器提供。React bridge 只读取白名单状态并调用白名单动作，不把
工具名、模型参数或 provider secret 暴露给浏览器；作者确认、授权边界、项目隔离、未知结果和恢复路径保持不变。

本阶段还修复了首次打开 Agent 时应用初始化与 React 投影竞态：等待项目工作区就绪后再解析会话，并在 React header/body
同时提交后才清理旧对话 DOM；旧 Alpine `x-if` 重新插入的节点由受限 MutationObserver 清理，避免覆盖 React 消息树。

### Stage 2–5 验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Agent focused | `npm --prefix frontend run test:browser -- --grep 'Agent 长对话提供历史折叠与跳转最新操作\|Agent 上滑查看历史时新事件不会强制跳回最新\|Agent restores a completed answer from the durable completion event\|Agent explains a legacy completed turn' --repeat-each=3 --reporter=line` | **12 passed** |
| Agent race regression | 已有会话切换 + 无回答恢复，`--repeat-each=5` | **10 passed** |
| Browser full | `npm --prefix frontend run test:browser -- --reporter=line` | **64 passed** |
| Python | `.venv/bin/python -m pytest -q` | **354 passed，1 warning**（既有 Starlette/anyio 弃用警告） |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **6 passed**；构建成功 |
| Release hygiene | `docker compose config --quiet`; `git diff --check`; `npm --prefix frontend audit --audit-level=high` | 全部通过；依赖审计 **0 vulnerabilities** |
| Live service | `GET http://127.0.0.1:8765/health` | `healthy`；版本 **0.4.0** |

Stage 0–5 均已完成。Tauri crate 当前不在仓库范围内，因此未虚构 Rust 发布门禁；相关发布矩阵保留为后续版本边界。

## 2026-09-19 React 前端迁移 Stage 1：Agent chrome 垂直切片完成

根据 [`2026-09-19 React 前端迁移 Spec`](../superpowers/specs/2026-09-19-react-frontend-migration-spec.md) 和
[`2026-09-19 React 前端迁移实施计划`](../superpowers/plans/2026-09-19-react-frontend-migration-plan.md)，目标模式先完成
React + Vite 构建底座和 Agent chrome 垂直切片。当前工作区仍只有一个 `/` 入口；FastAPI、Tauri 静态承载、Agent
API/SSE、授权、项目隔离和作者确认边界没有改变。

### 本阶段实现

- 增加 React 19、ReactDOM、TypeScript、Vite 的锁定依赖和 `frontend/react/` 源码边界；`build.mjs` 生成并复制
  `agent-react.js`，Docker minifier stage 使用同一份 lockfile 构建。
- Agent header/context/status/model metadata 迁入 `AgentChrome`，复用 `beautiful-ui @ ff0f74d` 的 spark mark、
  hairline、tight radius、icon action 和 prompt 层级；不引入 Next.js、远程资源或商业图标。
- React 只消费受控 DOM snapshot，通过 `storyide:agent:new-session`、`storyide:agent:close` 和
  `storyide:agent:open-context` 交回当前 Alpine host；消息、SSE、审批、重试和权限状态仍由原宿主负责。
- React mount 成功后隐藏旧 header，保留 Alpine fallback；bundle 缺失、mount 抛错或 React 构建不可用时，旧 Agent
  header 仍可打开和使用。MutationObserver 只监听 Alpine chrome 节点，避免 React 自身渲染形成反馈循环。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- --grep 'React Agent chrome'` | 首轮 `[data-react-agent-header]` 不存在而失败；实现后 mount/event bridge **通过** |
| Fallback | `browser-tests/react-agent-migration.spec.mjs` | bundle 404 后 Alpine header 可用；**2 passed** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | typecheck、Node unit **6 passed**、Vite build 全部通过；bundle **191.84 kB / gzip 60.42 kB** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **62 passed** |
| Docker / static hygiene | `docker compose config --quiet`; `git diff --check` | 通过 |
| Dependency audit | `npm --prefix frontend audit --audit-level=high` | Vite 升至 **6.4.3**；**0 vulnerabilities** |

### 后续范围（历史记录）

本条记录建立时 Stage 2–5 尚未完成；该状态已由上方 `2026-09-19 React 前端迁移 Stage 2–5：目标模式完成`
条目更新为最终状态。当前服务仍为 `http://127.0.0.1:8765`，本阶段没有触发真实 Provider 请求。

## 2026-09-18 Agent 工具审计修复：目标模式完成

针对全面 Agent 工具审计发现的“不能新建章节、历史章节提案假成功、正典与 Story Commit 非原子、
审批看不到具体变更、叙事任务只有排队没有执行闭环、legacy 工具边界不清和异常状态不明确”等问题，
本轮已完成修复并纳入 0.4.0 交付基线。

### 交付内容

- `manage_chapter` 已进入模型可见工具，支持创建、更新、可逆归档和可选 Markdown；章节生命周期写入
  使用 revision/CAS、before/after 预览和单一 Story Commit。
- 历史 `chapter_create` / `chapter_update` 与语义重构提案已补齐 preflight 和 apply；`refactor_story_semantics`
  重新可见并按 fingerprint 保护章节引用替换。
- canonical proposal、proposal 状态、章节文件和 Story Commit 具备事务/回滚边界；文件回滚无法验证时
  明确返回 `outcome_unknown`。
- 关系、事实、故事线和章节审批卡展示具体变更前后值、变更字段和 hash；叙事任务新增 worker 执行工具，
  lease 未抢到返回 `not_started`，Provider 未知异常落为 `outcome_unknown`。
- 14 项历史兼容工具加入显式 `legacy` 隔离，继续服务持久化兼容但不暴露给当前 Agent；`run_bash` 保持
  独立高风险作者授权边界。

### 本阶段门禁

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `tests/test_agent_audit_remediation.py` | **11 passed** |
| Agent focused | 工具能力、授权、bash 安全、durability、审计修复 | **60 passed** |
| Python | `.venv/bin/python -m pytest -q` | **354 passed，1 warning** |
| Frontend | typecheck、Node 单测、build | 全部通过；Node **6 passed** |
| Browser | 审批预览定向回归；全量浏览器 | **1 passed；59 passed** |
| Runtime/static | `py_compile`、Docker config、locale JSON、`node --check`、`git diff --check` | 全部通过 |
| Live service | `GET http://127.0.0.1:8765/health` | `healthy`，版本 `0.4.0` |

真实 Provider canary 仍未执行：没有新增外部请求授权；本阶段只验证本地 worker、授权、持久化和显式
失败状态。

## 2026-09-18 Agent 空回答终态：完成

修复 Agent 执行了工具但没有产出最终文本时仍被标记为“已完成”、对话区只剩工作过程的问题。
服务端现在把空白最终输出显式归类为 `invalid_model_output` 失败态，保留可重试的错误语义，不再伪装成
成功回答；对历史上已经落库为 `succeeded` 但 `assistant_text` 为空的记录，前端显示原因并提供“恢复原请求”
入口，避免出现无反馈的空白区域。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `.venv/bin/python -m pytest -q tests/test_agent_rebuild.py -k 'silent_model_run or completed_stream_text'` | 首轮静默输出为 **succeeded** 而失败；修复后 **2 passed** |
| Browser RED → GREEN | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/agent-harness-rebuild.spec.mjs -g 'legacy completed turn|durable completion event'` | 首轮找不到空回答提示；修复后 **2 passed** |
| Cache/version | 前端静态资源 `ui=98` | 已同步首页、Service Worker、语言运行时和静态断言 |

本轮未触发真实 Provider 请求；现有成功回答、工具过程和作者授权流程保持不变。

## 2026-09-18 0.4.0 UI 视觉收敛：完成

基于当前 8765 页面和编辑器/Agent 工作区的实际截图，完成一轮以正文为中心的视觉收敛：底部统计与任务坞
合并为单行摘要，只保留一个按需展开入口；移除重复的章节标题；侧栏项目树取消嵌套卡片外框，仅保留必要的
标题分隔；编辑器顶部、格式工具栏和语义栏压缩垂直层级，任务坞去除浮层阴影。另补齐英文内置 locale 的
章节状态文案，避免状态 chip 显示原始翻译 key；静态资源查询键提升为 `ui=97`，确保当前运行服务和
Service Worker 不继续命中旧的 UI 缓存。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏合并为单行并保留按需详情'` | 先因 headline 仍渲染 3 个 span 失败；实现后通过 |
| UI browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **58 passed** |
| Python UI/branding | `.venv/bin/python -m pytest -q tests/test_story_ui.py tests/test_032_branding.py` | **35 passed** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **6 passed**；构建成功 |
| Runtime | `GET http://127.0.0.1:8765/health`; `git diff --check` | `healthy`；版本 `0.4.0`；无 diff whitespace 错误 |

## 2026-09-18 0.4.0 底部详情面板合并：完成

继续根据页面标注合并展开态底部区域。故事项目中不再让独立的文档统计面板、状态栏和任务坞内容连续堆叠；
统计内容现在进入任务坞详情面板顶部，下面直接承接正典变更、确定性检查、正典历史和任务队列。展开态隐藏
摘要中的重复统计，收起态保留紧凑的一行摘要；无项目页面仍保留原有独立统计展开路径。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏合并为单行并保留按需详情'` | 首轮缺少统一详情面板结构而失败；实现后 **1 passed** |
| UI regression | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs --reporter=line` | **22 passed** |
| Full browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **58 passed** |
| Frontend/runtime | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build`; `GET /health` | 全部通过；unit **6 passed**；构建成功；`healthy` |

## 2026-09-18 0.4.0 底部详情视图重构：完成

复核后撤回“把统计和任务内容上下堆在同一面板”的粗暴合并，改为一个入口下的两个明确视图：`任务坞` 和
`文档统计`。展开面板使用轻量 tab 切换，同一时间只渲染一个内容区；顶部状态行在展开态不再重复视图名称，
统计页也移除重复标题。这样保留了单入口和紧凑布局，同时恢复了信息职责边界。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏合并为单行并保留按需详情'` | 首轮缺少 tab 视图而失败；实现后 **1 passed** |
| UI regression | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs --reporter=line` | **22 passed** |
| Full browser | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **58 passed** |
| Frontend/runtime | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build`; `.venv/bin/python -m pytest -q tests/test_story_ui.py tests/test_032_branding.py`; `git diff --check` | 全部通过；unit **6 passed**；Python **35 passed**；构建成功 |

当前服务已返回 `app.js?v=0.4.0&ui=97`。用户已有浏览器标签没有被自动操作，需手动刷新后查看本轮视觉变化。

## 2026-09-18 0.4.0 底部状态栏排版对齐：完成

根据实际页面标注继续修正底部状态栏的 typography：统计信息、任务坞标签、分隔符和 Agent 状态统一为
`12px / 20px` 的单行节奏，摘要容器从 baseline 对齐改为 center 对齐；统计图标固定为 14px，详情入口
固定为 30px 控件高度，移动端不再单独缩小状态文字。这样不同状态（章节提示、Agent 完成、等待确认）都
沿用同一条视觉基线。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏合并为单行并保留按需详情'` | 首轮基线中心点不一致；排版修正后 **1 passed** |
| UI regression | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs --reporter=line` | **22 passed** |
| Visual check | 独立预览页截图 | 状态文案、分隔符、图标与详情按钮在同一垂直基线 |
| Static hygiene | `git diff --check`; `GET http://127.0.0.1:8765/health` | 通过；`healthy`，版本 `0.4.0` |

## 2026-09-18 编辑器底部状态区收敛：完成

根据 UI 评审，将编辑器底部原先分散的统计条和任务坞收敛为两层轻量状态区：统计默认保持单行，
详情通过可访问按钮按需展开；任务坞标题、当前章节和 Agent 状态合并为单行摘要，正典变更与详情
操作改为紧凑图标按钮，保留原有键盘语义、展开内容和移动端触摸尺寸。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏压缩为两行并保留按需详情'` | 首轮缺少紧凑类名而失败；实现后 **1 passed** |
| UI focused | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs` | **21 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **57 passed** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **6 passed**；构建成功 |
| Python UI/static | `.venv/bin/python -m pytest -q tests/test_story_ui.py`; `git diff --check` | **26 passed**；通过 |
| Live service | `GET http://127.0.0.1:8765/health` | `healthy`；版本 `0.4.0` |

本轮没有操作用户当前浏览器标签，也没有触发真实 Provider 请求。

## 2026-09-18 底部状态栏合并与侧栏模板文本修复：完成

根据后续浏览器评审，将统计信息和任务坞合并为一个单行底部状态栏：字数、阅读时间、任务状态和
章节状态共用同一摘要行，统计详情与任务操作仍通过同一栏按需展开。另修复文件夹树递归渲染中
缺失 `<span` 开始标签的问题，避免图标属性被当作侧栏文本显示。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | 底部合并回归：`npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏合并为单行并保留按需详情'` | 首轮缺少合并标记而失败；实现后 **1 passed**，统计详情展开通过 |
| RED → GREEN | 侧栏图标回归：`npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '侧栏文件夹折叠图标不泄漏模板属性文本'` | 首轮检测到 `class="..."` 文本泄漏；修复后 **1 passed** |
| UI focused | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs` | **22 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **58 passed** |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **6 passed**；构建成功 |
| Python UI/static | `.venv/bin/python -m pytest -q tests/test_story_ui.py`; `git diff --check` | **26 passed**；通过 |

本轮未操作用户浏览器标签，也未触发真实 Provider 请求。

## 2026-09-18 UI 资源缓存失效修复：完成

确认侧栏旧乱码在源码修复后仍出现在用户页面的原因是 Service Worker 对 `app.js?v=0.4.0&ui=95`
使用 immutable 缓存，浏览器持续加载旧静态产物。已将首页脚本、Service Worker 预缓存和语义运行时
资源统一提升到 `ui=96`，当前 8765 返回的新资源已包含正确的文件夹图标标签。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `.venv/bin/python -m pytest -q tests/test_story_ui.py tests/test_032_branding.py` | 先按 `ui=96` 断言失败 **2** 项；资源引用更新后 **34 passed** |
| Asset response | `curl http://127.0.0.1:8765/`、`curl http://127.0.0.1:8765/sw.js`、新 `app.js` | 首页和 Service Worker 均指向 `ui=96`；服务资源包含修复后的 `<span` |
| Runtime | `GET http://127.0.0.1:8765/health` | `healthy`；版本 `0.4.0` |

用户只需重新加载页面，新的资源地址会绕过旧的永久缓存。

## 2026-09-18 任务坞操作控件合并：完成

根据浏览器评审，将底部任务坞中“正典变更”和“显示详情”两个相邻按钮合并为一个任务详情控件，
统一使用列表图标和展开箭头表达同一动作，统计详情入口保持独立。合并控件继续提供动态
`aria-expanded`、`aria-controls` 和键盘可操作语义。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g 'Agent 入口进入真实会话表面且任务坞控制使用清晰的状态样式'` | 首轮检测到可见控件仍为 **2** 个；合并后 **1 passed** |
| UI focused | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs` | **22 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **58 passed** |
| Frontend/Python | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build`; `.venv/bin/python -m pytest -q tests/test_story_ui.py`; `git diff --check` | 全部通过；unit **6 passed**；UI **26 passed** |

本轮未操作用户当前浏览器标签，也未触发真实 Provider 请求。

## 2026-09-18 底部统计与任务详情控件统一：完成

根据最新界面评审，将底部右侧统计详情和任务坞详情两个按钮进一步合并为一个底部详情控件。
统一控件一次同时展开统计详情与任务操作，再次点击同步收起；状态摘要、`aria-expanded`、多目标
`aria-controls` 和键盘操作保持一致。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs -g '编辑器底部状态栏合并为单行并保留按需详情'` | 首轮可见控件仍为 **2** 个；统一展开统计和任务详情后 **1 passed** |
| UI focused | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- browser-tests/ui-repair.spec.mjs` | **22 passed** |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser` | **58 passed** |
| Frontend/Python | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build`; `.venv/bin/python -m pytest -q tests/test_story_ui.py tests/test_032_branding.py`; `git diff --check` | 全部通过；unit **6 passed**；Python **34 passed** |

当前服务仍为 `http://127.0.0.1:8765`，用户只需刷新当前页面即可看到单一底部详情控件。

## 2026-09-18 0.4.0 Phase 1：无障碍语义契约完成

将评审发现的辅助技术语义缺口先固化为静态和浏览器契约，再完成最小实现：语法高亮层明确为
视觉辅助层，编辑器视图切换声明分组语义，故事设定动作和动态文件树按钮均携带上下文名称。
没有改变编辑器内容、故事设定数据或 Agent 行为。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `.venv/bin/python -m pytest -q tests/test_story_ui.py -k contextual_accessible_names` | 首轮失败于缺少 `aria-hidden`；实现后 **1 passed，25 deselected** |
| Browser focused | `npm --prefix frontend run test:browser -- --grep '编辑器和故事设定动作暴露上下文语义' --reporter=line` | **1 passed** |
| Static hygiene | `git diff --check` | 通过 |

## 2026-09-18 0.4.0 Phase 2：Agent 长历史导航完成

为长对话加入轻量历史工具条：显示轮次数量、跳到最新、折叠旧轮次；终态历史默认折叠，当前
最新轮次保持展开，运行中、等待用户、错误处理和待确认交互不会被折叠逻辑吞掉。每轮仍可单独
展开/收起，现有 SSE、事件合并、授权和重试路径保持不变。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- --grep 'Agent 长对话提供历史折叠与跳转最新操作' --reporter=line` | 首轮缺少历史工具条而失败；实现后 **1 passed** |
| Scroll behavior | 同一浏览器契约覆盖“跳到最新”滚动边界 | 通过 `scrollTop + clientHeight >= scrollHeight - 1` 验证 |
| Scroll anchor | `npm --prefix frontend run test:browser -- --grep 'Agent 上滑查看历史时新事件不会强制跳回最新' --reporter=line` | 首轮新事件会抢回底部而失败；加入 pinned-to-latest 状态后 **1 passed** |
| Static hygiene | `git diff --check` | 通过 |

当前运行服务仍为 `http://127.0.0.1:8765`；源码变更将在后续完成 0.4.0 集成验证和服务重启后
统一呈现，用户浏览器标签保持未操作。

## 2026-09-18 0.4.0 Phase 3：故事地图层级与空状态完成

关系空状态现在提供明确的“创建关系”主动作，并打开故事地图右侧既有关系编辑器，避免作者
在空状态和表单之间寻找入口。空项目的“继续写作”区域也始终提供主按钮：有当前章节时打开正文，
没有章节时直接定位到新建章节表单；实体动作继续沿用上下文 accessible name 契约。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `npm --prefix frontend run test:browser -- --grep '关系空状态可直接进入故事控制中的创建表单' --reporter=line` | 首轮缺少关系空状态 CTA 而失败；实现后 **1 passed** |
| Primary action | 同一回归覆盖空项目“继续写作”主按钮 | 显示“新建章节”，关系 CTA 打开 `#story-context-relationships` 表单 |
| Static hygiene | `git diff --check` | 通过 |

## 2026-09-18 0.4.0 Phase 4：安全默认值完成

将默认服务、快速启动器和 Compose 宿主端口收敛到本机边界：`config.yaml` 和 `run.py` 默认绑定
`127.0.0.1`，CORS 默认使用显式本地 Origin，认证默认不再带示例密码或固定 session secret。
启用认证或显式使用非 loopback 配置时，启动校验会拒绝缺失 secret、缺失密码/API key 或 wildcard
CORS；本地无认证模式使用进程级临时 session secret。显式部署仍可通过 `STORYIDE_HOST`、认证环境变量
和配置文件指定边界，Compose 默认发布端口仍只绑定宿主机 loopback。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | `.venv/bin/python -m pytest -q tests/test_security_defaults.py` | 首轮缺少 `validate_runtime_security` 而失败；实现后 **7 passed** |
| Docker config | `docker compose config --quiet` | 通过 |
| Static hygiene | `git diff --check` | 通过 |

README 已补充显式 LAN/hosted 部署要求；尚未更新 0.4.0 版本号，留待 Phase 5 完成全部回归后
统一更新。

## 2026-09-18 0.4.0 Phase 5：发布收口完成

完成 `VERSION`、`frontend/package.json`、`frontend/package-lock.json`、运行时资源版本断言、README
和 `PROJECT_PLAN.md` 的 0.4.0 一致性更新；没有新增 Story schema、Agent 事件协议、授权路径或真实
Provider 请求。当前服务已重启并加载新版本，用户原浏览器标签未被操作。

### 0.4.0 最终门禁

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| Python | `.venv/bin/python -m pytest -q` | **341 passed，1 warning**（既有 Starlette/anyio 弃用警告） |
| Frontend | `npm --prefix frontend run typecheck`; `npm --prefix frontend test`; `npm --prefix frontend run build` | 全部通过；unit **6 passed**；构建成功 |
| Browser | `npm --prefix frontend run test:browser -- --reporter=line` | **56 passed** |
| Runtime | `.venv/bin/python -m py_compile backend/*.py`; `docker compose config --quiet`; `git diff --check` | 全部通过 |
| Live service | `GET http://127.0.0.1:8765/health`；首页资源版本检查 | `healthy`；版本 `0.4.0`；`app.js?v=0.4.0&ui=95` |

0.4.0 目标模式已完成：本轮评审 P1 问题已纳入计划并完成实现，P2 的大规模前后端拆分、多 Agent、
云同步、账号体系、Skill 市场和 Tauri 发布矩阵按计划明确留到后续版本。

## 2026-09-18 0.4.0 现状重排：计划已建立，进入目标模式

根据全面 UI/工程评审结果，当前 0.4.0 不再重复排期已经完成的 Agent Runtime、RAG、记忆、实体高亮和 composer 收敛工作，新增执行基线为 [`2026-09-18-storyide-0.4.0-realignment-plan.md`](../superpowers/plans/2026-09-18-storyide-0.4.0-realignment-plan.md)。

本轮纳入的发布阻断项：

- 编辑器语法 overlay、动态文件树、故事设定列表和视图切换的辅助技术语义；
- Agent 长历史的跳转、折叠和等待/失败状态可导航性；
- 故事地图关系空状态 CTA、继续写作主入口和实体动作命名；
- localhost、认证 secret、CORS 和非 loopback 部署的安全默认值；
- 0.4.0 版本一致性、发布说明和完整回归门禁。

Phase 0 计划门禁已完成：评审快照已保存，当前服务为 `http://127.0.0.1:8765`，用户浏览器标签未操作；实现阶段继续按 RED → GREEN → focused regression → browser evidence 执行。本条只记录计划重排，没有声称上述 P1 已完成。

## 2026-09-18 Agent 授权下拉可读宽度：完成

修复图标化后授权入口的下拉列表过窄问题。授权控件默认仍是 34px 图标按钮，获得焦点或打开
列表时会展开到 208px，并恢复当前选项文字和原生下拉箭头，列表项不再挤在图标宽度内。

- 只改变焦点态布局，不改变授权模式、变更事件、禁用条件和服务端授权边界。
- 会话入口复用相同的焦点展开行为，长会话名称也能在选择时读清；失焦后恢复图标态。
- 移动端沿用相同的可读宽度上限，控件仍保持触摸尺寸和键盘可操作性。

### 本阶段验证

| Gate | 命令/范围 | 结果 |
| --- | --- | --- |
| RED → GREEN | 授权图标入口获得焦点后的展开宽度 | 首轮实际宽度 **34px**；实现后定向 **1 passed**，展开宽度 **208px** |
| Frontend | `npm --prefix frontend test`; `npm --prefix frontend run typecheck`; `npm --prefix frontend run build` | unit **6 passed**；全部通过；构建成功 |
| Browser full | `STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line` | **52 passed** |
| Static hygiene | `git diff --check` | 通过 |
| Live visual/AX | 独立预览页点击授权入口 | 当前值“完全访问”可读，焦点态控件宽 **208px**，原生选择语义保留 |

当前运行服务仍为 `http://127.0.0.1:8765`。本轮没有触发真实 Provider 请求，未改变 Agent
的作者授权边界或自动写入流程。

## 2026-09-21 0.6.0 计划修订：对照 pi-agent-core 重写 Python

根据作者最新要求，新增 [0.6.0 Python pi-agent-core 重写计划](../superpowers/plans/2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md)，替代原 0.6.0 全局分层及 0.7.0 Node sidecar 路线；旧计划加已替代说明，项目入口、当前交接与 RTK 同步排期。0.4.0–0.5.0 任务继续。

已核对本地 pi-agent-core 0.86.1 的基础源码/测试与参考 SHA，计划包含 P01–P10、逐层移植范围、事件/工具/队列语义、Provider 最小依赖、持久审批/旧历史迁移及发布门禁。详情和文件 hash 见 [专项进度与发现](v0.6.0-python-pi-agent-core-progress.md)。本轮仅文档规划，不更换当前引擎，不执行产品测试，不声称 Python 移植已完成。

本轮文档验证：`git diff --check` 通过；`.venv/bin/python` 检查 5 个本地链接、6 处活动计划引用、代码围栏、任务顺序与既有测试路径均通过。未跟踪的新文档另检行尾空白通过。

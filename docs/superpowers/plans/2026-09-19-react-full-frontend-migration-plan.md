# StoryIDE 全量 React 前端迁移计划（草案）

> 2026-09-22 入口校准：本文为历史基线/能力参考，不是当前独立待办。实施以 [活动计划索引](README.md) 为准。下文“当前/待实施/实施中”均指原文日期；不得据此重启旧前端迁移或 PydanticAI 建设路线。

日期：2026-09-19  
状态：目标模式实施中（分支：`0.5.0-react`）
建议版本：0.5.0  
前置记录：[`2026-09-19-react-frontend-migration-plan.md`](./2026-09-19-react-frontend-migration-plan.md)

## 1. 结论先行

StoryIDE 当前是 React + Alpine 的过渡架构。React 已经拥有 Agent 对话、工作区导航、部分编辑器/设置/任务坞
和故事工作区外壳；但页面根状态、项目文件树、编辑器正文、故事内容区、设置表单、弹窗和大部分业务编排仍由
Alpine 与 `frontend/app.js` 驱动。

本计划的目标是把当前唯一 `/` 工作区迁移为一个 React + TypeScript 应用，最终满足：

- React 成为所有可见 UI 和交互的唯一渲染运行时；
- 业务状态通过 typed store/service 管理，不再依赖 Alpine `$root`、隐式 DOM 查询和跨模块全局变量；
- 后端 `backend.main:app`、现有 API、SSE、SQLite、Markdown、项目隔离和作者确认边界不变；
- 不新增第二个 SPA、第二个编辑器、`/story` 路由或平行数据源；
- 迁移过程每个阶段可回归、可回退，不采用一次性重写。

这不是一次视觉换皮，而是一次前端运行时和状态所有权迁移。建议将它作为 0.5.0 主线，不回填已经收口的 0.4.0。

## 2. 当前基线与迁移边界

### 2.1 已经由 React 接管的表面

当前 `frontend/react/main.tsx` 已挂载以下切片：

- Agent：标题栏、会话消息、运行过程、历史、composer、授权、审批、提问、失败和恢复状态；
- `WorkspaceNav`：左侧工作区图标导航；
- `SettingsChrome`：设置页标题和区段导航，设置表单仍是旧实现；
- `EditorSurface`：编辑器故事动作条和上下文抽屉，正文/预览仍是旧实现；
- `TaskDock`：底部任务坞和统计/任务详情入口；
- `StoryWorkspaceChrome`：故事工作区标题栏及交付、工具、返回动作。

这些切片继续作为全量迁移的基础，不重写已经稳定的 Agent 合同和视觉结构。

### 2.2 仍由 Alpine/原生脚本拥有的表面

- 页面根状态：`<body x-data="noteApp" x-init="init()">`；
- 项目切换、项目创建/删除、文件树、文件夹 CRUD、拖拽移动和搜索入口；
- Markdown 编辑器正文、预览、工具栏、脏状态、保存、冲突和恢复；
- 语义解析、实体高亮、链接/反向链接和编辑器诊断；
- 故事总览、章节、人物、世界、关系、故事线、RAG、图谱和交付内容区；
- 设置页表单、保存状态、模型/RAG/设备偏好和后端状态内容；
- 全局新建菜单、弹窗、确认框、快捷键、主题、国际化和部分移动端行为；
- `frontend/app.js` 中混合的状态、API 调用、DOM 编排、存储和兼容逻辑；
- `editor-document.js`、`story-language-runtime.js`、`story-entity-picker.js` 等独立脚本的宿主关系。

### 2.3 不在本计划内的内容

- 不改后端领域模型、Agent 工具、授权模式、SSE 事件和持久化 schema；
- 不把当前单页工作区改成 Next.js、Electron 或第二个 SPA；
- 不引入 Redux、React Router 等大型基础设施，除非后续阶段出现明确证据；
- 不复制一套 Markdown 编辑器或故事数据库；
- 不借迁移机会重做产品信息架构或加入新的 Agent 能力；
- 不删除历史兼容数据、旧 API 或未验证的桌面发布边界。

## 3. 目标架构

### 3.1 目标目录

```text
frontend/
├── index.html                 # 最小静态宿主、字体/资源/PWA 元数据
├── react/
│   ├── main.tsx               # 唯一 React 入口
│   ├── app/                   # AppShell、路由/视图、全局布局
│   ├── components/            # Button、Dialog、Select、Panel、EmptyState 等
│   ├── features/
│   │   ├── workspace/         # 导航、项目、文件树、快捷入口
│   │   ├── editor/            # 文档、编辑器、预览、语义层、保存恢复
│   │   ├── story/              # 总览、章节、人物、世界、关系、交付
│   │   ├── settings/           # 设置表单和保存反馈
│   │   ├── agent/              # 当前已迁移的 Agent 投影
│   │   └── task-dock/          # 当前已迁移的任务坞
│   ├── state/                 # store、reducer、selector、事件订阅
│   ├── services/              # typed API、SSE、文件/文档/故事服务
│   ├── adapters/              # 迁移期兼容适配器，最终删除
│   ├── design/                # token、主题、全局样式
│   └── i18n/                  # 翻译加载和 key 类型
├── app.js                     # 迁移期兼容层，最终删除或仅保留极薄启动器
└── build.mjs / vite.config.mjs
```

### 3.2 状态所有权

采用轻量的 React store + `useSyncExternalStore`/Context，不引入大型状态框架。每个领域只有一个权威 store：

| Store | 负责 | 不负责 |
| --- | --- | --- |
| `workspaceStore` | 当前项目、当前面板、侧栏折叠、响应式布局、路由视图 | 服务端项目数据的最终持久化 |
| `documentStore` | 当前文档、draft、saved revision、dirty、保存/冲突/恢复 | 直接操作 DOM 或隐藏写入 |
| `storyStore` | 故事设定、章节、实体、关系、图谱和交付状态 | Agent 私有运行状态 |
| `settingsStore` | 设置 draft、校验、保存状态、后端能力摘要 | 保存 provider secret 到浏览器持久化 |
| `agentStore` | 当前会话快照、SSE cursor、turn、approval/question、恢复状态 | 决定服务端权限或执行工具 |
| `uiStore` | 弹窗、toast、command palette、主题、焦点 | 业务事实和数据库字段 |

服务端仍是项目数据和 Agent 运行状态的权威来源。React store 只保存当前页面投影、draft 和请求生命周期，不能
通过 store 绕过 API、revision、CAS、审批或项目边界。

### 3.3 服务和适配器

先把 `app.js` 中的副作用抽成可测试的 typed service，再迁移组件：

- `apiClient`：统一请求、错误、认证、取消、JSON/文本响应和 `project_id` 边界；
- `documentService`：打开、保存、revision、冲突和恢复；
- `projectService`：项目、文件、文件夹、拖拽和搜索；
- `storyService`：章节、设定、关系、图谱、交付、备份；
- `settingsService`：设置读取、校验、保存和能力探测；
- `agentTransport`：session 初始化、SSE cursor、重连、取消、审批和提问；
- `storageAdapter`：仅保留已有的语言/主题/布局偏好，不保存密钥和项目正典。

迁移期的 `legacyAdapter` 只能调用明确列出的旧函数，不能让 React 继续任意访问 Alpine 实例或用 DOM 反推业务状态。

## 4. 分阶段实施计划

### Stage 0：冻结基线和拆分合同

目标：先把当前行为、状态和 DOM 所有权登记清楚，不开始视觉改造。

工作项：

- 建立页面功能矩阵：入口、状态、API、持久化、副作用、键盘/移动端行为和现有测试；
- 为 `app.js` 的函数按 workspace/document/story/settings/agent/ui 分类；
- 固定项目隔离、revision/CAS、作者确认、SSE cursor、错误/unknown 状态和 draft 不丢失不变量；
- 记录当前首页加载、切换项目、打开章节、编辑保存、实体高亮、Agent、设置、交付的浏览器基线；
- 增加“React/legacy surface ownership”静态检查，禁止新代码把跨领域逻辑写回 `app.js`。

退出条件：功能矩阵、状态图、API 清单和当前测试基线齐全；没有代码行为变化。

### Stage 1：抽离 typed services 和事件总线

目标：让 React 不再依赖 Alpine `$root` 作为业务 API。

工作项：

- 从 `app.js` 抽出 typed `apiClient`、错误模型、请求取消和项目上下文；
- 抽出 document/project/story/settings/agent service；先由旧 UI 调用，保证行为不变；
- 把全局自定义事件收敛成有类型的 command/event catalogue；
- 将 `editor-document.js`、语义服务、实体选择器包装为纯函数/adapter，补齐输入输出类型；
- 为保存、切换、取消、迟到响应、跨项目切换和失败恢复增加 focused tests。

退出条件：旧 UI 仍可运行；核心服务可以脱离 DOM 单测；React 只依赖 services/store 接口，不读取 Alpine 私有字段。

### Stage 2：React AppShell、路由视图和项目/文件工作区

目标：迁移当前主页面的骨架和左侧项目文档区。

工作项：

- 把 `body x-data` 的布局状态拆为 `AppShell`、workspace view model 和 command palette；
- 迁移项目选择、创建、删除、切换和恢复；
- 迁移文件树、文件夹展开/折叠、排序、拖拽移动、重命名和删除确认；
- 统一桌面/窄屏导航和移动底部入口；
- 保持 URL 编码章节路径、浏览器前进后退和刷新恢复；
- 由 React 生成稳定 DOM id，消除 React/旧模板重复 id。

退出条件：项目和文件树全程无需 Alpine；切换项目不会串数据；刷新/前进后退/删除确认/拖拽均有浏览器证据。

### Stage 3：React 文档模型、编辑器正文和预览

目标：迁移最敏感的写作主路径，保证作者 draft 和 revision 安全。

工作项：

- 将当前 note/chapter/media 文档统一为 `DocumentModel` 和 `DocumentSession`；
- 迁移 Markdown 编辑器、预览、工具栏、字数/阅读时间、保存状态和离开确认；
- 迁移 autosave、手动保存、revision/CAS、冲突展示、恢复 draft 和空文档状态；
- 保留当前语义分析：标题、CJK 链接、实体 mention、歧义诊断和实体高亮只装饰普通文本；
- 把 `editor-document.js`、`story-language-service.js` 的纯逻辑导入 React service，禁止组件直接拼 HTML；
- 迁移编辑器内快捷键、选择上下文、Agent 发送入口和移动端工具栏。

退出条件：三种文档类型都能编辑/预览/保存/恢复；刷新和冲突测试不丢稿；语义高亮不污染 Markdown source；
所有编辑器行为不再依赖 Alpine。

### Stage 4：React 故事工作区和知识面板

目标：迁移故事总览及其完整内容，不只迁移标题栏。

工作项：

- 迁移故事项目创建/认领/空状态和继续写作入口；
- 迁移概览、章节列表、人物、世界、关系、故事线、图谱和上下文面板；
- 迁移章节创建、编辑、删除、POV、设定 CRUD 和关系维护；
- 迁移 RAG/任务/备份/交付工具页的表单与结果状态；
- 统一 loading/empty/error/permission/unsaved 状态，所有异步操作可取消或恢复；
- 复用已有 `storyService` 和后端 DTO，不在 React 中复制故事规则。

退出条件：故事工作区所有内容和操作只由 React 渲染；章节、设定、关系和交付回归覆盖项目隔离、并发和失败状态。

### Stage 5：React 设置、弹窗、命令和全局交互

目标：清掉剩余可见 Alpine 交互。

工作项：

- 迁移设置表单、校验、保存、恢复默认值和后端状态；
- 迁移全局新建、快速切换、删除/重命名/确认、toast、错误提示、帮助和空状态；
- 迁移主题、语言、字号/布局偏好和 PWA 安装提示；
- 统一 Dialog、Select、Popover、Tooltip、Tabs、Toast、Loading/ErrorBoundary 组件；
- 为所有图标按钮补可访问名称、focus-visible、Escape、Tab 顺序和 reduced-motion；
- 移除旧页面中未被任何 React slice 使用的 Alpine `x-data/x-show/x-if/x-model`。

退出条件：除迁移兼容测试夹具外，生产页面不再需要 Alpine 初始化；所有弹窗和命令在刷新/窄屏/键盘场景可用。

### Stage 6：统一构建、删除兼容层和单运行时收口

目标：从“混合运行”切换为 React-only。

工作项：

- 将 `frontend/index.html` 收敛为静态宿主和单一 React root；
- 删除 `app.js` 中已迁移的状态、DOM 模板和 legacy bridge；剩余纯工具迁入 `react/services` 后删除文件；
- 移除 Alpine 依赖、脚本加载、fallback CSS 和迁移期 MutationObserver；
- 将所有静态脚本纳入 Vite/TypeScript 构建，保留 PWA、Service Worker、FastAPI `/static` 和 Tauri 承载；
- 统一资源版本号、production 构建、错误边界和 bundle 失败页；
- 保留可回滚的上一版静态 bundle 和数据库/API 兼容，不以删除数据回滚。

退出条件：运行时只有 React UI + typed services；生产页面无 Alpine 标记、无 legacy 可见 DOM、无重复 id；
单一入口刷新、深链接、PWA 缓存和 Docker 静态构建均通过。

### Stage 7：发布验收和性能收口

目标：把迁移从“能运行”提升到可发布。

工作项：

- 完成全量 browser gate、键盘/窄屏/读屏关键路径和错误恢复回归；
- 做 bundle、首屏、打开文档、切换项目、保存和 Agent 面板性能基线；
- 若首屏 bundle 超出基线，按功能边界拆分非关键工作区代码，不重新引入第二运行时；
- 做无网络、Service Worker 旧缓存、资源 404、API 超时、SSE 断线和刷新恢复验证；
- 更新 README、依赖/许可证 notice、迁移说明、进度记录和版本发布说明；
- 0.5.0 发布前运行完整 Python/Node/TypeScript/Playwright/Docker/静态检查。

退出条件：所有门禁有命令和结果记录；未验证的 Tauri/真实 Provider 环境明确列为阻塞，不虚报成功。

## 5. 每个阶段的实施门禁

每个行为切片必须按以下顺序完成：

1. 先补一个聚焦失败测试，确认 RED；
2. 抽出 service/store 合同，再实现 React 组件；
3. 通过 focused unit/typecheck/browser 测试；
4. 验证项目隔离、权限、revision/CAS、迟到响应、刷新恢复和错误状态；
5. 迁移完成后删除同一可见表面的旧 DOM，不保留双渲染；
6. 运行受影响的全量 browser gate，再更新 `rebuild-progress.md`；
7. 任一关键门禁失败时停止扩大范围，保留旧切片并记录回滚点。

## 6. 验收矩阵

### 功能与数据安全

- 项目创建、切换、删除、备份、恢复和文件操作始终以服务端 `project_id` 为边界；
- 文档 draft、saved revision、冲突和恢复行为不回归；
- 故事设定、章节、关系、交付和 Story Commit 仍遵守作者确认边界；
- Agent session、SSE cursor、approval/question、cancel/retry/unknown 状态不改变；
- provider secret、原始工具参数、隐藏思考和跨项目数据不进入浏览器 store 或日志。

### UI 与可访问性

- 生产页面只存在一套 React 可见 DOM，所有 id 唯一；
- loading、empty、error、waiting、failed、unknown、unsaved 都有文本和可操作恢复路径；
- 关键路径支持键盘、focus-visible、Escape、窄屏 390px 和 reduced-motion；
- Agent、编辑器、故事工作区和任务坞继续复用现有 StoryIDE token 与 `beautiful-ui` 适配结果；
- 不加载远程字体、图片、图标或 CDN 运行时。

### 工程与发布

```bash
.venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser
.venv/bin/python -m py_compile backend/*.py
docker compose config --quiet
git diff --check
```

另需验证：静态资源版本、Service Worker 更新、FastAPI `/static`、`/health`、Docker 构建以及必要的 Tauri 资源承载。

## 7. 风险、回滚和停止条件

| 风险 | 处理 |
| --- | --- |
| 一次迁移范围过大导致编辑器丢稿 | 按服务/文档/故事垂直切片迁移；每阶段保留上一版 bundle 和 draft 恢复测试 |
| React 与旧控制器同时写状态 | 每个 slice 先登记唯一 owner；React 只通过 service/store 接口写入 |
| Alpine 依赖隐藏在 HTML 事件中 | Stage 1 建立命令清单；删除 `x-*` 前做静态扫描和浏览器验证 |
| API/DTO 不一致 | typed service 统一错误和 revision；不让组件直接拼请求 payload |
| 旧 Service Worker 返回错误 bundle | 每次 bundle 版本递增；加入 fresh-context 和 stale-cache 浏览器用例 |
| 全量 bundle 变大 | 先记录基线，再按 workspace feature 做静态切分；不引入第二套运行时 |
| 迁移期间用户工作树很脏 | 小差异、局部文件修改；不使用破坏性 Git 回退；每阶段记录可回滚点 |

出现以下任一情况立即停止继续迁移并请求决策：

- draft、revision、项目隔离或作者确认边界出现不可解释回归；
- React 和旧运行时无法确定单一状态权威；
- 需要改变后端数据合同才能继续，而该变化未单独评审；
- 浏览器出现无法访问、无法恢复或无文本说明的 loading/error/approval 状态。

## 8. 待审阅决策

请在开始实施前确认以下 4 项：

1. 是否同意把全量迁移作为 **0.5.0**，不再塞入 0.4.0？
2. 是否同意保留当前单 `/` 工作区，不引入 React Router 和第二个页面入口？
3. 是否同意采用轻量 store/service（Context + reducer/`useSyncExternalStore`），而不是 Redux/Zustand？
4. 是否同意 Stage 3（编辑器）作为最大风险阶段，完成后再迁移故事工作区和设置，而不是先做全页面视觉重构？

本文件只建立迁移计划，当前不修改运行时代码、不启动目标模式、不改变服务行为。

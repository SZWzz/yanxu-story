# StoryIDE 0.5.0 React 迁移：Stage 0 基线与所有权合同

日期：2026-09-19  
执行分支：`0.5.0-react`  
计划：[`2026-09-19-react-full-frontend-migration-plan.md`](../superpowers/plans/2026-09-19-react-full-frontend-migration-plan.md)  
状态：**完成**

本阶段只冻结当前行为和迁移边界，不改变后端合同、项目数据、Agent 状态机或可见运行时行为。

## 1. 运行时所有权矩阵

完整的机器可检查定义位于 [`frontend/react/ownership-contract.mjs`](../../frontend/react/ownership-contract.mjs)。每个可见表面只能有一个渲染所有者；迁移期适配器只允许读取旧宿主快照和转发已存在的宿主动作。

| 表面 | 当前所有者 | 主要入口 | 不变量 |
| --- | --- | --- | --- |
| Agent shell、消息、composer、审批、提问 | React | `react/main.tsx`、`react/agent/*` | session、SSE cursor、approval/question、cancel/retry/unknown 仍由服务端和既有 bridge 决定 |
| 工作区导航 | React | `react/app/WorkspaceNav.tsx` | panel、窄屏导航和键盘语义不写入第二份项目状态 |
| 设置标题与区段导航 | React | `react/app/SettingsChrome.tsx` | 表单数据、provider secret 和保存权仍由旧控制器/服务端拥有 |
| 编辑器故事动作与上下文抽屉 | React | `react/app/EditorSurface.tsx` | Markdown draft、revision/CAS、语义高亮仍由旧编辑器路径拥有 |
| 任务坞与故事工作区标题栏 | React | `react/app/TaskDock.tsx`、`StoryWorkspaceChrome.tsx` | 只投影现有状态，不复制任务或故事 CRUD |
| 页面根、项目切换、文件夹和搜索 | Alpine/`app.js` | `index.html#app-main`、`#sidebar-file-panel` | `project_id` 服务端解析；切换时丢弃迟到响应 |
| 项目文件树、项目切换和文档交接 | React | `react/app/WorkspaceFilePanel.tsx` | scoped service、文档树 revision、旧树只作 fallback |
| Markdown 可见正文输入 | React | `react/app/DocumentEditor.tsx`、`#react-document-editor-root` | draft 不丢失；章节保存带 `expected_revision_id`，冲突/未知显式显示 |
| Markdown 预览、语义装饰、工具栏和恢复兼容层 | Alpine/编辑器脚本 | `#legacy-note-editor`、`editor-document.js` | 迁移中的 React 输入通过受控 adapter 同步宿主状态 |
| React 章节列表、绑定表单和正文交接 | React | `react/app/StoryChaptersPanel.tsx`、`#react-story-chapters-root` | 章节服务按 `project_id` 加载/创建；旧列表只作局部 fallback |
| 故事总览、章节、人物、世界、关系、图谱、RAG、交付 | Alpine/`app.js` | `#story-overview-content`、`#story-tools` | 所有故事写入继续走既有项目边界和作者授权路径 |
| 故事上下文栏 | Alpine/`app.js` | `#story-context-rail` | 只显示当前项目/章节的上下文 |
| 设置表单与全局交互 | Alpine/`app.js` | `#settings-model-grid`、全局 modal | provider、模型、密钥和设备偏好不进入 React 浏览器持久化 |
| Agent/workspace 迁移适配器 | 适配器 | `react/agent/agent-bridge.ts`、`react/app/workspace-bridge.ts` | 不执行工具、不决定权限、不创建第二个 API cache |

当前 React 可见表面在 mount 成功后删除同表面的旧 DOM；mount 失败时保留旧表面作为 fallback。此 fallback 是错误恢复路径，不是第二个正常渲染所有者。

## 2. 状态与恢复合同

| 领域 | 权威来源 | React 允许保存 | 关键转换与恢复 |
| --- | --- | --- | --- |
| workspace | 服务端 `project_id`、URL、当前宿主投影 | 当前 panel、布局、只读快照、请求 generation | 切换项目先停止/忽略旧请求；迟到响应不得覆盖新项目 |
| document | Markdown + server revision/CAS | 当前 draft、saved revision、dirty、请求状态 | `clean → dirty → saving → saved`；CAS 失败进入 `conflict`，不能静默覆盖；刷新优先恢复可验证 draft |
| story | 项目 SQLite/既有 Story API | 当前故事投影、加载/保存状态 | 章节/实体/关系/交付写入仍按 `project_id` 和作者确认路径提交，失败可重试但不伪造成功 |
| agent | 服务端 session/event journal | snapshot、last sequence、当前 generation、可见 turn/interaction | `idle → running → waiting/failed/canceled/completed/unknown`；SSE 按持久 sequence 去重，`unknown` 不由普通 retry 覆盖 |
| settings | 服务端全局设置 | 非敏感 draft、校验和保存状态 | provider/model/base URL 等权威字段由服务端决定；secret 只走现有 credential 路径，不写项目 DB、backup 或浏览器 storage |
| UI/adapter | 当前页面 | modal、toast、focus、主题/语言/布局偏好 | 适配器只读 DOM/宿主事件；不把 DOM 作为业务事实来源，不跨项目缓存数据 |

## 3. 当前 API 与副作用清单

这是从当前 `frontend/app.js`、编辑器脚本、React bridge 和浏览器回归中整理的迁移入口清单。后续 typed services 必须保持这些服务端合同，不允许组件自行拼接跨领域请求。

| Service 边界 | 当前请求族 | 持久化/安全边界 |
| --- | --- | --- |
| `projectService` | `/api/notes`、`/api/folders`、`/api/search`、`/api/media`、`/api/tags`、`/api/templates`、`/api/upload-media` | 所有项目请求带服务端解析的 `project_id`；路径必须是当前 workspace 内相对路径 |
| `documentService` | `/api/notes/{path}` 的读取、保存、删除、移动，backlinks 和 editor-document 辅助路径 | 保存使用当前 revision/CAS；冲突和恢复是显式状态；不能用普通 `fetch` 绕过 revision |
| `storyService` | `/api/story/*`、`/api/graph`、章节/设定/关系/交付/备份/任务相关接口 | SQLite/Story API 是故事状态权威；结构化正典变化遵守作者授权和 Story Commit |
| `settingsService` | `/api/config`、`/api/themes`、`/api/locales`、全局 AI/RAG/embedding/reranker 配置 | provider secret 不进入项目数据、事件、日志、React store 或备份 |
| `agentTransport` | `/api/agent/sessions*`、stream/SSE、turn、cancel、retry、approval/question | session、project、generation 和 last sequence 必须一致；迟到事件不得污染当前页面 |
| `storageAdapter` | 现有 locale/theme/layout 偏好 | 只保存非敏感偏好；不保存密钥、正典、原始工具参数、隐藏推理或 provider payload |

## 4. Stage 0 静态门禁

新增 [`frontend/react/ownership-contract.test.mjs`](../../frontend/react/ownership-contract.test.mjs)，并纳入 `npm --prefix frontend test`。门禁目前检查：

- 17 个可见表面均有唯一 ID、owner、source 和 behavior contract；
- React 只有一个入口 `react/main.tsx`，每个已迁移 surface 只有一个静态 mount root；
- contract 引用的源文件存在；
- `app.js` 不直接调用 `createRoot`；
- 已迁移 React UI 不直接 import `app.js`，也不直接调用 `fetch`；请求必须进入后续 typed service 边界。

初始 RED：缺少 `frontend/react/ownership-contract.mjs`，测试得到 `ERR_MODULE_NOT_FOUND`。  
当前 GREEN：ownership focused test **1 passed**。

## 5. 基线验证

| Gate | 命令 | 结果 |
| --- | --- | --- |
| React/legacy ownership | `node --test frontend/react/ownership-contract.test.mjs` | **1 passed** |
| Frontend unit | `npm --prefix frontend test` | **7 passed** |
| TypeScript/JS syntax | `npm --prefix frontend run typecheck` | 通过 |
| Production bundle | `npm --prefix frontend run build` | 通过；`agent-react.js` 249.50 kB，gzip 73.60 kB |
| Python regression | `PYDANTIC_AI_NO_BANNER=1 .venv/bin/python -m pytest -q` | **354 passed**；1 warning |
| Browser baseline | `npm --prefix frontend run test:browser -- --reporter=line` | **64 passed** |

浏览器基线使用本地 `backend.main:app` 和 `.playwright-data`，未调用真实 provider；真实 provider canary 仍需要单独的凭据、额度和作者授权。

## 6. Stage 1 入口

下一阶段先从 `apiClient`、错误模型、取消信号和项目上下文开始，随后把 document/project/story/settings/agent 的副作用包成 typed service。每个服务切片都必须先补 focused RED，再迁移调用方；在 Stage 3 编辑器切片前不得删除旧 editor controller。

# StoryIDE React 前端迁移实施计划

> 2026-09-22 入口校准：本文为历史基线/能力参考，不是当前独立待办。实施以 [活动计划索引](README.md) 为准。下文“当前/待实施/实施中”均指原文日期；不得据此重启旧前端迁移或 PydanticAI 建设路线。

日期：2026-09-19  
状态：目标模式已完成；Stage 0–5 已完成（0.4.0 可见工作区迁移出口）  
配套 Spec：`docs/superpowers/specs/2026-09-19-react-frontend-migration-spec.md`  
当前版本：`0.4.0`；React migration 已在当前工作树完成可见表面迁移，后续再按切片抽离控制器适配层

## 1. 目标和范围

把当前 `frontend/index.html` + Alpine 的单体页面逐步迁移为 React + TypeScript + Vite 静态工作区，先完成 0.4.0
所有可见高风险表面的唯一渲染权，再按切片抽离剩余控制器。迁移真实复用 `beautiful-ui` 的消息壳层、prompt bar
层级、图标动作和 token 语义，同时不改变后端 Agent 合同。

0.4.0 的完成边界不是冒险重写所有故事表单：React 已接管 Agent 全对话、工作区图标导航、设置页 chrome、编辑器
故事上下文入口/抽屉、统一任务坞和故事地图标题栏；Markdown 编辑器/预览、项目文件树、故事地图内容表单、设置
表单和完整故事上下文数据面板继续由 Alpine 作为不可见的控制器适配层驱动。迁移后的可见表面不再保留重复 Alpine
交互；bundle 失败时才回退到对应旧 surface。

## 2. 阶段清单

### Stage 0：基线和设计合同

- [x] 阅读当前静态入口、Agent 状态、构建、Docker 和浏览器回归配置。
- [x] 固定 `beautiful-ui @ ff0f74d`、MIT 许可和 StoryIDE token 适配边界。
- [x] 写入 React migration spec/plan。
- [x] 增加迁移 smoke 测试，覆盖 React host、事件桥和 bundle 缺失 fallback；首轮 mount 断言按计划先得到 RED。

### Stage 1：React + Vite 底座和 Agent chrome

- [x] 增加 React、ReactDOM、TypeScript 和 Vite 的锁定依赖。
- [x] 新增 `frontend/react/agent/AgentChrome.tsx` 和 bundle entry。
- [x] 新增可选 host mount：React 失败时 Alpine header 可继续使用。
- [x] 用 DOM snapshot/MutationObserver 只读取 Agent 展示状态；监听范围限定在 Alpine chrome，避免 React 自身反馈循环。
- [x] 用自定义事件桥接新会话、关闭和上下文入口。
- [x] 把 header/context/status 的视觉 token 对齐 `beautiful-ui`。
- [x] 调整 Docker 和本地 build，使 bundle 在静态部署中可用。
- [x] 运行 focused browser gate，确认 390px、fallback 和既有 Agent 操作。

### Stage 2：Agent conversation projection

- [x] 新增 TypeScript `AgentSnapshot`、`AgentTurn`、`AgentActivity`、`PendingInteraction` 类型。
- [x] 将现有 snapshot/SSE cursor/reconcile 逻辑封装为 React adapter，不复制服务器状态机。
- [x] 迁移 user bubble、assistant answer、空态、失败态、unknown 态和历史折叠。
- [x] 迁移 `beautiful-ui` 的 assistant message shell、可折叠工作过程/run card。
- [x] 通过同一事件合同保留 cancel、retry、reconnect、last sequence 和项目边界。

### Stage 3：Composer、审批和提问

- [x] 迁移 `ChatComposer` 的 prompt bar 层级、context/model/action controls。
- [x] 迁移 `ApprovalCard` 结构，但接入 StoryIDE 的 preview/before/after/risk/revision 合同。
- [x] 迁移 question takeover、恢复草稿、禁用/加载/错误状态。
- [x] 保留 `ask`、`auto`、`full` 的服务端授权语义，不让 React 决定权限。

### Stage 4：编辑器和故事上下文

- [x] 将左资源图标栏、编辑器内联故事上下文、Task Dock 和故事地图标题栏分成 React features；项目文件树与完整故事
      内容面板保留原控制器渲染，避免在 0.4.0 引入第二份 CRUD 状态。
- [x] 保持编辑器 Markdown draft/autosave/selection/highlight 行为不变。
- [x] 统一 StoryIDE design tokens、主题、focus、responsive 和 i18n 语义；窄屏与授权下拉均有回归覆盖。
- [x] 复用现有 API，不建立第二个页面路由或平行数据缓存。

### Stage 5：Alpine 退出和发布

- [x] 每个已迁移 visible surface 通过 browser gate 后删除对应 Alpine markup；保留最小 host 参考节点作为 bundle 失败
      fallback 和数据适配入口。
- [x] 将 bridge 限制在读取 snapshot/转发既有 host action；没有新增第二套状态机、API cache 或授权队列。
- [x] 更新 Docker、PWA cache-buster、依赖 notice 和发布说明；Tauri 当前工作树无可执行 crate，已记录为环境边界。
- [x] 运行 Python、Node、React、Playwright、Docker 与静态发布 gates。

## 3. 0.4.0 文件计划

### 新增

- `frontend/react/agent/AgentChrome.tsx`
- `frontend/react/agent/AgentWorkspace.tsx`
- `frontend/react/agent/agent-bridge.ts`
- `frontend/react/agent/agent-types.ts`
- `frontend/react/app/WorkspaceNav.tsx`
- `frontend/react/app/SettingsChrome.tsx`
- `frontend/react/app/EditorSurface.tsx`
- `frontend/react/app/TaskDock.tsx`
- `frontend/react/app/StoryWorkspaceChrome.tsx`
- `frontend/react/app/workspace-bridge.ts`
- `frontend/react/app/workspace-types.ts`
- `frontend/react/main.tsx`
- `frontend/vite.config.mjs`
- `frontend/tsconfig.react.json`
- `frontend/browser-tests/react-agent-migration.spec.mjs`

### 修改

- `frontend/package.json`
- `frontend/package-lock.json`
- `frontend/build.mjs`
- `frontend/index.html`
- `frontend/sw.js`
- `Dockerfile`
- `docs/implementation/rebuild-progress.md`
- `scripts/vendor_assets.py` 或依赖 notice（仅在需要静态依赖归档时）

## 4. 实施顺序和 RED → GREEN

1. 新增浏览器测试：React host、mount/fallback、header event bridge；运行并记录 RED（缺少 `[data-react-agent-header]`）。
2. 增加 React/Vite 构建和静态 bundle；不改变旧页面行为。
3. 先迁移 Agent chrome，再迁移消息、composer、审批、提问和运行态；每个切片 mount 成功后删除对应重复 DOM。
4. 迁移工作区图标导航、设置 chrome、编辑器故事上下文入口、Task Dock 和故事地图标题栏；复杂表单仍通过 host
   controller 读写，验证不产生第二套数据缓存。
5. 修复 SSE 等待作者确认边界、最新滚动锚点、设置 Alpine 延迟插入竞态和 workspace observer 重复轮询。
6. 运行 focused RED → GREEN、Agent 全套、完整 browser gate，再运行 Python/Node/build/Docker/static gates。
7. 更新 Spec、进度文件和迁移出口边界；把剩余 controller 抽离列入后续切片，不把它伪装成 0.4.0 已完成。

## 5. 风险与处理

| 风险 | 处理 |
| --- | --- |
| React bundle 加大首次加载 | 第一阶段只加载 Agent chrome，Vite 产物 hash/cache；后续按 route/slice 拆分 |
| Alpine/React 双向状态漂移 | React 只消费公开 snapshot，动作只发 host event；不让两边各自持有 Agent 真状态 |
| Docker 未安装 Node 依赖 | minifier stage 使用 lockfile `npm ci` 和同一份 build script，构建失败即停止 |
| Service Worker 缓存旧 bundle | bundle 文件名带 hash 或升级 `ui` cache-buster，并验证 fresh load |
| 参考组件依赖商业图标/远程素材 | 只复制 MIT 组件源码和 token；图标、媒体和 provider 数据使用 StoryIDE 本地实现 |
| 当前用户改动与迁移重叠 | 只修改当前阶段列出的文件，不使用破坏性 Git 回退 |

## 6. 0.4.0 验收

- React bundle 能由 `npm run build` 生成并由 FastAPI `/static` 返回；
- Agent、工作区导航、设置 chrome、编辑器故事动作、任务坞和故事地图标题栏在 React mount 后只出现一套可见实现；
- React mount 失败时对应旧 surface 仍可用；新会话、关闭、上下文入口、章节标题和状态摘要行为不回归；
- 390px 窄屏操作按钮可见且不横向溢出；授权列表焦点态可读；
- Python 全量、Node、TypeScript、Vite、64 项 browser gate、Docker、依赖审计和健康检查均有记录；
- 文档明确记录剩余 Alpine controller adapter 的边界，不把它误认为第二个可见运行时。

## 7. 停止条件

出现以下任一情况时停止扩大迁移范围，并记录证据：

- React 与 Alpine 对同一 Agent 状态各自写入，无法证明谁是权威；
- 旧 runtime 的项目隔离、审批、unknown/reconcile 或 SSE cursor 发生回归；
- Docker/Tauri 无法生成同一份静态 bundle；
- 浏览器出现不可访问、不可恢复或无文本状态的 loading/error/approval UI。

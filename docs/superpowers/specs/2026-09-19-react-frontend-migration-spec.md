# StoryIDE React 前端迁移 Spec

日期：2026-09-19  
状态：目标模式已完成，0.4.0 可见工作区迁移出口  
参考 UI：`/Volumes/etx/coding/beautiful-ui`，固定版本 `ff0f74d`，MIT 许可证  
关联计划：`docs/superpowers/plans/2026-09-19-react-frontend-migration-plan.md`

## 1. 方案结论

StoryIDE 的长期前端底座改为 React + TypeScript + Vite 静态构建。React 产物继续由当前 FastAPI 静态挂载和 Tauri WebView 承载，不引入 Next.js 服务端，也不新增 `/story` 或第二个工作台入口。

迁移采用可回滚的垂直切片，而不是一次性重写。0.4.0 的实际运行边界是：React 唯一拥有已经迁移的可见表面，
Alpine 只作为尚未抽离复杂表单/编辑器控制器的 host adapter，不再与 React 同时渲染同一块可见交互：

```text
React/Vite build
       ↓
FastAPI /static + Tauri WebView
       ↓
React shell → Agent → workspace chrome → editor context
       ↓
Alpine controller adapter（编辑器正文/预览、项目文件树、故事表单、设置表单）
```

`beautiful-ui` 的 MIT 许可允许复制、修改和集成组件源码；集成时保留其版权与许可证声明。参考库的 Next/React 运行时不作为应用整体嵌入，组件级源码和设计 token 进入 StoryIDE 自己的构建边界。

## 2. 不可变约束

1. 后端唯一入口仍为 `backend.main:app`，不恢复历史运行时。
2. 当前中心编辑器仍是主工作区，Agent 继续是可折叠的右侧辅助面板。
3. 所有 Agent API、SSE、审批、取消、重试、未知结果、项目隔离和 Markdown 数据约束保持不变。
4. React 不复制一套 Agent 或故事状态机；唯一权威状态仍来自当前服务端快照、SSE cursor、现有 Agent service 和
   `$root` host controller。
5. 浏览器不提交工具名、工具参数、provider 权威字段或未经服务端校验的权限字段。
6. 生成正文、故事设定、正典和 Story Commit 仍必须经过作者控制边界。
7. 不引入远程字体、远程图片、商业图标或 fake streaming 生产路径。
8. 未迁移的 Alpine controller surface 保持可工作；已迁移 surface 在 React commit 后移除旧可见 DOM，React bundle
   失败时才保留对应 Alpine fallback。
9. 每个行为变化先写 focused failing test，确认 RED 后再实现。
10. 所有 React 构建产物由构建脚本生成，不手工编辑 `frontend/dist/`。

## 3. 目标目录和构建边界

```text
frontend/
├── index.html                 # 过渡期 host 与未迁移 surface
├── app.js                     # controller adapter；不再作为已迁移可见 surface 的第二渲染器
├── react/
│   ├── app/                   # React 页面和路由级组合
│   ├── components/            # 可复用 UI 与 StoryIDE 适配组件
│   ├── agent/                 # Agent projection、bridge、组件
│   ├── design/                # token、主题和全局样式
│   └── main.tsx               # Vite 入口
├── vite.config.mjs
├── agent-react.js             # 本地/生产构建生成的第一阶段 bundle
└── dist/                      # 本地验证产物，不纳入源码
```

bundle 缺失、加载失败或 React mount 抛错时，尚未迁移 surface 和对应旧 fallback 继续可用，不能让编辑器、Agent
请求面板或故事数据操作失效。

## 4. React 与现有 Alpine 的过渡合同

### 4.1 React 读取

React 只读取安全展示数据。Agent chrome 使用以下最小快照，完整 Agent workspace 使用同一 adapter 扩展字段：

```ts
type AgentChromeSnapshot = {
  title: string;
  subtitle: string;
  status: string;
  statusKind: string;
  contextLabel: string;
  contextExpanded: boolean;
  modelLabel: string;
};
```

快照可以由 host DOM 的 `data-*` 属性、`$root` 的 allowlisted 展示 helper 和受控 observer 得到；React 不读取
provider secret、原始工具参数、SQLite 行或隐藏思考内容。workspace observer 只有一个实例，避免多个 React slice
重复轮询同一状态。

### 4.2 React 发出

React 只能发出 host 已定义的用户动作事件：

```text
storyide:agent:new-session
storyide:agent:close
storyide:agent:open-context
```

Alpine 在过渡期接管这些事件，执行当前已有的 `newAgentSession()`、`closeAgentPanel()` 和 `toggleStoryEditorContext()`。事件不携带工具名、参数、project_id 或 provider 字段。

### 4.3 退出条件

当一个 visible slice 的消息/状态/动作全部由 React 消费同一份 snapshot/stream adapter，并通过 focused + full
browser gate 后，才删除该 slice 的 Alpine 可见 markup。任何 slice 未通过回归时保留旧实现，不做半截替换。

### 4.4 0.4.0 已迁移边界

React 已是以下表面的唯一可见 owner：

- Agent header、会话消息、历史折叠、工具过程、composer、授权、审批、提问、错误和 unknown/reconcile 状态；
- 左侧图标导航、设置页 header/section nav；
- 编辑器的故事动作条和内联上下文抽屉；
- 统一 Task Dock 及统计/任务详情切换；
- 故事地图标题栏、交付/工具/返回正文动作。

以下内容在 0.4.0 仍由 Alpine controller adapter 驱动，并且没有对应的 React duplicate visible tree：Markdown 正文
编辑器/预览和工具栏、项目文件树的 CRUD/拖拽、故事地图内容表单、完整故事 context rail 数据面板和设置表单。
它们共享现有 `$root` 状态和 API，后续可以按同一合同继续切片迁移。

## 5. Agent 与工作区垂直切片

0.4.0 的目标是把 Agent 的完整可见交互和工作区关键 chrome 迁入 React，并体现 `beautiful-ui` 复用：

- compact header：Agent、当前章节、状态、图标化新会话和关闭操作；
- context/model metadata row：当前章节入口和模型摘要；
- 与 `beautiful-ui` 一致的 spark mark、hairline border、tight radius、restrained shadow 和 icon action vocabulary；
- React mount 成功/失败时的 fallback；
- assistant message、工作过程、历史导航、审批/提问和 prompt composer 的统一投影；
- 工作区导航、设置 chrome、编辑器上下文、Task Dock 和故事地图标题栏的唯一可见 owner；
- 键盘操作、aria-label、focus-visible、reduced-motion。

## 6. 视觉与交互约定

- 使用现有 StoryIDE `--bg-*`、`--text-*`、`--border-*`、`--accent-*` 语义变量，映射参考库的 `page/canvas/surface/inset/ink/line/accent` 层级。
- 卡片使用 8–12px 圆角和单层 hairline/shadow，不使用装饰性渐变、条纹背景或大面积玻璃效果。
- 文字优先使用现有系统 sans，正文保持可读行高；状态、模型和路径使用紧凑 metadata，不抢占正文标题。
- 所有按钮具备默认、hover、focus、disabled 和 loading 语义；图标按钮必须有可访问名称和 title。
- 150–250ms 状态过渡；`prefers-reduced-motion: reduce` 时关闭位移动画。
- 面板窄屏保持 390px 可用，操作按钮最小触控尺寸不低于 40px。

## 7. 测试合同

### 单元与构建

- React/TypeScript source 可通过 `npm --prefix frontend run typecheck`；
- Vite bundle 可以生成，且 `agent-react.js` 不依赖网络资源；
- build 产物被 FastAPI `/static` 访问；
- React mount failure 不阻断旧 Alpine surface。

### 浏览器

1. Agent 空会话打开时 React chrome 可见，旧 header 不重复显示。
2. 新会话和关闭操作通过 host event 触发原有 Alpine 行为。
3. 当前章节、状态和模型变化能反映到 React chrome。
4. 390px 窄屏无横向溢出，关闭/新建按钮可操作。
5. bundle 缺失或 mount 抛错时仍能打开 Agent、输入消息和查看历史。
6. 现有 Agent runtime、审批、取消、重试、刷新恢复、SSE cursor 和项目隔离回归全部保持通过。

## 8. 回滚策略

- feature flag 或 bundle load failure 时保留旧 Alpine header；
- React slice 不修改后端持久化和事件 schema；
- 任一浏览器 gate 失败，恢复到旧 DOM selector，不删除旧组件；
- 只有 React slice 通过全量 browser gate 后，才在后续阶段删除对应 Alpine markup。

## 9. 完成定义

0.4.0 的迁移出口定义为：

- React/Vite 是 `/` 工作区已迁移可见表面的唯一渲染运行时；
- Agent、工作区 chrome、编辑器故事上下文入口和 Task Dock 使用同一套 React token/component 体系；
- 已迁移 surface 不保留第二套可见 Alpine 交互；Alpine 只保留明确记录的 controller adapter 和 mount failure fallback；
- Python 全量、Node、TypeScript/Vite、Playwright、Docker、依赖审计和健康检查均有记录；Tauri crate 若不在当前工作树，
  必须记录环境边界而不是虚报通过；
- `beautiful-ui` MIT 归属与其他前端依赖 notice 完整保留；
- 生产运行不依赖 CDN、远程素材或 fake provider。

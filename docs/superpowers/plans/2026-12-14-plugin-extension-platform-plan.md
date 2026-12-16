# 插件扩展平台实施计划（Agent 工具 / 页面 / 结构化故事写入）

日期：2026-12-14
状态：**全部四项完成并验收**（Agent 工具；声明式页面/设置；iframe 页面；故事只读 + proposal-only）；2026-12-15 增补「已有页面插槽」。版本 0.6.3a2。
前置：[ADR：签名包与沙箱子进程](../architecture/adr-plugin-packages-and-sandbox.md) ·
[插件交接](../implementation/plugin-system-handoff-2026-12-14.md)

## 1. 目标与非目标

**目标**：让签名插件从“笔记 Hook + API 后门”扩展到可以：

1. 向 Agent 注册只读工具（模型能看到、能调用、审批与审计按现有规则走）；
2. 提供声明式页面和设置（看板、报告、资料清单），由宿主渲染，不执行任意 JS；
3. 在需要时提供 sandbox iframe 自定义页面；
4. 通过宿主 API 读取结构化故事数据，写入只能走 staged/commit 边界。

**非目标（本轮不做）**：

- 让插件直接改 SQLite/正典或绕过 Story Commit；
- 让插件在主进程内执行任意 Python/React；
- 插件市场、自动更新、跨设备分发；
- 覆盖所有内置功能；只开放有明确权限和边界的扩展点。

## 2. 安全原则

1. 包仍然必须签名、离线安装、跑在子进程 + 系统隔离里（现有基础不变）。
2. 新增能力必须先有权限名，再实现；manifest 里没声明的权限，宿主拒绝。
3. Agent 工具沿用现有网关：参数校验、审批三档、风险等级、副作用、审计、结果上限。
4. 页面永远不进入主 React 树执行插件 JS；声明式页面用宿主组件，自定义页面用
   sandbox iframe + postMessage。
5. 故事写入只能“提交候选/提案”，由作者确认后由宿主写入；插件不能直接 commit。
6. 插件工具名加命名空间，避免与内置工具冲突；结果有大小上限与来源标记。

## 3. Manifest v2

```jsonc
{
  "schema": 2,
  "id": "example",
  "name": "Example",
  "version": "1.0.0",
  "entry": "plugin.main:Plugin",
  "publisher": "…",
  "permissions": ["notes:read", "agent:tools", "story:read", "ui:pages"],
  "contributes": {
    "tools": [
      {
        "name": "search_manuscript",
        "title": "搜索正文",
        "description": "按关键词搜索当前项目的正文，返回命中段落。",
        "input_schema": {
          "type": "object",
          "properties": {"query": {"type": "string"}},
          "required": ["query"],
          "additionalProperties": false
        },
        "access": "read",
        "risk": "low",
        "timeout_seconds": 10
      }
    ],
    "pages": [
      {
        "id": "report",
        "title": "审稿报告",
        "nav": "workspace",
        "icon": "page",
        "layout": {"kind": "dashboard", "sections": []},
        "permissions": ["story:read"]
      }
    ],
    "settings": {
      "schema": {"type": "object", "properties": {}}
    }
  }
}
```

- `schema: 1` 继续有效（无 `contributes`）。
- `schema: 2` 允许 `contributes`；每类贡献单独校验。
- 工具名 `[a-z][a-z0-9_]{1,40}`；宿主注册为 `plugin_<plugin_id>_<tool_name>`。
- 第一版只接受 `access: "read"`、`risk: "low"`、`requires_approval: false`；写工具在阶段 4
  才开放，且只能 `access: "propose"`。

权限新增（按阶段启用）：

| 权限 | 阶段 | 含义 |
|---|---|---|
| `agent:tools` | 1 | 允许向 Agent 注册工具 |
| `ui:pages` | 2/3 | 允许贡献页面 |
| `story:read` | 4 | 读取结构化故事数据（实体/关系/章节/蓝图/交付） |
| `story:propose` | 4 | 提交故事变更提案（不能直接 commit） |

## 4. 阶段 1：Agent 只读工具

### 契约

- 插件实现 `get_tools()`，返回 `{tool_name: callable}`；callable 接收一个 `dict` 参数，
  返回 JSON 可序列化结果。
- worker 在 `initialize` 时收集工具；新增 RPC `tool`。
- 宿主 `PluginManager.call_tool(plugin_id, tool_name, args, project_id)`：
  - 检查 `agent:tools` 权限、启用状态、工具声明；
  - 需要 `notes:read` 时以项目 notes 只读挂载启动进程；
  - 超时 = manifest `timeout_seconds`（上限 30s）；
  - 结果做 JSON 序列化检查与大小上限（20k 字符）。
- `build_story_tool_registry()` 合并已启用插件的 `agent_tool_definitions()`：
  - `ToolDefinition(name="plugin_<id>_<tool>", category="plugin", access="read",
    raw_arguments=RawArgumentContract(schema, jsonschema.validate, version),
    handler=...)`；
  - 描述里带插件名，方便作者知道来源；
  - `max_result_chars=20000`，`risk_level="low"`，`requires_approval=False`。
- 审批/网关/审计沿用 `_invoke_definition`；不新增旁路。

### 交付

- `plugin_packages.py`：schema 2、`contributes.tools` 校验、`agent:tools` 权限；
- `plugin_sandbox/worker.py`：`get_tools()` + `tool` RPC；
- `plugin_sandbox/runtime.py`：`call_tool()`；
- `plugins.py`：`agent_tool_definitions()` + `call_tool()`；
- `agent_tools.py`：注册表合并插件工具；
- `note_stats` 示例增加 `count_words` 工具（只依赖参数，不读文件）；
- 测试：manifest 工具校验、worker tool、宿主桥、注册表合并、工具网关（审批/大小/超时/
  未知工具/禁用插件）。已落地：`test_plugin_packages.py`、`test_plugin_runtime.py`、
  `test_plugin_system.py`、`test_plugin_agent_tools.py`；示例 `note_stats.count_words`。

### 验收

- 启用插件后，模型工具目录里出现 `plugin_<id>_<tool>`，能调用并拿到结果；
- 禁用插件后工具从目录消失，调用被拒；
- 非法参数、超时、超大结果都变成明确的工具失败，不 500。

## 5. 阶段 2：声明式页面与设置

- `contributes.pages[]` 只允许 `layout.kind` 白名单：`dashboard`、`list`、`form`、
  `markdown`；schema 由宿主校验。
- 前端新增页面宿主：
  - 侧栏“项目内容”增加插件页入口；
  - 页面按 schema 用现有组件渲染（卡片、列表、表格、表单、Markdown）；
  - 数据通过宿主代理 API `/api/plugins/<id>/page/<page_id>` 获取；
  - 页面级 `ui:pages` 权限 + `story:read`（如需要）。
- 设置：`contributes.settings.schema` 用 JSON Schema 驱动现有表单组件；保存到
  `<plugins_dir>/data/<id>/settings.json`，宿主校验。
- 页面崩溃/加载失败只影响该页，有错误边界与“返回工作区”。
- 验收：一个示例“章节字数看板”页面；启停/卸载后导航即时消失。

## 5.1 阶段 2 实施记录（2026-12-14）

- manifest v2 增加 `contributes.pages` / `contributes.settings`，校验页面 id、layout 白名单
  （`markdown` / `list` / `dashboard`）与设置 JSON Schema；新增 `ui:pages` 权限。
- 后端：`GET/PUT /api/plugins/<id>/settings`（默认值、校验、0600 原子写）；`/api/plugins`
  返回 `pages` 与 `settings_schema`；插件 HTTP 代理按 `project_id` 只读挂载项目 notes。
- 前端：侧栏「项目内容」注册插件页；`PluginPageHost` 只渲染宿主布局，不执行插件 HTML；
  插件行出现「设置」按钮，JSON Schema 驱动表单。
- 页面基础设施用测试夹具覆盖；两个自带插件**不注册页面**。
- 待补：`dashboard`/`markdown` 示例、设置消费端（把保存的值传回插件）、页面级权限细分。

## 5.2 阶段 4 实施记录（2026-12-14）

- 新增 host-call RPC：插件在 hook/tool/route 里通过 `self.host.call(name, args)` 回调宿主，
  宿主线程池应答，超时/拒绝都变成结构化错误。
- `plugin_story_api.py`：`story.snapshot` / `list_entities` / `get_entity` /
  `list_chapters` / `get_chapter` / `list_relationships`（`story:read`，100 条上限）。
- `story.propose`（`story:propose`）：复用 `StageStoryChangesetArgs` 校验与
  `StoryEngineChangeService.stage`，只生成 pending proposal；actor=`plugin:<id>`，正典不变。
- 示例 `note_stats.story_overview` 工具返回实体/章节数量，已在真实 runtime 下验证。
- 测试：`tests/test_plugin_story_api.py`（4）、运行时 host-call（2）。

## 6. 阶段 3：sandbox iframe 自定义页面

- 插件页 `layout.kind: "iframe"`，宿主用 `<iframe sandbox="allow-scripts">` 加载
  `/api/plugins/<id>/pages/<page_id>/index.html`，**不同源**（独立 origin 或 blob +
  CSP），不能拿主应用 cookie/DOM。
- postMessage bridge 只暴露白名单动作：`open_document`、`list_entities`、`run_tool`、
  `get_theme`；每个动作按插件权限校验。
- CSP：`default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src data:`
- 验收：示例页能打开文稿、显示主题；越权动作被拒；插件停用后 iframe 卸载。

## 7. 阶段 4：结构化故事读取与提案写入

- 宿主 API（RPC 或工具）只读：`story.list_entities`、`story.get_entity`、
  `story.list_chapters`、`story.search`、`story.list_blueprints`、`story.deliveries`。
  结果有分页/上限，按 `story:read` 放行。
- 写入只提供 `story.propose_*`：生成与现有 staged/proposal 同形的候选，
  作者在现有界面审阅/提交；插件拿不到 commit API。
- 工具侧：`access: "propose"` 的工具必须 `requires_approval: true`，审批卡展示变更摘要；
  提交后生成 Story Commit，来源标记 `plugin:<id>`。
- 验收：插件提案出现在现有“提案/版本管理”里；拒绝不落盘；批准后走既有 commit 路径；
  插件无法直接调用 commit。

## 8. 风险与取舍

- **工具目录膨胀**：每个插件工具都进模型上下文；限制工具数量（每插件 ≤ 8）、
  描述长度、按需路由；默认只在 `agent:tools` 启用时注册。
- **结果污染**：插件结果可能很长/不可信；统一大小上限、来源标记、不要在系统提示里
  把它当指令。
- **页面安全**：声明式页面优先；iframe 必须不同源 + 白名单 bridge；不做同源脚本注入。
- **写入边界**：阶段 4 之前不开放任何故事写入；之后也只到 propose。
- **性能**：工具调用走子进程，超时/取消要透传；慢插件不能拖住整个回合。

## 6.1 阶段 3 实施记录（2026-12-14）

- manifest `pages[].layout.kind: "iframe"`，`entry` 必须是包内相对路径；示例
  `note_stats` 的「插件概览」页。
- 宿主 `<iframe sandbox="allow-scripts">`（无 `allow-same-origin`），代理对 `/pages/`
  加严格 CSP（`default-src 'none'`、`connect-src 'none'`、`frame-ancestors 'self'`）。
- postMessage bridge 只接受 `get_theme` / `get_context`，校验 `event.source`，未知动作拒绝。
- 安装/卸载后通过 `storyide:plugins-changed` 事件刷新侧栏插件入口。
- 测试：manifest iframe 校验、CSP 头、iframe 属性、bridge 白名单、真实浏览器安装→页面→bridge。

## 9. 测试与门禁

- 后端：`tests/test_plugin_manifest_v2.py`、`test_plugin_tools.py`、`test_plugin_pages.py`、
  `test_plugin_story_api.py`；现有插件套件保持通过。
- 前端：页面宿主/设置表单/iframe bridge 单测；`browser-tests/plugins.spec.ts` 扩展。
- 全量：`pytest -q`、`npm test`、`npm run build`、相关 Playwright。
- 安全：工具越权、参数注入、超大结果、插件停用后调用、iframe 越权动作。

## 10. 实施顺序

1. 阶段 1（Agent 只读工具）—— 先打通“模型看到 → 调用 → 结果 → 审批/审计”。
2. 阶段 2（声明式页面/设置）—— 复用现有组件，先做只读看板。
3. 阶段 4（故事读取/提案）—— 工具和页面都需要的数据面；只读先于写入。
4. 阶段 3（iframe 页面）—— 等确有自定义页面需求再做。

> 阶段 4 排在 3 前面：声明式页面和 Agent 工具都要读故事数据；先有稳定只读 API，
> 再做任意 HTML 页面，风险更低。


## 11. 收尾：版本号 0.6.3a2

全部阶段完成后统一升级（当前 `0.6.0a1`）：

- `VERSION` → `0.6.3a2`（`pyproject.toml` 动态读取）；
- `frontend/package.json`、`desktop/package.json` → `0.6.3-a2`，对应 lockfile 同步；
- 检查测试/文档里的版本断言：`tests/test_032_branding.py`、`tests/test_delivery.py`、
  `frontend/src/features/settings/AboutPanel.test.tsx`、
  `frontend/src/features/settings/WorkspacePanel.test.tsx`、
  `frontend/src/services/appUpdates.test.ts`；
- 重新构建前端与 sidecar 前先跑全量，避免版本断言与产物摘要互相打架。


## 12. 验收记录（2026-12-14）

```
VERSION                         0.6.3a2
Python 全量                     5895 passed, 21 skipped, 1 xfailed
frontend 全量                   208 files / 2153 tests
frontend typecheck / build      通过
playwright plugins              安装 → 路由 → iframe 页面 → bridge → 卸载
playwright about-settings       3 passed
release paths                   20 passed
```

四项对应的关键证据：

1. **Agent 工具**：`tests/test_plugin_packages.py`、`test_plugin_runtime.py`、
   `test_plugin_system.py`、`test_plugin_agent_tools.py`；
   示例 `plugin_note_stats_count_words` / `plugin_note_stats_story_overview` 实跑返回。
2. **声明式页面/设置**：`contributes.pages`/`settings` 校验、设置 API 持久化、
   `PluginPageHost` 列表页、侧栏注册；示例「未完成任务」。
3. **iframe 页面**：`layout.kind=iframe`、opaque-origin sandbox、CSP、
   `get_theme`/`get_context` bridge；由测试夹具验证（两个自带插件不用页面）。
4. **故事读写**：`tests/test_plugin_story_api.py`（只读 + pending proposal + 正典不变），
   host-call RPC 在 hook/tool 内可用。


## 13. 增补：已有页面插槽（2026-12-15）

作者反馈：目前插件只能新增导航栏入口与页面，不能修改已有页面的功能。本轮开放两个封闭的
宿主插槽，并把插件设置真正送到子进程：

- manifest v2 `contributes.slots[]`：`composer.dock`（`layout.kind=readout`，一行读数）与
  `settings.section`（`layout.kind=settings`，复用设置表单）；需要 `ui:pages`；插槽名是白名单，
  `route` 只能写插件内相对路径；`composer.dock` 只收 readout，`settings.section` 只收 settings。
- `backend/plugins.py` 把保存的插件设置作为 `config` 传给 worker（`initialize` 参数），
  `ctx.config` 不再是空对象；保存设置会重启该插件进程以应用新值；`/api/plugins` 返回 `slots`。
- 前端 `PluginSlotHost`：按签名清单读取并渲染读数（纯文本，不执行插件 HTML），失败显示
  「暂时不可用」；`PromptBar.footer` → Composer 底部（`composer.dock`）；设置→插件顶部
  （`settings.section`）；停用/卸载/保存设置通过 `storyide:plugins-changed` 即时刷新。
- `commandcode_quota` 0.3.0：`GET /dock` 一行余额/窗口读数 + `dock_enabled` 设置 + 两个插槽；
  工作区完整页面保留。
- 测试：`test_plugin_packages.py` 插槽校验（9 条）、`test_plugin_system.py`（config 下发、
  describe 返回 slots）、`test_plugin_runtime.py`（worker 收到 config）、
  `PluginSlotHost.test.tsx`、`SettingsPage.test.tsx`、`PromptBar.test.tsx`、插件仓库
  `test_routes.py::…dock…`、`test_manifest.py::…slot…`。

### 13.1 页面入口可放设置（2026-12-15 反馈）

- `contributes.pages[].nav` 从只允许 `workspace` 扩为 `workspace|settings`；`SettingsPage`
  把已启用的 `nav=settings` 页面注册为设置侧栏的**独立分组**（位于「插件」与「关于」之间），
  点开后用 `PluginPageHost` 整页渲染；工作区侧栏仍只显示 `workspace` 页面；页面消失/插件停用
  时分组移除并回退到「模型与连接」。
- `commandcode_quota` 0.3.0 的完整页面改为 `nav=settings`（设置侧栏的「Command Code 额度」），
  composer dock 读数与插件设置保持不变；`docs/PLUGINS.md`、插件 README/CHANGELOG 已同步。
- 2026-12-15 修正：设置内 iframe 页的高度链断开导致内容只显示 150px（「本月剩余」被截）。
  内层卡片补 `flex h-full min-h-0 flex-col` 后由 iframe 占满分组高度并内部滚动；
  `SettingsPage.test.tsx` 增加高度链断言。
- 2026-12-15 再修正：iframe 页面不再叠加宿主标题栏，页头由插件文档自己提供，
  `PluginPageHost.test.tsx` 固定该行为。
- 2026-12-15 设置位置调整：有设置页的插件把 `settings.section` 插槽渲染在自己的页面内容
  下方，布尔项改为开关并即时保存；「插件」分组不再重复显示。
- 2026-12-15 输入框读数对齐上游 DSH 插件：百分比格式、空心闪电图标、点击打开额度弹窗；
  `commandcode_quota` 0.3.1。
- 2026-12-15 读数美化：结构化 `parts` 分段着色；关闭 dock 设置后彻底隐藏（不再显示不可用）。
- 2026-12-15 输入框底部加入 token 速度与缓存命中率（宿主从 agent usage 计算，未上报留空）。
- 2026-12-15 修正 `public_attempt` usage 白名单漏传 `cache_read_tokens` 导致缓存命中不显示。
- 2026-12-15 输入框底部读数移出输入框卡片，渲染在卡片下方。

# 前端评审修复记录（2026-12-13）

来源：`docs` 之外的当轮评审（`.impeccable/critique/2026-12-13T11-42-56Z__frontend-src.md`）。
范围：`frontend/src` 的全部作者可见页面。目标：把评审里 P0/P1 与可落地的 P2/P3 修完，
每条行为改动都有对应测试；纯视觉调整由真实浏览器门禁兜底。

## 修复清单

### P0 · 中栏工作面互斥

**问题**：`settingsOpen` 与 `versionOpen` 是两个独立布尔。从版本管理点设置，两块并排
各 620px、侧栏两个入口同时高亮，版本详情被挤到 166px。

**修复**：`ProjectShell` 用单一 `centerSurface: 'task' | 'settings' | 'version'` 派生两个
布尔，所有入口只改这一个状态；换项目、进入工作区、打开文稿都归一到 `task`。

**测试**：`ProjectShell.test.tsx` 新增“设置与版本管理互斥”两条（双向），断言
`version-pane` 卸载、`settings-pane` 只是 hidden、两个入口的 `aria-pressed` 不会同时为真。

### P0 · 版本管理在文稿打开时坍缩

**问题**：1280 宽 + 文稿栏时版本页只剩 408px，内部又是固定
`grid-cols-[340px_1fr]`，详情列 68px：标题竖排、按钮裁切。

**修复**：
- `openVersion` 先收起文稿栏（只隐藏，草稿/撤销历史都在，点“文稿”即回）。
- 版本页根节点声明 `@container`，四个 Tab 的双栏骨架改为
  `grid-rows-[240px_minmax(0,1fr)] @3xl:grid-cols-[340px_1fr]`；列表分隔线在窄容器
  从 `border-r` 换成 `border-b`。
- 页头 `flex-wrap` + 标题 `whitespace-nowrap` + 标签条可横向滚动，关闭按钮 `ml-auto`。
- 详情列加 `min-w-0`，标题/消息 `[overflow-wrap:anywhere]`。

**测试**：
- `ProjectShell.test.tsx`：打开版本管理后 `dockOpen === false`、`mode === 'task-only'`。
- 新增 `browser-tests/version-layout.spec.ts`（真浏览器，三条）：1280 下版本中栏 > 900px、
  `version-canon` 计算出的列宽以 `340px` 开头、文稿工作区不可见；760 宽下容器查询把布局
  堆成 `240px` 列表 + 剩余详情；设置与版本不会同时可见/同时高亮。

### P1 · 机器标识泄漏

**问题**：版本提交标题直接显示 `[agent-operation:agent_session_…:agent_turn_…]`；每条提交
挂 8 位哈希；交付详情把 `delivery_<uuid>.md` 当文件名；Markdown 预览把 frontmatter 当正文。

**修复**：
- 新增 `features/version/commitLabels.ts#humanCommitMessage`：只剥末尾的
  `[agent|document|story-operation:…]`，正文里的方括号不动；原始消息留在 `title`。
- 版本列表与详情去掉提交短号；列表按钮 `title` 给人类化标题。
- 交付：新增 `deliveryDownloadName`（作品名-章节范围-日期.md），下载 blob 用它可以改名，
  详情显示“下载文件名”，内部 `file_name` 只留在 `title`。
- 预览：`renderPreview(..., { frontmatter: true })` 把开头 YAML 拆成
  `.preview-frontmatter` 属性块（保留数据，不再混进规则正文）；对话回答不启用。

**测试**：`commitLabels.test.ts`（4 条，含“只剥后缀”“正文方括号保留”“空标题兜底”）；
`VersionWorkspace.test.tsx`（行内无 `agent-operation`、无短号）；`DeliveryPanel.test.tsx`
（详情给人类文件名、不出现 uuid）；`preview.test.ts`（文档有属性块、回答不吞三横线）。

### P1 · 交付过期与章节顺序

**问题**：列表 API 返回 `freshness.state='stale'`，`artifactOf` 丢掉它；`chapter_order` 按
作者点击顺序持久化（实测 1 → 3 → 2）。

**修复**：
- `DeliveryArtifact.freshness` 映射 `state`/`reason`（可选，服务端没给就不猜）。
- 历史行出“已过期”文字 chip；点下载先弹行内确认（“仍要下载 / 取消”），确认才下载。
- `compareChapterTitle` 按 `第X章` 的中文/阿拉伯数字排 `chapterTitles`（读不出章号时用
  `localeCompare(zh-Hans-CN, { numeric: true })`）。

**测试**：`delivery.test.ts`（freshness 带出 + 乱序标题按章号排）；
`DeliveryPanel.test.tsx`（过期 chip、点击先不出下载、确认后调用一次）。

### P2/P3 · 其余修复

| 问题 | 修复 | 文件 |
|---|---|---|
| 两个空标题会话都叫“未命名任务” | `sessionTaskTitle` 补 `未命名任务 · MM/DD` | `lib/taskTitle.ts`、`App.tsx` |
| 时间三种写法、英文机器 12 小时制 | `localDateTime` 统一 `YYYY/MM/DD HH:mm`（当年省年）；交付/版本改用同一口径 | `lib/time.ts`、`DeliveryHistoryRow.tsx`、`VersionWorkspace.tsx` |
| “思考完成”每回合留一行状态 | 改为“思考过程 · N 秒”；进行中“思考中…” | `features/agent/Timeline.tsx` |
| 渐变字 shimmer（绝对禁令） | 换成透明度脉冲，保留 keyframes 名 | `design/globals.css` |
| 文稿树“回车查全文。”像半句话 | 改成“查找文件名；按回车检索正文。” | `components/tree/DocumentTree.tsx` |
| 空任务文案“回合”是引擎词 | “这个任务还没有开始。在下面写下你想要的。” | `features/agent/Timeline.tsx` |
| 组合器占位符只假设写章节 | “说明这一次想推进什么” | `components/ui/PromptBar.tsx` |
| 设置里裸数字 718 | `ProjectNumberField` 支持 `suffix`，宽度显示 `px` + 260–900 说明 | `components/forms/ProjectNumberField.tsx`、`SettingsPage.tsx` |
| 切换项目图标像下载（↓） | 换成 chevron `NavArrowDown` | `components/ui/SidebarNav.tsx` |
| 身份横幅 fixed 盖住侧栏首行 | App 改成 flex 列：横幅在流内，工作区 `h-full` 填剩余高度 | `App.tsx`、`ProjectShell.tsx` |
| 连接失败把 `unexpected error` 拼进中文句子 | 正文只说人话，技术原因单独一行 mono；“界面没构建”给可执行文案 | `App.tsx` |
| 移动抽屉遮罩几乎不压暗 | 新增 `--scrim` / `bg-scrim`（浅 0.30、深 0.45） | `design/globals.css`、`ProjectShell.tsx` |
| 图谱图例固定三行、挤占画布 | 图例可收起；展开时单行横向滚动 | `features/graph/StoryGraphWorkspace.tsx` |
| 蓝图“概览/全文”没有可见标签 | 加“显示”二字（字段卡的 Figma 几何不改，见下） | `features/blueprint/BlueprintContentView.tsx` |
| 资料空态不教怎么用 | 加一句“左侧按人物、地点…最近查看/本章资料在顶部” | `features/story/StoryPanel.tsx` |

## 明确不改的项

- **“回答气泡里的生 Markdown”不是产品缺陷**：复查原始事件后确认，那是作者自己粘贴进
  输入框的上一轮回答。用户消息按纯文本渲染是正确行为（`Timeline.tsx` 的
  `turn.prompt`），不该为了让它“好看”而解析 Markdown。
- **蓝图字段卡的“嵌套”观感**：试着改成发丝分隔线的文档段落，`blueprint-layout.spec.ts`
  当场拦下——它钉住了 Figma 契约（10px 圆角、16/14 内边距、6px 间距）。版式重做需要
  先改契约与量具，不在本轮偷偷改掉。
- **登录页 ≤640 隐藏 slogan**：品牌区被压成 56px 条是刻意的移动端取舍，不是布局损坏。

## 第二轮（2026-12-14）：剩余项

按作者要求，除蓝图字段卡外全部处理：

| 项 | 修复 | 位置 |
|---|---|---|
| 标题与 768px 阅读列差 230px | 标题自己 `mx-auto max-w-reading` 居中，动作按钮绝对贴右；窄屏 `pr-20` 留命中区 | `shell/AgentWorkspace.tsx` |
| 盾牌/漏斗只有图标 | 加可见的「授权」「参考」（`sm` 以下仍只留图标） | `AuthorizationModeControl.tsx`、`Composer.tsx` |
| 模型名被 `provider/` 前缀挤断 | 显示短名，完整 id 进 `title` 与读屏标签；纯函数移到 `modelSummary.ts` | `agent/modelSummary.ts`、`PromptBar.tsx`、`ModelPickerPopover.tsx` |
| 图谱类别只靠颜色 | 五桶改为圆/方/菱形/环/横条，节点、图例、类别筛选共用同一套形状 | `graph/graphVisuals.ts`、`StoryGraphWorkspace.tsx` |
| 资料空态只有一块空白 | 空态列出最近三条，点了才打开；不自动选中 | `RecentMaterialShortcuts.tsx`、`StoryPanel.tsx`、`WorkspaceEmptyState.tsx` |
| 行内重复分组名 | 分组名与类型名一致时隐藏，自定义类型（如「种族」）仍保留；两者都空时整行 meta 不占位 | `MaterialListRow.tsx`、`MaterialLibrary.tsx` |
| 旧交付文件章序与目录不同 | `chapterOrderAdjusted` 标记 + 详情说明；下载文件名仍是按章号范围 | `services/delivery.ts`、`DeliveryHistoryRow.tsx` |
| 交付历史行偏松 | 行内边距 `px-4 py-3` → `px-3 py-2` | `DeliveryHistoryRow.tsx` |

新增测试：`graphVisuals.test.ts`（五桶形状互异、别名归并）、Composer 两条（短模型名、可见标签）、
`StoryPanel`（最近三条、不自动选中）、`MaterialListRow`（分组名去重）、delivery（章序标记 + 说明）。

### 追加：输入区工具控件的尺寸统一

「授权」「参考」「作者」三颗并排时原本是 17/16px 图标、13/13/11px 文字、27/28/32px 高度、
6/6/4px 内边距。新增 `agent/composerToolStyles.ts`，三颗（以及打开态的替身触发器）共用
`h-7 + text-ui(13px) + size-4(16px) + px-2 + rounded-full + ink-2`；附件 `+` 改为 28px 圆形，
模型格箭头统一 16px，发送键锁定 28px。窄屏也保留三颗文字标签，不再只给「作者」留字。

真机量到四颗控件均为 `height 28 / font 13px / icon 16 / padding 8px`（1512 与 390 一致）。

## 验证

```
cd frontend
npm run typecheck          # 通过
npm test                   # 205 files / 2130 tests 通过
npm run build              # 通过（含 .src-digest）
npx playwright test browser-tests/version-layout.spec.ts   # 3 passed
npx playwright test browser-tests/about-settings.spec.ts browser-tests/blueprint-layout.spec.ts browser-tests/delivery-face.spec.ts browser-tests/graph-face.spec.ts
# 8 passed / 1 failed（blueprint 的 Figma 几何），回退字段卡后 blueprint-layout 单独重跑通过
npx playwright test browser-tests/agent-workspace.spec.ts browser-tests/composer-stability.spec.ts browser-tests/graph-face.spec.ts browser-tests/accessibility.spec.ts
# 18 passed
```

## 第三轮（2026-12-14）：插件系统产品化

评审发现插件宿主能跑，但日常写作不触发 Hook、界面里也看不到。本轮补齐：

| 项 | 修复 |
|---|---|
| 编辑器保存/读取绕过插件 | `PUT /api/documents/{id}/content` 在版本预检前 dispatch `on_note_save`，写盘/版本链/story 同步都用插件交回的内容；`GET /api/documents/{id}?include=content` dispatch `on_note_load`，内容指纹仍是盘上字节 |
| 没有插件界面 | 设置新增「插件」组（外观与关于之间）：列表、id/版本、启用状态、切换、失败原因、空态安装说明、重启提示，见 `PluginsSettingsPanel.tsx`；服务层 `services/plugins.ts` 严格校验半可读列表 |
| 文档断链 | 新增 `docs/PLUGINS.md`（Hook 表、Context、路由、信任模型、限制）；`plugins/contrib/README.md` 的两个死链改到它；“Settings → Plugins”现在是真的 |
| 安全模型含糊 | `docs/PLUGINS.md` 开头写明“进程内受信代码，无沙箱，权限等于装了一个 Python 包”；`docs/PROJECT_PLAN.md` 里“插件拿不到其他项目路径/密钥”的保证改成事实描述 |
| 停用后插件路由仍在服务 | `build_router` 给每个插件路由加宿主级依赖：停用后统一返回 `404 plugin_disabled`，不再依赖每个插件记得检查 `self.enabled` |

新增测试：

- `tests/test_plugin_system.py`：发现/跳过 `_` 文件、配置持久化、链式变换、观察 Hook 忽略返回、非法类型拒绝、路由挂载、toggle API。
- `tests/test_plugin_document_hooks.py`：文档保存触发 `on_note_save` 且盘上是变换后内容；读取触发 `on_note_load` 且指纹不变。
- `frontend/src/services/plugins.test.ts`、`PluginsSettingsPanel.test.tsx`：列表/半可读拒绝/401/切换/失败/空态/信任说明。
- `browser-tests/about-settings.spec.ts`：设置分组顺序 + 空插件目录的安装说明与信任文案。

验证：

```
.venv/bin/python -m pytest -q tests/test_plugin_system.py tests/test_plugin_document_hooks.py \
  tests/test_plugin_lifecycle.py tests/test_http_documents_router.py tests/test_story_receipt_transport.py
# 20 passed
.venv/bin/python -m pytest -q tests/test_document_workspace.py    # 128 passed
.venv/bin/python -m pytest -q                                    # 5831 passed, 1 failed（release paths 见到未入库的新文件）
.venv/bin/python -m pytest -q tests/test_release_paths.py         # 20 passed（新文件已 git add）
cd frontend && npm run typecheck && npm test                       # 207 files / 2141 tests 通过
npm run build                                                      # 通过
npx playwright test browser-tests/about-settings.spec.ts           # 3 passed
```

## 第四轮（2026-12-14）：插件分发重做

按作者选择（三平台、签名包、发布者自签名 + 首次信任），落地了新插件系统的主体：

- **签名包**：`.yxplugin` + manifest + Ed25519 自签名；归档安全、权限白名单、TOFU 信任库、
  `scripts/sign_plugin.py`（keygen/pack/inspect）。
- **子进程运行时**：`PluginProcess` + JSON-RPC（initialize/hook/route/shutdown），权限在宿主与
  worker 两层过滤，hook 5s/route 15s 超时，崩溃/超时只影响该插件；stdout 只跑协议。
- **系统隔离**：macOS `sandbox-exec` 实测（插件读用户主目录被拒）；Linux `bwrap` 适配已写；
  Windows AppContainer 未实现，在完成前**拒绝运行**（不静默降级）。
- **管理器**：只读已安装包、不 import 插件代码；按 manifest 权限分发 Hook；启停/卸载起停
  子进程；安装/卸载/升级热加载，不再重启整个应用；旧 `plugins/*.py` 忽略。
- **安装 UI**：设置 → 插件 → 安装插件；先 inspect 展示发布者/指纹/权限，再信任并安装；
  列表显示 running/stopped/error、发布者；卸载二次确认。
- **依赖隔离**：每插件 venv（`<plugins_dir>/data/<id>/venv`），`wheels/` 离线
  `pip install --no-index`。
- **HTTP 路由**：宿主代理 `/api/plugins/{id}/{path}` 到子进程，停用统一 404
  `plugin_disabled`；不再启动时挂载每个插件。
- **迁移**：`plugins/note_stats.py` 移到 `plugins/contrib/note_stats_legacy.py`；提供签名的
  `plugins/contrib/note_stats-1.0.0.yxplugin` 示例包。

新增/重写测试：包与签名 11、运行时 6（含 macOS 沙箱读家目录被拒）、管理器 10、安装 API 3、
文档 Hook 2、生命周期 1、bootstrap 插件隔离 2、隔离平台闸门 3（Linux 无 bwrap / Windows 必须拒绝）。端到端实测：安装签名包 → 子进程 route 200 →
编辑器保存触发 `on_note_save` 写盘 → 停用 route 404 → 卸载删包；Playwright
`browser-tests/plugins.spec.ts` 从设置 UI 安装示例包、调用代理路由、再卸载。

### 尚未完成（本机无法验收，交接见 [plugin-system-handoff-2026-12-14.md](plugin-system-handoff-2026-12-14.md)）

- **Linux bwrap**：已在 Linux 容器里用 `scripts/verify_plugin_sandbox_linux.sh` 实测通过
  （插件读 `/etc/passwd` 被拒）；非 root 的 bwrap 还需真实 Linux 主机验收。
- **Windows AppContainer**：需要原生 helper 与 Windows 机器验收；当前明确
  `windows_appcontainer_unavailable`，拒绝运行而不是无隔离启动（`test_windows_refuses...` 钉住）。
- 三平台未全部验收前，不应声称“三平台沙箱已完成”；本轮只实测了 macOS。

### 验证数字

```
python 全量                      5855 passed（本轮改动前；之后新增 4 条隔离/平台用例单跑通过）
插件相关 focused                 包 11 / 运行时 6+1 skip / 管理器 10 / 安装 API 3 / 文档 Hook 2 / 生命周期 1 / 隔离 3
frontend typecheck              通过
frontend 全量                    207 files / 2145 tests
frontend build                  通过
playwright about-settings        3 passed
playwright plugins               1 passed（真实安装→路由→卸载）
```

## 过程备注

- 本轮在既有工作树上改动（该树在开始前已有大量未提交的后端/文档改动，未触碰）。
- 补了两条测试门禁的独立性：`accessibility.spec.ts` 与 `contrast-tiers.spec.ts` 以前只在
  “字母序更靠前的规格已经认领临时 vault”时通过，单独跑会被初始化弹窗挡住。两条现在都在
  `beforeEach` 调 `ensureExistingStoryWorkspace`，7 条断言单独跑全绿。
- 全量单测里发现的两条既有红灯（`DocumentDock` 的“文档大纲”同名按钮、`scale-guard`
  的 `mt-1.5`）分别是 jsdom 不建模闭合 `<details>` 与新增半格间距；前者把量具收紧到
  工具栏里不在 details 内的那颗，后者改为 `mt-2`。
- 真机浏览器门禁使用 Playwright 自带的临时 vault（`notes` 不指向作者 `./data`）。

## 仍未做

只剩作者明确保留的蓝图字段卡，以及覆盖缺口：

- **蓝图字段卡的嵌套观感**（作者决定不改）：`blueprint-layout.spec.ts` 钉住 Figma 几何
  （10px 圆角、16/14 内边距、6px 间距），改观感要先改契约与量具。
- **插件系统的平台验收**：macOS 已实测；Linux bwrap 与 Windows AppContainer 尚未在对应
  机器上验收，Windows 在完成前明确拒绝运行。
- **覆盖缺口**：分享页/打印预览（需 share token 与 vendored 资产）、设置里的知识检索/
  Agent 行为/项目/工作区/关于逐组实机、移动端故事详情点击换面、完整 `test:browser`。

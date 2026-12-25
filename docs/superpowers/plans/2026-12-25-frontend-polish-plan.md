# 前端完善计划（美观度、实用性与一致性）

- 日期：2026-12-25
- 分支：`feat/frontend-polish`（基于 `origin/main` 的 `1b9470f`，PR #5 合并后新建）
- 评审基线：
  - `npm --prefix frontend run typecheck` 通过
  - `npm exec vitest run src/design/`（在 `frontend/` 下）11 文件 / 75 项通过
  - `npm --prefix frontend run lint` 0 errors / 36 warnings（主要为 `react-hooks/exhaustive-deps`）
  - 13 张实机截图（1440×900 浅/深色、1280×720、390×844）零 `pageerror`、零页面级横向溢出
  - 未覆盖面：演示脚本未命中会话创建接口，**激活对话气泡与流式回复视图**需在实施第一批前补截验证。

---

## 0. 作者已确认永久保留项（以后任何轮次均禁止改动）

- **首页输入框彩虹渐变边**：`frontend/src/design/globals.css` 中的 `.composer-pill-ring` 与 `--composer-ring-gradient` **永久保留，后续任何美化/统一轮次都不得改动或替换为单色边框**。仅允许在不动彩虹渐变边的前提下微调深色模式下的外阴影与内部次级控件对比度；并在 F2-10 同步写入 `docs/design/storyide-ui-spec.md` 作为永久具名保留项，防止后续迭代误改。

---

## 1. 待拍板的设计决策（已完成 Neon 评审，待最终拍板）

在进入第二批视觉统一前，确认以下三项口径：

1. **视觉骨架与主色口径**
   - 现状代码：无缝分栏（`gap-0` + `border-r/l`）+ 靛紫色系（OKLCH `hue 280–282`）
   - 旧文档 `docs/design/storyide-ui-spec.md`：三栏 `window` 圆角卡（`8px` 槽）+ 墨青色
   - 评审建议（推荐）：以当前代码「无缝分栏 + 靛紫色」为准，同步更新 `docs/design/storyide-ui-spec.md`（并写明首页彩虹渐变边为永久保留项）；避免无收益的全局翻新。
2. **主动作按钮（Primary CTA）分工**
   - 现状冲突：同时存在三种写法——页头 `bg-accent`（靛蓝）、空态中心 `bg-ink`（近黑），以及 3 处组件手动覆写 `bg-accent-ink dark:bg-accent dark:text-canvas`（`BlueprintEditor.tsx`、`BlueprintWorkspace.tsx`、`StoryPanel.tsx`）。
   - 评审建议（推荐）：保留规范 §1.4 的两级语义「创建 = `bg-ink`（`variant="primary"`），提交/落定 = `bg-accent`（`variant="accent"`）」，全站同一动作语义一致，并彻底清理上述 3 处 `bg-accent-ink` 手动覆写。
3. **超大组件拆分节奏**
   - `frontend/src/design/module-size-guard.test.ts` 目前只覆盖 4 个文件；实际还有 9 个千行级文件（见 §4.2）。
   - 评审建议（推荐）：本轮不专门做全仓大拆，改到哪块顺手拆清哪块，并把清单里全部 9 个千行文件纳入 `module-size-guard.test.ts` 只降不升的上限基线。

---

## 2. 评审总览

- **总分**：26 / 40（启发式评审及格偏上，信息架构与浅色基础质感扎实，短板在状态一致性、暗色细节、窄屏/移动端与多套交互方言并存）。
- **最强三点（保留）**：
  1. 首页居中构图与专注氛围（Logo + 欢迎语 + 彩虹边输入框 + 快捷起步卡）。
  2. 蓝图页双栏架构（`章节目录` + `全书蓝图` 立意/故事/执行、概览/全文）。
  3. 浅色模式下的表单、等宽模型 ID 与交付预检状态标签可读性。

---

## 3. 分批实施计划

### 第一批：修硬伤与守卫漏洞（P1，立即提升实用性）

每项均先补失败测试（Vitest 或 Playwright），确认失败后再做最小修改。

| 编号 | 问题（实测/截图证据） | 涉及位置 | 修复方案 | 验收标准 |
| --- | --- | --- | --- | --- |
| F1-1 | 文稿全屏时底栏仍显示「推演剧场」 | `frontend/src/shell/ProjectShell.tsx#statusModeLabel` | 派生统一的当前活动面状态；当 `showDock && !showTask`（文稿全屏）且未打开设置/版本管理时，底栏显示「文稿」 | 从任意工作面切到全屏文稿，底栏立即显示「文稿」 |
| F1-2 | 打开设置时，左侧栏「文稿」与「设置」同时高亮 | `frontend/src/shell/ProjectShell.tsx`（传给 `AppNavRail` 的 `documentsOpen`） | `documentsOpen` 必须排除 `settingsOpen \|\| versionOpen` | 同一时刻主导航仅一个核心视图处于激活态（并排查看时除外） |
| F1-3 | 「智能体」标题旁显示 `0`，下方却列着「主执笔 Agent」 | `frontend/src/components/ui/ConversationPanel.tsx`（`data-testid="conversation-count"` 处）、`frontend/src/design/numeric-guard.test.ts` | 标签与数据口径对齐：该徽标渲染的是 `conversations`（对话数），不是智能体数。要么移回「对话」标题旁，要么改为真实智能体计数并保留独立的 `conversation-count` 语义；同步迁移 `numeric-guard.test.ts` 锚点 | 0 对话 + 1 默认智能体时不再出现「智能体 0」的误导 |
| F1-4 | `ConversationPanel` 中主执笔与自定义智能体选中时底部出现刺眼紫色横线 | `frontend/src/components/ui/ConversationPanel.tsx`（主执笔与自定义智能体列表两处 `border-b-2 border-accent`） | 两处均改回中性分隔线 `border-line-soft`，选中态仅作用于智能体项本身（不拖成整块底部的粗紫横条） | 浅/深色下列表分隔克制，不再抢占视觉焦点 |
| F1-5 | 首页语义与视觉 `h1` 倒置（`h1` 是标签栏「主页」14px，`h2`「对话」24px，欢迎语是 20px 灰字） | `frontend/src/components/ui/WorkspaceTabBar.tsx`、`frontend/src/components/ui/ConversationPanel.tsx`、`frontend/src/shell/AgentWorkspace.tsx` | 标签栏内「主页」和任务标题改用 `<span>`；由当前主内容面承担唯一 `<h1>`；侧栏标题「对话」收敛到 `text-title`（20px）以下，首页欢迎语使用 `text-ink` 提高对比 | 首页 `h1` 指向欢迎语且层级高于侧栏标题 |
| F1-6 | 左侧品牌头在所有桌面屏都被截断成 `Yanxu St...` | `frontend/src/components/ui/AppNavRail.tsx` | 根据宽度使用短品牌名（如「砚叙」）或微调字号/宽度，保证 1440/1280 下完整显示不省略 | 桌面截图不再出现 `Yanxu St...` |
| F1-7 | `PLUGINS_DIR` 位于 `NOTES_DIR` 内时，文稿树暴露 `plugins` 系统目录，而角标显示 `0` | `backend/document_service.py`（`register_existing` / `_walk_markdown`）、`frontend/src/components/tree/DocumentTree.tsx` | 在后端文档枚举与注册层排除 `PLUGINS_DIR` 等系统目录（而非仅前端隐藏），确保树显示、快开搜索与「文稿」计数口径完全一致 | 测试 vault 下 `PLUGINS_DIR` 在 `NOTES_DIR` 内时文稿树与搜索均不泄露系统目录 |
| F1-8 | `Button` 尺寸倒挂（`xs` 28px > `sm` 27px，`md` 用非固定 `py-[9px]`）且 `Button` / `Switch` 存在硬编码 `rgba` 阴影 | `frontend/src/components/ui/Button.tsx`、`frontend/src/components/ui/Switch.tsx` | 固定 `Button` 高度档：`xs` = `h-6` 或 `h-7`、`sm` = `h-7` / `h-8`、`md` = `h-9`（保证 `xs <= sm < md` 且符合控件规范）；去掉 `Button.tsx` 的 `filledShadow` 与 `Switch.tsx` 滑块硬编码 `rgba(...)`，改用语义阴影 token | 单元测试校验三档高度单调且全仓无组件级 `rgba` 阴影硬编码 |
| F1-9 | `scale-guard.test.ts` 漏过 15 处小数散值字号（`10.5px` / `11.5px` / `12.5px`） | `frontend/src/design/scale-guard.test.ts`、`frontend/src/features/agent/timeline/ToolCalls.tsx`、`frontend/src/features/agent/timeline/ExecutionActivity.tsx` | 将散值字号正则扩展至任意 `text-[\d+(?:\.\d+)?px]`（保留明确白名单如 `em`），再将 15 处收口到 `text-meta`（12px）/ `text-ui`（14px） | `scale-guard.test.ts` 能拦住任意散值 px，且全仓零违规 |
| F1-10 | 图标原语漏网：多处业务组件残留内联 `<svg>` UI 图标与裸字符 `'✓'`/`'×'` | `ResumeWriting.tsx`、`DocumentDock.tsx`、`TaskBatchItems.tsx`、`AnswerCard.tsx`（8 处）、`ToolCalls.tsx`（7 处）、`SkillsSettingsPanel.tsx`（4 处）、`AgentWorkspace.tsx`（4 处）、`ApprovalCard.tsx`、`Timeline.tsx`、`GoalBar.tsx`、`PluginSlotHost.tsx`、`StoryGraphPanel.tsx` | 将全部 UI 图标内联 `<svg>` 与裸字符 `'✓'`/`'×'` 统一替换为 `iconoir-react` 图标（仅豁免 `ProgressRing`、`PromptBar` 进度环、`graphCanvasParts` 连线图例、`ExecutionActivity` 像素动画等自定义图形），并补单测守卫拦截新增 UI 内联 `<svg>` | 符合 `storyide-ui-spec.md` §9 单一图标库规则且守卫全绿 |
| F1-11 | 暗色模式实心状态色硬编码 `text-white`，对比度跌破 4.5:1（违反规范 §6.7） | `frontend/src/components/ui/ConversationActions.tsx`、`frontend/src/features/agent/TaskBatchItems.tsx`、`frontend/src/features/agent/timeline/ToolCalls.tsx` | 深色下 `--green`/`--red`/`--accent`/`--orange` 亮度较高，将 `text-white` 统一替换为语义前景 token（`text-red-foreground` / `text-green-foreground` / `text-accent-foreground`；橙色实心补 `--orange-foreground` 或改用 `-tint` + `text-orange`） | 深/浅色下状态圆点、删除确认按钮与徽标文字均通过 4.5:1 对比度要求 |
| F1-12 | 生产代码残留浏览器原生阻塞 `window.alert` | `frontend/src/shell/DocumentDock.tsx`（未保存文稿关闭拦截） | 移除 `window.alert?.(...)`，改为与 `MaterialLeaveDialog` / `settings-switch-prompt` 一致的非阻塞确认条或弹窗（保留草稿不丢失，提供保存/放弃/取消路径） | 全仓生产代码零 `window.alert`/`confirm`/`prompt`，关闭未保存文稿体验一致 |
| F1-13 | 旧 `SidebarNav` 下线后，触屏 44px 热区规则与数字守卫已「空转失效」 | `frontend/src/design/globals.css`（`@media (pointer: coarse)` 与旧 `.sidebar-*` 样式）、`frontend/src/design/numeric-guard.test.ts`、`frontend/src/components/ui/SidebarNav.tsx` | 将 `globals.css` 粗指针规则从旧 `aside[aria-label="项目与创作任务"]` / `.sidebar-footer-actions` 迁至现役 `AppNavRail`（`data-testid="app-nav-rail"` / `aria-label="全局导航"`）与 `ConversationPanel`；将 `numeric-guard.test.ts` 锚点迁至现役组件并补齐 `AppNavRail` 文稿计数；清理不再使用的旧 `SidebarNav` CSS | 粗指针下 `AppNavRail` 头尾全部按钮热区 ≥44px，`numeric-guard` 守护现役组件 |
| F1-14 | `token-guard.test.ts` 放行全部方括号任意值，无法拦截 `bg-[#fff]` / `shadow-[...rgba(...)]` | `frontend/src/design/token-guard.test.ts` | 封堵任意值内硬编码色值（`#hex` / `rgb(` / `rgba(` / `hsl(` / `hsla(`），避免组件绕过语义色板 | 任意新增硬编码颜色或 `rgba` 任意值会被 `token-guard.test.ts` 直接拦截 |
| F1-15 | `index.html` 浏览器主题色仍为旧版墨青 `#70868B`，与 `manifest.json`（`#5757C3`）不一致 | `frontend/index.html` | 同步 `<meta name="theme-color" content="#5757C3" />`，并与 `frontend/public/manifest.json` 保持同源一致 | `frontend/index.html` 与构建产物 `dist/index.html` 通过 `tests/test_032_branding.py` 校验 |

---

### 第二批：统一视觉语法与逐页细节精修（P2）

| 编号 | 模块 | 问题（实测/截图证据） | 修复方案 |
| --- | --- | --- | --- |
| F2-1 | 全站交互语法 | 存在 4 种选中态（`bg-accent-tint`+`font-semibold`、`border-l-2 border-accent`、底边线、`bg-inset`、`bg-surface shadow-btn`）；主按钮同时混用 `bg-accent`、`bg-ink` 以及 3 处手写 `bg-accent-ink dark:bg-accent dark:text-canvas`（`BlueprintEditor.tsx` / `BlueprintWorkspace.tsx` / `StoryPanel.tsx`）；退出文案 `返回工作区` / `关闭` / `×` 不统一 | 确立并落地统一语法：① 侧栏列表选中态统一（按 §1 拍板结果）；② 主 CTA 配色统一并清理上述 3 处 `bg-accent-ink` 覆写；③ 整页工作面（设置、版本管理）顶栏返回按钮文案与样式统一 |
| F2-2 | 暗色模式 | 首页暗色 Logo 落在白圆底上像贴纸；热力图空格点（`bg-hover/60`）几乎不可见；禁用态 `授权 · 帮我批准` / `参考` / `发送` 对比度弱；`--green-tint: #23382E` 为硬编码 Hex | 检查并替换/优化 `logo-dark.svg` 透明底或深色衬底；提升暗色热力图空格点与禁用控件对比度；`--green-tint` 改为 OKLCH；**永久保留 `.composer-pill-ring` 彩虹渐变边，不得改动** |
| F2-3 | 首页（含活动热力图） | 第 4 个起步胶囊「发起多角色推演」缺图标；`ChapterActivityHeatmap` 手写切换器未复用 `SegmentedControl`；`5月`→`6月` 月份间距不匀；输入框「上下文用量」虚线圆环无标签 | 给第 4 个胶囊补 `Group` 图标；复用 `SegmentedControl`；修正月份列定位逻辑；为上下文圆环增加清晰的 `title`/可见提示或 `aria` 说明（悬停卡片已有，补充更直观的触发线索） |
| F2-4 | 蓝图页 | 「新章节标题」用虚线框易误读为拖拽区；「风格要求」下分隔线只画一半；底部状态栏把章节叫「任务」；`进入推演剧场` 无明显按钮/链接形态 | 改为实线标准 `field` 输入框；修齐分隔线网格；统一文案「章节」；给 `进入推演剧场` 明确次级按钮/链接样式 |
| F2-5 | 交付页 | 三处重复「还没有可交付的章节」空态文案；宽屏下右侧动作链接（`重新检查` / `去建章节`）距左侧标题过远 | 合并精简冗余空态文案；约束卡片内最大可读宽度或调整动作对齐方式 |
| F2-6 | 图谱页 | `图例 v` 独占第 3 行页头，浪费垂直空间；空画布下缩放/重置控件仍呈高亮可点态；外框贴边发紧 | 将图例合并进工具栏或画布角落折叠浮层；空图谱时弱化/禁用无效画布操作；理顺画布边距 |
| F2-7 | 推演剧场 | 预设卡为平淡无描边灰块且缺图标；副标题出现 `智 / 能体` 断词；`只读沙盒` 胶囊像可点击按钮；默认预设齐全时仍显眼展示「恢复缺失的默认预设」 | 对齐卡片样式与描边语言、补分类图标；优化换行与 `text-wrap: pretty`；区分状态徽标与可点击按钮；按需展示恢复按钮 |
| F2-8 | 故事资料 & 智能体 & 版本管理 | 故事资料漏斗/刷新无文字标签；智能体窄居中宽度与全站节奏不协调、卡片中间大段空白；版本管理左侧提交备注框尾距过紧 | 补齐可访问名称与清晰 hover 提示；统一工作面容器最大宽度节奏；调整备注框与按钮间距；统一空态按钮配色 |
| F2-9 | 文稿页 | 顶部叠加 3 条横栏，两个不同面板折叠图标上下重叠；左侧 `查找:` 输入框过窄；`导出全部` / `全书替换` 挤成第二行 | 精简顶栏层级、消除重复折叠按钮；优化文件树头部操作布局，确保搜索框有充足可用宽度 |
| F2-10 | 规范文档同步 | `docs/design/storyide-ui-spec.md` 与当前代码（靛紫、无缝分栏、实际选中态）存在漂移 | 同步更新规范文档，将**首页输入框彩虹渐变边（`.composer-pill-ring`）写为永久保留项**，并在 `token-guard.test.ts` 中评估覆盖 `frontend/src/**/*.css` |
| F2-11 | CSS 字号与注释清理 | `frontend/src/design/globals.css` 中代码块语言标签 `.preview-code-wrap[data-code-lang]::before` 写了 `0.6875rem`（11px，低于 12px 辅助字下限），`.preview-code-copy` 硬编码 `0.75rem`，且顶部注释仍写「12px 已退休、UI 基准 13px」 | 两处字号统一收口到 `var(--text-meta)`，同步修正过时注释 |
| F2-12 | 全局导航无障碍语义 | `frontend/src/components/ui/AppNavRail.tsx` 中工作面导航按钮使用 `aria-pressed`，而 `ConversationPanel.tsx` 使用 `aria-current="true"`，语义不一致 | 将主导航栏页面切换项统一改为 `aria-current="page"`，同步更新 `AppNavRail.test.tsx` |
| F2-13 | 遗留主题帧兼容层 | `ProjectShell.tsx` 存在 `useFramePageSurface = (settingsOpen && viewportWidth < 1800) \|\| ...` 与 `globals.css` 的 `[data-theme-frame='legacy-page']` 兼容层，导致部分工作面切换时 `--canvas` 跳变为 `--page` | 评估并收口遗留 `legacy-page` / `--figma-v2-*` 映射与 `1800px` 神秘阈值，保证全局表面底色一致 |

---

### 第三批：响应式、分屏体验与工程健康（P1/P2 收尾）

| 编号 | 范围 | 问题（实测/截图证据） | 修复方案 |
| --- | --- | --- | --- |
| F3-1 | 设置 + 文稿分屏 | 1440px 下强制 50/50 并排，文稿 `查找:` 裁切、设置首屏截断「模型设置」、出现 `供应 / 商与模型。` 断词 | 打开设置时默认收起或缩窄文稿栏（提供明确的一键并排入口）；梳理「共享供应商池（1 已配置）」与「模型设置（离线模式）」之间的文案桥接，避免作者困惑 |
| F3-2 | 1280×720 笔记本 | 双侧栏 `156 + 264 = 420px` 占去约 1/3 屏宽；首页「章节活动」月份轴与说明掉出首屏 | 在中等宽度（如 `≤1360px`）默认收窄 `AppNavRail` 为紧凑图标轨或自动记忆折叠态；适当收紧首页垂直间距与 Logo 尺寸，保证 720px 高下核心内容完整可见 |
| F3-3 | 390×844 移动端 | 常驻 48px 窄轨堆 13+ 无文字图标；热力图右侧截断 `8月`；输入框控制行截断为 `授权` / `未配置`；底部保留桌面版号 | 移动端改用顶栏菜单抽屉或精简底部导航；热力图在窄屏展示近 12–16 周或明确横向滚动；优化输入框控制行折行宽度与短标签；隐藏非必要开发版号 |
| F3-4 | 激活对话视图补审 | 本次未截到激活对话气泡、流式输出、审批卡、工具调用展开状态 | 修正脚本使用真实后端创建会话路径，补拍浅/深色 + 1280px 激活对话截图，重点核查 `ToolCalls` 改用 12/14px 后的密度与可读性 |
| F3-5 | ESLint 与巨型模块 | 36 条 `react-hooks/exhaustive-deps` warnings；`Composer.tsx`（2574）、`ProjectShell.tsx`（1849）、`DocumentDock.tsx`（1678）、`AgentsWorkspace.tsx`（1326）等 9 个千行文件未受控 | 在修改相关文件时顺手修复 warning，并在 `module-size-guard.test.ts` 中记录当前上限防止继续膨胀 |

---

## 4. 附录：重点核查文件与当前行数

### 4.1 主要涉及源码

- 壳层与导航：`frontend/index.html`、`frontend/public/manifest.json`、`frontend/src/shell/ProjectShell.tsx`、`frontend/src/shell/AgentWorkspace.tsx`、`frontend/src/shell/DocumentDock.tsx`、`frontend/src/components/ui/AppNavRail.tsx`、`frontend/src/components/ui/ConversationPanel.tsx`、`frontend/src/components/ui/ConversationActions.tsx`、`frontend/src/components/ui/WorkspaceTabBar.tsx`、`frontend/src/components/ui/Button.tsx`、`frontend/src/components/ui/Switch.tsx`、`frontend/src/components/ui/PromptBar.tsx`
- 设计系统：`frontend/src/design/globals.css`、`frontend/src/design/scale-guard.test.ts`、`frontend/src/design/token-guard.test.ts`、`frontend/src/design/numeric-guard.test.ts`、`frontend/src/design/module-size-guard.test.ts`
- Agent 与时间线：`frontend/src/features/agent/ChapterActivityHeatmap.tsx`、`frontend/src/features/agent/ResumeWriting.tsx`、`frontend/src/features/agent/TaskBatchItems.tsx`、`frontend/src/features/agent/GoalBar.tsx`、`frontend/src/features/agent/Timeline.tsx`、`frontend/src/features/agent/timeline/AnswerCard.tsx`、`frontend/src/features/agent/timeline/ApprovalCard.tsx`、`frontend/src/features/agent/timeline/ToolCalls.tsx`、`frontend/src/features/agent/timeline/ExecutionActivity.tsx`
- 各工作面：`frontend/src/features/blueprint/BlueprintWorkspace.tsx`、`frontend/src/features/blueprint/BlueprintEditor.tsx`、`frontend/src/features/delivery/DeliveryPanel.tsx`、`frontend/src/features/graph/StoryGraphWorkspace.tsx`、`frontend/src/features/simulation/SimulationStageWorkspace.tsx`、`frontend/src/features/settings/SettingsPage.tsx`、`frontend/src/features/settings/SkillsSettingsPanel.tsx`、`frontend/src/features/version/VersionWorkspace.tsx`、`frontend/src/features/story/StoryPanel.tsx`、`frontend/src/features/story/StoryGraphPanel.tsx`、`frontend/src/features/agents/AgentsWorkspace.tsx`、`frontend/src/features/plugins/PluginSlotHost.tsx`
- 后端文稿枚举与规范文档：`backend/document_service.py`、`docs/design/storyide-ui-spec.md`

### 4.2 当前千行级组件清单（仅统计非测试 `.tsx`）

| 文件 | 行数 | 当前是否被 `module-size-guard` 约束 |
| --- | :---: | :---: |
| `frontend/src/features/agent/Composer.tsx` | 2574 | 是（上限 2584） |
| `frontend/src/shell/ProjectShell.tsx` | 1849 | 否 |
| `frontend/src/shell/DocumentDock.tsx` | 1678 | 否 |
| `frontend/src/features/agents/AgentsWorkspace.tsx` | 1326 | 否 |
| `frontend/src/features/agents/AgentSubPages.tsx` | 1259 | 否 |
| `frontend/src/features/simulation/CustomAgentDialog.tsx` | 1233 | 否 |
| `frontend/src/features/settings/SkillsSettingsPanel.tsx` | 1226 | 否 |
| `frontend/src/features/graph/StoryGraphWorkspace.tsx` | 1163 | 否 |
| `frontend/src/features/simulation/SimulationStageWorkspace.tsx` | 1141 | 否 |
| `frontend/src/shell/AgentWorkspace.tsx` | 1056 | 否 |
| `frontend/src/features/agent/ChapterReviewReport.tsx` | 1031 | 否 |

*(注：`EntityDetailPanel.tsx`、`StoryPanel.tsx`、`Timeline.tsx` 已在 `module-size-guard.test.ts` 中受限。)*

---

## 5. 验证命令

每批改动结束后执行：

```bash
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run lint
npm --prefix frontend run build
```

涉及布局、对比度、窄屏与文档树时，补充浏览器门禁与定点回归：

```bash
npm --prefix frontend run test:browser
# 定点快速验证暗色对比度与窄屏三档：
npx --prefix frontend playwright test browser-tests/contrast-tiers.spec.ts browser-tests/narrow-faces.spec.ts
```

涉及 `frontend/index.html` / `manifest.json` / `logo*.svg` 品牌资产改动时，补跑后端品牌一致校验：

```bash
.venv/bin/python -m pytest -q tests/test_032_branding.py
```

（若修改了文档引用，一并运行 `.venv/bin/python scripts/docs_anchor_check.py`。）

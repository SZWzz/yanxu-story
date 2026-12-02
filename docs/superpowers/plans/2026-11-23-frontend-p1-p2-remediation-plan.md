# 前端 P1–P2 整改计划（2026-11-23）

来源：2026-11-22 的只读前端审计（真后端 + 真浏览器，7 个工作面 × 浅/深 × 390/749/900/1280/1440/1920）。
审计结论：**无 P0**；对比度、焦点环、reduced-motion、typecheck、1928 条单测全部干净。
本计划只处理审计列出的 4 项 P1 与 11 项 P2，不重做视觉体系、不新增功能面。

## 执行口径

- 每项**先写会红的判据**（单测或浏览器用例），确认红，再改实现，再跑相关套件。
- 只动 `frontend/`；不改后端契约、不碰 `data/.storyide`、不调真实 Provider。
- 浏览器门一律用一次性 vault（`playwright.config.ts` 与 `isolatedBackend.ts` 已保证）。
- 每阶段结束更新本文件的「阶段状态」并记录验证命令与读数。
- 不操作 Git index，不提交、不推送。

## 基线（2026-11-23 实测）

| 项 | 读数 |
| --- | --- |
| `npm run typecheck` | 通过 |
| `npm test` | 180 文件 / 1928 用例全通过（24.7s） |
| `npm run build` | 通过，357 个产物文件，无 map |
| 首屏传输 | 921.2KB（logo 622KB + JS 275KB + CSS 19KB） |
| 深色首屏闪白 | 约 500ms（300KB/s 限速下 t=891→1468ms） |
| 1440 文稿栏 | 676px → `narrow=true`，树覆盖 288px，压正文首行 269px |
| 图谱 390 coarse | 节点 19px、范围切换 28px、资料切换 24px |
| 对比度 | 7 面 × 浅/深，0 处低于门槛 |

---

## P1（4 项）

### P1-1 文稿树覆盖层：阈值、出口、焦点

**问题**：`DocumentDock.tsx:137` 用文稿栏自身宽度 `< 760` 判「窄」，1440 窗口下文稿栏 676px 直接进窄态，树变成 `absolute` 覆盖层（`:550`），压住正文首行 269px、空态说明 41%；且无 Escape、无点外关闭、无遮罩、无 `role="dialog"`，焦点能 Tab 到背后页面（实测第 17 个 Tab 落到 `BODY`）。

**判据（先红）**
1. 单测 `DocumentDock.test.tsx`：给定容器宽 676px、窗口宽 1440px 时，树必须是并排（`position: static`）。
2. 浏览器 `document-tree.spec.ts`：1440 下开树 → 正文首行 `x` 不被树覆盖；`Escape` 关闭；点正文区关闭；焦点不逃出覆盖层。
3. 保留既有断言：390 下仍是覆盖层、选中文档后自动收起（`ui-review-regressions.spec.ts:150`）。

**实现**
- 阈值改为**窗口宽度**（`window.innerWidth < 760`，或复用 `LAYOUT.narrowBreakpointPx` 语义），并保留 `ResizeObserver` 监听窗口尺寸。
- 覆盖态补齐：`role="dialog"` + `aria-modal="true"` + `aria-label="草稿树"`、遮罩、`Escape` 关闭、点遮罩关闭、Tab 焦点圈（复用 `Composer.tsx:595` 的 focus-trap 写法，抽成 `src/lib/focusTrap.ts`）。
- 打开文档后仍自动收起（现状保留）。

**风险**：`document-tree.spec.ts:339` 与 `document-reading.spec.ts:89` 依赖当前行为，需同步更新断言而不是放宽。

### P1-2 首屏 logo 瘦身

**问题**：`logo.svg` 487KB / `logo-dark.svg` 357KB，都是 705×820 的 base64 PNG 塞进 SVG；`AgentWorkspace.tsx:473/482` 用 `dark:hidden`/`dark:block` 切换，CSS 隐藏不阻止下载，**两张都下**。logo 占首屏传输 68%。

**判据（先红）**
1. 单测/脚本：`frontend/public/logo*.svg` 单文件 ≤ 120KB。
2. 浏览器 `home-logo.spec.ts` 扩展：冷启动只请求当前主题那一张（`page.on('request')` 计数）。
3. 保留：`tests/test_032_branding.py` 的矢量/无渐变/尺寸断言；`home-logo.spec.ts` 的可见性与 `naturalWidth > 0`。

**实现**
- 用 `frontend/brand/yanxu-logo-lockup{,-dark}.png` 重新生成 480×558 的 WebP（实测 56KB / 64KB），内嵌进 SVG（已验证 Chromium 能解码 `data:image/webp`）。
- 两张图加 `loading="lazy"`：实测 `display:none` 的那张不会下载，切主题时才拉（`/tmp/lazy-reveal-test.mjs` 已验证）。
- 若 WebP 在目标浏览器不可接受，退路是 480×558 PNG（193KB / 167KB），仍比现状小 60%。

**风险**：`tests/test_032_branding.py` 会读 SVG 内容做断言，需确认 `viewBox` 与无渐变仍成立。

### P1-3 深色首屏闪白

**问题**：`index.html:2` 写死 `data-theme="storyide-dark"` 但没有 `class="dark"`，主题要等 `App.tsx:61` 的 `hydrate()` 在 `useEffect` 里跑完才落地；`color-scheme` 在 hydrate 前是 `normal`。

**判据（先红）**
1. 浏览器 `theme.spec.ts` 新增：`addInitScript` 写 `localStorage['storyide.theme.v1']='dark'`，在 `DOMContentLoaded` 时 `document.documentElement.classList.contains('dark')` 必须为 `true`。
2. 同用例断言 `getComputedStyle(html).colorScheme === 'dark'`。

**实现**
- 把 `public/desktop-appearance.js` 扩成通用引导脚本（改名 `theme-boot.js`，保留旧文件做兼容或直接替换引用）：读 `localStorage['storyide.theme.v1']`，`system` 时读 `matchMedia`，在 `<head>` 里同步落 `class` 与 `data-theme`。
- `index.html` 与 `public/login.html` 同步引用；`login.html` 目前写死 `color-scheme: dark`，一并按同一脚本处理。
- 无 CSP（已确认后端未下发 `Content-Security-Policy`），内联脚本可用；仍优先用外部文件以保持 `dist` 摘要一致。

**风险**：`theme.spec.ts` 现有「跟随系统」用例依赖 `hydrate()` 的时序，需确认引导脚本不覆盖作者已存偏好。

### P1-4 图谱清单替代 + 触屏目标

**问题**：`docs/FUTURE_WORK.md:46` 明文要求保留「图的清单替代」，实测图谱面 `<ul>`/`<table>` 替代视图 0 个；画布 `role="application"` 无 `aria-label`；390 coarse 下节点 19px、范围切换 28px、资料切换 24px；`globals.css:760` 的 44px 白名单没有图谱。

**判据（先红）**
1. 浏览器 `graph-face.spec.ts` 新增：图谱面存在「列表」视图切换，切过去后节点与关系各是一张可读的表/列表，且与服务端 `graph.nodes/edges` 数量一致。
2. 同用例：390 coarse 下范围切换、类型筛选、节点按钮的 `boundingBox().height >= 44`。
3. 无障碍：画布容器有可访问名称。

**实现**
- 新增 `viewMode: 'canvas' | 'list'`，工具条加一组 `ToggleButtonGroup`（复用现有 `图谱范围` 的写法）。
- 列表视图复用 `LinkList`（`StoryGraphWorkspace.tsx:1284`）的呈现，节点表列「名称 / 类型 / 状态 / 关系数」，关系表列「起点 / 关系 / 终点」。
- 画布加 `aria-label="可交互图谱画布"`（ReactFlow 的 `role="application"` 在容器上，`aria-label` 需透传或包一层）。
- `globals.css` 的 coarse 白名单加入图谱工具条与节点按钮（`min-height: 44px`）。

**风险**：列表视图不能变成第二套导航；只做「同一投影的另一种读法」。

---

## P2（11 项）

| # | 项 | 判据 | 实现要点 |
| --- | --- | --- | --- |
| P2-1 | 交付 `no_chapters` 死路 | 浏览器：预检为 `no_chapters` 时存在「去建章节」入口，点击后到蓝图面 | `DeliveryPanel.tsx:53` 旁加动作，复用 `onOpenBlueprint` 或新增 `onOpenBlueprintBook` |
| P2-2 | `aria-expanded` 缺 `aria-controls` | 单测：技术诊断、读取全文、章节面板三处成对 | `Timeline.tsx:174`、`ChildRuns.tsx:206`、`ChapterTaskPanel.tsx:228` 补 id 与 `aria-controls` |
| P2-3 | 无 `<main>` 地标、无跳过链接 | 浏览器：`main` 存在且唯一；Tab 第一下能到「跳到正文」 | `ProjectShell.tsx:706` 根 div 内加 `<main>`；加 skip link |
| P2-4 | `prefers-reduced-transparency` 未实现 | 单测：CSS 含该媒体查询；遮罩在 reduce 下不透明 | `globals.css` 加媒体查询，11 处 `bg-*/NN` 遮罩与 1 处 `backdrop-blur` 降级 |
| P2-5 | 无根级 ErrorBoundary | 单测：子树抛错时显示恢复界面而非白屏 | 把 `LazyFeatureRegion` 的边界抽成通用 `ErrorBoundary`，包住 `ProjectShell` |
| P2-6 | manifest 颜色与 token 不一致 | 单测：`background_color` 等于 `--canvas` 的 sRGB | 改 `manifest.json:9`；同步 `shell.spec.ts:117` 的断言 |
| P2-7 | 扩展属性两个并列按钮 | 单测：展开态只有「收起扩展属性」 | `MaterialFieldsSection.tsx:402` 的「编辑」改为在展开区内 |
| P2-8 | 首屏 `/api/story/projects` 请求两次 | 浏览器：首屏该请求计数为 1 | `App.tsx:78` 与 `ProjectSetupDialog.tsx:56` 去重（共享一次读取或加缓存） |
| P2-9 | `document.title` 不更新 | 单测：选中任务后标题含任务名 | 在 `ProjectShell` 或 `App` 加 `useEffect` 写 `document.title` |
| P2-10 | 无 lint/format 配置 | `npm run lint` 可跑且 0 error | 加 `eslint.config.mjs`（flat config）+ `typescript-eslint` + `react-hooks`；`no-unused-vars` 用 `^_` 约定（实测 45 error → 1 error） |
| P2-11 | 巨型组件、几乎不 memo | 单测：流事件只重渲染变化的回合 | `Timeline.tsx` 的 `TurnRow` 加 `memo`，`eventsByTurn` 与 `onOpenSettings` 稳定化 |

**P2-10 的边界**：`noUncheckedIndexedAccess` 实测 658 处错误，**本轮不启用**，只记名。lint 只上「能立刻全绿」的规则集，不为了变绿去关规则。

---

## 阶段顺序与依赖

1. **阶段 A（P1-1）**：文稿树。独立，改动集中在 `DocumentDock.tsx` + 两个 spec。
2. **阶段 B（P1-2 + P1-3）**：首屏。两者都动 `index.html`/静态资源，一起验证首屏读数。
3. **阶段 C（P1-4）**：图谱。独立，改动集中在 `StoryGraphWorkspace.tsx` + `globals.css`。
4. **阶段 D（P2-1…P2-9）**：逐条小改，每条一个提交粒度的验证。
5. **阶段 E（P2-10 + P2-11）**：工程闸门与渲染性能，最后做，避免 lint 噪音干扰前面阶段。

## 验证命令

```bash
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser -- browser-tests/document-tree.spec.ts browser-tests/home-logo.spec.ts browser-tests/theme.spec.ts browser-tests/graph-face.spec.ts
.venv/bin/python -m pytest -q tests/test_032_branding.py tests/test_backend_bootstrap.py
```

首屏读数用 `performance.getEntriesByType('resource')` 的 `transferSize` 求和，与基线 921.2KB 对比。

## 阶段状态

**全部完成。** 实施与验证记录见 [2026-11-23 整改记录](../../implementation/reviews/2026-11-23-frontend-p1-p2-remediation.md)。
最终读数：typecheck 通过、lint 0 error、单测 **1970 通过**（基线 1928）、build 通过、
浏览器门 **367 通过 / 0 失败**、bootstrap 30 通过。

| 阶段 | 状态 | 读数 |
| --- | --- | --- |
| A 文稿树 | **已完成** | 1440/1600/1920 并排、重叠 0px（原 269px）；900/390 覆盖 + 遮罩 + `role="dialog"`；Escape/点遮罩/焦点圈三条出口实测通过（40 次 Tab 未逃出，原第 17 次逃出） |
| B 首屏 | **已完成** | 首屏传输 921.2KB → **356.4KB**（−61%）；logo 622KB → 61.1KB，且只下当前主题一张（实测 `logo requests: ["logo.svg"]`）；深色 `dark` 类在 t=539ms 落地、CSS 在 t=849ms 到达 —— 白闪消失 |
| C 图谱 | **已完成** | 新增「读法：画布/清单」切换；清单两张表（节点 6 / 关系 6，与服务端投影一致）；点节点回画布并选中；390 coarse 下范围/读法切换实测 44px（原 28/24px） |
| D P2 逐条 | **已完成** | P2-1 交付「去建章节」入口；P2-2 六处 `aria-controls` 成对 + 守卫；P2-3 `<main>` + 跳过链接；P2-4 `prefers-reduced-transparency`；P2-5 根级 ErrorBoundary；P2-6 manifest 底色 `#E9EDED`；P2-7 扩展属性按钮不再打架；P2-8 目录读取在途去重；P2-9 `document.title` 跟随任务 |
| E 工程闸门 | **已完成** | `npm run lint` 0 error / 37 warning（既有 exhaustive-deps，记名不挡门）；`plans.ts` 的 `any` 已窄化；`TurnRow` 加 `memo` + 逐回合事件数组稳定，实测一次事件从「2 个回合重渲染」降到 1 个 |

## 明确不做

- 不重做首页、墨青体系、文稿/资料结构。
- 不启用 `noUncheckedIndexedAccess`（658 处，另立计划）。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。
- 不把图谱列表做成第二套导航。

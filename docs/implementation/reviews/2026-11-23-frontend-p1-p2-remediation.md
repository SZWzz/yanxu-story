# 前端 P1–P2 整改：实施与验证

2026-11-23。按 [P1–P2 整改计划](../superpowers/plans/2026-11-23-frontend-p1-p2-remediation-plan.md) 实施。
来源是 2026-11-22 的只读前端审计（真后端 + 真浏览器，7 个工作面 × 浅/深 × 390/749/900/1280/1440/1920）。

## 结论

四个 P1 与九个 P2 全部落地，每项都是**先写会红的判据、确认红、再改实现**。
没有改后端契约、没有碰 `data/.storyide`、没有调真实 Provider、没有操作 Git index。

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| A | 文稿树覆盖层（P1-1） | 完成 |
| B | 首屏 logo + 深色闪白（P1-2、P1-3） | 完成 |
| C | 图谱清单替代 + 触屏目标（P1-4） | 完成 |
| D | P2-1…P2-9 | 完成 |
| E | lint 闸门 + Timeline memo（P2-10、P2-11） | 完成 |

## 阶段 A：文稿树覆盖层

**根因**：`DocumentDock` 用文稿栏自身宽度 `< 760` 判「窄」。1440 窗口下文稿栏默认 676px，
于是每一台笔记本一开文稿就把文件树变成浮层。

**改法**：新增 `shouldOverlayDockTree(windowPx, dockWidthPx)`（`domain/layout.ts`），
判据改成窗口宽度（`< 1024`）或文稿栏被拖到放不下并排（`dockWidth - 220 < 360`）。
覆盖态补齐遮罩、`role="dialog"` + `aria-modal`、Escape 关闭、点遮罩关闭、Tab 焦点圈
（新增 `lib/focusTrap.ts`，6 条单测）。

**读数**（真后端 + 真浏览器）：

| 窗口 | 改前 | 改后 |
| --- | --- | --- |
| 1440 | 覆盖层，压正文首行 269px | 并排，重叠 **0px** |
| 1600 | 覆盖层 | 并排，重叠 0px |
| 1920 | 并排 | 并排，重叠 0px |
| 900 | 覆盖层（无出口） | 覆盖层 + 遮罩 + dialog 语义 |
| 390 | 覆盖层（无出口） | 覆盖层 + 遮罩 + dialog 语义 |

出口实测：40 次 Tab 焦点未逃出（改前第 17 次落到 `BODY`）；Escape 关闭；点遮罩关闭。

## 阶段 B：首屏

**logo**：`logo.svg` / `logo-dark.svg` 原本是 705×820 的 base64 PNG 塞进 SVG
（487KB / 357KB），两张都用 `dark:hidden` / `dark:block` 切换 —— CSS 隐藏不阻止下载，
于是**两张都下**。新增 `scripts/render_home_logos.mjs` 从 `frontend/brand/*.png`
缩到 480×558 并编码成 WebP 内嵌，实测 **82KB / 91KB**；两张加 `loading="lazy"`
（实测 Chromium 对 `display:none` 的 lazy 图不发请求）。

| 读数 | 改前 | 改后 |
| --- | --- | --- |
| 首屏传输 | 921.2KB | **356.4KB**（−61%） |
| logo 传输 | 622KB | 61.1KB（浅）/ 68.8KB（深） |
| logo 请求数 | 2（两张都下） | **1**（只下当前主题） |

**深色闪白**：`index.html` 写死 `data-theme` 但没有 `class="dark"`，主题要等 React
`hydrate()` 在 `useEffect` 里跑完。新增 `public/theme-boot.js`（同步脚本，放在 CSS 之前），
读 `localStorage['storyide.theme.v1']` 与桌面壳快照，落 `class` / `data-theme` / `color-scheme`。
替换掉原来的 `desktop-appearance.js`（它只处理桌面壳）。

限速 300KB/s 逐帧实测：`dark` 类在 **t=539ms** 落地，CSS 在 t=849ms 到达 —— 白闪消失
（改前 t=891ms 还是浅色、t=1468ms 才变深）。

## 阶段 C：图谱

**清单替代**：`docs/FUTURE_WORK.md:46` 明文要求保留「图的清单替代」。新增
`viewMode: 'canvas' | 'list'` 与「读法」切换；清单是两张表（节点：名称/类型/状态/关系数；
关系：起点/关系/终点），数量与服务端投影一致。点一条节点回画布并选中它 —— 清单不是第二套导航。

**触屏目标**：`globals.css` 的 coarse 白名单加入图谱工具条与节点。390 coarse 实测
范围/读法切换 **44px**（改前 28/24px）；节点用 44px 透明命中区，不撑散画布。

## 阶段 D：P2 逐条

| # | 项 | 改法 | 判据 |
| --- | --- | --- | --- |
| P2-1 | 交付 `no_chapters` 死路 | 新增 `onOpenBlueprintBook`，问题行给「去建章节」，切到全书蓝图 | 单测 2 条 |
| P2-2 | `aria-expanded` 缺 `aria-controls` | 技术诊断、审批参数、审批预览、子任务全文、子任务列表、本章任务面板六处成对 | 守卫 7 条 |
| P2-3 | 无 `<main>`、无跳过链接 | 外壳加 `<main id="workspace-main">` 与「跳到正文」 | 单测 2 条 |
| P2-4 | `prefers-reduced-transparency` 未实现 | `globals.css` 加媒体查询，遮罩改不透明、去掉 backdrop-blur | CSS 守卫 |
| P2-5 | 无根级 ErrorBoundary | 抽出 `shell/ErrorBoundary.tsx`，`App` 包住 `ProjectShell` | 守卫 2 条 + 行为 3 条 |
| P2-6 | manifest 底色与 token 不一致 | `background_color` `#F8F4E9` → `#E9EDED`（= 浅色 `--canvas`） | 单测 1 条 |
| P2-7 | 扩展属性两个并列按钮 | 「编辑」移进展开后的内容区 | 单测 1 条 |
| P2-8 | 首屏目录请求两次 | `fetchProjectCatalog` 在途去重（读完即清，失败不留） | 单测 3 条 |
| P2-9 | `document.title` 不更新 | 跟随「任务 · 作品 · 应用名」 | 单测 3 条 |

## 阶段 E：工程闸门

**lint**：新增 `eslint.config.mjs`（flat config + `typescript-eslint` + `react-hooks`），
`npm run lint` 接进 CI 的 frontend job。实测 **0 error / 37 warning**；warning 全是既有的
`exhaustive-deps` 提示，记名不挡门。`no-unused-vars` 用 `^_` 约定（45 error → 1 error），
`plans.ts` 的 `any` 已窄化成 `unknown` + 显式收窄。

**Timeline memo**：`TurnRow` 加 `memo`；`eventsByTurn` 逐回合复用上一次的数组
（只 memo 整个 Map 不够 —— `projection.events` 每次都是新数组，Map 重建后每个回合都拿到新数组）。
实测一次事件从「2 个回合重渲染」降到 **1 个**。

**踩到的坑**：`eventsByTurnRef` 与 `useMemo` 一开始放在 `Timeline` 的 early return 之后，
触发 `Rendered more hooks than during the previous render`（10 条测试红）。移到 early return
之前后全绿 —— 这条记在这里，因为它是"看起来只是加个 memo"的典型代价。

## 验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run lint` | 0 error / 37 warning |
| `npm --prefix frontend test` | **186 文件 / 1970 用例全通过**（基线 1928，+42） |
| `npm --prefix frontend run build` | 通过，357 个产物文件，无 map |
| `npm --prefix frontend run test:browser` | **367 passed / 0 failed**（16.0m） |
| `.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py` | 30 passed |
| `.venv/bin/python -m pytest -q tests/test_032_branding.py` | 8 passed / 4 failed（**均为作者在途的品牌改动**，见下） |

### 浏览器门

最终全量 `test:browser`：**367 passed / 0 failed**（16.0m）。

中途在阶段 A–C 之后跑过一次：365 passed / 2 failed。那 2 条（`authoring-enhancements`
的 749 两档）是**旧 dist** 造成的 —— 重跑前忘了 build，`dist-staleness` 守卫在单跑时
拦下并说明了原因。重建后该文件 6 passed，最终全量也全绿。

### 记名的既有失败（不是本轮引入）

`tests/test_032_branding.py` 的 4 条失败全部来自作者在途的品牌改名，与本轮改动无关：

- `theme_color` 断言 `#2563EB`，工作树是 `#70868B`（作者改的）
- `VERSION` 断言 `0.6.0`，工作树是 `0.6.0a1`（作者改的）
- `McpSettingsPanel` 断言含 `Yanxu Story Agent`（作者改的文案）
- `favicon-16.png` 角落像素断言品牌蓝，工作树是米色（作者改的图标）

本轮只改了 `logo.svg`（重生成）与新增 `logo-dark.svg`；`test_032_logo_assets_are_vector_marks`
仍然通过。

### 顺手修掉的测试隔离缺口

`home-logo`、`document-tree`、`graph-face` 三条 spec 依赖字母序里更早的 spec 顺手建好作品，
单独跑会因初始化弹窗挡住侧栏而红。三条都补上 `ensureExistingStoryWorkspace` 前置。
其余 21 条同类 spec 未动（全量门里本来就绿），记名。

## 明确没做

- 不启用 `noUncheckedIndexedAccess`（实测 658 处错误，另立计划）。
- 不重做首页、墨青体系、文稿/资料结构。
- 不把图谱清单做成第二套导航。
- 37 条 `exhaustive-deps` warning 未逐条修（多数是刻意的"只在某个 id 变化时重跑"）。

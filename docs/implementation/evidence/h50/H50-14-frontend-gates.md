# H50-14（部分）：前端门在 0.5.0a1 上的真实结果

| 门 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| 类型检查 | `npm --prefix frontend run typecheck` | **0** | 无输出错误（`tsc --noEmit -p tsconfig.json`） |
| 单元测试 | `npm --prefix frontend test` | 1 | `Test Files 8 failed | 153 passed (161)`；`Tests 21 failed | 1720 passed (1741)` |

## 失败归因（全部为既有，非本专项引入）

失败文件与首条断言：

- `src/design/numeric-guard.test.ts`、`token-guard.test.ts`、`scale-guard.test.ts` —— 设计令牌/数值守卫（对应后端同类的 `0.6.0` 未完成改动，如 `#70868B` vs `#2563EB`）；
- `src/features/agent/Timeline.test.tsx` —— `Timeline.tsx 里找不到锚点 summary={<span className=（读数挪走了？那就更新本表）`；
- `src/features/agent/Composer.test.tsx`、`src/services/agent.test.ts`、`src/App.test.tsx`、`src/shell/ProjectShell.test.tsx` —— 0.6.0 界面改动后的选择器/路由数量漂移。

本轮**没有改动任何 `frontend/src` 文件**（`git status --porcelain frontend/src` 的非空项全部是用户既有的 0.6.0 未提交改动），
所以这些失败不可能是 H50 引入的；它们与后端那批 `0.6.0` 既有失败同一来源。

## 构建与浏览器门

| 门 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| 生产构建 | `npm --prefix frontend run build` | **0** | `生产产物通过 map 检查（346 个文件…）`；`src 摘要写入 dist/.src-digest.json（376 个文件）` |
| 浏览器门 | `npm --prefix frontend run test:browser` | 1 | **191 passed / 38 failed**（9.1m，自带 uvicorn + 临时 vault） |

失败的主因是**同一个**：可访问名重复 —— 侧栏同时存在
`<button aria-label="搜索对话">` 与 `<input id="sidebar-search" aria-label="搜索对话">`，
Playwright strict 模式对 `getByRole('button', {name:'搜索对话'})` / `getByPlaceholder('搜索对话')`
直接报"命中两个元素"，于是 `accessibility`、`agent-author-mode`、`agent-tasks`、`agent-workspace`、
`agent-runtime` 等 spec 连锁失败；另有一批 0.6.0 主题/资料布局断言
（`theme-设置里能选到「跟随系统」`、`story-material-layout-设定采用段落阅读…`）。

这些都是用户 0.6.0 的 UI 改动，本轮没有改 `frontend/src`，所以不算 H50 回归；它们是需要单独修 UI 的既有缺陷。

## 尚未做

- 桌面安装器（`npm --prefix desktop run make`）与 sidecar build/smoke；
- 把上述既有失败逐条归因到 0.6.0 的具体改动（本轮只做到"与 H50 无关"这一层）。

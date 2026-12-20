# H50-13（AC51）：侧栏搜索查询歧义的定位与候选修法

## 根因（已定位，未改作者工作树）

`frontend/src/components/ui/SidebarNav.tsx` 里同一个搜索控件有两个可访问名：

```tsx
<label className="sr-only" htmlFor="sidebar-search">搜索对话</label>   // 命名 input
<button aria-label={… '搜索对话'} …>                                  // 命名展开按钮
```

于是 Playwright 的非精确查询同时命中两个元素：

* `getByLabel('搜索对话')` → button + input（38 条失败的主因，错误信息里同时列出两者）
* `getByPlaceholder('搜索对话')` → 只命中 input（这条本来没问题）

规格里别处已经按角色区分了：`getByRole('button', {name:'搜索对话', exact:true})` 与
`getByRole('searchbox', …)`，所以两条互斥修法：

| 方案 | 改哪里 | 代价 |
| --- | --- | --- |
| (a) 测试侧（推荐） | `browser-tests` 里 `getByLabel('搜索对话')` → `getByRole('searchbox', { name: '搜索对话' })` | 不动生产 UI；语义最准 |
| (b) UI 侧 | 按钮改名（如「展开对话检索」）+ 同步改 `child-runs`/`context-compaction`/`retry` 的按钮查询 | 动生产 UI 与规格 |

**只把按钮改成「展开搜索对话」不管用**：`getByLabel` 默认子串匹配，仍会命中两个。

## 已在隔离分支试过 (a)

分支 `h50/ac51-frontend`（worktree `../yanxu-h50-frontend`，基于 `e048c9e`），把作者工作树的
`frontend/src` 与 `frontend/browser-tests` 镜像进去后，对 11 个 spec 做机械替换：

```
agent-author-mode, agent-tasks, agent-workspace, approval-expiry, approval, artifacts,
authorization-mode, cancel, capability-status, chapter-review-revision, chapter-task-panel
```

**没有跑浏览器门**：worktree 里只有 HEAD 的后端（缺作者 0.6.0 的后端改动），跑出来的红/绿都不能归因到
这条修复。要真验证需要把作者整棵工作树（含后端）镜像到 worktree，或由作者授权在主树改测试。

## 实验：假设被**证伪**（重要）

把作者整棵工作树镜像进 worktree（430 MB，排除 `data/`、`.venv`、`node_modules`、`build/`），
用主 venv 跑浏览器门，对比两次：

| 条件 | 结果 |
| --- | --- |
| 作者原样（未做替换） | **192 passed / 37 failed**（19.1m） |
| 11 个 spec 做 `getByLabel → getByRole('searchbox')` 替换 | **192 passed / 37 failed** |

**完全相同**，说明"可访问名重复"不是这 37 条的成因（之前主树的 38 条同理，属同一批）。

真实失败签名（worktree 日志聚合）：

```
9×  locator.fill: Test timeout of 30000ms exceeded
6×  expect(locator).toBeVisible() failed
6×  element(s) not found
2×  page.waitForRequest timeout / toContainText failed
1×  未打开任务时输入区距底 281px
```

指向的是**搜索面板打不开**（点按钮后输入框仍 `tabindex=-1`/隐藏，`fill` 超时），而不是查询歧义。
这条属作者 0.6.0 侧栏交互未完成，需要作者确认这是"进行中"还是"回归"。

## 结论

AC51 保持「待验收」；原因不是"不知道缺什么"，而是**修法必须在作者未提交的文件上落笔**，需要作者选
(a)/(b) 之一并授权。

## 37 条逐条清单

见 `H50-13-ac51-failure-list.md`（spec:line、用例名、首条错误）。签名分布：

- `locator.fill` 超时 12 条（多数先点侧栏搜索按钮，再填输入框 → 面板似乎没打开）
- `expect(locator).toBeVisible()` 失败 8 条
- `element(s) not found` 6 条
- `waitForRequest` / `toContainText` / 布局断言若干

下一步建议（需要作者确认）：先人工点一次侧栏搜索按钮，确认 0.6.0 里 `searchOpen` 是否真的把
`#sidebar-search-control` 从 `aria-hidden` 状态切出来；若是进行中状态，这 37 条属"预期失败"，
应在门里显式标记而不是算回归。

## 补充排查（同轮）

| 检查 | 结果 |
| --- | --- |
| worktree 里后端能否手动起 | 能：`NOTES_DIR=<tmp> uvicorn backend.main:app --port 55991` 正常启动（25s 后由 timeout 收掉，无报错输出） |
| 是否有遗留 uvicorn 占端口 | 0 个 |
| 单文件复跑 `agent-author-mode.spec.ts` | 失败于 `isolated backend exited before becoming ready (code=1)`，而全量跑同一 spec 不会 —— 属**夹具/环境差异**，非产品缺陷 |

所以 `locator.fill` 超时的最终成因仍未确认；要定位需要在隔离分支里给该 spec 加诊断（截图 + `aria-expanded` 快照），
而这条诊断只有在作者确认「侧栏搜索是进行中还是回归」之后才值得做。

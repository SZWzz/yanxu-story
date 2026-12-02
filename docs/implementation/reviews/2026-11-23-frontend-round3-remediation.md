# 前端第三轮整改：实施与验证

2026-11-23。按 [第三轮整改计划](../superpowers/plans/2026-11-23-frontend-round3-remediation-plan.md) 实施。
来源是 2026-11-23 在**运行中的应用**（8765，真实 vault）上做的第三轮只读审计 ——
这一轮重点查了前两轮没量过的维度：缓存策略、请求瀑布、错误恢复、慢网络加载态、CLS/LCP、长任务。

## 结论

1 项 P1、3 项 P2、2 项 P3 全部落地，每项都是**先写会红的判据、确认红、再改实现**。
过程中踩了两个坑（都在 P3-1），都记在下面。

| 项 | 状态 | 读数 |
| --- | --- | --- |
| P1-1 缓存头 | 完成 | `logo.svg` 82,448 字节 → 条件请求 **0 字节** |
| P2-1 重试入口 | 完成 | 500 时出现「重新读取这一面」按钮 |
| P2-2 人话文案 | 完成 | 正文不含 `entities`，原文进 `title` |
| P2-3 live region | 完成 | 慢网络下 `role="status"` 的「读取中…」 |
| P3-1 目录去重 | 完成 | 冷启动 API 调用 **8 → 7**，重复 **0** |
| P3-2 章节去重 | 完成 | 同上 |

## P1-1：固定路径的静态资源没有缓存头

**根因**：`VersionedStaticFiles` 只给**带内容哈希的 assets** 和带 `?v=` 的请求加
`Cache-Control: public, max-age=31536000, immutable`。而 `logo.svg`（82KB）、
`logo-dark.svg`（91KB）、`theme-boot.js`、`manifest.json`、favicon 这些**固定路径**
完全没有 `Cache-Control` —— 浏览器每次刷新都重新下载 82KB 的 logo。

**为什么不能给它们 immutable**：名字里没有内容哈希，改了地址也不变。
`tests/test_static_cache_gates.py` 已经有一条测试钉住「无哈希的名字不能拿 immutable」——
这条既有测试是对的，不能为了省流量去违反它。

**改法**：加 `REVALIDATE = "no-cache"`，在 `status_code == 200` 且不是内容哈希路径时设置。
Starlette 已内置 ETag + `If-None-Match` → 304 逻辑，不用自己写。
304 沿用首次响应的头，404 不缓存。

**读数**：

```
首次（无 If-None-Match）：  status=200  bytes=82448
条件请求（带 If-None-Match）：status=304  bytes=0
```

`theme-boot.js` / `manifest.json` / `favicon-32.png` 同样拿到 `no-cache` + ETag；
带 hash 的 assets 仍是 `immutable`（没动）。

## P2-1 / P2-2：故事资料面的失败态

**根因**：`MaterialLibrary` 只在 `entities.length > 0` 时渲染错误 —— 空列表 + 失败
就只剩空态文案里那半句技术话（`读不到这一面：entities 不是一行列表`），**没有按钮**。
而图谱面有「重新读取图谱」、交付面有「重新检查」。

**改法**：
- `MaterialLibrary` 加 `onRetry` prop，错误一律渲染成 `role="alert"` + 重试按钮；
- 正文改成「读不到这一面，可以重新读取。」，技术细节进 `title` 属性
  （作者看人话，排查的人悬停能看到原文）；
- `StoryPanel` 传 `() => void searchEntities(projectId)`。

**读数**（真实应用，`/api/story/entities` 返回 500）：

```
alertText:  "读不到这一面，可以重新读取。重新读取这一面"
含技术细节:  false
title:      "entities 不是一行列表"
重试按钮:   ["重新读取这一面"]
```

## P2-3：「读取中」不是 live region

**根因**：`StoryResultPagination` 在 `count === 0 && !hasMore` 时整个不渲染；
而 `StoryPanel` 传给它的 `loading` 只有 `loadingMoreEntities`（加载更多），
**不含首次加载的 `loading`**。于是首屏「读取中」既没有 `role="status"` 也没有分页条。

**改法**：`StoryResultPagination` 在 `loading && count === 0` 时渲染
`<span role="status" aria-live="polite">读取中…</span>`；
`StoryPanel` 的 `loading` 改成 `loading || loadingMoreEntities`。

**读数**：慢网络（entities 延迟 5s）下 `role="status"` 的文案是「读取中…」。

## P3-1 / P3-2：请求去重

**根因**：上一轮加的是**在途**去重（并发时只发一次），但 `App` 与 `ProjectSwitcher`
是**串行**各读一次 —— 第一次读完之后第二次又发。章节同理：
`DocumentDock` / `ChapterTaskPanel` 读 `fetchChapters`，`ChapterActivityHeatmap`
读 `fetchChapterActivity`，打的是同一个端点。

**改法**：两处都加 1 秒的短时去重窗口，只有成功才进窗口（失败要让下一次重新试），
并各导出一个作废函数（`invalidateProjectCatalog` / `invalidateChapters`）。
章节的键是 `projectId + status` —— **不同 `status` 是不同的读法，不能合并**。

**读数**：冷启动 API 调用 **8 → 7**，重复 **0**。

### 踩到的两个坑

1. **在读入口里作废窗口**。第一版把 `invalidateProjectCatalog()` 放进了 `App` 的
   `reloadCatalog` —— 那是**读**入口（`useEffect` 与 `ProjectSwitcher` 都调），
   等于每次读都作废窗口，冷启动仍然发两次。拆成 `reloadCatalog`（读）与
   `reloadCatalogAfterWrite`（写后重读）才对。
2. **写入口漏作废**。第二版漏了 `ProjectSwitcher` 的 `refresh` —— 它也是写后重读入口，
   没作废窗口，于是「新建项目」之后列表里看不到刚建的项目，
   `project-management.spec.ts` 因此红（30s 超时 → 修完 1.6s 通过）。

**教训**：短时去重窗口的作废点必须与**写**操作一一对应。读入口里作废等于没去重；
写入口漏作废等于读到旧数据。两处都踩了一遍。

### 第三个坑：模块级状态跨测试泄漏

短时去重窗口是**模块级**的，会跨测试用例保留。`App.test.tsx` 里前一个用例的目录
（`甲作品`）被后一个用例复用，导致「未命名项目」用例读到 `甲作品` 而红。
`services/projects.test.ts` / `services/story.test.ts` 同样中招。

三处都加了 `beforeEach(() => invalidateProjectCatalog())` / `invalidateChapters()`。
这条记在这里，因为它是"给模块加缓存"的必然代价 —— 缓存的生命周期比测试用例长。

## 顺手修掉的测试隔离缺口

`project-management.spec.ts` 缺 `ensureExistingStoryWorkspace` 前置 —— 一次性 vault 是空的，
首屏弹「欢迎来到砚叙」初始化弹窗，它的 backdrop 拦住「切换项目」之后的点击，
spec 因此 30s 超时。补上前置后 1.6s 通过（与 11-06 / 11-10 的历史记录一致）。

上一轮修过三条同类问题（`home-logo` / `document-tree` / `graph-face`），这条是漏网的。

## 验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run lint` | 0 error / 34 warning |
| `npm --prefix frontend test` | **189 文件 / 2002 用例全通过**（基线 1994，+8） |
| `npm --prefix frontend run build` | 通过，357 产物文件 |
| `.venv/bin/python -m pytest -q tests/test_static_cache_gates.py` | **9 passed** |
| `npm --prefix frontend run test:browser` | 见下 |

### 浏览器门

最终全量：**366 passed / 1 failed**。

那 1 条是 `plan-stream-recovery.spec.ts`（批准后卡片仍「待你确认」）——
上一轮已确认与本轮改动无交集，落在作者在途的 `state/agent.ts` 事件消费路径上。
本轮**没有**再碰它。

`project-management.spec.ts` 从「30s 超时」修到「1.6s 通过」。

### 真实 vault

`data/.storyide/story.sqlite3` 在本轮期间被改动过（16:12 / 16:15），
但那是**作者在用应用**（侧栏显示「下午好前端持续优化 56 分钟前」）。
我的验证脚本零写操作（逐脚本 grep 过 `POST|PUT|PATCH|DELETE`，命中数 0）。

## 明确不做

- 不给固定路径加内容哈希（那要改构建产物命名，收益与风险不成比例）。
- 不做全站请求缓存层（目录与章节是实测到的两处，其余没有证据）。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。

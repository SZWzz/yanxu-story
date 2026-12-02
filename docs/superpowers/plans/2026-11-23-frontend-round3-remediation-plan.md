# 前端第三轮整改计划（2026-11-23）

来源：2026-11-23 在**运行中的应用**（8765，真实 vault）上做的第三轮只读审计。
这一轮重点查了前两轮没量过的维度：**缓存策略、请求瀑布、错误恢复、慢网络加载态、CLS/LCP、长任务**。

前两轮：[P1–P2](../superpowers/plans/2026-11-23-frontend-p1-p2-remediation-plan.md)、
[P1–P3](../superpowers/plans/2026-11-23-frontend-p1-p3-remediation-plan.md)。

## 执行口径

- 每项**先写会红的判据**，确认红，再改实现，再跑相关套件。
- 只动 `frontend/` 与 `backend/http/routers/pages.py`（缓存头）；不改后端契约、不碰 `data/.storyide`。
- 真实 vault 只做只读复核（前后比 SHA256）。
- 不操作 Git index，不提交、不推送。

## 基线（2026-11-23 第三轮实测）

| 项 | 读数 |
| --- | --- |
| 冷启动 | 664ms，FCP 72ms，LCP 164ms，CLS **0.019**，**0 个长任务** |
| 二次访问 | 只传 34KB（带 hash 的 assets 缓存生效） |
| 编辑器输入延迟 | p50 **17ms** / p95 18ms |
| 对比度 | 6 面 × 浅/深，**0 处**低于门槛 |
| 横向溢出 | 390 / 749 两档 × 6 面，**0 处** |
| 冷启动 API 调用 | 8 次，其中 `/api/story/projects` **2 次**、`/api/story/chapters` **2 次**（各 14KB） |

## P1（1 项）

### P1-1 固定路径的静态资源没有缓存头

**问题**：`VersionedStaticFiles` 只给**带内容哈希的 assets** 和带 `?v=` 的请求加
`Cache-Control: public, max-age=31536000, immutable`。而 `logo.svg`（82KB）、
`logo-dark.svg`（91KB）、`theme-boot.js`、`manifest.json`、favicon 这些**固定路径**
完全没有 `Cache-Control` —— 浏览器每次刷新都重新下载 82KB 的 logo。

**为什么不能给它们 immutable**：名字里没有内容哈希，改了地址也不变。
`tests/test_static_cache_gates.py` 已经有一条测试钉住「无哈希的名字不能拿 immutable」。

**判据（先红）**
1. 固定路径的响应有 `Cache-Control: no-cache`。
2. 带 `If-None-Match` 时返回 **304** 且正文为空。
3. 内容变了之后返回 200 + 新 ETag。

**实现**：`VersionedStaticFiles` 加 `REVALIDATE = "no-cache"`，在 `status_code == 200`
且不是内容哈希路径时设置。304 沿用首次响应的头，404 不缓存。
Starlette 已内置 ETag + `If-None-Match` → 304 逻辑，不用自己写。

**读数**：`logo.svg` 首次 82,448 字节 → 条件请求 **0 字节**。

## P2（3 项）

### P2-1 故事资料面 500 时没有重试入口

**问题**：图谱面有「重新读取图谱」、交付面有「重新检查」，故事资料面只有一行
「读不到这一面：entities 不是一行列表」，**没有按钮**。

**根因**：`MaterialLibrary` 只在 `entities.length > 0` 时渲染错误 —— 空列表 + 失败
就只剩空态文案里那半句技术话。

**判据**：单测 —— 失败时有「重新读取这一面」按钮，点它真的重读，读到后错误消失。

**实现**：`MaterialLibrary` 加 `onRetry` prop，错误一律渲染成 `role="alert"` + 重试按钮；
`StoryPanel` 传 `() => void searchEntities(projectId)`。

### P2-2 错误文案是给开发者看的

**问题**：`entities 不是一行列表`、`http_500` 直接丢给作者。

**判据**：单测 —— `role="alert"` 的正文不含 `entities` / `不是一行列表`，但仍说清楚「读不到」。

**实现**：正文改成「读不到这一面，可以重新读取。」，技术细节进 `title` 属性
（作者看人话，排查的人悬停能看到原文）。

### P2-3 「读取中」不是 live region

**问题**：慢网络下故事资料面显示「读取中」，但不是 `role="status"`，读屏听不到。
图谱面是 `role="status"` 的「正在读取图谱…」。

**根因**：`StoryResultPagination` 在 `count === 0 && !hasMore` 时整个不渲染；
而 `StoryPanel` 传给它的 `loading` 只有 `loadingMoreEntities`（加载更多），
不含首次加载的 `loading`。

**判据**：单测 —— 首次加载中能拿到 `role="status"` 且文案含「读取中」。

**实现**：`StoryResultPagination` 在 `loading && count === 0` 时渲染
`<span role="status" aria-live="polite">读取中…</span>`；
`StoryPanel` 的 `loading` 改成 `loading || loadingMoreEntities`。

## P3（2 项）

### P3-1 `/api/story/projects` 冷启动请求两次

**问题**：上一轮加的是**在途**去重（并发时只发一次），但 `App` 与 `ProjectSwitcher`
是**串行**各读一次 —— 第一次读完之后第二次又发。

**判据**：单测 —— 串行紧挨着的两次读只发一次请求；过了窗口仍然真的重新请求；
写之后作废窗口，下一次读真的打到服务端。

**实现**：`services/projects.ts` 加 1 秒的短时去重窗口（`catalogRecent`），
只有成功才进窗口（失败要让下一次重新试），并导出 `invalidateProjectCatalog()`。

**踩到的坑（两次）**：

1. 第一版把 `invalidateProjectCatalog()` 放进了 `App` 的 `reloadCatalog` —— 那是**读**入口
   （`useEffect` 与 `ProjectSwitcher` 都调），等于每次读都作废窗口，冷启动仍然发两次。
   拆成 `reloadCatalog`（读）与 `reloadCatalogAfterWrite`（写后重读）才对。
2. 第二版漏了 `ProjectSwitcher` 的 `refresh` —— 它也是写后重读入口，没作废窗口，
   于是「新建项目」之后列表里看不到刚建的项目，`project-management.spec.ts` 因此红。
   在 `refresh` 里补上作废。

**教训**：短时去重窗口的作废点必须与**写**操作一一对应。读入口里作废等于没去重；
写入口漏作废等于读到旧数据。两处都踩了一遍。

### P3-2 `/api/story/chapters` 冷启动请求两次

**问题**：`DocumentDock` / `ChapterTaskPanel` 读 `fetchChapters`，
`ChapterActivityHeatmap` 读 `fetchChapterActivity` —— 打的是**同一个端点**，只是参数不同。
两次都返回 14KB。

**判据**：单测 —— 紧挨着的两次 `fetchChapters` 只发一次；**不同 `status` 不能合并**
（那是不同读法）；过了窗口仍然真的重新请求。

**实现**：`services/story.ts` 加 1 秒窗口的 `chaptersRecent` Map，键是
`projectId + status`；导出 `invalidateChapters()`。

## 阶段状态

| 项 | 状态 | 读数 |
| --- | --- | --- |
| P1-1 缓存头 | **已完成** | `logo.svg` 82,448 字节 → 条件请求 **0 字节**；`theme-boot.js` / `manifest.json` / favicon 同样；带 hash 的 assets 仍是 immutable |
| P2-1 重试入口 | **已完成** | 真实应用 500 时出现「读不到这一面，可以重新读取。」+「重新读取这一面」按钮 |
| P2-2 人话文案 | **已完成** | 正文不含 `entities`；原文进 `title="entities 不是一行列表"` |
| P2-3 live region | **已完成** | 慢网络下 `role="status"` 的「读取中…」 |
| P3-1 目录去重 | **已完成** | 冷启动 API 调用 **8 → 7**，重复 **0** |
| P3-2 章节去重 | **已完成** | 同上（章节那两次合并成一次） |

## 最终验证

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend run typecheck` | 通过 |
| `npm --prefix frontend run lint` | 0 error / 34 warning |
| `npm --prefix frontend test` | **189 文件 / 2002 用例全通过**（基线 1994，+8） |
| `npm --prefix frontend run build` | 通过，357 产物文件 |
| `.venv/bin/python -m pytest -q tests/test_static_cache_gates.py` | **9 passed** |
| `npm --prefix frontend run test:browser` | 见实施记录 |

真实 vault 只读复核：`data/.storyide/story.sqlite3` 的 SHA256 前后一致。

## 明确不做

- 不给固定路径加内容哈希（那要改构建产物命名，收益与风险不成比例）。
- 不做全站请求缓存层（目录与章节是实测到的两处，其余没有证据）。
- 不改后端契约、不动 `data/.storyide`、不调真实 Provider。

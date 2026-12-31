# 右侧开始页的写作进度、最近打开和待处理

2026-12-31

开始页沿用项目内打开的文稿。标题、正文字符数、章节状态和同步提示直接来自编辑器，未同步、冲突与结果未知均保留原提示。「本章」仅在有文稿和入口回调时出现。最近打开显示宿主给出的前三项，跳过当前文稿，同名文稿按路径区分。

待处理在打开开始页时读取当前项目近期 40 条成果摘要及提案数量。合并当前会话已加载的成果，排除不完整、已写入、被取代、已放弃的草稿。服务端有更早的成果时，近期数量不代表项目总数。草稿进入所属会话查看，提案进入版本管理的提案页。切换项目后丢弃迟到结果，读取失败可单独重试。页面不拉取成果正文，不发起模型请求，不自动应用修改。

开始页区分正在写入和写入待核对。当前会话已写入的草稿只保留处理过的版本号，切换会话不会让旧摘要重新出现在待审列表中。开发环境下 React 严格模式回放挂载时，每个来源只读取一次。

## 验证

- `npm --prefix frontend test -- src/shell/DocumentStartGuide.test.tsx` 初次 5 项失败，新增开始页内容后 5 项通过。后续两轮分别复现 3 项和 2 项边界失败，最后补充的跨会话断言也先复现了旧摘要问题。最终 10 项通过。覆盖零字与保存结果未知、同名文件、项目间隔离、待审入口、局部重试、无数据布局、未知章节状态、缺时间戳、重复请求和写入状态。
- `npm --prefix frontend test -- src/shell/DocumentDock.test.tsx src/shell/ProjectShell.test.tsx -t 'start page|开始|dock-level page|actual dock side|every hub entry'` 命中 13 项，全部通过。
- `cd frontend && node_modules/.bin/eslint src/shell/DocumentStartGuide.tsx src/shell/DockStartPending.tsx src/shell/DocumentStartGuide.test.tsx` 通过。

## 打开与重开文稿

最近文稿和恢复标签通过 `requestOpenPath(path, target?, projectId?)` 指定来源项目。旧入口未传第三个参数时，在点击时记录已知的活动项目。右栏只处理本项目的请求，目录仍属于其他项目时先读取当前项目的目录。正在打开文稿时再点其他标签，会在读取和恢复完成后处理最后一个请求。等待目录期间换项目或改选其他文件，过期结果不会再触发打开或报告缺失。

- `npm --prefix frontend test -- src/shell/useOpenRequest.test.tsx` 首轮复现 5 项失败，修复后新增旧入口用例再复现 1 项失败，最终 10 项通过。
- `npm --prefix frontend test -- src/shell/useOpenRequest.test.tsx src/state/documents.test.ts src/features/agent/UserMessageQuotes.test.tsx src/features/agent/ChapterReviewReport.test.tsx` 共 74 项通过。
- `npm --prefix frontend test -- src/shell/ProjectShell.test.tsx src/shell/DocumentDock.test.tsx -t 'outstanding document read|local draft on first open|delayed local recovery|evidence selection|queued before the dock|through history|restores dormant'` 共 8 项通过，覆盖同项目重挂、切换项目、先于右栏挂载的请求、恢复草稿和历史导航。
- `cd frontend && node_modules/.bin/eslint src/state/documents.ts src/shell/useOpenRequest.ts src/shell/useDockTabs.ts src/shell/useOpenRequest.test.tsx` 通过。

# 前端入口侧补强审查

日期：2026-10-04。范围：当前生产源码的启动、项目/任务恢复、导航、章节入口和同步恢复入口。只读研究及既有聚焦测试；没有实施功能，也没有将建议视为作者决定。

结论：基础导航已具备，入口侧仍需完善。优先闭合阻断写作的恢复路径和导航行为，再完善继续上次工作、章节准备与成果发现。沿用唯一工作区及按需文稿区，不需要再做一个首页或第二套小说工作台。

## 已有入口

- `frontend/src/main.tsx` 挂载唯一 App；App 读取配置和项目目录，切项目后按 project_id 加载任务。
- SidebarNav 有项目切换、新建/搜索/归档对话，以及文稿、故事资料、图谱、交付、设置；折叠轨道保留这些入口。
- ProjectShell 的 activateWorkspace 会处理文稿放大、窄屏单栏和抽屉，所选工作面可见；这部分已有实现，不能再列为缺失。
- Composer 区分模型未配置、读取失败、未登录及加载状态；本章面板也明确模型不可用时仍可手工写作。需要完善的是接入和恢复路径。

## 建议与当前证据

| 顺序 | 当前情况 | 应完善的入口 | 证据与边界 |
| --- | --- | --- | --- |
| 1 | 同步回执不能安全结算时，会记录 syncHold 并暂停后续保存；重新查询只展示答复 | 提供保留本机草稿的比较、重新读回执、确认版本及继续编辑路径 | `state/documents.ts::clearSyncHold` 目前仅定义，frontend/src 中无调用；`features/story/StorySyncNotice.tsx::ask` 仅 setAnswer。当前开发记录 DEV-20261003-025 将比较/恢复与 reconcile 明确列为 Task 6 未闭合项。不能只加一个强制清锁按钮 |
| 2 | 打开设置后，点击故事资料/图谱/交付或任务会改变背后的选择，但设置仍优先占据中栏 | 导航应确实切到目的地；存在未提交设置草稿时，先保留草稿或明确让作者选择 | `shell/ProjectShell.tsx::activateWorkspace/selectTask/createTask` 不处理 settingsOpen，而渲染先判断 settingsOpen。设置已有 Esc 和返回工作区出口；问题是侧栏导航与显示面不一致。仅源码确认，未新增浏览器复现 |
| 3 | 配置读取只在 App 挂载时执行一次；失败页面提示“重试”，却没提供 action | 启动失败页直接重试连接；任务列表读取失败也应有就近重试入口 | `App.tsx::App/CenterNotice`，`components/ui/SidebarNav.tsx::TaskState`。配置失败页暴露 backend.main:app、/api/config 等工程术语，普通作者需要可执行提示；诊断细节可展开查看 |
| 4 | 当前项目/选中任务保存在 App 局部 state，刷新回到配置默认项目且无选中任务；没有 URL 导航接线 | 继续上次项目/任务，必要时支持任务定位链接；恢复前核实对象仍存在且属于该项目 | `App.tsx` 的 activeProjectId/selectedTaskId，以及前端搜索未发现 pushState/popstate/searchParams 接线。layout store 已保存布局，但不等于工作对象恢复。不能将自动恢复导航变成自动发送模型请求 |
| 5 | 主区域以 sessionId===null 判断“还没有对话”，没有区分已有对话但未选择、列表加载或失败 | 根据真实状态分别显示“选择任务继续”“正在读取”“读取失败”“开始新任务”；为空项目提供手工写作路径 | `shell/AgentWorkspace.tsx::AgentWorkspace` 空态分支。左栏已有真实加载/失败状态，中央空态仍可能与它不一致。属于入口表达与引导缺口 |
| 6 | 本章任务位于输入区“＋”菜单，只能选择已有章；无章/无目标状态没有就近维护入口 | 在保留按需面板的前提下，给当前任务/文稿明确的本章入口；空态连接创建章节、维护目标、打开文稿 | `features/agent/Composer.tsx` 的 chapterOpen 与菜单，`ChapterTaskPanel.tsx::ChapterTaskPanelView`。不把作者资料编辑绑定到模型可用性，不另建权威章节蓝图 |
| 7 | 下一步提示只看模型、dirty 和正文是否存在，未汇总候选、报告、修稿及恢复片段 | 当前章待处理成果入口，指向现有审阅/恢复界面及来源任务 | `ChapterTaskPanel.tsx` 的 nextAction，上一份工作流审查。复用已有 M04/M05 能力，避免重复阶段状态机或自动采用 |

前三项影响可恢复性与可操作性；后四项主要改善发现、定位和继续写作。表中顺序是研究建议，不是获批排期。参考 AI-Novel-Writer 的章卡预填、当前草稿操作及成果恢复列表可用于第 6/7 项；其模型调用与数据库权威方式不迁入本项目。

## 与上一轮结论的关系

本章面板的读取/显示和 Composer 接线仍包含上一轮发现的章选择与资料归属、保存后正文状态问题；本轮未重新启动浏览器重复复现，不把上轮截图当作最新全树的视觉验收。刷新人工合并稿的问题仍按上一份报告的组件证据处理。

此前报告：[前端工作流审查](2026-10-04-frontend-workflow-audit.md)。本报告收窄到入口，并新增核实当前 hold 恢复、设置导航、启动重试与刷新继续路径。

## 本轮验证

实际执行两组既有测试，均 exit 0：

```text
npm --prefix frontend test -- src/App.test.tsx -t 'lists real sessions as tasks|says the backend is unreachable|reports a failed task list|rejects a malformed payload|asks for login|treats a 403'
6 passed / 12 skipped

npm --prefix frontend test -- src/components/ui/SidebarNav.test.tsx src/shell/ProjectShell.test.tsx src/features/story/StorySyncNotice.test.tsx
55 passed
```

这些测试证明所选现有配置/鉴权/任务列表、导航和同步通知判据通过，不证明上述缺口已修复，也未专项验证设置中点击导航、刷新恢复或 hold 解冻。未改生产源码或测试源码，未跑全量套件、build、真实 Provider、live vault 或新浏览器验收。并行素材类型/世界规则等 WIP 保持原样；不按历史全量失败数字认定本轮缺陷。

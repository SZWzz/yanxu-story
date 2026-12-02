# 故事资料作者易用性优化收口

日期：2026-11-03。范围：同日故事资料作者流程评审提出的查找、边写边查、详情阅读、资料维护与高级信息组织。接续 [第一批记录](2026-11-03-story-materials-usability-improvement.md)。本轮评审项全部实施；不是全站重设计或发行验收。

## 评审项闭环

| 作者任务 / 原问题 | 完成后的行为 |
| --- | --- |
| 正文旁边查资料，详情被挤成 120px | 列表与详情按面板宽度切换，详情头部也使用容器宽度；1440px 正文并排时详情 436px。 |
| 从全屏正文点击故事资料会收起文稿 | 有打开文稿时只取消最大化，保留正文并排；窄屏切到资料一侧，文稿草稿继续保留。 |
| 搜索隐藏且回车后搜索词消失 | 资料库常驻搜索，250ms 延迟筛选、回车立即筛选、清空与 Escape；中文输入法组合期间不提交。 |
| 常查资料每次都要从分类树找 | 行内星标直接设为重点，沿用已有偏好 CAS；重点区按自身宽度排版并限制高度。新增本次打开期间的最近查看，单项目最多 6 条、最多保留 8 个项目；可清空，名称刷新及删除同步更新，不写项目数据库。 |
| 写本章时找不到相关资料入口 | 快速查阅中的「本章资料」按当前文稿路径匹配已登记章节，再按作者操作读取章节邻域图；只显示登记关联，不扫描或推断未保存正文。图查询上限为 50 节点 / 100 边 / 2 跳，范围受限时明确提示；失败可刷新重试。 |
| 长简介挤占首屏 | 长简介默认三行，保留全文与换行，可展开和收起。 |
| 修为等常用信息在长段落之后 | 扩展属性前置到详细设定之前，默认优先展示最多 4 条已填的简短属性，保留数字 0；其余通过「查看全部属性」展开。编辑时全部字段和原始值仍在。标签对齐、值使用正文字号并支持换行。 |
| 简介与性格、目标重叠，入口分散 | 名称/简介统一标注「简介」；顶部明确显示「编辑简介」，相邻选择入口可直接进入详细设定或扩展属性。共用既有草稿协调器，跨编辑区取消会保留原输入；各分区继续按各自版本独立保存。 |
| 查关系时面对时点、披露、知情、模型范围等大量设置 | 关系、事实及证据作为日常阅读内容；高级内容移到末尾「时点、知情与可见范围」，默认收起。内容保持挂载，关闭/切换阅读面不会销毁表单输入。 |
| 事实对象显示内部编号 | 已加载对象显示可点击名称，未加载对象按项目读取名称；失败和缺失明确提示，不把编号当名称。点击引用经过未保存输入保护。 |

主要实现入口：

- `frontend/src/shell/ProjectShell.tsx#ProjectShell`：写作上下文与资料并排切换。
- `frontend/src/features/story/StoryPanel.tsx#StoryPanel`：容器布局、搜索、最近查看、本章资料接线及导航保护。
- `frontend/src/features/story/EntityDetailPanel.tsx#EntityDetailPanel`：详情组织、统一编辑选择与高级内容收起。
- `frontend/src/features/story/material-fields/MaterialFieldsSection.tsx#MaterialFieldsSection`：常用属性预览、完整编辑。
- `frontend/src/features/story/material-editing/materialEditActions.ts#useMaterialEditAction`：单张资料卡内的编辑动作注册，继续使用原协调器。
- `frontend/src/features/story/material-library/MaterialQuickAccess.tsx#MaterialQuickAccess`、`frontend/src/features/story/material-library/materialRecents.ts#useMaterialRecents`：有界、按项目隔离的快速查阅。

## 实施与验证

先用反例验证行为再实施：属性顺序、高级内容默认收起、顶部编辑选择、数字零与长属性预览、行内重点、最近查看、本章资料、编辑区切换保护，以及正文保留并排的旧实现均出现预期失败。新增跨项目、迟到响应、失败后重试及有界历史检查。

最终命令及结果：

```bash
npm --prefix frontend test -- src/features/story
# 56 files / 392 passed

npm --prefix frontend run build
# typecheck、Vite build、map 检查、源码摘要记录通过

npm --prefix frontend run test:browser -- story-material-layout.spec.ts story-face.spec.ts entity-timeline.spec.ts material-acceptance.spec.ts material-navigation-guard.spec.ts material-types.spec.ts material-fields.spec.ts material-copy.spec.ts material-templates.spec.ts material-candidates.spec.ts
# 51 passed，独立临时 vault

npm --prefix frontend test -- src/features/story src/shell/ProjectShell.test.tsx
# 428 passed / 3 failed；3 项壳层失败的改前基线对照见下
```

壳层新增「从全屏文稿查故事资料时保留正文并排、草稿和原文稿宽度」回归通过。整组壳层保留 3 项既有失败：

1. `refreshes a clean open document before locating fresh review evidence`
2. `moves story and delivery into the left navigation while preserving both document entries`
3. `宽屏（侧栏是常驻栏）选任务不该把侧栏收起来`

基线方法：任务开始时保存当前工作树快照（包含既有未提交改动）；以快照中逐字节一致的 `ProjectShell.tsx` 建临时同目录模块，测试仅改导入模块名。改前整组 **36 passed / 3 failed**，与本轮壳层整组的失败同名同断言；单独抽跑时第 1 项可通过，所以没有用抽跑绿色替代整组结果。临时模块与测试副本已移除，未覆盖生产文件、未使用 deselect。原始日志在本机 `/tmp/yanxu-materials-shell-full-baseline.log` 与 `/tmp/yanxu-materials-completion-focused.log`。

浏览器门禁同步了明确变更的资料顺序和高级展开动作。此外修正了两个测试夹具时序/分页假设：过期候选测试先确认旧值预览和采用按钮就绪再推进版本；布局测试使用真实搜索定位资料，不假定共享临时项目中所有资料都在第一个 50 条分页内。过期候选仍断言拒绝写入和作者手改保留，没有修改生产候选处理代码或放宽 CAS 断言。

真实作者页面仅做只读复查：1440×1000 从第一章正文进入故事资料，正文仍在、详情 436px；常用属性在详情前部可见。390×844 深色页面宽度仍为 390px，修为等信息可在首屏读取；高级设置默认关闭，相关事实不再显示内部对象编号。本地截图位于 `.playwright-mcp/story-materials-complete-{overview,writing,mobile}.png`，含作者内容，不作为公开发布素材。

## 边界

- 没有修改作者故事内容、数据库 schema、模型权限或调用真实 Provider；本章关联是已保存登记的读面，不代表模型自动识别出的全部正文提及。
- 最近查看是会话内导航便捷功能，刷新页面后重新积累；重点资料继续使用既有持久偏好。
- 保留原有工作区改动，未提交、未 reset、未改 Git index。上述壳层既有失败没有被本轮优化修复，也不宣称整个前端测试全绿。

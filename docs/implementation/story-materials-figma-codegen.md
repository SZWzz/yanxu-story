# 故事资料页草图适配首轮

2026-10-07。作者确认先实现故事资料页，并保留草图未覆盖的现有组件。

## 依据与范围

当前 Figwright 文件名为 `Untitled`，页面为 `StoryIDE · 前端精修 2026-10-06`；使用 `15:926` 故事资料画板，依 sectionPlan 读取工作面、页头 `16:1059`、详情 `16:1192`。没有使用历史精修稿的 100:* 节点冒充当前设计。

落地工作面 20px 内边距、16px 栏间距、300px 列表上限、详情 24px 内边距/10px 圆角和 44px 关联行。窄屏使用 16px 详情留白、简介整行阅读、原有返回列表流程。页头与明细共用阅读滚动区，来源与编辑态保存动作留在卡脚，长简介不截断。关联摘要显示对象名与真实关系类型，不再复制关联资料的整段简介。

`component_map` 没有实例映射，草图由普通 frame 组成；继续复用现有业务组件。扫描根改为 `frontend/` 后确认 React/TypeScript/Tailwind v4；`token_map` 使用 `src/design/globals.css`。颜色、字阶和圆角使用现有语义 token，浅深色工作面使用已有 `--figma-v2-page`。没有采纳 `size/control → radius-control`、`font/mono → font-mono` 两项语义错误匹配；无映射间距使用既有 Tailwind 刻度。motion coverage complete，294 节点没有动画。

## 现有组件保留

- 重点资料、标签、列表扩展属性、资料类型筛选/分组、分页与加载更多。
- 新建/编辑/删除、类型/模板管理、复制预览与操作回执。
- 八类档案、世界规则归属、形象图、原文来源定位与局部图谱。
- 时点、关系与阶段、认知、事实、披露、模型范围和待采用候选。
- 草稿恢复、离开确认、版本冲突与未知结果核对。
- 关系/故事线/事实/记忆/历史面和旧记录专用管理入口。

这些接线均保留；此清单不是各支线的重新验收声明。没有修改后端，草图的演示权限/版本/时间没有作为实际数据写入。

## 验证与边界

关联摘要新用例先失败，修复后通过。390px 新用例先以正文区仅 16px 失败；最终使用超过 500 字简介，验证阅读区高度、滚动到人物档案、编辑入口、页面无横向溢出与返回列表。

- 直接影响用例：`npm --prefix frontend test -- --run src/features/story/EntityDetailPanel.test.tsx src/design/typography.test.ts` → 8 passed。
- `npm --prefix frontend run build` → exit0（含 typecheck）；仍有既有大 chunk warning。
- `STORYIDE_PYTHON=<项目 venv> npm --prefix frontend run test:browser -- story-material-layout.spec.ts story-face.spec.ts narrow-faces.spec.ts contrast-tiers.spec.ts` → 最终 25 passed，全部使用测试自建临时 vault。
- 故事资料和设计单元集 → 391 passed / 2 failed。残余为已有类型筛选测试缺目录，以及同期 utils 注释 `text-*` 被颜色守卫误判。本轮未修改这两处；最终页头调整后的直接影响用例另复测 8 passed。
- 实际项目浅色 1440×900、390×844 阅读画面已检查并截图，没有写实际项目资料或发模型请求。深色只有现有双主题对比度门证据，未完成故事资料各组件的深色视觉验收。

日志与实际项目截图：`.scratch/figma-story-20261007/`，不入库。设计基线：`.figwright/snapshots/16-1192.json`、`16-1059.json`。不声明像素一比一、全项目全量通过或整套 UI 实施完成。未暂存/提交/推送。

## 第二栏行式阅读（DEV-20261007-003）

作者继续要求第二栏参考 Figma。重新读取同一 `16:1192`：标签列 120px、标签与正文间隔 16px、行高 44px、标题与简介间隔 8px。`design_diff` 确认设计没有变化。

实际调整：八类档案共用的阅读投影改为标签/内容横向行，去掉两列堆叠和重复横向内边距；填写说明仅在编辑态显示，字段与展开全文能力保留。关联行移除箭头，与档案/原文证据共用 120px 标签列；可见性、披露改为上下排列的平面行，原有名单与披露操作保留。标题/简介的网格轨道不再因立绘拉出额外空隙。窄屏标签列 64px，继续完整显示与滚动读取长内容。

验证：说明显示的新单测先以 1 failed 复现，修复后直接相关 5 文件 **24 passed**。桌面新浏览器用例测量标签/值的横向对齐、标题/简介间距，并进入编辑确认真实字段值、取消后返回阅读。`story-material-layout/story-face/narrow-faces/contrast-tiers` → **26 passed**；`material-details/material-acceptance` → **9 passed**，包括八类资料局部编辑/刷新、同名实体 ID、三轴、草稿保护、长文本展开及浅深色。两批均为临时 vault，构建（含 typecheck）exit0。故事资料/设计单元集 **392 passed / 2 failed**，仍是前述类型筛选和同期注释颜色守卫，无新增失败。

已查看实际项目 1440px 第二栏，以及本轮生成的 760px 浅色和 1024px 深色测试截图；新截图见 `.scratch/figma-story-20261007/second-desktop.jpg` 与 `docs/implementation/author-materials-ac-screenshots/`。没有逐像素或全项目验收。测试服务的连接关闭阶段有 Windows `ConnectionResetError: [WinError 10054]` 日志，但两批测试 exit0；不把它改称测试失败或产品通过依据。未暂存/提交/推送。

# 2026-11-04 模型二级设置触发修复

作者要求模型二级弹层在鼠标指向具体模型时再显示。本轮保存起点文件快照至本机 `/tmp/yanxu-model-hover-baseline.json` 指向的临时目录，保留已有改动，不操作 index。

## 实施

`frontend/src/features/agent/ModelPickerDialog.tsx#ModelPickerDialog`：

- 区分 mouse / keyboard / touch。程序化/初始化焦点不再展开二级设置；鼠标进入具体模型行才预览对应选项，预览不保存模型。
- 移开模型回到搜索或其他列表区域后，180ms 收起。进入二级面板会取消收起，留出跨越列表与侧栏间隙的时间。焦点在搜索区不再让二级面板一直停留。
- 明确键盘导航可打开，方向右键将焦点移入选项中的可操作控件，无控件时进入区域本身。
- 触屏不将 pointerenter 视为悬停；点按模型时显式打开对应面板。手指抬起不触发鼠标离开计时。当前模型的点按不产生配置写入，新模型选择仍走原保存路径。
- 行引用跟随具体模型，避免触屏/键盘打开时沿用上一模型的位置；搜索过滤与卸载清理保持。

## 验证

- 新增程序化焦点、移回搜索两个单元反例，原实现 **2 failed / 2 passed**；增加真实 pointerType 的触屏经过反例。jsdom 的触屏事件显式保留 pointerType，完整点击交互在真实 hasTouch 浏览器中验收。
- 真实浏览器曾暴露“点按当前已选模型未触发选择变更，所以没有打开面板”，已以 touch pointerup 显式打开修复。键盘检查验证焦点位于二级面板内部，允许落到首个可操作控件。
- `npm --prefix frontend test -- src/design src/features/agent/ModelPickerDialog.test.tsx src/features/agent/Composer.test.tsx`：**108 passed / 8 文件**，3.63s。
- `npm --prefix frontend run build`：通过，含 typecheck；349 个生产文件无 source map，摘要记录 396 个源文件。
- `npm --prefix frontend run test:browser -- browser-tests/agent-runtime.spec.ts --grep '模型选择器|触屏点击当前模型'`：**2 passed**，7.0s。
- `npm --prefix frontend run test:browser -- browser-tests/agent-runtime.spec.ts browser-tests/agent-author-mode.spec.ts browser-tests/authorization-mode.spec.ts`：**9 passed**，52.7s，0 failed / 0 skipped。
- 浏览器覆盖初开/程序焦点隐藏、模型悬停展开、移入二级面板超过180ms保持、移回搜索收起、宽窄屏边界、方向键进入、真实触屏240ms保持、筛选、草稿与关闭回焦。记录 page 的配置 PUT，悬停预览及点按当前模型均为0次。
- `git diff --check`：通过。

所有写入和运行时模型请求在临时 vault / 本机桩中进行；没有在作者项目打开模型列表、切换配置或请求真实 Provider。当前本地服务提供最新静态 bundle，刷新即可生效。

[截图与本轮差异证据](../evidence/model-options-hover-2026-11-04/README.md)。本轮没有重复完整 Python、完整前端浏览器或发行认证。

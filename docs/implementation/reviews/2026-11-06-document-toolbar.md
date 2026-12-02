# 文稿工具栏 · 2026-11-06

作者在749px截图中指出预览/保存/返回任务/更多/收起挤在一排。范围仅文稿顶部动作。

## 调整

根因是局部实现混用了组件默认字号、文字动作与裸summary，最小间距未表达动作关系。沿用现有HeroUI与Iconoir，不引入新运行时或颜色。

- 预览/编辑与保存采用相同13px字号、8px圆角和统一高度；图标与文字横排，保存保留唯一墨青主动作。
- 返回任务/放大、更多与收起采用有名称的图标按钮，与正文操作用一条中性分隔线区分。布局/收起的原回调、更多Escape回焦与原生键盘操作保留。
- 桌面32px，手机44px；操作组可换行，图标按钮有说明与可访问名称。关闭仅收起现有文稿，不删除缓存或草稿。

## 验证

- 扩展真实文稿浏览器规格，要求命名动作分组、统一高度/基线、13px字号及手机点击宽度；先运行light749确认RED（旧工具栏无命名分组）。
- 初次聚焦守卫识别半格gap，改用既有8px间距；组件类型不支持title，说明移至原生包裹元素，未强行绕过类型。
- `npm --prefix frontend test -- src/shell/DocumentDock.test.tsx src/shell/ProjectShell.test.tsx src/design`：109 passed /8文件。
- `npm --prefix frontend run build`：typecheck与产物检查通过，350运行时文件、402源码摘要。
- 独立只读审查无阻碍：可访问名称、原动作与菜单键盘行为保留，分组允许换行。
- `npm --prefix frontend run test:browser -- document-reading.spec.ts editor.spec.ts layout.spec.ts ui-optimization.spec.ts`：**47 passed**。覆盖浅深色1440/749/390、保存/预览/撤销/切换与布局；人工核对浅色749/390及深色749菜单。仅临时vault，作者8765服务保持运行。
- 402源码摘要与dist逐项匹配，相关`git diff --check`通过。12张截图与RED/中间失败/最终GREEN日志见[验收目录](../evidence/document-toolbar-2026-11-06/README.md)。未使用真实Provider，未重打桌面包，未改变Git index。

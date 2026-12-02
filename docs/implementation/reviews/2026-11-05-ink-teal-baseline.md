# 2026-11-05 墨青视觉基线与首页轻量优化

## 作者决定

保留满意的首页，不做彻底重排。以克制的现代写作工具为方向，加强与现有Logo呼应的墨青色，统一全站视觉基线。

## 实施

1. `frontend/src/design/globals.css`：低饱和墨青accent与同色相轻微中性底色；新增跨frame共用neutral变量，保留旧figma命名兼容。HeroUI的foreground/default/field/focus/overlay等映射到相同语义token，深浅主题各自解析；主动作前景色按主题变化，深色不固定白字。共享HeroUI按钮采用13px文字/8px圆角。
2. `components/forms/fieldStyles.ts`与六个Project表单适配器：同一套13px标签/说明、8px圆角、1px边界、字段填充与无默认阴影。调用方可以通过已有class参数保留紧凑工具栏、只读/特殊编辑布局。字段焦点、错误、禁用与只读语义保留。设置页直接使用HeroUI的字段同步采用共享基线。
3. `EntityEditorFields.tsx`移除局部surface底色覆盖，避免同一资料表单中名称/简介/类型采用不同边界与填充。
4. `components/ui/Button.tsx`：普通按钮统一8px圆角；accent使用主题相关前景色。保留创建类ink与提交类accent语义，以及显式图标/发送控件形状。
5. 首页保留Logo、文字、输入区、三张工作流卡、活动图的内容、尺寸与顺序；起步标题改为13px/h2，起步卡和活动区移除重复边线投影，保持轻量边界。
6. 设计规范v1.1与rebuild-progress同步更新。未改AI授权、数据/API或持久化逻辑。

## RED与修正

`npm --prefix frontend run test:browser -- visual-baseline.spec.ts -g light`：2 failed。旧强调色绿蓝通道差122，字段border为3px。实现后首轮品牌检查通过，但字段比较继续失败，定位到EntityEditorFields的局部白底覆盖；移除该覆盖后深浅色统一。

## 验证

- `npm --prefix frontend run build`：通过（含typecheck与打包源码摘要）。
- `npm --prefix frontend test -- src/components/forms src/components/ui src/shell src/design src/features/settings`：270 passed / 28文件。
- `npm --prefix frontend test`：1791 passed / 168文件。
- 扩大浏览器命令：`npm --prefix frontend run test:browser -- visual-baseline.spec.ts sidebar-colors.spec.ts reading-column.spec.ts authorization-layout.spec.ts composer-popover-layout.spec.ts blueprint-layout.spec.ts contrast-tiers.spec.ts ui-review-regressions.spec.ts about-settings.spec.ts`：39 passed / 1 failed。覆盖首页原构图、草稿存活、宽窄阅读栏、侧栏颜色、授权/知识/参考弹层、蓝图、错误就近恢复、事实登记、触控区域与对比度。
- 唯一失败为关于页手机缩放后两次几何读取的左边距差63.25px；未改关于页或其测试，`npm --prefix frontend run test:browser -- about-settings.spec.ts visual-baseline.spec.ts`复跑6 passed。最终新增视觉检查也包括真实下拉选项13px/对比度、Escape回焦、跨资料与设置字段外观、390px无溢出。40条不同浏览器用例最终均有通过记录，不将首次失败抹去。
- 相关`git diff --check`通过。未做全量浏览器或桌面安装器复验。

## 边界与证据

沿用已安装HeroUI v3官方主题文档，组件CSS仍按需加载，没有引入新运行依赖。全部浏览器使用临时vault，没有模型调用、作者数据写入、Git index操作或运行中桌面应用替换。网页bundle已更新；桌面安装包本轮未重打。

[截图及原始日志](../evidence/ink-teal-baseline-2026-11-05/README.md)。

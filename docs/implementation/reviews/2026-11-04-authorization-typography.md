# 2026-11-04 授权模式弹层排版修复

来源：作者在本地浏览器指出授权模式文字不协调。保留当前授权文案、模式 ID 与后端权限规则，只调整显示结构并修复说明区域的点击行为。保存本轮前文件快照于本机 `/tmp/yanxu-auth-typography-baseline.json` 指向的临时目录，未覆盖既有修改，未操作 index。

## 实施

- `frontend/src/features/agent/AuthorizationModePopover.tsx#AuthorizationModePopover`：标题改为“授权模式”，帮助按钮降为轻量文本；每项只保留单选标记，移除重复模式图标。选中背景覆盖完整选项。
- 标题与说明共用一条文本列，统一 13px 字号、20px 行高、4px 标题说明间距，说明使用常规字重与次级正文颜色。风险色只强调“完全访问权限”的标题。
- 新增懒加载的 `authorization-mode.css`，显式引入所需 HeroUI Popover、RadioGroup、Radio、Description 样式，避免冷启动样式依赖其他页面的访问顺序。移除组件库垂直 RadioGroup 默认施加的 16px 顶部外边距。沿用全局 reduced-motion 规则。
- 说明仍是 Radio.Content 的语义兄弟节点，保留 aria-describedby。原先点击说明仅关闭、不选中，现为选择对应模式且仅报告一次修改；已选模式、禁用、键盘选择与关闭回焦仍由现有控制负责。

## RED / GREEN 与范围

- 原实现的四个隔离浏览器反例均失败：732px / 390px × 浅色 / 深色，标题与说明错位 8px。额外密度检查复现标题前间距 42.25px，修复默认外边距后收敛。
- 原说明点击单元反例失败，回调为 0 次；修复后 5 项授权控件测试通过。
- `npm --prefix frontend test -- src/design src/features/agent/AuthorizationModeControl.test.tsx src/features/agent/Composer.test.tsx`：**8 个文件、108 passed**，3.63s。
- `npm --prefix frontend run build`：通过，含 typecheck；349 个生产文件无 source map，摘要覆盖 395 个源文件。
- `npm --prefix frontend run test:browser -- browser-tests/authorization-layout.spec.ts browser-tests/agent-runtime.spec.ts browser-tests/authorization-mode.spec.ts`：**11 passed**，52.5s，0 failed / 0 skipped。
- 新浏览器反例检查：标题说明同列、段落间距、正文阅读宽度、字号、说明对比度 ≥4.5:1、视口边界、Escape 与焦点恢复；截图等待弹层完全显现，不将入场动画的透明帧当作深色验收截图。

全部浏览器写入使用独立临时 vault；模型交互只使用本机桩服务，没有在作者项目上切换授权或发送请求。本轮不重复上一轮完整前端、完整 Python 或发布验收的结论。

[截图与本轮差异证据](../evidence/authorization-typography-2026-11-04/README.md)。

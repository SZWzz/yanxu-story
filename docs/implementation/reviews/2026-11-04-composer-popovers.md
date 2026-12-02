# 2026-11-04 知识范围与参考资料弹层排版

作者指出输入区漏斗与“作者”两个入口也有文字不协调问题。本轮覆盖知识范围菜单、参考资料面板及其中的进度下拉选项，延续已确认的授权模式排版。

## 实施

- `frontend/src/features/agent/KnowledgeScopePopover.tsx#KnowledgeScopePopover`：说明与作者标题同列，正常 13px/20px 正文，选中背景覆盖完整选项；搜索、空态、错误、当前视角使用一致层级，长人物名可换行。点击作者说明也能选择作者，仅回调一次。
- `frontend/src/features/agent/ReferenceProgressControls.tsx#PositionSelect`：字段标签与选中值都为 13px，移除组件库对选中值施加的桌面 14px / 手机 16px 默认字号；下拉与字段等宽，长选项可换行。保留“不限定故事进度 / 与故事进度相同”的空值语义。
- `frontend/src/features/agent/Composer.tsx#Composer`：参考说明使用正常正文大小，状态提示同步；进度菜单打开时由子菜单接管 Escape，先关闭下拉，再关闭外层并回焦到漏斗。
- 共用 `composer-popovers.css`：懒加载明确包含 Popover、Radio、SearchField、Select、ListBox 等所需样式；原 `authorization-mode.css` 保留为兼容入口。统一单选项排版，避免组件默认外边距或页面访问顺序改变观感。

## 反例与验证

- 新增 732px / 390px × 浅色 / 深色 × 两种弹层，原实现 **8 failed**：知识标题与说明错位 8px，参考说明 11px。后续字体反例测得 Select.Value 桌面 14px、手机 16px。
- 作者说明点击反例：旧实现未回调选择，修复后单次选择与关闭通过。
- 首次整组浏览器 **19 passed / 1 failed**，暴露引入组件样式后 Select 入场期间焦点交接的 Escape 时序。仅靠检查父层焦点不足，因此进度选择显式控制 open，打开期间以捕获事件关闭自身；监听随关闭/卸载移除。聚焦真实浏览器复验 **1 passed**。
- `npm --prefix frontend test -- src/design src/features/agent/KnowledgeScopePicker.test.tsx src/features/agent/ReferenceProgressControls.test.tsx src/features/agent/AuthorizationModeControl.test.tsx src/features/agent/Composer.test.tsx`：**111 passed / 10 文件**，4.23s。
- `npm --prefix frontend run build`：通过，含 typecheck；349 个生产文件无 map，摘要记录 396 个源文件。
- `npm --prefix frontend run test:browser -- browser-tests/composer-popover-layout.spec.ts browser-tests/authorization-layout.spec.ts browser-tests/agent-runtime.spec.ts browser-tests/authorization-mode.spec.ts browser-tests/agent-author-mode.spec.ts`：**20 passed**，1.1m，0 failed / 0 skipped。
- `git diff --check`：通过。

全部写入测试使用独立临时 vault；真实模型未调用，运行时测试仅本机桩。没有在作者项目上切换视角、进度或发送消息，也没有操作 index。当前本地服务直接提供最新静态 bundle，不需要重启后端。

[截图、差异与验收证据](../evidence/composer-popovers-2026-11-04/README.md)。本轮没有新增完整 Python、安装器或发行结论。

# 桌面启动页精修证据

**当前普通启动展示已按作者要求隐藏两行状态文字，见 [后续调整与新截图](quiet-startup/README.md)。下方为首轮精修历史证据。**

对应[实施记录](../../reviews/2026-11-08-desktop-boot-polish.md)。2026-11-08，全部功能验证使用隔离环境。

- `yanxu-boot-polish-ui-final.log`：真实离线HTML/CSS/JS，4种主题/窗口组合与错误、等待、重试、减少动态效果、无桥接、迟到状态、对比度；IPC为边界夹具。
- `yanxu-boot-polish-native-final2.log`：真实Electron + 开发sidecar，不是新发行包。原生目录响应、直接作品信息、真实命名/跳过AI、设置UI外观保存、浅色刷新与深色重开；临时vault/userData已清理。
- `yanxu-boot-polish-unit-final2.log`：1877 passed；`yanxu-boot-polish-desktop-final2.log`：84 passed。
- `yanxu-boot-polish-build-final.log`：typecheck/build通过；`yanxu-boot-polish-browser-final2.log`：11 passed。
- `yanxu-boot-polish-bootstrap.log`：34 passed且vaultguard clean。
- `src-digest.json`：417项与实际源码一致；`runtime-sha256.json`：358个Web产物；`changed-runtime-source-sha256.json`：本轮桌面/主题/目录联动运行时文件。
- `yanxu-boot-polish-web.json`：8765只读确认当前Web入口；额外确认 `/static/desktop-appearance.js` 字节相同。
- `preliminary/`：RED与中间超时/定位/布局采样记录，不替代最终通过。

代表截图：

[浅色加载](screenshots/loading-light-1280.png) · [深色加载](screenshots/loading-dark-1280.png) · [小窗口长等待](screenshots/waiting-dark-440.png) · [小窗口错误恢复](screenshots/error-collapsed-dark-440.png) · [真实Electron启动](screenshots/native-restored-dark-boot.png) · [原生选择后直接作品信息](screenshots/native-project-step.png)。

共24张截图，人工查看代表状态。未修改作者应用或工作区，未调用真实Provider；安装包未重打。

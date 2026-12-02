# 初始化弹窗验收证据

对应[实施记录](../../reviews/2026-11-08-project-setup-modal.md)。2026-11-08，全部浏览器验收在临时vault中执行。

- `yanxu-setup-unit.log`：177文件 / 1870 passed。
- `yanxu-setup-build.log`：typecheck/build通过。
- `yanxu-setup-bootstrap.log`：35 passed，vaultguard clean。
- `yanxu-setup-desktop.log`：82 passed。
- `yanxu-setup-browser-final.log`：16 passed；原始性能另存 `performance.json`。
- `src-digest.json`：417项与当前源码逐项核对；`runtime-sha256.json`：358个产物。
- `yanxu-setup-web-verification.json`：8765健康与5个实际入口资源字节核对，只读。
- `preliminary/`：RED、中间定位失败、无匹配测试和修正后单项通过记录；不以其替代最终通过。
- `screenshots/`：22张，三步浅深色1440/749/390共18张、模型完整表单2张、清理后首页2张。AI配置为测试夹具，无真实密钥。

已人工查看的代表截图：

[存储位置·浅色1440](screenshots/setup-workspace-light-1440.png) · [作品信息·浅色749](screenshots/setup-project-light-749.png) · [AI完整表单·深色390](screenshots/setup-model-configured-dark-390.png) · [首页·浅色1440](screenshots/home-without-guide-light-1440.png) · [首页·深色390](screenshots/home-without-guide-dark-390.png)。

测试日志中的临时绝对路径是本机证据，不是可分发配置。未调用真实Provider，未重打桌面包，未修改作者作品或Git index。

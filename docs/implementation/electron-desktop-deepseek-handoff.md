# DeepSeek 交接：Electron 桌面版与工作区位置

请按 [Electron 桌面版与工作区位置实施计划](../superpowers/plans/2026-10-24-electron-desktop-workspace-plan.md) 实施 EDP00–EDP05。首轮交付要以当前版本 `0.6.0a1` 优先产出可供作者测试的 Windows x64 与 macOS arm64/x64 安装包；Linux、自动更新和公开发行流程暂不阻挡这次交付。

开始前阅读仓库 `AGENTS.md`、`RTK.md`、实施计划和当前相关代码。按仓库约定先写聚焦失败测试并运行，再做最小实现；保留当前工作区的全部无关用户改动。目标是 Electron Forge 外壳、现有 React/Vite + FastAPI 单一运行时、由主进程选择并持久化的全局 workspace root，以及可验证的 Python sidecar 安装包。浏览器版和 Docker 版必须继续独立工作。

先验证 sidecar 资源布局和工作区路径，再产出可安装内测包。Windows x64 使用 Forge NSIS 向导式 `Setup.exe`（可选安装目录、快捷方式、卸载项；Squirrel 一键静默安装已替换）；macOS arm64 和 x64 分别产出 `.dmg` 与 `.zip`。Windows 包在 Windows runner 构建，macOS DMG 在 macOS runner 构建；产物写入 `desktop/out/make/` 或可下载的 workflow artifact，并报告 artifact 下载位置、文件名、哈希、OS/架构和签名状态。无证书时明确标注 unsigned test build 及 SmartScreen/Gatekeeper 实际提示，不宣称可公开分发。Linux 和公开发行签名流程后置。

不要删除或自动搬动任何 vault 数据；不要把开发机配置、凭据或模型文件放进发行物；不要把尚未验证的平台/架构报告为支持。内测验收需在真实 Windows x64、macOS arm64/x64 上覆盖安装、选择工作区、建项目、重启重开、切换工作区、卸载重装后 vault 仍保留。完成各阶段后更新计划索引与进度/验收记录，报告实际命令、每个平台结果、现存失败和环境阻塞。真实 provider canary 未获单独授权时保持未运行。

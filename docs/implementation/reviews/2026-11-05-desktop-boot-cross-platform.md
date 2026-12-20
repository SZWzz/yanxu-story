# 2026-11-05 桌面启动动画：其他平台补打包

已完成 Mac Intel、Windows x64、Linux x64，并将 Apple Silicon 一并改为同次 CI 原生构建的统一产物。7 份文件已下载、校验并更新今天的下载目录。

源码 `d145b25f613bd6735ecfb0b029d4be105fb715bb` 与上轮动画版本一致；相对 B2 只有启动页 HTML/CSS/JS 和两份测试变化。本轮不新增生产行为，不混入当前工作树其他改动，main、HEAD、作者 index 均保持原样。通过既有专用分支触发 [原生构建 41984817407](https://github.com/SZWzz/yanxu-story/actions/runs/41984817407)，四个 job 全部 success。

## 验证

四个原生 runner 各自 typecheck/build 浏览器资源、冻结相应架构引擎、侧车健康检查、打包、真实首次选择工作区、保存位置与退出重开。Windows 输出 Setup.exe + ZIP，Mac 两架构各 DMG + ZIP，Linux portable ZIP；无需在作者机器经 Rosetta 运行 Intel 应用。

下载验证 7 份文件的大小/SHA-256、四个 ZIP 各 396 个前端源码摘要、架构/平台、空凭据配置、无作者数据、相对链接与可执行权限均通过。真实 app.asar 的启动页三文件、main.js、PNG 与固定源码一致；Windows 文本仅按 Git checkout 的 CRLF 正规化，二进制和文件哈希不正规化；两个 Mac 的真实 ICNS 内容也匹配。

新增 ASAR 测量脚本首次未识别 Windows ZIP 的根级 resources/app.asar，按实测结构修正了检查工具，保留初次失败日志；产品文件未变化。先前 82 项桌面测试和 4 项 Python 打包检查的记录属于上轮 UI 实施，本轮未将其冒充重新运行。

[全部安装包](../../../build/early-access-20261105/packages/README.md)、[来源与哈希](../../../build/early-access-20261105/packages/SOURCE.json)、[完整证据](../evidence/desktop-boot-cross-platform-2026-11-05/README.md)。之前同日的本机 arm64 产物保留在 packages-local-arm64-before-ci；11-04 包亦未删除。正在运行的作者 App 不替换、不重启；无真实 Provider 调用，无公开 Release。签名/公证、Windows 安装器安装/卸载交互、文学质量仍沿用内测边界，不以首次启动烟测替代。

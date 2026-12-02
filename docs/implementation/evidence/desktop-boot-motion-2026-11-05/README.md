# 桌面启动 Logo 动画验收 · 2026-11-05

- `red.txt`：真实旧页面找不到 Logo 加载标记，先失败。
- `browser-ui.json`：真实离线 HTML/CSS/JS + IPC 边界夹具；1280×860、440×520，深浅色全部通过，12 张截图含加载/首次目录/错误。覆盖 loading → error → retry、first-run、stopping、ready、IPC 重连、无桥接与减少动态效果；未启动模型或接触作者项目。
- `desktop-tests.txt`：82 passed；`python-tests.txt`：4 passed。
- `native-animation.json`：真实打包 Electron + 冻结后端，在独立临时工作区观察 77 个启动帧，Logo opacity 0.48—0.999999，随后 ready。不是模拟引擎成功。
- `first-run.txt`：实际包首次选择工作区、保存位置、退出重开均通过。
- `packaged-ui.json`：实际 app.asar 中 3 份 UI 与 PNG 哈希匹配当前源码，避免只改源码未打包。
- `local-make.txt`：Forge 原生 arm64 DMG/ZIP、资源链接整理、严格 codesign 验证。
- `SOURCE.json` / `task.patch`：5 个源码/测试文件变化，基于已验收 B2 包源码隔离构建；后端/前端资源未变，复用该包的冻结 sidecar，没有混入工作树其他变动。

新版只重新构建 macOS Apple Silicon；其他系统仍为 11-04 产物。当前作者 App 和工作区不替换、不重启；无真实 Provider 调用；作者 index 哈希保持不变。没有对未来 macOS、Windows/Linux 原生动画或长时间帧率作验收声明。

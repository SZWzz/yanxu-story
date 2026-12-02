# 2026-11-04 桌面应用图标修复

状态：三端四目标原生包已完成，7 份文件已校验并替换下载目录。作者正在运行的已安装应用保持原样，新包可在方便退出后替换。

## 原因

Forge 未设置 `packagerConfig.icon`，Windows maker 未设置 `setupIcon`，BrowserWindow 未传 PNG。网页已有 logo/favicon 不会自动嵌入桌面应用。已安装旧包的图标内容与项目 ICNS 不同，真实包门禁复现失败，确认不是仅凭文件名推断。Electron Packager 可能保留 `CFBundleIconFile=electron.icns` 但替换其中图片，因此最终按内容哈希和系统图标服务验证，而不是仅看文件名。

## 实现

应用 brand 技能保持现有标记：`frontend/public/icon-512.png` 的“叙”字、卷轴、砚台图案不变。新增 `scripts/render_desktop_icons.mjs`，用现有 Playwright/Chromium 离线缩放，生成 PNG、Windows 多尺寸 ICO、含 1024px 表示的 ICNS；不增加运行时依赖，不重画标记。桌面 PNG 与现有 Web launcher PNG 字节一致。

- Forge 应用图标：`desktop/assets/icon`，按目标平台使用 ICNS/ICO。
- macOS DMG 与 Windows Setup.exe 使用匹配的 maker 图标。
- BrowserWindow 使用 `desktop/assets/icon.png`，覆盖窗口和 Linux Dock。Linux ZIP 不负责安装系统菜单项或修改文件管理器对 ELF 的默认展示。
- macOS 原生 first-run 门禁从真实包 Info.plist 找图标文件，以 SHA-256 比对源 ICNS，默认 Electron 内容即拒绝。

## 验证与范围

- RED：应用/maker 配置及原生图标资产 0 passed / 4 failed；旧安装包真实图标哈希与项目图标不符，门禁拒绝。
- GREEN：`npm --prefix desktop test`，82 passed；`.venv/bin/python -m pytest -q tests/test_desktop_artifacts.py`，4 passed。
- `node scripts/render_desktop_icons.mjs` 生成；`iconutil --convert iconset ...` 可解出正常各尺寸 PNG，目视确认图案保持一致。
- 本机完整 frontend build、PyInstaller、冻结 Plan 两步 accepted、Forge arm64 DMG/ZIP、真实 first-run 选择临时工作区/重开恢复通过。
- 通过 AppKit `NSWorkspace.iconForFile` 读取**新打包 App 的系统图标**并导出 PNG，目视确认系统显示的是项目图案，包含 macOS 自身的图标遮罩。不是仅查看素材文件。
- 本轮新源码同时包含上轮已授权的 Harness 版本显示，完整冻结后端重新构建，不复用缺少该字段的旧 sidecar。

构建提交 `f9f57f412dc6545fec6b4b7406ca132a28d1fefd`，[原生构建](https://github.com/SZWzz/yanxu-story/actions/runs/41833370669)。作者工作区/Provider/正在运行的桌面应用未被修改或重启；测试仅使用临时数据，不调用真实模型。不在作者 Apple Silicon 桌面运行 Intel 应用，Intel 验收在原生 CI runner 进行。

[系统图标预览](../evidence/desktop-app-icon-2026-11-04/system-app-icon.png)。最终产物与校验结果附后。


## Windows 验收测量修正

首轮 F9 构建的 Windows 包已生成，但 `smoke-first-run` 隐藏原生窗口后，Playwright 点击等待 visible/enabled/stable 超时。增加真实点击前 `BrowserWindow.show()`，不使用 force、不跳过断言，Mac 本机真实首次流程再次通过；新原生 run 的 Windows 首次启动与重开检查也已通过。

最终验证提交为 `b2a0ac28b7943e3cbe872999d069d003b57f44d2`，[最终构建 41835045707](https://github.com/SZWzz/yanxu-story/actions/runs/41835045707)。与 F9 相比仅测试脚本改变，应用代码和图标未变化。仍保留 F9 的失败记录，不把旧超时当成已通过。


发行包还通过 `@electron/asar.extractFile` 读取真实 `app.asar/assets/icon.png`，逐字节 SHA-256 与项目 PNG 比对，防止仅配置了路径却漏打素材。Mac 包原生图标另由实际首次启动门禁按 Info.plist 引用定位并核对 ICNS 内容。


最终四个原生 job 全部 success；7 份发行文件与原始 manifest 的 SHA-256/大小完全一致，4 个 ZIP 中实际 app.asar 的 runtime PNG 均匹配原项目标记。Mac 真实包中的 ICNS 另有原生门禁检查。产物沿用 `build/early-access-20261104/packages/` 路径，旧包保留为 `packages-before-native-icons-c85ba622`。

[下载说明](../../../build/early-access-20261104/packages/README.md)、[原生构建状态](../evidence/desktop-app-icon-2026-11-04/ci-run.json)、[文件校验](../evidence/desktop-app-icon-2026-11-04/download-validation.json)、[实际 runtime 图标](../evidence/desktop-app-icon-2026-11-04/runtime-icon-validation.json)。

当前已安装 App 仍保持运行，不覆盖正在使用的应用或关闭作者会话；用户保存并退出后即可用新 DMG 替换。82 项测试、4 项 Python 打包检查、完整本机冻结/Plan/原生包检查、四目标 CI 和实际产物校验的分层结果分别保留，不扩大为 Windows 安装器交互/签名或真实模型质量已验收。

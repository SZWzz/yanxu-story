# 2026-11-04 桌面版首次启动阻断修复

状态：本机安装应用已修复并重新打开；真实首次启动/选择工作区/重开恢复通过。三端四目标原生构建均已通过新增真实首次启动门禁；7 份本地发行文件已下载、校验并替换。

## 原因与原验证缺口

作者安装的 `<APPLICATIONS>/Yanxu Story.app` 未启动 sidecar，停在 boot 页，用户设置尚未写入。隔离 userData 后启动**实际安装的应用**复现：preload bridge 存在，`yanxu:get-status` 被主进程拒绝，URL 中的 `Yanxu%20Story.app` 与自拼的含空格 file URL 不匹配。boot.js 没有处理 invoke rejection，标题保持初始加载文案。

此前 `smoke-packaged-app.js` 设置 `YANXU_DESKTOP_SMOKE_WORKSPACE`，自动给出工作区并绕过首次确认。它证明了后端/项目写入/重启能力，但没有证明首次启动页面能接通 IPC。原 a148e813 包不应作为新用户首次启动可用的内测包继续分发。

改正 URL 后，新的真实 UI 测试又发现：`confirmDefaultWorkspace` / `chooseWorkspace` 保存设置后没有把所选路径赋给 `status.workspaceRoot`，随后 `startEngine` 仍收到 null。真实包测试等不到导航；聚焦单测独立复现该传值缺口。

## 修复

- 主进程以 Node 标准库 `pathToFileURL(...).href` 生成 boot 页 URL，保留原窗口/主 frame/来源校验；覆盖空格、中文、`#`、`%` 安装路径，其他文件页仍拒绝。
- `persistWorkspace` 同时更新本次运行的工作区根路径。即使设置写入失败，本次明确选择的路径仍可使用，符合原提示；不会自行选用默认位置。
- boot 页捕获 getStatus rejection，显示错误详情与重新连接/退出入口，重试不重复订阅状态流。
- 新增 `smoke-first-run.js`：使用真实打包应用和独立 userData，不设自动工作区；确认 first-run 状态和真实页面标题、选择前无设置/无 vault；仅替换 OS 文件夹对话框返回值，点击真实选择按钮；通过正常 IPC 启动临时工作区，检查保存路径并关闭/重开恢复。Provider 配置、第三方认证和 XDG 目录隔离到临时目录，不调用模型。
- macOS/Windows/Linux CI 均加入该测试，Linux 通过 xvfb 运行真实 Electron UI。

## 证据

- 旧安装应用：真实 IPC probe 与 first-run 脚本拒绝 `yanxu:get-status`；路径/UI 失败单测 0 passed / 2 failed。
- 二次传值反例：boot-page 单测 2 passed / 1 failed，原真实流程等待导航超时，工作区设置已写入但临时 vault 未创建。
- 最终 `npm --prefix desktop test`：77 passed；`tests/test_desktop_artifacts.py`：4 passed。
- 本机新 Mac 包：真实首次确认→选择含中文/空格的临时路径→启动→退出→重开，通过。
- 从新 DMG 替换本机安装应用，严格签名校验与同一真实流程再次通过；旧应用完整保存在 `build/early-access-20261104/installed-app-before-first-run-fix/Yanxu Story.app`。作者 userData、工作区和 Provider 配置未删除/重置；通过标准应用启动重新打开，等待作者选择工作区。
- 原 9a 下载目录保留为 `build/early-access-20261104/packages-before-first-run-fix-a148e813/`，同名 `packages/` 只放修复后的包。

修复提交：`ed6db43e575defe34e2a84e02dca4beef34b093f`。[原生构建 41807532912](https://github.com/SZWzz/yanxu-story/actions/runs/41807532912)。作者 main/HEAD/暂存区保持原状，无真实模型请求，当时 8765 临时验证 Web 服务（非默认端口）继续保持关闭。


最终原生 CI：Linux x64、Windows x64、macOS arm64/x64 四个 job 全部 success；每个目标均执行了真实 renderer 首次确认、OS 对话框响应夹具、正常 IPC 选择临时工作区和保存后重启恢复。该测试未使用自动工作区 smoke hook。见[CI 状态](../evidence/desktop-first-run-2026-11-04/ci-run.json)。


最终交付：[安装说明](../../../build/early-access-20261104/packages/README.md)，沿用原 `packages/` 目录和文件路径；7/7 SHA-256/字节数匹配，4 个 ZIP 的 396 份前端源文件按平台换行核对、架构/空凭据/无作者数据/包内链接校验通过。见[只读下载验收](../evidence/desktop-first-run-2026-11-04/download-validation.json)、[本轮差异](../evidence/desktop-first-run-2026-11-04/task.patch)。

本机应用使用同源修复 shell 重建，复用前轮已验证且源码未改变的冻结后端；原生 CI 对四个目标进行了完整重建。两处产品修复都位于 Electron 层，backend、frontend 和冻结 launcher 源码树未变化。作者真实 userData 未被重置，8765 不作为桌面启动依赖；本轮未调用真实 Provider。签名/公证及安装器人工验收的既有边界保留。

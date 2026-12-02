# ADR 0.6.0：桌面壳改用 Electron，工作区根目录由主进程确认并持久化

- 状态：已接受
- 日期：2026-10-24
- 决策人：Yanxu Story 项目
- 取代：[ADR 0.3.3：桌面端技术栈选择 Tauri](adr-0.3.3-desktop-shell.md)（原文与日期保留，不再作为现行决策）
- 对应计划：[Electron 桌面版与工作区位置实施计划](../superpowers/plans/2026-10-24-electron-desktop-workspace-plan.md)

## 背景

0.3.3 的 ADR 选了 Tauri，理由是复用现有 Web 前端与 `backend.main:app`，不复制第二套后端。这个理由仍然成立，但那时仓库里并没有 `frontend/src-tauri`：Tauri 只停在"预留位置"。0.6.0 需要真正交付可安装的桌面内测包，桌面壳的实际约束变成打包成熟度，而不是抽象的桥接边界。

主要差异：

- Tauri 要求每台构建机装 Rust 工具链和平台系统 WebView 依赖（Linux 上是 WebKitGTK），本仓库当前没有任何 Rust 代码、`cargo` 门或 Tauri 依赖锁。
- Electron 与前端同属 Node 生态，Forge 直接提供 NSIS、DMG、ZIP 三类 maker，正好是首轮 Windows x64 + macOS arm64/x64 的交付形状。
- 桌面壳要做的事很少：选工作区目录、启动/停止 Python sidecar、等 `/health`、加载本机 FastAPI 地址。这三件事用任一 Electron 进程模型都能写清楚，用 Tauri 也不会更少。

因此本 ADR 把桌面壳改为 Electron + Electron Forge，并把"工作区根目录"提升为显式的产品决定。

## 决策

1. **桌面壳用 Electron，打包用 Electron Forge。** 桌面工程独立在 `desktop/`，有自己的 `package.json` 与锁文件；Electron 依赖不进入 `frontend/package.json`。
2. **只保留一个前端和一个后端。** 窗口加载本机 FastAPI 服务提供的已构建 `frontend/dist`；不新增第二个 React SPA、第二个 FastAPI 入口或第二份故事数据库。浏览器版、Docker 版与桌面版共用同一份 API 契约、`project_id` 隔离和作者确认边界。
3. **v1 只有一个全局工作区根目录。** 首次启动先让作者确认位置，默认 `~/Documents/Yanxu Story`；确认前不创建目录、不启动后端。确认后这个绝对路径写入主进程的本机设置，之后每次启动都开同一个 vault。新建项目仍由现有后端在 vault 内按 `project_id` 隔离，不在每个新项目流程里重复挑路径。
4. **路径以绝对路径传给 sidecar。** 主进程通过 `NOTES_DIR`、`PLUGINS_DIR`、`STORYIDE_CONFIG_FILE`、`STORYIDE_HOST`、`PORT` 传递运行时位置；后端不依赖 Electron 的当前工作目录。相对路径的既有默认（`./data`、`./plugins`）只保留给浏览器/Docker 链路。
5. **持久数据不进入安装目录。** vault 与 `.storyide` 留在作者选择的目录；插件目录放在 Electron `userData` 下的可写位置；`userData` 只保存工作区位置、桌面偏好、日志与必要运行元数据，不保存 provider 密钥或项目内容。
6. **换位置只切换，不搬迁。** 切换工作区不复制、不合并、不删除旧数据，并明确告知原数据仍在旧位置。所有搬迁都是独立的、显式的、可审阅的产品操作。
7. **支持平台按实际验证记录。** 首轮交付 Windows x64（NSIS 向导式 `YanxuStorySetup.exe`）与 macOS arm64、x64（`.dmg` + `.zip`）；Linux、自动更新和公开发行签名/公证后置。没有真机验证过的平台/架构不写成"已支持"。
8. **内测包与公开发行版分开记录。** 无证书时产出 unsigned test build，并写明 SmartScreen / Gatekeeper 的实际提示；公开分发前补 Windows 代码签名与 macOS Developer ID 签名 + 公证，凭据只通过受保护 CI secret 注入。

## 方案边界

### Electron 主进程负责

- 首次启动的位置确认、系统文件夹选择器、可写性校验与设置持久化（版本化文件，位于 `app.getPath('userData')`）。
- 单实例运行；启动 Python sidecar；动态端口与冲突重试；等待 `/health` 成功后才显示工作区。
- 启动失败、配置损坏、端口冲突、健康检查超时、sidecar 异常退出都返回明确状态和可重试入口；不显示空工作区冒充成功。
- 退出时取消新任务、给后端限时优雅关闭，并确保子进程（及其子进程）退出，快速退出与重复启动都不留孤儿进程。

### 渲染进程与 preload

- `nodeIntegration: false`、`contextIsolation: true`、`sandbox: true`；页面拿不到 Node API，也不加载远程代码。
- 只通过窄 preload API 暴露"读取存储位置状态、请求选择工作区、请求受控重启"，IPC handler 校验调用来源；目录选择由主进程调用系统对话框完成，渲染进程不能指定任意文件系统路径让主进程读写。

### FastAPI 继续负责

- 文档、项目、SQLite 故事状态、标签、图谱、RAG、Agent 任务与作者确认。
- `project_id` 边界、路径安全、Provider 配置与凭据隔离。
- 与浏览器版相同的错误、取消、超时和未知结果状态。

### 打包的 Python sidecar

- 每个 OS/架构单独构建并验证，不依赖开发机已安装的 Python、仓库 cwd 或全局包。
- 发行物包含 `backend.main:app` 及其依赖、配置模板、`VERSION`、`frontend/dist`、vendor 资源、主题/语言/插件资源；资源定位兼容冻结后的安装目录，并通过显式资源根（`STORYIDE_RESOURCE_ROOT`）在打包环境里可验证。
- 不打包 `data/`、作者真实 vault、密钥、模型权重或开发机配置。
- `llama-server` 等可选运行时不伪造可用性：未随包提供的平台必须显式显示"本地推理不可用"或要求配置外部程序。

## 为什么不是继续 Tauri

如果将来需要更小的安装体积或希望复用系统 WebView，可以重新评估 Tauri；重新评估的前提是仓库里真的出现 Rust 工程与对应的跨平台构建门。当前用 Tauri 只会额外引入 Rust 工具链、IPC 契约和另一套打包流程，而对"选目录 + 启停 sidecar + 显示状态"这三件事没有可测量的改善。

## 后果

- 正面：一种 Node 工具链覆盖前端与桌面壳；Forge 的 maker 直接对应首轮交付平台；桌面壳代码可脱离 Electron 运行时做单元测试（纯 Node 模块）。
- 代价：Electron 运行时的体积与内存高于系统 WebView 方案；每个平台仍需各自构建 sidecar，macOS DMG 只能在 macOS 上做。因此"开发机一次构建成功"不能当作其他平台的证据。Windows 的 NSIS 安装包由 electron-builder 自带 `makensis` 生成，macOS/Linux 也能产出并做结构校验，但安装/卸载交互仍须 Windows 真机验证。
- 风险：无签名内测包在 Windows SmartScreen / macOS Gatekeeper 下会有阻断式提示，必须在内测说明里写清，而不是让作者以为是安装包坏了。

# Electron 桌面版与工作区位置：进度、证据与阻塞

**2026-11-24 更新（Windows 安装包形状）：** Windows 的 maker 从 Squirrel.Windows 换成 NSIS 向导式安装包。Squirrel 是**一键静默安装**：直接装进 `%LOCALAPPDATA%`，没有安装向导、不能选目录、没有控制面板卸载项，所以作者拿到的"Windows 包"实际只有 `out/Yanxu Story-win32-x64/Yanxu Story.exe` 这个未打包的便携 exe。现在 `npm --prefix desktop run make` 在 Windows 上产出 `desktop/out/make/YanxuStorySetup.exe`：可选每用户/每机器、可选安装目录、开始菜单与桌面快捷方式、控制面板卸载项，卸载不删工作区。`verify-artifacts.py --platform win32` 改为校验 NSIS 结构标记（`NullsoftInst`）而不是只看文件名，因为 Squirrel 的 `electron-winstaller` 是**可选依赖**——缺失时 Forge 静默跳过 maker，job 仍然"成功"。本机（macOS arm64）已用 Forge 真实 maker 路径产出并校验安装包结构；Windows 真机安装/卸载交互仍未验证。

**2026-11-04 更新：** 当前三端四目标内测包已完成（macOS arm64/x64、Windows x64、Linux x64 ZIP），四个原生 CI job 全部通过，7 份文件校验通过。最新产物与安装验证边界见 [三端打包记录](desktop-alpha-2026-11-04.md)。以下 EDP00–EDP05 为首轮历史记录，其中“Windows 未产出 / Linux 延后”不再代表当前构建状态。

对应计划：[EDP00–EDP05 实施计划](../superpowers/plans/2026-10-24-electron-desktop-workspace-plan.md)。
本轮按 0.6.0a1 交付桌面内测包（macOS arm64/x64 已产出，Windows x64 未产出，见"阻塞"）。

**状态：** macOS arm64 与 x64 的 `.dmg`/`.zip` 已构建并通过 packaged smoke；Windows x64 `Setup.exe`
因本机没有 Windows 构建环境**未产出**（CI 工作流已写好但本轮未运行）。所有产物均为 **unsigned
internal test build**，不得描述成可公开发行版本。

## 环境

| 项 | 值 |
| --- | --- |
| 构建机 | macOS 27.0.1，Apple Silicon（arm64） |
| Python（开发） | 3.12.13，`.venv` |
| Python（x64 sidecar） | 3.12.15（python-build-standalone `20261021`，x86_64，Rosetta 下运行） |
| Node / npm | 22.23.1 / 10.9.8 |
| Electron / Forge | 45.0.0 / 8.0.1 |
| PyInstaller | 6.22.3（`desktop/requirements-sidecar.txt` 钉版本） |

## EDP00 基线（开工前实测，未修改任何产品代码）

| 命令 | 结果 | 分类 |
| --- | --- | --- |
| `npm --prefix frontend run typecheck` | exit 0 | 通过 |
| `npm --prefix frontend test` | **21 failed / 1714 passed**（8 个文件） | 既有失败，与本轮无关 |
| `npm --prefix frontend run build` | exit 0 | 通过 |
| `npm --prefix frontend run test:browser` | **38 failed / 189 passed** | 既有失败，与本轮无关 |
| `.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py` | 28 passed | 通过 |
| `.venv/bin/python -m pytest -q tests/test_project_*.py tests/test_story_state.py` | 55 passed | 通过 |

既有前端失败文件（开工前即失败，逐名记录以便区分新增失败）：
`src/design/numeric-guard.test.ts`、`src/design/token-guard.test.ts`、`src/design/scale-guard.test.ts`、
`src/services/agent.test.ts`、`src/features/agent/Timeline.test.tsx`、`src/App.test.tsx`、
`src/features/agent/Composer.test.tsx`、`src/shell/ProjectShell.test.tsx`。

已知环境阻塞（仓库既有记录，本轮实测复现）：
`tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility`
在 `submit_message` 的第二次调用上挂起（faulthandler 显示阻塞在 asyncio 事件循环，>300s）。
把本轮对 `agent_skills.py` 的唯一一行改动临时还原后**仍然挂起**，因此判定为既有缺陷
（`docs/implementation/rebuild-progress.md` 已多次记录该 node 被 deselect）。该文件其余
19 项测试通过（`--deselect` 该 node）。

### 冷启动资源盘点

| 资源 | 读取位置 | 打包处理 |
| --- | --- | --- |
| `config.yaml` | `STORYIDE_CONFIG_FILE` → 资源根 → cwd | 打进 sidecar `_internal/` |
| `VERSION` | 资源根 → cwd → 发行物 metadata | 打进 sidecar `_internal/` |
| `frontend/dist` | `resolve_static_root(资源根)` | 整体打进 `_internal/frontend/dist` |
| `frontend/dist/vendor` | `/static/vendor/**`（分享页/打印预览） | 含在 dist 内；构建前必须跑 `scripts/vendor_assets.py` |
| `themes/` | 资源根 | 打进 |
| `locales/` | 资源根 | 打进 |
| `skills/`（内置技能） | 资源根 | 打进 |
| `plugins/`（示例插件） | 资源根 / `PLUGINS_DIR` | 只打包只读示例；运行时 `PLUGINS_DIR` 指向 userData |
| vault + `.storyide` | `NOTES_DIR` | **不打包**（作者选择的位置） |
| provider 凭据 / MCP secrets | userData / 全局配置 | **不打包** |
| `llama-server` | `STORYIDE_LLAMA_SERVER` 或 PATH | **不随包**（见下） |
| `yanxu_harness` | 已安装 wheel | 随 PyInstaller 冻结 |

`llama-server` 未随任何桌面包提供：`backend/local_rag_models.py` 在找不到二进制时显示
"当前安装未包含 llama-server"，不会伪造本地推理可用。首轮内测需要本地推理的作者仍要显式配置
`STORYIDE_LLAMA_SERVER`。

### 为打包新增的资源根

`backend/resource_paths.py::resource_root()` 的优先级：`STORYIDE_RESOURCE_ROOT` →
`sys._MEIPASS`（冻结）→ 源码树根。`backend/main.py` 的 `THEMES_DIR`/`LOCALES_DIR`/`static_path`、
`bootstrap/config.py` 的启动文件查找、`agent_skills.py` 的内置技能根都改用它。桌面主进程显式传
`STORYIDE_RESOURCE_ROOT=<resources>/sidecar/_internal`，所以"资源在哪"不靠布局凑巧。

## EDP01 工作区位置与首次启动

- 设置存储：`desktop/src/settings-store.js`，`userData/desktop-settings.json`，`version: 1`；
  只存绝对 `workspaceRoot` 与白名单桌面偏好（`theme`）。未知版本/坏 JSON/相对路径一律判为
  corrupt → 原文件改名为 `*.corrupt-<ISO>` 保留，界面提示重新选择；**不猜、不回落到 `./data`**。
- 默认位置 `~/Documents/Yanxu Story`；确认前不创建目录、不启动 sidecar（`first-run` 阶段）。
- `inspectWorkspace()`：绝对路径校验 → 缺目录才创建 → 可写校验 → `.storyide` 探测（已存在则
  `hadExistingVault: true`，不清空）→ 目录用 `realpath` 规范化（macOS `/var` → `/private/var`，
  保证设置、API、界面写的是同一串路径）。
- 取消选择：IPC 返回 `{kind:'canceled'}`，应用停在 `first-run`，后端未启动。
- 切换位置：先弹确认框（列出新旧路径 + "旧数据不会移动、复制或删除"），再停 sidecar、改设置、
  重新启动，由主进程把窗口导航到新 origin。
- sidecar 环境：`NOTES_DIR`、`PLUGINS_DIR`（userData/plugins）、`STORYIDE_CONFIG_FILE`、
  `STORYIDE_RESOURCE_ROOT`、`STORYIDE_HOST=127.0.0.1`、`PORT`（动态）。
- 界面：设置页新增「工作区」分组（`frontend/src/features/settings/WorkspacePanel.tsx`），显示
  `/api/config` 报告的绝对路径、桌面相位、切换/打开文件夹入口，并声明"切换不搬迁"；新建项目面板
  显示 `catalog.workspace_root` 与"按自己的 ID 隔离"。
- 单元测试：`desktop/test/settings-store.test.js`（8 项）、`desktop/test/workspace.test.js`（9 项）
  覆盖取消/不可写/目录消失/已有 vault/切换/设置损坏/符号链接规范化。

## EDP02 主进程、渲染进程与安全边界

- `desktop/` 独立工程与锁文件；Electron 依赖不出现在 `frontend/package.json`。
- 窗口：`nodeIntegration: false`、`contextIsolation: true`、`sandbox: true`、`webviewTag: false`；
  外链交给系统浏览器，`will-navigate` 只允许 boot 页与当前 sidecar origin。
- 单实例锁；第二实例聚焦已有窗口。
- 窄 preload（`desktop/src/preload.js`）：只有读取状态、确认默认位置、选择/切换位置、重启、重试、
  打开文件夹、退出、订阅状态。**所有通道无参数**，渲染进程不能把路径交给主进程；
  `registerIpcHandlers` 逐次校验主框架 + sender id + 允许的 origin/`file://` boot 页前缀。
- 启动：动态回环端口（`findFreePort`）→ spawn → `/health` 门（要求 `status=healthy` 且
  `ui.built !== false`）→ 显示工作区。端口冲突（stderr/EADDRINUSE）重试最多 3 次。
- 失败状态：`sidecar-spawn-failed`、`sidecar-exited`、`sidecar-timeout`、`sidecar-degraded`、
  `sidecar-ui-not-built`、`workspace-*`。启动失败与崩溃都回到 boot 页并给出重试入口，不显示空工作区。
- 退出：`before-quit` 只拦一次，停 sidecar（SIGTERM 进程组 → 超时 SIGKILL；Windows 用
  `taskkill /T /F`），完成后才真正退出；`window-all-closed` 直接退出，避免窗口关了引擎还在。
- 启动中取消：generation 计数让"启动中被停掉"以 `sidecar-cancelled` 结束，而不是稍后又被翻回 running。
- 测试：`desktop/test/sidecar.test.js`（11 项，使用真实 Node 假 sidecar）覆盖健康门、degraded/no-ui、
  启动前崩溃、端口冲突重试、进程组连带子进程退出、忽略 SIGTERM 时强杀、启动中取消、意外退出 →
  `crashed`、重复启动拒绝、环境变量；`desktop/test/ipc.test.js`（6 项）覆盖来源校验与参数拒绝；
  `desktop/test/boot-plan.test.js`（4 项）钉住"没有已确认的工作区就不启动"；`desktop/test/packaging-contract.test.js`
  （7 项）钉住 maker 集合、extraResource、架构守卫、CI 矩阵与"Electron 不进前端依赖"；
  `desktop/test/sidecar.test.js` 另有 2 项用注入的 `execFileSync` 覆盖 **Windows 停止路径**
  （`taskkill /pid <pid> /T /F`，以及 taskkill 失败时回落到直接分发信号）。桌面 shell 合计 **69 passed**。

## EDP03 Python sidecar 与资源打包

- 方式：**PyInstaller onedir**（`desktop/sidecar/yanxu-sidecar.spec`），产物
  `desktop/resources/sidecar/{yanxu-sidecar,_internal/}`；`_internal` 就是 `STORYIDE_RESOURCE_ROOT`。
- 入口 `desktop/sidecar/main.py`：只跑一个 `backend.main:app`，拒绝非回环 host，缺 `frontend/dist`
  直接失败，`timeout_graceful_shutdown=5`。
- 构建脚本 `desktop/scripts/build-sidecar.py`：拒绝无 `frontend/dist` 或无 `vendor/MANIFEST.json` 的
  树；写 `build-info.json`（machine/python/version/包含与排除清单）。
- 每个架构单独构建：arm64 用 `.venv`（3.12.13 arm64），x64 用 python-build-standalone 3.12.15
  x64（Rosetta）。**不依赖开发机 Python 运行**：packaged smoke 用包内二进制。
- 验证（`desktop/scripts/smoke-sidecar.py`，cwd 在仓库外的临时目录）：`/health` healthy +
  `ui.built`、`/` 返回真实 Vite 产物、`/static/vendor/MANIFEST.json` 200、`/api/config.workspaceRoot`
  等于传入的 vault、`.storyide` 落在该 vault 内且 cwd 与临时根都没有、SIGTERM 限时退出。
- 资源与许可清单：[electron-desktop-resources.md](electron-desktop-resources.md)。

## EDP04 Forge 打包与安装验证

- `desktop/forge.config.js`：asar 只含 `src/`、`ui/`、`package.json`；`resources/sidecar` 作为
  extraResource 原样放到 app 旁；maker = NSIS 向导式安装包（`YanxuStorySetup.exe`）、DMG、ZIP。
  NSIS 配置见 `desktop/forge.config.js#makers`：`oneClick: false`、`allowToChangeInstallationDirectory: true`、
  开始菜单/桌面快捷方式、`uninstallDisplayName`、`deleteAppDataOnUninstall: false`、中英双语安装界面。
- `hooks.packageAfterCopy` 读取 sidecar 二进制的 Mach-O/PE 头，与目标 arch 不符就**拒绝打包**，
  防止把上一架构的 sidecar 塞进安装包。
- 架构守卫实测：在 arm64 机器上执行 `npm --prefix desktop run package -- --platform=win32 --arch=x64`，
  Forge 在 `packageAfterCopy` 阶段被守卫拦下并报
  `sidecar architecture mismatch: …/yanxu-sidecar.exe is unknown, packaging target is x64`
  —— 也就是说，用错架构的 sidecar 打 Windows 包会**在构建期失败**，而不是产出能安装但启动即崩的包。
- 本机产物（macOS，2026-10-25）：

| 文件 | 字节 | SHA-256 |
| --- | --- | --- |
| `desktop/out/make/dmg/arm64/Yanxu Story.dmg` | 153933876 | `f79aa3ab688aafa923bf34eae3d47bfd8f8776e4e03929afd6157c5b98642ca4` |
| `desktop/out/make/dmg/x64/Yanxu Story.dmg` | 156504222 | `419cb64aeffc70969f20e817e8afef454b055757325ce7bae7516552f46ec215` |
| `desktop/out/make/zip/darwin/arm64/Yanxu Story-darwin-arm64-0.6.0-a1.zip` | 156720128 | `051d84459ec407e9c6bb265b5ab2f55cb97e71a14691bc24c27c37fe5088a675` |
| `desktop/out/make/zip/darwin/x64/Yanxu Story-darwin-x64-0.6.0-a1.zip` | 159692593 | `94d0d63d9d2322d93ae361d70eb96749e4b656ecf8b454c65e66489f8a5a306b` |

- Packaged smoke（`desktop/scripts/smoke-packaged-app.js`，用环境变量启用、不弹窗、走真实 Quit 路径）
  在 arm64 与 x64 上各跑一遍完整路径，`problems: []`：
  1. 空工作区首次启动 → `ready`，`loadedUrl` 是 sidecar origin（不是 boot 页），origin 为
     `http://127.0.0.1:<port>`，`/api/config.workspaceRoot` 等于选定 vault；
  2. 用**包内** sidecar 直连同一 vault 调 API：`POST /api/story/projects` 建 `smoke-project`、
     `POST /api/notes/Smoke.md?project_id=smoke-project` 写正文 → 文件落在
     `<vault>/.storyide/projects/smoke-project/notes/Smoke.md`（44 字节）；
  3. 再次启动同一 workspace → `workspaceRoot` 与首次完全一致，第 2 步写的文稿仍在；
     cwd 与临时根下都没有 `.storyide`（数据没有写到工作区之外）。
- 签名状态：**ad-hoc 签名的内测包**，不是可公开发行版本。`forge.config.js#hooks.postPackage`
  在 macOS 上执行 `codesign --force --deep --sign - <App>.app`（只为让 bundle 自身签名自洽：
  未签名产物是 `Sealed Resources=none`，macOS 会报 "code has no resources but signature indicates
  they must be present"，看起来像下载损坏）。实测：

  | 目标 | `codesign -dv` | `spctl --assess --type execute -vv` |
  | --- | --- | --- |
  | arm64 | `Identifier=com.yanxustory.desktop`、`Signature=adhoc`、`TeamIdentifier=not set`、`Sealed Resources version=2 rules=13 files=659` | `rejected`（no usable signature / 无 Developer ID） |
  | x64 | `Signature=adhoc`、`Sealed Resources version=2 rules=13 files=553` | `rejected`（同上） |

  含义：本机（无 quarantine 属性）可直接运行；从网络下载后 macOS 仍会拒绝，需要右键"打开"或在
  系统设置里放行，公开发行前必须补 Developer ID 签名 + 公证。Windows 未签名 → SmartScreen 会拦截，
  但**本轮没有 Windows 产物，未采集 SmartScreen 实际提示**。
- CI：[desktop-installers.yml](../../.github/workflows/desktop-installers.yml) 定义 macos-14(arm64)、
  macos-15-intel(x64)、windows-latest(x64) 三个 job；每个 job 都先跑 `verify-artifacts.py`（maker 静默没产出
  就失败），再写 `artifact-manifest.json`（文件、大小、sha256、signed=false），最后 upload-artifact。
  **本轮未在 CI 上运行**，因此 Windows 产物与其证据尚不存在。`verify-artifacts.py --platform win32`
  在本机实测按预期报 `MISSING no YanxuStorySetup.exe`（退出码 1），说明这条门不会把空目录当成功；
  换成 NSIS 后这条门还要求文件带 `NullsoftInst` 结构标记，重命名的便携 exe 同样被拒。
- Windows 语义差异（已写进 smoke 脚本）：Windows 没有 SIGTERM，`Popen.terminate()` 是
  TerminateProcess，所以那边的检查是"限时退出"，只有 POSIX 才叫 graceful shutdown；
  `desktop/src/sidecar.js` 在 Windows 用 `taskkill /T /F` 结束进程树。

## EDP05 收口

- 设置页「工作区」分组：位置展示、桌面状态、切换/打开入口、窄屏与键盘可达（原生 button +
  `focus-visible` 样式）；浏览器版不给假按钮，直接说明由 `NOTES_DIR`/`config.yaml` 决定。
- 新建项目面板显示工作区绝对路径（`catalog.workspace_root`）。
- boot 页（`desktop/ui/boot.html`）覆盖 first-run / starting / stopping / error 四种状态，错误带
  `code`、正文与可展开 detail；`@media (max-width: 480px)` 适配窄窗口。
- 文档：本文件、[资源与许可清单](electron-desktop-resources.md)、[desktop/README.md](../../desktop/README.md)、
  计划索引与 `README.md` 的桌面段。

## 阻塞与未验证项（不得当成已支持）

1. **Windows x64 安装包未在 Windows 真机验证。** maker 已换成 NSIS（electron-builder 自带 `makensis`，
   macOS 也能产出），本机已用 Forge 真实 maker 路径产出 `YanxuStorySetup.exe` 并校验 NSIS 结构标记；
   但安装向导交互、快捷方式、控制面板卸载、SmartScreen 提示仍须 Windows 真机执行。
2. **macOS x64 虽已构建并通过 smoke，但不在原生 Intel 机器上验证过。** x64 sidecar 用
   python-build-standalone x86_64 + Rosetta 构建；PyInstaller 的 `lipo`/`codesign` 步骤需要
   arm64 shim（本机 CommandLineTools 没有 x86_64 slice）。Intel 真机安装、Gatekeeper 实际提示未验证。
3. **没有真机"安装→建项目→重启→切换→卸载重装"整套证据。** 目前证据是包内二进制 smoke +
   packaged app smoke（不经过 `.dmg` 安装步骤，也不验证卸载后 vault 保留）。可执行清单见
   [真机验收清单](electron-desktop-install-checklist.md)。
4. **未签名/未公证**：SmartScreen 与 Gatekeeper 的实际提示文本未采集。
5. **Linux、自动更新、公开发行签名流程**按计划后置，未实现。
6. 既有前端失败（21 项 Vitest / 38 项浏览器）与 `test_agent_skills.py` 挂起 node 仍存在，
   本轮未修复。

## 复现命令

```bash
# 1. 前端产物（含离线浏览器库）
python scripts/vendor_assets.py
npm --prefix frontend run build

# 2. 桌面 shell 单元测试
npm --prefix desktop test

# 3. sidecar（用目标架构的解释器）
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py

# 4. 安装包（在目标平台/架构的机器上）
npm --prefix desktop ci
npm --prefix desktop run make -- --arch=arm64   # 或 x64
node desktop/scripts/smoke-packaged-app.js

# 5. 校验产物存在并记录哈希（CI 用同样的两条命令）
python desktop/scripts/verify-artifacts.py --platform darwin --arch arm64
python desktop/scripts/write-artifact-manifest.py --arch arm64 --platform-name darwin
```

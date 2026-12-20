# 2026-11-04 三端 Alpha 打包记录

**首次启动修复更新：** 原 `a148e813` 内测包存在真实首次启动阻断：file URL 编码和首次选择路径传值问题。现已修复为 `ed6db43e`，四个原生目标的真实首次 renderer 流程均通过；本机应用已更新。旧产物保留为 `packages-before-first-run-fix-a148e813`，当前 `packages/` 已替换为修复版，7 份产物校验通过。详见[专项记录](reviews/2026-11-04-desktop-first-run.md)。以下初轮数据保留为历史证据。

作者授权：将当前项目打包为 Windows、macOS、Linux 三端早期用户测试包。本轮不发布 GitHub Release，不调用真实 Provider，不迁移作者 vault。

当前构建状态：**已完成三端四目标 Alpha 内测包；7 份产物已下载并逐文件校验。**最新原生构建：[41802535189](https://github.com/SZWzz/yanxu-story/actions/runs/41802535189)，提交 `a148e81352232afd0881516401b2bc95ef7dcf2c`。Windows 首轮冻结成功，但烟测脚本未加 `.exe` 后缀而停止；已添加聚焦失败测试并修复，重新触发原生构建。最终产物及哈希以本文件后续记录和 packages 目录为准。

## 源码与隔离

- 原工作区 main、HEAD 和暂存区保留；通过临时 `GIT_INDEX_FILE` 制作独立构建提交，在 `codex/alpha-build-20261104-bbdb38b0` 分支运行 Actions。
- 初始源码快照 `bbdb38b0e34abb4b8d6e9950197815af1d69199a` 包含当前生产目录及新文件；专用分支后续仅修正构建触发和 Windows 烟测。没有把原工作区全部加入暂存区。
- `build/early-access-20261104/bbdb38b0-source.tar` 为初始源码归档，sha256：`f6bb80fa0f24a71ee4d20f91d281c5b7a8cfeb13cce4307baf5de38e6b7cc1bd`。
- 作者数据目录、用户插件配置、`.env`、原始 fixtures 不进入构建；配置中的凭据为空。前端离线资源随包构建。
- 本机在独立源码目录构建；烟测使用临时 vault 和用户目录。Colima 仅作构建能力探测，已恢复为原来的停止状态。

## 本轮改动与验证

1. Linux 首版采用 Electron Forge portable ZIP；增加 Ubuntu 22.04 x64 原生构建任务、非空产物检查。
2. sidecar 守卫增加 ELF64 x64/arm64 识别、OS 格式校验，拒绝把同 CPU 的 macOS 二进制装入 Linux 包；同时拒绝截短/无有效签名的 PE 头。
3. 三个 CI job 在前端构建前获取锁定的离线浏览器库。此前干净 runner 缺少该步骤。
4. 默认分支没有桌面 workflow，首次 dispatch 返回 404；改为仅专用 `codex/alpha-build-*` 分支 push 触发，无需修改 main。
5. Windows 首轮发现冻结 exe 名称查找缺陷；修复 smoke-sidecar 的平台后缀，保留资源和启动检查。

RED：Node 配置/ELF 测试 9 passed / 5 failed；Linux verifier 首测失败；离线资源步骤及 push 触发合同分别失败；Windows `.exe` 聚焦复现 1 failed / 1 passed。

GREEN（当前已完成）：

- `npm --prefix desktop test`：73 passed（包含搬移资源回归）。
- `.venv/bin/python -m pytest -q tests/test_desktop_artifacts.py`：4 passed（Linux、Windows exe、两种 macOS 原生命名）。
- 快照中的 `tests/test_release_paths.py` + 初版 `test_desktop_artifacts.py`，启用 `-p vaultguard`：21 passed，vaultguard clean。第一次因本机为复用依赖创建的 node_modules **符号链接**被当作未跟踪文件失败；构建完成后移除该链接，再运行通过，未改门禁。
- 快照 frontend typecheck/build、PyInstaller arm64 build、`smoke-sidecar.py --plan-loop`：通过；冻结 Plan 两步 accepted，记录产物。
- 本机 arm64 packaged app 首次启动、临时项目/文稿写入、重启恢复：通过，`problems: []`。
- 本机 arm64 DMG 只读挂载，复制到临时 Applications，卸载镜像后运行；`codesign --verify --deep --strict`、同一套 app 烟测通过。

## 发包边界

这是未完成公开发行签名流程的 Alpha 内测包。macOS 使用 ad-hoc 签名，没有 Developer ID 公证；Windows 未签名。Linux 是 x64 便携 ZIP，构建基线为 Ubuntu 22.04，不承诺所有发行版。

本轮未进行真实模型文学质量评测、作者 Provider canary、真实数据迁移，也不以打包通过关闭此前完整 Python 回归或性能验收的独立问题。早期用户应先用新项目或已有稿件副本测试。

## 原生构建发现的真实缺陷

- Intel macOS 的 Python `platform.machine()` 返回 `x86_64`，不等于 Forge 的 `x64`。直接执行 workflow 中的验证 heredoc，初测 x64 失败、arm64 通过；改为明确映射后两种架构通过。
- 首轮下载回来的 CI macOS DMG 复制安装后，`codesign --verify` 报 No such file。进一步检查发现 Python.framework 四个符号链接指向 `<HOME>/.../desktop/resources/sidecar`。它们在 runner 原位有效，移动到用户机器后断裂。不能将原位 sidecar smoke 当成搬移成功。
- 新增 `relocate-resources.js` 在 postPackage、签名前，将源 sidecar 内的绝对链接改为包内相对链接；对外部/断裂链接拒绝打包，并在 macOS 签名后运行严格校验。Node 测试证明构建目录不存在时链接仍解析到包内 Python；逃逸和断裂分支拒绝。
- 先前下载的 CI 产物位于 `build/early-access-20261104/first-run-artifacts-not-for-distribution/`，不作为交付。最终包只进入同级 `packages/`。

## 最终构建

- [Actions 41802535189](https://github.com/SZWzz/yanxu-story/actions/runs/41802535189)：macOS arm64、macOS x64、Windows x64、Linux x64 四个 job 全部 success。
- 最终源提交：`a148e81352232afd0881516401b2bc95ef7dcf2c`。最终源码归档 `build/early-access-20261104/a148e813-source.tar`，sha256 `8a4a10af214d5fa455872ee364bd4cc334d1cc60ed59befc78c96261f50fdc0f`。
- 下载后的最终 arm64 DMG：哈希匹配，从镜像复制到临时 Applications，移除镜像后所有符号链接可读、严格签名校验通过；启动→临时项目/文稿→退出→重启恢复通过，`problems: []`。
- 当前 Linux 和 arm64 ZIP 的 396 份 frontend 源摘要与作者工作树一致；包内无作者数据/插件用户配置/非空 API key，二进制 OS/架构匹配。Windows、Intel Mac 也已完成同一检查；Windows 源码检出为 CRLF，396 份源摘要显式按该平台换行核对，发行文件本身始终逐字节 SHA-256 校验。

## 交付结果与边界

- 产物目录：`build/early-access-20261104/packages/`，包含 macOS arm64/x64 DMG + ZIP、Windows x64 Setup.exe + ZIP、Linux x64 portable ZIP，共 7 份。附 `README.md`、`SHA256SUMS`、`SOURCE.json` 和各平台原始 manifest。
- [下载校验结果](evidence/desktop-alpha-2026-11-04/download-validation.json)：7/7 哈希与字节数匹配；4 个 ZIP 各核对 396 份前端源摘要，OS/CPU 正确、凭据为空、作者 vault 不在包内；Unix 可执行位保留，链接均为相对链接。
- 最终 Intel Mac DMG 同样复制安装到临时 Applications、卸载镜像后签名与链接校验通过，并在本机 Apple Silicon 的 Rosetta 下完成启动/写入/重启恢复，`problems: []`。这不替代 Intel 真机体验。
- Windows/Linux 原生 runner 的冻结后端健康、完整前端及离线资源、配置、临时工作区和退出烟测通过；本轮未在真实 Windows/Linux 桌面完成交互安装、卸载或系统拦截提示采集。
- 四个目标使用同一最终源码提交，已独立保留源码归档。作者 main/HEAD 未动，暂存区字节哈希与开工前一致，作者服务仍 healthy。
- 未发布 GitHub Release。专用构建分支与 CI 产物在私有仓库内；普通测试用户可接收本地产物，不依赖仓库访问权。

[完整构建状态](evidence/desktop-alpha-2026-11-04/ci-run.json)、[本轮源码差异](evidence/desktop-alpha-2026-11-04/task.patch)、[源码哈希](evidence/desktop-alpha-2026-11-04/source-changes.json)、[只读下载验收脚本](evidence/desktop-alpha-2026-11-04/verify_downloads.py)。

最终独立解开 `a148e813-source.tar`（无 node_modules 链接），以临时索引绑定同一提交，再运行 `.venv/bin/python -m pytest -q -p vaultguard tests/test_release_paths.py tests/test_desktop_artifacts.py`：**24 passed，vaultguard clean**。没有只在原脏树上绕过 149 个缺文件的发行门禁。见[最终发行检查](evidence/desktop-alpha-2026-11-04/final-release-gates.txt)。文档本地链接 5 项有效；无符号锚点（不是“0项测试通过”）；`git diff --check` 通过。

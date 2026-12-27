# 桌面端

桌面端是 Electron 壳，运行同一工作区与同一 `backend.main:app`，增加工作区选择、Python sidecar 生命周期与安装器。`0.6.3` 正式版安装包发布在 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3)，当前为**未签名 / ad-hoc 签名构建**；源码运行与 Docker 部署同样是可复现的入口。

## 适合什么时候打开

- 想用桌面窗口写作，而不是浏览器。
- 首次启动需要选择工作区根目录。
- 需要切换工作区，或确认旧工作区数据是否保留。
- 需要了解安装包、签名与未验证项。
- 桌面启动失败，需要查看启动页提示与重试入口。

## 入口在哪里

- 桌面应用启动页：选择工作区位置、使用这个文件夹、选择其他文件夹、切换工作区。
- 工作区就绪后进入与浏览器版相同的工作区：首页、文稿、故事资料、图谱、蓝图、交付、设置。
- **设置 → 工作区**：查看工作区位置、备份年龄、服务状态。
- 安装包：macOS `.dmg` / `.zip`；Windows NSIS `Yanxu-Story-<version>-win32-<arch>-Setup.exe`；Linux x64 ZIP（按实际构建记录）。

## 首次启动

1. 启动桌面应用。
2. 选择工作区根目录（默认 `~/Documents/Yanxu Story`）。
3. 确认前不会创建目录、不会启动后端。
4. 选择已有 `.storyide` 的文件夹会按原样打开。
5. 确认后启动 Python sidecar，等待健康检查通过，再显示工作区。
6. 取消选择会停留在启动页，不会回退到 `./data`。

## 工作区切换

- 换位置只切换工作区，不搬迁、不复制、不删除旧数据。
- 切换前会提示当前工作区与新位置；确认后打开新工作区。
- 旧工作区的项目与 `.storyide` 状态保留在原位置。
- 需要迁移数据时，按 [备份、升级与恢复](backup-upgrade.md) 显式备份 / 恢复，不要手动搬目录。

## 数据与安装目录

- 项目数据、Markdown 文稿、`.storyide` 留在作者选择的工作区。
- Provider 密钥、身份 token 保存在用户配置目录，不进入安装目录或项目数据库。
- 安装目录只放应用与运行时（`sidecar/` 与内置 `llama/` 推理引擎）；`desktop/resources/` 与 `desktop/out/` 是构建产物，不提交。
- 卸载不会删除工作区；需要清理数据时请显式备份后再处理。

## 安装包与签名

- 当前产物是**未签名 / ad-hoc 签名构建**：macOS Gatekeeper 与 Windows SmartScreen 会提示。
- 正式代码签名与公证尚未接入：Windows 代码签名与 macOS Developer ID 签名 + 公证仍需后续补齐。
- 请从 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases) 下载并核对发布说明中的 SHA-256；不要从非官方来源获取安装包。
- Linux 桌面安装器当前只提供便携 ZIP；已内置零证书双通道更新检查与 SHA-256 下载校验引导。

## 更新检查与下载校验（零证书模式）

- 在 **设置 → 关于** 中可选择更新通道：**自动跟随当前版本**（推荐）、**正式版**或**内测预览版**。
- 桌面端启动就绪后默认静默检查一次（可在「关于」里关闭），仅访问 GitHub Releases 公开接口，不发送作品数据或凭据。
- 点击「下载并校验」后，安装包仅从 GitHub Release 白名单 HTTPS 域名下载至 `userData/updates/`，并强制核对 `artifact-manifest-<platform>-<arch>.json`（或 Release `digest`）中的 SHA-256；校验通过后会自动清理旧版本安装包与 `.part` 残留。
- 分平台升级方式：
  - **Windows**：先安全停止本地引擎与 `llama-server`，再启动已校验的 NSIS 安装程序并退出（不删除作品数据）。
  - **macOS**：打开已校验的 `.dmg`，请退出程序后拖入「应用程序」覆盖（不清除系统安全标记、不静默替换 `.app`）。
  - **Linux**：打开已校验的便携 `.zip` 所在目录，解压替换即可。

## 构建与验证

```bash
npm --prefix desktop install
npm --prefix desktop test          # shell 单测 + sidecar 生命周期
npm --prefix desktop start         # 开发模式（使用 .venv/bin/python）

python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/prepare-llama-server.py --clean
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py --require-llama
npm --prefix desktop run make      # macOS .dmg/.zip；Windows NSIS Yanxu-Story-<version>-win32-<arch>-Setup.exe
```

状态、产物哈希与未验证项见 [桌面进度](../implementation/electron-desktop-progress.md)；三端打包记录见 [三端打包记录](../implementation/desktop-alpha-2026-11-04.md)。

## 边界与注意事项

- 桌面版与浏览器版共用同一份 API 契约、`project_id` 隔离与作者确认边界。
- 桌面壳不复制第二套前端或后端；窗口加载本机 FastAPI 提供的构建产物。
- 首次启动必须先确认工作区；取消不会回退到 `./data`。
- 当前安装包未签名 / ad-hoc 签名；macOS / Windows 会提示未验证开发者。
- 当前仓库版本为开发中版本（`0.6.4a2`，最新公开正式版为 `0.6.3`）；接口、数据形状与界面仍可能变化，升级前请备份 vault。

## 常见问题

### 为什么 macOS / Windows 提示未验证开发者

当前安装包是未签名 / ad-hoc 签名构建，正式代码签名与公证尚未接入。请从 GitHub Releases 下载并核对 SHA-256；不要关闭系统安全策略来绕过。

### 桌面版数据在哪里

项目数据在作者选择的工作区 `.storyide` 下；Provider 密钥与身份 token 在用户配置目录。安装目录不保存项目内容。

### 切换工作区会搬走旧项目吗

不会。换位置只切换工作区；旧工作区数据保留在原位置。需要迁移时使用备份 / 恢复。

### 桌面版能直接下载吗

`0.6.3` 桌面安装包见 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3)，当前为未签名 / ad-hoc 签名构建；源码运行与 Docker 部署同样是可复现的入口。

## 相关文档

- [安装与启动](installation.md)
- [工作区与项目](workspace.md)
- [备份、升级与恢复](backup-upgrade.md)
- [桌面进度](../implementation/electron-desktop-progress.md)
- [Electron 桌面 ADR](../architecture/adr-0.6.0-electron-desktop-shell.md)

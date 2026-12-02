# 桌面内测包真机验收清单（待执行）

**2026-11-04 更新：** 三端包已产出；macOS arm64/x64 的最终 DMG 已复制到临时 Applications 并卸载镜像后通过启动/写入/重启检查（x64 使用 Rosetta）。Windows/Linux 桌面交互安装、原生 Intel 真机、Gatekeeper/SmartScreen 实际提示仍待执行。详见 [三端打包记录](desktop-alpha-2026-11-04.md)。以下表格保留首轮历史状态。

本清单是计划 EDP04 里"真机安装、建项目、重启重开、切换工作区、卸载/重装后 vault 仍保留"的
可执行版本。**目前一行都还没有真机结果**：本机只有一台 Apple Silicon Mac，没有 Windows 环境，
也没有可用的 Intel Mac，因此 Windows x64 与 macOS x64 的安装步骤未执行；macOS arm64 也只做了
`out/` 目录里的 packaged smoke（不经过 `.dmg` 安装），不等于安装验证。

每一项都要填：安装包文件名、SHA-256、系统版本、架构、实际结果。不要让别的架构的结果代替。
Sha256 见 [进度记录](electron-desktop-progress.md#edp04-forge-打包与安装验证)（重新构建后以
`desktop/out/make/artifact-manifest.json` 为准）。

## 记录表

| 平台/架构 | 安装包 | SHA-256 | 系统版本 | 结果 |
| --- | --- | --- | --- | --- |
| Windows x64 | `YanxuStorySetup.exe`（待 CI 产出） | — | — | **未执行**：本机无 Windows |
| macOS arm64 | `Yanxu Story.dmg` | 见进度记录 | 待填 | **未执行** |
| macOS x64 | `Yanxu Story.dmg` | 见进度记录 | 待填 | **未执行** |

## 步骤（每个平台各跑一遍）

1. **安装**
   - Windows：双击 `YanxuStorySetup.exe`（NSIS 向导式安装包）。应看到安装向导：选择"仅为我安装 / 为所有用户安装"、
     选择安装目录、创建开始菜单与桌面快捷方式。记录 SmartScreen 的实际提示文案与绕过方式
     （预期："Windows 已保护你的电脑 / 未知发布者"）。
   - macOS：打开 `.dmg`，把 `Yanxu Story.app` 拖进「应用程序」。首次打开若被拦截，记录
     Gatekeeper 的实际提示与放行方式（预期：右键 →「打开」，或系统设置 →「仍要打开」）。
   - 记录：安装包文件名、SHA-256、系统版本（`winver` / `sw_vers`）、架构。

2. **首次启动与位置选择**
   - 启动后先看到「先确认工作区位置」，预选 `~/Documents/Yanxu Story`。
   - 点「选择其他文件夹…」→ 选一个空目录 → 确认。再启动一次，应停在同一个目录。
   - 取消选择：应停在 boot 页，**没有**本地引擎在跑（任务管理器/活动监视器里没有
     `yanxu-sidecar`），也没有在未知位置创建 `.storyide`。

3. **建项目与写正文**
   - 新建项目（ID `smoke-<日期>`），写一段正文并保存。
   - 确认文件出现在 `<工作区>/.storyide/projects/<项目 ID>/notes/`，默认项目在 `<工作区>/` 根下。
   - 确认应用安装目录（`Program Files\Yanxu Story` 或 `/Applications/Yanxu Story.app`）里
     **没有**新写入的数据。

4. **重启重开**
   - 完全退出（不是关窗口）后重新启动；应直接打开同一工作区、同一项目，正文还在。

5. **切换工作区**
   - 设置 → 工作区 →「更改位置…」→ 选另一个目录 → 确认框里应写明"旧数据不会移动、复制或删除"。
   - 切换后用文件管理器确认旧目录里的项目与 `.storyide` 仍在原处；切回去能看到原项目。

6. **卸载与重装**
   - Windows：设置 → 应用 → 卸载（NSIS 安装包会注册控制面板卸载项）。macOS：把 app 拖进废纸篓。
   - 确认 `<工作区>` 与其中的 `.storyide` 没有被删除。
   - 重新安装并启动：应回到同一工作区、原项目可打开。

7. **异常状态（可选但建议）**
   - 运行中从任务管理器/活动监视器杀掉 `yanxu-sidecar` → 界面应显示"本地引擎已退出"，
     而不是空工作区；「重启本地引擎」应能恢复。

## 已知会看到的现象（不是缺陷）

- Windows：SmartScreen 拦截未签名安装包；安装包文件名固定为 `YanxuStorySetup.exe`（NSIS 向导式，不是便携 exe）。
  `desktop/out/Yanxu Story-win32-x64/Yanxu Story.exe` 是未打包的中间产物，不要拿它当安装包。
- macOS：`spctl --assess` 报 `rejected`（无 Developer ID、未公证），ad-hoc 签名只保证 bundle
  自身自洽；从网络下载后需要手动放行。
- 本地推理：内测包**不含** `llama-server`，设置里会显示"当前安装未包含 llama-server"。
  需要本地推理时显式设置 `STORYIDE_LLAMA_SERVER` 指向外部二进制。

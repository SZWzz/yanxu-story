# 插件系统交接：已完成、待验收与恢复步骤

日期：2026-12-14
状态：**macOS 已验收；Linux（root 容器）已验收；Windows 阻塞，暂不继续。**
关联：[ADR：插件分发重做](../architecture/adr-plugin-packages-and-sandbox.md) ·
[插件使用文档](../PLUGINS.md)

## 为什么停在这里

Windows AppContainer 需要 `CreateAppContainerProfile` + `STARTUPINFOEX` /
`SECURITY_CAPABILITIES` 的原生启动路径，并且必须在 Windows 上验收。当前环境：

- 没有 Windows 主机或虚拟机（UTM / Parallels / VMware / VirtualBox 均未安装）；
- 没有 Windows 交叉编译工具链（只有 Apple clang；rustup 只有 `aarch64-apple-darwin`）；
- GitHub CLI 未登录，无法触发 Windows CI runner；
- Linux 非 root 的 bwrap 被嵌套容器的 userns / loopback 限制挡住，需要真实 Linux 桌面。

按“隔离建立不起来就拒绝运行”的原则，Windows 上插件当前**明确拒绝启动**，不会退回
无隔离进程。

## 已完成（代码 + 测试）

| 部分 | 位置 | 验证 |
|---|---|---|
| 包格式 / 签名 / 归档安全 | `backend/plugin_packages.py` | `tests/test_plugin_packages.py`（11） |
| TOFU 信任库 | `backend/plugin_trust.py` | 同上 + `test_plugin_install_api.py` |
| 签名工具 | `scripts/sign_plugin.py` | `keygen → pack → inspect` 往返 |
| 包管理器 / 权限分发 / HTTP 代理 | `backend/plugins.py` | `tests/test_plugin_system.py`（10） |
| 安装 / 卸载 API | `backend/http/routers/discovery.py` | `tests/test_plugin_install_api.py`（3） |
| 子进程 + JSON-RPC | `backend/plugin_sandbox/runtime.py`、`worker.py` | `tests/test_plugin_runtime.py`（6 + 1 平台 skip） |
| 隔离命令 | `backend/plugin_sandbox/confinement.py` | `tests/test_plugin_confinement.py`（3） |
| 每插件 venv / 离线 wheels | `backend/plugin_environment.py` | `tests/test_plugin_environment.py`（2） |
| 网络权限 | macOS profile | `tests/test_plugin_network_permission.py`（1） |
| 编辑器正文 Hook 接线 | `backend/http/routers/documents.py` | `tests/test_plugin_document_hooks.py`（2） |
| 设置 → 插件 UI | `frontend/src/features/settings/PluginsSettingsPanel.tsx` | 10 条单测 + `browser-tests/plugins.spec.ts` |
| 示例包 | `plugins/contrib/note_stats-1.0.0.yxplugin`、`plugins/contrib/search_open_tasks-1.0.0.yxplugin` | 指纹 `sha256:f27065abe3e6d777d6f3e241609698540b94d496155b8b6f0d763037b6f4c89b` |

其他验证：

```bash
.venv/bin/python -m pytest -q tests/test_plugin_packages.py tests/test_plugin_runtime.py \
  tests/test_plugin_system.py tests/test_plugin_install_api.py tests/test_plugin_document_hooks.py \
  tests/test_plugin_environment.py tests/test_plugin_network_permission.py \
  tests/test_plugin_confinement.py tests/test_release_paths.py
# 58 passed, 1 skipped

scripts/verify_plugin_sandbox_linux.sh     # Linux 容器：/etc/passwd 被拒，PASS
cd frontend && npm test                    # 207 files / 2145 tests
npx playwright test browser-tests/plugins.spec.ts   # 1 passed（安装→路由→卸载）
```

## 本机已安装（2026-12-14）

这两个旧插件已用本机发布者密钥重新签名并安装：

- `note_stats` 1.0.0
- `search_open_tasks` 1.0.0（`@task` / `@tasks`）

发布者指纹：`sha256:f27065abe3e6d777d6f3e241609698540b94d496155b8b6f0d763037b6f4c89b`
私钥位置：`~/Library/Application Support/yanxu-story/plugin-keys/local-publisher.json`（0600，不提交）
安装位置：`plugins/packages/`、`plugins/data/`（已加入 `.gitignore`，属于本机运行状态）

## 待办一：Windows AppContainer（阻塞）

**目标**：Windows 上插件只获得包目录与私有 storage 的访问，网络按 `network` 权限放行；
建立不了隔离就拒绝运行。

**建议实现**：

1. 新增 `backend/plugin_sandbox/windows_appcontainer.py`：
   - `CreateAppContainerProfile` / `DeriveAppContainerSidFromAppContainerName`；
   - capability SID：无 `network` 时不授予 `internetClient`；
   - `SECURITY_CAPABILITIES` + `PROC_THREAD_ATTRIBUTE_SECURITY_CAPABILITIES`；
   - 用 `CreateProcessW`（`EXTENDED_STARTUPINFO_PRESENT`）代替 `subprocess.Popen`，管道继承
     stdin/stdout/stderr；进程放入 Job Object，父进程退出时终止；
   - 用 AppContainer SID 给包目录与 storage 授读写，其他路径默认不可见。
2. `confinement.build_launch` 在 `sys.platform == "win32"` 时调用它；失败仍抛
   `SandboxUnavailable`，**不回落**。
3. 测试（Windows runner）：
   - 插件读 `%USERPROFILE%\Desktop` 被拒；
   - 无 `network` 时连接 127.0.0.1 被拒，有 `network` 时通过；
   - 包目录/私有 storage 可读写；
   - `CreateAppContainerProfile` 失败时安装/启动给出明确错误。

**当前行为**：`windows_appcontainer_unavailable`，插件列表显示“启用失败”，不会运行。

## 待办二：Linux 非 root 验收

在真实 Linux 桌面（已安装 `bubblewrap`，并配置 `uidmap` 的 `newuidmap/newgidmap`）运行：

```bash
scripts/verify_plugin_sandbox_linux.sh
# 预期：{'handled': True, 'result': 'BLOCKED: FileNotFoundError'} / PASS
```

如果失败，检查 `bwrap --unshare-user` 的 uid map 与 loopback 设置；代码在
`_bwrap`（`backend/plugin_sandbox/confinement.py`）。

## 恢复步骤

1. 准备 Windows 环境（本机 VM / 远程 / 已登录 CI）。
2. 按上面的建议实现 `windows_appcontainer.py`，接进 `build_launch`。
3. 在 Windows 上跑新增的隔离测试；同时在一台真实 Linux 桌面跑一次脚本。
4. 两个平台都通过后，把本文件状态改为“完成”，更新 ADR 进度与 `docs/PLUGINS.md` 的平台表。
5. 全量：`python -m pytest -q`、`npm --prefix frontend test`、
   `npm --prefix frontend run build`、`npx playwright test browser-tests/plugins.spec.ts`。

## 临时口径（在 Windows 验收前）

- macOS：插件可用，系统沙箱已验收。
- Linux：插件可用；root 容器已验收，非 root 桌面待验收。
- Windows：**不支持插件**，明确拒绝启动；不声称“三平台沙箱已完成”。

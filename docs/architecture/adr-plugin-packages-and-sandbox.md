# ADR：插件分发重做（签名包 + 子进程沙箱）

插件扩展平台随 0.6.3a2 完成。2027-01-01 已在 Windows x64 源码环境及打包桌面服务中验证 AppContainer。
收尾与恢复步骤见 [插件系统交接](../implementation/plugin-system-handoff-2026-12-14.md)。
决策人：作者
取代：`docs/PLUGINS.md` 里“裸 `.py` 进程内加载”的旧模型

## 背景

旧插件是 `plugins/*.py`，启动时直接在本进程 `import`。它简单，但无法回答三个问题：

1. 这个文件是谁发布的、有没有被改过？
2. 它能碰什么（文件、网络、其他项目）？
3. 它写崩了，为什么能把编辑器一起带走？

作者决定重做：**只安装签名包；插件跑在子进程里；按清单授权；三平台系统级隔离；安装/卸载
与热加载都在设置里完成。** 旧 `.py` 不再加载。

## 信任与签名

- 发布者用 Ed25519 自签名；没有中心服务。
- 首次安装显示发布者名与公钥指纹（`sha256:<hex>`），作者点“信任并安装”后写入本机
  trust store（`~/Library/Application Support/yanxu-story/plugin-trust.json`、
  `%APPDATA%\yanxu-story\plugin-trust.json`、`$XDG_CONFIG_HOME/yanxu-story/plugin-trust.json`）。
- 升级要求发布者指纹保持一致。作者每次都能复核实际权限，确认绑定本次下载的安装包摘要。
- trust store 不在项目 vault 里，不进备份/导出。

## 包格式（`.yxplugin`，zip）

```
manifest.json
signature.json
plugin/…       代码包（entry 指向这里）
wheels/…       可选，离线依赖 wheel
README.md / LICENSE
```

`manifest.json`（schema 1）：

```json
{
  "schema": 1,
  "id": "note_stats",
  "name": "Note Statistics",
  "version": "1.0.0",
  "entry": "plugin.main:Plugin",
  "publisher": "Publisher name",
  "description": "…",
  "permissions": ["notes:read", "notes:write", "storage", "log"],
  "python": ">=3.11"
}
```

权限只有五项：`notes:read`、`notes:write`（必须同时有 read）、`network`、`storage`、`log`。
未知权限直接拒绝安装。

签名覆盖：

```json
{"schema": 1, "manifest": <manifest 原文的规范 JSON>, "files": {"plugin/main.py": "<sha256>"}}
```

排除 `manifest.json` 与 `signature.json`（清单本身已覆盖语义，重排格式不该让包失效）。
`signature.json` 带 `algorithm/key_id/public_key/signature/signed_at`。

归档安全：拒绝绝对路径、`..`、反斜杠、符号链接、加密条目、重复条目、顶层白名单之外的
文件；限制 20 MB 包 / 80 MB 解压 / 2000 条目。

## 运行时

- 每个插件一个子进程，stdio 上跑换行 JSON-RPC：`initialize` / `hook` / `route` / `shutdown`。
- 宿主只把清单允许的东西递进去：
  - `notes:read` → hook 参数里才有正文；
  - `notes:write` → 返回值才会被写回；
  - `storage` → 一个插件私有目录；
  - `network` → 由系统隔离层放行，而不是靠插件自觉。
- 超时（hook 5s / route 10s）、崩溃后重启、连续失败熔断并显示在设置里。
- HTTP 路由不再逐个 `include_router`，改为宿主代理 `/api/plugins/{id}/{path}`，转发到
  子进程。这样安装/卸载/升级不需要重启动整个应用。

## 依赖隔离

- 附带依赖的插件在独立目录准备所需的离线 wheel。源码部署使用插件专属 venv，桌面打包版提取纯 Python wheel。无依赖时跳过该步骤。
- 工作进程使用应用自带的 Python 与标准库，并加载该插件的 `site-packages`。安装路径仅切换当前插件的包与依赖，保留其他插件的进程和工作状态。

## 系统级隔离矩阵

| 平台 | 机制 | 状态 |
|---|---|---|
| macOS | `sandbox-exec` 配置：默认拒绝，只允许读运行时/包/自身 venv、写私有 storage 与临时目录，`network` 权限决定是否放行 | 本机可验证 |
| Linux | `bwrap`：只读绑定系统目录/包/venv，私有 storage 可写，`--unshare-net` 除非有 `network` | 需机器上有 bwrap |
| Windows | AppContainer、受保护的临时副本、单进程作业。启动前核对容器令牌与权限 | 本机实测源码和打包版，无法建立隔离时拒绝执行 Python |

隔离建立失败时报告 `sandbox_unavailable` 和原因。纯内容包无需启动工作进程。

Windows 使用标准库调用 Win32。宿主先为独立工作目录设置访问控制表，再创建挂起的进程。仅继承三条标准输入输出管道。进程从创建时就受作业约束，宿主检查令牌、容器标识、联网能力后才允许执行。原始解释器、安装目录和原稿的权限保持不变。启动机制参考 [Microsoft 的 AppContainer 说明](https://learn.microsoft.com/en-us/windows/win32/secauthz/implementing-an-appcontainer)。

## 安装 / 卸载 / 热加载

1. 设置 → 插件 → 安装：选择 `.yxplugin`。
2. 服务端 `inspect`：验签、解析清单、返回发布者/指纹/权限/是否已信任。
3. 作者确认指纹与权限 → `install`：再次验签、写包、信任 key、启动子进程。
4. 停用保留配置和存储。确认卸载后停止进程、移除包并清理插件私有数据。
5. 升级：同 key 新版本，替换包并重启该插件进程；不同 key 拒绝。
6. 旧 `plugins/*.py`：忽略并在日志/设置里提示迁移。

## 进度（更新至 2027-01-01）

- [x] 包格式、manifest 校验、Ed25519 自签名、TOFU trust store、`scripts/sign_plugin.py`
      —— `tests/test_plugin_packages.py` 11 passed（含 CLI keygen/pack/inspect 往返）。
- [x] 子进程 worker + JSON-RPC（initialize/hook/route/shutdown）、权限过滤、超时/崩溃隔离、
      stdout 协议防污染 —— `tests/test_plugin_runtime.py` 5 passed。
- [x] macOS `sandbox-exec` 实测：插件读 `~/.yanxu-plugin-runtime-probe` 被拒，
      hook/route 在沙箱内正常。
- [ ] Linux bwrap 适配已写，需在装了 bwrap 的机器上实测。
- [x] Windows 原生启动、令牌核对、权限边界、进程回收及冲突保护。
- [x] PluginManager 接包、安装/卸载 API、设置 UI（安装前 inspect/信任/权限）、每插件 venv。
- [x] 旧 `.py` 加载路径移除；`plugins/note_stats.py` 移到 `contrib/note_stats_legacy.py` 作为参考。
- [x] 管理器改为读包、启停子进程、stop/start all、安装/卸载/升级热加载；HTTP 由宿主代理。
- [x] 每插件 venv + 离线 wheels；旧 `.py` 忽略；`note_stats.py` 移到 contrib 作参考。
- [x] Linux bwrap：`scripts/verify_plugin_sandbox_linux.sh` 在 Linux 容器里实测通过（插件读
      `/etc/passwd` 被拒）。非 root 的 bwrap 需要真实 Linux 主机（嵌套容器的 loopback 设置
      受限制），`--unshare-user` 分支已写。
- [x] 依赖隔离：`wheels/` 离线装进插件 venv，插件在沙箱内 `import` 成功
      （`tests/test_plugin_environment.py`）。
- [x] 网络权限：无 `network` 时出站被拒（`PermissionError`），有 `network` 时连通
      （`tests/test_plugin_network_permission.py`，macOS 实测）。
- [x] Windows AppContainer 在源码及桌面打包服务下运行仓库签名插件。真实隔离和权限测试见 `tests/test_plugin_windows_appcontainer.py`。
- [x] `note_stats` / `search_open_tasks` 的 `.yxplugin` 参考包。
- [x] manifest schema 2 + `contributes.tools`，Agent 只读工具桥（示例 `note_stats.count_words`）。
- [x] 声明式页面（`markdown/list/dashboard`）与 JSON Schema 设置（自带插件不注册页面）。
- [x] 结构化故事只读 API + proposal-only 写入（host-call RPC）。
- [x] sandbox iframe 自定义页面 + postMessage bridge（`get_theme`/`get_context`，opaque origin + CSP；自带插件不使用）。
- [x] 插件扩展平台四项完成；版本 0.6.3a2。

## 分期与验收

1. **包与签名**（本轮）：`plugin_packages.py`、`plugin_trust.py`、`scripts/sign_plugin.py`、
   测试。
2. **运行时**：worker + RPC + 权限过滤 + 超时/崩溃隔离；hook 改走 RPC。
3. **隔离**：macOS profile 实测；Linux bwrap 实测（有 bwrap 的机器）；Windows 原生 helper
   单独验收。
4. **安装 UI + 热加载**：inspect/install/uninstall API 与设置面板。
5. **迁移**：`note_stats` 打成签名包；删除裸 `.py` 加载路径；更新 `docs/PLUGINS.md`。

# 安装与启动

这篇文档帮助你把砚叙故事台跑起来，并确认模型、存储和检索能力是否可用。普通写作优先使用桌面版；`0.6.3` 桌面安装包发布在 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3)，当前为未签名 / ad-hoc 签名构建；源码运行与 Docker 部署同样是可复现的入口。

## 环境要求

| 项目 | 要求 |
| --- | --- |
| Python | 3.10+；开发环境使用 3.12 |
| Node.js | 22+；前端与桌面构建需要 |
| 数据库 | 本地 SQLite，无需单独安装 |
| 模型 | 可选；不配置模型也可以编辑、整理资料和交付，Agent 生成需要可用模型 |
| 磁盘 | 预留空间给 vault、备份、模型权重与构建产物 |

## 源码运行

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>（与 `config.yaml` 的 `server.port` 一致）。默认配置本地优先、免登录：`identity.url` 与 `marketplace.url` 为空，`authentication.enabled` 为 `false`，新 checkout 直接进入本地写作。

也可以运行 `run.py` 启动应用并准备离线 vendor 资源；分享页与打印预览的离线库可用 `python scripts/vendor_assets.py` 生成。

## Docker Compose

```bash
docker compose up --build
```

Docker Compose 把宿主机 `${STORYIDE_PORT:-8765}` 发布到容器内 `8000`，vault 挂载到 `/data`；直接 `python -m backend.cli`/`uvicorn` 启动则遵循 `config.yaml` 的 `server.port`（默认 `8000`），不要把 Compose 的发布端口当成默认端口。对外暴露前请显式配置认证、CORS 与反向代理；默认绑定回环地址。

## 本地生成模型（OpenAI 兼容）

在 **设置 → 模型与连接** 选择 **本地模型（OpenAI 兼容）**（`local-openai`），把 Agent 指向本机生成服务。预设默认：

- 地址：`http://127.0.0.1:11434/v1`（Ollama 的 OpenAI 兼容端点；LM Studio、`llama.cpp` 等可改地址）
- 模型：`qwen2.5:14b`
- API Key：不需要

先启动本机服务，再在设置里测试连接；服务未启动时连接测试会给出明确失败。该预设与内置检索模型（embedding / reranker）分开，后者使用自己的本地运行时。

## 可选检索加速

基础安装即可检索：索引使用普通 SQLite 表与内置 Python 回退。要让检索使用可选的 `sqlite-vec` 距离函数，在同一解释器安装 extra：

```bash
.venv/bin/python -m pip install -e '.[dev,retrieval-native]'
```

没有该 extra，或设置 `STORYIDE_RAG_BACKEND=python` 时，同一批普通表由 Python 回退打分；设置页会显示基础模式与原因，不会声称已启用原生加速。`sqlite-vec` 固定为 `0.1.9`。

## 桌面安装包与构建

桌面壳运行同一工作区与同一 `backend.main:app`，增加工作区选择、Python sidecar 生命周期与安装器。Electron 依赖在 `desktop/`，不进入 `frontend/package.json`。

```bash
npm --prefix desktop install
npm --prefix desktop test          # shell 单测 + sidecar 生命周期
npm --prefix desktop start         # 开发模式（使用 .venv/bin/python）

python scripts/vendor_assets.py && npm --prefix frontend run build
python -m pip install -r desktop/requirements-sidecar.txt
python desktop/scripts/build-sidecar.py --clean
python desktop/scripts/smoke-sidecar.py
npm --prefix desktop run make      # macOS .dmg/.zip；Windows NSIS Yanxu-Story-<version>-win32-<arch>-Setup.exe
```

当前产物是**未签名 / ad-hoc 签名构建**：macOS Gatekeeper 与 Windows SmartScreen 会提示；正式代码签名与公证尚未接入。安装包见 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3)，下载后请核对发布说明中的 SHA-256。状态、产物哈希与未验证项见 [桌面进度](../implementation/electron-desktop-progress.md)。

## 第一次启动后先做什么

1. 打开 **设置 → 模型与连接**，配置一个可用模型并测试连接；没有模型也可以先编辑和整理资料。
2. 创建一个测试项目，确认项目切换、文稿保存和资料读取正常。
3. 打开 **设置 → 知识检索**，确认检索开关、索引状态与试跑结果；需要本地高级模型时再下载权重。
4. 打开 **设置 → 插件**，确认插件市场未配置时的提示；需要插件时手动安装 `.yxplugin`。
5. 在 **设置 → 工作区** 查看备份年龄与是否需要备份。

## 数据保存在哪里

- 项目数据位于 `<vault>/.storyide/`：`story.sqlite3`、`agent.sqlite3`、`knowledge.sqlite3`、`auth.sqlite3`、`deliveries/`、`backups/`。
- Markdown 文稿保留在 vault 中，可直接阅读与备份。
- Provider 密钥保存在用户配置目录，不写入项目数据库、项目备份、Story Commit 或导出。
- 桌面版首次启动会先确认一个全局工作区根目录（默认 `~/Documents/Yanxu Story`）；确认前不创建目录、不启动后端。

## 常见问题

### 没有模型能用吗

可以。文稿编辑、资料整理、蓝图、交付、备份与恢复都不依赖模型；Agent 生成、审阅与检索增强需要可用模型。

### 为什么连接测试失败

先确认本机服务或 Provider 是否可达、Base URL 与模型名是否正确、API Key 是否有效。本地模型预设不需要 API Key，但需要先启动 Ollama / LM Studio / `llama.cpp` 等 OpenAI 兼容服务。

### 桌面版能直接下载吗

`0.6.3` 桌面安装包见 [GitHub Releases](https://github.com/SZWzz/yanxu-story/releases/tag/v0.6.3)，当前为未签名 / ad-hoc 签名构建；下载后请核对 SHA-256。源码运行与 Docker 部署同样是可复现的入口。

### 升级会改原 vault 吗

不会。`upgrade` 生成新的 vault 与预升级 SQLite 快照，源 vault 保持不变；操作前请保留原 vault 作为整体回退副本。

## 相关文档

- [工作区与项目](workspace.md)
- [文稿与章节](manuscripts.md)
- [检索与本地模型](retrieval.md)
- [桌面端](desktop.md)
- [备份、升级与恢复](backup-upgrade.md)
- [故障排查](troubleshooting.md)

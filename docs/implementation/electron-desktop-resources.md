# 桌面版运行时资源与许可清单

本文件记录 Electron 内测包里**实际被带上**的东西，以及它们的许可证。打包脚本据此排除
vault、密钥、模型权重和开发机配置；新增资源要先在这里记一行，再进 spec。

## 1. 安装包里的组成

| 层 | 内容 | 来源 | 位置 |
| --- | --- | --- | --- |
| Electron 运行时 | Electron 45 / Chromium / Node | npm `electron` | `<App>/Contents/Frameworks/…` |
| 桌面 shell | `src/`、`ui/`、`package.json` | 本仓库 | `app.asar` |
| Python sidecar | 冻结的 CPython 3.12 + 依赖 | PyInstaller onedir | `<App>/Contents/Resources/sidecar/` |
| 后端与领域代码 | `backend/**`（冻结为字节码） | 本仓库 | sidecar `_internal/` |
| 前端产物 | `frontend/dist/**`（Vite 输出） | `npm --prefix frontend run build` | `_internal/frontend/dist` |
| 离线浏览器库 | marked / DOMPurify / highlight.js / MathJax / Mermaid | `scripts/vendor_lock.json` | `_internal/frontend/dist/vendor`（含 `MANIFEST.json`、`THIRD_PARTY_NOTICES.md`） |
| 引擎配置模板 | `config.yaml`（只读基线，运行时用环境变量覆盖） | 本仓库 | `_internal/config.yaml` |
| 版本 | `VERSION` | 本仓库 | `_internal/VERSION` |
| 主题 / 语言 / 内置技能 / 示例插件 | `themes/`、`locales/`、`skills/`、`plugins/` | 本仓库 | `_internal/…` |
| 构建元数据 | `build-info.json` | `build-sidecar.py` | `_internal/../build-info.json` |

**明确不打包**：`data/`、任何作者 vault、`.storyide` 数据库、provider 凭据、MCP secrets、
模型权重（GGUF 等）、`llama-server` 二进制、开发机 `config.yaml`、`.env`、测试夹具。

## 2. Python 依赖许可

版本取自本轮构建环境（`pip` metadata），打包以 `requirements.txt` 的 pin 为准。

| 包 | 版本 | 许可 |
| --- | --- | --- |
| fastapi | 0.141.1 | MIT |
| starlette | 1.6.0 | BSD-3-Clause |
| uvicorn | 0.53.0 | BSD-3-Clause |
| pydantic | 2.13.5 | MIT |
| PyYAML | 6.0.3 | MIT |
| bcrypt | 5.0.0 | Apache-2.0 |
| cryptography | 50.0.1 | Apache-2.0 OR BSD-3-Clause |
| itsdangerous | 2.2.0 | BSD-3-Clause |
| slowapi | 0.1.10 | MIT |
| aiofiles | 25.1.0 | Apache-2.0 |
| Markdown | 3.10.3 | BSD-3-Clause |
| pypdf | 6.20.0 | BSD-3-Clause |
| python-multipart | 0.0.32 | Apache-2.0 |
| yanxu-harness | 0.3.0a1 | MIT（`vendor/harness/LICENSE`、`THIRD_PARTY_NOTICES.md` 随仓库） |
| PyInstaller（仅构建机） | 6.22.3 | GPL-2.0-or-later **带 bootloader 例外**，允许分发冻结产物 |

CPython 运行时来自 python-build-standalone（PSF-2.0 / CPython License）。x64 内测包用的是
`cpython-3.12.15+20261021-x86_64-apple-darwin-install_only`。

## 3. 前端/浏览器库许可

`frontend/dist/vendor/MANIFEST.json` 由 `scripts/vendor_assets.py` 生成，逐文件带 sha256 与许可：

| 包 | 版本 | 许可 |
| --- | --- | --- |
| marked | 12.0.2 | MIT |
| DOMPurify | 3.0.8 | Apache-2.0 |
| highlight.js | 11.9.0 | BSD-3-Clause |
| MathJax | 见 MANIFEST | Apache-2.0 |
| Mermaid | 见 MANIFEST | MIT |

Electron/Chromium 的第三方许可文本随 Electron 发行物自带（`LICENSES.chromium.html`），
未修改也未删除。

## 4. 版本与验证

- `desktop/resources/sidecar/build-info.json` 记录：`app_version`、`python`、`machine`、
  `platform`、包含清单与排除清单。
- `desktop/scripts/smoke-sidecar.py` 在仓库外临时目录验证 `/health`、`/`、`/static/vendor/MANIFEST.json`、
  `/api/config` 与 vault 写入位置。
- `desktop/forge.config.js#hooks.packageAfterCopy` 校验 sidecar 二进制的 CPU 架构与打包目标一致。

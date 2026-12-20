# 参与贡献

感谢你愿意改进砚叙故事台。这个项目面向长篇写作，最重要的约束是：**作者始终掌控写入**。任何改动都不应让 AI 在未经授权时修改正文、正典、项目设置或历史。

## 开始之前

请先阅读：

- [AGENTS.md](AGENTS.md)：仓库范围、工作约定与验证命令；
- [PRODUCT.md](PRODUCT.md)：产品定位、用户与设计原则；
- [开发档案](docs/DEVELOPMENT.md)：当前事实、决策与未闭合问题；
- [安全政策](SECURITY.md)：漏洞报告与敏感数据边界。

几条硬约束：

- 不要触碰真实 vault（`data/.storyide/` 或作者自己的项目目录）；测试使用临时 vault。
- 不要在未获授权时调用真实 Provider、真实账号服务或真实插件市场。
- 不要把 Provider 密钥、真实作品正文、真实 vault 数据、未公开素材或生成产物提交到仓库。
- 不要用破坏性 Git 命令覆盖他人的未提交改动；保留现有工作树。
- 行为变更先写聚焦测试，确认失败后再做最小实现；不要为了让测试变绿而放宽断言。

## 开发环境

| 项目 | 要求 |
| --- | --- |
| Python | 3.10+；开发环境使用 3.12 |
| Node.js | 22+ |
| 包管理 | Python 使用项目 `.venv`；前端使用 `npm --prefix frontend` |
| 数据库 | 本地 SQLite，无需单独安装 |

```bash
python -m venv .venv
.venv/bin/python -m pip install -e '.[dev]'
npm --prefix frontend ci
npm --prefix frontend run build
```

启动本地服务：

```bash
.venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

打开 <http://127.0.0.1:8000/>（与 `config.yaml` 的 `server.port` 一致）。默认配置本地优先、免登录；不要为了本地开发去连接真实账号服务或真实插件市场。

## 代码结构

| 路径 | 内容 |
| --- | --- |
| `backend/` | FastAPI 入口、故事状态、Agent 运行时、检索、认证、插件宿主与 CLI |
| `frontend/` | React + Vite 工作区、设置、文稿、资料、图谱、蓝图、交付与 Agent 界面 |
| `desktop/` | Electron 壳、工作区选择、Python sidecar 生命周期与安装器 |
| `packages/agent-harness/` | 独立的 MIT Agent Harness 包；随仓库提供固定发行物 |
| `tests/` | Python 回归、契约、隔离与真实 vault 守卫 |
| `scripts/` | 文档锚点、构建、验证与证据脚本 |
| `docs/` | 产品、开发、架构、实现记录、计划与许可 |
| `plugins/`、`skills/` | 插件参考与内置/项目技能 |

## 修改流程

1. **先确认边界**：改动是否影响作者授权、项目隔离、密钥存放、备份/恢复或数据迁移？如果会，先写清契约与测试。
2. **写聚焦测试**：行为变更先加失败测试；修复缺陷时尽量先复现。测试使用临时 vault，不读写真实 vault。
3. **最小实现**：保持改动聚焦，不顺手重构无关模块；不要引入未声明的第三方依赖。
4. **运行相关检查**：

```bash
# Python 聚焦套件
.venv/bin/python -m pytest -q tests/test_story_state.py tests/test_story_api.py

# Python 全量
.venv/bin/python -m pytest -q

# 真实 vault 守卫（可选；运行中的服务可能触发）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard

# 前端
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
npm --prefix frontend run test:browser   # 需先 build

# 文档锚点与格式
.venv/bin/python scripts/docs_anchor_check.py
git diff --check
```

5. **更新记录**：实现阶段结束后，在 [重建进度](docs/implementation/rebuild-progress.md) 或相关实现记录中写清改动、验证命令、结果与环境限制；不要只写“已修复”。
6. **同步文档**：用户可见行为变化时，同步 README（中文主文档与 `README.en.md`）、相关 docs 与设置页文案；不要留下过时版本号、旧品牌或旧许可描述。

## 提交与 Pull Request

- 从 `main` 创建分支，保持提交聚焦；一个 PR 尽量只解决一件事。
- 提交信息说明“改了什么、为什么、怎么验证”；不要只写“fix”。
- PR 描述请包含：变更摘要、影响范围、验证命令与结果、文档更新、未验证项/已知限制。
- 如果改动涉及界面，附上截图或说明未做视觉验证；如果涉及数据迁移，说明回滚方式。
- 不要提交 `frontend/dist/`、`desktop/out/`、`desktop/resources/`、`node_modules/`、`.venv/`、测试临时 vault、真实 vault 或任何密钥。
- 当前仓库没有单独的 CLA 流程；请确保你有权按本仓库的 `AGPL-3.0-or-later` 许可提交你的贡献。第三方代码、素材与字体必须注明来源与许可，并更新 [第三方许可索引](docs/licenses/README.md) 或相应 notices。

## 文档贡献

- 中文是默认文档语言；对外主 README 为 [README.md](README.md)，英文版为 [README.en.md](README.en.md)，两者事实保持一致。
- 用户文档在 [docs/guide/](docs/guide/README.md)；开发、验收、ADR 与历史记录在 `docs/implementation/`、`docs/architecture/`、`docs/superpowers/`。README 的「了解更多」只指向用户文档，不要把验收记录搬回用户入口。
- 用户文档按“适合什么时候打开 / 入口在哪里 / 推荐使用路径 / 关键操作 / 边界与注意事项 / 常见问题 / 相关文档”组织；新增或改变用户可见功能时，同步对应页面。
- 文档中的代码引用优先使用 `path#symbol` 或 `path::symbol`，避免写死行号；确需行号时先运行 `scripts/docs_anchor_check.py`。
- 新增文档请从 [docs/README.md](docs/README.md) 可达；不要留下孤立文档。
- 不要编造发布日期、下载链接、版本历史、安全邮箱或未验证的测试结果。

## 安全与行为

- 发现安全漏洞时不要公开提交 Issue；按 [SECURITY.md](SECURITY.md) 私密报告。
- 参与讨论与贡献时请遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 反馈问题时附上版本、运行方式（源码 / Docker / 桌面）、操作步骤、预期与实际结果、可公开的日志；不要粘贴密钥、真实 vault 内容或未公开作品正文。

## 许可

本仓库以 `AGPL-3.0-or-later` 发布，完整文本见 [LICENSE](LICENSE)。第三方组件保留各自许可，见 [docs/licenses/](docs/licenses/) 与 [vendor/harness/THIRD_PARTY_NOTICES.md](vendor/harness/THIRD_PARTY_NOTICES.md)。

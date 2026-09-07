# StoryIDE

StoryIDE 是一个面向长篇小说创作的本地优先叙事写作工作台。它将专注的正文编辑器与故事结构、正典管理、关系上下文和连续性审查结合起来，帮助作者在不离开写作状态的情况下做出更可靠的创作判断。

引擎以内部名称 `StoryOS` 持续开发。`StoryOS Lite` 指较早的浏览器工作台基线，目前仍作为兼容和迁移入口保留。

## StoryIDE 解决什么问题

StoryIDE 不把小说只当作一组章节。一个项目可以包含：

- 正文修订和章节契约；
- 人物、事实、关系、别名和知识边界；
- 伏笔线程、证据、审查问题和连续性豁免；
- 可审阅的 AI 方向、提纲、草稿和审计结果；
- 持久化任务、事件历史、快照、备份和恢复点。

AI 在这里是由作者掌舵的协作者。生成内容会先经过校验，并以待审阅或待采用的结果保留；只有作者检查并明确执行后，内容才会被应用。正典变化和最终提交始终需要作者主动确认。

## 当前状态

当前工作区已进入 0.2.0 Beta 线。故事设定工作台已经支持稳定实体 ID、可搜索的 EntityPicker、类型化关系、章节 POV/参与者引用、确定性检查和可恢复的 AI 审阅任务；AI 结果不会直接写入正典。当前已验证 Python 全套、前端单测/构建、浏览器验收、Rust 测试、macOS arm64 桌面打包，以及 Docker arm64 启动/健康检查；跨平台打包、在线模型质量和外部作者试用仍未验证，因此仍是候选版本，不是已发布版本。

当前 UI 方向是“安静的液态玻璃写作桌面”：半透明材质主要用于导航和功能性表面，正文保持稳定、清晰、易读的内容层。详细状态和设计依据请参阅 [0.2.0 实施进度](docs/implementation/v0.2.0-progress.md)、[发现记录](findings.md) 和 [发布路线图](docs/superpowers/plans/2026-09-07-release-roadmap-0.2.0-0.3.0.md)。

## 本地运行

### 环境要求

- Python 3.12（支持范围为 `>=3.12,<3.13`）
- Node.js，用于前端构建和预览脚本
- Docker，可选，用于容器化网页服务
- Rust、Tauri CLI 和 PyInstaller，可选，用于桌面端打包

### Python 引擎

创建环境、安装项目并启动本地项目运行时：

```bash
python -m venv .venv

# macOS/Linux
source .venv/bin/activate

# Windows PowerShell
.\.venv\Scripts\Activate.ps1

python -m pip install -e ".[dev]"
python -m storyos --project ./dev-project --port 8766
```

完成前端构建后，打开 `http://127.0.0.1:8766`。运行时会提供编译后的工作台，并在同一本地来源下提供 V1 HTTP API。

### Docker 网页服务

Docker 使用同一套引擎，并将项目数据持久化到挂载在 `/data` 的命名卷：

```bash
docker compose up -d --build
```

打开 `http://127.0.0.1:8765`。如需更换端口，可在启动 Compose 前设置 `STORYOS_PORT`。
镜像默认使用清华 PyPI 镜像安装容器依赖；如需切换，可使用
`docker compose build --build-arg PIP_INDEX_URL=https://pypi.org/simple`。

### Lite 演示预览

无需启动 Python，也可以预览前端。这个入口适合 UI 开发和确定性演示：

```bash
cd frontend
npm install
npm run build
cd ..
node scripts/preview.mjs --port 4173
```

打开 `http://127.0.0.1:4173/?demo=1`。

### 桌面端打包

桌面外壳会将 Python 引擎作为 sidecar 进程嵌入。发布脚本需要 Rust 工具链、Tauri CLI、PyInstaller 和 Node.js：

```powershell
powershell -ExecutionPolicy Bypass -File scripts/build-desktop.ps1
```

## 模型配置

StoryIDE 支持 OpenAI 兼容的模型接口。项目设置优先于环境变量：

```bash
export STORYOS_BASE_URL="https://api.moonshot.cn/v1"
export STORYOS_API_KEY="sk-..."
export STORYOS_MODEL="kimi-k2-0905-preview"
```

也可以在网页设置面板中本地保存 API Base URL、Key 和模型名称。设置写入项目目录下的 `.storyos/settings.json`，仅供本机运行时读取，不进入正典快照或 ZIP 导出，也绝不能提交到 Git 或分享。

未配置 Provider 时，工作台仍可使用演示模式。Provider 不可用以及其他不确定结果必须被明确展示，系统不会伪造成功的模型结果。

## 测试与验证命令

在支持的 Python 环境中，建议先运行 V1 定向测试，再运行完整 Python 测试：

```bash
python -m pytest tests/v1 -q
python -m pytest -q
```

前端和打包检查：

```bash
npm --prefix frontend test
npm --prefix frontend run typecheck
npm --prefix frontend run build
docker compose config --quiet
cargo fmt --check
cargo test --manifest-path frontend/src-tauri/Cargo.toml --locked
```

完整的 0.2.0 验证记录（包括桌面端和 Docker smoke）见
[`docs/implementation/v0.2.0-progress.md`](docs/implementation/v0.2.0-progress.md)。

## 架构

```text
storyos/             当前引擎、SQLite 存储、HTTP API、任务、Worker、AI 契约
frontend/            浏览器工作台和 Tauri 桌面外壳
storyos_legacy/      Lite 兼容引擎和迁移基线
tests/               回归测试和验收覆盖
scripts/              预览、验收和桌面构建辅助脚本
docs/                产品设计、分发和实施记录
```

主要边界保持清晰：

- `storyos/storage` 负责项目隔离的 SQLite 状态和事务；
- `storyos/api` 定义与传输方式无关的请求边界；
- `storyos/jobs` 持久化任务、租约、事件、取消、重试和未知结果；
- `storyos/ai` 定义与 Provider 无关的请求、类型化叙事任务和校验；
- `frontend` 呈现由作者掌控的审阅和提交流程。

所有操作都按 `project_id` 隔离。Provider 密钥不会写入项目数据库或备份，AI 操作也不能静默修改正典。

## 项目原则

1. 写作优先：辅助信息服务于当前章节，不抢正文的注意力。
2. 证据优先：图谱和连续性问题尽量指向章节、来源或可理解的理由。
3. 渐进披露：先展示有用结论，再按需展开细节。
4. 作者掌舵：模型提出候选，作者决定什么可以成为正典。
5. 默认可恢复：修订、快照、导出和恢复点让项目历史可检查、可回退。

## 许可与仓库

当前仓库为私有仓库，项目仍处于持续开发的产品原型阶段。正式公开发布前会补充许可证和公开分发条款。

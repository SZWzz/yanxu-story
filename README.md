# StoryIDE

StoryIDE（原 StoryOS Lite）是面向中文长篇创作的独立工作台；StoryOS 仍作为引擎和数据格式的内部命名。

## V1 双形态运行

V1 的目标交付是独立桌面 App 与 Docker 网页服务共用一套引擎和工作台。桌面用户安装 Release 后直接打开 StoryIDE；服务器部署使用 Compose，数据持久化在 `/data`。

```bash
# Docker 网页服务
docker compose up -d --build
# 浏览器访问 http://127.0.0.1:8765

# 本地开发引擎（仅开发入口）
python -m storyos_v1 --project ./dev-project --port 8766

# 只预览迁移后的 Lite 工作台（不需要 Python）
node scripts/preview.mjs --port 4173
# 浏览器打开 http://127.0.0.1:4173/?demo=1

# 桌面 Release（需安装 Rust、Tauri CLI、PyInstaller 和 Node）
powershell -ExecutionPolicy Bypass -File scripts/build-desktop.ps1
```

正式设计、分发矩阵和实施进度分别见 `docs/superpowers/specs/2026-09-05-storyos-v1-final-design.md`、`docs/superpowers/specs/2026-09-05-storyos-distribution.md` 和 `docs/implementation/v1-progress.md`。旧 `server.py` 仍保留作 Lite 基线与迁移前使用，不是 V1 用户启动入口。

> 仓库（私有）：https://github.com/SZWzz/StoryIDE

本地 Markdown/JSON 项目为事实源的小说写作原型：抽卡式生成 + 正典管理 + 连续性审查。
实施计划见 `2026-09-03_151001-storyos-lite-technical-path.md`。

## Lite 基线（迁移前）

以下命令只用于兼容旧项目和迁移前基线；新项目使用上面的 V1 Docker 或桌面 Release 形态。

```bash
git clone git@github.com:SZWzz/StoryIDE.git
cd StoryIDE
python3 server.py --project ./my-novel --port 8765   # 项目目录不存在会自动创建
# 浏览器打开 http://127.0.0.1:8765
```

未配置 `STORYOS_API_KEY` 时界面显示「演示模式」（抽卡/审查为模板结果）。
也可以直接在网页右上角打开「设置」配置模型。设置页支持 API Base URL、API Key、模型名称和连接测试；保存后立即生效。

网页设置会写入项目目录下的 `.storyos/settings.json`：文件仅供本机运行时读取，权限为当前用户可读写，不进入正典快照和导出 ZIP。API Key 以本地明文配置保存，请不要将该文件提交到 Git 或分享项目目录。

新项目首次打开会进入「故事骨架」向导：先选一个轻量模板，再补故事种子、核心人物、世界锚点、关系和首章契约；完成后才创建首章草稿。每一步都会保存到 `project.json`，可以刷新后继续，也可以先跳过，之后从顶栏「故事骨架」补齐。向导只把确认过的人物和关系写入正典，不依赖模型，也不会自动生成大段正文。

也可以用环境变量配置真实模型（任意 OpenAI 兼容接口；项目设置优先于环境变量）：

```bash
export STORYOS_BASE_URL="https://api.moonshot.cn/v1"   # 或 openai/deepseek/ollama
export STORYOS_API_KEY="sk-..."
export STORYOS_MODEL="kimi-k2-0905-preview"
```

## 测试

```bash
python3 -m pytest tests/ -q
```

## 相对原计划的 5 个增强决策（已确认采纳）

1. **中文检索**：V0.1 第一版用「按字 bigram 倒排索引」实现（零依赖），不引入 jieba；
   实际写作验证不够用时再安装 jieba，再不够才上 Meilisearch。
2. **写安全**：所有文件写操作走 临时文件 + 原子 rename（`os.replace`），
   并由进程内写锁串行化；服务端使用 ThreadingHTTPServer。
3. **快照格式**：每次提交 = `snapshots/snap-NNN/` 整目录拷贝 + `manifest.json`
   （含各文件 SHA-256、契约哈希、审查结果）。
4. **LLM JSON 校验**：AI 返回先经 schema 校验；失败重试 1 次，再失败则把原始文本
   作为「未通过校验」的草稿候选展示，绝不静默入库。
5. **章节序号不可变**：`valid_from`/`valid_to` 依赖章节序号，序号在提交后不可变；
   新章节只递增分配（`project.json` 的 `next_chapter_no`），不插号、不复用。

## 进度

- [x] Slice 1：项目与章节编辑（测试 / project_store / server / 三栏界面骨架）
- [x] Slice 2：正典事实与关系图（entities/relations、按章节过滤、focus 2 跳、bigram 检索、SVG 图谱）
- [x] Slice 3：候选卡（契约哈希 + 快照绑定、四态流转、局部采用不动正典、LLM 校验失败降级）
- [x] Slice 4：连续性审查（事实冲突/知识越界/死亡角色/别名/POV + 四级豁免）
- [x] Slice 5：正典提交与回滚（整目录快照 + manifest、proposed→canon、回滚保快照、zip 导出）
- [x] Slice 6：可解释智能关系图谱（章节触达/关系变化/证据洞察/安全候选提取）
- [x] Slice 7：Web 模型设置页（本地持久化/脱敏/连接测试/运行时生效）
- [x] Slice 8：写作工作流与可靠性（自动保存/工作区健康检查/章节摘要/全量伏笔追踪/证据等级/别名洞察/图谱问答）

## 验收

`scripts/acceptance.py` 对运行中的服务演练计划 §10 的 3 章测试项目
（第 3 章故意写入伤势冲突 + 知识越界），覆盖 13 项验收标准。
当前结果：**16/16 通过**（演示模式，包含图谱统计、洞察和候选提取）。注意脚本会创建数据，只对全新项目目录运行一次。

```bash
python3 server.py --project ./demo-novel --port 8767 &
python3 scripts/acceptance.py http://127.0.0.1:8767
```

`demo-novel/` 即验收演练留下的 3 章示例项目，可直接打开体验完整闭环。

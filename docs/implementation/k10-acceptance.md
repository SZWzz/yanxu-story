# K10 连载场景验收与交付

日期：2026-09-28。状态：K10 退出复核通过；真实 Provider 写作质量仍按作者授权单独评估。

## 确定性夹具与范围门

K10 在 K01 合成小说上增加单独的阶段化入口 `tests/synthetic_novel.py#build_k10`，不改 K01 计时夹具的负载。夹具用一条稳定关系和三个故事位置表示第 3 章结盟、第 20 章决裂、第 50 章再结盟；这沿用 K03 的 episode 数据模型，不再把第二次结盟伪装成重复关系行。`tests/test_k10_acceptance_fixture.py` 核实两个隔离项目中的同名人物、60 章、500 条以上混合记录、30,000 字以上长章及三个时点的阶段结果。

其他 §7 硬门由现有测试矩阵覆盖：

| §7 场景 | 主要判据 |
| --- | --- |
| 第 40 章续写、章末与必需来源 | `tests/test_context_prep_fixture.py`：长章尾部、点名来源不被挤掉、短预算显式报缺口、实际包与 manifest 字数一致 |
| 局部改写、修订与选段范围 | `tests/test_context_prep_fixture.py`、`tests/test_story_revision_contract.py`：正确窗口、越界/反向拒绝、当前 revision 与失效语义 |
| POV、披露、跨项目与工具补查 | `tests/test_agent_context_scope.py`、`tests/test_agent_tool_scope.py`、`tests/test_story_cognition_api.py`：所有入口使用同一范围判定；隐藏 ID/正文不进入实际模型输入 |
| 插叙、误解、计划与关系时点 | `tests/test_story_relationship_phases.py`、`tests/test_story_phases_api.py`、`tests/test_story_cognition_api.py`：故事位置、发生状态和认知/披露分别判定 |
| 正文/设定变更、备份和恢复 | 全量 Python suite 与下面的 150 项聚焦集；Story Commit、备份/恢复和项目隔离均有回归断言 |
| 作者工作流与实际宿主 | 全量 Playwright 门：导入/查阅/续写与改写/审阅依据/授权写入/恢复，使用临时 vault 和构建后的前端 |

夹具的质量门按当前任务契约判断：必需来源召回、范围外输入、跨项目输入、必需语义单元静默截断和超预算都由测试直接断言。旧 K01 采集器的 `build_context` 探针仍是性能比较工具，不单独作为这些语义门的判据：它对改写没有提交选段/revision，并对计划来源保留了 K05 之前的旧 ID 预期，所以五轮中仍报告旧 `note:章节/0040.md` / 旧 `thread:` 必需来源缺口；连续性探针的章末约束字段也不是该场景的硬门。历史报告未被改写，这些旧字段不作为 K10 质量通过证据。

## 性能、包大小、调用数与 UI 预算

对照环境沿用 K01：macOS / Apple M4 10 核 / 16 GiB、项目 Python 3.12、临时目录 `/private/tmp`、无 HTTP 服务。K10 五轮完整采样顺序执行；完整报告均通过隔离检查且真实 vault 数据库哈希前后相同。四类任务与三个缩放档用耗时中位数，RSS 用最大值；门槛未调整。

### 上下文准备

| 任务 | K01 中位数 | K10 中位数（五轮最大） | 固定上限 | 模型输入字符：K01 → K10 中位数 | 入选来源数：K01 → K10 中位数 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 第 40 章续写 | 318.6 ms | 326.2 ms（331.3 ms） | 400 ms | 11,040 → 7,208 | 38 → 73 |
| 局部改写 | 275.9 ms | 286.3 ms（289.8 ms） | 350 ms | 3,680 → 3,680 | 38 → 22 |
| 连续性检查 | 263.4 ms | 272.4 ms（274.4 ms） | 335 ms | 11,040 → 11,040 | 120 → 120 |
| 规划 | 279.6 ms | 286.9 ms（291.9 ms） | 355 ms | 7,026 → 7,965 | 73 → 73 |

五轮所有完整任务采样都低于固定上限。来源数会因合成 ID 的同优先级排序而变化；验收不要求无关候选的精确集合固定，必需/禁止来源则由确定性断言覆盖。局部改写和计划的旧 K01 探针缺口如上说明，不把它们算作当前任务契约失败或通过。

### 规模与内存

| 记录数 | 建立耗时 K01 → K10 中位数（K10 最大） | 探测耗时 K01 → K10 中位数（K10 最大） | 固定上限：建立 / 探测 |
| ---: | ---: | ---: | ---: |
| 100 | 502.7 → 504.8 ms（513.1 ms） | 146.6 → 150.2 ms（157.7 ms） | 650 / 190 ms |
| 1,000 | 3,336.5 → 3,349.1 ms（3,820.2 ms） | 507.9 → 518.4 ms（521.6 ms） | 4,300 / 650 ms |
| 10,000 | 31,373.9 → 31,837.3 ms（35,683.2 ms） | 4,242.5 → 4,292.2 ms（4,318.4 ms） | 40,000 / 5,400 ms |

500 条脚本的 K01 RSS 为 48,889,856 bytes；K10 五次最大 RSS 为 49,201,152 bytes（46.92 MiB），低于固定 64 MiB 上限。

### 调用数与前端预算

- 计数器包装完整合成采集器后，确认每轮为 12 次本地 `build_context` 调用（4 项主任务、5 项范围/预算/记忆对照、3 项缩放探测）；采集器不启动 HTTP 服务、不调用 Provider，因此 HTTP / Provider 请求数均为 0。K01 与 K10 沿用相同采集器调用结构；这不是实时写作回合的配额或质量读数。
- 生产浏览器门的 1,000 文档测试：文档打开 P95 164 ms（预算 300 ms）；十万字文档输入反馈 P95 8.6 ms（预算 50 ms）；小文档控制 P95 0.7 ms（预算 100 ms）。树载入 944 ms、展开 1,000 行 199 ms、滚至末行 81 ms，均原样记录。
- 1,000 条历史消息：首屏 242 ms、最新消息可见 629 ms、完全打开 650 ms；1,000 条全部渲染，缺失正文 0。
- 当前生产包主 JS 为 1,124.16 kB（gzip 362.79 kB），Vite 仍提示 chunk 大于 500 kB；此提示未被调高或屏蔽。

## 接口与升级兼容

| 面 | 当前契约与兼容性 |
| --- | --- |
| `POST /api/story/context/preview` | 仍为只读上下文预览；项目、POV、故事位置和编辑器选段由服务端解析。既有预览字段保留，manifest 描述实际模型输入；固定/排除不绕过项目与 POV 范围。任务型入口支持 continue / rewrite / check / plan，并校验选段与版本。 |
| `GET /api/story/graph` | 不提供焦点时保留旧全图响应。提供 `focus_type` + `focus_id` 后支持关系类型、故事位置、读者位置与 POV；默认一跳，深度最多二跳，服务端强制 100 节点 / 200 边上限，并返回截断/继续信息。 |
| 故事事件与线索节点 | 作者写入、编辑和删除经 revision CAS 与 Story Commit；事件阶段与已关联节点同步，历史快照可恢复。 |
| SQLite 旧库与备份 | schema 1 自动迁到 schema 2；旧关系保留稳定 ID 并补一段未知时点的 legacy episode。新表、episode、认知/披露和节点纳入备份、历史差分与恢复。 |

没有新增第三方前端图库或图数据库依赖；仍由 `backend.main:app` 和单个 React 工作区提供服务。无焦点故事图读取、旧关系身份、旧 Story Commit 和 schema 1 数据均保留兼容路径。

## 验证与未做事项

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`：**1,567 passed**，vaultguard clean，1 条 Starlette/AnyIO 弃用警告。
- K10 确定性/范围/关系/备份聚焦集（含 `test_k10_acceptance_fixture.py`）：**150 passed**，vaultguard clean，同一条弃用警告。
- `npm --prefix frontend test -- --run`：**53 files / 662 passed**；`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`：通过。构建有上述 chunk 提示。
- `npm --prefix frontend run test:browser`：**98 passed**，2.2 分钟。宿主缺少 7 个离线 Markdown/highlight vendor 文件，公开分享页与打印预览仍会返回 503；这些未覆盖项按环境限制记录。
- `scripts/k02_old_vault_migration_proof.py`：旧树 `fb6d8d1` → 当前 `c5fd344`，八项通过；旧表/行/ID/提交可读，新故事位置、认知与披露可写，真实 vault 未触碰。
- `scripts/p10_install_start_proof.py`：6 步安装布局、console scripts、仓库外导入、`/health` 与临时 vault 会话读写均通过。脚本没有 `--help` 解析；本轮带 `--help` 的调用实际执行了该证明，并刷新了被 `.gitignore` 排除的 `docs/implementation/fixtures/p01-perf/p10-install-start.json` 原始报告。
- `docker compose config --quiet`、`git diff --check` 通过。`.venv/bin/python scripts/docs_anchor_check.py` 退出码 0：2,800 个锚点中 1,939 OK、769 无从判断、40 upstream-not-vendored、52 duplicate-symbol；“无从判断”不计为通过。

未运行真实 Provider canary，也未读取或上传作者真实连载稿；synthetic / stub 结果不代表模型写作质量。作者授权后可单独执行 provider canary。公开分享/打印离线依赖与主 bundle 体积提示仍留作交付项；OPEN-018 的稿件顺序语义继续保持未裁定，界面不把故事位置称为“前文”。

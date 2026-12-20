# SQLite + sqlite-vec：改造前基线（SV00）

日期：2026-10-05。范围：实施计划 [SV00](../superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md) 冻结基线；**未改生产行为**、未写 live vault、未跑真实 Provider。基线只描述「改造前」的实际路径、既有失败集合与本机环境，供 SV09 做同机同夹具比较。

## 1. 基线 HEAD、工作树与 B14 交接

- HEAD：`32fcf83`（`docs(sqlite-vec): publish retrieval research and plan`）。计划文本里写的编制基线 `edc5cfe` 已是历史，不能当开工基线。
- `git status --short` 只有 5 项 **untracked**，没有 tracked 改动：`.pi/`、`.planning/2026-10-03-ai-novel-writer-review/`、`.planning/2026-10-03-world-rule-profile/`、`.planning/2026-10-04-story-material-type-profiles/`、`.scratch/`。均为同期 WIP，本轮不动、不暂存。
- B14 交接记录 [blueprint-acceptance](../implementation/blueprint-acceptance.md) 已入库（提交链 `c373853` 合并 `a83dd9b`），其「截止状态」与退出条件均在。该档案的全量失败集合（12 failed / 2820 passed）采集于 macOS 机器；本机 Windows 未复跑全量，SV09 重新采集，不自称已通过。
- `scripts/sqlite_vec_benefit_probe.py` 与 `docs/implementation/sqlite-vec-evaluation/*` 已在 HEAD 中入库（不是 untracked）。

## 2. 执行环境

| 项 | 实测 |
| --- | --- |
| 解释器 | 计划书写 `.venv/bin/python`；本机（Windows）venv 布局实际为 `.venv/Scripts/python.exe`，**同一个 venv**，不存在 `.venv/bin/`。命令按实际路径执行，差异记录于此。 |
| Python / SQLite | 3.12.14 / 3.53.1 |
| `enable_load_extension` | `True` |
| 项目 venv 的 sqlite-vec | 不存在（`import` 报 `ModuleNotFoundError`）；venv 无 `pip`（uv 管理）。native 是可选 extra，**尚未**装入项目环境。 |
| 隔离研究环境（不进产品依赖） | `uv venv` + `sqlite-vec==0.1.9` + `numpy==2.5.3`；Python 3.12.14 / SQLite 3.53.1 |
| native 加载能力（隔离环境） | `vec_version()` = `v0.1.9`；`vec_distance_cosine`：45° 向量距离 `0.2928932309150696`（= 1 − √2/2），同向量 `0.0` |
| 前端 | Node v24.16.0 / npm 11.13.0 |

`STORYIDE_RAG_BACKEND` 默认为 `auto`；本机项目环境下 native 不可用，因此 **改造前的产品路径全部走 Python/JSON 回退**。native 加载能力只在隔离环境登记，未据此宣称产品环境可用。

## 3. owner 核实（不把计划符号当现有代码）

| 责任 | 现有 owner |
| --- | --- |
| canonical JSON / 指纹 | `backend/story_canonical.py#canonical_json`（`canonical_bytes` / `canonical_hash` / `canonical_size`）。唯一实现；SV02+ 复用，不得复制 `ensure_ascii/sort_keys/separators/allow_nan` 参数。 |
| 检索编排 | `backend/story_rag.py#ensure_rag_index`、`backend/story_rag.py#_dense_search`、`backend/story_rag.py#_hybrid_note_retrieval`、`backend/story_rag.py#retrieve_story_context` |
| legacy 派生表 | `backend/story_rag.py#_ensure_rag_index_table` → `story_rag_chunks`（`embedding_json TEXT`、`embedding_provider`、`UNIQUE(project_id, path, chunk_index)`、`idx_story_rag_chunks_project_path`） |
| 分片 | `backend/story_rag.py#_note_chunks`（`RAG_CHUNK_SIZE=1200`、`RAG_CHUNK_OVERLAP=120`） |
| 本地共同词元 | `backend/story_rag.py#cjk_tokens`（唯一算法 owner） |
| 连接 / 事务 | `backend/story_state.py#connection_scope`、`backend/story_state.py#transaction` |
| 任务 | `backend/story_jobs.py#DurableJobService`（`claim` / `finish`）、`backend/story_job_worker.py#StoryJobWorker` |
| 检索 HTTP | `backend/http/routers/context.py` |
| 备份范围 | `backend/story_backup.py#_scope_snapshot`、`backend/story_backup.py#BACKUP_EXCLUSIONS` |
| notes 保存 | `backend/document_service.py#DocumentService`（`backend/document_service.py#_refresh_path_caches` 等） |

## 4. 既有套件基线（本机）

| 命令 | 结果 |
| --- | --- |
| `.venv/Scripts/python.exe -m pytest -q tests/test_story_rag_invalidation.py tests/test_ai_jobs_rag.py tests/test_story_context_connection_scope.py tests/test_job_late_result.py` | **53 passed**，exit 0 |
| `PYTHONPATH=tests .venv/Scripts/python.exe -m pytest -q -s -p vaultguard tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_installation_settings_lifecycle.py` | **4 failed / 37 passed**；vaultguard 输出 `clean: no test touched <REPO>\data\.storyide` |
| `npm --prefix frontend test -- --run src/features/settings/SettingsPage.test.tsx` | **7 passed**，exit 0（Node v24.16.0） |

4 个失败全部是同一环境限制，不是产品缺陷：Windows 上非提升权限/未开开发者模式时创建符号链接报 `OSError: [WinError 1314] 客户端没有所需的特权`。失败名：

- `tests/test_project_deletion_gates.py::test_a_symlinked_recycle_bin_stops_the_deletion`
- `tests/test_project_deletion_gates.py::test_a_symlinked_project_storage_parent_stops_the_deletion`
- `tests/test_project_deletion_gates.py::test_a_symlinked_auxiliary_storage_parent_stops_project_deletion[trash]`
- `tests/test_project_deletion_gates.py::test_a_symlinked_auxiliary_storage_parent_stops_project_deletion[deliveries]`

SV08/SV09 复跑这些门时按同一环境名登记，不把它们记成通过。

## 5. 测量仪器契约

新建 `scripts/sqlite_vec_retrieval_gate.py` 与 `tests/test_sqlite_vec_retrieval_gate.py`（本阶段 10 项用例，全部 GREEN）。契约由用例钉住：

- **固定夹具**：`CHUNKS_PER_DOCUMENT=10`、`CHUNK_SIZE=1200`、`CHUNK_OVERLAP=120`，文档长度恰好 10920 字符 → 用产品自己的 `_note_chunks` 读出来正好每篇 10 片段；同一 `chunks` 两次生成字节一致（`content_sha256` 相同）。
- **只建临时夹具**：夹具根不在系统临时目录内时 `ValueError` 拒建，且发生在写盘之前。仪器没有 live vault 代码路径。
- **走真实 public 入口**：报告 `conditions.entrypoints` 实测为 `backend.story_rag._dense_search`、`ensure_rag_index`、`retrieve_story_context`；唯一被替换的是 embedding provider（`conditions.embedding="controlled-stub"`，确定性归一化向量），核函数没有在仪器里重写。
- **报告 shape**：`kind/mode/native/environment/sources/conditions/cases/verdict`；每个 case 含 `cold_index_ms`、`dense_ms`、`context_ms`（各带 `n/median/p95/min/max/thin_sample`）、命中数、trace/provider 状态、实际驱动的入口。
- **净化是拒发**：`sanitize()` 发现报告里出现盘符绝对路径或 `/home|/Users|/tmp` 绝对路径就 `ValueError`，不静默擦除。
- **源码 digest 逐字节取自磁盘**：`sources` 是 `backend/story_rag.py` 与仪器自身的 sha256。
- **非零退出**：`--mode gate` 在 native 未核实（`native-unavailable`）或预算检查尚未实现（`gate-pending-sv09`）时都非 0；size/维度非法在测量前 `SystemExit(2)`，不留半份报告。
- **baseline 不发布预算**：`verdict="baseline-only"`，报告中不含 `budget`/`budget_check`。

## 6. 改造前实际路径性能（本机，同机同夹具）

条件：合成临时 vault，两个公开入口 `_dense_search`（dense 臂）与 `retrieve_story_context`（混合上下文路径）；受控 stub embedding（无网络、无真实 Provider）；查询与所有文档共享共同词元，本地共同词元资格检查按构造通过；3 次预热 + 30 次采样，串行；机器未独占（测量期间无本项目测试并发）。这是**同机同夹具比较用的数字**，不是绝对性能承诺。

| 片段数 | 维度 | cold index（首次 `ensure_rag_index`） | dense 中位数 | dense p95 | context 中位数 | context p95 |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 384 | 669.303 | 348.728 | 355.278 | 668.844 | 678.581 |
| 5,000 | 384 | 3,315.115 | 1,635.086 | 1,666.808 | 2,772.480 | 2,824.626 |
| 20,000 | 384 | 13,219.435 | 6,569.425 | 6,639.556 | 10,740.291 | 10,875.838 |
| 1,000 | 768 | 931.030 | 465.044 | 472.191 | 789.611 | 801.947 |
| 5,000 | 768 | 4,663.528 | 2,269.727 | 2,307.121 | 3,420.020 | 3,484.889 |
| 20,000 | 768 | 18,498.672 | 9,155.833 | 9,212.886 | 13,393.202 | 13,470.900 |

单位 ms。每个 case 30 个样本、`thin_sample=false`；`dense_result_documents=context_result_documents=10`；dense trace `succeeded`，`context.provider_status=offline`。净化后的完整报告：[product-baseline.json](sqlite-vec-evaluation/product-baseline.json)。

解释要点（不是结论）：

1. 暖查询仍包含 `ensure_rag_index` 的**全库正文读取/哈希 + 全表 SELECT**，所以本机数字远高于 2026-10-04 隔离内核实验里的纯核耗时；SV05/SV06 要消除的正是这部分。
2. context 路径大约是 dense 臂的 1.5–2 倍：它还跑 lexical（再次读全部正文）、graph、rerank 与融合。
3. 数字随片段数近似线性（受 JSON 解码与 Python 余弦支配），与「换相似度函数不改变查询时全库读取」的判断一致。

## 7. 内核仪器复跑（隔离环境，native 与回退分开登记）

用隔离环境 Python 3.12.14 + sqlite-vec 0.1.9 复跑 `scripts/sqlite_vec_benefit_probe.py`（两个项目、每项目 1k/5k/20k 片段、384/768 维、每篇 10 片段、1 次预热 + 5 次热查询、轮换后端顺序）。**热查询中位数 ms**：

| 片段数 | 维度 | json + 当前 Python 余弦 | blob + Python 余弦 | Python 已缓存 | vec0 KNN | 普通表 BLOB + native scalar |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 384 | 117.411 | 31.229 | 27.427 | 1.111 | 2.238 |
| 5,000 | 384 | 590.038 | 156.354 | 135.826 | 4.786 | 20.699 |
| 20,000 | 384 | 2,342.890 | 621.579 | 548.426 | 16.991 | 81.640 |
| 1,000 | 768 | 231.389 | 60.997 | 54.073 | 2.283 | 8.073 |
| 5,000 | 768 | 1,165.005 | 304.159 | 267.070 | 8.889 | 39.083 |
| 20,000 | 768 | 4,981.391 | 1,214.527 | 1,065.063 | 33.675 | 184.975 |

- 六个场景全部查询（含预热）top-10 文档顺序一致，项目过滤无跨项目命中。
- 与 2026-10-04 研究报告（同一脚本）的差异是**机器不同**：本机 `json` 5,000×384 从 379.869 升到 590.038、20,000×384 从 1,530.570 升到 2,342.890。不同机器的绝对数字不可直接比，SV09 的 5 倍目标必须**同机同夹具**重测。
- **native 与回退分开**：native 加载能力在本节隔离环境成立（`v0.1.9` + 真实距离计算）；产品项目环境本机没有 native，走 Python/JSON 回退。两者都没有用「安装成功」推定另一端可用。
- 该脚本仍是研究仪器，不是生产性能 gate；本阶段没有把它接进任何 CI 或产品路径。

## 8. 未核实 / 阻塞 / 未做

- **项目环境缺 native**：`--mode gate` 本机必然以 `native-unavailable`（exit 1）拒发。SV03/SV08/SV09 需要在项目环境安装 `retrieval-native` extra 才能做真实 native 验收；未安装前不伪造 native 成功。
- **4 个符号链接删除门**因 Windows 权限被阻塞（见 §4），非产品缺陷。
- **全量套件未在本机复跑**：B14 的 12 failed / 2820 passed 采集于 macOS，不能当本机失败集合。SV09 重新采集并按名称/原因比较。
- **语义质量未评估**：本阶段与内核实验都只证明计算/存储收益，没有证明中文语义检索质量改善；模型选型与真实 Provider 质量评测另排。
- **未改生产行为**：本阶段没有触碰 `backend/story_rag.py`、数据库结构、`pyproject.toml` 或任何产品文件。

## 9. 交接给 SV01

- canonical 指纹 owner 已核实为 `backend/story_canonical.py`；SV01 的 `config_id`/`vector_space_id` 直接复用它。
- 现有 embedding 配置 owner 是 `backend/story_rag.py#_embedding_values` 与 `backend/story_rag.py#get_embedding_settings` 一线，`read_spec` 只能从那里读取，不建第二份配置、不把 key 放进合同。
- 现有分片与词元算法不得改动；`cjk_tokens` 以回调注入后续服务。
- 性能基线同机同夹具，SV09 用同一 `product-baseline.json` 作对照；文件已在 `docs/implementation/sqlite-vec-evaluation/` 入库。

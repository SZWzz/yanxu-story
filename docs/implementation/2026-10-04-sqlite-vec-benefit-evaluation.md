# SQLite + sqlite-vec：收益与接入方式评估

日期：2026-10-04。范围：作者要求进一步研究是否值得接入 sqlite-vec；本轮完成隔离实验，未改产品检索、数据库 schema 或项目依赖。

## 建议

建议纳入下一批检索优化，先采用普通 SQLite BLOB 向量列 + sqlite-vec 原生距离函数；数据规模或交互预算确实需要时，再评估 `vec0`。sqlite-vec 在当前 Python 向量扫描之上的速度和向量空间收益有实测依据；中文语义质量仍需独立验证。

收益判断分两层：**检索计算与向量存储收益大；单本小说的整次 AI 写作体验收益取决于实际检索规模与其他阶段耗时。** 不把内核加速比例称为生成任务加速比例，也不将合成数据结果称为作者项目实测。

蓝图的编辑、采用与必需来源读取继续按既有方案实施，sqlite-vec 不作为 B00–B14 的前置依赖。后续作者已要求详细计划并排期，形成[SV00–SV09 实施计划](../superpowers/plans/2026-10-04-sqlite-vec-retrieval-plan.md)：蓝图 B14 后预计 10–12 个工作日；任务全部待实施，本研究数据不充当生产验收。

## 本机隔离实验

使用 Codex 附带 Python 3.12.14、SQLite 3.53.1，在 `/tmp` 隔离目录安装官方 PyPI 的 `sqlite-vec==0.1.9`，临时 SQLite 数据库由 `TemporaryDirectory` 管理。没有修改项目 Python 环境或 `pyproject.toml`，没有导入 backend app、启动服务、调用 Provider 或读写作者 vault。numpy 仅用于生成确定性随机实验向量，未加入产品依赖。

数据：两个项目，每项目 1k/5k/20k 个片段，384/768 维归一化 float32；所有后端使用相同向量。每篇合成文档 10 个片段，取最佳片段作为文档分数，返回 top-10 文档。一次预热、五次热查询，轮换后端顺序；报告中位数与原始样本，不把五次采样推算为正式 p95。机器未独占，不保证绝对性能在其他设备或冷缓存下相同。

基线从当前 `backend/story_rag.py::_cosine` 通过 AST 提取函数，避免导入有启动副作用的产品模块；其源码 SHA-256 记录在报告中。模拟项目内 SELECT、JSON 解码、float tuple、Python 余弦、文档最佳片段及排序；这不是运行完整 `_dense_search`。

### 普通表原生函数与 vec0 的比较

以下为新增原生函数对照实验的 384 维结果，单位为热查询中位数 ms：

| 当前项目片段数 | JSON + 当前 Python 余弦 | BLOB + Python 余弦 | Python 已缓存向量 | BLOB + sqlite-vec 距离函数 | vec0 KNN |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5,000 | 379.869 | 119.264 | 104.094 | 11.523 | 2.172 |
| 20,000 | 1530.570 | 476.539 | 416.782 | 42.838 | 8.199 |

原生函数方案约快 33–36 倍，vec0 约快 175–187 倍；普通表 BLOB 或已缓存 Python 的较小优化也可达到约 3–4 倍。比例只覆盖此实验内核。

原生函数查询在普通 BLOB 表上先按 `project_id` 限定，计算 `vec_distance_cosine`，按文档 GROUP BY 取最小距离，再取 top-10。vec0 使用项目 partition key，查询 top-100 片段后合并文档；实验固定每篇 10 个片段，top-100 足以取得 top-10 文档。真实文档片段数不固定，不能把该常量直接搬进生产并宣称召回等价。

两个实验场景全部查询与预热结果的 top-10 文档顺序一致。原始报告：[普通表与 vec0 对照](sqlite-vec-evaluation/scalar-comparison.json)。

### 规模、维度及空间

先前四后端实验还覆盖 1k/5k/20k × 384/768 的六种场景：

- 1,000 × 384：JSON/Python **75.027 ms**，vec0 **0.531 ms**；绝对节省约 75 ms。
- 5,000 × 768：JSON/Python **764.385 ms**，vec0 **4.105 ms**。
- 20,000 × 768：JSON/Python **3086.766 ms**，vec0 **16.128 ms**。

六种场景的全部 top-10 文档顺序一致，项目 partition 查询未返回另一项目的行。这是合成查询的隔离检查，不替代 StoryIDE 项目隔离回归。

20k × 384 档，数据库实际含两个项目共 40k 个向量：JSON 表 **348,594,176 bytes**，普通 BLOB 表 **82,501,632 bytes**，vec0 **63,918,080 bytes**。相较 JSON，普通 BLOB 缩小约 76%，vec0 缩小约 82%。这些数据库仅包含向量及极少量定位字段，**不能据此声称整个作品库或备份缩小同样比例**。

原始报告：[六档内核实验](sqlite-vec-evaluation/dense-kernel.json)。报告也记录导入耗时，但不包含向量序列化或模型生成，未验证生产持续写入、并发或重建吞吐。

### 默认本地特征哈希的补充实验

另外提取当前 `cjk_tokens`、`builtin_local_embedding`、`_cosine`，生成 5,000 个约千字的中文合成片段；每片段重复“人物调查古老城堡……”等句子，并有不同 `clue-N` 与 `secret-<digest>`。六个查询使用“人物的星图与秘密 clue-N”。这是所有片段都与查询共享词元的特定场景，不是自然小说查询的命中分布。

包含当前本地共同词元检查、JSON 解码和 Python 余弦的热查询中位数为 **559.147 ms**，vec0 为 **2.208 ms**。五次计时加一次预热中，五次文档顺序完全一致；一次顺序不同，但各排名分数均在 1e-5 容差内。特征哈希有并列或近似并列，不能宣称字节级排序等价。

此实验的 vec0 分支借助“所有片段均通过共同词元检查”的固定数据前提，未实现任意词元过滤。生产必须保留本地哈希的共同词元资格检查，不能以这项速度为理由直接删掉它。词元仅命中少量片段时，当前分支计算的向量较少，收益比例也会不同。

原始报告：[本地哈希补充实验](sqlite-vec-evaluation/local-hash-kernel.json)。未由此评估中文语义质量或断言最常见查询的加速比例。

## 实际收益的解释

1. **CPU 与等待时间。** 原生计算消除了 Python 大量逐维循环；查询不再把整个项目的 JSON 向量解码成 Python 对象。这对已有语义 embedding 的长书、多资料及多次检索有明确价值。
2. **向量空间。** float32 BLOB 显著减少当前 JSON 表示占用。这一收益主要来自表示格式；不用 vec0，普通 BLOB 也能取得大部分空间改善。
3. **架构仍本地。** 不增加独立数据库服务；可以继续使用 SQLite 与现有上下文服务。原生函数与 vec0 是两种不同接法，不必一次完成所有虚拟表迁移。[官方 Python 接入](https://alexgarcia.xyz/sqlite-vec/python.html)、[官方 KNN 查询](https://alexgarcia.xyz/sqlite-vec/features/knn.html)
4. **语义表达能力保持原样。** 相同向量的检索不会让 AI 更懂小说；默认特征哈希仍是特征哈希。换中文语义模型、切片和重排的收益必须分别评测。
5. **总任务时间还取决于其他步骤。** 当前 `ensure_rag_index` 仍会读取/哈希所有 Markdown，并 SELECT 全部已存片段；单换相似度函数不会自动清除这些开销。embedding、词法/关系、重排、片段读取与生成也未包含在计时中。

以当前每片段 1,200 字符、重叠 120 字符估算，百万字正文通常是千级片段量；实际还受章节边界与资料量影响。这是容量估算，不是作者 vault 统计。千级语义内核节省几十到百余毫秒，对数秒的生成任务改善可能有限；万级查询节省约秒级则更容易感知。

## 成本与必须保留的边界

- **打包与解释器。** 本机研究解释器已成功加载扩展；项目 `.venv/bin/python` 仍缺失，没有验证项目部署解释器。PyPI 0.1.9 提供 macOS ARM/x86、Linux ARM/x86 和 Windows x86 wheel，但支持平台仍须安装测试；Python 的 SQLite 扩展加载取决于构建配置。[官方发行文件](https://pypi.org/project/sqlite-vec/)、[Python sqlite3 加载说明](https://docs.python.org/3.12/library/sqlite3.html#sqlite3.Connection.enable_load_extension)
- **版本固定。** sqlite-vec 明确为 pre-v1；采用已验证版本，升级前验证向量格式、过滤与恢复，不跟随文档中的 alpha 自动更新。[官方版本边界](https://github.com/asg017/sqlite-vec)
- **vec0 的过滤与合并。** metadata 支持有限运算符，复杂来源/时点/可见性不能假定都可直接下推。普通表方案更容易复用 SQL 的可用来源集合；两种方案都须在最终入上下文前复核版本与权限。[vec0 官方限制](https://alexgarcia.xyz/sqlite-vec/features/vec0.html)
- **备份与无扩展环境。** 临时库 smoke 验证项目过滤、DELETE 回滚、重开后删除和维度拒绝；未加载扩展时，普通表仍可访问，vec0 的 SELECT 与 `PRAGMA table_info` 报 `no such module: vec0`。当前 `backend/story_backup.py::_scope_snapshot` 用未加载扩展的连接逐表 `PRAGMA table_info`，直接向权威库加入 vec0 需要改这条生命周期接线。普通 BLOB 表不会因缺少距离函数使表本身无法读取，故更适合第一步。此次 VACUUM 试验未报错，不能把所有维护命令都概括为“必然失败”。[生命周期 smoke](sqlite-vec-evaluation/lifecycle-smoke.json)
- **派生身份。** 无论哪种存储，都先补模型/endpoint/维度/预处理/切片 fingerprint 与 generation，修复换模型失效；保持项目范围、取消/失败状态、源修改失效与原子重建。索引不是作者采用记录或正典 owner。

## 推荐实施边界

第一步：保留普通 SQLite 表，存 float32 BLOB，使用 sqlite-vec 的原生 cosine 函数；产品检索 owner 负责有界候选及按文档/片段聚合，现有上下文 owner 负责预算、来源和蓝图必需约束。扩展不可用时有显式状态和 Python BLOB fallback，不影响手工蓝图编辑或作者权威数据。

同时将索引刷新从查询的全量路径中分离，补模型身份与增量失效；否则收益只覆盖部分耗时。新 native adapter/索引职责应放产品检索层，不能进入通用 agent_core 或又建一条上下文流水线。

第二步仅在真实数据及交互预算要求下增加 vec0，验证分区、动态文档聚合、过滤前置与备份/删除/恢复。第一步中位数 11–43 ms 已说明没有必要只为了更大的倍数数字立刻采用所有复杂性。

本轮可复跑的主实验脚本为 [sqlite_vec_benefit_probe.py](../../scripts/sqlite_vec_benefit_probe.py)，需要单独的研究解释器和已安装 numpy/sqlite-vec。主脚本包含五后端对照；本地哈希与生命周期为单独的小型实验，报告记录其条件和观察，不宣称该主脚本能复跑二者。当前产品尚未接入 sqlite-vec；正式实现须在项目环境跑聚焦 RED/GREEN、备份恢复与项目隔离回归。

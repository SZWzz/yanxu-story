# StoryIDE 向量检索与数据库选型研究

日期：2026-10-04。状态：研究建议，未获数据库迁移或模型调用实施指令。

后续专项：[sqlite-vec 收益实测](2026-10-04-sqlite-vec-benefit-evaluation.md)已在临时合成库比较原生距离函数、vec0 与 Python 路径，建议优先普通 SQLite BLOB + 原生函数。本文“未测量”描述保留为初轮研究边界；后续实验条件、数值与未验证项以专项记录为准。

## 结论

建议增强语义检索，但现阶段不引入独立向量数据库作为必需运行组件。保留 SQLite 与 Markdown 的既有数据合同；先补检索质量、索引一致性及增量更新，再按实际规模测量决定是否增加嵌入式检索后端。若确实需要替换 Python 扫描，优先验证 sqlite-vec；若需要 ANN，再比较 LanceDB OSS、Qdrant Edge 等嵌入式方案。服务式 Qdrant 留给实际出现的共享服务、并发或运维需求。

向量数据库不应成为[蓝图统一实施方案](../superpowers/plans/2026-10-04-blueprint-workflow-integration-plan.md)的前置依赖。全书及当前章节的采用版本、章节目标、作者指定来源必须按身份和版本直接读取；检索负责发现补充参考。已有默认配置不足以证明真实中文语义召回质量。

本结论基于当前源码静态研究与官方文档。没有读取真实 vault、测量实际项目片段量、安装选型依赖或调用真实 embedding/reranker；没有给出实测速度、质量或容量结论。

## 当前已经具备什么

通过 CodeGraph 读取当前磁盘源码，主要锚点如下：

| 当前能力 | 源码锚点 | 观察 |
| --- | --- | --- |
| 项目内片段/向量存储 | `backend/story_rag.py::_ensure_rag_index_table` | `story_rag_chunks` 已存 `project_id/path/chunk_index/content_hash/text/embedding_json/embedding_provider`；项目与路径有普通索引 |
| 本地 embedding | `backend/story_rag.py::builtin_local_embedding` | 默认 `storyide-local-hash-384`，对字符/词元做特征哈希并归一化，源码明确不是预训练语言模型 |
| 中文词元 | `backend/story_rag.py::cjk_tokens` | 包含连续中文片段、双字片段和单字；默认本地向量分支还要求存在共同词元 |
| 外部 embedding 接口 | `backend/story_rag.py::_embed_texts` | 已支持 `openai-compatible`；可沿用现有接口接入经评测的中文语义模型，不需先换数据库 |
| 混合检索 | `backend/story_rag.py::_hybrid_note_retrieval` | 已融合词法、向量、图关系，再进入 rerank；保留现有能力，不重建另一套流水线 |
| rerank | `backend/story_rag.py::_rerank_candidates` | 本地默认是融合分数、词元重合及短语匹配的规则；另有远端接口，本地默认也不能当作语义重排模型 |
| 上下文组装 | `backend/context_builder.py::build_context` | 已有来源选择、预算及上下文 manifest；新检索后端应提供候选，继续由现有上下文服务裁决 |

## 比换数据库更先要处理的缺口

1. **语义质量。** “他开始怀疑同伴”与“信任出现裂缝”可能没有相同关键词。特征哈希无法可靠承担这类召回；数据库负责存储和检索向量，表达能力来自 embedding 模型及切片方式。保留姓名、别名、道具、地点和原文精确匹配，再加入经过小说语料评测的语义召回。
2. **查询时全量刷新。** `backend/story_rag.py::ensure_rag_index` 每次调用 `_note_chunks`，递归读取项目内 Markdown 并重新计算文件哈希；`backend/story_rag.py::_dense_search` 每次查询先刷新索引，再读取当前项目全部向量，解析 JSON 并逐条由 Python 计算余弦。这里存在随项目增长增加的工作量，但本轮未测量实际瓶颈或耗时。
3. **embedding 身份不完整。** `ensure_rag_index` 的失效条件比较内容哈希与 provider 名称，没有比较同 provider 下的 model/base_url/维度或预处理版本；`backend/story_rag.py::update_embedding_settings` 保存设置但没有同步使旧索引失效。静态上存在换模型继续使用旧向量的风险，须先写回归测试核实并修复。不能把来自不同向量空间的向量混算。
4. **片段身份与来源版本。** `_dense_search` 每个路径只保留一个最佳 chunk；长章节可能有多个相关证据。新检索应保留片段定位、源内容哈希、采用版本及可引用区间；摘要、旧稿、提案与已采用来源不能混为同类。
5. **索引更新与恢复。** 未来可在保存/采用后记录增量失效，后台刷新；仍须处理外部 Markdown 编辑、重命名、删除和重建。刷新发布应原子切换 generation，查询不能混用旧新模型；索引落后、embedding 不可用、取消和失败要显式呈现。

以上是待验证与待实施建议，不是本轮修复记录。既有 `tests/test_story_rag_invalidation.py` 等用例不因文件存在而被视为覆盖了上述全部情形。

## 蓝图与检索的关系

建议沿用现有上下文组装 owner，以两类来源构成一次任务的来源清单：

| 内容 | 进入任务的方式 | 向量的职责 |
| --- | --- | --- |
| 已采用全书蓝图、当前章节蓝图、章节目标 | 按 project/身份/采用版本读取并冻结，显式预算 | 不决定是否包含；超预算按合同处理，不能因相似度低而漏掉 |
| 作者指定的提纲、候选正文、参考来源 | 按明确 locator/version/hash 校验后读取 | 不用近似匹配替代作者选定身份 |
| 人物关系、世界规则、事件与认知 | 按结构化关联、时点和可见性查询，必要时补充检索 | 可帮助发现候选，不能取代认知、时序或正典判定 |
| 历史正文、伏笔、类似场景、参考笔记 | 关键词 + 语义 + 关系召回，重排并裁剪 | 最适合语义检索；结果须能回到原文核对 |
| 未采用 AI 提案、作者草稿、旧版蓝图 | 默认保持各自状态；作者显式选择后才进入对应任务 | 命中不能自动升级成当前采用约束或既定事实 |

查询和索引必须遵守 `project_id` 与来源范围；人物/读者可见性和故事时点由产品服务判断。不能先无范围取 top-k，再依靠简单过滤维持召回质量。若采用远端 embedding，建索引的原文发送范围也需要遵守作者的来源/数据发送合同，而不只过滤最终命中结果。

向量与摘要均是可重建派生索引。蓝图采用历史、作者正文与引用依据继续留在各自权威 owner；清理/备份/恢复后索引丢失只能影响参考发现，不能损失作品或采用记录。语义模型不可用时可明确退化到词法/关系检索，手工蓝图编辑仍可用。

## 选型比较

| 方案 | 与 StoryIDE 的适配判断 | 本轮建议 |
| --- | --- | --- |
| 当前 SQLite + Python 扫描 | 已存在、无需新依赖；全量文件扫描及 JSON 向量计算需要测量 | 先补模型身份、增量更新和评测基线 |
| SQLite + sqlite-vec | 向量与普通 SQLite 表可在同一数据库中维护；无需独立服务，有 metadata/partition 支持。依然引入原生扩展和打包验证；项目明确为 pre-v1 | 需要本地加速时优先小范围验证；按精确 KNN 方案评估，不能承诺 HNSW/ANN 或未测量速度 |
| LanceDB OSS | 嵌入式检索库，参考项目采用该路线有合理性；引入 Lance 存储与额外依赖，需处理 SQLite 权威来源与派生索引的跨存储一致性 | ANN/资料规模需求成立后列入对照实验；不因参考项目使用而直接迁移 |
| Qdrant Edge | 当前官方已有进程内嵌入式引擎，支持 HNSW；仍处 beta，优化要手工调用且同步执行，另有存储与生命周期合同 | 本地 ANN 候选，单独验证平台包、阻塞优化及恢复；不能用旧印象认为 Qdrant 只能起服务 |
| Qdrant Server | HNSW 与 payload 索引可服务带过滤的向量搜索；新增服务进程、生命周期与运维工作 | 实际出现共享检索服务、较大并发或嵌入式方案不满足预算后再评估 |
| SQLite Vec1 | SQLite 官方站点已有 ANN 扩展，使用 IVFADC/OPQ；当前文档仍明确测试不足，partition keys 在路线图中 | 关注后续验证，不作为当前默认依赖；“SQLite 不能做 ANN”也不成立 |

上述适配优先级是基于本项目架构的判断，未做跨产品性能排名。

sqlite-vec 的 metadata 条件只支持部分比较运算，partition keys 也不适合按每个微小章节过度拆分；产品的复杂可见性规则不能假设直接下推就完整。实现前须验证过滤与 top-k 的正确组合。[官方 vec0 文档](https://alexgarcia.xyz/sqlite-vec/features/vec0.html)

词法索引可进一步评估 SQLite FTS5，但中文不能直接照搬默认英语分词配置；trigram 的全文查询不匹配少于三个 Unicode 字符的片段，“示例人物”这类双字人名须保留专门的姓名/别名或中文词元路径。[SQLite FTS5 文档](https://www.sqlite.org/fts5.html)

## 建议的实施顺序与决策门

1. **完成蓝图主线。** 保持 B00–B14 的作者编辑、提案、采用及来源合同，先保证明确约束进入生成/审稿/修稿。
2. **建立小说检索评测。** 固定测试资料与作者标注查询，覆盖双字姓名/别名、同义改写、伏笔原文、否定与回忆、长章多处证据、同名不同项目、计划与已发生、故事时点和不可见来源。将真实语义模型质量与无模型确定性合同分开验证。
3. **修复一致性并优化索引刷新。** 增加完整 embedding fingerprint 与索引 generation，按源修改增量更新；覆盖重命名/删除、外部编辑、换模型、失败与中断恢复。通过后再比较存储后端，避免把模型或索引错误归因到数据库。
4. **受控后端实验。** 在临时 vault 用 1k/10k/50k 片段和实际维度测试当前实现与 sqlite-vec；确有 ANN 需求再加入 LanceDB OSS/Qdrant Edge。这些是实验档位，不是产品切换阈值。
5. **按证据选择。** 记录冷/热查询 p50/p95、文件扫描/embedding/相似度/重排的分段耗时、内存和磁盘、增量保存代价、重建及打包成本。用同一模型/向量/过滤范围比较数据库；用同一查询/标注比较语义模型。Recall@K/nDCG 之外，要求跨项目/不可见来源泄露为零，必需蓝图不被遗漏，模型切换无混算、来源可定位。

只有稳定索引下的查询仍不满足协商的交互预算，才有证据升级检索后端；只有质量提高且分发/恢复成本可接受，才有证据将语义模型作为推荐配置。本轮未设定或验证新性能 gate。

未来实现若需要独立索引仓储/后端适配，应在产品检索层设单一 owner；不把新原生库接入通用 agent_core，也不建立第二套上下文流水线。蓝图采用语义与索引更新保持各自职责，通过既有产品服务接线。

## 官方资料与验证边界

资料核对日期为 2026-10-04；使用官方文档/仓库，未采纳厂商示例速度作为 StoryIDE 实测。

- [sqlite-vec 官方仓库：原生扩展、格式与 pre-v1 提示](https://github.com/asg017/sqlite-vec)
- [sqlite-vec KNN 查询](https://alexgarcia.xyz/sqlite-vec/features/knn.html)及[ANN 跟踪事项](https://github.com/asg017/sqlite-vec/issues/25)（本次读取仍为 Open；不预承诺 ANN）
- [LanceDB 官方仓库：嵌入式 OSS 与 Lance 格式](https://github.com/lancedb/lancedb)
- [Qdrant 索引与过滤](https://qdrant.tech/documentation/manage-data/indexing/)
- [Qdrant Edge 概述：当前 beta](https://qdrant.tech/documentation/edge/)及[Edge/Server 对照：手工优化、HNSW 和生命周期差异](https://qdrant.tech/documentation/edge/edge-vs-qdrant-cluster/)
- [qdrant-client local mode](https://github.com/qdrant/qdrant-client)与 Qdrant Edge 是不同接入方式；不可将用于原型/测试的 client local mode 当成 Server/Edge 的性能证明。
- [SQLite Vec1 当前说明与测试不足的路线图](https://sqlite.org/vec1/doc/trunk/doc/vec1.md)

项目 Python venv 缺失，上一轮 `.venv/bin/python` 返回 `zsh:1: no such file or directory: .venv/bin/python`；本轮没有运行 Python 回归、RAG 性能或真实语义质量评测。文档交付及静态检查记录见开发档案 DEV-20261004-040。

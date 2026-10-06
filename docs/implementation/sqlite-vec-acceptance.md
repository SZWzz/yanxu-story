# SQLite + sqlite-vec 检索优化：验收记录（SV09）

更新：2026-10-05，包含作者批准的[性能跟进](../superpowers/plans/2026-10-05-sqlite-vec-performance-followup.md)。当前读数来自最终代码的原六档生产门；优化前报告保留为 [production-gate-before-followup.json](sqlite-vec-evaluation/production-gate-before-followup.json)，历史全项目验证仍见 DEV-20261005-012。

## 1. 当前结论

**绝对 p95 预算仍未通过**：5k×384 p95 **70.3 ms**（≤50），20k×768 **234.8 ms**（≤150）。原命令退出码 **1**，`gate-failed`，violations=2。报告：[production-gate.json](sqlite-vec-evaluation/production-gate.json)。未改夹具、预算、查询资格、采样数或每查询对账契约。

| 档 | 优化前 p95 ms | 当前 p95 ms | 原预算 ms |
| --- | ---: | ---: | ---: |
| 5000×384 | 299.3 | 70.3 | ≤50 |
| 20000×768 | 1187.3 | 234.8 | ≤150 |

六档均实际走sqlite-vec；正确性5/5，暖正文读取=10、重嵌=0。相对保存的同机SV00基线，5k以上dense中位数加速 **25.09×–42.38×**（目标≥5×）。原性能缺口的扫描主因已消除，但性能门是否通过以本节结果为准。

## 2. 环境与测量条件

Windows x86_64，项目 `.venv/Scripts/python.exe` Python3.12.14、SQLite3.53.1、sqlite-vec0.1.9。六档1k/5k/20k×384/768，seed=20261004，每篇10片段，切片1200/120，limit=10，3预热+30采样。基线来自 [product-baseline.json](sqlite-vec-evaluation/product-baseline.json)，本轮未重采SV00基线。

全部使用合成临时vault与受控embedding stub，保留真实生产builtin-local词元资格过滤；无Provider网络、无live vault。六档fixture digest与优化前及SV00基线逐项一致，conditions与优化前一致。

```powershell
.venv/Scripts/python.exe scripts/sqlite_vec_retrieval_gate.py --mode gate --baseline docs/implementation/sqlite-vec-evaluation/product-baseline.json --out docs/implementation/sqlite-vec-evaluation/production-gate.json
```

## 3. 当前生产路径读数

单位ms。原始30个dense/context采样保留于JSON，不删慢样本。

| 片段数 | 维度 | dense中位数 | dense p95 | 相对SV00基线 | cold建索引 | context中位数 | 暖读/重嵌 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1,000 | 384 | 32.3 | 35.5 | 10.81× | 2151.3 | 337.6 | 10 /0 |
| 5,000 | 384 | 65.2 | 70.3 | 25.09× | 12206.2 | 1146.6 | 10 /0 |
| 20,000 | 384 | 195.5 | 204.2 | 33.61× | 50362.8 | 4045.5 | 10 /0 |
| 1,000 | 768 | 32.6 | 38.8 | 14.27× | 2245.4 | 333.3 | 10 /0 |
| 5,000 | 768 | 69.8 | 72.4 | 32.53× | 10270.0 | 1137.4 | 10 /0 |
| 20,000 | 768 | 216.0 | 234.8 | 42.38× | 49182.4 | 4065.2 | 10 /0 |

context仍包含既有词法/图谱/重排路径；它的正文读取与dense只读命中片段属于不同测量，不混称为dense预算。空间数据以报告index_bytes/vector_bytes/token_rows/document_rows为准；本轮没有新增数据库索引或schema。

### 3.1 阶段归因与实现边界

实现：一次scandir收集本次完整manifest与stat，dense入口和reconcile共用；新查询重新扫描。普通文件继承已实际解析目录的边界，链接/junction/reparse目标仍解析校验，变动来源读取前重检。局部扫描失败显式记录并保护未观察历史子树，不进本次候选；保留原Path排序与inline顺序。native scored CTE以`LIMIT -1 OFFSET 0`阻止展开，每合格片段一次距离，不截断候选。

诊断两档3预热+30采样，同一真实查询的独占阶段如下；含观察器开销，不能替代生产p95门。

| 档 | scan | reconcile其余 | 候选SQL | dense中位数 | 诊断p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5000×384 | 1.151 | 11.880 | 37.866 | 65.055 | 66.828 |
| 20000×768 | 3.846 | 17.670 | 177.667 | 217.042 | 226.097 |

每样本入口scan=1、reconcile内scan=0、prepare=2、snippet_read=10、暖重嵌=0、无深对账；60样本最大逐样本计时对账误差0。证据：[最终breakdown](sqlite-vec-evaluation/perf-breakdown-after-followup.json)、[最终overhead](sqlite-vec-evaluation/perf-overhead-after-followup.json)、[性能缺口与实验](sqlite-vec-perf-gap.md)。

剩余主要阶段为完整资格候选SQL。倒排词元集合、q-first、paths-first、64MiB连接缓存与额外covering index均做了相同候选/结果对照，未显示稳定收益，未采用。不能把查询总开销归给单个join、窗口或距离函数，也不能宣称取消当次对账必可达标。

## 4. 正确性与回归

生产探针5/5：本地零共同词元拒绝、排除最高分来源、长章不挤掉第二篇、同名文件项目隔离、快照后正文变更不答旧引用。完整候选/片段胜者/并列顺序、remote None与空集、坏向量、刷新/发布/备份/删除状态由相关回归覆盖。

最终代码综合回归（全rag、ai_jobs_rag、gate、context connection/router、诊断、bootstrap、索引生命周期、编码守卫）**254 passed**（49.44s），强制native且vaultguard clean。排序收敛时另有49项聚焦通过，不相加为不重叠测试数。独立静态审查闭合4项扫描错误处理与排序疑点。

文档锚点检查exit0：2908条中813 OK、419无从判断、1676上游不可核对，后两类不算通过。`git diff --check` exit0；8个本轮Python文件AST/空白检查通过，9份跟进/实验报告净化检查通过；最终源码/夹具/conditions一致性核验通过。

机器可读汇总：[followup-verification.json](sqlite-vec-evaluation/followup-verification.json)，包含最终源码/报告digest、254项回归与原门失败明细。

`tests/test_release_paths.py`完整附加检查此前29 passed/1 failed：Dockerfile COPY守卫列出8个既有未纳管产品文件，未通过暂存来改绿。未复跑全量后端/前端/浏览器；DEV-012中的24 failed/2963 passed/12 skipped等是历史全项目读数，不作为本轮证明。

## 5. 仍未验证或未完成

- 绝对p95门：按§1实际结果，失败项继续开放，不改预算换绿。
- Linux/macOS实跑、构建wheel后新venv安装、真实Provider与中文语义质量未验证。
- context词法全文读取、token表约80万行的维护成本未在本轮改造。
- 生产schema/API、向量身份、来源资格和每查询metadata/300秒深对账契约保持。
- 全部WIP未暂存、未提交、未推送；保留同期其他修改。

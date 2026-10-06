# SQLite + sqlite-vec：性能缺口与跟进证据

更新：2026-10-05。原目标：暖native dense p95 5k×384≤50ms、20k×768≤150ms。当前生产门**仍未通过**，5k×384 p95 **70.3 ms**（≤50），20k×768 **234.8 ms**（≤150）；详见[验收](sqlite-vec-acceptance.md)与[production-gate](sqlite-vec-evaluation/production-gate.json)。

## 1. 已实施与剩余瓶颈

本轮消除了每查询两次完整遍历与逐文件重复resolve/stat：一次scandir快照只用于当前查询，reconcile复用；每次新查询仍做metadata对账。保留安全边界、完整manifest/coverage、项目隔离、删除/rename/编辑检测、inline预算、300秒后续查询触发深对账、命中hash复核。

native score屏障使每合格片段只调用一次距离。调用减半有测试证据，但不等于SQL延迟减半，不能宣称该项贡献了未经隔离的收益。

剩余主要独占阶段为候选SQL。当前20k SQL中位数仍约178ms，包含全部资格过滤、距离与窗口排序；这些子项未逐一隔离。扫描优化已明显改善整体，**不能据此写预算已达**，也不能推断取消metadata对账即可达。

## 2. 固定复现条件与命令

项目venv Python3.12.14 / SQLite3.53.1 / sqlite-vec0.1.9 / Windows x86_64；合成系统临时vault、受控stub、无网络/live vault。顺序运行，禁止并行性能采集或测试负载。

```powershell
.venv/Scripts/python.exe scripts/sqlite_vec_perf_breakdown.py --out docs/implementation/sqlite-vec-evaluation/perf-breakdown-after-followup.json
.venv/Scripts/python.exe scripts/sqlite_vec_perf_overhead.py --out docs/implementation/sqlite-vec-evaluation/perf-overhead-after-followup.json
.venv/Scripts/python.exe scripts/sqlite_vec_retrieval_gate.py --mode gate --baseline docs/implementation/sqlite-vec-evaluation/product-baseline.json --out docs/implementation/sqlite-vec-evaluation/production-gate.json
```

生产门固定六档、3预热+30采样；breakdown固定两档各30采样；overhead固定20k×768的5采样。所有fixture/query/token guard/limit与原门相同。独占嵌套阶段逐样本相加才等于总时间，各阶段中位数/p95不能相加。源码/fixture digest、逐样本调用与慢样本全部保留。

## 3. 最终阶段测量

单位ms，独占阶段中位数。

| 档 | scan | reconcile其余 | 候选SQL | dense中位数 | 诊断p95 |
| --- | ---: | ---: | ---: | ---: | ---: |
| 5000×384 | 1.151 | 11.880 | 37.866 | 65.055 | 66.828 |
| 20000×768 | 3.846 | 17.670 | 177.667 | 217.042 | 226.097 |

优化前修正口径诊断：[perf-breakdown.json](sqlite-vec-evaluation/perf-breakdown.json)，5k两次walk为130.536+130.094ms，20k为502.231+500.882ms；总中位数341.948/1263.233ms。最终[breakdown](sqlite-vec-evaluation/perf-breakdown-after-followup.json)每样本scan=1、二次scan=0、prepare=2、snippet=10、重嵌=0、无深对账，最大计时对账误差0。生产前后p95如下，与诊断分开读：

| 档 | 优化前生产p95 ms | 当前生产p95 ms | 原预算 ms |
| --- | ---: | ---: | ---: |
| 5000×384 | 299.3 | 70.3 | ≤50 |
| 20000×768 | 1187.3 | 234.8 | ≤150 |

[最终overhead](sqlite-vec-evaluation/perf-overhead-after-followup.json)：新连接prepare中位数 **1.962ms**，真正两条temp DDL **0.073ms**，空allowlist整次query **95.052ms**。空集合总耗时不是DDL成本。

## 4. 等价SQL实验：未采用的候选

小稀疏库token倒排改写VM步数367174→17591，结果相同；真实生产夹具全部20k候选时却回退。所有生产对照同一库、相同blob/paths/tokens/limit、3暖+5采样、完整10行相同，不关token过滤、不缩allowlist。

| 候选 | 实测与结论 |
| --- | --- |
| tuple-IN词元集合 | 标准新连接旧177.270ms vs204.824ms，反慢，不采用 |
| q-first相关EXISTS | 183.626ms，无收益，不采用 |
| paths-first/t-first | 新连接164.829ms，复用连接反慢，收益不稳定，不采用 |
| 64MiB缓存 | 旧SQL198.367ms，无收益，不采用 |
| 额外covering index | 有效先测原再建index对照176.666→182.989ms；新增87.9MiB/+25.7%，建造1.157秒，不采用 |

证据：[token-query-comparison](sqlite-vec-evaluation/token-query-comparison.json)、[covering-query-comparison](sqlite-vec-evaluation/covering-query-comparison.json)。初轮cover对照错误地先建index，原SQL也自动走cover，标[invalid-baseline](sqlite-vec-evaluation/covering-query-comparison-initial-invalid-baseline.json)，不作为收益证据。报告保留可复现脚本字节与计划；脚本工作副本在`.scratch/`。

中间阶段报告：[scan/score](sqlite-vec-evaluation/perf-breakdown-scan-score-stage.json)、[被撤回的token改写](sqlite-vec-evaluation/perf-breakdown-token-stage.json)、[排序收敛前](sqlite-vec-evaluation/perf-breakdown-sort-stage.json)。它们对应历史源码digest，不是当前运行时证明。最终运行时SQL只保留旧correlated EXISTS与score fence；无schema/index/API扩展。

## 5. 回归、边界与下一步

最终代码全rag及受影响生命周期/API/bootstrap/诊断/编码综合254 passed；排序收敛过程另49聚焦passed，强制native、vaultguard clean。文件扫描失败/目录stat失败保护未观察子树，非法/循环链接逐项拒绝，扫描后换external junction不读/不嵌外部正文；输出沿用原Path排序，快照绑定root，不跨查询缓存。

- 原性能门必须exit0且violations为空才可勾预算完成；正确性5项与暖读/重嵌保持。
- 不改fixture/seed/stub/样本/资格，不删慢样本，不用阶段中位数代替p95。
- 剩余SQL需新的实测假设，不能把join/距离/词元/窗口的总成本拆成推断数字。vec0/ANN或来源可见时限变更另立设计，不能夹带候选截断。
- 取消每查询对账仍属契约变更；本轮未做，也未证明是必要或充分条件。
- Linux/macOS、安装wheel与语义质量仍未验收；全部改动未提交。

旧诊断已更正（DEV-013）：28.7/128.3ms是关闭生产词元过滤后的整次query_dense，不是独立SQL；snippets包含另一查询，35.2ms是空allowlist总成本；allowlist缩成一篇也改变打分向量数；遗漏第二walk/prepare与中位数相加推p95的结论全部撤回。当前证据不再使用这些推算。

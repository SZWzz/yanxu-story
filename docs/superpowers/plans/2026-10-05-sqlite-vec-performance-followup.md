# SQLite-vec 性能缺口跟进计划

> 实施方式：本会话按 test-driven-development 执行；独立 SQL 任务与最终评审使用 subagent-driven-development。作者已批准一次扫描、metadata 复用和等价 SQL 优化。当前索引实现全部未提交，原地保留同期 WIP，不提交、不推送。

**Goal:** 降低每查询文件访问与 native SQL 开销，以原生产 gate 验证收益和剩余缺口。

**Architecture:** 每次查询仍生成完整、经过路径安全验证的文件 metadata 清单；完整清单与本次授权集合分离，并交给 reconcile 复用。SQL 保持所有资格、最佳片段和排序合同，只采用经调用次数/结果等价和性能验证的变体。

**Tech Stack:** 项目 Python 3.12 venv、标准库、SQLite、可选 sqlite-vec 0.1.9。

## 不变量

- 查询当次仍检测外部新增/修改/删除/rename，无跨查询 manifest 缓存；保持首次/显式/周期深度对账。
- 拒绝隐藏来源、符号链接/junction 越界；保留现有合法链接的资格。清单和授权集分开，coverage 分母是完整清单。
- 远端只嵌本次授权来源；普通保存不请求 embedding；命中正文真实 hash 复核不变。
- 项目/root/config/generation/ready/content_hash/词元资格、每篇精确最佳片段、同分 chunk_index/path 排序不变，无候选截断。
- 不改原 seed、fixture、维度/片段档、采样和预算；不运行真实 Provider、不写 live vault。
- 性能采集独占执行；RED/GREEN 与实际数字写 docs/DEVELOPMENT.md，计划不记进度流水账。

## Task 1 — 同次扫描与 metadata 复用

Files: backend/story_rag_index_service.py、backend/story_rag.py、tests/test_story_rag_scan.py；诊断适配在 scripts/sqlite_vec_perf_breakdown.py、tests/test_sqlite_vec_perf_diagnostics.py。

接口：新增 scan_notes(root) 返回绑定 resolved root 的本次路径/metadata 清单；walk_notes(root) 继续提供 list[str] 兼容接口。ensure_rag_index、ensure_current、_reconcile 增加内部可选 snapshot 参数，直接调用仍自行扫描。

1. 写真实小库的失败测试：一次 dense 调用只有一次目录扫描、reconcile 不二次 stat；每次查询重新发现外部修改/rename/delete；授权范围不改变完整清单；拒绝跨 root 清单与链接逃逸。
2. 运行项目 venv 的扫描测试，确认因重复扫描/缺少复用失败；先运行既有增量/native/parity 作为本轮基线。
3. 最小实施：一次扫描收集路径和 size/mtime_ns/ctime_ns；scandir 对普通条目复用 metadata，实际解析目录/链接边界，不以字符串前缀替代 resolve。异常仍显式反馈覆盖缺口，兼容空/缺失根。
4. 运行扫描、增量、parity、索引 job/API、connection scope/备份相关 suite；以 vaultguard 隔离真库。

## Task 2 — 等价 SQL 算分优化

Files: backend/story_rag_index_repository.py、tests/test_story_rag_sql_performance.py；不变更 schema/生命周期/API。

接口：query_dense 的 allowed_paths/query_tokens/generation/space/limit/backend 形状保持不变；诊断始终观察实际使用的候选 SQL。

1. 以可计数的 SQLite 距离函数证明当前合格片段是否重复算分，测试输出须同时覆盖同分与片段/文档资格。
2. 若发现重复求值，写“每合格片段一次”的 RED，最小改为物化本次 score 集合，再跑 repository/native/parity GREEN。
3. 独立验证词元索引驱动候选集合与现有 EXISTS 的等价性、执行计划与成本；只有收益明确才采用。不给 temp DDL/allowlist 差值分配未经测量的收益。
4. 保留长文档、隐藏最高分、无共同词元、空集、remote query_tokens=None、坏向量、项目隔离及排序测试。

## Task 3 — 原门验收与交接

Files: docs/implementation/sqlite-vec-evaluation/、sqlite-vec-perf-gap.md、sqlite-vec-acceptance.md、sqlite-vec-handoff.md、docs/DEVELOPMENT.md。

1. 与 Task 1/2 代码快照逐项评审；确认全部观察器适配实际入口，原 warm 来源/hash/coverage 性质保持。
2. 顺序重采两档独占阶段与 overhead，把前后报告分开保存；验证源码 digest、夹具 digest、逐样本对账。
3. 完整生产 gate：`.venv/Scripts/python.exe scripts/sqlite_vec_retrieval_gate.py --mode gate --baseline docs/implementation/sqlite-vec-evaluation/product-baseline.json --out docs/implementation/sqlite-vec-evaluation/production-gate.json`。固定六档、3预热+30采样；不得为非0改 fixture/删慢样本。
4. 受影响 suites（强制native+vaultguard）、bootstrap门、docs_anchor_check 与 git diff --check；环境失败保留精确错误。纯后端检索改动无需重复前端构建。
5. 同步当前生产读数与旧证据入口。预算若仍失败，明确报告仍未达标及下一瓶颈，不放宽对账契约或预算；保留作者全部 WIP。

# H50-14（部分）：常设门在 0.5.0a1 上的真实结果

| 门 | 命令 | 退出码 | 结论 |
| --- | --- | --- | --- |
| core-only 多轮任务演示 | `.venv/bin/python scripts/p10_core_only_demo.py` | **0** | 通过。`model_calls: 3`、工具步 `read_file`/`list_directory`、`final_stop_reason: stop`、`pydantic_ai_imported: false`、`agent_harness_imported: false`、`subprocess_spawns: []`；可见工具 29 个、novel 工具为空 |
| 安装/启动证明 | `.venv/bin/python scripts/p10_install_start_proof.py` | 1 | **环境前提不成立**（非产品缺陷）：脚本要求"所有发行模块源码均已纳入 Git 索引 + 干净工作树"，本树有 215+ 未跟踪文件，故拒绝出证 |
| 上游参考样本校验 | `.venv/bin/python scripts/p01_vendor_reference.py --verify` | 1 | **既有缺口**：`vendor/` 下只有 `harness`，p01 的 `LICENSE`/`upstream/packages/**` 样本在本工作树里不存在（`缺失` 列表 12 条）。与本次 0.5.0a1 升级无关，也不在 H50 范围内 |

## 判读

- core-only 演示是本次升级后"引擎不依赖 pydantic_ai / agent-harness / 子进程"的直接证据；
- 另外两条要给出**可出证的条件**才能算通过：安装证明需要干净工作树（本轮按要求不动用户未提交内容，因此阻塞记录在案）；
  p01 参考样本缺失属于重建基线的既有状态（样本从未进本树），需要单独任务决定是恢复样本还是撤掉这条门。

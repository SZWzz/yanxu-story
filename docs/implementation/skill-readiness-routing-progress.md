# 技能可用性、授权说明与首批读取路由进度

实施方案：[SR00–SR05](../superpowers/plans/2026-10-18-skill-readiness-routing-luna-plan.md)。逐项结论：[SR-AC01–24](skill-readiness-routing-acceptance.md)。定量证据：[基线](skill-readiness-routing/baseline.json)、[资源对账](skill-readiness-routing/skills-reconciliation.json)、[授权矩阵](skill-readiness-routing/authorization-matrix-sr05.json)、[小窗口读取](skill-readiness-routing/small-window-readiness.json)、[AgentService E2E](skill-readiness-routing/agent-service-e2e.json)、[干净安装证明](skill-readiness-routing/skill-package-install-proof.json)、[全量 Python 门禁](skill-readiness-routing/python-validation.json)、[工作树保护核对](skill-readiness-routing/working-tree-preservation.json)。

## 结论

反馈 1–3 的实现已完成，未改授权判定政策、stage/write 合同、Harness wheel 或用户的 UI/SA 工作。内置技能依赖现在依据宿主过滤后的部署可用工具，而非当前模型批次；模式授权说明从实际工具定义和授权判定派生；小窗口按当前明确读取任务的必需能力与依赖优先装载。

最小关系读取链在 12k 窗口实测为 3,588 / 3,600 schema tokens；正文、关系读取工具都在首批，0 次能力发现、0 写工具。包含实际系统消息与工具定义的请求估算为 10,585 / 12,000。10k 窗口下关系组被明确标记为 `capacity_limit`，完整请求估算仍为 9,563 / 10,000。四种人物关系问法在 12k 下均通过；时间顺序和伏笔读取也在 16k 下通过。

## 阶段记录

| 阶段 | 状态 | 结果与证据 |
| --- | --- | --- |
| SR00 基线 | 完成 | 操作开始时为 `main` / `bcec821e51ea2471be5c8a2817574012471c8d8a`，312 条已有脏路径；Harness 0.2.0a1 wheel 与 pin 相同。逐路径快照见 [baseline.json](skill-readiness-routing/baseline.json)。 |
| SR01 资源 | 完成 | 从固定 `f8145f3cb3780e484b340a8cc25170dfe662af27` 按路径取回 15 个技能、85 个来源文件；逐文件哈希和保留的两项当前差异见 [skills-reconciliation.json](skill-readiness-routing/skills-reconciliation.json)。离线 webnovel 测试 22 passed；临时 wheel 安装 15/15 技能可列出、可加载，见 [package proof](skill-readiness-routing/skill-package-install-proof.json)。 |
| SR02 资格与正文链 | 完成 | `available_tool_names` 保持当前批次含义，新增的部署可用集合经宿主过滤、序列化及恢复保守处理；读正文指导不要求正文写授权。资格回归 6 项和 AgentService E2E 4 项通过。 |
| SR03 授权说明 | 完成 | ask/auto/full 对 115 个工具的 `allowed`、`requires_user_approval`、`reason` 全部与 SR00 相同；四个定义元数据变化另列在 [SR05 矩阵](skill-readiness-routing/authorization-matrix-sr05.json)，没有权限决策差异。 |
| SR04 首批与发现 | 完成 | 必需读取能力及其依赖先于可选组；不增加 schema 预算。12k/10k 和实际完整请求结果见 [small-window-readiness.json](skill-readiness-routing/small-window-readiness.json)。AgentService 实测 1 次作者输入、2 次模型请求、2 次只读工具执行、0 次发现、0 次审批。 |
| SR05 联合验收 | 部分 | `tests/agent_runtime`：1206 passed / 1 skipped；三组 R-SA/真实调用后退出探针：8 passed；资格/首批/重试聚焦复验：57 passed；webnovel：22 passed；前端 typecheck/build 通过，前端单测 1637 passed / 21 failed（与 UI 恢复记录逐名一致）；浏览器子集 8 passed / 8 failed。全量 Python 复跑：4780 passed / 38 failed / 19 skipped / 1 deselected；工具契约预期和失败后重试保留暴露清单两项已修复，失败 node 与 VaultGuard 报告见[全量证据](skill-readiness-routing/python-validation.json)。 |

## 当前门禁限制

方案聚焦命令上次结果中的两个失败位于 `tests/test_agent_rebuild.py`：一个事件顺序断言没有包含 `context_dispatched`，另一个 HTTP 测试在响应仍排队时读到 `turn: null`。未改该文件。另发现 Provider 失败后的显式重试会丢失工具暴露清单，现已在续跑 checkpoint 中保留；原“不重复暂存实体”集成回归通过。工具契约 golden 已与当前宿主上下文对齐并通过。全量 Python 复跑仍有 38 个失败，名单见[全量证据](skill-readiness-routing/python-validation.json)；它未提供实现前全量快照，因此不把剩余失败一概标为既有。方案聚焦基线中的 `test_message_submission_re_resolves_skill_fingerprint_and_visibility` 会挂起，按方案从本次运行排除。

浏览器子集通过 Agent runtime 2 项与 ChildRuns 2 项；`capability-status.spec.ts` 的 8 项因侧栏“搜索对话”按钮和输入框同时匹配严格 label 定位器而失败。前端单测 21 项仍与 UI 恢复时的独立 stash 快照相同。全量 Python 运行期间 VaultGuard 报告 `data/.storyide/story.sqlite3-shm` 共 9 次触碰，未列出主 `story.sqlite3` 文件；该警告一并保留在证据中。因当前浏览器子集和全库 Python 门禁未全绿，AC19、AC21、AC23 标为“部分”，不宣称发布门全部通过。

本轮只使用注入式 `CoreScript` 走生产 AgentService 与已安装 Harness；没有调用真实 Provider 或 Jev 质量 canary，没有运行共享工作树 mutation battery，没有提交/推送/切分支，也未触碰浏览器中的 `127.0.0.1:8765` 服务。SR00 的 312 条脏路径中 303 条当前哈希一致；两条非本方案后端文件在基线后变化但本轮没有修改或回滚。原始中文未跟踪文件没有可用基线哈希，后续检查时其摘要发生变化，本轮没有编辑该文件，见[保护核对](skill-readiness-routing/working-tree-preservation.json)。

# 全仓结构评审与修复

## 评审范围

2026-12-30，按修复前工作树统计。用 `git ls-files -co --exclude-standard` 枚举 3,404 个文件，包含已有的 177 项未提交变动。按字节摘要查找完全相同的文件，用 Python AST 比对去掉函数名和文档字符串的函数，再用连续八行相同的代码定位函数内部与跨文件重复。下表是对照调用方、测试和数据边界后的判断。扫描覆盖整个清单，人工复核集中在高风险路径。

| 范围 | 基线 | 处理顺序与依据 |
| --- | --- | --- |
| 后端 Python | 404 个文件，206,496 行，51 个文件至少 1,000 行 | 先处理不一致的错误语义，再按业务职责拆分。发现 34 组相同函数，含必要的异常构造、兼容转发。 |
| 前端生产 TS/TSX | 394 个文件，115,591 行，22 个文件至少 1,000 行 | 对照入口可达性、组件实际呈现及服务返回类型。12 个 CSS 文件未发现长片段完全重复。 |
| Python 测试 | 649 个文件，203,558 行 | 77 组同形函数，优先合并多处重复的临时项目客户端。保留独立期望值、历史样本与跨实现对照。 |
| Desktop、MCP、构建与文档 | 分别 62、6、60、1,120 个文件 | 优先处理平台匹配及写操作失败。构建所需独立副本、历史证据和许可随各自发行物保留。 |

## 需要优先处理的路径

| 入口及修复前行数 | 发现 | 约束 |
| --- | --- | --- |
| `backend/agent_service.py` 9,046 | 手动预演与自动摘要重复统计请求和处理模型结果。手动预演在准备流之后才定义用量函数，准备失败时异常处理本身可能失败。 | 分开作者确认和自动检查点发布，保留作用域、根预算、期限和取消。 |
| `backend/agent_store.py` 7,173 | 会话、原始历史、提交租约、审批、产物和终态混在一个类中。历史写入存在两份分块与版本更新逻辑。 | 事务由原调用层持有，保护重复提交、旧记录和跨项目隔离。 |
| `backend/agent_tool_registry.py` 2,156 | 目录构建函数近两千行。独立副作用表覆盖定义自身字段，新增工具容易漏配。 | 保持单个注册入口、定义顺序、参数契约、处理器、审批和副作用逐项一致。 |
| `backend/http/routers/story_records.py` 2,260 | 八个档案 PATCH 各自处理异常，物件分支遗漏写入结果未知。五类档案同步实现近似相同。 | 保留具名路由与各类型字段所有权、提交、来源路径和版本校验。 |
| `frontend/src/components/ui/ConversationPanel.tsx`、`frontend/src/services/retrieval.ts` | 两份任务行只有一份显示归档。多个服务自行发送 JSON，本地模型动作各自解析相同响应。 | 维持键盘交互、接口导出、领域错误、超时与流式请求。 |
| `mcp_server/server.py`、`mcp_server/client.py` | 通过错误文案前缀判断工具失败会漏报，网络异常重试会重复发送写请求。 | 失败显式返回，写入结果不确定时禁止自动重放。 |
| `desktop/src/updater.js` 782 | 版本比较与包匹配混在下载流程中。Windows 子串可命中 Darwin，异常标签影响有效版本选择。 | 保持校验、安装和现有导出，平台和架构分别核对。 |

## 已落地的调整

下表按修复前工作树与修复后磁盘内容统计，含注释、空行和拆出的新文件，排除测试、文档和测量脚本。比较时用修复前文件摘要排除了原有开发改动。37 个生产及验包文件合计从 28,985 行降至 27,512 行，净减 1,473 行。

| 范围 | 调整前 | 含新文件的调整后 | 净变化 |
| --- | ---: | ---: | ---: |
| 后端 20 个文件 | 22,505 | 21,533 | −972 |
| 前端 10 个文件 | 3,763 | 3,394 | −369 |
| MCP 4 个文件 | 1,816 | 1,664 | −152 |
| 桌面更新及验包 3 个文件 | 901 | 921 | +20 |

### Agent

- `agent_service.py` 减至 8,283 行。手动预演、确认与两种摘要共用的模型调用移到 `backend/agent_service_compression.py`。预演仍需作者确认，运行时检查点仍须校验租约和历史版本。初始化失败、迟到的超时与作者取消竞争、本地拒绝计成模型请求，共有五个新用例先复现失败。现在用量在准备前就可记录，计数发生在根预算放行以后，已持久化的取消决定优先。
- `agent_store.py` 减至 6,152 行。原始历史、分块、快照和旧数据迁移归入 `backend/agent_store_transcript.py`。公开追加和回合内追加复用同一写入实现，外层仍拥有事务。用触发器拒绝迁移标记写入，修复前残留一条原始记录，修复后分块、记录和版本一起回滚。重复提交相同内容时，即使预期版本过时仍可安全返回。
- `backend/agent_tool_registry.py#build_story_tool_catalog` 是唯一组装处。按原顺序组合 `agent_tool_catalog_workspace.py`、`agent_tool_catalog_story.py`、`agent_tool_catalog_writing.py`、`agent_tool_catalog_collaboration.py`。去掉覆盖定义字段的外部副作用表，单次注册从构造 272 个对象降至 136 个。用同一份处理器分别加载修复前后的目录，逐项比较 136 个工具各 18 个字段和顺序，完全一致。

### 故事资料与客户端

- `backend/http/routers/story_records.py#_update_story_profile` 统一八类 PATCH，保留 109 个路由装饰器。物件和旧版物品遇到文档写入结果未知时返回 503 及 `outcome_unknown`。普通字段校验仍返回 400。文档层目前用固定异常消息前缀传达该状态，改动文案时仍需同步维护。
- `backend/story_profile_sync.py#ProfileSync` 与五个薄入口共 287 行，替代原 546 行。人物、世界、世界规则有独立关联规则，保留各自实现。盲读和章节衔接审读共用 `backend/story_diagnostics_repository.py#waivers_by_finding_id`，按项目与审读批次查询。
- `ConversationPanel.tsx` 合并主执笔和自定义智能体任务行，两处都显示归档标记。六个服务复用 `httpClient.ts`，保留业务拒绝、取消和未授权的区别。`retrieval.ts` 保留导出，`localRagModels.ts` 负责本地模型操作与解析。清除已退役且无引用的 `ProviderPoolSection.tsx`，保留当前共享供应商面板。
- `mcp_server/server.py` 保留协议分发和全局工具。19 个项目工具归入 `project_tools.py`。失败以执行结果判定，已降级的服务不会再报告健康。历史兼容行为仍允许 HTTP 成功的空健康响应。仅 GET 与只读上下文预览允许自动重试，写入丢失响应时显式报告结果未知。
- `desktop/src/release-selection.js` 独立负责版本和资源选择。修复无效标签挡住有效版本、Windows 匹配 Darwin ZIP 和跨平台使用清单的问题。`desktop/scripts/verify-artifacts.py` 同时核对平台和架构。
- 十份相同的客户端夹具归入 `tests/conftest.py#api_client`，每个测试使用独立临时资料库。原来从其他测试模块导入夹具的子任务备份测试也改用共享入口。

## 首轮保留项与拆分建议

以下为首轮评审意见。拆分、二次查重及回归结果见[后续结构调整记录](2026-12-30-project-structure-followup.md)。

- `backend/agent_service_preparation.py#_prepare_claimed_run` 和 `backend/agent_runtime/runner.py#_budgeted_stream_fn` 牵涉审批续跑、心跳和预算。后续按准备阶段输入、输出与取消点分步提取。保留 `backend/agent_core` 的旧导入兼容以及发行包唯一模型循环。
- `backend/story_state.py` 有大量仓储委托。保留外观层。优先考虑将 `backend/story_narrative.py` 的 EPUB/DOCX 纯渲染拆出。拆 `backend/story_record_markdown.py#sync_story_rule_documents` 前要锁定删除标记和并发写行为。各路由已共用项目解析，保留需要独立注入的包装。
- `frontend/src/features/agent/Composer.tsx` 和 `frontend/src/shell/ProjectShell.tsx` 可沿草稿生命周期与会话切换边界拆分。`frontend/src/services/agent.ts` 可按时间线、上下文、产物拆分，并同步验证线协议与源码契约。保留仍有类型、测试或设计系统依赖的组件。
- `scripts/p02_mutation_proof.py` 主要是变异证据表。保留其锚点、冻结的 Harness 参考树、随包许可证、签名配置、不同分发入口的图标和历史证据。两份构建脚本的依赖投放路径由 Docker 构建分别约束，暂不合并。

## 验证记录

### Python 与数据隔离

用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --collect-only` 收集节点，按文件分成五个不重叠的集合，每组用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short --durations=5` 和独立缓存目录运行。初次收集 7,288 项，复核期间补入 3 项，最终 7,291 项。以下聚焦复跑与分组结果有重叠。

五组首轮共 7,266 项通过、17 项跳过、5 项失败。按测试节点合并复跑结果和新增用例后，**7,273 项通过、17 项跳过、1 项失败**。全部分组及复跑均通过 vaultguard，未触及真实资料库。

- 摘要、预算与恢复用 `tests/test_agent_context_compression.py tests/test_http_agent_router.py tests/test_hup_unified_budget.py tests/agent_runtime/test_{core_service_flow,context_dedup_and_receipt_budget,summary_deadline_budget,service_helper_consistency,context_microcompact_and_recovery,agent_durability_provider_audit}.py` 复跑，151 项通过，含最后补入的 3 项。
- 源码变化期间，已加载早期代码的测试进程触发了过期检测。用新进程复跑 `tests/test_harness_startup_readiness.py tests/test_backend_bootstrap.py tests/test_code_staleness_surface.py tests/test_code_freshness.py`，47 项全部通过，未更改就绪条件。
- `tests/test_release_paths.py` 的干净检出检查依赖 Git 索引。Docker COPY 覆盖的 20 个未跟踪文件中，9 个在评审前已存在，11 个为本轮新增。使用独立的临时索引和对象目录加入候选源码后，23 项发布路径测试通过。原索引保持不变，当前工作树的这项检查仍会失败。提交发布版本时需要一并纳入新增模块和原有依赖。

可用 `git ls-files --others --exclude-standard -- backend frontend/src mcp_server` 核对本次检查列出的文件。本轮涉及后端摘要、历史、四个工具目录和档案同步模块，前端本地模型模块及两份客户端测试，以及 MCP 项目工具模块。其余九个文件来自评审前的 Agent、蓝图与模拟功能改动。

### 前端、桌面与静态检查

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend test` | 257 个文件、2,691 项通过 |
| `npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`npm --prefix frontend run lint` | 类型检查和构建通过，lint 0 错误、35 警告 |
| `npm --prefix frontend run test:browser -- agent-workspace.spec.ts agent-runtime.spec.ts context-compaction.spec.ts delivery-face.spec.ts mcp-settings.spec.ts project-management.spec.ts retrieval-index.spec.ts settings-memory.spec.ts sidebar-colors.spec.ts sidebar-height.spec.ts sidebar-state.spec.ts workspace-settings.spec.ts` | 12 个文件、50 项通过。首次有 1 项定位偏差，源码过期提示条占用高度。重启临时后端后整组复跑通过，未调宽断言。 |
| `npm --prefix desktop test`、`docker compose config --quiet` | 桌面 133 项通过，Compose 配置通过。未制作安装包或镜像。 |
| `.venv/bin/ruff check backend mcp_server` | 通过。另查本轮改动的 Python 测试及脚本，也通过。 |
| `.venv/bin/python scripts/docs_anchor_check.py` | 修复两处失效引用后，974 项可核对，439 项无从判断，1,691 项上游不可核对。后两类不计通过。 |
| `.venv/bin/python scripts/p02_mutation_proof.py --check-anchors` | 301 项有效，无重复，另有 92 项属于冻结副本。独立副本中以 `C1 X2 MX99 -v` 验证修复的三个失效锚点，三项变异均被原测试发现，文件恢复自检通过。 |
| `PYTHONPATH=. STORYIDE_PLUGIN_TOOLS=0 .venv/bin/python scripts/measure_agent_tool_routing.py --out <临时路径>` | 内置目录 136 项。独立脚本报告应用运行时未配置，未验证动态插件或真实模型服务。 |
| `git diff --check` | 本轮改动未引入空白错误。全工作树仍报告 `tests/test_agent_settings_v2.py` 文件末尾 `new blank line at EOF.`，该文件摘要与评审前相同。 |

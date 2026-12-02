# MCP 客户端宿主接入：进度与发现

日期：2026-10-20（Asia/Shanghai）。状态：**YMC00–YMC08 已实施**；逐项结论见 [YMC-AC01–32](mcp-client-host-acceptance.md)，本文件记录过程与实测命令。
唯一方案：[YMC00–YMC08](../superpowers/plans/2026-10-20-mcp-client-host-adoption-deepseek-plan.md)。

## 本轮范围

用户要求检查当前 MCP 是否方向相反，编制交给 DeepSeek 的实施计划。
本轮只做仓库/发行物/安装元数据检查、聚焦基线和规划文档；未修改运行时代码、安装依赖或配置服务。
起点 HEAD `d36fc83`，已有 221 个 tracked 修改文件及其他未跟踪工作，保留原状；后续实施须重新盘点。

## 核实结论

1. 旧 `mcp_server/` 接受外部 AI 的 MCP stdio 请求，经 `StoryIDEClient` 调用本项目 REST API。
   `client.py` 不是 MCP 客户端；旧方向有独立价值，不能因本轮删掉。
2. 当前安装/固定 Harness 为 `0.3.0a1`；wheel sha256 为
   `cc7865176ada237f6a414d657c386e5e14397bddb8c549c252cd21d7823b84e5`。
   [升级记录](harness-0.3.0a1-adoption.md)明确本次未启用 MCP extra/产品入口。
3. 已安装发行物确有 `McpClientManager`、`McpToolAdapter`、`McpToolBinding`、`discover_catalog`、
   schema/结果/诊断/漂移守卫等公开 API；`importlib.util.find_spec('mcp')` 实测为 `None`。
4. wheel extra 元数据为 `mcp==2.3.0`、`jsonschema>=4.20.0`。包级门禁提供四格协议/传输和恢复证据，
   但不是 Yanxu 宿主端到端证明。
5. 宿主 `ToolDefinition` 强制 `args_model`，`core_tools` 从模型类生成 schema，
   `harness_definition_for` 未透传 MCP guard；当前 HostToolGatewayBackend 把正常返回值作 succeeded。
   需要可选 schema/validation/guard 适配和唯一 settle 的中性结果归一，不能只注册 handler。
6. 当前 `AgentService.reconcile_operation` 仅处理指定本地文件/故事操作，外部写入必须增加证据核对合同。

检查通过 CodeGraph 优先定位，再读未覆盖的具体细节、配置和文档；没有对真实 MCP 服务发连接/工具请求。
本机独立 Harness 仓库的使用/交付文档也作为参考阅读，但实施权威仍是固定 wheel 与本项目计划，
不能依赖本机 `<VOLUME>/coding/yanxu_harness` 路径存在。

## 实测

```bash
.venv/bin/python -m pytest -q tests/test_mcp_story_tools.py \
  tests/test_harness_artifact_lock.py tests/agent_runtime/test_harness_runtime_guard.py
```

结果：**18 passed in 0.68s**。只证明旧 MCP Server 与 Harness 升级基线；不声称新客户端实现通过。
SDK 未安装是当前未启用状态，不是本轮通过的 MCP 连接测试。
首次文档批量搜索中 `docs/user*` 不存在，zsh 报 `no matches found: docs/user*`；已改用实际路径，未影响结论。

规划文档静态核对：4 份新增文档的 **11 个本地链接、8 个代码符号引用、32 项连续且唯一的 AC 编号**全部通过；
本轮 6 份文档范围的 `git diff --check` 退出 0；新增未跟踪文档另做空白检查。
未运行全回归、真实 Provider、真实服务连接、mutation battery、
跨平台或 Python 3.10；本轮未修改行为，无 RED/GREEN 实现记录。

## 后续阶段

| 阶段 | 当前状态 |
| --- | --- |
| YMC00 基线与 ADR | **已完成**：基线/ADR 落在 [mcp-client-host-baseline.md](mcp-client-host-baseline.md)；8 项基线合同用例 |
| YMC01 配置/秘密/项目 grant | **已完成**：`mcp_settings`/`mcp_secrets`/`mcp_grants` + schema v33 + `/api/mcp/*`；44 项聚焦用例 |
| YMC02 生命周期/连接/目录 | **已完成**：`backend/agent_runtime/mcp_runtime.py`（supervisor task 持有 manager、同 loop 校验、有界目录、shutdown 无孤儿）；21 项真进程/真 HTTP 用例 |
| YMC03 schema/路由/只读链 | **已完成**：`ToolDefinition.raw_arguments` 原始 JSON Schema 通道 + 统一校验/投影 helper + `mcp_tools` 桥接 + guard 穿透 + 自然语言端到端只读链；10 项桥接用例 + 2 项端到端用例 |
| YMC04 效果/审批/唯一账本 | **已完成**：中立结果在宿主 settle 与桥接两处归一；外部写工具三模式均强制具体预览批准；lease 冲突仍是宿主控制流；10 项结算/审批用例 + 1 项 unknown 端到端 |
| YMC05 漂移/重启/证据核对 | **已完成**：冻结绑定进 operation/checkpoint、漂移→`approval_stale` 且零远端、证据 resolver 三分、A/B/C 批次、跨重启核对；11 项恢复/核对用例 |
| YMC06 设置页/Timeline | **已完成**：设置页新增「外部工具（MCP）」（配置/显式发现/项目绑定/状态/SDK 指引）+ 7 项组件测试 + 1 项 browser 闭环 + 审批恢复端到端（具体预览带冻结绑定） |
| YMC07 隔离/迁移/备份/安装 | **已完成**：可选 extra + 树外**离线** wheelhouse 安装证明（9/9）+ `requirements-mcp.lock`、Docker opt-in、备份/恢复/删除与秘密哨兵、子任务不扩权、旧 Server 回归 |
| YMC08 验收/交接 | **已完成**：全回归逐 node 对照、前端 typecheck/build/单测/browser、树外安装证明、三份 harness 脚本、docker/diff 门禁；32 项 AC 全部有当次结论 |

## 既有失败基线（供 YMC08 逐 node 对照）

工作树在开工时已有大量未提交修改，因此**不能**用当前树的全量结果冒充基线。基线取
只读 worktree `/tmp/ymc-baseline`（`git worktree add -f /tmp/ymc-baseline HEAD`，HEAD `d36fc83`，未改任何人的文件），
在其上跑全量套件；逐 node 失败清单见 `/tmp/baseline-pristine.log`（稍后整理到本文件）。
已确认的既有失败（在基线树同样失败，不是本方案引入）：

```text
tests/test_agent_artifacts.py::test_agent_schema_v6_upgrade_preserves_artifacts_and_adds_lineage_field
tests/test_agent_tasks.py::test_task_batch_binds_selected_item_to_existing_turn_and_attempt
tests/test_agent_tasks.py::test_task_batch_binding_enforces_scope_and_request_idempotency
```

一个曾经被本方案改红、随后**按预期更新**的锁：`tests/agent_store_schema_shape.json`
（schema 32 → 33，新增 `agent_v2_mcp_bindings` 表与索引）。这是计划内的增量迁移，
不是既有失败；重生成后 `tests/test_agent_store_schema_split.py` 全绿。

## 实施补充：YMC07 打包与恢复

- `pyproject.toml` 新增可选 extra `mcp = ["yanxu-harness[mcp]==0.3.0a1"]`，另备
  `requirements-mcp.txt`（同样只引用固定发行物的 `[mcp]` 能力）。
- `scripts/ymc_packaging_proof.py`：一次性 base/extra 两个 venv 的**树外**安装证明，base 断言
  「无 SDK、导入惰性、`McpExtraMissing`、runtime 报 `dependency_missing`」，extra 断言 SDK 到位
  且包含两代 pinned 协议。实测 `ok=true`（8/8 checks），证据写
  `docs/implementation/fixtures/ymc07-packaging-proof.json`（该目录按 AGENTS 约定不提交）。
- `Dockerfile`：默认镜像仍不装 SDK；`--build-arg INSTALL_MCP_EXTRA=true` 才装，版本从
  `scripts/harness_artifact_pins.py` 读、wheel 只来自 `/wheelhouse`（不换装索引里的同名包）。
- 备份/恢复/删除：`agent_v2_mcp_bindings` 随 `agent.sqlite3` 进备份与恢复（清单可数），
  秘密哨兵不出现在任何归档成员里；秘密库被误设进 vault 时备份**拒绝**（提示里点名
  `STORYIDE_MCP_SECRETS_FILE`）；删除项目会删掉 grant 行。
- 子任务：沿用既有只读子集政策——外部读可按请求下放，外部写永远不进孩子。


## YMC08 验收记录（当次实测）

| 门禁 | 命令 | 结果 |
| --- | --- | --- |
| MCP 宿主套件 | `.venv/bin/python -m pytest -q tests/mcp_host` | **144 passed** |
| MCP 宿主套件（real-vault 守卫） | `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/mcp_host` | **144 passed**，vaultguard clean（未打开/未写 `data/.storyide/`） |
| 定向回归（real-vault 守卫） | `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime tests/test_agent_core_boundaries.py tests/test_harness_artifact_lock.py tests/test_harness_adoption_migration_rehearsal.py tests/test_backend_bootstrap.py tests/test_http_agent_router.py tests/test_agent_transcript_archive.py tests/test_mcp_story_tools.py` | **1386 passed / 1 skipped**，退出 0 |
| 定向回归（无 vaultguard 的第一次） | 同一组 + `tests/mcp_host` | **1503 passed / 1 skipped / 1 failed**（失败为本轮新用例误触 3.10 `tomllib` 守卫，改回退写法后已在上面那次全绿） |
| 全量 Python | `.venv/bin/python -m pytest -q --deselect tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility` | **38 failed / 5044 passed / 19 skipped** |
| 全量基线（只读 worktree，HEAD `d36fc83`） | 同上 | **33 failed / 4601 passed / 23 skipped** |
| 树外**离线**安装 | `.venv/bin/python scripts/ymc_packaging_proof.py --out docs/implementation/evidence/ymc07-packaging-proof.json --lock requirements-mcp.lock` | `ok=true`（9/9；新增 `installed_offline_from_a_wheelhouse`）；wheelhouse 29 个分发，第二阶段 `--no-index` |
| 制品/契约/安装 | `scripts/build_harness_wheel.py --verify`；`scripts/ha00_harness_contract_probe.py`；`scripts/ha01_harness_install_proof.py` | 全部退出 0 |
| 前端 | `npm --prefix frontend run typecheck` / `run build` / `test` | typecheck 与 build 通过；单测 **20 failed / 1665 passed**（对照副本见 AC32） |
| 浏览器 | `npm --prefix frontend run test:browser` | **190 passed / 34 failed / 2 did not run**；本轮新增 `mcp-settings.spec.ts` 通过 |
| Docker / 空白 | `docker compose config --quiet`；`git diff --check` | 退出 0 |

### 既有挂起（全量套件为什么要 deselect 一条）

`tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility`
在**只读 worktree 的 HEAD** 上也会挂住（本树同样）。SIGABRT 的 faulthandler 栈落在该用例的
`asyncio.run(...)`，与 MCP 无关。两棵树用同一条 `--deselect` 命令对照，结论可比。

### 逐 node 差异（本树 vs 基线，多出的 6 项）

```text
tests/test_021_branding.py::test_021_pwa_manifest_names_the_product
tests/test_032_branding.py::test_032_brand_assets_and_pwa_metadata_use_storyide_contract
tests/test_032_branding.py::test_032_raster_assets_actually_draw_the_mark
tests/test_commit_fixture_integrity.py::test_the_provenance_fallback_rejects_a_wrong_original_digest
tests/test_commit_fixture_integrity.py::test_the_transform_is_deterministic_from_the_originals
tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has
```

分类：前 3 项是工作树里未提交的品牌改名（`frontend/public/manifest.json` 已是 `砚叙`，
`frontend/brand/*.png` 仍未跟踪）；第 4–5 项是提交进仓库的 cleaned fixture 仍带旧机器路径
（`<REPO>/...`，而变换现在产出 `<REPO>/...`）；第 6 项是
「Dockerfile 只复制干净检出里有的东西」——本轮与既有的**未跟踪**新文件都会被它列出来，
文件提交后即通过（运行时不变量没有变）。这六项都不是 MCP 代码路径。

### 本轮真实抓到并修掉的两个生产缺陷（非测试瑕疵）

1. **空 `cwd`**：设置面板里留空会被原样写进配置并交给 `subprocess`，在 macOS 上直接 ENOENT
   （browser 用例实测 `connect_failed: McpConfigurationError`）。现在空值归一成 `None`，并有单测。
2. **同名远端工具**：固定发行物的别名守卫把「同名两次」当作同一 owner 放行，于是目录里会出现
   两条共享别名的条目。宿主在冻结前拒绝重复名（`_refuse_duplicate_names`），不改 vendored wheel。

### 当次发现的两条真实依赖冲突（YMC07/AC01）

树外离线安装的第二阶段（`--no-index`）要求 extras 的闭包能**应用自己的 pin** 一起解析。第一次用
`requirements.txt` 作约束时直接 `ResolutionImpossible`：

```text
mcp 2.3.0 depends on python-multipart>=0.0.9  ← requirements.txt 钉着 ==0.0.6
mcp 2.3.0 depends on uvicorn>=0.31.1          ← requirements.txt 钉着 ==0.24.0
```

两条 pin 都落后于**整套测试实际在跑的版本**（`python-multipart 0.0.32`、`uvicorn 0.53.0`），所以修法是
把 pin 抬到已实测的版本，而不是把冲突写进文档绕过去。`requirements-mcp.lock`（29 行，带 sha256）与
`docs/implementation/evidence/ymc07-packaging-proof.json` 是这次解析的产物；不进 `fixtures/`，因为
commit-fixture 清扫会把那里的任何杂项文件当成缺陷。

### 一次自伤与清理（如实记录）

第一版 `scripts/ymc_packaging_proof.py` 的 base 探针直接调用 `McpRuntime.discover`，没有给
`STORYIDE_MCP_CONFIG_FILE` / `STORYIDE_MCP_SECRETS_FILE` 指定临时路径 —— 于是它在作者本机的用户级目录
写了一个 `mcp-servers.json`（含 `demo`、`probe` 两条测试服务）。发现后：删除该文件与其 `.lock`（作者原有
`providers.json`/`providers.key` 未被动过，时间戳仍是 10 月 17 日），脚本改成把两个环境变量指向临时根目录，
并新增 `test_mcp_packaging.py::test_the_packaging_proof_sandboxes_the_mcp_registry` 钉住这条要求。

### 审计打回后修掉的生产阻断：routed 模式从不声明外部工具

审计按**生产构造**（`agent_host.get_story_agent_service`：带 `semantic_settings_store_provider`、
不显式设 `tool_routing_mode`）复现：`_semantic_router_for_run` 把默认的 `shadow` 解析成 `routed`，
而 `route_agent_tools` 只选 `_TOOL_CAPABILITY_ID` 里的名字 —— MCP 别名不在那张表里，于是
**作者已授权的工具从未被声明**，模型只会收到 `Tool not found`，远端零调用。所有既有端到端用例都在
`shadow` 下跑，所以没抓到。

修法（最小、不碰本地能力目录）：`routed` 分支把**项目 grant 附上来的外部定义**（`category ==
"mcp.external"` 且带冻结 `binding_metadata`）补进 `selected_names`。声明 ≠ 授权：写工具仍需逐次
具体预览批准，读仍要过 `tool_not_declared`；且只补 registry 里真的注册过的那几个（grant 逐工具
显式绑定），不会把整份远端目录倒进首批提示词。

RED → GREEN：先写 `test_mcp_end_to_end.py::test_the_production_constructor_declares_and_reaches_the_remote_tool`
（生产构造 + routed + 真 stdio 远端），把 `routed` 补声明那段临时撤掉时它确实红：
`declared == ['ask_user_question','calculate','list_skills','request_tool_capabilities','view_skill','web_fetch','web_search']`；
补回后绿，并新增「只声明被绑定的那一个 MCP 工具」断言（目录 11 个工具、grant 只绑 1 个）。

### 审计第二次打回后补齐：外部 unknown 的「核对」真正接进了产品

打回的问题不是代码不存在，而是**没有生产调用者**：`reconcile_external_operation` 只有测试在调，
`AgentService.reconcile_operation` 对 MCP 别名直接拒绝，Timeline 只给本地三件套按钮。补齐方式：

* 项目 grant 的工具绑定新增可选 `verification` 配方（只允许写在写/提案绑定上，且核对工具不能是同一个写工具）：
  `{"remote_name": "<只读工具>", "arguments": {"<参数>": "$<原调用参数>"|字面量}, "applied_when": {"field": "...", "at_least"|"equals": ...}}`；
  归一化幂等，随冻结绑定进 operation 的 `mcp_binding`。
* `mcp_reconciliation.verification_reader` 是生产证据读取器：同 server/scope 调 `McpRuntime.call_read`，
  用声明式比较判定 applied/not_applied；调用失败/答非所问 → `insufficient_evidence`。
* `AgentService.reconcile_operation` 识别带 `mcp_binding` 的操作，校验**核对工具当前仍被授予只读权限**后构造 reader 并 CAS 收敛；
  没有配方、工具已撤权、读不到证据 → 明确拒绝且账本保持 unknown。
* HTTP `AgentOperationReconcileRequest.decision` 变为可选：外部操作传 `null`（作者点的是“去核对”）。
* 设置页的写工具绑定额外提供核对配方编辑（只读工具 + `$参数` + 证据字段 + 至少达到），保存时随绑定提交；
  只读绑定不出现配方（避免把只读绑定写成需要审批的写）。
* Timeline 对 MCP unknown 行：有配方时给「核对服务端证据」按钮（不提供“已经落地/没有落地”），
  没配方时只说明「项目未配置核对证据，这一笔保持结果未知」；被拒时显示原因并说明仍是结果未知。

验证：`tests/mcp_host` **144 passed**，其中服务层三条（成功/无配方/撤权）+ 路由契约两条 + 前端 Timeline 三条
（`decision: null`、无配方说明、证据不足保持未知）+ 设置面板两条（配方随绑定保存、只读绑定无配方）；
`npm run typecheck` 与 Settings/Timeline 单测通过。

### 审计第三次打回：DTO 那一刀把核对入口切掉了

审计发现 `public_operation` 的 `preview` 白名单不含 `mcp_binding`，于是 `GET .../operations` 里永远没有
核对依据，Timeline 的按钮分支在真实产品里是死代码（服务层/单元用例都是代理层证据）。修复：

* `public_operation` 增加**有界、无秘密**的 `mcp_binding` 投影（`kind/server_id/remote_tool/alias/tool_version/
  effects/policy_revision/protocol/transport/config_revision/authorization_scope` + `verification` 的
  `remote_name`、参数映射**形状**（`from_argument:<name>` / `literal`）、`applied_when`）；字面值、headers、env、连接都不进 DTO。
* 新增真实 HTTP 回归 `test_mcp_operations_api.py`（真实 TestClient + 真实 `public_operation`）：带配方时字段出现且字面值不回显、
  无配方时没有 `verification`。RED 验证：临时撤掉投影后两条都红，恢复后绿。
* `verification_reader` 不再把 operation 的 `server_id/remote_tool/args_hash` 回填成自己的（那让 `identity_mismatch` 永远通过）；
  改为**对象交叉比对**：答案里同名字段的值必须等于原调用传入值，否则 `insufficient_evidence` 保持未知
  （`test_mcp_reconciliation.py::test_the_recipe_call_must_be_about_the_same_business_object`）。
* AC28 写明身份绑定的真实构成；AC30 写明面板只支持 `at_least` + 同名参数映射，`equals`/字面量/异名映射目前仅 API。

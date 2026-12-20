# MCP 客户端宿主接入：YMC00 基线、ADR 与宿主缺口

日期：2026-10-20（Asia/Shanghai）。方案：[2026-10-20 plan](../superpowers/plans/2026-10-20-mcp-client-host-adoption-deepseek-plan.md)。
本文件是 **YMC00** 的产物：开工时的事实、架构决定（ADR）与宿主侧已核实的缺口。
后续阶段在这里**追加**决定记录，不改写已经成立的基线事实（要改就新开一条带日期的记录）。

## 1. 工作树基线

| 项 | 值 |
| --- | --- |
| HEAD | `e048c9e` |
| 开工时 tracked 修改 | 见 §1.1（保留原状，未 reset/未恢复整树） |
| 解释器 | `.venv/bin/python`（3.12）；`pip` 的 shebang 指向已删除的旧路径，只能用 `python -m pip` |
| 旧 MCP Server | `mcp_server/`（外部 AI 操作 Yanxu），本轮不动 |
| 唯一运行时 | 已安装 `yanxu_harness`（`vendor/harness/` 那一份 wheel） |

### 1.1 开工时已有的未提交修改

`git status --short` 显示大量既有修改（`backend/*.py`、`frontend/*`、`docs/implementation/*`、
`config.yaml` 等）与未跟踪文件。这些**不是本方案的产物**，本方案也不回滚它们。
本轮的差异以「相对开工时工作树」为准，记录在本文件的阶段小结里。

## 2. 已核实的发行物事实

| 事实 | 证据 |
| --- | --- |
| 版本 `0.3.0a1`、wheel sha256 `cc7865…84e5`、来源提交 `6f1655…aaff` | `scripts/harness_artifact_pins.py#HARNESS_VERSION`、`vendor/harness/source.json` |
| wheel 的 extra 声明为 `mcp==2.3.0` + `jsonschema>=4.20.0` | wheel `METADATA`（`test_the_pinned_wheel_declares_the_mcp_extra_with_the_lockstep_sdk`） |
| 导入 `yanxu_harness.integrations.mcp` 不导入 SDK | `tests/mcp_host/test_baseline_contract.py::test_importing_the_mcp_adapter_does_not_import_the_sdk`（子进程 `sys.modules` 探针） |
| 基础环境没有 SDK 时给 `McpExtraMissing` + `pip install 'yanxu-harness[mcp]'` | 同上文件 `test_a_missing_sdk_is_an_actionable_dependency_state_not_a_fake_ready`；`vendor/harness/mcp-gate-report.json` 的 `base.detail.missing_extra` |
| 适配器固定协议 `2025-11-25` / `2026-07-28` | `yanxu_harness.integrations.mcp.config.SUPPORTED_PROTOCOLS` |
| SDK 实际报告的支持协议包含这两代（且含更早的 2024/2025 代） | `load_sdk().supported_protocols()` 实测 |

### 2.1 依赖闭包（extra）

`pip install --dry-run --ignore-installed --report` 对
`vendor/harness/yanxu_harness-0.3.0a1-py3-none-any.whl[mcp]` 的完整解是 29 个分发。
相对本项目基础依赖，extra **新增**的是：

```text
mcp==2.3.0
mcp-types==2.3.0           # mcp 2.x 拆出的类型包，必须与 mcp 同版本
jsonschema==4.26.0
jsonschema-specifications==2025.9.1
referencing==0.37.0
rpds-py==2026.9.1
attrs==26.1.0
sse-starlette==3.5.0
pyjwt==2.15.1
```

已满足（开发机实测，安装 extra 时未被改动）：`anyio 4.15.1`、`httpx2 2.13.0`、`pydantic 2.13.5`、
`starlette 1.6.0`、`uvicorn 0.53.0`、`opentelemetry-api 1.44.0`、`cryptography 50.0.1`、
`python-multipart 0.0.32`、`typing-extensions 4.16.0`。

**未约束的解会把 pydantic/starlette/uvicorn/cryptography 解到别的版本**（见 dry-run 的
`pydantic==2.14.1`/`starlette==1.9.0` 等）。所以 YMC07 必须用「项目自己的 pin 作为约束」
生成 extra 的闭包文件，不能把这次 dry-run 的任意解当成可复现清单。

### 2.2 base / extra 双环境

- **base**：`pyproject.toml` 的生产依赖（含 `yanxu-harness==0.3.0a1`，不含 SDK）。普通启动、
  全部既有测试、Docker 默认构建走这一条。
- **extra**：`[project.optional-dependencies].mcp = ["yanxu-harness[mcp]==0.3.0a1"]`。
  开发机为了实施与真实 stdio/HTTP 用例，已按 `mcp==2.3.0` + `jsonschema>=4.20.0` 安装到 `.venv`；
  这是**开发环境事实**，不是 base 安装通过。YMC07 要在树外各建一份 base/extra venv 做安装证明。

## 3. 宿主缺口（开工时实测）

这些是接入前必须补齐的合同，不是「现有本地工具已有 MCP 故障」：

| 缺口 | 位置 | 归属阶段 |
| --- | --- | --- |
| `ToolDefinition` 只能挂 Pydantic `args_model`，没有原始 JSON Schema/validator 通道 | `backend/agent_tool_contracts.py#ToolDefinition` | YMC03 |
| 工具投影只从模型类生成 schema，缓存键是模型类 | `backend/agent_runtime/tools.py#core_tools`、`#args_schema_for_projection` | YMC03 |
| `harness_definition_for` 不透传 `dispatch_guard`（包侧字段存在，桥接处没有） | `backend/agent_runtime/harness_gateway.py#harness_definition_for` | YMC03/04 |
| `HostToolGatewayBackend.execute` 把**任何正常返回值**判为 `SUCCEEDED`；返回值形式的中立 failed/unknown 会被吞 | `backend/agent_runtime/harness_ports.py#HostToolGatewayBackend.execute` | YMC04 |
| 自动核对只认识指定本地文件/故事工具 | `backend/agent_service.py#AgentService.reconcile_operation` | YMC05 |
| 没有 MCP 配置/秘密/项目授权、没有连接 owner | —— | YMC01/02 |

上述两条宿主缺口由 `tests/mcp_host/test_baseline_contract.py` 的两条 `test_…still…` 用例
**反向钉住**（现在断言缺口存在）；对应阶段落地时把它们改成断言新合同。

## 4. ADR：本方案采用的形状

### 4.1 模块 owner

| 文件 | 职责 |
| --- | --- |
| `backend/mcp_settings.py` | 用户级**非秘密**服务配置：稳定 `server_id`、transport/protocol、command/argv/cwd、非秘密 env、secret 引用名、limits、启停、`revision` CAS |
| `backend/mcp_secrets.py` | MCP 秘密命名空间：加密、原子写、跨进程锁（复用 provider 的同一套 primitive），只写不回读 |
| `backend/mcp_grants.py` | 项目级 grant（`agent.sqlite3` 增量表）：服务引用、工具绑定、显式效果、policy revision、启用状态、`revision` CAS |
| `backend/agent_runtime/mcp_runtime.py` | `McpClientManager` 的唯一 owner：同 event loop 创建/连接/发现/关闭 |
| `backend/agent_runtime/mcp_tools.py` | 目录 → 宿主 `ToolDefinition` 桥接（原始 schema/validator/guard） |
| `backend/agent_runtime/mcp_reconciliation.py` | 外部操作的证据 resolver（applied / not_applied / 不足） |
| `backend/http/routers/mcp.py` | 作者设置 API（服务 CRUD、显式发现、状态、项目绑定） |

### 4.2 存储位置

- 非秘密配置：`STORYIDE_MCP_CONFIG_FILE` 可覆盖；默认与 `providers.json` 同级
  （`<config>/storyide/agent/mcp-servers.json`）。
- 秘密：`STORYIDE_MCP_SECRETS_FILE` 可覆盖；默认 `<config>/storyide/agent/mcp-secrets.json`，
  密钥文件 `mcp-secrets.key`（独立 Fernet key，与 provider key 分开，避免两个命名空间互相锁死）。
  **两者都进备份排除注册**（与 `provider_credentials.secret_file_paths()` 同一处登记）。
- 项目 grant：该项目 `agent.sqlite3` 的新表 `agent_v2_mcp_bindings`（schema v33，增量幂等）。

### 4.3 API 形状（与方案建议一致，仅记录不改语义）

```text
GET    /api/mcp/servers                        配置摘要 + revision + secret presence，零网络零进程
POST   /api/mcp/servers                        新建（expected_revision 不适用，返回新 revision）
PUT    /api/mcp/servers/{server_id}            更新（expected_revision CAS）
DELETE /api/mcp/servers/{server_id}            删除（expected_revision CAS；先撤权再关连接）
POST   /api/mcp/servers/{server_id}/discover   显式、有期限的目录发现（只 list）
GET    /api/mcp/servers/{server_id}/status     内存/持久安全摘要，零主动探测
GET    /api/projects/{project_id}/mcp-bindings 项目 grant（校验项目存在）
PUT    /api/projects/{project_id}/mcp-bindings 更新 grant（expected_revision CAS）
```

秘密字段只返回 `saved`/`missing`；请求体里的秘密字段只在写路径出现，响应/日志/事件里没有。

### 4.4 协议与传输

只声明 `2025-11-25` / `2026-07-28`（适配器构造时拒绝别的值），只做 Tools；stdio 用 argv
（不经 shell）、env 走显式允许清单；HTTP 只允许 https 或显式 opt-in 的 loopback。
SDK 的 `Client.call_tool` 不使用；走 `McpClientManager.call_tool` 的单次请求路径。

### 4.5 阶段边界

YMC03（只读链）只是中间检查点。YMC04（中性结果 + 具体审批 + 唯一账本）与 YMC05（崩溃窗口、
漂移、证据核对）是核心；未过之前不得宣布本方案完成。

## 5. YMC00 验证记录

```bash
.venv/bin/python -m pytest -q tests/mcp_host/test_baseline_contract.py
# 8 passed
.venv/bin/python -m pytest -q tests/test_mcp_story_tools.py \
  tests/test_harness_artifact_lock.py tests/agent_runtime/test_harness_runtime_guard.py
# 18 passed（与规划文档基线一致，仅用于比较）
```

开工时全量套件的既有失败清单见 §1.1 的采集（`/tmp/baseline-full.log`，逐 node 记录在
`docs/implementation/mcp-client-host-progress.md` 的「既有失败」一节）。这份清单只用于
YMC08 的逐 node 对照：**本轮没有把既有失败算作通过，也没有修它们**。

## 6. 已知阻塞与前提

- 开发机 `pip` 走的是本地镜像源；YMC07 的「树外离线安装」需要先落 wheelhouse，
  不能把「联网装成功」当离线证明。
- 浏览器门禁需要 `npm --prefix frontend ci/build` 与 Playwright 浏览器；是否可用在 YMC06 前实测。
- 真实 Provider、作者现有 MCP、真实 vault/秘密一律不碰（需作者显式授权）。

# 方案 A 实施计划：多作者独立工作区

- 日期：2026-11-29（编制）；2026-11-29 实施
- 状态：**A0 / A1 / A2 已实现并通过聚焦门禁；A3 客户端已实现（等 S3 supervisor 接入）**
- 上游方案：[方案 A：多作者独立工作区](2026-11-24-multi-author-deployment-plan-a.md)
- 配套计划：[独立服务端仓库（yanxu-server）](2026-11-29-server-auth-repo-plan.md)
- 不适用：同一本书多人同时编辑（见[方案 B](2026-11-24-collaborative-authoring-plan-b.md)）

## 1. 本计划的范围

方案 A 原本把「账号服务」放在 A1。按作者 2026-11-29 的裁定，**账号、网关、supervisor、
开通/注销/备份全部移出本仓库**，进独立仓库 `yanxu-server`（见配套计划）。

于是本仓库只剩三件事，且都不改数据模型：

| 阶段 | 内容 | 归属 |
| --- | --- | --- |
| **A0** | 安全加固：让这个后端能安全地暴露在网关后面 | 本仓库 |
| **A1** | 信任边界：接受网关注入的身份，并拒绝伪造 | 本仓库 |
| **A2** | 实例锁：一个 vault 只允许一个进程 | 本仓库 |
| **A3** | 客户端适配：可选，等独立仓库就绪后再接 | 本仓库 |

账号、会话、设备、审计、订阅、网关、进程编排、开通/注销、备份调度 → **全部在 `yanxu-server`**。

## 2. 执行口径

- 每项**先写会红的判据**，确认红，再改实现，再跑相关套件。
- 只动 `backend/`、`tests/`、`config.yaml`、`frontend/src/`（仅 A0-3 的 CSRF token 与 A0-6 的登录页）。
- **不改既有 API 契约**：只加不改。`/api/config` 只增字段。
- 不碰 `data/.storyide`；不调真实 Provider；不操作 Git index，不提交、不推送。
- 每完成一个阶段跑一次门禁，并更新本文件的状态行。

## 3. 基线（2026-11-29 实测）

在临时 vault 上以 `AUTHENTICATION_ENABLED=true` 起 `TestClient` 实测，不是读代码推断：

| 项 | 读数 | 命令 |
| --- | --- | --- |
| `/openapi.json` | **200（未鉴权）** | `client.get("/openapi.json")` |
| `/api`（Swagger UI） | **200（未鉴权）** | `client.get("/api")` |
| `/api/config` | 401（正确） | 同上 |
| `/health`、`/health/live` | 200（公开，符合预期） | 同上 |
| 登录连续 10 次错误密码 | **10 × 303，无 429** | `client.post("/login", data={"password": "nope"})` |
| 登录成功后的 `Set-Cookie` | `httponly; samesite=lax`，**无 `Secure`** | 同上 |
| 同一 vault 起两个 app | **两个都 200** | `create_app(snapshot)` ×2 + 两个 `TestClient` |
| 现有认证测试 | 39 passed | `.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py tests/test_bootstrap_runtime.py` |

最后一行是**本计划最重要的发现**：今天没有任何机制阻止两个进程同时打开同一个 vault。
桌面端靠「只启动一个 sidecar」保证，服务端必须自己保证。

## 4. 三个必须先知道的部署事实

这三条不是缺陷，是**多用户部署会踩到的既有设计**，A0/A1 必须处理或明确记录：

### 4.1 Provider 凭据是**全局**的，不是每 vault 的

`backend/provider_credentials.py#provider_credentials_path` 默认落在
`~/Library/Application Support/StoryIDE/agent/providers.json`（或 XDG/AppData 等价路径），
**与 vault 无关**。MCP 配置与密钥同理（`backend/mcp_settings.py#MCP_CONFIG_FILE_ENV`、
`backend/mcp_secrets.py#mcp_secrets_path`）。

后果：如果 supervisor 不显式覆盖，**所有用户共用一份 Provider Key**——A 用户配的 key，
B 用户能用，账单也算不清。

**处理**：supervisor 必须为每个用户设置
`STORYIDE_PROVIDER_CONFIG_FILE`、`STORYIDE_MCP_CONFIG_FILE`、`STORYIDE_MCP_SECRETS_FILE`
到该用户自己的目录。这条写进独立仓库的 supervisor 判据，本仓库不改代码。

### 4.2 本地模型按 vault 复制

`backend/local_rag_models.py#manager_for_runtime` 把模型根目录定在
`<vault>/.storyide/models/`。每个用户下载一份 GGUF，磁盘按用户数线性增长。

**处理**：supervisor 层做共享模型目录（只读挂载 + 每用户软链），或明确「本地推理在多用户部署下关闭」。
本仓库不改。

### 4.3 反代之后，限流键会退化成网关 IP

`backend/http/rate_limits.py#create_limiter` 用 `get_remote_address`，它读 `request.client.host`。
uvicorn 的 `forwarded_allow_ips` 默认是 `127.0.0.1,::1`——网关在同一台机器时能拿到真实 IP，
网关在另一台机器时**所有用户共享一个 IP**，限流会误伤。

**处理**：A0-2 的限流键改为「优先 `X-Storyide-User`，其次真实 IP」，且只在请求来自 loopback 时信任该头。

## 5. A0：安全加固

### A0-1 Cookie 的 `Secure` 与 `SameSite`

**现状**：`https_only=False` 写死两处（`backend/main.py#app` 的模块级 `SessionMiddleware`
与 `backend/main.py#create_app` 各一处）。实测 `Set-Cookie` 无 `Secure`。

**改法**：

- `config.yaml` 的 `authentication` 增加 `cookie_secure: auto`（取值 `auto|true|false`）。
- `auto` 的判定：`server.host` 是 loopback → `False`；否则 → `True`。
- `backend/bootstrap/config.py#validate_runtime_security` 增加一条：非 loopback 且
  `cookie_secure: false` → 启动失败，错误信息点名配置项。
- 两处 `SessionMiddleware` 都读同一个解析结果，不各写一份。

**判据（先红）**

1. 非 loopback + `cookie_secure: false` → 启动抛错，消息含 `cookie_secure`。
2. 非 loopback + `auto` → 登录响应的 `Set-Cookie` 含 `Secure`。
3. loopback + `auto` → 不含 `Secure`（本地 HTTP 仍可用）。
4. 现有 39 条认证/bootstrap 测试仍全绿。

### A0-2 登录限流与失败冷却

**现状**：`/login` 没有 `@rate_limit`（`backend/http/routers/pages.py#login`），
且限流器只在 `DEMO_MODE` 下启用（`backend/http/rate_limits.py#create_limiter` 的 `enabled` 由
`backend/main.py#limiter` 传入 `DEMO_MODE`）。实测 10 次错误密码全部 303。

**改法**：

- 限流器启用条件改为 `demo_mode or auth_enabled`（两处：模块级 `limiter` 与 `create_app` 内）。
- `/login` 加 `@rate_limit("5/minute")`。
- 限流键：`X-Storyide-User`（仅 loopback 来源信任）→ 否则 `request.client.host`。
- 账号维度冷却：连续 5 次失败后锁定 5 分钟，状态落在 vault 的 `.storyide/auth-state.json`
  （原子写，复用 `backend/provider_credentials.py#atomic_write_private_file` 的写法）。
  冷却期内即使密码正确也返回 429，并说明剩余秒数。

**判据（先红）**

1. 连续 6 次错误密码，第 7 次返回 429（不是 303）。
2. 冷却期内提交**正确**密码仍返回 429。
3. 冷却结束后正确密码可登录。
4. 两个不同 `X-Storyide-User` 的失败计数互不影响。
5. 认证关闭时 `/login` 仍直接 303 跳转（不引入新行为）。

### A0-3 CSRF：状态变更请求的来源校验

**现状**：只有 `same_site=lax`（`backend/main.py#app` 的 `SessionMiddleware` 注释写着
"Prevents CSRF attacks"）。`lax` 能挡住跨站 POST 携带 cookie，但挡不住同站子域与部分
`SameSite=None` 场景，也不覆盖 `fetch` 的简单请求。

**改法**：新增 新建 `backend/http/csrf.py`（类名 `CsrfOriginMiddleware`）（照 `backend/http/request_timing.py#RequestTimingMiddleware`
的形状写，纯 ASGI，不改写响应）：

- 只检查 `POST/PUT/PATCH/DELETE`。
- 有 `Origin`：必须命中 `server.allowed_origins`，否则 403。
- 无 `Origin` 但有 `Referer`：同上。
- 两者都没有：要求 `X-Storyide-CSRF` 头，值等于 `/api/config` 下发的 token
  （`itsdangerous` 签名，密钥复用 `authentication.secret_key`）。
- `/login`、`/logout` 走表单提交，按 `Origin`/`Referer` 判定，不要求自定义头。

**判据（先红）**

1. 伪造 `Origin: https://evil.example` 的 `POST /api/...` → 403。
2. 同源 `Origin` 的 `POST` → 正常。
3. 无 `Origin`/`Referer` 且无 `X-Storyide-CSRF` 的 `POST` → 403。
4. 带正确 `X-Storyide-CSRF` 的 `POST` → 正常。
5. `GET` 请求完全不受影响（含 SSE 流）。

### A0-4 会话可撤销

**现状**：session 里只有一个布尔 `authenticated`（`backend/http/dependencies.py#require_auth`）。
改密码无法踢掉旧会话，也没有设备列表。

**改法**：

- 新增 `backend/auth_sessions.py`，会话表落在 `<vault>/.storyide/auth.sqlite3`
  （与 `story.sqlite3` 分开，避免污染故事库与备份）。
- 表：`sessions(sid, created_at, last_seen_at, ip, user_agent, revoked_at)`。
- 登录时生成 `sid` 写入 session；`require_auth` 校验 `sid` 存在且未撤销。
- 改密（`AUTHENTICATION_PASSWORD` 变更后首次启动）→ 撤销全部 `sid`。
- 新增 `POST /api/auth/logout-all`（需认证）→ 撤销全部 `sid`。

**判据（先红）**

1. 登录拿到 cookie，改密并重启后，旧 cookie 的下一个请求 401。
2. 调 `logout-all` 后，所有旧 cookie 401，当前请求本身也 401。
3. 未撤销的会话不受影响。
4. 会话表不进入 `story.sqlite3`，也不进入项目备份（`backend/story_backup.py#create_story_backup` 的清单里没有它）。

### A0-5 登录审计

**改法**：同一 `auth.sqlite3` 增加 `auth_audit(id, at, event, outcome, ip, user_agent, detail)`。
`event` ∈ `login|logout|logout_all|password_rotated`；`outcome` ∈ `ok|bad_password|locked|rate_limited`。
`detail` 只放原因码，**绝不放密码或 cookie**。

**判据（先红）**

1. 成功登录产生一条 `login/ok`。
2. 失败登录产生一条 `login/bad_password`。
3. 冷却期内的尝试产生 `login/locked`。
4. 审计表任何字段都不含提交的密码原文（用固定探针密码断言）。

### A0-6 收敛未鉴权的暴露面

**现状（实测）**：认证开启时 `/openapi.json` 与 `/api`（Swagger UI）都返回 200。

**改法**：

- `backend/main.py#app` 与 `backend/main.py#create_app` 的 `FastAPI(...)` 参数：
  `docs_url=None`、`openapi_url=None`（认证开启时）；认证关闭时保持现状。
- 需要改两处测试：
  - `tests/test_backend_bootstrap.py#test_material_routes_are_registered_once` 里的
    `client.get("/openapi.json")` → 改用 `main.app.openapi()`（进程内调用，不受 URL 影响）。
  - `tests/test_frontend_api_paths.py#_live_routes` 已经用 `app.openapi()`，无需改。
- `/health` 在认证开启时只返回 `{status, alive, ready}`。实测今天它返回
  `alive/app/backup/code/harness/ready/status/ui/version` 九个键
  （`backend/http/routers/system.py#health_check`），其中 `version`、`harness`、`code`、`backup`
  都是部署指纹，不该对未鉴权者公开。

**判据（先红）**

1. 认证开启：`/openapi.json` → 404，`/api` → 404。
2. 认证开启：`/health` 的响应体只有 `status`、`alive`、`ready` 三个键。
3. 认证关闭：三者行为与今天完全一致。
4. `main.app.openapi()` 仍能返回完整 paths（前端路径门依赖它）。

## 6. A1：信任边界

网关（独立仓库）把已认证用户注入后端。后端必须能验证这个注入，否则任何能访问 loopback 的进程都能冒充。

**协议**：

```
X-Storyide-User: <user_id>
X-Storyide-Ts:   <unix 秒>
X-Storyide-Sig:  hex(HMAC-SHA256(secret, f"{user_id}\n{ts}\n{method}\n{path}"))
```

**规则**：

- 只在 `STORYIDE_TRUSTED_PROXY=1` 且 `request.client.host` 是 loopback 时接受。
- 时间戳窗口 ±60 秒，超出拒绝。
- 签名不匹配 → 401，不降级为匿名。
- 未开启 `STORYIDE_TRUSTED_PROXY` 时，这些头**完全忽略**（本地模式行为不变）。

**实现**：新建 `backend/http/trusted_proxy.py`（类名 `TrustedProxyMiddleware`），把 `user_id` 写进
`request.state.storyide_user`；`backend/http/dependencies.py#require_auth` 在
`STORYIDE_TRUSTED_PROXY=1` 时以该身份为准，不再看 session。

**判据（先红）**

1. 开启信任代理 + 正确签名 → 请求通过，`request.state.storyide_user` 等于注入值。
2. 签名错误 → 401。
3. 时间戳超窗 → 401。
4. 未开启信任代理 → 带头也不生效，仍走原 session 逻辑。
5. 非 loopback 来源带这些头 → 忽略（不 401，按匿名处理）。

**注意**：A1 只解决「后端相信网关」。**用户是谁、能不能登录，全在独立仓库**。

## 7. A2：vault 实例锁

**现状（实测）**：同一 vault 起两个 app，两个 `/health` 都 200。没有排他锁。

**改法**：

- 新增 新建 `backend/vault_lock.py`（函数 `acquire_vault_lock(vault_root)`）：在 `<vault>/.storyide/instance.lock`
  上做非阻塞 `flock`（POSIX）/ `msvcrt.locking`（Windows），复用
  `backend/execution_admission.py#execution_admission_lock` 的双平台写法。
- 在 `backend/bootstrap/lifecycle.py#create_lifespan` 的启动段获取；拿不到 → 抛
  `VaultInUseError`，`/health` 报 `degraded` 且 `detail` 说明「另一个进程正在使用这个 vault」。
- 进程退出时释放（`flock` 随 fd 关闭自动释放，崩溃也不会留死锁）。

**判据（先红）**

1. 同一 vault 起第二个 app → 启动失败，错误码 `vault_in_use`（不是 500）。
2. 第一个进程退出后，第二个可以启动。
3. 第一个进程被 `SIGKILL` 后，锁自动释放，第二个可以启动。
4. 不同 vault 的两个 app 互不影响（现有 `tests/test_bootstrap_runtime.py#test_two_app_instances_keep_config_and_project_state_in_separate_vaults` 必须仍绿）。

## 8. A3：客户端适配（可选，等独立仓库就绪）

**前提**：`yanxu-server` 的 `/v1/me` 可用。

**实现**：新建 `backend/remote/identity.py`（类名 `RemoteIdentityClient`），只用标准库 `urllib`
（与 `mcp_server/client.py#StoryIDEClient` 同一写法，符合 AGENTS 的「优先标准库」）。

**规则**：

- 服务端不可用 → 返回明确的 `offline` 状态，**不伪造**「已登录」或「已同步」。
- token 只存在内存与 `auth.sqlite3`，**不写入** `story.sqlite3`、备份、Markdown 导出。
- 本地写作在离线态完全不受影响。

**判据**

1. 服务端 503 → 客户端进入 `offline`，本地编辑/保存正常。
2. 服务端恢复 → 下一次请求自动回到 `online`，不需要重启。
3. 备份产物里搜不到 token 字符串。

## 9. 交付顺序与依赖

```
A0-1 ─┐
A0-2 ─┤
A0-3 ─┼─→ A0-6 ─→ A1 ─→ A2 ─→ A3（等独立仓库）
A0-4 ─┤
A0-5 ─┘
```

- A0-1..A0-5 可并行，彼此不冲突。
- A0-6 依赖 A0-2（限流器启用条件先改好，否则 `/openapi.json` 的 404 会掩盖限流问题）。
- A1 依赖 A0-4（会话模型先稳定）。
- A2 独立，可随时插入。
- A3 必须等独立仓库的 `/v1/me` 落地。

## 10. 验证命令

```bash
# 聚焦
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py tests/test_bootstrap_runtime.py
.venv/bin/python -m pytest -q tests/test_http_pages_router.py tests/test_frontend_api_paths.py

# 新增（本计划要求新建的文件）
.venv/bin/python -m pytest -q tests/test_auth_hardening.py
.venv/bin/python -m pytest -q tests/test_trusted_proxy.py
.venv/bin/python -m pytest -q tests/test_vault_lock.py

# 静态
.venv/bin/python -m ruff check backend

# 全量（阶段收口时）
.venv/bin/python -m pytest -q

# 真实 vault 守卫（改了启动/配置，必须跑）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard

# 文档锚点
.venv/bin/python scripts/docs_anchor_check.py docs/superpowers/plans/2026-11-29-multi-author-deployment-plan-a-implementation.md
```

## 11. 明确不做

- 不在本仓库建 `users` 表、`sessions` 表（用户维度）、订阅表。
- 不在本仓库做网关、进程编排、开通/注销、备份调度。
- 不给 53 张故事/文档表 + 46 张 Agent 表加 `owner_id`。
- 不改 `project_id` 的语义（它仍是项目标识，不是归属校验）。
- 不做正文上云、跨设备同步。

## 12. 风险

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| A0-6 关闭 `/openapi.json` 破坏既有测试 | 门禁红 | 已列出两处需改的测试；`app.openapi()` 不受影响 |
| A0-2 的账号冷却状态落盘 | 多进程不一致 | 单 vault 单进程（A2 保证），文件锁足够 |
| A1 的 HMAC 密钥分发 | 泄露即全站可冒充 | 密钥只在网关与后端之间，走环境变量，不进 vault |
| A2 的锁在 NFS 上不可靠 | 双写风险 | 明确要求 vault 在本地盘；NFS 部署不支持 |
| 反代后限流键退化 | 误伤或漏防 | A0-2 已改为优先用户维度 |
| Provider 凭据全局共享 | 串号、账单不清 | 独立仓库的 supervisor 必须覆盖三个环境变量（见 §4.1） |
| 本地模型按 vault 复制 | 磁盘线性增长 | 独立仓库做共享模型目录，或关闭本地推理（见 §4.2） |

## 13. 与独立仓库的接口清单

本仓库需要独立仓库提供、且**只**需要这些：

| 需要 | 用途 | 阶段 |
| --- | --- | --- |
| 网关注入 `X-Storyide-User` + 签名 | A1 信任边界 | A1 |
| 每用户 vault 路径 | supervisor 传 `NOTES_DIR` | 独立仓库 |
| 每用户 Provider/MCP 配置路径 | 覆盖三个环境变量 | 独立仓库 |
| `/v1/me` | A3 客户端适配 | A3 |
| 版本协商头 | 客户端旧版本不误判 | A3 |

其余（登录、会话、设备、审计、订阅、开通、注销、备份）**本仓库一概不实现**。

---

# 实施记录（2026-11-29）

本轮按 §2 的执行口径实现 A0–A3。每条判据先写红、确认红的原因，再实现到绿。
下文只记**与计划不同的地方**和**实现时新发现的事实**，不重复计划里已经写过的设计。

## 1. 状态

| 阶段 | 状态 | 判据 |
| --- | --- | --- |
| A0-1 Cookie `Secure` | 完成 | `tests/test_auth_hardening.py` 4 条 |
| A0-2 登录限流与冷却 | 完成 | 同上 3 条 + `AuthStore` 独立计数 |
| A0-3 CSRF 来源校验 | 完成 | 同上 5 条 |
| A0-4 会话撤销 | 完成 | 同上 3 条（logout-all、改密、旧 cookie） |
| A0-5 登录审计 | 完成 | 同上 1 条（含「库里没有密码原文」） |
| A0-6 收敛暴露面 | 完成 | 同上 4 条 |
| A1 信任边界 | 完成 | `tests/test_trusted_proxy.py` 9 条 |
| A2 vault 实例锁 | 完成 | `tests/test_vault_lock.py` 5 条（含子进程持有、SIGKILL 后释放） |
| A3 远程身份客户端 | 完成（只读） | `tests/test_auth_hardening.py` 4 条 |

新增文件：

```
backend/auth/__init__.py
backend/auth/store.py          sessions / audit / throttle 的唯一 SQL
backend/auth/service.py        登录、撤销、审计的策略
backend/auth/csrf.py           CsrfOriginMiddleware
backend/auth/proxy.py          TrustedProxyMiddleware（与网关同一套 HMAC）
backend/http/machine_surfaces.py  MachineSurfaceMiddleware（认证开启时 404 掉 schema/docs）
backend/http/routers/auth_api.py  /api/auth/logout-all、/api/auth/audit、/api/auth/remote-identity
backend/remote/identity.py     /v1/me 只读客户端（stdlib urllib）
backend/vault_lock.py          跨进程排他锁
```

## 2. 与计划不同的三个决定

### 2.1 登录限流取 10/分钟，锁门取 5 次/5 分钟

计划写的是 `@rate_limit("5/minute")` 叠 5 次锁门。两者都是 429，但 5/分钟的固定窗口
会先于锁门触发，而且窗口一分钟就重置——于是「冷却结束后能登录」这条判据被限流器
自己的窗口卡住，测不出来，线上也会表现成「一分钟后又能猜 5 次」。改成 10/分钟 + 5 次
锁门后，**锁门是实际约束**，限流只是防突发。判据相应改为「第 6 次错误密码返回 429」。

### 2.2 CSRF：不强制所有请求带 token

计划写的是「无 `Origin`/`Referer` 时要求 `X-Storyide-CSRF`」。实现时发现前端有 38 处
`fetch` 各自发请求，没有统一入口；给每一处补头是高风险改动，而浏览器对非安全方法的
同源请求**一定**会发 `Origin`。

最终规则（`backend/auth/csrf.py`）：

1. 有 `Origin` → 必须在 `server.allowed_origins` 里；
2. 无 `Origin` 有 `Referer` → 同规则；
3. 两者都没有，且请求带会话 cookie → 需要 `Sec-Fetch-Site: same-origin` **或**
   `/api/config` 下发的 `csrfToken`；
4. 没有会话 cookie 的请求（API Key、MCP、可信代理客户端）不受这条约束。

这样浏览器路径零改动，API 客户端不被误伤，而「带 cookie 但没有任何来源信号」的写入
仍然被拒。`csrfToken` 由 `HMAC(secret_key, 签名后的会话 cookie)` 得到，脱离该 cookie
无法使用。

### 2.3 `/health` 在认证开启时是三个键，不是「去掉版本」

计划写「只返回 `{status, alive, ready}`」，实测原本有 9 个键
（`alive/app/backup/code/harness/ready/status/ui/version`）。现在认证开启时 `/health`
与 `/health/ready` 都只回 `{status, alive, ready}`，未就绪时仍保留 503 语义，supervisor
的探针不受影响。

## 3. 实现时发现的三个真问题（计划里没写）

1. **factory app 继承了模块级 app 的 docs 路由。** `create_app` 会把
   `_STATIC_APP_ROUTES` 整份复制过去，而那份模板是在模块导入时（认证关闭）抓的，
   于是「认证开启的 factory app」照样有 `/openapi.json` 和 `/api`。已改为复制时跳过
   `_DOCS_ROUTE_PATHS`。
2. **catch-all 把 `/openapi.json` 当 SPA 返回 200。** 即使 FastAPI 不注册 schema 路由，
   `/{full_path:path}` 仍会把 `index.html` 回给这个 URL，看起来像「有 schema」。现在
   catch-all 对 `api`/`openapi.json`/`docs`/`redoc` 直接 404，并且
   `MachineSurfaceMiddleware` 在认证开启时抢先回 404（不经过 require_auth 的重定向）。
3. **vault 真的没有排他锁。** `create_app` 同一 vault 起两个 app 实测两个 `/health`
   都是 200（计划 §3 基线已记）。A2 之后第二个进程在 lifespan 阶段抛
   `VaultInUseError`，SIGKILL 后锁由 OS 释放。

## 4. A1 与网关的签名一致性（实测，不是对照文档）

在 `yanxu-server` 里调用它自己的 `_injection_headers`（该仓库的 `server/gateway.py`），与引擎侧
`backend/auth/proxy.py#signature_for` 对同一组输入比对：

```
输入：user-42 / 1795955655 / POST /api/story/chapters / gateway-shared-secret
网关：8d8d601680bd1972234a38825b8dc09a028ed33ec3da9c9cc872c91850594673
引擎：8d8d601680bd1972234a38825b8dc09a028ed33ec3da9c9cc872c91850594673
```

两者逐字节相同。签名消息是 `f"{user}\n{ts}\n{METHOD}\n{path}"`，`path` 不含查询串，
与网关 `request.url.path` 一致。

另外三条实现决定：

- 只有 `request.client.host` 是 loopback 时才接受注入头；网络来源即使签名正确也 401。
- `trusted_proxy` 开启时，**cookie 会话不再是身份来源**（网关部署里直连引擎端口不该是第二条路）。
- `trusted_proxy` 开启时引擎自己的 `/login` 只回 303/403，不签发一个永远不会生效的会话。

## 5. 配置项（新增）

`config.yaml` 的 `authentication` 段与对应环境变量：

| 键 | 默认 | 环境变量 | 说明 |
| --- | --- | --- | --- |
| `cookie_secure` | `auto` | `AUTHENTICATION_COOKIE_SECURE` | 非 loopback 自动 `Secure`；非 loopback 显式 `false` 拒绝启动 |
| `login_max_attempts` | `5` | `STORYIDE_LOGIN_MAX_ATTEMPTS` | 连续失败次数 |
| `login_lockout_seconds` | `300` | `STORYIDE_LOGIN_LOCKOUT_SECONDS` | 冷却窗口 |
| `trusted_proxy` | `false` | `STORYIDE_TRUSTED_PROXY` | 只信任网关注入的身份 |
| `proxy_secret` | `""` | `STORYIDE_PROXY_SECRET` | 与网关共享的每用户密钥；开启代理时不许为空 |

A3 用 `STORYIDE_IDENTITY_URL` + `STORYIDE_IDENTITY_TOKEN`（只读、不落盘）。

## 6. 验证命令与结果

```bash
# 聚焦（全部通过）
.venv/bin/python -m pytest -q tests/test_auth_hardening.py tests/test_trusted_proxy.py tests/test_vault_lock.py
# 26 + 9 + 5 = 40 条新判据

.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py tests/test_bootstrap_runtime.py \
  tests/test_http_pages_router.py tests/test_frontend_api_paths.py tests/test_security_defaults.py \
  tests/test_r01_contract_probe.py tests/test_http_system_router.py tests/test_harness_startup_readiness.py
# 61 passed

.venv/bin/python -m ruff check backend
# All checks passed

# 全量：见本文件末尾的「全量结果」
```

`tests/test_r01_contract_probe.py` 曾因 `/api/auth/*` 插在注册顺序前面而红（它按**下标**
核对第 17 条路由）。已把 auth 路由追加到 `api_router` 的末尾，既有路由的注册顺序不变。

## 7. 剩余风险 / 未做

- **A3 没有真正接线**：服务端 S3（supervisor、每用户引擎、密钥分发）尚未开始，
  引擎侧没有可用的 `STORYIDE_IDENTITY_URL/TOKEN` 注入方。现在只提供了只读客户端与
  `/api/auth/remote-identity`（未配置时明确回 `not_configured`），不伪造在线。
- **多用户部署仍缺 supervisor 侧的三条纪律**（Provider 凭据按用户隔离、本地模型目录共享、
  反代下限流键）：都在独立仓库，本仓库无法单独保证。
- `auth.sqlite3` 的备份策略：它**刻意不进**项目备份（`create_story_backup` 的清单不含它），
  所以恢复一个 vault 后所有会话失效、需要重新登录。这是想要的行为，但运维要知道。
- 会话表没有定期清理；已撤销的行会一直留着（审计价值）。若长期运行需要归档策略，
  属于 S5 的运维范围。

## 8. 全量结果（最终代码，单独串行跑）

```
.venv/bin/python -m pytest -q
32 failed, 5553 passed, 19 skipped, 1 xfailed in 651.65s

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
[vaultguard] clean: no test touched <REPO>/data/.storyide
32 failed, 5553 passed, 19 skipped, 1 xfailed in 618.51s
```

两次运行的失败集合**逐条相同**，且 vaultguard 判定干净 —— 说明没有一条失败与「测试碰了
作者真实 vault」有关。

这 32 条全部是本轮开始前就存在的环境/在途问题，与本轮触及的模块无关：

- 品牌与版本口径：`VERSION` 是 `0.6.0a1`，而 `test_032_branding`/`test_delivery` 按 `0.6.0`
  与旧主题色（`#2563EB`）断言；favicon 角点颜色也还是旧值。
- 参考样本缺失：`test_reference_integrity`/`test_commit_fixture_integrity` 要的那份 upstream
  树与 fixtures 不在这台机器上（AGENTS 已记：上游整包只挂在作者那台机器）。
- 索引口径：`test_release_paths` 报 Dockerfile 要复制 244 个「工作树里有、索引里没有」的文件 ——
  本轮开始时工作树就有 882 个未提交文件。
- 文档锚点语料：`test_docs_anchor_check` 命中的是 `backend/agent_core/cancellation.py`
  这条早就失效的旧引用。
- 在途的 Harness 接入：`test_agent_*`、`test_ai_providers`、`test_run_turn_phases` 等
  断言的是接入过程中的新契约（`context_dispatched`、`request_id … different payload`、
  `202 vs 409`），与本轮无关。

本轮**造成的** 6 条失败（4 条在 `test_backend_bootstrap`/`test_harness_startup_readiness`，
2 条在 `test_agent_core_boundaries`）已全部修掉：生命周期锁改为从活动配置解析 vault
（测试替身没有 `vault_root` 时跳过），并把 `backend.auth`/`backend.remote` 加进
`pyproject.toml` 的 `packages`、把 `backend/auth/store.py` 加进「只有持久层开连接」白名单。

## 9. 一条会改变作者日常操作的副作用

`tests/` 里有一批用例复用模块级 `main.app`，只在测试里改 `main.config` 的 `notes_dir`，
而 `AppRuntime.vault_root` 仍是导入时解析的 `data/`。A2 的锁按**活动配置**取路径，所以这些
用例现在锁的是临时 vault；连着跑两套 pytest 时也不会再互抢 `data/`。

但是：**当作者本机有一个新版本服务正持有 `data/` 时，同时跑 pytest 会让那些仍解析到
`data/` 的用例在启动阶段拿到 `VaultInUseError`。** 这与 vaultguard 的立场一致（一个进程
同时写一个 SQLite 是数据风险，不是慢一点），也是这轮之前就存在的「测试会打开作者真实
vault」债务。正确修法是把那些用例的 vault 也指到 `tmp_path`，不在本轮范围。

---

# 跨仓库联调（2026-11-30，审计 `yanxu-server` 后）

作者报告 `yanxu-server` 已在 NAS 上以 **identity 角色**运行。核对了对端实现后，发现并修掉两个
会直接阻断真实链路的问题，并做了一次**真实网关 → supervisor → 真实引擎**的端到端验证。

## 1. 对端现状（读了什么，不是转述）

| 对端事实 | 位置 | 与本仓库的关系 |
| --- | --- | --- |
| S0–S5 全部完成；supervisor 每作者一个引擎进程 | `yanxu-server/docs/supervisor.md` | 它启动的就是 `backend.main:app` |
| 每用户环境含 `STORYIDE_TRUSTED_PROXY=1`、`STORYIDE_PROXY_SECRET`、`AUTHENTICATION_ENABLED=true`、派生 `AUTHENTICATION_SECRET_KEY` | `yanxu-server` 的 `server/provisioning/layout.py`（`UserLayout.environment`） | 与 A1 的配置键逐字一致 |
| 每用户 `engine_config.yaml` 已带 A0 的新键（`cookie_secure`/锁门/`trusted_proxy`） | `server/provisioning/engine_config.yaml` | 直接抄自本仓库更新后的 `config.yaml` |
| 健康判定接受 `status ∈ {ok, degraded, healthy}`，`ui.built` 缺失视为可用 | `yanxu-server` 的 `server/supervisor.py`（`classify_health`） | A0-6 的最小 `/health` 恰好满足 |
| 失败分类按引擎 stderr 里的 `vault_in_use` 字面量；只存分类原因，不复制引擎输出 | `yanxu-server` 的 `server/supervisor.py`（`_exit_message`） | **原实现不匹配，见 §2** |
| 网关剥掉客户端 `X-Forwarded-*` 后用自己的值重写，`Origin` 原样转发 | `server/gateway.py` | 决定了 CSRF 的来源判定，见 §3 |
| NAS 只跑 account（identity），不跑网关/引擎 | `docs/implementation/nas-deployment-2026-11-30.md` | 本地客户端直连 NAS 鉴权，引擎留在本机 |

## 2. 修复一：`vault_in_use` 机器可读标记

原 `VaultInUseError` 的消息是 "another StoryIDE process is already using this vault"，
supervisor 在 stderr 里找的是 `vault_in_use`，匹配不上 → 会把「同一 vault 第二进程」当成
普通启动失败，退避重试 3 次才 `failed`，而计划要求这一类**不无限重试**。

消息改为 `vault_in_use: another StoryIDE process ...`。真实引擎实测退出码 3，stderr 含该标记；
接上 supervisor 后 registry 依次记录 `vault_in_use`（第 2 次）→ `vault_in_use; giving up after 3 failures`
（`failed`），网关保持 503「启动中」，不是 502。

判据：`tests/test_vault_lock.py#test_a_second_holder_on_the_same_vault_is_refused` 断言消息含该标记。

## 3. 修复二：网关后面的公开 Origin

浏览器在网关的公网域名下 POST 时，`Origin` 是 `https://story.example.com`，而引擎只认识
`127.0.0.1:<port>`，`server.allowed_origins` 里也没有公网域名 → A0-3 的 CSRF 会把**每一次保存**
判成跨站。对端的 Docker smoke 只验了 GET（`/`、`/api/config`、`/health`），所以没暴露。

引擎侧修法（`backend/auth/csrf.py#CsrfOriginMiddleware._accepted_origins`）：在
`trusted_proxy` 开启、peer 是 loopback 时，把网关重写后的
`X-Forwarded-Proto` + `X-Forwarded-Host` 也算作可接受来源。安全性来自「网关是唯一能改写这两个头的
进程」——客户端自带的同名头在网关就被剥掉了。

判据（`tests/test_trusted_proxy.py`）：
公开 Origin 经网关写入 → 200；伪造 Origin → 403；未开 `trusted_proxy` 时 `X-Forwarded-*` 不扩白名单 → 403。

## 4. 真实链路验证（不是 Docker，直接在本机跑对端 CLI）

步骤：`yanxu-server` 的 `create-user` → `serve`（账号）→ `gateway`（supervisor，`YX_SERVER_ENGINE_COMMAND`
指向本仓库 `.venv` 的 uvicorn）→ 账号登录拿 Bearer → 经网关访问。

| 检查 | 结果 |
| --- | --- |
| 首次请求（冷启动） | 503「启动中」 |
| 第二次（约 2s 后） | `/api/config` **200**，返回真实引擎配置 |
| 网关 `/` | **200 HTML** |
| `POST /api/auth/logout-all`，`Origin: http://127.0.0.1:8899` | **200**（§3 的修复生效） |
| 同请求伪造 `Origin: https://evil.example` | **403** |
| registry | `state=ready`，`pid`/`port` 已记录，无 secret 列 |
| 杀掉网关后 | 引擎随 reaper 退出，无残留 `uvicorn backend.main:app` |
| 手工占住同一 vault 再让 supervisor 启动 | `last_error=vault_in_use` → 3 次后 `failed`，前端始终 503 |

引擎侧 stderr 同样确认：第二进程退出码 3，消息以 `vault_in_use:` 开头。

## 5. 仍未接线：本机客户端还没有「登录 NAS」这一步

NAS 上跑的是 identity 角色（`/v1/auth/login`、`/v1/me`、设备、改密），本仓库的 A3 只有
**只读** `/v1/me` 客户端和 `/api/auth/remote-identity` 状态查询，没有登录表单、token 存储与刷新。
所以「NAS 鉴权已启动」目前只到「服务端可用」，还没有连到作者面前的界面。

要接通需要三个决定（属于产品/客户端，不是本仓库的安全层）：

1. 登录界面放哪：Electron 启动窗口，还是引擎 Web 的 `/login` 分身？
2. token 存哪：OS 钥匙串（推荐）或内存；**都不能进 vault / 备份 / 导出**。
3. 离线怎么写：NAS 不可达时必须能继续本地写作，A3 已把 `offline` 与 `unauthorized` 分开，
   但 UI 还没消费这两个状态。

---

# NAS 身份服务接入（2026-11-30，A3 完成）

作者确认 `yanxu-server` 已在 NAS 上以 identity 角色运行（`http://10.0.0.110:18080`，
`/healthz` 实测 `{"status":"ok","database":"ok","schema":"004_admin"}`）。本轮把引擎侧
从「只读 `/v1/me` 客户端」补成可用的登录链路。

## 1. 三条产品决定（已实现）

| 决定 | 选择 | 理由 |
| --- | --- | --- |
| 登录界面放哪 | 引擎 Web 的 `/login`（桌面壳与浏览器共用），由引擎服务端转发登录 | 浏览器始终同源；不用改 Electron；UI 构建缺失时也能登录（页面服务端生成） |
| token 存哪 | refresh token 加密存 `<config dir>/storyide/identity/tokens.json`（0600，密钥文件同目录）；access token 只在内存 | 复用 provider 注册表的 Fernet + 原子写 primitive；**不进 vault**，所以备份/导出/换机都不会带走会话 |
| 离线怎么写 | NAS 不可达时本地会话继续有效，状态显式 `offline`；只有 401 才清 token、要求重登 | 本地优先：账号服务是身份来源，不是写作前置条件 |

## 2. 实现

新增：

```
backend/remote/token_store.py      IdentityTokenStore（加密、0600、原子写、跨进程锁）
backend/remote/identity.py         IdentityClient：login/refresh/logout/me + 错误分类
backend/remote/identity_service.py sign_in / sign_out / access_token / status / 配置快照
backend/http/routers/identity_api.py  /api/auth/identity/status|logout（登录表单仍走 /login）
tests/test_identity_client.py      17 条判据（存储、客户端、模式、离线、CSRF、暴露面）
frontend/src/services/identity.ts  状态探测
```

改动：

- `backend/bootstrap/config.py`：新增 `identity` 段（`url`、`device_name`）与
  `STORYIDE_IDENTITY_URL` / `STORYIDE_IDENTITY_DEVICE_NAME`；URL 必须是 http(s)。
- `backend/auth/service.py`：`auth_required_in`（本地密码或身份模式都要求登录）、
  `session_password_tag`（身份模式按 `identity:<user_id>` 派生）、`start_identity_session`、
  `audit_identity_failure`。
- `backend/http/dependencies.py`：`auth_enabled()` 改为「本地密码 **或** 身份模式」。
- `backend/http/routers/pages.py`：身份模式的登录页（服务端生成，邮箱+密码）与登录分支；
  本地密码分支保持原锁门语义。
- `backend/http/routers/system.py`：`/api/config` 增加 `identity: {configured, signedIn, email, displayName}`
  （只读本地事实，不探测 NAS）。
- `backend/main.py`：身份模式也算「需要认证」，因此 CSRF、machine-surface、`/openapi.json`
  收敛与详细 `/health` 收敛同样生效；公开登录路由在受保护 API 之前注册。
- `frontend/src/App.tsx` + `services/config.ts`：账号模式加载时探测一次状态，`offline`
  显示「作品仍保存在本机」，`unauthorized` 显示「重新登录」（链接 `/login`）；横幅在
  `ErrorBoundary` 之外，不改变根级兜底。

## 3. 会话语义（为什么不需要额外的撤销表）

- 身份模式的本地会话用 `identity:<user_id>` 作为 password tag；登出或远端 401 会清空 token
  存储 → tag 变化 → 下一次 `require_auth` 让所有本地会话 401，并顺手撤销该行。
- NAS 不可达时 tag 不变，本地会话继续有效；access token 过期后刷新失败（offline）同样
  不清 token，等恢复后自动继续。
- 每个请求只查本地 `auth.sqlite3`，**不**访问 NAS；只有登录、状态页和过期刷新会出网。

## 4. 验证

新增判据（`tests/test_identity_client.py`，17 passed）：

- token 存储：round-trip、密文不含明文 token、0600、损坏即「未登录」、`clear` 幂等、
  路径在 vault 之外且可被 `STORYIDE_IDENTITY_STORE` 覆盖；
- 客户端：登录 JSON/设备名、401 `invalid_credentials`、429 `locked` + `Retry-After`、
  网络错误 `offline`、refresh 轮换、refresh 被撤销 `unauthorized`、logout 已失效仍可清理；
- 模式：身份模式下无本地密码也要求登录、登录后 `/api/config` 200、错误口令与离线是不同
  code、锁门是 429 页、状态 `ok/offline/unauthorized` 与「离线仍可写」「撤销后 401」、
  登出清 token 并让本地会话失效、身份模式同样关闭 schema 与详细健康信息、写请求仍需来源信号。

前端：`npx vitest run` → **2020 passed**（新增离线横幅与重新登录链接两条）；typecheck 通过。

真实 NAS 链路（本机引擎 → NAS，不伪造）：

| 检查 | 结果 |
| --- | --- |
| 未登录 `/api/config` | 401 |
| `/login` | 200，含 `name="email"` |
| 错误口令 POST（真实 NAS） | 303 → `/login?error=invalid_credentials`，未写入任何 token 文件 |
| NAS 不可达（`127.0.0.1:9`） | 303 → `/login?error=identity_offline` |

## 5. 最终门禁（identity 轮）

```
.venv/bin/python -m pytest -q
32 failed, 5573 passed, 19 skipped, 1 xfailed        # 失败集合与上一轮逐条相同（既有环境/在途问题）

PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
[vaultguard] clean: no test touched .../data/.storyide
32 failed, 5573 passed, 19 skipped, 1 xfailed        # 与上面同一集合

.venv/bin/python -m ruff check backend              # All checks passed
npm --prefix frontend run typecheck                 # 通过
npx vitest run                                      # 2020 passed
npm --prefix frontend run build                     # 通过（357 个产物）
npm --prefix frontend run test:browser              # 367 passed
```

实现期间有一次测试把 token 写进了开发机真实的
`~/Library/Application Support/StoryIDE/identity/`（因为 `STORYIDE_IDENTITY_STORE` 只经过
`load_config_snapshot(environ=...)`，没有进 `os.environ`）。已删除该目录，并把测试改成
autouse fixture 强制指向 `tmp_path`；vaultguard 之后确认没有第二次泄漏。

## 6. 仍未做

- **真实账号的完整登录**需要作者在 NAS 上开通的账号口令；本轮只用无效口令验证了
  「引擎 → NAS → 错误分类」这一段，没有在 NAS 上创建测试用户（不写作者的账号库）。
- 桌面壳没有单独的登录窗口：它加载的仍是引擎页面，所以登录流程已覆盖；如果将来要把
  token 放进 OS 钥匙串，需要 Electron 侧改动，属于客户端增强。
- 设备列表/改密页面尚未在引擎 UI 呈现；服务端接口已具备，属于后续 UI 工作。

---

# 新建账号 → 登录链路验证（2026-11-30 晚）

作者要求验证「新建账号登录」整条链路。NAS 上创建账号需要 `sudo docker compose ... exec`
（NAS 的 `sudo` 要密码，容器内 `YX_SERVER_ADMIN_TOKEN` 为空且账号服务没有自助注册），
所以本轮用**同一份 `yanxu-server` 代码**在本机起了账号服务（临时 DB、`YX_SERVER_ROLE=identity`），
用它的 CLI 新建账号，再让引擎以 identity 模式连上去，逐段验证。除网络位置外，服务端代码、
契约、数据库 schema 与 NAS 上那份完全一致。

## 1. 服务端（新建账号本身）

| 检查 | 结果 |
| --- | --- |
| `yanxu-server create-user --email e2e-new@yanxu.local` | 新建 `usr_cd96ee…` |
| `POST /v1/auth/login` 错误口令 | 401 `invalid_credentials` |
| `POST /v1/auth/login` 正确口令 | 200，返回 access/refresh + user（`status: active`） |
| `/healthz` | 200，`schema 004_admin` |

## 2. 引擎（identity 模式，走真实 HTTP，不 mock）

| 检查 | 结果 |
| --- | --- |
| 未登录 `/api/config` | 401 |
| 错误口令提交 `/login` | 303 → `/login?error=invalid_credentials` |
| 正确口令提交 `/login` | 303 → `/` |
| 登录后 `/api/config` | 200，`identity: {configured:true, signedIn:true, email, displayName}` |
| `/api/auth/identity/status` | 200 `{"status":"ok","user":{…}}` |
| token 文件 | `tokens.json` + `tokens.key`，均 0600；文件里搜不到 `yxrt_`/`yxat_` 明文 |
| 重启引擎（同一 vault/secret/store） | 旧 cookie 仍有效，`/api/config` 200 |
| 强制 access 过期后请求状态 | 触发刷新：refresh token **已轮换**，新 access 被服务端接受（`/v1/me` 200） |
| `/api/auth/identity/logout` | `{"signed_out":true,"remote_revoked":true,"revoked_sessions":1}` |
| 登出后本地会话 / 旧 access | 401 / 服务端 401 |
| 登出后 token 文件 | 已删除 |
| 在服务端撤销该设备 | 引擎状态转 `unauthorized`、本地会话 401、token 文件被清除 |
| 删除账号后登录 | 401 `invalid_credentials` |

## 3. 审计与边界

- 引擎 `auth.sqlite3` 的审计：`login/bad_password`（`identity:invalid_credentials`）、
  `login/ok`（`identity`）、`logout_all/ok`；库文件里搜不到口令或 `yxrt_`。
- 服务端 `audit`：`login/bad_password`、`login/ok`、`refresh`、`device_revoke`、`logout`、
  `user_deleted`；账号库文件里搜不到口令或 `yxat_`/`yxrt_`。
- 临时账号已用 `delete-user` 删除（`{"users":1,"sessions":3,"devices":2}` 清理），
  临时目录与进程已清理，开发机真实配置目录没有留下 token 文件。

## 4. NAS 上重复这一步仍缺一个入口

要在这台 NAS 上原样跑一遍，需要下列任意一项（都不该写进仓库）：

1. NAS 的 `sudo` 口令，用来 `docker compose ... exec ... create-user`；
2. 在 `http://10.0.0.110:18080/admin` 用管理员口令新建一个测试账号（初始口令只显示一次）；
3. 给容器配置一个非空 `YX_SERVER_ADMIN_TOKEN`，用 `/v1/admin/users` 建号。

拿到任一项后，把 `identity.url` 指向 `http://10.0.0.110:18080` 即可复跑本文 §2 的步骤。

---

# 邀请码注册（2026-12-01）

作者选择「邀请码注册」而不是开放注册。两端一起做：账号服务签发/校验一次性邀请码，
引擎在 identity 模式的登录页提供注册表单，成功后直接登录。

## 1. 账号服务（`yanxu-server`）

契约先行（`docs/api-v1.md`）：

- 公开端点 `POST /v1/auth/register`：`email`、`password`、`invite_code`、可选
  `display_name`/`device_name`；成功 `201` 返回与登录相同的 token 对并下发 Cookie。
- 失败语义：`401 invalid_invite`（无效/已用/已撤销/已过期**同一响应**）、`409 email_taken`、
  `400 weak_password` / `invalid_email`、`429 locked`（独立来源地址预算）。
- 管理 API：`POST /v1/admin/invites`（明文只出现一次）、`GET /v1/admin/invites?status=`、
  `DELETE /v1/admin/invites/{invite_id}`（只能撤销未使用的）。
- 迁移 `005_invite_codes`：`invite_codes` 表（只存 SHA-256、`used_by`、`revoked_at`），
  并把 `login_throttle.scope` 的 CHECK 扩为 `('email','ip','register')`。
- 审计扩展：`register`、`invite_created`、`invite_revoked` 事件；
  `invalid_invite`、`email_taken`、`weak_password` 结果；detail 只放原因码。
- 管理界面 `/admin/invites`：签发（明文只显示一次）、按状态筛选、撤销未使用码。

## 2. 引擎（本仓库）

- `IdentityClient.register()` + `identity_service.register()`：调用 `/v1/auth/register`，
  把返回的 refresh token 写入既有的加密存储（vault 之外，0600），access token 只在内存。
- `GET /login` 的 identity 页新增「用邀请码注册」表单（服务端生成，无 UI 构建依赖）；
  `POST /register` 校验成功后直接开本地会话并跳 `/`。
- 错误映射：无效码/邮箱已用/弱密码分别回到登录页并显示不同提示；锁门是 429 页；
  NAS 不可达仍是 `identity_offline`；引擎不保存邀请码。
- 路由顺序契约（`test_http_pages_router`、`test_r01_contract_probe`）已更新：`/register`
  位于 `/login` 之后、`/logout` 之前。

## 3. 验证

账号服务：`221 passed`（新增 11 条注册/邀请码判据 + 1 条管理界面判据），`ruff` 全绿。

引擎：

```
.venv/bin/python -m pytest -q
32 failed, 5576 passed, 19 skipped, 1 xfailed      # 失败集合与上一轮逐条相同（既有环境/在途问题）
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard
[vaultguard] clean；同一 32 条失败
.venv/bin/python -m ruff check backend              # All checks passed
```

`tests/test_identity_client.py` 20 passed（新增注册页、成功注册、四类错误映射、锁门）。

真实端到端（本机账号服务 + 本机引擎，同一份服务端代码）：

| 检查 | 结果 |
| --- | --- |
| 管理员 `POST /v1/admin/invites` | 201，`yxinv_…` |
| 引擎 `/login` | 含 `name="invite_code"` |
| 引擎 `POST /register`（真实码） | 303 → `/`；`/api/config` 200，`signedIn` |
| `/api/auth/identity/status` | `ok`，邮箱/显示名正确 |
| token 文件 | 无 `yxrt_` 明文 |
| 重复使用同一码 | 303 → `/login?error=invalid_invite` |
| 新账号直接登录服务端 | 200（注册的密码可用） |
| 邀请码行 | `used_by` = 新账号，库内无明文码/密码 |
| 管理界面 `/admin/invites` | 200；表单签发返回 201 且显示一次明文 |

## 4. 部署注意

NAS 上的容器需要重建才会带上迁移与新页面：

```
cd /home/<author>/yanxu-deploy/yanxu-server
sudo docker compose -p yanxu-server --env-file .env -f deploy/compose.identity.yaml up -d --build
```

`005_invite_codes` 会在启动时自动应用；`/healthz` 的 `schema` 从 `004_admin` 变为
`005_invite_codes`。现有账号、会话、审计不受影响（迁移只新增表/重建计数表）。

---

# 登录页与账号入口（2026-12-01，按设计稿实施）

作者审核通过设计稿（`docs/design/proposals/2026-12-01-login-and-account-entry.md`）后开工。
两个变化：登录页不再是两块硬编码深色的 HTML；侧边栏「设置」下出现账号入口。

## 1. 登录页

- 新 `backend/http/login_page.py` 统一渲染本地密码 / 账号登录 / 邀请码注册 / 锁定四种状态；
  颜色常量与 `frontend/src/design/globals.css` 逐值对齐，单测拦漂移。
- 删掉 `frontend/public/login.html`：`/login` 不再依赖 `frontend/dist`，缺产物也能 200；
  模式切换是普通链接（`/login?mode=register`），无 JS。
- 版面是审核稿的 A 案：14px 圆角窗口卡 + 340px 扉页（品牌锁合 132、定位语、版本/本地优先）
  + 表单面；移动端收成 56px 品牌行，字段/按钮 36，390 无横向滚动。
- 429 锁定页复用同一个壳（`Retry-After`、禁用表单）。
- 品牌锁合与 favicon 仍走 `/static/`；浅色 `logo.svg`、深色 `logo-dark.svg`。

## 2. 侧边栏账号入口

- 展开态：设置行下 4px，44px 行 = 28px 圆形头像（墨青 tint + 姓名首字）＋ 显示名 / 状态 +
  邮箱 ＋ ⋯；本地模式用书页图标 + 「本地工作区 / 未连接账号服务」。
- 折叠态：**原有图标一个没改**，只在设置图标下新增 28px 头像（作者明确要求），状态点叠在
  右下角；触控热区 44。
- 菜单（portal，`role=menu`）：头部身份卡；离线时「重新检查连接」，失效时「重新登录」，
  在线时「切换账号」；「退出登录」红色；Esc 关闭并归还焦点，点击外部关闭。
- App 把 `/api/config.identity` + `/api/auth/identity/status` 映射成四种状态；退出登录按模式
  调 `POST /api/auth/identity/logout` 或 `POST /logout`，随后回 `/login`。

## 3. 验证

```
pytest tests/test_login_page.py tests/test_backend_bootstrap.py tests/test_identity_client.py
59 passed
ruff check backend                                   All checks passed
vitest（全量）                                        2029 passed
vitest src/design（缩放/圆角/色板守卫）                75 passed
playwright login-page.spec.ts                        4 passed
playwright（全量）                                    372 passed
pytest -q                                            5585 passed；32 failed 与上一轮逐条相同
PYTHONPATH=tests pytest -q -p vaultguard             clean；同一 32 条
```

浏览器判据：密码页在 390 无横向溢出；「邀请码注册」链接直达注册表单；无效邀请码的
`role="alert"` 文案可见；浅色与深色的 `body` 背景确实不同。

登录页浅色/深色实机截图与账号入口截图（Chrome，非设计稿）在
`docs/design/proposals/` 的 `preview-*.png` 与本轮验证记录中。

---

# 账号服务迁移 HTTPS（18443）后的客户端鉴权连接

2026-12-01。NAS 上的 `yanxu-server` 从 `http://10.0.0.110:18080` 换到
`https://10.0.0.110:18443`（自签证书），引擎侧因此要能"走 HTTPS + 只信任这一张证书"。
服务端契约（`/v1/auth/*`、`/v1/me`）没有变化，所以这一轮只动引擎的客户端与配置。

## 1. 改了什么

- **TLS 信任**：`IdentityClient` / `RemoteIdentityClient` 新增 `ca_bundle`。有值时用
  `ssl.create_default_context(cafile=...)`，为空时用平台信任库；**从不关闭校验**
  （没有 `rejectUnauthorized=false` 这类开关）。自签证书靠"点名信任"通过，主机名
  不符或证书过期照样失败。
- **失败分类**：证书被拒（`CERTIFICATE_VERIFY_FAILED`）与 CA 文件不可读都是
  `IdentityError("tls_config")`，和 `offline` 分开——前者是本地信任配置问题，不该让
  作者以为"等 NAS 恢复"就好。登录页给专门的文案（`/login?error=identity_tls`），
  `/api/auth/identity/status` 仍报 `offline`（写作继续）并把原因放进 `detail`。
- **配置**：新增 `identity.ca_bundle`（env `STORYIDE_IDENTITY_CA`）。`identity.url` 的
  示例注释改成 `https://10.0.0.110:18443`。
- **HTTP 部署不变**：URL 是 `http://` 时不读 CA 文件，局域网明文部署照旧可用。
- **换 URL 会登出一次**：token 存储里记着签发它的 base URL，`current_tokens` 对不上就
  当作未登录。这是既有的防串线语义，迁移时按预期生效。

## 2. 验证

```
.venv/bin/python -m pytest -q tests/test_identity_client.py                 28 passed
.venv/bin/python -m pytest -q tests/test_login_page.py tests/test_auth_hardening.py \
    tests/test_trusted_proxy.py tests/test_backend_bootstrap.py             73 passed
.venv/bin/python -m pytest -q                                              5593 passed / 32 failed
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard                5593 passed / 32 failed
ruff check（本轮 6 个文件）                                                  All checks passed
```

全量的 32 条失败是既有基线（品牌资源、agent harness、commit fixtures、docs anchors、release
paths 等），与本轮无关；其中 4 条顺序敏感的用例单跑必过（`test_code_freshness`、
`test_code_staleness_surface`、`test_harness_startup_readiness`、
`test_backend_bootstrap::test_liveness_and_readiness_are_separate_endpoints` 共 18 passed），
所以另一次全量出现 36 条是同一批浮动，不是新增回归。vaultguard 那一轮没有触碰
`data/.storyide/`。

新增的 HTTPS 判据不是 mock 出来的：测试里用一份临时自签证书起**真的 HTTPS 监听器**，
证明三件事——不信任时失败（且不是"登录成功"）、`ca_bundle` 指过去就能登录并调 `/v1/me`、
CA 路径写错是 `tls_config`；另外端到端跑 `/login` 303 + `/api/config.signedIn=true`。

## 3. NAS 侧要配合的两步

> 已由下一节取代：正式入口改成公网域名 `https://yanxu.983226.xyz:8443`（Cloudflare
> 边缘证书），`STORYIDE_IDENTITY_CA` 留空。本节保留为当时直连 `:18443` 自签证书的记录。

1. 每用户环境/配置里把 `STORYIDE_IDENTITY_URL` 指到 `https://10.0.0.110:18443`。
2. 加 `STORYIDE_IDENTITY_CA=~/yanxu-deploy/yanxu-server/deploy/tls/cert.pem`
   （或系统信任库导入同一张证书）。私钥 `key.pem` 不分发。

---

# 正式入口改为公网域名（Cloudflare，:8443）

2026-12-01 当天追加。作者把账号服务从直连 NAS 的 `:18443` 自签证书改成公网入口：

```text
https://yanxu.983226.xyz:8443/admin   （管理网页）
https://yanxu.983226.xyz:8443/v1      （客户端 API）
```

证书由 Cloudflare 边缘提供（Google Trust Services `WE1`，CN=`983226.xyz`，
SAN=`983226.xyz` / `*.983226.xyz`），所以**引擎侧不再需要 `ca_bundle`**：
`ssl.create_default_context()` 用系统信任库就能过。NAS `.env` 已经
`YX_IDENTITY_ORIGIN`/`YX_IDENTITY_HOST` 指到新域名并重建了 `account` 容器，
`/healthz` 报 `schema 006_admin_security`。

## 1. 客户端要改的只有地址

- `STORYIDE_IDENTITY_URL=https://yanxu.983226.xyz:8443`（或 `config.yaml` 的
  `identity.url`）。
- `STORYIDE_IDENTITY_CA` **留空**；`identity.ca_bundle` 继续保留，给以后局域网自签部署用。
- 地址从 `:18080`/`:18443` 换到新域名同样会按 base URL 让所有人登出一次。
- 不要用裸域名 `https://yanxu.983226.xyz`：443 到源站仍是 522，配置成不带端口会表现成"服务离线"。

## 2. 实测发现并修掉的真问题：Cloudflare 1010 拦掉 urllib 默认 UA

用真实客户端打公网入口时，`GET /v1/me` 拿到 **403**，而裸 socket 打同一个 URL 是 401。
原因是 Cloudflare 的浏览器签名过滤把 urllib 的默认 `User-Agent: Python-urllib/3.12`
判成机器人，回 `error code: 1010 / Access denied`；换成任意自有 UA 即恢复 401。
这个 403 会被客户端映射成 `unexpected`，现场表现就是"登录总是失败、又不是密码错"。

修法：`IdentityClient` 与 `RemoteIdentityClient` 都显式发送
`User-Agent: yanxu-story-engine`（`backend/remote/identity.py#USER_AGENT`），
并加两条判据锁住"不能再退回 stdlib 默认 UA"。这也顺带让账号服务侧能区分引擎流量。

## 3. 对公网入口的实测（2026-12-01，本机 DNS 未解析该域名，TCP 连到 Cloudflare 边缘
`172.67.195.131:8443`，SNI/证书校验仍用域名）

| 探针 | 结果 |
| --- | --- |
| `ssl.create_default_context()` 握手 | TLSv1.2，证书 `WE1`/CN `983226.xyz`，有效期至 2027-02-06 |
| `GET /healthz` | 200 `{"status":"ok","database":"ok","schema":"006_admin_security"}` |
| 引擎客户端 `GET /v1/me`（假 token） | `IdentityError("unauthorized", 401)` |
| 引擎客户端 `POST /v1/auth/login`（不存在的账号） | `IdentityError("invalid_credentials", 401)` |
| urllib 默认 UA 的同一请求 | **403 Cloudflare 1010**（已修为自有 UA） |

最后一行就是本轮唯一的代码改动来源。登录探针只发了一次，账号不存在（`@invalid.example`），
只在账号服务里留下一条 `bad_password` 审计，不影响任何真实作者。

上面的表只证到"失败路径"：401 能被正确分类。**成功路径由作者实测闭环**——2026-12-01 用真实
账号在本地 web 版（`127.0.0.1:8000`，`STORYIDE_IDENTITY_URL=https://yanxu.983226.xyz:8443`）
登录成功，随后进入工作区。本地 web 版现在是唯一实例、日志 `/private/tmp/yanxu-web6.log`。

同时清掉了一个迁移残留：重启前监听 8000 的进程环境仍是 `http://10.0.0.110:18080`，是别的上下文
启动的；若再有启动脚本沿用那个值，客户端会静默指回已下线地址，所以启动行里的
`STORYIDE_IDENTITY_URL` 必须一起改。

## 4. 验证

```
.venv/bin/python -m pytest -q tests/test_identity_client.py                 30 passed
.venv/bin/python -m pytest -q tests/test_login_page.py tests/test_auth_hardening.py \
    tests/test_trusted_proxy.py tests/test_backend_bootstrap.py             73 passed
```

`ruff check backend/remote/identity.py tests/test_identity_client.py` 全绿。
本机对新域名的 DNS 解析被拦（`gaierror`），所以公网联通性是按上面的 IP+SNI 方式验证的；
解析正常的环境里客户端不需要任何额外配置。

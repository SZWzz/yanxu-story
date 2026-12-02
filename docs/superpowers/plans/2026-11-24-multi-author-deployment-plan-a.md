# 方案 A：多作者独立工作区（账号 + 每用户一进程）

- 日期：2026-11-24
- 状态：**提案，待作者裁定**；未实施
- 适用场景：几个作者各写各的作品，互不共享正文，但共用一台服务器/一个域名
- 不适用：同一本书多人同时编辑（见[方案 B](2026-11-24-collaborative-authoring-plan-b.md)）

## 1. 结论先行

**不改数据模型。** 用「一个用户 = 一个 vault = 一个后端进程」做隔离，账号与路由放在进程之外。

理由是这个仓库已经具备全部前提，只是没人把它们用在服务端：

| 已有能力 | 位置 | 为什么够用 |
| --- | --- | --- |
| 多 app 实例、各自独立配置与项目状态 | `backend/main.py#create_app`、`tests/test_bootstrap_runtime.py#test_two_app_instances_keep_config_and_project_state_in_separate_vaults` | 一个进程内多 vault 已被测试证明隔离 |
| 单 vault 单进程的生命周期管理 | `desktop/src/sidecar.js#SidecarSupervisor` | 分配端口、等 `/health`、优雅关闭、清孤儿进程 |
| 端口与健康判定 | `desktop/src/ports.js#findFreePort`、`#classifyHealth` | 现成的「不是 200 就算成功」判据 |
| 每 vault 独立的执行配额 | `backend/execution_admission.py#MAX_ACTIVE_RUNS_GLOBAL`、`#execution_admission_lock` | 锁文件落在各自 `state_dir`，天然按用户隔离 |
| 每 vault 独立的密钥与备份 | `backend/provider_credentials.py#provider_credentials_path`、`backend/story_backup.py#create_story_backup` | Provider Key 与备份本来就不跨 vault |

**反方案（明确不做）**：给 53 张故事/文档表 + 46 张 Agent 表加 `owner_id`，再逐个改 357 个路由。
那是最贵的中间态：有登录但数据仍按客户端传来的 `project_id` 全局可见（`project_id` 是查询参数，
出现在 360 处），任何登录用户改一个参数就能读别人的稿子。**看起来安全，实际不安全，比没有用户系统更糟。**

## 2. 目标架构

```
浏览器
  │  HTTPS（TLS 终止在反代）
  ▼
反向代理 / 网关  ← 会话校验、用户→vault 路由、限流、审计
  │  loopback，带内部签名头
  ▼
supervisor（照搬 desktop/src/sidecar.js 的模型）
  │  每用户一个子进程，独立 NOTES_DIR
  ▼
backend.main:app  ← 业务代码基本不动
```

三条硬规则：

1. **网关是唯一鉴权点。** 后端进程只监听 loopback，只信任网关注入的 `X-Storyide-User`（带 HMAC）。
   后端自己的 `require_auth` 保留为纵深防御，不作为主鉴权。
2. **一个 vault 只允许一个后端进程。** 现在没有 vault 级排他锁（只有 `execution-admission.lock`
   用于准入串行化），supervisor 必须自己保证，否则两个进程同时写同一个 SQLite 会互相踩。
3. **账号服务独立仓库。** 按[既有路线图](2026-09-07-user-mode-server-platform-long-term-roadmap.md#L23)：
   独立版本、独立数据库、独立发布回滚。本仓库只加一个 Remote Adapter 客户端。

## 3. 分阶段实施

### A0：先补上「能上公网」的 5 个洞（约 3–5 天）

这些是**无论选 A 还是 B 都必须做**的，且不涉及数据模型。

| # | 洞 | 现状 | 改法 |
| --- | --- | --- | --- |
| 1 | Cookie 不加密传输 | `https_only=False` 写死两处（`backend/main.py#create_app` 与模块级 `SessionMiddleware` 各一处） | 由配置决定；非 loopback 部署强制 `True` |
| 2 | 登录可爆破 | `/login` 无 `@rate_limit`（`backend/http/routers/pages.py#login`），且限流器默认只在 `DEMO_MODE` 下启用（`backend/http/rate_limits.py#create_limiter` 的 `enabled` 参数由 `DEMO_MODE` 决定） | 登录单独限流（如 5/分钟/IP + 账号维度），限流器改为「认证开启即启用」 |
| 3 | 无 CSRF 防护 | 只有 `same_site=lax`（`backend/main.py#create_app` 里的 `SessionMiddleware`） | 状态变更请求校验 `Origin`/`Sec-Fetch-Site`，或加双提交 token |
| 4 | 会话无法撤销 | 会话里只有一个布尔 `authenticated`（`backend/http/dependencies.py#require_auth`） | 会话表 + 改密/登出全部设备 |
| 5 | 无登录审计 | 无 | 记录成功/失败、IP、UA、时间；失败告警 |

**判据（先红）**

1. 非 loopback 且 `https_only=False` 时启动失败，错误信息点名配置项。
2. 连续 6 次错误密码后第 7 次返回 429，且正确密码在冷却期内也被拒。
3. 跨站 `POST /api/...`（伪造 `Origin`）返回 403。
4. 改密后旧会话的下一个请求返回 401。
5. 登录成功与失败各产生一条可查询的审计记录。

### A1：账号服务（独立仓库，约 2–3 周）

最小 API 契约（版本化，`/v1`）：

```
POST /v1/auth/login          → {access_token, refresh_token, expires_in}
POST /v1/auth/refresh        → 新 access_token
POST /v1/auth/logout         → 撤销当前会话
GET  /v1/me                  → {user_id, email, display_name, status}
GET  /v1/me/devices          → 设备/会话列表
DELETE /v1/me/devices/{id}   → 撤销
POST /v1/admin/users         → 开通（管理员）
DELETE /v1/admin/users/{id}  → 注销（含数据导出/删除流程）
```

**边界（照抄路线图，不许走样）**

- 服务端**不存正文**、不存 Provider Key、不存 Story Commit。
- 服务端只存：身份、会话、设备、用户偏好、订阅权益（若将来有）。
- 服务端不可用时，客户端必须显示「离线」，**不得**伪造「已同步」或「订阅有效」。
- token 不写入项目数据库、备份、Markdown 导出。

**判据**

1. access token 过期后，refresh 成功且旧 token 失效。
2. 撤销设备后该设备的 refresh 立即失败。
3. 账号删除后，服务端不再保留任何可识别身份的数据（除法定留存）。
4. 服务端 503 时，客户端进入明确的离线态，本地写作不受影响。

### A2：supervisor（约 1–2 周）

把 `desktop/src/sidecar.js` 的模型搬成服务端守护进程：

```
每个用户：
  vault 目录      /srv/yanxu/vaults/<user_id>/
  端口            动态分配（findFreePort）
  启动            NOTES_DIR=<vault> STORYIDE_HOST=127.0.0.1 PORT=<port>
  健康            /health 的 status=healthy 且 ui.built=true 且 ready=true
  空闲回收        无请求 N 分钟后优雅停止（保留 vault）
  崩溃            指数退避重启，连续失败进入 failed 态并告警
```

**必须解决的三个新问题**（桌面端不需要考虑，服务端必须）：

| 问题 | 现状 | 处理 |
| --- | --- | --- |
| 冷启动 968ms、RSS 130MB（见 `docs/superpowers/plans/2026-11-23-backend-remediation-plan.md` 的基线表） | 每用户一进程 | 空闲回收 + 预热池；按 10–30 用户/4GB 规划 |
| 无 vault 排他锁 | 两个进程可同时开同一 vault | supervisor 持有 `<vault>/.storyide/instance.lock`，拿不到就拒绝启动 |
| 端口与进程泄漏 | 崩溃后子进程残留 | 进程组 + 父进程死亡信号（Linux `PR_SET_PDEATHSIG`，macOS 用 supervisor 轮询） |

**判据**

1. 同一 vault 启动第二个实例被拒绝，错误码明确（不是 500）。
2. 杀掉 supervisor 后，所有子进程在 10 秒内退出，无孤儿。
3. 空闲回收后再次访问，冷启动完成前返回「启动中」而不是 502。
4. 单用户崩溃不影响其他用户（隔离性测试）。

### A3：网关与运维（约 1–2 周）

- 反向代理：TLS、`X-Storyide-User` 注入、按用户路由到端口、请求体大小限制。
- 每用户配额：磁盘、并发 AI 任务（后端已有 `MAX_ACTIVE_RUNS_GLOBAL=1`，天然每用户 1 个）。
- 备份：每 vault 独立 `create_story_backup`，异地存储，恢复演练。
- 开通/注销：建 vault、导数据、删数据（含 `.storyide`、trash、deliveries）。
- 监控：进程数、RSS、启动失败率、登录失败率、磁盘水位。

**判据**

1. 单用户磁盘超配额时，写入返回明确错误，不影响其他用户。
2. 备份可在空机器上恢复出可打开的 vault（跨机器恢复演练）。
3. 注销用户后，磁盘上不残留该用户的正文、备份、日志中的正文片段。

## 4. 成本与容量

| 项 | 估计 |
| --- | --- |
| A0 安全加固 | 3–5 天 |
| A1 账号服务 | 2–3 周（独立仓库，含测试与部署） |
| A2 supervisor | 1–2 周 |
| A3 网关与运维 | 1–2 周 |
| **合计** | **约 6–9 周**（1 人） |

容量（基于实测 RSS 130MB/进程）：

| 用户数 | 建议 |
| --- | --- |
| 1–10 | 单机 4GB，常驻即可 |
| 10–30 | 单机 8–16GB + 空闲回收 |
| 30–100 | 需要进程池与更激进的回收，或改为「桌面端跑引擎、服务端只做身份」 |
| 100+ | **本方案不适用**，回到路线图的「服务端只做身份/配置/订阅」模型 |

## 5. 风险

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| 每用户一进程的内存成本 | 用户数上不去 | 空闲回收；超过 30 用户重新评估架构 |
| 网关成为单点 | 全站不可用 | 网关无状态，可多副本；后端进程独立 |
| 账号服务与本地引擎版本漂移 | 客户端旧版本误判 | 版本化 API + capability 协商 + 最低版本策略 |
| 运维复杂度（备份/注销/审计） | 数据合规风险 | A3 的判据必须真跑，不能只写文档 |
| 用户误以为「登录了就会同步」 | 期望落差 | UI 明确写「账号只用于登录，作品保存在服务器上的独立空间」 |

## 6. 明确不做

- 不做同一本书的多人同时编辑（那是方案 B）。
- 不做正文上云同步、跨设备实时同步。
- 不做订阅计费（除非有明确商业需求，且按路线图 4.x+ 单独排期）。
- 不把账号表塞进 `story.sqlite3`。

## 7. 与方案 B 的关系

A 和 B **不冲突，但顺序不能反**：

- A 是「隔离」，B 是「共享」。先有隔离，才有资格谈共享。
- 如果先做 B，等于在一个没有身份边界的系统里做并发编辑，冲突无法归因到人。
- 建议：**先 A0（安全加固）→ 再决定 A 还是 B**。A0 的 5 个洞在 B 里同样必须补。

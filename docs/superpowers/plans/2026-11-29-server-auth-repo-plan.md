# 独立服务端仓库计划：yanxu-server（鉴权 / 网关 / 编排）

- 日期：2026-11-29
- 状态：**待作者裁定后立项**；本轮只编制计划，未建仓库、未写代码
- 上游方案：[方案 A：多作者独立工作区](2026-11-24-multi-author-deployment-plan-a.md)
- 配套计划：[方案 A 实施计划（本仓库侧）](2026-11-29-multi-author-deployment-plan-a-implementation.md)
- 长期边界：[用户模式与独立服务端路线](2026-09-07-user-mode-server-platform-long-term-roadmap.md)

## 1. 为什么必须独立

这不是「代码放哪」的偏好，是三条硬约束：

1. **发布节奏不同。** 写作引擎按功能迭代（0.6.x），账号服务按安全补丁迭代。绑在一起，
   改一个登录限流就要重发整个写作引擎。
2. **数据边界不同。** 引擎的数据库是作者的正文与正典；服务端的数据库是身份、会话、设备。
   放在一个仓库里，迟早有人图省事把 `users` 表塞进 `story.sqlite3`——那正是方案 A 明确拒绝的中间态。
3. **故障域不同。** 服务端挂了，作者必须还能打开本地项目写作。同仓库同进程做不到这一点。

路线图 §2 已经写死了这条：独立仓库、独立版本号、独立 CI、独立数据库迁移、独立部署与回滚。

## 2. 仓库定位

**做**：身份、会话、设备、审计、网关、进程编排、开通/注销、备份调度、配额。

**不做**：正文、正典、Story Commit、Provider Key、Markdown、任何写作功能。

一句话：**服务端不知道作者写了什么，只知道谁在写。**

## 3. 技术选型

| 项 | 选择 | 理由 |
| --- | --- | --- |
| 语言 | Python 3.12 | 与引擎同语言，运维只需一套工具链 |
| Web | FastAPI + uvicorn | 与引擎一致，团队已熟悉 |
| 数据库 | SQLite（单机）/ PostgreSQL（多机） | 起步单机够用；接口层用 SQLAlchemy Core 或裸 SQL 保持可迁移 |
| 密码哈希 | bcrypt（已有依赖） | 引擎已在用，不引入 argon2 |
| 会话 | 服务端会话表 + 短期 access token | 可撤销是硬需求，纯 JWT 做不到 |
| 网关 | 独立进程（同仓库，不同入口） | 与账号服务共享模型，但可独立扩缩 |
| 部署 | Docker Compose 起步 | 与引擎的 `compose.yaml` 同风格 |

**不引入**：Kubernetes、消息队列、Redis（起步阶段）。单机 SQLite + 文件锁足够撑到 30 用户。

## 4. 目录结构

```
yanxu-server/
├── server/
│   ├── main.py                 # 账号服务入口（/v1/*）
│   ├── gateway.py              # 网关入口（/ → 按用户路由）
│   ├── supervisor.py           # 每用户引擎进程编排
│   ├── identity/               # 用户、密码、会话、设备
│   ├── audit/                  # 审计日志
│   ├── provisioning/           # 开通、注销、备份调度
│   ├── db/                     # schema + 迁移
│   └── settings.py
├── tests/
├── deploy/
│   ├── compose.yaml
│   ├── Caddyfile               # TLS + 反代
│   └── systemd/
├── pyproject.toml
└── README.md
```

## 5. 分阶段实施

### S0：骨架与契约（约 3–5 天）

- 建仓库、CI（ruff + pytest）、`pyproject.toml`。
- 写 `docs/api-v1.md`：**先定契约，再写实现**。
- 健康检查 `/healthz`（服务端自己的，与引擎的 `/health` 无关）。

**判据**

1. `ruff check server` 干净。
2. `pytest` 有至少一条真跑的用例（不是空套件）。
3. `/healthz` 返回 200。

### S1：身份与会话（约 2 周）

**数据模型**

```sql
users(id, email, password_hash, display_name, status, created_at, updated_at)
sessions(id, user_id, created_at, last_seen_at, expires_at, revoked_at, ip, user_agent)
devices(id, user_id, name, first_seen_at, last_seen_at, revoked_at)
audit(id, at, actor_user_id, event, outcome, ip, user_agent, detail)
```

**API**

```
POST   /v1/auth/login          {email, password} → {access_token, refresh_token, expires_in}
POST   /v1/auth/refresh        {refresh_token}   → {access_token, expires_in}
POST   /v1/auth/logout         → 撤销当前会话
GET    /v1/me                  → {user_id, email, display_name, status}
GET    /v1/me/devices          → 设备列表
DELETE /v1/me/devices/{id}     → 撤销该设备全部会话
POST   /v1/me/password         {current, next} → 撤销其他全部会话
```

**安全要求（每条都要有判据）**

- 密码 bcrypt，cost ≥ 12。
- 登录失败 5 次锁定 5 分钟（账号维度 + IP 维度）。
- access token 15 分钟，refresh 30 天，refresh 轮换（用一次即失效）。
- 会话撤销立即生效（服务端查表，不靠 token 过期）。
- 审计记录成功/失败/锁定/撤销，**不含密码与 token**。

**判据**

1. 错误密码 6 次后第 7 次 429，冷却期内正确密码也 429。
2. access token 过期后 refresh 成功，旧 refresh 立即失效（重放返回 401）。
3. 撤销设备后该设备所有 refresh 立即 401。
4. 改密后其他设备全部 401，当前设备仍可用。
5. 审计表任何字段不含提交的密码原文。
6. 账号删除后，`users`/`sessions`/`devices` 无残留（审计按法定留存单独处理）。

### S2：网关与信任边界（约 1–2 周）

网关是唯一鉴权点，后端只信任网关注入。

```
浏览器 ──HTTPS──> 网关 ──loopback + HMAC──> 每用户引擎进程
```

**注入协议**（与引擎侧 A1 对齐，见配套计划 §6）

```
X-Storyide-User: <user_id>
X-Storyide-Ts:   <unix 秒>
X-Storyide-Sig:  hex(HMAC-SHA256(secret, f"{user_id}\n{ts}\n{method}\n{path}"))
```

**网关职责**

- TLS 终止（Caddy 自动证书）。
- 会话校验：读 cookie → 查 `sessions` → 未撤销才放行。
- 按 `user_id` 查 supervisor 拿到端口 → 反代。
- 请求体大小限制（与引擎的 `UPLOAD_MAX_*` 对齐）。
- 限流：按 `user_id` 而非 IP。
- 引擎未就绪 → 返回明确的「启动中」页面（不是 502）。

**判据**

1. 未登录访问 `/` → 跳转登录页，不泄露任何引擎内容。
2. 已登录 → 反代到**自己的**引擎，`X-Storyide-User` 与登录身份一致。
3. 伪造 `X-Storyide-User` 直接打引擎端口 → 引擎拒绝（A1 的签名校验）。
4. 引擎冷启动中 → 返回「启动中」+ 自动重试，不是 502。
5. 用户 A 的 cookie 无法访问用户 B 的引擎（隔离性测试）。

### S3：supervisor（约 1–2 周）

**这是本仓库最核心的工程。** 引擎侧已有桌面端的成熟模型
（`desktop/src/sidecar.js#SidecarSupervisor`、`desktop/src/ports.js#findFreePort`），
服务端版本要在此基础上加三件事：

| 能力 | 桌面端 | 服务端必须新增 |
| --- | --- | --- |
| 端口分配 | `findFreePort` | 同 |
| 健康判定 | `classifyHealth`（healthy + ready + ui.built） | 同 |
| 优雅关闭 | 有 | 同 |
| 孤儿清理 | 进程组 | 同 + 父进程死亡信号 |
| **空闲回收** | 不需要 | 无请求 N 分钟 → 优雅停止，保留 vault |
| **多用户并发** | 单实例 | 每用户一个进程，独立端口 |
| **崩溃退避** | 单次重启 | 指数退避 + 连续失败进入 `failed` 态并告警 |
| **vault 排他** | 靠单实例 | 引擎侧 A2 的 `instance.lock` 兜底 |

**每用户启动环境（关键，见配套计划 §4.1）**

```bash
NOTES_DIR=/srv/yanxu/vaults/<user_id>
PLUGINS_DIR=/srv/yanxu/plugins/<user_id>
STORYIDE_CONFIG_FILE=/srv/yanxu/config/<user_id>/config.yaml
STORYIDE_PROVIDER_CONFIG_FILE=/srv/yanxu/secrets/<user_id>/providers.json
STORYIDE_MCP_CONFIG_FILE=/srv/yanxu/secrets/<user_id>/mcp.json
STORYIDE_MCP_SECRETS_FILE=/srv/yanxu/secrets/<user_id>/mcp-secrets.json
STORYIDE_HOST=127.0.0.1
PORT=<动态>
STORYIDE_TRUSTED_PROXY=1
STORYIDE_PROXY_SECRET=<每用户独立>
```

**不覆盖这三个 secret 路径的后果**：所有用户共用一份 Provider Key（引擎的默认路径是
`~/Library/Application Support/StoryIDE/agent/providers.json`，与 vault 无关）。
这是本计划里最容易漏、后果最严重的一条。

**判据**

1. 同一 vault 启动第二个进程被引擎拒绝（`vault_in_use`），supervisor 报明确错误。
2. 杀掉 supervisor → 所有子进程 10 秒内退出，无孤儿。
3. 空闲回收后再次访问 → 冷启动完成前返回「启动中」。
4. 单用户崩溃不影响其他用户。
5. 两个用户的 `providers.json` 是不同文件（用探针断言路径不同）。
6. 连续 3 次启动失败 → 进入 `failed` 态，不再无限重试。

### S4：开通、注销、备份（约 1–2 周）

**开通**

```
POST /v1/admin/users {email, display_name} → 建用户 + 建 vault 目录 + 生成 config.yaml
```

**注销**（不可逆，需二次确认）

```
DELETE /v1/admin/users/{id} → 导出（可选）→ 停进程 → 删 vault → 删 secrets → 删会话 → 标记 deleted
```

**备份**

- 每 vault 独立调用引擎的 `backend/story_backup.py#create_story_backup`（通过 CLI 或内部 API）。
- 异地存储（S3 兼容或 rsync）。
- 保留策略：日备 7 份、周备 4 份、月备 6 份。
- **恢复演练**：每月一次，在空机器上恢复出一个可打开的 vault。

**判据**

1. 开通后该用户能登录并看到空工作区。
2. 注销后磁盘上不残留正文、备份、日志中的正文片段（用 grep 断言）。
3. 备份产物可在空机器恢复（跨机器演练，不是同机复制）。
4. 单用户磁盘超配额 → 写入返回明确错误，不影响其他用户。

### S5：运维与可观测（约 1 周）

- 指标：进程数、RSS、启动失败率、登录失败率、磁盘水位、备份成功率。
- 日志：结构化 JSON，**不含正文、密码、token**。
- 告警：登录失败率突增、备份连续失败、磁盘 > 85%。
- 部署：`deploy/compose.yaml` + Caddyfile + systemd unit。

**判据**

1. 指标端点可被 Prometheus 抓取。
2. 日志里搜不到任何正文片段（用固定探针文本断言）。
3. 磁盘水位超阈值触发告警（本地模拟）。

## 6. 成本

| 阶段 | 内容 | 估计 |
| --- | --- | --- |
| S0 | 骨架与契约 | 3–5 天 |
| S1 | 身份与会话 | 2 周 |
| S2 | 网关与信任边界 | 1–2 周 |
| S3 | supervisor | 1–2 周 |
| S4 | 开通/注销/备份 | 1–2 周 |
| S5 | 运维与可观测 | 1 周 |
| **合计** | | **约 7–10 周**（1 人） |

与引擎侧 A0–A2（约 2–3 周）并行，整体约 10 周。

## 7. 容量

基于引擎实测 RSS 130MB/进程（见 `docs/superpowers/plans/2026-11-23-backend-remediation-plan.md` 的基线表）：

| 用户数 | 配置 | 说明 |
| --- | --- | --- |
| 1–10 | 4 GB / 2 vCPU | 常驻即可 |
| 10–30 | 16 GB / 4 vCPU | 必须开空闲回收 |
| 30–100 | 32 GB+ / 8 vCPU | 需要进程池与更激进的回收 |
| 100+ | **本架构不适用** | 改为「桌面端跑引擎，服务端只做身份」 |

## 8. 风险

| 风险 | 影响 | 缓解 |
| --- | --- | --- |
| Provider Key 未按用户隔离 | 串号、账单不清 | S3 判据 5 强制断言路径不同 |
| 本地模型按 vault 复制 | 磁盘线性增长 | 共享只读模型目录 + 每用户软链，或关闭本地推理 |
| 网关单点 | 全站不可用 | 网关无状态，可多副本；引擎进程独立 |
| 会话表与引擎版本漂移 | 旧客户端误判 | `/v1` 版本化 + capability 协商 + 最低版本 |
| 注销不彻底 | 数据合规风险 | S4 判据 2 用 grep 断言，不靠人工检查 |
| 备份从未恢复过 | 真出事时才发现坏 | S4 判据 3 要求跨机器演练 |

## 9. 明确不做

- 不做正文存储、同步、协作（那是方案 B，且不在服务端）。
- 不做订阅计费（路线图 4.x+，有明确商业需求再单独立项）。
- 不做多租户共享数据库（每用户独立 vault 是隔离的基础）。
- 不做实时协同编辑。
- 不把引擎代码复制进本仓库（只通过 HTTP 与进程边界交互）。

## 10. 与引擎仓库的接口

**本仓库 → 引擎**（唯一方向）

| 接口 | 用途 |
| --- | --- |
| 进程启动（环境变量） | 每用户一个引擎进程 |
| `GET /health` | 健康判定 |
| `POST /api/story/backups` | 备份（需认证） |
| 优雅关闭信号 | 停止 |

**引擎 → 本仓库**

| 接口 | 用途 |
| --- | --- |
| `GET /v1/me` | 客户端身份适配（引擎侧 A3） |
| 版本协商头 | 兼容性判定 |

**绝不共享**：数据库、文件系统路径（除 vault 根）、任何写作数据。

## 11. 立项前需要作者确认的三件事

1. **域名与 TLS**：用 Caddy 自动证书，还是已有反代？
2. **数据库**：起步 SQLite 够用，是否预期 6 个月内上多机（决定要不要一开始就 PostgreSQL）？
3. **本地推理**：多用户部署下是否保留本地 GGUF 推理？保留则需共享模型目录方案，不保留则明确关闭。

这三条不影响 S0/S1 开工，但影响 S3 的设计。

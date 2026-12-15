# 插件市场：总体计划、排期与实施拆分

- 日期：2026-12-14
- 状态：**已完成并上线（2026-12-14）：NAS 部署、公网探针、客户端真实安装均通过**
- 客户端仓库：`yanxu-story`
- 服务端仓库：`yanxu-server`
- 服务端详细计划：[插件市场服务端实施计划](../../../../yanxu-server/docs/plans/2026-12-14-plugin-marketplace-server-implementation.md)
- 插件仓库：`yanxu-story-plugs/note_stats`、`yanxu-story-plugs/search_open_tasks`
- 参考：DSH 0.3.0-rc.1 的“插件索引 + 发现页 + 复用安装器”实现

## 1. 结论与边界

做一个**登录可见的官方插件目录**：

- 服务端只负责：目录、可见性、版本、兼容性、下载鉴权和审计；
- 客户端负责：浏览、确认、下载、验签、安装/更新、离线缓存；
- 插件仍然在客户端沙箱里运行，服务端**不运行插件、不接收作品数据**；
- 首批只上官方插件；第三方提交、评分、付费、评论不在 MVP 内。

不做：

- 服务端保存插件运行状态、正文、正典、Provider Key；
- 每次启动在线验权；
- 静默自动安装或自动更新；
- 独立的账号体系（复用 `yanxu-server` 现有身份/会话）；
- 复杂 CDN/对象存储（MVP 先用 NAS 本地盘 + Caddy）。

## 2. 目标架构

```
作者客户端（Bearer）
   ├─ GET  /v1/marketplace/catalog          登录后拉签名目录
   ├─ GET  /v1/marketplace/plugins/{id}     详情/版本
   ├─ GET  .../versions/{version}/download  鉴权下载，写审计
   └─ 本地安装：校验包签名 → 现有 install 管线 → venv/沙箱

yanxu-server（market 角色，独立进程/库）
   ├─ 身份校验：调 account /v1/me（短缓存）
   ├─ 目录/版本/撤销/审计 SQLite（market.sqlite3）
   ├─ 目录签名：Ed25519，客户端内置公钥
   └─ 包文件：data/market/packages/<id>/<version>.yxplugin
```

与现有身份服务的关系：

- 复用 `yanxu-server` 的账号、会话、管理员权限和审计基础设施；
- 市场是**独立进程、独立数据库、独立容器**，避免目录发布和登录发布互相拖累；
- 市场只通过 account 的 `/v1/me` 验证 Bearer，不直接读账号库；
- 账号服务挂掉时，已安装插件照常本地运行，市场返回 503/401。

## 3. 目录格式（客户端与服务端共同契约）

签名信封：

```json
{
  "format": 1,
  "revision": "2026-12-14T10:00:00Z-7f3c",
  "payload": {
    "title": { "zh": "Yanxu 官方插件", "en": "Yanxu official plugins" },
    "generated_at": "2026-12-14T10:00:00Z",
    "categories": { "writing": { "title": { "zh": "写作" } } },
    "plugins": [
      {
        "id": "note_stats",
        "name": "Note Statistics",
        "summary": { "zh": "字数、阅读时间与故事概览", "en": "..." },
        "categories": ["writing", "analysis"],
        "icon": "https://.../icons/note_stats.svg",
        "publisher": "Yanxu Story",
        "publisher_fingerprint": "sha256:...",
        "official": true,
        "versions": [
          {
            "version": "1.0.0",
            "published_at": "2026-12-14T00:00:00Z",
            "min_app_version": "0.6.3",
            "platforms": ["darwin-arm64", "win32-x64", "linux-x64"],
            "permissions": ["log", "agent:tools", "story:read"],
            "sha256": "...",
            "size": 12345,
            "download_path": "/v1/marketplace/plugins/note_stats/versions/1.0.0/download",
            "changelog": "https://.../CHANGELOG.md",
            "revoked": false
          }
        ]
      }
    ]
  },
  "signature": {
    "algorithm": "ed25519",
    "key_id": "sha256:...",
    "public_key": "...",
    "signature": "..."
  }
}
```

规则：

- 客户端内置**目录公钥**（可与插件发布者 key 分开）；签名覆盖 canonical payload。
- `revision` / `ETag` 用于缓存；目录可缓存 5 分钟，下载不缓存。
- 每个版本必须有精确 SemVer、sha256、大小、权限、兼容范围。
- `download_path` 是相对路径，不能是永久静态 URL；下载必须带登录。
- 目录可以包含已撤销版本（`revoked: true`），客户端不得新装，已装提示。
- 第三方索引/第三方插件不在 MVP；格式保留 `source.type: "yxplugin"` 以便扩展。

## 4. 客户端流程

### 4.1 入口

- 设置 → 插件：新增 **发现** 标签（已安装旁边）。
- 未登录：显示“登录后浏览官方插件”，不请求目录。
- 登录：拉目录；失败时保留上次缓存并显示原因，不阻塞本地插件。

### 4.2 列表与详情

- 卡片：图标、名称、摘要、分类、版本、官方标记、安装状态（未安装/已安装/可更新/随应用提供）。
- 搜索：名称、摘要、分类；MVP 可先做名称/摘要子串。
- 详情：完整描述、权限（中文解释）、版本列表、changelog、发布者指纹、大小、兼容性。
- 已安装但版本不同：显示“已安装 x.y.z”，不自动覆盖。

### 4.3 安装/更新

1. 点安装 → 确认框：发布者、指纹、权限、版本、来源（服务端 + sha256）、是否官方；
2. 确认 → 下载（鉴权）→ 校验 sha256 → `verify_package` 验签 → 现有解包/venv；
3. 安装成功刷新已安装列表；失败保留旧版本；
4. 更新：下载新版本 → 安装 → 成功后切换；失败回滚旧包；
5. 撤销版本：禁止新装；已安装显示提示，不强制删除；用户可停用/卸载。

### 4.4 离线

- 已安装插件永久本地运行；
- 目录缓存 24 小时；离线时显示缓存与“上次更新”时间；
- 下载失败不破坏现有安装。

## 5. 服务端职责（详见服务端计划）

MVP 接口：

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/v1/marketplace/catalog` | 登录后返回完整签名目录；客户端按 app 版本/平台选版本 |
| GET | `/v1/marketplace/plugins/{id}` | 详情 |
| GET | `/v1/marketplace/plugins/{id}/versions/{version}` | 版本元数据 |
| GET | `/v1/marketplace/plugins/{id}/versions/{version}/download` | 鉴权下载；审计；支持 Range（可选） |
| GET | `/v1/marketplace/updates?installed=...` | 可选：批量检查更新 |
| POST | `/v1/admin/marketplace/plugins` | P2：管理员上传/发布 |
| POST | `/v1/admin/marketplace/plugins/{id}/revoke` | P2：撤销版本 |

服务端实现：

- `market` 角色/独立 `server.market:app`，`YX_MARKET_*` 配置；
- 独立 SQLite：`market_plugins`、`market_versions`、`market_downloads`、`market_catalog_revisions`；
- 包文件落盘 `data/market/packages/<id>/<version>.yxplugin`；
- 发布：`yanxu-server market import <dir>` 校验签名/清单/权限，写库，重建并签名目录；
- 身份：Bearer → account `/v1/me`，30–60 秒缓存；
- 审计：用户 id、插件、版本、结果、时间；不记录正文；
- 撤销：`market revoke <id> <version>`，目录重建，下载 410/404。

## 6. 信任与安全

- 目录**必须签名**（DSH 的目录未签名，这是我们要改进的点）；
- 包**继续使用现有 Ed25519 签名**，服务端发布时验签，客户端安装时再验签；
- 官方发布者 key 与目录 key 分离；客户端内置公钥/指纹；
- 下载必须登录，不能靠隐藏 UI；目录接口未登录 401 且不返回列表；
- 下载审计只记录元数据；不记录 token、正文、IP 明文（可存哈希）；
- 版本撤销可离线缓存；已安装撤销版本只提示，不后台强删；
- 防路径穿越、zip bomb、超大包；复用客户端包校验规则；
- 管理员发布接口用现有 admin 会话 + CSRF + 限流；MVP 可先用 CLI（无网络面）。

## 7. 排期（假设 1 名后端 + 1 名客户端，插件发布已就绪）

> 以迭代计；日期是建议，不是承诺。P0 决策未定时不要开工 P1。

| 阶段 | 内容 | 产出 | 建议时间 |
|---|---|---|---|
| **P0 决策** | 官方目录 key、托管/域名/TLS、插件版本冻结、市场范围 | 1 页决策记录 + key 指纹 | 2 天 |
| **P1 服务端 MVP** | market 进程、DB、导入/签名目录、catalog/detail/version/download、鉴权、审计、测试 | 可 curl 的完整 API + compose | 1.5 周 |
| **P2 客户端 MVP** | 发现页、目录缓存、详情、安装/更新确认、下载验签、错误态 | 客户端可安装官方插件 | 1.5 周 |
| **P3 发布与运维** | CLI/管理发布、撤销、指标、限流、NAS 部署、备份 | 可运营的官方目录 | 1 周 |
| **P4 扩展** | 第三方索引/提交、entitlement、付费/团队 | 另立项 | 后续 |

关键路径：P0 key/域名 → P1 目录签名与下载 → P2 客户端安装 → P3 撤销/运维。

## 8. 实施拆分（总体）

### P1 服务端（服务端计划负责）
- 契约先行：`docs/api-v1.md` 增加 `/v1/marketplace/*`；
- `007_market.sql`、`server/market/*`、`server.market:app`、CLI `market import/revoke/list`；
- 目录签名器 + 包校验器（与客户端格式对齐）；
- 身份 introspection、下载审计、限流、Range、ETag；
- 测试与 compose。

### P2 客户端（yanxu-story）
- `services/marketplace.ts`：catalog 拉取/验签/缓存/版本选择；
- `Settings → 插件 → 发现`：列表/详情/安装确认；
- 复用 `installPlugin` 管线，增加“从 URL 下载并校验 sha256”；
- 更新/回滚、撤销提示、离线缓存；
- 浏览器门禁：登录→目录→安装→版本→卸载。

### P3 发布运维
- 插件仓库 tag → Release 资产 → `market import`；
- 目录重建/签名/发布（原子替换 + revision）；
- 下载统计、错误率、备份、回滚。

## 9. 验收标准（MVP）

1. 未登录访问 catalog/detail/download → 401，响应不含插件列表；
2. 登录后 catalog 验签通过；篡改 payload 或签名 → 客户端拒绝；
3. 安装：下载 → sha256 → 包签名 → 安装 → 插件运行；
4. 版本不兼容（`min_app_version`）→ 不显示安装或明确拒绝；
5. 撤销版本：catalog 标记/隐藏，下载 410，已安装提示但不被强删；
6. 审计可查用户/插件/版本/结果，无正文与 token；
7. account 服务不可用：市场 503/401，已安装插件仍可运行；
8. 目录缓存/ETag 生效；离线时显示缓存时间；
9. 全部测试：ruff、pytest、契约文档守卫、客户端浏览器门禁。

## 10. 风险

| 风险 | 缓解 |
|---|---|
| 目录 key 泄露 | 离线/CI 签名，公钥固定，key 轮换列表；撤销流程 |
| 下载被分享 | 必须登录；短期/流式；按用户限流；审计 |
| 账号服务耦合 | 独立进程/库；只调 `/v1/me`；市场故障不影响本地 |
| 大文件/带宽 | 本地盘 + Caddy；后续对象存储/CDN；Range |
| 版本回滚复杂 | 客户端保留旧包；安装失败不删旧版本 |
| 官方插件质量不足 | 先把两个插件做到 2.0 可用，再开放市场入口 |

## 11. 待作者裁定

1. 目录 key 与官方插件发布者 key 是否分开（建议分开）；
2. 市场是否只对登录用户开放（当前计划：是）；
3. 首批是否只上官方插件（建议：是）；
4. 托管：NAS 本地盘 + Caddy，还是对象存储/CDN；
5. 是否在 P2 同时做“已安装版本检查更新”，还是先手动刷新；
6. 插件 2.0 功能（稿件体检 / Task Lens）与市场谁先上线。


## 12. 决策记录（2026-12-14）

| 决定 | 内容 |
|---|---|
| 目录 key | 与官方插件发布者 key **分开**；客户端分别固定公钥指纹 |
| 可见性 | 市场**必须登录**；未登录不返回目录/详情/下载 |
| 托管 | NAS 本地盘 + Caddy；包与目录在 `data/market`，Caddy 反代 `/v1/marketplace/*` |
| 包验签 | 使用共享 **`yanxu-plugin-sdk`**（服务端与客户端同一实现，避免两份规则漂移） |
| 顺序 | **先做市场**（服务端 P1 → 客户端 P2 → 发布运维 P3），插件 2.0 功能随后 |

`yanxu-plugin-sdk` 已建立：`<VOLUME>/coding/yanxu-plugin-sdk`（0.1.0，MIT）。

共享包：`verify_package` / `read_manifest` / `pack`（测试/发布工具），
服务端 market 与客户端都只依赖它；现有客户端实现先保留，逐步切到 SDK。


## 12.1 P2 客户端实施记录（2026-12-14）

- `backend/plugin_market.py`：带 Bearer 拉目录、目录 Ed25519 验签、磁盘缓存/离线回退、
  下载、sha256 + 包签名校验、TOFU 信任、更新失败回滚。
- `GET /api/plugins/market`、`POST /api/plugins/market/install`：浏览器只访问本机引擎。
- `frontend/src/services/marketplace.ts` + 设置→插件「发现插件」：列表、安装/更新、
  首次信任指纹、离线缓存提示、安装后刷新侧栏。
- 测试：目录验签/篡改、离线缓存、未信任拒绝、安装、更新回滚、API 代理、UI 流程；
  frontend 209 files / 2158 tests，server 267 passed。
- 环境变量：`STORYIDE_MARKET_URL`（默认 identity URL + `/v1/marketplace`）、
  `STORYIDE_MARKET_CATALOG_KEY`（目录公钥，或 config `marketplace.catalog_public_key`）。
- **NAS 端到端已通过**：临时 account（8770）+ market（8790）+ engine（4201），
  浏览器登录 → 设置 → 发现 → 安装 `note_stats` → 已安装 → `/api/plugins/note_stats/calculate` 200。
  修复了目录绝对 `download_path` 与 market base 路径重复的问题。
- **更新闭环已通过**：市场导入 1.0.1 → 客户端“更新至 v1.0.1” → 已安装版本 1.0.1 →
  `/calculate` 200；安装后刷新已安装列表（此前市场卡片已 1.0.1，列表仍显示 1.0.0）。

## 13. 云下载决策（2026-12-14）

作者条件：普通 VPS、杭州、域名尚未配置。

**决定：P1 不接云下载。** 包文件继续由 NAS 的 market 进程流式返回；客户端先把
“登录 → 目录 → 下载 → 验签安装 → 离线缓存”闭环做完。理由：

- 首批只有两个官方插件，包体很小，NAS 带宽足够；
- 普通 VPS 没有对象存储，需要自己维护下载服务和鉴权；
- 杭州机房用域名对外提供 HTTPS 涉及备案/证书；两个域名都未配置，现在接云会把
  市场上线时间拖到运维问题后面；
- 多一个数据面就多一套故障模式（DNS、TLS、跨机房、票据、审计对账），当前收益不足。

**未来可选方案（不改变客户端契约）**：

- 只需要**一个子域**，不需要两个域名，例如 `dl.yanxu.983226.xyz`；
- NAS market 仍是控制面，签发 5 分钟 HMAC 下载票据；
- 杭州 VPS 用 Nginx `secure_link`（或一个小 FastAPI 下载器）校验票据后返回文件；
- 客户端拿到 302 后，用**不带 Authorization**的请求下载，校验 sha256 + 包签名；
- 若之后上对象存储，只替换存储后端，目录/客户端不变。

在域名、TLS、备案任一未就绪前，不实现云下载。


## 14. 客户端 verifier 切换（2026-12-14）

- 客户端 `backend/plugin_packages.verify_package` 现在先调用共享
  `yanxu_plugin_sdk.verify_package`，SDK 是签名/归档校验的权威；应用仍解析自己的
  manifest 数据类。
- `vendor/plugin-sdk/` 保存 0.1.0 wheel，digest 固定在
  `scripts/plugin_sdk_artifact_pins.py`；`scripts/build_plugin_sdk_wheel.py` 负责校验并
  放入 wheelhouse。
- Dockerfile 与 CI（quality、desktop-installers）都已加入 SDK wheelhouse 步骤；
  `requirements.txt` / `pyproject.toml` 声明 `yanxu-plugin-sdk==0.1.0`。
- 测试：`test_plugin_packages.py` 增加“SDK 拒绝则客户端拒绝”的权威性判据。


## 15. 管理员上传与真实回滚演练（2026-12-14）

- Caddy `/v1/admin/marketplace/*` → market；管理员 token 由 account 校验，owner/support 才能发布；
- `POST /v1/admin/marketplace/plugins`（multipart）与 `.../revoke` 已在 NAS 实测；
- NAS 上上传了损坏的 `note_stats 1.0.2`，客户端从 1.0.0 更新失败后仍保留 1.0.0，
  `/calculate` 200；UI 显示具体 wheel 错误；演练后已撤销 1.0.2。


## 16. 首批插件功能演化（2026-12-14）

- `search_open_tasks` **1.1.0**（仓库 `776fa35`）：`@task` 支持
  `due:overdue|today|week|YYYY-MM-DD`、`#tag`、`!high|!medium|!low`、`@person`；
  新增只读工具 `list_tasks`、`task_summary`；结果按最早 due 排序。
- `note_stats` **1.1.1**（仓库 `9da1df9`，修复 `ctx.notes_dir`）：新增 `manuscript_health`，只读扫描项目
  notes，报告长段落、对白比例、任务完成度；申请 `notes:read`，仍无页面/写入。
- 平台补齐：Agent 工具调用现在把 `AgentToolContext.notes_root` 作为只读 notes 挂载
  传给插件；`test_plugin_system` 覆盖。
- 两个 1.1.0 已用官方发布者 key 签名并通过管理员 HTTP 上传到 NAS；
  当前市场 active：`note_stats 1.1.1`、`search_open_tasks 1.1.0`。

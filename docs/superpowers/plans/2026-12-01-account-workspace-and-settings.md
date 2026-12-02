# 账号、工作区与设置：完整方案

- 日期：2026-12-01
- 状态：**P1–P4 已实施**（实施记录见 §13）。
- 作者已裁定的两条硬约束：
  1. **NAS 不存作者 API key**，密钥始终只留本机；
  2. 设置应跟随账号，**本地模型相关的除外**。
- 范围：本仓库（写作引擎）+ 需要 `yanxu-server` 配合的接口（§9 列明）。
- 合并说明：上一稿「vault 与账号绑定」（同日草稿）已并入本文并删除，避免两份同主题文档互相漂移；
  原稿的实测数据保留在 §2。

## 0. 一句话

**账号是"人"，vault 是"作品"，机器是"设备"。** 三样东西各自有一份该由自己管的配置：
凭据与服务商偏好归人（但凭据不出设备），项目内设置归作品，路径/端口/本地模型归设备。
三条边界各配一条校验；缺任何一条，就会出现"静默串数据"——今天三条都缺（§2 实测）。

## 1. 不变量

实施时这些是硬约束，任何一条被违反都应让测试变红：

| # | 不变量 | 怎么保证 |
| --- | --- | --- |
| I1 | NAS 永不接收 provider / web-search / MCP 密钥 | 同步载荷**白名单**（只允许 §5.1 列出的键）+ 序列化层拒绝未列键 + 一条"载荷里没有密钥形态"的测试 |
| I2 | 密钥只存在于本机加密注册表，**每账号一份** | 注册表路径带账号命名空间（§6）；不进 vault/备份/导出/日志（现有 `secret_file_paths()` 守卫继续生效） |
| I3 | 账号级设置可离线编辑，且"未同步"是显式状态 | 本地先写 + outbox + UI 明示；绝不把没推上去的改动显示成已保存 |
| I4 | vault 归账号所有，异账号登录被拒 | vault 所有者标记 + 登录校验（§4） |
| I5 | 本地模型与机器事实不参与同步 | 机器域清单（§3）；本地运行时的地址/端口只从机器配置读 |
| I6 | 设置冲突显式提示，不静默合并 | revision + `updated_at` 比较，冲突态交作者选 |

## 2. 实测基线（今天的事实）

| 事实 | 证据 |
| --- | --- |
| 两个账号能先后登进同一个 vault，第二个人接管第一个人 | 临时 vault + 假身份服务：A `303` → B `303` → A 的 cookie `401`；`auth_sessions` 出现 `identity:usr_alice`、`identity:usr_bob` 两条 tag |
| 项目库没有任何账号列 | `story.sqlite3` 118 张表逐列扫描，只命中 `author`（自由文本）、`owner_world_id`/`owner_entity_id`（叙事对象）、`user_message_id`（对话） |
| Provider 密钥是**机器级全局一份** | `backend/provider_credentials.py#provider_credentials_path()` → `…/StoryIDE/agent/providers.json` + 同目录 `.key`（Fernet, 0600）；与账号、项目都无关 |
| Web 搜索配置跟着 provider 注册表走 | `backend/web_search_settings.py#_settings_path()` 用 `provider_credentials_path()` 派生 `…/providers.web-search.json` |
| MCP 密钥是**第二套**独立默认路径 | `backend/mcp_secrets.py#mcp_secrets_path()`，与 provider 注册表同级但不同名 |
| 非密设置都在 vault 的库里 | `story_model_settings`（`project_id` 主键）、`story_rag_settings`、`story_embedding_settings`/`story_reranker_settings`/`story_agentic_rag_settings`/`story_semantic_routing_settings`（`scope_id`）、`story_time_settings` |
| 本地模型权重按 vault 复制 | `<vault>/.storyide/models/` |
| 账号服务没有 settings/secret 接口 | 按我们核对过的契约与部署（`/v1/auth/*`、`/v1/me`、设备、改密、邀请码、管理员面）；若对方已新增，§5 的 404 降级仍成立 |
| 密钥进不了备份 | `backend/story_backup.py` 打包清单只有 `manifest.json` + 三个库快照 + 笔记；且 vault 内出现密钥文件会直接 `BackupError` |

结论：设置"跟随账号"这件事今天**完全不存在**；密钥的"机器全局"还在多账号场景下埋着共用风险。

## 3. 三方边界

| 域 | 内容 | 存哪 | 同步 | 寿命 |
| --- | --- | --- | --- | --- |
| **账号（人）** | 服务商/模型选择、非本地的 base_url、超时、上下文窗口与 reasoning effort 默认值、web search provider、语义路由策略、agentic-RAG 模型选择 | NAS `user_settings` + 本机缓存 | 双向 | 跟着账号 |
| **账号（凭据，不出设备）** | provider key、web search key、MCP secrets | 本机加密注册表（**每账号一份**） | **不联网** | 跟着账号，但只在这台机器 |
| **工作区（作品）** | 项目模型覆盖、RAG 开关与权重、时间历法、素材偏好 | vault 内 `story.sqlite3` | 随 vault | 跟着作品 |
| **设备（机器）** | 本地模型权重与目录、嵌入/重排本地运行时地址与端口、并发/GPU、索引缓存、`device_name`、vault 路径 | 本机配置 + `<vault>/.storyide/` | **不参与** | 跟着机器 |

判据式的一句话：**能在另一台机器上原样复用 → 账号域；换机器就该失效 → 机器域；只对这篇作品有意义 → 工作区域。**

## 4. 第一部分：vault 与账号绑定

### 4.1 标记放哪

`story.sqlite3` 的 `schema_meta`（已有先例：`backend/project_onboarding.py` 用它存 `onboarding_workspace`）：

| key | 值 | 说明 |
| --- | --- | --- |
| `vault_owner_user_id` | `usr_…` | 稳定 id；**不写 email**（可变且是 PII） |
| `vault_owner_account` | 身份服务 base URL | 换账号服务时能识别"这是另一套身份" |
| `vault_owner_bound_at` | ISO 时间 | 便于排查 |
| `vault_owner_source` | `provisioning` \| `first_sign_in` \| `rebind` | 谁绑的 |

放 `schema_meta` 而不是 `.storyide/owner.json` 的唯一理由：备份是白名单打包，散文件带不走；
标记必须随备份走，否则"把 A 的备份恢复到 B 的目录"这类事故恢复后依然无标记可依。

代价：`user_id` 会随备份到别人手里。可接受——备份里本来就有全部正文，`user_id` 不是新增实质暴露。

### 4.2 什么时候写

1. 首选 `yanxu-server` 的 `create-user` 顺手写入（它知道 `user_id` 和目标目录）。
2. 引擎兜底：identity 模式下标记为空且登录成功 → 绑定当前 `user_id`，`source=first_sign_in`，
   审计 `vault_bind`。
3. 本地密码模式：不写、不校验。
4. 现存 NAS vault：第一次登录自动认领，一次性动作。

### 4.3 在哪校验

| 时机 | 行为 |
| --- | --- |
| `sign_in` 成功后、建本地会话与写 token 之前 | 标记非空且 `!=` 当前 user → 拒绝：不写 token、不建会话、不覆盖 store |
| 每个已登录请求 | 不重复校验（会话 tag 已含 user_id，且换账号的门在上一行） |
| 启动 | **不**强制（离线要能开 vault 写作），`/health` 不因此变红 |
| 备份恢复/导入后 | 同第一行，作者下次登录即暴露 |
| trusted-proxy 模式（网关注入身份，无 `sign_in`） | 在身份解析处比对一次；`schema_meta` 读取加缓存，热点可忽略 |

### 4.4 错误、文案、审计

- 错误码 `vault_owned_by_another_account`；登录页文案：
  「这个工作区属于账号 `usr_…`，不能用当前账号打开。请用原账号登录；工作区确实换了主人时，
  由管理员在本机执行解绑。」
- 审计 outcome 需扩一位：现有闭集是
  `AUDIT_OUTCOMES = {ok, bad_password, locked, rate_limited, not_found}`（`backend/auth/store.py#AUDIT_OUTCOMES`）。
  加 `refused`，事件仍用 `login`，`detail` 写 `vault_owner_mismatch:current=usr_…,owner=usr_…`
  （截断到 64 字符）。
- 语义上这是**拒绝**，不是密码错误；文案不能让作者反复试密码。

### 4.5 解绑（没有它就会把人锁死）

- **裁定：只允许本机 CLI，不提供任何远程触发**（包括管理端）。
  `python -m backend.cli vault-owner --rebind --user usr_xxx --reason 文本`。
- 理由：绑定是数据归属的栅栏。让它能被一次远程请求移动，等于把"作者 A 的作品归给 B"变成一个
  HTTP 调用；而真有需要的人本来就有文件系统权限，CLI 不降低可操作性，只降低误操作面。
- 约束：`--reason` 必须非空；vault 锁被占用时直接拒绝（保证单进程）；执行前回显 vault 绝对路径与
  old → new，执行后写审计 `vault_rebound:old=…,new=…,reason=…`。
- 不做自动重绑：账号重建必须有人显式确认，否则 R4（谁先登录谁认领）又回来了。

### 4.6 备份路径上已知的坑

`backend/story_backup.py#_scope_agent_snapshot` 对"没有 `project_id` 却还有行"的表抛
`BackupError`，只放行 `agent_db_migrations`/`agent_v2_schema_meta`。若该路径作用于
`story.sqlite3`（`schema_meta` 所在），`vault_owner_*` 会让项目级快照失败——实现前先确认，
需要时把这几行键加入放行名单或在快照中显式丢弃。

## 5. 第二部分：账号级设置同步（不含密钥）

### 5.1 账号域包含什么（白名单）

| 键 | 示例 | 备注 |
| --- | --- | --- |
| `model.provider` | `command-code` \| `typesafe` \| `openai` \| `local` | 本地模型只同步"选了哪一个"，不同步地址 |
| `model.base_url` | `https://api.example.com/v1` | **仅当 provider 非本地运行时**；本地 provider 该键必须为空（§5.5） |
| `model.name` | `deepseek-chat` | |
| `model.timeout_seconds` | `30` | |
| `model.context_window` / `model.max_output_tokens` | `128000` / `8192` | 作为默认值 |
| `model.reasoning_effort` | `medium` | |
| `web_search.provider` | `auto` \| `tavily` \| `searxng` | 只是选择；密钥不在其中 |
| `routing.strategy` | `rules_first` \| `off_t` | 语义路由策略 |
| `agentic_rag.provider` / `.model` | `typesafe` / `…` | |

白名单之外的一切（尤其任何 `*_key`、`token`、`secret`、`password`、`cookie`）在序列化层直接拒绝，
不靠约定。

**不进账号域**：`story_rag_settings`（权重/开关是项目调参）、`story_time_settings`、
素材偏好、本地模型目录/端口、`device_name`、主题布局。

### 5.2 两端存储

**NAS（`yanxu-server`）**

```
user_settings(
  user_id TEXT PRIMARY KEY,
  revision INTEGER NOT NULL,      -- 每次成功写入 +1，用于乐观并发
  document_json TEXT NOT NULL,    -- 白名单键值；服务端也校验一遍白名单
  updated_at INTEGER NOT NULL
)
GET  /v1/me/settings            → {revision, settings, updated_at}
PUT  /v1/me/settings            body {base_revision, settings}
                                → 200 {revision, settings}
                                → 409 stale_revision（附当前 revision 与 settings）
```

服务端**不提供任何密钥端点**（§9 的负向测试保证）。

**引擎（本机）**

```
<config dir>/storyide/accounts/<user_id>/settings.json      # 已同步的账号设置（非密，0600）
<config dir>/storyide/accounts/<user_id>/settings.pending.json  # 未推送的改动 + base_revision
```

路径带 `user_id` 与 `identity/tokens.json` 的分账号思路一致；同一台机器换账号不会串设置。

### 5.3 同步时序

1. **登录成功后**：`GET /v1/me/settings`。
   - 无 pending → 直接覆盖本地缓存，`updated_at` 一并存。
   - 有 pending → 按 §5.4 判冲突；无冲突则用本地 `PUT`（带 `base_revision`）。
2. **作者改设置**：本地先落盘并立即生效（保存路径不等待网络），然后写 pending，后台 `PUT`。
3. **推送成功**：清 pending、记新 revision。
4. **断网 / 5xx**：pending 保留，UI 显示「账号设置：未同步（重试）」；下次登录或下次保存时重推。
5. **`404 not_found`（账号服务还没这接口）**：进入"纯本地模式"——不报错、不重试、不显示同步状态，
   等同今天的体验。**这是版本兼容的关键**：引擎可能先于 NAS 升级，反之亦然。

### 5.4 冲突

- 判定：`server.revision > local.base_revision` 且内容不同 → 冲突。
- **裁定：只给两个整体选项（保留本机 / 采用账号），不做逐键合并。** 理由：逐键合并会造出"一半是
  A 机器的 provider、一半是 B 机器的模型"这种状态，失败面比丢掉一次编辑更大；而且冲突本身很少见。
- **不静默丢弃**：未被采用的一侧写到
  `<config dir>/storyide/accounts/<user_id>/settings.conflict-<时间戳>.json`（非密，0600），
  并进审计 `settings_conflict:kept=local|remote`。
- 关闭对话框不选择 → 保持本地 pending 与"未同步"状态，绝不自动挑一边。
- 记录：`updated_at` 进冲突提示，让作者知道"另一台机器在什么时候改的"。

### 5.5 机器覆盖规则（本地运行时）

本地模型 / 本地嵌入 / 本地重排这类 provider，**地址与端口只从机器配置读**：

```
实际 base_url = 本地机器配置（provider 属于本地运行时）
             ≠ 账号设置里的 base_url（该情形下账号域里的 base_url 必须为空）
```

账号域只同步"我选的是本地模型 X"；机器域决定"X 在这台机器上是 `http://127.0.0.1:8080`"。
反过来会导致：在 A 机器同步过去的 `127.0.0.1:8080` 在 B 机器指向空端口，而引擎会以为能用——
正好是"伪造可用"的翻版。

### 5.6 判据（实施时先写）

| 测试 | 断言 |
| --- | --- |
| `test_sign_in_pulls_account_settings_and_applies_them` | 登录后 provider/model 等于服务端值，且写进本地缓存 |
| `test_a_missing_settings_endpoint_degrades_to_local_only` | 404 → 不抛错、不重试、无同步标记 |
| `test_an_offline_edit_is_kept_and_pushed_later` | pending 落盘；重新登录后 `PUT` 带上 `base_revision` |
| `test_a_stale_revision_surfaces_a_conflict_instead_of_overwriting` | 409 → 冲突态；服务端内容未被静默替换 |
| `test_switching_accounts_does_not_leak_settings` | A 的设置不出现在 B 的目录/运行时 |
| `test_the_sync_payload_never_contains_key_material` | 序列化后的 body 不含 §5.1 白名单外的键；对密钥形态做正则断言 |
| `test_local_runtime_address_comes_from_the_machine_not_the_account` | 账号里 base_url 为空时，实际使用机器配置的端口 |
| `test_project_settings_still_override_account_defaults` | 项目模型覆盖优先于账号默认值 |

## 6. 第三部分：密钥只留本机，但按账号分命名空间

### 6.1 现在的问题

`provider_credentials_path()` 返回的是**机器全局一份**。只要一个引擎服务多个账号（或 supervisor
没给每个引擎独立 `HOME`/`XDG_CONFIG_HOME`），所有作者就共用同一份 provider key。今天"一作者一引擎"
把它盖住了，但它不是设计，是巧合。

### 6.2 目标布局

```
<config dir>/storyide/accounts/<user_id>/providers.json       # Fernet 密文
<config dir>/storyide/accounts/<user_id>/providers.key        # 本机密钥，0600
<config dir>/storyide/accounts/<user_id>/providers.web-search.json
<config dir>/storyide/accounts/<user_id>/mcp-secrets.json
<config dir>/storyide/accounts/<user_id>/mcp-secrets.key
```

实现要点：

- 把 `provider_credentials_path()` 改成接收"当前账号"的解析函数；`web_search_settings._settings_path()`
  与 `mcp_secrets_path()` 跟随（前者本来就是从 provider 路径派生，免费获得）。
- `STORYIDE_PROVIDER_CONFIG_FILE` / `STORYIDE_MCP_SECRETS_FILE` 这类显式覆盖**仍然追加账号段**，
  否则部署里一设环境变量就退回全局共享。
- 账号未确定时（本地密码模式、尚未登录）：读 legacy 全局路径**只读**，写入一律要求账号；
  避免"没登录就把 key 写进了一个谁也不属于的命名空间"。

### 6.3 迁移

1. 首次以某账号登录、该账号目录尚不存在时：**只有归属能被唯一确定**（`auth_sessions` 里只有一个
   `identity:usr_…` tag，且与 vault 所有者标记一致）才把 legacy **移动**（不是复制）到账号目录，
   记审计 `secrets_migrated:account=usr_…`。归属不唯一 → 走第 2 条，绝不移动。
2. **认不出归属时不猜**（裁定）：没有 vault 所有者标记时，`auth_sessions` 里哪怕只有一条
   `identity:usr_…` 也只能算提示，不能当证据。
   认不出就保持 legacy **只读**——继续能用，但绝不写入；同时在设置页给一次性提示：
   「这台机器上有一份旧的全局密钥，无法确定属于哪个账号」，提供两个明确动作：
   **「归到当前账号」**（作者显式认领，移动文件 + 审计 `secrets_claimed:account=usr_…`）或
   **「重新输入」**（作者自己填，legacy 保持只读不动）。
   理由：把 A 的密钥静默归给 B，后果是 B 用 A 的额度、A 的账单、A 的配额——比"多输一次"严重得多。
3. 本地密码模式继续读 legacy；这类部署没有账号，不需要命名空间。

### 6.4 换设备怎么办

- 默认：在新设备**重新输入一次**（一行文案说明，"密钥不会上服务器"）。
- 可选（v2，不在本期）：本机导出加密文件（口令保护），由作者自己搬运；绝不经过服务器。

### 6.5 怎么证明"真的没上传"

- 同步层只接受 §5.1 白名单键，`_reject_unknown_keys()` 在序列化前抛错；
- 一条测试把 provider key 塞进设置对象，断言 `PUT` 之前的序列化直接失败；
- 一条测试扫描 `<config dir>/storyide/accounts/<user_id>/settings*.json`，断言不含任何密钥形态
  （`sk-` 前缀、`yxat_`/`yxrt_` 身份令牌前缀、32 位以上高熵串等模式化断言，宁严勿松）。

## 7. 生效优先级（组合起来之后）

```
环境变量（STORYIDE_*）           ← 部署/调试覆盖，最高
项目设置（vault 内）             ← 只对这篇作品
账号设置（同步下来的默认值）
内置默认
```

密钥例外：`环境变量 > 本机账号注册表`，**永不从账号同步层取值**。

## 8. 威胁模型

| 事件 | 影响 | 缓解 |
| --- | --- | --- |
| NAS 被拿下 | 作者设置、邮箱、vault 名单暴露；**拿不到任何 provider key**（不变量 I1） | 白名单 + 无密钥端点 + 负向测试 |
| 账号被盗 | 可登录该账号的 vault（与今天同级）；能改设置；**仍拿不到 key** | 账号侧 2FA（管理端已具备）；绑定校验只防串号，不防合法登录 |
| 作者本机被盗 | key 泄露（与今天相同） | 0600 + Fernet + 本机 key；可选择不落盘 |
| vault 被复制 | 作品 + 项目设置 + 所有者 id；无 key、无 token | 现有备份守卫 |
| 备份外流 | 正文本来就外流；新增仅 `user_id` | 已在 §4.1 记录取舍 |
| 同步载荷被截获 | 无密钥可截 | TLS；白名单 |

## 9. `yanxu-server` 需要新增的东西

1. 表 `user_settings`（§5.2）+ 迁移 `007_user_settings`。
2. `GET /v1/me/settings`、`PUT /v1/me/settings`（带 `base_revision`，409 语义）。
3. 服务端白名单校验（与引擎同一份键表，独立实现一次，不共享代码）。
4. **负向保证**：不新增任何密钥端点；加一条测试断言 `/v1/me/settings` 的写入路径拒绝 `*_key` 键。
5. 可选：管理端查/清某作者的设置（隐私说明要写清：管理员看得到 provider 选择，看不到 key）。

## 10. 落地顺序与估时

| 阶段 | 内容 | 依赖 | 估时 |
| --- | --- | --- | --- |
| P0 | 三条不变量落成测试骨架（红）+ 审计 outcome `refused` 扩展 | 无 | 0.5 天 |
| P1 | vault 绑定（§4）：标记、登录校验、CLI 改绑、文案 | 无 | 0.5–1 天 |
| P2 | 密钥按账号命名空间（§6）+ 迁移 + 守卫测试 | 无（不依赖 NAS） | 0.5 天 |
| P3 | 账号设置同步（§5）：本地缓存/outbox/冲突/404 降级 | NAS 端点就绪 | 1 天 |
| P4 | 冲突与"未同步"UI 文案、审计、文档 | P3 | 0.5 天 |

P1、P2 可以立刻做，不依赖 `yanxu-server`；P3 才需要 NAS 配合。
总量约 3 天，含 ~16 条判据。

## 11. 不做

- 不做密钥同步（作者已裁定）；
- 不做跨作者共享凭据；
- 不做行级 owner / 项目级 ACL；
- 不做主题、布局同步（localStorage 够用）；
- 不做服务端任何形式的"代持密钥"（包括只读回显、掩码导出）；
- 不做自动重绑（账号重建必须显式操作）。

## 12. 裁定与仍待确认

### 已裁定（2026-12-01，作者授权裁定）

| # | 问题 | 裁定 | 一句话理由 |
| --- | --- | --- | --- |
| 1 | 认不出归属的 legacy 全局密钥 | **只读保留，不猜归属**；设置页给「归到当前账号」/「重新输入」两个显式动作，认领写审计 | 静默把 A 的密钥归给 B，等于让 B 用 A 的额度和账单 |
| 2 | 账号重建后的改绑 | **只允许本机 CLI**，不接受任何远程触发（含管理端） | 归属栅栏不该能被一次 HTTP 请求移动 |
| 3 | 设置冲突怎么解 | **整体二选一，不逐键合并**；未采用的一侧落盘留底，绝不静默丢弃 | 逐键合并会造出半 A 半 B 的配置，失败面更大 |

### 仍待确认

1. "未同步"要不要在侧边栏常驻角标，还是只在设置页显示？（纯 UI 取舍，不阻塞 P1–P3）
2. `user_settings` 在注销账号时的删除语义，需要 NAS 侧确认（随账号删除 / 保留 N 天 / 立即清空）。

## 附录：本轮核对过的位置

- `backend/provider_credentials.py#provider_credentials_path`、`#secret_file_paths`
- `backend/web_search_settings.py#_settings_path`
- `backend/mcp_secrets.py#mcp_secrets_path`
- `backend/auth/store.py#AUDIT_OUTCOMES`、`#AUTH_SCHEMA`
- `backend/auth/service.py#session_password_tag`、`#start_identity_session`
- `backend/remote/identity_service.py#identity_session_tag`、`#status`
- `backend/story_backup.py#_scope_agent_snapshot`、打包段（`manifest.json` + 三个库）
- 只读查询：`data/.storyide/story.sqlite3`（118 张表）、`data/.storyide/auth.sqlite3`

## 13. 实施记录（2026-12-01）

### 已落地：P1 vault↔账号绑定

| 东西 | 位置 |
| --- | --- |
| 所有者标记读写与校验 | 新模块 `backend/vault_owner.py`（`schema_meta` 四个键；`VaultOwner`/`VaultOwnerError`） |
| 登录/注册时校验 | `backend/remote/identity_service.py#_claim_vault`，在**写 token 与建会话之前**；异账号抛 `IdentityError("vault_owned_by_another_account")` |
| 网关身份校验 | `backend/http/dependencies.py#_require_vault_owner`，403 `{"detail": {"code": ...}}` |
| 登录页文案 | `backend/http/login_page.py`；`/login`、`/register` 都跳 `?error=vault_owned_by_another_account` |
| 审计 | 事件 `vault_bind`、`vault_rebound`；结果 `refused`（`backend/auth/store.py#AUDIT_OUTCOMES`）；detail `vault_owner_mismatch:current=…,owner=…` |
| 本机 CLI | `vault-owner`（默认显示；`--bind`、`--rebind --reason`、`--claim-secrets`），见 `backend/cli.py#_vault_owner_command` |

行为要点：未绑定的 vault 由第一次成功登录认领（`source=first_sign_in`）；被拒绝的账号**不写 token、
不建会话**；改绑要求非空 `--reason` 且引擎必须停止（vault 锁）；没有任何 HTTP 改绑路径。

### 已落地：P2 密钥按账号命名空间

- 目录：`…/agent/accounts/<user_id>/{providers.json, providers.web-search.json, mcp-servers.json, mcp-secrets.json}`（外加各自的 `.key`）。
- 读取：**账号优先 + legacy 兜底**（逐个文件解密后合并），升级后旧密钥照常可用。
- 写入：只落账号目录，legacy 文件字节不变（有测试守着）。
- 认领：`vault-owner --claim-secrets --user usr_…` 只**复制**（不删除、不改写共享文件），并写 `secrets_claimed`。
- 账号切换：`runtime.identity_account_id` 在登录时设置、登出/令牌失效时清空，命名空间随之切换。

### 判据

```
tests/test_vault_owner.py          10 passed（认领、拒绝、重启、拷贝 vault、本地模式、网关、改绑、CLI、无 HTTP 改绑）
tests/test_secret_namespace.py     10 passed（命名空间、写隔离、合并读取、账号互不可见、认领、secret_file_paths、MCP、web search、登录切换、CLI 认领）
tests/test_account_settings.py     8 passed（拉取、404 降级、离线 pending 补推、revision 冲突留底、凭据拒收、账号隔离、loopback、白名单）
聚焦门禁（全部相关套件）             101 passed
全量 pytest -q                      5623 passed / 32 failed（`comm` 对比改动前失败清单：新增 0 条）
PYTHONPATH=tests pytest -q -p vaultguard   5623 passed / 32 failed，未触碰 data/.storyide/，零新增失败
ruff check（全部改动文件）           All checks passed
```

全量的 36 条失败是既有基线（品牌资源、agent harness、commit fixtures、docs anchors、release paths 等），
用 `comm` 对比改动前后的失败清单：新增 0 条、修复 0 条。web 版已用新代码重启（`/health` 200、`/login` 200），
日志 `/private/tmp/yanxu-web7.log`。

### 已知限制（下一轮处理）

0. **P4（冲突/未同步的界面文案）未做**：`/api/auth/identity/settings` 已经把 `state`（`synced`/`pending`/`conflict`/
   `unsupported`）交给前端，但界面还没有消费它；冲突目前只能靠 `settings.conflict-*.json` 和接口看。
1. **legacy-only 的密钥无法在账号内清除**：`clear_provider_api_key` 只改账号文件，合并读取仍会看到 legacy
   的值；界面会显示"未配置"却仍能取到 key。建议：清除前先认领，或让清除返回 `legacy_only` 状态并给提示。
2. **设置页的认领提示 UI 未做**：目前只能用 CLI 认领。
3. P3（账号设置同步）与 P4（冲突/未同步 UI）未开始；引擎侧可以按 §5.3 的 404 降级先写。

### 已落地：P3 账号级设置同步（非密）

| 东西 | 位置 |
| --- | --- |
| 白名单与序列化 | 新模块 `backend/account_settings.py`：只允许 11 个键；密钥形状的键/值一律 `AccountSettingsError`；`for_sync()` 在上行前清掉 loopback `base_url` |
| 本地缓存 | `…/storyide/identity/accounts/<user_id>/settings.json` + `settings.pending.json`（0600） |
| 客户端 | `IdentityClient.settings()` / `put_settings()`；404 → `not_supported`，409 → `stale_revision` |
| 拉/推 | `identity_service.refresh_account_settings()` / `save_account_settings()`；登录后 best-effort 拉取，失败绝不影响登录 |
| 状态 | `synced` / `pending` / `conflict` / `unsupported` / `local_only` / `signed_out`，由 `/api/auth/identity/settings` 暴露 |
| 冲突 | 整体二选一：本地不被覆盖、服务端不被覆盖，落败方写 `settings.conflict-<ts>.json` |
| 默认值 | 从未配置过模型的 vault 继承账号设置（`model_settings._settings_values` 的"无行"分支）；vault 行仍优先 |
| HTTP | `GET/PUT /api/auth/identity/settings`、`POST /api/auth/identity/settings/sync` |

**机器绑定规则**：loopback 的 `model.base_url`（`127.0.0.1`/`localhost`/`::1`）在上行时被清空、下行时保留
本机值 —— 否则 A 机器同步过去的 `127.0.0.1:8080` 到 B 机器会指向空端口而看起来"已配置"。

**密钥不变量**：`sanitize()` 拒绝未列入白名单的键、拒绝凭据形状的键名，也拒绝看起来像密钥的长串值；
测试断言每一次推送载荷里都没有 `sk-` 片段，并验证 `model.api_key` 会得到 422。

判据：`tests/test_account_settings.py` 8 passed（拉取、404 降级、离线 pending 后补推、revision 冲突留底、
凭据拒收、账号隔离、loopback 规则、白名单）。

### 已落地：P4 客户端账号弹窗（只放账号信息）

作者两次裁定后的最终形态：

1. 入口在**账号菜单**，打开的是**居中弹窗**（不是侧边抽屉）；
2. 弹窗**只放账号信息**，不放任何服务商 / 接口地址 / 超时 / 上下文这类**连接配置** ——
   那些归「设置 → 连接」，同一项配置不能有两个入口；
3. 同步状态只作**只读事实**展示（`已同步` / `未同步` / `账号服务未提供`），弹窗里不提供编辑、
   重试或冲突处理。

> 过程记录：第一版做成了侧边抽屉并带模型/接口表单，作者指出"应该是弹窗、且不该包含 API 设置"，
> 已改为现在的形态并删除旧组件。

| 东西 | 位置 |
| --- | --- |
| 数据客户端 | `frontend/src/services/accountSettings.ts`：严格的载荷/响应解析；`toWire()` 只从固定键表拼请求体（供后台同步与后续"设置→连接"的账号默认层复用） |
| 界面 | `frontend/src/components/ui/AccountDialog.tsx`：沿用产品其它模态的 `@heroui/react` `Modal.Backdrop/Container/Dialog` 约定（`bg-ink/35` 遮罩、`rounded-window` + `shadow-overlay`、标题栏/页脚 `border-line` 分隔、11px 说明字），头像 + 姓名 + 状态点、邮箱/账号 ID/工作区三行、账号设置同步状态一行；Esc/遮罩/关闭按钮都可关。居中靠 `Backdrop` 上的 `flex items-center justify-center`（与 `ProjectSetupDialog` 同一写法），`Container` 只负责宽度与外边距 —— 只在 Container 上写居中会让弹窗贴在视口左上角 |
| 入口 | `frontend/src/components/ui/AccountMenu.tsx` 的「账号信息与设置」（本地模式不显示） |
| 新增只读端点 | `GET /api/auth/identity/vault`（工作区所有者；**不提供 HTTP 改绑**） |
| 冲突解决端点 | `POST /api/auth/identity/settings/resolve`，`{"choice": "local" \| "remote"}` |

弹窗里能看到：显示名、邮箱、在线状态、账号 ID、工作区归属（属于当前账号 / 属于谁 / 未绑定）、
账号设置同步状态，以及「退出登录」「关闭」。底部一句说明连接配置在「设置 → 连接」、密钥不出本机。

判据：`frontend/src/services/accountSettings.test.ts` 8 passed、`frontend/src/components/ui/AccountDialog.test.tsx` 5 passed、
`GET /api/auth/identity/vault` 1 passed（`tests/test_vault_owner.py` 现 11 passed）、冲突两种解法 2 passed
（`tests/test_account_settings.py` 现 10 passed）。前端全量 `vitest` 193 files / 2042 passed（连续两次跑的其中一次出现过 2 条既有 flake，重跑全绿）；`tsc --noEmit` 通过；
生产包重建（`npm --prefix frontend run build`）。


# 全面评审：P0 清单（2026-11-24 第二轮只读审计）
> **历史现场说明**：本文记录的当日临时验证实例运行在 `127.0.0.1:8765`（真实 vault），它是当轮作者机器上的既有进程，**不是默认启动端口**。`config.yaml` 的直接启动默认端口是 `8000`；`compose.yaml` 把宿主机 `${STORYIDE_PORT:-8765}` 发布到容器的 `8000`。文中 `--port 8765` 命令是当日复现记录，不是现行启动指引。


来源：2026-11-24 对**运行中的应用**（`127.0.0.1:8765`，真实 vault `data/`，327 端点、
2 个项目、10 章、47 条资料、4 份交付）做的第二轮只读审计。

第一轮评审的 P0-2（交付下载）已修复并验证，见
[交付下载修复实施与验证](2026-11-24-delivery-download-repair.md)。
本轮重新量 P0，**不沿用第一轮的结论**。

## 执行口径

- **只读**。除 P0-2 已完成的迁移外，本轮不写真实 vault。
- 读数来自运行中的应用与真实 vault，不是读代码猜的。
- 每项都给出「怎么量到的」，可复现。

## 一个必须先说的操作失误

审计「自动保存」时我在作者正文里敲了 4 个字（`审计探针`），自动保存把它写进了
`chapter_revisions`。**已完整还原**：

| 项 | 状态 |
| --- | --- |
| 磁盘 `第一卷/第一章.md` | 还原到探针前版本，`content_fingerprint` = `35f21348…`（与探针前那一版逐字节一致） |
| DB `chapters.current_revision_id` | 指回 `chapter_rev_8f6eb7996b0e4cbc938c498209035f4a` |
| 探针产生的 `chapter_rev_a9f34907…` | 已删除 |
| 其余 9 章 | 未受影响（`content_length` 全部与审计前一致） |
| `story_commits` | 无探针产生的 commit（最新仍是 2026-11-08） |
| 全库一致性 | 10/10 章的 DB 版本与磁盘 hash 一致 |

留底：`/tmp/story-before-restore.sqlite3`（还原前）、`/tmp/story-before-p02.sqlite3`（P0-2 迁移前）。
**本轮之后一律不再写真实 vault。**

## 基线读数

| 项 | 读数 |
| --- | --- |
| 端点 | 327（322 个 `/api`） |
| 项目 | 2（`default` 示例作品 10 章 / `2` 示例作品二 0 章） |
| 章节 | 10（6 completed / 4 planned），正文 2605/1230/2439/2051/2365/3021 字，后 4 章 0 字 |
| 资料 | 47 条实体、31 篇文稿 |
| 交付 | 4 份，全部可解析（P0-2 修复后） |
| 读接口耗时 | 图谱 30ms、蓝图 8ms、会话 19ms、搜索 21ms、时间线 7ms、字数 15ms |
| 前端控制台错误 | 0（首页 + 五个工作面走一遍） |
| 前端 4xx | **1 处**（见 P0-1，已修） |
| 章节 DB↔磁盘一致性 | 10/10 一致 |
| 项目隔离 | 跨项目读章节 → 404（正确） |
| 备份 | 139 MB 成功，26 个成员，无密钥泄漏 |
| Agent 回合终态 | 193 succeeded / 22 failed / 5 outcome_unknown / 2 canceled / 1 expired，**失败全部有作者可读消息** |

---

## P0-1 字数统计：真实应用上 100% 失败，且完全静默

### 怎么量到的

走一遍五个工作面，抓所有 4xx：

```
failed requests:
   400 GET /api/story/deliveries/word-count?project_id=default
```

前端请求 `/api/story/deliveries/word-count`，后端注册的是 `/api/story/word-count`：

```
frontend path -> 400 {"code":"invalid_payload","message":"delivery artifact not found"}
backend path  -> 200 {"chapters":[{"title":"第一章 入铺五年","words":1947,"characters":2368}, ...]}
```

`PUT` 目标字数同样错：前端 `/api/story/deliveries/word-count/target` → **405**，
后端 `/api/story/word-count/target` → 200。

### 为什么算 P0

2026-11-24「创作者缺失功能 2」交付的字数统计与目标，在真实应用上**一个字都看不到**。
`DeliveryPanel.tsx:100` 的写法是：

```ts
void fetchWordCount(projectId).then((result) => {
  if (!cancelled && result.kind === 'ok') setWordCount(result.report);
});
```

`kind !== 'ok'` 时**什么都不做** —— 没有提示、没有重试、没有日志。
Playwright 实测：`delivery-word-count` 元素数量 **0**，`role="alert"` 数量 **0**。

### 判据（先红）

1. `fetchWordCount` 打到 `/api/story/word-count`，真实 vault 返回 200 且 `total.words > 0`。
2. `saveWordCountTarget` 打到 `/api/story/word-count/target`，返回 200。
3. 字数读失败时面板显示可读文案（不是静默消失）。
4. 字数读成功时 `delivery-word-count` 元素存在且含「全书 X 字」。
5. 一条**契约判据**：前端所有 `/api/...` 字面量都能在 OpenAPI 里找到对应路由
   （这条能一次性挡住同类错误，见下）。

### 实现

- `frontend/src/services/delivery.ts` 两处 `BASE` 改成独立的 `WORD_COUNT_BASE = '/api/story/word-count'`。
- `DeliveryPanel.tsx` 的 `useEffect` 补失败分支：`setWordCountError(...)`，渲染一行
  `role="status"` 的「字数读不到：<原因>」。
- 新增 `tests/test_frontend_api_paths.py`：解析 `frontend/src/services/*.ts` 里的
  `/api/...` 字面量，与 `backend.main:app` 的 OpenAPI 路由表比对。
  **模板字符串要按前缀匹配**（`/api/story/chapters/${id}` → `/api/story/chapters/{x}`）。

### 风险

- 契约判据会扫出大量「前缀匹配不上」的误报（本轮试过：83 条，绝大多数是模板字符串被截断）。
  必须先做**前缀归一化**再比对，否则这条门第一天就红。
- 改 `BASE` 会影响 `previewDelivery` / `listDeliveries` / `createDelivery` 吗？
  不会 —— 它们用的是 `BASE = '/api/story/deliveries'`，字数用的是另一个常量。

---

## P0-2 交付下载（**已完成**）

见 [交付下载修复实施与验证](2026-11-24-delivery-download-repair.md)。真实 vault 实测：
4 行路径改写、`byte_size` 从 4/4 `None` 变真实值、备份从「整体拒绝」变 139 MB 成功。

---

## P0-3 运行中的服务跑的是旧代码，作者看到的不是当前工作树

### 怎么量到的

```
$ ps aux | grep uvicorn
<author> 40844  ... 2:04PM  .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765
```

服务 14:04 启动，P0-2 的改动在 18:00 之后。实测：

```
GET /api/story/deliveries/{id}/download  → 400     （新代码应为 200）
GET /api/story/deliveries                → 无 has_file 字段（新代码应有）
```

### 为什么算 P0

这不是代码缺陷，是**验收缺陷**：作者在 8765 上看到的界面与工作树不是同一份代码。
任何「修好了」的声明，如果不重启服务，作者刷新页面看到的仍是旧行为 ——
第一轮评审的 P0-2 就是这样被发现的（当时也是旧代码）。

### 判据

1. 服务的启动时间晚于工作树最后一次 `backend/` 改动。
2. `/api/story/deliveries` 的响应含 `has_file`（新契约）。
3. 4/4 交付下载返回 200。

### 实现

**不自动重启**。`docs/implementation/author-materials-handoff.md:87` 明确写着
「不要碰作者在 `127.0.0.1:8765` 上的真实服务」。所以这一项是**交给作者的动作**。

**前端已生效、后端未生效**（2026-11-24 21:00 实测）：

| 面 | 状态 |
| --- | --- |
| 前端 `frontend/dist` | 已重建，字数统计在真实应用上显示「全书 10,248 字」 |
| 后端 8765 | 仍是 14:04 的进程：4/4 交付下载 **400**、`has_file` 字段 **不存在** |

也就是说：**P0-1 已修好且作者现在就能看到；P0-2 的修复要等重启才生效。**

```bash
# 作者确认后执行
kill 40844 && cd <REPO> && \
  .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765 --timeout-graceful-shutdown 2
```

### 风险

- 重启会打断正在跑的 Agent 回合（真实 vault 有 5 条 `outcome_unknown` 就是历次重启留下的）。
  所以**必须由作者选时机**，不能由我代劳。

---

## P0-4 不存在的项目能读、能写（本轮新发现）

### 怎么量到的

探「未知 query 参数是否被容忍」时顺手试了不存在的项目：

```
200 GET /api/story/word-count?project_id=probe-ghost
200 GET /api/story/timeline?project_id=probe-ghost
200 GET /api/story/blueprints/current?scope_key=book&project_id=probe-ghost
400 GET /api/story/chapters?project_id=probe-ghost        ← 正确
400 GET /api/story/entities?project_id=probe-ghost        ← 正确
404 GET /api/documents?project_id=probe-ghost             ← 正确
```

更严重的是**写**：

```
PUT /api/story/word-count/target?project_id=probe-none  {"words": 777}
→ 200 {"target":{"words":777,"characters":null}}
GET /api/story/word-count?project_id=probe-none
→ 200 {"total":{"words":0,...},"target":{"words":777,...}}   ← 真的存下来了
```

真实 vault 的 `story_word_count_target` 因此多了一行 `probe-none`（**已清掉**，
现在表里 0 行，`projects` 仍是 `['2','default']`）。

### 为什么算 P0

项目隔离是 AGENTS.md 的硬约束（「Keep project data isolated by `project_id`」）。
一个不存在的 id 能读数据、能写数据，意味着隔离的边界是**形状**而不是**存在** ——
任何拼错的 id 都会静默成功，作者以为写进了自己的项目。

### 根因

`ProjectContextRegistry.get` 对任何**形状合法**的 id 都无条件造一个 context，
从不检查项目是否存在。而 `story_store_for_runtime` 会检查
（`get_project(create_if_missing=False)`）。同一个概念有两套语义，谁用哪套是随机的。

**9 份 `get_project_context` 副本**（`main.py` + 8 个 router），全是同一句
`context_for_runtime(current_runtime(), project_id)` —— 修一份等于没修。

### 判据（先红）

1. 幽灵项目读字数 → 报错。
2. 幽灵项目写字数目标 → 报错，且**库里不留行**。
3. 幽灵项目读时间线 → 报错。
4. 幽灵项目读蓝图 → 报错。
5. 真实项目这四条**全部仍然可用**（反方向看守：修成"什么都读不到"比不修更糟）。
6. 建项目流程**不被**这道检查挡住。

### 实现

**检查不能放进 `context_for_runtime`** —— 实测：`create_project` 会因此 400
（它要先拿到一个还不存在的项目的 context 才能查删除日志）。所以拆成两个入口：

| 入口 | 语义 | 谁用 |
| --- | --- | --- |
| `context_for_runtime` | 工厂：任何合法 id 都给 context | 建/删/恢复/认领等生命周期流程 |
| `existing_context_for_runtime` | 读：显式点名的项目必须存在 | 9 份 `get_project_context` 全部改指它 |

### 风险

- 两个入口的边界是**语义**判断，不是机械规则。判据 6 是这条的看守：
  以后谁把生命周期流程改指 `existing_context_for_runtime`，建项目会立刻红。
- 检查只在 `project_id is not None and project_id != runtime.project_id` 时生效 ——
  不点名时用运行时项目，那是服务自己选的，不是调用方编的。

### 验证

```
# 幽灵项目 4/4 被拒
400 /api/story/word-count?project_id=probe-ghost
400 /api/story/timeline?project_id=probe-ghost
400 /api/story/blueprints/current?scope_key=book&project_id=probe-ghost
400 PUT /api/story/word-count/target?project_id=probe-ghost

# 真实项目 4/4 正常
200 /api/story/word-count?project_id=default
200 /api/story/timeline?project_id=default
200 /api/story/blueprints/current?scope_key=book&project_id=default
200 PUT /api/story/word-count/target?project_id=default
```

（在真实 vault 的**副本**上起独立服务跑的，真实 vault 全程只读。）

## P1（本轮顺带量到，不在 P0 范围）

| 项 | 读数 | 说明 |
| --- | --- | --- |
| 24 处 `except Exception: pass` | 逐条看过 | 绝大多数是刻意的 best-effort（缓存失效、账本收尾），有注释说明。**不算缺陷** |
| 4 章正文为空 | 第七章~第十章 `content_length = 0` | 状态是 `planned`，符合预期 |
| 章节列表不报字数 | `chapters` 表无 `content_length` 列 | 字数在 `chapter_revisions` 上，列表不查它是设计选择 |

## 明确不做

- 不重启 8765（作者动作）。
- 不修 P1 的 24 处 `except: pass`（逐条看过，都是刻意的）。
- 不碰 `data/.storyide`（本轮之后）。
- 不操作 Git index，不提交、不推送。

## 阶段状态

| 项 | 状态 | 读数 |
| --- | --- | --- |
| P0-1 字数统计路径 | **已完成** | 真实应用从 400 变 **全书 10,248 字**，零 4xx |
| P0-2 交付下载 | **已完成** | 4/4 可解析，备份 139 MB |
| P0-3 服务跑旧代码 | **代码部分已完成，重启待作者** | `/health` 现在会报 `degraded` + `code.stale`；8765 仍是旧进程 |
| P0-4 幽灵项目能读能写 | **已完成** | 幽灵 4/4 被拒，真实项目 4/4 正常 |

## P0-1 实施记录

**改法**：

- `frontend/src/services/delivery.ts` 新增 `WORD_COUNT_BASE = '/api/story/word-count'`，
  两处调用改用它（以前拼的是 `${BASE}/word-count`，`BASE` 是交付路由）。
- `DeliveryPanel.tsx` 的 `useEffect` 补失败分支：`setWordCountError(...)`，
  渲染 `data-testid="delivery-word-count-error"` 的「字数读不到：<原因>」。
- 新增 `tests/test_frontend_api_paths.py`：把前端所有 `/api/...` 字面量与
  `backend.main:app` 的 OpenAPI 路由表比对。**模板字符串按前缀归一化**
  （`/api/story/chapters/${id}` → `/api/story/chapters`），否则会报 83 条假缺陷。

**判据（先红，已确认红）**：

| 判据 | 修复前 | 修复后 |
| --- | --- | --- |
| `字数统计打的是后端真正注册的那条路由` | 红（`/api/story/deliveries/word-count`） | 绿 |
| `保存字数目标打的是后端真正注册的那条路由` | 红 | 绿 |
| `字数读不到时说读不到，不静默消失` | 红（旧断言把「不画那一行」当预期） | 绿 |
| `test_every_frontend_api_literal_matches_a_registered_route` | 红（精确报出 `delivery.ts: /api/story/deliveries/word-count`） | 绿 |

**为什么这个 bug 藏了这么久**：`DeliveryPanel.test.tsx` 里原本有一条
「字数读不到时不画那一行（不摆一个空壳）」—— 它把**静默失败当成了预期行为**钉住。
真实应用上字数 100% 失败时，作者看到的是「功能没做」，而不是「读不到」。
这条断言已改成「说读不到」。

**真实应用实测**（重建 `frontend/dist` 后）：

```
word-count element: 1
  text: 全书 10,248 字
word-count-error element: 0
failed requests: []
```

## 验证（P0-1 实施后）

```bash
.venv/bin/python -m ruff check backend tests/test_frontend_api_paths.py   # All checks passed
.venv/bin/python -m pytest -q tests/test_frontend_api_paths.py            # 3 passed
.venv/bin/python -m pytest -q                                            # 45 failed / 5439 passed
npm --prefix frontend run typecheck                                      # 通过
npm --prefix frontend run lint                                           # 0 error / 34 warning（与基线一致）
npm --prefix frontend test                                               # 2018 passed（P0-2 后是 2016，+2）
npm --prefix frontend run build                                          # 通过
npm --prefix frontend run test:browser                                   # 367 passed
```

**全量 Python 的 45 条失败**：与 P0-2 之后**逐条同名**，没有新增。
`+3 passed` 正是 `test_frontend_api_paths.py` 的 3 条新判据。

**浏览器门 367 passed**：与基线一致。

## 真实应用实测（重建 dist 后）

```
交付面板：
  word-count element: 1
    text: 全书 10,248 字
  word-count-error element: 0
  failed requests: []
```

后端仍是旧进程，所以交付下载仍 400 —— 见 P0-3。

## 补验：P0-2 的端到端证据（2026-11-24 21:20）

P0-2 之前只用直接 Python 调用验证过（`NarrativeStore.get_delivery` / `create_story_backup`），
**没走 HTTP**。这一块补上了：把真实 vault 整个复制到 `/tmp/p02-vault`，用新代码起一个
独立服务（8799），在副本上跑完整链路 —— 真实 vault 全程只读。

```
# 4/4 交付下载
delivery_2c62e491e0e74617ba3064f9435440d1 200
delivery_55b237a91c1e4b5a9c6f77831e9936f9 200
delivery_28d42fff85cc499b8ed23c65ff6fa4cb 200
delivery_f95b2e8a39f24bb8a10c1d6f1e356d51 200

# 列表契约
delivery_2c62e491e0e has_file=True byte_size=17364
delivery_55b237a91c1 has_file=True byte_size=10802
delivery_28d42fff85c has_file=True byte_size=10879
delivery_f95b2e8a39f has_file=True byte_size=9599

# 字数统计（P0-1）
/api/story/word-count            -> 200
/api/story/deliveries/word-count -> 404   （旧路径确实不存在）

# 备份
backup OK: 139,187,623 bytes

# 缺失文件
has_file: False  freshness: {'state': 'unverifiable', 'reason': 'artifact_file_missing'}
```

**真实 vault 全程未被写入**：副本已删除，`data/` 仍是 2.0G，
10/10 章的 DB 版本与磁盘 hash 一致。

**结论**：P0-2 的修复在真实数据上端到端成立，不只是单测绿。

## 验证（P0-4 实施后）

```bash
.venv/bin/python -m ruff check backend tests/test_project_boundary.py   # All checks passed
.venv/bin/python -m pytest -q tests/test_project_boundary.py            # 6 passed
.venv/bin/python -m pytest -q                                          # 45 failed / 5445 passed
npm --prefix frontend test                                             # 2018 passed
npm --prefix frontend run typecheck                                    # 通过
npm --prefix frontend run test:browser                                 # 367 passed
```

**全量 Python 的 45 条失败**：与 P0-1 之后**逐条同名**（`comm -13` 差集为空），没有新增。
`+9 passed` = `test_frontend_api_paths.py` 的 3 条 + `test_project_boundary.py` 的 6 条。

> 一次复跑报了 46 failed，再跑是 45 —— 逐条比对差集为空，是偶发（并发/时序），不是回归。
> 记在这里，免得下次有人拿那一次的数字当基线。

## 本轮两次操作失误（都已还原）

| 失误 | 后果 | 还原 |
| --- | --- | --- |
| 审计自动保存时在作者正文里敲了 4 个字 | 自动保存写进了 `chapter_revisions` | 磁盘 hash 与探针前逐字节一致；探针版本已删；其余 9 章未动 |
| 探「未知参数」时对不存在的项目写了字数目标 | 真实 vault 的 `story_word_count_target` 多了一行 `probe-none` | 已删除；现在表里 0 行，`projects` 仍是 `['2','default']` |

第二次失误**恰好挖出了 P0-4** —— 但它本来不该以这种方式被发现。
后续探针一律先复制 vault 到 `/tmp` 再动手。

## 第三轮补验（2026-11-24 22:30）：写路径与字数口径

在真实 vault 的**副本**上（`/tmp/audit-vault`，独立服务 8797）逐条量了作者最怕丢数据的路径。

| 探针 | 读数 | 结论 |
| --- | --- | --- |
| 并发写同一章（带 CAS） | 一个 200、一个 400 `revision conflict` | 正确 |
| 并发写同一章（**不带** CAS） | 3/3 全部 400 | 正确：后端强制要求 CAS，不会静默丢正文 |
| 章节正文往返（emoji/全角/制表/换行） | 逐字节一致 | 正确 |
| 50 万字章节写入 + 读回 | 200，往返一致（502,367 字） | 正确 |
| 过期 fingerprint 写笔记 | 409 `chapter_write_requires_revision` | 正确：章节必须走章节路由 |
| 字数统计口径 | `reported` 与「去掉 Markdown 标记后的字符数」精确对应（1139 vs 1138） | 正确，不是 bug |

**没有新 P0。** 写路径的 CAS 纪律是完整的。

> 副本上我的并发探针把第二章正文覆盖成了 `# 并发探针 A` —— 那是**副本**，
> 已随副本删除。真实 vault 10/10 章的 DB 版本与磁盘 hash 一致（每轮都验）。

## P0-3 的可修部分：`/health` 必须能说出「你跑的不是当前代码」

### 为什么这不是纯运维问题

P0-3 表面是「重启一下」，但它**连续两轮**以同一个形状出现：第一轮评审的 P0-2 是在旧进程上
发现的，第二轮又重演了一次。根子是**没有任何机制能发现「跑的不是当前代码」** ——
`/health` 一直报 `healthy`，而所有门禁都是绿的。

前端已经有对应物：`frontend/dist/.src-digest.json` 记录 `src/` 的内容摘要，
浏览器门用它证明 `dist` 来自**这一份**源码。后端没有。

### 判据（先红）

1. `/health` 带上启动时的源码摘要（`code.digest` / `code.started_at`）。
2. 磁盘代码比进程新时 `/health` 报 `degraded`，`code.stale` 为真，并给一句人话。
3. 刚启动的进程**不许**被误报（反方向看守）。
4. 摘要覆盖 `backend/`，同一份源码两次算出同一个值。
5. 内容变了摘要必须变。
6. **只改 mtime 不算代码变了**（`git checkout` 会把 mtime 推新而字节不变）。

### 实现

新增 `backend/code_digest.py`（只依赖标准库）：

| 符号 | 作用 |
| --- | --- |
| `source_digest(root)` | 该目录下所有 `.py` 按**相对路径排序**后逐个喂 sha256 |
| `backend_source_digest()` | 本仓库 `backend/` 的摘要 |
| `describe_process_code(started_at)` | `/health` 里那一格：启动摘要 + 是否落后 |

`_STARTED_DIGEST` 在模块导入时算一次 —— 之后磁盘怎么变都不影响它。
`stale` 判的是**摘要**，不是 mtime：mtime 只用来给一句人话，不参与判定。

接进 `backend/http/routers/system.py` 的 `/health` 与 `/health/ready`：
`healthy` 的条件从 `ready and harness_ok` 变成 `ready and harness_ok and not stale`。

### 实测（新代码起的独立服务 8796）

```
# 刚启动
status: healthy   code.stale: false
code.digest == code.current_digest

# 往 backend/code_digest.py 追加一行注释之后
status: degraded  code.stale: true
detail: 后端源码在进程启动之后改过；当前进程跑的不是磁盘上的代码，重启后才生效。
/health/ready -> 503

# 还原那一行之后
status: healthy   code.stale: false
```

**旧进程（8765）连 `code` 字段都没有** —— 这本身就是「它跑的是旧代码」的证据。

### 风险

- 摘要要读 `backend/` 下所有 `.py`（约 300 个文件）。实测 `/health` 仍是毫秒级；
  但它是**每次请求都重算**。若将来 `backend/` 变大到影响 `/health`，把 `current_digest`
  改成按 mtime 缓存即可 —— 判据 6 已经钉住「mtime 不参与判定」，改缓存不会破坏语义。
- 摘要只覆盖 `backend/`，不覆盖 `frontend/`（前端有自己的 `.src-digest.json`）。

## P0-3 的用户可见那一半：界面也要说

`/health` 会报 `code.stale` 了，但**作者不看 `/health`** —— 他看界面。
于是「跑的是旧代码」这件事仍然只有运维知道，作者只能对着一个行为不对的界面猜。

### 判据（先红）

1. `/api/config` 带上 `codeStale`（界面读的是它，不是 `/health`）。
2. 旧进程时 `codeStale` 为真且带一句人话。
3. 刚启动的进程不许被误报（反方向看守）。
4. 前端 `AppConfig` 类型声明这个字段（否则 `tsc` 读不到）。
5. 外壳真的**画出来** —— 一个只进类型不画面的字段等于没做。

### 实现

- `backend/http/routers/system.py` 的 `/api/config` 加 `codeStale` / `codeStaleDetail`。
- `frontend/src/services/config.ts` 的 `AppConfig` 声明两格（**可选**：旧服务器没有它们，
  缺省按「不旧」处理 —— 一个可能误报的横幅比一个永远不出现的横幅更糟）。
- `frontend/src/shell/AgentWorkspace.tsx` 渲染一条 `data-testid="code-stale-notice"` 的橙色窄条。

### 实测（新代码起的独立服务 8795）

```
刚启动                    → codeStale: False
往 backend/ 追加一行注释  → codeStale: True
                            detail: 后端源码在进程启动之后改过；当前进程跑的不是磁盘上的代码，重启后才生效。
界面                      → data-testid="code-stale-notice" 数量 1，可见，文案同上
还原那一行                → codeStale: False
```

截图确认：顶部一条橙色窄条，不挡操作，重启后自己消失。

### 一个必须说清的边界

**8765 上现在看不到这条提示** —— 因为它的 `/api/config` 里没有 `codeStale` 字段
（旧后端）。这不是缺陷，是「旧后端」的必然结果：**这条提示本身也要重启才生效**。
它修的是「以后不会再有人对着旧界面猜」，不是「这一次的旧界面会自己变好」。

## P0-3 交接（剩余部分：重启）

**重启是作者动作，不是代码工作。** 服务 14:04 启动，早于 P0-1/P0-2/P0-4 的全部改动，
所以作者现在在 8765 上看到的仍是旧行为。

| 面 | 状态 |
| --- | --- |
| 前端 `frontend/dist` | 已重建：字数统计显示「全书 10,248 字」 |
| 后端 8765 | 旧进程：4/4 交付下载 400、无 `has_file`、幽灵项目仍能读 |

### 重启现在是安全的（2026-11-25 00:30 实测）

之前我一直说「重启会打断在跑的 Agent 回合」，所以留给作者选时机。本轮量了一下，
**现在没有任何在跑的东西**：

| 检查 | 读数 |
| --- | --- |
| `agent_v2_attempts` 里 `status='running'` | **0** |
| `story_jobs` 里 `queued`/`running`/`claimed` | **0** |
| 历史 5 条 `outcome_unknown` | 全部保留了正文（825/697/511/561/68 字） |

而且重启恢复逻辑本身是完整的（`agent_store.py#recover_incomplete_turns`）：
把 `running` 的 attempt 转成 `outcome_unknown`、**保留已产出的正文**、
给作者一句「服务重启时运行结果未知，请核对后继续。」——
历史那 5 条就是这么来的，正文都在。

**结论：现在重启不会丢任何东西。**

重启命令：

```bash
kill 40844 && cd <REPO> && \
  .venv/bin/python -m uvicorn backend.main:app --host 127.0.0.1 --port 8765 --timeout-graceful-shutdown 2
```

### 重启后应看到什么（已在 vault 副本上完整模拟过）

把真实 vault 复制到 `/tmp/restart-vault`，用新代码起独立服务（8794），
跑一遍作者重启后会看到的全部：

```
1. /health status: healthy | code.stale: False
2. has_file: [True, True, True, True]
3. download 4/4 → 200 200 200 200
4. word-count → 200
5. ghost project → 400

界面：
   word-count: 全书 10,248 字
   stale notice: 0            ← 代码不旧，不该有提示
   delivery rows: 4
   download links: 4
   4xx: []
```

**真实 vault 全程只读**：副本已删，10/10 章的 DB 版本与磁盘 hash 一致。

## 验证（P0-3 代码部分实施后）

```bash
.venv/bin/python -m ruff check backend tests/test_code_freshness.py   # All checks passed
.venv/bin/python -m pytest -q tests/test_code_freshness.py            # 6 passed
.venv/bin/python -m pytest -q                                        # 45 failed / 5458 passed
npm --prefix frontend run test:browser                               # 365-366 passed / 1-2 failed（既有，见下）
```

**全量 Python 的 45 条失败**：与基线**逐条同名**（`comm -13` 差集为空），没有新增。
`+6 passed` = `test_code_freshness.py` 的 6 条。

## P0 总账

| 项 | 状态 | 证据 |
| --- | --- | --- |
| P0-1 字数统计 | **完成** | 真实应用「全书 10,248 字」，零 4xx |
| P0-2 交付下载 | **完成** | 端到端 4/4 下载 200、备份 139 MB、`has_file` 全 True |
| P0-3 服务跑旧代码 | **完成** | 8765 已重启（pid 14281，10:09）；`/health` 带 `code` 且 `stale: false` |
| P0-4 幽灵项目 | **完成** | 幽灵 4/4 被拒，真实项目 4/4 正常 |

**P0 全部收口。** 8765 已于 2026-11-25 10:09 重启（作者授权），
四个 P0 在真实服务上逐条验证通过。

## 浏览器门的一条既有失败（不是本轮引入）

全量浏览器门跑出 **365 passed / 2 failed**（再跑一次是 366/1 —— 数量不稳定）。
定位到 `browser-tests/authoring-approval.spec.ts` 与 `agent-tasks.spec.ts`，
两者都卡在同一个 helper：

```ts
// frontend/browser-tests/sidebar.ts（**未跟踪文件**，工作树既有）
export async function openSidebarSearch(page: Page): Promise<void> {
  if (await page.getByRole('searchbox').isVisible().catch(() => false)) return;
  const expand = page.getByRole('button', { name: '展开对话列表' });
  if ((await expand.count()) > 0 && ...) { await expand.first().click(); }
  const trigger = page.getByRole('button', { name: '搜索对话' });
  if ((await trigger.count()) > 0) { await trigger.first().click(); }
}
```

两个 `if (count > 0)` 都是**静默跳过**：找不到就什么都不做，然后 `fill` 超时 15s。
失败信息只说「等 searchbox 超时」，不说「展开按钮没找到」。

**已用对照实验排除本轮改动**：把 `code-stale-notice` 整段删掉、重建 `dist`、
单独跑 `authoring-approval.spec.ts` —— **仍然失败**。还原后同样失败。
所以与本轮 P0-3 的界面改动无关。

**不在 P0 范围**：这是浏览器门 helper 的静默失败，属 P1（错误可诊断性）。
记在这里，免得下一轮有人把它算到 P0-3 头上。

## 第四轮补验（2026-11-25 00:10）：静默失败与调用契约

### 前端空 catch

扫出 17 处 `catch {}`，逐条看过 —— **全部有注释说明是刻意的**，且两处最危险的
（`useAutosave.ts:212` / `:485`）不是吞掉，而是转成可重试的 outcome：

```ts
} catch (error) {
  // fetch() rejects on a dropped connection; that is a retryable outcome, not a
  // crash. Losing it here is how an autosave silently stops saving.
  outcome = { kind: 'failed', detail: (error as Error)?.name || 'network' };
}
```

**没有 P0。**

### 后端 `except Exception: pass`

24 处，逐条看过：缓存失效、账本收尾、回滚后保留原错误 —— 都有注释。
`export.py:180` 的「Ignore errors in recursive search」只影响附件查找，不影响正文。

**没有 P0。**

### 新判据：前端调用的 HTTP 方法必须被路由支持

路径对了、方法错了，一样是 405 —— 这是 P0-1 的同类。以前没有任何判据看这一层。

**写这条判据时先踩了自己的坑**：第一版正则只匹配单行 `send('GET', ...)`，
扫到 154 条；我以为漏了多行，加了 `\n?` 反而降到 101 条。实测真相是
**154 条里 108 条是多行**，`\s*` 本来就覆盖换行 —— 我的「修正」才是错的。
所以补了一条**扫描器看守**（`test_the_method_scan_covers_multi_line_calls`）：
总数 > 140 且多行 > 90，扫描器退化会立刻红。

实测注入 `POST /api/search`（GET-only 路由）→ 判据精确报出
`documents.ts: POST /api/search（路由不接受 POST）`。

### 真实读数

```
前端 send() 调用总数：154（其中多行 108）
方法/路径不匹配：0
```

## 重启完成（2026-11-25 10:09，作者授权）

作者选择「你来重启」。动手前重新确认了安全（0 个 running attempt、0 个 active job），
两个库备份到 `/tmp/p03-backup/`（`story.sqlite3` 185MB + `agent.sqlite3` 392MB）。

```
旧进程 pid 40844（14:04 启动）→ kill
新进程 pid 14281（10:09 启动）
```

### 四个 P0 在真实服务上的验证

| 项 | 读数 |
| --- | --- |
| **P0-1** 字数统计 | `/api/story/word-count` → **200**，`total: {words: 10248, characters: 12547}` |
| **P0-2** 交付下载 | **4/4 → 200**；`has_file: [True,True,True,True]`；`byte_size: [17364,10802,10879,9599]` |
| **P0-2** 字节一致 | 下载的 17,364 字节与磁盘文件**逐字节相同** |
| **P0-3** 代码新鲜度 | `/health` 带 `code`，`stale: false`，`digest == current_digest` |
| **P0-4** 幽灵项目 | `word-count` → 404、`timeline` → 404、`blueprints/current` → 400，全部拒绝 |

### 界面验证（Playwright，真实服务）

```
word-count: 全书 10,248 字
stale notice: 0          ← 代码不旧，不该有提示
delivery rows: 4
download links: 4
4xx: []
js errors: 0
```

截图确认：交付面板显示「全书 10,248 字」、4 份交付各带「下载」、无旧代码提示条。

### 重启后真实 vault 完好

```
chapters disagreeing: 0/10
projects: ['2', 'default']
word targets: 0          ← 幽灵行没有回来
```

### 门禁

```
.venv/bin/python -m pytest -q tests/test_code_freshness.py tests/test_code_staleness_surface.py \
  tests/test_project_boundary.py tests/test_frontend_api_paths.py \
  tests/test_delivery_paths.py tests/test_backup_restore_gates.py    # 72 passed
.venv/bin/python -m ruff check backend                               # All checks passed
npm --prefix frontend run typecheck                                  # 通过
npm --prefix frontend test                                           # 2018 passed
npm --prefix frontend run test:browser                               # 365 passed / 2 failed（既有，见下）
.venv/bin/python -m pytest -q                                        # 45 failed / 5458 passed（零新增）
```

## P1 第一项：浏览器门的顺序依赖（2026-11-25 已修）

### 我一开始判断错了

上一轮我把 `authoring-approval` / `agent-tasks` 的失败归给 `sidebar.ts` 的静默跳过。
**错了。** 真实原因有两个，都不是 `sidebar.ts`：

1. **顺序依赖**：`agent-tasks.spec.ts` 与 `chapter-task-panel.spec.ts` 用共享 vault，
   却没调 `ensureExistingStoryWorkspace`。临时 vault 里项目未认领时，
   `ProjectShell` 挂出初始化弹窗挡住整个界面：

   ```
   <div role="dialog" aria-modal="true" aria-label="正在加载初始化设置" ...> intercepts pointer events
   ```

   全量跑时字母序靠前的 `agent-workspace.spec.ts` 顺手认领了项目，它们才「碰巧」能跑。

2. **导航竞态**：`authoring-approval.spec.ts` 在 `page.goto()` 之后**没等外壳就绪**
   就调 `fillSidebarSearch` —— 侧栏还没渲染，等一个不存在的 searchbox 直到 15s 超时。

### 判据（先红）

1. 用 `fillSidebarSearch` 的 spec 必须自己认领项目（或自己起隔离后端）。
2. 每次 `goto` / `reload` 之后、第一次搜索之前，必须等过 `workspace-status`。
3. 扫描器本身要有看守（扫到 > 80 个 spec、> 5 个用该 helper）。

### 实现

- 两个 spec 的 `beforeEach` 加 `await ensureExistingStoryWorkspace(request)`。
- `authoring-approval.spec.ts` 的 `goto` 之后加 `await expect(workspace-status).toBeVisible()`。
- 新增 `tests/test_browser_spec_isolation.py`（4 条判据）。

### 判据自己踩的坑

第一版判据把**注释里**提到的 `fillSidebarSearch` 当成一次调用，于是把一条
**已经修好**的 spec 报成违规。修法：扫描前先剥掉行注释（`_strip_comments`）。

### 实测

```
agent-tasks.spec.ts          单独跑：30.1s 超时 → 3.1s 通过
chapter-task-panel.spec.ts   单独跑：通过（1.9s）
authoring-approval.spec.ts   单独跑：15.3s 超时 → 2.9s 通过
```

## P1 第二项：同一个错误四种形状（**部分修，统一状态码待作者裁定**）

### 读数

```
400 {"detail": "project not found: probe-x"}                                    ← chapters / word-count
404 {"detail": {"code": "project_not_found", "message": "project not found: …"}} ← documents
400 {"detail": "project not found: probe-x"}                                    ← creation-guide
```

界面要判断「这个项目没了」就得同时认多种形状 —— 于是它干脆不认，
把 400 当成「请求写错了」。这正是 P0-1 里字数统计静默消失的同一个机制。

### 判据（先红）

1. 四个端点对「项目不存在」给同一个状态码（404）与同一个 code（`project_not_found`）。
2. 反方向看守：`chapter not found` 保留自己的 code，不许都变成 `project_not_found`。
3. 真实项目这四个端点仍然 200。

### 我改错了一次，已回退

第一版我把 `story_http_error` 的「项目不存在」从 400 改成 404 + code。
**全量跑出 6 条新失败**，全是断言 400 的既有测试：

```
test_project_entry.py            assert client.get("/api/story/project?project_id=alpha").status_code == 400
test_project_onboarding.py       assert .../onboarding == 400
test_story_creation_guidance.py  assert guide(client, other).status_code == 400
test_story_knowledge.py          assert response.status_code == 400
test_story_material_library_api.py  assert missing.status_code == 400
test_story_rag_index_api.py      assert response.status_code == 400
```

仓库里有 **122 处断言 400**、64 处断言 404。把「项目不存在」从 400 改成 404
是一次**契约变更**，影响面远超这一项 —— 我不该单方面做。已回退。

### 保留的部分（正确且无争议）

- `projects.py` 的 3 处 `context_for_runtime` 改指 `existing_context_for_runtime` ——
  creation-guide 是 P0-4 的漏网之鱼：它用工厂入口，所以幽灵项目不报错而是返回空引导。
  这条改动让幽灵项目**报错**（400），与其余端点一致，不改变状态码语义。

### 现状与待裁定

```
chapters / word-count / creation-guide → 400 裸字符串（story_http_error）
documents                              → 404 + {"code": "project_not_found"}（自己的映射）
```

`documents.py` 已经有一套完整映射（404/400/409 + code），其余路由没有。
**统一它要动 122 处断言，属契约变更，留给作者裁定。**

判据 `test_a_missing_project_answers_the_same_way_everywhere` 标成 `xfail(strict=True)`：
分歧存在时它不红，分歧消失时它会提醒「这条判据可以删了」。

## 浏览器门现状（2026-11-25）

修完上面两项后，全量浏览器门仍是 **365 passed / 2 failed**，但失败换成了
`plan-stream-recovery.spec.ts`（SSE 重连后计划卡没显示「已批准」）。

**已用对照实验排除本轮改动**：把 `errors.py` 的两处改动还原、单独跑该 spec ——
**仍然失败**。它用 `AGENT_PLANS_ENABLED=1` 起隔离后端、靠 SIGKILL 制造断线，
属环境/时序问题，与本轮无关。

> 注意：浏览器门的失败**不是固定那两条**。修好两条之后又浮出另一条 ——
> 说明这个门在当前环境里有若干条不稳定项，需要单独一轮专门收。

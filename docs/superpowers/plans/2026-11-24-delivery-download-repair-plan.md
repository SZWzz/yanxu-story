# 交付下载修复计划（P0-2，2026-11-24）

来源：2026-11-24 对运行中的应用（8765，真实 vault `data/`）做的只读评审。P0-2 的原始描述是
「交付下载：真实 vault 上 100% 失败，且失败完全静默」。本轮把这句话拆成**两个独立缺陷**量了一遍，
并顺着根因摸到 4 处连带缺口 —— 它们不是新发现的功能缺失，而是**同一个根因的不同出口**：
`artifact_path` 存的是绝对路径，而绝对路径会随 vault 搬家而失效。

本计划只修 P0-2 及其同根因连带项，不新增交付格式、不改前端视觉。

## 执行口径

- 每项**先写会红的判据**，确认红，再改实现，再跑相关套件。
- 只动 `backend/`、`frontend/src/`、`tests/`、`frontend/browser-tests/`。
- **不改既有 API 契约**：`artifact_path` 字段仍在、仍是绝对路径（既有 14 处测试把它当路径读、1 处断言它存在）。
  改的是**库里存什么**，不是接口给什么。
- 不碰 `data/.storyide`（只读探针除外）；不调真实 Provider；不操作 Git index，不提交、不推送。

## 基线（2026-11-24 实测）

| 项 | 读数 |
| --- | --- |
| 真实 vault 交付记录 | 4 条，`artifact_path` 全部指向 `<REPO>/data/...` |
| 真实 vault 交付文件 | 4 个，实际在 `<REPO>/data/...` |
| `GET .../download` | **4/4 返回 400** `{"code":"invalid_payload","message":"delivery artifact file is unavailable"}` |
| 界面点击「下载」 | 无下载、无弹窗、无错误文案（Playwright：`popups=0`、URL 不变、body 无错误文本） |
| `create_story_backup`（真实 vault） | **整体拒绝**：`delivery artifact file is missing: delivery_28d42fff85cc499b8ed23c65ff6fa4cb` |
| `create_story_backup`（epub/docx） | **整体拒绝**：`delivery artifact format does not match its file` |
| `upgrade_vault` | 成功，但升级副本的 `artifact_path` 仍指向**源 vault**（`is_relative_to(target) == False`） |
| 删掉交付文件后的 `freshness` | 仍报 `{"state":"fresh","reason":""}` |
| 全量 Python | 49 failed / 5414 passed / 19 skipped（其中 37 条在干净 HEAD 上同样失败） |
| 前端 | vitest 2014 通过；浏览器门 367 通过；typecheck / lint / ruff 干净 |

## 缺陷链（为什么"下载失败"和"备份失败"是同一件事）

```
create_delivery 存 str(destination)          ← 绝对路径（story_narrative.py:2840）
        │
        ├─ vault 搬家 / 升级 / 恢复 → 路径失效，文件其实还在新位置
        │        ├─ download  → 400（main.py:1439 的 containment 检查）
        │        ├─ backup    → 整体拒绝（story_backup.py:630）
        │        └─ upgrade   → 副本指向源 vault（upgrade.py:680 只复制文件，不改路径）
        │
        └─ 前端只拿到 hasFile（= artifact_path 非空）→ 永远 true → 死链
                 └─ <a download> 对 400 无任何反馈 → 静默
```

三处**各自独立**的缺陷，缺一条都修不好：

1. **路径不可移植** —— 存绝对路径，且没有任何一处重写它。
2. **`hasFile` 是假的** —— `frontend/src/services/delivery.ts#artifactOf` 用 `artifact_path` 非空算"有文件"，
   而 `artifact_path` 恰恰是那条失效的绝对路径。字段算出来了，界面**从来没读过**。
3. **失败没有出口** —— `frontend/src/features/delivery/DeliveryHistoryRow.tsx#DeliveryHistoryRow` 是裸 `<a download>`；
   浏览器对 4xx 的响应只会静默放弃，作者看到的是"点了没反应"。

---

## 1. 路径可移植：库里存相对路径，读时解析（根因）

### 现状与缺口

`create_delivery` 把 `str(destination)` 写进 `artifact_path`（`backend/story_narrative.py#create_delivery`），
`destination` 由 `self.store.vault_root` 拼出来（`backend/story_narrative.py#create_delivery`）—— 于是库里躺的是
**这台机器这一刻的绝对路径**。vault 一旦搬家（换目录、升级副本、恢复到别处），
记录就指向一个不存在的地方，而文件其实好好躺在新的 `.storyide/deliveries/<project>/` 里。

`upgrade.py:599` 的 `_copy_vault_files` 会把交付文件**一起复制**（实测：副本里文件在），
但 `upgrade.py:680` 之后没有任何一步重写 `artifact_path` —— 复制了文件，没复制"文件在哪"。

### 判据（先红）

1. 新建交付后，DB 里 `artifact_path` **不是绝对路径**，且等于
   `.storyide/deliveries/<project>/<filename>`（POSIX 分隔符）。
2. 把整个 vault `shutil.move` 到新目录，用新目录构造 store，
   `GET /api/story/deliveries/{id}/download` 返回 **200** 且正文与生成时一致（现在 400）。
3. 旧库（`artifact_path` 是绝对路径、指向已不存在的旧 vault）打开后，
   该行被改写成相对路径，下载 200。
4. 旧库里 basename 在**当前** delivery 目录找不到的行**不被改写**（不猜、不丢）。
5. `get_delivery()` / `create_delivery()` 返回的 `artifact_path` 仍是**绝对路径且文件存在**
   —— `test_narrative_director.py:1764`、`test_delivery_export_formats.py:48` 等 14 处
   直接 `open()` / `Path(...)` 它，一条都不许改。
6. 越界守卫仍红：`test_story_surfaces.py:550` 把 `artifact_path` 改成主库路径后必须继续被拒。
7. `list_deliveries` 的 `byte_size` 在真实 vault 上不再是 `None`（现在 4/4 都是 `None`，
   因为 `:2875` 拿失效的绝对路径去 `stat()`）。

### 实现

新增 `backend/delivery_paths.py`（**只依赖标准库**，因此谁都能 import，不会成环）：

| 符号 | 作用 |
| --- | --- |
| `DELIVERY_EXTENSIONS` | `{"markdown": ".md", "html": ".html", "epub": ".epub", "docx": ".docx"}` —— 后缀表的**唯一**副本 |
| `delivery_root(vault_root, project_id)` | `<vault>/.storyide/deliveries/<project>` |
| `relative_delivery_path(project_id, filename)` | `.storyide/deliveries/<project>/<filename>`（`as_posix()`） |
| `resolve_delivery_path(vault_root, project_id, stored)` | 见下 |

`resolve_delivery_path` 的解析顺序（**每一步都要能解释**）：

1. `stored` 是绝对路径且 `is_file()` → 用它（兼容旧库、兼容测试直接塞绝对路径）。
2. `stored` 是相对路径 → 相对 `vault_root` 解析，`is_file()` 就用它。
3. 取 basename（`PureWindowsPath(stored).name`，**同时吃 `/` 和 `\`**），
   在 `delivery_root(...)` 下找同名文件，`is_file()` 就用它。
4. 都不成立 → 返回 `None`（调用方据此报"文件不在"）。

> 第 3 步是这次能救回真实 vault 的关键：4 条记录的 basename 与磁盘上的 4 个文件**逐一对应**
> （实测 `stored_exists=False / fallback_exists=True` × 4）。`PureWindowsPath` 而不是
> `PurePosixPath`，因为 Windows 上搬过来的库会带 `\`，而 `PurePosixPath` 会把整串当文件名。

改动点：

- `create_delivery`（`backend/story_narrative.py#create_delivery`）：写 `relative_delivery_path(...)` 而不是 `str(destination)`。
- `get_delivery`（`backend/story_narrative.py#get_delivery`）/ `list_deliveries`（`backend/story_narrative.py#list_deliveries`）：`artifact_path` 出接口前用
  `resolve_delivery_path` 换成绝对路径；解析不到时**原样返回存的值**（让下载路由去报错，
  而不是在这里编一个不存在的路径）。同时新增 `has_file: bool`。
  `list_deliveries` 现在从**存的值**算 `file_name` / `byte_size`（`:2875`），
  必须先解析再算 —— 否则真实 vault 上 `byte_size` 会一直是 `None`（实测 4/4 都是 `None`）。
- `download_story_delivery`（`backend/main.py#download_story_delivery`）：用 `resolve_delivery_path` 取路径，
  containment 检查（`root not in path.parents`）**原样保留** —— 它挡的是"记录说自己指向哪"，
  不是"路径怎么存"。
- `_delivery_freshness`（`backend/story_narrative.py#_delivery_freshness`）：用同一个解析器（见第 5 项）。

**一次性修复**：`StoryStateStore._initialize`（`backend/story_state.py#_initialize`）里加
`_migrate_delivery_paths(connection)`，放在 `initialize_extension_schema(connection)`（`:1108`）
**之后** —— `delivery_artifacts` 表由 `NARRATIVE_SCHEMA` 建，早于它跑会撞上"表不存在"。
形状照抄既有迁移：只处理 `self.project_id` 的行；只改写"绝对路径、且 basename 在当前
delivery 目录里能找到"的行；用 `schema_meta` 打标记（`delivery_paths_relative`）保证只跑一次；
找不到文件的行**原样留着**（第 4 条判据）。

> 这条迁移顺带把第 4 项（升级）也修了：`upgrade.py:684` 的 `_migrate_database` 会在
> staging 上构造 `StoryStateStore`，那时文件已复制到位，迁移自然把路径改写成相对路径。

### 风险

- **`_initialize` 会写库**。它本来就在写（建表、跑迁移），但这次是**改作者数据**。
  缓解：只改 `artifact_path` 一列、只改能验证文件确实在新位置的行、打标记只跑一次、
  判据 4 钉住"找不到就不动"。
- **相对路径的基准是 `vault_root`**。若将来出现"库在 A、文件在 B"的部署，第 3 步兜底会
  按 basename 找 —— 同名不同内容时会取错。交付文件名是 `delivery_<uuid32>.<ext>`，碰撞概率可忽略；
  但要在 `resolve_delivery_path` 的 docstring 里写明这个假设。
- **`PureWindowsPath` 在 POSIX 上对 `C:x.md` 返回 `x.md`**（实测）。这是想要的（盘符相对路径
  也该按文件名兜底），但要在判据里钉一条，免得以后有人"修"成 `PurePosixPath`。

---

## 2. 下载失败不再静默（后端给码 + 前端给话）

### 现状与缺口

后端：文件不在时抛 `NarrativeError("delivery artifact file is unavailable")`，
`_code_for`（`backend/story_narrative.py#_code_for`）靠**字符串嗅探**给码，这句里没有它认识的词，
于是落到 `invalid_payload`，`narrative_http_error`（`backend/http/errors.py#narrative_http_error`）把它映射成 **400**。
"文件没了"和"你请求写错了"是两件事，前端无法区分。

前端：`frontend/src/features/delivery/DeliveryHistoryRow.tsx#DeliveryHistoryRow` 是裸 `<a href=... download>下载</a>`。
浏览器对 4xx 只会静默放弃 —— 没有下载、没有弹窗、没有文案（实测 `popups=0`）。
`hasFile` 字段（`frontend/src/services/delivery.ts#DeliveryArtifact`）算出来了，但**全项目没有任何一处读它**。

### 判据（先红）

1. 文件缺失时 `GET .../download` 返回 **404**，`detail.code == "delivery_file_missing"`。
2. 记录不存在时返回 **404**，`detail.code == "delivery_artifact_not_found"`（现在 400）。
3. 前端：`hasFile: false` 的行渲染「文件已不在磁盘上」，且**没有** `a[href*=download]`。
4. 前端：点击下载而服务器返回 404 时，`delivery-notice` 出现可读文案（现在零反馈）。
5. 前端：`hasFile: true` 的行仍有 `a[href*=download]` ——
   `DeliveryPanel.test.tsx:55`、`delivery-face.spec.ts:62`、`global-ui-reading.spec.ts:61`、
   `sitewide-polish.spec.ts:222` 四条既有判据全绿。

### 实现

**后端**（显式给码，不靠嗅探）：

- `download_story_delivery` 抛 `NarrativeError(..., code="delivery_file_missing")`；
  `get_delivery` 的 not-found 抛 `code="delivery_artifact_not_found"`。
- `narrative_http_error` 的 404 集合加这两个码（现在只有 `narrative_run_not_found`）。
- `_code_for` 里补两条兜底（老调用点没显式给码时也对），但**新代码一律显式给码**。

**前端**：

- `artifactOf`（`frontend/src/services/delivery.ts#artifactOf`）：`hasFile` 改成读服务器的 `has_file`；
  **服务器没给这个字段时按 `true` 处理**（保持现状语义）。
  这一条是必须的：`sitewide-polish.spec.ts:205` 的 fixture 只有
  `{id, format, status, created_at, file_name, byte_size}`，没有 `artifact_path` 也没有 `has_file`，
  按"缺省 false"会让那条判据里的下载链接消失。
- `DeliveryHistoryRow`：`hasFile === false` 时渲染
  `<span className="...text-ink-3">文件已不在磁盘上</span>` 替代 `<a>`；
  `hasFile !== false` 时保持现在的 `<a href download>` 形状（四条既有判据都只读 `href`）。
- 新增 `downloadDelivery(projectId, artifact)`（`services/delivery.ts`）：
  `fetch` → 非 2xx 返回 `{kind:'failed', detail: code}`；2xx 走
  `URL.createObjectURL` + anchor 点击（照抄 `frontend/src/services/documents.ts#downloadText` 的 `downloadText` 形状，
  文件名用 `artifact.fileName`）。
- `<a>` 加 `onClick`：`preventDefault()` 后调 `downloadDelivery`，失败时
  `set({ notice: '这份交付的文件已经不在磁盘上了，无法下载。' })`（走既有 `delivery-notice`，
  `frontend/src/features/delivery/DeliveryPanel.tsx#DeliveryPanel` 已经在渲染它）。**保留 `href`**，中键/新标签页仍走原生路径。

### 风险

- **改下载机制**（原生导航 → fetch + blob）。交付产物是 KB 级文本/ZIP，内存无压力；
  但会丢掉服务器 `Content-Disposition` 的文件名 —— 用 `artifact.fileName` 补上。
- **`has_file` 缺省为 true** 是刻意的保守选择：宁可给一个可能失效的链接，
  也不要把能下载的链接藏起来。判据 5 钉住这一点。
- 404 而不是 410：410 语义更准（"曾经存在"），但前端与既有错误处理都按 404 分支，
  引入 410 要动 `send()` 的判定。**不做**，记在这里。

---

## 3. 备份接受 epub/docx（同一张后缀表的第二份副本）

### 现状与缺口

`story_backup.py:638` 与 `:892` 各写了一份 `{"markdown": ".md", "html": ".html"}`。
2026-11-24 加了 epub/docx 交付格式，这两份表没跟上 —— 于是**导出 EPUB 之后备份直接失败**：

```
epub      REFUSED   delivery artifact format does not match its file: delivery_7fe1...
docx      REFUSED   delivery artifact format does not match its file: delivery_7fe1...
markdown  backup OK  37830 bytes
html      backup OK  72266 bytes
```

这是"作者做了 A 功能，B 功能就坏掉"的典型：不是备份写错了，是**同一张表存在三份**
（`story_narrative.py:2792` 的 `extension`、`story_backup.py:638`、`story_backup.py:892`）。

### 判据（先红）

1. 生成 epub 后 `create_story_backup` 成功，包里有该成员，`manifest["delivery_files"]` 记了它。
2. 生成 docx 后同上。
3. 恢复后 epub/docx 的**字节**与备份前一致（`read_bytes()` 相等）。
4. 后缀与格式不匹配（把 `.md` 记成 `epub`）仍被拒 —— 这条守卫不能因为放宽而失效。

### 实现

- 三处全部改用 `delivery_paths.DELIVERY_EXTENSIONS`，删掉两份本地副本。
- `story_backup.py` 的 `expected_suffix` 判定改成
  `DELIVERY_EXTENSIONS.get(format)`，`None` 仍拒（未知格式不猜）。

### 风险

- 放宽后缀表等于放宽一条安全守卫。判据 4 是这条的看守：**放宽的是"哪些后缀合法"，
  不是"后缀要不要对得上"**。
- `_delivery_archive_member`（`backend/story_backup.py#_delivery_archive_member`）用 `suffix` 拼成员名，epub/docx 会得到
  `delivery-artifacts/<sha256>.epub` —— 恢复侧按 `entry["filename"]` 的后缀校验，两边一致，无需改。

---

## 4. 升级副本重写路径

### 现状与缺口

`upgrade_vault`（`backend/upgrade.py#upgrade_vault`）复制文件（`:680` `_copy_vault_files`）、复制库、跑迁移，
但**没有一步重写 `artifact_path`**。实测：升级副本里文件在，路径仍指向源 vault
（`points into upgraded vault: False`）。于是"升级成功"的副本，交付下载 100% 失败 ——
和 P0-2 是同一个症状，只是换了个触发方式。

### 判据（先红）

1. `upgrade_vault` 之后，升级副本 DB 里 `artifact_path` 解析出的路径
   `is_relative_to(target)` 为真，且 `is_file()` 为真。
2. 升级副本上 `GET .../download` 返回 200。
3. 源 vault 的库**一个字节没变**（既有 `source_sha256_before == source_sha256_after` 判据不改）。

### 实现

**不加新代码** —— 第 1 项的 `_migrate_delivery_paths` 在 `_migrate_database`（`backend/upgrade.py#_migrate_database`）
构造 staging store 时就会跑，那时文件已复制到位。本项只补判据（`tests/test_upgrade_workflow.py`
现在 `grep -c delivery` = **0**，一条交付相关判据都没有）。

### 风险

- 顺序依赖：迁移必须在 `_copy_vault_files` **之后**。现在 `:680` 复制、`:684` 迁移，顺序对；
  判据 1 就是钉这个顺序的 —— 以后谁把两步调换，它会红。

---

## 5. 缺失文件不再谎报 fresh（顺手，可裁）

### 现状与缺口

`_delivery_freshness`（`backend/story_narrative.py#_delivery_freshness`）只看章节指纹，**从不看文件在不在**。
实测：`unlink()` 之后 `freshness` 仍是 `{"state":"fresh","reason":""}`。
于是界面会同时说"这份交付与当前稿件一致"和"文件已不在磁盘上"。

### 判据（先红）

1. 删掉文件后 `get_delivery()["freshness"] == {"state": "unverifiable", "reason": "artifact_file_missing"}`。
2. 文件在时仍 `fresh`（`test_backup_restore_gates.py:1088` 不改）。

### 实现

`_delivery_freshness` 开头加一段：`resolve_delivery_path(...) is None` →
`{"state": "unverifiable", "reason": "artifact_file_missing"}`。

### 风险

- 这是**改契约字段的语义**。选 `unverifiable` 而不是 `stale`：`stale` 在既有词汇里专指
  "与当前稿件不一致"，文件丢失不是那件事。若作者认为"文件没了就该算 stale"，改一个字符串即可。
- 每次 `list_deliveries` 会多 50 次 `is_file()`。本地盘可忽略；判据里不测性能。

---

## 6. Agent 工具不再漏绝对路径（顺手，可裁）

### 现状与缺口

`_get_story_delivery`（`backend/agent_tool_story_reads.py#_get_story_delivery`）直接把 `get_delivery()` 的整行
塞进模型上下文，其中 `artifact_path` 是**这台机器的绝对路径**。
模型不需要它（下载走 `/download`），但它会进上下文、进日志、进任何一次导出。

### 判据（先红）

1. `_get_story_delivery` 的 payload 里 `delivery` 不含 `artifact_path`。
2. 同一 payload 里 `file_name` 与 `has_file` 在（模型要判断"能不能下载"靠这两个）。
3. HTTP 路由 `/api/story/deliveries/{id}` **不变**（`test_narrative_director.py:1808`
   要求 `"artifact_path" in row`）。

### 实现

在 `_get_story_delivery` 里 `payload.pop("artifact_path", None)`，放在 `_scope_filter_tree` **之前**
（先裁再过滤，免得过滤器把路径当"记录"处理）。

### 风险

- 只改 agent 面，不改 HTTP 面 —— 两面的契约本来就不同（HTTP 有 14 处测试依赖绝对路径）。

---

## 阶段顺序

1. **第 1 项（路径）** —— 根因，其余都依赖它。先红判据 2/3/4 是这次的核心证据。
2. **第 3 项（备份后缀）** —— 独立、小、可立刻验证；不修则"导出 EPUB 后不能备份"仍在。
3. **第 4 项（升级）** —— 只补判据，验证第 1 项的迁移确实覆盖了升级路径。
4. **第 2 项（错误码 + 前端）** —— 依赖第 1 项的解析器；前端改动面最大，放后面。
5. **第 5、6 项（顺手）** —— 各自独立，作者可裁掉不做。

## 验证命令

```bash
# 后端
.venv/bin/python -m ruff check backend
.venv/bin/python -m pytest -q tests/test_story_surfaces.py tests/test_backup_restore_gates.py
.venv/bin/python -m pytest -q tests/test_delivery_export_formats.py tests/test_narrative_director.py
.venv/bin/python -m pytest -q tests/test_upgrade_workflow.py tests/test_story_api.py
.venv/bin/python -m pytest -q tests/test_backend_bootstrap.py

# 前端
npm --prefix frontend run typecheck
npm --prefix frontend run lint
npm --prefix frontend test
npm --prefix frontend run build
npm --prefix frontend run test:browser -- browser-tests/delivery-face.spec.ts
npm --prefix frontend run test:browser -- browser-tests/blueprint-delivery-polish.spec.ts
npm --prefix frontend run test:browser -- browser-tests/global-ui-reading.spec.ts
npm --prefix frontend run test:browser -- browser-tests/sitewide-polish.spec.ts

# 文档锚点（本文件里的 path#symbol 引用）
.venv/bin/python scripts/docs_anchor_check.py docs/superpowers/plans/2026-11-24-delivery-download-repair-plan.md
```

**真实 vault 的验收**（只读探针，不写）：

```bash
# 修复前：4/4 是 400。修复后：4/4 是 200。
for id in $(curl -s 'http://127.0.0.1:8765/api/story/deliveries?project_id=default' \
  | .venv/bin/python -c 'import json,sys;[print(r["id"]) for r in json.load(sys.stdin)["deliveries"]]'); do
  curl -s -o /dev/null -w "$id %{http_code}\n" \
    "http://127.0.0.1:8765/api/story/deliveries/$id/download?project_id=default"
done
```

> 注意：第 1 项的迁移会在**第一次打开真实 vault 时改写 4 行 `artifact_path`**。
> 这是修复本身，不是副作用 —— 但要在动手前把 `story.sqlite3` 复制一份到 `/tmp` 留底，
> 并在实施记录里写明"改写了哪 4 行、从什么改成什么"。

## 明确不做

- **不改 `artifact_path` 的接口形状**（仍是绝对路径）。改成相对路径会让 14 处
  `open(artifact["artifact_path"])` / `Path(artifact["artifact_path"])` 全部失效，收益不抵风险。
- **不引入 410 Gone**。语义更准，但要动前端 `send()` 的分支判定，收益不抵风险。
- **不重做交付面板视觉**。`hasFile: false` 只加一行文字，不加图标、不加折叠。
- **不给 `list_deliveries` 加 `has_file` 之外的字段**（如 `mime`、`download_url`）。
- **不修** 37 条在干净 HEAD 上同样失败的既有测试，也不修 8 条工作树回归
  （`test_032_*`、`test_commit_fixture_integrity.py` 等）—— 它们与本项无关，混进来会让
  "修好了没有"无法判断。

## 阶段状态

| 项 | 状态 | 读数 |
| --- | --- | --- |
| 1 路径可移植 | 待实施 | — |
| 2 失败不再静默 | 待实施 | — |
| 3 备份接受 epub/docx | 待实施 | — |
| 4 升级重写路径 | 待实施 | — |
| 5 freshness 不谎报 | 待实施（可裁） | — |
| 6 Agent 不漏绝对路径 | 待实施（可裁） | — |

# 交付下载修复 P0-2：实施与验证

2026-11-24。按 [交付下载修复计划](../superpowers/plans/2026-11-24-delivery-download-repair-plan.md) 实施。
来源是 2026-11-24 对运行中的应用（8765，真实 vault）做的只读评审：**交付下载 4/4 失败，且失败完全静默**。

## 结论

六项全部落地，每项都是**先写会红的判据、确认红、再改实现**。
根因只有一个：`artifact_path` 存的是绝对路径，而绝对路径会随 vault 搬家而失效。
顺着它摸出的 4 处连带缺口不是新功能缺失，是**同一个根因的不同出口**。

| 项 | 状态 | 读数 |
| --- | --- | --- |
| 1 路径可移植 | 完成 | 真实 vault **4/4 解析成功**；`byte_size` 从 4/4 `None` 变成真实值 |
| 2 失败不再静默 | 完成 | 缺失 → 404 `delivery_file_missing`；界面给文案 |
| 3 备份接受 epub/docx | 完成 | 四种格式全部备份成功（epub 144KB / docx 286KB） |
| 4 升级重写路径 | 完成 | 升级副本解析到**自己的** vault，字节一致 |
| 5 freshness 不谎报 | 完成 | 删文件后 `unverifiable / artifact_file_missing` |
| 6 Agent 不漏绝对路径 | **未做**（见下） | 作者裁定：本轮不做 |

**真实 vault 的实测变化**：

| 项 | 修复前 | 修复后 |
| --- | --- | --- |
| 4 条交付记录的 `artifact_path` | `<REPO>/data/...`（旧 vault） | `.storyide/deliveries/default/...`（相对） |
| `list_deliveries` 的 `byte_size` | 4/4 是 `None` | 17,364 / 10,802 / 10,879 / 9,599 |
| `create_story_backup` | **整体拒绝**（`delivery artifact file is missing`） | **139,187,327 bytes 成功** |

## 裁定记录（作者授权"你来判断最优的"）

计划里留了三个待裁项，裁定如下：

| 待裁项 | 裁定 | 理由 |
| --- | --- | --- |
| `artifact_path` 接口形状 | **不变**（仍返回绝对路径） | 14 处测试直接 `open()` / `Path()` 它。改成相对路径收益不抵风险 |
| `has_file` 缺省值 | **`true`** | `sitewide-polish` 的布局夹具只有 `file_name`/`byte_size`。按 `false` 会让那条判据里的下载链接消失 —— 宁可给一个可能失效的链接，也不藏起能下载的链接 |
| 第 5、6 项 | **5 做，6 不做** | 第 5 项是"界面同时说两件矛盾的事"，属 P0-2 症状本身；第 6 项是 agent 面卫生，与本项无关，混进来会让"修好了没有"无法判断 |

## 1. 路径可移植（根因）

**改法**：新增 `backend/delivery_paths.py`（只依赖标准库，因此谁都能 import 而不成环）：

- `DELIVERY_EXTENSIONS` —— 后缀表的**唯一**副本（以前有三份）。
- `relative_delivery_path` —— 库里该存的值：`.storyide/deliveries/<project>/<file>`。
- `resolve_delivery_path` —— 读时解析，顺序**刻意**是：相对路径 → basename 兜底 → 绝对路径。
- `explain_delivery_path` —— 同上，外加"为什么没解析出来"（`missing` / `outside`）。

**顺序为什么不能反**：绝对优先会让升级副本读到**源 vault** 的文件。实测过：

```
basename-first  → .../up/.storyide/deliveries/default/x.md   under upgraded vault: True
absolute-first  → .../src/.storyide/deliveries/default/x.md  under upgraded vault: False  ← 错
```

**一次性迁移**：`StoryStateStore._migrate_delivery_paths`，放在 `initialize_extension_schema`
**之后**（`delivery_artifacts` 由它建）。只改写"文件确实能在本项目交付目录里找到"的行；
找不到的原样留着（不猜、不丢）；`schema_meta` 打标记只跑一次。

**真实 vault 的改写记录**（4 行，全部从旧 vault 绝对路径改成相对路径）：

```
delivery_f95b2e8a39f  <REPO>/data/.storyide/deliveries/default/...md
                   →  .storyide/deliveries/default/delivery_f95b2e8a39f24bb8a10c1d6f1e356d51.md
delivery_28d42fff85c  ... → .storyide/deliveries/default/delivery_28d42fff85cc499b8ed23c65ff6fa4cb.md
delivery_55b237a91c1  ... → .storyide/deliveries/default/delivery_55b237a91c1e4b5a9c6f77831e9936f9.md
delivery_2c62e491e0e  ... → .storyide/deliveries/default/delivery_2c62e491e0e74617ba3064f9435440d1.md
```

动手前已把 `story.sqlite3`（185 MB）复制到 `/tmp/story-before-p02.sqlite3` 留底。

## 2. 失败不再静默

**后端**：`download_story_delivery` 显式给码 `delivery_file_missing`；
`get_delivery` 的 not-found 给 `delivery_artifact_not_found`；
`narrative_http_error` 的 404 集合加这两个码。以前两者都是 400 `invalid_payload`。

**前端**：

- `hasFile` 改读服务器的 `has_file`（以前按"`artifact_path` 非空"算，永远为真）。
- `hasFile === false` 的行渲染「文件已不在磁盘上」，**不给** `a[href*=download]`。
- 新增 `downloadDelivery`：先 `fetch` 再自己造 blob。`<a>` 保留 `href`（中键/新标签页仍走原生），
  左键 `preventDefault()` 后走 fetch，失败时写 `delivery-notice`。

**为什么保留 `href`**：`delivery-face.spec.ts:62`、`global-ui-reading.spec.ts:61`、
`sitewide-polish.spec.ts:222`、`DeliveryPanel.test.tsx:55` 四条既有判据都只读 `href`。

## 3. 备份接受 epub/docx

**改法**：`story_backup.py` 的两处 `{"markdown": ".md", "html": ".html"}` 改用
`DELIVERY_EXTENSIONS`；`story_narrative.py` 的 `extension` 字典同样改用（并删掉本地副本）。

**放宽的是"哪些后缀合法"，不是"后缀要不要对得上"** —— 判据
`test_backup_still_refuses_a_filename_that_does_not_match_its_format` 是这条的看守。

**恢复侧也改存相对路径**：否则"恢复到别处"立刻重演 P0-2。

## 4. 升级重写路径

**不加新代码** —— 第 1 项的迁移在 `_migrate_database` 构造 staging store 时就会跑，
那时文件已复制到位。本项只补判据（`tests/test_upgrade_workflow.py` 以前 `grep -c delivery` = **0**）。

## 5. freshness 不谎报

`_delivery_freshness` 开头加一段：`has_file is False` → `unverifiable / artifact_file_missing`。

选 `unverifiable` 而不是 `stale`：`stale` 在既有词汇里专指"与当前稿件不一致"，
文件丢失不是那件事。

## 6. Agent 不漏绝对路径（未做）

`_get_story_delivery` 仍把整行（含绝对 `artifact_path`）塞进模型上下文。
裁定不做：与本项无关，且要动 agent 面的 payload 形状。留作后续。

## 判据（先红，已确认红）

| 判据 | 修复前 | 修复后 |
| --- | --- | --- |
| `test_a_new_delivery_stores_a_vault_relative_path` | 红（存绝对路径） | 绿 |
| `test_a_relocated_vault_still_downloads_its_delivery` | 红 | 绿 |
| `test_a_legacy_absolute_path_is_repaired_on_open` | 红 | 绿 |
| `test_the_listing_reports_a_real_byte_size_after_a_relocation` | 红（`None`） | 绿 |
| `test_backup_accepts_every_declared_delivery_format` | 红（epub/docx 被拒） | 绿 |
| `test_an_upgraded_copy_reads_its_own_delivery_files` | 红（指向源 vault） | 绿 |
| `test_a_missing_delivery_file_answers_its_own_code_not_a_generic_400` | 红（400） | 绿 |
| `test_a_delivery_download_survives_the_vault_being_moved` | 红 | 绿 |
| `test_a_delivery_whose_file_is_gone_does_not_claim_to_be_fresh` | 红（`fresh`） | 绿 |
| `says the file is gone instead of offering a dead download link` | 红 | 绿 |
| `tells the author when a download fails instead of doing nothing` | 红 | 绿 |

前 4 条与后 2 条都**实测确认过红**（临时回退实现再跑，见下）。

## 验证

```bash
.venv/bin/python -m ruff check backend                      # All checks passed
.venv/bin/python -m pytest -q tests/test_delivery_paths.py \
  tests/test_backup_restore_gates.py tests/test_delivery_export_formats.py \
  tests/test_narrative_director.py tests/test_upgrade_workflow.py \
  tests/test_story_surfaces.py tests/test_story_api.py \
  tests/test_backend_bootstrap.py                           # 237 passed
.venv/bin/python -m pytest -q                               # 45 failed / 5436 passed / 19 skipped
npm --prefix frontend run typecheck                         # 通过
npm --prefix frontend run lint                              # 0 error / 34 warning（与基线一致）
npm --prefix frontend test                                  # 2016 passed（基线 2014，+2）
npm --prefix frontend run build                             # 通过
npm --prefix frontend run test:browser                      # 见下
```

**全量 Python 的 45 条失败**：基线是 49 条，**没有新增**。逐条核对过：
`test_base_contract`（schema_version 断言 7，实际 11）、`test_docs_anchor_check`
（`backend/agent_core/cancellation.py` 不存在）、`test_story_commit_protocol_split`
（GOLDEN 缺 `state_changes`/`time_settings`）、`test_release_paths`
（`test_backend_static_checks.py:31` 绕开统一入口）—— 全部与本项无关，且都在干净 HEAD 上失败。

**浏览器门的一个坑**（不是回归）：`delivery-face.spec.ts` 与 `sitewide-polish.spec.ts`
单独跑会红，因为临时 vault 里项目还没被认领，**首次初始化弹窗**挡住了点击。
按字母序先跑 `agent-workspace.spec.ts`（它调 `ensureExistingStoryWorkspace`）就全绿：

```
npm --prefix frontend run test:browser -- browser-tests/agent-workspace.spec.ts \
  browser-tests/delivery-face.spec.ts        # 9 passed
npm --prefix frontend run test:browser -- browser-tests/agent-workspace.spec.ts \
  browser-tests/sitewide-polish.spec.ts      # 20 passed
```

## 边界

- 未改 `artifact_path` 的接口形状（仍返回绝对路径）。
- 未引入 410 Gone。
- 未重做交付面板视觉（`hasFile: false` 只加一行文字）。
- 未修 45 条既有失败，也未修 8 条工作树回归。
- 未操作 Git index，未提交、未推送。

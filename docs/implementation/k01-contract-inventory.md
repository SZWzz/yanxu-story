# K01：故事知识层契约盘点与数据字典

更新：2026-09-26。所属阶段：[K 计划](../superpowers/plans/2026-09-22-story-knowledge-context-qwen-plan.md) §6 K01。
状态（原 2026-09-26）：**K01 交付完成，退出条件当时仍差 §8 末 3 条**（见下方历史结论）。
历史状态（DEV-20260928-015）：**K01 已通过退出复核，按顺序进入 K02**。三项曾列空白现已分别由 DEV-20260926-016、DEV-20260927-012 与 DEV-20260928-014 闭合。
当前状态（DEV-20260928-022）：**K01–K07 退出复核通过；K08 开工前等待 OPEN-018 顺序展示口径**。K02 已落实版本/来源拆分、稳定 ID 与有类型 record_ref、目录导航及旧库增量迁移；K03 的事件/线索模型候选与范围判据、K04 的 POV 图谱 DTO、K05 的五项上下文选择与打包、K06 的 Agent 全工具/历史范围复核见开发档案。
本文登记读码实证 + §10 的实测基线；K01 本身不含后端运行时代码改动。

> 〔2026-09-28 K01 退出复核，DEV-20260928-015〕盘点补齐知识记录 HTTP DTO 现状；其余退出项核对结果与证据见开发档案。本页后文 2026-09-26 的“仍待裁”原句保留为历史记录，不再代表当前状态。
> 〔2026-09-28 当前状态同步，来源 `docs/DEVELOPMENT.md#DEV-20260928-013`；保留后文历史盘点原文〕
> 上述“三条未闭合”是 2026-09-26 当时的状态。此后 §8-1 恢复边界与 §8-3 用途标注均已有答案和判据
>（`DEV-20260927-012`）；§10 基线与性能门槛已按新工作树复测（`DEV-20260928-008`）。
> 截至本注记，K01 唯一剩余关键契约空白是 §8-2 / OPEN-001(b)：`revision_id` 是否与来源戳拆分，
> 以及服务端版本策略是否纳入对外 PATCH 契约。该项当时仍待作者决定，因此 K01 尚未验收。
> 〔2026-09-28 后续授权裁定，DEV-20260928-014〕决定拆分记录版本与来源戳，并将 PATCH 纳入强制服务端版本 CAS 契约。决策空白已闭合，实施验证待完成；K01 须复核全部退出条件后验收。完整迁移、错误响应和恢复契约见开发档案该记录。
> 〔2026-09-28 K02 实施后补记，DEV-20260928-016〕上述盘点 DTO 和字段说明记录的是 K02 实施前形状；当前单项返回增加 `revision_id` / `source_stamp`，PATCH/DELETE 按服务端版本 CAS，旧 facts/relationships/threads 的原版本值迁到 `source_stamp`。版本迁移、稳定身份回落、备份/历史/项目删除与工具/API 证据以开发档案为准。

> 〔2026-09-27 口径提示，来源 `docs/DEVELOPMENT.md#DEV-20260927-027`；本档原文一字不改〕
> 本档那些 `path:行号` 引用是 **2026-09-26 那次工作树**上逐行读过留下的证据位，不是今天的地址。
> 今天重跑一次门就能看见它们腐烂了多少：`PYTHONDONTWRITEBYTECODE=1 .venv/Scripts/python.exe -X utf8
> scripts/docs_anchor_check.py docs/implementation/k01-contract-inventory.md` ⇒ 162 格里
> **OK 25 / 无从判断 111 / 行号已漂移 26**（漂移都在 `backend/story_state.py`、`context_builder.py`、
> `agent_tools.py`、`story_backup.py` 这些当天之后又长了几千行的文件上）。
> 两件事要分开读：① 本档**不在** `scripts/docs_anchor_check.py` 的 `DEFAULT_DOCS` 语料里
> ⇒ 主那道门不会为这些引用报红，这是**登记过的免检面**（OPEN-026），不是漏检；
> ② 把行号全换成 `path#符号` 固然能让门看住，但那些"第 NNNN 行"是当时**核对过的具体位置**
> （例如"假 CAS：UPDATE 只 WHERE id AND project_id"那类判定就落在指定行上），换掉就等于丢掉溯源。
> ⇒ 读这一份的结论时按 2026-09-26 的树理解；要今天的实现位置，去主档案 `docs/DEVELOPMENT.md`
> 找对应 DEV 记录里的 `path#符号` 引用，或按上面那条命令现跑一次。

## 0. 口径

- 每条结论标 **实证**（读到具体代码 + 行号）或 **推断**（代码里看不到，只能合理猜测）。
- 行号基准是当前工作树（HEAD `3738a55` + 未提交文档改动）。引用由
  `scripts/docs_anchor_check.py` 逐条核；本文用「文件名 + 冒号 + 行号」形式，
  **不用**「文件名 + 符号 + 冒号 + 数字」那种写法 —— 尺子里符号后面那个数字的含义是"第几处定义"，
  不是行号（本轮第一版就踩了这一条）。同一句里只在**第一个**引用处写全文件名，
  且让它挨着的标识符与该行确实对得上，后面的格子用裸 `:NNN` 续写。
- 子代理报告**不作为结论入库**：本文每条都经主代理用 `sed`/`grep` 在原行复核，复核清单见 §9。
- 前置：F01–F07 收口证据见 [F 专项进度](v0.6.0-frontend-workspace-progress.md)；
  测试隔离已按作者裁定 3 证明（[F 专项进度](v0.6.0-frontend-workspace-progress.md)"裁定 3 已落地"一节），
  §10 的夹具与基线就采在那套已证明隔离的环境里。

## 1. C01–C10 复核结果

| ID | 2026-09-22 的说法 | 现在（F 后代码）复核 | 结论 | 证据 |
| --- | --- | --- | --- | --- |
| C01 | 候选普遍加入，缺任务相关性/时点/认知约束 | 排序键只有 `(priority, source_id)` 两元，无任何过滤维度 | **实证·成立** | `build_context` 在 `backend/context_builder.py:495`，排序那一行是 :629 |
| C02 | 固定类别优先级压过检索相关度；之前章节按 ID 排 | `retrieval_score` 只写进 manifest，**不参与排序**；同优先级按 `source_id` 字典序 | **实证·成立** | 分数写入在 `backend/context_builder.py:403`，排序键在 :629 |
| C03 | 超额块按前缀截断 | 三处都是前缀切：`block[:available]`（:645-650）、`truncate_context_tokens`（:69）、出口 `[:max_chars]`（:669-671） | **实证·成立** | 同上 |
| C04 | 时间/置信/证据/visibility 未成为选择约束；缺可审字段 | **两半要拆开**：可审字段其实**已有**（selected / omitted_reason / included_chars / included_tokens / reason，另有 manifest 与 budget）；"缺"是对外被裁掉。选择约束那半成立 | **实证·部分修正** | 字段由 `_source`（`backend/context_builder.py:93`）造，键名落在其后的 119 至 122 行；`budget` 出口在 `backend/context_builder.py:741`。裁掉的两处见 N3 |
| C05 | memory 双路径注入 + 目标章缺省脱节；预览不等于实际发送 | 两条 memory 通道各自独立、跨通道无去重；`_context_bundle` 的 chapter_id 纯取工具参数，不回退会话绑定章 | **实证·成立并扩大**（N1/N3） | `backend/agent_tools.py:2187`（chapter_id）、:581-586 与 `backend/agent_service.py:1696-1736` 两通道 |
| C06 | entities 无层级；关系词表偏社交；kind 混装 fact/thread | `ENTITY_KINDS` 一份白名单里同时有 `character/place/event/thread/fact/object/item`；SQL 层 `CHECK` 出现 **0 次**，词汇表全在 Python | **实证·成立** | `backend/story_state.py:25-39`（:37-38 即 thread/fact）、状态集 :40-52 |
| C07 | 关系唯一键过窄；ISO 时间不能表达虚构时序 | 唯一键 `UNIQUE(project_id, source_entity_id, target_entity_id, relation_type)`；`valid_from`/`valid_to` 是裸 TEXT，只做 `fromisoformat` + `from<=to` | **实证·成立** | `backend/story_state.py:351`、:339-340、校验 :2199-2205 |
| C08 | threads 只有摘要+状态+ID 列表 | 三个 JSON 列，无 FK 无关联表；无阶段/因果/伏笔节点 | **实证·成立** | `backend/story_state.py:316-328`（`entity_ids_json`/`chapter_ids_json` :322-323） |
| C09 | 图输出有限、前端是分类列表 | `story_graph` 无节点/边上限（`list_entities(status=None)` 不传 limit），不读 `visibility`/`valid_from`/`pov_entity_id` | **实证·成立** | 函数体 `backend/story_state.py:1820-1881` |
| C10 | 存储有更新能力而 HTTP 未列出 | 存储层有 `update_thread`，定义在 `backend/story_state.py:1722`，另有 `delete_thread` 定义在 `backend/story_state.py:1797` 与 `delete_fact` 定义在 `backend/story_state.py:1618`；HTTP threads 只有 GET/POST/GET{id}，facts 缺 DELETE，relationships 缺 GET{id} | **实证·成立** | 路由定义：`backend/main.py:2880`（threads 列表）、`backend/main.py:2891`（POST）、`backend/main.py:2914`（单项）；PATCH 只到 `backend/main.py:2862`（facts）与 `backend/main.py:2759`（relationships） |

## 2. 本轮新发现（不在 C01–C10 内，按"挡住谁"排序）

**N1（原文"漏传参数"已被作者证伪并撤回，此处改成本轮实测的语义）**：
参数**确实转发了** —— `tag_filters=tag_filters`、`source_ids=source_ids`、`max_chars=max_chars`
就在 `backend/agent_tools.py:2200-2202`。原结论是我用**跳行的 `sed` 区间**读那个函数
（取了 2186-2199 与 2203-2213），把区间之间的空隙当成"没有代码"造出来的。教训记在 §12。
按 §6 K01 的要求重新核"固定/排除来源"的实际语义，三条是真的：

- **`source_ids` 只加不减，且钉不住时不报缺口**：命中已有候选则把 priority 钉成 -1
  （`backend/context_builder.py:607-609`）；带 `entity:`/`note:` 前缀的会**新建**来源（:610-627）；
  **其它前缀（`chapter:`/`fact:`/`thread:`/`relationship:`）若没进候选，就被静默忽略**，
  `budget.omitted_count`（`backend/context_builder.py:741-749`）里也看不见它 —— 作者以为钉住了，其实没有。
- **`tag_filters` 名字是"过滤"，行为是"扩充"**：命中标签的笔记以 priority 60 **追加**进来
  （`backend/context_builder.py:353-371`），还要求该笔记已在候选集里（:358 的 `continue`）；
  它**从不删除任何候选**。⇒ 传 `tag_filters` 不能把上下文收窄到某标签。
- **"排除来源"这一档 API 全仓不存在**：`build_context` 签名（`backend/context_builder.py:495-507`）
  与 `PreviewStoryContextArgs`（`backend/agent_tools.py:1676-1683`）都只有 include 面。
- 路径安全这侧**没问题**：`note:` 钉入走的 `get_note_content` 带 `validate_path_security`
  （`backend/utils.py:561`），越不出项目 notes 根。

⇒ 计划 §5.1 的"固定/排除来源"落到实现上，**排除是要新建的能力，固定要补的是钉不住时显式报缺口**；
这两条进 K05 的验收面，不是缺陷修补。

同一族里仍成立的一条：`get_current_context` 把 `scope` **硬编码成 `"author"`**
（`backend/agent_tools.py:2435`），绕开 `build_context` 的 `scope="pov"` 默认值
（`backend/context_builder.py:506`）。**实证**。

**N2 三条 UPDATE 只有读后预检，同族 DELETE 与 `update_fact` 却是真 CAS。**
按作者"逐一核实、不能类推"的要求，七个写入口全部**连续读全函数体**（不抽样）。
表里每行只钉一个锚点 = 函数定义行（尺子按定义核），函数内的守卫/行数检查写成"第 N 行"，
那些数字由 §9 的连续读全记录兜底：

| 入口 | 定义 | 读后预检 | SQL 里的版本守卫 | 检查影响行数 | 结论 |
| --- | --- | --- | --- | --- | --- |
| `update_thread` | `backend/story_state.py:1722` | 有（第 1746-1750 行） | **无**：UPDATE 只 `WHERE id AND project_id`（第 1780 行） | **无** | **假 CAS：并发后写静默覆盖** |
| `update_relationship` | `backend/story_state.py:2336` | 有（第 2365-2368 行） | **无**（第 2408 行同形） | **无** | **假 CAS** |
| `update_entity` | `backend/story_state.py:2073` | 有，但比的是 `updated_at`（第 2087 行） | **无**（第 2118 行） | **无** | **假 CAS，且比对基准是时间戳** |
| `update_fact` | `backend/story_state.py:1520` | —— | **有**：`AND (? IS NULL OR revision_id = ?)`（第 1603 行） | **有**：`rowcount != 1` 报错（第 1614 行） | 真 CAS |
| `delete_thread` | `backend/story_state.py:1797` | 仅存在性 | **有**（第 1812 行） | **有**（第 1816 行） | 真 CAS |
| `delete_fact` | `backend/story_state.py:1618` | 仅存在性 | **有**（第 1633 行） | **有**（第 1637 行） | 真 CAS |
| `delete_relationship` | `backend/story_state.py:2434` | 仅存在性 | **有**（第 2449 行） | **有**（第 2453 行） | 真 CAS |

⇒ 正确写法在同文件**已经有四处**在跑（`update_fact` + 三条 DELETE），只有三条 UPDATE 漏了；
不是"没做过"，是**做了一半**。entities 还多一层问题：它没有 `revision_id` 列，预检拿 `updated_at` 比。
K02/K03 要在这些记录上写多阶段与派生标记，**必须先按作者第 2 条把版本改成服务端生成、UPDATE 带守卫并查行数**。

**N3 "预览=实发"当前不成立，指纹不绑最终内容。** 上下文指纹覆盖
`(source_id, content_fingerprint, selected, included_chars, included_tokens, omitted_reason)` + 检索 trace
（`backend/context_builder.py:698-723`），**不含 `model_input` 文本本身**；
`backend/agent_tools.py:2437-2441` 还在指纹之后前置 selection 块并二次截断
⇒ 指纹算完之后实发内容仍可变。memory 块完全不在任何指纹内。**实证**。

**N4 备份清点缺表，且防漂移守卫只管 `agent_v2`。** 行数清点是硬编码双清单
（`backend/story_backup.py:92` 的 7 张主清单 + :93-125 的 optional 28 张，都在 `_counts` 里），
`story_commits`、`story_rag_settings`、`story_rag_chunks`、`*_idempotency`、四种 RAG 设置表**都不在里面**
（对 `backend/story_backup.py` grep 这些表名 0 命中）；跨项目裁剪那侧倒是动态枚举
（`backend/story_backup.py:36` 起，枚举在 :54-59）。唯一的清单漂移守卫只筛 `agent_v2` 前缀
（`tests/test_agent_p08_checkpoint.py:220`）。**实证**：K02 新表若只进迁移不进那份清单，恢复对账看不见它。

**N5 POV/披露限制在读取面上是整体缺失，不是漏一两个。** 除 `preview_story_context`/`get_current_context`
经 `build_context` 有 `scope` 概念外，`read_file`、`search_files`、`read_chapter`、`search_story`、
`get_story_rules`、`get_story_graph`、全部 `list/get_story_*`、`run_bash` 都不做 visibility/secret/pov 判定。
这条是**按读取层 grep 证的**（不是抽读反推）：`visibility` 在 `backend/agent_tools.py` 只出现在
写侧 —— 参数定义 :1780、创建时硬写 `"public"` :3320、写校验 :3356-3357；
`pov_entity_id` 同样只在写侧（:1858、:3511、:3535 存在性校验）。
而三个读取层文件里 `visibility` **0 命中**：`backend/context_builder.py`、`backend/story_rag.py`
（`pov_entity_id` 在 `story_rag.py` 也是 0 命中）。
`RELATION_STATUSES` 里的 `rumored`/`secret`/`disputed`/`unknown` 定义在 `backend/story_state.py:46`。
`search_story`（`backend/story_state.py:1883`）的返回里带 `note_path`
⇒ 先探到别的章节文件在哪，再用无过滤的 `read_file`（`backend/agent_tools.py:2528`）取全文。**实证**。

**N6 旧历史与工具结果原样回流，且没有请求前过滤器可拦。** 历史重建唯一的剥离动作是
"删掉 role 为 system 的条目"（`backend/agent_service.py:1483`），
user/assistant/**toolResult 正文**整体带回新回合；生产 `_config`
（`backend/agent_runtime/runner.py:285-294`）**不设** `transform_context`/`convert_to_llm`
⇒ 引擎走默认实现，宿主没有"发送前最后过一道筛"的位置。K06 判据里"旧历史重新进入"这一条今天完全无闸。**实证**。

**N7 没有共用的输入总闸。** 预算各管各的：历史（`backend/agent_service.py:1670-1682`）、
memory（:1706-1716）、上下文包（`backend/context_builder.py:513-522`、:645-671）、
单个工具结果（`backend/agent_tools.py:1289-1291` 按 `max_result_chars`）。
`backend/agent_runtime/provider.py:698-708` 只把窗口估成 `len//3` 去定**输出** `max_tokens`，
**不校验输入总量、不拒发**。计划 §5.2 第 8 条要求"共用模型总预算"，现在是不设限。**实证**。

**N8 实际发送内容没有 payload 快照。** 全仓无 `request_payload` 类列，provider 组装后即弃。
留下的是等价物而非证明：完整 transcript（`backend/agent_store.py:311`）、checkpoint 全文（:1418-1435）、
envelope 全文（:1578-1619）、operations 的 `args_json`/`result_json`（:343、:372）；
事件日志是摘要级（`backend/agent_service.py:1125` 削到 12 000，
`backend/agent_runtime/event_projection.py:54-63` 削到 4 000），system 指令只存哈希
（`backend/agent_runtime/checkpoint.py:79-80`）⇒ 无法据此还原当时到底发了什么。
例外：叙事 worker 那条独立调用存了 `context_input`/`model_input` 全文
（`backend/story_narrative.py:772-773`）。**实证**（"无快照"是穷举 grep 的结果）。

## 3. 上下文选择现状数值表

排序键在 `backend/context_builder.py:629` —— **只有类别常量和 ID**。

| priority | 内容 | 位置（同文件） |
| --- | --- | --- |
| -1 | 作者固定来源（钉住） | :611、:623 |
| 10 | 章契约 | :542-554 |
| 15 | 当前章正文 | :320 |
| 20 | 章内 POV/参与者实体 | :169 |
| 25 | 项目正典实体（仅 `scope` 为 author/project） | :193 |
| 30 | facts / relationships | :214、:233 |
| 35 | 设定文档 | :303 |
| 40 | open threads | :249 |
| 45 | `search_story` 命中 | :267 |
| 50 | 之前章节 | :345 |
| 55 / 58 | 长期 / 短期记忆 | `backend/agent_memory.py:1008`、:985 |
| 60 | 标签命中 | :366 |
| 70 | RAG 通道 | :394 |

⇒ 检索分数最高的通道排在**最末**，且分数本身不进排序（C02）。
`query` 的实际作用只是"要不要跑检索通道"的开关（:256、:373）与 memory 入参。

memory 两条通道：A 由 `AgentMemoryStore.context_sources` 生成 memory 提示块、装进
`memory_snapshot`（`backend/agent_service.py:1696-1736`），再并入 context 快照（:1771），
最终由 `backend/agent_harness.py:303` 起拼进 system 指令；
B 在 `backend/context_builder.py:581-586`。同一实现、同一 `source_id`，
合并只在 `build_context` 内部（:591-603），**跨通道无去重**。
**推断（半实证）**：B 只在模型调 `get_current_context`/`preview_story_context` 时才发生，
所以"同一回合真出现双份"要跑夹具才能钉住 —— 静态只能到"可能重复"。

## 4. 模型输入入口清单（发给模型的内容从哪来）

请求前最后组装：`backend/agent_core/agent_loop.py:150-207` → wire payload
`backend/agent_runtime/provider.py:469-502`。注入顺序：system 指令 → 重建历史 → 工具增删声明 →
本轮 user → assistant → 每批 toolResult → 续跑批次。

图例：✅ 有 / ❌ 缺 / n/a 语义不适用。**全部入口都满足 project 隔离**（store 与 root 由
`backend/agent_service.py:1751-1759` 注入），后三列才是差异所在。

| 入口 | 位置 | revision | 视角/披露过滤 | 进 manifest |
| --- | --- | --- | --- | --- |
| 用户本轮输入 | `backend/agent_service.py:1969` | n/a | ❌ | ❌ |
| 会话历史重建 | `backend/agent_service.py:1679-1682` | ❌ | ❌（N6） | ❌ |
| 续跑 checkpoint 批次 | `backend/agent_runtime/runner.py:164-229` | 仅 tools_fingerprint | ❌ | ❌ |
| 迁移 envelope | `backend/agent_service.py:1485-1496` | ❌ | ❌ | ❌ |
| system 指令/授权/计划 | `backend/agent_harness.py:303-420` | ❌ | ❌ | ❌ |
| memory→system 块 | `backend/agent_service.py:1696-1736` | ✅ 快照 :1733 | ❌ | ❌ |
| Skill 索引 | `backend/agent_harness.py:407-420` | ❌ | ❌ | ❌ |
| `get_current_context` | `backend/agent_tools.py:2393-2458` | ✅ :2445 | ❌ scope 钉死 author（:2435） | ✅ 但被裁 |
| `preview_story_context` | `backend/agent_tools.py:2951`（助手 :2186-2212） | ✅ | ⚠️ 默认 pov，模型可传 author | ✅ manifest 截断 |
| `search_story_context`(RAG) | `backend/agent_tools.py:2818-2826` | ❌ | ❌ | ❌ |
| `get_story_rules` | `backend/agent_tools.py:2814` | ❌ | ❌ 四份设定全文 | ❌ |
| `read_file` / `search_files` / `list_directory` | :2528 / :2551 / :2495 | ❌ | ❌ | ❌ |
| `run_bash`（allowlist :2348） | `backend/agent_tools.py:2686` | ❌ | ❌ stdout 原文 | ❌ |
| `read_chapter` | `backend/agent_tools.py:3226`（函数体到 :3238） | ⚠️ 返回值带当前版本，但入参不能指定版本 | ❌ 全文 | ❌ |
| `search_story` | `backend/agent_tools.py:2799` | ❌ | ❌ 不过 status/visibility | ❌ |
| `get_story_graph` | `backend/agent_tools.py:3119` | ❌ | ❌ 无时点/POV（C09） | ❌ |
| `list/get_story_entities`·`relationships`·`facts`·`threads` | :3058/2955、:3070/2962、:3098/2969、:3107/2976 | ❌ | ❌ 带 `visibility` 字段但从不筛 | ❌ |
| `list_story_commits` / `diff_story_commit` | `backend/agent_tools.py:3021`、:3025 | ✅ commit 粒度 | ❌ 历史正文差分 | ❌ |
| card sets / narrative runs / candidates / deliveries | :3150、:3198、:3209、:3219、:3029-3047 | ⚠️ 部分带 chapter_revision_id | ❌ | ❌ |
| `search_agent_memory` / `get_agent_memory` | `backend/agent_tools.py:2829-2861` | ✅ | ❌ | ❌ |
| `stage_*` 系列 | `backend/agent_tools.py:2148-2183` | ✅ 取 `_source_revision` | ❌ 回显请求全文 | ❌ |
| 插件钩子 `backend/plugins.py` | 只在 HTTP 路径 dispatch（`backend/main.py:4563`、:5353、:5455） | — | — | **不参与模型输入**（实证） |

⇒ 这张表就是 K06 的对照面：**"禁止信息不重新进入 POV 生成输入"这一条，今天没有任何一个入口能证明它**，
而入口"会话历史重建"连拦截点都不存在（N6）。

> 〔2026-09-27 进度提示，来源 `docs/DEVELOPMENT.md#DEV-20260927-019` 与 `#DEV-20260927-023`；原文不改〕
> 本节这张对照表现在有了一件量具：`tests/test_tool_scope_inventory.py` 把 44 个模型可见读工具逐个实测，
> 并按**五种形状**问同一句"被挡记录的身份回没回来"（行自己的 id、`chapter_id`、`<类型名>_id`、
> **允许那一行里的字符串 id 列表**、**字典的键本身就是 id**）；前两种形状之外那三种是 2026-09-27 补的，
> 补上以后才在交付面量到四处真漏（同一轮已修）。
> 另一条与"打包"有关：本节说的是**发给模型的内容从哪来**，而 `build_context` 那条路今天**不取**
> `event` 与 `thread_node` 这两类候选（作者档与 POV 档三档实测都零格）⇒ 这一族在打包这条路上
> 既不是"已挡住"也不是"漏了"，是**还没进候选**；判据钉的是这个"没进"，将来谁把它们接进去，
> 那条判据会红，同一趟必须把范围判定一起接上。

## 5. 数据字典（四张权威表 + 图 DTO）

建表全在 `backend/story_state.py:223-391` 的一次 `executescript`。SQL 层 **`CHECK` 出现 0 次**，
词汇表全在 Python 白名单（`ENTITY_KINDS` 等 :25-52、关系词表 :55-71）。

| 表 | 建表行 | 主键/唯一 | 外键 | 无约束处（K02/K03 要动这里） |
| --- | --- | --- | --- | --- |
| `entities` | :280-292 | `id` PK；`UNIQUE(project_id, kind, name)`（:291） | **无** | 无 `revision_id` 列，靠 `updated_at`（:2077）；`kind` 取值含 `thread`/`fact` |
| `facts` | :294-314 | 仅 `id` PK，**无 UNIQUE** | subject/object → entities CASCADE（:312-313） | `predicate` 只必填+lower（:1363、:1584）；`evidence_json` 不验真（:1290-1313） |
| `threads` | :316-328 | 仅 `id` PK，**无 UNIQUE、无 FK** | **无** | 人物/章节靠 JSON 列（:322-323），完整性只在 Python（:1658、:1680-1697） |
| `relationships` | :330-352 | `id` PK；4 列 UNIQUE（:351） | source/target（:349-350） | `valid_from`/`valid_to` 裸 TEXT（:339-340）；同键只允许一条 ⇒ 表达不了结盟→决裂→再结盟 |

`event` 不是表，只是 `kind` 的一个取值（`backend/story_state.py:36`）。
`story_knowledge.py`/`story_semantics.py`/`story_documents.py` **零建表**（grep 无 `CREATE TABLE`）。

幂等与审批面：`revision_id` 列在 facts/threads/relationships 上默认 `'initial'` 且**由调用方自填**
（:307、:324、:344），entities 无此列； proposals 走部分唯一索引（:422-425）+ `create_proposal`（:2553-2565）；
`story_review_idempotency`（`backend/story_review.py:103`）、`story_job_idempotency`（`backend/story_jobs.py:87`）。
**四张知识表全无幂等键，也无 actor/审计列**（这一条是按 `backend/story_state.py:223-391` 整段建表块
grep `idempot` 得 0 命中证的；全仓只有 proposals 带 `idempotency_key`（:414）与它的项目内部分唯一索引
（:423-424），另有 `story_review_idempotency`/`story_job_idempotency` 两张独立表（:874-875））。
审批走 proposals 状态机 + `story_commits` 全量快照（`backend/story_state.py:2924`）。

图 DTO 两份，语义不同：`story_graph`（`backend/story_state.py:1820-1881`，HTTP `backend/main.py:2925`）
节点字段仅 `{id,type,kind|status,label}`、无上限、无时点/POV；
`build_unified_graph`（`backend/story_knowledge.py:3242-3358`，HTTP `backend/main.py:5487`）
有 limit 1-1000、depth 0-8、tag/query 过滤，**仍无时间与视角维度**。

### HTTP 公共 DTO（当前形状，K02 改版前）

`StoryStateStore` 的序列化 helper 直接把 SQLite 行变成 JSON 字典，没有独立的 Pydantic 响应模型或字段白名单；路由公开返回这些字典。下表是当前知识记录单项响应字段（`project_id` 也会返回）：

| 类型 | 当前单项字段 | 列表包装 | 单项读/写路由 |
| --- | --- | --- | --- |
| entity | `id, project_id, kind, name, summary, aliases, status, metadata, created_at, updated_at` | `{"entities":[...],"options":[...]}` | GET `/story/entities/{id}`；POST/PATCH `/story/entities` 与 `/story/entities/{id}` |
| fact | `id, project_id, subject_entity_id, predicate, object_entity_id, object_value, status, evidence, valid_from, valid_to, source, confidence, revision_id, notes, metadata, created_at, updated_at` | `{"facts":[...]}` | GET list/detail；POST/PATCH `/story/facts` 与 `/story/facts/{id}` |
| relationship | `id, project_id, source_entity_id, target_entity_id, relation_type, direction, status, evidence, valid_from, valid_to, visibility, source, confidence, revision_id, notes, metadata, created_at, updated_at` | `{"relationships":[...]}` | GET list；POST/PATCH `/story/relationships` 与 `/story/relationships/{id}`；当前没有单项 GET |
| thread | `id, project_id, title, summary, status, entity_ids, chapter_ids, revision_id, metadata, created_at, updated_at` | `{"threads":[...]}` | GET list/detail；POST `/story/threads`；当前没有 HTTP PATCH |

四类 POST 响应还会追加 `document_sync`；详情 GET 返回单项本身。entity PATCH 当前用 `expected_updated_at`；fact/relationship 的 `expected_revision_id` 可省略且旧 `revision_id` 不随写入变化；thread 没有 HTTP PATCH。fact/relationship/thread POST 当前接受调用方 `revision_id`（默认 `initial`），entity 无版本字段。上述是**待 K02 收口的现状**，不构成新的兼容承诺；DEV-20260928-014 已决定的版本字段及 CAS 目标契约见开发档案。

### 身份映射（计划 §4.1 要求 K01 写出的那张表）

有类型的 `record_ref = (record_type, record_id)` 是新增引用一律采用的形状；
`record_type` 的允许取值、所指表与校验点如下，**每一条都按 project_id 校验，跨项目即拒**。

| record_type | 指向的表 | 权威行主键 | 校验落点 |
| --- | --- | --- | --- |
| `entity` | `entities` | `id` | `backend/story_state.py` 的 `_resolve_navigation_reference`（成员挂入）与 `_restore_catalog_rows`（恢复时再核） |
| `fact` | `facts` | `id` | 同上 |
| `relationship` | `relationships` | `id` | 同上 |
| `thread` | `threads` | `id` | 同上 |

旧 `entity kind = thread` / `entity kind = fact` 的处置（作者第 1 条）：

- **保留读取**：它们仍是 `entities` 行，`id` 不变、不重编号、不按名字合并；
  白名单 `ENTITY_KINDS` 也继续允许这两个值（`backend/story_state.py:25-39`），旧接口照旧可读写。
- **不自动合并、不自动删除**：新挂引用要用 `record_type="thread"` 指向 `threads` 表时，
  必须显式改指到新建的专用记录 —— 系统不猜哪条旧 entity 对应哪条 thread。
- **标"需核对"的落点**：`metadata_json` 里的 `needs_reconciliation` 标记留给 K08 的界面与
  K02 剩余片使用；本轮**没有**批量写这个标记，因为没有一条规则能证明哪条旧行该被标。
- 同名不同人不合并：夹具与缩放测里两项目各有一个「沈砚」，跨项目探针令牌只出现在对照项目那一行。

历史 `kind` 兼容面：`thread`/`fact` 仍在白名单且可写（:37-38 → 校验点 :1963、:2095），
`backend/story_review.py:493`、:529 各**复制**了一份含 thread/fact 的白名单（没 import）；
未发现任何 `list_entities(kind="thread"|"fact")` 的读取路径 ⇒ "旧值仍在读"目前只是**推断**。

## 6. 迁移代次与"新增一张表"登记 checklist

版本记录是**自研键值表** `schema_meta`（`backend/story_state.py:225`），不是 `PRAGMA user_version`；
`SCHEMA_NAME`/`SCHEMA_VERSION` 在同文件 :53-54，**版本号恒为 1、从未递过**，写入用 `DO NOTHING`（:430），
读校验只挡"高于当前"（:434-442）。测试钉住 v1：`tests/test_base_contract.py:29`、:38。

实际"代次"是 `_initialize` 里 **7 段无编号内联增量**（无迁移列表、无迁移函数名）：
proposals 补列 `backend/story_state.py:405-421` + 幂等索引 :423；`projects.is_implicit` :446-452；
legacy 默认项目标记 :456-479；relationships 补 4 列 :480-491；facts/threads `metadata_json` :492-499；
relationships `metadata_json` :500-506；agent_profiles 回填 :511-512。
幂等靠 `IF NOT EXISTS` + `PRAGMA table_info` 集合差 + 标记行 + `ON CONFLICT DO NOTHING`。
其它服务**各自懒建表**（`backend/agent_store.py:235`、`document_store.py:33`、`agent_memory.py:290`、
`story_review.py:56`、`story_jobs.py:55`、`story_narrative.py:144`、`ai.py:1286`、`story_rag.py:91`）
⇒ **新表若靠懒建，未打开该服务时备份/恢复的行数清点会见到缺表**（推断，需一次真迁移证明）。

> 〔2026-09-27 进度提示，来源 `docs/DEVELOPMENT.md#DEV-20260927-008`；原文按规则 5 不改写〕
> 本节"需一次真迁移证明"与文末退出条件里"旧库→新代码的真迁移未跑"那两句**分掉了一半**：
> 核心库那半现在有判据 —— 把现形状库削回旧形状（DROP K03 那七张表 + 两个后加列 + marker）再开一次，
> 量到"七表与两列补回、entities/facts/chapters/relationships 四类行一条不丢、episode 只补一段、
> 重开零变化、库比代码新则拒"。同一轮还让预检面变成观察值：`StoryStateStore#probe_schema`
> 在临时副本上跑**真迁移**再差回来（原 `dry_run_migration` 只能在构造函数之后问，而构造函数已经把迁移跑完，
> 所以那句 `up_to_date` 任何时刻都成立）。
> **仍开着的与已收掉的**：① 本节那句"新表若靠懒建 ⇒ 清点见不到"的**残余缺口已收掉**
> （`docs/DEVELOPMENT.md#DEV-20260927-009`：实测 49 张写着 `project_id` 的建表语句里 45 张进清单、4 张登记理由、
> 0 张两边都不在；并补了一条按**源码 DDL** 抖分母的守卫，因为原来那条只比"当前库里存在的表"，
> 一张谁都没打开过的懒建表压根不进分母 —— 反向抽查 G1 里旧守卫绿、新守卫红）；
> ② 真旧码产物（不是形状等价）要旧提交的工作树，归 `scripts/p10_legacy_vault_proof.py` 那一格。
> 另：本节那些 `:NNN` 行号自 2026-09-27 起已漂移（同文件里加了 `probe_schema` 等），引用请改用
> `story_state.py#符号` 或 `story_state.py::符号` 形式，那才会被 `scripts/docs_anchor_check.py` 活解析。

> 〔2026-09-27 第二趟进度，来源 `docs/DEVELOPMENT.md#DEV-20260927-013`；上面那段原文不改〕
> 上面那句"② 真旧码产物……归 `scripts/p10_legacy_vault_proof.py` 那一格"**归错了工具**：p10 那把量的是
> **会话/审批**那棵旧树（`fb2e21e`，比的是历史还在、半路审批弹得出来），它不碰 `story_state` 核心库的建表链。
> 核心库这一格现在有自己的量具：`scripts/k02_old_vault_migration_proof.py` —— 旧树（`67269ee`）在子进程里
> 用**它自己的** `StoryStateStore` 亲自写库（10 张表、3 人物 / 2 事实 / 2 关系 / 2 故事线 / 2 章 / 1 提交），
> 现树开**同一个文件**比八条：旧表一张不漏、四类旧行逐字段不变、episode 恰好一段、`schema_version`
> 旧 `"1"` → 新 `"1"`（本节第一句"版本号恒为 1、从未递过"由此在真旧码上再核一次）、旧提交仍读得回来、
> 认知/披露两条轴各自单独决定读数且三种原因串互相分得开。反向抽查七处逐条问过"撤掉它哪条该红"，
> 其中一处（删掉披露那行）把我第一版的 R7 判据证伪了：挡住旧事实的一直是**缺认知**，不是披露 ——
> 由此量到本节没有的一句：**旧库里没有任何认知行，而缺认知即不可给** ⇒ 同一份旧库作者档 11 条全可给，
> POV 档只给得出人物 3 + 章 2，事实/关系/故事线**全空**（6/6 自报 `coverage_gap`，不是静默掏空）。
> 这一格登记成 OPEN-023 等作者一句裁（回填与否），它挡 K04 的回填边界，不挡本节其余结论。

K02 新增一张表必须逐处登记，漏一处即漂移：

| # | 登记点 | 位置 |
| --- | --- | --- |
| 1 | DDL（核心库或某服务懒建） | `backend/story_state.py:223` 或上面那 8 处服务 |
| 2 | 备份清点主清单 / optional 清单 | `backend/story_backup.py:92`、:93-125 |
| 3 | manifest `counted_tables`（随 2 自动） | `backend/story_backup.py:221` |
| 4 | 恢复期租约/活状态重置 | `backend/story_backup.py:334`、:350 |
| 5 | 项目删除优先序 | `backend/story_state.py:859-897`（动态兜底 :908） |
| 6 | 历史快照键 | `backend/story_state.py:2903-2921`、:2657 |
| 7 | 快照恢复表序与显式 DELETE | 表序 `backend/story_state.py:2704-2713`；`restore_commit` 在 `backend/story_state.py:3099`，其显式 DELETE 在 `backend/story_state.py:3127` |
| 8 | diff 集合键 → 前端 | `backend/story_state.py:3017-3080` → `frontend/src/services/history.ts:57` |
| 9 | 外键/CASCADE 设计（决定 4/5 能否省） | `backend/story_state.py:188`、:312 |
| 10 | 防漂移门禁 | `tests/test_agent_p08_checkpoint.py:207`（只 `agent_v2`）、`tests/test_backup_restore_gates.py:83` |
| 11 | API / 工具面（如需暴露） | `backend/main.py:1804`、:1822；`backend/agent_tools.py` 注册表 |

> 〔2026-09-27 进度提示之二，来源 `docs/DEVELOPMENT.md#DEV-20260927-024` 与 `#DEV-20260927-025`〕
> "新表接满登记"里**删除**那一格现在有了读数：九张 K02 / K03 / K04 新表在项目删除后**逐张**被点到
> （`tests/test_story_navigation.py#test_deleting_a_project_clears_every_navigation_and_phase_table`），
> 另一个项目一行不动。同一轮把那句因果核清楚了 —— `backend/story_state.py#delete_project` 的注释原先写
> "反过来删会撞上外键"，实测**没有一对父子表抛错**（子表键是 `ON DELETE CASCADE` 或 `ON DELETE SET NULL`）：
> 先删父表得到的是"子表被静默清空、`deleted_rows` 报 0"或"引用被静默摘成 NULL"。
> ⇒ 那份 child-first 顺序要的不是"避开报错"，而是 ① 逐表计数说实话 ② 不静默断链；注释已按实测改写，
> 机制本身钉在 `tests/test_story_navigation.py#test_deleting_a_parent_row_first_cascades_or_detaches_instead_of_refusing`
> （牙检：把任一键改成 `RESTRICT` 才会出现旧注释描述的那个世界）。

## 7. 权威数据与 Markdown 同步规则

**正文的唯一真相是 Markdown 文件**（实证）：`chapters` 表没有正文列
（`backend/story_state.py:252-266` 只有 `id/project_id/note_path/title` 等），
`chapter_revisions` 只有 `content_hash`/`content_length`（:268-278）
⇒ **DB 无法回填正文**。DB 的角色是元数据 + 版本链 + 指纹缓存。
读：`backend/story_documents.py:54-68`（内容取自笔记树，列表只回元数据）；
写两条：`backend/story_documents.py:70-156`（先 `save_note` 后 `create_chapter`/推 revision），
以及 `backend/document_service.py:222` 起的条件写（:313 原子写文件、:345 推链）。

**"外部编辑"的判定目前在前端，不在后端**（实证）：后端 `reconcile`
（`backend/document_service.py:1164-1182`）只标 path-missing / `needs_reassociation`，
注释明确拒绝按内容合并身份；`register_existing` 仅补登记不读内容
（`backend/document_service.py:128-172`，路由 `backend/main.py:5095-5106`）；
单文件 sha256 探针在 `backend/document_service.py:370-411`。
真正确定"外部编辑"的是前端 20 秒轮询：`frontend/src/shell/useRemoteWatch.ts:15`（间隔）、:61（比对指纹）。
冲突归属是**作者脏稿优先**（`frontend/src/state/documents.ts:275`）。
⇒ 计划 §5.3 要的"正文外部变更 → 派生失效"目前**没有服务端触发点**。**实证**

**身份按 path 绑定、无外键**（实证）：`documents` 表 `backend/document_store.py:33-52`，
唯一索引是 `(project_id, path)` 且排除回收站（:71-76）；与 `chapters` 靠
`find_chapter_by_note_path`（`backend/document_service.py:302`）+
`chapters UNIQUE(project_id, note_path)`（`backend/story_state.py:266`）关联。
改名/移动保身份：`backend/document_store.py:183-201`（id 不变）、
`backend/story_state.py:1135-1166`（只换路径，不动 id/revision/hash）、
`backend/document_service.py:504-568`（move 与 `_repoint_chapters`）。
**在文件系统里改名不会自动迁移身份**（`backend/document_service.py:1160-1170`）。

**四张知识表有 Markdown 表示，且顺序是先 DB 后 MD、失败不回滚**（实证）：
固定四文档在 `backend/story_knowledge.py:68-90`，块 marker 是
`<!-- storyide:<kind>:<id> -->`（正则 :65，写入 :1061-1067），
解析 :592、:661，DB→MD 渲染 :794-888，MD→DB 双向同步 `sync_story_rule_documents`（:1906-1911），
**删块即删 DB 行**（:2302-2340）。⇒ MD 写失败会留下"DB 有记录、MD 无块"的半边状态。

**索引失效依据不统一**（实证）：RAG 用**文件 sha256**，hash 在 `backend/story_rag.py:910` 算出；
刷新入口 `ensure_rag_index` 定义在同文件 983 行。
词法检索不建索引、每次直读（`backend/story_rag.py:1074`）；
note_index 用 **mtime**（`backend/note_index.py:873`，保存钩子定义在同文件 916 行）。

**恢复时谁都不覆盖谁**（实证）：只允许恢复到空目录（`backend/story_backup.py:266-268`），
ZIP 里的 `story.sqlite3` 与 `documents/` 出自同一次快照（:272、:308-313），
manifest + sha256 双校验（:289-298），行数不符整体失败（:326-328）。
但恢复后**不复核** `chapters.content_hash` 与恢复出来的 MD 是否一致（该代码不存在）。

## 8. 作者的处理意见与真正剩下的空白

> 〔2026-09-28 退出复核更正，DEV-20260928-015；以下原表与问题分析保留历史原文〕当时列出的三格已闭合：恢复承诺边界见 `DEV-20260926-016`；用途标注见 `DEV-20260927-012`；版本/来源拆分及 PATCH CAS 见 `DEV-20260928-014`。实体身份映射也已有明确方向：继续按稳定 ID / 有类型 `record_ref` 引用，旧 `kind=thread/fact` 保留且不按名字合并；作者处理意见 #1 明确名字不承担身份唯一性。K02 按此去掉名字唯一约束，并令同名回落进入需核对路径；这属于待实施行为，不再是 K01 的决策空白。

作者 2026-09-25 对上述问题逐条给了**技术处理意见**（原话性质是技术口径，**不是"作者已裁定"**，
本节按这个分寸记录；其中计划原文已经明确的部分不再算"作者空白"）：

| # | 处理意见 | 与本文格子的关系 | 归类 |
| --- | --- | --- | --- |
| 1 | 旧 `entity kind = thread/fact` **保留读取、标需核对**，新建走专用记录；同义词归一**不得**导致旧 ID 合并；`world_rule`/`term` 不能直接视为同义；**名字不承担身份唯一性** | C06、§5 的 `UNIQUE(project_id, kind, name)` | 计划 §4.1 已有方向，这里是收紧 |
| 2 | **版本由服务端生成**，调用方提交预期版本；数据库条件更新必须带版本守卫**并检查影响行数**；`update_thread` 只有预检这一条他已核实；**其他更新入口要逐一核实，不能类推** | N2 | 新增硬要求（原计划只说 CAS/授权） |
| 3 | 保留稳定关系 ID、**另建 episode**；旧时间保留为 legacy、不猜测转换；**不必为多阶段直接删掉关系身份唯一键** | C07、§5 | 计划 §4.2 已有，此处否掉了"改唯一键"这条路线 |
| 4 | `visibility` **必须参与统一范围判定**，但它本身不足以表达人物认知与披露；**覆盖所有进入模型的路径** | N5、§4 入口表 | 计划 §5.2 已有，覆盖面由本文补全 |
| 5 | **scope 由服务端依据作者任务确定，模型参数不能自行扩大范围**；作者调查与 POV 生成输入分开 | N1 尾格（`agent_tools.py:2435`）、§8 原第 5 条 | 新增明确禁令（今天模型可自选 author） |
| 6 | **撤回"漏传"缺陷**；保留对固定/排除/标签过滤**实际语义**的核验 | N1 | 已按此改写 N1 |
| 7 | 表清单守卫**覆盖全部 project-scoped 表**，特殊处理要登记明确理由，**不再按 `agent_v2` 前缀限定** | N4、§6 checklist 第 10 行 | 新增 |
| 8 | 每次发送前检查统一预算：**可裁材料显式省略，必需材料放不下则明确阻塞，不能静默超发** | N7 | 计划 §5.2 第 8 条原文已有 |
| 9 | 计划 K07 原文**没有**要求新增任意正文版本恢复能力；先厘清现有恢复承诺，确需快照时用**项目内不可变快照并纳入备份**，**当前 Markdown 仍是可编辑正文的权威源** | §7 第 9 问 | 澄清，不是新需求 |
| 10 | **模型准备、使用派生结果、关键写入前**由服务端校验内容指纹；发现变化后登记版本并失效相关依赖；**探测失败不能当 fresh** | §7 同步规则 | 把"外部变更"从前端轮询挪回服务端 |
| 11 | DB/MD 半成功用**持久化同步状态 + 可恢复操作**；冲突时**保留双方内容、禁止静默覆盖作者手写**；受影响资料**不得作为"已同步的最新资料"进入生成** | §7 半边状态 | 新增 |

**真正还需要作者定的，只剩三条**（其余都被计划原文或上面 11 条覆盖）：

1. `chapter_revisions` 只有 hash、无正文（§5）：K07 的"恢复承诺"边界到底覆盖到哪一层（只覆盖结构化记录，
   还是覆盖正文可回退），需要一句明确表述，才好决定第 9 条里"确需快照"何时成立。
   **K02 动手前又量到一格同族问题（作者第 1 条"名字不能承担身份唯一性"）**：
   `entities` 现在带 `UNIQUE(project_id, kind, name)`，也就是**名字今天在替身份背书**。
   设定文档那条同步链已经不完全靠名字了 —— `_find_entity_for_rule` 先认块 marker / `story_rule_source.entry_key`，
   只有两者都没有才回落到 `kind + name`（`backend/story_knowledge.py:1707`、:1750）。
   ⇒ 把唯一键放开在技术上是可行的，但回落那一支会变歧义（同名两行时它取第一行），
   所以要么同时规定"回落到同名且多义时**不猜**、报需核对"，要么这一格留到身份映射做完。
   本轮**没有**动这条约束：放开唯一键属对外可见的行为变更（POST 同名实体的结果从 400 变成 200），
   等一句裁定。
2. **服务端生成版本会撞上现有语义，需要一句裁定**。K02 动手前又查出一步：
   `revision_id` 今天不只是版本计数 —— `backend/story_knowledge.py:2073`、:2131、:2245 把它当
   **来源戳**写（值形如 `document:<条目 id>`，记"这条记录来自哪一份设定文档"），
   HTTP 三个 POST 也照 `data.get("revision_id", "initial")` 透传。
   把它改成服务端自增就得给那条溯源通道另找位置 ⇒ **版本列与来源戳分开，还是保留调用方自填？**
   本轮只把**不受这条影响**的部分做完：三条 UPDATE 的 SQL 版本守卫 + 影响行数检查
   （`tests/test_story_knowledge_cas.py`，先 4 红后 5 绿），一字未动对外字段语义。
3. 第 4/5 条落到 §4 入口表上意味着**十几个工具**都要过统一范围判定；K04/K06 的验收面按作者指令已写入，
   但"作者调查任务"与"POV 生成"在同一会话里如何标注用途，需要一句产品口径。

## 9. 本轮验证记录

主代理亲自复核过的行号（不是转抄）：`SCHEMA_NAME`/`SCHEMA_VERSION`（`backend/story_state.py:53-54`）、
`entities` 建表与 `UNIQUE`（:280-292）、`threads` 的 JSON 列（:316-328）、`relationships` 唯一键与
`valid_from`/`valid_to`（:330-352）、`ENTITY_KINDS`（:25-39）、SQL 层 `CHECK` 计数为 0、
`update_thread` 的预检与 UPDATE（:1740-1793）、`chapters`/`chapter_revisions` 无正文列（:252-278）、
`build_context` 签名 / 章不存在报错 / 排序键 / budget（`backend/context_builder.py:495-507`、:527-529、:629、:741-749）、
priority 常量全表、`_context_bundle` 与 `get_current_context` 的 chapter_id/scope/manifest 裁剪
（`backend/agent_tools.py:2186-2212`、:2397-2457）、`PreviewStoryContextArgs` 字段（:1676-1689）、
`build_context` 四处调用点、路由方法覆盖（`backend/main.py:2605-2914`）、
`backend/story_backup.py` 缺表 grep（0 命中）与"恢复到空目录"（:264-273）、
`_max_tokens_for`（`backend/agent_runtime/provider.py:696-708`）、工具结果上限
（`backend/agent_tools.py:1287-1291`）、历史剥离（`backend/agent_service.py:1476-1483`）、
`_config` 无请求前过滤器（`backend/agent_runtime/runner.py:285-294`）、
规则文档 marker 正则（`backend/story_knowledge.py:65`）、RAG 的 sha256 与 `ensure_rag_index`
（`backend/story_rag.py:910`、:983）、前端轮询间隔与指纹比对
（`frontend/src/shell/useRemoteWatch.ts:15`、:61）。

引用一致性实测：`.venv/Scripts/python.exe scripts/docs_anchor_check.py docs/implementation/k01-contract-inventory.md`
⇒ **第 3 轮收口读数：锚点 154 → OK 50（定义位 32 / 调用处 6 / 行内含名 10 / 符号位 2）、
无从判断 104、行号已漂移 0、符号不存在 0、文件不存在 0**。每次编辑后重跑，数字随文内锚点增减而变。

**第 2 轮（作者证伪 N1 之后）新增的连续读全**。这一轮的读法全部按 §12 的规矩走 ——
断言"没有"只用连续区间或 grep 计数：

- `backend/agent_tools.py` 整函数 `_context_bundle`（2186 至 2213 行）：确认 `tag_filters`、`source_ids`、
  `max_chars` 在 2200-2202 行传入。
- `backend/context_builder.py` 的合并与固定来源整段（588 至 642 行）、`tag_filters` 整段（348 至 372 行）。
- `backend/utils.py` 整函数 `get_note_content`（553 至 565 行）：带 `validate_path_security`。
- `backend/story_state.py` 七个写入口逐条连续读：1588-1616、1618-1639、1751-1795、1797-1818、
  2073-2123、2360-2432、2434-2455。
- `backend/story_state.py` 建表整段 223-391 grep `idempot` ⇒ 0 命中；
  `backend/agent_tools.py`、`backend/context_builder.py`、`backend/story_rag.py` grep `visibility`
  与 `pov_entity_id` ⇒ 读取面 0 命中，写面命中见 N5 所列。
本轮 venv 解释器**可用**（`.venv/Scripts/python.exe`），早前记录的
`uv trampoline failed to spawn Python child process` 未复现。
注意：AGENTS.md 写的 `.venv/bin/python` 在本机不存在（venv 只有 `Scripts/`）。

未运行任何产品测试、未启动服务、未触碰 `data/.storyide`（本轮零运行时改动，符合计划 §6
"设计阶段没有运行时代码时不编造 RED"）。

**第 3 轮（隔离证明 + 基线采集）的实测记录**，前面那句"未运行任何产品测试"到这一轮为止：

- 浏览器门全套带新守卫跑通：**96 passed / 0 failed（3.8 分钟）**，其中含新加的 3 条隔离规格；
  上一条记录里的两条 perf 红在这趟里都不复现（守卫关掉了"连到旧服务"那格）。
- 采集这条门需要显式指定解释器：`STORYIDE_PYTHON=E:/coding/StoryIDE/.venv/Scripts/python.exe npx playwright test`，
  因为 `frontend/browser-tests/pythonCommand.ts::backendPython` 只认 `.venv/bin/python` 那一条字面量
  （仓库规矩，`tests/test_release_paths.py` 钉着它），Windows venv 里没有那个路径。
- 隔离规格 RED（守卫实现之前）与 GREEN 的原文记录在
  [F 专项进度](v0.6.0-frontend-workspace-progress.md)"裁定 3 已落地"一节。
- 基线读数见 §10；采集器与夹具的命令写在两份文件自己的头部注释里。
- **一处按事实保留的红**：`tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`
  现在失败，报 `frontend/ → frontend/browser-tests/portOwnership.ts`、`… /vault-isolation.spec.ts` 两条"未入库"。
  原因是本轮新增文件按作者指示**没有 stage**，不是产品缺陷；提交之后这格自然复原。判据不为此放宽。

**尺子的一处口径要记下来，免得下一位误读**：`docs_anchor_check.py` 对"行号已漂移"的判定是
**按整行挨着的标识符去比对定义行**，所以同一行里写多个符号 + 一个行号会被判漂移，
即使每个数字都是对的。真实例子：`update_thread` 经 `grep -n "def update_thread"` 确认定义在
story_state 的 1722 行，但因为同一行还点了另外两个删除函数，尺子一度报漂移。
本文的写法因此改成"每个符号各带自己的全路径锚点，且同一行只留一个锚点配一组同名标识符"。
最终判定见上面的实测读数：**`无从判断` 那一档不是通过**，是尺子给不出证据，
主要落在"同一文件内续写的裸行号"与中文散文里的标识符上 —— 那些数字全部由 §9 上面的 grep/sed 复核兜底。

## 10. 合成夹具与当前选择基线（2026-09-26 实测）

夹具 `tests/synthetic_novel.py` + 采集器 `scripts/k01_context_baseline.py`（命令在文件头），
报告落 `docs/implementation/baseline/k01-context-baseline.json`。这一节把前面标"推断"的格子换成读数。

**夹具形状**（500 档，自检通过）：两个隔离项目、60 章、31810 字长章、11 实体 + 433 事实 + 59 关系 + 2 故事线；
缩放档 100/1000/10000 的建立耗时 **1.66 s / 9.60 s / 57.1 s**，单次续写包 **306 / 307 / 706 ms**
（§7 明说这些合成量级不充当业务性能结论，只作 K10 复测的同条件对照）。

**隔离自检**：全程不起 HTTP 服务；两个项目的 `story.sqlite3` 都落在临时根内；
作者真实 vault 的 sha256 在采集前后一致（脚本据此决定 `BASELINE OK/INVALID`，不一致就判无效而不是报数）。

| 探针（500 档） | 候选 | 入选 | 省略 | 预算 | 读数 |
| --- | --- | --- | --- | --- | --- |
| 第40章续写（12000 字） | 574 | 245 | 329 | 12000/12000 用满 | 必需项全部入选；**同一份章内容进包两次**（`chapter:<id>` 契约 + `note:章节/0040.md`，`dupNotePath=1`，章末约束在实发文本里出现 **2 次**） |
| 局部改写（4000 字） | 574 | 77 | 497 | 4000/4000 | 必需项入选；同样双份 |
| 连续性检查（长章第 12 章） | 523 | **2** | **521** | 12000/12000 | **章末关键约束完全不在包里**（`constraint=False`、出现 0 次）⇒ C03 前缀截断由推断变实测 |
| 规划（outline_direction） | 574 | 245 | 329 | 12000/12000 | **伏笔线 `thread:` 没入选** ⇒ "必需材料被无关记录挤掉"这一格变实测；计划文本没混进包（这条今天是好的） |

**三个场景把 C04/N5 从"读码说没有过滤"升级为"量出来没有过滤"**：

1. `scope=pov` 选 245 条 vs `scope=author` 选 243 条，差集只有 8/10 条，且差的全是普通候选，
   **不是**披露规则造成的差。
2. 两条秘密分开归因：`status=secret` 那条在紧/松预算下都不入选 —— 那是
   `backend/context_builder.py` 关系循环里的**状态**白名单在起作用，不是可见性；
   而 `status=active` + `visibility=pov-limited` 那条
   **在 50000 预算下进了包**（紧预算 245 条里没它，松预算 530 条里有它，
   `forbidden_ids_in_loose` 就是它的 id）。
   ⇒ 今天挡住它的不是可见性，是预算挤占；`visibility` 参与选择这件事当前不存在，
   K04 的统一范围判定是必须的，K06 的"全入口"验收也必须有这条读数。
   〔2026-09-27 补：上面这句从"由读数反推"升成**直接量判定本身** ——
   非端点读者挂上认知行之后，`public`/`private`/`pov-limited` 三档在 `record_scope`、
   `filter_records_for_scope` 与端到端 `build_context(scope="pov")` 三处读数一模一样（都可给、原因字段为空），
   而关系行上**没有**"限定给哪些 POV"的名单字段 ⇒ 这不是补一行判断能解决的，
   登记为 OPEN-024 等作者在三条候选里裁一条。来源 `docs/DEVELOPMENT.md#DEV-20260927-014`。〕
3. 记忆通道：把第 40 章正文原样再落一条长期记忆后，候选从 574 变 575（记忆通道确实返回了条目），
   但**入选 0 条**，实发文本里的约束仍是 2 次（来自契约+正文，不来自记忆）。
   ⇒ C05 的"记忆与上下文双通道重复注入"在今天**没被复现**，它仍是代码形状上的风险，
   不是这条基线量出来的事实；这一格从此标"未复现"，不再算作已证。

**基线还量到一个形状上限**：500 档里关系只能建出 56 条合法三元组（`relationship_triple_cap=56`），
第二次结盟被 `relationship already exists` 拒绝 —— C07 由此变成可复现的实测，而不是我读唯一键读出来的推断。

**K01 退出条件结论**：数据字典、字段/ID 映射、公开 DTO、模型输入入口清单、迁移代次与新增表登记 checklist、
Markdown 同步规则、合成夹具与选择基线 —— 都已交付。**"契约无关键空白"仍未达成**：
剩下的就是 §8 末那 3 条（K07 恢复承诺覆盖到哪一层、更新入口统一按服务端生成版本是否含对外 PATCH 契约、
同一会话里"作者调查"与"POV 生成"的用途标注）。这三条不改变 K02 的表结构与迁移形状，
所以按作者指定的顺序先进 K02（身份/导航层级 + 真实 CAS），三条各自在 K07/K02/K04 需要答案时再要。

> 〔2026-09-27 回查结果，来源 `docs/DEVELOPMENT.md#DEV-20260927-012`；原文不改〕三条里两条现在有答案：
> **§8-3（用途标注）已实现且可复现** —— 打包工件同时记 `purpose`（要的档）、`purpose_applied`（真正生效的档）
> 与 `viewer_entity_source`（`caller` / `chapter_pov` / 空），要 POV 却认不出视角人物时写 coverage_gap
> 并明说"降级成作者范围读"，历史事件带同一份 scope；判据见
> `tests/test_context_prep_service.py::test_a_pov_request_with_no_viewer_degrades_and_says_so`
> 那族与 `tests/test_agent_history_scope.py`。**§8-1（恢复承诺到哪一层）补了正面判据**：
> `tests/test_backup_restore_gates.py::test_a_restored_project_still_reads_its_conversation_and_its_commit_history`
> —— 行数对账之后再加一层"作者的对话时间线与 Story Commit 历史按原样问得回来"（含提交顺序）；
> 它的反向抽查是"行还在、读路径断了"，计数门绿而这条红，说明两者不重复。
> **§8-2 仍等作者裁**（版本语义含不含对外 PATCH 契约）⇒ "契约无关键空白"这句仍不成立。

## 11. 仍未做（不算通过）

- 旧库→新代码的真迁移、备份→恢复对账（§6 那 6 条"只能实测钉住"的点）未跑 —— 排在 K02 的退出判据里。
  〔2026-09-27 进度：这一条**大部分已跑**——核心库形状差（削回旧形状再开）、幂等收敛、
  库比代码新拒开、预检在副本上跑真迁移、备份清单按源码 DDL 覆盖懒建表、
  以及"恢复后对话时间线与提交历史读得回来"都各有判据（DEV-20260927-008 / -009 / -012）；
  **仍未跑**的是拿旧提交工作树造的真旧库（`scripts/p10_legacy_vault_proof.py` 那一格）
  与 §6 那 6 条里依赖真旧码产物的部分。〕
  〔2026-09-27 第二趟：**"仍未跑"那半句作废**（原文留着不改写）—— 真旧库现在跑了并有八条读数，
  工具是 `scripts/k02_old_vault_migration_proof.py` 而不是 p10 那把（p10 量会话/审批，不量核心建表链）；
  详见 §6 末那段与 `docs/DEVELOPMENT.md#DEV-20260927-013`。本节"只能实测钉住"的点里，
  真旧码这一格由它收掉；OPEN-023（旧库无认知行 ⇒ POV 档断言类全空）是它**新量出来**的待裁项，不是遗留缺口。〕
- 真实 Provider 与作者真实连载稿：本轮不读、不传、不评。
- K05 需要的"必需项召回 100% / 禁止项 0"这类**判定**还没写成测试；本轮只把今天的形状量下来并记录，
  RED 留给 K05 按 §10 的读数写。
- §8 第 2 条要求"其他更新入口逐一核实，不能类推"：七个写入口已全部连续读全函数体（N2 的表），
  但 `story_knowledge` 侧的写路径（四张表经规则文档同步的那几条）还没逐条读全，K02 动 CAS 之前补完。

## 12. 本轮修正记录（我的一处假阳性）
**被证伪的结论**：N1 原文写"Agent 路径把作者固定/排除来源静默丢掉：`_context_bundle` 取出
`tag_filters`/`source_ids` 却没传给 `build_context`"。**错** —— 两个参数在
`backend/agent_tools.py:2200-2202` 明确传入，该文件工作树与 HEAD 无差异（作者复核 + 我用连续行区间复核一致）。

**根因**：我用 `sed -n '2186,2199p;2203,2213p'` 这种**跳行区间**读那个函数，把两段之间没打印的
2200-2202 当成"没有代码"，再把它写成"未转发"的**实证**结论。
**How to apply**：断言"某处没有做 X"必须用**连续区间**读全（或直接 Read 整个函数体）；
抽读只够证明"某处做了 X"，证明不了"没做"。
本文其余的"缺/没有"类结论（N4 缺表、N5 不筛、N6 无请求前过滤器、N8 无 payload 快照、
§5 的 `CHECK` 计数为 0、§7 的"后端没有内容比对扫描"）全部是 **grep 计数或连续读取**的结果，
不是区间抽读的反向推断；本轮按这条重走了一遍，未再发现同类假阳性。

# HA03 · C4 决策页：工具输出截断改由包负责（原文放哪、什么时候截）

**这一页的目的**：C4 卡在一个只有作者能拍的选择上（工具结果的**原文**落在哪里）。下面把
「今天到底发生了什么」、**包的实现里已经有什么**（我逐行读过，不是照文档抄）、三个落点的
**具体代价**，以及我建议怎么拍，压成一页，让作者一次读完就能决定。

**当前状态不是遗漏**：宿主今天用「自己的 head-only 截断」是**正确状态**（契约文档 §C4 已写明）。
把包直接接上去会让模型看到的工具输出从 ~20,000 字符缩到 ~2,000 字符，所以必须先定保留多少、
原文放哪。

---

## 1. 今天的宿主管线（逐行核对过）

宿主在**工具执行那一刻**就给结果定了形（不是等到发请求时才截）：

| 落点 | 行为 |
| --- | --- |
| `backend/agent_tools.py#AgentToolRegistry.execute`（约 1470 行）与回放分支（约 1328 行） | `if serialized_size(result) > _definition.max_result_chars: return payload_too_large(...)`；否则 `return _bounded(result, _definition.max_result_chars)` |
| `backend/agent_limits.py#payload_too_large` | `{"error": "payload_too_large", "limit": N}` —— **整条结果被替换，原文彻底没有去处** |
| `backend/agent_limits.py#bounded_value` | 结构性裁剪：字符串用 `_fit_string` 砍尾（留一个「…」），映射/序列**丢键丢元素**，不说丢了多少 |
| `backend/agent_tool_contracts.py#ToolDefinition.max_result_chars` | 默认 **20,000**；上下文/规则文档两条是 **80,000**（`backend/agent_tool_catalog_workspace.py#MAX_CONTEXT_TOOL_RESULT_CHARS` 和 `backend/agent_tool_catalog_story.py#MAX_STORY_RULES_TOOL_RESULT_CHARS`）；待审提案 2,400 |
| `backend/agent_runtime/harness_gateway.py`（约 111 行） | 把同一个数当 `result_char_limit` 交给包的 `ToolDefinition` —— 但**包侧不执行这个上限**（见 §2 末） |

两个失败模式，一个是"丢原文"，一个是"悄悄丢一部分"：

- **超限 = 结果消失**：模型拿到 `{"error":"payload_too_large"}`，作者在成果里也看不到原文；
- **未超限 = 头部保留、尾部丢弃**，且**不告诉模型丢了什么**（30,000 字符 → 19,998 字符 + 一个「…」）。

## 2. 包的这一半：已经写好了（我核对的实现，不是文档承诺）

包**两半都在**，宿主不需要自己造截断逻辑：

**投影侧**（包内 `yanxu_harness/context/artifacts.py` 的 `bounded_tool_output`）：

- 三条硬规矩（与契约文档一致）：① 只对**超过** `max_chars` 的内容生效，没超就 `ContractError`；
  ② `require_durable=True` 而 store 的 `durability != "durable"` 时**拒绝**（"不指一个会消失的原文"）；
  ③ **先 `put` 再 `holds` 校验**，读不回来就拒绝。
- 产出的视图文本（`BoundedToolOutput.text`）：一条横幅（总字符数 + `fingerprint sha256:…`）、
  `--- head (N characters) ---` 正文、`--- M characters omitted ---`、可选的 `--- tail ---`，
  最后一句 **"read it with the artifact read tool using artifact_ref=sha256:…"**。
- `ToolOutputPolicy`：`max_chars=4000, head_chars=1200, tail_chars=800, require_durable=False`，
  且构造时强制 `head_chars + tail_chars < max_chars`。
- **每次投影只替换一条**：`projection.py` 把超限结果按长度倒序排，取**最大的一条**替换
  （不是一次全换）。

**读取侧** `yanxu_harness/tools/artifact_read.py` —— **包已经提供了给模型的那个工具**：

- `ARTIFACT_READ_TOOL = "artifact.read"`，`artifact_read_definition(store, name=…, max_chars=20_000)`；
- 效果是 `ToolEffect.READ`（所以宿主的策略/审批/回执路径照旧管得住它）；
- 参数 `artifact_ref`（**必须是 `sha256:` 开头**，路径/URL 一律拒绝）+ `offset`；
- 返回**有界切片**并说明返回了哪一段、下一个 `offset` 是多少（大原文可以分步走完）；
- 底层 `read_artifact(store, id)` 只认 store 自己发过的 content id。

**包侧不执行 `result_char_limit`**：`tools/definition.py` 只声明与校验正数，包内没有任何地方用它
来裁剪结果 —— 所以"截断由谁负责"这件事今天**完全在宿主手里**，C4 是把**怎么截**交给包。

## 3. C4 要在宿主补的三件事（与落点选择无关，三项都要）

1. **一个 `ArtifactStore` 适配器**：`put/get/holds/durability` 四件，按包的协议（不可变、
   内容寻址、绝不只存前缀、绝不覆盖/淘汰）。
2. **注册 `artifact.read`**：把包的 `artifact_read_definition(...)` 变成宿主的
   `ToolDefinition`（宿主那张表要求 `args_model` 是 pydantic 模型、`category`、`access`、
   `handler`），并挂进工具目录/策略（`access="read"`，读写分类照旧）。**store 必须按
   项目/会话构造**，这样"另一个项目的 ref"在结构上就读不到，不靠额外判断。
3. **接上投影**：给包的投影传 `ToolOutputPolicy` + `artifacts=store`，并决定宿主**自己的**
   截断在这条路上退到什么位置（下面 W1/W2）。

## 4. 接线形状：什么时候截（建议 W1）

| | W1：**执行时**由包定形（推荐） | W2：**发请求时**由包投影定形 |
| --- | --- | --- |
| 谁在什么时候动手 | 工具执行完、写进 transcript **之前**：超限就 `store.put` 原文，把结果替换成包的 head+tail+ref 视图 | 执行时**不再**截断（原文进 transcript），等到本轮发请求前投影发现超限才替换 |
| 原文去哪 | 与今天的落点相同（同一个事务路径），改动面小 | 大结果要以消息形式进 transcript —— 今天正是 `payload_too_large` 在阻止这件事 |
| 模型看到什么 | 头 16,000 + 尾 1,500 + 引用（一次到位；保留量与上限的算术见 §6） | 取决于本轮窗口压力，可能这条被截、那条不截（今天没有这层压力） |
| transcript 体积 | 与今天相同或更小（原文进 store，不进消息） | 变大，且需要新的回收口径 |
| 主要风险 | 视图**整条**（含最后那行 `artifact_ref`）必须留在该工具的 `max_result_chars` 以内 —— 数字见 §6，用例 `tests/agent_runtime/test_c4_bounded_view_budget.py` 钉住算术 | 归档体积与"原文完整"承诺的边界要重新论证；且原文在执行那一步已经残缺（见上） |

**W1 不只是"更稳"，按实现它是唯一能兑现 C4 承诺的形状**：宿主的 `max_result_chars` 闸门发生在
**工具执行那一刻**（`agent_tools.py` 两处），也就是说等投影跑到时已经晚了 —— 超限的结果早就被换成
`payload_too_large`（**原文已经不存在**），未超限的也被结构性裁过。W2 让包去"截一段已经残缺的文字"，
既救不回原文，也说不清省掉的是谁的多少。所以：**W1 定形（执行时 store 原文 + 换成包的视图）**，
投影侧的 `ToolOutputPolicy` 留作第二层保险（对历史消息有效），主路径不依赖它。

## 5. 原文落点：三个选择（事实已逐项核对）

### A. 复用 `agent_v2_artifacts`（`kind="tool_output"`）

事实（`agent_store_schema.py` 约 2039 行建的这张表）：

- 列已够用：`artifact_id`/`project_id`/`session_id`/`turn_id`/`attempt_id`/`kind`/`title`/
  `content_text`/`content_sha256`/`content_chars`/`status`/`applied_operation_id`/时间戳；
- `turn_id`/`attempt_id` **NOT NULL**，且 `FOREIGN KEY(turn_id) … ON DELETE CASCADE`
  → **原文随回合删除一起消失**，而引用它的视图留在历史里（会话后续回合仍可能看到那句
  "rest is at sha256:…"）。这条与包"引用了就要读得回来"的承诺**直接冲突**，需要额外口径；
- 成果列表有**两个漏斗**要看：`GET /agent/sessions/{id}/artifacts`（`list_artifacts`，**已支持
  `kind` 过滤**）与 `GET /agent/artifacts`（`list_project_artifacts`，**没有 kind 参数**），
  外加 `agent_store.py` 里"未完成工件计数"（`WHERE … incomplete = 1`）也要排除 `tool_output`；
- `public_artifact` 的正文上限是 `bounded_value(…, 96_000)` —— 模型要走的是 `artifact.read`，
  不是这个 HTTP 面；
- 好处：**不新增表、不改 schema 版本**；代价：成果/正典管道里从此多了一种必须处处排除的行
  （漏一处就会在作者的"成果"里冒出工具输出）。

### B. 新表 `agent_v2_tool_outputs`（内容寻址）

事实：

- 项目删除是**表名前缀扫描**（`backend/agent_database.py#delete_agent_project_rows`，
  `startswith("agent_v2_")`）→ 新表**自动**被删干净，不用改删除门；
- 备份是**同一个 agent 库文件的快照**（`story_backup.create_story_backup` 里
  `agent.sqlite3`，先初始化 schema 再快照）→ 新表**自动**进备份，不用改备份门；
- 代价：**Agent schema 版本 +1**，回退路径要 `DROP TABLE`（回退演练测试 `tests/test_harness_adoption_migration_rehearsal.py`
  与 schema 夹具要同步）；
- `UNIQUE(project_id, session_id, sequence)` 这类问题不存在（新表自己定主键 = `sha256:…`，
  同内容重复 `put` 天然去重）；原文**不随回合删除**（只随会话删除级联），与包的承诺一致；
- 好处：与成果/正典管道**完全不相干**（不会在"成果"里冒出来），语义干净；
  代价：多一张表、多一次版本演进。

### C. 塞进既有 transcript archive

事实：

- archive 是 `agent_v2_transcript_entries`（`payload_json`/`payload_bytes`/`payload_sha256`/
  `role`/`tool_call_id`/`visibility_json`）+ `agent_v2_transcript_chunks`（BLOB，带 sha256）；
- **读回来时一律按消息解码**：`backend/agent_store_transcript.py#_read_transcript_payload` 会
  `json.loads(payload)` 并校验字节数与 sha256，解不开就抛 `AgentConflict("原始记录无法解码")`
  —— 直接塞原始字节会把"历史重建/压缩/快照"这些读路径打成错误态；
- `UNIQUE(project_id, session_id, sequence)` 与消息条目同一号段 → 内容寻址的 put 要么占号
  （读方都得学会跳过非消息条目），要么另开号段；`visibility_json` 现有取值里也**没有**
  "这不是模型历史"这一档（`grep` 全库只有 `"model_history"`）。

契约文档 §C4 当时写下的前置条件是"把 `ArtifactStore` 实现在**既有的**归档上（不要第二份归档）"，
这个动机（不建第二份归档）是对的；但按上面三条实测事实，**直接落在 transcript 条目上**的爆炸半径
最大（历史重建、压缩、快照、迁移全会碰到新条目种类）。若作者倾向"不新增表"，更稳的形态是
**在 C 的名义下开一个独立的 chunk 号段**（或复用 C 的表、但新增 `entry_kind` 列并让所有读路径过滤），
那已经接近 B 的代价了。

### 三选一对照

| | 新表/版本 | 删除 | 备份 | 成果管道 | 回合删除后原文 | 爆炸半径 |
| --- | --- | --- | --- | --- | --- | --- |
| A `agent_v2_artifacts` | 否 | 前缀扫描（自动） | 自动 | **要过滤 3 处** | **消失（CASCADE）** | 中（要改作者可见的成果面） |
| B `agent_v2_tool_outputs` | **+1 版本** | 前缀扫描（自动） | 自动 | 不相干 | 保留 | 小（只碰 schema 演进） |
| C transcript 条目 | 否（但要新号段/新列） | 级联 | 自动 | 不相干 | 保留 | **大（读路径全会碰）** |

## 6. 建议

**B**：宿主**只**多一张表，其余全自动（删除靠前缀扫描、备份靠同库快照），与作者的成果/正典管道
**零交叉**，原文不随回合删除而消失（与包"引用必须读得回来"的承诺一致）。代价值得付，因为 A 的
"每处都要记得排除"是典型的长期泄漏点，而 C 会把历史重建路径卷进来。

**如果作者不愿动 schema 版本**：那就 A，但请连**三条**一起拍定 —— ① 两个列表漏斗 + 未完成计数
共 3 处排除 `tool_output`；② 接受"回合删除后原文消失"（或给 turn 级联加例外）；③ 在 UI 上确认
工具输出**不出现**在成果列表里。

**保留多少（已按实现量过，不是估的）**：建议
`ToolOutputPolicy(max_chars=18_000, head_chars=16_000, tail_chars=1_500, require_durable=True)`。

量出来的账（`tests/agent_runtime/test_c4_bounded_view_budget.py` 钉住这三个数）：

| 保留量 | 视图文本 | 加宿主结果外壳 | 对宿主默认上限 20,000 |
| --- | --- | --- | --- |
| head 18,000 + tail 1,500 | 20,047 | 20,450 | **超了** —— 引用行在视图**最后一行**，被砍掉的正好是它 |
| **head 16,000 + tail 1,500** | **18,047** | **18,450** | 装得下（余约 1,500） |
| head 12,000 + tail 1,200 | 13,747 | 14,150 | 装得下（更保守） |

横幅 + 段标注 + 引用行约 547 字符，JSON 结果外壳再加约 403 字符。要和今天 ~20,000 的头部保留量
完全对齐，只能**同时把这个工具的上限抬上去**（那是另一个决定）—— 所以默认建议 16,000。
`max_chars=18_000` 是"超过多少才需要界"的阈值（包只对**超过**它的内容生效）。

**require_durable 取决于落点**：A/B/C 都是同一个 sqlite 文件 → 都可以回答 `durable`。

## 7. 需要作者拍的三件事

1. **原文落点**：A / B / C（建议 **B**）；
2. **接线形状**：W1 执行时定形（建议）还是 W2 投影时定形；
3. **保留多少**：确认 `head_chars=16_000, tail_chars=1_500, max_chars=18_000`（量出来的、装得下默认
   上限的那一组）；若你希望保住今天 ~20,000 的头部保留量，那要连带决定"把用了界定的那些工具的
   `max_result_chars` 抬到多少"—— 18,000 那一组在默认上限下会把引用行砍掉，不能只改一半。

## 8. 不因这个决定而停下的部分（我可以现在就做）

- **`artifact.read` 的宿主适配器**（args 模型 + 宿主 `ToolDefinition` + 测试）：三个落点都要它，
  测试可以跑在包自带的 `InMemoryArtifactStore` 上，**不进生产目录**（没有 store 就不注册，
  否则就是给模型一个永远读不到的引用）；
- **`ArtifactStore` 契约测试套件**：任何落点实现都要通过的那组判据（不可变、内容寻址、读回校验、
  同内容去重、只认自己发过的 id、跨项目/跨会话读不到、`durability` 如实回答）—— 作者拍完，
  实现只需插进这组测试；
- **双截断守卫（已落地）**：`tests/agent_runtime/test_c4_bounded_view_budget.py` —— 钉住"视图 + 引用行
  整条留在该工具的 `max_result_chars` 以内"，并**量出** 18,000/1,500 那一组装不下、16,000/1,500
  装得下（算术与 §6 的表格同源）；
- **保底用例**：把今天的形状（`test_the_host_truncates_head_only_while_the_package_keeps_head_and_tail`）
  留成切换前后的对照锚点，切换时它能一眼看出"保留量没缩水"。

---

# 决定与落地（作者 2026-10-17 拍定：**B 新表 + W1 执行时定形**）

下面这条是**已落地**的状态，与上面那页"待选"内容对照阅读：上面的候选分析保留，作为
"为什么不是 A/C、为什么不是 W2"的依据。

| 作者的决定 | 落地位置 |
| --- | --- |
| 新增 `agent_v2_tool_outputs`（B），同属现有项目库，纳入迁移/备份/恢复/删除 | `backend/agent_store_schema.py#create_tool_output_tables`；Agent schema **25 → 26**（`backend/schema_versions.py`） |
| **执行时先存完整原文，再生成有界结果**（W1） | `backend/agent_tools.py#_offloaded_tool_result`（两处执行路径都接上） |
| 引用必须持久、可读回、受项目与任务权限限制 | `backend/agent_runtime/tool_output_store.py#AgentToolOutputStore`（`PRIMARY KEY(project_id, session_id, artifact_id)` 就是隔离本身）+ `artifact.read` 已进生产目录 |
| `head=16_000、tail=1_500、max_chars=18_000`，最终长度含提示/元数据/引用 | `TOOL_OUTPUT_HEAD_CHARS/_TAIL_CHARS/_MAX_CHARS`；`bounded_view_for_result` 按工具自己的上限缩放并复量 |
| 原文不混入作者成果列表 | 独立表 ⇒ `list_artifacts` 结构上看不到它（用例断言为空） |
| 存储或读取失败明确报错 | 存不进去 ⇒ 退回 `payload_too_large`（不发读不回来的引用）；读不到 ⇒ `ToolArgsInvalid` 说清是哪个引用 |

落地时量到的两件事（都写进了用例）：

1. **视图必须整条落在该工具自己的上限里**。默认 20,000 的工具用 16,000+1,500 正好（视图 18,047、
   加结果外壳 18,449）；但待审提案那类工具上限只有 2,400，固定 18,000 会把**最后一行 `artifact_ref`**
   砍掉 —— 所以 `bounded_view_for_result` 按 `result_cap` 等比缩放，放不下就整条退回宿主原来的截断。
2. **原文存的是"这条结果的紧凑 JSON"**，不是裸文本 —— 那正是模型本来会读到的那一份；分步读回时
   逐字符与它比对（`test_tool_output_offload.py`）。

证据：`tests/agent_runtime/test_tool_output_offload.py` **6 passed**（超限定形 + 原文进表 +
成果列表为空 + 分步读完整份 + 跨会话读不到 + 会话删除级联消失 + 上限太小退回）、
`test_artifact_read_tool.py` **8 passed**、`test_artifact_store_contract.py` **7 passed**、
`test_c4_bounded_view_budget.py` **3 passed**、`test_tool_declaration_cache.py` 4 passed。

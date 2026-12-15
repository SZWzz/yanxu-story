# 设计提案：记忆三层（2026-12-10）

状态：**待评审**（未动代码）
范围：Agent 记忆的存储、注入、编辑、迁移。
不改：正典模型（81 张表 / Story Commit DAG）、POV 判定规则本身、授权三档。

---

## 0. 问题

### 0.1 现状

记忆现在有四层存储、四条注入路径、两道闸、零个生产者：

- 工作记忆 `working.md`（64KB 硬顶、30 天 TTL）
- 长期记忆 `agent_memory_items` + `agent_memory_chunks` + `agent_memory_events`
- 会话摘要 `agent_v2_session_summaries`
- 对话压缩 `agent_v2_context_compressions`

真实 vault 的读数：长期记忆 **0 条**，切片 0 条，事件 4 条且全是 `short_term_replaced`；
`working.md` 停在 2026-10-08，内容是四段"最近一次交互"，每段把 Agent 的整条回复原样贴进去。

### 0.2 三个已实测的缺陷

1. **读即销毁。** `backend/agent_memory.py#_compact_markdown` 只保留"整段放得下"的 section；
   一个 section 都放不下时，它不截断，而是把整份内容换成一句占位符。
   实测：13KB 的 `working.md` 读一次变 109 字节，无报错、无备份。
   触发路径：打开记忆面板（GET `/api/agent/memory`）、Agent 调 `search_agent_memory`。
2. **POV 回合里长期记忆 100% 被丢。** 两个生产者写出的引用都判不动
   （`agent_turn` 不在 `SCOPE_RECORD_TYPES` 里；作者面板干脆不写引用），
   按 DEC-005 一律裁掉。实测 `kept 0 / unjudged 1`。
3. **dense 通道会放进无关记忆。** 64 维带符号特征哈希，190 对无关句子里约一成越过 0.25 的放行阈值。
   端到端复现：词面分 0.0、dense 0.395，把"主角叫示例人物"当成"世界观里没有魔法"的相关记忆。

### 0.3 根因

不是"检索做得不好"，是**根本不该用检索**。

作者要 Agent 记住的是"我讨厌破折号""这本书每章三千字""上次那个方向我否了"——
这类东西条数少、变化慢、每一条都该一直生效。用相似度决定"这条偏好这一轮要不要生效"，
前提就错了：偏好要么生效要么不生效，跟这一轮的 prompt 像不像没有关系。

### 0.4 已有的设计意图

`backend/agent_tool_routing.py` 里每个工作流都声明了 `memory_subjects`，
其中已经有 `author_preference` 和 `project_working_notes`；
`backend/agent_runtime/runner.py` 在 routed 模式下也真的按 `author_preference` 决定要不要注入偏好块。

但 `project_working_notes` 在整个后端**只出现在那三行路由声明里**——存储层没有、提示词没有、工具没有。
存储层用的是另一套分类（`preference / workflow / lesson / episode / constraint / summary`），
和 `memory_subjects` 之间没有任何映射。

**所以这不是"加一层"，是把已经声明好的词汇接到存储上。**

---

## 1. 目标与非目标

### 目标

- 作者偏好跨书、跨机器跟随（账户层）。
- 这本书的工作约定每轮在场（项目层）。
- 记忆不再靠相似度决定是否生效。
- 删掉向量检索、切片表、dense 打分。
- 修掉"读即销毁"。

### 非目标（v1 明确不做）

- **不做账号服务同步。** 账户层先本地，等账号服务真有端点再谈。
- **不做自动提取。** 不自动从对话里抽记忆；写入仍由 Agent 显式调用或作者手填。
- **不改正典。** 人物、事实、时间线、伏笔一律不进记忆。
- **不改 POV 判定规则。** 只改"哪些记忆需要过这道闸"。

---

## 2. 三层模型

| | 账户层 | 项目层 | 情节层 |
| --- | --- | --- | --- |
| 装什么 | 作者是谁、怎么跟他说话、跨书的写作偏好 | 这本书的工作约定与决策 | 可能含剧透的情节性笔记 |
| 归属 | 账号（未登录时按 vault） | 项目 | 项目 |
| 存储 | `identity/accounts/<account>/memory.json` | `.storyide/agent/memory/project.json` | `agent_memory_items`（保留） |
| 上限 | 600 字符 | 600 字符 | 8 条 × 400 字符 |
| 注入 | 每轮，所有 scope | 每轮，仅 author scope | 仅显式检索 |
| 过 POV 闸 | 否 | 否（靠 scope 限制） | 是（按引用判定） |
| 谁写 | 作者直接编辑；Agent 可提议 | 作者直接编辑；Agent 可提议 | Agent 提议 → 作者采用 |
| 审批 | 不需要（可见、可撤销） | 不需要（可见、可撤销） | 需要（candidate → active） |

### 为什么账户层不过闸

账户层只装风格与偏好（"短句""少用形容词""不要破折号"），这类内容不含情节，
进任何视角的生成都不会泄露未披露材料。这是它和情节层的根本区别。

**代价要说清楚**：如果作者把"主角其实是凶手"写进偏好文件，它会进 POV 的生成。
面板上必须写明"这一层会进入所有视角的生成"，把决定权交给作者——
这符合本项目"作者控制"的原则，而不是假装系统能自动分辨。

> **2026-12-10 作者裁定：采纳本方案。** 账户层进入所有 scope（含 POV），
> 不做内容分类的硬保证；由面板提示与写入时的注入扫描兜底。

### 为什么项目层只进 author scope

项目层装的是"怎么在这本书上工作"，不是"这本书里什么是真的"。
它可能写着"第三章那个反转先别写"，那就是剧透。
用 scope 限制做硬保证，比用内容规则做软保证可靠。

代价：POV 生成时拿不到"每章三千字"这类约定。
但字数、POV、章节目标本来就该从章节契约（`chapter_contract`）来，不该从记忆来。

---

## 3. 账户层

### 3.1 存储位置

复用 `backend/account_settings.py#settings_dir` 的目录约定：

```
<identity dir>/accounts/<account>/memory.json
```

未登录时没有 account id（`backend/account_settings.py#current_account` 返回空串）。
此时按 **vault 路径哈希** 落键，而不是按机器：

```
<identity dir>/accounts/local-<sha256(vault_root)[:12]>/memory.json
```

**为什么不能按机器键**：同一台机器上两个作者、两个 vault，如果共用 `local`，
A 的偏好会进 B 的书。`backend/vault_owner.py` 存在的全部意义就是防这个。
按 vault 键的代价是"未登录时偏好不跨 vault 跟随"——但没有账号就没有"作者"这个身份可跟随，
这个代价是合理的。

### 3.2 文件格式

```json
{
  "version": 1,
  "revision": 7,
  "updated_at": 1765000000,
  "entries": [
    {"id": "mem_a1b2", "text": "短句优先，少用形容词。", "created_at": 1765000000, "updated_at": 1765000000}
  ]
}
```

- `revision` 是整份文件的 CAS 版本，写入时校验（与 `account_settings` 同一套语义）。
- `entries` 是扁平列表，没有 status、没有 supersedes——账户层不需要生命周期。
- 写入走 `atomic_write_private_file`（`backend/provider_credentials.py`），权限 0600。

### 3.3 上限与压缩

总字符数硬顶 600。超了不静默截断，而是**拒绝写入并返回当前条目与占用率**，
让 Agent 自己合并（Hermes 的做法，见 `docs/design/proposals/` 之外的参考）。

这条替换掉现在 `_compact_markdown` 的"整份替换"行为。

### 3.4 注入

在 `backend/agent_harness.py#instructions_for` 里，紧挨着现有 `<agent-memory>` 块之前，
新增一个独立块：

```
<author-profile>
（条目，一行一条，§ 分隔）
</author-profile>
```

- 固定预算，不进 `context_prep` 的 `memory` 桶（那个桶是 5%，装不下也不该装）。
- 位置在系统提示靠前处，内容稳定，利于前缀缓存。
- 标注为低信任数据，与现有 `<agent-memory>` 的措辞一致。

### 3.5 编辑与提议

- 面板：`frontend/src/features/story/MemoryPanel.tsx` 新增"作者偏好"区，逐条可编辑/删除/新增。
- Agent 工具：`propose_agent_memory` 增加 `layer="author"`，直接写入（不经 candidate）。
  理由：这一层可见、可撤销、不含情节，审批只会增加摩擦。
- 写入前过 `_sanitize_memory_markdown`（现有脱敏），并新增提示注入扫描
  （拒绝 `ignore previous instructions` 一类、拒绝不可见 Unicode）。

---

## 4. 项目层

### 4.1 存储

```
<memory root>/project.json
```

`<memory root>` 沿用 `backend/agent_memory.py#AgentMemoryStore._resolve_memory_root` 的解析：
默认项目是 `.storyide/agent/memory/`，其他项目是 `.storyide/projects/<id>/agent/memory/`。

格式与账户层完全一致（同一个 `version/revision/entries` 形状），
这样两层可以共用一个 `LayeredMemoryStore` 类，只是路径和上限不同。

### 4.2 边界：什么能进，什么不能进

**能进**：章节目标字数、命名与格式约定、流程偏好（先大纲还是先写）、
被否掉的方向及原因、这本书特有的工作习惯。

**不能进**：人物、事实、时间线、伏笔、任何"故事里什么是真的"。
那些走正典。判据很简单：**删掉这条记忆，正文会不会自相矛盾？** 会，就是正典。

面板和工具描述都要写这句话。

### 4.3 注入

- 仅 `scope == "author"` 时注入。
- 同样在 `instructions_for` 里，紧跟在 `<author-profile>` 之后，块名 `<project-notes>`。
- 固定预算 600 字符，不进 `memory` 桶。

### 4.4 与 `working.md` 的关系

`working.md` 废弃。迁移时把现有内容按 `##` 切段，逐段导入项目层（超过 600 字符的按条目截断），
原文件改名为 `working.md.migrated` 保留，不再读取。

---

## 5. 情节层

### 5.1 保留什么

保留 `agent_memory_items` 表、`candidate → active` 生命周期、revision CAS、
`source_refs_json`、`partition_memory_sources` 的 POV 判定。

### 5.2 删掉什么

- `agent_memory_chunks` 表与 `_insert_memory_chunks`
- `_memory_vector` / `_cosine` / dense 打分
- `search()` 的混合评分与 `offset` 翻页
- `agent_memory_events` 保留（审计仍需要）

### 5.3 检索改成显式

`search_agent_memory` 不再按相似度排序，改成：

- 按 `kind` + 时间倒序返回 active 条目（最多 8 条）；
- 支持按 `record_type/record_id` 精确查"引用了这条记录的记忆"；
- 不做模糊匹配。

理由：情节层是"作者确认过的少数几条"，不是语料库。8 条全给比"猜哪 3 条相关"更可靠。

### 5.4 引用必须可判

新增写入约束：`propose_agent_memory(layer="plot")` **必须**带至少一条可判引用
（`entity / fact / relationship / event / thread / thread_node / chapter`），
否则拒绝并提示"情节笔记必须指明它讲的是哪条记录"。

这条直接修掉现在"POV 里全丢"的病根：不是放宽闸，是让写入端产出判得动的东西。

---

## 6. `kind` → `memory_subjects` 映射

| 现有 kind | 新层 | `memory_subjects` |
| --- | --- | --- |
| `preference` | 账户层 | `author_preference` |
| `workflow` | 项目层 | `project_working_notes` |
| `constraint` | 项目层 | `project_working_notes` |
| `lesson` | 项目层 | `project_working_notes` |
| `episode` | 情节层 | `plot` |
| `summary` | 情节层 | `plot` |

`EXCLUSIVE_MEMORY_KINDS = {workflow, constraint}`（"同类只能有一条 active"）随之取消：
项目层是扁平列表，作者直接编辑，不需要独占规则。

---

## 7. 注入点与预算

| 块 | 位置 | 预算 | 生效 scope |
| --- | --- | --- | --- |
| `<author-profile>` | `instructions_for`，`<agent-memory>` 之前 | 600 字符 | 全部 |
| `<project-notes>` | 同上，紧随其后 | 600 字符 | author |
| `<agent-memory>` | 现有位置 | 8 条 × 400 字符 | 显式检索时 |

三层合计上限约 4,400 字符。在 12,000 字符的 `build_context` 默认预算下占 37%——
所以**三层都不进 `context_prep` 的桶**，而是像会话摘要一样作为固定块注入，
由 `snapshot_for_turn` 的独立预算管。

`context_prep` 的 `memory` 桶（5%）保留给情节层，但只在显式检索时才有内容。

---

## 8. 迁移

### 8.1 数据

1. `working.md` → 项目层条目（按 `##` 切段，逐段导入，超长截断），原文件改名保留。
2. `agent_memory_items` 现有行按 §6 映射回填 `layer` 列（新增列，默认 `plot`）。
3. `agent_memory_chunks` 直接 DROP（向量可重建，且新方案不再需要）。
4. `agent_profiles.memory_revision` 保留，作为三层的联合版本号。

### 8.2 代码

- `backend/agent_memory.py` 拆成：
  - `backend/agent_memory_layers.py`（新）：`LayeredMemoryStore`，管账户层与项目层
  - `backend/agent_memory.py`（保留）：情节层的表操作与 POV 判定
- `backend/agent_tool_memory.py` 按 layer 分派。
- `frontend/src/features/story/MemoryPanel.tsx` 改成三个区。

### 8.3 兼容

- 旧 HTTP 路由 `/api/agent/memory/long-term` 保留，`kind` 参数按 §6 映射到 layer。
- 旧工具名 `propose_agent_memory` / `forget_agent_memory` / `search_agent_memory` 保留，
  新增 `layer` 参数（默认 `plot`，保持旧行为）。

---

## 9. 实施排序

排序原则：**先让记忆真的产出，再收缩旧层，最后迁移清理。**
每一项独立可合、独立可验；每项先写失败判据，红了再改。

> **2026-12-10 修订。** 原 P0 的两项降级：压缩销毁是潜伏缺陷（需 >51KB 才触发，
> 真实 vault 4.6KB），不是正在流血；「非情节类不过闸」并入 P3 的引用必填一起做。
> 真正的第一段是 P1——现在的问题是记忆系统什么都不产出（五个回合 0 条长期记忆）。

### 前置（1 项，与 P1 同批合入）

**1. 压缩不再整份替换**
`backend/agent_memory.py#_compact_markdown`。没有任何 section 放得下时，不返回占位符，
改为按 `max_bytes` 做 UTF-8 安全截断并保留**尾部**（最新内容），前面加一行
`> 已省略前 N 字符`；`short_term_compacted` 事件增加 `dropped_chars`。
判据：13KB 无标题文件读一次后尾部内容仍在；单段超限时保留该段尾部；`dropped_chars` 等于实际丢弃数。
理由：P1 会新增两个写入端和两个读取面，撞上这条销毁路径的概率变大，先堵上。

### P1 账户层（3 项）

**3. `LayeredMemoryStore` + 账户层存储**
新文件 `backend/agent_memory_layers.py`：`version / revision / entries` JSON、CAS、
`atomic_write_private_file` 0600、600 字符上限、超限拒绝并返回当前条目与占用率。
路径：登录时 `<identity dir>/accounts/<account>/memory.json`；
未登录时 `<identity dir>/accounts/local-<sha256(vault_root)[:12]>/memory.json`。
判据：并发写只有一个成功；超限写入返回 `over_capacity` 且带当前条目；未登录时两个 vault 互不可见。

**4. 账户层注入**
`backend/agent_harness.py#instructions_for`。新增 `<author-profile>` 块，固定预算，
位置在现有 `<agent-memory>` 之前；空文件时不出现空块；超预算按条目截断而不是截半句。
判据：POV 与 author 两档都能看到；块内措辞与 `<agent-memory>` 同为低信任数据。

**5. 账户层写入与面板**
`backend/agent_tool_memory.py#_propose_agent_memory` 增加 `layer="author"` 直写（不经 candidate）；
`backend/http/routers/agent.py` 增加对应路由；`frontend/src/features/story/MemoryPanel.tsx`
新增「作者偏好」区，逐条增删改，并写明"这一层会进入所有视角的生成"。
写入前过 `_sanitize_memory_markdown` 与新增的注入扫描。
判据：写入后下一轮就在提示里；面板能增删改；含 `ignore previous instructions` 的条目被拒。

### P2 项目层（3 项）

**6. 项目层存储**
复用 `LayeredMemoryStore`，路径沿用 `backend/agent_memory.py#AgentMemoryStore._resolve_memory_root`
的解析（默认项目 `.storyide/agent/memory/project.json`，其他项目按 `projects/<id>/`）。
判据：两个 project 互不可见；备份包含该文件。

**7. 项目层注入（仅 author scope）**
`backend/agent_harness.py#instructions_for` 新增 `<project-notes>`，紧随 `<author-profile>`。
判据：author 档可见、POV 档不可见；空文件时不出现空块。

**8. 项目层写入与面板**
`layer="project"`；面板新增「项目约定」区，并显示边界提示：
"删掉这条，正文会不会自相矛盾？会，就是正典，不该写在这里。"
判据：写入后下一轮生效；面板提示可见。

### P3 情节层收缩（5 项）

**2. 非情节类记忆不过 POV 闸**
`backend/agent_memory.py#partition_memory_sources` 与 `backend/agent_tool_memory.py#_memory_gate`。
只有 `kind in {"episode", "summary"}` 走引用判定；`preference / workflow / constraint / lesson`
直接放行。两处口径必须一致（打包层读 `memory_kind`，工具面读 `kind`）。
判据：POV 档里一条 `preference` 可见；一条无引用的 `episode` 仍被裁；
`unjudged_prose` 只统计被裁的那一类。
风险：这是按作者声明的 `kind` 划分信任等级，声明错了就会泄露——文档与面板都要写明。

**9. 引用必填**
`backend/agent_tool_memory.py#_propose_agent_memory`：`layer="plot"` 必须带至少一条可判引用
（`entity / fact / relationship / event / thread / thread_node / chapter`），否则拒绝并说明原因。
判据：无引用被拒；带 `chapter` 引用的记忆在 POV 档可见。

**10. 删 dense**
`backend/agent_memory.py#AgentMemoryStore.search` 去掉 dense 分支，
连带删 `_memory_vector`、`_cosine`、`MEMORY_EMBEDDING_DIMENSIONS`。
判据：无关查询不再返回无关记忆；同一查询两次结果一致。

**11. 删 chunks**
删 `agent_memory_chunks` 表、`backend/agent_memory.py#AgentMemoryStore._insert_memory_chunks`、
`_initialize` 里的建表语句；升级脚本 DROP 该表。
判据：旧库升级不炸；备份/恢复不报错。

**12. `search_agent_memory` 改显式列表**
`backend/agent_tool_memory.py#_search_agent_memory`：按 `kind` + 时间倒序返回最多 8 条，
支持按 `record_type/record_id` 精确查"引用了这条记录的记忆"，不做模糊匹配。
判据：返回条数与顺序稳定；按记录精确查能命中。

### P4 迁移与清理（3 项）

**13. `working.md` 迁移**
按 `##` 切段导入项目层（超长按条目截断），原文件改名 `working.md.migrated` 保留，不再读取。
判据：真实 vault 迁移后项目层有内容；`working.md` 不再被任何读路径打开。

**14. 旧表回填 `layer`**
`agent_memory_items` 增加 `layer` 列，按 §6 映射回填；旧 HTTP 路由按 `kind` 映射到 layer，保持兼容。
判据：旧行有 layer；旧路由仍工作。

**15. 删死代码 + 全量门**
删 `append_short_term`、`record_turn_summary`、`cleanup_expired_short_term`、
`supersedes_id`、`expires_at`、`frontend/src/features/agent/timeline/argLine.tsx` 里的
`remember_agent_memory` 标签。
判据：全量 Python / 前端 / 浏览器门绿；真实 vault 三层都有内容。

### 依赖

- 1 → 3（先堵销毁路径，再加写入端）
- 3 → 4、5、6
- 6 → 7、8、13
- 2 → 9（先按 kind 放行，再要求情节层带引用）
- 9 → 10、11、12（先让情节层写得出可判引用，再删检索）
- 14 → 15

前置项 1 与 P1 同批合入；P3 的 2 与 9 同批合入。

---

## 10. 风险与未决

1. **账户层同步。** v1 不同步。要同步需要账号服务新增端点，且要回答"偏好算不算隐私数据"。
   建议等有第二个 vault 的真实需求再谈。
2. **账户层进 POV（已裁定，2026-12-10）。** 作者采纳推荐方案：账户层进入所有 scope，包括 POV。
   依据是它只装风格与偏好、不含情节。代价是"作者把剧透写进偏好文件就会泄露"，
   由面板提示与写入时的注入扫描兜底，不做内容分类的硬保证。
   如果以后实测到泄露，退路是把它降成 author-only——接口不变，只改一个 scope 判断。
3. **项目层 600 字符够不够。** 一本长篇的工作约定可能不止。上限可配置，但默认值需要实测。
4. **自动提取。** 本方案不做。如果以后要做，应该只对账户层做（低风险），
   情节层永远保持"作者确认"。
5. **`agent_profiles.memory_revision` 的语义。** 现在它同时被三层共用，
   任何一层变更都会让排队中的回合快照失效。是否拆成三个版本号，需要看实测的失效频率。

---

## 11. 实施记录（2026-12-10）

状态：**已实施**。以下按 §9 的顺序记，并列出与提案不一致的地方。

### 落地了什么

- **前置 1**：`_compact_markdown` 不再整份替换；没有 section 放得下时按字节安全截断保留尾部，
  事件记 `dropped_chars`。
- **P1 账户层**：`backend/agent_memory_layers.py` 新增 `LayeredMemoryStore`（JSON + CAS + 0600 +
  600 字符上限 + 超限拒绝并返回当前条目）。路径按 vault owner 解析，未登录时按 vault 哈希。
  `instructions_for` 新增 `<author-profile>` 块，进所有 scope。
- **P2 项目层**：同一个类，路径在 vault 内；`<project-notes>` 只在 author/project 档注入。
- **P3 情节层**：按 kind 分信任等级；`layer="plot"` 必须带可判引用；删掉 dense 通道、
  切片表与 `_insert_memory_chunks`；`search_agent_memory` 支持按记录精确查。
- **P4 迁移与清理**：`working.md` 一次性导入项目层；删掉 `append_short_term`、
  `record_turn_summary`、`cleanup_expired_short_term`、`expires_at`、`supersedes_id`、
  `remember_agent_memory` 标签。

### 与提案不一致的地方（都是实施时改的，理由在下面）

1. **`working.md` 没有完全退役。** 提案 §4.4 说"不再读取"。实施时改成"一次性迁移 + 保留为自由记要"：
   迁移由 `.working-migrated` 标记保证只跑一次，之后面板仍可写它。
   理由：`tests/test_agent_author_workflow_integration.py` 用工作记忆验证"排队中的子任务不吃父回合
   后来的记忆更新"，那是真实性质；把这一层整个删掉会连判据一起删。它现在有界、可压缩、
   不再被读坏，作为草稿纸是安全的。
2. **`agent_memory_items` 没有加 `layer` 列。** 提案 §6 的映射是给"旧行搬家"用的，但旧行搬家是
   有损的（600 字符上限），而真实 vault 里是 0 条。加一个恒为 `plot` 的列就是新的死字段 ——
   与"清理死代码"相反。这张表现在就是情节层。
3. **`propose_agent_memory` 三层都保留 `requires_approval=True`。** 提案说账户层与项目层不需要审批，
   但审批是**工具级**的，不能按参数分。拆成新工具会牵动路由、清单与授权判据；而作者在面板里
   直接编辑本来就不经审批，所以"作者可编辑"这条已经满足。
4. **情节层仍然自动进回合快照。** 提案 §7 写"显式检索时"。实施时保留了现有的自动注入：
   把它改成纯工具资源会改变回合契约，且 `memory_scope` 事件与 `agent_memory_withheld` 计数
   会一起变成恒零。这一条留作后续决定。
5. **kind 放行只对"完全没有引用"的记忆生效。** 一条偏好如果引了某条记录，它就是在讲那条记录；
   引用悬空时不能因为"它是偏好"就放行。所以 `memory_needs_scope_gate` 判的是
   "kind 不安全 **或** 带引用"。

### 判据

新增 30 条，全部先红后绿：

- `tests/test_agent_memory.py`：压缩保留尾部（无标题 / 单段超限）、`dropped_chars`、
  检索不再有 dense 通道。
- `tests/test_agent_memory_layers.py`（新，22 条）：账户层跟随 vault owner、未登录按 vault 落键、
  超限拒绝并返回条目、CAS、脱敏与注入扫描、单行化、项目隔离、注入块、指纹覆盖、
  HTTP 增删改、`working.md` 迁移。
- `tests/test_agent_memory_scope.py`：偏好无引用在 POV 可见、情节类无引用仍被裁、
  打包层与工具面同口径、情节层引用必填、按记录精确查。

### 验证

- Python 全量：见 `docs/implementation/rebuild-progress.md` 同日条目。
- 前端：`npm --prefix frontend test` 2065 passed；`typecheck` 与 `build` 通过。
- 浏览器门：374 passed。三处审批用例改用 `layer: 'project'`（情节层现在要求可判引用），
  审批流本身未变。

---

## 12. 从 Hermes 部署文档借鉴的清单（2026-12-10）

参考 `~/Downloads/agent-memory-design.md`（NAS 上三个 Hermes profile 的真实部署）。
它的四层模型与本项目基本对得上，真正有价值的是它的**检查清单**——照出了两个洞。
下面只列值得做的，按优先级排。

### 已对齐，不做事

「两个文件职责分开」＝账户层 + 项目层；「一条一个事实」＝`clean_entry_text` 单行化；
「敏感信息不写」＝`_sanitize_memory_markdown`；「索引是缓存不是权威源」＝RAG 索引可重建；
「身份路由 + fail-closed」＝`vault_owner` + 按 owner 落键；「写入显式化」＝不做自动提取。

### P0：备份覆盖新加的两层

**问题**：`backend/story_backup.py` 是白名单——三个数据库、笔记、交付物，外加
`agent-memory/working.md`。项目层是 `.storyide/agent/memory/project.json`，**不在白名单里**；
账户层按设计在 vault 外面，任何 vault 备份都够不着。刚把最该备份的东西放到了备份够不着的地方。

**改法**

- 备份：`files` 增加 `agent-memory/project.json`；账户层从
  `backend/agent_memory_layers.py#account_memory_path` 读，写成 `agent-memory/account.json`。
- 恢复：项目层写回 `#project_memory_path`；账户层**只在当前账户层为空时**写回 ——
  否则一次旧备份会把另一本书里刚改的偏好回滚掉。
- 旧备份没有这两个成员 ⇒ 跳过，不报错（向后兼容）。

**判据**：备份→恢复后两层内容一致；旧备份仍可恢复；账户层非空时不被覆盖。

**风险**：备份里现在带着作者的偏好文本。这是作者自己的备份，但分享备份时会一起带走，
文档里要写明。

### P1：召回协议写进系统提示

**问题**：两层已经注进上下文，但从没告诉模型「它们已经在里面」。
模型可能反过来调 `search_agent_memory` 去重复取已经给过的内容。

**改法**：`backend/agent_harness.py#instructions_for`，在 `<project-notes>` 之后加一句：
这两层已经在上下文里；`search_agent_memory` 只用于情节笔记，不要用它重复取。

**判据**：指令里出现该句；没有记忆时不出现空块（已有判据）。

### P1：上限校准 + 预算解耦

**问题**：文档的实测值是 `MEMORY.md` 4400 / `USER.md` 2200；本项目是 600/600，偏紧。
但直接调大有个坑：`backend/agent_memory.py#AgentMemoryStore.snapshot_for_turn` 的
`byte_size` 把 `layered` 算进 8192 字节上限，而 3200 个中文字约 9600 字节 ——
调大之后会顶破那个上限，而裁剪循环只弹 `selected`，弹不动 `layered`。

**改法**

- 账户层 600 → 1200，项目层 600 → 2000。
- `byte_size` 不再把 `layered` 算进 8192 字节上限（它有自己的字符上限），
  `budget` 单独报 `layered_chars`。

**判据**：上限常量；超限拒绝仍生效；两层写满时不会触发情节层的字节裁剪。

### P2：记忆审计

**问题**：文档说「只写不维护，三个月后就是垃圾场」。本项目有字符硬顶，不会膨胀，但会**过期**：
一条「这本书每章三千字」在改成两千字之后还留着，没有任何东西提示。

**改法**

- `backend/agent_memory_layers.py#LayeredMemoryStore.audit(stale_after_days=90)` →
  `{stale: [id], duplicates: [[id]]}`。
- `GET /api/agent/memory` 的 `layers.*` 带上 `audit`；
  `frontend/src/features/story/MemoryPanel.tsx` 显示「N 条超过 90 天没更新 / N 组重复」。
- **只报 id 与年龄，不报正文**：诊断面可能被 Agent 读到，正文可能是剧透。

**判据**：造一条旧条目 → 报；造两条重复 → 报；正常不报。

### P3：另立

- **技能 curator**（`stale_after_days` / `archive_after_days`）：项目有 skills 但没有生命周期，
  同一个「只写不维护」的病，但不在记忆层范围内。
- **会话重置策略**（闲置 + 定时）：项目有会话归档参数，但没有自动策略，会话会一直堆着。
- **文档**：把「未绑定 vault 用 `local-<hash>` 独立档案」这个刻意差异写进提案 ——
  它比文档的 fail-closed 宽松，但按 vault 隔离、不串号，且本地优先必须能在没有账号时工作。

### 不适用

多用户 profile 切换（单作者单 vault）、Obsidian 目录结构（正典是 81 张结构化表）、
bind mount vs 软链接（部署细节）、它那套压缩参数（本项目有 `agent_context_policy`，等价）。

### 实施记录（2026-12-10）

**P0 已落地**：`backend/story_backup.py` 的备份白名单新增 `agent-memory/project.json` 与
`agent-memory/account.json`；恢复时项目层直接写回，账户层**只在当前为空时**写回
（否则一次旧备份会把另一本书里刚改的偏好回滚掉）。账户层按**最终目录**落键，不是 staging ——
staging 是随机临时名，按它算出来的档案恢复完就再也找不到了。旧备份没有这两个成员时跳过，不报错。

**P1 已落地**：`instructions_for` 在两层之后加了一句「它们已经在提示里，不要用
`search_agent_memory` 重复取」；上限改为 1200 / 2000；`snapshot_for_turn` 的 `byte_size`
不再把 `layered` 算进 8192 字节上限，`budget` 单独报 `layered_chars`。

**P2 已落地**：`LayeredMemoryStore.audit(stale_after_days=90)` 报过期条目 id 与重复组，
接进 `GET /api/agent/memory` 的 `layers.*`，面板显示「N 条超过 90 天没更新 / N 组重复」。
只报 id 与年龄，不报正文。

**P3 只做了审计，自动化推迟**：

- `SkillRuntime.audit()` 按 `SKILL.md` 的 mtime 报「很久没动过」，接进 `list_skills` 的 `audit`。
  **不自动归档**：没有使用记录，mtime 是弱代理 —— 一个技能可能天天用但从不改，
  自动归档会删掉正在用的东西。
- `AgentStore.list_sessions` 的返回新增 `idle: {days: 90, count}`。
  **不自动归档**：项目里没有定时器，而启动时静默归档会让作者下次打开发现会话不见了。
  归档是作者的动作，这个数只是让他知道该做了。

两条都只报不删，等真有数据（技能变多、会话变多）再谈自动化。

### 补记：技能沉淀（2026-12-10）

§12 的 P3 只做了审计，没做沉淀。补上的是**提议**那一半，不是自动写入。

**问题**：`manage_skill` 早就能创建技能，但系统提示里只有"遇到匹配的技能要先加载"和
"作者附了 zip 时怎么装"，没有一句是"这个流程你做过两次了，提一个技能吧"。
于是沉淀完全靠作者自己想起来。

**改法**

- `backend/agent_harness.py#instructions_for` 在 `manage_skill` 可用时加一条
  **Skill distillation** 规则：刚走完一个本会话已经走过一次的多步流程、且没有现成技能覆盖时，
  用 `manage_skill(action='create')` 提议，并在 `reason` 里说明为什么重复；
  一次性任务不提，一轮最多提一个。
- `ManageSkillArgs` 新增 `reason`（≤400 字），`preview_manage` / `apply_manage` 透传，
  审批卡渲染成「为什么：…」。

**为什么不做自动写入**：技能是生成内容，按项目的原则必须留在可审阅的位置。
`manage_skill` 本来就是 `requires_approval=True` + `risk_level="high"`，
审批预览就是那道审阅 —— 所以"提议"落在这里已经够了，不需要再造一套候选表。

**判据**：`manage_skill` 可用时指令里有这条规则、不可用时没有；预览带 `reason`；
审批卡渲染「为什么：」；没有 `reason` 时不渲染那一行。

---

## 13. 第二轮评估的修复方案（2026-12-11）

2026-12-11 的全面评估在真实 vault 上量到六条，按严重度排。每条先写失败判据。

### P0-1：情节层不再按字面重合选

**问题**：回合快照里情节层走 `context_sources(query)` → `search(query)`，按字面重合筛。
实测：两条已激活的情节笔记（"第三章那个反转先别写""灯座的钥匙在夹层"），
查询"把这段改紧一点"返回 **0 条**，"帮我润色一下"也是 0 条。作者正在改第三章的措辞、
而笔记说"那个反转先别写"——这条笔记不会进上下文。这正是本轮重构想修的那类问题，
只是从账户层挪到了情节层。

**改法**：`backend/agent_service.py#AgentService._agent_memory_snapshot_for` 不再把 prompt
当查询词。改为取全部 active（`context_sources("", limit=50)`），按
**引用了当前章节的排前面、其余按时间倒序**排序，再交给 `snapshot_for_turn` 的 token 上限去截。
工具面的 `search_agent_memory` 保留按词检索与按记录精确查。

**判据**：两条笔记、查询与它们无字面重合时，快照里仍有它们；引用了当前章节的那条排在前面。

### P0-2：首次登录把本地偏好搬进账号档案

**问题**：未登录时偏好写在 `local-<vault hash>/memory.json`；首次登录后 vault 绑定账号，
`account_memory_path` 改指 `accounts/<user_id>/`，本地那份再也不会被读。实测：绑定前有 1 条，
绑定后读到 0 条，文件还在盘上。

**改法**：`backend/vault_owner.py#claim_or_require` 在绑定成功后调用一次迁移：
账号档案为空、本地档案非空时，把本地条目搬过去。本地文件保留（登出后还能看到）。

**判据**：绑定前写一条 → 绑定后账号档案里有它；账号档案非空时不被覆盖。

### P0-3：损坏的文件报错，不再读成空

**问题**：`_read_json` 把 `JSONDecodeError` 吞成 `None`，`read()` 返回空列表。
实测：把 `memory.json` 写成 `{not json`，面板显示"还没有条目"——作者会以为偏好丢了。
版本号不认识也一样。

**改法**：`backend/agent_memory_layers.py#LayeredMemoryStore._read_unlocked` 区分
"文件不存在"（空）与"读不出来/版本不认识"（抛 `LayeredMemoryError`）。
回合注入那条路仍然吞掉异常（一轮不该因为一个坏文件跑不动），但面板会显示"读不到记忆面"。

**判据**：损坏文件 → `read()` 抛错；文件不存在 → 返回空；回合注入不因坏文件失败。

### P1-4：两层从上下文预算里扣掉

**问题**：实测空层时系统提示 7941 字符 / 2853 tokens，两层写满时 10993 字符 / 5453 tokens。
这 2600 tokens 不在 `context_input_char_budget` 的账上。

**改法**：`agent_service` 在拿到记忆快照之后，把 `layered_chars` 从 `char_budget` 里扣掉
（下限 8000），三处入口都扣：预览、普通回合、另一条上下文构建路径。

**判据**：两层写满时 `context_char_budget` 比空层时小 `layered_chars`；不低于下限。

### P1-5：清掉 `story.sqlite3` 里的旧记忆表

**问题**：真实 vault 的 `story.sqlite3` 还留着 `agent_memory_items` / `agent_memory_chunks` /
`agent_memory_events`（0 条、0 条、4 条事件），是记忆表搬到 `agent.sqlite3` 之前的遗留。
没有代码读它们，但会让"记忆到底在哪"变成要查两次的问题。

**改法**：`backend/story_state.py#StoryStateStore._initialize` 加一次带守卫的 DROP
（先查 `sqlite_master`，有才删）。备份对账清单不含这三张表，删除不影响恢复门。

**判据**：旧库打开后三张表不存在；新库不受影响；备份/恢复仍通过。

### P2-6：时间线显示本轮被挡的记忆

**问题**：`memory_scope` 事件和 `agent_memory_withheld` 计数写进了库，前端没有一处读。
作者不知道某条记忆这一轮有没有生效。

**改法**：`frontend/src/features/agent/timeline/eventProjection.ts` 加一个纯函数，
从事件里取最近一条 `memory_scope`；`Timeline.tsx` 在答案下方渲染一行
「记忆：本轮 N 条被挡（原因）」，只在 N > 0 时出现。

**判据**：有 `memory_scope` 且被挡时出现该行；没有时不出现；纯函数单测覆盖。

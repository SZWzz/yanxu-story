# 手写规则条目身份稳定 · Plan A（后端身份）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. 若作者明确要求并行代理，再使用 superpowers:subagent-driven-development。Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 为世界、人物、关系、事实、故事线建立认领感知的同步：身份优先于位置，歧义时停止写入，成功应用的条目输出真实记录 ID，供 Plan B 补 marker。

**Architecture:** `backend/story_entry_identity.py` 只做分配；`backend/story_record_markdown.py` 先完成文档模块预检，再执行明确允许的分配，最后独立检查清场条件。同步产出成功应用回执，不以“算法认领成功”代替“数据库写入成功”。Plan B 负责 promotion 落盘、持久回执与编辑器接线。

**Tech Stack:** Python 3.12 标准库、既有 SQLite StoryStateStore、pytest；不新增运行时依赖。

**状态：** 修订计划，未实施。原设计依据为 [稳定身份设计](../specs/2026-10-03-handwritten-rule-entry-identity-design.md)。本修订纠正原计划的安全阀接入与验收缺口；下文列出的设计差异不代表作者已经裁定新的产品语义。

## 0. 范围、设计差异与开工门

A 与 [Plan B](2026-10-03-handwritten-rule-entry-identity-plan-b.md) 是两个连续阶段。A 的身份认领不能代替 B 的显式身份；A 单独完成时不得宣称“手写条目稳定身份整体交付”。

### 0.1 删除与剪切中间态必须先裁定

原设计同时要求“删除条目立即清场”和“剪下先保存、再粘回仍保留 ID 与附件”。现有 `backend/story_record_markdown.py#remove_stale_record` 会删除关系/事实并摘除故事线引用；`backend/story_entities_repository.py#delete_entity` 是物理删除。这两个要求无法由匹配算法同时满足，补 marker 也不能恢复已经清除的数据。

| 作者可选择的语义 | 实施边界与验收 |
| --- | --- |
| 保持立即删除，稳定搬移限于同一次保存 | 不新增 schema；完整段落含 marker 的一次保存内搬移必须保留 ID。剪下保存后再粘回按删除后新增/未知 marker 处理，必须提示原关联无法自动恢复 |
| 保留跨保存剪切恢复（**2026-10-03 作者已选此项**） | 先另行确认可恢复删除设计，覆盖 tombstone、原 ID、附件、关系/事实、认知/披露、档案、世界归属、故事线成员、备份/项目删除、恢复冲突与保留期限；未完成该设计与验收前不得物理清场 |

- [x] 实施前向作者确认以上一项，并将原设计 §2、§4.2、§6 的承诺同步修订。记录到 `docs/DEVELOPMENT.md`，不能由实施者把技术建议当作作者决定。 —— 2026-10-03 作者裁定"**保留跨保存"剪下再粘回"的恢复能力**"；原设计 §2 第 2 条目标、§3 决策表、§4.2（含标题）、§6 测试计划第 3 条、§7 落地顺序已同步改写成已裁定口径，并新增 [可恢复删除设计](../specs/2026-10-03-recoverable-entry-deletion-design.md)；DEV 记录 `DEV-20261003-022`。
- [x] 若尚未裁定，可完成分配器与非破坏性接入的红绿验证；清场任务、删除验收和 A 的完整交付保持未完成。 —— 已裁定，本项不再适用；分配器与两趟接入的红绿验证在 Task 2/3 已完成，**删除验收按已选语义改为可恢复删除验收**（Task 4 Step 1 的第二句）。
- [x] **Task 4 Step 1 第二句：跨保存恢复已选定，先完成独立恢复设计与实现验收。** —— 设计见 [可恢复删除设计](../specs/2026-10-03-recoverable-entry-deletion-design.md)；**实现验收未完成前，本计划不得直接调用物理删除来代替**（`remove_stale_record` / `delete_entity` 的调用点保持现状，只产出候选）。
- [ ] 不通过 debounce、进程内缓存或“等几秒”冒充可恢复删除。重启和显式 Ctrl+S 同样受此语义约束。

### 0.2 歧义冻结口径

本修订采用保守的**文档模块冻结**：world/entities/relations/threads 中任一模块出现身份歧义时，该模块本轮不更新、不创建、不删除、不 promotion。`relations` 模块里的关系与事实一起冻结。其余无依赖的模块可继续；实体模块未完成或出现歧义时，依赖其名称解析的关系/事实/故事线不得使用旧索引猜测新正文，应返回 `blocked_dependency`。

这比原设计 §4.6 的“候选冻结、其余照常”更严格；修订设计时需明确记下该差异。执行计划必须保持同一口径，不再同时出现“整个模块冻结”和“已认领条目照常写入”。

## Global Constraints

- 拆分重构必须先入库。执行前检查 `git status --short -- backend/story_record_markdown.py backend/story_rule_documents.py backend/story_knowledge.py`；相关模块仍为 `??` 时不能实施接入。不得替其他会话暂存或提交 WIP。
- 解释器：Windows `.venv\Scripts\python.exe`；POSIX `.venv/bin/python`。本文命令按 Windows 写。
- 生产代码按聚焦失败测试 → 确认失败原因 → 最小实现 → 相关回归执行。不能以 `ModuleNotFoundError` 的纯函数红测代替现有同步路径的行为红测。
- 每个任务结束更新 `docs/DEVELOPMENT.md`；不再向已归档的 `docs/implementation/rebuild-progress.md` 追加进度。
- 所有查询与写入限定当前 `project_id`；marker 不能授权跨项目记录访问。
- `_sync_write` 继续只拥有 `story_rule_source` 那一格，不覆盖作者其他 metadata 或关联表。
- 本计划不新增规则文档写入。需注意：现有清场函数本来会写关联的生成块，因此“promotion 只算不写”不等于“整个同步函数完全只读”。Task 4 必须验证 Agent 读入口不触发文件清场；不能在文档中作不成立的只读承诺。
- marked 改名、复制块独立身份、现有关系类型/世界归属/人物档案同步、CAS 和 GOLDEN 必须回归。不要移除坏形状/歧义护栏来凑绿。
- 阶段提交只包含本任务差异。已存在的同文件 WIP 需要逐 hunk 检查；禁止整文件暂存混入他人改动。是否提交/推送按作者的交付授权执行，本计划修订本身不执行提交。
- 真实 Provider canary 不在本任务授权范围。

## 1. 统一接口与分配不变量

### 1.1 分配器类型

以下是 Task 1 要落地的接口，不是已经存在的生产符号。

```python
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

Row = Mapping[str, Any]
NaturalKey = Callable[[Row], Any]

@dataclass(frozen=True)
class EntryDecision:
    # 值始终是 records 列表下标；不得有的地方按 Mapping、有的地方按 int。
    matched: dict[int, int] = field(default_factory=dict)
    created: list[int] = field(default_factory=list)
    stale: list[int] = field(default_factory=list)
    needs_decision: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

@dataclass(frozen=True)
class AppliedRuleEntry:
    entry_index: int
    record_type: str
    record_id: str
    action: str  # created / updated / unchanged

```

分配函数签名：`assign_entries_to_records(entries: Sequence[Row], records: Sequence[Row], *, owned_record_ids: frozenset[str], record_type: str, stored_key: Callable[[Row], str], entry_natural_key: NaturalKey, record_natural_key: NaturalKey) -> EntryDecision`。Task 1 按下面完整趟次实现，不把接口声明当成可执行实现。

`records` 是当前项目中对应 record_type 的完整快照，同一份列表用于分配和执行。`owned_record_ids` 是 `source_belongs_to` 确认属于该文档的记录：自然键兼容匹配和清场只允许作用于这些记录；显式 marker 在整个当前项目快照里找记录，不能因为 source metadata 缺失就新建第二条。

### 1.2 趟次与拒绝条件

1. 先检查 marker 类型、重复认领与来源键。原块只有 `source_entry_key == '<type>:<id>'` 才能按 marker ID 认领；带 `:copy:N` 的块不许抢原记录。world/entities 使用同一项目 entity 快照，协调器在任何模块写入前检查跨文件重复认领；同一真实记录不能在两个文档里各被认领一次。
2. 复制块用唯一完整 `:copy:N` source key 认领已有副本；副本改名不能退回标题匹配。没有已有副本的新复制块进入明确创建集合，不能借同名猜原记录。
3. marker 指向当前项目不存在的记录，或 marker 与目标 record_type 不符，返回 `needs_decision`；不按名字/位置偷换身份。跨项目 ID 的回执只说“当前项目无对应记录”，不泄露另一项目数据。
4. 剩余无 marker 的条目与 owned records 按自然键唯一匹配，必须早于位置匹配。
5. 无 marker 的重名存量按文档序与解析出的**数值位置**确定性配对，并报 warning；不要对 `:2`、`:10` 做字符串字典序。该兼容策略只保证不无故再造记录，不声称能判断两个同名人的真实身份。删除重名副本后剩余身份无法证明时交裁决。
6. 干净的一对一改名：恰好一个剩余有效条目、一个名字已从全文消失的剩余 owned record，完整位置键相同且不是复制块，才允许认领。缺省空键不许命中。此策略是无 marker 的兼容规则，不能证明“同位置删旧建新”与改名的区别。
7. 其余同时出现“旧自然键消失”和“需要新建条目”的形态交裁决；有裁决时 `created`、`stale` 清空，调用方连 `matched` 都不能执行。
8. 未被认领的条目才能创建；未被认领的 owned records 才能进入清场候选。源 metadata 不全的存量记录只报审查 warning，不能清场。

实体自然键为 `(canonical_kind, name)`；世界规则先走 `_world_rule_entity`。故事线为 `('thread', title)`。关系为 `(canonical_relation_type, endpoints)`，对称类型端点排序；事实为 `(subject_id, normalized_predicate, object_entity_id, object_value)`，不把实体 ID 和文字值合并成同一个键。

关系/事实端点和类型预解析必须在捕获 `StoryStateError` 的边界内完成。解析不出端点、重名/别名歧义和不合法类型都形成有界错误，不能把 `None` 塞进普通配对后继续清场。

### 1.3 执行门与成功回执

Task 2 接入时按下面的控制流实现；`prepared` 是该模块已完成的字段/引用预检结果，类型由该任务定义。

```python
def apply_document_decision(
    module, entries, records, decision, prepared, *, result, view,
    report_module_blocked, apply_prepared_entry,
    module_has_application_error, can_reconcile, reconcile_stale_candidates,
):
    if decision.needs_decision or prepared.errors:
        report_module_blocked(module, decision, prepared, result)
        # 在调用任何 process_*、清场或 promotion 前退出该模块。
        return []

    applied_entries = []
    allowed = set(decision.matched) | set(decision.created)
    for entry_index, entry in enumerate(entries):
        if entry_index not in allowed:
            continue
        existing_index = decision.matched.get(entry_index)
        existing = records[existing_index] if existing_index is not None else None
        applied = apply_prepared_entry(
            prepared.entries[entry_index], existing=existing, entry_index=entry_index
        )
        if applied is not None:
            applied_entries.append(applied)

    # can_reconcile 必须在执行后的 skipped/errors 已知时再检查。
    if not module_has_application_error(module, result) and can_reconcile(
        module, result=result, view=view
    ):
        reconcile_stale_candidates(decision.stale, records, result=result)
    return applied_entries
```

这段代码是模块执行门的可运行控制流，调用方提供绑定当前 store/module 的回调。`report_module_blocked`、`apply_prepared_entry`、`module_has_application_error`、`reconcile_stale_candidates` 是 Task 2/4 的新协调操作，不向 facade 扩大公开面。禁止保留原计划“遍历所有条目，没 matched 就 create”的接法。

调用 `process_entity` / `process_relationship` / `process_fact` 时通过专用哨兵区分两种情况：未传分配参数继续既有查表；明确传 `None` 表示算法批准新建，不能再做一次独立查表。各处理器返回真实写入成功的记录 ID；返回失败时不得填 promotion 回执。故事线分支同样返回创建得到的 ID。

结果新增内部字段：

```python
result['applied_entries'] = {
    # 关系与事实分别编号，不能在共用文件里覆盖同一个局部下标。
    'entities': [
        {'entry_index': 0, 'record_type': 'entity',
         'record_id': 'ent_a', 'action': 'created'}
    ],
    'relationships': [], 'facts': [], 'world': [], 'threads': [],
}
result['needs_decision'] = []
```

`applied_entries` 是内部计划输入；公开 DTO 只暴露有界的状态/候选，不外发整个数据库 row、metadata、附件或 Provider 信息。候选上限每模块 50 条，每个可读字段 500 字符，整个公开 `story_sync` 上限 64 KiB UTF-8，超限带 `truncated=true`；不得截掉状态码或必要版本字段。

每模块公开状态区分 `synced`、`needs_author_decision`、`blocked_dependency`、`invalid`、`partial`。顶层有裁决时返回 `needs_author_decision` 并保留各模块实际计数；其他模块已经改变不能掩盖裁决。实际应用错误返回 partial；文件副作用未知返回 outcome_unknown，优先于 synced/裁决。`needs_decision` 的候选仅投影 ID、可读名字/摘要、来源键、候选行号及 reason，不能直接序列化 EntryDecision 中的 records。

## 2. File Structure

| 文件 | 责任 |
| --- | --- |
| `backend/story_entry_identity.py`（新增） | EntryDecision、AppliedRuleEntry、纯分配函数 |
| `backend/story_record_markdown.py`（修改） | 模块预检、明确分配应用、真实写入回执、清场后置门 |
| `tests/story_identity_fixtures.py`（新增） | 临时 vault、LF 文档构造、按 ID 读取与附件/引用夹具 |
| `tests/test_story_entry_identity.py`（新增） | 趟次、复制身份、歧义、数值顺序、跨项目 marker 单元用例 |
| `tests/test_story_rule_identity_sync.py`（新增） | 真 parser/store 集成、执行门、关联保留、幂等 |
| `tests/test_story_rule_sync_projection.py`（现有） | 无顺序变化基线的投影审查 |
| `tests/test_story_knowledge_split_contract.py`（现有） | 保留既有 facade surface 与 owner 边界 |
| `docs/DEVELOPMENT.md`（现有） | 实际结果、环境阻塞、产品决定与提交状态 |

## 3. 实施任务

### Task 1: 纯分配器与真正覆盖边界的单测

**Interfaces:** 输入 §1.1 的 records 快照与 owned 集合；输出 EntryDecision。所有索引都是 int。复制块显式来源匹配先于自然键；未知 marker 冻结模块。

- [ ] **Step 1: 新建聚焦失败测试。** 夹具集中定义 position key，不用字典按 name 合并重复记录。

```python
from backend.story_entry_identity import assign_entries_to_records

def pos(index):
    return f"position:entities:人物.md:{index}"

def test_rename_plus_insert_has_no_executable_create_or_delete():
    entries = [
        {'name': '戊', 'kind': 'character', 'source_entry_key': pos(0)},
        {'name': '丁', 'kind': 'character', 'source_entry_key': pos(1)},
        {'name': '乙', 'kind': 'character', 'source_entry_key': pos(2)},
    ]
    records = [
        {'id': 'ent_a', 'name': '甲', 'kind': 'character', 'key': pos(0)},
        {'id': 'ent_b', 'name': '乙', 'kind': 'character', 'key': pos(1)},
    ]
    decision = assign_entries_to_records(
        entries, records, owned_record_ids=frozenset({'ent_a', 'ent_b'}),
        record_type='entity', stored_key=lambda row: row['key'],
        entry_natural_key=lambda row: (row['kind'], row['name']),
        record_natural_key=lambda row: (row['kind'], row['name']),
    )
    assert decision.matched == {2: 1}
    assert decision.created == [] and decision.stale == []
    assert decision.needs_decision
```

同时覆盖：顶端插入、一次保存内搬移、干净改名、改名并搬移、纯删除候选、原 marker 改名、副本连续改名、两份副本同时改名、同名数值位置 2/10、未知/错类型 marker、metadata 被作者替换的 marked record、同 ID 重复认领、非 owned 记录不能自然匹配/清场。

- [ ] **Step 2: 跑 RED。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_identity.py`。确认缺少分配器或具体行为断言失败，不接受 fixture 导入/编码错误作为目标 RED。
- [ ] **Step 3: 按 §1.1/§1.2 实现。** 分组、认领和 leftover 计算都保持纯函数；未裁定的删除只返回候选，不执行持久化。
- [ ] **Step 4: 跑 GREEN。** 同一命令全部通过；逐项确认 matched/stale 的类型一致，不将“预期数量”写成历史实测。
- [ ] **Step 5: 审查本任务差异与阶段交付。** 仅包含新模块与新测试；记录 RED/GREEN、原始命令和未闭合 gate。

### Task 2: 实体/世界接入，安全阀必须在写入之前

**Files:** `backend/story_record_markdown.py`、`tests/story_identity_fixtures.py`、`tests/test_story_rule_identity_sync.py`。

**Interfaces:** 处理器新增 assigned-record 哨兵参数和 AppliedRuleEntry 成功返回；协调器消费 §1.3 的执行集合，产出真实 `applied_entries`。保留原有业务字段、profile、owner 同步。

- [x] **Step 1: 写现有路径的行为红测。** 顶端插入/一次保存内搬移的 ID、立绘、认知/pov 引用都跟原 ID；改名不分叉；第二次同步无 created/updated/deleted。 —— 2026-10-03 落地：`tests/test_story_rule_identity_sync.py` 7 条 + `tests/story_identity_fixtures.py`；红测 6 failed / 1 passed，红的都是行为（立绘跟错人、id 全旋、歧义态仍写库）。

安全阀集成测试必须比只检查 name→id 更强：

```python
from backend.story_knowledge import sync_story_rule_documents

def test_ambiguous_module_performs_no_persistent_write(identity_vault, monkeypatch):
    store, notes, write_people = identity_vault
    write_people(['甲', '乙'])
    sync_story_rule_documents(notes, store)
    before = store.list_entities(status=None)
    write_people(['戊', '丁', '乙'])

    def reject_write(*args, **kwargs):
        raise AssertionError('ambiguous module reached a writer')

    monkeypatch.setattr(store, 'create_entity', reject_write)
    monkeypatch.setattr(store, 'update_entity', reject_write)
    monkeypatch.setattr(store, 'delete_entity', reject_write)
    result = sync_story_rule_documents(notes, store)
    assert result['needs_decision']
    assert store.list_entities(status=None) == before
    assert result['applied_entries']['entities'] == []
```

`identity_vault` 在 `tests/story_identity_fixtures.py` 用 `tmp_path` 创建；测试模块显式 import `sync_story_rule_documents`。夹具仅打开临时 vault。

- [x] **Step 2: 跑 RED。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py -k 'entity or world or ambiguous'`；记录现有错位或错误写入失败。 —— 2026-10-03：`6 failed, 1 passed`；两条起初是**夹具用法错**（`update_entity` 缺 revision 令牌、pov 许可不能点名实体），已改成真行为红再进入 Step 3。
- [x] **Step 3: 按 §1.3 接入。** 模块预检放在任何 mutation 前；assigned record 不重新按名字查表。已创建、已更新、未变化三种成功都记录真实 ID，失败不记录。移除按 `(kind,name)` 无条件跳过第二块的旧逻辑，改为由分配决定。 —— 2026-10-03 落地（`backend/story_record_markdown.py`，**未提交**：与并行会话的 world_rule_profile 改动同 hunk 交错）。
- [x] **Step 4: 跑聚焦 GREEN 与兼容回归。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_rule_sync_projection.py`。marked metadata 被替换的身份用例也必须通过。 —— 2026-10-03：`74 passed`（GOLDEN 逐字不变；见 DEV-20261003-018 记录的三处回归与修法）。
- [ ] **Step 5: 更新开发档案，审查/交付本阶段。** 不标记清场或整体任务已完成。 —— 开发档案已更新（`DEV-20261003-018`）；**阶段交付只完成到可整文件归因的部分**：接线与两个新测试仍在工作树，等并行会话入库或作者裁定分离方式后再提交。

### Task 3: 关系、事实、故事线接入与依赖阻塞

**Files:** `backend/story_record_markdown.py`、`tests/test_story_rule_identity_sync.py`。

**Interfaces:** 预解析自然键、独立 relationships/facts 下标、共同 relations 文档 gate、成功 AppliedRuleEntry。错误不越过预检边界。

- [ ] **Step 1: 写 RED。** 必须直接重排关系/事实本身，不仅重排人物；每种记录分别检查原 ID、endpoint/subject、metadata 引用。实体改名与引用文本同时保存后关系/事实 ID 不变；故事线重排和改名保 ID。关系/事实之一歧义时两者写入 spy 均为零。端点重名、缺失、无效关系类型、事实文字对象与实体对象区分全部覆盖。
- [ ] **Step 2: 运行。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py -k 'relation or fact or thread or dependency'`。记录实际行为失败。
- [ ] **Step 3: 实现预解析与共同冻结。** 按 §1.2 的签名计算自然键；捕获解析错误形成模块回执；先完成 relationships/facts 两份 decision，再决定能否应用这个文件。上游 entities/world 未完成时形成 `blocked_dependency`，不对旧人名索引继续写入。
- [ ] **Step 4: 跑 GREEN。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_rule_sync_projection.py tests/test_story_character_profile_markdown.py tests/test_story_world_rule_markdown.py tests/test_story_relation_type_markdown.py`。
- [ ] **Step 5: 更新开发档案，审查/交付。** 标明内部回执分别使用 relationships/facts 键，Plan B 不重新查名字推断 ID。

### Task 4: 清场、存量 warning 与读入口边界（受 §0.1 gate 约束）

**Files:** `backend/story_record_markdown.py`、`tests/test_story_rule_identity_sync.py`；清场授权调用点由执行前 `rg -n 'sync_story_rule_documents' backend` 列全并逐一登记。

**Interfaces:** 清场候选索引 + 执行后模块错误；只在来源可靠、模块无 skipped/errors、无歧义和所选删除语义允许时执行。`needs_decision`/warnings 产出有界公开投影。

- [x] **Step 1: 先核实 §0.1 已裁定。** 跨保存恢复若被选择，先完成独立恢复设计与实现验收；本计划不得直接调用物理删除来代替。 —— 2026-10-03：§0.1 **已裁定**（作者选"保留跨保存剪切恢复"），承诺已同步修订；恢复设计见 [可恢复删除设计](../specs/2026-10-03-recoverable-entry-deletion-design.md)，**实现与验收已完成**（`a79adf9`），清场不再落物理删除。
- [x] **Step 2: 写清场 RED。** …… —— 2026-10-03 落地：`tests/test_story_entry_recovery.py` 2 条（手写条目与带 marker 的块：剪下不许物理删、粘回拿回原 ID/立绘/关系）+ `tests/test_story_tombstone_lifecycle.py` 6 条（保留期限、C4 两条路、显式删除优先、矩阵反腐烂）。RED 两条都是**行为红**（带 marker 时 `deleted["entities"] == 1`；手写条目留在活表里当幽灵）。既有 3 处 `deleted==1` 断言（`tests/test_story_knowledge.py`）按已选语义改为 `tombstoned==1`。**如实记一处偏离**：判据替换只落在实体/世界，关系/事实/故事线沿用既有签名判据、只换动作。
- [x] **Step 3: 写文件副作用 RED。** spy `_write_story_document` / `_remove_story_rule_block`，Agent 读入口不得触发文件清场。…… —— 已由 `f08ee3b`（`tests/test_story_rule_read_boundary.py`）满足；本任务的 tombstone 路径**零文件写入**，读入口不调用复活/清理（复活只在 `#sync_story_rule_documents` 里发生）。
- [x] **Step 4: 实现后置门。** 重新检查 `can_reconcile` 与实际应用错误。清场前预检所有受保护实体和关联版本；数据库关联清理在同一事务中，发生冲突回滚。…… —— 2026-10-03：后置门沿用 Task 2/3 的三道门（模块执行门 + `#_module_has_application_error` + `#can_reconcile`），清场候选取自 `decision.stale`（对着**本轮快照**做 CAS），动作换成 tombstone；快照与移走在**同一事务**里，冲突即整体回滚、记录留在活表并 `mark_skipped`；`world_has_rules` 保护不变。
- [x] **Step 5: 运行。** …… —— 2026-10-03：干净 HEAD 导出 + 本任务改动（14 个文件）→ **162 passed**；工作树（含并行会话 WIP）同套件 → **153 passed**；定点突变 3 处全部咬住。
- [x] **Step 6: 更新 `docs/DEVELOPMENT.md`。** 写清选中的删除语义、设计差异、读入口副作用边界、真实失败集合与未验证项。 —— `DEV-20261003-022`（裁定与设计）与 `DEV-20261003-023`（实现、偏离、既有红、验证）。

### Task 5: 全面回归与 Plan B 交接

- [ ] **Step 1: 复核 GOLDEN。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_sync_projection.py`。先逐项解释 observed/golden 差异；顺序不变不代表所有错误分支也必然相同，新增预检/冻结可能产生有意变化。不得无审查 `SYNC_LOCK_CAPTURE=1` 覆盖。
- [ ] **Step 2: facade 边界。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_knowledge_split_contract.py`。新增 owner 模块不 import facade；不盲目扩大 FROZEN_SURFACE。若正式公开面变化，单独登记理由与测试。
- [ ] **Step 3: focused/API/bootstrap。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_identity.py tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_document_workspace.py tests/test_http_documents_router.py tests/test_story_state.py tests/test_story_api.py tests/test_backend_bootstrap.py`。
- [ ] **Step 4: vaultguard。** 在独立 PowerShell 会话运行 `$env:PYTHONPATH='tests'; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_rule_identity_sync.py tests/test_document_workspace.py tests/test_backend_bootstrap.py`。如新增 TestClient/app startup 用例，一并加入。会话退出恢复环境，不覆盖主会话已有 PYTHONPATH。
- [ ] **Step 5: 全量。** `.venv\Scripts\python.exe -m pytest -q`。开工时重新采集基线；原计划的历史数字不是当前允许失败集合。环境阻塞保留确切错误；已有失败不等于整套通过。
- [ ] **Step 6: 文档与差异。** `.venv\Scripts\python.exe scripts/docs_anchor_check.py docs/superpowers/plans/2026-10-03-handwritten-rule-entry-identity-plan-a.md`；`git diff --check`。对计划内尚未创建的文件/符号，按“计划定义”静态审查，不能伪报当前符号存在。
- [ ] **Step 7: 交接。** 提供分配接口、模块冻结状态、真实 applied_entries、错误/unknown 状态与删除 gate 结果。只有所有退出条件满足才能标 A 验收完成；B 尚未完成时不宣称显式稳定身份已交付。

## 4. 修订自审与验收矩阵

| 必须证明的行为 | 落点 |
| --- | --- |
| 唯一同名早于位置；插入/一次保存内搬移不换 ID | Task 1/2 |
| 原 marker、复制身份、未知 marker 不猜 | Task 1/2 |
| 歧义模块实际零写入，关系/事实共同冻结 | Task 2/3 的写入 spy |
| 成功创建/更新/未变化均输出真实 ID | Task 2/3，B 首次 promotion 前置 |
| 应用失败后不清场；项目隔离与关联保护 | Task 4 |
| Agent 读入口不写规则文件 | Task 4 的文件 writer spy |
| 剪切中间态与删除语义不作矛盾承诺 | §0.1 决策门与 Task 4 |
| 状态可见、CAS promotion、编辑器安全 | Plan B；A 不能替代其验收 |

本修订删除原计划“可原样粘贴即完整实施”“已验证整套接线”的自评。纯函数单测成功与真实协调器零副作用必须分别证明。实施结果只写开发档案，计划勾选用于任务跟踪，不复制历史测试数字。

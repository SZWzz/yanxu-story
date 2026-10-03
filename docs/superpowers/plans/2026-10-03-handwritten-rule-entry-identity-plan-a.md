# 手写规则条目身份稳定 · Plan A（后端身份）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 让规则文档里手写条目的记录身份不再随序号位置漂移 —— 插入、删除、搬移、原地改名之后，挂在记录上的立绘/认知/pov 许可仍然跟着同一个人。

**Architecture:** 把"逐条查表"换成**一趟分配**：新增一个纯函数模块 `backend/story_entry_identity.py`，按 `marker → 唯一同名 → 同名按序兜底 → 位置（仅干净的一对一改名）→ 新建 → 清场` 的顺序，为每个模块算出"条目↔记录"的分配、要新建的条目、要清场的记录，以及判不出来时的裁决候选。`sync_story_rule_documents` 只负责把这份分配喂给现有的 `process_entity` / `process_relationship` / `process_fact` / 故事线分支，并把清场判据从"位置键是否还在文档里"改成"本轮是否被认领"。

**Tech Stack:** Python 3.12 标准库 + 既有 `StoryStateStore`（SQLite）/ pytest。不新增依赖。

**设计依据:** `docs/superpowers/specs/2026-10-03-handwritten-rule-entry-identity-design.md`（已提交 `b0e334d`）§4.1、§4.2、§4.6、§4.7。Plan B（补 marker + 回执 + 前端最小 diff，spec §4.3-§4.5）单独一份计划，本计划**不写作者的文件**。

## Global Constraints

- 前置条件：`backend/` 的未入库拆分重构（49 个未跟踪模块 + `story_knowledge.py` facade）**必须先入库**。在它入库前动手会与另一个会话抢同一批文件。动手前自查：`git status -- backend/story_record_markdown.py` 不再是 `??`。
- Python 解释器：本项目 venv。Windows：`.venv\Scripts\python.exe`；POSIX：`.venv/bin/python`。本文档命令按 Windows 写。
- **本计划不许写任何规则文档的字节**：`sync_story_rule_documents` 保持只读文件（它还在 agent 读路径上被调用）。补 marker 属于 Plan B。
- 既有口径不得退化：`tests/test_project_entry.py` 的两条身份用例（marked 块改名不分叉、复制块拿副本身份）、`tests/test_story_knowledge.py`、`tests/test_story_rule_sync_projection.py#GOLDEN` 全绿。
- 复用既有符号，不要另起同名函数：`_record_source_key`、`source_belongs_to`、`entity_natural_key`、`_find_entity_for_rule`、`_find_relationship_for_rule`、`_find_fact_for_rule`、`_sync_write`、`can_reconcile`、`mark_created`、`mark_updated`、`mark_skipped`、`remove_stale_record`、`_resolve_story_entity`、`_resolve_rule_relation_type`。
- 每个任务末尾提交一次，提交信息用 `feat(story-sync): ...` / `test(story-sync): ...` / `docs(story-sync): ...`。

## 为什么趟次是这个顺序（实施者必读）

趟次顺序是本计划唯一一处**错一步就白做**的地方：

- 唯一同名必须在**位置键之前**。否则"在最上面插入一条"仍然是"位置 0 上的记录被改名成新条目"，也就是要修的那个 bug 原样复现。
- 判"某条记录的名字是否已从文档里消失"要用**全部条目**的名字集合，不是未认领条目的集合。否则重名记录会被误判成消失。
- 安全阀必须在**任何位置性改动之前**判定。它一旦触发，这一模块本轮**什么都不做**（认领之外），因为那正是不可判定的形态。

## File Structure

| 文件 | 责任 |
|---|---|
| `backend/story_entry_identity.py`（新建） | **纯函数**：条目↔记录分配、清场集合、裁决候选。不碰 store、不碰文件、不发 HTTP |
| `tests/story_identity_fixtures.py`（新建） | 测试夹具：临时 vault、文档构造、id↔名字读取。后续任务共用 |
| `tests/test_story_entry_identity.py`（新建） | Task 1 的单元测试（纯函数，无 vault） |
| `tests/test_story_rule_identity_sync.py`（新建） | Task 2/3/4 的集成测试（直接调 `sync_story_rule_documents`） |
| `backend/story_record_markdown.py`（修改） | 只改四处：实体分支、关系/事实分支、故事线分支、清场判据。每个 `process_*` 增加三个可选参数 |

---

### Task 1: 身份分配器（纯函数）

**Files:**
- Create: `backend/story_entry_identity.py`
- Test: `tests/test_story_entry_identity.py`

**Interfaces:**
- Consumes: 无（纯标准库）
- Produces:
  - `EntryDecision`（`matched: dict[int, Mapping]`、`created: list[int]`、`stale: list[Mapping]`、`ambiguous: dict | None`、`warnings: list[str]`）
  - `assign_entries_to_records(entries, records, *, record_type, stored_key, entry_natural_key, record_natural_key) -> EntryDecision`
  - `entry_source_key(entry) -> str`、`entry_marker_key(entry, record_type) -> str`

- [ ] **Step 1: 写失败的单元测试**

创建 `tests/test_story_entry_identity.py`：

```python
"""分配器单测：纯函数，不需要 vault、store 或 HTTP。"""

from backend.story_entry_identity import assign_entries_to_records


def pos(index: int) -> str:
    """手写条目的兼容身份。位置键的格式只在这一处出现，测试里不再散落字面量。"""

    return f"position:entities:人物.md:{index}"


def entry(name: str, *, key: str, marker: str | None = None, kind: str = "character"):
    row = {"name": name, "kind": kind, "source_entry_key": key}
    if marker:
        row["marker"] = {"kind": "entity", "id": marker}
    return row


def record(name: str, *, key: str, record_id: str | None = None, kind: str = "character"):
    return {
        "id": record_id or f"ent_{name}",
        "name": name,
        "kind": kind,
        "metadata": {"story_rule_source": {"entry_key": key}},
    }


def natural(item):
    return (item.get("kind"), item.get("name"))


def stored(item):
    return (item.get("metadata") or {}).get("story_rule_source", {}).get("entry_key", "")


def assign(entries, records):
    return assign_entries_to_records(
        entries,
        records,
        record_type="entity",
        stored_key=stored,
        entry_natural_key=natural,
        record_natural_key=natural,
    )


def kept(decision, entries, records):
    """读成 {条目名: 记录名}，便于断言"身份跟谁走"。"""

    return {
        entries[index]["name"]: records[record_index]["name"]
        for index, record_index in sorted(decision.matched.items())
    }


def test_marker_claims_its_record_and_the_leftover_is_stale():
    entries = [entry("甲", key=pos(1), marker="ent_a")]
    records = [
        record("甲", key="entity:ent_a", record_id="ent_a"),
        record("乙", key=pos(1)),
    ]
    decision = assign(entries, records)
    assert kept(decision, entries, records) == {"甲": "甲"}
    assert decision.created == []
    assert [row["name"] for row in decision.stale] == ["乙"]
    assert decision.ambiguous is None


def test_identical_key_claims_and_nothing_moves():
    entries = [entry("甲", key=pos(0))]
    records = [record("甲", key=pos(0))]
    decision = assign(entries, records)
    assert decision.matched == {0: 0}
    assert decision.created == [] and decision.stale == []


def test_insert_at_top_keeps_every_other_identity():
    """唯一同名先于位置键 —— 顺序反了这条就会 FAIL，也就是 bug 原样复现。"""
    entries = [
        entry("丁", key=pos(0)),
        entry("甲", key=pos(1)),
        entry("乙", key=pos(2)),
    ]
    records = [
        record("甲", key=pos(0)),
        record("乙", key=pos(1)),
    ]
    decision = assign(entries, records)
    assert kept(decision, entries, records) == {"甲": "甲", "乙": "乙"}
    assert [entries[index]["name"] for index in decision.created] == ["丁"]
    assert decision.stale == []


def test_cut_and_paste_to_the_end_keeps_identity():
    entries = [
        entry("乙", key=pos(0)),
        entry("丙", key=pos(1)),
        entry("甲", key=pos(2)),
    ]
    records = [
        record("甲", key=pos(0)),
        record("乙", key=pos(1)),
        record("丙", key=pos(2)),
    ]
    decision = assign(entries, records)
    assert kept(decision, entries, records) == {"甲": "甲", "乙": "乙", "丙": "丙"}
    assert decision.created == [] and decision.stale == []


def test_deleting_the_first_block_makes_that_record_stale_and_leaves_no_ghost():
    entries = [
        entry("乙", key=pos(0)),
        entry("丙", key=pos(1)),
    ]
    records = [
        record("甲", key=pos(0)),
        record("乙", key=pos(1)),
        record("丙", key=pos(2)),
    ]
    decision = assign(entries, records)
    assert kept(decision, entries, records) == {"乙": "乙", "丙": "丙"}
    assert [row["name"] for row in decision.stale] == ["甲"]
    assert decision.created == []
    assert decision.ambiguous is None


def test_rename_in_place_keeps_the_same_record():
    entries = [entry("丁", key=pos(0))]
    records = [record("甲", key=pos(0))]
    decision = assign(entries, records)
    assert decision.matched == {0: 0}
    assert decision.created == [] and decision.stale == []
    assert decision.ambiguous is None


def test_rename_plus_move_is_not_guessed():
    """1:1 但位置键对不上 ⇒ 仍不可判定（既可能是改名并搬走，也可能是删旧建新）。"""
    entries = [entry("丁", key=pos(5))]
    records = [record("甲", key=pos(0))]
    decision = assign(entries, records)
    assert decision.matched == {}
    assert decision.created == [] and decision.stale == []
    assert decision.ambiguous is not None
    assert decision.ambiguous["reason"] == "one record lost its name while an extra entry appeared"


def test_duplicate_names_pair_by_position_and_warn_instead_of_creating_a_third():
    entries = [
        entry("丙", key=pos(0)),
        entry("丙", key=pos(1)),
    ]
    records = [
        record("丙", key=pos(0), record_id="ent_first"),
        record("丙", key=pos(1), record_id="ent_second"),
    ]
    decision = assign(entries, records)
    assert decision.matched == {0: 0, 1: 1}
    assert decision.created == [] and decision.stale == []
    assert any("duplicate name" in warning for warning in decision.warnings)


def test_one_duplicate_entry_against_two_records_creates_one_and_reports_the_ghost():
    """作者手写了第二个「丙」⇒ 该新建；索引里多出来的那条同名记录交清场（由调用方改报 warning）。"""
    entries = [entry("丙", key=pos(0))]
    records = [
        record("丙", key=pos(0), record_id="ent_first"),
        record("丙", key=pos(1), record_id="ent_ghost"),
    ]
    decision = assign(entries, records)
    assert decision.matched == {0: 0}
    assert decision.created == []
    assert [row["id"] for row in decision.stale] == ["ent_ghost"]
    assert decision.warnings == []  # 幽灵由调用方按"文档里还有这个名字"改报 warning（Task 4）


def test_rename_plus_insert_in_one_save_is_reported_never_guessed():
    """推演②：字节层面不可判定 ⇒ 不猜、不删、不建，把候选交出去。"""
    entries = [
        entry("戊", key=pos(0)),
        entry("丁", key=pos(1)),
        entry("乙", key=pos(2)),
    ]
    records = [
        record("甲", key=pos(0)),
        record("乙", key=pos(1)),
    ]
    decision = assign(entries, records)
    assert kept(decision, entries, records) == {"乙": "乙"}
    assert decision.created == [] and decision.stale == []
    assert decision.ambiguous is not None
    assert decision.ambiguous["reason"] == "one record lost its name while an extra entry appeared"
    assert {item["name"] for item in decision.ambiguous["entries"]} == {"戊", "丁"}
    assert [item["name"] for item in decision.ambiguous["records"]] == ["甲"]
```

- [ ] **Step 2: 跑测试确认它失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_identity.py`
Expected: FAIL —— `ModuleNotFoundError: No module named 'backend.story_entry_identity'`

- [ ] **Step 3: 写实现**

创建 `backend/story_entry_identity.py`：

```python
"""规则文档条目的身份分配（设计 §4.1 / §4.6 / §4.7）。

手写条目没有 marker，解析器给它的兼容身份是 `position:{module}:{path}:{index}`。
只认这个键，任何插入/删除/搬移都会让后面所有条目的身份整体错位一格 —— 挂在记录上的
立绘、人物认知、pov 许可于是跟到了别人身上。这里把"逐条查表"换成一趟分配：

    marker → 唯一同名 → 同名按序兜底 → 位置（仅干净的一对一改名）→ 新建 → 清场

趟次顺序是这张表唯一不能动的地方：**唯一同名必须先于位置键**，否则"在最上面插一条"
仍然是"位置 0 的记录被改名成新条目"（也就是要修的那个 bug）。判"名字是否已从文档里
消失"要用**全部条目**的名字集合，不是未认领条目的集合，否则重名记录会被误判成消失。

判不出来的形态（有记录的名字从文档里消失、同时又多出必须新建的条目，且不是干净的一对
一改名）**不猜**：那对候选既不重命名、也不删除、也不新建，连证据一起交出去。

纯函数：不碰 store、不碰文件、不发 HTTP，因此可以脱离 vault 单测。
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

NaturalKey = Callable[[Mapping[str, Any]], Any]

AMBIGUOUS_REASON = "one record lost its name while an extra entry appeared"


def entry_source_key(entry: Mapping[str, Any]) -> str:
    return str(entry.get("source_entry_key") or "").strip()


def entry_marker_key(entry: Mapping[str, Any], record_type: str) -> str:
    """`entity:ent_x` 这一形。marker 类型不符或没有 marker 时回空串。"""

    marker = entry.get("marker") or {}
    kind = str(marker.get("kind") or "").strip().lower()
    marker_id = str(marker.get("id") or "").strip()
    if not marker_id or kind != record_type:
        return ""
    return f"{kind}:{marker_id}"


@dataclass(frozen=True)
class EntryDecision:
    """一个模块在某一轮同步里的分配结果。

    `matched` 的键是条目在 `entries` 里的下标（条目按文档顺序传入），值是记录。
    `ambiguous` 非空时 `created` 与 `stale` 都是空的 —— 这一模块本轮除已认领的部分外
    什么都不做，调用方只把 `ambiguous` 报给作者。
    """

    matched: dict[int, Mapping[str, Any]] = field(default_factory=dict)
    created: list[int] = field(default_factory=list)
    stale: list[Mapping[str, Any]] = field(default_factory=list)
    ambiguous: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)


def _claim(claimed: dict[int, int], taken: set[int], entry_index: int, record_index: int) -> None:
    claimed[entry_index] = record_index
    taken.add(record_index)


def _leftovers(claimed, taken, entries, records):
    return (
        [index for index in range(len(entries)) if index not in claimed],
        [index for index in range(len(records)) if index not in taken],
    )


def _group(indexes, items, natural_key):
    groups: dict[Any, list[int]] = {}
    for index in indexes:
        key = natural_key(items[index])
        if key is not None:
            groups.setdefault(key, []).append(index)
    return groups


def assign_entries_to_records(
    entries: Sequence[Mapping[str, Any]],
    records: Sequence[Mapping[str, Any]],
    *,
    record_type: str,
    stored_key: Callable[[Mapping[str, Any]], str],
    entry_natural_key: NaturalKey,
    record_natural_key: NaturalKey,
) -> EntryDecision:
    claimed: dict[int, int] = {}
    taken: set[int] = set()

    entry_counts = Counter(
        key for key in (entry_natural_key(item) for item in entries) if key is not None
    )
    warnings = [
        f"duplicate name resolved by position: {key}"
        for key in sorted((key for key, count in entry_counts.items() if count > 1), key=repr)
    ]
    all_entry_keys = {key for key in entry_counts}
    all_entry_keys.discard(None)

    # 趟 1a：marker 指向的记录。GUI 生成的条目走这一支，身份永不变。
    by_id = {str(row.get("id") or ""): index for index, row in enumerate(records)}
    for entry_index, item in enumerate(entries):
        if not entry_marker_key(item, record_type):
            continue
        marker_id = str((item.get("marker") or {}).get("id") or "").strip()
        record_index = by_id.get(marker_id)
        if record_index is not None and record_index not in taken:
            _claim(claimed, taken, entry_index, record_index)

    # 趟 1b：唯一同名。**必须**先于位置键，这是"重排保身份"的全部来源。
    leftover_entries, leftover_records = _leftovers(claimed, taken, entries, records)
    entry_groups = _group(leftover_entries, entries, entry_natural_key)
    record_groups = _group(leftover_records, records, record_natural_key)
    for key, entry_indexes in entry_groups.items():
        record_indexes = record_groups.get(key) or []
        if len(entry_indexes) == 1 and len(record_indexes) == 1:
            _claim(claimed, taken, entry_indexes[0], record_indexes[0])

    # 趟 2a：同名两侧都不唯一时，按（存储键, 记录 id）稳定排序后第 n 个对第 n 个。
    leftover_entries, leftover_records = _leftovers(claimed, taken, entries, records)
    entry_groups = _group(leftover_entries, entries, entry_natural_key)
    record_groups = _group(leftover_records, records, record_natural_key)
    for key in sorted((key for key in entry_groups if key in record_groups), key=repr):
        entry_indexes = sorted(entry_groups[key], key=lambda i: entry_source_key(entries[i]))
        record_indexes = sorted(
            record_groups[key],
            key=lambda i: (stored_key(records[i]), str(records[i].get("id") or "")),
        )
        for entry_index, record_index in zip(entry_indexes, record_indexes):
            _claim(claimed, taken, entry_index, record_index)

    # 趟 2b：干净的一对一改名放行；其余"有名字消失 + 有多余条目"的形态交裁决。
    leftover_entries, leftover_records = _leftovers(claimed, taken, entries, records)
    vanished = [
        index
        for index in leftover_records
        if record_natural_key(records[index]) not in all_entry_keys
    ]
    ambiguous: dict[str, Any] | None = None
    if leftover_entries and vanished:
        clean_rename = (
            len(leftover_entries) == 1
            and len(leftover_records) == 1
            and stored_key(records[leftover_records[0]]).strip()
            == entry_source_key(entries[leftover_entries[0]])
        )
        if clean_rename:
            _claim(claimed, taken, leftover_entries[0], leftover_records[0])
        else:
            ambiguous = {
                "reason": AMBIGUOUS_REASON,
                "entries": [dict(entries[index]) for index in leftover_entries],
                "records": [dict(records[index]) for index in vanished],
            }

    if ambiguous is not None:
        # 不猜 = 这一模块本轮不动任何一行。
        return EntryDecision(
            matched=claimed, created=[], stale=[], ambiguous=ambiguous, warnings=warnings
        )

    # 趟 3 / 趟 4：剩下的条目新建，剩下的记录交清场。
    leftover_entries, leftover_records = _leftovers(claimed, taken, entries, records)
    return EntryDecision(
        matched=claimed,
        created=list(leftover_entries),
        stale=[records[index] for index in leftover_records],
        ambiguous=None,
        warnings=warnings,
    )
```

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_identity.py`
Expected: `10 passed`

- [ ] **Step 5: 提交**

```bash
git add backend/story_entry_identity.py tests/test_story_entry_identity.py
git commit -m "feat(story-sync): 条目↔记录身份分配器（唯一同名先于位置键 + 安全阀判据）"
```

---

### Task 2: 实体模块接上分配器，清场改判"本轮是否被认领"

**Files:**
- Create: `tests/story_identity_fixtures.py`
- Create: `tests/test_story_rule_identity_sync.py`
- Modify: `backend/story_record_markdown.py`（`process_entity`、实体分支循环、实体清场）

**Interfaces:**
- Consumes: `EntryDecision`、`assign_entries_to_records`（Task 1）
- Produces: `process_entity(module, entry, *, result, store, assignment=None, entry_index=None, records=None)`

- [ ] **Step 1: 写失败的集成测试**

创建 `tests/story_identity_fixtures.py`：

```python
"""身份集成测试的共用夹具：临时 vault + 直接调同步（不走 HTTP）。"""

from __future__ import annotations

from pathlib import Path

from backend.story_state import StoryStateStore


def make_vault(tmp_path: Path, project_id: str, files: dict[str, str]):
    """建一个只有规则文档的 vault，返回 (store, notes_root)。"""

    store = StoryStateStore(tmp_path / "vault", project_id=project_id)
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (notes / name).write_text(text, encoding="utf-8", newline="")
    return store, notes


def write_doc(notes, name: str, text: str) -> None:
    """按产品会写出的字节落盘：`newline=""` 免得 Windows 把 `\\n` 翻成 `\\r\\n`。"""

    (notes / name).write_text(text, encoding="utf-8", newline="")


def people_doc(*names: str) -> str:
    blocks = [f"### {name}\n- 类型：character\n- 状态：active\n" for name in names]
    return "# 人物设定\n\n## 人物\n\n" + "\n".join(blocks)


def relations_doc(*pairs: tuple[str, str]) -> str:
    blocks = [
        f"### {a}与{b}\n- 主体：{a}\n- 关系：friend\n- 对象：{b}\n- 状态：active\n"
        for a, b in pairs
    ]
    return "# 关系与事实\n\n## 关系\n\n" + "\n".join(blocks)


def ids_by_name(store) -> dict[str, str]:
    return {row["name"]: row["id"] for row in store.list_entities(status=None)}
```

创建 `tests/test_story_rule_identity_sync.py`：

```python
"""身份稳定：插入/剪切/删除/重名之后，记录 id 不该跟着位置漂。"""

from backend.story_knowledge import sync_story_rule_documents

from story_identity_fixtures import ids_by_name, make_vault, people_doc, write_doc


def position_key(module: str, path: str, index: int) -> str:
    """手写条目的兼容身份（解析器给的那种）。格式只在这一个地方出现。"""

    return f"position:{module}:{path}:{index}"


def test_insert_at_top_keeps_every_other_identity(tmp_path):
    store, notes = make_vault(tmp_path, "insert-top", {"人物.md": people_doc("甲", "乙", "丙")})
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_doc(notes, "人物.md", people_doc("丁", "甲", "乙", "丙"))
    sync_story_rule_documents(notes, store)

    after = ids_by_name(store)
    assert after["甲"] == before["甲"]
    assert after["乙"] == before["乙"]
    assert after["丙"] == before["丙"]


def test_cut_and_paste_to_the_end_keeps_identity(tmp_path):
    store, notes = make_vault(tmp_path, "cut-paste", {"人物.md": people_doc("甲", "乙", "丙")})
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_doc(notes, "人物.md", people_doc("乙", "丙", "甲"))
    sync_story_rule_documents(notes, store)

    assert ids_by_name(store) == before


def test_deleting_the_first_block_really_deletes_that_record(tmp_path):
    store, notes = make_vault(tmp_path, "delete-first", {"人物.md": people_doc("甲", "乙", "丙")})
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_doc(notes, "人物.md", people_doc("乙", "丙"))
    result = sync_story_rule_documents(notes, store)

    assert result["deleted"]["entities"] == 1
    remaining = ids_by_name(store)
    assert set(remaining) == {"乙", "丙"}
    assert remaining["乙"] == before["乙"]
    assert remaining["丙"] == before["丙"]


def test_a_second_identical_sync_changes_nothing(tmp_path):
    """幂等：第二遍不该有 created/deleted。（现有的"第二次保存无变化"口径不许退化。）"""
    store, notes = make_vault(tmp_path, "idempotent", {"人物.md": people_doc("甲", "乙")})
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    result = sync_story_rule_documents(notes, store)

    assert result["created"]["entities"] == 0
    assert result["deleted"]["entities"] == 0
    assert result["updated"]["entities"] == 0
    assert ids_by_name(store) == before


def test_rename_in_place_keeps_the_same_record_id(tmp_path):
    store, notes = make_vault(tmp_path, "rename", {"人物.md": people_doc("甲", "乙")})
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_doc(notes, "人物.md", people_doc("丁", "乙"))
    sync_story_rule_documents(notes, store)

    after = ids_by_name(store)
    assert set(after) == {"丁", "乙"}
    assert after["丁"] == before["甲"]
    assert after["乙"] == before["乙"]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py`
Expected: `test_insert_at_top_...` / `test_cut_and_paste_...` / `test_deleting_the_first_block_...` FAIL（身份错位、`deleted.entities` 为 0）；`test_rename_in_place_...` 与两条幂等/同名用例应 PASS（旧实现这几条本来是对的）。

- [ ] **Step 3: 实现**

在 `backend/story_record_markdown.py` 的导入区加入：

```python
from .story_entry_identity import EntryDecision, assign_entries_to_records
```

`process_entity` 的签名与查表处：

```python
def process_entity(
    module: str,
    entry: Mapping[str, Any],
    *,
    result: Any,
    store: Any,
    assignment: EntryDecision | None = None,
    entry_index: int | None = None,
    records: Sequence[Mapping[str, Any]] | None = None,
) -> None:
```

```python
        if assignment is not None and entry_index is not None:
            # `records` 必须与分配时用的是同一份列表（同一个顺序），否则下标会错位。
            rows = records if records is not None else store.list_entities(status=None)
            record_index = assignment.matched.get(entry_index)
            existing = None if record_index is None else rows[record_index]
        else:
            existing, _matched_by_source = _find_entity_for_rule(
                store.list_entities(status=None),
                entry,
                kind=candidate["kind"],
                name=name,
            )
```

实体分支的循环改成"先算分配、再逐条处理"，并删掉旧的按 `current_source_keys` / `current_natural_keys`
判定的清场循环：

```python
        for module in ("world", "entities"):
            document = view["documents"][module]
            if module in invalid_modules or not document.get("exists") or not document.get("entry_count"):
                continue
            if not can_reconcile(module, result=result, view=view):
                # 空文档 / 不合法文档：连清场一起停，绝不因为读不到就当作者删了。
                continue
            entries = document.get("entries", [])
            records = [
                entity for entity in store.list_entities(status=None)
                if source_belongs_to(entity, module)
            ]
            assignment = assign_entries_to_records(
                entries,
                records,
                record_type="entity",
                stored_key=_record_source_key,
                entry_natural_key=lambda item: entity_natural_key(module, item),
                record_natural_key=lambda item: (item.get("kind", ""), item.get("name", "")),
            )
            seen: set[tuple[str, str]] = set()
            for entry_index, entry in enumerate(entries):
                if module == "world":
                    candidate = _world_rule_entity(entry)
                else:
                    try:
                        candidate = {
                            "name": str(entry.get("name") or "").strip(),
                            "kind": _canonical_rule_entity_kind(entry.get("kind")),
                        }
                    except StoryStateError:
                        candidate = {"name": str(entry.get("name") or "").strip(), "kind": ""}
                key = (candidate["kind"], candidate["name"])
                if key in seen:
                    mark_skipped(module, "entities", f"duplicate entity block: {candidate['name']}", warning=True, result=result)
                    continue
                seen.add(key)
                process_entity(
                    module,
                    entry,
                    result=result,
                    store=store,
                    assignment=assignment,
                    entry_index=entry_index,
                    records=records,
                )
            for warning in assignment.warnings:
                result["warnings"].append(f"{module}: {warning}")
            if assignment.ambiguous is not None:
                result.setdefault("needs_decision", []).append({"module": module, **assignment.ambiguous})
            for stale in assignment.stale:
                try:
                    remove_stale_record("entity", stale, notes_root=notes_root, result=result, store=store)
                except StoryStateError as exc:
                    mark_skipped(module, "entities", f"delete {stale.get('name')}: {exc}", result=result)
```

> `result["needs_decision"]` 与幽灵改报 warning 属于 Task 4；本步先按上面写，Task 4 会把
> `result.setdefault(...)` 那两行的行为补齐（预置键 + 计数 + 幽灵 warning）。为了让本步的测试
> 能跑，`_sync_result` 里先按 Task 4 的 Step 3 预置 `"needs_decision": []`。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_rule_sync_projection.py`
Expected: 全绿。若 `test_story_rule_sync_projection.py` 红：**停下来**，不要就地覆盖 `GOLDEN`。它那份夹具顺序自始至终不变，红就是行为回归（用 §4.1 的趟次逐项解释差异，解释不了就是实现错了）。

- [ ] **Step 5: 提交**

```bash
git add backend/story_record_markdown.py tests/story_identity_fixtures.py tests/test_story_rule_identity_sync.py
git commit -m "feat(story-sync): 实体身份按唯一同名优先分配，清场改判本轮是否被认领"
```

---

### Task 3: 关系、事实、故事线接上同一套分配

**Files:**
- Modify: `backend/story_record_markdown.py`（`process_relationship`、`process_fact`、故事线分支、各自的清场）
- Test: `tests/test_story_rule_identity_sync.py`（追加）

**Interfaces:**
- Consumes: Task 1 的分配器、Task 2 的接入形状
- Produces: `process_relationship(..., assignment=None, entry_index=None, records=None)`、`process_fact(..., assignment=None, entry_index=None, records=None)`

**要点**：关系与事实的"同名"不是标题，而是**端点签名**（关系：`(source_id, target_id, 规范化类型)`；事实：`(subject_id, predicate, object_id 或 object_value)`）。把签名作为 `entry_natural_key` / `record_natural_key` 传给同一个分配器，就不需要额外的兜底接口 —— 这正是旧的 `_find_relationship_for_rule` 第二个循环在做的事，只是现在它是**认领感知**的。

- [ ] **Step 1: 追加失败的集成测试**

```python
def test_reordering_people_does_not_rebind_a_handwritten_relation(tmp_path):
    """关系按名字解析端点：人的身份不漂，关系就不该改主子。"""
    store, notes = make_vault(
        tmp_path,
        "relation-identity",
        {"人物.md": people_doc("甲", "乙", "丙"), "关系.md": relations_doc(("甲", "丙"))},
    )
    sync_story_rule_documents(notes, store)
    people = ids_by_name(store)
    relations = store.list_relationships()
    assert len(relations) == 1
    before = relations[0]["id"]

    write_doc(notes, "人物.md", people_doc("乙", "丙", "甲"))
    sync_story_rule_documents(notes, store)

    relations = store.list_relationships()
    assert len(relations) == 1
    assert relations[0]["id"] == before
    assert relations[0]["source_entity_id"] == people["甲"]
    assert relations[0]["target_entity_id"] == people["丙"]


def test_a_handwritten_relation_survives_a_rename_of_its_subject(tmp_path):
    store, notes = make_vault(
        tmp_path,
        "relation-rename",
        {"人物.md": people_doc("甲", "丙"), "关系.md": relations_doc(("甲", "丙"))},
    )
    sync_story_rule_documents(notes, store)
    before = store.list_relationships()[0]["id"]

    write_doc(notes, "人物.md", people_doc("甲甲", "丙"))
    write_doc(notes, "关系.md", relations_doc(("甲甲", "丙")))
    sync_story_rule_documents(notes, store)

    relations = store.list_relationships()
    assert len(relations) == 1
    assert relations[0]["id"] == before


def test_a_handwritten_fact_survives_a_rename_of_its_subject(tmp_path):
    facts = (
        "# 关系与事实\n\n## 事实\n\n### 甲的家乡\n- 主体：甲\n- 谓词：来自\n- 对象：雾港\n"
    )
    store, notes = make_vault(
        tmp_path, "fact-rename", {"人物.md": people_doc("甲", "乙"), "关系.md": facts}
    )
    sync_story_rule_documents(notes, store)
    before = store.list_facts()[0]["id"]

    write_doc(notes, "人物.md", people_doc("甲甲", "乙"))
    write_doc(notes, "关系.md", facts.replace("主体：甲", "主体：甲甲").replace("### 甲的家乡", "### 甲甲的家乡"))
    sync_story_rule_documents(notes, store)

    rows = store.list_facts()
    assert len(rows) == 1
    assert rows[0]["id"] == before


def test_reordering_story_lines_keeps_their_identity(tmp_path):
    threads = (
        "# 故事线\n\n## 故事线\n\n### 灯塔的秘密\n- 状态：open\n- 人物：甲\n\n"
        "### 雾港的账本\n- 状态：open\n- 人物：乙\n"
    )
    store, notes = make_vault(
        tmp_path, "thread-order", {"人物.md": people_doc("甲", "乙"), "故事线.md": threads}
    )
    sync_story_rule_documents(notes, store)
    before = {row["title"]: row["id"] for row in store.list_threads()}

    swapped = (
        "# 故事线\n\n## 故事线\n\n### 雾港的账本\n- 状态：open\n- 人物：乙\n\n"
        "### 灯塔的秘密\n- 状态：open\n- 人物：甲\n"
    )
    write_doc(notes, "故事线.md", swapped)
    sync_story_rule_documents(notes, store)

    assert {row["title"]: row["id"] for row in store.list_threads()} == before
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py -k "relation or fact or story_lines"`
Expected: FAIL（至少 `test_reordering_story_lines_keeps_their_identity` 与两条关系用例红）

- [ ] **Step 3: 实现**

对 `process_relationship` / `process_fact` 做与 `process_entity` 同样的三件事（加三个可选参数、按分配查表、清场按认领）。自然键用闭包预先解析：

```python
            entity_rows = store.list_entities(status=None)

            def relation_key_from_entry(item: Mapping[str, Any]):
                source = _resolve_story_entity(entity_rows, item.get("source_name"))
                target = _resolve_story_entity(entity_rows, item.get("target_name"))
                if source is None or target is None:
                    return None
                canonical, spec = _resolve_rule_relation_type(store, item.get("relation_type"))
                endpoints = (
                    tuple(sorted((source["id"], target["id"])))
                    if spec.get("direction") == "symmetric"
                    else (source["id"], target["id"])
                )
                return (canonical, endpoints)

            def relation_key_from_record(row: Mapping[str, Any]):
                try:
                    canonical, spec = store.resolve_relation_type(row.get("relation_type"))
                except StoryStateError:
                    canonical, spec = str(row.get("relation_type") or ""), {}
                endpoints = (
                    tuple(sorted((row.get("source_entity_id"), row.get("target_entity_id"))))
                    if spec.get("direction") == "symmetric"
                    else (row.get("source_entity_id"), row.get("target_entity_id"))
                )
                return (canonical, endpoints)
```

事实侧同形：条目键 `(subject_id, predicate, object_id or object_value)`，记录键由
`(subject_entity_id, predicate, object_entity_id or object_value)` 组成；主体/对象解析不出来时回 `None`
（该条会被 `_resolve_story_entity` 抛错路径 `mark_skipped` 掉，不进候选）。故事线用
`("thread", title)`。

每个模块分支末尾按 Task 2 的形状消费 `assignment.created` / `stale` / `warnings` / `ambiguous`，
并删掉旧的"按 `current_*_keys` 判清场"循环，保留 `can_reconcile` 护栏。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_rule_sync_projection.py tests/test_document_workspace.py`
Expected: 全绿，`test_document_workspace.py` 仅剩 2 条 Windows symlink 环境失败

- [ ] **Step 5: 提交**

```bash
git add backend/story_record_markdown.py tests/test_story_rule_identity_sync.py
git commit -m "feat(story-sync): 关系/事实/故事线共用同一套身份分配（自然键=端点签名）"
```

---

### Task 4: 安全阀接到结果字段，存量幽灵改报可见

**Files:**
- Modify: `backend/story_record_markdown.py`（`_sync_result`、各模块的 `ambiguous` / `stale` 消费处）
- Test: `tests/test_story_rule_identity_sync.py`（追加）

**Interfaces:**
- Consumes: `EntryDecision.ambiguous`（Task 1）、Task 2/3 的接入
- Produces: `sync` 结果里的 `needs_decision: list[dict]`、每模块 `documents[module]["needs_decision"]` 计数、`status == "needs_author_decision"`

- [ ] **Step 1: 写失败的测试**

```python
def test_rename_plus_insert_in_one_save_is_reported_and_changes_nothing(tmp_path):
    """不可判定的形态：索引不动，候选交出去。"""
    store, notes = make_vault(tmp_path, "valve", {"人物.md": people_doc("甲", "乙")})
    sync_story_rule_documents(notes, store)
    before = ids_by_name(store)

    write_doc(notes, "人物.md", people_doc("戊", "丁", "乙"))
    result = sync_story_rule_documents(notes, store)

    after = ids_by_name(store)
    assert after == before
    assert result["needs_decision"], result
    payload = result["needs_decision"][0]
    assert payload["module"] == "entities"
    assert payload["reason"] == "one record lost its name while an extra entry appeared"
    assert {item["name"] for item in payload["entries"]} == {"戊", "丁"}
    assert [item["name"] for item in payload["records"]] == ["甲"]
    assert result["documents"]["entities"]["needs_decision"] == 1
    assert result["status"] == "needs_author_decision"


def test_a_pre_existing_duplicate_record_is_reported_not_silently_deleted(tmp_path):
    """存量幽灵：名字还在文档里、只是没人认领 ⇒ 报 warning，不当作者删了。"""
    store, notes = make_vault(tmp_path, "ghost", {"人物.md": people_doc("甲")})
    sync_story_rule_documents(notes, store)
    first = store.list_entities(status=None)[0]

    store.create_entity(kind="character", name="甲", metadata={"story_rule_source": {"entry_key": position_key("entities", "人物.md", 9)}})
    result = sync_story_rule_documents(notes, store)

    rows = store.list_entities(status=None)
    assert len(rows) == 2
    assert any("unclaimed duplicate record kept for review" in warning for warning in result["warnings"])
    assert result["deleted"]["entities"] == 0
    assert ids_by_name(store)["甲"] == first["id"]
```

- [ ] **Step 2: 跑测试确认失败**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py -k "valve or duplicate_record"`
Expected: FAIL —— `KeyError: 'needs_decision'` / 幽灵被删掉

- [ ] **Step 3: 实现**

`_sync_result` 的返回字典预置：

```python
        "warnings": [],
        "errors": [],
        "needs_decision": [],
        "documents": {},
```

每模块的 `module_result` 预置 `"needs_decision": 0`，并在消费处计数与改状态：

```python
            if assignment.ambiguous is not None:
                result["needs_decision"].append({"module": module, **assignment.ambiguous})
                result["documents"][module]["needs_decision"] += 1
                if result["status"] == "synced":
                    result["status"] = "needs_author_decision"
```

清场处把"名字仍在文档里"的记录改报 warning：

```python
            document_names = {str(entry.get("name") or "") for entry in entries}
            for stale in assignment.stale:
                if str(stale.get("name") or "") in document_names:
                    result["warnings"].append(
                        f"{module}: unclaimed duplicate record kept for review: {stale.get('name')}"
                    )
                    continue
                try:
                    remove_stale_record("entity", stale, notes_root=notes_root, result=result, store=store)
                except StoryStateError as exc:
                    mark_skipped(module, "entities", f"delete {stale.get('name')}: {exc}", result=result)
```

关系/事实/故事线的清场处按同一形状处理（它们的"名字"用 `title` / `predicate` 之类可读字段，
没有可读名字时直接走清场）。

- [ ] **Step 4: 跑测试确认通过**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_rule_sync_projection.py`
Expected: 全绿

- [ ] **Step 5: 提交**

```bash
git add backend/story_record_markdown.py tests/test_story_rule_identity_sync.py
git commit -m "feat(story-sync): 不可判定的身份变更交作者裁决，幽灵记录改为可见"
```

---

### Task 5: 全量验证、GOLDEN 复核与进度记录

**Files:**
- Modify: `docs/implementation/rebuild-progress.md`（追加一段）
- Modify: `tests/test_story_rule_sync_projection.py` 的 `GOLDEN` **仅当投影确实应当变化时**

- [ ] **Step 1: 复核 GOLDEN**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_sync_projection.py`
Expected: `1 passed`。该夹具顺序自始至终不变，新算法应当给出**同一份投影**。若红：把 `observed` 与 `golden` 的差异逐项读出来，确认每一处都能用 §4.1 的趟次解释（例如同名兜底多出一条 warning），再把差异写进进度记录；**不许**只跑 `SYNC_LOCK_CAPTURE=1` 覆盖了事。

- [ ] **Step 2: 跑本轮相关套件**

Run: `.venv\Scripts\python.exe -m pytest -q tests/test_story_entry_identity.py tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_rule_sync_projection.py tests/test_document_workspace.py tests/test_http_documents_router.py`
Expected: 全绿，仅 2 条 Windows symlink 环境失败

- [ ] **Step 3: 跑全量并做基线对照**

先记录开工前的失败集合（本设计开工前的实测基线：`2507 passed / 19 failed / 12 skipped`，19 条为 Windows symlink 家族 + 在途 WIP）。改完之后：

Run: `.venv\Scripts\python.exe -m pytest -q`
Expected: 失败集合与基线**完全一致**。若多出失败，用反向打补丁对照（`git diff --output=<临时文件> -- <本轮改的文件>` → `git apply -R <临时文件>` → 重跑 → `git apply <临时文件>`），**不许**用 `git checkout --` 或 `git reset --hard`。

- [ ] **Step 4: 实 vault 守卫**

Run: `$env:PYTHONPATH='tests'; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_rule_identity_sync.py; Remove-Item Env:\PYTHONPATH`
Expected: clean（没有测试打开或改动 `data/.storyide/`）

- [ ] **Step 5: 文档锚点**

Run: `.venv\Scripts\python.exe scripts/docs_anchor_check.py docs/implementation/rebuild-progress.md`
Expected: 无 exit 1（`docs/superpowers/**` 不在默认语料里，要单独指定文件才有效）

- [ ] **Step 6: 记录进度并提交**

在 `docs/implementation/rebuild-progress.md` 末尾追加一段（承接"规则文档反同步接回编辑器写路径"那段），写清：趟次顺序（以及为什么唯一同名必须先于位置键）、清场判据的改动、安全阀判据与误报集合、GOLDEN 的复核结论、本轮验证命令与结果。

```bash
git add docs/implementation/rebuild-progress.md tests/test_story_rule_sync_projection.py
git commit -m "docs(story-sync): Plan A 身份稳定落地记录与 GOLDEN 复核"
```

---

## Self-Review

**Spec coverage**

| spec 节 | 落在哪个任务 |
|---|---|
| §4.1 两趟认领（含推演①②） | Task 1（纯函数 + 11 条单测）、Task 2/3（接入） |
| §4.2 按"本轮被认领"清场 | Task 2（实体）、Task 3（其余三支） |
| §4.6 安全阀判据与误报集合 | Task 1（`ambiguous`，含"1:1 但键不对"也交裁决）、Task 4（结果字段与拒绝改动） |
| §4.7 存量：报告不修、重名按序配对 | Task 1（同名兜底 + warning）、Task 4（幽灵改报 warning） |
| §6 后端测试第 1-5、9 条 | Task 2/3 |
| §6 后端测试第 7 条（安全阀） | Task 4 |
| §4.3-§4.5 补 marker / 回执 / 前端，§6 中对应用例 | **不在本计划**，Plan B |
| §7 落地顺序 1、4、5 步 | Task 2/3、Task 4、Task 5 |

**Placeholder scan**：无 TBD / TODO / "add error handling" 这类空话；每个代码步骤都给了可粘贴代码或精确的替换位置与替换后的完整片段。

**计划阶段已做的验证（不是"应该能跑"，是真跑过）**：Task 1 的模块与 10 条单测被原样抄到仓库外的临时沙箱跑过（`10 passed`）。另外用**真仓库的解析器与真 store**（`read_story_rule_documents` + `StoryStateStore`，全程只读、未改仓库任何字节）验证了接线假设：解析出的条目确实带 `name` / `kind` / `source_entry_key` / `marker`，`entity_natural_key("entities", …)` 给出 `("character", "甲")`，`_record_source_key` 与 `source_belongs_to` 可原样当参数传入；插入最上面时"甲"的记录 id 不变、删除最前一段时被标记清场的正是"甲"、改名+插入触发安全阀 —— 4 条全过。**这轮验证同时抓出并修掉了本计划原稿的两个错误**：一是趟次顺序（唯一同名被排在位置键之后，会让插入错位原样复现），二是上面那条幽灵用例的期望（分配器不该报幽灵，那是调用方的职责）。

**Type consistency**：`EntryDecision` 的字段（`matched` / `created` / `stale` / `ambiguous` / `warnings`）在 Task 2/3/4 里始终按同一形状消费；`assign_entries_to_records` 的关键字参数名（`record_type` / `stored_key` / `entry_natural_key` / `record_natural_key`）在 Task 1 定义、Task 2/3 原样调用，**不再有 `domain_match`**；`process_entity` 新增的 `assignment` / `entry_index` / `records` 三个参数在 Task 2 定义、Task 3 沿用同一命名。`AMBIGUOUS_REASON` 常量与 Task 4 测试里断言的字符串一致。

**已知的执行期风险**（写给实施者）

1. 趟次顺序错了就白做：唯一同名**必须**先于位置键；判"名字消失"**必须**用全部条目的名字集合。
2. `records` 参数的存在是为了让"分配时用的记录列表"和"按下标取记录时的列表"是同一份，不要退回到各自调 `store.list_entities(...)` 依赖返回同序。
3. 安全阀触发时该模块**一行都不动**：`created` 与 `stale` 都是空的，不要"顺手把能认领的也认了、把幽灵也删了"。
4. 全部改动落在别人的未入库文件上，动手前确认拆分重构已入库。

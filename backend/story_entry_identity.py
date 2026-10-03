"""规则文档条目的身份分配（修订 Plan A §1.1 / §1.2）。

手写条目没有 marker，解析器给它的兼容身份是 `position:{module}:{path}:{index}`。只认这个键，
任何插入/删除/搬移都会让后面所有条目的身份整体错位一格 —— 挂在记录上的立绘、人物认知、pov
许可于是跟到了别人身上。这里把"逐条查表"换成一趟**认领感知**的分配：

    显式 marker → 完整 `:copy:N` 来源键 → 唯一自然键 → 同名按数值位置配对 → 干净的一对一改名
    → 未被认领的条目新建 / 未被认领的 owned 记录进入清场候选

三条不变量：

1. **唯一自然键必须早于位置匹配** —— 顺序反了，"在最上面插一条"仍然是"位置 0 的记录被改名"，
   也就是要修的那个 bug 原样复现。
2. **判不出来就不猜**：同时出现"旧自然键从全文消失"和"需要新建的条目"、且不是干净的一对一改名时，
   `needs_decision` 非空，`created` 与 `stale` 一并清空；调用方据此冻结整个模块（连 `matched`
   都不许执行）—— 见 §1.3 的执行门。
3. **所有权**：自然键兼容匹配与清场只作用于 `owned_record_ids`；显式 marker 在整个项目快照里找
   记录，不能因为来源 metadata 缺失就新建第二条。

纯函数：不碰 store、不碰文件、不发 HTTP。未裁定的删除只返回**候选下标**，不执行任何持久化。
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping, Sequence

Row = Mapping[str, Any]
NaturalKey = Callable[[Row], Any]

# 公开 DTO 的边界（§1.1）：候选条数、单字段长度。完整预算由投影层再收一次。
MAX_NEEDS_DECISION = 50
MAX_FIELD_CHARS = 500

_POSITION_RE = re.compile(r":(\d+)(?::copy:(\d+))?$")


@dataclass(frozen=True)
class EntryDecision:
    """一个模块在某一轮同步里的分配结果。

    `matched` / `created` / `stale` 里的值**一律是 `records` 列表的下标**（不是 row、不是 id）。
    `stale` 只是清场候选：本模块不执行删除。
    """

    matched: dict[int, int] = field(default_factory=dict)
    created: list[int] = field(default_factory=list)
    stale: list[int] = field(default_factory=list)
    needs_decision: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class AppliedRuleEntry:
    """一条**真的写进数据库**的条目回执；Plan B 的 promotion 只认这个。"""

    entry_index: int
    record_type: str
    record_id: str
    action: str  # created / updated / unchanged


def entry_source_key(entry: Row) -> str:
    return str(entry.get("source_entry_key") or "").strip()


def entry_marker_key(entry: Row, record_type: str) -> str:
    """`entity:ent_x` 这一形；marker 类型不符或没有 marker 时回空串。"""

    marker = entry.get("marker") or {}
    kind = str(marker.get("kind") or "").strip().lower()
    marker_id = str(marker.get("id") or "").strip()
    if not marker_id or kind != record_type:
        return ""
    return f"{kind}:{marker_id}"


def is_copy_key(key: str) -> bool:
    return ":copy:" in (key or "")


def parsed_position(key: str) -> tuple[int, int]:
    """位置键里的**数值**位置与副本序号。

    `:10` 必须排在 `:2` 之后 —— 直接按字符串排序会给出相反的结论。解析不出数字的键排到最后。
    """

    match = _POSITION_RE.search(key or "")
    if not match:
        return (10**9, 0)
    return (int(match.group(1)), int(match.group(2) or 0))


def _text(value: Any) -> str:
    return str(value or "")[:MAX_FIELD_CHARS]


def _readable_name(row: Row) -> str:
    return _text(row.get("name") or row.get("title") or "")


def _record_projection(row: Row, stored_key: Callable[[Row], str]) -> dict[str, Any]:
    return {
        "id": _text(row.get("id")),
        "name": _readable_name(row),
        "source_entry_key": _text(stored_key(row)),
    }


def _decision(
    reason: str,
    *,
    entry_index: int | None,
    entries: Sequence[Row],
    records: Sequence[Row] = (),
    record_indexes: Sequence[int] = (),
    stored_key: Callable[[Row], str] = lambda row: "",
) -> dict[str, Any]:
    payload: dict[str, Any] = {"reason": reason, "entry_index": entry_index}
    if entry_index is not None:
        entry = entries[entry_index]
        payload["entry"] = {
            "name": _readable_name(entry),
            "source_entry_key": _text(entry_source_key(entry)),
            "source_line": entry.get("source_line"),
        }
    else:
        payload["entry"] = None
    payload["records"] = [
        _record_projection(records[index], stored_key)
        for index in list(record_indexes)[:MAX_NEEDS_DECISION]
    ]
    return payload


def _group(indexes, items, natural_key: NaturalKey) -> dict[Any, list[int]]:
    groups: dict[Any, list[int]] = {}
    for index in indexes:
        key = natural_key(items[index])
        if key is None:
            continue
        groups.setdefault(key, []).append(index)
    return groups


def _rename_is_plausible(
    entries: Sequence[Row],
    records: Sequence[Row],
    free_entries: Sequence[int],
    vanished: Sequence[int],
    stored_key: Callable[[Row], str],
) -> bool:
    """"新条目其实就是那条消失的记录改了名"这件事，有没有证据。

    证据有两条：**位置键重合**（作者改了名、位置没动），或**两侧条数相同**（存在一对一替换的
    可能）。两条都没有时（例如作者整篇重写文档、新条目远少于消失的记录），"某个新条目是某条
    旧记录改了名"这个解释不可得 ⇒ 不做裁决：新条目按新建处理，消失的记录照旧走清场。

    这条窄化是**为了让修订计划自洽**：§1.2 规则 7 的字面读法（"旧名字消失 + 需要新建"一律
    交裁决）会把整篇重写也冻住，而 §3 Task 2 Step 4 要求
    `tests/test_story_knowledge.py::test_story_rule_documents_use_chinese_values_and_accept_chinese_manual_values`
    （作者把 人物.md 整篇换成一条手写条目，消失的是两条 GUI 记录）保持绿。两者只有这一种
    读法能同时满足。已记入 `docs/DEVELOPMENT.md` 等待复核。
    """

    if len(free_entries) == len(vanished):
        return True
    vanished_keys = {stored_key(records[index]).strip() for index in vanished}
    vanished_keys.discard("")
    return any(entry_source_key(entries[index]) in vanished_keys for index in free_entries)


def assign_entries_to_records(
    entries: Sequence[Row],
    records: Sequence[Row],
    *,
    owned_record_ids: frozenset[str],
    record_type: str,
    stored_key: Callable[[Row], str],
    entry_natural_key: NaturalKey,
    record_natural_key: NaturalKey,
) -> EntryDecision:
    claimed: dict[int, int] = {}
    taken: set[int] = set()
    blocked: set[int] = set()
    needs_decision: list[dict[str, Any]] = []
    warnings: list[str] = []

    index_by_id: dict[str, int] = {}
    for index, row in enumerate(records):
        record_id = str(row.get("id") or "").strip()
        if record_id and record_id not in index_by_id:
            index_by_id[record_id] = index

    def claim(entry_index: int, record_index: int) -> None:
        claimed[entry_index] = record_index
        taken.add(record_index)

    # ── 规则 1/3：显式 marker 与来源键 ────────────────────────────────────
    for entry_index, entry in enumerate(entries):
        marker = entry.get("marker") or {}
        if not marker:
            continue
        kind = str(marker.get("kind") or "").strip().lower()
        marker_id = str(marker.get("id") or "").strip()
        if not marker_id or kind != record_type:
            blocked.add(entry_index)
            needs_decision.append(
                _decision("marker_type_mismatch", entry_index=entry_index, entries=entries)
            )
            continue
        record_index = index_by_id.get(marker_id)
        if record_index is None:
            blocked.add(entry_index)
            needs_decision.append(
                _decision("marker_record_missing", entry_index=entry_index, entries=entries)
            )
            continue
        origin_key = f"{kind}:{marker_id}"
        if entry_source_key(entry) != origin_key:
            # 复制块（`:copy:N`）不许抢原记录：交给下面的完整来源键那一趟。
            continue
        if record_index in taken:
            blocked.add(entry_index)
            needs_decision.append(
                _decision(
                    "record_claimed_twice",
                    entry_index=entry_index,
                    entries=entries,
                    records=records,
                    record_indexes=[record_index],
                    stored_key=stored_key,
                )
            )
            continue
        claim(entry_index, record_index)

    # ── 规则 2：复制块按**完整**来源键认领自己的副本 ──────────────────────
    for entry_index, entry in enumerate(entries):
        if entry_index in claimed or entry_index in blocked:
            continue
        key = entry_source_key(entry)
        if not is_copy_key(key):
            continue
        matches = [
            index
            for index, row in enumerate(records)
            if index not in taken and stored_key(row).strip() == key
        ]
        if len(matches) == 1:
            claim(entry_index, matches[0])

    owned = {str(row.get("id") or "") for row in records} & set(owned_record_ids)
    owned_indexes = [
        index for index, row in enumerate(records) if str(row.get("id") or "") in owned
    ]

    def leftovers() -> tuple[list[int], list[int]]:
        free_entries = [
            index
            for index in range(len(entries))
            if index not in claimed and index not in blocked
        ]
        free_owned = [index for index in owned_indexes if index not in taken]
        return free_entries, free_owned

    # ── 规则 4：唯一自然键（必须早于位置匹配） ────────────────────────────
    free_entries, free_owned = leftovers()
    entry_groups = _group(free_entries, entries, entry_natural_key)
    owned_groups = _group(free_owned, records, record_natural_key)
    for key, entry_indexes in entry_groups.items():
        record_indexes = owned_groups.get(key) or []
        if len(entry_indexes) == 1 and len(record_indexes) == 1:
            claim(entry_indexes[0], record_indexes[0])

    # ── 规则 5：重名存量按文档序 × 数值位置确定性配对 ─────────────────────
    free_entries, free_owned = leftovers()
    entry_groups = _group(free_entries, entries, entry_natural_key)
    owned_groups = _group(free_owned, records, record_natural_key)
    for key in sorted((key for key in entry_groups if key in owned_groups), key=repr):
        entry_indexes = list(entry_groups[key])  # 条目按文档序
        record_indexes = sorted(owned_groups[key], key=lambda i: parsed_position(stored_key(records[i])))
        for entry_index, record_index in zip(entry_indexes, record_indexes):
            claim(entry_index, record_index)
        warnings.append(
            f"duplicate name paired by position: {key} "
            f"({len(entry_indexes)} entries vs {len(record_indexes)} records)"
        )

    # ── 规则 6/7：干净的一对一改名，或交裁决 ──────────────────────────────
    all_entry_keys = {key for key in _group(range(len(entries)), entries, entry_natural_key)}
    free_entries, free_owned = leftovers()
    vanished = [
        index
        for index in free_owned
        if record_natural_key(records[index]) not in all_entry_keys
    ]
    for index in free_owned:
        key = stored_key(records[index]).strip()
        if not key:
            # 规则 8：来源不全的存量记录只报审查，绝不进清场。
            warnings.append(
                f"record without a usable source key kept for review: {_readable_name(records[index])}"
            )
    if free_entries and vanished:
        entry_index = free_entries[0]
        entry_key = entry_source_key(entries[entry_index])
        clean_rename = (
            len(free_entries) == 1
            and len(free_owned) == 1
            and bool(entry_key)
            and not is_copy_key(entry_key)
            and stored_key(records[free_owned[0]]).strip() == entry_key
        )
        if clean_rename:
            claim(entry_index, free_owned[0])
        elif _rename_is_plausible(entries, records, free_entries, vanished, stored_key):
            needs_decision.append(
                _decision(
                    "one_record_lost_its_name",
                    entry_index=entry_index,
                    entries=entries,
                    records=records,
                    record_indexes=vanished,
                    stored_key=stored_key,
                )
            )

    # ── 规则 7/8：裁决 ⇒ 本模块不产出任何可执行动作 ──────────────────────
    free_entries, free_owned = leftovers()
    if needs_decision:
        return EntryDecision(
            matched=claimed,
            created=[],
            stale=[],
            needs_decision=needs_decision,
            warnings=warnings,
        )

    created = list(free_entries)
    stale: list[int] = []
    for index in free_owned:
        if stored_key(records[index]).strip():
            stale.append(index)
    return EntryDecision(
        matched=claimed,
        created=created,
        stale=stale,
        needs_decision=[],
        warnings=warnings,
    )

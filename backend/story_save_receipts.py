"""稳定 promotion 操作与可重放回执（修订 Plan B §1.2 / §1.3 / §3 Task 3）。

本模块目前只落下协调器要用的两块**纯逻辑**（先钉住契约，再往上长协调器）：

1. **稳定 ID**：`story_rule_receipt_id` 把 project/document/author-operation 哈希成
   `story-rule-receipt:<digest>`，不把不受限的用户标识拼进对外可见的字符串；promotion ID 由它派生
   （`story-marker:<digest>`），于是"同一次作者保存只允许一次子写入"可以用 ID 本身表达与校验。
2. **公开白名单投影**：`project_public_receipt` 只放行 §1.2 里那几项，内部字段（`source_content`、
   `byte_fingerprint`、调试对象等）一律不外发 —— 与 §1.2 的公开 DTO 预算一致。

尚未实现（Task 3 的其余部分）：`coordinate_saved_rule_document` / `read_rule_save_receipt`、
receipt journal 的领取与终态 CAS、五类故障窗口的恢复语义。
"""

from __future__ import annotations

import hashlib
from typing import Any, Mapping

RECEIPT_ID_PREFIX = "story-rule-receipt:"
PROMOTION_ID_PREFIX = "story-marker:"

#: 对外可见的回执字段白名单（§1.2）。
PUBLIC_RECEIPT_KEYS = (
    "status",
    "receipt_id",
    "author_operation_id",
    "trigger_module",
    "needs_decision",
    "warnings",
    "blocked_dependency",
    "promotion",
)
#: promotion.documents[path] 的白名单（`source_content` / `byte_fingerprint` 不外发）。
PUBLIC_PROMOTION_KEYS = (
    "document_id",
    "promotion_id",
    "status",
    "source_fingerprint",
    "content_fingerprint",
    "edits",
)
#: promotion 自身的白名单。
PUBLIC_PROMOTION_FIELDS = ("documents", "skipped")


def _digest(*parts: str) -> str:
    joined = "\x1f".join(str(part) for part in parts)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:32]


def story_rule_receipt_id(project_id: str, document_id: str, author_operation_id: str) -> str:
    """父操作（作者那次保存）对应的稳定回执 ID。

    拼的是哈希，不是原始标识：重试得到同一个 ID，但对外字符串里读不出 project/document/operation。
    """

    return RECEIPT_ID_PREFIX + _digest(project_id, document_id, author_operation_id)


def promotion_id_for(receipt_id: str) -> str:
    """由回执 ID 派生的稳定子操作 ID（一次作者保存最多一次 marker 补写）。"""

    return PROMOTION_ID_PREFIX + _digest(receipt_id, "promotion")


def project_public_receipt(receipt: Mapping[str, Any]) -> dict[str, Any]:
    """把内部回执投影成可外发的白名单 DTO；未知字段一律丢弃。"""

    public: dict[str, Any] = {}
    for key in PUBLIC_RECEIPT_KEYS:
        if key not in receipt:
            continue
        value = receipt[key]
        if key != "promotion" or not isinstance(value, Mapping):
            public[key] = value
            continue
        promotion: dict[str, Any] = {}
        for field in PUBLIC_PROMOTION_FIELDS:
            if field not in value:
                continue
            promotion[field] = value[field]
        documents = promotion.get("documents")
        if isinstance(documents, Mapping):
            promotion["documents"] = {
                str(path): {
                    field: document[field]
                    for field in PUBLIC_PROMOTION_KEYS
                    if field in document
                }
                for path, document in documents.items()
                if isinstance(document, Mapping)
            }
        public["promotion"] = promotion
    return public


#: 协调器的决策码（稳定 code，不是副作用）。
PROMOTION_START = "start"
PROMOTION_REPLAY = "replay"
PROMOTION_PENDING = "pending"
PROMOTION_OUTCOME_UNKNOWN = "outcome_unknown"
PROMOTION_SOURCE_MISMATCH = "source_mismatch"
PROMOTION_RECEIPT_TOO_LARGE = "receipt_too_large"
PROMOTION_LEGACY_RECEIPT_UNAVAILABLE = "legacy_receipt_unavailable"


def promotion_decision(
    *,
    receipt_state: str,
    current_text: str,
    saved_snapshot: str | None,
    plan_bytes: int,
    budget_bytes: int,
    child_operation_state: str = "none",
    child_result_complete: bool = False,
    receipt_protocol_version: int | None = 1,
) -> str:
    """由「父回执状态 + 子操作状态 + 当前正文 + 计划大小」决定下一步（§1.3 规则 3/5/6/7 的纯函数形态）。

    `receipt_state`：`none`（该父操作从未启动 promotion）/ `intent`（计划已落盘、文件未确认）/
    `running` / `applied` / `unknown`。返回值是**决策码**：真正的领取、写入与终态 CAS 由协调器与
    receipt repository 完成，这里只把规则钉死，便于单测与复核。
    """

    if receipt_protocol_version is None:
        # 旧 operation 没有新式 receipt：这是"协议不存在"，不是"回执丢了"。明确告知，由客户端重新
        # 读取磁盘版本走既有差异处理；**不合成历史 promotion**，也不为旧操作伪造版本声明。
        return PROMOTION_LEGACY_RECEIPT_UNAVAILABLE
    if receipt_state == "applied":
        # 已完成的父操作只许**重放**已持久化的回执，绝不按最新正文重算行号。
        return PROMOTION_REPLAY
    if receipt_state in {"intent", "running"}:
        # 计划已落盘、文件尚未确认：重启窗口里只给可见的 pending，不重领、不重写标记。
        return PROMOTION_PENDING
    if receipt_state == "unknown":
        # 只有"子操作确实 applied 且记录完整"才算有证据；否则保持未知，不盲目重试。
        if child_operation_state == "applied" and child_result_complete:
            return PROMOTION_REPLAY
        return PROMOTION_OUTCOME_UNKNOWN
    if plan_bytes > budget_bytes:
        # 规则 3：计划超限先返回 skipped，**不写文件**。
        return PROMOTION_RECEIPT_TOO_LARGE
    if saved_snapshot is None or current_text != saved_snapshot:
        # 规则 6：无回执 = 父操作尚未启动 promotion；只有当前文本仍等于父操作保存的快照才允许启动，
        # 否则不去处理别人的新版本。
        return PROMOTION_SOURCE_MISMATCH
    return PROMOTION_START


#: 记录类型 → 它所属的解析集合（world 与 entities 都产出 entity，靠模块区分）。
COLLECTION_BY_RECORD_TYPE = {
    "relationship": "relationships",
    "fact": "facts",
    "thread": "threads",
}


def collection_for_record_type(record_type: str, module: str) -> str | None:
    """记录类型 + 触发模块 → 解析结果里的集合名；不认识就回 `None`（调用方跳过，不猜）。"""

    if record_type == "entity":
        return "world" if module == "world" else "entities"
    return COLLECTION_BY_RECORD_TYPE.get(record_type)


def bound_entries_from_applied(
    applied: Any, entries_by_collection: Any, *, module: str
) -> list[Any]:
    """把 Plan A 的**真实成功回执**（`applied_entries`）变成补写计划要的绑定。

    只用回执里的 `entry_index` 取同快照条目 —— **不**按名字/位置反查记录，这正是"稳定身份"的前提。
    下标越界或记录类型不认识的条目直接跳过（宁可少补一个 marker，也不补错地方）。
    """

    from .story_marker_promotion import BoundRuleEntry

    bound: list[Any] = []
    for item in applied or ():
        record_type = str(getattr(item, "record_type", "") or "")
        record_id = str(getattr(item, "record_id", "") or "")
        collection = collection_for_record_type(record_type, module)
        if collection is None or not record_id:
            continue
        rows = list((entries_by_collection or {}).get(collection) or [])
        entry_index = int(getattr(item, "entry_index", -1))
        if not 0 <= entry_index < len(rows):
            continue
        bound.append(
            BoundRuleEntry(collection, entry_index, rows[entry_index], record_type, record_id)
        )
    return bound


def bounded_promotion_payload(plan: Any) -> dict[str, Any]:
    """把一份计划压成**有界**的持久化 payload：插入清单 + 指纹 + 预期绑定。

    §1.3 规则 3：文件副作用之前必须先持久化计划，但**禁止持久化完整正文** —— 所以
    `source_content` 永远不进 payload；预算也是按这份 payload 的大小算的（见 `plan_bytes`）。
    """

    return {
        "module": str(getattr(plan, "module", "") or ""),
        "path": str(getattr(plan, "path", "") or ""),
        "source_fingerprint": str(getattr(plan, "source_fingerprint", "") or ""),
        "byte_fingerprint": str(getattr(plan, "byte_fingerprint", "") or ""),
        "edits": [dict(edit) for edit in (getattr(plan, "edits", ()) or ())],
        "expected_bindings": [
            dict(binding) for binding in (getattr(plan, "expected_bindings", ()) or ())
        ],
    }


def plan_bytes(plan: Any) -> int:
    """计划的公开预算口径：有界 payload 的 UTF-8 字节数（**与正文大小无关**）。"""

    import json

    return len(json.dumps(bounded_promotion_payload(plan), ensure_ascii=False).encode("utf-8"))


def _plan_field(item: Any, name: str, default: Any = "") -> Any:
    """计划里的条目既可能是 dict（持久化 payload），也可能是 BoundRuleEntry（内存对象）。"""

    if isinstance(item, Mapping):
        return item.get(name, default)
    return getattr(item, name, default)


def expected_binding_problems(expected_bindings: Any, bindings: Any) -> list[str]:
    """校验"条目与 marker 的一一映射"（§1.1）：**不能只比条目数**。

    `expected_bindings` 是计划里持久化的那条映射，`bindings` 是这一次真正要写的绑定。两者必须一一
    对应：少一条、多一条、重复、或同一下标指向了别的记录，都要给出稳定 code 的问题，让调用方拒绝
    落盘 —— 数量相同但身份不同，正是"错位"最危险的样子。
    """

    def key_of(item: Any) -> tuple[Any, ...]:
        index = _plan_field(item, "entry_index", -1)
        try:
            index = int(index)
        except (TypeError, ValueError):
            index = -1
        return (
            str(_plan_field(item, "collection") or ""),
            index,
            str(_plan_field(item, "record_type") or ""),
            str(_plan_field(item, "record_id") or ""),
        )

    problems: list[str] = []
    expected_keys = [key_of(item) for item in expected_bindings or ()]
    binding_keys = [key_of(item) for item in bindings or ()]
    for label, keys in (("expected", expected_keys), ("binding", binding_keys)):
        seen: set[tuple[Any, ...]] = set()
        for key in keys:
            if key in seen:
                problems.append(f"binding_duplicate: {label}:{key[0]}[{key[1]}]")
            seen.add(key)
    expected_set, binding_set = set(expected_keys), set(binding_keys)
    for key in sorted(expected_set - binding_set):
        problems.append(f"binding_missing: {key[0]}[{key[1]}] -> {key[2]}:{key[3]}")
    for key in sorted(binding_set - expected_set):
        problems.append(f"binding_unexpected: {key[0]}[{key[1]}] -> {key[2]}:{key[3]}")
    return problems


STATUS_SYNCED = "synced"
STATUS_BLOCKED_DEPENDENCY = "blocked_dependency"


def build_rule_save_receipt(
    *,
    project_id: str,
    document_id: str,
    author_operation_id: str,
    trigger_module: str,
    status: str = STATUS_SYNCED,
    promotion_documents: Mapping[str, Mapping[str, Any]] | None = None,
    skipped: Any = (),
    needs_decision: Any = (),
    warnings: Any = (),
    blocked_dependency: Any = None,
) -> dict[str, Any]:
    """组装一次作者保存的**内部**回执（§1.2 的形状）；对外仍必须过 `project_public_receipt`。

    promotion ID **由 receipt ID 派生**，不接受调用方自带：同一次作者保存最多一次子写入这条约束
    写在 ID 里，所以这里对每个文档强制覆盖 `promotion_id`。
    """

    receipt_id = story_rule_receipt_id(project_id, document_id, author_operation_id)
    receipt: dict[str, Any] = {
        "status": str(status),
        "receipt_id": receipt_id,
        "author_operation_id": str(author_operation_id),
        "trigger_module": str(trigger_module),
        "needs_decision": list(needs_decision),
        "warnings": list(warnings),
    }
    if blocked_dependency is not None:
        receipt["blocked_dependency"] = blocked_dependency
    if promotion_documents is not None:
        promotion_id = promotion_id_for(receipt_id)
        receipt["promotion"] = {
            "documents": {
                str(path): {**dict(document), "promotion_id": promotion_id}
                for path, document in promotion_documents.items()
            },
            "skipped": list(skipped),
        }
    return receipt

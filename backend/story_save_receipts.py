"""稳定 promotion 操作与可重放回执（修订 Plan B §1.2 / §1.3 / §3 Task 3）。

**纯逻辑**（先钉住契约，再往上长协调器）：

1. **稳定 ID**：`story_rule_receipt_id` 把 project/document/author-operation 哈希成
   `story-rule-receipt:<digest>`，不把不受限的用户标识拼进对外可见的字符串；promotion ID 由它派生
   （`story-marker:<digest>`），于是"同一次作者保存只允许一次子写入"可以用 ID 本身表达与校验。
2. **公开白名单投影**：`project_public_receipt` 只放行 §1.2 里那几项，内部字段（`source_content`、
   `byte_fingerprint`、调试对象等）一律不外发 —— 与 §1.2 的公开 DTO 预算一致。
3. 决策核心与绑定/预算/协议边界（`promotion_decision`、`bound_entries_from_applied`、
   `bounded_promotion_payload`、`expected_binding_problems`、`build_rule_save_receipt` 等）。

**协调器**（§1.3 的七条串行落地）：`coordinate_saved_rule_document` 取当前正文 →
`promotion_decision` 决定动作 →（start 时）`bound_entries_from_applied` → `plan_marker_edits`
→ 有界计划落 journal → `apply_marker_edits` → `service.save_path` **一次**子写入 → 终态回执。
`read_rule_save_receipt` 只读回放（不跑同步、不"顺便自愈"文件）。

**已实现**（Task 3 的其余部分）：稳定 ID、公开投影、决策核心、绑定适配、有界 payload/预算、
legacy 边界与一一映射校验、协调器、receipt journal 的领取与终态 CAS、五类故障窗口的恢复语义。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

RECEIPT_ID_PREFIX = "story-rule-receipt:"
PROMOTION_ID_PREFIX = "story-marker:"

#: 作者那一次保存的 journal 里，新协议的版本声明键（§1.3）。它决定"该有回执却没写下来"
#: 与"旧 operation 从来没有回执"是两回事，不能合成一种。
RECEIPT_VERSION_KEY = "story_rule_receipt_version"
RECEIPT_ID_KEY = "story_rule_receipt_id"
RECEIPT_PROTOCOL_VERSION = 1

#: 子操作（marker 补写）在 receipt journal 里的 kind。终态 CAS **只**认它。
RECEIPT_KIND = "story_rule_sync_receipt"

#: 回执自身可以出现的终态/中间态（journal `document_operations.status` 的字面值）。
RECEIPT_RUNNING = "running"
RECEIPT_APPLIED = "applied"
RECEIPT_UNKNOWN = "outcome_unknown"
#: `promotion_decision` 的 `receipt_state` 词汇表（与 journal 状态名**不同**：那个纯函数
#: 用 `none`/`intent`/`running`/`applied`/`unknown`）。两套名字都由这里翻译，避免各自散落。
DECISION_STATE_NONE = "none"
DECISION_STATE_INTENT = "intent"
DECISION_STATE_RUNNING = "running"
DECISION_STATE_APPLIED = "applied"
DECISION_STATE_UNKNOWN = "unknown"

#: promotion 的文档级状态码（§1.2 的稳定 code，不是异常文本）。
PROMOTION_STATUS_APPLIED = "applied"
PROMOTION_STATUS_CAS_CONFLICT = "cas_conflict"
PROMOTION_STATUS_INVALID_PLAN = "invalid_plan"
PROMOTION_STATUS_RECEIPT_TOO_LARGE = "receipt_too_large"
PROMOTION_STATUS_PENDING = "pending"
PROMOTION_STATUS_OUTCOME_UNKNOWN = "outcome_unknown"
PROMOTION_STATUS_SOURCE_MISMATCH = "source_mismatch"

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

#: 记录类型 → 它所属的解析集合（world 与 entities 都产出 entity，靠模块区分）。
COLLECTION_BY_RECORD_TYPE = {
    "relationship": "relationships",
    "fact": "facts",
    "thread": "threads",
}

#: 有界计划的预算（UTF-8 字节）。§1.3 规则 3：超限先返回 skipped，**不写文件**。
PLAN_BUDGET_BYTES = 65536


def byte_fingerprint(content: str) -> str:
    """正文原始 UTF-8 字节的 sha256（§1.1 的 `byte_fingerprint`）。

    它只用来发现"计划准备后字节漂移"，**不**替代既有的 `content_fingerprint` 语义 ——
    后者是产品各处（含 HTTP CAS）对同一段文本的既有口径。
    """

    return hashlib.sha256(content.encode("utf-8")).hexdigest()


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
        field = item.get if isinstance(item, Mapping) else lambda name, default="": getattr(item, name, default)
        record_type = str(field("record_type", "") or "")
        record_id = str(field("record_id", "") or "")
        collection = collection_for_record_type(record_type, module)
        if collection is None or not record_id:
            continue
        rows = list((entries_by_collection or {}).get(collection) or [])
        entry_index = int(field("entry_index", -1))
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


def coordinate_saved_rule_document(
    service: Any,
    save_result: Mapping[str, Any],
    saved_content: str,
    *,
    response_mode: str,
) -> dict[str, Any] | None:
    """作者保存成功后协调一次 marker 补写，返回**内部**回执（对外仍要过白名单投影）。

    §1.3 的七条在这里串行落地，顺序不能换：

    1. 稳定 receipt ID 由 (project, document, author_operation) 哈希得到，promotion ID 由它派生；
    2. 先 `begin` 领取 receipt（并发同 operation 只有一个赢家）；
    3. 任何文件副作用之前把**有界**计划 + 指纹 + expected_bindings 落盘，禁止持久化完整正文；
    4. 用稳定 promotion ID 通过 `service.save_path` 执行**唯一一次**子写入；
    5. 子写入成功而回执 finalize 失败 ⇒ 查子 journal，只有"applied 且记录完整"才恢复回执；
    6. 没有回执时只有当前正文仍等于父操作保存的快照才允许启动，否则 `source_mismatch`；
    7. 终态用条件 CAS 写入（`update_operation_state`），绝不把 unknown 覆盖成 applied。

    `response_mode == "editor"` 要求 `saved_content` 与那次保存实际落盘的正文逐字一致；
    `"information"` 允许插件（`/api/notes`）之后的实际正文，代价是同一个入口不再自动成为
    编辑器可贴的快照 —— 取哪个当 snapshot 必须由调用方明说。

    返回 `None` 表示这次保存与规则补写无关（不是四份根规则文档，或旧协议 operation）。
    """

    from .document_service import DocumentService
    from .story_documents import content_fingerprint
    from .story_rule_documents import story_rule_module_for_path

    result: Mapping[str, Any] = save_result or {}
    if not isinstance(service, DocumentService):
        return None
    if str(result.get("status") or "") != RECEIPT_APPLIED:
        # 只有真的 applied 的那一次保存才有资格排队补写；别的状态是调用方的错误。
        return None
    document_id = str(result.get("document_id") or "")
    operation_id = str(result.get("operation_id") or "")
    if not document_id or not operation_id:
        return None
    document = service.documents.get(document_id)
    if document is None:
        return None
    path = str(document.get("path") or "")
    module = story_rule_module_for_path(path)
    if module is None:
        return None  # 普通文稿不产生回执
    protocol_declared = RECEIPT_VERSION_KEY in result or RECEIPT_ID_KEY in result
    if not protocol_declared:
        # 旧 operation：明确告知协议不存在，不合成历史 promotion（§1.3 规则 6 的边界）。
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_BLOCKED_DEPENDENCY,
            promotion_status=PROMOTION_LEGACY_RECEIPT_UNAVAILABLE,
            warnings=["legacy_receipt_unavailable"],
        )

    receipt_id = story_rule_receipt_id(service.store.project_id, document_id, operation_id)
    if response_mode == "editor":
        # 编辑器路径：body 就是作者发来的那一份，它必须与这次保存实际落盘的内容逐字一致。
        snapshot = saved_content
    elif response_mode == "information":
        # 信息型路径：插件可能改过正文，计划要对**实际落盘**的那一份生成。
        snapshot = service.read_text(document_id) or saved_content
    else:
        raise ValueError(f"unsupported response_mode: {response_mode!r}")

    saved_fingerprint = str(result.get("content_fingerprint") or "")
    if saved_fingerprint and content_fingerprint(snapshot) != saved_fingerprint:
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_SOURCE_MISMATCH,
            source_fingerprint=saved_fingerprint,
            content_fingerprint=saved_fingerprint,
        )

    # §1.1：计划必须与**这一次**读取到的正文同源。正文级指纹只看得见规范化后的文本；
    # 换行符（CRLF）这类字节漂移只有原始字节指纹看得见，必须在任何写入之前拒绝 ——
    # 否则我们会拿一份"对不上盘上字节"的计划去授权 CAS。只在真要重算计划的路径上比较：
    # 已有终局回执的路径本来就只重放/恢复，不该因为文件早已被补过 marker 而误报。
    byte_drift = False
    parent_problem = _parent_operation_problem(service, save_result=result)
    if parent_problem is not None:
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=parent_problem,
        )

    # 规则 2/5/6/7 的状态全部取自**回执自己**那一行，而不是父操作行：父操作是否已知
    # outcome 不改变"子写入是不是已经有终局证据"。
    receipt_state = _receipt_state(service, receipt_id)
    child = _child_state(service, receipt_id)
    persisted = _load_receipt(service, receipt_id)

    plan: Any = None
    plan_size = 0
    plan_problems: list[str] = []
    if receipt_state == DECISION_STATE_UNKNOWN and not child["complete"]:
        # unknown 且没有完整证据：不算计划、不进 journal，只报可见的未知（规则 5/7）。
        pass
    elif receipt_state in {DECISION_STATE_NONE, DECISION_STATE_UNKNOWN}:
        # 只有"还没有终局记录"的回执才值得重算计划；intent/running/applied 一律只看既有记录。
        plan, plan_size, plan_problems = _prepare_promotion_plan(
            service,
            module=module,
            path=path,
            snapshot=snapshot,
            save_result=result,
        )
        raw_text = _read_raw_text(service, document_id)
        byte_drift = raw_text is not None and byte_fingerprint(raw_text) != plan.byte_fingerprint

    if receipt_state in {DECISION_STATE_INTENT, DECISION_STATE_RUNNING} and child["complete"]:
        # 规则 5：marker 写成功、回执 finalization 失败。子操作 applied 且记录完整 ⇒ 按稳定
        # promotion ID 恢复回执（独立恢复入口）；这才是"不重新插 marker 也能收口"的那条路。
        return _recover_receipt(
            service,
            receipt_id=receipt_id,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
        )

    if byte_drift:
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_STATUS_SOURCE_MISMATCH,
            source_fingerprint=plan.source_fingerprint,
            content_fingerprint=content_fingerprint(snapshot),
        )

    decision = promotion_decision(
        receipt_state=receipt_state,
        current_text=snapshot,
        saved_snapshot=snapshot,
        plan_bytes=plan_size,
        budget_bytes=PLAN_BUDGET_BYTES,
        child_operation_state=child["state"],
        child_result_complete=child["complete"],
        receipt_protocol_version=RECEIPT_PROTOCOL_VERSION,
    )
    if decision == PROMOTION_REPLAY:
        if persisted is not None:
            return persisted  # 规则 6：只重放已持久化的回执，不按最新正文重算行号
        return _recover_receipt(
            service,
            receipt_id=receipt_id,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
        )
    if decision in {PROMOTION_PENDING, PROMOTION_OUTCOME_UNKNOWN}:
        # 规则 5/7：有意图、无终局证据时只报可见的中间态，**不再插 marker**。
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=(
                PROMOTION_STATUS_PENDING
                if decision == PROMOTION_PENDING
                else PROMOTION_STATUS_OUTCOME_UNKNOWN
            ),
        )
    if decision == PROMOTION_SOURCE_MISMATCH:
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_STATUS_SOURCE_MISMATCH,
        )
    if decision == PROMOTION_RECEIPT_TOO_LARGE:
        # 规则 3：超限先返回 skipped。计划本身不进 journal —— 它已经超预算了。
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_STATUS_RECEIPT_TOO_LARGE,
            source_fingerprint=content_fingerprint(snapshot),
            content_fingerprint=content_fingerprint(snapshot),
        )

    if plan_problems:
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_STATUS_INVALID_PLAN,
            warnings=list(plan_problems),
            source_fingerprint=content_fingerprint(snapshot),
            content_fingerprint=content_fingerprint(snapshot),
        )
    assert plan is not None  # decision == start 只可能来自 receipt_state none/unknown
    return _run_promotion(
        service,
        plan=plan,
        receipt_id=receipt_id,
        document_id=document_id,
        operation_id=operation_id,
        module=module,
        snapshot=snapshot,
    )


def _build_receipt(
    service: Any,
    *,
    document_id: str,
    operation_id: str,
    module: str,
    status: str,
    promotion_status: str,
    warnings: Any = (),
    source_fingerprint: str = "",
    content_fingerprint: str = "",
) -> dict[str, Any]:
    path = str((service.documents.get(document_id) or {}).get("path") or "")
    edits: list[dict[str, Any]] = []
    receipt = build_rule_save_receipt(
        project_id=service.store.project_id,
        document_id=document_id,
        author_operation_id=operation_id,
        trigger_module=module,
        status=status,
        warnings=list(warnings),
        promotion_documents={
            path: {
                "document_id": document_id,
                "status": promotion_status,
                "source_fingerprint": source_fingerprint or content_fingerprint,
                "content_fingerprint": content_fingerprint or source_fingerprint,
                "edits": edits,
            }
        },
    )
    return receipt


def _receipt_internal(
    service: Any,
    *,
    receipt_id: str,
    document_id: str,
    operation_id: str,
    module: str,
    promotion_status: str,
    source_fingerprint: str,
    content_fingerprint: str,
    edits: Any,
    expected_bindings: Any = (),
    plan: Mapping[str, Any] | None = None,
    warnings: Any = (),
) -> dict[str, Any]:
    """内部回执 = §1.2 的公开形状 + 只留在 journal 里的绑定/计划。"""

    path = str((service.documents.get(document_id) or {}).get("path") or "")
    receipt = build_rule_save_receipt(
        project_id=service.store.project_id,
        document_id=document_id,
        author_operation_id=operation_id,
        trigger_module=module,
        status=STATUS_SYNCED,
        warnings=list(warnings),
        promotion_documents={
            path: {
                "document_id": document_id,
                "status": promotion_status,
                "source_fingerprint": source_fingerprint,
                "content_fingerprint": content_fingerprint,
                "edits": [dict(edit) for edit in edits],
            }
        },
    )
    receipt["document_id"] = document_id
    receipt["path"] = path
    receipt["module"] = module
    receipt["expected_bindings"] = [dict(item) for item in expected_bindings]
    if plan is not None:
        receipt["plan"] = dict(plan)
    return receipt


def _prepare_promotion_plan(
    service: Any,
    *,
    module: str,
    path: str,
    snapshot: str,
    save_result: Mapping[str, Any],
) -> tuple[Any, int, list[str]]:
    """把 Plan A 的真实成功回执变成一份计划：`(plan, budget_bytes, problems)`。

    `problems` 非空时调用方**不许**落盘（与 `plan_marker_edits` 的契约一致）。
    条目一律按 `entry_index` 从**保存快照**里取，绝不按名字反查记录。
    """

    from .story_documents import content_fingerprint
    from .story_marker_promotion import DocumentPromotionPlan, plan_marker_edits

    project_id = service.store.project_id
    applied = _applied_entries(save_result, module)
    entries_by_collection = parsed_collections(module, snapshot, project_id, path)
    bindings = bound_entries_from_applied(applied, entries_by_collection, module=module)
    expected = [
        {
            "collection": binding.collection,
            "entry_index": binding.entry_index,
            "record_type": binding.record_type,
            "record_id": binding.record_id,
        }
        for binding in bindings
    ]

    problems: list[str] = []
    edits: list[dict[str, Any]] = []
    if applied:
        reparse = story_rule_reparser(project_id, module, path)
        if reparse is None:
            problems = ["self_check_unavailable: parse_story_rule_content is not available"]
        else:
            edits, problems = plan_marker_edits(
                module,
                snapshot,
                bindings,
                project_id=project_id,
                path=path,
                reparse=reparse,
            )
        if not problems:
            # §1.1：条目与 marker 必须**一一映射**，数量相同但身份不同同样拒绝。
            problems = expected_binding_problems(expected, bindings)
    if problems:
        edits = []

    plan = DocumentPromotionPlan(
        module=module,
        path=path,
        project_id=project_id,
        source_content=snapshot,
        source_fingerprint=content_fingerprint(snapshot),
        byte_fingerprint=byte_fingerprint(snapshot),
        edits=tuple(edits),
        expected_bindings=tuple(expected),
    )
    return plan, plan_bytes(plan), list(problems)


def _run_promotion(
    service: Any,
    *,
    plan: Any,
    receipt_id: str,
    document_id: str,
    operation_id: str,
    module: str,
    snapshot: str,
) -> dict[str, Any]:
    """§1.3 规则 3/4/5/7：先持久化计划，再写一次文件，最后用 CAS 落终态。"""

    from .story_documents import content_fingerprint
    from .story_marker_promotion import apply_marker_edits

    path = plan.path
    promotion_id = promotion_id_for(receipt_id)
    payload = bounded_promotion_payload(plan)
    promoted = apply_marker_edits(snapshot, plan.edits) if plan.edits else snapshot
    intent = {
        "kind": "promotion_intent",
        "receipt_id": receipt_id,
        "promotion_id": promotion_id,
        "parent_operation_id": operation_id,
        "document_id": document_id,
        "module": module,
        "path": path,
        "plan": payload,
    }
    begun = service.documents.begin_rule_receipt(
        receipt_id,
        document_id=document_id,
        path=path,
        parent_operation_id=operation_id,
        intent=intent,
    )
    if begun.get("operation") is not None and not begun.get("owner"):
        # 另一个并发调用者已经领了这一份 receipt：只报可见的中间态，不抢着写。
        return _terminal_or_pending(
            service,
            receipt_id=receipt_id,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
        )
    # 这一份回执自己的 args hash：终态 CAS 也要按住它，别人换过计划就不许替它收口。
    # 刚建的行返回 operation=None，所以从已落盘的那一行读回来（单一事实来源）。
    stored_row = service.operation_status(receipt_id) or {}
    receipt_args_hash = str(stored_row.get("args_hash") or operation_id)

    if not plan.edits or promoted == snapshot:
        # 没有什么要补：不产生子写入。回执仍要落终态，否则重放会永远看到 running。
        receipt = _receipt_internal(
            service,
            receipt_id=receipt_id,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            promotion_status=PROMOTION_STATUS_APPLIED,
            source_fingerprint=plan.source_fingerprint,
            content_fingerprint=content_fingerprint(snapshot),
            edits=[],
            expected_bindings=plan.expected_bindings,
            plan=payload,
        )
        _persist_applied_receipt(
            service, receipt_id=receipt_id, receipt=receipt, args_hash=receipt_args_hash
        )
        return receipt

    child = None
    write_error: str | None = None
    try:
        child = service.save_path(
            path,
            promoted,
            expected_fingerprint=plan.source_fingerprint,
            operation_id=promotion_id,
            author="story-sync",
            operation_result_extra={
                "receipt_id": receipt_id,
                "parent_operation_id": operation_id,
                "source_fingerprint": plan.source_fingerprint,
                "content_fingerprint": content_fingerprint(promoted),
                "edits": [dict(edit) for edit in plan.edits],
            },
        )
    except Exception as exc:  # 子写入失败：文件通常已被回滚，父操作绑定不变
        write_error = f"{type(exc).__name__}: {exc}"
        child = service.operation_status(promotion_id)

    if str((child or {}).get("error_code") or "") == "conflict_fingerprint" or (
        child is not None and str(child.get("status") or "") == "failed"
    ):
        # 文件在计划准备之后被别人改过：不覆盖作者的新正文（§1.2 的 cas_conflict）。
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_STATUS_CAS_CONFLICT,
            warnings=[write_error] if write_error else [],
            source_fingerprint=plan.source_fingerprint,
            content_fingerprint=content_fingerprint(service.read_text(document_id) or ""),
        )

    if child is None or str(child.get("status") or "") != RECEIPT_APPLIED:
        # 写没确认落定（running / outcome_unknown / 报错）：不重插 marker，只报中间态。
        return _pending_from_child(
            service,
            receipt_id=receipt_id,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            snapshot=snapshot,
            child=child,
            write_error=write_error,
        )

    on_disk = service.read_text(document_id)
    if on_disk != promoted:
        # 我们写完之后文件又被改过：这次 promotion 的结果不再确定，不许假装成功。
        return _build_receipt(
            service,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
            status=STATUS_SYNCED,
            promotion_status=PROMOTION_STATUS_OUTCOME_UNKNOWN,
            source_fingerprint=plan.source_fingerprint,
            content_fingerprint=content_fingerprint(on_disk or ""),
        )

    receipt = _receipt_internal(
        service,
        receipt_id=receipt_id,
        document_id=document_id,
        operation_id=operation_id,
        module=module,
        promotion_status=PROMOTION_STATUS_APPLIED,
        source_fingerprint=plan.source_fingerprint,
        content_fingerprint=content_fingerprint(on_disk),
        edits=plan.edits,
        expected_bindings=plan.expected_bindings,
        plan=payload,
    )
    _persist_applied_receipt(
        service, receipt_id=receipt_id, receipt=receipt, args_hash=receipt_args_hash
    )
    return receipt


def _terminal_or_pending(
    service: Any,
    *,
    receipt_id: str,
    document_id: str,
    operation_id: str,
    module: str,
) -> dict[str, Any]:
    """并发领取失败：已有回执就重放，否则只报中间态。"""

    persisted = _load_receipt(service, receipt_id)
    if persisted is not None:
        return persisted
    return _build_receipt(
        service,
        document_id=document_id,
        operation_id=operation_id,
        module=module,
        status=STATUS_SYNCED,
        promotion_status=PROMOTION_STATUS_PENDING,
    )


def _persist_applied_receipt(
    service: Any,
    *,
    receipt_id: str,
    receipt: Mapping[str, Any],
    args_hash: str | None = None,
) -> bool:
    """规则 7：终态只能从 running 走到 applied；写失败不回滚文件、也不重插 marker。"""

    try:
        return bool(
            service.documents.update_operation_state(
                receipt_id,
                RECEIPT_APPLIED,
                result_json=_compact_json(receipt),
                expected_kind=RECEIPT_KIND,
                expected_args_hash=args_hash,
            )
        )
    except Exception:
        return False


def _compact_json(payload: Mapping[str, Any]) -> str:
    return json.dumps(dict(payload), ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _applied_entries(save_result: Mapping[str, Any], module: str) -> list[Any]:
    applied = save_result.get("applied_entries")
    if isinstance(applied, Mapping):
        rows = applied.get(module)
    else:
        rows = applied
    return list(rows or [])


def parsed_collections(module: str, content: str, project_id: str, path: str) -> dict[str, list[Any]]:
    """解析结果 → `bound_entries_from_applied` 要的同快照集合。

    与 `story_marker_promotion._collections_from_parse` 同一口径，但入口在这里：协调器要按
    **保存快照**取条目，而补写计划那边只需要重解析后的集合。
    """

    from .story_rule_documents import parse_story_rule_content

    parsed = parse_story_rule_content(content, project_id, module, path)
    if module == "relations":
        return {
            "relationships": list(parsed.get("relationships") or []),
            "facts": list(parsed.get("facts") or []),
        }
    if module == "world":
        return {"world": list(parsed.get("rules") or parsed.get("entries") or [])}
    collection = COLLECTION_BY_MODULE.get(module)
    if collection is None:
        return {}
    return {collection: list(parsed.get("entries") or [])}


#: 模块 → 它包含的集合（与 `story_marker_promotion.COLLECTIONS_BY_MODULE` 同口径）。
COLLECTION_BY_MODULE: dict[str, str] = {
    "world": "world",
    "entities": "entities",
    "threads": "threads",
}


def _read_raw_text(service: Any, document_id: str) -> str | None:
    """盘上那份正文的**原始**读法（不做换行规范化）。

    与 `service.read_text` 的区别只在换行：文本模式读取会把 CRLF 折成 LF，于是"作者换了
    行尾"在文本指纹上不可见。字节级漂移要在这里看得见（§1.1 的 `byte_fingerprint`）。
    读不到（文件不在/是符号链接/解不出 UTF-8）就回 `None`，由调用方按"没有证据"处理。
    """

    document = service.documents.get(document_id)
    if document is None:
        return None
    target = service.notes_root / document["path"]
    if target.is_symlink() or not target.is_file():
        return None
    try:
        with open(target, "r", encoding="utf-8", newline="") as handle:
            return handle.read()
    except (OSError, UnicodeDecodeError):
        return None


def story_rule_reparser(project_id: str, module: str, path: str) -> Any:
    """默认重解析器：与真实解析入口同一个函数（自检必须用生产解析器）。"""

    try:
        from .story_rule_documents import parse_story_rule_content
    except ImportError:  # pragma: no cover - 解析器是先行件
        return None

    def adapter(content: str) -> Mapping[str, Any]:
        return parse_story_rule_content(content, project_id, module, path)

    return adapter


def _parent_operation_problem(
    service: Any, *, save_result: Mapping[str, Any]
) -> str | None:
    """规则 2：父操作必须已 applied，且 project/path 与 args hash 一致。

    父操作有两种**合法**形状：编辑器那条路按 document id 写，父行里有身份；`/api/notes`
    那条路用 `save_path` **按路径**写，父行的 `document_id` 本来就是 NULL。所以"document 一致"
    只在父行确实记了身份时才有可比对象：

    * project 必须一致；
    * **path 必须一致**（两种形状都有 path，这是身份的可比部分）；
    * args hash 只要本次保存手里有就必须命中；
    * `document_id` 只有父行非 NULL 时才要求相等 —— NULL 不是"跳过校验"，path 与 args
      hash 仍然命中；非 NULL 而不等仍然必须拒，那条判据没有被放宽。
    """

    operation_id = str(save_result.get("operation_id") or "")
    prior = service.operation_status(operation_id)
    if prior is None:
        return None  # 调用方手里的就是这次的真实结果（journal 是辅助证据，不是许可来源）
    if str(prior.get("kind") or "") != "save":
        return PROMOTION_STATUS_SOURCE_MISMATCH
    if prior.get("project_id") and str(prior.get("project_id")) != str(service.store.project_id):
        return PROMOTION_STATUS_SOURCE_MISMATCH
    status = str(prior.get("status") or "")
    if status == RECEIPT_RUNNING:
        return PROMOTION_STATUS_PENDING
    if status == RECEIPT_UNKNOWN:
        return PROMOTION_STATUS_OUTCOME_UNKNOWN
    if status != RECEIPT_APPLIED:
        return PROMOTION_STATUS_SOURCE_MISMATCH
    prior_document_id = str(prior.get("document_id") or "")
    if prior_document_id and prior_document_id != str(save_result.get("document_id") or ""):
        return PROMOTION_STATUS_SOURCE_MISMATCH
    path = str(prior.get("path") or "")
    if path and path != str(save_result.get("path") or ""):
        return PROMOTION_STATUS_SOURCE_MISMATCH
    recorded_hash = str(save_result.get("args_hash") or "")
    if recorded_hash and str(prior.get("args_hash") or "") != recorded_hash:
        return PROMOTION_STATUS_SOURCE_MISMATCH
    return None


def _receipt_state(service: Any, receipt_id: str) -> str:
    """**回执自己**那一行的状态：`none` / `intent` / `running` / `applied` / `unknown`。

    与父操作的状态分开取：父操作已 applied 不代表子写入已经有终局证据。
    """

    row = _receipt_row(service, receipt_id)
    if row is None:
        return DECISION_STATE_NONE
    status = str(row.get("status") or "")
    if status == RECEIPT_APPLIED:
        return DECISION_STATE_APPLIED
    if status == RECEIPT_UNKNOWN:
        return DECISION_STATE_UNKNOWN
    if status == RECEIPT_RUNNING:
        stored = _receipt_result(service, receipt_id)
        if isinstance(stored, Mapping) and stored.get("kind") == "promotion_intent":
            return DECISION_STATE_INTENT  # 计划已落盘、文件未确认
        return DECISION_STATE_RUNNING
    return DECISION_STATE_NONE


def _receipt_row(service: Any, receipt_id: str) -> Mapping[str, Any] | None:
    row = service.operation_status(receipt_id)
    if row is None or str(row.get("kind") or "") != RECEIPT_KIND:
        return None
    return row


def _receipt_result(service: Any, receipt_id: str) -> Mapping[str, Any] | None:
    stored = service.operation_result(receipt_id)
    return stored if isinstance(stored, Mapping) else None


def _load_receipt(service: Any, receipt_id: str) -> dict[str, Any] | None:
    """已持久化的终态回执；只有 applied 才算终态。"""

    row = _receipt_row(service, receipt_id)
    if row is None or str(row.get("status") or "") != RECEIPT_APPLIED:
        return None
    stored = _receipt_result(service, receipt_id)
    return dict(stored) if stored else None


def _child_state(service: Any, receipt_id: str) -> dict[str, Any]:
    """规则 5：子操作真的 applied 且记录完整，才算"有证据"。"""

    promotion_id = promotion_id_for(receipt_id)
    row = service.operation_status(promotion_id)
    state = str(row.get("status") or DECISION_STATE_NONE) if row is not None else DECISION_STATE_NONE
    complete = False
    if row is not None and state == RECEIPT_APPLIED:
        recorded = service.operation_result(promotion_id)
        complete = bool(
            isinstance(recorded, Mapping)
            and recorded.get("content_fingerprint")
            and recorded.get("receipt_id") == receipt_id
        )
    return {"state": state, "complete": complete, "row": row}


def _recover_receipt(
    service: Any,
    *,
    receipt_id: str,
    document_id: str,
    operation_id: str,
    module: str,
) -> dict[str, Any]:
    """子操作 applied 且记录完整时的回执恢复（独立入口，允许 unknown → applied）。"""

    recorded = service.operation_result(promotion_id_for(receipt_id)) or {}
    args_hash = str((_receipt_row(service, receipt_id) or {}).get("args_hash") or "")
    receipt = _receipt_internal(
        service,
        receipt_id=receipt_id,
        document_id=document_id,
        operation_id=operation_id,
        module=module,
        promotion_status=PROMOTION_STATUS_APPLIED,
        source_fingerprint=str(recorded.get("source_fingerprint") or ""),
        content_fingerprint=str(recorded.get("content_fingerprint") or ""),
        edits=recorded.get("edits") or [],
    )
    recovered = service.documents.recover_operation_state(
        receipt_id,
        RECEIPT_APPLIED,
        result_json=_compact_json(receipt),
        expected_kind=RECEIPT_KIND,
        expected_args_hash=args_hash or None,
    )
    if recovered:
        return receipt
    # 恢复被 CAS 拒绝（例如同一份回执已被别人写成终态）：返回对方那一份，不覆盖。
    existing = _load_receipt(service, receipt_id)
    if existing is not None:
        return existing
    return _build_receipt(
        service,
        document_id=document_id,
        operation_id=operation_id,
        module=module,
        status=STATUS_SYNCED,
        promotion_status=PROMOTION_STATUS_OUTCOME_UNKNOWN,
    )


def _pending_from_child(
    service: Any,
    *,
    receipt_id: str,
    document_id: str,
    operation_id: str,
    module: str,
    snapshot: str,
    child: Mapping[str, Any] | None,
    write_error: str | None,
) -> dict[str, Any]:
    if child is not None and str(child.get("status") or "") == RECEIPT_APPLIED:
        # 子写入其实成功了（只是调用没回来）：按记录补一条终态回执，绝不重插 marker。
        return _recover_receipt(
            service,
            receipt_id=receipt_id,
            document_id=document_id,
            operation_id=operation_id,
            module=module,
        )
    status = PROMOTION_STATUS_PENDING
    if child is None or str(child.get("status") or "") in {RECEIPT_UNKNOWN, "failed"}:
        status = PROMOTION_STATUS_OUTCOME_UNKNOWN
    warnings = [write_error] if write_error else []
    from .story_documents import content_fingerprint

    return _build_receipt(
        service,
        document_id=document_id,
        operation_id=operation_id,
        module=module,
        status=STATUS_SYNCED,
        promotion_status=status,
        warnings=warnings,
        source_fingerprint=content_fingerprint(snapshot),
        content_fingerprint=content_fingerprint(snapshot),
    )


def read_rule_save_receipt(
    service: Any, document_id: str, author_operation_id: str
) -> dict[str, Any] | None:
    """按 (document, author operation) 读回**已持久化**的回执（§1.3 规则 6/7）。

    只读：不跑同步、不"顺便自愈"文件。旧 operation 没有新式 receipt 时明确
    `legacy_receipt_unavailable`，由客户端重新读取磁盘版本走既有差异处理。
    """

    receipt_id = story_rule_receipt_id(
        service.store.project_id, document_id, author_operation_id
    )
    row = _receipt_row(service, receipt_id)
    if row is not None:
        stored = _receipt_result(service, receipt_id)
        if stored and str(stored.get("kind") or "") != "promotion_intent":
            return dict(stored)
    parent = service.operation_status(author_operation_id)
    if parent is not None and _has_receipt_protocol(service, author_operation_id):
        return None  # 新协议、尚未写回执 = 父操作还没启动 promotion
    if parent is None:
        return None
    return _build_receipt(
        service,
        document_id=document_id,
        operation_id=author_operation_id,
        module=str(
            _module_for_document(service, document_id) or ""
        ),
        status=STATUS_BLOCKED_DEPENDENCY,
        promotion_status=PROMOTION_LEGACY_RECEIPT_UNAVAILABLE,
        warnings=["legacy_receipt_unavailable"],
    )


def _module_for_document(service: Any, document_id: str) -> str | None:
    from .story_rule_documents import story_rule_module_for_path

    document = service.documents.get(document_id) or {}
    return story_rule_module_for_path(str(document.get("path") or ""))


def _has_receipt_protocol(service: Any, operation_id: str) -> bool:
    recorded = service.operation_result(operation_id)
    return bool(isinstance(recorded, Mapping) and RECEIPT_VERSION_KEY in recorded)

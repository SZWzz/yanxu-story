"""资料操作的持久回执（AM20）。

复制/采用这类有副作用的操作必须能被**重试**而不会做两遍：一次操作一个 `operation_id`，
回执里存参数指纹（`payload_hash`）与状态。同一 `operation_id` 再来一次：

* 参数指纹一样且已完成 → 直接回原来的结果（**不双建**）；
* 参数指纹不一样 → 拒绝（拒绝在“同一个 id 换参数”这件事上比“先到先得”安全）；
* 还没终态（`running`）→ 让调用方**先读回执核对**，不盲目重放。

回执是账本行，不是作者资料：它进备份对账、随项目删除清理，恢复时**未终态的先核对**而不是自动重跑。
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from .story_state_base import StoryStateError, _now

OPERATION_STATUSES: tuple[str, ...] = ("running", "completed", "outcome_unknown")


def operation_hash(payload: Any) -> str:
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, default=str)
    return "sha256:" + hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def get_operation(store: Any, operation_id: str) -> dict[str, Any] | None:
    clean_id = store._required_text(operation_id, "operation_id")
    with store._connect() as connection:
        row = connection.execute(
            "SELECT * FROM story_material_operations WHERE project_id = ? AND operation_id = ?",
            (store.project_id, clean_id),
        ).fetchone()
    return _operation_row(row) if row is not None else None


def list_operations(store: Any, *, limit: int = 50) -> list[dict[str, Any]]:
    with store._connect() as connection:
        rows = connection.execute(
            "SELECT * FROM story_material_operations WHERE project_id = ?"
            " ORDER BY created_at DESC, operation_id LIMIT ?",
            (store.project_id, int(limit)),
        ).fetchall()
    return [_operation_row(row) for row in rows]


def _operation_row(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "operation_id": str(row["operation_id"]),
        "kind": str(row["kind"]),
        "status": str(row["status"]),
        "payload_hash": str(row["payload_hash"]),
        "result": json.loads(str(row["result_json"] or "{}")),
        "created_at": str(row["created_at"]),
        "updated_at": str(row["updated_at"]),
    }


def abort_operation(store: Any, connection: Any, *, operation_id: str) -> bool:
    """删掉一条**还没终态**的回执；终态回执不动。

    只给“动作抛错、确定没落库”的情形用：这样作者可以干净重试，而不是被一条
    半截回执永久挡住。真·未决（进程死在半路）仍然留 `running`/`outcome_unknown`
    等作者核对。
    """

    clean_id = store._required_text(operation_id, "operation_id")
    cursor = connection.execute(
        """
        DELETE FROM story_material_operations
        WHERE project_id = ? AND operation_id = ? AND status = 'running'
        """,
        (store.project_id, clean_id),
    )
    return bool(cursor.rowcount)


def run_with_receipt(
    store: Any,
    *,
    operation_id: str,
    kind: str,
    payload_hash: str,
    action: Any,
) -> dict[str, Any]:
    """带回执跑一次有副作用的操作。

    * 同一 `operation_id` + 同一指纹且已完成 → 直接回原结果，**不重做**；
    * 还没终态 → 抛错让调用方先读回执核对，不盲目重放；
    * 本次动作抛错 → 删掉这条未终态回执再抛，作者可以干净重试。
    """

    with store._connect() as connection:
        receipt = begin_operation(
            store, connection, operation_id=operation_id, kind=kind, payload_hash=payload_hash
        )
    if receipt["kind"] == "replayed":
        return {"kind": "replayed", "result": dict(receipt["result"] or {})}
    if receipt["kind"] == "in_flight":
        raise StoryStateError(
            "operation_not_reconciled: this material operation has no final receipt yet; "
            "read it back before retrying"
        )
    try:
        result = dict(action() or {})
    except BaseException:
        with store._connect() as connection:
            abort_operation(store, connection, operation_id=operation_id)
        raise
    with store._connect() as connection:
        finish_operation(
            store, connection, operation_id=operation_id, status="completed", result=result
        )
    return {"kind": "started", "result": result}


def begin_operation(
    store: Any,
    connection: Any,
    *,
    operation_id: str,
    kind: str,
    payload_hash: str,
) -> dict[str, Any]:
    """开一次操作；已存在则按指纹与状态决定“直接返回 / 拒绝 / 让调用方核对”。"""

    clean_id = store._required_text(operation_id, "operation_id")
    existing = connection.execute(
        "SELECT * FROM story_material_operations WHERE project_id = ? AND operation_id = ?",
        (store.project_id, clean_id),
    ).fetchone()
    if existing is not None:
        row = _operation_row(existing)
        if row["payload_hash"] != payload_hash:
            raise StoryStateError(
                "operation_conflict: this operation_id was already used with different parameters"
            )
        if row["status"] == "completed":
            return {"kind": "replayed", "status": "completed", "result": row["result"], "row": row}
        # running / outcome_unknown 都不自动重跑：调用方先读回执核对。
        return {"kind": "in_flight", "status": row["status"], "result": row["result"], "row": row}

    now = _now()
    connection.execute(
        """
        INSERT INTO story_material_operations
        (project_id, operation_id, kind, status, payload_hash, result_json, created_at, updated_at)
        VALUES (?, ?, ?, 'running', ?, '{}', ?, ?)
        """,
        (store.project_id, clean_id, str(kind), payload_hash, now, now),
    )
    return {"kind": "started", "status": "running", "result": {}, "row": None}


def finish_operation(
    store: Any,
    connection: Any,
    *,
    operation_id: str,
    status: str,
    result: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if status not in OPERATION_STATUSES:
        raise StoryStateError(f"unsupported operation status: {status}")
    clean_id = store._required_text(operation_id, "operation_id")
    connection.execute(
        """
        UPDATE story_material_operations
        SET status = ?, result_json = ?, updated_at = ?
        WHERE project_id = ? AND operation_id = ?
        """,
        (
            status,
            json.dumps(dict(result or {}), ensure_ascii=False, default=str),
            _now(),
            store.project_id,
            clean_id,
        ),
    )
    row = get_operation(store, clean_id)
    if row is None:  # pragma: no cover - 刚刚写过
        raise StoryStateError(f"operation disappeared: {clean_id}")
    return row


RECONCILE_VERDICTS: tuple[str, ...] = ("consistent", "inconsistent", "pending", "unknown")


def reconcile_operation(
    store: Any,
    *,
    operation_id: str,
    entity_exists: Any,
) -> dict[str, Any]:
    """核对一条回执到底成没成：**只看已有事实，绝不重跑**。

    * `completed` 且结果里的目标还在 → `consistent`；
    * `completed` 但目标不在了（被删/恢复不一致）→ `inconsistent`（如实报告，不返回虚假成功）；
    * 还没终态（`running`/`outcome_unknown`）→ `pending`，让作者稍后再核对；
    * 压根没有这条回执 → `unknown`（说明那次操作没有写入）。

    `entity_exists` 由调用方给（回执是账本，不该自己解释业务目标）。
    """

    clean_id = store._required_text(operation_id, "operation_id")
    receipt = get_operation(store, clean_id)
    if receipt is None:
        return {
            "operation_id": clean_id,
            "verdict": "unknown",
            "status": None,
            "entity_id": None,
        }
    status = str(receipt.get("status") or "")
    result = receipt.get("result") if isinstance(receipt.get("result"), Mapping) else {}
    entity_id = str((result or {}).get("entity_id") or "").strip() or None
    if status in {"running", "outcome_unknown"}:
        return {
            "operation_id": clean_id,
            "verdict": "pending",
            "status": status,
            "entity_id": entity_id,
        }
    if status != "completed":
        return {
            "operation_id": clean_id,
            "verdict": "unknown",
            "status": status,
            "entity_id": entity_id,
        }
    if not entity_id:
        return {
            "operation_id": clean_id,
            "verdict": "consistent",
            "status": status,
            "entity_id": None,
        }
    return {
        "operation_id": clean_id,
        "verdict": "consistent" if bool(entity_exists(entity_id)) else "inconsistent",
        "status": status,
        "entity_id": entity_id,
    }

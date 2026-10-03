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
